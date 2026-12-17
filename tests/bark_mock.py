import json
import threading
import time

import httpx

ADMIN_KEY = "test-admin-key"
BARK_KEY = "test-bark-key"
SOURCE_KEYS = {"nas": "nas-key", "mac": "mac-key"}


class BarkMock:
    """代替真实 Bark：记录收到的请求，并按 script 依次返回响应。"""

    def __init__(self):
        self.requests = []
        self.script = []
        self._lock = threading.Lock()

    def handler(self, request):
        with self._lock:
            self.requests.append(json.loads(request.content.decode("utf-8")))
            step = self.script.pop(0) if self.script else 200
        if step == "timeout":
            raise httpx.ReadTimeout("模拟超时", request=request)
        return httpx.Response(step, json={"code": 200 if step == 200 else 400})

    def wait_for_requests(self, count, timeout=5):
        deadline = time.time() + timeout
        while time.time() < deadline and len(self.requests) < count:
            time.sleep(0.01)
        assert len(self.requests) >= count, f"Bark 只收到 {len(self.requests)} 个请求"
