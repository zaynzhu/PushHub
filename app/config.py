import json
import os
from dataclasses import dataclass

# 三种事件类型
TYPES = ("record", "alert", "action")
# 不需要推送的类型
RECORD_TYPE = "record"

DEFAULT_BARK_URL = "https://api.day.app"
DEFAULT_DATA_DIR = "./data"
# 同一来源、同一标题的提醒在这个窗口（秒）内只推送一次；设 0 关闭聚合
DEFAULT_AGGREGATE_WINDOW = 1800


@dataclass(frozen=True)
class Settings:
    admin_key: str
    bark_key: str
    # 来源名 -> 该来源独立的 Bearer Key
    sources: dict
    data_dir: str = DEFAULT_DATA_DIR
    bark_url: str = DEFAULT_BARK_URL
    aggregate_window: int = DEFAULT_AGGREGATE_WINDOW


def _parse_sources(raw):
    if isinstance(raw, str):
        raw = json.loads(raw)
    if not isinstance(raw, dict):
        raise ValueError("SOURCES 必须是 JSON 对象，形如 {\"nas\": \"来源Key\"}")
    for name, key in raw.items():
        if not name or not isinstance(key, str) or not key:
            raise ValueError("SOURCES 的每个来源名和 Key 都必须是非空字符串")
    return dict(raw)


def load_settings():
    """从环境变量和可选的 JSON 密钥文件读取配置，环境变量优先。"""
    values = dict(os.environ)
    secrets_path = values.get("SECRETS_FILE")
    if secrets_path:
        with open(secrets_path, encoding="utf-8") as f:
            for name, value in json.load(f).items():
                values.setdefault(name, value)

    errors = []
    try:
        sources = _parse_sources(values.get("SOURCES", {}))
    except (ValueError, json.JSONDecodeError) as e:
        sources = {}
        errors.append(f"SOURCES 配置无效：{e}")

    admin_key = values.get("ADMIN_KEY", "")
    bark_key = values.get("BARK_KEY", "")
    try:
        aggregate_window = int(values.get("AGGREGATE_WINDOW", DEFAULT_AGGREGATE_WINDOW))
        if aggregate_window < 0:
            raise ValueError
    except ValueError:
        aggregate_window = DEFAULT_AGGREGATE_WINDOW
        errors.append("AGGREGATE_WINDOW 必须是非负整数（秒）")
    if not admin_key:
        errors.append("缺少 ADMIN_KEY（管理密钥）")
    if not bark_key:
        errors.append("缺少 BARK_KEY（Bark 设备 Key）")
    if not sources:
        errors.append("缺少 SOURCES（至少配置一个事件来源）")
    source_keys = set(sources.values())
    if len(source_keys) != len(sources):
        errors.append("不同来源必须使用不同的 Key")
    if admin_key and admin_key in source_keys:
        errors.append("ADMIN_KEY 不能与任何来源的 Key 相同")
    if errors:
        raise RuntimeError("配置无效：\n" + "\n".join(f"- {e}" for e in errors))

    return Settings(
        admin_key=admin_key,
        bark_key=bark_key,
        sources=sources,
        data_dir=values.get("DATA_DIR") or DEFAULT_DATA_DIR,
        bark_url=values.get("BARK_URL") or DEFAULT_BARK_URL,
        aggregate_window=aggregate_window,
    )
