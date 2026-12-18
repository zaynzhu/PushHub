<div align="center">

# 🐍 PushHub

A personal event inbox that keeps what matters in one place and sends only what deserves attention to your phone.

[Features](#-features) | [Quick Start](#-quick-start) | [Usage](#-usage) | [FAQ](#-faq)

</div>

<div align="center">

[中文](README.md) | [English](README_EN.md)

</div>

<div align="center">

[![License](https://img.shields.io/github/license/zaynzhu/PushHub?style=for-the-badge)](LICENSE)
[![Stars](https://img.shields.io/github/stars/zaynzhu/PushHub?style=for-the-badge)](https://github.com/zaynzhu/PushHub/stargazers)
[![Last Commit](https://img.shields.io/github/last-commit/zaynzhu/PushHub?style=for-the-badge)](https://github.com/zaynzhu/PushHub/commits/main)
[![Issues](https://img.shields.io/github/issues/zaynzhu/PushHub?style=for-the-badge)](https://github.com/zaynzhu/PushHub/issues)
[![Python](https://img.shields.io/badge/Python-3.12+-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-backend-009688?style=for-the-badge&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![SQLite](https://img.shields.io/badge/SQLite-stdlib-003B57?style=for-the-badge&logo=sqlite&logoColor=white)](https://docs.python.org/3/library/sqlite3.html)
[![Bark](https://img.shields.io/badge/Bark-iOS%20push-2f6f5e?style=for-the-badge)](#push-status)

</div>

> [!TIP]
> PushHub is a **personal event inbox** for your home network. Docker containers on your NAS and scripts on your Mac post events to one endpoint, the server stores them in SQLite, and only events worth your attention are pushed to your iPhone through Bark. It needs one process, one container and one SQLite file, and works without a public IP.

---

## ✨ Features

- **One endpoint** -- Every source posts `event_id`, `type`, `title` and `summary` to `POST /api/events`
- **Sources identified by key** -- Each source has its own Bearer key; the server decides the source from the key and ignores any source claimed in the request
- **Three event types** -- `record` is stored only; `alert` is stored and pushed; `action` is stored, pushed and marked pending until you handle it
- **Survives restarts** -- Events and push tasks are written in the same SQLite transaction; a background thread pulls tasks from the database and resumes unsent ones after a restart
- **Idempotent dedupe** -- `source + event_id` is unique; resubmitting the same event returns the original record and creates no new push task
- **Repeated alert aggregation** -- Alerts with the same source and title are pushed once per aggregation window (30 minutes by default, configurable); later ones are marked aggregated
- **Bounded retries** -- Timeouts, 429 and 5xx are retried with backoff from 30 seconds up to 1 hour, then marked failed; parameter or auth errors fail immediately; failed pushes can be retried manually
- **Quiet inbox page** -- "待处理" (Pending) holds only open `action` items, everything else goes to "最近动态" (Recent) grouped by day; undo handled, retry failed pushes and load older items; delivery status and handled state are independent
- **Loopback by default** -- The port is published only on `127.0.0.1`, and an event source key cannot read the inbox

---

## 🚀 Quick Start

```bash
git clone https://github.com/zaynzhu/PushHub.git
cd PushHub
pip install -r requirements.txt
cp secrets.example.json secrets.json
```

Fill in your own `ADMIN_KEY`, `BARK_KEY` and `SOURCES` in `secrets.json`, then start the service:

```bash
export SECRETS_FILE=secrets.json   # PowerShell: $env:SECRETS_FILE = "secrets.json"
python -m app
```

Open <http://127.0.0.1:8787> and enter the admin key to see the inbox. Send a test alert:

```bash
curl -X POST http://127.0.0.1:8787/api/events \
  -H "Authorization: Bearer <来源Key>" \
  -H "Content-Type: application/json" \
  -d '{"event_id": "hello-1", "type": "alert", "title": "PushHub 测试", "summary": "第一条提醒"}'
```

---

## 📦 Installation

### Local

Requires Python 3.12. Install the dependencies and start the service (listens on localhost only):

```bash
pip install -r requirements.txt
export SECRETS_FILE=secrets.json
python -m app
```

### Docker Compose

```bash
cp secrets.example.json secrets.json   # 填入自己的密钥
docker compose up -d --build
```

- The port is published only on the host's `127.0.0.1:8787`, unreachable from the LAN or the internet.
- SQLite data lives in the named volume `pushhub-data`, so rebuilding the container keeps your data.
- `secrets.json` is mounted into the container read-only.

### Run Tests

Tests use a temporary SQLite database and a Bark mock; they never call the real push service:

```bash
python -m pytest
```

### Configuration

Settings come from environment variables or the JSON file pointed to by `SECRETS_FILE` (environment variables win).

| Variable | Required | Description |
|----------|:--------:|-------------|
| `ADMIN_KEY` | Yes | Admin key for viewing and handling the inbox |
| `SOURCES` | Yes | JSON object mapping source names to keys, e.g. `{"nas": "source-key"}` |
| `BARK_KEY` | Yes | Bark device key |
| `BARK_URL` | No | Bark server URL, defaults to `https://api.day.app` |
| `DATA_DIR` | No | SQLite data directory, defaults to `./data` |
| `AGGREGATE_WINDOW` | No | Aggregation window in seconds for identical alerts, defaults to `1800`; set `0` to disable |

> [!NOTE]
> Keys are read only from local environment variables or `secrets.json`. `secrets.json` and `data/` are in `.gitignore` and never committed. `secrets.example.json` contains placeholders only, and startup exits with an error if the configuration is missing or invalid.

### Requirements

- Python 3.12+
- Docker and Docker Compose (only for container deployment)
- A Bark device key (from the Bark app on your iPhone)

---

## 💡 Usage

### How It Works

- **Sources**: Each source (NAS, Mac, etc.) has its own Bearer key. The server identifies the source from the key and never trusts a source claimed in the request body.
- **Event types**: `record` is stored and not pushed; `alert` is stored and pushed; `action` is stored, pushed and marked pending in the inbox until you handle it manually.
- **Pushing**: The event and its push task are written in the same SQLite transaction. A background thread pulls tasks from the database and sends them; unsent tasks continue after a process restart.
- **Dedupe**: `source + event_id` is unique. Resubmitting the same event returns the original record (201 the first time, 200 afterwards) and creates no new push task.
- **Aggregation**: when an `alert` or `action` with the same source and title as an existing pending, sending or accepted task falls inside `AGGREGATE_WINDOW`, the new event is not pushed again and is marked aggregated.
- **Permissions**: An event source key cannot read the inbox; viewing and handling require the separate admin key.

### Sending Events

All sources post to the same endpoint and are told apart by their Bearer key.

```bash
# record：只入库，不推送
curl -X POST http://127.0.0.1:8787/api/events \
  -H "Authorization: Bearer <来源Key>" \
  -H "Content-Type: application/json" \
  -d '{"event_id": "backup-20261217", "type": "record", "title": "备份完成", "summary": "相册备份完成，共 12 个文件"}'

# alert：入库并推送
curl -X POST http://127.0.0.1:8787/api/events \
  -H "Authorization: Bearer <来源Key>" \
  -H "Content-Type: application/json" \
  -d '{"event_id": "disk-20261217", "type": "alert", "title": "磁盘空间不足", "summary": "存储空间剩余 8%"}'

# action：入库并推送，收件箱中标为待处理
curl -X POST http://127.0.0.1:8787/api/events \
  -H "Authorization: Bearer <来源Key>" \
  -H "Content-Type: application/json" \
  -d '{"event_id": "update-20261217", "type": "action", "title": "有待安装的更新", "summary": "NAS 有 2 个套件更新待确认"}'
```

Fields: `event_id` (required, 1-200 chars), `type` (required), `title` (required, up to 100 chars), `summary` (optional, up to 1000 chars). A wrong key returns 401 and invalid fields return 422.

### Inbox Page

The page is plain HTML/CSS with vanilla JS, supports dark mode and switches to a single column on phones:

- **待处理 (Pending)**: shows open `action` items only, and the count includes unfinished actions only. Clicking "标记已处理" moves the event into history.
- **最近动态 (Recent)**: everything else, grouped by "today / yesterday / date", including handled `action` items, `alert` and `record`.
- **Delivery details**: events whose push failed, is waiting for a retry, or was aggregated can expand "详情" to show the reason or note recorded by the server.
- **Undo and retry**: handled `action` items can be returned to Pending with "撤销"; failed pushes can be re-queued with "重试推送".
- **Load older**: Recent loads 50 items at a time; click "加载更早的动态" at the bottom to load older items.

### Connecting Other Docker Containers on the NAS

`compose.yaml` defines a network named `pushhub`. Other containers that join it reach PushHub at `http://pushhub:8787`:

```yaml
services:
  my-job:
    image: curlimages/curl:latest
    networks:
      - pushhub
    command: >
      curl -s -X POST http://pushhub:8787/api/events
      -H "Authorization: Bearer <来源Key>"
      -H "Content-Type: application/json"
      -d '{"event_id": "job-1", "type": "alert", "title": "任务完成"}'

networks:
  pushhub:
    external: true
```

The `pushhub` network is created automatically by `docker compose up`. For containers started with `docker run`, join it with `--network pushhub`.

### Push Status

| Status | Meaning |
|--------|---------|
| Not pushed | `record` events |
| Pending | Waiting to send, or waiting out backoff after a failure |
| Sending | Request in flight |
| Accepted by channel | The Bark server accepted the request |
| Failed | Parameter or auth error, or retries exhausted |
| Aggregated | An identical alert was already notified inside the aggregation window |

> [!IMPORTANT]
> "Accepted by channel" only means the Bark server accepted the request; it does not mean the phone received the notification. Retrying after a timeout may deliver a duplicate. Network timeouts, 429 and 5xx are retried after 30 seconds, 2 minutes, 10 minutes, 30 minutes and 1 hour, then marked failed; explicit parameter or auth errors fail immediately.

Bark receives only the event title and summary, never raw logs or credentials. The inbox page renders all content as plain text.

### Real-Device Acceptance

Do these steps locally to confirm a locked iPhone receives the push notification.

1. Fill in your Bark device key, admin key and source keys in `secrets.json`.
2. Start the service: `python -m app`.
3. Open Bark on the iPhone and make sure notifications are allowed.
4. Turn off Wi-Fi, keep cellular data on, and lock the iPhone.
5. Send a test alert with no sensitive information from your Mac or NAS:

   ```bash
   curl -X POST http://127.0.0.1:8787/api/events \
     -H "Authorization: Bearer <来源Key>" \
     -H "Content-Type: application/json" \
     -d '{"event_id": "acceptance-1", "type": "alert", "title": "PushHub 测试", "summary": "锁屏验收"}'
   ```

6. Check that a notification titled "PushHub 测试" appears on the lock screen. The event's push status in the inbox should read "Accepted by channel".

---

## 📚 Documentation

| Topic | Description |
|-------|-------------|
| [Features](#-features) | What the project does |
| [Installation](#-installation) | Local run, Docker Compose, configuration |
| [Sending Events](#sending-events) | `POST /api/events` and examples for all three event types |
| [Inbox Page](#inbox-page) | How Pending and Recent are organized |
| [Push Status](#push-status) | Status meanings, retry policy and boundaries |
| [Real-Device Acceptance](#real-device-acceptance) | iPhone lock screen verification steps |
| [FAQ](#-faq) | Common questions |

---

## 🗺️ Roadmap

| Area | Feature | Status |
|------|---------|:------:|
| Ingest | Single event endpoint with per-key sources | ✅ |
| Ingest | Three event types, idempotent dedupe, transactional writes | ✅ |
| Push | Bark delivery, backoff retries, restart recovery | ✅ |
| Push | Aggregation of identical alerts by source and title (configurable window) | ✅ |
| Inbox | Pending / Recent views, mark handled, delivery details | ✅ |
| Inbox | Undo handled, retry failed pushes, load older items | ✅ |
| Ingest | Public webhooks | 📋 |
| Push | Complex rules | 📋 |
| Push | Multi-channel delivery | 📋 |

---

## ❓ FAQ

<details>
<summary>Does "Accepted by channel" mean my phone received the notification?</summary>

No. It only means the Bark server accepted the request, not that the iPhone received it. Retrying after a timeout may cause duplicate notifications, so PushHub does not promise exactly-once delivery to the phone.

</details>

<details>
<summary>Will submitting the same event twice push twice?</summary>

No. `source + event_id` is unique, so a duplicate submission returns the original record (HTTP 200) and creates no new push task. Events with different `event_id` values but the same source and title are pushed only once per aggregation window (`AGGREGATE_WINDOW`, 30 minutes by default); later ones are marked aggregated.

</details>

<details>
<summary>Does it work without a public IP?</summary>

Yes. The service publishes only on the host's `127.0.0.1:8787` and needs no public entry point. Other containers on the NAS join the `pushhub` private network and use `http://pushhub:8787`; delivery to the iPhone happens because PushHub calls the Bark server outbound.

</details>

<details>
<summary>Are failed pushes retried? Where can I see the failure reason?</summary>

Network timeouts, HTTP 429 and 5xx are retried after 30 seconds, 2 minutes, 10 minutes, 30 minutes and 1 hour, then marked failed. Explicit parameter or auth errors (such as Bark returning 400) fail immediately with no retry. You can also click "重试推送" in the inbox to re-queue a failed push manually, and click "详情" to expand the failure reason recorded by the server.

</details>

<details>
<summary>The inbox says the admin key is invalid?</summary>

Viewing and handling the inbox requires `ADMIN_KEY`. Source keys can only send events and cannot read the inbox. The page keeps the admin key in the current tab's sessionStorage only, so it is gone when the tab closes.

</details>

---

## 🤝 Contributing

Issues and pull requests are welcome:

1. Fork this repository
2. Create a branch (`git checkout -b feature/my-change`)
3. Commit your change (`git commit -m 'feat: short description'`)
4. Push the branch (`git push origin feature/my-change`)
5. Open a Pull Request

### Development Setup

```bash
git clone https://github.com/zaynzhu/PushHub.git
cd PushHub
pip install -r requirements.txt
python -m pytest
```

---

## 📄 License

This project is licensed under the [MIT License](LICENSE) -- see the [LICENSE](LICENSE) file for details.
