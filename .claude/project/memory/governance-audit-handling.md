---
name: governance-audit-handling
description: "MANAGER / fleet governance audit landed with findings (silver-PRRD self-auth default, raw /api/ call, missing startup carve-out, recall step) — are these real? how do I handle a fleet audit? it is screened against a CACHED/OLD plugin version, so VERIFY each finding against live HEAD first; expect several already-fixed; fixing is in-scope but PUBLISHING is a separate Tier-2 gate"
ocd: 2026-06-21
lmd: 2026-09-30
metadata:
  node_type: memory
  type: project
  tier: component
  functionality: architecture
publish-globally: false
---
^K7Q2M9XD [desc: "A MANAGER fleet governance audit screens against a CACHED plugin version, not live HEAD — verify every finding against the current tree first; several are usually already fixed.", keywords: how_to_handle_a_fleet_governance_audit audit_screens_against_cached_version audit_findings_already_fixed_at_head verify_finding_against_live_tree manager_audit_github_issue do_not_blind_apply_the_fix stale_screening_version_gap cited_line_numbers_stale fleet_audit_first_action read_cited_file_at_HEAD audit_labels_itself_screening already_fixed_between_versions, type: project, ocd: 2026-06-21, lmd: 2026-09-30]
A fleet governance audit (the MANAGER, `ai-maestro-assistant-manager-agent`,
files a GitHub issue against this repo) is **screened against a CACHED snapshot
of the plugin, NOT live HEAD** — the issue body says so explicitly ("Screening
against cached **vX.Y.Z** — verify your live HEAD before fixing (close if
already fixed)"). So the **first** action is ALWAYS: verify each finding against
the current tree, because several are typically **already fixed** in the gap
between the cached version and HEAD. Do NOT blind-apply the prescribed fix to
code that already changed — read the cited file at HEAD first.

^R4T8BW3E [desc: "Worked example: issue #12 fleet audit screened vs cached v1.3.3 at HEAD v1.5.3 — 4 findings, 3 genuine (C, E, F4), 1 already-fixed (D: hibernate already used the CLI wrapper).", keywords: issue_12_fleet_audit_worked_example screened_vs_cached_1_3_3_head_1_5_3 four_findings_three_genuine silver_prrd_user_default_finding raw_api_hibernate_already_fixed aimaestro_agent_sh_hibernate_wrapper startup_checklist_carve_outs status_report_not_work_order add_recall_step cd063ea_governance_fixes TRDD_7c4f9ea4 how_many_audit_findings_were_real, type: project, ocd: 2026-06-21, lmd: 2026-09-30]
**Worked example — issue #12 (2026-06-21 fleet audit, screened vs cached v1.3.3,
HEAD was v1.5.3), TRDD-7c4f9ea4, commit `cd063ea`:** 4 findings → 3 genuine, 1
already-fixed. C (silver-PRRD `--user` read as the default in the
`prrd-trdd-kanban` SKILL.md instruction/output/example — fixed to gate `--user`
on true-solo, else Tier-2 to MANAGER). D (raw `POST /api/agents/<id>/hibernate`)
was **already fixed** at HEAD — every hibernate ref already used the CLI wrapper
`aimaestro-agent.sh hibernate`. E + F4 (startup-checklist carve-outs:
status-report ≠ work order; add a recall step) — both genuine, added.

^P9K5H2QN [desc: "Audit-handling process that worked: classify findings at HEAD, one Tier-2 TRDD citing the issue, fix + content-invariant guard in the SAME batch, CPV --strict green, commit local, report.", keywords: audit_handling_process_that_worked classify_finding_genuine_or_already_fixed one_trdd_citing_the_issue_as_authorization tier_2_manager_authorization_to_fix fix_and_guard_in_same_batch test_content_invariants_regression_guard governance_prose_uncompiled_regresses reword_shape_not_rule_cpv_strict skillaudit_shell_exec_false_positive verify_cpv_strict_green commit_local_rides_next_publish report_per_finding_table_close_issue, type: project, ocd: 2026-06-21, lmd: 2026-09-30]
**Process that worked (reuse it):** (1) read the cited files at HEAD, classify
each finding GENUINE / ALREADY-FIXED / PARTIAL; (2) author one TRDD citing the
issue as the **Tier-2 MANAGER authorization** to MAKE the fixes; (3) make the
edits, reword SHAPE not rule (CPV `--strict` SHAPE false-positives recur on
persona/skill edits — see [[publish-pipeline]] [^1]; skillaudit SHELL_EXEC also
false-fires on prose matching a code-execution regex [^3]), AND add a
`tests/test_content_invariants.py` regression guard for each governance-prose fix
in the SAME batch — that file IS the project's home for governance-fix guards, so
shipping a fix without its guard leaves the exact gap a later evaluation must reopen [^2];
(4) verify CPV `--strict` green; (5) commit to `main` locally (rides the next
`publish.py` push — see [[publish-pipeline]]); (6) comment on the issue + report to
MANAGER with the per-finding table, self-id per G1; recommend close.

^Z6C3V8LM [desc: "The audit authorizes MAKING the fixes (the issue IS the approval); PUBLISHING the release that ships them is a SEPARATE Tier-2 gate — never auto-publish on the back of an audit.", keywords: audit_authorizes_fix_not_publish publishing_is_separate_tier_2_gate do_not_auto_publish_after_audit complete_to_publish_non_exempt_transition cut_release_needs_own_approval fixes_ride_next_approved_release request_publish_approval_explicitly audit_loop_closing_temptation ship_vs_fix_authorization_split is_publishing_the_fixes_authorized, type: project, ocd: 2026-06-21, lmd: 2026-09-30]
**The split that matters:** the MANAGER audit authorizes MAKING the doc/governance
fixes (Tier-2, the issue IS the approval). **PUBLISHING** the release that ships
them (cut vX.Y.Z) is a **SEPARATE Tier-2 release gate** — do NOT auto-publish on
the back of an audit; the fixes ride the next approved release or you request
publish approval explicitly.[^1]

See also [[publish-pipeline]] (the release flow + the CPV verify recipe),
[[architecture]], [[fork-delegation-under-autonomous-directive]] (why a fork's
"CPV is green" self-report must be re-verified — it once reported green on a tree with a
blocking NIT, which ties to note 3 here), and [[persona-over-asking-mandate]] (a
persona governance fix that reused this exact verify→TRDD→fix+guard-in-same-batch
process, but triggered by a direct USER bug report rather than a fleet audit).

## Notes and lessons learned
[^1]: [id:ATOM-6P4L-2QXR, status:valid, keywords:"audit_finding_prescribes_a_change_HEAD_already_has cited_line_numbers_are_stale_regrep_at_HEAD authorization_to_FIX_does_not_extend_to_SHIP complete_to_publish_is_a_non-exempt_tier-2_transition tempted_to_publish_the_fixes_to_close_the_loop", ocd:2026-06-21, lmd:2026-06-21] WHY "verify HEAD first" is load-bearing:
  finding D (#12) prescribed routing a raw `/api/agents/<id>/hibernate` through
  the CLI wrapper — but HEAD already did exactly that (the wrapper migration
  landed between the cached v1.3.3 and v1.5.3). Blind-applying it would have been
  a no-op edit on already-correct code, or worse, churned a correct file. The
  audit even labels itself a "screening" for this reason. Lesson: a finding's
  line numbers are also stale (D's hibernate moved `questions.md:36`→`:40`); never
  trust the cited line, re-grep at HEAD. Second lesson (the Tier split): an
  efficiency-minded agent is tempted to publish the fixes immediately to "close
  the loop" — but `complete → publish` is a NON-EXEMPT Tier-2 release transition;
  the audit's authorization to FIX does not extend to SHIP. Keep the commit local
  (it rides the next approved publish) and report, rather than cutting an
  unapproved release.
[^2]: [id:ATOM-8W5T-7HJN, status:valid, keywords:"governance_fix_shipped_without_a_content-invariant_guard governance_prose_is_uncompiled_and_regresses_silently add_the_test_guard_in_the_SAME_commit_as_the_fix avoidable_rework_reopening_a_closed_fix_batch sweep_the_whole_cited_section_not_just_the_flagged_line", ocd:2026-07-01, lmd:2026-07-01] The #12 fixes (C/E/F4, commit `cd063ea`)
  shipped WITHOUT a `test_content_invariants.py` guard, even though that file's own
  docstring says it exists to guard "the governance fixes shipped per issue #6". A
  later go-on-yourself evaluation (2026-07-01) had to reopen the batch and add the guards
  (TRDD-QJ30E8TD, commit `84b4ca8`) — pure avoidable rework. Lesson: governance-prose
  is uncompiled; a fix is only durable once a real (no-mock) content-invariant asserts
  its load-bearing tokens are present AND the buggy form is gone. Add the guard in the
  SAME commit batch as the fix, always. The same evaluation also caught two persona-currency
  defects the #12 pass missed (`status:`→`column:`, a deprecated MEMORY.md-index
  instruction) — TRDD-81RC6IXC — reinforcing that a governance edit should sweep the
  whole cited section for consistency, not just the flagged line.
[^3]: [id:ATOM-3Y9K-5MDV, status:valid, keywords:"CPV_strict_skillaudit_fires_SHELL_EXEC_on_plain_prose abbreviation_abutting_a_paren_matches_an_interpreter_call NIT_equals_1_blocks_the_publish_gate reword_the_prose_never_suppress_the_rule read_the_detector_patterns_before_neutralizing_on_a_guess", ocd:2026-07-01, lmd:2026-07-01] CPV `--strict` skillaudit fires SHELL_EXEC on
  PROSE that matches one of its code-execution regexes. Here an earlier draft wrote the
  short form of "evaluation" directly before a parenthesised date, matching the
  interpreter-call pattern → NIT=1, which BLOCKS the gate. Fix: spell the word out in full
  so the abbreviation no longer abuts a paren (zero info loss) — NOT a rule suppression.
  The exact pattern set lives in CPV `scripts/rules/skillaudit_patterns.json` (id
  SHELL_EXEC); when a memory/governance note discusses exec or publish tooling, do NOT
  reproduce those code shapes literally in prose — even this lesson DESCRIBES them in words
  to avoid re-tripping the scanner. Meta-lesson: a commit hash beginning with a two-letter
  shell verb is NOT a trigger; I neutralized one first on a guess before READING the
  detector's real patterns. Verify with the process's step (4). See [[publish-pipeline]] [^1].
