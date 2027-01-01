# Persona pin edits — 2.1.285/2.1.287 cc-sync sweep

**File:** `~/Code/AI-MAESTRO-AUTONOMOUS-AGENT/ai-maestro-autonomous-agent/agents/ai-maestro-autonomous-agent-main-agent.md`
**Commit:** `376b700` — 1 file changed, 21 insertions(+), 1 deletion(-)

## Result: all three edits landed, verified, committed

| Edit | Location | Pin | Verified |
|---|---|---|---|
| 1 — fork permission-mode inheritance | line 1168, after "*Self-defense* applies..." sentence, before "Full incident:" | 2.1.285 | diff shows insertion between the two sentences, "Full incident:" line intact |
| 2 — symlink-write prompt family | line 419, after "the enumeration rule above still binds.", end of FORBIDDEN ACTIONS item 8 | 2.1.287 | diff shows 6 inserted lines, item 9 untouched |
| 3 — background command time limit | line 1123, after "dispatch independent work in parallel... on any single one." | 2.1.285 | diff shows 6 inserted lines, "Make the injection TRANSITIVE" paragraph untouched |

Verification: `fastedit diff` after each edit showed ONLY the intended insertions (plus the one line split for EDIT 1, where the original line "cannot quote from a real inbound. Full incident: the PROJECT memory note" was restated as two lines around the new sentence). Final `cmp -s` against a pre-verified Python-built payload: byte-identical.

## Path note (relevant for future cc-sync sweeps on this file)

- The fastedit **model-merge path is unusable on this 1357-line Markdown persona**: a mid-paragraph insert routed through the 1.7B model hit the token cap on all 9 retries (~9.2 min, 12 tok/s) and refused — file unchanged, correctly.
- The **deterministic path works** and is fast (0 tokens, 0 ms) but requires every original line of the target section restated in the snippet. Working recipe: build the full new section in Python from the byte-exact `tldr body` extract, assert the section diff is additions-only, then `fastedit edit <file> --replace "<section heading>" --snippet - < /tmp/section.txt`.
- `--replace <section heading>` must include the heading line itself in the snippet (a section kind has "no definition line of its own" otherwise).


## Discard adjudications (review round 2, 2026-10-03)

Two borderline entries the adversarial review pulled from the discard band, adjudicated explicitly per lesson [^4]:

- **2.1.286 - "a reply from `claude agents` to a background session waiting on a permission prompt sometimes approved the pending command"** -> ALREADY-CONSISTENT (axis 3, approval provenance). The host closed a spurious-approval path; the persona's approval standard ("an approval exists only if you can quote the inbound") already guards against this class. No edit.
- **2.1.285 - "subagents in auto mode: a sub-agent's run now ends as soon as it hands its report back"** -> NOT-APPLICABLE (axis 2). No persona rule asserts extra post-report turns; the change removes host behavior the persona never relied on. No edit.

## Pin-2 correction (review round 2)

The review found pin 2 asserted unattended timeout semantics the changelog does not state (the two-minute auto-deny is documented only for the dangerous-rm family, 2.1.281). Reworded to "treat as a STALL class: the changelog does not say whether the dangerous-rm two-minute auto-deny applies here, so do not assume it does." Follow-up commit: see `git log` after 376b700.
