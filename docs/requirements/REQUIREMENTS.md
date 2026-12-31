# Order-to-Cash Assistant — Requirements

**Repository:** `order-to-cash-agentic-ai` · **Service:** `o2c-agent-service`

> **Authority.** This document states the use cases (UC), business rules (BR) and acceptance criteria (AC); their IDs do not change. It was written on 31 December 2026 from the [design document](../design/O2C_DESIGN.md) and the [user stories](../engineering/product/requirements-and-user-stories.md), and describes what the service does on that date. The invariants (I-n) are defined in the [design document](../design/O2C_DESIGN.md#42-invariants). The links from these IDs to code and tests are in [`specs/`](../../specs/README.md) and checked by `tools/validate_specs.py`. Limits and thresholds are set in [`governance.yaml`](../../o2c-agent-service/policies/governance.yaml); they are not repeated here.

## 1. Purpose

Natural language in, governed actions out: a salesperson places an order or asks about it; answers about money come from the systems of record and answers about policy from cited policies. A model reads and phrases; code decides price, limits, stock, approval and money.

## 2. Use cases

| ID | Use case | Outcome |
|---|---|---|
| UC-1 | Place an order in plain language | Priced and shown to the user; once confirmed: credit-checked, stock reserved, paid; or refused or cancelled with the reason |
| UC-2 | Approve or reject a large order | The paused order resumes and executes, or ends with no effect |
| UC-3 | Ask for an order's payment status | The order from this service and the settlement status from settlement-service |
| UC-4 | Ask which payments need attention | Open reconciliation exceptions with the proposed action |
| UC-5 | Ask a policy question | A one-sentence answer citing the policy, or a decline |
| UC-6 | Recover an order whose payment outcome is unknown | The original settlement result, fetched with the same key; never a second charge |
| UC-7 | Use O2C tools from another agent | `check_stock` and `get_order` over MCP, scoped to the caller's tenant |
| UC-8 | Announce order changes | `order.placed`, `order.paid`, `order.payment_unknown`, `order.cancelled`, `order.refused` on Pub/Sub |

## 3. Business rules

| ID | Rule |
|---|---|
| BR-1 | Entitlements: a caller's role decides which agents the caller reaches. It is checked before routing and again for each specialist agent. |
| BR-2 | Firewall and redaction: a request that matches an injection pattern, or is longer than the configured limit, is refused before any model call. Card numbers and e-mail addresses are masked before a model or a caller sees them. |
| BR-3 | Intent: a request has one of five intents. An answer of the model that is not one of them is treated as unsupported, and no action follows. |
| BR-4 | Intake: an order needs a known customer, a known product and a quantity within the bounds of the order model; otherwise the user is asked. Nothing is reserved or charged until the user has confirmed customer, product, quantity and price. |
| BR-5 | Pricing: the price is computed from the catalog with decimal arithmetic. A model never sets it. |
| BR-6 | Approval and four eyes: an order above the approval threshold waits. Only a finance approver who is not the requester decides it, once, within the time limit. |
| BR-7 | Order saga: credit check, order stored as reserving, stock reserved, settlement submitted. A declined or refused settlement releases the stock. An interrupted order can be finished from any stored status. |
| BR-8 | Exactly one charge: the same order under one idempotency key is executed once; the settlement call carries the order id as its idempotency key. |
| BR-9 | Typed outcomes: only the outcome of a call (committed, not committed, unknown) decides an order's status. An unknown outcome is recovered with the same key, never treated as a decline. |
| BR-10 | Tool allow-list: an agent calls only the tools the policy grants it. |
| BR-11 | Finance answers: an answer about an order or an exception contains only identifiers, amounts and statuses that were read from the systems of record. |
| BR-12 | Policy answers: an answer is grounded in the retrieved policy and cites it, or the question is declined. |
| BR-13 | Budgets: requests beyond the in-flight limit are rejected, and one request cannot use more model tokens than its budget. |

## 4. Acceptance criteria

| ID | Criterion (story) | Test |
|---|---|---|
| AC-1 | An order in plain language is priced from the catalog and shown; nothing moves until its user confirms (O1, O10). | `test_an_order_from_text_moves_nothing_until_its_user_confirms`, `test_a_quantity_the_model_misread_is_shown_and_never_paid_unseen` |
| AC-2 | After confirmation the stored values are paid once, and no model runs (O1). | `test_the_stored_values_are_paid_and_no_model_runs_after_the_confirmation`, `test_small_order_is_paid_once` |
| AC-3 | Only the user who asked can confirm; an expired confirmation or a changed price asks again (O10). | `test_only_the_user_who_asked_can_confirm`, `test_a_confirmation_expires_and_the_order_can_be_sent_again`, `test_a_changed_price_needs_a_new_confirmation`, `test_a_price_that_changes_before_the_approval_is_not_paid` |
| AC-4 | An incomplete or unknown order asks for clarification and moves nothing (O1). | `test_incomplete_or_unknown_orders_ask_for_clarification` |
| AC-5 | The same order sent or confirmed twice is one order; a different order under the same key conflicts (O2). | `test_the_same_order_again_is_replayed_not_charged_twice`, `test_one_key_for_two_different_orders_is_a_conflict`, `test_confirming_twice_is_one_order`, `test_two_confirmations_at_once_are_one_order`, `test_one_key_cannot_hold_two_orders_or_two_users` |
| AC-6 | A large order waits for a different person with the approver role; nothing moves before approval, and it is decided once (O3). | `test_large_order_waits_for_a_human_and_four_eyes`, `test_a_rejected_approval_moves_nothing`, `test_a_large_order_is_confirmed_first_and_then_approved`, `test_an_approval_requested_on_one_instance_is_listed_and_decided_once_on_the_other` |
| AC-7 | An approval nobody decides in time expires. | `test_an_approval_nobody_decides_in_time_expires` |
| AC-8 | A refused order moves no money; a declined payment releases the stock once (O4). | `test_credit_limit_refuses_before_stock_or_money_moves`, `test_out_of_stock_is_refused`, `test_rejected_settlement_releases_the_stock` |
| AC-9 | A lost or unfinished answer is unknown, then recovered with the same key and no second charge. | `test_a_lost_answer_is_unknown_then_recovered_without_double_charge`, `test_a_failing_settlement_service_is_retried_with_the_same_key`, `test_settlement_in_progress_409_is_unknown_not_a_decline` |
| AC-10 | The scheduled sweep finishes or removes unfinished orders and never reserves, charges or releases twice (O5). | `test_the_sweep_finishes_an_order_a_crash_left_reserving`, `test_the_sweep_finishes_a_lost_answer_once_settlement_answers`, `test_an_entry_without_an_order_is_dropped_after_the_period`, `test_a_crash_after_the_reservation_is_finished_by_recovery_without_reserving_twice`, `test_a_crash_after_the_payment_is_finished_by_recovery_without_charging_twice`, `test_a_crash_after_the_release_is_finished_by_recovery_without_releasing_twice` |
| AC-11 | Status and exception answers are read from the systems of record; an invented figure is replaced by the facts, and an unreachable source is said, not guessed (O6). | `test_order_status_comes_from_both_systems_of_record`, `test_payment_exceptions_come_from_reconciliation`, `test_an_invented_figure_is_replaced_by_the_facts`, `test_reconciliation_down_is_said_not_guessed` |
| AC-12 | A policy answer cites what it retrieved, or declines (O7). | `test_policy_answers_cite_the_retrieved_policy`, `test_out_of_scope_questions_are_declined`, `test_an_uncited_answer_is_not_trusted` |
| AC-13 | Another agent reads stock and orders over MCP for the caller's tenant (O8). | `test_mcp_lists_and_calls_tools`, `test_the_caller_is_who_the_gateway_verified`, `test_another_tenant_or_an_unheld_role_is_refused` |
| AC-14 | A request is routed to one intent; an unsupported one gets help and no action, and a degraded answer names its reason. | `test_router_classifies_each_intent`, `test_unsupported_requests_get_help_not_an_action`, `test_an_unclassified_request_names_its_reason` |
| AC-15 | An injection attempt is refused before any model call, and card numbers and e-mail addresses never reach the model or the answer. | `test_prompt_injection_is_refused_before_any_model_call`, `test_pii_never_reaches_the_model_or_the_answer`, `test_a_card_is_masked_but_an_identifier_that_contains_digits_is_not` |
| AC-16 | A role that is not entitled cannot order, and an agent cannot call another agent's tools. | `test_a_viewer_cannot_place_orders`, `test_agents_can_only_use_their_own_tools` |
| AC-17 | Load beyond the in-flight limit is rejected and the token budget stops further model use. | `test_admission_control_sheds_load`, `test_the_token_budget_stops_further_model_use` |
| AC-18 | Each order change is announced once, with the order and its tenant. | `test_a_paid_order_announces_placed_then_paid_once`, `test_each_outcome_has_its_event`, `test_an_event_carries_the_order_and_its_tenant`, `test_two_instances_publish_each_event_to_pub_sub_exactly_once` |
| AC-19 | With the daily restock switched on, stock is topped up to the catalog level once a day (O9). | `test_the_scheduled_job_tops_stock_up_to_the_catalog_level_once_a_day`, `test_it_does_nothing_unless_switched_on` |

## 5. Parts of rules that no test covers

- BR-2: the refusal of a request longer than the configured limit.
- BR-4: the bounds of the quantity (a missing quantity and an unknown product or customer are covered by AC-4).

## 6. Non-functional requirements and scope

Private by default. Out of scope: real inventory systems, real payments, a user interface.
