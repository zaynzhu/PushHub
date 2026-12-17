import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import build_app

from .bark_mock import ADMIN_KEY, BARK_KEY, SOURCE_KEYS, BarkMock


def make_settings(data_dir):
    return Settings(
        admin_key=ADMIN_KEY,
        bark_key=BARK_KEY,
        sources=SOURCE_KEYS,
        data_dir=str(data_dir),
        bark_url="https://bark.mock",
    )


@pytest.fixture
def mock():
    return BarkMock()


@pytest.fixture
def client(tmp_path, mock):
    # 不启动后台线程，推送由测试逐个驱动，结果确定
    app = build_app(make_settings(tmp_path), start_worker=False,
                    bark_transport=httpx.MockTransport(mock.handler))
    with TestClient(app) as client:
        yield client


def send(client, event_id, type="alert", title="标题", summary="摘要", key="nas-key"):
    return client.post("/api/events", json={
        "event_id": event_id, "type": type, "title": title, "summary": summary,
    }, headers={"Authorization": "Bearer " + key})
