"""The published API contract: api/openapi.json is the app's own document, and every example
in api/examples.json is a request the app's routes accept (parameters and body), checked
without running a handler. The showcase's API request builder reads both files.
"""
import json
from pathlib import Path

import pytest
from fastapi.routing import APIRoute
from pydantic import TypeAdapter

from o2c_agent_service.main import app

ROOT = Path(__file__).resolve().parents[1]
DOC = json.loads((ROOT / "api" / "openapi.json").read_text(encoding="utf-8"))
EXAMPLES = json.loads((ROOT / "api" / "examples.json").read_text(encoding="utf-8"))["examples"]


def operation(example):
    method, path = example["operation"].split(" ", 1)
    return method.lower(), path


def api_routes(routes):
    """Every APIRoute, also inside included routers (FastAPI 0.16x keeps those as their own router)."""
    for r in routes:
        if isinstance(r, APIRoute):
            yield r
        elif hasattr(r, "original_router"):
            yield from api_routes(r.original_router.routes)


ROUTES = list(api_routes(app.routes))


def route_for(method, path):
    return next(r for r in ROUTES if r.path == path and method.upper() in r.methods)


def test_the_routes_found_are_the_documented_operations():
    found = {(m.lower(), r.path) for r in ROUTES if r.include_in_schema for m in r.methods}
    documented = {(m, p) for p, ops in DOC["paths"].items() for m in ops}
    assert found == documented


def test_the_committed_document_is_the_apps_own():
    assert DOC == json.loads(json.dumps(app.openapi())), "run: python scripts/export_openapi.py"


def test_examples_have_unique_ids_and_synthetic_marks():
    ids = [e["id"] for e in EXAMPLES]
    assert len(ids) == len(set(ids)) and ids
    assert all(e.get("title") and e.get("summary") for e in EXAMPLES)


@pytest.mark.parametrize("example", EXAMPLES, ids=[e["id"] for e in EXAMPLES])
def test_each_example_is_a_request_the_route_accepts(example):
    method, path = operation(example)
    op = DOC["paths"][path][method]
    params = {(p["in"], p["name"]): p for p in op.get("parameters", [])}
    given = {("path", k) for k in example.get("path", {})} | {("query", k) for k in example.get("query", {})} \
        | {("header", k.lower()) for k in example.get("headers", {})}
    assert given <= set(params), given - set(params)
    missing = [k for k, p in params.items() if p.get("required") and k not in given]
    assert not missing, missing
    route = route_for(method, path)
    if "body" in example:
        assert route.body_field is not None, "the route takes no body"
        TypeAdapter(route.body_field.field_info.annotation).validate_python(example["body"])
    else:
        assert "requestBody" not in op or not op["requestBody"].get("required"), "the route needs a body"


def test_every_documented_body_has_an_example():
    with_body = {f"{m.upper()} {p}" for p, ops in DOC["paths"].items() for m, op in ops.items()
                 if "requestBody" in op}
    assert with_body <= {e["operation"] for e in EXAMPLES}, with_body - {e["operation"] for e in EXAMPLES}
