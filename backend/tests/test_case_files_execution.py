"""用例附件（files）在「执行」时要进入请求，不能丢.

回归：公司注册信息导入接口的用例保存了 xlsx 附件，但 run_saved_case 构造
RequestDefinition 时没有传 files，服务端收到的只是 JSON body，返回
HTTP 200 + code 500「服务器遇到未知问题」。
"""
from __future__ import annotations

import base64

import httpx

from app.models.test_case import TestCase as ApiTestCase


def _patch_client(monkeypatch, handler):
    """把 httpx.Client 换成注入 MockTransport 的版本，并记录请求."""
    seen: dict = {}
    real_client = httpx.Client

    def recorded(request: httpx.Request) -> httpx.Response:
        seen["content_type"] = request.headers.get("content-type", "")
        seen["content"] = request.content
        return handler(request)

    def patched_client(*args, **kwargs):
        kwargs.setdefault("transport", httpx.MockTransport(recorded))
        return real_client(*args, **kwargs)

    monkeypatch.setattr("httpx.Client", patched_client)
    return seen


def test_run_saved_case_sends_saved_files_as_multipart(client, monkeypatch, db_session):
    """单条执行「保存的用例」时，files 必须变成 multipart 上传."""
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "URL_ALLOW_PRIVATE", True)

    content = b"company-register-content"
    case = ApiTestCase(
        title="带附件上传的用例",
        method="POST",
        url="http://192.168.120.82:9900/swgd-check/v1/companyRegister/import",
        headers={"Authorization": "token"},
        params={},
        body={"creator": "SWGD_TEST"},
        files=[
            {
                "field": "file",
                "filename": "公司注册信息.xlsx",
                "content_base64": base64.b64encode(content).decode(),
                "content_type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            }
        ],
    )
    db_session.add(case)
    db_session.commit()

    seen = _patch_client(monkeypatch, lambda r: httpx.Response(200, json={"flag": "T", "code": 200}))

    response = client.post(f"/api/v1/execution/run/{case.id}")

    assert response.status_code == 200
    assert seen["content_type"].startswith("multipart/form-data")
    assert content in seen["content"]
    assert b'name="file"' in seen["content"]
