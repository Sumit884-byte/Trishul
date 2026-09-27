# IBM Bob usage report

This report is based only on the three supplied IBM Bob screenshots. Values
shown in the Bob panel are recorded as displayed and may be rounded.

## Aggregate usage

- Bob sessions evidenced: **3**
- Displayed Bobcoin usage: **0.438 + 0.575 + 0.470 = 1.483**
- Repositories reviewed: **3**
- Findings visibly reported: **151** across the two completed-looking result panes (47 for `Sumit884-byte/arka` and 104 for `sushh-05/barrier2action`). This is not a complete total because the `techfocus` screenshot has no final summary.
- Findings visibly resolved by Bob: **0**. The screenshots show review output, not verified fixes.
- Helpful outcome rate in the dashboard: **1 of 3 (33%)**. The second result is incomplete and the third includes a non-zero command exit code, so both are recorded conservatively.

## Session evidence

| Visible account | Target | Bobcoins | Evidence visible |
|---|---|---:|---|
| `Sumit884-byte` | `arka` PR #26 | 0.438 | Successful review; 8 files, +232/-22, 47 medium findings |
| `Sumit884-byte` | `techfocus` | 0.575 | Repository URL and CLI routing investigation; no final summary visible |
| `sushh-05` | `barrier2action` | 0.470 | 18 files, +336/-104, BLOCKED 0/100, 104 findings; 0 high, 101 medium, 3 low; exit code 1 also shown |

## What Bob contributed

The screenshots evidence Bob helping exercise Trishul against GitHub pull
request and repository URLs, inspect CLI routing behavior, and surface
merge-readiness/findings summaries. They do not evidence that Bob itself fixed
the findings. The repository keeps those results separate from Trishul's own
deterministic checks and verified-fix workflow.

## Submission gap

Only two account identities are visible in the supplied screenshots. Complete
`TEAM_MEMBER_MAPPING.md` and add the third teammate's real Bob task-session
summary screenshot and actual usage before claiming three named teammates.
