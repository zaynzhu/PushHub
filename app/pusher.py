import sqlite3
import threading
import time

import httpx

# 重试上限与退避间隔（秒）：超时、429、5xx 按此序列退避，用完后记为失败
BACKOFF_SCHEDULE = (30, 120, 600, 1800, 3600)
BARK_TIMEOUT = 10.0
# 两次取任务之间的空闲等待（秒）
POLL_INTERVAL = 1.0


class BarkClient:
    """Bark 推送通道。只发送标题和摘要。"""

    def __init__(self, server_url, device_key, transport=None):
        # Bark 把设备 Key 放在路径里
        self._url = f"{server_url.rstrip('/')}/{device_key}"
        self._client = httpx.Client(timeout=BARK_TIMEOUT, transport=transport)

    def close(self):
        self._client.close()

    def send(self, title, summary):
        """返回 (outcome, detail)，outcome 为 accepted / retry / failed。"""
        try:
            response = self._client.post(
                self._url,
                json={"title": title[:100], "body": summary[:256], "group": "PushHub"},
            )
        except httpx.TimeoutException:
            # 请求可能已经到达 Bark，重试可能造成重复通知
            return "retry", "请求超时"
        except httpx.HTTPError as e:
            return "retry", f"网络错误：{type(e).__name__}"

        if response.status_code == 429 or response.status_code >= 500:
            return "retry", f"Bark 返回 {response.status_code}"
        if response.status_code != 200:
            return "failed", f"Bark 返回 {response.status_code}"
        try:
            code = response.json().get("code")
        except ValueError:
            code = None
        if code != 200:
            return "failed", f"Bark 返回 code {code}"
        return "accepted", None


class PushWorker(threading.Thread):
    """后台线程：从 SQLite 取到期任务并推送。任务状态只在数据库里，进程退出后可恢复。"""

    def __init__(self, db, bark):
        super().__init__(daemon=True, name="push-worker")
        self._db = db
        self._bark = bark
        self._stop_event = threading.Event()

    def stop(self):
        self._stop_event.set()

    def run(self):
        while not self._stop_event.is_set():
            try:
                worked = self.process_one()
            except sqlite3.Error:
                # 单次读写出错不能让线程退出，下一轮再试
                worked = False
            if not worked:
                self._stop_event.wait(POLL_INTERVAL)

    def process_one(self):
        """处理一个到期的任务，返回是否处理了任务。"""
        task = self._db.claim_due_task(time.time())
        if task is None:
            return False
        outcome, detail = self._bark.send(task["title"], task["summary"])
        attempts = task["attempts"] + 1
        if outcome == "accepted":
            self._db.finish_task(task["id"], "accepted", None)
        elif outcome == "retry" and attempts <= len(BACKOFF_SCHEDULE):
            self._db.finish_task(
                task["id"], "pending", detail,
                next_attempt_at=time.time() + BACKOFF_SCHEDULE[attempts - 1],
            )
        else:
            self._db.finish_task(
                task["id"], "failed", f"{detail}；共尝试 {attempts} 次" if outcome == "retry" else detail,
            )
        return True
