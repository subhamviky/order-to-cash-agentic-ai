"""The model reads an order from free text, so its user confirms customer, product, quantity and price before
anything is reserved or charged (ADR 0013)."""
import os
import threading
import time
from decimal import Decimal

import pytest
from e2a_simulated_llm import SimulatedLLMService
from fastapi.testclient import TestClient

from o2c_agent_service.main import build_app
from o2c_agent_service.services.assistant import AssistantQuery, Expired, Forbidden, NotFound, PriceChanged
from o2c_agent_service.services.llm import INTAKE, ROUTER, build_o2c_llm

SMALL = "Order 3 units of SKU-100 for customer CUST-ACME"          # 360.00
LARGE = "Order 4 units of SKU-300 for customer CUST-GLOBEX"        # 5,800.00 > approval threshold
H = {"X-Tenant-Id": "acme", "X-User-Id": "u-sales", "X-User-Role": "sales"}


def propose(assistant, text=SMALL, key=None, user="u-sales"):
    return assistant.handle(AssistantQuery(text, "acme", user, "sales", key))


def confirm(assistant, asked, user="u-sales", role="sales", tenant="acme"):
    return assistant.confirm(asked.confirmation_id, tenant, user, role)


def nothing_moved(assistant, settlement):
    return (settlement.posts == 0 and assistant.inventory.available("SKU-100") == 50
            and assistant.orders.open.entries() == {} and assistant.approvals.list("acme") == [])


def reprice(assistant, sku, price):
    import dataclasses
    assistant.catalog.products[sku] = dataclasses.replace(assistant.catalog.products[sku], price=Decimal(price))


def test_an_order_from_text_moves_nothing_until_its_user_confirms(assistant, settlement):
    asked = propose(assistant)
    assert asked.status == "AWAITING_CONFIRMATION" and asked.order is None and nothing_moved(assistant, settlement)
    shown = asked.to_confirm
    assert (shown.customer_id, shown.sku, shown.quantity, shown.amount) == ("CUST-ACME", "SKU-100", 3, Decimal("360.00"))
    assert shown.customer_name in asked.answer and shown.product_name in asked.answer and "360.00" in asked.answer
    done = confirm(assistant, asked)
    assert done.order.status == "PAID" and done.order.quantity == 3 and settlement.posts == 1


def test_the_stored_values_are_paid_and_no_model_runs_after_the_confirmation(assistant, settlement):
    asked = propose(assistant)
    calls = assistant.llm.usage_summary()["calls"]
    assert confirm(assistant, asked).order.amount == Decimal("360.00")
    assert assistant.llm.usage_summary()["calls"] == calls


def test_a_quantity_the_model_misread_is_shown_and_never_paid_unseen(make_assistant, settlement):
    """The user writes 3, the model reads 30: the user sees 30 before anything moves."""
    llm = SimulatedLLMService()
    llm.add_rule("route", lambda m: ROUTER in str(m), '{"intent": "PLACE_ORDER"}')
    llm.add_rule("misread", lambda m: INTAKE in str(m), '{"customer_id": "CUST-ACME", "sku": "SKU-100", "quantity": 30}')
    assistant = make_assistant(llm=llm)
    asked = propose(assistant)
    assert asked.to_confirm.quantity == 30 and "30 x SKU-100" in asked.answer and nothing_moved(assistant, settlement)


def test_confirming_twice_is_one_order(assistant, settlement):
    asked = propose(assistant)
    first, again = confirm(assistant, asked), confirm(assistant, asked)
    assert again.status == "REPLAYED" and again.order.order_id == first.order.order_id
    assert settlement.posts == 1 and assistant.inventory.available("SKU-100") == 47


def test_two_confirmations_at_once_are_one_order(assistant, settlement):
    asked, answers = propose(assistant), []
    threads = [threading.Thread(target=lambda: answers.append(confirm(assistant, asked))) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(answers) == 6 and {a.status for a in answers} <= {"COMPLETED", "REPLAYED", "IN_PROGRESS"}
    assert settlement.balances["ACC-2000"] == Decimal("49640.00") and assistant.inventory.available("SKU-100") == 47


def test_only_the_user_who_asked_can_confirm(assistant, settlement):
    asked = propose(assistant)
    with pytest.raises(Forbidden):
        confirm(assistant, asked, user="u-other")
    with pytest.raises(Forbidden):
        confirm(assistant, asked, role="viewer")
    with pytest.raises(NotFound):
        confirm(assistant, asked, tenant="globex")
    assert nothing_moved(assistant, settlement) and confirm(assistant, asked).order.status == "PAID"


def test_a_confirmation_expires_and_the_order_can_be_sent_again(assistant, settlement, monkeypatch):
    asked, now = propose(assistant, key="k-1"), time.time()
    monkeypatch.setattr(time, "time", lambda: now + 30 * 60 + 1)
    with pytest.raises(Expired):
        confirm(assistant, asked)
    assert nothing_moved(assistant, settlement)
    again = propose(assistant, key="k-1")
    assert again.confirmation_id != asked.confirmation_id and confirm(assistant, again).order.status == "PAID"


def test_a_changed_price_needs_a_new_confirmation(assistant, settlement):
    asked = propose(assistant)
    reprice(assistant, "SKU-100", "130.00")
    with pytest.raises(PriceChanged):
        confirm(assistant, asked)
    assert nothing_moved(assistant, settlement)
    again = propose(assistant)
    assert again.confirmation_id != asked.confirmation_id and again.to_confirm.amount == Decimal("390.00")
    with pytest.raises(PriceChanged):                                       # the old id still means the old price
        confirm(assistant, asked)
    assert confirm(assistant, again).order.amount == Decimal("390.00")


def test_a_large_order_is_confirmed_first_and_then_approved(assistant, settlement):
    asked = propose(assistant, LARGE)
    assert asked.status == "AWAITING_CONFIRMATION" and "finance approver" in asked.answer
    assert assistant.approvals.list("acme") == []
    waiting = confirm(assistant, asked)
    assert waiting.status == "AWAITING_APPROVAL" and settlement.posts == 0
    assert confirm(assistant, asked).approval_id == waiting.approval_id      # a repeat keeps the one approval
    assert len(assistant.approvals.list("acme")) == 1
    done = assistant.approve(waiting.approval_id, "acme", "u-approver", "finance-approver")
    assert done.order.status == "PAID" and settlement.posts == 1


def test_a_price_that_changes_before_the_approval_is_not_paid(assistant, settlement):
    waiting = confirm(assistant, propose(assistant, LARGE))
    reprice(assistant, "SKU-300", "1500.00")
    answer = assistant.approve(waiting.approval_id, "acme", "u-approver", "finance-approver")
    assert answer.status == "FAILED" and "price changed" in answer.answer and settlement.posts == 0
    again = propose(assistant, LARGE)                                       # and the order can be sent again
    assert again.to_confirm.amount == Decimal("6000.00")
    waiting = confirm(assistant, again)
    done = assistant.approve(waiting.approval_id, "acme", "u-approver", "finance-approver")
    assert done.order.status == "PAID" and done.order.amount == Decimal("6000.00") and settlement.posts == 1


def test_an_order_run_without_a_confirmation_is_refused(assistant, settlement):
    """The last check sits in the agent that posts, whoever starts it."""
    state = {"tenant_id": "acme", "user_id": "u-sales", "role": "sales", "intent": "PLACE_ORDER", "query": "x",
             "order_request": {"customer_id": "CUST-ACME", "sku": "SKU-100", "quantity": 3}}
    state = assistant.order_workflow.execute(state, assistant.config, idempotency_key="k")
    assert state["refusal"]["code"] == "NOT_CONFIRMED" and nothing_moved(assistant, settlement)
    assert confirm(assistant, propose(assistant, key="k")).order.status == "PAID"        # the key is free again


def test_the_same_text_again_shows_the_same_confirmation_and_after_the_payment_the_order(assistant, settlement):
    asked = propose(assistant)
    assert propose(assistant).confirmation_id == asked.confirmation_id
    paid = confirm(assistant, asked)
    replay = propose(assistant)
    assert replay.status == "REPLAYED" and replay.order.order_id == paid.order.order_id and settlement.posts == 1


def test_one_key_cannot_hold_two_orders_or_two_users(assistant, settlement):
    asked = propose(assistant, key="k-1")
    assert propose(assistant, "Order 5 units of SKU-200 for customer CUST-ACME", key="k-1").status == "CONFLICT"
    assert propose(assistant, key="k-1", user="u-other").status == "CONFLICT"
    confirm(assistant, asked)
    assert propose(assistant, key="k-1", user="u-other").status == "CONFLICT" and settlement.posts == 1


def test_over_http(assistant):
    client = TestClient(build_app(assistant))
    asked = client.post("/api/v1/assistant", headers=H, json={"text": SMALL}).json()
    assert asked["to_confirm"]["quantity"] == 3 and asked["to_confirm"]["amount"] == "360.00"
    url = f"/api/v1/confirmations/{asked['confirmation_id']}/confirm"
    assert client.post(url, headers={**H, "X-User-Id": "u-other"}).status_code == 403
    assert client.post("/api/v1/confirmations/none/confirm", headers=H).status_code == 404
    reprice(assistant, "SKU-100", "130.00")
    assert client.post(url, headers=H).status_code == 409
    reprice(assistant, "SKU-100", "120.00")
    assert client.post(url, headers=H).json()["order"]["status"] == "PAID"


@pytest.mark.skipif(not os.getenv("FIRESTORE_EMULATOR_HOST"), reason="FIRESTORE_EMULATOR_HOST not set")
def test_an_order_asked_on_one_instance_is_confirmed_once_on_another(make_assistant, monkeypatch, settlement):
    import uuid
    monkeypatch.setenv("O2C_STATE_BACKEND", "firestore")
    monkeypatch.setenv("O2C_FIRESTORE_COLLECTION", f"o2c-confirm-{uuid.uuid4().hex[:10]}")
    a, b = make_assistant(), make_assistant()
    asked = propose(a, key="c-1")
    assert propose(b, key="c-1").confirmation_id == asked.confirmation_id
    assert confirm(b, asked).order.status == "PAID"
    assert confirm(a, asked).status == "REPLAYED" and settlement.posts == 1
