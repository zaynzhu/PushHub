# 带后台推送线程和 SQLite 任务队列的 FastAPI 应用：测试与隔离验收

**结论速览**
- 最终方案：测试时 `build_app(settings, start_worker=False, bark_transport=httpx.MockTransport(mock.handler))`，手动调用 `worker.process_one()` 驱动；页面验收用临时 `DATA_DIR` + 本机假 Bark HTTP 服务 + Playwright 真实打开页面。
- 适用条件：FastAPI + 标准库 sqlite3 + `threading.Thread` 后台 worker，worker 从数据库取到期任务、按退避重排、进程重启后恢复未完成任务。

## ✅ 如何确定性地测试后台推送线程与重试（2026-12-18）

- **为何值得记**：后台线程 + 退避时间 + SQLite 事务，不设计注入点就只能靠 `sleep` 赌时序，测试会慢且不稳定；这次为此设计了测试接缝并验证可行。
- **最终方案**：

```python
# app/main.py（生产代码提供的测试接缝）
class App:
    def __init__(self, settings, bark_transport=None):
        self.settings = settings
        self.store = Store(os.path.join(settings.data_dir, DB_FILENAME))
        self.bark = BarkClient(settings.bark_url, settings.bark_key, transport=bark_transport)
        self.worker = PushWorker(self.store, self.bark)

def build_app(settings=None, start_worker=True, bark_transport=None):
    ...
    @asynccontextmanager
    async def lifespan(app):
        core = App(settings, bark_transport)
        app.state.core = core
        core.store.release_stale_sending()   # 重启恢复：sending -> pending
        if start_worker:
            core.start()
        yield
        core.close()
```

```python
# tests 里的用法（tests/conftest.py / test_push.py）
app = build_app(make_settings(tmp_path), start_worker=False,
                bark_transport=httpx.MockTransport(mock.handler))
with TestClient(app) as client:
    worker = client.app.state.core.worker
    monkeypatch.setattr(pusher, "BACKOFF_SCHEDULE", (0.01,))  # 把 30s 起的退避压到毫秒
    assert worker.process_one() is True   # 手动驱动一次，结果确定
```

```python
# 重启恢复测试：用同一个 tmp_path 关掉再建一个 TestClient，数据目录不变
with open_app(tmp_path, mock) as before:
    ...  # 发事件、处理一条、用 store.claim_due_task 模拟“停在 sending”
time.sleep(0.02)  # 让退避到期
with open_app(tmp_path, mock) as after:
    assert worker.process_one() is True
```

- **为什么这样做**：`start_worker=False` 避免线程和断言抢时序；`httpx.MockTransport` 在 HTTP 客户端层拦截，不经过网络，能真实测到状态码分类（429/5xx 重试、400 直接失败、超时重试）；退避间隔是模块全局变量且调用时读取，`monkeypatch` 后立即生效；worker 取任务只认 `status='pending' AND next_attempt_at <= now`，所以测试里用 `sleep` 等退避到期即可，不需要改时间。
- **适用条件**：Python 3.12 / FastAPI 0.141.1 / httpx 0.28.1 / pytest 9.0.3（Windows 11，Anaconda Python）。其他版本只要保留相同的注入参数即可。
- **验证证据**：`python -B -m pytest -q -p no:cacheprovider` → `22 passed, 1 warning`（`tests/test_api.py`、`tests/test_push.py`、`tests/test_v2.py`，覆盖：错误 Key 401、来源 Key 读收件箱 401、record 不推送、重复提交只一个任务、超时后重试成功、400 不重试、重试上限、重启后 sending 恢复与 handled 保留、聚合/撤销/重试推送/分页）。
- **交叉验证**：单 agent 单次；无书面审查轨迹。
- **关键步骤**：
  1. 给 `BarkClient` / `build_app` 留 `transport` 注入点。
  2. 给 `build_app` 留 `start_worker=False`，lifespan 里仍执行 `release_stale_sending()`（重启恢复逻辑与是否起线程无关）。
  3. 测试用 `MockTransport` 的可编排响应队列（状态码或 `"timeout"` 抛 `httpx.ReadTimeout`）。
  4. 重启测试用同一 `tmp_path` 重新 `TestClient(build_app(...))`。
- **易错点**：
  - 忘记用 `with TestClient(app)` 就不会触发 lifespan，`app.state.core` 不存在。
  - `MockTransport` 里 `raise httpx.ReadTimeout(..., request=request)` 才会被 `BarkClient` 当作超时；直接 `raise TimeoutError` 不会被捕获。
  - 重启测试里退避的 `sleep` 要放在重启前，否则 `process_one()` 顺序对不上。

## ✅ 不碰真实数据、不发真实推送地验收真实页面（2026-12-18）

- **为何值得记**：改前端后只在单元测试里断言不够，需要真实浏览器看布局、点按钮；同时不能污染用户的 `data/`、不能向真实 Bark 发推送，这套隔离流程可以直接复用。
- **最终方案**：

```powershell
# 1) 临时数据目录 + 本机假 Bark（只监听 127.0.0.1，脚本放在 $env:TEMP 下，不放进仓库）
$env:ADMIN_KEY = "accept-admin"; $env:BARK_KEY = "not-a-real-key"
$env:SOURCES = '{"nas":"accept-nas","mac":"accept-mac"}'
$env:DATA_DIR = "C:/Users/OMEN/AppData/Local/Temp/pushhub-v2"
$env:BARK_URL = "http://127.0.0.1:18999"
$env:PYTHONDONTWRITEBYTECODE = "1"
E:/program/anaconda3/python.exe -B -m uvicorn app.main:build_app --factory --host 127.0.0.1 --port 8792
```

```python
# 假 Bark 核心：按标题决定返回 400 还是 200；用一次集合模拟“首次失败、重试成功”
ok = not ("磁盘 SMART" in title)
if "会失败一次" in title:
    with lock:
        if title not in failed_once:
            failed_once.add(title)
            ok = False
self.send_response(200 if ok else 400)
self.wfile.write(json.dumps({"code": 200 if ok else 400}).encode())
```

```python
# 验收库里让退避中的任务立刻到期，不用等 30 秒
import sqlite3
db = sqlite3.connect("<临时目录>/pushhub.db")
db.execute("update push_tasks set next_attempt_at = 0 where status = 'pending'")
db.commit()
```

- **为什么这样做**：`BARK_URL` 指向本机 mock，任何推送都出不了本机；`DATA_DIR` 指向临时目录，项目的 `data/` 一字不动；合成事件的 `created_at` 也能直接在隔离库上改成昨天来验证日期分组。
- **适用条件**：Windows 11 / PowerShell 7 / Playwright MCP 浏览器；隔离数据目录放在 `%TEMP%`，跑完停进程即可。
- **验证证据**：在 8792 隔离实例上由 Playwright 实测：重试推送（失败→受理）、再次失败（attempts 重置为 1）、撤销已处理（待处理 2→3、历史中消失）、“加载更早的动态”（50→59 条、按钮隐藏）、“已聚合”详情展开、390 宽度 `scrollWidth == clientWidth == 375`（无横向溢出）。截图存于 `docs/screenshots/v2-desktop.png`、`v2-desktop-after-actions.png`、`v2-mobile.png`。
- **交叉验证**：单 agent 单次；无书面审查轨迹。
- **关键步骤**：
  1. 用 `$env:TEMP` 下的新目录作 `DATA_DIR`，起假 Bark 与 `uvicorn ... --factory`。
  2. 用独立脚本调 `POST /api/events` 写入合成事件，`handle` 走接口而不是直接改库（除“伪造旧时间/强制到期”这类测试夹具）。
  3. Playwright 里先 `sessionStorage.removeItem('pushhub_admin_key')` 再登录，避免沿用旧状态。
  4. 验收完停掉两个进程并删除 `.playwright-mcp` 目录。
- **易错点**：
  - 不要想当然认为“指向本机没人监听的端口”一定是 connection refused：本机上 `BARK_URL=http://127.0.0.1:9` 实际收到了 `502` 响应；要按实际返回判断状态，必要时写假服务精确控制 200/400/超时。
  - 浏览器对静态文件会缓存，改完前端要确认拿到的是新脚本（见 `fastapi-static-cache.md`）。
  - 项目里的 `data/` 是用户预览数据，验收不要用它。
