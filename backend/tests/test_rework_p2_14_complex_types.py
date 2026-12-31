"""P2-14: dict value_type / Union 多分支 / Optional 嵌套 / Java 泛型集合约束提取与审计."""
from __future__ import annotations

from pathlib import Path

from app.services.param_audit import audit_and_synthesize_plan
from app.services.source_param_extractor import (
    build_source_contract_index,
    match_endpoint_contract,
)


def _make_case(**kwargs):
    defaults = {
        "id": "p214-case",
        "title": "P214 complex types",
        "method": "POST",
        "url": "/orders/complex",
        "params": {},
        "body": None,
        "headers": {},
    }
    defaults.update(kwargs)
    return type("FakeCase", (), defaults)()


def _audit(case, contract):
    return audit_and_synthesize_plan(
        case=case,
        contract=contract,
        table=None,
        fallback_tables=[],
        code_table_values=None,
        variables={},
        existing_path_values={},
        run_token="{{SECRET_9jpy6m9c}}",
        seed=0,
        create_like=False,
    )


def _build_source(tmp_path: Path):
    (tmp_path / "app.py").write_text(
        '''
from typing import Annotated, Dict, List, Literal, Optional, Union
from fastapi import FastAPI, Query
from pydantic import BaseModel, Field

app = FastAPI()

class Inner(BaseModel):
    code: str = Field(..., min_length=2)

class ComplexReq(BaseModel):
    scores: Dict[str, int] = Field(..., min_length=1)
    flags: dict[str, str]
    status_map: dict[str, Literal["A", "B"]]
    union_val: Union[int, str]
    lit_or_int: Literal["a", "b"] | int
    opt_union: Optional[Union[int, str]] = None
    nested_opt: Optional[Annotated[Union[int, str], Field(description="x")]] = None
    items: list[int]
    nested: Optional[Inner] = None

@app.post("/orders/complex")
def complex_endpoint(payload: ComplexReq):
    return payload
''',
        encoding="utf-8",
    )
    index = build_source_contract_index(str(tmp_path))
    return match_endpoint_contract("/orders/complex", "POST", index.contracts)


def test_extracts_value_types_unions_and_nested_optional(tmp_path: Path):
    contract = _build_source(tmp_path)
    assert contract is not None
    fields = {f.name: f for f in contract.body_fields}

    assert fields["scores"].type_name == "object"
    assert fields["scores"].value_type == "integer"
    assert fields["flags"].value_type == "string"
    assert fields["status_map"].value_type == "string"
    assert fields["status_map"].value_enum_values == ["A", "B"]

    assert fields["union_val"].allowed_types == ["integer", "string"]
    assert fields["opt_union"].allowed_types == ["integer", "string"]
    assert fields["opt_union"].required is False
    assert fields["nested_opt"].allowed_types == ["integer", "string"]
    assert fields["nested_opt"].required is False

    assert fields["lit_or_int"].allowed_types == ["string", "integer"]
    assert fields["lit_or_int"].enum_values == ["a", "b"]
    assert "string" in fields["lit_or_int"].enum_types

    assert fields["items"].type_name == "array" and fields["items"].item_type == "integer"
    assert fields["nested"].required is False
    assert [nf.name for nf in fields["nested"].nested_fields] == ["code"]


def test_dict_value_type_mismatch_is_detected_and_corrected(tmp_path: Path):
    contract = _build_source(tmp_path)
    res = _audit(
        _make_case(
            body={
                "scores": {"a": "bad"},
                "flags": {"k": "ok"},
                "status_map": {"k": "C"},
                "union_val": 5,
                "lit_or_int": "a",
                "items": [1],
            }
        ),
        contract,
    )
    assert res.param_audit["status"] == "mismatch"
    pairs = {(i["field"], i["code"]) for i in res.param_audit["issues"]}
    assert ("scores.a", "type_mismatch") in pairs
    assert ("status_map.k", "type_mismatch") in pairs
    body = res.corrected_body
    assert isinstance(body["scores"]["a"], int)
    assert body["status_map"]["k"] in {"A", "B"}


def test_union_branch_values_pass_and_bad_values_are_fixed(tmp_path: Path):
    contract = _build_source(tmp_path)
    ok = _audit(
        _make_case(
            body={
                "scores": {"a": 1},
                "flags": {"k": "v"},
                "status_map": {"k": "A"},
                "union_val": "hello",
                "lit_or_int": 7,
                "opt_union": 3,
                "nested_opt": "text",
                "items": [1, 2],
                "nested": {"code": "xy"},
            }
        ),
        contract,
    )
    assert ok.param_audit["status"] == "valid", ok.param_audit["issues"]

    bad = _audit(
        _make_case(
            body={
                "scores": {"a": 1},
                "flags": {"k": "v"},
                "status_map": {"k": "A"},
                "union_val": {},
                "lit_or_int": [],
                "opt_union": {},
                "nested_opt": [],
                "items": [1],
                "nested": {"code": "xy"},
            }
        ),
        contract,
    )
    assert bad.param_audit["status"] == "mismatch"
    pairs = {(i["field"], i["code"]) for i in bad.param_audit["issues"]}
    for field in ("union_val", "lit_or_int", "opt_union", "nested_opt"):
        assert (field, "type_mismatch") in pairs, field
    body = bad.corrected_body
    assert isinstance(body["union_val"], int)
    assert isinstance(body["lit_or_int"], str) and body["lit_or_int"] in {"a", "b"}
    assert isinstance(body["opt_union"], int)
    assert isinstance(body["nested_opt"], int)


def test_expected_contract_exposes_type_constraints(tmp_path: Path):
    contract = _build_source(tmp_path)
    res = _audit(_make_case(body={"scores": {"a": 1}}), contract)
    expected = res.param_audit["expected_contract"]
    fields = {f["name"]: f for f in expected["body_fields"]}
    assert fields["scores"]["value_type"] == "integer"
    assert fields["union_val"]["allowed_types"] == ["integer", "string"]
    assert fields["lit_or_int"]["enum_values"] == ["a", "b"]


def test_java_generic_collections_keep_element_and_map_value_types(tmp_path: Path):
    (tmp_path / "dto").mkdir()
    (tmp_path / "controller").mkdir()
    (tmp_path / "dto" / "BigReq.java").write_text(
        '''
package demo.dto;
import java.util.*;
public class BigReq {
    private List<Long> ids;
    private Set<Integer> nums;
    private Map<String, Long> amounts;
    private List<Map<String, Integer>> rows;
}
''',
        encoding="utf-8",
    )
    (tmp_path / "controller" / "BigController.java").write_text(
        '''
package demo.controller;
import demo.dto.*;
import org.springframework.web.bind.annotation.*;
@RestController
@RequestMapping("/api/big")
public class BigController {
    @PostMapping("/save")
    public Object save(@RequestBody BigReq req) { return null; }
}
''',
        encoding="utf-8",
    )
    index = build_source_contract_index(str(tmp_path))
    contract = match_endpoint_contract("/api/big/save", "POST", index.contracts)
    assert contract is not None
    fields = {f.name: f for f in contract.body_fields}
    assert fields["ids"].type_name == "array" and fields["ids"].item_type == "integer"
    assert fields["nums"].type_name == "array" and fields["nums"].item_type == "integer"
    assert fields["amounts"].type_name == "object"
    assert fields["amounts"].value_type == "integer"
    assert fields["rows"].type_name == "array"
