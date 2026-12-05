---
name: open-pr
description: Commit the intended work, push the branch and open a pull request as the repository owner. Use when a change is verified and ready for review; the `task` skill also uses steps 1 and 2 to commit work before verifying it.
---

# Open a pull request

1. **Stage only the task.** Add files by name. Read the staged diff. If
   nothing changed since the last commit, skip this step and the next.
   *Check:* `git diff --cached --stat` lists nothing unrelated, no secrets,
   no Firefox source (`firefox-src/`, `downloads/`) and no build output.

2. **Commit.** Subject `type: description` (Conventional Commits). Say what
   behaviour changed. No trailer or line crediting an AI tool.
   *Check:* `git log -1 --format=%B` has no such line, and
   `git log <base>..HEAD --format='%an <%ae>'` shows the owner as author of
   every commit. `<base>` is `main` unless the task is stacked on an open
   pull request.

3. **Check the whole branch, not just the last commit.**
   `git fetch origin && git diff --stat origin/<base>...HEAD`, then
   `scripts/check.sh`.
   *Check:* every file listed belongs to the task, and the check ends in
   `check passed`.

4. **Write the description** in a file in your scratch folder, with these
   sections: what and why (the problem and the result); evidence (from the
   `verify` skill: commands and output); Firefox names used, with their
   source locations; what changes for users (connections, defaults); not
   verified, and remaining limitations. Write `Closes #N` for each issue the
   pull request finishes.
   *Check:* every section is filled in, and nothing in it credits a tool.

5. **Push and open it:** `git push -u origin <branch>`, then
   `gh pr create --base <base> --title "<type: description>" --body-file
   <path>`, adding `--draft` if any required verification has not run yet.
   If the task is stacked, name the pull request it is stacked on in the
   description.
   *Check:* it printed the pull request's address, and
   `gh pr view --json author,headRefOid` shows the owner and the branch's
   last commit.

6. **When every check passes, mark a draft ready:** `gh pr ready`. Do not
   merge.
   *Check:* the description states the final results.

## Bringing a pushed branch up to date

Once a branch is pushed, its commits are shared: reviewers and other pull
requests may point at them. Never rebase, amend or squash it, and never
force-push.

1. **Merge `main` in:** `git fetch origin && git merge origin/main` (or the
   base branch, if stacked).
2. **Resolve each conflict keeping both sides' intent.** Read what the other
   change was for (`git log origin/main -- <file>`) before choosing lines.
   Two pull requests that each add a row, a check or a step usually need
   both. Never resolve by taking one side whole unless the other side's
   change is truly gone.
   *Check:* `git diff origin/main...HEAD` shows only your task's changes, and
   `git diff HEAD^1 HEAD` (what the merge brought in) matches what landed on
   `main`.
3. **Run `scripts/check.sh` after resolving,** before committing the merge.
   A clean textual merge can still break a check (two workflows that now
   disagree, a map row for a folder the other side moved).
   *Check:* it ends in `check passed`.
4. **Commit the merge and push** (plain `git push`).

## When a step fails

| Situation | Do this |
|---|---|
| `scripts/check.sh` fails on the attribution check | Remove the line it names. Never weaken the check |
| `gh pr create` says a pull request already exists | Update it: `gh pr edit --body-file <path>` |
| The push is rejected | Fetch and merge, as in "Bringing a pushed branch up to date". Never rebase a pushed branch or force-push |
| `gh pr view` says the pull request has conflicts | Merge `main` in, as in "Bringing a pushed branch up to date" |
| `gh` says it is not logged in | Stop and tell the owner. Never print or copy a credential |
| A check fails | Read the failing step's log, fix the cause, push again |

Never push to `main`, merge, or enable auto-merge unless the owner has said
to.
