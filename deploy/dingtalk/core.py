"""Connection-test logic. No Home Assistant or household data access."""
import hashlib
import json
import sqlite3
import time
from pathlib import Path
from urllib.parse import urlsplit


def credentials(path):
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        raise ValueError("CREDENTIALS_FILE_INVALID") from None
    if not isinstance(value, dict) or any(
        not isinstance(value.get(k), str) or not value[k].strip()
        for k in ("client_id", "client_secret")
    ):
        raise ValueError("CREDENTIALS_REQUIRED")
    return value["client_id"].strip(), value["client_secret"].strip()


def response_for(data, settings):
    if settings.get("mode") != "connection_test":
        return None
    groups = settings.get("allowed_conversation_ids", [])
    senders = settings.get("allowed_sender_ids", [])
    if groups and data.get("conversationId") not in groups:
        return None
    if senders and data.get("senderStaffId") not in senders:
        return None
    if data.get("msgtype") != "text":
        return None
    text = data.get("text", {}).get("content", "").strip()
    if text in ("测试连接", "ping"):
        return "家庭协作助手连接成功。当前仅测试消息收发，尚未接入家庭数据或设备控制。"
    if text == "接入信息":
        return "当前会话 ID：{}\n发送者 ID：{}\n请将这两个 ID 填入本地 settings.json 白名单。".format(
            data.get("conversationId", "未提供"), data.get("senderStaffId", "未提供")
        )
    return None


def valid_webhook(url):
    try:
        p = urlsplit(url)
        return (p.scheme == "https" and p.hostname == "oapi.dingtalk.com"
                and p.port in (None, 443) and p.path in ("/robot/send", "/robot/sendBySession")
                and p.username is None and p.password is None and not p.fragment)
    except (TypeError, ValueError):
        return False


class Receipts:
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.execute("CREATE TABLE IF NOT EXISTS receipts (key TEXT PRIMARY KEY, at REAL NOT NULL)")
        self.db.commit()

    @staticmethod
    def key(message_id):
        return hashlib.sha256(message_id.encode()).hexdigest()

    def seen(self, message_id):
        return self.db.execute("SELECT 1 FROM receipts WHERE key=?", (self.key(message_id),)).fetchone() is not None

    def mark(self, message_id):
        self.db.execute("INSERT OR IGNORE INTO receipts VALUES (?,?)", (self.key(message_id), time.time()))
        self.db.execute("DELETE FROM receipts WHERE at < ?", (time.time() - 7*86400,))
        self.db.commit()
