"""Rework P1-10 tests: {{param}} matching, no false substring/id normalization, include_router prefixes."""
from __future__ import annotations

from pathlib import Path

from app.services.source_param_extractor import (
    build_source_contract_index,
    match_endpoint_contract,
)


def _write(root: Path, rel: str, content: str) -> None:
    target = root / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")


def test_double_brace_path_param_matches_fastapi_route(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "app.py",
        '''
from fastapi import FastAPI

app = FastAPI()

@app.post("/orders/{order_id}/detail")
def order_detail(order_id: str):
    return {"order_id": order_id}

@app.post("/login")
def login():
    return {"ok": True}

@app.get("/{any_id}")
def root_catchall(any_id: str):
    return {"id": any_id}
''',
    )
    index = build_source_contract_index(str(tmp_path))

    matched = match_endpoint_contract(
        "{{baseUrl}}/orders/{{order_id}}/detail", "POST", index.contracts
    )
    assert matched is not None
    assert matched.method_name == "order_detail"

    # /orders/123/extra must NOT substring-match /orders/{order_id}
    assert (
        match_endpoint_contract("/orders/123/extra", "POST", index.contracts) is None
    )

    # /api/login2 must NOT match lone /{any_id} or /login
    assert (
        match_endpoint_contract("{{baseUrl}}/api/login2", "POST", index.contracts)
        is None
    )
    # /login2 must NOT normalize to {id} and match /{any_id} — Wait: root /{any_id}
    # literally matches a single-segment GET, whereas POST /login2 should NOT match POST /login.
    login2_post = match_endpoint_contract(
        "{{baseUrl}}/login2", "POST", [c for c in index.contracts if c.method_name == "login"]
    )
    assert login2_post is None

    # Exact /login still matches login
    login_exact = match_endpoint_contract("{{baseUrl}}/login", "POST", index.contracts)
    assert login_exact is not None
    assert login_exact.method_name == "login"

    # Alphanumeric word like login2 must NOT match numeric-only routes or lone catchall suffix
    assert (
        match_endpoint_contract(
            "/v1/login2", "GET", [c for c in index.contracts if c.method_name == "root_catchall"]
        )
        is None
    )


def test_include_router_same_and_cross_file_prefixes(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "routers/__init__.py",
        "",
    )
    _write(
        tmp_path,
        "routers/orders.py",
        '''
from fastapi import APIRouter

router = APIRouter(prefix="/orders")

@router.post("/create")
def create_order():
    return {}

@router.post("/{order_id}/detail")
def order_detail(order_id: str):
    return {}
''',
    )
    _write(
        tmp_path,
        "routers/api.py",
        '''
from fastapi import APIRouter
from routers import orders

api_router = APIRouter(prefix="/v1")
api_router.include_router(orders.router, prefix="/shop")
''',
    )
    _write(
        tmp_path,
        "main.py",
        '''
from fastapi import FastAPI
from routers.api import api_router

app = FastAPI()
app.include_router(api_router, prefix="/api")
''',
    )

    index = build_source_contract_index(str(tmp_path))
    m_create = match_endpoint_contract(
        "{{baseUrl}}/api/v1/shop/orders/create", "POST", index.contracts
    )
    assert m_create is not None
    assert m_create.method_name == "create_order"
    assert m_create.path == "/api/v1/shop/orders/create"

    m_detail = match_endpoint_contract(
        "{{baseUrl}}/api/v1/shop/orders/{{order_id}}/detail", "POST", index.contracts
    )
    assert m_detail is not None
    assert m_detail.method_name == "order_detail"
    assert m_detail.path == "/api/v1/shop/orders/{order_id}/detail"
