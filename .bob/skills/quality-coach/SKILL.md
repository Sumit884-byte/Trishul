---
name: quality-coach
description: Review a git diff for bugs, security, tests, performance, and maintainability, then explain the risks and recommend fixes without editing files.
---

# Quality coach

Use this skill when the user asks for a code review, a risk pass, or a review summary.

## Scope

1. If the user named a branch or range, review `git diff <range>`.
2. If they did not, review uncommitted changes: `git diff` and `git diff --cached`.
3. Read `.trishul.yml` when it exists and follow its profile and ignore list.

## Review

Separate the diff into bug, security, test, performance, and maintainability risks. Skip a category when the diff gives it nothing to check.

For each risk that cites an added line, record:

- severity and category
- file and line
- why it matters in this change
- one recommended fix, as a short replacement or a concrete step

Drop anything that does not cite an added line.

## Summary

End with this structure:

1. What changed, in a few sentences.
2. Findings, highest severity first.
3. Recommended fixes. Do not apply them.
4. What a human should still check, including missing tests when source changed and no test file did.

If nothing qualifies, say the diff has no cited findings and name what you skipped.
