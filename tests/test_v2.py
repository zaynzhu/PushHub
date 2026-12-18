import dataclasses
import sqlite3

import httpx
from fastapi.testclient import TestClient

from app.main import build_app

from .bark_mock import ADMIN_KEY, BarkMock
from .conftest import make_settings, send


def admin():
    return {"Authorization": "Bearer " + ADMIN_KEY}


def by_event_id(client):
    return {e["event_id"]: e for e in client.get("/api/events", headers=admin()).json()}


def test_same_title_alert_is_aggregated(client, mock):
    first = send(client, "a1", type="alert", title="磁盘空间不足")
    second = send(client, "a2", type="alert", title="磁盘空间不足")
    assert first.json()["push_status"] == "pending"
    assert second.status_code == 201
    assert second.json()["push_status"] == "aggregated"
    # 不同来源、不同标题、record 类型都不受影响
    assert send(client, "a3", type="alert", title="磁盘空间不足", key="mac-key").json()["push_status"] == "pending"
    assert send(client, "a4", type="alert", title="另一个提醒").json()["push_status"] == "pending"
    assert send(client, "r1", type="record", title="磁盘空间不足").json()["push_status"] == "none"
    worker = client.app.state.core.worker
    assert worker.process_one() is True
    assert worker.process_one() is True
    assert worker.process_one() is True
    assert worker.process_one() is False
    # 聚合的那条不会再发一次
    assert len(mock.requests) == 3
    events = by_event_id(client)
    assert events["a1"]["push_status"] == "accepted"
    assert events["a2"]["push_status"] == "aggregated"
    assert events["a2"]["attempts"] == 0
    assert events["r1"]["push_status"] == "none"


def test_aggregation_window_expires(client, mock, tmp_path):
    send(client, "a1", type="alert", title="磁盘空间不足")
    db = sqlite3.connect(tmp_path / "pushhub.db")
    db.execute("UPDATE events SET created_at = '2000-01-01T00:00:00+00:00' WHERE event_id = 'a1'")
    db.commit()
    db.close()
    assert send(client, "a2", type="alert", title="磁盘空间不足").json()["push_status"] == "pending"


def test_failed_alert_does_not_aggregate(client, mock):
    mock.script = [400]
    send(client, "a1", type="alert", title="磁盘空间不足")
    client.app.state.core.worker.process_one()
    assert by_event_id(client)["a1"]["push_status"] == "failed"
    # 上一条没有送达，新的一条应该正常推送而不是被聚合掉
    assert send(client, "a2", type="alert", title="磁盘空间不足").json()["push_status"] == "pending"


def test_aggregation_can_be_disabled(tmp_path, mock):
    settings = dataclasses.replace(make_settings(tmp_path), aggregate_window=0)
    app = build_app(settings, start_worker=False, bark_transport=httpx.MockTransport(mock.handler))
    with TestClient(app) as client:
        send(client, "a1", type="alert", title="同名提醒")
        assert send(client, "a2", type="alert", title="同名提醒").json()["push_status"] == "pending"


def test_unhandle_returns_action_to_pending(client, mock):
    send(client, "x1", type="action", title="待办一")
    send(client, "r1", type="record", title="记录一")
    assert client.post("/api/events/1/handle", headers=admin()).json()["handled"] is True
    assert client.get("/api/events?pending=true", headers=admin()).json() == []
    response = client.post("/api/events/1/unhandle", headers=admin())
    assert response.status_code == 200 and response.json()["handled"] is False
    pending = client.get("/api/events?pending=true", headers=admin()).json()
    assert [e["event_id"] for e in pending] == ["x1"]
    # 重复撤销、非 action、不存在、来源 Key 都不允许
    assert client.post("/api/events/1/unhandle", headers=admin()).status_code == 422
    assert client.post("/api/events/2/unhandle", headers=admin()).status_code == 422
    assert client.post("/api/events/999/unhandle", headers=admin()).status_code == 404
    assert client.post("/api/events/1/unhandle", headers={"Authorization": "Bearer nas-key"}).status_code == 401


def test_retry_failed_push(client, mock):
    mock.script = [400, 200]
    send(client, "a1", type="alert", title="告警一")
    send(client, "r1", type="record", title="记录一")
    worker = client.app.state.core.worker
    worker.process_one()
    events = by_event_id(client)
    assert (events["a1"]["push_status"], events["a1"]["last_error"]) == ("failed", "Bark 返回 400")
    # record 没有推送任务，不能重试
    assert client.post("/api/events/2/retry-push", headers=admin()).status_code == 422
    assert client.post("/api/events/999/retry-push", headers=admin()).status_code == 404
    assert client.post("/api/events/1/retry-push", headers={"Authorization": "Bearer nas-key"}).status_code == 401
    response = client.post("/api/events/1/retry-push", headers=admin())
    assert response.status_code == 200
    assert (response.json()["push_status"], response.json()["attempts"], response.json()["last_error"]) == ("pending", 0, None)
    assert worker.process_one() is True
    after = by_event_id(client)["a1"]
    assert (after["push_status"], after["attempts"], after["last_error"]) == ("accepted", 1, None)
    assert len(mock.requests) == 2
    # 已受理的不能再重试
    assert client.post("/api/events/1/retry-push", headers=admin()).status_code == 422


def test_pagination_and_pending_filter(client, mock):
    for i in range(5):
        send(client, f"r{i}", type="record", title=f"记录{i}")
    send(client, "x1", type="action", title="待办一")
    send(client, "x2", type="action", title="待办二")
    client.post("/api/events/6/handle", headers=admin())
    ids = lambda r: [e["id"] for e in r.json()]
    assert ids(client.get("/api/events?limit=3", headers=admin())) == [7, 6, 5]
    assert ids(client.get("/api/events?limit=3&before_id=5", headers=admin())) == [4, 3, 2]
    assert ids(client.get("/api/events?limit=3&before_id=2", headers=admin())) == [1]
    assert ids(client.get("/api/events?limit=3&before_id=1", headers=admin())) == []
    assert [e["event_id"] for e in client.get("/api/events?pending=true", headers=admin()).json()] == ["x2"]
    assert client.get("/api/events?pending=true&type=record", headers=admin()).json() == []
    assert client.get("/api/events?before_id=0", headers=admin()).status_code == 422
