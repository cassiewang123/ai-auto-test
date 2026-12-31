"""Rework P1-11 tests: Enum and Literal constraint extraction and validation."""
from __future__ import annotations

from pathlib import Path

from app.services.param_audit import audit_and_synthesize_plan
from app.services.source_param_extractor import (
    build_source_contract_index,
    match_endpoint_contract,
)


def _make_case(**kwargs):
    defaults = {
        "id": "p111-case",
        "title": "P111 Enum/Literal",
        "method": "POST",
        "url": "/orders/status",
        "params": {},
        "body": None,
        "headers": {},
    }
    defaults.update(kwargs)
    return type("FakeCase", (), defaults)()


def _build_enum_source(tmp_path: Path):
    (tmp_path / "app.py").write_text(
        '''
from enum import Enum
from typing import Literal, Optional
from fastapi import FastAPI
from pydantic import BaseModel

app = FastAPI()

class Status(str, Enum):
    PAID = "PAID"
    PENDING = "PENDING"

class OrderStatusReq(BaseModel):
    status: Status = Status.PENDING
    req_status: Status
    kind: Literal["A", "B"]
    opt_status: Optional[Status] = None

@app.post("/orders/status")
def update_status(payload: OrderStatusReq):
    return payload
''',
        encoding="utf-8",
    )
    index = build_source_contract_index(str(tmp_path))
    return match_endpoint_contract("/orders/status", "POST", index.contracts)


def test_enum_and_literal_valid_values_pass(tmp_path: Path) -> None:
    contract = _build_enum_source(tmp_path)
    assert contract is not None
    fields = {f.name: f for f in contract.body_fields}
    assert fields["status"].type_name == "string"
    assert fields["status"].enum_values == ["PAID", "PENDING"]
    assert fields["status"].default_value == "PENDING"
    assert fields["kind"].type_name == "string"
    assert fields["kind"].enum_values == ["A", "B"]
    assert fields["opt_status"].enum_values == ["PAID", "PENDING"]
    assert fields["opt_status"].required is False

    res = audit_and_synthesize_plan(
        case=_make_case(body={"status": "PAID", "req_status": "PAID", "kind": "A"}),
        contract=contract,
        table=None,
        fallback_tables=[],
        code_table_values=None,
        variables={},
        existing_path_values={},
        run_token="AITEST_P111",
        seed=0,
        create_like=False,
    )
    assert res.param_audit["status"] == "valid"
    assert res.param_audit["error_count"] == 0
    assert res.corrected_body["status"] == "PAID"
    assert res.corrected_body["kind"] == "A"


def test_enum_and_literal_invalid_and_missing_values_are_fixed(tmp_path: Path) -> None:
    contract = _build_enum_source(tmp_path)
    assert contract is not None

    res = audit_and_synthesize_plan(
        case=_make_case(body={"status": "BOGUS", "kind": "Z"}),
        contract=contract,
        table=None,
        fallback_tables=[],
        code_table_values=None,
        variables={},
        existing_path_values={},
        run_token="AITEST_P111",
        seed=0,
        create_like=False,
    )
    assert res.param_audit["status"] == "mismatch"
    codes = {i["code"] for i in res.param_audit["issues"]}
    assert "enum_mismatch" in codes
    assert res.corrected_body["status"] in {"PAID", "PENDING"}
    assert res.corrected_body["kind"] in {"A", "B"}
    assert res.corrected_body["status"] != {}
    assert not str(res.corrected_body["kind"]).startswith("AITEST_")

    missing_res = audit_and_synthesize_plan(
        case=_make_case(body={}),
        contract=contract,
        table=None,
        fallback_tables=[],
        code_table_values=None,
        variables={},
        existing_path_values={},
        run_token="AITEST_P111",
        seed=1,
        create_like=False,
    )
    assert missing_res.corrected_body["req_status"] in {"PAID", "PENDING"}
    assert missing_res.corrected_body["kind"] in {"A", "B"}
