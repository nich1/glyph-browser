---
name: verify
description: Prove a change works and collect the evidence a pull request needs. Use before opening or updating any pull request.
---

# Prove a change

"It should work" is not evidence. Evidence is a command and what it printed.

1. **Show the proof fails without the change.** Run the command that proves
   the task (a check in `scripts/check.sh`, a script, a `grep` in the Firefox
   source, a patch applying) against the repository as it was, or against a
   scratch copy with the change undone or corrupted. Never break the working
   tree.
   *Check:* the failure is the one the change is meant to fix, not a typo or
   a missing tool.
   **If the change adds or changes a check** (in `scripts/check.sh`, a
   script, or CI), also feed it input it should reject but might not parse:
   a format variant (spacing, missing or extra column, indentation), an empty
   field, a value decorated with backticks. A check that skips what it cannot
   parse passes everything it cannot read. Where the check is a script, add
   those inputs as a selftest, as `scripts/ledger.py selftest` does.
   *Check:* each malformed input fails with the message for its own rule.
   **If the change adds a selftest or unit test**, delete each line it is
   meant to guard, one at a time, in a scratch copy, and run it again: every
   deletion must fail it. A case that only waits for a timeout also asserts
   how long it took, or deleting the early exit still passes. Wiring between
   parts (a hook, a callback name, a stored field) counts as a guarded line.
   *Check:* the description lists each deletion and the failure it caused,
   or names what no test covers (#33, #45).

2. **Show it passes with the change.**
   *Check:* the same command, now passing.

3. **Check every Firefox name.** For each preference, policy, build option or
   Firefox path the change uses, find it in the source at the version in
   `version`: in a fetched copy (`scripts/fetch.sh` run in a scratch copy of
   the repository) or at `https://searchfox.org/firefox-release` or
   `https://hg.mozilla.org`. Note the file and line, and the type and
   default for a preference.
   *Check:* every name has a source location at the pinned version, and you
   confirmed the version of what you read.

4. **Run everything.** `scripts/check.sh > <scratch>/check.txt 2>&1; echo $?`.
   *Check:* the exit code is 0 and the last line is `check passed`. Read
   every `SKIP` line: a skipped check did not pass, so name it in the
   evidence.

5. **List what the change does to users.** New or changed network
   connections, preference defaults, policies, removed features, patches
   to Firefox code.
   *Check:* you counted from the diff (`git diff <base>...HEAD`), not from
   memory, and each connection is allowed by `docs/DECISIONS.md`.

6. **Run the self-check below** on your own diff, before you push. Each item
   is a mistake a verifier has caught more than once; a fix after the push
   costs another CI build of an hour or more.
   *Check:* every item that applies has a line in the evidence: what you
   ran or read, and what it showed.

7. **Write the evidence section.** Commands and output for steps 1 to 4, the
   list from step 5, and a plain statement of anything not run, such as the
   CI build if the change touches the build.
   *Check:* someone who has not seen the session could repeat each command.

8. **After the pull request is open, wait for its checks:**
   `gh pr checks <number> --watch`. Do not check repeatedly by hand. The
   Linux build takes about 80 minutes.
   *Check:* every check has a result. For a failure, you have read the
   failing step's log (`gh run view <run-id> --log-failed`).

## Self-check before pushing

`scripts/check.sh` and the workflow linters in `checks.yml` (actionlint,
zizmor) catch some of these; the rest only you can check.

- **Fork and pull-request trust in workflows.** A workflow that runs on
  `workflow_run`, `pull_request_target` or with a write token must never run
  or download a pull request's code or artifact (it may come from a fork):
  filter on the event (`!= 'pull_request'`, or `== 'push'`) and the branch, as
  `compat.yml` does. A
  value from the event (a branch name, a title, an input, a step output)
  reaches `run:` only through `env:`, never as `${{ }}` inside the script.
  Checkout sets `persist-credentials: false`.
- **Platform paths.** macOS: the app is `<Name>.app`, the executable is in
  `Contents/MacOS/`, Glyph's files (`glyph.cfg`, `distribution/`) in
  `Contents/Resources/` (`scripts/apply.d/60-settings.sh`). Windows: executables
  end in `.exe`, the package zip holds a `glyph/` folder with `glyph.exe`,
  and the installer is `glyph-*.win64.installer.exe` beside it
  (`build-windows.yml`, smoke test). Linux: files sit in the package's top
  folder beside the executable. Name the file in the Firefox source or the
  CI log that shows the layout you assume, for each platform you touch.
- **A glob matches exactly one file.** A step that picks build output with a
  glob (`ls dist/glyph-*.zip`, `ls -d *.app | head -1`) silently takes the
  wrong file when a second one matches: on Windows, `firefox-*.zip` (now
  `glyph-*.zip`) also matched `firefox-*.win64.xpt_artifacts.zip`. Use
  `scripts/ci/one-file.sh '<glob>'`, which prints the one match or fails
  listing them all, or count the matches yourself and fail unless one.
- **Bash 3.2 and BSD tools** for anything macOS CI runs (its `/bin/bash` is
  3.2): no `mapfile`, `${var,,}`, `declare -A` or `&>>`; an empty array under
  `set -u` is an error (`"${a[@]}"` with `a=()`). BSD tools differ from GNU:
  `sed -i` needs a suffix argument (`sed -i ''`), `grep -P` does not exist,
  and there is no `timeout` (`build-macos.yml` uses `perl -e 'alarm ...'`).
  Hash with `sha256sum` falling back to `shasum -a 256`, as
  `scripts/apply.sh` does.
  Test with `docker run --rm -v "$PWD:/w" bash:3.2 bash /w/<script>` if you
  can.
- **Say what the build does, not what was decided.** DECISIONS.md says what
  Glyph will do; a user-facing sentence about what Glyph does now is checked
  against the build: `settings/`, `patches/`, `build/mozconfig`, and the
  rows of `docs/DEFAULTS.md` that are not done yet. Anything not built yet is
  written as planned (#46, #51).
- **An absolute needs a search for exceptions.** Before writing "nothing",
  "never", "no ... at all" or "every", search for the other code paths that
  could make it false (a second check, a platform-specific path, a separate
  permission) and name what you searched. Otherwise write what you checked,
  not an absolute (#51, #54).
- **A pref is a record on disk.** A value Glyph keeps in a pref, even
  briefly, is saved to the profile's `prefs.js`: Firefox queues a save 500 ms
  after any pref change (`modules/libpref/Preferences.cpp:4055-4067`). Never
  write that such a value is "not stored" or "never recorded"; say where it
  is written and until when it is cleared (#67, #77).
- **"Everywhere" means every spelling.** When a change replaces a name or a
  value everywhere, search for the old one case-insensitively and in each
  form it takes (`#ff9565`, `#FF9565`, `rgb(255, 149, 101)`, a token name),
  in sources and in their built copies (`.scss` and `.css`, `.jsx` and the
  bundle), and list the searches in the pull request (#34, #36, #65).
- **Grep the docs for what you changed.** When a change settles a path, file
  name, exit code or procedure that a document already describes (a spike, a
  README, a design), `git grep` `docs/` and the READMEs for the old wording
  and update every hit in the same pull request (#33, #50, #55). The same
  goes for what a change makes untrue: a patch's header, a comment or a test
  saying something is "not yet" done or "no UI yet" (`git grep -n "yet"
  patches/ tests/ docs/`) (#78).
  After editing a bullet, read the whole bullet back: a pointer such as
  "the next line" must still point at what it names (#122).
- **A change follows every decision about it, including later ones.** Read
  the `docs/DECISIONS.md` lines the change touches as they are on `main`
  today, not as the design quoted them, and check the code you build on
  against them too: a merged module can predate a decision (#78).
- **Locks and policies, before and after the user's choice.** For a control
  that writes a pref, say what happens when that pref, or one it depends on,
  is locked or set by a policy: while the feature is off, and after the user
  has turned it on. Test each with the lock or the policy really in place
  (a runtime test can lock a pref, or rewrite `distribution/policies.json`
  and send `EnterprisePolicies:Restart`), and delete the guard to see the
  test fail (#78). A locked pref reads its default, not its user value
  (`Preferences.cpp:1290`), and setting a user value equal to the default
  clears it instead (`Preferences.cpp:940-947`): code that compares or
  restores user values must read behind the lock, and the test must lock the pref at a value other
  than the one the code wrote. Read the control's text in each of those
  states too (#78).
- **New UI is checked as assistive technology and the keyboard reach it.**
  A runtime test reads each new control's accessible name and description
  through `nsIAccessibilityService`, not the element's `.label`, and reaches
  and operates it with the keyboard (`nsITextInputProcessor`). A control's
  disabled reason is in its own description, and something focusable sits
  beside it (#78).
- **Every number and claim in a document has a source.** A duration, size,
  count or "this works" names the file, command or CI run id (with its URL or
  `gh run view <id>`) it came from. If you did not measure it, say so.
  A conclusion drawn from measurements gives its sample count, and names
  every run that disagrees with it. One sample "suggests"; it does not show
  (#109).
- **A reason is a claim too.** A sentence that says why Firefox does or
  skips something ("Glyph shows neither: X is locked off") cites the line
  where that condition decides it, in the function that decides, not the
  setting's name. Read that function to its first `if`. For each "because",
  "so" or explaining colon in your diff, name the line; a reason you cannot
  point to is removed (#24, #33, #38, #45). When the deciding `if` has
  several branches (`A && !B || C`), the sentence covers every branch, not
  the one the change met first (#78).
  This covers comments in workflows and scripts too, and a number carried
  over from an older file: re-measure it or cite where it came from (#4, #51).
- **A line citation points at the line that does it.** Open each `file:line`
  you cite and check it is the line doing what your sentence says: the read,
  not the constant's definition; the call, not the import (#20, #50).
- **Every guard in a script is shown to matter.** For a script with a
  selftest, delete or weaken each line that refuses, checks or cleans up, one
  at a time, and run the selftest after each. List in the pull request every
  line whose removal the selftest did not catch, with why it is untested;
  "the selftest passes" alone is not evidence (#66, #71, #76, #79).
- **A changed value is checked at every reader.** When a change alters what a
  value looks like or means (a version's form, a channel, a pref's type),
  search for every place that reads it, in Glyph and in Firefox, on every
  platform, and say in the pull request what each reader does with the new
  form (#68, #79).
- **A test fails on stock Firefox.** A check that cannot fail proves nothing:
  run it against an unpatched build or a corrupted copy and show the failure
  (step 1 above). Grepping for a string your own change writes is not a test
  of the behaviour.
  An allow rule is a branch too: show that an allowed host is still judged
  when it is reached, not passed because nothing was seen (#122).
- **A check does not inherit what it judges.** A runtime check built on a
  shared harness (`newtab_network_check.py`'s `proxy_prefs`, a profile's
  prefs, a mocked module) leaves out every harness setting that touches the
  behaviour under test, and fails if the profile it starts sets one;
  otherwise the harness, not the build, decides the result. List the
  harness's settings and say for each why it cannot change the answer (#120).
- **A runtime result names what it ran.** Build the browser, or the files
  swapped into one, from the committed patches applied fresh to the pinned
  source, never from files edited by hand. Give each runtime result with the
  commit hash and the sha256 of every patch file it was built from.
- **A Firefox component Glyph starts shipping is audited first.** Before a
  change ships a part of Firefox that Glyph did not ship before (the
  installer, the uninstaller, a helper program), grep all of its source for
  network calls (`http`, `https://`, `/http`, `Post`, `Get`, `ExecShell`,
  `URL`, the plugin or API that sends) and for Firefox's own names and keys
  (`Firefox`, `Mozilla\Firefox`). List each hit in the description as removed,
  allowed by `docs/DECISIONS.md`, or left with an issue. The installer was
  shipped with an install ping and a key under Firefox's name (#34).
- **Startup order is read in the code, not assumed.** When a change depends
  on one startup step running before another (two modules' `init`, a
  database being ready, a theme installed), name the line that orders
  them. Listeners of one category run sorted by entry name, not in
  manifest order (`xpcom/components/nsCategoryManager.cpp:199-214`, called
  from `BrowserUtils.callModulesFromCategory`), and `final-ui-startup` work
  can come after what a new profile shows first. The runtime test checks
  the case that only the right order passes, counting what started rather
  than waiting for it to finish (#44, #110).
- **Every fetch a Firefox component can make is listed.** A design or change
  that runs a Firefox component (a page such as about:welcome, a module such
  as the DoH heuristics, a service) follows its code path, constructors and
  imports included, and lists every Remote Settings collection
  (`RemoteSettings("…")`, `.get()` with no local dump pulls from the server),
  addons.mozilla.org request and other network fetch it can reach, with the
  pref that gates each. Check each one against `docs/DECISIONS.md`
  "Background connections": allowed, turned off by the change, or raised with
  the owner. A constructor that warms a cache and a lazy import that starts a
  module both count (#38, #67).
- **Generated files are read back from the build.** A file the change writes
  for the build to pick up (a manifest, a pref file, a resource) is checked
  in the built package or binary by a CI step, not only in `firefox-src/`:
  `build-windows.yml` greps `glyph.exe` for its manifest. Wiring that no test
  reads can break silently (#33, #34).
- **No conflict with other open pull requests.** For each one
  (`gh pr list`), after `git fetch origin`:
  `git merge-tree --write-tree --name-only HEAD origin/<their-branch>`
  (git 2.38 or later). Exit status 1 and a `CONFLICT` line mean the two
  cannot both merge as they are; read the file it names. Also run
  `scripts/check.sh` on a scratch merge of your branch and theirs when either
  touches `scripts/check.sh` or `.github/`. Say in the description which pull
  requests touch the same files and which must merge first. A new patch's
  number (`patches/<area>/NNN-*.patch`) is one no open pull request's new
  patch in the same folder uses: two patches with one number apply in an
  order nobody chose (#78).

## When a step fails

| Situation | Do this |
|---|---|
| The proof passes without the change | It proves nothing. Write a sharper one |
| A check prints `SKIP` (no Python, no PyYAML, no gpg) | Install the tool if you can (`pip install pyyaml`), or say in the evidence which check did not run locally. CI runs it with the tools installed |
| A Firefox name is not in the pinned source | It is wrong, even if it worked in an older release. Stop and report it |
| `scripts/fetch.sh` fails its signature check | Do not use the download. Report the output; never skip the check |
| A check fails only on CI | Read that job's log for the failing step. Do not rerun and hope |
| The Linux build fails for lack of disk or memory | Read the "Memory diagnostics" step. Do not rerun it unchanged |
| A check passes sometimes | Treat it as a bug. Find the cause or remove the check |
