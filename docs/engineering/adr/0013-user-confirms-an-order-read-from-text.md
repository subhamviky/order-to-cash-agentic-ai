# ADR 0013: The user confirms an order that a model read from free text, before anything is reserved or charged

- **Status:** Accepted
- **Date:** 2026-12-29
- **Deciders:** repository owner

## Context

The intake agent reads the customer, the product and the quantity from free text. The catalog shows that they exist, and the price comes from the catalog, but nothing shows that they are what the user meant. Below the approval threshold nobody looked at them: a quantity that the model misread was paid.

## Options considered

A) Store the order as the model read it, show it with its price, and execute it only when the same user confirms it. B) An order form with fields, so that no model reads the order. C) Pay at once when the quantity appears in the user's text.

C fails for "two dozen" and for "not 10 but 5". B gives up ordering in plain language. E2A's approval cannot be used for A: it asks for a second person, and here the requester decides.

## Decision

A, for every order. An order above the threshold then waits for a finance approver as before (ADR 0006).

- **Two workflows.** `O2CWorkflow` reads the request and changes nothing. `OrderWorkflow` runs the confirmed order under one idempotency claim and has no model step.
- **A confirmation never changes what it asks.** Another price or a later request gets a new id, so an id always means the values that the user saw.
- **The last check is in the agent that posts.** `OrderExecutionAgent` refuses an order without a confirmed amount, or with another price than the confirmed one.

## Consequences

- Invariant I-9: nothing is reserved or charged for an order that its user has not confirmed, at the price they saw.
- Placing an order takes one more call. A client that expects an `order` in the first answer has to send the confirmation.
- A confirmation ends after `confirmation.expires_after_minutes` in `policies/governance.yaml`. An unconfirmed order has no order number and no event.
- Approvals that were waiting when this was deployed were never confirmed. They are refused with `NOT_CONFIRMED`, and the order has to be sent again.
- A confirmation shows that the user accepted the values. It does not show that they read them carefully.
