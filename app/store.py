import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

DB_FILENAME = "pushhub.db"

# 推送任务状态：pending 待推送、sending 推送中、accepted 通道已受理、failed 失败、
# aggregated 已在聚合窗口内提醒过（不重复推送）
SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  source TEXT NOT NULL,
  event_id TEXT NOT NULL,
  type TEXT NOT NULL CHECK (type IN ('record', 'alert', 'action')),
  title TEXT NOT NULL,
  summary TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  UNIQUE (source, event_id)
);

CREATE TABLE IF NOT EXISTS push_tasks (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  event_id INTEGER NOT NULL REFERENCES events(id),
  status TEXT NOT NULL,
  attempts INTEGER NOT NULL DEFAULT 0,
  next_attempt_at REAL NOT NULL DEFAULT 0,
  last_error TEXT,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS handled (
  event_id INTEGER PRIMARY KEY REFERENCES events(id),
  handled_at TEXT NOT NULL
);
"""

EVENT_SELECT = """
SELECT e.id, e.source, e.event_id, e.type, e.title, e.summary, e.created_at,
       COALESCE(t.status, 'none') AS push_status,
       COALESCE(t.attempts, 0) AS attempts,
       t.last_error,
       h.event_id IS NOT NULL AS handled
FROM events e
LEFT JOIN push_tasks t ON t.event_id = e.id
LEFT JOIN handled h ON h.event_id = e.id
"""


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Store:
    """所有 SQLite 读写都经由这把锁串行执行。"""

    def __init__(self, path):
        self._lock = threading.RLock()
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.executescript(SCHEMA)

    def close(self):
        with self._lock:
            self._conn.close()

    @staticmethod
    def _event_dict(row):
        return {
            "id": row["id"],
            "source": row["source"],
            "event_id": row["event_id"],
            "type": row["type"],
            "title": row["title"],
            "summary": row["summary"],
            "created_at": row["created_at"],
            "push_status": row["push_status"],
            "attempts": row["attempts"],
            "last_error": row["last_error"],
            "handled": bool(row["handled"]),
        }

    def _has_recent_same_alert(self, source, title, aggregate_window):
        """同一来源、同一标题的提醒在窗口内是否已有待发或已受理的推送任务。"""
        if aggregate_window <= 0:
            return False
        cutoff = (datetime.now(timezone.utc) - timedelta(seconds=aggregate_window)).isoformat(timespec="seconds")
        row = self._conn.execute(
            "SELECT t.id FROM push_tasks t JOIN events e ON e.id = t.event_id"
            " WHERE e.source = ? AND e.title = ?"
            " AND t.status IN ('pending', 'sending', 'accepted') AND e.created_at >= ?"
            " LIMIT 1",
            (source, title, cutoff),
        ).fetchone()
        return row is not None

    def create_event(self, source, event_type, event_id, title, summary, aggregate_window=0):
        """写入事件；需要推送时在同一事务里写入推送任务。重复提交返回原记录。

        aggregate_window > 0 时，同一来源、同一标题的 alert/action 在窗口内
        已有推送任务（待发或已受理），新事件只记一条 aggregated 任务，不再重复推送。
        """
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                row = self._conn.execute(
                    EVENT_SELECT + " WHERE e.source = ? AND e.event_id = ?",
                    (source, event_id),
                ).fetchone()
                created = row is None
                if created:
                    now = utc_now()
                    cursor = self._conn.execute(
                        "INSERT INTO events (source, event_id, type, title, summary, created_at)"
                        " VALUES (?, ?, ?, ?, ?, ?)",
                        (source, event_id, event_type, title, summary, now),
                    )
                    if event_type != "record":
                        aggregated = self._has_recent_same_alert(source, title, aggregate_window)
                        self._conn.execute(
                            "INSERT INTO push_tasks (event_id, status, updated_at)"
                            " VALUES (?, ?, ?)",
                            (cursor.lastrowid, "aggregated" if aggregated else "pending", now),
                        )
                    row = self._conn.execute(
                        EVENT_SELECT + " WHERE e.id = ?", (cursor.lastrowid,)
                    ).fetchone()
                self._conn.execute("COMMIT")
            except Exception:
                self._conn.execute("ROLLBACK")
                raise
            return self._event_dict(row), created

    def get_event(self, event_id):
        with self._lock:
            row = self._conn.execute(EVENT_SELECT + " WHERE e.id = ?", (event_id,)).fetchone()
            return self._event_dict(row) if row else None

    def list_events(self, event_type=None, limit=200, before_id=None, pending_only=False):
        query = EVENT_SELECT
        clauses = []
        params = []
        if event_type:
            clauses.append("e.type = ?")
            params.append(event_type)
        if pending_only:
            clauses.append("e.type = 'action' AND h.event_id IS NULL")
        if before_id is not None:
            clauses.append("e.id < ?")
            params.append(before_id)
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY e.id DESC LIMIT ?"
        params.append(limit)
        with self._lock:
            rows = self._conn.execute(query, params).fetchall()
        return [self._event_dict(row) for row in rows]

    def mark_handled(self, event_id):
        with self._lock:
            self._conn.execute(
                "INSERT OR IGNORE INTO handled (event_id, handled_at) VALUES (?, ?)",
                (event_id, utc_now()),
            )
        return self.get_event(event_id)

    def unhandle(self, event_id):
        with self._lock:
            self._conn.execute("DELETE FROM handled WHERE event_id = ?", (event_id,))
        return self.get_event(event_id)

    def requeue_failed_task(self, event_id):
        """把失败的推送任务重新放回待推送队列，返回是否有任务被重置。"""
        with self._lock:
            cursor = self._conn.execute(
                "UPDATE push_tasks SET status = 'pending', attempts = 0, next_attempt_at = 0,"
                " last_error = NULL, updated_at = ? WHERE event_id = ? AND status = 'failed'",
                (utc_now(), event_id),
            )
            return cursor.rowcount > 0

    def claim_due_task(self, now):
        """取出一个到期的待推送任务并标记为推送中，没有则返回 None。"""
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                row = self._conn.execute(
                    "SELECT t.id, t.attempts, e.title, e.summary FROM push_tasks t"
                    " JOIN events e ON e.id = t.event_id"
                    " WHERE t.status = 'pending' AND t.next_attempt_at <= ?"
                    " ORDER BY t.id LIMIT 1",
                    (now,),
                ).fetchone()
                if row is not None:
                    self._conn.execute(
                        "UPDATE push_tasks SET status = 'sending', updated_at = ? WHERE id = ?",
                        (utc_now(), row["id"]),
                    )
                self._conn.execute("COMMIT")
            except Exception:
                self._conn.execute("ROLLBACK")
                raise
        return dict(row) if row is not None else None

    def finish_task(self, task_id, status, error, next_attempt_at=0):
        with self._lock:
            self._conn.execute(
                "UPDATE push_tasks SET status = ?, attempts = attempts + 1, last_error = ?,"
                " next_attempt_at = ?, updated_at = ? WHERE id = ?",
                (status, error, next_attempt_at, utc_now(), task_id),
            )

    def release_stale_sending(self):
        """进程退出时停在“推送中”的任务已经不可能完成，启动时放回待推送。"""
        with self._lock:
            self._conn.execute(
                "UPDATE push_tasks SET status = 'pending', updated_at = ?"
                " WHERE status = 'sending'",
                (utc_now(),),
            )
