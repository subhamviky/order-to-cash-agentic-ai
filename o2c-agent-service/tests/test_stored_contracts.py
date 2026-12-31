"""Lock on what stored data depends on: record keys and field names, order ids, idempotency keys, request
fingerprints, the state a waiting approval stores and the order event. Records written before a change must still be
read and completed after it, so these values are written out here. A test that needs a new value here means behaviour
changed."""
import pytest

from conftest import ROOT
from o2c_agent_service.agents.order_execution_agent import order_id_for
from o2c_agent_service.services.assistant import AssistantQuery, O2CAssistant
from o2c_agent_service.services.llm import build_o2c_llm
from o2c_agent_service.services.state import state_ports
from o2c_agent_service.workflow.o2c_workflow import order_fingerprint, order_key

ORDER = {"customer_id": "CUST-ACME", "sku": "SKU-100", "quantity": 2}
FINGERPRINT = "8a394c0d8e004b9a12b0ee127eb3020eb758532c1f36cb2be451d9e46f7e5031"
KEY = "o2c-8a394c0d8e004b9a12b0ee127eb3020e"
ORDER_ID = "ORD-EAE28ABA0C"
LARGE_KEY = "o2c-c54526c192443768a4fda77ba71f8b02"
LARGE_FINGERPRINT = "c54526c192443768a4fda77ba71f8b02346d4659c37b0846345b8a8b76d35eb5"
ORDER_FIELDS = {"order_id", "tenant_id", "customer_id", "sku", "quantity", "amount", "currency", "status",
                "requested_by", "idempotency_key", "approved_by", "settlement_id", "settlement_status", "reason"}
CONFIRMATION_FIELDS = {"confirmation_id", "tenant_id", "requested_by", "order_request", "amount",
                       "idempotency_key", "status", "expires_at"}
APPROVAL_FIELDS = {"approval_id", "tenant_id", "requested_by", "order_request", "amount", "idempotency_key",
                   "status", "decided_by", "expires_at", "state"}
CHECKPOINT_FIELDS = {"tenant_id", "status", "step", "state", "idempotency_key", "correlation_id", "fingerprint",
                     "effect", "requested_by", "reason", "created_at", "expires_at", "checkpoint_id"}
APPROVAL_STATE_FIELDS = {"tenant_id", "user_id", "role", "intent", "order_request", "confirmed_amount", "query",
                         "correlation_id", "idempotency_key", "steps", "trajectory", "amount"}


@pytest.fixture
def stores():
    return state_ports({})                        # the in-memory rows and claims, whatever the environment names


@pytest.fixture
def assistant(stores, settlement, reconciliation):
    return O2CAssistant(ROOT, build_o2c_llm(), "http://settlement.test", "http://reconciliation.test",
                        settlement.transport(), reconciliation.transport(), state=stores)


def _place(assistant, quantity):
    asked = assistant.handle(AssistantQuery(f"Order {quantity} units of SKU-100 for customer CUST-ACME", "acme", "u-sales", "sales"))
    return asked, assistant.confirm(asked.confirmation_id, "acme", "u-sales", "sales")


def test_the_fingerprint_order_id_and_keys():
    state = {"tenant_id": "acme", "user_id": "u-sales", "order_request": ORDER}
    assert order_fingerprint(state) == FINGERPRINT
    assert order_key(state) == KEY
    assert order_id_for(KEY) == ORDER_ID


def test_record_keys_fields_claim_and_events(assistant, stores, monkeypatch):
    rows, claims = stores
    written, events, claimed = {}, [], []
    put, claim = rows.put_if_version, claims.claim

    def put_if_version(key, value, version, *args, **kwargs):
        written.setdefault(key, []).append(value)
        events.extend(kwargs.get("outbox") or [])
        return put(key, value, version, *args, **kwargs)

    def claim_recorded(key, *args, **kwargs):
        claimed.append((key, kwargs["tenant_id"], kwargs["fingerprint"]))
        return claim(key, *args, **kwargs)

    monkeypatch.setattr(rows, "put_if_version", put_if_version)
    monkeypatch.setattr(claims, "claim", claim_recorded)
    asked, done = _place(assistant, 2)

    assert done.order.order_id == ORDER_ID
    assert claimed == [(KEY, "acme", FINGERPRINT)]
    pointer = "confirmation-key:aef546101074b5bc2e7b7bcf42dc066700d3111fc5c1726d656260478c9bd821"
    assert set(written) == {f"confirmation:{asked.confirmation_id}", pointer, "open-orders", f"order:{ORDER_ID}",
                            "stock:SKU-100"}
    assert set(written[f"confirmation:{asked.confirmation_id}"][0]) == CONFIRMATION_FIELDS
    assert written[pointer][0] == {"confirmation_id": asked.confirmation_id}
    assert all(set(order) == ORDER_FIELDS for order in written[f"order:{ORDER_ID}"])
    assert set(written["open-orders"][0]["orders"]) == {f"acme/{ORDER_ID}"}
    assert written["stock:SKU-100"][0] == {"available": 48, "applied": {f"{ORDER_ID}:reserve": -2}}
    assert [(e["destination"], e["idempotency_key"]) for e in events] == [
        ("o2c-order-events", f"{ORDER_ID}:PENDING_PAYMENT"), ("o2c-order-events", f"{ORDER_ID}:PAID")]
    assert set(events[-1]["body"]) == {"event_type", "order_id", "tenant_id", "customer_id", "sku", "quantity",
                                       "amount", "currency", "status", "settlement_id", "reason"}
    assert events[-1]["attributes"] == {"event_type": "order.paid", "order_id": ORDER_ID}


def test_the_state_a_waiting_approval_stores(assistant, stores):
    rows, _ = stores
    _, waiting = _place(assistant, 45)
    assert waiting.status == "AWAITING_APPROVAL"
    record = rows.get(f"approval:{waiting.approval_id}")
    assert set(record) == {"approval", "checkpoint"}
    assert set(record["approval"]) == APPROVAL_FIELDS
    assert set(record["checkpoint"]) == CHECKPOINT_FIELDS
    assert set(record["checkpoint"]["state"]) == APPROVAL_STATE_FIELDS
    assert record["checkpoint"]["idempotency_key"] == LARGE_KEY
    assert record["checkpoint"]["fingerprint"] == LARGE_FINGERPRINT
    assert rows.get("approvals:acme:page:0") == {"ids": [waiting.approval_id]}


def test_an_approval_stored_by_an_earlier_version_is_decided(assistant, stores, settlement):
    rows, _ = stores
    order_request = {"customer_id": "CUST-ACME", "sku": "SKU-100", "quantity": 45}
    state = {"tenant_id": "acme", "user_id": "u-sales", "role": "sales", "intent": "PLACE_ORDER",
             "order_request": order_request, "confirmed_amount": "5400.00",
             "query": "Confirmed order: 45 x SKU-100 for CUST-ACME", "correlation_id": "earlier",
             "idempotency_key": LARGE_KEY, "steps": [{"step": "act", "agent": "OrderExecutionAgent",
                                                      "status": "PAUSED"}], "trajectory": [], "amount": "5400.00"}
    approval_id, later = "07eb55c5-5f44-0f1a-e325-671dc66f1c92", 4102444800.0
    rows.put_if_version(f"approval:{approval_id}", {
        "approval": {"approval_id": approval_id, "tenant_id": "acme", "requested_by": "u-sales",
                     "order_request": order_request, "amount": "5400.00", "idempotency_key": LARGE_KEY,
                     "status": "PENDING", "decided_by": None, "expires_at": later, "state": state},
        "checkpoint": {"tenant_id": "acme", "status": "PENDING", "step": "act", "state": state,
                       "idempotency_key": LARGE_KEY, "correlation_id": "earlier", "fingerprint": LARGE_FINGERPRINT,
                       "effect": None, "requested_by": "u-sales",
                       "reason": "orders above 5000.00 wait for a finance-approver", "created_at": 1798699001.0,
                       "expires_at": later, "checkpoint_id": approval_id}}, None)
    rows.put_if_version("approvals:acme:page:0", {"ids": [approval_id]}, None)

    assert [a.approval_id for a in assistant.approvals.list("acme", "PENDING")] == [approval_id]
    done = assistant.approve(approval_id, "acme", "u-finance", "finance-approver")

    assert done.order.status == "PAID" and done.order.approved_by == "u-finance"
    assert done.order.order_id == order_id_for(LARGE_KEY) and settlement.posts == 1


def test_an_unconfirmed_order_stored_earlier_is_confirmed_and_a_retry_replays(assistant, stores, settlement):
    rows, _ = stores
    rows.put_if_version("confirmation:earlier", {
        "confirmation_id": "earlier", "tenant_id": "acme", "requested_by": "u-sales", "order_request": ORDER,
        "amount": "240.00", "idempotency_key": KEY, "status": "PENDING", "expires_at": 4102444800.0}, None)

    first = assistant.confirm("earlier", "acme", "u-sales", "sales")
    again = assistant.confirm("earlier", "acme", "u-sales", "sales")

    assert (first.order.order_id, first.order.status) == (ORDER_ID, "PAID")
    assert again.order.order_id == ORDER_ID and settlement.posts == 1
