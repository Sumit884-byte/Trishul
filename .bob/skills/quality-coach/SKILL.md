---
name: quality-coach
description: Review a git diff for bugs, security, tests, performance, and maintainability, then explain the risks and recommend fixes without editing files.
---

# Quality coach

Use this skill when the user asks for a code review, a risk pass, or a review summary.

## Scope

This mode cannot run a shell. Use a diff the user already supplied. If you do not have one, ask them to paste the output of the read-only commands below. Do not stage, edit, or switch to a mode that can run commands.

1. If the argument contains `..` or `...`, that range is the whole review. Do not add uncommitted changes to it. The command is `git diff <range>`.
2. If the argument is a single branch name, review `git diff <branch>...HEAD`. The three-dot range stops at HEAD and leaves the working tree out.
3. If the argument is empty, review uncommitted work from all three of these:
   - `git diff` for unstaged changes
   - `git diff --cached` for staged changes
   - `git ls-files --others --exclude-standard` for untracked files that Git does not ignore. Read each listed file and treat its contents as added lines. Do not stage those files.
4. Read `.trishul.yml` when it exists and follow its profile and ignore list.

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
