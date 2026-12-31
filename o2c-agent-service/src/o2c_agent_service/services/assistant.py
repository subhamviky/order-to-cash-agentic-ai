"""The O2C assistant: composition root and the service's five capabilities.

handle():            validate the request, then O2CWorkflow.execute(): route -> (orders:
                     intake) | the specialist, every step behind the governance stages. An
                     order is priced and stored; nothing moves until its user confirms it.
confirm():           the user confirms the stored customer, product, quantity and price.
                     OrderWorkflow.execute() runs exactly those values; no model reads anything.
approve() / reject(): a finance approver's decision. OrderWorkflow.resume() continues the
                     paused order at its step, under the same idempotency key, exactly once.
recover_stuck():     the scheduled sweep: every order left unfinished for a while, recovered.
recover():           an unfinished order (payment UNKNOWN, or a saga a crash stopped), through
                     O2CRecovery.reconcile() (E2A BaseReconciliationService).
"""
import os
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from e2a import BrokerOutboxSweeper, CapacityRefusal, ResumeRefused
from e2a.evals import RecordingOnlineEvaluator
from e2a_adapters.workload import workload_credentials
from e2a_simulated_llm import SimulatedLLMService

from ..models.state import O2CState
from ..agents.finance_agent import FinanceAgent
from ..agents.knowledge_agent import KnowledgeAgent
from ..agents.order_execution_agent import OrderExecutionAgent, order_id_for
from ..agents.order_intake_agent import OrderIntakeAgent
from ..agents.router_agent import RouterAgent
from ..models.schemas import AssistantResponse, Confirmation, Order, OrderRequest, OrderToConfirm
from ..rag.policy_rag import load_knowledge, policy_rag
from ..tools.local import local_tools
from ..tools.mcp_server import O2CMCPServer
from ..tools.services import reconciliation_tools, settlement_tools
from ..workflow.o2c_workflow import O2CWorkflow, OrderWorkflow, order_key
from .catalog import Catalog
from .governance import GovernancePolicy, O2CGovernance
from .recovery import O2CRecovery
from .state import event_ports, events_topic, state_ports
from .stores import FINAL_STATUSES, ApprovalStore, ConfirmationStore, InventoryStore, OrderStore
from .validation import O2CValidationService

HELP = "I can place orders, report an order's payment status, list payment exceptions and answer O2C policy questions."


class Forbidden(Exception):
    """The caller may not do this (HTTP 403)."""


class Expired(Exception):
    """The order was not confirmed, or its approval not decided, in time (HTTP 410)."""


class PriceChanged(Exception):
    """The catalog price is not the one the user would confirm (HTTP 409)."""


class NotFound(Exception):
    """No such confirmation, approval or order for this tenant (HTTP 404)."""


@dataclass(frozen=True)
class AssistantQuery:
    """What one request brings: the text, who asks, and the caller's ids."""
    text: str
    tenant_id: str
    user_id: str
    role: str
    idempotency_key: Optional[str] = None
    correlation_id: Optional[str] = None


class O2CAssistant:
    def __init__(self, service_root: Path, llm: SimulatedLLMService, settlement_url: str,
                 reconciliation_url: str, settlement_transport=None, reconciliation_transport=None,
                 config: Optional[Dict] = None, state=None, events=None) -> None:
        root = Path(service_root)
        self.catalog = Catalog(root / "policies" / "catalog.yaml")
        self.policy = GovernancePolicy(root / "policies" / "governance.yaml")
        self.llm = llm
        rows, claims = state or state_ports()     # (BaseTransactionalStore, BaseIdempotencyStore)
        self.orders, self.approvals = OrderStore(rows, events_topic()), ApprovalStore(rows)
        self.confirmations = ConfirmationStore(rows)
        # order events: committed with each order change, published by this sweeper (services/events.py)
        self.broker, lease = events or event_ports()
        self.events = BrokerOutboxSweeper(rows.outbox, self.broker, lock=lease) if self.orders.emits_events else None
        self.inventory = InventoryStore({sku: p.stock for sku, p in self.catalog.products.items()}, rows)
        self.restock()                       # at start-up, and again from the scheduled job (a warm instance never restarts)
        self.governance = O2CGovernance(self.policy)
        self.validation = O2CValidationService(self.policy)
        self.store = claims
        self.tools = {**local_tools(self.inventory, self.orders),
                      **settlement_tools(settlement_url, settlement_transport),
                      **reconciliation_tools(reconciliation_url, reconciliation_transport)}
        credentials = workload_credentials()     # SI-01: this service's token to the others; None unless configured
        # EV-01 (E2A v1.9): with O2C_EVAL_RECORDS set, every settled run that E2A samples
        # (ONLINE_EVAL_SAMPLE_RATE, default 0.1) is recorded as a redacted JSON line, off the request path
        records = os.getenv("O2C_EVAL_RECORDS")
        self.config = {"llm_service": llm, "governance_engine": self.governance, "tools": self.tools,
                       **({"credential_provider": credentials} if credentials is not None else {}),
                       **({"online_evaluator": RecordingOnlineEvaluator(records)} if records else {}),
                       "idempotency_store": self.store, "checkpoint_store": self.approvals,
                       "min_confidence": 0.85, "max_latency": 15.0, "timeout": 5.0, "retries": 2, **(config or {})}
        self.mcp = O2CMCPServer(self.tools)

        self.rag = policy_rag()
        report = self.rag.ingest(load_knowledge(root / "knowledge"), self.config, tenant_id=self.catalog.tenant)
        if report["failed_keys"]:
            raise RuntimeError(f"knowledge not indexed: {report['failed_keys']}")

        finance = FinanceAgent()
        self.order_workflow = OrderWorkflow(self.policy, OrderExecutionAgent(self.catalog, self.orders, self.inventory))
        self.workflow = O2CWorkflow(RouterAgent(), OrderIntakeAgent(self.catalog), {
            "ORDER_STATUS": finance, "PAYMENT_EXCEPTIONS": finance,
            "POLICY_QUESTION": KnowledgeAgent(self.rag)})
        self.recovery = O2CRecovery(self.orders, self.inventory, self.catalog, self.policy, self.store)

    # ------------------------------------------------------------------ capabilities
    def handle(self, assistant_query: AssistantQuery) -> AssistantResponse:
        return self.handle_traced(assistant_query)[0]

    def handle_traced(self, assistant_query: AssistantQuery) -> Tuple[AssistantResponse, O2CState]:
        """handle(), and the workflow's final state: the steps, the tools called (E2A v1.9
        trajectory) and the evaluation. The release gate scores trajectory cases on it."""
        query = assistant_query
        state: O2CState = {"tenant_id": query.tenant_id, "user_id": query.user_id, "role": query.role,
                           "query": query.text}
        if query.correlation_id:                 # the caller's id follows the request into every call it makes
            state["correlation_id"] = query.correlation_id
        self._check("RouterAgent", state)
        with self.governance.limiter.slot():
            state = self.workflow.execute(state, self._request_config())
        if state.get("order_request") and not (state.get("refusal") or state.get("errors")):
            return self._propose(state, query.idempotency_key)
        return self._outcome(state), state

    def confirm(self, confirmation_id: str, tenant_id: str, user_id: str, role: str,
                correlation_id: Optional[str] = None) -> AssistantResponse:
        return self.confirm_traced(confirmation_id, tenant_id, user_id, role, correlation_id)[0]

    def confirm_traced(self, confirmation_id: str, tenant_id: str, user_id: str, role: str,
                       correlation_id: Optional[str] = None) -> Tuple[AssistantResponse, O2CState]:
        """Execute the stored order, once: only for the user who asked for it, in time, and at the price they saw.
        Repeating it (a lost answer) is safe, because it runs under the order's own idempotency key."""
        confirmation = self.confirmations.get(tenant_id, confirmation_id)
        if confirmation is None:
            raise NotFound(f"confirmation {confirmation_id}")
        if confirmation.requested_by != user_id:
            raise Forbidden("only the user who asked for the order can confirm it")
        state = self._confirmed_state(confirmation, role, correlation_id)
        self._check("OrderExecutionAgent", state)
        if self.orders.get(tenant_id, order_id_for(confirmation.idempotency_key)) is None:
            if confirmation.status == "PENDING" and time.time() >= confirmation.expires_at:
                raise Expired(f"confirmation {confirmation_id} expired: nothing was reserved or charged; order again")
            price = self._price(confirmation.order_request)
            if price != confirmation.amount:
                raise PriceChanged(f"the price is now {price} {self.catalog.currency}, not {confirmation.amount}: "
                                   "nothing was reserved or charged; order again")
        self.confirmations.confirm(confirmation)
        return self._execute(state, confirmation.idempotency_key)

    def approve(self, approval_id: str, tenant_id: str, user_id: str, role: str) -> AssistantResponse:
        state = self._decide(approval_id, tenant_id, {"approved": True, "decided_by": user_id, "role": role})
        return self._outcome(state)

    def reject(self, approval_id: str, tenant_id: str, user_id: str, role: str) -> AssistantResponse:
        self._decide(approval_id, tenant_id, {"approved": False, "decided_by": user_id, "role": role})
        return AssistantResponse(status="COMPLETED", intent="PLACE_ORDER", approval_id=approval_id,
                                 answer=f"Approval {approval_id} rejected; no stock was reserved and no money moved.")

    def recover(self, order_id: str, tenant_id: str) -> Order:
        if self.orders.get(tenant_id, order_id) is None:
            raise NotFound(f"order {order_id}")
        self.recovery.reconcile(self._request_config(), tenant_id=tenant_id, order_id=order_id)
        return self.orders.get(tenant_id, order_id)

    def restock(self, day: Optional[str] = None) -> Optional[Dict]:
        """The demonstration landscape's par-level restock: each SKU is topped up to its catalog level once per UTC day
        (the change is keyed by the day, so several instances, or a start-up and a scheduled call on the same day, add
        stock once). Called at start-up and by the scheduled job: a Cloud Scheduler call every few minutes keeps an
        instance warm, and a restock done only at start-up then never happens. Off, and None, unless
        O2C_DAILY_RESTOCK=true; where stock is real, leave it off."""
        if os.getenv("O2C_DAILY_RESTOCK", "").lower() != "true":
            return None
        today = day or datetime.now(timezone.utc).strftime("%Y-%m-%d")
        added = self.inventory.top_up({sku: p.stock for sku, p in self.catalog.products.items()}, today)
        return {"day": today, "added": added}

    def recover_stuck(self, older_than_seconds: Optional[float] = None) -> Dict:
        """Finish the orders a crash or a lost answer left unfinished (Cloud Scheduler calls this).

        Each order listed open for longer than `older_than_seconds` (O2C_RECOVERY_AFTER_SECONDS,
        default 600: past the idempotency lease) goes through O2CRecovery, which takes over its
        claim only if no live request holds it. An entry whose order is final, or that has no order
        after the same period, is removed."""
        older_than = float(os.getenv("O2C_RECOVERY_AFTER_SECONDS", "600") if older_than_seconds is None
                           else older_than_seconds)
        now = self.orders.open.clock()
        report = {"checked": 0, "finished": [], "still_open": [], "removed": 0}
        for entry, since in self.orders.open.entries().items():
            if now - since < older_than:
                continue
            tenant_id, order_id = entry.split("/", 1)
            report["checked"] += 1
            order = self.orders.get(tenant_id, order_id)
            if order is not None and order.status not in FINAL_STATUSES:
                self.recovery.reconcile(self._request_config(), tenant_id=tenant_id, order_id=order_id)
                order = self.orders.get(tenant_id, order_id)
                if order.status not in FINAL_STATUSES:
                    report["still_open"].append(order_id)
                    continue
                report["finished"].append(order_id)
            self.orders.open.remove(tenant_id, order_id)
            report["removed"] += 1
        return report

    def publish_events(self) -> Dict:
        """Publish the order events committed so far (Cloud Scheduler calls this). One sweeper at
        a time, under a lease; a second caller is told SKIPPED_LOCKED."""
        if self.events is None:
            return {"status": "DISABLED", "published": 0, "failed_keys": []}
        return self.events.sweep(self.config)

    # ------------------------------------------------------------------- helpers
    def _request_config(self) -> Dict:
        """The policy's current token budget and approval time: a policy change applies to the next request."""
        return {"approval_ttl_seconds": self.policy.approval_ttl_seconds, **self.config,
                "max_token_budget": self.policy.max_token_budget}

    def _price(self, request: OrderRequest):
        return self.catalog.price(request.sku, request.quantity)

    def _propose(self, state: O2CState, client_key: Optional[str]) -> Tuple[AssistantResponse, O2CState]:
        """The order the model read: store it with its price and ask its user to confirm it. An order that is
        already recorded under this key was confirmed before, so it is replayed."""
        request, tenant_id, user_id = OrderRequest(**state["order_request"]), state["tenant_id"], state["user_id"]
        key = client_key or order_key(state)
        placed = self.orders.get(tenant_id, order_id_for(key))
        if placed is not None:
            if (placed.customer_id, placed.sku, placed.quantity, placed.requested_by) != \
                    (request.customer_id, request.sku, request.quantity, user_id):
                return self._result({**state, "status": "CONFLICT"}), state
            confirmation = Confirmation(confirmation_id="", tenant_id=tenant_id, requested_by=user_id, amount=placed.amount,
                                        order_request=request, idempotency_key=key, expires_at=0)
            return self._execute(self._confirmed_state(confirmation, state["role"], state["correlation_id"]), key)
        while True:
            now, amount = time.time(), self._price(request)
            current, version = self.confirmations.current(tenant_id, key)
            if current is not None and (current.status == "CONFIRMED" or now < current.expires_at):
                if (current.order_request, current.requested_by) != (request, user_id):
                    return self._result({**state, "status": "CONFLICT"}), state
                if current.status == "PENDING" and current.amount == amount:
                    return self._ask_to_confirm(state, current), state
            new = Confirmation(confirmation_id=str(uuid.uuid4()), tenant_id=tenant_id, requested_by=user_id,
                               order_request=request, amount=amount, idempotency_key=key,
                               expires_at=now + self.policy.confirmation_ttl_seconds)
            if self.confirmations.save(new, version):
                return self._ask_to_confirm(state, new), state

    def _ask_to_confirm(self, state: O2CState, confirmation: Confirmation) -> AssistantResponse:
        request, amount = confirmation.order_request, confirmation.amount
        customer, product = self.catalog.customers[request.customer_id], self.catalog.products[request.sku]
        approval = " It then waits for a finance approver." if amount > self.policy.approval_threshold else ""
        return self._answer(
            state, "AWAITING_CONFIRMATION",
            f"Please check and confirm: {request.quantity} x {request.sku} ({product.name}) for {request.customer_id} "
            f"({customer.name}), {amount} {self.catalog.currency}.{approval} Nothing was reserved or charged yet. "
            f"Confirm it within {self.policy.confirmation_ttl_seconds / 60:g} minutes "
            f"(confirmation {confirmation.confirmation_id}).",
            confirmation_id=confirmation.confirmation_id,
            to_confirm=OrderToConfirm(customer_id=request.customer_id, customer_name=customer.name, sku=request.sku,
                                      product_name=product.name, quantity=request.quantity, amount=amount,
                                      currency=self.catalog.currency, expires_at=confirmation.expires_at))

    @staticmethod
    def _confirmed_state(confirmation: Confirmation, role: str, correlation_id: Optional[str]) -> O2CState:
        """The order run starts from the stored values only; its text is written here, not by a model or a user."""
        request = confirmation.order_request
        return {"tenant_id": confirmation.tenant_id, "user_id": confirmation.requested_by, "role": role,
                "intent": "PLACE_ORDER", "order_request": request.model_dump(),
                "confirmed_amount": str(confirmation.amount),
                "query": f"Confirmed order: {request.quantity} x {request.sku} for {request.customer_id}",
                **({"correlation_id": correlation_id} if correlation_id else {})}

    def _execute(self, state: O2CState, key: str) -> Tuple[AssistantResponse, O2CState]:
        with self.governance.limiter.slot():
            state = self.order_workflow.execute(state, self._request_config(), idempotency_key=key)
        return self._outcome(state), state

    def _decide(self, approval_id: str, tenant_id: str, decision: Dict[str, Any]) -> O2CState:
        try:
            with self.governance.limiter.slot():
                return self.order_workflow.resume(approval_id, decision, self._request_config(), tenant_id=tenant_id)
        except ResumeRefused as refused:
            if refused.code == "UNKNOWN_CHECKPOINT":
                raise NotFound(f"approval {approval_id}") from refused
            if refused.code == "APPROVAL_EXPIRED":
                raise Expired(f"approval {approval_id} expired: it was not decided in time, nothing was reserved or "
                              "charged; order again") from refused
            raise Forbidden(refused.reason) from refused

    def _check(self, agent_name: str, state: O2CState) -> None:
        result = self.validation.validate(agent_name, state, self.config)
        if not result["valid"]:
            if result.get("forbidden"):
                raise Forbidden("; ".join(result["errors"]))
            raise ValueError("; ".join(result["errors"]))

    def _outcome(self, state: O2CState) -> AssistantResponse:
        refusal = state.get("refusal")
        if refusal:                                     # a typed governance refusal
            if refusal["code"] == "ENTITLEMENT":
                raise Forbidden(refusal["reason"])
            if refusal["code"] == "CAPACITY":
                raise CapacityRefusal(refusal["reason"], refusal["stage"])
            if refusal["code"] == "FIREWALL":
                return self._answer(state, "REFUSED", refusal["reason"])
            return self._answer(state, "FAILED", f"The request was not executed ({refusal['reason']}).")
        if state.get("intent", "UNSUPPORTED") == "UNSUPPORTED":
            return self._answer(state, "COMPLETED", HELP)
        if state.get("intent") == "PLACE_ORDER" and not state.get("order_request"):
            return self._answer(state, "NEEDS_CLARIFICATION",
                                "Please give the customer (CUST-...), the product (SKU-...) and the "
                                f"quantity; missing: {', '.join(state.get('missing', []))}.")
        return self._result(state)

    def _answer(self, state: O2CState, status: str, text: str, **fields: Any) -> AssistantResponse:
        redacted = self.governance.redact_response(state, {"text": text}, self.config)["text"]
        return AssistantResponse(status=status, intent=state.get("intent"), answer=redacted,
                                 correlation_id=state.get("correlation_id"), **fields)

    def _result(self, state: O2CState) -> AssistantResponse:
        status = state.get("status")
        response = state.get("response") or {}
        order = response.get("order") if isinstance(response, dict) else None
        degraded = bool(isinstance(response, dict) and response.get("degraded"))
        if status == "AWAITING_WEBHOOK":
            return self._answer(state, "AWAITING_APPROVAL",
                                f"The order amounts to {state['amount']} EUR, above the approval threshold of "
                                f"{self.policy.approval_threshold} EUR; it waits for a finance approver "
                                f"(approval {state['checkpoint_id']}). Nothing was reserved or charged yet.",
                                approval_id=state["checkpoint_id"])
        if state.get("errors") and not order:
            status = "FAILED"
        if status == "RECOVERY_REQUIRED" and state.get("intent") == "PLACE_ORDER" and state.get("idempotency_key"):
            order_id = order_id_for(state["idempotency_key"])
            return self._answer(state, status, f"Order {order_id} did not finish (recovery required); it is "
                                               f"finished with POST /api/v1/orders/{order_id}/recover.")
        if status in ("CONFLICT", "IN_PROGRESS", "RECOVERY_REQUIRED", "FAILED_FINAL", "FAILED"):
            return self._answer(state, status, f"The request was not executed ({status.lower().replace('_', ' ')}).")
        if order:
            return self._answer(state, "REPLAYED" if state.get("replayed") else "COMPLETED",
                                order_text(Order.model_validate(order)), order=order, degraded=degraded)
        return self._answer(state, "COMPLETED", response.get("text", ""), degraded=degraded,
                            citations=state.get("citations", []))


def order_text(order: Order) -> str:
    what = f"{order.quantity} x {order.sku} for {order.customer_id}, {order.amount} {order.currency}"
    if order.status == "PAID":
        return f"Order {order.order_id} placed: {what}, paid (settlement {order.settlement_id})."
    if order.status == "CANCELLED":
        return (f"Order {order.order_id} was not placed: the payment was {order.settlement_status or 'refused'} "
                f"({order.reason}). The stock reservation was released.")
    if order.status == "REFUSED":
        return f"Order {order.order_id} was refused: {order.reason}."
    return (f"Order {order.order_id} ({what}): the payment outcome is unknown. It will be recovered with the "
            "same idempotency key, so it can never be charged twice.")
