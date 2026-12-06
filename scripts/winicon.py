#!/usr/bin/env python3
"""Read and replace the icon of a Windows executable.

    scripts/winicon.py show FILE         print the size and length of each icon image
    scripts/winicon.py selftest          each check rejects the input it should,
                                         and removing any one raise fails the selftest

Firefox's Windows installer starts with a prebuilt 7-Zip self-extractor,
other-licenses/7zstub/firefox/7zSD.Win32.sfx (and 7zSD.ARM64.sfx). Its icon,
the one Explorer and the download list show for the installer, is Firefox's
logo: other-licenses/7zstub/firefox/setup.ico, compiled in by resource.rc.
The self-extractor is a binary checked into Firefox's tree, so no patch can
reach it. Instead scripts/apply-fixups.py calls replace() on it with Glyph's
branding/glyph/firefox.ico, and scripts/ci/check-installer.py reads the
finished installer back with images().

An icon is two kinds of resource. The group (RT_GROUP_ICON, type 14) lists
each image's width, height, bit depth, byte length and resource ID; each
image (RT_ICON, type 3) is the image itself, a BMP without its file header
or, at 256x256, a PNG. Firefox's self-extractor has one group of four
images, 16, 32 and 48 pixels and 256 as PNG, each longer than Glyph's image
of that size. So replace() writes each of Glyph's images where Firefox's
was, makes the bytes it no longer needs zeros, and sets the two lengths that
describe it (the image's resource data entry and its line in the group).
Nothing moves, and no other offset or length in the file changes. An image
Glyph's icon lacks, or one too long for its place, stops it.

Resources are a three-level tree (type, then ID, then language) at the
address the PE optional header's resource data directory gives. The PE
checksum is not updated: Windows checks it only for drivers and DLLs loaded
into critical system processes, not for an application. (The Win32
self-extractor has one, already stale after scripts/winversion.py; the ARM64
one has none.)

Exits 1 on any error.
"""

import os
import struct
import sys

RT_ICON = 3
RT_GROUP_ICON = 14
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


class IconError(Exception):
    pass


def _u16(data, at):
    return struct.unpack_from("<H", data, at)[0]


def _u32(data, at):
    return struct.unpack_from("<I", data, at)[0]


def _sections(data):
    """[(virtual address, raw offset, raw size)] and the resource directory's RVA."""
    if len(data) < 0x40 or data[:2] != b"MZ":
        raise IconError("not a Windows executable (no MZ header)")
    pe = _u32(data, 0x3C)
    if pe + 24 > len(data) or data[pe:pe + 4] != b"PE\0\0":
        raise IconError("no PE header where the MZ header points")
    count = _u16(data, pe + 6)
    opt = pe + 24
    opt_size = _u16(data, pe + 20)
    magic = _u16(data, opt) if opt + 2 <= len(data) else 0
    if magic == 0x10B:
        dirs_at = opt + 96
    elif magic == 0x20B:
        dirs_at = opt + 112
    else:
        raise IconError(f"unknown PE optional header (magic {magic:#x})")
    if dirs_at + 3 * 8 > opt + opt_size or dirs_at + 3 * 8 > len(data) or _u32(data, dirs_at - 4) < 3:
        raise IconError("the PE header has no resource directory entry")
    rsrc_rva = _u32(data, dirs_at + 2 * 8)
    if rsrc_rva == 0:
        raise IconError("the executable has no resources")
    table = opt + opt_size
    if table + 40 * count > len(data):
        raise IconError("the section table runs past the end of the file")
    sections = []
    for i in range(count):
        s = table + 40 * i
        va, raw_size, raw_at = _u32(data, s + 12), _u32(data, s + 16), _u32(data, s + 20)
        if raw_at + raw_size > len(data):
            raise IconError(f"section {i} runs past the end of the file")
        sections.append((va, raw_at, raw_size))
    return sections, rsrc_rva


def _locate(sections, rva, size):
    """(file offset of rva, file offset where its section's data ends)."""
    for va, raw_at, raw_size in sections:
        if va <= rva and rva + size <= va + raw_size:
            return raw_at + rva - va, raw_at + raw_size
    raise IconError(f"address {rva:#x} (+{size}) is not in any section's data")


def _directory(data, at, limit):
    """[(id or None for a name, high-bit flag, offset)] of the directory at at."""
    if at + 16 > limit:
        raise IconError(f"resource directory at {at:#x} runs past the resource section")
    n = _u16(data, at + 12) + _u16(data, at + 14)
    if at + 16 + 8 * n > limit:
        raise IconError(f"resource directory at {at:#x} runs past the resource section")
    out = []
    for k in range(n):
        name, target = _u32(data, at + 16 + 8 * k), _u32(data, at + 20 + 8 * k)
        out.append((None if name & 0x80000000 else name, bool(target & 0x80000000), target & 0x7FFFFFFF))
    return out


def resources(data, wanted=(RT_ICON, RT_GROUP_ICON)):
    """{type: {id: [(data entry offset, data offset, size)]}} for the wanted types.

    One list item per language. Named types and named IDs are skipped.
    """
    sections, rsrc_rva = _sections(data)
    base, limit = _locate(sections, rsrc_rva, 16)
    found = {}
    for type_id, is_dir, rel in _directory(data, base, limit):
        if type_id not in wanted:
            continue
        if not is_dir:
            raise IconError(f"resource type {type_id} is data where a directory belongs")
        for res_id, is_dir2, rel2 in _directory(data, base + rel, limit):
            if res_id is None:
                continue
            if not is_dir2:
                raise IconError(f"resource {type_id}/{res_id} is data where a directory belongs")
            for _lang, is_dir3, rel3 in _directory(data, base + rel2, limit):
                if is_dir3:
                    raise IconError(f"resource {type_id}/{res_id} has a directory where its data belongs")
                entry = base + rel3
                if entry + 16 > limit:
                    raise IconError(f"resource {type_id}/{res_id}'s data entry runs past the resource section")
                rva, size = _u32(data, entry), _u32(data, entry + 4)
                at, _ = _locate(sections, rva, size)
                found.setdefault(type_id, {}).setdefault(res_id, []).append((entry, at, size))
    return found


def _group(data):
    """[(width, height, bpp, line offset, image entry offset, image offset, image size)]."""
    found = resources(data)
    groups = [leaf for leaves in found.get(RT_GROUP_ICON, {}).values() for leaf in leaves]
    if len(groups) != 1:
        raise IconError(f"expected one icon group, found {len(groups)}")
    _, at, size = groups[0]
    if size < 6 or _u16(data, at) != 0 or _u16(data, at + 2) != 1:
        raise IconError("the icon group has no icon header")
    count = _u16(data, at + 4)
    if size != 6 + 14 * count:
        raise IconError(f"the icon group is {size} bytes, not the {6 + 14 * count} its {count} images need")
    icons = found.get(RT_ICON, {})
    out = []
    for k in range(count):
        line = at + 6 + 14 * k
        w, h = data[line] or 256, data[line + 1] or 256
        bpp, icon_id = _u16(data, line + 6), _u16(data, line + 12)
        leaves = icons.get(icon_id, [])
        if len(leaves) != 1:
            raise IconError(f"the group's {w}x{h} image (ID {icon_id}) has {len(leaves)} icon resources, not one")
        if _u32(data, line + 8) != leaves[0][2]:
            raise IconError(f"the group says its {w}x{h} image is {_u32(data, line + 8)} bytes; the image is {leaves[0][2]}")
        out.append((w, h, bpp, line) + leaves[0])
    return out


def images(data):
    """[(width, height, bpp, image bytes)] of the executable's icon, in group order."""
    return [(w, h, bpp, data[at:at + size]) for w, h, bpp, _, _, at, size in _group(data)]


def _image_shape(blob):
    """(width, height, bpp) an image says it is; bpp None for a PNG, which says no bit depth."""
    if blob[:8] == PNG_SIGNATURE and len(blob) >= 24:
        w, h = struct.unpack_from(">II", blob, 16)
        return w, h, None
    if len(blob) >= 40 and _u32(blob, 0) == 40:
        w, h2, _, bpp = struct.unpack_from("<iiHH", blob, 4)
        return w, h2 // 2, bpp
    raise IconError("an image in the .ico file is neither a PNG nor a BMP")


def read_ico(ico):
    """{(width, height, bpp): image bytes} of an .ico file."""
    if len(ico) < 6 or _u16(ico, 0) != 0 or _u16(ico, 2) != 1:
        raise IconError("not an .ico file")
    count = _u16(ico, 4)
    if 6 + 16 * count > len(ico):
        raise IconError("the .ico file's directory runs past its end")
    out = {}
    for k in range(count):
        e = 6 + 16 * k
        w, h, bpp = ico[e] or 256, ico[e + 1] or 256, _u16(ico, e + 6)
        size, at = _u32(ico, e + 8), _u32(ico, e + 12)
        if at + size > len(ico):
            raise IconError(f"the .ico file's {w}x{h} image runs past its end")
        blob = ico[at:at + size]
        sw, sh, sbpp = _image_shape(blob)
        if (sw, sh) != (w, h) or sbpp not in (None, bpp):
            raise IconError(f"the .ico file lists a {w}x{h} {bpp}-bit image that is {sw}x{sh} {sbpp}-bit")
        if (w, h, bpp) in out:
            raise IconError(f"the .ico file has two {w}x{h} {bpp}-bit images")
        out[(w, h, bpp)] = blob
    return out


def replace(data, ico):
    """data with each icon image replaced in place by the .ico file's image of that size and depth."""
    new = read_ico(ico)
    out = bytearray(data)
    for w, h, bpp, line, entry, at, size in _group(data):
        blob = new.get((w, h, bpp))
        if blob is None:
            raise IconError(f"the .ico file has no {w}x{h} {bpp}-bit image")
        if len(blob) > size:
            raise IconError(f"the .ico file's {w}x{h} image is {len(blob)} bytes; its place holds {size}")
        out[at:at + size] = blob + bytes(size - len(blob))
        struct.pack_into("<I", out, entry + 4, len(blob))
        struct.pack_into("<I", out, line + 8, len(blob))
    return bytes(out)


# ---- Selftest: a small executable built here, round trips and every error. ----

def _bmp(w, h, bpp=32, fill=b"\x11"):
    header = struct.pack("<IiiHHIIiiII", 40, w, 2 * h, 1, bpp, 0, 0, 0, 0, 0, 0)
    mask = ((w + 31) // 32) * 4 * h
    return header + fill * (w * h * bpp // 8) + bytes(mask)


def _png(w, h, extra=b"\x22" * 40):
    return PNG_SIGNATURE + struct.pack(">I", 13) + b"IHDR" + struct.pack(">II", w, h) + b"\x08\x06\0\0\0" + extra


def build_ico(images_):
    """An .ico file from [(width, height, bpp, bytes)]."""
    head = struct.pack("<HHH", 0, 1, len(images_))
    at = 6 + 16 * len(images_)
    entries, blobs = b"", b""
    for w, h, bpp, blob in images_:
        entries += struct.pack("<BBBBHHII", w % 256, h % 256, 0, 0, 1, bpp, len(blob), at + len(blobs))
        blobs += blob
    return head + entries + blobs


def _group_blob(images_, ids):
    out = struct.pack("<HHH", 0, 1, len(images_))
    for (w, h, bpp, blob), icon_id in zip(images_, ids):
        out += struct.pack("<BBBBHHIH", w % 256, h % 256, 0, 0, 1, bpp, len(blob), icon_id)
    return out


def _rsrc(tree, rva):
    """A resource section: tree is {type: {id: {language: bytes}}}, all IDs."""
    types = sorted(tree)
    off = 16 + 8 * len(types)
    type_at, name_at, entry_at, blob_at = {}, {}, {}, {}
    for t in types:
        type_at[t] = off
        off += 16 + 8 * len(tree[t])
    for t in types:
        for n in sorted(tree[t]):
            name_at[t, n] = off
            off += 16 + 8 * len(tree[t][n])
    for t in types:
        for n in sorted(tree[t]):
            for lang in sorted(tree[t][n]):
                entry_at[t, n, lang] = off
                off += 16
    for t in types:
        for n in sorted(tree[t]):
            for lang in sorted(tree[t][n]):
                off = (off + 7) & ~7
                blob_at[t, n, lang] = off
                off += len(tree[t][n][lang])
    out = bytearray(off)

    def directory(at, children):
        struct.pack_into("<IIHHHH", out, at, 0, 0, 0, 0, 0, len(children))
        for k, (key, target) in enumerate(children):
            struct.pack_into("<II", out, at + 16 + 8 * k, key, target)

    directory(0, [(t, 0x80000000 | type_at[t]) for t in types])
    for t in types:
        directory(type_at[t], [(n, 0x80000000 | name_at[t, n]) for n in sorted(tree[t])])
        for n in sorted(tree[t]):
            directory(name_at[t, n], [(lang, entry_at[t, n, lang]) for lang in sorted(tree[t][n])])
            for lang in sorted(tree[t][n]):
                blob = tree[t][n][lang]
                struct.pack_into("<IIII", out, entry_at[t, n, lang], rva + blob_at[t, n, lang], len(blob), 0, 0)
                out[blob_at[t, n, lang]:blob_at[t, n, lang] + len(blob)] = blob
    return bytes(out)


def build_exe(tree, magic=0x10B, rva=0x1000):
    """A PE file with one section, .rsrc, holding tree (see _rsrc)."""
    rsrc = _rsrc(tree, rva)
    raw_size = (len(rsrc) + 0x1FF) & ~0x1FF
    dirs = 96 if magic == 0x10B else 112
    opt = bytearray(dirs + 16 * 8)
    struct.pack_into("<H", opt, 0, magic)
    struct.pack_into("<I", opt, dirs - 4, 16)
    struct.pack_into("<II", opt, dirs + 16, rva, len(rsrc))
    coff = struct.pack("<HHIIIHH", 0x14C, 1, 0, 0, 0, len(opt), 0x102)
    section = b".rsrc\0\0\0" + struct.pack("<IIIIIIHHI", len(rsrc), rva, raw_size, 0x200, 0, 0, 0, 0, 0x40000040)
    dos = bytearray(0x40)
    dos[:2] = b"MZ"
    struct.pack_into("<I", dos, 0x3C, 0x40)
    head = bytes(dos) + b"PE\0\0" + coff + bytes(opt) + section
    return head + bytes(0x200 - len(head)) + rsrc + bytes(raw_size - len(rsrc))


# Shaped like Firefox's self-extractor: four images, each longer than Glyph's.
FIREFOX_IMAGES = [(16, 16, 32, _bmp(16, 16, fill=b"\x33") + b"\x33" * 256),
                  (32, 32, 32, _bmp(32, 32, fill=b"\x33") + b"\x33" * 1024),
                  (48, 48, 32, _bmp(48, 48, fill=b"\x33") + b"\x33" * 2304),
                  (256, 256, 32, _png(256, 256, b"\x33" * 400))]
GLYPH_IMAGES = [(16, 16, 32, _bmp(16, 16)), (20, 20, 32, _bmp(20, 20)), (32, 32, 32, _bmp(32, 32)),
                (48, 48, 32, _bmp(48, 48)), (256, 256, 32, _png(256, 256))]


def stock_tree(firefox=FIREFOX_IMAGES, ids=(1, 2, 3, 4), group=None, extra=None):
    tree = {RT_ICON: {i: {1033: img[3]} for i, img in zip(ids, firefox)},
            RT_GROUP_ICON: {1: {1033: group if group is not None else _group_blob(firefox, ids)}},
            16: {1: {1033: b"\0" * 60}}}
    for (t, n, lang), blob in (extra or {}).items():
        tree.setdefault(t, {}).setdefault(n, {})[lang] = blob
    return tree


def _expect_error(name, fn, text, failures):
    try:
        fn()
    except IconError as e:
        if text not in str(e):
            failures.append(f"{name}: error {str(e)!r} does not say {text!r}")
        return
    except Exception as e:
        failures.append(f"{name}: raised {e!r}, not IconError")
        return
    failures.append(f"{name}: accepted")


def _round_trip(tag, magic, failures):
    exe = build_exe(stock_tree(), magic=magic)
    ico = build_ico(GLYPH_IMAGES)
    out = replace(exe, ico)
    want = [(w, h, bpp, blob) for w, h, bpp, blob in GLYPH_IMAGES if (w, h) != (20, 20)]
    if len(out) != len(exe):
        failures.append(f"{tag}: the file changed length")
    if images(out) != want:
        failures.append(f"{tag}: images read back are not Glyph's")
    for (_, _, _, old), (w, h, bpp, line, entry, at, size) in zip(FIREFOX_IMAGES, _group(out)):
        if out[at + size:at + len(old)] != bytes(len(old) - size):
            failures.append(f"{tag}: bytes after the {w}x{h} image are not zeros")
        if _u32(out, entry + 4) != size or _u32(out, line + 8) != size:
            failures.append(f"{tag}: the {w}x{h} image's lengths were not both set")
    if replace(out, ico) != out:
        failures.append(f"{tag}: a second replace changed the file")
    changed = [i for i in range(len(exe)) if exe[i] != out[i]]
    places = [(at, at + len(old)) for (_, _, _, old), (_, _, _, _, _, at, _) in zip(FIREFOX_IMAGES, _group(exe))]
    places += [(entry + 4, entry + 8) for _, _, _, _, entry, _, _ in _group(exe)]
    places += [(line + 8, line + 12) for _, _, _, line, _, _, _ in _group(exe)]
    if any(not any(a <= i < b for a, b in places) for i in changed):
        failures.append(f"{tag}: bytes outside the images and their lengths changed")


def selftest():
    failures = []
    _round_trip("PE32", 0x10B, failures)
    _round_trip("PE32+", 0x20B, failures)

    stock = build_exe(stock_tree())
    ico = build_ico(GLYPH_IMAGES)
    pe = _u32(stock, 0x3C)
    opt = pe + 24
    table = opt + _u16(stock, pe + 20)

    def patched(at, fmt, *values, data=stock):
        out = bytearray(data)
        struct.pack_into(fmt, out, at, *values)
        return bytes(out)

    def rsrc_at(data=stock):
        return _locate(_sections(data)[0], _sections(data)[1], 16)[0]

    cases = [
        ("no MZ", lambda: images(b"ZM" + stock[2:]), "no MZ header"),
        ("short file", lambda: images(b"MZ"), "no MZ header"),
        ("no PE", lambda: images(patched(0x3C, "<I", 0x10)), "no PE header"),
        ("PE pointer past end", lambda: images(patched(0x3C, "<I", len(stock))), "no PE header"),
        ("unknown magic", lambda: images(patched(opt, "<H", 0x107)), "unknown PE optional header"),
        ("two directories only", lambda: images(patched(opt + 92, "<I", 2)), "no resource directory entry"),
        ("short optional header", lambda: images(patched(pe + 20, "<H", 96)), "no resource directory entry"),
        ("file ends in optional header", lambda: images(stock[:opt + 100]), "no resource directory entry"),
        ("no resources", lambda: images(patched(opt + 96 + 16, "<I", 0)), "has no resources"),
        ("section table past end", lambda: images(patched(pe + 6, "<H", 0xFFFF)), "section table runs past"),
        ("section past end", lambda: images(patched(table + 16, "<I", len(stock))), "section 0 runs past"),
        ("resources outside sections", lambda: images(patched(opt + 96 + 16, "<I", 0x9000)), "not in any section"),
        ("root directory too long", lambda: images(patched(rsrc_at() + 14, "<H", 9000)), "runs past the resource section"),
        ("root directory past section", lambda: images(stock[:rsrc_at() + 8]), "runs past the end of the file"),
        ("type is data", lambda: images(patched(rsrc_at() + 20, "<I", _u32(stock, rsrc_at() + 20) & 0x7FFFFFFF)), "type 3 is data"),
        ("type directory at section end", lambda: images(patched(rsrc_at() + 20, "<I", 0x80000000 | (_sections(stock)[0][0][2] - 4))), "runs past the resource section"),
        ("ID is data", lambda: images(_flip_id_entry(stock)), "is data where a directory belongs"),
        ("language is a directory", lambda: images(_flip_language_entry(stock)), "has a directory where its data belongs"),
        ("data entry past section", lambda: images(_data_entry_past(stock)), "data entry runs past"),
        ("no group", lambda: images(build_exe({RT_ICON: {1: {1033: _bmp(16, 16)}}})), "found 0"),
        ("two groups", lambda: images(build_exe(stock_tree(extra={(RT_GROUP_ICON, 2, 1033): _group_blob(FIREFOX_IMAGES, (1, 2, 3, 4))}))), "found 2"),
        ("group header", lambda: images(build_exe(stock_tree(group=b"\0\0\2\0" + _group_blob(FIREFOX_IMAGES, (1, 2, 3, 4))[4:]))), "no icon header"),
        ("group too short", lambda: images(build_exe(stock_tree(group=b"\0\0\1\0"))), "no icon header"),
        ("group count", lambda: images(build_exe(stock_tree(group=_group_blob(FIREFOX_IMAGES, (1, 2, 3, 4)) + b"\0" * 14))), "not the 62"),
        ("image missing", lambda: images(build_exe(stock_tree(group=_group_blob(FIREFOX_IMAGES, (1, 2, 3, 9))))), "has 0 icon resources"),
        ("group length disagrees", lambda: images(build_exe(stock_tree(group=_group_blob(FIREFOX_IMAGES[:3] + [(256, 256, 32, b"x")], (1, 2, 3, 4))))), "the image is"),
        ("image in two languages", lambda: images(build_exe(stock_tree(extra={(RT_ICON, 4, 1031): b"x"}))), "has 2 icon resources"),
        ("not an ico", lambda: read_ico(b"\0\0\2\0\1\0"), "not an .ico file"),
        ("short ico", lambda: read_ico(b"\0\0"), "not an .ico file"),
        ("ico directory past end", lambda: read_ico(build_ico(GLYPH_IMAGES)[:40]), "directory runs past"),
        ("ico image past end", lambda: read_ico(build_ico(GLYPH_IMAGES)[:-1]), "image runs past"),
        ("ico image not an image", lambda: read_ico(build_ico([(16, 16, 32, b"\0" * 64)])), "neither a PNG nor a BMP"),
        ("ico size mislabelled", lambda: read_ico(build_ico([(16, 16, 32, _bmp(32, 32))])), "that is 32x32"),
        ("ico depth mislabelled", lambda: read_ico(build_ico([(16, 16, 32, _bmp(16, 16, bpp=8))])), "8-bit"),
        ("ico twice the same size", lambda: read_ico(build_ico([(16, 16, 32, _bmp(16, 16))] * 2)), "two 16x16"),
        ("ico lacks a size", lambda: replace(stock, build_ico([g for g in GLYPH_IMAGES if g[0] != 48])), "no 48x48"),
        ("ico image too long", lambda: replace(stock, build_ico([(16, 16, 32, _bmp(16, 16) + b"\0" * 999)] + GLYPH_IMAGES[1:])), "its place holds"),
    ]
    for name, fn, text in cases:
        _expect_error(name, fn, text, failures)
    return failures, 2 + len(cases)


def _dir_entry(data, rel_dir, type_or_id, base):
    """File offset of the entry naming type_or_id in the directory at base + rel_dir."""
    n = _u16(data, base + rel_dir + 14)
    for k in range(n):
        at = base + rel_dir + 16 + 8 * k
        if _u32(data, at) == type_or_id:
            return at
    raise AssertionError(f"selftest: no entry {type_or_id}")


def _flip_id_entry(data):
    sections, rva = _sections(data)
    base, _ = _locate(sections, rva, 16)
    t = _dir_entry(data, 0, RT_ICON, base)
    n = _dir_entry(data, _u32(data, t + 4) & 0x7FFFFFFF, 1, base)
    out = bytearray(data)
    struct.pack_into("<I", out, n + 4, _u32(data, n + 4) & 0x7FFFFFFF)
    return bytes(out)


def _language_entry(data):
    sections, rva = _sections(data)
    base, _ = _locate(sections, rva, 16)
    t = _dir_entry(data, 0, RT_ICON, base)
    n = _dir_entry(data, _u32(data, t + 4) & 0x7FFFFFFF, 1, base)
    return _dir_entry(data, _u32(data, n + 4) & 0x7FFFFFFF, 1033, base), base


def _flip_language_entry(data):
    lang, _ = _language_entry(data)
    out = bytearray(data)
    struct.pack_into("<I", out, lang + 4, _u32(data, lang + 4) | 0x80000000)
    return bytes(out)


def _data_entry_past(data):
    lang, base = _language_entry(data)
    _, limit = _locate(*_sections(data), 16)
    out = bytearray(data)
    struct.pack_into("<I", out, lang + 4, limit - base - 8)
    return bytes(out)


def main():
    if len(sys.argv) == 2 and sys.argv[1] == "selftest":
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import winversion
        failures, n = selftest()
        if not failures:
            failures, removed = winversion.guard_mutations(__file__, "IconError")
        for f in failures:
            print(f)
        if not failures:
            print(f"selftest: all {n} cases behave, and removing any of the {removed} raises fails one")
        sys.exit(1 if failures else 0)
    if len(sys.argv) == 3 and sys.argv[1] == "show":
        with open(sys.argv[2], "rb") as f:
            data = f.read()
        try:
            for w, h, bpp, blob in images(data):
                kind = "PNG" if blob[:8] == PNG_SIGNATURE else "BMP"
                print(f"{w}x{h} {bpp}-bit {kind}, {len(blob)} bytes")
        except IconError as e:
            sys.stderr.write(f"winicon.py: {sys.argv[2]}: {e}\n")
            sys.exit(1)
        return
    sys.stderr.write(__doc__.split("\n\n")[1] + "\n")
    sys.exit(2)


if __name__ == "__main__":
    main()
