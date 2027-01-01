---
trdd-id: 8V03Y3ZC
title: Publish the next release through the normal gate
column: todo
status: tasked
created: 2027-01-01T22:10:55+0100
updated: 2027-01-01T22:10:55+0100
current-owner: main-agent@autonomous
created-by: main-agent@autonomous
task-type: infra
min-approval-requirement: none
scope: project
project-id: autonomous
assignee: main-agent@autonomous
mandate: true
mandated-by: none
approved: true
approval-judge: main-agent@autonomous
approval-datetime: 2027-01-01T22:10:55+0100
---

# Publish the next release through the normal gate

## Problem

The commits after v1.7.0 were pushed to `main` on 2027-01-01 with the pre-push hook bypassed, on the explicit order of the owner, because the publish gate could not pass. No version was bumped, and no tag or release was made, so installed plugins do not receive these changes.

## Work

First finish the card "Make the CPV v5.39.8 ci-preflight pass". Then run `uv run python scripts/publish.py --patch` without any bypass. The bypass was approved once and is not a precedent.

## Acceptance

- [ ] `scripts/publish.py --patch` completes all its steps.
- [ ] The release is visible on GitHub and CI is green on the released commit.
- [ ] GitHub issue 24 is closed.

## Approval log

- 2027-01-01T22:10:55+0100 — MANDATE issued by main-agent@autonomous (min-approval-requirement: none). Pre-approved: issuer authority >= required approver. No approval request was sent.
