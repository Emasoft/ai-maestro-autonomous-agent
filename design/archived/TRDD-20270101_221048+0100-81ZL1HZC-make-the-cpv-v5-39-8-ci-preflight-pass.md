---
trdd-id: 81ZL1HZC
title: Make the CPV v5.39.8 ci-preflight pass
column: complete
status: archived
created: 2027-01-01T22:10:48+0100
updated: 2027-01-01T23:35:42+0100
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
approval-datetime: 2027-01-01T22:10:48+0100
implementation-commits: [14df63c, 27bdcc4, 4a3d388]
---

# Make the CPV v5.39.8 ci-preflight pass

## Problem

Step 5.5 of `scripts/publish.py` runs `ci-preflight` from CPV v5.39.8. It fails on cspell, bandit, shfmt and ruff, so no release can pass the gate. GitHub CI uses the same pin and may also be red. CPV strict validation (step 5) passes with 0 blocking findings, and the secret scan passes.

## What was measured on 2027-01-01

- `cpv-remote-validate standardize <root> --fix`, without `--force-templates`, creates `.ruff.toml`, `.bandit.yml` and `.ubsignore` and adds 64 words to `.cspell.json`. It does not touch `publish.py` or `cliff.toml`, which are declared divergences. In a scratch clone this cleared ruff. These files are not committed yet.
- bandit then reported only B105, B110, B607 and B102. Commit 14df63c already handles B105, all B110 sites and most B607 sites in `scripts/publish.py`.
- cspell still reported over 280 lines, many of them in `CHANGELOG.md`, which git-cliff generates.

## Remaining work

- Run `standardize --fix` and commit the four configuration files.
- Fix the last B607 sites: the curl and git-cliff calls in `scripts/publish.py`, and the git calls in `tests/test_content_invariants.py` and `tests/test_publish_idempotency.py`. `tests/test_changelog_generation.py` searches `publish.py` for the literal `"git-cliff"`, so change that test together with the call.
- B102 is the deliberate `exec` of our own source in `tests/test_bypass_guard.py`. Decide between a scoped `nosec` marker and a rewrite.
- For shfmt, add a `.githooks` section to `.editorconfig` with `indent_size = 4` and `switch_case_indent = true`. This is untested. The hook text comes from `PRE_PUSH_HOOK_TEMPLATE` in `scripts/publish.py`, so do not reformat the hook file alone.
- Make `_warn_skipped` in `scripts/publish.py` name the file or step that was skipped.
- Add the remaining project words to `.cspell.json` and consider excluding `CHANGELOG.md`.

## Acceptance

- [x] `ci-preflight` from CPV v5.39.8 reports FAIL=0.
- [x] The full test suite passes.
- [x] GitHub CI is green on `main`.

## Approval log

- 2027-01-01T22:10:48+0100 — MANDATE issued by main-agent@autonomous (min-approval-requirement: none). Pre-approved: issuer authority >= required approver. No approval request was sent.
- 2027-01-01T23:35:42+0100 — COMPLETE by main-agent@autonomous. ci-preflight clean, tests pass, CI green on v1.7.2.
