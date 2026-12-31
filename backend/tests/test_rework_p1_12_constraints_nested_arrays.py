"""Rework P1-12 tests: min_length, exclusive gt/lt bounds, nested DTOs, typed array elements."""
from __future__ import annotations

from pathlib import Path

from app.services.param_audit import audit_and_synthesize_plan
from app.services.source_param_extractor import (
    build_source_contract_index,
    match_endpoint_contract,
)


def _make_case(**kwargs):
    defaults = {
        "id": "p112-case",
        "title": "P112 constraints",
        "method": "POST",
        "url": "/orders/validate",
        "params": {},
        "body": None,
        "headers": {},
    }
    defaults.update(kwargs)
    return type("FakeCase", (), defaults)()


def _build_contract(tmp_path: Path):
    (tmp_path / "app.py").write_text(
        '''
from fastapi import FastAPI, Query
from pydantic import BaseModel, Field

app = FastAPI()

class Inner(BaseModel):
    name: str
    qty: int = Field(..., gt=0)

class Item(BaseModel):
    sku: str
    count: int = Field(..., ge=1)

class OrderPayload(BaseModel):
    code: str = Field(..., min_length=8)
    inner: Inner
    items: list[Item]
    scores: list[int]
    gt_val: int = Field(..., gt=0)
    lt_val: int = Field(..., lt=10)

@app.post("/orders/validate")
def validate_order(payload: OrderPayload, search: str = Query(..., min_length=6)):
    return payload
''',
        encoding="utf-8",
    )
    index = build_source_contract_index(str(tmp_path))
    return match_endpoint_contract("/orders/validate", "POST", index.contracts)


def test_exclusive_bounds_min_length_nested_dto_and_typed_arrays(tmp_path: Path) -> None:
    contract = _build_contract(tmp_path)
    assert contract is not None

    fields = {f.name: f for f in contract.body_fields}
    assert fields["gt_val"].exclusive_minimum == 0
    assert fields["lt_val"].exclusive_maximum == 10
    assert fields["code"].min_length == 8
    assert [nf.name for nf in fields["inner"].nested_fields] == ["name", "qty"]
    assert [nf.name for nf in fields["items"].nested_fields] == ["sku", "count"]
    assert fields["scores"].item_type == "integer"

    case = _make_case(
        params={"search": "ab"},
        body={
            "code": "xy",
            "inner": {},
            "items": [],
            "scores": ["bad"],
            "gt_val": 0,
            "lt_val": 10,
        },
    )
    res = audit_and_synthesize_plan(
        case=case,
        contract=contract,
        table=None,
        fallback_tables=[],
        code_table_values=None,
        variables={},
        existing_path_values={},
        run_token="AITEST_P112",
        seed=0,
        create_like=False,
    )
    assert res.param_audit["status"] == "mismatch"
    issues = res.param_audit["issues"]
    issue_pairs = {(i["field"], i["code"]) for i in issues}
    assert ("code", "min_length_violation") in issue_pairs
    assert ("search", "min_length_violation") in issue_pairs
    assert ("gt_val", "range_violation") in issue_pairs
    assert ("lt_val", "range_violation") in issue_pairs
    assert ("inner.name", "missing_required") in issue_pairs
    assert ("inner.qty", "missing_required") in issue_pairs
    assert ("scores[0]", "type_mismatch") in issue_pairs

    body = res.corrected_body
    assert len(body["code"]) >= 8
    assert len(res.corrected_params["search"]) >= 6
    assert body["gt_val"] > 0
    assert body["lt_val"] < 10
    assert "name" in body["inner"] and body["inner"]["qty"] > 0
    assert len(body["items"]) >= 1 and "sku" in body["items"][0] and body["items"][0]["count"] >= 1
    assert len(body["scores"]) == 1 and isinstance(body["scores"][0], int)


def test_missing_nested_and_arrays_generate_non_empty_valid_structures(
    tmp_path: Path,
) -> None:
    contract = _build_contract(tmp_path)
    assert contract is not None

    res = audit_and_synthesize_plan(
        case=_make_case(params={}, body={}),
        contract=contract,
        table=None,
        fallback_tables=[],
        code_table_values=None,
        variables={},
        existing_path_values={},
        run_token="AITEST_P112",
        seed=0,
        create_like=False,
    )
    body = res.corrected_body
    assert len(body["code"]) >= 8
    assert body["gt_val"] > 0
    assert body["lt_val"] < 10
    assert "name" in body["inner"] and body["inner"]["qty"] > 0
    assert len(body["items"]) == 1 and "sku" in body["items"][0]
    assert len(body["scores"]) == 1 and isinstance(body["scores"][0], int)
    assert len(res.corrected_params["search"]) >= 6
