---
name: cpv-gate-maintenance
description: "integrity manifest mismatch / an old CPV pin stopped working / what is the current CPV pin (v5.39.8) / how to bump the CPV pin in all four sites / files deleted locally in the CPV integrity check / what replaced the retired cpv-remote-validate lint subcommand / which canonical stages did the 2026-09-29 migration add / publish.py bypass guard rejects SKIP_* and NO_VERIFY env vars, which one is exempt / PUBLISH_SKIP_INSTALL_SMOKE is the sole exemption / PLUGIN_REQUIRE_INSTALL_SMOKE refuses the skip combination / secret scan trufflehog fails the publish / fork-parity probe Linux multiprocessing / marketplace-registration check Gate-6 / --print-gates prints the stage manifest / the local gate passes but CI is red / Broken internal link in CLAUDE.md on a clean checkout / how to validate a clean clone before publishing / install smoke and CI verify never abort"
ocd: 2027-01-01
lmd: 2027-01-01
metadata:
  node_type: memory
  type: reference
  tier: component
publish-globally: false
---

# cpv-gate-maintenance


^ATOM-FX50-ZZJ1 [desc: "2026-09-29 CPV canon migration: pin v5.4.0 to v5.21.1, retired lint subcommand removed, canonical stages 0.75/5.25/5.4/9.5 + post-release 14.5/14.6 added, --print-gates shipped; v1.7.0.", keywords: CPV_pin_v5_21_1 cpv_remote_validate_lint_retired which_canonical_stages_did_the_migration_add bypass_guard_rejects_SKIP_env_vars secret_scan_trufflehog_fails_the_publish fork_parity_probe_linux_multiprocessing marketplace_registration_check_gate_6 post_release_verify_ci_green install_smoke_never_aborts print_gates_prints_stage_manifest publish_py_missing_canonical_stages cpv_canonical_pipeline_stage_gap, type: project, ocd: 2026-09-29, lmd: 2026-09-29]

**2026-09-29 canon migration — CPV pin bumped `@v5.4.0` → `@v5.21.1`** (released
v1.7.0). The read-only currency check
(`reports/cpv-pipeline-check/20260929-pipeline-currency.md`) had measured minor drift:
the pin was 17 minors behind and Step 4's `cpv-remote-validate lint` subcommand had been
RETIRED upstream — it worked only because the old pin held CPV back, so any pin bump
would have broken Step 4. The migration
(`reports/cpv-pipeline-migration/20260929-steps-2-4-implementation.md`) removed the
retired Step 4 lint call entirely — Step 5 `plugin --strict` + Step 5.5 `ci-preflight`
cover its surface at modern CPV — and bumped the pin in the gate sites;
`tests/test_cpv_pin_parity.py` guards the lockstep. The canonical stages the same
migration added are a separate atom (Step 0.75 / 5.25 / 5.4 / 9.5 / 14.5 / 14.6,
`--print-gates`).


^ATOM-3E3J-V45N [desc: "The six canonical stages the 2026-09-29 migration added to publish.py: bypass guard 0.75, secret scan 5.25, fork-parity 5.4, marketplace check 9.5, plus never-abort 14.5/14.6 and --print-gates.", keywords: bypass_guard_step_0_75 secret_scan_step_5_25 fork_parity_probe_step_5_4 marketplace_registration_step_9_5 verify_ci_green_step_14_5 install_smoke_step_14_6 which_canonical_stages_did_the_migration_add print_gates_prints_stage_manifest trufflehog_missing_binary_blocks never_abort_post_release_stages skip_env_var_rejected_before_gates process_pool_fork_shim, type: project, ocd: 2026-09-29, lmd: 2026-09-29]


**The canonical stages the same 2026-09-29 migration added** (verified on the live tree;
see the pin-bump atom above for the migration's source reports):

- **Step 0.75 Bypass guard** (canon stage 1): rejects `SKIP_*` / `PUBLISH_SKIP_*` /
  `NO_VERIFY` env vars before any gate, reusing the script's own
  `forbidden_bypass_env_vars` list plus prefix matching.
- **Step 5.25 Secret scan** (canon stage 6): trufflehog `filesystem` scan of tracked
  files, fail-closed — exit 183 BLOCK, missing binary BLOCK (no skip fallback).
- **Step 5.4 Linux fork-parity probe** (canon stage 7): self-detecting process-pool
  scan, re-runs the suite under a forced-`fork` shim; this repo has no pools → no-op.
- **Step 9.5 Marketplace-registration check** (canon stage 9, Gate-6 parity): Layout A
  verified end-to-end against Emasoft/ai-maestro-plugins.
- **Post-release Step 14.5 verify-CI-green + Step 14.6 install smoke** — NEVER-ABORT
  advisory stages per canon.
- **`--print-gates`** (CHECK-24/CHECK-61): prints the 19+2 stage manifest from
  constants, works from a dirty tree/offline, exits 0.


^ATOM-2ORY-7XMJ [desc: "Bypass-guard exemption design: PUBLISH_SKIP_INSTALL_SMOKE is the sole exemption (else the smoke is dead code); PLUGIN_REQUIRE_INSTALL_SMOKE=1 refuses the skip; test_bypass_guard.py pins both.", keywords: PUBLISH_SKIP_INSTALL_SMOKE_sole_exemption bypass_guard_exemption_design PLUGIN_REQUIRE_INSTALL_SMOKE_refuses_combination which_env_var_is_exempt_from_bypass_guard why_bypass_guard_does_not_block_install_smoke_skip test_bypass_guard_pins_exemption install_smoke_dead_code_without_exemption strict_smoke_flag_refuses_skip exemption_set_must_not_grow advisory_skip_never_gates_release, type: project, ocd: 2026-09-29, lmd: 2026-09-29]


**The bypass-guard exemption is ONE env var, by design.** `PUBLISH_SKIP_INSTALL_SMOKE`
is the sole member of `_bypass_exemptions` — without it the documented Step-14.6 skip
flag would abort at Step 0.75, making the never-abort smoke dead code. It skips nothing
that gates the release (both 14.5/14.6 are advisory). The strict counterpart
`PLUGIN_REQUIRE_INSTALL_SMOKE=1` demands the smoke, and publish.py REFUSES the
combination outright (exit 1 at Step 14.6) instead of silently skipping a demanded
check. `tests/test_bypass_guard.py` pins all of it: the matcher catches
`SKIP_ANYTHING`/`NO_VERIFY`/`CPV_SKIP_GATE9` and passes `PATH` + the exemption; the
exemption set must stay exactly `{PUBLISH_SKIP_INSTALL_SMOKE}`; the combination refusal
is asserted. A quoted exemption-set member (from the 2026-09-29 review follow-up) is
stripped before comparison.


^ATOM-QWLS-SIHD [desc: "An old CPV pin can die with 'integrity manifest mismatch' with no change here; move all four pin sites to the latest release. Current pin v5.39.8.", keywords: integrity_manifest_mismatch CPV_integrity_CRITICAL files_deleted_locally publish_step_5_exit_2 current_CPV_pin_v5.39.8 old_pin_stopped_working uvx_refresh_does_not_help PLUGIN_SKIP_GITHUB_INTEGRITY ci-preflight_stricter_after_pin_bump standardize_--fix_without_force-templates claude-plugins-validation_issue_417, trdd: TRDD-FH9T4B8H, ocd: 2027-01-01, lmd: 2027-01-01]


An old CPV pin can stop working with no change in this repo. `cpv-remote-validate` from v5.21.1 passed on 2026-09-29 and on 2027-01-01 stopped with `[CPV integrity] CRITICAL: integrity manifest mismatch` (exit 2, 3424 CPV-internal files "deleted locally") before any plugin check, also after `uvx --refresh`. Upstream: Emasoft/claude-plugins-validation issue 417. The fix is to move the pin to the latest release in all four sites together (`scripts/publish.py` steps 5 and 5.5, `ci.yml`, `release.yml`; `tests/test_cpv_pin_parity.py` guards this). The current pin is v5.39.8. A newer CPV can also bring a stricter `ci-preflight`: run it, then `standardize --fix` without `--force-templates`. Do not set `PLUGIN_SKIP_GITHUB_INTEGRITY=1`: it is only for people who edited CPV.


^ATOM-XHQF-UORJ [desc: "The local publish gate can pass while CI fails, because gitignored files exist only locally; validate a clean clone before publishing.", keywords: CI_red_after_green_publish Broken_internal_link_CLAUDE.md memory-scope-leak-proposed gate_passes_locally_fails_in_CI gitignored_file_linked validate_clean_clone Release_workflow_failed CPV_strict_validation_failed_for_pushed_tag works_on_my_machine_publish janitor_index_proposed_link, trdd: TRDD-8V03Y3ZC, ocd: 2027-01-01, lmd: 2027-01-01]


The publish gate validates the working folder, where gitignored files exist, so it can pass while CI fails on a clean checkout. In v1.7.1 `CLAUDE.md` linked to a gitignored `*-proposed.md` janitor report: the local gate was green and CI raised one MAJOR, `Broken internal link`. Before a publish, clone the repo to a temporary folder outside the project and run `cpv-remote-validate plugin <clone> --strict` and `ci-preflight <clone>` there. The janitor can add the link again when it refreshes the index (Emasoft/ai-maestro-janitor issue 476), so check `CLAUDE.md` for `-proposed` first.


## See also

- [[publish-pipeline]]

## Notes and lessons learned

