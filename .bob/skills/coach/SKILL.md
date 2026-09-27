---
name: coach
description: Review the current change and write a quality summary
metadata:
  user-invocable: true
  disable-model-invocation: true
  argument-hint: <branch-or-range>
---

Switch to the quality-coach role and follow the quality-coach skill.

Review this scope: $1

When $1 is empty, review uncommitted changes, including non-ignored untracked files, and do not stage them. When $1 contains `..` or `...`, review that range only. When $1 is a branch name, review `<branch>...HEAD` so the working tree stays out of the review.

Reply in chat with a summary: what changed, readiness, and finding counts. List each finding only when the user asks for the detail. Do not post on GitHub. Do not edit files.
