---
name: memory-scope-privacy
description: "PROJECT memory carries private data / memory-scope-leak detector flags a page / high-entropy secret in a pushed memory page / which memory scope holds machine-private facts / demote a fact to LOCAL scope / is the leak flag on publish-pipeline still real / detector exits clean 2026-09-29 / leak proposal resolved / rewrite the page portable / no usernames hosts secrets in pushed memory / what does the memory-scope-leak detector check / where do private facts belong / LOCAL scope is never pushed / re-run clears the flag once the leak is gone / PROJECT pages carrying machine-user-private data / janitor surfaces leaks never edits pages"
ocd: 2026-09-29
lmd: 2026-09-29
publish-globally: false
metadata:
  node_type: memory
  type: project
  tier: component
  functionality: architecture
---

# memory-scope-privacy


^ATOM-Y8YG-1QCW [desc: "The memory-scope-leak detector's 2026-07-01 proposal: PROJECT memory is pushed so private material must be demoted to LOCAL; publish-pipeline.md was flagged for a high-entropy secret.", keywords: memory_scope_leak_detector_flagged_a_page private_data_in_project_memory pushed_memory_must_not_carry_secrets which_memory_scope_holds_machine_private_facts demote_fact_to_local_scope high_entropy_secret_in_memory_page project_memory_is_git_tracked_and_pushed rewrite_page_portable_no_usernames_hosts detector_surfaced_leak_candidates janitor_surfaces_never_edits_pages memory_scope_leak_proposal_2026_07, claude_mem_ref: memory-scope-leak-proposed.md, claude_mem_hash: e18df68559c44a48, ocd: 2026-09-29, lmd: 2026-09-29]

The PROJECT memory scope (`<git-root>/.claude/project/memory/`) is git-tracked
and PUSHED, so it MUST NOT carry machine/user-private material. The pages below
carry a leak class that belongs in the LOCAL scope
(`~/.claude/projects/<slug>/memory/`, never pushed). An AGENT should DEMOTE
the offending fact to LOCAL (move it / rewrite the page portable). The
janitor only SURFACES — it never edits a page (RULE 0).

**Pages with leak candidates**

- `.claude/project/memory/publish-pipeline.md` — high-entropy secret — demote to LOCAL scope

_Surfaced by the `memory-scope-leak` detector. Resolve by moving the private fact to the LOCAL scope (the harness `# Memory` dir), or by rewriting the PROJECT page to be portable (no usernames/paths/hosts/secrets). Re-run clears this once the leak is gone._


^ATOM-2ORC-SDPE [desc: "RESOLVED 2026-09-29: the memory-scope-leak detector exits clean over the current corpus; publish-pipeline.md is portable today, so the 2026-07-01 proposal needed no demotion.", keywords: leak_proposal_resolved_detector_clean publish_pipeline_portable_no_leak_today rerun_memory_scope_leak_detector_exit_zero no_demotion_needed_historical_proposal is_the_leak_flag_on_publish_pipeline_still_real high_entropy_hit_gone_after_rewrite page_rewritten_portable_since_july detector_verdict_2026_09_29 scope_leak_proposal_historical leak_class_resolved_not_present detector_clean_exit_zero, type: project, ocd: 2026-09-29, lmd: 2026-09-29]

**RESOLVED 2026-09-29.** Re-running the `memory-scope-leak` detector over the current
corpus exits clean (exit 0, zero candidates) — `publish-pipeline.md` has been rewritten
portable in the months since the flag and today carries no usernames, hostnames, or
secret-shaped strings. No demotion to LOCAL was needed; the proposal atom above is the
historical record of the flag, kept verbatim with its provenance.


## See also

- [[publish-pipeline]]
- [[architecture]]

## Notes and lessons learned
