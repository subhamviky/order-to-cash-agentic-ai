# Changelog

Newest first. [Keep a Changelog](https://keepachangelog.com). Released by commit and Cloud Run revision.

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
