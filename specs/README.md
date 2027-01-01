# Specifications

This folder links the specification documents to code and tests. It holds no rules of its own.

| Fact | Source of truth | Link file |
|---|---|---|
| What an invariant says | The table in [design Section 4.2](../docs/design/O2C_DESIGN.md#42-invariants) | [invariants.toml](invariants.toml): where it is enforced, which tests verify it, or the reason there is no test |
| What a use case or business rule says | [REQUIREMENTS.md](../docs/requirements/REQUIREMENTS.md) | [traceability.toml](traceability.toml): its acceptance criteria, invariants and implementing code |
| Which test verifies an acceptance criterion | The `Test` column in the same requirements file | Checked directly against the test sources |

`tools/validate_specs.py` fails the build when an ID in a document has no entry here, an entry points at a file, symbol or test that no longer exists, or an entry has neither a test nor a stated gap. It checks that links resolve. It does not prove that a test really exercises the invariant; that stays a review question.

Links use `path#symbol`: the file must exist and contain the symbol text. Files are TOML so the checker needs only the Python standard library (3.11 or newer).
