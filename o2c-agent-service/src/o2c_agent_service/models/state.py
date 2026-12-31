"""The state of one run: what the request brings, and what the agents' hooks and E2A fill in."""
from typing import Any, Dict, List, Optional, TypedDict


class O2CState(TypedDict, total=False):
    # the request
    tenant_id: str
    user_id: str
    role: str
    query: str
    correlation_id: Optional[str]
    # filled by the router, intake and confirmation
    intent: str
    order_request: Optional[Dict[str, Any]]
    missing: List[str]
    confirmed_amount: str
    # filled while the order runs
    amount: str
    approved_by: str
    order: Dict[str, Any]
    # filled by the finance and knowledge agents
    facts: List[str]
    unsupported_claims: List[str]
    retrieved: List[Dict[str, Any]]
    groundedness: float
    citations: List[str]
    # filled by E2A: the outcome of the run
    response: Any
    status: str
    replayed: bool
    refusal: Dict[str, Any]
    errors: List[str]
    idempotency_key: str
    checkpoint_id: str
    steps: List[Any]
    trajectory: List[Any]
