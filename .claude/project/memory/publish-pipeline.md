---
name: publish-pipeline
description: "git push REFUSED by pre-push hook / 'every push MUST go through scripts/publish.py' — how do release + standalone doc commits actually reach origin; how to cut a release; is --force-templates / CPV canonical-migration safe on this plugin (publish.py + cliff.toml are now DECLARED intentional divergences so a force-template SKIPS them — the protection is machine-enforced, not a memory note; the canon workflow hardening was manually ported 2026-07-22; SBOM/provenance/SHA256SUMS are NOT APPLICABLE here — publish.py uploads no release assets) / which pre-push hook does git actually run, .githooks or git-hooks / the divergence declaration names a file git never executes / an interrupted publish skipped a version and nothing resolves it / why did the release commit reach origin with no tag / is the bump baseline really origin if nothing fetches / is the publish gate ACTUALLY green right now, or am I quoting an inherited EXIT=0 / the gate fails with exit 4 on a single NIT / markdownlint MD018 on a line starting with an issue reference / --gate exit 1 means a dirty tree, not a validation verdict / integrity manifest mismatch, an old CPV pin stopped working, what is the current CPV pin (v5.39.8) / which canonical stages did the 2026-09-29 migration add, what replaced the retired cpv-remote-validate lint subcommand / publish.py bypass guard rejects SKIP_* NO_VERIFY env vars, which env var is exempt / PUBLISH_SKIP_INSTALL_SMOKE the sole bypass-guard exemption / PLUGIN_REQUIRE_INSTALL_SMOKE refuses the skip combination / why does the bypass guard not block the install-smoke skip / secret scan trufflehog fails the publish / fork-parity probe Linux multiprocessing / marketplace-registration check Gate-6 / post-release verify CI green and install smoke never abort / --print-gates prints the stage manifest"
ocd: 2026-06-16
lmd: 2027-01-01
metadata:
  node_type: memory
  type: project
  tier: component
  functionality: architecture
publish-globally: false
---
This repo's release flow is `scripts/publish.py`, and a **pre-push git hook
refuses every plain `git push` to origin**. The hook verifies its caller by
PROCESS ANCESTRY (not an env var), so a push succeeds only when it descends from
`publish.py`. The error reads: *"git push REFUSED by pre-push hook. Strict publish
policy: every push to origin MUST go through scripts/publish.py."*

**WHICH hook file is live: `.githooks/pre-push`, never `git-hooks/pre-push`.**
`core.hooksPath` is set to `.githooks`, and publish.py REGENERATES that file from
its own inline template on every run. `git-hooks/pre-push` is a 12-line canon-shaped
file CPV's `standardize --fix` created that git never executes — and it carries a
WEAKER policy (it only runs `publish.py --gate`, with no ancestry check), so anyone
who repointed `core.hooksPath` at it would silently lose the gate. It is also the
path named in `cpv.pipeline.intentional_divergence`, i.e. the declaration protects
the INERT copy.[^7] Resolve the SELECTOR (`git config --get core.hooksPath`) before
believing any claim about "the pre-push hook".

**Scope of the ancestry gate — do not overstate it.** It is a substring test over an
ancestor's argv, so any command line containing `python` before `scripts/publish.py`
passes whether or not publish.py is the interpreter target, and `git push --no-verify`
skips pre-push hooks entirely. It stops the accidental push and the `FOO=1 git push`
workaround; it is enforced discipline, NOT a security boundary. The matcher is
deliberately loose so legitimate wrappers (`uv run python …`) keep working.

**Cut a release / push anything:**

```bash
uv run python scripts/publish.py --patch          # 1.x.y -> 1.x.(y+1)
uv run python scripts/publish.py --minor          # feature / structural change
uv run python scripts/publish.py --major
uv run python scripts/publish.py --minor --dry-run # runs every validation (ruff/mypy/pytest + CPV --strict); no commit/push
```

publish.py bumps the version across `plugin.json` + `pyproject.toml` + the persona
+ `README.md` + `uv.lock`, runs git-cliff for `CHANGELOG.md`, commits
`chore(release): vX.Y.Z`, tags, pushes commit + tag, and creates the GitHub
release. It requires a CLEAN working tree (Step 1) — commit your work first.

**Two release-safety properties added 2026-07-22 — both exist because a publish is
four irreversible acts (bump, commit, tag, push) and only the last talks to origin:**

- **The push is ONE `git push --atomic origin HEAD vX.Y.Z {plugin}--vX.Y.Z`.** It used
  to be two pushes (branch, then tags); `run()` `sys.exit()`s on failure, so a tag-push
  failure after a successful branch push left origin holding the release COMMIT with
  neither tag — nothing resolves that version and the next run bumps PAST it.
- **The bump baseline is ORIGIN, fetched first, not the local manifest.** Three cases
  only: origin == local → bump; local exactly one bump ahead → **RESUME** that version
  (commit/tag steps skip what the interrupted run already did; the push never skips);
  anything else → **REFUSE** rather than guess. Every probe fails CLOSED, so a git
  error reads as "not done yet". The fetch matters: `git show origin/<branch>:…`
  resolves a LOCAL tracking ref, and this clone's was 36 days stale when the guard
  landed — an unfetched baseline defeats the guard in both directions.[^8]

**Consequence for standalone doc/TRDD commits:** a commit you make directly on
`main` (archiving a completed TRDD, recording a decision, seeding a memory note)
**cannot be plain-pushed** — it sits local and rides the NEXT `publish.py` push
(publish.py does `git push origin HEAD`, carrying every ahead-of-origin commit).
This is normal here, not a bug: v1.4.0's publish carried the prior session's
unpushed `docs(trdd)` commit to origin. Do **not** bypass the hook with
`--no-verify`.

The publish gate runs **CPV `--strict`** (Step 5) and BLOCKS on any
CRITICAL/MAJOR/MINOR/NIT. Two phrasing FALSE-POSITIVES recur when editing the
persona/skills — reword the *shape* to clear them, never suppress the rule.[^1]
A THIRD lives in ordinary prose, not just persona/skills: markdownlint **MD018** on any
line beginning `#<non-space>` (a GitHub issue reference at column 1). A lone NIT is
enough to hold the whole release, so **re-run the gate — never quote an inherited
`EXIT=0`**, which is a snapshot a later commit can invalidate in silence.[^9]

**`--force-templates` protection is now DECLARED, not remembered.** `publish.py` and
`cliff.toml` are listed in `plugin.json` → `cpv.pipeline.intentional_divergence`, so a
future force-template SKIPS them instead of clobbering. That is the durable fix: the two
reasons below no longer depend on a human reading this note first.[^6] (1) `publish.py`
carries hard-won custom M11 version-sync logic (plugin.json + pyproject + persona + README
+ uv.lock) — canon is 278 lines, ours ~1926 — the sound basis of USER-ratified
TRDD-5c21e4a0. (2) `release.yml` is a by-design **post-hoc validate-tag gate** (publish.py
creates the release BEFORE the tag push), so a blind clobber would reintroduce a
conflicting release-creator job.

**The canon hardening was MANUALLY PORTED 2026-07-22** (the corrective action [^5] left
gated): `release.yml` + `notify-marketplace.yml` now carry a least-priv `permissions:`
block, full 40-hex SHA-pins, per-job `timeout-minutes`, and the `MARKETPLACE_PAT` no-op
guard — with `tests/test_workflow_hardening.py` (globs ALL workflows) proving it stays.
The full CPV pipeline migration (§1–§5) then landed `ci.yml` (canon merged `validate.yml`
INTO `ci.yml` at v2.12.32 — the old "this plugin has no canonical ci.yml" is obsolete) and
a `publish.py --gate` pre-flight. **SBOM / build-provenance / SHA256SUMS are NOT
APPLICABLE here** — publish.py uploads **no release assets**; the plugin ships as a git
ref, so there is nothing to attest or checksum. [^5]'s "add them to releases" corrective
was written before that was verified.[^6] The `RC-PIPELINE-DRIFT` WARNINGs (now 4, was 9)
remain accepted non-blocking drift.[^2][^4][^5]

**The CPV-canon CI "validate-step hardening" has a LANDMINE.** The safe additive
upgrade is: pin the CPV ref to a tag (`@v2.136.1`) + add `timeout-minutes`. But do
NOT add `CLAUDE_PRIVATE_USERNAMES: ${{ github.repository_owner }}` to a CI validate
step — that canon recommendation makes the leak scanner flag the PUBLIC owner name
(in every `github.com/<owner>/…` URL, `Agent:` trailer, author ref) as false
`CRITICAL: private path leaked`, reddening CI. It PASSES locally because `$(whoami)`
≠ the owner, so publish.py's local gate doesn't catch it — only CI does. v1.5.2
shipped red on this; v1.5.3 reverted it.[^3]

See [[architecture]], [[governance-audit-handling]] (the latter reuses this
note's CPV-verify recipe + the local-commit-rides-next-publish flow when fixing a
governance audit), and [[fork-delegation-under-autonomous-directive]] (re-verifying a
fork's publish/CPV self-report — the discipline that caught the inverted #11 premise
corrected in [^5]). See also [[claude-code-version-sync]] — a host-changelog sweep is a
common source of the local commits that then wait here for a release.


^ATOM-P2BL-FNBS [desc:"Cite a FOREIGN file by name with its directory in prose — a backtick path is resolved against THIS plugin, so it always yields a CPV finding even when the fact is right.", keywords: CPV_reference_to_non-existent_skill broken_backtick_path_file_not_found_in_plugin gate_went_red_after_citing_another_plugin exit_2_versus_exit_4_gate_codes how_do_I_cite_a_file_that_lives_in_another_repo, ocd: 2026-08-05, lmd: 2026-08-05]

**A backtick path is a claim about THIS plugin's tree.** CPV resolves it locally, so
naming another repo's file that way is always a finding — the fact can be perfectly
correct and the gate still reddens. Measured 2026-08-05, twice in one session:

- `` `skills/ama-trdd-transition/references/exempt-operations.md` `` →
  **[MAJOR] Reference to non-existent skill 'ama-trdd-transition'** *plus* **[MINOR]
  Broken backtick path**. One string produced two findings, because the `skills/`
  prefix also made the validator infer a local skill directory.
- `` `rules/aimaestro/aimaestro-trdd-approval.md` `` in the persona → **[MINOR]**.

**The convention that works:** put the FILE in backticks, the DIRECTORY in prose —
"`aimaestro-trdd-approval.md`, tracked in the `ai-maestro` repo under its
rules/aimaestro directory". Guarded by
`test_no_shipped_surface_writes_a_foreign_repo_path_in_backticks`, which caught a
third instance the moment it was added — the sign the fix belonged in the suite
rather than in attention.

**Gate exit codes are not severities.** Same run, different numbers: **2** = a
MAJOR/MINOR present · **4** = a single NIT (one markdownlint hit is enough) · **1** =
a DIRTY TREE and NOT a verdict — commit first, then re-gate · **0** = clean. Reading
a non-zero exit as "validation failed" without opening the summary block will send
you chasing the wrong thing.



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


^ATOM-FS5K-CGGJ [desc: "Backticks inside git commit -m are executed by the shell and the text is lost; use git commit -F <file>.", keywords: backtick_in_commit_message git_commit_-m_loses_text command_substitution_in_commit commit_message_missing_words command_not_found_while_committing git_commit_-F commit_message_from_file shell_ran_the_path double_quotes_commit_message text_deleted_from_commit, trdd: TRDD-FH9T4B8H, ocd: 2027-01-01, lmd: 2027-01-01]

A commit message with backticks passed to `git commit -m "..."` is run by the shell as a command substitution, and the text silently disappears from the message. Write the message to a file and use `git commit -F <file>`.


^ATOM-XHQF-UORJ [desc: "The local publish gate can pass while CI fails, because gitignored files exist only locally; validate a clean clone before publishing.", keywords: CI_red_after_green_publish Broken_internal_link_CLAUDE.md memory-scope-leak-proposed gate_passes_locally_fails_in_CI gitignored_file_linked validate_clean_clone Release_workflow_failed CPV_strict_validation_failed_for_pushed_tag works_on_my_machine_publish janitor_index_proposed_link, trdd: TRDD-8V03Y3ZC, ocd: 2027-01-01, lmd: 2027-01-01]

The publish gate validates the working folder, where gitignored files exist, so it can pass while CI fails on a clean checkout. In v1.7.1 `CLAUDE.md` linked to a gitignored `*-proposed.md` janitor report: the local gate was green and CI raised one MAJOR, `Broken internal link`. Before a publish, clone the repo to a temporary folder outside the project and run `cpv-remote-validate plugin <clone> --strict` and `ci-preflight <clone>` there. The janitor can add the link again when it refreshes the index (Emasoft/ai-maestro-janitor issue 476), so check `CLAUDE.md` for `-proposed` first.

## See also

- [[memory-scope-privacy]]

## Notes and lessons learned

[^1]: [id:ATOM-1V7C-4RBQ, status:valid, keywords:"CPV_strict_MAJOR_reference_to_non-existent_skill slash-separated_word_list_read_as_a_skill_path privilege_escalation_NIT_from_elevation_keyword_beside_password only_SKILL.md_is_skillaudit-scanned_references_are_not documenting_the_false_positive_re-trips_it_next_publish", ocd:2026-06-18, lmd:2026-06-20] CPV `--strict` false-positives hit while
  publishing v1.5.0 (R26–R40 governance propagation): (1) a slash-separated word
  list like `skills/subagents/hooks/MCP` (or `skill/subagent/hook`) in an **agent**
  file is read by CPV's skill-reference checker as a path `skills/<name>` →
  `[MAJOR] Reference to non-existent skill 'subagents'`. Fix: use a comma list
  (`skills, subagents, hooks, or MCP servers`). (2) `sudo` + `password` adjacency in
  a **SKILL.md** (e.g. a checklist label that pairs the elevation keyword with `password`) trips
  `skillaudit:privilege_escalation` (a demoted NIT that still blocks `--strict`).
  Only **SKILL.md** is skillaudit-scanned — the identical text in `references/*.md`
  is NOT — so keep the sudo/password detail in the reference and give the SKILL.md
  label a neutral name (`Credential-passthrough check`). Root cause: CPV's static
  checkers pattern-match text SHAPE, not intent; the same governance prose is fine
  in `references/` but flagged in the scanned surfaces (agent body, SKILL.md).
  RECURRENCE TRAP (v1.5.1 publish, 2026-06-20): a doc that DOCUMENTS this
  false-positive can re-trip it — THIS note's old label example, plus an archived
  TRDD's `agent-<elevation> gate` phrasing, tripped the SAME NIT again and blocked
  the v1.5.1 gate; both were re-devitalized in commit `4f764e5`. The detector is
  SHAPE-specific, NOT token-specific: backtick `sudo` and `sudo/password` prose
  (lines above) pass fine, and the persona + governance SKILL.md carry heavy
  governance elevation-text WITHOUT tripping — but two narrow shapes (a label
  `<Elevation> / governance-password check`, and `agent-<elevation> gate`) DO. So
  when a git-tracked, CPV-scanned file must mention the offending shape, describe it
  with a placeholder — never reproduce the literal label/identifier — or you re-block
  your own NEXT publish.
[^2]: [id:ATOM-5N2G-9FTZ, status:valid, keywords:"fleet_directive_to_bring_the_pipeline_to_canonical do_NOT_force-templates_an_ahead-of-canon_file check_the_validator_PER-FILE_direction_first force-overwrite_would_regress_hardened_SHA_pins correct_response_is_no-op_plus_report partly_superseded_by_lesson_5", ocd:2026-06-20, lmd:2026-07-01] ⚠ PARTLY SUPERSEDED by [^5] (2026-07-01): the
  sub-claims below that `release.yml`/`notify-marketplace.yml` are "AHEAD of canon" carrying
  SBOM/build-provenance/SHA256SUMS canon lacks, and that canon pins OLDER SHAs, are VERIFIED
  FALSE — inverted; the plugin is BEHIND canon. The publish.py-custom-logic + USER-deferral
  points STILL STAND. Original record: Fleet work order #10 (umbrella `ai-maestro#44`,
  MANAGER/USER directive) asked to `--force-templates` this plugin to CPV 2.136.1
  canon. A `plugin-fixer` run VERIFIED that is the WRONG action and STOPPED with zero
  edits (tree clean, version 1.5.1). Three blockers: (a) CPV's OWN validator flags
  `release.yml`+`notify-marketplace.yml` as *"AHEAD of canon … do NOT run
  `--force-templates`: it would DOWNGRADE this file"* — this plugin's release pipeline
  carries SBOM + build-provenance + per-asset SHA256SUMS + idempotent-release + a
  MARKETPLACE_PAT no-op guard that canon lacks; (b) canon pins DIFFERENT action SHAs
  (`setup-uv@fac544c…#v8.2.0`, `repository-dispatch@5fc4efd…#v4.0.0`) than the hardened
  v1.5.1 pins (`@d4b2f3b…#v5.4.2`, `@28959ce…#v4.0.1`), so a clobber regresses security;
  (c) USER-approved Tier-2 TRDD-5c21e4a0 already did the SAFE SHA-pin subset and
  explicitly DEFERRED the force-overwrite — v1.5.1 IS the ratified end-state. Plugin was
  already publish-clean (`--strict`: 113 passed, 0/0/0/0, 7 non-blocking WARNINGs). LESSON:
  a fleet "bring the pipeline to canonical" directive is NOT a mandate to force-clobber —
  check the validator's PER-FILE direction (some files say "migrate", AHEAD-of-canon files
  say "do NOT") AND the SHA-pin preservation FIRST. An already-hardened, ahead-of-canon
  plugin's correct response is **no-op + report**, never `--force-templates`. The only
  legitimate forward motion is the ADDITIVE subset (pin CPV ref `@v2.136.1`; harden the
  validate step) — proposal TRDD-270ef961, gated on Tier-2 approval. A future `publish.py`
  canon alignment, if ever wanted, must be a reviewed 3-way merge + `--dry-run` +
  test-release, never a force-overwrite.
[^3]: [id:ATOM-7Q3D-8KWM, status:valid, keywords:"CRITICAL_private_path_leaked_username_after_a_canon_upgrade CLAUDE_PRIVATE_USERNAMES_is_the_flag_list_NOT_an_allowlist never_set_it_to_github_repository_owner use_whoami_or_runner_never_the_owner_handle passed_locally_then_went_red_in_CI canon_example_contradicts_itself", ocd:2026-06-20, lmd:2026-06-20] When USER directed the CPV-canon additive
  upgrade (TRDD-270ef961), I implemented canon `pipeline-rules.md`'s CI "validate-step
  hardening" VERBATIM, including `env: CLAUDE_PRIVATE_USERNAMES: ${{ github.repository_owner }}`.
  v1.5.2 then went RED: 12 × `[CRITICAL] Private path leaked: username 'emasoft' …
  'Emasoft'`. Root cause: `CLAUDE_PRIVATE_USERNAMES` is the LIST OF USERNAMES THE
  SCANNER FLAGS AS PRIVATE, not an allowlist — set to the public owner, it flags the
  owner name that legitimately pervades the repo (github URLs, `Agent:` trailers).
  Canon's OWN local examples correctly use `$(whoami)` (the machine username, absent
  from committed files) — a self-contradiction. It passed LOCALLY (and through
  publish.py's gate) because `$(whoami)` ≠ owner; only CI, which set the env to the
  owner, failed. Fix: v1.5.3 dropped the whole `env` block (kept the `@v2.136.1` pin +
  `timeout-minutes`); CI green. LESSON: (1) a green LOCAL `--strict` does NOT prove a
  green CI when CI injects different env — verify the actual CI run, never assume.
  (2) `CLAUDE_PRIVATE_USERNAMES` = `$(whoami)` ONLY; never the repo owner; in CI there
  is no machine username to protect, so omit it. (3) treat CPV "canon" as fallible —
  this one is buggy (it's prescribed in `pipeline-rules.md`, scaffolded by
  `generate_plugin_repo.py`, AND enforced by a test). Filed claude-plugins-validation#141.
  A guardrail comment now sits in both workflows so a future canon-upgrade doesn't re-add it.
[^4]: [id:ATOM-6C1X-4VJT, status:valid, keywords:"fast_confirm_recipe_pinned_cpv_went_stale recipe_that_outlives_its_pin read_the_pin_from_the_live_pipeline obsolete_validator_returns_a_false_clean partly_superseded_by_lesson_5_ahead-of-canon_inverted", ocd:2026-06-20, lmd:2026-07-24] ⚠ PARTLY SUPERSEDED by [^5] (2026-07-01): this lesson's
  "ahead-of-canon exception" framing is INVERTED — the 2 workflow files are BEHIND canon (verified
  via the CPV unified diff). The `=runner` fast-confirm recipe below is STILL VALID (proves the
  tree is publish-clean), but its conclusion must read "BEHIND-and-porting", never "close as
  ahead-of-canon exception". Original record: Fleet RE-ASK #11 (MANAGER re-filed ai-maestro#44 as a
  per-repo tracker, 2026-06-20) prescribed the FULL canonical migration (`--force-templates`) +
  4 CI-only defects AMAMA hit (CPV#142). Reconciled WITHOUT re-deriving: (a) #11's OWN fix #1
  carves out this case — *"remote-validation-profile plugins: KEEP your by-design publish.py"*;
  (b) the 4 CPV#142 fixes don't apply (this plugin has no canonical `ci.yml` / no `uv sync
  --extra dev`; fix #3 = the owner-env bug already fixed at v1.5.3 → CPV#141; fix #4's
  "superseded validate.yml" is this plugin's ACTIVE workflow, not a leftover); (c) the
  force-templates clobber is the USER-deferred item (TRDD-5c21e4a0). FAST-CONFIRM RECIPE — run
  this to prove the exception in one shot on any future re-ask / CPV bump:
  `CLAUDE_PRIVATE_USERNAMES=runner uvx --from git+https://github.com/Emasoft/claude-plugins-validation@<PIN> --with pyyaml cpv-remote-validate plugin . --strict`
  — read `<PIN>` from the live pipeline (`grep 'claude-plugins-validation@' .github/workflows/ci.yml`),
  NEVER from this note. The recipe exists to re-prove the exception *against the CPV the
  pipeline actually gates on*; it was written at `@v2.136.1` and the pipeline has since
  moved (v3.1.0 → v3.2.0 → v3.5.0, TRDD-CPV320UP / TRDD-CPV350UP), so a verbatim re-run
  would return EXIT=0 from an obsolete validator and "prove" canon-cleanliness against
  canon nobody gates on.
  → expect EXIT=0, CRITICAL=0/MAJOR=0/MINOR=0/NIT=0, 7 non-blocking WARNINGs (the accepted
  ahead-of-canon drift). If it passes, the plugin IS canon-clean and the only "gap" is the
  deferred structural clobber: post the evidence on the tracker, recommend close-as-exception,
  do NOT force-template (and never override the USER deferral on a MANAGER directive). Note:
  `=runner` is the canonical-safe value of `CLAUDE_PRIVATE_USERNAMES` in CI (= `$(whoami)` on a
  GitHub runner); this plugin OMITS it (equivalent — CI green proves it), explicit `=runner` is
  the canon form if ever wanted.
[^5]: [id:ATOM-2H6F-9LPW, status:valid, keywords:"CPV_says_the_workflow_is_AHEAD_of_canon_do_not_force-templates the_ahead-of-canon_sentence_is_a_hedged_heuristic_and_can_be_WRONG read_the_unified_diff_CPV_prints_beneath_the_warning a_prior_self-report_mine_or_a_fork's_is_not_evidence git_pickaxe_showed_the_feature_list_was_fabricated direction_inverted_the_plugin_is_BEHIND_canon", ocd:2026-07-01, lmd:2026-07-01] The claim that `release.yml` + `notify-marketplace.yml`
  are **AHEAD of canon**, carrying "SBOM + build-provenance + per-asset SHA256SUMS + a
  MARKETPLACE_PAT no-op guard canon lacks", that `--force-templates` "would DOWNGRADE" them, and
  that "canon pins OLDER SHAs" — recorded in [^2], the public **#11 v1.5.3 comment**, and the
  pre-2026-07-01 body of this note — is **VERIFIED FALSE. The direction is INVERTED; the plugin
  is BEHIND canon.** Re-ran CPV `--strict` at HEAD and READ THE UNIFIED DIFF it prints beneath the
  WARNING (not just the WARNING sentence): canon's `release.yml` HAS a least-priv `permissions:`
  block + `id-token`/`attestations: write` **build-provenance** (CPV #121), `checkout`@v6.0.3
  SHA-pinned, `setup-uv`@v8.2.0 (**newer** than the plugin's v5.4.2), `timeout-minutes: 30`; the
  plugin has **none** of the provenance/SBOM/SHA256SUMS (grep of `.github/` + `publish.py` = zero
  hits) and older/unpinned actions. `notify-marketplace.yml`: canon HAS the `HAS_MARKETPLACE_PAT`
  no-op guard + `timeout-minutes` + defensive `repository-dispatch`@v4.0.0; the plugin DROPPED them
  and uses the warned-against @v4.0.1. Git pickaxe: `provenance`/`sbom`/`SHA256SUMS` = **0 commits
  ever** in release.yml — never a regression, the feature list was fabricated. ROOT CAUSE: CPV's
  per-file text reads *"appears to be at or AHEAD of canon … **or the direction is ambiguous**"* —
  a HEDGED heuristic; the earlier `plugin-fixer` run + my public comment took the "AHEAD" branch at
  face value **without reading the diff CPV prints right under it**. LESSON: CPV's
  "ahead / don't-force-templates" sentence is advisory and can be WRONG — the **unified diff is
  authoritative; read it**. A prior SELF-REPORT (mine, a fork's, a past note's) is not evidence —
  re-verify against live tool output + `git log -S`. What STANDS: 5c21e4a0's publish.py-custom-logic
  reason, and that a *blind* `release.yml` clobber is unsafe for an ARCHITECTURAL reason (post-hoc
  gate vs release-creator) — just not the "downgrade of ahead hardening" reason. Evidence:
  `reports/go-on-yourself-eval/20260701_215629+0200-issue11-premise-inverted-verification.md`.
  Corrective actions (correct the public #11 post; manual-port canon hardening into the 2 workflows
  WITHOUT clobbering publish.py; add SBOM/provenance/checksums to releases) are GATED — TRDD
  authored, surfaced to USER. **[2026-07-22: the first two were DONE; the third is
  N/A — see [^6].]**
[^6]: [id:ATOM-PIPE-DVRG, status:valid, keywords:"do_not_force_templates_lives_in_plugin.json_not_a_memory_note cpv.pipeline.intentional_divergence SBOM_provenance_not_applicable_no_release_assets canon_merged_validate.yml_into_ci.yml guard_test_globs_all_workflows", ocd:2026-07-22, lmd:2026-07-22]
  DO NOT encode a "never force-template file X" rule as prose in a memory note or a TRDD,
  BECAUSE the tool that does the clobbering never reads either — this note has now argued
  the same point across [^2], [^4], and [^5], and it still could not have STOPPED a
  `--force-templates` run. DO declare the file in `plugin.json` →
  `cpv.pipeline.intentional_divergence` and back it with a guard test, so the protection is
  enforced by the tool instead of remembered by a human. Two facts corrected in the same
  pass: (a) **SBOM / provenance / SHA256SUMS are NOT APPLICABLE** — [^5] listed "add them to
  releases" as a gap, but publish.py uploads **no release assets** at all (the plugin ships
  as a git ref), so there is nothing to attest; a gap inferred from "canon has X, we don't"
  is only real if the FEATURE X protects exists here. (b) canon merged `validate.yml` INTO
  `ci.yml` at CPV v2.12.32, so [^4]'s "this plugin has no canonical ci.yml" expired with the
  canon, not with the plugin — a claim about CANON has a shelf life measured in CPV
  releases, and must be re-read from the live canon, never carried forward.
[^7]: [id:ATOM-DECLARED-HOOK-IS-THE-DEAD-ONE, status:valid, keywords:"which_pre_push_hook_does_git_run core_hooksPath_selects_githooks git-hooks_dir_is_cpv_canon_path divergence_names_git-hooks_not_githooks_is_CORRECT cpv_canon_path_vs_hooksPath_selector do_not_repoint_divergence_to_githooks", ocd:2026-07-22, lmd:2026-07-23]
  DO NOT reason about "the pre-push hook" from a filename, BECAUSE this repo has TWO and
  `core.hooksPath` decides which git RUNS: `.githooks/pre-push` (76 lines, process-ancestry
  gate, regenerated by publish.py every run) is live; `git-hooks/pre-push` (12 lines,
  delegates to `--gate`) is CPV's CANON-PATH hook (`gen_pre_push_hook` in
  standardize_plugin.py). DO resolve the selector (`git config --get core.hooksPath`)
  before claiming which hook runs. CORRECTION (VERIFIED 2026-07-23, TRDD-CPV320UP): the
  earlier conclusion here — "the `intentional_divergence` entry names the DEAD one, so the
  live gate is undeclared" — was a CATEGORY ERROR. `intentional_divergence` names the path
  CPV MANAGES/drift-checks/force-templates, which IS `git-hooks/pre-push` — so the entry is
  CORRECT. The live `.githooks/pre-push` needs NO entry (CPV never touches its non-canon
  path), and NEITHER file should be deleted (git-hooks is CPV's required canon artifact;
  .githooks is the live gate). DO NOT "fix" this by repointing the divergence to
  `.githooks/pre-push` — that would un-declare CPV's canon file and could expose it to a
  drift flag or force-template regen. v3.2.0 `--strict` passes clean with the current
  declaration (git-hooks/pre-push NOT flagged). Severity was always LOW (publish.py rewrites
  the live hook every run); the real trap was the misread, not the config.
[^8]: [id:ATOM-ORIGIN-BASELINE-NEEDS-A-FETCH, status:valid, keywords:"baseline_is_origin_but_never_fetched git_show_origin_branch_reads_local_tracking_ref stale_tracking_ref_defeats_the_resume_guard bumped_onto_an_already_published_version interrupted_publish_skips_a_version_forever", ocd:2026-07-22, lmd:2026-07-22]
  DO NOT treat "the baseline is now ORIGIN" as true just because the code reads
  `origin/<branch>`, BECAUSE `git show origin/…` resolves a LOCAL remote-tracking ref that
  is only as fresh as the last fetch — publish.py never fetched, and this clone's ref was
  36 days old (FETCH_HEAD Jun 16, ref dated Jun 20, while 49 commits sat unpushed). Stale-
  behind → the guard sees no divergence and bumps onto a version another machine already
  published, and the atomic push fails AFTER bump+commit+tag, producing the exact dirty
  state the guard exists to prevent; stale by >1 bump → it refuses a legitimate publish.
  DO fetch before reading, read-only and non-fatal so offline falls back to prior behavior.
  Third instance in one day of one defect class: a guarantee stated more broadly than the
  mechanism delivers (see also [^7] and the hook's "rejects any shell" claim).
[^9]: [id:ATOM-GATE-CLAIM-IS-A-SNAPSHOT, status:valid, keywords:"handoff_said_gate_EXIT=0_and_it_was_red is_the_publish_gate_actually_green_right_now inherited_a_verification_result_and_repeated_it_for_hours a_single_NIT_blocks_cpv_strict markdownlint_MD018_on_a_line_starting_with_an_issue_reference re-run_the_gate_before_asserting_publish-ready", ocd:2026-08-01, lmd:2026-08-01]
  DO NOT repeat a handoff's `--gate EXIT=0` (or any verification result) as a CURRENT fact — RE-RUN
  it before telling anyone the release is ready, BECAUSE a verify block is a SNAPSHOT that later
  commits invalidate silently: the gate had been RED (exit 4) since `adcd6bd` added a TRDD whose
  line 61 began `#87 itself flags …`, which markdownlint MD018 reads as a malformed ATX heading —
  and under `cpv-remote-validate --strict` a lone **NIT blocks** (CRITICAL/MAJOR/MINOR were all 0).
  The handoff listed `adcd6bd` as completed work AND claimed EXIT=0 in the same file, so it
  contradicted itself and was carried across a compaction and hours of status lines unchallenged.
  DO run `uv run python scripts/publish.py --gate` yourself (needs a CLEAN tree — an uncommitted fix
  makes Step 1 fail with exit 1, which is not a validation verdict). Fix by REWORDING the prose, never
  by an MD018 exception — see [^1]/[^3] for the same "fix the shape, keep the detector honest" rule.
  Sweep the corpus for siblings first: `git ls-files '*.md' | xargs grep -nE '^#[^ #]'`.
