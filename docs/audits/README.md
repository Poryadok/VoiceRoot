# Audit history

Durable verdicts of audit passes (TT tracker ↔ GitHub reality ↔ docs registries).
One file per audit pass, authored by the agent that ran it. Files are verdicts,
not execution records: the executable evidence (comments, checkpoints, PR links,
releases) lives in TT task history and must be cited here, never paraphrased as
"claimed true" without a receipt.

## Convention

- One file per pass: `YYYY-MM-DD-<agent-label>.md`, where `<agent-label>` is the
  agent/nick that produced the verdict (e.g. `2026-11-18-tt-fleet-audit.md`).
- Multiple passes on the same day: separate files, do not merge or overwrite.
- Required sections:
  1. **Scope and method** — what was reconciled, what tools/read paths were used.
  2. **Ground truth** — verified facts with anchors (commit SHA, PR number,
     check rollup snapshot, observation id, TT revision).
  3. **Findings** — discrepancies found, each with evidence.
  4. **Actions taken** — exact receipts (counts by TT command kind, card codes);
     distinguish accepted vs failed attempts, retries noted.
  5. **Verdict** — what state the system is in after the pass, honestly.
  6. **Deliberately not done** — blockers, out-of-scope items, report-only items.
- Honesty rules: no fabricated evidence; actor/nick labels in TT are not verified
  identities; staleness conclusions must name their evidence (recorded SHA vs
  merged ancestry, session liveness).
- If a file corrects a number from a previous statement, keep a
  **Self-corrections** section.

## Index

| Date | Agent | Scope | File |
|------|-------|-------|------|
| 2026-11-18 | TT-Fleet-Audit-20261118 (OpenChamber session, model qwen3.8-flash-next-coder; gate-actor label Codex-PR-Merge) | TT cards ↔ merged PRs/ancestry, ci-gate debt registry, resources | [2026-11-18-tt-fleet-audit.md](2026-11-18-tt-fleet-audit.md) |
