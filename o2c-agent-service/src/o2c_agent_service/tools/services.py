"""Governed tools on E2A BaseToolService.

execute() (inherited, public) validates the input, applies the commit gate, and runs the
call through the per-tool ResiliencePolicy (retry budget, circuit breaker, bulkhead).
Agents reach a tool only through E2A's io_read (reads, retried freely) or io_modify
(material = True: always with an idempotency key; a lost answer is sent again only with the
same key, to a receiver that honours it, else it is UNKNOWN), limited by the governance tool_policy. Every result carries
physical_success and a typed outcome: the agent's text is never the truth. The tenant
comes from the request context (or, for MCP calls, from the server's caller).
Calls to the other services carry this service's own token when a credential provider is bound
(hub design note SI-01): a Google ID token exchanged for an Entra token (e2a_adapters.workload).
"""
from typing import Any, Callable, Dict, Optional

import httpx
from e2a import BaseToolService, PhysicalOutcome, RestToolService


class HttpJsonTool(RestToolService):
    """One HTTP endpoint of another service of the landscape."""

    def __init__(self, name: str, base_url: str, method: str, path: str, required: tuple = (),
                 success: Callable[[int, Any], bool] = None, definitive: Callable[[int, Any], bool] = None,
                 transport: Optional[httpx.AsyncBaseTransport] = None, material: bool = False) -> None:
        self.name, self.base_url, self.method, self.path = name, base_url.rstrip("/"), method, path
        self.required, self.material = required, material
        # E2A sends a material call again after a lost answer only to a receiver that de-duplicates on the
        # idempotency key (v1.23.0). settlement-service does (its idempotency_record table).
        self.honours_idempotency_key = material
        self.success = success or (lambda status, body: 200 <= status < 300)
        self.definitive = definitive or (lambda status, body: 400 <= status < 500)
        self.transport = transport

    def _get_endpoint(self, config=None, tenant_id=None, **kwargs):
        return self.base_url + self.path

    def _validate_input(self, payload, config=None, **kwargs):
        return all(payload.get(f) not in (None, "") for f in self.required)

    def _build_payload(self, payload, config=None, **kwargs):
        return payload

    async def _send_request(self, endpoint, body, token=None, timeout=None, config=None, **kwargs):
        body = dict(body)
        headers = {"X-Tenant-Id": body.pop("tenant_id", None) or kwargs["tenant_id"],
                   # SI-01: this service's own token, from the bound credential provider
                   # (config['credential_provider'], e2a_adapters.workload); none when not configured
                   **(kwargs.get("auth_headers") or {})}
        if kwargs.get("idempotency_key"):
            headers["Idempotency-Key"] = kwargs["idempotency_key"]
        correlation_id = kwargs.get("correlation_id") or getattr(kwargs.get("ctx"), "correlation_id", None)
        if correlation_id:                       # GCP-02 Phase B: one id through every service
            headers["X-Correlation-Id"] = correlation_id
        url = endpoint.format(**body)
        params = body.pop("params", None)
        json_body = body.pop("json", None)
        async with httpx.AsyncClient(transport=self.transport, timeout=timeout) as client:
            response = await client.request(self.method, url, params=params, json=json_body, headers=headers)
        data = response.json() if response.content else None
        if response.status_code >= 500:
            # not definitive: raise so the resilience policy may retry a replay-safe call
            raise RuntimeError(f"{self.name}: HTTP {response.status_code}")
        ok = self.success(response.status_code, data)
        outcome = (PhysicalOutcome.COMMITTED if ok else
                   PhysicalOutcome.NOT_COMMITTED if self.definitive(response.status_code, data) else
                   PhysicalOutcome.UNKNOWN)
        return {"status": response.status_code, "physical_success": ok, "outcome": outcome, "body": data}


class LocalTool(BaseToolService):
    """A tool implemented inside this service (stock, orders), behind the same contract."""

    def __init__(self, name: str, fn: Callable[[Dict[str, Any]], Dict[str, Any]], required: tuple = (),
                 material: bool = False) -> None:
        self.name, self.fn, self.required, self.material = name, fn, required, material
        self.honours_idempotency_key = material            # stock changes are keyed (InventoryStore._change)

    def _get_endpoint(self, config=None, tenant_id=None, **kwargs):
        return f"local://{self.name}"

    def _validate_input(self, payload, config=None, **kwargs):
        return all(payload.get(f) not in (None, "") for f in self.required)

    def _build_payload(self, payload, config=None, **kwargs):
        return payload

    async def _send_request(self, endpoint, body, token=None, timeout=None, config=None, **kwargs):
        body = dict(body)
        return self.fn(dict(body, tenant_id=body.get("tenant_id") or kwargs["tenant_id"],
                            idempotency_key=kwargs.get("idempotency_key")))


def settlement_tools(base_url: str, transport=None) -> Dict[str, HttpJsonTool]:
    completed = lambda status, body: status == 201 and (body or {}).get("status") == "COMPLETED"
    return {
        # Material: money moves. Replay-safe because settlement-service de-duplicates on Idempotency-Key.
        "submit_settlement": HttpJsonTool(
            "submit_settlement", base_url, "POST", "/api/v1/settlements", required=("json",),
            success=completed, # 409 is NOT definitive: settlement-service answers it while the same key is still
            # in progress there (e.g. after its own crash), so the outcome is UNKNOWN: park, recover.
            definitive=lambda status, body: status in (201, 400, 404, 422),
            transport=transport, material=True),
        "get_settlement": HttpJsonTool(
            "get_settlement", base_url, "GET", "/api/v1/settlements/{settlement_id}",
            required=("settlement_id",), transport=transport),
    }


def reconciliation_tools(base_url: str, transport=None) -> Dict[str, HttpJsonTool]:
    # the service route (hub design note SI-01): verified with an Entra token, not a user's token
    return {"open_exceptions": HttpJsonTool("open_exceptions", base_url, "GET", "/service/v1/exceptions",
                                            transport=transport)}
