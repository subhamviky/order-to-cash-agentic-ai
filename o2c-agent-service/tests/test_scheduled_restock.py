"""The daily restock also runs from the scheduled job (a Cloud Scheduler call every few minutes keeps an instance warm,
so a restock done only at start-up never happens)."""
from fastapi.testclient import TestClient

from o2c_agent_service.main import build_app


def drain(assistant):
    """Use up every SKU's stock; returns what was there."""
    before = {sku: assistant.inventory.available(sku) for sku in assistant.catalog.products}
    for sku, n in before.items():
        assert assistant.inventory.reserve(sku, n)
    return before


def test_the_scheduled_job_tops_stock_up_to_the_catalog_level_once_a_day(make_assistant, monkeypatch):
    monkeypatch.setenv("O2C_DAILY_RESTOCK", "true")
    assistant = make_assistant()
    level = drain(assistant)
    client = TestClient(build_app(assistant))
    first = client.post("/internal/jobs/scheduled")
    assert first.status_code == 200
    assert first.json()["restock"]["added"] == level                    # back to par, whatever the instance's age
    assert {sku: assistant.inventory.available(sku) for sku in level} == level
    again = client.post("/internal/jobs/scheduled").json()
    assert again["restock"]["added"] == {}                              # the same day: nothing is added twice


def test_a_warm_instance_is_topped_up_the_next_day_without_restarting(make_assistant, monkeypatch):
    monkeypatch.setenv("O2C_DAILY_RESTOCK", "true")
    assistant = make_assistant()
    level = drain(assistant)
    assert assistant.restock(day="2026-11-29")["added"] == level
    drain(assistant)
    assert assistant.restock(day="2026-11-29")["added"] == {}           # the same UTC day
    assert assistant.restock(day="2026-11-30")["added"] == level        # the next day, same instance


def test_it_does_nothing_unless_switched_on(make_assistant, monkeypatch):
    monkeypatch.delenv("O2C_DAILY_RESTOCK", raising=False)
    assistant = make_assistant()
    drain(assistant)
    answer = TestClient(build_app(assistant)).post("/internal/jobs/scheduled")
    assert answer.status_code == 200 and "restock" not in answer.json()
    assert all(assistant.inventory.available(sku) == 0 for sku in assistant.catalog.products)


def test_a_failing_restock_does_not_stop_the_other_jobs(make_assistant, monkeypatch):
    assistant = make_assistant()
    monkeypatch.setattr(assistant, "restock", lambda: (_ for _ in ()).throw(RuntimeError("store unavailable")))
    answer = TestClient(build_app(assistant)).post("/internal/jobs/scheduled")
    assert answer.status_code == 200 and answer.json()["restock"]["error"] == "RuntimeError"
    assert "events" in answer.json() and "recovery" in answer.json()
