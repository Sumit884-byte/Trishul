# Finding rules

- A finding must name a file and an added line from the diff. If it does not, drop it.
- Review only the change. Do not report issues in unchanged code.
- Use these categories: bug, security, test, performance, maintainability.
- Severity is high, medium, or low. High means the change can fail, leak a secret, or run untrusted input.
- Skip generated files, lockfiles, and paths ignored by `.trishul.yml`.
- When `.trishul.yml` sets `profile: chill`, report only high severity and still mention a missing test in the summary.
- When the profile is `balanced`, keep low-severity notes in the summary and out of the main finding list.
- When the profile is `assertive`, include low-severity notes in the finding list.
- Do not invent a line number, a file, or a test result.
- Do not edit, commit, or push. Do not post a review or comment on GitHub.
- Reply with a summary until the user asks for the detail. A recommended fix stays in that detail until the user asks to apply it.
