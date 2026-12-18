# FastAPI 静态文件缓存：改了前端文件浏览器仍用旧脚本

**结论速览**
- 最终方案：返回静态文件的 `FileResponse` 统一加 `headers={"Cache-Control": "no-cache"}`，改完重启服务。
- 适用条件：用 Starlette/FastAPI 的 `FileResponse` 直接返回 `app/static/` 下的 JS/CSS/HTML，且响应里没有显式的 `Cache-Control`。

## ✅ 改了 `app/static/app.js`，浏览器刷新后仍执行旧脚本（2026-12-17）

- **为何值得记**：页面明明改了却“没生效”，很容易误判成前端代码写错，反复改前端浪费多轮；本次排查了多轮才定位到是缓存。
- **最终方案**：

```python
# app/main.py
STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")
# 每次使用前向服务端确认静态文件有没有更新，避免浏览器沿用旧脚本
STATIC_HEADERS = {"Cache-Control": "no-cache"}


@app.get("/", include_in_schema=False)
async def index():
    return FileResponse(os.path.join(STATIC_DIR, "index.html"), headers=STATIC_HEADERS)


@app.get("/static/{filename}", include_in_schema=False)
async def static_file(filename: str):
    if filename not in ("app.js", "style.css"):
        raise HTTPException(status_code=404, detail="文件不存在")
    return FileResponse(os.path.join(STATIC_DIR, filename), headers=STATIC_HEADERS)
```

- **为什么这样做**：`FileResponse` 默认只带 `Last-Modified` / `ETag`，不带 `Cache-Control`；浏览器会按启发式规则缓存，Playwright 的 `page.goto()` / 普通刷新也可能继续用旧副本。加 `no-cache` 后浏览器每次都会带条件请求向服务端确认：文件没变走 304，变了立即拿新文件。静态文件内容是每次请求现读磁盘的，所以只改前端文件不用重启；但缓存头是在 `main.py` 里改的，加头那次要重启服务。
- **适用条件**：FastAPI / Starlette + `FileResponse`；`uvicorn app.main:build_app --factory` 或 `uvicorn app.main:app` 启动。其他框架（Nginx 直接托管等）需要对应配置。
- **验证证据**：
  - 现象：改了 `app/static/app.js` 的排序逻辑后，浏览器里的“最近动态”仍按旧顺序分组（今天 / 昨天 / 今天 / 昨天 / 今天）；而 `fetch('/static/app.js', { cache: 'no-store' })` 拿到的文本里已经有 `hasSort: true`。
  - 修复后 `page.request.get('http://127.0.0.1:8790/static/app.js').headers()['cache-control']` 返回 `no-cache`；重启隔离服务后页面分组变为 `今天(6 条) / 昨天(2 条)`。
- **交叉验证**：单 agent 单次；无书面审查轨迹。
- **关键步骤**：
  1. 怀疑浏览器缓存时，先 `fetch('/static/app.js', { cache: 'no-store' })` 看服务端实际内容是否已是新版。
  2. 在返回静态文件的 `FileResponse` 上加 `{"Cache-Control": "no-cache"}`。
  3. 重启服务，确认响应头出现 `cache-control: no-cache`。
- **易错点**：只重启服务不改缓存头没用，因为内容本来就是磁盘上的新版；不要为此去改前端逻辑或清浏览器配置。
