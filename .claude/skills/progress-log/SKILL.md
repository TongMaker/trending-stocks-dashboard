---
name: progress-log
description: Keep .claude/PROGRESS.md (the project's memory across sessions) current. Use at the end of any change that alters live behaviour, research results, allocations or the dashboard, and read its "Current state" at the start of a session instead of re-deriving history.
---
# Progress log (`.claude/PROGRESS.md`)

Read first: only the **Current state** block (top ~15 lines). Read the rest only when the history matters.

After a change:
1. **Current state** — rewrite in place (date, live methods + allocations + env vars, dashboard, evidence,
   open items). Keep it ≤ 15 lines; it is what the next session reads.
2. **Timeline** — append one row: `| n | change | result / decision |`. One line, numbers over adjectives.
3. **Research results** — when research ran, add or replace a small table: candidate · IS net · OOS net · note.
   Quote OOS as the fair test; full-year numbers include the in-sample months.
4. Commit with the code change it describes (same commit when possible).

Style: facts and numbers, honest about losses and small samples, no marketing. Never paste keys, account
ids or personal data. Do not duplicate CLAUDE.md (that is the map; this is the history).
