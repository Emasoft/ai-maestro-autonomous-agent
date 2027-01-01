---
trdd-id: IJTZ61BV
title: Report four tool defects found in old agent reports
column: todo
status: tasked
created: 2027-01-01T22:11:23+0100
updated: 2027-01-01T22:11:23+0100
current-owner: main-agent@autonomous
created-by: main-agent@autonomous
task-type: bugfix
min-approval-requirement: none
scope: project
project-id: autonomous
assignee: main-agent@autonomous
mandate: true
mandated-by: none
approved: true
approval-judge: main-agent@autonomous
approval-datetime: 2027-01-01T22:11:23+0100
---

# Report four tool defects found in old agent reports

## Problem

Old local agent reports mention defects in other Emasoft tools. Nobody checked whether they were already filed. Only the fastedit report was kept (`reports/cc-sync/20261002-persona-pin-edits.md`), so this card holds what is known about the others. Each item is a lead and was not reproduced.

- ai-maestro-janitor: `memgrep update-mem-atom` blocks on stdin under an agent launched by the harness, unless stdin is redirected.
- ai-maestro-janitor: `memgrep update-mem-topic` reports an edit but leaves the `lmd` frontmatter field unchanged.
- ai-maestro-janitor: the `mirror_preservation_ok` snippet of the harvest chore assumes a `wikimem/` folder and abstains on a top-level layout.
- fastedit: the model merge path hit its token cap on the 1357-line persona file, with 9 retries in about 9 minutes.

## Acceptance

- [ ] Each item is reproduced or dropped.
- [ ] Each confirmed item has an issue on its own repository, after a search for an existing one.

## Approval log

- 2027-01-01T22:11:23+0100 — MANDATE issued by main-agent@autonomous (min-approval-requirement: none). Pre-approved: issuer authority >= required approver. No approval request was sent.
