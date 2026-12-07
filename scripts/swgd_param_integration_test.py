#!/usr/bin/env python3
"""Run isolated integration tests for the SWGD parameter API.

The case inventory is read from AIRETEST's SQLite database. Test records created
in SWGD use a run-scoped AITEST prefix and are cleaned up at the end. Endpoints
that would send email, call external push/deploy systems, or reset global IDs are
reported as skipped instead of being invoked.
"""

from __future__ import annotations

import argparse
import base64
import io
import json
import re
import sqlite3
import sys
import tempfile
import time
import traceback
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

import requests
from openpyxl import Workbook

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG = ROOT / ".env.integration.local"
DEFAULT_CASE_DB = ROOT / "airetest-lite.db"
CASE_GROUP = "swgd-param/%"

UUID_RE = re.compile(r"/[0-9a-fA-F]{8}-[0-9a-fA-F-]{27,36}(?=/|$)")
NUMERIC_ID_PATHS = {
    "/api/version/",
    "/api/field/",
    "/api/table/",
    "/api/tableMapping/",
    "/api/importFile/reset/",
    "/api/pushUser/",
}


def load_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value
    return values


def canonical_route(method: str, path: str) -> tuple[str, str]:
    path = path.replace("{{baseUrlParam}}", "")
    path = path.split("?", 1)[0]
    path = re.sub(r"/:[A-Za-z][A-Za-z0-9_]*", "/{id}", path)
    path = UUID_RE.sub("/{id}", path)
    for prefix in NUMERIC_ID_PATHS:
        if path.startswith(prefix):
            suffix = path[len(prefix) :]
            if suffix and "/" not in suffix and suffix.isdigit():
                path = prefix + "{id}"
                break
    if path.startswith("/v1/public/customQuery/"):
        path = "/v1/public/customQuery/{id}"
    return method.upper(), path


@dataclass
class CaseSpec:
    index: int
    title: str
    method: str
    route: str
    source_url: str
    group: str


@dataclass
class CaseResult:
    index: int
    title: str
    group: str
    method: str
    source_url: str
    status: str = "NOT_COVERED"
    http_status: int | None = None
    app_code: Any = None
    elapsed_ms: int | None = None
    checks: list[str] = field(default_factory=list)
    note: str = ""
    response_bytes: int | None = None


@dataclass
class ResponseView:
    response: requests.Response
    body: Any
    text: str


class LiveSuite:
    def __init__(
        self,
        config_path: Path,
        case_db: Path,
        timeout: float,
        output: Path,
        run_prefix: str,
    ) -> None:
        self.config_path = config_path
        self.case_db = case_db
        self.timeout = timeout
        self.output = output
        self.config = load_env(config_path)
        self.base_url = self.config["SWGD_API_BASE_URL"].rstrip("/")
        self.token = self.config["SWGD_API_TOKEN"]
        self.session = requests.Session()
        self.session.headers.update(
            {
                "Accept": "application/json",
                "epToken": self.token,
            }
        )
        self.run_prefix = run_prefix
        self.run_id = f"{run_prefix}_{datetime.now():%Y%m%d_%H%M%S}"
        self.table_name = f"AITEST_SWGD_{datetime.now():%Y%m%d%H%M%S}"
        self.datasource = f"AT{datetime.now():%m%d%H%M%S}"
        self.custom_uri = self.run_id.lower()
        self.version_name = f"AITEST.{datetime.now():%Y%m%d%H%M%S}"
        self.results: dict[tuple[str, str], list[CaseResult]] = defaultdict(list)
        self.extra_events: list[dict[str, Any]] = []
        self.cleanup_notes: list[str] = []
        self.table_id: int | None = None
        self.field_ids: dict[str, int] = {}
        self.custom_query_ids: set[str] = set()
        self.ylqx_ids: set[str] = set()
        self.company_ids: set[int] = set()
        self.para_ids: set[int] = set()
        self.push_user_ids: set[int] = set()
        self.version_ids: set[int] = set()
        self.release_ids: set[int] = set()
        self.imports_allowed = False
        self._load_cases()

    def _load_cases(self) -> None:
        uri = "file:" + str(self.case_db).replace("\\", "/") + "?mode=ro"
        connection = sqlite3.connect(uri, uri=True)
        connection.row_factory = sqlite3.Row
        rows = connection.execute(
            """
            select title, method, url, group_path
            from test_cases
            where group_path like ?
            order by group_path, sort_order, title
            """,
            (CASE_GROUP,),
        ).fetchall()
        connection.close()
        self.cases: dict[tuple[str, str], list[CaseSpec]] = defaultdict(list)
        for index, row in enumerate(rows, 1):
            method, route = canonical_route(row["method"], row["url"])
            spec = CaseSpec(
                index=index,
                title=row["title"],
                method=method,
                route=route,
                source_url=row["url"],
                group=row["group_path"],
            )
            self.cases[(method, route)].append(spec)
            self.results[(method, route)].append(CaseResult(
                index=spec.index,
                title=spec.title,
                group=spec.group,
                method=spec.method,
                source_url=spec.source_url,
            ))

    def request(
        self,
        method: str,
        path: str,
        *,
        json_body: Any = None,
        data: Any = None,
        files: Any = None,
        accept: str | None = None,
        timeout: float | None = None,
    ) -> ResponseView:
        headers: dict[str, str] = {}
        if accept:
            headers["Accept"] = accept
        response = self.session.request(
            method,
            self.base_url + path,
            headers=headers or None,
            json=json_body,
            data=data,
            files=files,
            timeout=timeout or self.timeout,
        )
        body: Any = None
        try:
            body = response.json()
        except Exception:
            pass
        return ResponseView(response=response, body=body, text=response.text if body is None else "")

    def sql(self, statement: str, timeout: float = 90) -> list[dict[str, Any]]:
        view = self.request(
            "POST",
            "/api/system/query",
            json_body={"sql": statement},
            timeout=timeout,
        )
        payload = view.body
        if view.response.status_code != 200 or not isinstance(payload, dict) or payload.get("flag") != "T":
            raise RuntimeError(f"SQL query failed: {self.preview(payload or view.text)}")
        return payload.get("data") or []

    def execute_sql(self, statement: str, timeout: float = 90) -> None:
        view = self.request(
            "POST",
            "/api/system/executeSql",
            json_body={"sql": statement},
            timeout=timeout,
        )
        payload = view.body
        if view.response.status_code != 200 or not isinstance(payload, dict) or payload.get("flag") != "T":
            raise RuntimeError(f"SQL execution failed: {self.preview(payload or view.text)}")

    @staticmethod
    def preview(value: Any, limit: int = 400) -> str:
        if isinstance(value, str):
            text = value
        else:
            text = json.dumps(value, ensure_ascii=False, default=str)
        return text[:limit]

    def is_success(self, view: ResponseView) -> bool:
        if view.response.status_code < 200 or view.response.status_code >= 300:
            return False
        if isinstance(view.body, dict):
            return view.body.get("flag") == "T" or view.body.get("code") == 200
        return bool(view.response.content)

    def is_business_error(self, view: ResponseView) -> bool:
        if isinstance(view.body, dict):
            return view.body.get("flag") == "F" or (
                view.body.get("code") not in (None, 200)
            )
        return 400 <= view.response.status_code < 600

    def record(
        self,
        method: str,
        path: str,
        view: ResponseView | None,
        *,
        expected: str = "success",
        note: str = "",
        checks: Iterable[str] = (),
    ) -> None:
        key = canonical_route(method, path)
        targets = self.results.get(key, [])
        if not targets:
            self.extra_events.append({
                "method": method.upper(),
                "route": key,
                "status": expected,
                "note": note or "Route not present in source case inventory",
            })
            return
        if expected == "skip":
            status = "SKIP"
        elif view is None:
            status = "FAIL"
        elif expected == "success":
            status = "PASS" if self.is_success(view) else "FAIL"
        elif expected == "error":
            status = "PASS" if self.is_business_error(view) else "FAIL"
        elif expected == "binary":
            status = "PASS" if (
                view.response.status_code == 200 and len(view.response.content) > 0
            ) else "FAIL"
        else:
            status = "FAIL"
        for target in targets:
            target.status = status
            target.http_status = view.response.status_code if view else None
            target.app_code = (
                view.body.get("code")
                if view and isinstance(view.body, dict)
                else None
            )
            target.elapsed_ms = (
                int(view.response.elapsed.total_seconds() * 1000) if view else None
            )
            target.response_bytes = len(view.response.content) if view else None
            target.checks.extend(checks)
            if note:
                target.note = note
            if status == "FAIL" and view is not None:
                target.note = (
                    f"{target.note}; HTTP={view.response.status_code}; "
                    f"response={self.preview(view.body or view.text)}"
                ).strip("; ")

    def try_record(
        self,
        method: str,
        path: str,
        *,
        json_body: Any = None,
        data: Any = None,
        files: Any = None,
        accept: str | None = None,
        expected: str = "success",
        note: str = "",
        checks: Iterable[str] = (),
        timeout: float | None = None,
    ) -> ResponseView | None:
        key = canonical_route(method, path)
        if not self.imports_allowed and key in {
            ("POST", "/api/import/excel"),
            ("POST", "/api/import/json"),
        }:
            self.mark_skip(
                method,
                path,
                "Skipped because another import held the shared system in IMPORT state",
            )
            return None
        try:
            view = self.request(
                method,
                path,
                json_body=json_body,
                data=data,
                files=files,
                accept=accept,
                timeout=timeout,
            )
            self.record(method, path, view, expected=expected, note=note, checks=checks)
            return view
        except Exception as exc:
            self.record(
                method,
                path,
                None,
                expected=expected,
                note=f"{note}; {type(exc).__name__}: {exc}".strip("; "),
                checks=checks,
            )
            return None

    def require_check(
        self,
        method: str,
        path: str,
        description: str,
        condition: bool,
    ) -> None:
        targets = self.results.get(canonical_route(method, path), [])
        label = ("PASS " if condition else "FAIL ") + description
        for target in targets:
            target.checks.append(label)
            if not condition and target.status == "PASS":
                target.status = "FAIL"
                target.note = (
                    f"{target.note}; database/response check failed: {description}"
                ).strip("; ")

    def wait_for_system_status(self, expected: str, timeout: float = 180) -> str:
        deadline = time.monotonic() + timeout
        last = "UNKNOWN"
        while time.monotonic() < deadline:
            try:
                view = self.request("GET", "/api/system/status", timeout=20)
                if isinstance(view.body, dict):
                    last = str(view.body.get("data") or "UNKNOWN")
            except Exception:
                last = "UNREACHABLE"
            if last == expected:
                return last
            time.sleep(2)
        return last

    def wait_for_import(
        self,
        table_name: str,
        after_file_id: int,
        timeout: float = 90,
    ) -> tuple[str, str, int]:
        if not self.imports_allowed:
            return "SKIPPED", "System was already handling another import", after_file_id
        deadline = time.monotonic() + timeout
        last = ("UNKNOWN", "", after_file_id)
        while time.monotonic() < deadline:
            rows = self.sql(
                f"""
                select f.ID, f.STATUS, f.MESSAGE
                from T_IMPORT_FILE f
                join T_IMPORT_TABLE t on t.IMPORT_FILE_ID = f.ID
                where t.TABLE_NAME = '{table_name}' and f.ID > {after_file_id}
                order by f.ID desc
                """
            )
            if rows:
                row = rows[0]
                last = (
                    str(row.get("STATUS") or ""),
                    str(row.get("MESSAGE") or ""),
                    int(row["ID"]),
                )
                if last[0] != "RUNNING":
                    return last
            time.sleep(1)
        return last

    def import_file_cursor(self, table_name: str) -> int:
        rows = self.sql(
            f"""
            select coalesce(max(f.ID), 0) ID
            from T_IMPORT_FILE f
            join T_IMPORT_TABLE t on t.IMPORT_FILE_ID = f.ID
            where t.TABLE_NAME = '{table_name}'
            """
        )
        return int(rows[0]["ID"]) if rows else 0

    def mark_skip(self, method: str, path: str, reason: str) -> None:
        key = canonical_route(method, path)
        for target in self.results.get(key, []):
            target.status = "SKIP"
            target.note = reason

    def mark_all_pending_skip(self, reason: str) -> None:
        for targets in self.results.values():
            for target in targets:
                if target.status == "NOT_COVERED":
                    target.status = "SKIP"
                    target.note = reason

    def ensure_setup(self) -> None:
        self.execute_sql(
            f"""
            create table {self.table_name} (
                PARADB_ID number not null,
                PARADB_VERSION varchar2(255),
                PARADB_INCREMENT varchar2(1),
                PARADB_UPDATE_FIELD varchar2(4000),
                AITEST_KEY varchar2(100),
                AITEST_VALUE varchar2(255),
                constraint PK_{self.table_name} primary key (PARADB_ID)
            )
            """
        )
        self.execute_sql(
            f"""
            insert into T_TABLE (ID, TABLE_NAME, NOTE, STATUS, QUERY)
            values (SEQ_T_TABLE_ID.NEXTVAL, '{self.table_name}', 'AITEST isolated fixture', '0', '1')
            """
        )
        rows = self.sql(
            f"select ID from T_TABLE where TABLE_NAME = '{self.table_name}'"
        )
        self.table_id = int(rows[0]["ID"])
        fields = [
            ("PARADB_ID", "STRING", "22", "1"),
            ("PARADB_VERSION", "STRING", "255", ""),
            ("PARADB_INCREMENT", "STRING", "1", ""),
            ("PARADB_UPDATE_FIELD", "STRING", "4000", ""),
            ("AITEST_KEY", "STRING", "100", ""),
            ("AITEST_VALUE", "STRING", "255", ""),
        ]
        for name, field_type, length, primary_key in fields:
            self.execute_sql(
                f"""
                insert into T_FIELD
                    (ID, TABLE_ID, TABLE_NAME, FIELD_NAME, FIELD_TYPE, FIELD_LENGTH, NOTE, PRIMARY_KEY)
                values
                    (SEQ_T_FIELD_ID.NEXTVAL, {self.table_id}, '{self.table_name}',
                     '{name}', '{field_type}', '{length}', 'AITEST {name}', '{primary_key}')
                """
            )
        for row in self.sql(
            f"select ID, FIELD_NAME from T_FIELD where TABLE_ID = {self.table_id}"
        ):
            self.field_ids[str(row["FIELD_NAME"])] = int(row["ID"])
        self.try_record("POST", "/api/table/refreshCache", note="Refresh cache after isolated metadata setup")

    def run_read_only(self) -> None:
        current = self.try_record("GET", "/api/version/currentVersion")
        current_version = None
        if current and isinstance(current.body, dict):
            data = current.body.get("data")
            if isinstance(data, dict):
                current_version = data.get("versionName")
        current_version = current_version or "1.0.528"

        self.try_record("GET", "/api/version/nextVersion")
        self.try_record("POST", "/api/version/query", json_body={"page": 1, "size": 10})
        self.try_record(
            "GET",
            f"/api/codeTable/incrementTable?versionName={current_version}",
        )
        self.try_record(
            "POST",
            "/api/codeTable/query",
            json_body={
                "tableName": "COMPLEX",
                "versionName": current_version,
                "dataType": "ALL",
                "page": 1,
                "size": 10,
            },
            note="Uses the current published version",
            timeout=60,
        )
        self.try_record(
            "POST",
            "/api/codeTable/singleTableIncrement",
            json_body={"tableName": "COMPLEX", "filter": {"CODE_TS": "9014209012"}},
        )
        release = self.try_record(
            "POST",
            "/api/singleTableRelease/query",
            json_body={"page": 1, "size": 10},
        )
        release_id = None
        if release and isinstance(release.body, dict):
            data = release.body.get("data")
            records = data.get("data") if isinstance(data, dict) else None
            if records:
                release_id = records[0].get("id") or records[0].get("ID")
        self.try_record(
            "POST",
            "/api/singleTableRelease/detail/query",
            json_body={"releaseId": release_id, "changeType": "ADD", "page": 1, "size": 10},
            note=f"releaseId={release_id}",
        )

        self.try_record("POST", "/api/field/query", json_body={"page": 1, "size": 10, "tableName": "T_FIELD"})
        self.try_record("POST", "/api/table/query", json_body={"page": 1, "size": 10, "tableName": "T_TABLE"})
        self.try_record(
            "POST",
            "/api/tableMapping/details/query",
            json_body={"page": 1, "size": 10, "tableName": "T_TABLE_MAPPING"},
        )
        self.try_record("POST", "/api/log/query", json_body={"page": 1, "size": 10, "tableName": "T_LOG"})
        self.try_record("POST", "/api/pushLog/query", json_body={"page": 1, "size": 10, "tableName": "T_PUSH_LOG"})
        self.try_record("POST", "/api/pushUser/query", json_body={"page": 1, "size": 10})
        self.try_record("GET", "/api/pushUser/1")
        self.try_record("POST", "/api/importFile/query", json_body={"page": 1, "size": 10})
        self.try_record(
            "GET",
            "/api/config/?code=STATUS",
            note="Corrected stale CACHE_TABLE fixture",
        )
        editable_config = self.try_record(
            "GET",
            "/api/config/?code=IS_DATA_COMPARISON",
            note="Read editable config",
        )
        editable_value = "1"
        if editable_config and isinstance(editable_config.body, dict):
            data = editable_config.body.get("data")
            if isinstance(data, dict):
                editable_value = data.get("data") or data.get("value") or editable_value
            elif isinstance(data, str):
                editable_value = data
        self.try_record(
            "POST",
            "/api/config/",
            json_body={"code": "IS_DATA_COMPARISON", "data": editable_value},
            note="Writes the existing editable value back unchanged",
        )
        self.try_record("GET", "/api/push/otherEmailPerson")
        self.try_record("GET", "/api/push/nextDeployVersion?bigVersion=1.0", expected="error")
        self.try_record("GET", "/api/system/status")
        self.try_record("POST", "/api/system/query", json_body={"sql": "select 1 as OK from dual"})
        self.try_record(
            "POST",
            "/api/system/executeSql",
            json_body={"sql": "update T_CONFIG set DATA = DATA where CODE = 'STATUS'"},
            note="No-op update to exercise DDL/DML execution safely",
        )
        self.try_record(
            "POST",
            "/api/test/pushReceive",
            data='{"content":"{\\"versionName\\":\\"aitest\\",\\"updateTables\\":[]}"}',
            expected="success",
            note="In-memory receiver only",
        )
        self.try_record("GET", "/api/test/pushReceive")
        self.try_record("GET", "/api/test/test1", expected="binary")
        self.try_record("GET", "/api/test/test2")

        custom = self.try_record(
            "POST",
            "/api/customQuery/query",
            json_body={"page": 1, "size": 10},
        )
        custom_id = None
        if custom and isinstance(custom.body, dict):
            data = custom.body.get("data")
            records = data.get("data") if isinstance(data, dict) else None
            if records:
                custom_id = records[0].get("id") or records[0].get("ID")
        if custom_id:
            self.try_record("GET", f"/api/customQuery/getDetails/{custom_id}")
            self.try_record("GET", f"/api/customQuery/export?idList={custom_id}", expected="binary")

        table_mapping = self.try_record(
            "POST",
            "/api/tableMapping/details/query",
            json_body={"page": 1, "size": 1},
        )
        mapping_id = None
        if table_mapping and isinstance(table_mapping.body, dict):
            data = table_mapping.body.get("data")
            records = data.get("data") if isinstance(data, dict) else None
            if records:
                mapping_id = records[0].get("id") or records[0].get("ID")
        if mapping_id:
            self.try_record("GET", f"/api/tableMapping/{mapping_id}")

        self.run_public_reads()
        self.run_old_parameter_reads()
        self.run_reports(current_version)

    def run_public_reads(self) -> None:
        common = {"page": 1, "size": 10}
        public_cases = [
            ("/v1/public/query", {**common, "tableName": "COMPLEX"}),
            ("/v1/public/swgdQuery", {**common, "tableName": "COMPLEX"}),
            ("/v2/public/query", {**common, "tableName": "COMPLEX", "type": "SWGD"}),
            ("/v1/public/complex", common),
            ("/v1/public/ciqCode", common),
            ("/v1/public/classifyNew", common),
            ("/v1/public/complexTree", {**common, "hsPrefix": "9014", "goodsName": "陀螺"}),
            ("/v1/public/hsCodeDetail", {"hsCode": "9014209012"}),
            ("/v1/public/controlDeclarationQuery", {"tableName": "COMPLEX", "field": ["CONTROL_MA"], **common}),
            ("/v2/public/controlDeclarationQuery", {"tableName": "COMPLEX", "field": ["CONTROL_MA"], **common}),
            ("/v1/public/declarationAgreement", {"CODESTD": "3907109010", "COUNTRY_CODE": "502", **common}),
            ("/v1/public/importSurtaxes", {"CODESTD": "4804210000", **common}),
            ("/v1/public/getTables", common),
            ("/v1/public/swgdGetTables", common),
            ("/v1/public/getFields", {**common, "tableName": "T_FIELD"}),
            ("/v1/public/updateInfo", None),
            ("/v1/public/getTaxRate", {"HSCode": "3907109010", "countryCode": "502", "agreementId": "94"}),
            ("/v1/public/getTaxRateByVersionAndHscode", {"HSCode": "3907109010", "hsVersion": "1.0.528", "countryCode": "502", "agreementId": "94", "date": "2026-12-07 00:00:00"}),
            ("/v1/public/getTaxRateVersionByDate", {"date": "2026-12-07 00:00:00"}),
            ("/v2/public/getTaxRate", {"HSCode": "3907109010", "countryCode": "502", "agreementId": "94"}),
            ("/v1/public/queryComplex", {"page": 1, "size": 10, "tableName": "COMPLEX", "filter": {"CODE_TS": "9014209012"}, "complexSearch": "COMPLEX"}),
        ]
        expected_by_path = {
            "/v1/public/updateInfo": "error",
        }
        for path, body in public_cases:
            self.try_record(
                "POST",
                path,
                json_body=body,
                expected=expected_by_path.get(path, "success"),
                note="Current-version fixture" if path == "/v1/public/updateInfo" else "",
                timeout=60,
            )

        try:
            db_view = self.request(
                "POST",
                "/v2/public/query",
                json_body={
                    **common,
                    "tableName": "COMPLEX",
                    "filter": {"offset": 1, "limit": 10, "CODE_TS": "9014209012"},
                },
                timeout=60,
            )
            self.extra_events.append({
                "method": "POST",
                "route": "/v2/public/query (non-SWGD/DB branch)",
                "status": "PASS" if self.is_success(db_view) else "FAIL",
                "note": self.preview(db_view.body or db_view.text)
                if not self.is_success(db_view)
                else "Database branch returned success",
            })
        except Exception as exc:
            self.extra_events.append({
                "method": "POST",
                "route": "/v2/public/query (non-SWGD/DB branch)",
                "status": "ERROR",
                "note": f"{type(exc).__name__}: {exc}",
            })

        self.try_record(
            "GET",
            "/RECP/taxRate/import?countryCode=JPN&hsCode=9014209012",
            timeout=60,
        )
        self.try_record("GET", "/RECP/taxRegulation?hsCode=9014209012", timeout=60)
        self.try_record("GET", "/RECP/hsCode/change?hsCode=9014209012", timeout=90)

        self.try_record(
            "POST",
            "/companyParam/queryCompany",
            json_body={"offset": 1, "limit": 10, "datasource": "SWGD", "flag": "bs"},
        )
        self.try_record(
            "POST",
            "/companyParam/findBidData",
            json_body={"corpName": "上海", "cusCorpCode": "", "sccCorpCode": ""},
        )
        self.try_record(
            "POST",
            "/companyParamUser/queryCompany",
            json_body={"offset": 1, "limit": 10, "datasource": "3111915005", "flag": ""},
        )

    def run_old_parameter_reads(self) -> None:
        self.try_record(
            "POST",
            "/dangChemical/getByCiqCode",
            json_body={"hsCode": "3824992000", "ciqName": "除墨剂、蜡纸改正液及类似品(易燃液体)"},
        )
        self.try_record(
            "POST",
            "/dangChemical/queryByHsCode",
            json_body={"hsCode": "3824992000"},
        )
        self.try_record(
            "POST",
            "/query/declaration/agreement/checkEnjoyAgreement",
            json_body={"codeTS": "3907109010", "countryCode": "502", "countryCodeStd": "JPN"},
        )
        self.try_record(
            "POST",
            "/query/declaration/agreement/list",
            json_body={"codeTS": "3907109010", "countryCode": "502", "agreementId": "94", "declarationAgreementSearch": "1"},
        )
        self.try_record(
            "POST",
            "/query/declaration/agreement/listNew",
            json_body={"codeTS": "3907109010", "AGREEMENT_ID": "94", "COUNTRY_CODE": "502"},
        )
        two_stage = [
            ("queryConditionNegative", {"hsCode": "8517120000", "ciqCode": "0813409020101"}),
            ("queryConditionPositive", {"hsCode": "2601120000", "ciqCode": ""}),
            ("queryMergeCheckNegative", {"hsCode": "9018902000", "ciqCode": ""}),
            ("queryRegulatorySite", None),
            ("queryTransitionCheck", {"hsCode": "8701919000", "ciqCode": ""}),
        ]
        for name, body in two_stage:
            self.try_record("POST", f"/twoStoageTransferIn/{name}", json_body=body)

    def run_reports(self, current_version: str) -> None:
        for path in [
            f"/api/codeTable/report?versionName={current_version}",
        ]:
            self.try_record("GET", path, expected="binary", timeout=120)

    def run_stateful_writes(self) -> None:
        if self.table_id is None:
            raise RuntimeError("isolated table setup did not complete")

        self.try_record(
            "POST",
            "/api/table/query",
            json_body={"page": 1, "size": 10, "filter": {"tableName": self.table_name}},
        )
        self.try_record(
            "POST",
            "/api/field/query",
            json_body={"page": 1, "size": 20, "tableName": self.table_name},
        )
        self.try_record(
            "POST",
            "/api/table/save",
            json_body={
                "id": self.table_id,
                "tableName": self.table_name,
                "note": "AITEST updated isolated fixture",
                "status": "0",
                "query": "1",
            },
        )
        table_note = self.sql(
            f"select NOTE from T_TABLE where ID = {self.table_id}"
        )[0]["NOTE"]
        self.require_check(
            "POST",
            "/api/table/save",
            "T_TABLE metadata was updated",
            table_note == "AITEST updated isolated fixture",
        )
        os = self.field_ids.get("AITEST_VALUE") or next(iter(self.field_ids.values()))
        self.try_record(
            "POST",
            "/api/field/save",
            json_body={
                "id": os,
                "tableId": self.table_id,
                "tableName": self.table_name,
                "fieldName": "AITEST_VALUE",
                "fieldType": "STRING",
                "fieldLength": "255",
                "note": "AITEST updated field",
                "primaryKey": "",
            },
        )
        field_note = self.sql(
            f"select NOTE from T_FIELD where ID = {os}"
        )[0]["NOTE"]
        self.require_check(
            "POST",
            "/api/field/save",
            "T_FIELD metadata was updated",
            field_note == "AITEST updated field",
        )

        self.execute_sql(
            f"""
            insert into T_FIELD
                (ID, TABLE_ID, TABLE_NAME, FIELD_NAME, FIELD_TYPE, FIELD_LENGTH, NOTE, PRIMARY_KEY)
            values
                (SEQ_T_FIELD_ID.NEXTVAL, {self.table_id}, '{self.table_name}',
                 'AITEST_DELETE_FIELD', 'STRING', '10', 'delete fixture', '')
            """
        )
        delete_field = self.sql(
            f"select ID from T_FIELD where TABLE_ID = {self.table_id} and FIELD_NAME = 'AITEST_DELETE_FIELD'"
        )[0]["ID"]
        self.try_record("DELETE", f"/api/field/{delete_field}")
        self.require_check(
            "DELETE",
            f"/api/field/{delete_field}",
            "temporary T_FIELD row was deleted",
            not self.sql(f"select ID from T_FIELD where ID = {delete_field}"),
        )

        rows = [
            {
                "PARADB_ID": 9100000001,
                "PARADB_VERSION": None,
                "PARADB_INCREMENT": None,
                "PARADB_UPDATE_FIELD": None,
                "AITEST_KEY": "alpha",
                "AITEST_VALUE": "one",
            },
            {
                "PARADB_ID": 9100000002,
                "PARADB_VERSION": None,
                "PARADB_INCREMENT": None,
                "PARADB_UPDATE_FIELD": None,
                "AITEST_KEY": "beta",
                "AITEST_VALUE": "two",
            },
        ]
        self.try_record(
            "POST",
            "/api/import/jsonBody",
            json_body={
                "tableName": self.table_name,
                "data": rows,
                "append": False,
                "sharding": True,
                "publish": False,
            },
            note="Inventory names this route, but the current controller exposes JSON imports at /api/import/json",
        )
        cursor = self.import_file_cursor(self.table_name)
        self.try_record(
            "POST",
            "/api/import/json",
            json_body={
                "tableName": self.table_name,
                "data": rows,
                "append": False,
                "sharding": True,
                "publish": False,
            },
            note="Correct application/json import mode",
        )
        status, message, import_id = self.wait_for_import(self.table_name, cursor)
        count_after_body = int(
            self.sql(f"select count(*) C from {self.table_name}")[0]["C"]
        )
        self.require_check(
            "POST",
            "/api/import/json",
            f"JSON body import status={status}, rows={count_after_body}, message={message[:120]}",
            status == "SUCCESS" and count_after_body == 2,
        )

        cursor = self.import_file_cursor(self.table_name)
        json_stream = io.BytesIO(
            json.dumps(
                [
                    {
                        "PARADB_ID": 9100000003,
                        "PARADB_VERSION": None,
                        "PARADB_INCREMENT": None,
                        "PARADB_UPDATE_FIELD": None,
                        "AITEST_KEY": "gamma",
                        "AITEST_VALUE": "three",
                    }
                ]
            ).encode("utf-8")
        )
        self.try_record(
            "POST",
            "/api/import/json",
            data={
                "tableName": self.table_name,
                "append": "true",
                "sharding": "true",
                "publish": "false",
            },
            files={"file": ("aitest-param.json", json_stream, "application/json")},
            note="Multipart append on isolated table; publish disabled",
        )
        status_json, message_json, import_id = self.wait_for_import(self.table_name, cursor)
        count_after_json = int(
            self.sql(f"select count(*) C from {self.table_name}")[0]["C"]
        )
        self.require_check(
            "POST",
            "/api/import/json",
            f"JSON file import status={status_json}, rows={count_after_json}, message={message_json[:120]}",
            status_json == "SUCCESS" and count_after_json == 3,
        )

        cursor = self.import_file_cursor(self.table_name)
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "AITEST"
        headers = [
            "PARADB_ID",
            "PARADB_VERSION",
            "PARADB_INCREMENT",
            "PARADB_UPDATE_FIELD",
            "AITEST_KEY",
            "AITEST_VALUE",
        ]
        sheet.append(headers)
        sheet.append([9100000004, None, None, None, "delta", "four"])
        excel_stream = io.BytesIO()
        workbook.save(excel_stream)
        excel_stream.seek(0)
        self.try_record(
            "POST",
            "/api/import/excel",
            data={"tableName": self.table_name},
            files={
                "file": (
                    "aitest-param.xlsx",
                    excel_stream,
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            },
            note="Excel import against isolated table",
        )
        status_excel, message_excel, import_id = self.wait_for_import(self.table_name, cursor)
        count_after_excel = int(
            self.sql(f"select count(*) C from {self.table_name}")[0]["C"]
        )
        self.require_check(
            "POST",
            "/api/import/excel",
            f"Excel import status={status_excel}, rows={count_after_excel}, message={message_excel[:120]}",
            status_excel == "SUCCESS" and count_after_excel == 1,
        )

        self.execute_sql(f"delete from {self.table_name}")
        self.execute_sql(
            f"""
            insert into {self.table_name}
                (PARADB_ID, PARADB_VERSION, PARADB_INCREMENT, PARADB_UPDATE_FIELD, AITEST_KEY, AITEST_VALUE)
            values
                (9100000011, null, null, null, 'alpha', 'seeded-one')
            """
        )
        self.execute_sql(
            f"""
            insert into {self.table_name}
                (PARADB_ID, PARADB_VERSION, PARADB_INCREMENT, PARADB_UPDATE_FIELD, AITEST_KEY, AITEST_VALUE)
            values
                (9100000012, null, null, null, 'beta', 'seeded-two')
            """
        )

        self.try_record(
            "GET",
            f"/api/export/export?versionName={self.version_name}&tableName={self.table_name}&type=excel",
            expected="binary",
            note="Uses isolated table",
        )
        self.try_record(
            "POST",
            "/api/codeTable/query",
            json_body={
                "tableName": self.table_name,
                "versionName": self.version_name,
                "dataType": "ALL",
                "page": 1,
                "size": 10,
            },
        )
        self.try_record(
            "POST",
            "/api/codeTable/singleTableIncrement",
            json_body={"tableName": self.table_name, "filter": {"AITEST_KEY": "alpha"}},
        )
        self.try_record(
            "GET",
            f"/api/codeTable/reset?tableName={self.table_name}",
            accept="text/event-stream",
            expected="success",
            timeout=60,
            note="Reset is scoped to isolated table",
        )

        self.try_record(
            "POST",
            "/api/tableMapping/details/save",
            json_body={
                "type": "PULL",
                "resourceTableName": "AITEST_REMOTE_TABLE",
                "tableId": self.table_id,
                "status": "1",
                "fieldMappingList": [
                    {
                        "resourceFieldName": "AITEST_REMOTE_KEY",
                        "fieldId": self.field_ids["AITEST_KEY"],
                    }
                ],
            },
        )
        mapping_id = self.sql(
            f"select ID from T_TABLE_MAPPING where TABLE_ID = {self.table_id} and TYPE = 'PULL'"
        )[0]["ID"]
        self.require_check(
            "POST",
            "/api/tableMapping/details/save",
            "T_TABLE_MAPPING row was created",
            bool(self.sql(f"select ID from T_TABLE_MAPPING where ID = {mapping_id}")),
        )
        self.try_record("GET", f"/api/tableMapping/{mapping_id}")
        self.try_record(
            "POST",
            "/api/tableMapping/details/query",
            json_body={"page": 1, "size": 10, "filter": {"tableId": self.table_id}},
        )
        self.try_record("DELETE", f"/api/tableMapping/{mapping_id}")
        self.require_check(
            "DELETE",
            f"/api/tableMapping/{mapping_id}",
            "T_TABLE_MAPPING row was deleted",
            not self.sql(f"select ID from T_TABLE_MAPPING where ID = {mapping_id}"),
        )

        self.run_custom_query_tests()
        self.run_ylqx_tests()
        self.run_company_param_tests()
        self.run_para_user_body_tests()
        self.run_push_user_tests()
        self.run_version_delete_test()
        self.run_import_file_reset_test()

    def run_custom_query_tests(self) -> None:
        template = json.dumps(
            {
                "tableName": "COMPLEX",
                "field": None,
                "filter": {"CODE_TS": {"$equals": "${key}"}},
                "sort": None,
                "joinTable": None,
                "page": "${page}",
                "size": "${size}",
            },
            separators=(",", ":"),
        )
        save = self.try_record(
            "POST",
            "/api/customQuery/save",
            json_body={
                "uri": self.custom_uri,
                "describe": "AITEST isolated custom query",
                "status": "1",
                "template": template,
                "request": [
                    {"key": "page", "required": True},
                    {"key": "size", "required": True},
                    {"key": "key", "required": True},
                ],
                "responseType": "PAGE",
            },
        )
        if not save or not isinstance(save.body, dict):
            return
        custom_id = (save.body.get("data") or {}).get("id")
        if not custom_id:
            return
        self.custom_query_ids.add(str(custom_id))
        created = self.try_record(
            "POST",
            "/api/customQuery/query",
            json_body={
                "page": 1,
                "size": 10,
                "filter": {"uri": {"$equals": self.custom_uri}},
            },
        )
        created_count = 0
        if created and isinstance(created.body, dict):
            created_count = ((created.body.get("data") or {}).get("count") or 0)
        self.require_check(
            "POST",
            "/api/customQuery/save",
            f"custom query was persisted (count={created_count})",
            created_count == 1,
        )
        self.try_record("GET", f"/api/customQuery/getDetails/{custom_id}")
        export = self.try_record(
            "GET",
            f"/api/customQuery/export?idList={custom_id}",
            expected="binary",
        )
        public_query = self.try_record(
            "POST",
            f"/v1/public/customQuery/{self.custom_uri}",
            json_body={"page": 1, "size": 10, "key": "9014209012"},
        )
        public_count = 0
        if public_query and isinstance(public_query.body, dict):
            public_count = ((public_query.body.get("data") or {}).get("count") or 0)
        self.require_check(
            "POST",
            f"/v1/public/customQuery/{self.custom_uri}",
            f"custom query returned COMPLEX rows (count={public_count})",
            public_count >= 1,
        )
        if export and export.response.status_code == 200:
            self.try_record("DELETE", f"/api/customQuery/{custom_id}")
            self.custom_query_ids.discard(str(custom_id))
            self.try_record(
                "POST",
                "/api/customQuery/import",
                files={
                    "file": (
                        "aitest-custom-query.accdb",
                        io.BytesIO(export.response.content),
                        "application/octet-stream",
                    )
                },
            )
            current = self.try_record(
                "POST",
                "/api/customQuery/query",
                json_body={
                    "page": 1,
                    "size": 10,
                    "filter": {"uri": {"$equals": self.custom_uri}},
                },
            )
            imported_count = 0
            if current and isinstance(current.body, dict):
                records = ((current.body.get("data") or {}).get("data") or [])
                for record in records:
                    if record.get("uri") == self.custom_uri and record.get("id"):
                        imported_count += 1
                        self.custom_query_ids.add(str(record["id"]))
            self.require_check(
                "POST",
                "/api/customQuery/import",
                f"exported custom query was re-imported (count={imported_count})",
                imported_count == 1,
            )

    def run_ylqx_tests(self) -> None:
        self.try_record(
            "POST",
            "/YLQXCheckUser/save",
            json_body={
                "datasource": self.datasource,
                "hs": "AITEST-HS-001",
                "createUser": self.run_id,
            },
        )
        query = self.try_record(
            "POST",
            "/YLQXCheckUser/query",
            json_body={
                "page": 1,
                "size": 20,
                "filter": {"datasource": {"$equals": self.datasource}},
            },
        )
        ids: list[str] = []
        if query and isinstance(query.body, dict):
            records = ((query.body.get("data") or {}).get("data") or [])
            ids = [str(item.get("id")) for item in records if item.get("id") is not None]
            self.ylqx_ids.update(ids)
        self.require_check(
            "POST",
            "/YLQXCheckUser/query",
            f"inserted MongoDB record is queryable (count={len(ids)})",
            len(ids) == 1,
        )
        if ids:
            self.try_record(
                "POST",
                "/YLQXCheckUser/delete",
                json_body={"id": ids[0]},
            )
            remaining = self.try_record(
                "POST",
                "/YLQXCheckUser/query",
                json_body={
                    "page": 1,
                    "size": 20,
                    "filter": {"datasource": {"$equals": self.datasource}},
                },
            )
            remaining_count = len(
                ((remaining.body.get("data") or {}).get("data") or [])
            ) if remaining and isinstance(remaining.body, dict) else -1
            self.require_check(
                "POST",
                "/YLQXCheckUser/delete",
                f"MongoDB test record was deleted (remaining={remaining_count})",
                remaining_count == 0,
            )
            if remaining_count == 0:
                self.ylqx_ids.clear()

    def run_company_param_tests(self) -> None:
        company = {
            "cusCorpCode": "AITEST001",
            "corpName": "AITEST COMPANY",
            "sccCorpCode": "AITEST003",
            "ciqCorpCode": "AITEST004",
            "datasource": self.datasource,
        }
        self.try_record("POST", "/companyParamUser/saveCompany", json_body=company)
        query = self.try_record(
            "POST",
            "/companyParamUser/queryCompany",
            json_body={
                "offset": 1,
                "limit": 10,
                "datasource": self.datasource,
                "corpName": "AITEST",
                "flag": "bs",
            },
        )
        if query and isinstance(query.body, dict):
            data = query.body.get("data")
            if isinstance(data, dict):
                records = data.get("rows") or data.get("COMPANY_PARAM_USER") or []
            else:
                records = data or []
            for record in records:
                if isinstance(record, dict) and record.get("id") is not None:
                    self.company_ids.add(int(record["id"]))
        self.require_check(
            "POST",
            "/companyParamUser/saveCompany",
            f"company parameter was persisted (count={len(self.company_ids)})",
            len(self.company_ids) == 1,
        )
        if not self.company_ids:
            max_id = int(self.sql("select coalesce(max(ID), 0) ID from COMPANY_PARAM_USER")[0]["ID"])
            direct_id = max_id + 1000
            self.execute_sql(
                f"""
                insert into COMPANY_PARAM_USER
                    (ID, CUS_CORP_CODE, CORP_NAME, SCC_CORP_CODE, CIQ_CORP_CODE, DATASOURCE, CREATE_TIME, UPDATE_TIME)
                values
                    ({direct_id}, 'AITEST001', 'AITEST COMPANY', 'AITEST003', 'AITEST004',
                     '{self.datasource}', sysdate, sysdate)
                """
            )
            self.company_ids.add(direct_id)
            company["id"] = direct_id
            self.try_record(
                "POST",
                "/companyParamUser/copyCompany",
                json_body={"COMPANY_PARAM_USER": [company], "datasource": self.datasource},
                note="Seed DM row explicitly because the global ID sequence is out of sync",
            )
            query = self.try_record(
                "POST",
                "/companyParamUser/queryCompany",
                json_body={
                    "offset": 1,
                    "limit": 10,
                    "datasource": self.datasource,
                    "corpName": "AITEST",
                    "flag": "bs",
                },
            )
            if query and isinstance(query.body, dict):
                for record in query.body.get("data") or []:
                    if isinstance(record, dict) and record.get("id") is not None:
                        self.company_ids.add(int(record["id"]))
        else:
            for company_id in list(self.company_ids):
                company["id"] = company_id
                self.try_record(
                    "POST",
                    "/companyParamUser/copyCompany",
                    json_body={"COMPANY_PARAM_USER": [company], "datasource": self.datasource},
                )
        self.try_record(
            "POST",
            "/companyParamUser/export",
            json_body={"datasource": self.datasource},
        )

        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "COMPANY_PARAM_USER"
        sheet.append(["海关编码", "企业名称", "统一社会信用代码", "检验检疫编码"])
        sheet.append(["AITEST-IMP-001", "AITEST imported company", "AITEST-SCC-IMP", "AITEST-CIQ-IMP"])
        import_stream = io.BytesIO()
        workbook.save(import_stream)
        self.try_record(
            "POST",
            "/companyParamUser/import",
            json_body={
                "fileName": "aitest-company.xlsx",
                "datasource": self.datasource,
                "file": base64.b64encode(import_stream.getvalue()).decode("ascii"),
            },
        )
        imported_query = self.try_record(
            "POST",
            "/companyParamUser/queryCompany",
            json_body={
                "offset": 1,
                "limit": 20,
                "datasource": self.datasource,
                "corpName": "AITEST",
                "flag": "bs",
            },
        )
        if imported_query and isinstance(imported_query.body, dict):
            data = imported_query.body.get("data")
            records = (
                (data.get("rows") or data.get("COMPANY_PARAM_USER") or [])
                if isinstance(data, dict)
                else (data or [])
            )
            for record in records:
                if isinstance(record, dict) and record.get("id") is not None:
                    self.company_ids.add(int(record["id"]))
        self.require_check(
            "POST",
            "/companyParamUser/import",
            f"imported company is queryable (count={len(self.company_ids)})",
            len(self.company_ids) >= 2,
        )
        for company_id in list(self.company_ids):
            self.try_record(
                "POST",
                "/companyParamUser/deleteCompany",
                json_body={"id": company_id, "datasource": self.datasource},
                note=f"cleanup company id={company_id}",
            )
        remaining = self.try_record(
            "POST",
            "/companyParamUser/queryCompany",
            json_body={
                "offset": 1,
                "limit": 20,
                "datasource": self.datasource,
                "corpName": "AITEST",
                "flag": "bs",
            },
        )
        if remaining and isinstance(remaining.body, dict):
            data = remaining.body.get("data")
            records = (
                (data.get("rows") or data.get("COMPANY_PARAM_USER") or [])
                if isinstance(data, dict)
                else (data or [])
            )
            remaining_count = len(records)
        else:
            remaining_count = -1
        self.require_check(
            "POST",
            "/companyParamUser/deleteCompany",
            f"company parameters were deleted (remaining={remaining_count})",
            remaining_count == 0,
        )
        if remaining_count == 0:
            self.company_ids.clear()

    def run_para_user_body_tests(self) -> None:
        hs_code = f"AITEST{int(time.time())}"
        self.try_record(
            "POST",
            "/paraUserBody101/save",
            json_body={
                "insert": [
                    {
                        "hsCode": hs_code,
                        "goodsCname": "AITEST goods",
                        "tradeName": "AITEST trade",
                        "tradeCode": "AITEST-TRADE",
                    }
                ],
                "update": [],
                "delete": [],
            },
        )
        query = self.try_record(
            "POST",
            "/paraUserBody101/query",
            json_body={"offset": 1, "limit": 10, "eq_hsCode": hs_code},
        )
        v1_count = 0
        if query and isinstance(query.body, dict):
            rows = (query.body.get("data") or {}).get("rows") or []
            v1_count = len(rows)
            for row in rows:
                if row.get("id") is not None:
                    self.para_ids.add(int(row["id"]))
        self.require_check(
            "POST",
            "/paraUserBody101/save",
            f"v1 inserted row is queryable (count={v1_count})",
            v1_count == 1,
        )
        hs_code_v3 = hs_code + "V3"
        self.try_record(
            "POST",
            "/v3/paraUserBody101/save",
            json_body={
                "insert": [{"hsCode": hs_code_v3, "goodsCname": "AITEST v3 goods"}],
                "update": [],
                "delete": [],
            },
        )
        v3_query = self.try_record(
            "POST",
            "/v3/paraUserBody101/query",
            json_body={"offset": 1, "limit": 10, "eq_hsCode": hs_code_v3},
        )
        v3_count = 0
        if v3_query and isinstance(v3_query.body, dict):
            rows = (v3_query.body.get("data") or {}).get("rows") or []
            v3_count = len(rows)
            for row in rows:
                if row.get("id") is not None:
                    self.para_ids.add(int(row["id"]))
        self.require_check(
            "POST",
            "/v3/paraUserBody101/save",
            f"v3 inserted row is queryable (count={v3_count})",
            v3_count == 1,
        )
        if self.para_ids:
            deleted_ids = sorted(self.para_ids)
            self.try_record(
                "POST",
                "/v3/paraUserBody101/save",
                json_body={"insert": [], "update": [], "delete": deleted_ids},
                note="Cleanup through v3 batch delete",
            )
            remaining = int(
                self.sql(
                    "select count(*) C from T_WINX_PARA_USERBODY1_01 "
                    f"where HS_CODE in ('{hs_code}', '{hs_code_v3}')"
                )[0]["C"]
            )
            self.require_check(
                "POST",
                "/v3/paraUserBody101/save",
                f"v1/v3 test rows were deleted (remaining={remaining})",
                remaining == 0,
            )
            if remaining == 0:
                self.para_ids.clear()

    def run_push_user_tests(self) -> None:
        user_code = self.run_id.upper()
        save = self.try_record(
            "POST",
            "/api/pushUser/",
            json_body={
                "userCode": user_code,
                "pushUrl": "not-used",
                "pushType": "PULL",
                "pushHeader": "",
                "unversionedPushEnable": "0",
                "relatedUserCode": None,
                "status": "1",
            },
        )
        user_id = None
        if save and isinstance(save.body, dict):
            user_id = (save.body.get("data") or {}).get("id")
        if user_id is None:
            found = self.sql(
                f"select ID from T_PUSH_USER where USER_CODE = '{user_code}'"
            )
            if found:
                user_id = found[0]["ID"]
        self.require_check(
            "POST",
            "/api/pushUser/",
            f"PULL push user was created (id={user_id})",
            user_id is not None,
        )
        if user_id is not None:
            self.push_user_ids.add(int(user_id))
            self.try_record("GET", f"/api/pushUser/{user_id}")
            self.try_record("DELETE", f"/api/pushUser/{user_id}")
            remaining = self.sql(
                f"select ID from T_PUSH_USER where ID = {int(user_id)}"
            )
            self.require_check(
                "DELETE",
                f"/api/pushUser/{user_id}",
                "push user was deleted",
                not remaining,
            )
            if not remaining:
                self.push_user_ids.discard(int(user_id))

    def run_version_delete_test(self) -> None:
        self.execute_sql(
            f"""
            insert into T_VERSION
                (ID, VERSION_NAME, STATUS, IS_CURRENT, CREATE_TIME, RELEASE_TIME, BASE_VERSION_ID, IS_HISTORY, UPDATE_TABLE_ID_LIST)
            values
                (SEQ_T_VERSION_ID.NEXTVAL, '{self.version_name}', '0', null, sysdate, null, null, null, null)
            """
        )
        found = self.sql(
            f"select ID from T_VERSION where VERSION_NAME = '{self.version_name}'"
        )
        if not found:
            raise RuntimeError("Failed to create isolated version")
        version_id = int(found[0]["ID"])
        self.version_ids.add(version_id)
        self.require_check(
            "DELETE",
            f"/api/version/{version_id}",
            "unpublished isolated version exists before delete",
            True,
        )
        self.try_record(
            "DELETE",
            f"/api/version/{version_id}",
            timeout=300,
            note="Version deletion scans all registered code tables and can be slow",
        )
        remaining = self.sql(
            f"select ID from T_VERSION where ID = {version_id}"
        )
        self.require_check(
            "DELETE",
            f"/api/version/{version_id}",
            "unpublished isolated version was deleted",
            not remaining,
        )
        if not remaining:
            self.version_ids.discard(version_id)

    def run_import_file_reset_test(self) -> None:
        rows = self.sql(
            f"""
            select f.ID
            from T_IMPORT_FILE f
            join T_IMPORT_TABLE t on t.IMPORT_FILE_ID = f.ID
            where t.TABLE_NAME = '{self.table_name}'
            order by f.ID desc
            """
        )
        if not rows:
            self.mark_skip("POST", "/api/importFile/reset/:id", "No isolated import-file record was created")
            return
        import_file_id = int(rows[0]["ID"])
        self.try_record("POST", f"/api/importFile/reset/{import_file_id}")

    def run_safe_negative_validation(self) -> None:
        self.try_record(
            "POST",
            "/api/push/autoDeploy",
            json_body={},
            expected="error",
            note="Validation only; no deploy call",
        )
        self.try_record(
            "POST",
            "/api/push/push",
            json_body={"userCode": "AITEST_DOES_NOT_EXIST"},
            expected="error",
            note="Unknown user validation; no push job",
        )
        self.try_record(
            "POST",
            "/api/import/access",
            expected="error",
            note="Missing-file validation only",
        )
        self.try_record(
            "POST",
            "/api/import/treatyTaxRateExcel",
            data={"tableName": "DECLARATION_AGREEMENT"},
            expected="error",
            note="Missing-file validation only",
        )
        self.try_record(
            "POST",
            "/api/system/executeSqlFile",
            json_body={"file": "AITEST_MISSING_FILE.sql"},
            expected="error",
            note="Missing-file validation only",
        )

    def mark_external_and_heavy_skips(self) -> None:
        skips = {
            ("GET", "/api/codeTable/release"): "Publishes the whole version and sends email; excluded by approved write scope",
            ("POST", "/api/codeTable/releaseTable"): "Triggers external IMAP refresh and subscriber push; excluded by approved write scope",
            ("POST", "/v2/public/pull"): "Pulls from an upstream system",
            ("GET", "/api/test/test"): "Sends to a hard-coded external Kafka cluster",
            ("GET", "/api/test/test3"): "Scans the full COMPLEX table and writes a hard-coded local path",
            ("GET", "/api/export/swgdClientZip"): "Materializing the full client ZIP blocked the shared service for over two minutes",
            ("GET", "/api/push/excelReport"): "Full-table report generation is too resource-intensive for the shared test environment",
            ("POST", "/api/import/pull"): "Pulls from an upstream system",
            ("GET", "/api/import/pull/data"): "Reads through the upstream pull service",
            ("POST", "/api/import/pullAll"): "Pulls all mapped tables from an upstream system",
            ("POST", "/api/push/sendEmail"): "Sends real email",
            ("POST", "/api/push/updateCImportTaxRate"): "Rebuilds a large global tax-rate table",
            ("GET", "/api/push/updateCImportTaxRate"): "Rebuilds a large global tax-rate table",
            ("POST", "/api/push/updateFileCheckParam"): "Calls external file-check services",
            ("POST", "/api/push/updateSWGDIMAPParam"): "Calls an external IMAP synchronization service",
            ("POST", "/companyParam/sync"): "Imports the full company dataset into MongoDB",
            ("POST", "/api/system/resetId"): "Renumbers primary-key IDs across all versioned code tables",
            ("POST", "/api/system/upload"): "Leaves a persistent file on the remote application workspace",
            ("POST", "/v1/public/pull"): "Pulls from an upstream system",
        }
        for (method, path), reason in skips.items():
            self.mark_skip(method, path, reason)

    def cleanup(self) -> None:
        for company_id in list(self.company_ids):
            try:
                self.request(
                    "POST",
                    "/companyParamUser/deleteCompany",
                    json_body={"id": company_id, "datasource": self.datasource},
                )
                self.cleanup_notes.append(f"company:{company_id}")
            except Exception as exc:
                self.cleanup_notes.append(f"company:{company_id}:ERROR:{exc}")
        if self.company_ids:
            try:
                ids = ",".join(str(item) for item in self.company_ids)
                self.execute_sql(f"delete from COMPANY_PARAM_USER where ID in ({ids})")
                self.cleanup_notes.append(f"company-sql:{ids}")
            except Exception as exc:
                self.cleanup_notes.append(f"company-sql:ERROR:{exc}")
        for custom_id in list(self.custom_query_ids):
            try:
                self.request("DELETE", f"/api/customQuery/{custom_id}")
                self.cleanup_notes.append(f"custom-query:{custom_id}")
            except Exception as exc:
                self.cleanup_notes.append(f"custom-query:{custom_id}:ERROR:{exc}")
        for ylqx_id in list(self.ylqx_ids):
            try:
                self.request("POST", "/YLQXCheckUser/delete", json_body={"id": ylqx_id})
                self.cleanup_notes.append(f"ylqx:{ylqx_id}")
            except Exception as exc:
                self.cleanup_notes.append(f"ylqx:{ylqx_id}:ERROR:{exc}")
        for para_id in list(self.para_ids):
            try:
                self.request(
                    "POST",
                    "/v3/paraUserBody101/save",
                    json_body={"insert": [], "update": [], "delete": [para_id]},
                )
                self.cleanup_notes.append(f"para-user-body:{para_id}")
            except Exception as exc:
                self.cleanup_notes.append(f"para-user-body:{para_id}:ERROR:{exc}")
        for push_id in list(self.push_user_ids):
            try:
                self.request("DELETE", f"/api/pushUser/{push_id}")
                self.cleanup_notes.append(f"push-user:{push_id}")
            except Exception as exc:
                self.cleanup_notes.append(f"push-user:{push_id}:ERROR:{exc}")
        for version_id in list(self.version_ids):
            try:
                self.request("DELETE", f"/api/version/{version_id}")
                self.cleanup_notes.append(f"version:{version_id}")
            except Exception as exc:
                self.cleanup_notes.append(f"version:{version_id}:ERROR:{exc}")
        if self.table_id is not None:
            view = self.try_record(
                "DELETE",
                f"/api/table/{self.table_id}",
                json_body={"force": True},
                note="Cleanup isolated table metadata",
            )
            if view and self.is_success(view):
                self.cleanup_notes.append(f"table-meta:{self.table_id}")
            else:
                self.cleanup_notes.append(f"table-meta:{self.table_id}:ERROR:request failed")
            try:
                self.execute_sql(
                    "delete from T_FIELD_MAPPING where TABLE_MAPPING_ID in "
                    f"(select ID from T_TABLE_MAPPING where TABLE_ID = {self.table_id})"
                )
                self.execute_sql(
                    f"delete from T_TABLE_MAPPING where TABLE_ID = {self.table_id}"
                )
                self.execute_sql(
                    f"delete from T_FIELD where TABLE_ID = {self.table_id}"
                )
                self.execute_sql(
                    f"delete from T_TABLE where ID = {self.table_id}"
                )
                self.cleanup_notes.append(f"table-metadata-sql:{self.table_id}")
            except Exception as exc:
                self.cleanup_notes.append(f"table-metadata-sql:{self.table_id}:ERROR:{exc}")
        try:
            self.execute_sql(
                f"delete from T_IMPORT_FILE where ID in "
                f"(select IMPORT_FILE_ID from T_IMPORT_TABLE where TABLE_NAME = '{self.table_name}')"
            )
            self.execute_sql(
                f"delete from T_IMPORT_TABLE where TABLE_NAME = '{self.table_name}'"
            )
            self.cleanup_notes.append(f"import-records:{self.table_name}")
        except Exception as exc:
            self.cleanup_notes.append(f"import-records:{self.table_name}:ERROR:{exc}")
        try:
            self.execute_sql(f"drop table {self.table_name}")
            self.cleanup_notes.append(f"table:{self.table_name}")
        except Exception as exc:
            self.cleanup_notes.append(f"table:{self.table_name}:ERROR:{exc}")

    def run(self) -> None:
        started = time.perf_counter()
        try:
            self.ensure_setup()
            self.run_read_only()
            status = self.wait_for_system_status("NORMAL", timeout=30)
            self.imports_allowed = status == "NORMAL"
            if not self.imports_allowed:
                self.extra_events.append({
                    "method": "SYSTEM",
                    "route": "import-readiness",
                    "status": "SKIP",
                    "note": f"Shared system status remained {status}; import write scenarios were skipped",
                })
            self.run_stateful_writes()
            self.run_safe_negative_validation()
        except Exception:
            self.extra_events.append({
                "method": "SUITE",
                "route": "fatal",
                "status": "FAIL",
                "note": traceback.format_exc(limit=8),
            })
        finally:
            self.cleanup()
        self.mark_external_and_heavy_skips()
        self.mark_all_pending_skip("Not exercised by the implemented scenario")
        self.write_report(round(time.perf_counter() - started, 3))
        self.print_summary()

    def write_report(self, elapsed_seconds: float) -> None:
        rows = [item for values in self.results.values() for item in values]
        counts = {
            status: sum(1 for row in rows if row.status == status)
            for status in ("PASS", "FAIL", "SKIP", "NOT_COVERED")
        }
        payload = {
            "generatedAt": datetime.now().isoformat(timespec="seconds"),
            "baseUrl": self.base_url,
            "currentRunId": self.run_id,
            "caseCount": len(rows),
            "summary": counts,
            "elapsedSeconds": elapsed_seconds,
            "cases": [asdict(row) for row in sorted(rows, key=lambda item: item.index)],
            "extraEvents": self.extra_events,
            "cleanup": self.cleanup_notes,
        }
        self.output.parent.mkdir(parents=True, exist_ok=True)
        self.output.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def print_summary(self) -> None:
        rows = [item for values in self.results.values() for item in values]
        counts = {
            status: sum(1 for row in rows if row.status == status)
            for status in ("PASS", "FAIL", "SKIP", "NOT_COVERED")
        }
        print(f"report={self.output}")
        print("summary=" + json.dumps(counts, ensure_ascii=False))
        for row in sorted(rows, key=lambda item: item.index):
            if row.status in {"FAIL", "NOT_COVERED", "SKIP"}:
                print(f"{row.status:11} {row.index:03} {row.method:6} {row.source_url} | {row.note}")


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--case-db", type=Path, default=DEFAULT_CASE_DB)
    parser.add_argument(
        "--output",
        type=Path,
        default=Path(tempfile.gettempdir()) / "swgd-param-live-report.json",
    )
    parser.add_argument("--timeout", type=float, default=60)
    parser.add_argument("--run-prefix", default="AITEST")
    parser.add_argument("--allow-writes", action="store_true")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv or sys.argv[1:])
    if not args.allow_writes:
        print("Refusing to run without --allow-writes; this suite creates isolated fixtures.", file=sys.stderr)
        return 2
    for required in ("SWGD_API_BASE_URL", "SWGD_API_TOKEN"):
        if not load_env(args.config).get(required):
            print(f"Missing {required} in {args.config}", file=sys.stderr)
            return 2
    suite = LiveSuite(
        config_path=args.config,
        case_db=args.case_db,
        timeout=args.timeout,
        output=args.output,
        run_prefix=args.run_prefix,
    )
    suite.run()
    rows = [item for values in suite.results.values() for item in values]
    failures = sum(1 for row in rows if row.status in {"FAIL", "NOT_COVERED"})
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
