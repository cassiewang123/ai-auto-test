"""Rework P1-13 tests: classify FastAPI Form/File fields separately from query params."""
from __future__ import annotations

from pathlib import Path

from app.services.param_audit import audit_and_synthesize_plan
from app.services.source_param_extractor import (
    build_source_contract_index,
    match_endpoint_contract,
)


def _make_case(**kwargs):
    defaults = {
        "id": "p113-case",
        "title": "P113 upload",
        "method": "POST",
        "url": "/upload",
        "params": {},
        "body": None,
        "headers": {},
    }
    defaults.update(kwargs)
    return type("FakeCase", (), defaults)()


def test_fastapi_form_and_file_are_not_put_in_query_params(tmp_path: Path) -> None:
    (tmp_path / "app.py").write_text(
        '''
from typing import Annotated
from fastapi import FastAPI, File, Form, Query, UploadFile

app = FastAPI()

@app.post("/upload")
def upload(file: UploadFile = File(...), note: str = Form(...), tag: str = Query("default")):
    return {"note": note, "tag": tag}

@app.post("/upload-annotated")
def upload_annotated(
    file: Annotated[UploadFile, File(...)],
    note: Annotated[str, Form(...)],
):
    return {"note": note}
''',
        encoding="utf-8",
    )
    index = build_source_contract_index(str(tmp_path))

    c1 = match_endpoint_contract("/upload", "POST", index.contracts)
    assert c1 is not None
    assert c1.has_multipart_file is True
    assert [q.name for q in c1.query_params] == ["tag"]
    assert [f.name for f in c1.form_params] == ["note"]
    assert c1.form_params[0].required is True

    c2 = match_endpoint_contract("/upload-annotated", "POST", index.contracts)
    assert c2 is not None
    assert c2.has_multipart_file is True
    assert c2.query_params == []
    assert [f.name for f in c2.form_params] == ["note"]
    assert c2.form_params[0].required is True

    # Misplacing Form field in Query must emit location_mismatch and move it to body
    misplaced = audit_and_synthesize_plan(
        case=_make_case(url="/upload-annotated", params={"note": "hi"}, body=None),
        contract=c2,
        table=None,
        fallback_tables=[],
        code_table_values=None,
        variables={},
        existing_path_values={},
        run_token="AITEST_P113",
        seed=0,
        create_like=False,
    )
    assert misplaced.param_audit["status"] == "mismatch"
    assert any(i["code"] == "location_mismatch" for i in misplaced.param_audit["issues"])
    assert misplaced.corrected_params == {}
    assert misplaced.corrected_body == {"note": "hi"}

    # Correct placement passes
    valid = audit_and_synthesize_plan(
        case=_make_case(url="/upload", params={"tag": "v1"}, body={"note": "hi"}),
        contract=c1,
        table=None,
        fallback_tables=[],
        code_table_values=None,
        variables={},
        existing_path_values={},
        run_token="AITEST_P113",
        seed=0,
        create_like=False,
    )
    assert valid.param_audit["status"] == "valid"
    assert "tag" in valid.corrected_params
    assert "note" not in valid.corrected_params
    assert valid.corrected_body == {"note": "hi"}
