from app.config import Settings
from app.main import build_app

from .bark_mock import ADMIN_KEY, SOURCE_KEYS, BarkMock
from .conftest import make_settings, send


def test_wrong_key_is_rejected(client, mock):
    body = {"event_id": "e1", "type": "alert", "title": "标题"}
    for headers in ({}, {"Authorization": "Bearer wrong-key"},
                    {"Authorization": "Bearer " + ADMIN_KEY},
                    {"Authorization": "Basic nas-key"}):
        response = client.post("/api/events", json=body, headers=headers)
        assert response.status_code == 401, headers
    # 管理密钥不能冒充来源；没有任何来源自报字段被采信
    assert client.get("/api/events", headers={"Authorization": "Bearer " + ADMIN_KEY}).json() == []


def test_source_key_comes_from_server(client, mock):
    response = send(client, "e1", type="record", key="nas-key")
    assert response.status_code == 201
    assert response.json()["source"] == "nas"

def test_source_cannot_read_inbox(client, mock):
    send(client, "a1", type="alert")
    handle = "/api/events/1/handle"
    for key in ("nas-key", "mac-key"):
        bearer = {"Authorization": "Bearer " + key}
        assert client.get("/api/events", headers=bearer).status_code == 401
        assert client.get("/api/events?type=alert", headers=bearer).status_code == 401
        assert client.post(handle, headers=bearer).status_code == 401
    assert client.get("/api/events").status_code == 401
    assert client.post(handle).status_code == 401


def test_invalid_type_is_rejected(client, mock):
    response = send(client, "e1", type="urgent")
    assert response.status_code == 422
    assert client.get("/api/events", headers=admin()).json() == []


def test_filter_and_handle(client, mock):
    send(client, "r1", type="record", title="只入库")
    send(client, "a1", type="alert", title="告警")
    send(client, "x1", type="action", title="待处理", summary="多行\n摘要")
    events = client.get("/api/events?type=action", headers=admin()).json()
    assert [e["event_id"] for e in events] == ["x1"]
    assert events[0]["summary"] == "多行\n摘要"
    assert events[0]["handled"] is False
    # 只有 action 能标记已处理
    assert client.post("/api/events/1/handle", headers=admin()).status_code == 422
    assert client.post("/api/events/999/handle", headers=admin()).status_code == 404
    handled = client.post("/api/events/3/handle", headers=admin())
    assert handled.status_code == 200 and handled.json()["handled"] is True


def admin():
    from .bark_mock import ADMIN_KEY
    return {"Authorization": "Bearer " + ADMIN_KEY}


def test_inbox_page_is_served(client, mock):
    assert client.get("/").status_code == 200
    for name in ("app.js", "style.css"):
        assert client.get("/static/" + name).status_code == 200
    assert client.get("/static/../main.py").status_code in (404, 400)
