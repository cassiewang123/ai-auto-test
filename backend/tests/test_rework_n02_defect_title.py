"""N-02: POST/PUT /defects 空白标题 422 拦截，首尾空白 strip 入库."""
from __future__ import annotations


def test_create_defect_rejects_blank_titles_with_422(client):  # noqa: ANN001
    for blank in ["   ", "\u3000\u3000", "\t\n ", " \u3000 "]:
        resp = client.post("/api/v1/defects", json={"title": blank})
        assert resp.status_code == 422, f"{blank!r} -> {resp.status_code} {resp.text}"


def test_create_defect_strips_title_and_persists(client):  # noqa: ANN001
    resp = client.post("/api/v1/defects", json={"title": "  正常标题  "})
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["title"] == "正常标题"
    # 详情与列表均为 strip 后的标题
    detail = client.get(f"/api/v1/defects/{data['id']}").json()["data"]
    assert detail["title"] == "正常标题"
    listed = client.get("/api/v1/defects").json()["data"]
    assert any(item["id"] == data["id"] and item["title"] == "正常标题" for item in listed)
    # 全角空白包裹同样 strip
    resp2 = client.post("/api/v1/defects", json={"title": "\u3000全角标题\u3000"})
    assert resp2.status_code == 200, resp2.text
    assert resp2.json()["data"]["title"] == "全角标题"


def test_update_defect_rejects_blank_and_strips(client):  # noqa: ANN001
    created = client.post("/api/v1/defects", json={"title": "原标题"}).json()["data"]
    did = created["id"]
    for blank in ["   ", "\u3000", "\t"]:
        resp = client.put(f"/api/v1/defects/{did}", json={"title": blank})
        assert resp.status_code == 422, f"{blank!r} -> {resp.status_code} {resp.text}"
    upd = client.put(f"/api/v1/defects/{did}", json={"title": "  新标题  "})
    assert upd.status_code == 200, upd.text
    assert upd.json()["data"]["title"] == "新标题"
    # 未传 title 的其他字段更新不受影响
    upd2 = client.put(f"/api/v1/defects/{did}", json={"status": "in_progress"})
    assert upd2.status_code == 200
    assert upd2.json()["data"]["title"] == "新标题"
