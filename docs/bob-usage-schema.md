# Bob usage import format

The Bob Impact Dashboard accepts a JSON array or CSV export of IBM Bob task-session summaries. Trishul does not infer or invent Bobcoin usage; these values must come from the Bob task summary or your team’s recorded export.

## JSON example

```json
[
  {
    "task": "Repository architecture analysis",
    "member": "sush",
    "repository": "Trishul",
    "bobcoins": 4.5,
    "helpful": "yes",
    "resolved_findings": 2,
    "finding_categories": "security; test",
    "features": ["Agent mode", "repository analysis"],
    "date": "2026-09-27"
  }
]
```

## CSV columns

```text
task,member,repository,bobcoins,helpful,resolved_findings,finding_categories,features,date
Repository architecture analysis,sush,Trishul,4.5,yes,2,"security; test","Agent mode; repository analysis",2026-09-27
```

Required for credit accounting: `bobcoins` (or `coins`/`credits`). The other fields power the impact breakdown. Multiple repositories and team members can be included in one file.

Optional audit fields such as `evidence` and `outcome_note` should point to
real Bob screenshots or notes. Do not claim that Bob fixed or resolved a
finding unless the evidence shows a verified change.
