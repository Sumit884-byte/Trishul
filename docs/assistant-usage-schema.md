# Assistant usage import format

The Assistant Impact panel accepts a JSON array or CSV export of coding-assistant task-session summaries. Trishul does not infer or invent credit usage; these values must come from the assistant's task summary or your team's recorded export.

## JSON example

```json
[
  {
    "task": "Repository architecture analysis",
    "member": "sush",
    "repository": "Trishul",
    "credits": 4.5,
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
task,member,repository,credits,helpful,resolved_findings,finding_categories,features,date
Repository architecture analysis,sush,Trishul,4.5,yes,2,"security; test","Agent mode; repository analysis",2026-09-27
```

Required for credit accounting: `credits` (or `coins`). The other fields power the impact breakdown. Multiple repositories and team members can be included in one file.

Optional audit fields such as `evidence` and `outcome_note` should point to
real screenshots or notes. Do not claim that the assistant fixed or resolved a
finding unless the evidence shows a verified change.
