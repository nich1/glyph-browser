---
name: task
description: Take one issue from the backlog through plan, implementation, independent verification and a pull request. Use when asked to work on an issue or "the next task".
---

# Carry one task to a pull request

Do the steps in order. Do not start a step until the check for the previous
one holds.

1. **Pick up the task.** `gh issue view <number> --comments`. If it has a
   resume note or an open branch, use the `handoff` skill first. Look at the
   open pull requests (`gh pr list`) and stay out of the files one is
   changing.
   *Check:* you can state the task and its "done when" line in one sentence
   each.

2. **Read before planning.** `docs/map.md`, then the entries in
   `docs/DECISIONS.md` the task touches, then the files `docs/PLAN.md` says
   the task's track owns.
   *Check:* you know which files will change, and none belongs to another
   track's open work.

3. **Plan on the issue.** A few lines in a file: approach, the command that
   will prove it, the Firefox preferences or policies it will use, what
   could go wrong, and the base branch if it is not `main`.
   `gh issue comment <number> --body-file <path>`.
   *Check:* the plan needs no product decision and no network connection
   that `docs/DECISIONS.md` does not allow. If it does, stop and bring the
   owner a short explainer with options and a recommendation.

4. **Branch.** From the latest base branch (`main` unless the task is stacked
   on an open pull request), named `type/short-description`.
   *Check:* `git status` shows the new branch and a clean tree.

5. **Implement.** Hand the task to the `implementer` agent with the task
   statement, the "done when" line and the files.
   *Check:* its report shows the proof failing before and passing after,
   what it broke on purpose and what noticed, each Firefox name with the
   file and line in the pinned source where it was found, and
   `scripts/check.sh` ending in `check passed`.

6. **Commit, then verify.** Commit the work on the branch as the `open-pr`
   skill's first two steps say. If the change adds or alters a workflow or a
   script that reaches an outside service, run it for real once before
   verifying: for a workflow, that is this task's own pull request, so push
   and open it as a draft now. Hand the `verifier` agent the task statement,
   the "done when" line and the range `<base>...HEAD` only, never the working
   tree. Only *wrong behaviour* goes back to the implementer; commit its fix
   and verify once more. Never more than two passes.
   *Check:* no wrong behaviour is left, and every other finding is noted for
   the pull request's "Not verified" section.

7. **Document.** If something was added, moved or removed, hand the
   `explainer` agent the change.
   *Check:* `scripts/check.sh` prints `PASS  docs/map.md matches the
   repository` and ends in `check passed`. The map check catches a missing
   top-level folder or a path that no longer exists, not a stale
   description: read the rows the change touches by eye.

8. **Open the pull request.** Use the `open-pr` skill. If step 6 opened a
   draft, do not open another: push the new commits with
   `git push origin HEAD`, then replace the description with
   `gh pr edit --body-file <path>`. If the branch wrote ledger rows before
   the pull request existed (`docs/ledger/<branch with / as ->.md`), rename
   that file to `docs/ledger/<n>.md` and write `#<n>` for `new` in its PR
   column (`docs/ledger.md`, "Where rows go"); the checks fail until you do.
   *Check:* the pull request exists, its head is the branch's last commit,
   and its checks are running.

9. **Follow through.** Use the `verify` skill's waiting step. Fix failures
   the change caused.
   *Check:* every check passes, or the owner has been told exactly which one
   does not and why.

10. **After the merge.** Confirm the issue closed and the checks pass on
    `main` (`gh run list --branch main --limit 5`). Record the *untested or
    unguarded* findings as a comment on the next task's issue.
    *Check:* the issue is closed, the checks pass on `main`, and the next
    task's issue carries those findings.

## When a step fails

| Situation | Do this |
|---|---|
| The "done when" line cannot be met | Stop. Say why on the issue and ask the owner |
| The task needs a product decision | Stop. Bring the owner options and a recommendation. Never edit `docs/DECISIONS.md` |
| A preference or policy does not exist at the pinned version | Stop. Report the name and where you looked. Do not substitute one from memory |
| The verifier and implementer disagree | Reproduce it yourself. A finding you can reproduce stands |
| Wrong behaviour is left after the second pass | Stop. Tell the owner what is wrong and how to reproduce it |
| A finding is *untested or unguarded*, or an *observation* | List it in the pull request. After the merge, record an *untested or unguarded* one on the next task's issue. Do not send the work back for it |
| `scripts/check.sh` fails for a reason unrelated to the task | File a `papercut` issue, then fix it in its own pull request |
| The session must end mid-task | Use the `handoff` skill to leave a resume note |
| A rule or document is wrong or unclear | Use the `papercut` skill |
