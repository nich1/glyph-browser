---
name: papercut
description: Report something in the tooling, rules or documents that got in the way. Use when a document is stale, a rule is unclear or contradictory, or a command fails for a reason unrelated to the task.
---

# File a papercut

A papercut is friction in how work is done, not a bug in Glyph. Working
around one quietly means the next session hits it too.

1. **Check it is not already filed.**
   `gh issue list --label papercut --state open`, and read any whose title
   looks close with `gh issue view <number> --comments`.
   *Check:* no existing issue describes the same thing.

2. **File it:** write the body in a file in your scratch folder, then
   `gh issue create --title "papercut: <text>" --body-file <path> --label
   papercut`. The body says:
   - what you were doing;
   - what got in the way, with the exact command and output or the exact
     sentence that was wrong;
   - what you did to get past it, if anything;
   - the highest rung of the trust ladder a fix would fit (`AGENTS.md`,
     "When something goes wrong").
   *Check:* the issue can be understood without the session it came from.

3. **Carry on with the task.** Do not fix the papercut inside an unrelated
   pull request unless it blocks the task completely.
   *Check:* the task's diff contains only the task.

## When a step fails

| Situation | Do this |
|---|---|
| `gh` says the `papercut` label does not exist | File it without `--label`, keep `papercut:` in the title, and tell the owner the label is missing. Do not create labels |
| You cannot create issues from this session | Put the same text in the pull request's "not verified" section so it is not lost |
| The papercut blocks the task | Fix it first, in its own branch and pull request |
| You were corrected by the owner | That is not a papercut. Record the correction on the trust ladder |
