---
name: persona-over-asking-mandate
description: "the AUTONOMOUS agent STALLS / waits for a human 'proceed' even though the task was already delegated by MANAGER (or USER) via AMP — why does it idle on a clear mandate, and how was it fixed? Root cause is an ABSENCE of an affirmative 'mandate=authorization' rule plus over-broad 'ask before acting' language, NOT the escalation ladder"
ocd: 2026-07-23
lmd: 2026-09-30
metadata:
  node_type: memory
  type: project
  tier: component
  functionality: architecture
publish-globally: false
---
^W8N4Y7RT [desc: "An AUTONOMOUS agent handed a clear MANAGER/USER mandate over AMP replied 'Still waiting on you: proceed' and idled; the MAINTAINER persona was unaffected. USER reported 2026-07-23.", keywords: autonomous_agent_stalls_waiting_for_proceed agent_idles_on_clear_mandate why_wont_the_agent_start_work still_waiting_on_you_proceed amp_mandate_no_work_done maintainer_persona_not_affected user_reported_2026_07_23 over_asking_persona_bug agent_replies_proceed_first nothing_starts_until_confirmation, type: project, ocd: 2026-07-23, lmd: 2026-09-30]
**Symptom:** an AUTONOMOUS agent, handed a clear build mandate by MANAGER over a
comm-graph-validated AMP edge, replied "Still waiting on you: proceed / review
first / not now … nothing starts until then" and did no work. The MAINTAINER
persona did NOT have this bug. USER reported it directly (2026-07-23).

^B3F6D2KH [desc: "Root cause was NOT the approval-tier ladder — the ABSENCE of an affirmative 'a clear mandate authorizes STARTING' rule, amplified by over-broad ask-before-acting and resolve-every-ambiguity language.", keywords: root_cause_absence_not_ladder no_affirmative_mandate_authorization_rule over_broad_ask_before_acting_language resolve_every_ambiguity_before_coding comprehension_self_handshake_blocks_start error_handling_reflex_asks_first approval_tier_ladder_is_correct look_for_absent_affirmative_rule why_does_agent_wait_for_human_approval overcaution_amplified_into_wait, type: project, ocd: 2026-07-23, lmd: 2026-09-30]
**Root cause (the non-obvious part):** it was NOT the approval-tier ladder — that
is correct and stays (Tier-0 delivers assigned work; Tier-2 MANAGER / Tier-3 USER
gate specific downstream ACTIONS). The bug was an **ABSENCE + an over-broad
reflex**: nothing in the persona affirmatively said "a clear mandate authorizes
STARTING," while Error-handling ("on any unclear instruction, ask before acting")
and the comprehension self-handshake ("resolve every ambiguity before coding / say
so and wait") amplified over-caution into an open-ended human-proceed wait.

^J5X9G4SM [desc: "Fix TRDD-MND8AUTH commit 3c27ced: a clear mandate IS authorization to begin; clarification fires once on genuinely-unclear only; handshake no longer blocks; test guard proves tiers survived.", keywords: TRDD_MND8AUTH commit_3c27ced clear_mandate_is_authorization_to_begin persona_fix_three_additive_edits clarification_fires_one_round_genuinely_unclear comprehension_handshake_no_longer_blocks test_content_invariants_guard tier_2_tier_3_survived_additive_fix publish_py_gate_parity_clean 113_tests_pass how_was_over_asking_fixed, type: project, ocd: 2026-07-23, lmd: 2026-09-30]
**Fix (TRDD-MND8AUTH, commit `3c27ced`):** 3 additive persona edits in
`agents/ai-maestro-autonomous-agent-main-agent.md` — (1) a bold rule under *Your
tier obligations*: a clear USER/MANAGER mandate IS authorization to begin, and the
tiers gate downstream actions *within* the work, never STARTING it; (2)
Error-handling fires clarification only on a genuinely-unclear/blocking
instruction, ONE round, then proceed; (3) the comprehension handshake no longer
blocks a clear mandate. Plus a `tests/test_content_invariants.py` guard
(`test_persona_clear_mandate_is_authorization_to_begin`) that also asserts
Tier-2/Tier-3 and status-report-≠-work-order survived — proving the fix is additive.
Local `publish.py --gate` PARITY-CLEAN; 113 tests pass.

The generalizable lesson — look for the ABSENT affirmative rule before auditing the
escalation ladder — is [^1].

See also [[governance-audit-handling]] (the same fix-in-`test_content_invariants.py`
guard-in-the-same-batch methodology, and why a persona fix stays local until the
USER-gated publish), [[architecture]].

## Notes and lessons learned
[^1]: [id:ATOM-MND8-ABSENCE, status:valid, keywords:"agent_waits_for_proceed stalls_on_mandate over-asking absence_not_ladder affirmative_authorization_rule", ocd:2026-07-23, lmd:2026-07-23]
  DO NOT hunt an over-asking / over-waiting persona bug in the escalation ladder
  first, BECAUSE the ladder is usually correct and the real defect is an ABSENCE —
  no affirmative "a clear mandate authorizes starting" rule — amplified by
  over-broad "ask before acting / resolve every ambiguity / wait" language. DO add
  the affirmative rule AND narrow the clarification reflex to genuinely-unclear
  cases, while explicitly preserving every tier/gate (guard it with a content
  invariant that asserts the gates survived).
