---
paths:
  - "/STAKEHOLDERS_SIMULATION.md"
---

# Stakeholder decision entries

- Each entry has: ID (`SD-01`, `SD-02`, …), date, stakeholder role, question, context and evidence, options, recommendation, decision, status, and where it is applied.
- Status is one of:
  - **Open**: question only.
  - **Proposed**: Claude's recommendation, not yet accepted.
  - **Decided**: the user, acting as the stakeholder, accepted, changed or rejected it.
- Technical choices do not belong here. They go in `ARCHITECTURE.md` §12, or `docs/lld/README.md` §8 if they affect one module only.
- When a decision changes, update every place that cites its ID in the same change.
