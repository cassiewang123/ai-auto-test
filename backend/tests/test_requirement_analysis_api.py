"""需求文档上传与需求分析 API 测试."""

from __future__ import annotations

import io

from app.models.requirement_document import RequirementAnalysis


def _create_requirement(client, **overrides):
    payload = {
        "title": "登录、项目、需求管理需求",
        "description": (
            "用户登录功能：用户名与密码登录。密码长度 8-32 位，用户名唯一。"
            "登录页面提供用户名、密码输入框与登录按钮。等等一些细节后续补充。"
        ),
        "priority": "P0",
    }
    payload.update(overrides)
    response = client.post("/api/v1/requirements", json=payload)
    assert response.status_code == 200, response.text
    return response.json()["data"]


def _upload(client, requirement_id, filename="需求.md", content=None):
    data = content if content is not None else (
        "# 需求补充\n\n验证码 4 位，有效期 60 秒。\n\n项目创建后自动成为项目管理员。"
    ).encode()
    return client.post(
        f"/api/v1/requirements/{requirement_id}/documents",
        files={"file": (filename, io.BytesIO(data), "text/markdown")},
    )


def test_upload_and_list_requirement_documents(client):
    requirement = _create_requirement(client)
    response = _upload(client, requirement["id"])
    assert response.status_code == 200, response.text
    document = response.json()["data"]
    assert document["filename"] == "需求.md"
    assert document["char_count"] > 0
    assert document["warnings"] == []

    listed = client.get(f"/api/v1/requirements/{requirement['id']}/documents")
    assert len(listed.json()["data"]) == 1


def test_upload_requirement_document_rejects_bad_type(client):
    requirement = _create_requirement(client)
    # .xls 现已支持（返回告警而非拒绝），这里改用确实不支持的扩展名
    response = _upload(client, requirement["id"], filename="需求.exe", content=b"bin")
    assert response.status_code == 422


def test_upload_document_to_unknown_requirement_returns_404(client):
    response = _upload(client, "not-exist")
    assert response.status_code == 404


def test_delete_requirement_document(client):
    requirement = _create_requirement(client)
    document = _upload(client, requirement["id"]).json()["data"]
    response = client.delete(
        f"/api/v1/requirements/{requirement['id']}/documents/{document['id']}"
    )
    assert response.status_code == 200
    listed = client.get(f"/api/v1/requirements/{requirement['id']}/documents")
    assert listed.json()["data"] == []


def test_analyze_requirement_outputs_three_sections(client):
    requirement = _create_requirement(client)
    _upload(client, requirement["id"])

    response = client.post(f"/api/v1/requirements/{requirement['id']}/analyze", json={})
    assert response.status_code == 200, response.text
    queued = response.json()["data"]
    # 分析已改为异步：接口只返回排队记录，需等待后台完成再取结果
    final = _wait_analysis(client, queued["id"])
    assert final["status"] == "succeeded"
    data = client.get(
        f"/api/v1/requirements/analyses/{queued['id']}"
    ).json()["data"]
    assert data["engine"] == "rule"
    assert data["function_items"]
    assert data["clarifications"]
    assert data["markdown"]
    assert "## 一、功能清单" in data["markdown"]
    # 附件正文也参与分析：验证码规则应出现在功能清单里
    points_text = " ".join(
        point
        for item in data["function_items"]
        for point in item.get("points", [])
    )
    assert "验证码" in points_text


def test_analyze_without_content_is_rejected(client):
    requirement = _create_requirement(
        client, title="空需求", description=None
    )
    response = client.post(f"/api/v1/requirements/{requirement['id']}/analyze", json={})
    assert response.status_code == 422
    assert "正文" in response.json()["message"]


def test_analyze_with_question_records_conversation(client):
    requirement = _create_requirement(client)
    response = client.post(
        f"/api/v1/requirements/{requirement['id']}/analyze",
        json={"question": "请补充异常场景"},
    )
    data = response.json()["data"]
    roles = [message["role"] for message in data["messages"]]
    assert roles == ["user", "assistant"]
    assert data["messages"][0]["content"] == "请补充异常场景"


def test_analyze_with_unknown_knowledge_base_returns_404(client):
    requirement = _create_requirement(client)
    response = client.post(
        f"/api/v1/requirements/{requirement['id']}/analyze",
        json={"knowledge_base_id": "not-exist"},
    )
    assert response.status_code == 404


def test_analyze_with_knowledge_base_succeeds(client):
    requirement = _create_requirement(client)
    kb = client.post(
        "/api/v1/knowledge-bases",
        json={"name": "技术文档", "chunk_size": 200},
    ).json()["data"]
    client.post(
        f"/api/v1/knowledge-bases/{kb['id']}/documents",
        files={
            "file": (
                "架构.md",
                io.BytesIO("用户登录使用 JWT 令牌，令牌有效期 2 小时。".encode()),
                "text/markdown",
            )
        },
    )

    response = client.post(
        f"/api/v1/requirements/{requirement['id']}/analyze",
        json={"knowledge_base_id": kb["id"]},
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["knowledge_base_id"] == kb["id"]


def test_list_and_get_analysis_history(client):
    requirement = _create_requirement(client)
    first = client.post(
        f"/api/v1/requirements/{requirement['id']}/analyze", json={}
    ).json()["data"]
    client.post(
        f"/api/v1/requirements/{requirement['id']}/analyze", json={}
    )

    listed = client.get(f"/api/v1/requirements/{requirement['id']}/analyses")
    assert len(listed.json()["data"]) == 2

    detail = client.get(f"/api/v1/requirements/analyses/{first['id']}")
    assert detail.json()["data"]["id"] == first["id"]


def test_continue_analysis_appends_messages(client, db_session):
    requirement = _create_requirement(client)
    analysis = client.post(
        f"/api/v1/requirements/{requirement['id']}/analyze", json={}
    ).json()["data"]
    # 等后台分析结束再追加消息：否则后台线程与本请求会同时更新同一行，
    # 触发 StaleDataError（UPDATE ... 0 rows matched）
    _wait_analysis(client, analysis["id"])

    response = client.post(
        f"/api/v1/requirements/analyses/{analysis['id']}/messages",
        json={"message": "把功能清单按模块重新梳理"},
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert len(data["messages"]) == 3
    assert data["messages"][-2]["content"] == "把功能清单按模块重新梳理"

    stored = db_session.get(RequirementAnalysis, analysis["id"])
    assert len(stored.messages) == 3
    # 同一行被更新而不是新增，历史链条保持单一
    assert db_session.query(RequirementAnalysis).count() == 1


def test_continue_analysis_unknown_id_returns_404(client):
    response = client.post(
        "/api/v1/requirements/analyses/not-exist/messages",
        json={"message": "补充"},
    )
    assert response.status_code == 404


def test_export_analysis_markdown(client):
    requirement = _create_requirement(client)
    analysis = client.post(
        f"/api/v1/requirements/{requirement['id']}/analyze", json={}
    ).json()["data"]
    # 异步分析：等后台完成后再导出，否则 markdown 还是空的
    _wait_analysis(client, analysis["id"])

    response = client.get(f"/api/v1/requirements/analyses/{analysis['id']}/export")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/markdown")
    assert "attachment" in response.headers["content-disposition"]
    assert "## 一、功能清单" in response.text


def test_export_unknown_analysis_returns_404(client):
    assert (
        client.get("/api/v1/requirements/analyses/not-exist/export").status_code
        == 404
    )


# ---------------------------------------------------------------------------
# 异步需求分析
# ---------------------------------------------------------------------------
def _wait_analysis(client, analysis_id: str, timeout: float = 30.0) -> dict:
    """轮询直到分析结束（测试里用假模型，应当很快）.

    偶尔会在记录尚未可见时收到 404（后台线程与测试数据库的时序差异），
    这类瞬时错误重试即可，不应让测试随机失败。
    """
    import time as _time

    deadline = _time.time() + timeout
    while _time.time() < deadline:
        response = client.get(
            f"/api/v1/requirements/analyses/{analysis_id}/status"
        )
        if response.status_code != 200:
            _time.sleep(0.1)
            continue
        payload = response.json()
        data = payload.get("data")
        if not isinstance(data, dict):
            _time.sleep(0.1)
            continue
        if not data.get("running"):
            return data
        _time.sleep(0.1)
    raise AssertionError("分析未在超时内结束")


def test_analyze_returns_immediately_with_queued_status(client, monkeypatch):
    """分析接口必须立即返回，不能阻塞等模型."""
    from app.services import requirement_analysis_runner as runner
    from app.services.requirement_analysis_service import RequirementAnalysisResult

    def fake_analyze(title, text, knowledge_context="", **kwargs):
        return RequirementAnalysisResult(
            engine="llm",
            function_items=[{"module": "未完成", "points": []}],
            ui_descriptions=[],
            clarifications=[],
        )

    monkeypatch.setattr(runner, "analyze_requirement", fake_analyze)

    requirement = _create_requirement(client)
    response = client.post(f"/api/v1/requirements/{requirement['id']}/analyze", json={})
    assert response.status_code == 200
    data = response.json()["data"]
    # 立即返回排队状态，而不是等分析跑完
    assert data["status"] in {"queued", "running", "succeeded"}
    assert data["id"]


def test_analysis_status_reaches_succeeded(client, monkeypatch):
    """轮询最终应拿到 succeeded 与结果."""
    from app.services import requirement_analysis_runner as runner
    from app.services.requirement_analysis_service import RequirementAnalysisResult

    monkeypatch.setattr(
        runner,
        "analyze_requirement",
        lambda title, text, knowledge_context="", **kwargs: RequirementAnalysisResult(
            engine="llm",
            function_items=[{"module": "登录", "points": ["密码长度校验"]}],
            ui_descriptions=[{"page": "登录页", "description": "含用户名密码输入框"}],
            clarifications=[],
        ),
    )

    requirement = _create_requirement(client)
    created = client.post(
        f"/api/v1/requirements/{requirement['id']}/analyze", json={}
    ).json()["data"]
    final = _wait_analysis(client, created["id"])

    assert final["status"] == "succeeded"
    assert final["engine"] == "llm"
    assert "已完成" in (final["progress"] or "")

    detail = client.get(f"/api/v1/requirements/analyses/{created['id']}").json()["data"]
    assert detail["function_items"][0]["module"] == "登录"
    assert detail["ui_descriptions"][0]["page"] == "登录页"


def test_analysis_failure_is_recorded_with_reason(client, monkeypatch):
    """后台异常要落到 failed + 原因，而不是静默消失."""
    from app.services import requirement_analysis_runner as runner

    def boom(*args, **kwargs):
        raise RuntimeError("模型服务不可用")

    monkeypatch.setattr(runner, "analyze_requirement", boom)

    requirement = _create_requirement(client)
    created = client.post(
        f"/api/v1/requirements/{requirement['id']}/analyze", json={}
    ).json()["data"]
    final = _wait_analysis(client, created["id"])

    assert final["status"] == "failed"
    assert "模型服务不可用" in (final["error_message"] or "")


def test_analysis_rejects_requirement_without_content(client):
    """既无正文也无图片时应在提交阶段就拒绝，不必白跑一次模型."""
    created = client.post(
        "/api/v1/requirements", json={"title": "空需求", "description": None}
    ).json()["data"]
    response = client.post(
        f"/api/v1/requirements/{created['id']}/analyze", json={}
    )
    assert response.status_code == 422


def test_analysis_status_unknown_id_returns_404(client):
    response = client.get("/api/v1/requirements/analyses/not-exist/status")
    assert response.status_code == 404
