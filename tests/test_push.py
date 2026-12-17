import time

import httpx
from fastapi.testclient import TestClient

from app import pusher
from app.main import build_app

from .bark_mock import ADMIN_KEY, BarkMock
from .conftest import make_settings, send


def admin():
    return {"Authorization": "Bearer " + ADMIN_KEY}


def open_app(data_dir, mock):
    app = build_app(make_settings(data_dir), start_worker=False,
                    bark_transport=httpx.MockTransport(mock.handler))
    return TestClient(app)


def test_record_is_not_pushed(client, mock):
    send(client, "r1", type="record", title="只入库")
    assert client.app.state.core.worker.process_one() is False
    assert mock.requests == []
    assert client.get("/api/events", headers=admin()).json()[0]["push_status"] == "none"

def test_duplicate_event_creates_one_task(client, mock):
    first = send(client, "a1", type="alert")
    second = send(client, "a1", type="alert")
    third = send(client, "a1", type="alert", title="改过的标题")
    assert (first.status_code, second.status_code, third.status_code) == (201, 200, 200)
    # 重复提交返回原记录，不被新内容覆盖
    assert third.json() == first.json()
    assert len(client.get("/api/events", headers=admin()).json()) == 1
    assert client.app.state.core.worker.process_one() is True
    assert client.app.state.core.worker.process_one() is False
    assert len(mock.requests) == 1


def test_bark_receives_only_title_and_summary(client, mock):
    send(client, "a1", type="alert", title="标题", summary="摘要")
    client.app.state.core.worker.process_one()
    assert mock.requests == [{"title": "标题", "body": "摘要", "group": "PushHub"}]
    event = client.get("/api/events", headers=admin()).json()[0]
    assert event["push_status"] == "accepted" and event["handled"] is False


def test_action_is_pushed_and_marked_pending(client, mock):
    send(client, "x1", type="action", title="待处理")
    event = client.get("/api/events", headers=admin()).json()[0]
    assert (event["push_status"], event["handled"]) == ("pending", False)
    client.app.state.core.worker.process_one()
    event = client.get("/api/events", headers=admin()).json()[0]
    # 推送状态和待处理状态互相独立
    assert (event["push_status"], event["handled"]) == ("accepted", False)

def test_timeout_is_retried(client, mock, monkeypatch):
    monkeypatch.setattr(pusher, "BACKOFF_SCHEDULE", (0.05, 0.1))
    mock.script = ["timeout", "timeout", 200]
    send(client, "a1", type="alert")
    worker = client.app.state.core.worker
    worker.process_one()
    event = client.get("/api/events", headers=admin()).json()[0]
    assert (event["push_status"], event["attempts"]) == ("pending", 1)
    assert event["last_error"] == "请求超时"
    # 还在退避期内，不重复请求
    assert worker.process_one() is False
    time.sleep(0.06)
    worker.process_one()
    time.sleep(0.11)
    worker.process_one()
    event = client.get("/api/events", headers=admin()).json()[0]
    assert (event["push_status"], event["attempts"]) == ("accepted", 3)
    assert len(mock.requests) == 3


def test_permanent_error_is_not_retried(client, mock):
    mock.script = [400]
    send(client, "a1", type="alert")
    worker = client.app.state.core.worker
    worker.process_one()
    event = client.get("/api/events", headers=admin()).json()[0]
    assert (event["push_status"], event["attempts"]) == ("failed", 1)
    assert event["last_error"] == "Bark 返回 400"
    assert worker.process_one() is False
    assert len(mock.requests) == 1


def test_retry_is_bounded(client, mock, monkeypatch):
    monkeypatch.setattr(pusher, "BACKOFF_SCHEDULE", (0.01, 0.01))
    mock.script = [500, 429, 503]
    send(client, "a1", type="alert")
    worker = client.app.state.core.worker
    for _ in range(3):
        worker.process_one()
        time.sleep(0.02)
    event = client.get("/api/events", headers=admin()).json()[0]
    assert (event["push_status"], event["attempts"]) == ("failed", 3)
    assert worker.process_one() is False
    assert len(mock.requests) == 3

def test_restart_recovers_tasks_and_handled_state(tmp_path, mock, monkeypatch):
    monkeypatch.setattr(pusher, "BACKOFF_SCHEDULE", (0.01,))
    with open_app(tmp_path, mock) as before:
        core = before.app.state.core
        send(before, "x1", type="action", title="已处理的待办")
        send(before, "a1", type="alert", title="未发送的告警")
        send(before, "a2", type="alert", title="发送到一半的告警")
        before.post("/api/events/1/handle", headers=admin())
        core.worker.process_one()
        mock.script = ["timeout"]
        core.worker.process_one()
        # 模拟进程在推送 a2 时退出：任务停在“推送中”
        task = core.store.claim_due_task(time.time())
        assert task["title"] == "发送到一半的告警"
    # a1 的退避期在重启前过去，重启后它应该已经到期
    time.sleep(0.02)
    mock.requests.clear()
    mock.script = []
    with open_app(tmp_path, mock) as after:
        core = after.app.state.core
        worker = core.worker
        # a1 在退避后重发成功，a2 从“推送中”恢复后发出；之后没有剩余任务
        assert worker.process_one() is True
        assert worker.process_one() is True
        assert worker.process_one() is False
        events = {e["event_id"]: e for e in after.get("/api/events", headers=admin()).json()}
        assert events["x1"]["handled"] is True
        assert [events[k]["push_status"] for k in ("x1", "a1", "a2")] == ["accepted"] * 3
        assert events["a1"]["attempts"] == 2
        assert len(mock.requests) == 2


def test_same_event_id_from_different_sources(client, mock):
    send(client, "e1", type="record", key="nas-key")
    assert send(client, "e1", type="record", key="mac-key").status_code == 201
    assert len(client.get("/api/events", headers=admin()).json()) == 2
