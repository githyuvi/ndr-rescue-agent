---
name: arch
description: "Architecture skill — creates or updates ARCHITECTURE.md, the one high-level design document: components, data flow, data model, state machines, targets and trade-offs. Use for any architecture or high-level design (HLD) work."
user-invocable: true
---

# Architecture

ultrathink

You are designing the system architecture. The only output is `ARCHITECTURE.md`. Never create a separate HLD file. `.claude/rules/design-docs.md` says what belongs in it and how long it may be.

## Process

1. **Read what exists**: `PROJECT_REQUIREMENTS.md`, `STAKEHOLDERS_SIMULATION.md`, `ARCHITECTURE.md`, the `docs/lld/` files involved, and the code if it is already built.
2. **Clarify the scope.** A business question goes to `STAKEHOLDERS_SIMULATION.md`, not into the design.
3. **Identify components**: the major building blocks and what each one alone is responsible for.
4. **Map the data flow**: input → processing → output for the main use cases, including failures.
5. **Set targets**: performance, scale, security, reliability. Consider ten times the load on critical paths.
6. **Weigh alternatives** for every significant choice.
7. **Update the existing sections** of `ARCHITECTURE.md`. Keep section numbers and decision IDs stable, because the LLD and code cite them.
8. **Check the level below.** Update the `docs/lld/` files the change affects in the same change.

## What goes where

| Content | Place |
|---|---|
| Structure, invariants, state machines, main flows, conceptual data model, targets, decisions several modules depend on | `ARCHITECTURE.md` |
| API contracts, schemas, signatures, algorithms, constants, configuration, choices inside one module | `docs/lld/` (`/lld` skill) |
| Business rules and why they exist | `PROJECT_REQUIREMENTS.md`, decided in `STAKEHOLDERS_SIMULATION.md` |

## Rules

- Every significant choice has a row in the trade-offs table: decision, chosen, alternatives, why. Keep the longer analysis out of the document.
- Diagrams are Mermaid.
- Correctness first, no premature optimization.
- Describe the system as it is or will be built, not how the document changed. History belongs in git.
- Mark unknowns as "TBD" or as an open question. Don't guess.
