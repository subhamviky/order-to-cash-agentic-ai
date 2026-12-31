# Agent guide: order-to-cash-agentic-ai

For coding agents and new contributors. This file is a map. It links to the authoritative documents and does not repeat them.

## What this repository is
`o2c-agent-service` takes orders and questions in natural language. Models read and phrase; code decides price, limits, stock, approval and money, and settlement-service moves the money. It is an architecture reference implementation with no production claims.

## Where the truth lives
| Question | Authoritative document |
|---|---|
| What must the system do? (use cases UC, business rules BR, acceptance criteria AC) | [docs/requirements/REQUIREMENTS.md](docs/requirements/REQUIREMENTS.md) |
| What must always hold? (invariants I-1 to I-9) and how is the system built? | [docs/design/O2C_DESIGN.md](docs/design/O2C_DESIGN.md), section 4.2 for the invariants |
| Why was it built this way? | [docs/engineering/adr/](docs/engineering/adr/) |
| Security, data classification, operations | [docs/engineering/security/](docs/engineering/security/), [docs/engineering/operations/](docs/engineering/operations/) |
| Limits, thresholds, roles and tools | [o2c-agent-service/policies/governance.yaml](o2c-agent-service/policies/governance.yaml) |
| Which requirement or invariant is enforced where, and verified by which test? | [specs/](specs/README.md) |
| Framework rules (lifecycle, idempotency, governed actions) | The E2A [engineering constitution](https://github.com/subhamviky/e2a-framework/blob/main/docs/constitution.md) (principles C-1 to C-9). Applications may add principles; they may not weaken them. |

If two documents disagree, say so in your change and fix the documentation; do not pick silently.

## How code is written here
Full standard: [coding standard](https://github.com/subhamviky/e2a-framework/blob/main/docs/coding-standard.md). Names for this service: [`coding_convention.toml`](o2c-agent-service/coding_convention.toml).

State
- Pass request data through parameters: `ctx` (read-only) and a typed state. Never store it on `self`.
- `self` holds only what belongs to the class for its whole life: clients, stores, limits, settings, locks.
- Return one result. If a method handles several items, return `data`, `failed_keys` and `messages`.
- At most five parameters besides `self` and `ctx`. Above that, use a typed state or a frozen dataclass.
- Never rename an E2A hook parameter, a state field, or a stored or public name.

Names
- keys: `order_keys` | table: `order_list` | table by key: `orders_by_key`
- structure: `order_state` or `order` | changed by the method: `order_draft` | context: `ctx`
- output: `result.data`, `result.failed_keys`, `result.messages`
- local: `total_amount` | class-wide: `self._limits` | constant: `MAX_ITEMS`
- No single letters or generic names such as `data`, `raw` or `item` for parameters.

Working order
1. Read the requirement or invariant. If behaviour changes, change that text first and get it agreed.
2. Write the code and the test, and link them in [`specs/`](specs/README.md).
3. Update the README, design documents and changelog.
4. Run the verify commands below.

Existing code: apply this to what you add or change. Do not rename other code on the way.

## Rules for changes
1. **Spec first.** Read the use case, rules and invariants your change touches. If behaviour changes, change the requirement or design document in the same change.
2. **Never weaken an invariant.** An exception needs a new decision record and a changed invariant, reviewed by a person.
3. **A model proposes; rules decide.** No model output sets a price, moves stock or money, or decides an approval. The user confirms every order (I-9).
4. **Reuse the framework.** Claims, checkpoints, stores, governance stages and identity come from E2A. Do not re-implement them.
5. **Every acceptance criterion has a test.** Add or update the test, then update [specs/traceability.toml](specs/traceability.toml) and [specs/invariants.toml](specs/invariants.toml).
6. **No secrets, project IDs, account IDs or personal data** in code, docs, tests or logs. Do not copy limits or amounts into new documents.
7. Do not edit the generated `AGENTS.md`, `CLAUDE.md` or `.a2c/` inside `o2c-agent-service/`.

## Verify before you finish
```bash
python tools/validate_specs.py                              # links between specs, code and tests
python -m unittest discover -s tools -p "test_validate_specs.py"
(cd o2c-agent-service && poetry install && poetry run pytest -q && poetry run python -m e2a.conformance --strict src)
(cd o2c-agent-service && poetry run python -m o2c_agent_service.release.gate --skip-tests)
```
CI runs the tests again with state in the Firestore emulator and events in the Pub/Sub emulator. Every pull request also runs `aidlc-verify`; a change to agent rule files, CI or dependencies needs a label from a maintainer. Do not set it yourself.

## Known gaps
[Section 5 of the requirements](docs/requirements/REQUIREMENTS.md#5-parts-of-rules-that-no-test-covers) names the parts of rules that no test covers. A passing link check does not prove that a test exercises a rule.
