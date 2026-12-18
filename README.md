<div align="center">

# 🐍 PushHub

把家里的事件收进一个收件箱，只让值得提醒的抵达手机。

[功能特性](#-功能特性) | [快速开始](#-快速开始) | [使用](#-使用) | [FAQ](#-faq)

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
[![Bark](https://img.shields.io/badge/Bark-iOS%20push-2f6f5e?style=for-the-badge)](#推送状态说明)

</div>

> [!TIP]
> PushHub 是给个人家里用的**事件收件箱**。NAS 上的 Docker 容器和 Mac 上的脚本把事件发到一个统一接口，服务端把事件存进 SQLite，需要提醒的事件再通过 Bark 推送到 iPhone。它只需要一个进程、一个容器和一份 SQLite 文件，没有公网 IP 也能用。

---

## ✨ 功能特性

- **一个统一入口** -- 所有来源向 `POST /api/events` 发送 `event_id`、`type`、`title`、`summary`
- **按 Key 识别来源** -- 每个来源有独立的 Bearer Key，服务端根据 Key 判断来源，不采信请求里自报的来源
- **三种事件类型** -- `record` 只入库；`alert` 入库并推送；`action` 入库并推送并标为待处理，由你手动标记已处理
- **重启不丢任务** -- 事件和推送任务在同一个 SQLite 事务里写入，后台线程从库里取任务，进程重启后继续发送
- **幂等去重** -- `来源 + event_id` 唯一，重复提交返回原记录，不新增推送任务
- **重复提醒聚合** -- 同一来源、同一标题的提醒在聚合窗口（默认 30 分钟，可配置）内只推送一次，其余记为“已聚合”
- **有上限的重试** -- 超时、429、5xx 按 30 秒到 1 小时退避重试，用完记为失败；参数或鉴权错误直接记为失败；失败后可手动重试
- **安静的收件箱页面** -- “待处理”只放未完成的 `action`，其余事件按天进入“最近动态”；可撤销已处理、手动重试推送、加载更早的动态；投递状态和处理状态互相独立
- **默认只监听本机** -- 端口只发布到 `127.0.0.1`，发送事件的 Key 不能读取收件箱

---

## 🚀 快速开始

```bash
git clone https://github.com/zaynzhu/PushHub.git
cd PushHub
pip install -r requirements.txt
cp secrets.example.json secrets.json
```

编辑 `secrets.json` 填入自己的 `ADMIN_KEY`、`BARK_KEY` 和 `SOURCES`，然后启动：

```bash
export SECRETS_FILE=secrets.json   # PowerShell: $env:SECRETS_FILE = "secrets.json"
python -m app
```

打开 <http://127.0.0.1:8787>，输入管理密钥即可看到收件箱。发一条测试提醒：

```bash
curl -X POST http://127.0.0.1:8787/api/events \
  -H "Authorization: Bearer <来源Key>" \
  -H "Content-Type: application/json" \
  -d '{"event_id": "hello-1", "type": "alert", "title": "PushHub 测试", "summary": "第一条提醒"}'
```

---

## 📦 安装与部署

### 本地运行

需要 Python 3.12，安装依赖后直接启动（只监听本机）：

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

- 端口只发布到宿主机的 `127.0.0.1:8787`，局域网和公网都访问不到。
- SQLite 数据保存在命名卷 `pushhub-data` 中，重建容器不会丢数据。
- `secrets.json` 以只读方式挂载进容器。

### 运行测试

测试使用临时 SQLite 和 Bark Mock，不访问真实推送服务：

```bash
python -m pytest
```

### 配置

配置来自环境变量，或 `SECRETS_FILE` 指向的 JSON 文件（环境变量优先）。

| 变量 | 必填 | 说明 |
|------|:----:|------|
| `ADMIN_KEY` | 是 | 管理密钥，用于查看和处理收件箱 |
| `SOURCES` | 是 | 来源名到 Key 的 JSON 对象，例如 `{"nas": "来源Key"}` |
| `BARK_KEY` | 是 | Bark 设备 Key |
| `BARK_URL` | 否 | Bark 服务器地址，默认 `https://api.day.app` |
| `DATA_DIR` | 否 | SQLite 数据目录，默认 `./data` |
| `AGGREGATE_WINDOW` | 否 | 相同提醒的聚合窗口（秒），默认 `1800`，设 `0` 关闭聚合 |

> [!NOTE]
> 密钥只从本地环境变量或 `secrets.json` 读取。`secrets.json` 和 `data/` 已加入 `.gitignore`，不会被提交。仓库里的 `secrets.example.json` 只含占位符，启动时配置缺失或无效会直接报错退出。

### Requirements

- Python 3.12+
- Docker 与 Docker Compose（仅容器部署时需要）
- Bark 设备 Key（在 iPhone 上的 Bark App 里获取）

---

## 💡 使用

### 工作方式

- **来源**：每个来源（NAS、Mac 等）有独立的 Bearer Key。服务端根据 Key 判断来源，不采信请求里自报的来源。
- **事件类型**：`record` 只入库不推送；`alert` 入库并推送；`action` 入库并推送，并在收件箱标为“待处理”，需要手动标记已处理。
- **推送**：事件和推送任务在同一个 SQLite 事务里写入，后台线程从库里取任务发送。进程重启后未发送的任务会继续发送。
- **去重**：`来源 + event_id` 唯一。同一事件重复提交返回原记录（首次 201，之后 200），不新增推送任务。
- **聚合**：同一来源、同一标题的 `alert` 或 `action` 在 `AGGREGATE_WINDOW` 内已有待推送或已受理的任务时，新事件不再重复推送，状态记为“已聚合”。
- **权限**：发送事件的 Key 不能读收件箱，查看和标记处理要用独立的管理密钥。

### 发送事件

所有来源都向同一个接口发送，通过 Bearer Key 区分来源。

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

字段：`event_id`（必填，1 到 200 字符）、`type`（必填）、`title`（必填，最多 100 字符）、`summary`（可选，最多 1000 字符）。Key 错误返回 401，字段不合法返回 422。

### 收件箱页面

页面是普通 HTML/CSS 和原生 JS，支持深色模式，手机端为单列布局：

- **待处理**：只显示未处理的 `action`，数量只统计未完成的待办；点“标记已处理”后事件进入历史。
- **最近动态**：其余事件按“今天 / 昨天 / 日期”分组，包括已处理的 `action`、`alert` 和 `record`。
- **投递详情**：推送失败或等待重试的事件可以展开“详情”，查看服务端记录的失败原因；已聚合的事件可以展开查看说明。
- **撤销与重试**：已处理的 `action` 可以点“撤销”回到待处理；推送失败的事件可以点“重试推送”重新排队。
- **加载更早**：最近动态每次加载 50 条，底部可点“加载更早的动态”。

### NAS 上其他 Docker 容器接入

在 `compose.yaml` 中已定义名为 `pushhub` 的网络。其他容器接入该网络后，用 `http://pushhub:8787` 访问：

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

`pushhub` 网络在 `docker compose up` 时自动创建。若用 `docker run` 启动其他容器，用 `--network pushhub` 加入。

### 推送状态说明

| 状态 | 含义 |
|------|------|
| 不推送 | `record` 类型 |
| 待推送 | 等待发送，或上一次失败后在退避等待 |
| 推送中 | 正在发送 |
| 通道已受理 | Bark 服务器已接受该请求 |
| 失败 | 参数或鉴权错误，或重试次数用完 |
| 已聚合 | 聚合窗口内已有相同提醒，本次未重复推送 |

> [!IMPORTANT]
> “通道已受理”只表示 Bark 服务器接受了请求，不代表手机已经收到。请求超时后重试可能造成重复通知。网络超时、429 和 5xx 会按 30 秒、2 分钟、10 分钟、30 分钟、1 小时的间隔重试，用完后记为失败；明确的参数或鉴权错误直接记为失败。

Bark 只接收事件的标题和摘要，不转发原始日志或凭据。收件箱页面把内容按纯文本渲染。

### 真机验收

以下步骤由你在本地完成，用来确认锁屏的 iPhone 能收到推送。

1. 在 `secrets.json` 中填入自己的 Bark 设备 Key、管理密钥和来源 Key。
2. 启动服务：`python -m app`。
3. 在 iPhone 上打开 Bark，确认系统已允许 Bark 发送通知。
4. 关闭 iPhone 的 Wi-Fi，保持蜂窝联网，然后锁屏。
5. 从 Mac 或 NAS 发送一条不含敏感信息的测试告警：

   ```bash
   curl -X POST http://127.0.0.1:8787/api/events \
     -H "Authorization: Bearer <来源Key>" \
     -H "Content-Type: application/json" \
     -d '{"event_id": "acceptance-1", "type": "alert", "title": "PushHub 测试", "summary": "锁屏验收"}'
   ```

6. 检查锁屏是否出现标题为“PushHub 测试”的通知。在收件箱中该事件的推送状态应为“通道已受理”。

---

## 📚 文档

| 主题 | 说明 |
|------|------|
| [功能特性](#-功能特性) | 项目能做什么 |
| [安装与部署](#-安装与部署) | 本地运行、Docker Compose、配置项 |
| [发送事件](#发送事件) | `POST /api/events` 与三类事件的示例 |
| [收件箱页面](#收件箱页面) | 待处理与最近动态的阅读方式 |
| [推送状态说明](#推送状态说明) | 状态含义、重试策略与边界 |
| [真机验收](#真机验收) | iPhone 锁屏接收验证步骤 |
| [FAQ](#-faq) | 常见问题 |

---

## 🗺️ Roadmap

| 区域 | 功能 | 状态 |
|------|------|:----:|
| 接收 | 统一事件接口与按 Key 识别来源 | ✅ |
| 接收 | 三类事件、幂等去重、事务写入 | ✅ |
| 推送 | Bark 推送、退避重试、重启恢复 | ✅ |
| 推送 | 相同来源与标题的提醒聚合（窗口可配） | ✅ |
| 收件箱 | 待处理 / 最近动态、标记已处理、投递详情 | ✅ |
| 收件箱 | 撤销已处理、重试失败推送、加载更早的动态 | ✅ |
| 接入 | 公网 Webhook | 📋 |
| 推送 | 复杂规则 | 📋 |
| 推送 | 多通道推送 | 📋 |

---

## ❓ FAQ

<details>
<summary>“通道已受理”是不是说明手机已经收到了？</summary>

不是。“通道已受理”只表示 Bark 服务器接受了这次请求，不代表 iPhone 已经收到。请求超时后重试可能造成重复通知，PushHub 不承诺手机端恰好收到一次。

</details>

<details>
<summary>同一条事件重复提交会推送两次吗？</summary>

不会。`来源 + event_id` 有唯一约束，重复提交返回原记录（HTTP 200），不会新增推送任务。`event_id` 不同但来源和标题相同的提醒，在聚合窗口（`AGGREGATE_WINDOW`，默认 30 分钟）内只推送一次，后面的记为“已聚合”。

</details>

<details>
<summary>没有公网 IP 能用吗？</summary>

能。服务默认只发布到宿主机 `127.0.0.1:8787`，不需要公网入口。NAS 上的其他容器加入 `pushhub` 私有网络后用 `http://pushhub:8787` 访问；iPhone 端由 PushHub 主动请求 Bark 服务器完成推送。

</details>

<details>
<summary>推送失败后还会重试吗？失败原因在哪里看？</summary>

网络超时、HTTP 429 和 5xx 会按 30 秒、2 分钟、10 分钟、30 分钟、1 小时的间隔重试，用完后记为失败；明确的参数或鉴权错误（如 Bark 返回 400）直接记为失败，不再重试。也可以在收件箱里点“重试推送”手动重新排队，点“详情”可以展开查看服务端记录的失败原因。

</details>

<details>
<summary>收件箱提示“管理密钥无效”？</summary>

查看和处理收件箱需要 `ADMIN_KEY`。各来源的 Key 只能发送事件，不能读取收件箱。页面只在当前标签页的 sessionStorage 里保存管理密钥，关闭标签页即失效。

</details>

---

## 🤝 贡献

欢迎提交 Issue 和 Pull Request：

1. Fork 本仓库
2. 创建分支（`git checkout -b feature/my-change`）
3. 提交改动（`git commit -m 'feat: 简短描述'`）
4. 推送分支（`git push origin feature/my-change`）
5. 打开 Pull Request

### 开发环境

```bash
git clone https://github.com/zaynzhu/PushHub.git
cd PushHub
pip install -r requirements.txt
python -m pytest
```

---

## 📄 License

本项目基于 [MIT License](LICENSE) 开源，详见 [LICENSE](LICENSE) 文件。
