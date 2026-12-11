#!/usr/bin/env python3
"""Run a command that must reach nothing beyond this machine (Linux CI).

    scripts/ci/net_guard.py run [--expect-dst ADDR]... [--expect-dns NAME]...
        [--allow-dns SUFFIX]... [--allow-dns-file FILE]... -- COMMAND...
    scripts/ci/net_guard.py probe       the guard's own live test: needs sudo
    scripts/ci/net_guard.py selftest    offline test of the parsing and judging

The runtime checks that say nothing leaves the machine
(tests/runtime/newtab_network_check.py, tests/runtime/network_guard_check.py
and every check that uses their refusing proxy) run their browser behind a
proxy on 127.0.0.1 that refuses every request. A proxy is only a setting: a
channel that skips it goes straight to the network, as Remote Settings did
in #113's CI runs (issue #115). This guard does not depend on the browser's
settings. `run`:

1. adds the group glyph-net and, with iptables and ip6tables, refuses every
   packet a process of that group sends anywhere but this machine (the
   loopback interface), and every DNS query over TCP or IPv6. Each refused
   packet is counted and logged to the kernel log (prefix "glyph-net-leak:")
   with its destination. DNS queries over UDP and IPv4, the way the system
   resolver is asked (127.0.0.53, systemd-resolved, on GitHub's Ubuntu
   runners), are redirected to a DNS server in this script that records the
   name and answers REFUSED: a name lookup is the first thing a connection
   that skips the proxy does, and it would leave the machine through the
   system resolver;
2. runs COMMAND as this user, with glyph-net as its group (sudo setpriv), so
   the browser and everything it starts are under the rules, and this
   script, its DNS server and the runner are not;
3. fails if COMMAND failed, or if any packet was refused or any name looked
   up, other than what --expect-dst, --expect-dns, --allow-dns and
   --allow-dns-file name (tests/runtime/startup_dns.txt lists the lookups a
   fresh profile may make, each with the decision or issue behind it), or
   the machine's own host name, which most systems answer locally and a
   runner without it in /etc/hosts sends to the resolver (run 48831215675).
   With
   --expect-dst or --expect-dns it also fails unless each one was seen: the
   check that makes a request beyond the machine on purpose uses them.

What it cannot do: it sees addresses and names, not which request of the
browser's sent them; tests/runtime/newtab_network_check.py's stop observer
names the request. It cannot see traffic another process sends for the
browser after a request over a Unix socket (D-Bus, or systemd-resolved if
the system's name service asks it that way rather than on port 53): only the
browser's own sockets carry its group. The probe's lookup reaching the DNS
server shows lookups go through port 53 on the runner. It needs root through sudo without a password, iptables
with the owner, LOG and REDIRECT targets, and setpriv: GitHub's Ubuntu
runners have them. There is no Windows or macOS version (issue #115).

Exits 0 when everything held, 1 when something did not, 2 on a usage error
or when the guard could not be set up.
"""

import argparse
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import threading
import time

GROUP = "glyph-net"
CHAIN = "GLYPH_NET"
LEAK = "GLYPH_NET_LEAK"
DNS_CHAIN = "GLYPH_NET_DNS"
PREFIX = "glyph-net-leak: "
# Addresses for documentation (RFC 5737, RFC 3849): routed nowhere.
PROBE_V4 = "192.0.2.1"
PROBE_V6 = "2001:db8::1"
PROBE_NAME = "glyph-net-probe.example"


# DNS --------------------------------------------------------------------------

def parse_query(data):
    """(id, name, qtype, end of the question) of a DNS query, or None."""
    if len(data) < 12:
        return None
    qid, flags, qdcount = struct.unpack("!HHH", data[:6])
    if flags & 0x8000 or qdcount < 1:
        return None
    labels, at = [], 12
    while True:
        if at >= len(data):
            return None
        n = data[at]
        at += 1
        if n == 0:
            break
        if n & 0xC0 or at + n > len(data):
            return None
        labels.append(data[at:at + n].decode("ascii", "replace"))
        at += n
    if at + 4 > len(data):
        return None
    qtype = struct.unpack("!H", data[at:at + 2])[0]
    return qid, ".".join(labels).lower(), qtype, at + 4


def refused(data, end):
    """The REFUSED answer to the query data, whose question ends at end."""
    qid, flags = struct.unpack("!HH", data[:4])
    rd = flags & 0x0100
    return struct.pack("!HHHHHH", qid, 0x8000 | rd | 0x0080 | 5, 1, 0, 0, 0) + data[12:end]


class RefusingDNS:
    """A DNS server on 127.0.0.1 that records each name asked and refuses it."""

    def __init__(self):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.port = self.sock.getsockname()[1]
        self.seen = []  # (name, qtype)
        self.lock = threading.Lock()
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        while True:
            try:
                data, peer = self.sock.recvfrom(4096)
            except OSError:
                return
            q = parse_query(data)
            if not q:
                continue
            with self.lock:
                self.seen.append((q[1], q[2]))
            try:
                self.sock.sendto(refused(data, q[3]), peer)
            except OSError:
                pass

    def names(self):
        with self.lock:
            return sorted({n for n, _ in self.seen})


def search_domains(resolv_conf):
    """The search domains of a resolv.conf's text (its last search line)."""
    found = []
    for line in resolv_conf.splitlines():
        f = line.split()
        if f and f[0] in ("search", "domain"):
            found = [d.rstrip(".").lower() for d in f[1:]]
    return found


def own_name(names, hostname):
    """(names that are this machine's own host name, the rest). A lookup of
    the machine's own name is answered on the machine on most systems (from
    /etc/hosts or glibc's myhostname module); a runner whose hosts file lacks
    it asks the resolver instead. Reported, never failed."""
    host = hostname.lower().rstrip(".")
    short = host.split(".")[0]
    own = [n for n in names if n in (host, short)]
    return own, [n for n in names if n not in own]


def unsearched(names, domains):
    """Names with a search domain the resolver appended taken off: a lookup of
    x with search domain d also asks for x.d, which is still a lookup of x."""
    out = set()
    for n in names:
        for d in domains:
            if n.endswith("." + d):
                n = n[: -len(d) - 1]
                break
        out.add(n)
    return sorted(out)


# iptables ---------------------------------------------------------------------

# Runs a command; the selftest replaces it to run install() and uninstall()
# against a model of iptables instead of the real one.
SH = subprocess.run


def sudo(*cmd, check=True):
    return SH(["sudo", "-n", *cmd], check=check, capture_output=True, text=True)


def group_exists():
    return SH(["getent", "group", GROUP], check=False, capture_output=True, text=True).returncode == 0


def ensure_chain(tool, table, chain):
    if sudo(tool, "-t", table, "-n", "-L", chain, check=False).returncode != 0:
        sudo(tool, "-t", table, "-N", chain)
    sudo(tool, "-t", table, "-F", chain)


def ensure_jump(tool, table, rule):
    if sudo(tool, "-t", table, "-C", "OUTPUT", *rule, check=False).returncode != 0:
        sudo(tool, "-t", table, "-I", "OUTPUT", "1", *rule)


OWNER = ["-m", "owner", "--gid-owner", GROUP]


def install(dns_port):
    """The rules of step 1, for iptables and ip6tables. Idempotent. Returns
    whether it created the group."""
    created = not group_exists()
    sudo("groupadd", "-f", GROUP)
    owner = OWNER
    for tool in ("iptables", "ip6tables"):
        ensure_chain(tool, "filter", LEAK)
        sudo(tool, "-A", LEAK, "-j", "LOG", "--log-prefix", PREFIX, "--log-uid")
        sudo(tool, "-A", LEAK, "-j", "REJECT")
        ensure_chain(tool, "filter", CHAIN)
        sudo(tool, "-A", CHAIN, "-p", "tcp", "--dport", "53", "-j", LEAK)
        if tool == "ip6tables":
            sudo(tool, "-A", CHAIN, "-p", "udp", "--dport", "53", "-j", LEAK)
        sudo(tool, "-A", CHAIN, "-o", "lo", "-j", "RETURN")
        sudo(tool, "-A", CHAIN, "-j", LEAK)
        ensure_jump(tool, "filter", owner + ["-j", CHAIN])
    ensure_chain("iptables", "nat", DNS_CHAIN)
    sudo("iptables", "-t", "nat", "-A", DNS_CHAIN, "-p", "udp", "--dport", "53",
         "-j", "REDIRECT", "--to-ports", str(dns_port))
    ensure_jump("iptables", "nat", owner + ["-j", DNS_CHAIN])
    return created


def uninstall(created_group):
    """Undo install(): the OUTPUT jumps, then the chains, then the group if
    install() created it. Goes on past what is already gone."""
    jumps = [(tool, "filter", CHAIN) for tool in ("iptables", "ip6tables")] + [("iptables", "nat", DNS_CHAIN)]
    for tool, table, chain in jumps:
        while sudo(tool, "-t", table, "-C", "OUTPUT", *OWNER, "-j", chain, check=False).returncode == 0:
            sudo(tool, "-t", table, "-D", "OUTPUT", *OWNER, "-j", chain, check=False)
    for tool, table, chain in jumps + [(tool, "filter", LEAK) for tool in ("iptables", "ip6tables")]:
        sudo(tool, "-t", table, "-F", chain, check=False)
        sudo(tool, "-t", table, "-X", chain, check=False)
    if created_group:
        sudo("groupdel", GROUP, check=False)


def refused_packets(listing):
    """Packets counted by the REJECT rule of `iptables -nvxL GLYPH_NET_LEAK`."""
    total = 0
    for line in listing.splitlines():
        f = line.split()
        if len(f) >= 3 and f[0].isdigit() and f[2] == "REJECT":
            total += int(f[0])
    return total


def counted():
    return sum(refused_packets(sudo(tool, "-nvxL", LEAK).stdout) for tool in ("iptables", "ip6tables"))


def zero():
    for tool in ("iptables", "ip6tables"):
        sudo(tool, "-Z", LEAK)


LOG_FIELDS = re.compile(r"\b(DST|PROTO|DPT|UID|GID)=(\S+)")


def leak_lines(kernel_log):
    """The guard's lines of a kernel log, each as {DST, PROTO, DPT, UID, GID}."""
    out = []
    for line in kernel_log.splitlines():
        if PREFIX.strip() in line:
            out.append(dict(LOG_FIELDS.findall(line)))
    return out


def kernel_log():
    r = sudo("dmesg", check=False)
    return r.stdout if r.returncode == 0 else ""


# Judging ----------------------------------------------------------------------

def read_names(text):
    """The names of an --allow-dns-file: one per line, # starts a comment."""
    out = set()
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip().lower().rstrip(".")
        if line:
            out.add(line)
    return out


def judge(packets, logged, names, expect_dst, expect_dns, allow_dns, allow_exact=()):
    """Problems with what the guard saw, as a list of lines; empty if none.

    packets: refused packets counted; logged: leak_lines() of this run;
    names: names the DNS server was asked."""
    problems = []
    dsts = {d.get("DST", "") for d in logged}
    for want in expect_dst:
        if want not in dsts:
            problems.append(f"expected a refused packet to {want}, saw none")
    for want in expect_dns:
        if want not in names:
            problems.append(f"expected a lookup of {want}, saw none")
    extra = [d for d in logged if d.get("DST") not in expect_dst]
    unlogged = packets - len(logged)
    if extra or unlogged > 0:
        problems.append(f"{packets} packet(s) to beyond this machine refused, "
                        f"{len(extra)} not expected, {max(unlogged, 0)} not in the kernel log")
        problems += [f"  to {d.get('DST')} {d.get('PROTO', '')} port {d.get('DPT', '-')} "
                     f"(uid {d.get('UID', '?')}, gid {d.get('GID', '?')})" for d in extra]

    def allowed(n):
        return n in expect_dns or n in allow_exact or any(n == s or n.endswith("." + s) for s in allow_dns)
    bad = [n for n in names if not allowed(n)]
    if bad:
        problems.append("names looked up (each would have left the machine through the system resolver): "
                        + ", ".join(bad))
    return problems


# Commands ---------------------------------------------------------------------

def run(args):
    for tool in ("sudo", "iptables", "ip6tables", "setpriv"):
        if not shutil.which(tool) and not os.path.exists(f"/usr/sbin/{tool}"):
            print(f"net_guard: {tool} not found", file=sys.stderr)
            return 2
    dns = RefusingDNS()
    created = not group_exists()  # before install(), so a failed install still cleans up
    try:
        try:
            install(dns.port)
            zero()
        except subprocess.CalledProcessError as e:
            print(f"net_guard: could not set up the rules: {' '.join(e.cmd)}: {e.stderr.strip()}",
                  file=sys.stderr)
            return 2
        return guarded(args, dns)
    finally:
        uninstall(created)
        dns.sock.close()


def guarded(args, dns):
    """Steps 2 and 3 of run(), with the rules in place."""
    before = len(leak_lines(kernel_log()))
    env_path = os.environ.get("PATH", "")
    cmd = ["sudo", "-n", "-E", "setpriv", f"--reuid={getattr(os, 'getuid', lambda: 0)()}", f"--regid={GROUP}", "--init-groups",
           "--", "env", f"PATH={env_path}", *args.command]
    print(f"net_guard: running {' '.join(args.command)} with group {GROUP}: nothing but this machine "
          f"is reachable, DNS goes to a refusing server on 127.0.0.1:{dns.port}", flush=True)
    rc = SH(cmd).returncode
    time.sleep(1)  # the kernel log line of a last refused packet
    packets = counted()
    logged = leak_lines(kernel_log())[before:]
    try:
        with open("/etc/resolv.conf") as f:
            domains = search_domains(f.read())
    except OSError:
        domains = []
    own, names = own_name(unsearched(dns.names(), domains), socket.gethostname())
    if own:
        print(f"net_guard: looked up this machine's own name, not failed: {', '.join(own)}")
    print(f"net_guard: {packets} packet(s) refused; names looked up: {', '.join(names) or 'none'}")
    for d in logged:
        print(f"net_guard:   refused: to {d.get('DST')} {d.get('PROTO', '')} port {d.get('DPT', '-')}")
    allow_exact = set()
    for path in args.allow_dns_file:
        with open(path) as f:
            allow_exact |= read_names(f.read())
    problems = judge(packets, logged, names, args.expect_dst, args.expect_dns, args.allow_dns, allow_exact)
    listed = [n for n in names if n in allow_exact]
    if listed:
        print(f"net_guard: looked up, listed in {', '.join(args.allow_dns_file)} so not failed: {', '.join(listed)}")
    for p in problems:
        print(f"::error::net_guard: {p}" if os.environ.get("GITHUB_ACTIONS") else f"net_guard: FAIL: {p}")
    if rc != 0:
        print(f"net_guard: the command exited {rc}")
    if not problems and rc == 0:
        print("net_guard: nothing reached beyond this machine" +
              (" but what was expected" if args.expect_dst or args.expect_dns else ""))
    return 1 if problems or rc != 0 else 0


def probe_child():
    """Under the guard: this machine is reachable, the rest is refused at once."""
    fails = []
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    try:
        socket.create_connection(srv.getsockname(), timeout=5).close()
        print(f"probe: a connection to 127.0.0.1:{srv.getsockname()[1]} works")
    except OSError as e:
        fails.append(f"a connection to this machine failed: {e}")
    start = time.time()
    try:
        socket.create_connection((PROBE_V4, 443), timeout=20).close()
        fails.append(f"a connection to {PROBE_V4}:443 was made")
    except ConnectionRefusedError:
        print(f"probe: a connection to {PROBE_V4}:443 was refused after {time.time() - start:.1f}s")
        if time.time() - start > 5:
            fails.append("... but slowly: not by the guard")
    except OSError as e:
        fails.append(f"a connection to {PROBE_V4}:443 was not refused by the guard: {e!r}")
    try:
        socket.create_connection((PROBE_V6, 443), timeout=20).close()
        fails.append(f"a connection to [{PROBE_V6}]:443 was made")
    except ConnectionRefusedError:
        print(f"probe: a connection to [{PROBE_V6}]:443 was refused")
    except OSError as e:
        # No IPv6 route: nothing is sent, so the rule is not exercised.
        print(f"probe: IPv6 not routed here ({e.strerror or e}); the ip6tables rules were not exercised")
    try:
        socket.getaddrinfo(PROBE_NAME, 443, socket.AF_INET)
        fails.append(f"{PROBE_NAME} resolved")
    except socket.gaierror as e:
        print(f"probe: looking up {PROBE_NAME} failed ({e.strerror})")
    for f in fails:
        print(f"probe: FAIL: {f}")
    return 1 if fails else 0


def probe():
    """The guard's live test: the probe child must see what probe_child wants,
    and the guard must report the packet and the lookup it made."""
    args = argparse.Namespace(expect_dst=[PROBE_V4], expect_dns=[PROBE_NAME], allow_dns=[], allow_dns_file=[],
                              command=[sys.executable, "-I", os.path.abspath(__file__), "probe-child"])
    rc = run(args)
    print(f"probe: {'the guard blocked and reported each probe' if rc == 0 else 'FAILED'}")
    return rc


class FakeIptables:
    """A model of sudo, getent, groupadd/groupdel and iptables for the
    selftest: the chains, the OUTPUT jumps and the group, as SH."""

    def __init__(self, group=False, child=0):
        self.chains, self.jumps, self.group, self.child = set(), [], group, child

    def __call__(self, argv, check=False, **kw):
        a = list(argv)
        a = a[2:] if a[:2] == ["sudo", "-n"] else a
        rc = 0
        if "setpriv" in a:
            if isinstance(self.child, Exception):
                raise self.child
            rc = self.child
        elif a[0] == "getent":
            rc = 0 if self.group else 2
        elif a[0] == "groupadd":
            self.group = True
        elif a[0] == "groupdel":
            rc = 0 if self.group else 6
            self.group = False
        elif a[0] in ("iptables", "ip6tables"):
            tool, rest, table = a[0], a[1:], "filter"
            if rest[:1] == ["-t"]:
                table, rest = rest[1], rest[2:]
            rest = rest[1:] if rest[:1] == ["-n"] else rest
            op, key = rest[0], (tool, table, rest[-1])
            if op == "-L":
                rc = 0 if key in self.chains else 1
            elif op == "-N":
                self.chains.add(key)
            elif op == "-X":
                if key not in self.chains or key in self.jumps:
                    rc = 1
                else:
                    self.chains.discard(key)
            elif op == "-C":
                rc = 0 if key in self.jumps else 1
            elif op == "-I":
                self.jumps.append(key)
            elif op == "-D":
                rc = 0 if key in self.jumps else 1
                if key in self.jumps:
                    self.jumps.remove(key)
        if check and rc:
            raise subprocess.CalledProcessError(rc, argv, "", "")
        return subprocess.CompletedProcess(argv, rc, "", "")

    def empty(self):
        return not self.chains and not self.jumps


def cleanup_cases(case):
    global SH
    saved, which = SH, shutil.which
    try:
        SH = fake = FakeIptables()
        created = install(10053)
        case("install makes 5 chains and 3 jumps", len(fake.chains) == 5 and len(fake.jumps) == 3)
        install(10053)
        case("a second install adds no jump", len(fake.jumps) == 3)
        case("install says it created the group", created is True and fake.group)
        uninstall(created)
        case("uninstall removes every jump and chain, and the group it created", fake.empty() and not fake.group)

        SH = fake = FakeIptables(group=True)
        created = install(10053)
        uninstall(created)
        case("uninstall leaves a group it did not create", created is False and fake.group and fake.empty())

        shutil.which = lambda tool: "/usr/bin/" + tool
        args = argparse.Namespace(expect_dst=[], expect_dns=[], allow_dns=[], allow_dns_file=[], command=["true"])
        SH = fake = FakeIptables(child=3)
        case("run fails when the command fails", run(args) == 1)
        case("... and removes the rules and the group", fake.empty() and not fake.group)
        SH = fake = FakeIptables(child=OSError("no setpriv"))
        try:
            run(args)
            case("run raises when the command cannot start", False)
        except OSError:
            pass
        case("... and still removes the rules and the group", fake.empty() and not fake.group)
    finally:
        SH, shutil.which = saved, which


def selftest():
    fails = []

    def case(name, ok):
        if not ok:
            fails.append(name)

    # A query for example.com, type A, id 0x1234, recursion desired.
    q = struct.pack("!HHHHHH", 0x1234, 0x0100, 1, 0, 0, 0) + b"\x07example\x03com\x00" + b"\x00\x01\x00\x01"
    p = parse_query(q)
    case("a query parses", p == (0x1234, "example.com", 1, len(q)))
    case("upper case is folded", parse_query(q.replace(b"example", b"EXAMPLE"))[1] == "example.com")
    case("an answer is not a query", parse_query(q[:2] + b"\x81\x00" + q[4:]) is None)
    case("a truncated name is no query", parse_query(q[:20]) is None)
    case("a compressed name is no query", parse_query(q[:12] + b"\xc0\x0c" + q[-4:]) is None)
    case("a short packet is no query", parse_query(q[:11]) is None)
    case("a three-byte packet is no query", parse_query(q[:3]) is None)
    case("a compressed name with bytes after it is no query",
         parse_query(q[:12] + b"\xc0\x0c" + q[-4:] + bytes(300)) is None)
    case("a question with no type is no query", parse_query(q[:-4]) is None)
    a = refused(q, p[3])
    qid, flags, qd = struct.unpack("!HHH", a[:6])
    case("the answer keeps the id", qid == 0x1234)
    case("the answer is REFUSED, a response", flags & 0x800F == 0x8005)
    case("the answer keeps the question", a[12:] == q[12:] and qd == 1)

    listing = """Chain GLYPH_NET_LEAK (2 references)
    pkts      bytes target     prot opt in     out     source               destination
       3      180 LOG        0    --  *      *       0.0.0.0/0            0.0.0.0/0            LOG flags 8 level 4 prefix "glyph-net-leak: "
       3      180 REJECT     0    --  *      *       0.0.0.0/0            0.0.0.0/0            reject-with icmp-port-unreachable
"""
    case("the REJECT row is counted, not the LOG row", refused_packets(listing) == 3)
    case("an empty chain counts nothing", refused_packets(listing.replace("       3", "       0")) == 0)
    log = ("[  12.3] glyph-net-leak: IN= OUT=eth0 SRC=10.1.0.4 DST=192.0.2.1 LEN=60 PROTO=TCP SPT=40000 "
           "DPT=443 WINDOW=64240 SYN UID=1001 GID=118\n[  12.4] something else DST=1.1.1.1\n")
    lines = leak_lines(log)
    case("only the guard's log lines are read", len(lines) == 1)
    case("a log line gives its destination", lines and lines[0]["DST"] == "192.0.2.1" and lines[0]["DPT"] == "443")

    one = [{"DST": "192.0.2.1", "PROTO": "TCP", "DPT": "443"}]
    case("nothing seen passes", judge(0, [], [], [], [], []) == [])
    case("a refused packet fails", judge(1, one, [], [], [], []) != [])
    case("a refused packet missing from the log still fails", judge(1, [], [], [], [], []) != [])
    case("a lookup fails", judge(0, [], ["example.com"], [], [], []) != [])
    case("an expected packet and lookup pass",
         judge(1, one, ["example.com"], ["192.0.2.1"], ["example.com"], []) == [])
    case("an expected packet not seen fails", judge(0, [], [], ["192.0.2.1"], [], []) != [])
    case("an expected lookup not seen fails", judge(0, [], [], [], ["example.com"], []) != [])
    case("a packet besides the expected one fails",
         judge(2, one + [{"DST": "1.1.1.1"}], [], ["192.0.2.1"], [], []) != [])
    case("an allowed lookup passes", judge(0, [], ["a.mozilla.com"], [], [], ["mozilla.com"]) == [])
    case("an allowed suffix is matched on a dot", judge(0, [], ["evilmozilla.com"], [], [], ["mozilla.com"]) != [])
    case("a lookup besides the allowed ones fails",
         judge(0, [], ["a.mozilla.com", "example.org"], [], [], ["mozilla.com"]) != [])

    conf = "nameserver 127.0.0.53\noptions edns0 trust-ad\nsearch abc.internal.cloudapp.net Example.\n"
    case("search domains are read", search_domains(conf) == ["abc.internal.cloudapp.net", "example"])
    case("a later search line wins", search_domains(conf + "search other.test\n") == ["other.test"])
    case("a search domain is taken off",
         unsearched(["x.test", "x.test.abc.internal.cloudapp.net"], ["abc.internal.cloudapp.net"]) == ["x.test"])
    case("only a whole search domain is taken off",
         unsearched(["x.testabc.internal.cloudapp.net"], ["abc.internal.cloudapp.net"])
         == ["x.testabc.internal.cloudapp.net"])

    case("an allow file is read, comments and case dropped",
         read_names("# c\nA.example.  # why\n\nb.example\n") == {"a.example", "b.example"})
    case("a listed name passes", judge(0, [], ["a.example"], [], [], [], {"a.example"}) == [])
    case("a listed name is matched exactly", judge(0, [], ["x.a.example"], [], [], [], {"a.example"}) != [])

    case("the machine's own name is set apart",
         own_name(["ip-10-0-1-2", "example.org"], "ip-10-0-1-2") == (["ip-10-0-1-2"], ["example.org"]))
    case("... by its short form too", own_name(["runner"], "runner.internal.example")[0] == ["runner"])
    case("... and only it", own_name(["ip-10-0-1-3"], "ip-10-0-1-2") == ([], ["ip-10-0-1-3"]))
    cleanup_cases(case)

    # The DNS server answers over a real socket.
    dns = RefusingDNS()
    c = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    c.settimeout(5)
    try:
        c.sendto(q, ("127.0.0.1", dns.port))
        answer = c.recv(4096)
        case("the DNS server refuses over a socket", answer == a)
        case("the DNS server records the name", dns.names() == ["example.com"])
    except OSError as e:
        fails.append(f"the DNS server did not answer: {e}")
    finally:
        c.close()
        dns.sock.close()

    for f in fails:
        print(f"FAIL: {f}")
    print(f"net_guard selftest: {'all cases behave' if not fails else f'{len(fails)} failed'}")
    return 1 if fails else 0


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv == ["selftest"]:
        return selftest()
    if argv == ["probe"]:
        return probe()
    if argv == ["probe-child"]:
        return probe_child()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="what", required=True)
    r = sub.add_parser("run")
    r.add_argument("--expect-dst", action="append", default=[], help="an address a packet must be refused to")
    r.add_argument("--expect-dns", action="append", default=[], help="a name that must be looked up")
    r.add_argument("--allow-dns", action="append", default=[], help="a domain whose lookups are reported, not failed")
    r.add_argument("--allow-dns-file", action="append", default=[],
                   help="a file of names whose lookups are reported, not failed (exact names, # comments)")
    r.add_argument("command", nargs=argparse.REMAINDER)
    args = ap.parse_args(argv)
    if args.command[:1] == ["--"]:
        args.command = args.command[1:]
    if not args.command:
        ap.error("run needs a command after --")
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
