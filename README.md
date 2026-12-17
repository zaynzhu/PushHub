# PushHub

个人事件收件箱：NAS 上的 Docker 容器、Mac 上的脚本等把事件发到一个统一接口，只有值得提醒的事件才通过 Bark 出现在 iPhone 上。没有公网 IP 也能用，服务只向宿主机本机发布端口。

## 工作方式

- **来源**：每个来源（NAS、Mac 等）有独立的 Bearer Key。服务端根据 Key 判断来源，不采信请求里自报的来源。
- **事件类型**：`record` 只入库不推送；`alert` 入库并推送；`action` 入库并推送，并在收件箱标为“待处理”，需要手动标记已处理。
- **推送**：事件和推送任务在同一个 SQLite 事务里写入，后台线程从库里取任务发送。进程重启后未发送的任务会继续发送。
- **去重**：`来源 + event_id` 唯一。同一事件重复提交返回原记录（首次 201，之后 200），不新增推送任务。
- **权限**：发送事件的 Key 不能读收件箱，查看和标记处理要用独立的管理密钥。

## 配置

配置来自环境变量，或 `SECRETS_FILE` 指向的 JSON 文件（环境变量优先）。

| 变量 | 必填 | 说明 |
|------|------|------|
| `ADMIN_KEY` | 是 | 管理密钥，用于查看和处理收件箱 |
| `SOURCES` | 是 | 来源名到 Key 的 JSON 对象，例如 `{"nas": "来源Key"}` |
| `BARK_KEY` | 是 | Bark 设备 Key |
| `BARK_URL` | 否 | Bark 服务器地址，默认 `https://api.day.app` |
| `DATA_DIR` | 否 | SQLite 数据目录，默认 `./data` |

密钥只从本地读取。`secrets.example.json` 是只含占位符的示例，复制为 `secrets.json` 后填入自己的值，该文件已在 `.gitignore` 中。启动时配置缺失或无效会直接报错退出。

## 本地启动

需要 Python 3.12 和已安装的依赖：

```bash
pip install -r requirements.txt
cp secrets.example.json secrets.json   # 然后填入自己的密钥
export SECRETS_FILE=secrets.json       # PowerShell: $env:SECRETS_FILE = "secrets.json"
python -m app
```

服务地址为 http://127.0.0.1:8787，默认只监听本机。打开页面后输入管理密钥即可查看收件箱。

## 运行测试

测试使用临时 SQLite 和 Bark Mock，不访问真实推送服务：

```bash
python -m pytest
```

## 发送事件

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

## Docker 部署

```bash
cp secrets.example.json secrets.json   # 填入自己的密钥
docker compose up -d --build
```

- 端口只发布到宿主机的 `127.0.0.1:8787`，局域网和公网都访问不到。
- SQLite 数据保存在命名卷 `pushhub-data` 中，重建容器不会丢数据。
- `secrets.json` 以只读方式挂载进容器。

容器内的服务监听 `0.0.0.0`，所以接入同一私有网络的其他容器可以访问它，端口不会暴露到宿主机以外。

## NAS 上其他 Docker 容器接入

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

## 真机验收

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

## 推送状态说明

| 状态 | 含义 |
|------|------|
| 不推送 | `record` 类型 |
| 待推送 | 等待发送，或上一次失败后在退避等待 |
| 推送中 | 正在发送 |
| 通道已受理 | Bark 服务器已接受该请求 |
| 失败 | 参数或鉴权错误，或重试次数用完 |

“通道已受理”只表示 Bark 服务器接受了请求，不代表手机已经收到。请求超时后重试可能造成重复通知。网络超时、429 和 5xx 会按 30 秒、2 分钟、10 分钟、30 分钟、1 小时的间隔重试，用完后记为失败；明确的参数或鉴权错误直接记为失败。

Bark 只接收事件的标题和摘要，不转发原始日志或凭据。收件箱页面把内容按纯文本渲染。

## 以后再做

公网 Webhook、告警聚合、复杂规则、多通道推送。
