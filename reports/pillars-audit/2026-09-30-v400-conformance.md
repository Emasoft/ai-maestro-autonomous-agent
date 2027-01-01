# 3-Pillars v4.0.0 Conformance Audit — ai-maestro-autonomous-agent

Date: 2026-09-30 · Scope: repo at `~/Code/AI-MAESTRO-AUTONOMOUS-AGENT/ai-maestro-autonomous-agent` · Audited for v4.0.0 semantics (owner rulings 2026-09-24): 22-column board vocabulary + 5 BRACKET values (27 legal `column:` set); `refused` is a column, NOT a folder; `failed` stays open/retryable; terminal columns archive AS THEMSELVES.

## Summary verdict

**1 finding.** Corpus columns are fully conformant (all 65 cards use legal values); the single violation is the existence of `design/refused/` as a folder holding one card — under v4.0.0 `refused` is a bracket COLUMN, so the card should be archived AS ITSELF (in `design/archived/`) with `column: refused`, and the folder should not exist as a card home. Shipped governance surfaces are clean: zero pre-4.0.0 stale claims found, and the 22-column/27-legal-set semantics are already taught correctly in both the main-agent persona and the kanban skill.

## Check 1 — Columns across design/

Distribution (`grep -rh "^column:" design/{tasks,proposals,archived,refused}`):

| count | column | legal? |
|---|---|---|
| 1 | `complete` | yes (board, terminal) |
| 42 | `completed` | yes (bracket, terminal) |
| 20 | `published` | yes (board, terminal) |
| 1 | `refused` | yes (bracket, terminal) |
| 1 | `superseded` | yes (board, terminal) |

All 65 column values are within the 27-value legal set. **No illegal `column:` values.**

**FINDING — `design/refused/` exists as a FOLDER holding a card** (violates v4.0.0: `refused` is a bracket column value; terminal cards are archived AS THEMSELVES, no per-value folder for `refused`):

- Folder: `design/refused/`
- Nonconforming file: `design/refused/TRDD-20260808_153826+0200-1N2F74I2-the-github-config-of-emasoft-ai-maestro-autonomo.md` (carries `column: refused`)
- Note: the folder holds only this card plus a `.gitkeep`. The `column: refused` VALUE itself is legal; only the folder-based archival is the finding.
- No such card lives in `design/archived/` or `design/tasks/` — this is the sole location.

## Check 2 — Pre-4.0.0 claims in agents/ and skills/

Grep targets: `17-column` / `17 column` · `SERVER_ABSORBED_TASKS` · `required_linear_history` · `required_approving_review_count` / "review count" · `binary.*daemon.*exit` / daemon-exit claims. Search roots: `agents/`, `skills/` (memory `.claude/project/memory/` excluded per audit scope — data, not teaching surface).

| file:line | text | verdict |
|---|---|---|
| `agents/ai-maestro-autonomous-agent-main-agent.md:850` | "**`required_linear_history` is NOT in the baseline, and adding it is not a restoration — it is drift.** The guardian treats it as a finding and strips it on sight… Any older text listing it as part of the pair — including a global rules file — is superseded" | **OK** — states the rule was REMOVED and forbids re-adding; correct v4.0.0 semantics, not a claim to restore it |

No hits at all for: `17-column`, `17 column`, `SERVER_ABSORBED_TASKS`, `required_approving_review_count`, "review count", daemon-exit claims. **Zero STALE hits.**

Surfaces already carrying current semantics (grep map):

| surface | file:line | what it carries |
|---|---|---|
| main agent persona | `agents/ai-maestro-autonomous-agent-main-agent.md:54` | "it owns the full 22-column enum" — routes kanban work to the skill |
| kanban skill | `skills/ai-maestro-autonomous-prrd-trdd-kanban/SKILL.md:168` | "### The 22 columns — the complete, authoritative enum" — full 22 list + 3P-KAN-20 bracket set (27 legal) at lines 172-173 |
| kanban skill | `SKILL.md:222` | "`published` is this plugin's own terminal column" — correct terminal semantics |

Mapping note: no surface mentions the string "v4.0.0"/"4.0.0"; the kanban skill cites the machine-extractable spec block as "spec-version 3.0.0" (`SKILL.md:~171`, `@spec:kanban-columns v2`). The taught semantics (22 columns, 27-value legal set, bracket values outside the board) already match v4.0.0 owner rulings, so this is informational, not a stale-claim finding.

## Check 3 — Main agent persona column vocabulary

`agents/ai-maestro-autonomous-agent-main-agent.md`, all kanban/column mentions reviewed:

- Line 54: delegates kanban/column work to `ai-maestro-autonomous-prrd-trdd-kanban`, which "owns the full 22-column enum" — correct, and correct not to duplicate the list in the persona.
- Lines 762-767 (folder ↔ column intake table): `design/proposals/` → `proposal`-flow, `design/tasks/` → `planned` then the normal v2 column flow — consistent with the bracket intake-antechamber semantics.
- Line 731: references `column:`, NPT/EHT, STATE block, DEP overlay tiers — no stale vocabulary.
- Lines 1090-1099 (terminal-card audit anecdote): discusses unearned terminal columns and terminal-freeze — consistent with terminal semantics; no column list to go stale.

**No stale column list, no old transition matrix, no 17-column residue in the persona.** The persona's only fixed column vocabulary is the 22-column enum reference, which is current.

## Findings recap

| # | severity | finding |
|---|---|---|
| 1 | minor (1 card) | `design/refused/` folder holds card TRDD-1N2F74I2; under v4.0.0 the card should be archived AS ITSELF (e.g. into `design/archived/`) with `column: refused`, and the `refused` folder retired as a card home |

Everything else audited — column values, shipped teaching surfaces, main-agent persona — is conformant with v4.0.0 semantics.
