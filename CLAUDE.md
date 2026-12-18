# PushHub 项目规则

- 排坑、配置、调试类任务开始前，先查 `docs/lessons/INDEX.md`。
- 技术栈：Python 3.12 + FastAPI + 标准库 sqlite3 + 原生 HTML/CSS/JS；单进程、单容器，不引入前端框架、Redis、消息队列或独立数据库。
- 启动：`python -m app`（默认只监听 `127.0.0.1:8787`，配置读环境变量或 `SECRETS_FILE` 指向的 JSON）；测试：`python -m pytest`（临时 SQLite + `httpx.MockTransport`，不访问真实 Bark）。
- 禁止把 `secrets.json`、`data/`、真实密钥提交或写进日志、截图、URL；示例文件只放占位符。
- 静态文件由 `app/main.py` 的 `FileResponse` 返回并带 `Cache-Control: no-cache`；改 `app/static/` 下文件不用重启，改 `app/main.py` 需要重启。
- 状态流转约束：事件与推送任务在同一个 SQLite 事务里写入；推送成功只记“通道已受理”，不写成“手机已收到”；推送状态和处理状态互相独立。
- 文档：`README.md`（中文）与 `README_EN.md`（英文）章节结构和代码块必须保持一致；`docs/lessons/` 是经验库，改条目时同步更新文件顶部的「结论速览」和 `INDEX.md`。
