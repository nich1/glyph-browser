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

6. **Write the evidence section.** Commands and output for steps 1 to 4, the
   list from step 5, and a plain statement of anything not run, such as the
   CI build if the change touches the build.
   *Check:* someone who has not seen the session could repeat each command.

7. **After the pull request is open, wait for its checks:**
   `gh pr checks <number> --watch`. Do not check repeatedly by hand. The
   Linux build takes about 80 minutes.
   *Check:* every check has a result. For a failure, you have read the
   failing step's log (`gh run view <run-id> --log-failed`).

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
