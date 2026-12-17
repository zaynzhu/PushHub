"""向隔离的验收服务写入合成事件。只用于本地验收，不接触真实数据和真实推送。"""
import json
import sys
import urllib.error
import urllib.request

BASE = sys.argv[1]
ADMIN = sys.argv[2]
SOURCES = {"nas": sys.argv[3], "mac": sys.argv[4]}


def post(event_id, type, title, summary="", source="nas"):
    body = json.dumps({"event_id": event_id, "type": type, "title": title, "summary": summary}).encode()
    req = urllib.request.Request(BASE + "/api/events", data=body, method="POST", headers={
        "Authorization": "Bearer " + SOURCES[source], "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=5) as response:
        return response.status


def handle(event_id):
    req = urllib.request.Request(BASE + "/api/events/%d/handle" % event_id, data=b"", method="POST",
                                 headers={"Authorization": "Bearer " + ADMIN})
    urllib.request.urlopen(req, timeout=5)


def events():
    req = urllib.request.Request(BASE + "/api/events", headers={"Authorization": "Bearer " + ADMIN})
    with urllib.request.urlopen(req, timeout=5) as response:
        return json.loads(response.read())


# 未处理的待办（带摘要、无摘要各一条）
post("pending-1", "action", "磁盘 SMART 检查发现重映射扇区", "硬盘 2 有 12 个重映射扇区，建议先确认备份。")
post("pending-2", "action", "确认相册备份任务")
# 已处理但推送失败：进历史，仍要能查到失败原因
post("handled-1", "action", "共享链接即将过期", "发给家人的相册链接 3 天后失效。")
post("handled-2", "action", "有待确认的系统更新", "macOS 有 1 个更新待安装。", "mac")
# 提醒与记录：不该出现在待处理里
post("alert-1", "alert", "存储空间只剩 8%")
post("alert-2", "alert", "晚上 21:00 有nas系统维护", "维护期间相册服务会短暂中断，请提前保存正在编辑的内容。", "mac")
post("record-1", "record", "字幕导出完成", "导出 3 个文件")
post("record-2", "record", "照片备份完成", "新增 128 个文件，用时 6 分钟")
# 长文本：长中文、英文长串（标题上限 100 字符，长串不换行即可）
post("long-1", "alert", "照片备份任务在同步缩略图缓存时因为网络连接中断而暂停，已经连续重试三次都没有成功，"
                      "目前仍在等待下一次自动重试，如果长时间没有恢复请检查 NAS 到云端的网络链路",
         "受影响的相册共有六个，其中三个是家人共享相册。已上传的原始文件不受影响，只有缩略图和预览图没有更新。")
post("long-2", "record", "https://example.invalid/very-long-path/" + "abcdef0123456789" * 3,
         "路径：/volume1/photo/2026/12/IMG_" + "9876543210" * 10 + ".jpg")

for event in events():
    if event["event_id"] in ("handled-1", "handled-2"):
        handle(event["id"])

rows = events()
print("写入事件数:", len(rows))
for event in sorted(rows, key=lambda e: e["id"]):
    print("%-10s %-7s handled=%-5s push=%-8s %s" % (
        event["event_id"], event["type"], event["handled"], event["push_status"], event["title"][:24]))
