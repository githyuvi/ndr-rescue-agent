---
paths:
  - "/PROJECT_REQUIREMENTS.md"
  - "/ARCHITECTURE.md"
  - "docs/lld/**/*.md"
---

# Design documents

## One level each

- `PROJECT_REQUIREMENTS.md`: what is needed and why. No design solutions.
- `ARCHITECTURE.md`: structure, invariants, state machines, main flows, targets, and decisions several modules depend on.
- `docs/lld/`: schemas, signatures, endpoints, constants, configuration, and choices inside one module (`docs/lld/README.md` §8).
- A lower document adds detail. It does not repeat, change or list exceptions to a higher one.
- There is no separate HLD. Use the `arch` skill for `ARCHITECTURE.md` and the `lld` skill for `docs/lld/`.

## `ARCHITECTURE.md`

- Must contain a Mermaid system diagram (components and data flow), the data model (entities, key fields, relationships) and a trade-offs table (decision, chosen, alternatives, why).
- Must not contain endpoint lists, signatures, constants or configuration tables.
- Keep it under about 7,000 words.
- Keep section numbers and decision IDs stable, because the LLD and code cite them.

## All of them

- Describe the system as it is. History belongs in git.
- Mark unknowns as "TBD". Don't guess.
