# Order-to-Cash Agentic AI Platform

**Related concrete-agent implementation reference:** [Business case, use cases, HLD/LLD, security, tests and evidence limits](https://github.com/subhamviky/e2a-managed-providers/blob/main/docs/design/CONCRETE_AGENTS_DESIGN.md). The Order-to-Cash application can consume governed agent capabilities, but the separate synthetic concrete-agent examples are not evidence of live integration or autonomous order mutations.

**Reading paths by role:** [applied AI architect or specialist solutions architect, forward deployed or applied AI engineer, or agentic AI platform architect, including charges, settlement and payment platforms](https://github.com/subhamviky/enterprise-agentic-showcase/blob/main/docs/PORTFOLIO_ARCHITECTURE_AND_NAVIGATION.md#start-here-choose-a-reading-path) — one shared professional foundation, three routes through the repositories.

**See it in action:** [follow one order from payment to a closed reconciliation exception](https://subhamviky.github.io/enterprise-agentic-showcase/payments-reconciliation/) (a recorded run on Google Cloud, synthetic data).

![Order-to-Cash Agentic AI Platform](docs/assets/order-to-cash-banner.png)

> The natural-language front door of the Order-to-Cash landscape. Sales, finance and approvers
> talk to one assistant; agents understand the request, but every material action runs through
> governed tools with typed outcomes against the two systems of record.

<!-- e2a-docs-link -->

**Framework documentation:** this project is built on E2A. [Enterprise-to-Agentic (E2A) Framework](https://subhamviky.github.io/e2a-docs/) · [E2A Core](https://subhamviky.github.io/e2a-docs/core/) · [How-to guides](https://subhamviky.github.io/e2a-docs/core/guides/) · [Providers](https://subhamviky.github.io/e2a-docs/providers/)

<!-- /e2a-docs-link -->

<!-- design-docs-link -->

**Design documents:** [this repository's design documents, Markdown and PDF](#design-documents) · [every design document across the portfolio](https://github.com/subhamviky/subhamviky/blob/main/DESIGN_DOCUMENTS.md)

<!-- /design-docs-link -->

## From spike to frameworks to project

This repository went through three stages. Each one is kept, so the path can be followed.

| Stage | Where | What happened |
|---|---|---|
| **1. Architectural spike** | branch [`spike/v1-original`](https://github.com/subhamviky/order-to-cash-agentic-ai/tree/spike/v1-original) (tag `spike-v1`) | A multi-agent design (router, specialists, critic) on LangGraph, Bedrock and OpenSearch, with policy-as-code for tools. It mapped the enterprise mental model onto agents (agent = microservice, RAG = query side, tool = idempotent action) and showed what that mapping needs: contracts every agent inherits, not conventions each one re-implements. |
| **2. Frameworks** | [E2A](https://github.com/subhamviky/e2a-framework) ([challenges handled](https://github.com/subhamviky/e2a-framework#challenges-handled-at-a-glance)) · [A2C · G2C · P0](https://github.com/subhamviky/a2c-framework) ([challenges handled](https://github.com/subhamviky/a2c-framework#challenges-handled-at-a-glance)) · [Capability-Oriented DSA](https://github.com/subhamviky/capability-oriented-dsa) | Those contracts became E2A (`BaseAgent`, `BaseWorkflow`, RAG, tools, MCP, governance, validation, release pipeline); generation became G2C, P0 and A2C; delivery became the AI-DLC pipeline and its release gates. |
| **3. Completed project** | **`main`** (this branch) | The spike rebuilt by **consuming** those frameworks, and connected to the other two projects as real systems of record. |

### What changed between the spike and `main`

| In the spike | In `main` | Framework that made the difference |
|---|---|---|
| LangGraph state machine with five agents | One E2A workflow of declared steps: router (G2C-generated skeleton) → intake → the specialist (finance, knowledge). An order is shown to its user, who confirms it; a second workflow then executes the stored values under one idempotency claim, and an approval resumes it at its paused step | E2A `BaseWorkflow` (`Steps`, `resume`), `BaseAgent` |
| Bedrock models | E2A `SimulatedLLMService` behind the same boundary; every model output is checked before use | E2A LLM service boundary |
| OpenSearch hybrid search | BM25 + vectors with reciprocal rank fusion, re-ranked by a governed `TOP_K`; answers must cite and be grounded; one embedding model and one index shared by both sides | E2A `RAGPipeline` (embedding and index ports); DSA `TOP_K` |
| `governance.yaml` tool matrix | Kept and extended: entitlements, tool allow-list, approval threshold with four eyes, firewall, PII redaction, capacity, as ordered governance stages with typed refusals | E2A `BaseGovernanceFramework` (stages), `BaseValidationService` |
| Lambda tool microservices | Governed tools with typed outcomes calling the **real** settlement and reconciliation services, reads through `io_read` and payments through `io_modify`; an unknown outcome is recovered with the same idempotency key, never charged twice | E2A `BaseToolService`, `BaseMCPServer`, `BaseReconciliationService` |
| AWS deployment | Google Cloud, as Terraform only; container image built and smoke-tested in CI; an AI-DLC release gate (seven stages, RAGAS gate, red team) decides what ships | A2C GCP landing zone; E2A `BasePipeline` |

## Google Cloud — hub design note GCP-01

O2C has always run on Google Cloud. For the landscape, `o2c-agent-service/infra` takes variables; their defaults keep the full setup.

| | Full setup (defaults) | Landscape ([`deploy/gcp/binding.vars`](deploy/gcp/binding.vars)) |
|---|---|---|
| State | its own Firestore database, PITR, delete protection | the project's one database, `(default)`, shared by the landscape; O2C's documents in collection `o2c` |
| Images | its own Artifact Registry repository | the landscape's one repository |
| Schedules | two Cloud Scheduler jobs (events every minute, recovery every five) | one job calling `POST /internal/jobs/scheduled`, which does both (the landscape has three jobs) |
| Who calls | API Gateway verifies an Identity Platform token (`gcp_api_gateway`) | Cloud Run IAM verifies the caller's Google ID token (`gcp_cloud_run`, E2A v1.11.0); the deployment grants each caller its tenants and roles (`identity_subject_roles`) |
| Calls to settlement and reconciliation | Google ID token exchanged for an Entra token | the Google ID token itself (`workload_identity = "gcp_id_token"`), checked by the targets' Cloud Run IAM |
| Model | E2A's simulated model | simulated, or Gemini through the Gemini Developer API (`llm_profile = "gemini_api"`; the image built with `--build-arg POETRY_EXTRAS=gemini`, the key in Secret Manager) |
| Instances | up to 3 | 1 |

The model is chosen by `E2A_PROVIDER_PROFILE` (`build_o2c_llm()`); the agents and their output checks do not change. `infra/tests/gcp.tftest.hcl` plans the landscape variant against a mock provider. **Verified in the cloud on 25 November 2026:** the landscape variant ran on Cloud Run with its state in the shared Firestore database; two orders were accepted, reserved stock and were paid through the deployed settlement service with Google ID tokens; the first start found that a Firestore grant conditioned on a database name was denied on the shared database, now fixed (design document, Section 5.8).

## The project

| Service | Stack | Role |
|---|---|---|
| `o2c-agent-service` | Python 3.12, FastAPI, E2A, DSA; Cloud Run (Terraform) | Orders that their user confirms, with human approval above a limit, payment status, payment exceptions, policy answers; MCP tools |

**Its place in the landscape:** places orders as settlements in [financial-settlement-platform](https://github.com/subhamviky/financial-settlement-platform) and reads open exceptions from [payment-reconciliation-engine](https://github.com/subhamviky/payment-reconciliation-engine). The `landscape-demo` workflow runs all three projects together in sixteen checked steps, from an order in plain language to a write-off in the settlement ledger.

## Shared framework capabilities

The current service pins [E2A v1.28.0](https://github.com/subhamviky/e2a-framework/tree/v1.28.0) and optional managed providers v0.7.0. [`services/paged_index.py`](o2c-agent-service/src/o2c_agent_service/services/paged_index.py) is a compatibility re-export of `e2a.PagedIndex`: the application supplies its transactional store and retains its existing index keys, page shape and CAS behavior. [`build_o2c_llm`](o2c-agent-service/src/o2c_agent_service/services/llm.py) delegates profile selection to `e2a.build_profile_llm`, retaining its own simulation rules and lazy provider binding. Order policy, approvals, recovery and domain state remain application-owned.

[Current framework compatibility guide](https://github.com/subhamviky/e2a-framework/blob/main/docs/adaptive-compatibility.md).

## Design

The full design (HLD and LLD) of `o2c-agent-service` is in [`docs/design/`](docs/design/README.md): [Markdown](docs/design/O2C_DESIGN.md) with diagrams, and a [PDF copy](docs/design/O2C_Design_Document.pdf).

## Evidence

Verified in CI (`o2c-ci`) on every push: the test suite, the AI-DLC release gate, Terraform `fmt`/`validate`/`test`, and the container image. `landscape-demo` runs the three projects together on demand. On 25 November 2026 the landscape variant also ran on Google Cloud (Cloud Run, shared Firestore; see the Google Cloud section above). The model there, and in CI, is E2A's simulated model: no live model has been evaluated for O2C, and nothing here is a production claim. This is an architecture reference implementation.

## How code is written here

Work is spec first: a change of behaviour starts with its requirement or invariant and its test. Methods take request data as parameters (`ctx` and typed state), never from `self`, and names follow one convention, set in [`coding_convention.toml`](o2c-agent-service/coding_convention.toml) (`e2a-default`, `block` from 14 January 2027). The [coding standard](https://github.com/subhamviky/e2a-framework/blob/main/docs/coding-standard.md) applies to new and changed code; existing code is not renamed on the way. The pull request gate checks changed Python functions against it: until 14 January 2027 it warns, and from then it fails the pull request.

## Specifications and agent guide

[`AGENTS.md`](AGENTS.md) tells a coding agent or a new contributor which documents are authoritative, the rules for changes and the checks to run. The [requirements](docs/requirements/REQUIREMENTS.md) and the invariants in the [design document](docs/design/O2C_DESIGN.md#42-invariants) are linked to code and tests in [`specs/`](specs/README.md); `tools/validate_specs.py` runs in CI (`specs-ci`) and fails when a link breaks.

## Branches and tags

| Branch / tag | Purpose |
|---|---|
| `main` | The completed project, built on the framework family. |
| `spike/v1-original` · tag `spike-v1` | The architectural spike, frozen. `spike-v1` is the untouched snapshot. |
| `aidlc/o2c-agent-service` | The scaffold exactly as the AI-DLC pipeline generated it. |

**Changes after the build:** `o2c-agent-service` carries standing context for coding agents (`AGENTS.md`, `CLAUDE.md` and Copilot instructions, generated by A2C), and every pull request runs the A2C [`aidlc-verify`](.github/workflows/aidlc-verify.yml) gate, whoever wrote the change: a person, `aidlc-change` or a managed coding agent ([design, Section 13.1](docs/design/O2C_DESIGN.md#131-changes-after-the-build-the-aidlc-verify-gate)). The `aidlc-verify` workflow is pinned to A2C v1.24.0.

**What building it fed back:** building this landscape (this project with settlement and reconciliation) led to A2C v1.1.2, "Fixes from the Order-to-Cash projects" (author, service port, Lambda entry point, GCP instance limit); A2C v1.7.0 made retries safe by default, so this service declares its call idempotent. See [the services the AI-DLC pipeline scaffolded and what each changed](https://github.com/subhamviky/a2c-framework#used-to-build-the-finance-portfolio-and-what-each-build-changed).

<!-- design-docs:begin -->
## Design documents

Each design document is Markdown here, with a PDF copy to view or download where one exists.

| Document | Read | PDF |
|---|---|---|
| Order-to-cash design (HLD and LLD) | [Markdown](docs/design/O2C_DESIGN.md) | [View](docs/design/O2C_Design_Document.pdf) · [Download](https://github.com/subhamviky/order-to-cash-agentic-ai/raw/main/docs/design/O2C_Design_Document.pdf) |
| **Records:** Engineering records (ADRs, security, operations) | [Folder](docs/engineering/) | [View](docs/engineering/Order-to-Cash_Assistant_Engineering_Records.pdf) · [Download](https://github.com/subhamviky/order-to-cash-agentic-ai/raw/main/docs/engineering/Order-to-Cash_Assistant_Engineering_Records.pdf) |

Every design document across the portfolio, in one table: [design document index](https://github.com/subhamviky/subhamviky/blob/main/DESIGN_DOCUMENTS.md).
<!-- design-docs:end -->
