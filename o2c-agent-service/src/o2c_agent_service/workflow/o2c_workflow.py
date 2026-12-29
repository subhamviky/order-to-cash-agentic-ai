"""Two E2A BaseWorkflows (v1.2, design note 05): the model reads a request in one, money moves only in the other.

    O2CWorkflow     route   RouterAgent                       stops when the intent is UNSUPPORTED
                    intake  OrderIntakeAgent                  only for PLACE_ORDER, and always the last step:
                                                              the order is a proposal its user has to confirm
                    act     by intent: FinanceAgent | KnowledgeAgent     (reads only)

    OrderWorkflow   act     OrderExecutionAgent   (material)  the confirmed order; no model step

O2CWorkflow changes nothing, so it takes no idempotency claim. OrderWorkflow starts from the values the user
confirmed (services/assistant.py) and runs under ONE claim. Paused for approval, it is stored as a checkpoint (the
ApprovalStore); resume() continues at that step once a finance approver decides, under the same idempotency key.
"""
import hashlib
import json
import logging

from e2a import BaseWorkflow, ResumeRefused, Route, Step, Steps

from ..services.governance import GovernancePolicy


def order_fingerprint(state) -> str:
    """The business content of an order: who asks, for which customer, what and how many."""
    content = json.dumps({"tenant": state.get("tenant_id"), "user": state.get("user_id"),
                          "order": state.get("order_request")}, sort_keys=True)
    return hashlib.sha256(content.encode()).hexdigest()


def order_key(state) -> str:
    """Without a client Idempotency-Key, the same order by the same user is one order."""
    return "o2c-" + order_fingerprint(state)[:32]


class O2CWorkflow(BaseWorkflow):
    def __init__(self, router, intake, readers: dict) -> None:
        self.router, self.intake, self.readers = router, intake, readers

    def _build_workflow(self, ctx):
        return Steps(
            Step("route", self.router, stop_if=lambda s: s.get("intent") == "UNSUPPORTED"),
            Step("intake", self.intake, when=lambda s: s.get("intent") == "PLACE_ORDER", stop_if=lambda s: True),
            Route("act", by="intent", agents=self.readers),
        )

    def _generate_idempotency_key(self, state, ctx) -> str:
        return "o2c-" + hashlib.sha256(json.dumps([ctx.tenant_id, ctx.correlation_id]).encode()).hexdigest()[:32]

    def _requires_idempotency_claim(self, state, ctx) -> bool:
        return False

    def _handle_error(self, error, state, ctx):
        _failed("O2CWorkflow", error, state)


class OrderWorkflow(BaseWorkflow):
    def __init__(self, policy: GovernancePolicy, execution) -> None:
        self.policy, self.execution = policy, execution

    def _build_workflow(self, ctx):
        return Steps(Step("act", self.execution, material=True))

    def _generate_idempotency_key(self, state, ctx) -> str:
        return order_key(state)

    def _request_fingerprint(self, state, ctx) -> str:
        return order_fingerprint(state)

    def _authorize_decision(self, checkpoint, decision, ctx) -> bool:
        """Only a finance approver decides, and never on their own order (four eyes)."""
        if decision.get("role") != self.policy.approver_role:
            raise ResumeRefused(f"only role '{self.policy.approver_role}' may decide approvals", "resume",
                                code="DECIDER_REFUSED")
        if self.policy.four_eyes and decision.get("decided_by") == checkpoint.get("requested_by"):
            raise ResumeRefused("four-eyes principle: the requester cannot approve their own order", "resume",
                                code="DECIDER_REFUSED")
        return True

    def _handle_error(self, error, state, ctx):
        _failed("OrderWorkflow", error, state)


def _failed(name: str, error, state) -> None:
    logging.error(f"[{name}] {error}")
    state["status"] = "FAILED"
    state.setdefault("errors", []).append(str(error))
