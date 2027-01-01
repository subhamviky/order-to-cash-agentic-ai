# Changelog

Newest first. [Keep a Changelog](https://keepachangelog.com). Released by commit and Cloud Run revision.

## 1 January 2027: E2A v1.30.0 and A2C v1.25.1
### Changed
- Pin `e2a-framework` and `e2a-adapters` to `v1.30.0`, `e2a-managed-providers` to `v0.8.2`, and A2C workflows (`aidlc-change.yml`, `aidlc-scaffold.yml`, `aidlc-verify.yml`) to `v1.25.1`.

## 1 January 2027
### Changed
- Move A2C reusable workflows (`aidlc-change.yml`, `aidlc-scaffold.yml`, `aidlc-verify.yml`) to `v1.25.0`.

## 31 December 2026: CODEOWNERS
### Added
- `.github/CODEOWNERS` (`* @subhamviky`) so changes to `coding_convention.toml`, CI and service files require owner review when enabled in a branch ruleset.

## 31 December 2026: the gate will block
### Changed
- **From 14 January 2027 the `aidlc-verify` gate fails a pull request** whose changed Python functions miss the coding standard (`enforcement = "block"`). Until then it reports, as before.
- `aidlc-change` and `aidlc-scaffold` move to A2C v1.24.0, so new code is generated in the convention the gate checks.
- The gate moves to A2C v1.24.0. `specs-ci` runs on every pull request, so it can be made a required check.

## 31 December 2026: call signatures
### Changed
- `O2CAssistant.handle` and `handle_traced` take one `AssistantQuery` in place of six arguments. Code that calls them in Python must wrap its arguments; the HTTP API is the same. Tests changed only in how they call, with every expected value kept.

## 31 December 2026
### Changed
- The run state is typed (`O2CState`), and the agent and workflow hooks have complete types. The local tools take `tool_input`, the MCP route takes `mcp_request` (`openapi.json` is the same). No behaviour, stored key, field, API or event changed.
- The `aidlc-verify` workflow moves to A2C v1.22.1, so the gate now checks changed Python functions against `coding_convention.toml` (`warn`). `aidlc-change` and `aidlc-scaffold` stay on v1.21.0.

### Added
- [Requirements](docs/requirements/REQUIREMENTS.md) (use cases, business rules, acceptance criteria), [`specs/`](specs/README.md) linking them and the invariants to code and tests, `tools/validate_specs.py` and the `specs-ci` workflow. They describe the service as it is.
- `o2c-agent-service/coding_convention.toml` (`e2a-default`, `warn`), a root `AGENTS.md` and `CLAUDE.md`, and the [coding standard](https://github.com/subhamviky/e2a-framework/blob/main/docs/coding-standard.md) in the README and design document. No service code changed, and nothing is checked against the convention yet.
- `tests/test_stored_contracts.py`: record keys, field names, ids, fingerprints, approval state and the order event, compared with literal values.

## 29 December 2026
### Added
- **The user confirms every order before anything is reserved or charged.** The model reads the order from free text, and a misread quantity below the approval limit was paid unseen. `POST /api/v1/assistant` now answers an order with `AWAITING_CONFIRMATION`, a `confirmation_id` and the customer, product, quantity and price in `to_confirm`. `POST /api/v1/confirmations/{id}/confirm` executes exactly those values, once, and only for the user who asked. A large order then waits for a finance approver as before. See [ADR 0013](docs/engineering/adr/0013-user-confirms-an-order-read-from-text.md).
  - **Behaviour change for clients:** the first answer has no `order` any more. Send the confirmation.
  - A confirmation ends after 30 minutes (`confirmation.expires_after_minutes` in `policies/governance.yaml`), and another catalog price needs a new one.
  - Approvals that are waiting when this is deployed are refused: send those orders again.
  - API Gateway needs its configuration deployed again for the new route.

### Changed
- Pin E2A to v1.28.0 (its adapters stay at 1.17.0, from the same tag), optional managed providers to v0.7.0 and `capability-oriented-dsa` from v0.2.0 to v0.3.2. No service code changed.
- From E2A v1.28.0: a material tool call whose payload holds a masked value is not sent, and its outcome is `NOT_COMMITTED`.
- From managed providers v0.7.0, when the Gemini profile is used: e-mail addresses, card numbers and phone numbers are masked in log entries too. A numeric identifier of 13 to 19 digits can be masked with them.
- The `aidlc-verify`, `aidlc-scaffold` and `aidlc-change` workflows move to A2C v1.21.0. A label is now an allowance only when a maintainer who did not open the pull request set it after the last push. `aidlc-change` runs the tests in a job without write access, and a failing test ends the run.

## 28 December 2026
### Added
- **An approval that nobody decides in time expires.** After `approval.expires_after_hours` in `policies/governance.yaml` (24), it is listed as `EXPIRED` and a decision gets `410`. Nothing was reserved or charged. The same order, sent again with the same key, opens a new approval. An `Approval` has the new field `expires_at`. Approvals that already wait have no limit and work as before.

### Changed
- Pin E2A to v1.27.0, its adapters to 1.17.0 (same tag) and optional managed providers to v0.6.1.
- **MCP `tools/list` returns `{"tools": [...]}`, the protocol's own form.** It was a bare list. A client written for the old form must read `result.tools`.
- **A material call is sent again after a lost answer only because its receiver de-duplicates.** E2A now sends it once, unless the tool says that its receiver honours the idempotency key. The settlement and stock tools say so.
- E2A's firewall searches every text field of the request, not only the question. A repeated order keeps its one approval, as one atomic create.

## 24 December 2026
### Changed
- Pin E2A to v1.22.0, its adapters to 1.14.0 (same tag) and optional managed providers to v0.4.1. No service code changed.
- **Approvals.** An approval covers one posting step, and a decision is refused when the request names no requester. This service always names the signed-in user, so its approvals work as before. An agent that the tool policy does not name gets no tool; every agent here that uses a tool is named.
- **Order events that cannot be published step aside.** After ten attempts (and one hour while the broker itself fails), such an event is parked, and the events behind it go out. `POST /internal/events/publish` also returns `errors` and `parked`: set an alert on `parked`.
- A service token goes only to the exact scheme, host and port that is configured. A tool without a transport is refused instead of reporting a success, and retrieval needs a tenant.
- Pin E2A to v1.20.2, its adapters to 1.13.1 (same tag) and optional managed providers to v0.3.3. No service code changed.
- The Firestore stores now recognise their own write when the database's answer was lost, so a saved write is not reported as a conflict. Each write stores one extra field; existing data needs no change.
- From the same releases, for the workflow: a step that fails after its own posting no longer frees the request key, a failed step ends the workflow, and a request cannot approve itself. The approval store keeps the new checkpoint field; approvals that are already waiting still resume.

## 22 December 2026
### Added
- **The published API contract (`o2c-agent-service/api/`):**
  - `openapi.json` is the app's own OpenAPI document, written by `scripts/export_openapi.py`.
  - `examples.json` holds eleven synthetic requests: placing an order, one above the approval limit, finance questions, approvals, an order read and recovery, and MCP `tools/list` / `tools/call`.
  - `tests/test_api_contract.py` fails while the committed document differs from the app's. It also checks that the routes it finds are the documented operations, and that every example's parameters are documented and its body is accepted by the route's own model, without running a handler.
  - The showcase's API request builder reads both files at a pinned commit.

## 19 December 2026
### Changed
- Pin E2A and adapters to v1.18.0 and optional managed providers to v0.2.7. The approvals index re-exports `e2a.PagedIndex`. `build_o2c_llm` keeps its simulated rules and delegates profile selection to `e2a.build_profile_llm`.

## 30 November 2026
### Changed
- The daily par-level restock also runs from the scheduled job (`/internal/jobs/scheduled`, key `restock`), not only at instance start-up: a scheduler call every few minutes keeps an instance warm, so a start-up-only restock never fired (found 29 November). Off unless `O2C_DAILY_RESTOCK=true`.

## 28 November 2026
### Added
- Engineering records (`docs/engineering/`).

## 27 November 2026 (GCP-02 Phase B)
### Added
- Correlation id forwarded on calls to settlement and reconciliation.
- `InventoryStore.top_up` and `O2C_DAILY_RESTOCK`: a daily par-level restock for the demonstration landscape, on in the Terraform stack (`daily_restock = true`).

## 25 November 2026 (GCP-01)
### Added
- Google Cloud deployment: Firestore state, Pub/Sub order events, Cloud Scheduler sweep, identity at ingress.

## Earlier
- Order recovery (keyed effects, RESERVING first, scheduled sweep); the completed project rebuilt from the spike on the E2A and A2C frameworks.
