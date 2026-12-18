import hmac
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field
from starlette.status import HTTP_401_UNAUTHORIZED

from .config import TYPES, load_settings
from .pusher import BarkClient, PushWorker
from .store import DB_FILENAME, Store

STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")
# 每次使用前向服务端确认静态文件有没有更新，避免浏览器沿用旧脚本
STATIC_HEADERS = {"Cache-Control": "no-cache"}


class EventIn(BaseModel):
    event_id: str = Field(min_length=1, max_length=200)
    type: str
    title: str = Field(min_length=1, max_length=100)
    summary: str = Field(default="", max_length=1000)


def _unauthorized():
    return JSONResponse(
        status_code=HTTP_401_UNAUTHORIZED,
        content={"detail": "无效的 Key"},
        headers={"WWW-Authenticate": "Bearer"},
    )


def _bearer(request: Request):
    header = request.headers.get("Authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token:
        return None
    return token


class App:
    """持有配置、数据库和推送线程。"""

    def __init__(self, settings, bark_transport=None):
        self.settings = settings
        self.store = Store(os.path.join(settings.data_dir, DB_FILENAME))
        self.bark = BarkClient(settings.bark_url, settings.bark_key, transport=bark_transport)
        self.worker = PushWorker(self.store, self.bark)

    def start(self):
        self.worker.start()

    def close(self):
        if self.worker.is_alive():
            self.worker.stop()
            self.worker.join(timeout=5)
        self.bark.close()
        self.store.close()


def build_app(settings=None, start_worker=True, bark_transport=None):
    settings = settings or load_settings()
    # Key -> 来源名。来源只由服务端根据 Key 判断
    source_by_key = {key: name for name, key in settings.sources.items()}

    @asynccontextmanager
    async def lifespan(app):
        core = App(settings, bark_transport)
        app.state.core = core
        # 上次进程退出时停在“推送中”的任务放回待推送
        core.store.release_stale_sending()
        if start_worker:
            core.start()
        yield
        core.close()

    app = FastAPI(title="PushHub", lifespan=lifespan)
    app.state.settings = settings

    def require_admin(request: Request):
        key = _bearer(request)
        if key is None or not hmac.compare_digest(key, settings.admin_key):
            raise HTTPException(
                status_code=HTTP_401_UNAUTHORIZED,
                detail="需要有效的管理密钥",
                headers={"WWW-Authenticate": "Bearer"},
            )

    @app.get("/", include_in_schema=False)
    async def index():
        return FileResponse(os.path.join(STATIC_DIR, "index.html"), headers=STATIC_HEADERS)

    @app.get("/static/{filename}", include_in_schema=False)
    async def static_file(filename: str):
        # 只放行固定的几个文件名，避免路径拼接被利用
        if filename not in ("app.js", "style.css"):
            raise HTTPException(status_code=404, detail="文件不存在")
        return FileResponse(os.path.join(STATIC_DIR, filename), headers=STATIC_HEADERS)

    @app.post("/api/events")
    async def create_event(body: EventIn, request: Request):
        key = _bearer(request)
        source = source_by_key.get(key) if key else None
        if source is None:
            return _unauthorized()
        if body.type not in TYPES:
            raise HTTPException(status_code=422, detail="type 必须是 record、alert 或 action")
        event, created = app.state.core.store.create_event(
            source, body.type, body.event_id, body.title, body.summary,
            aggregate_window=settings.aggregate_window,
        )
        return JSONResponse(status_code=201 if created else 200, content=event)

    @app.get("/api/events")
    async def list_events(request: Request, type: str = "", limit: int = 200,
                           before_id: int | None = None, pending: bool = False):
        require_admin(request)
        if not 1 <= limit <= 1000:
            raise HTTPException(status_code=422, detail="limit 必须在 1 到 1000 之间")
        if type and type not in TYPES:
            raise HTTPException(status_code=422, detail="type 必须是 record、alert 或 action")
        if before_id is not None and before_id < 1:
            raise HTTPException(status_code=422, detail="before_id 必须是正整数")
        return app.state.core.store.list_events(
            event_type=type or None, limit=limit, before_id=before_id, pending_only=pending
        )

    @app.post("/api/events/{event_id}/handle")
    async def handle_event(event_id: int, request: Request):
        require_admin(request)
        event = app.state.core.store.get_event(event_id)
        if event is None:
            raise HTTPException(status_code=404, detail="事件不存在")
        if event["type"] != "action":
            raise HTTPException(status_code=422, detail="只有 action 类型的事件可以标记已处理")
        return app.state.core.store.mark_handled(event_id)

    @app.post("/api/events/{event_id}/unhandle")
    async def unhandle_event(event_id: int, request: Request):
        require_admin(request)
        event = app.state.core.store.get_event(event_id)
        if event is None:
            raise HTTPException(status_code=404, detail="事件不存在")
        if event["type"] != "action":
            raise HTTPException(status_code=422, detail="只有 action 类型的事件可以撤销已处理")
        if not event["handled"]:
            raise HTTPException(status_code=422, detail="该事件当前没有标记为已处理")
        return app.state.core.store.unhandle(event_id)

    @app.post("/api/events/{event_id}/retry-push")
    async def retry_push(event_id: int, request: Request):
        require_admin(request)
        event = app.state.core.store.get_event(event_id)
        if event is None:
            raise HTTPException(status_code=404, detail="事件不存在")
        if not app.state.core.store.requeue_failed_task(event_id):
            raise HTTPException(status_code=422, detail="只有推送失败的事件可以重试推送")
        return app.state.core.store.get_event(event_id)

    return app
