"""Resolve a configured private recipient without exposing their ID in public logs."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path


class SetupError(RuntimeError):
    pass


def telegram_call(token: str, method: str):
    request = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/{method}",
        data=b"{}",
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            result = json.loads(response.read())
    except urllib.error.HTTPError as error:
        if error.code == 409:
            raise SetupError("机器人可能已有 Webhook 或其他接收程序；保留原设置，需手动填写聊天编号") from None
        raise SetupError(f"Telegram 请求失败，HTTP {error.code}") from None
    except Exception:
        raise SetupError("Telegram 请求失败，未输出敏感响应") from None
    if not isinstance(result, dict) or result.get("ok") is not True:
        raise SetupError("Telegram 返回失败，未输出敏感响应")
    return result.get("result")


def resolve_private_chat(updates, expected_username: str = "", *, binding_code_sha256: str = "") -> int:
    expected = expected_username.removeprefix("@").casefold()
    if binding_code_sha256 and not re.fullmatch(r"[a-f0-9]{64}", binding_code_sha256):
        raise SetupError("绑定码摘要无效")
    if not binding_code_sha256 and not re.fullmatch(r"[a-z0-9_]{5,32}", expected):
        raise SetupError("接收用户名无效")
    if not isinstance(updates, list):
        raise SetupError("Telegram 会话响应无效")
    candidates = set()
    for update in updates:
        if not isinstance(update, dict):
            continue
        message = update.get("message") or update.get("edited_message")
        if not isinstance(message, dict):
            continue
        sender, chat = message.get("from", {}), message.get("chat", {})
        if not isinstance(sender, dict) or not isinstance(chat, dict):
            continue
        chat_id = chat.get("id")
        message_text = str(message.get("text", "")).strip()
        binding_payload = message_text.removeprefix("/start ")
        recipient_matches = (
            hashlib.sha256(binding_payload.encode()).hexdigest() == binding_code_sha256
            if binding_code_sha256
            else str(sender.get("username", "")).casefold() == expected
        )
        if (
            chat.get("type") == "private"
            and sender.get("is_bot") is not True
            and recipient_matches
            and type(chat_id) is int
            and 0 < chat_id < 2**63
            and sender.get("id") == chat_id
        ):
            candidates.add(chat_id)
    if len(candidates) != 1:
        raise SetupError("未找到唯一绑定会话；请向机器人发送开始消息后重试")
    return candidates.pop()


def seal_result(payload: dict, public_key_b64: str) -> str:
    try:
        public_key = base64.b64decode(public_key_b64, validate=True)
        if not 128 <= len(public_key) <= 4096:
            raise ValueError()
        with tempfile.TemporaryDirectory() as directory:
            key_path = Path(directory) / "public.der"
            key_path.write_bytes(public_key)
            encrypted = subprocess.run(
                ["openssl", "pkeyutl", "-encrypt", "-pubin", "-keyform", "DER",
                 "-inkey", str(key_path), "-pkeyopt", "rsa_padding_mode:oaep",
                 "-pkeyopt", "rsa_oaep_md:sha256", "-pkeyopt", "rsa_mgf1_md:sha256"],
                input=json.dumps(payload, separators=(",", ":")).encode(),
                capture_output=True, check=True,
            ).stdout
        return base64.b64encode(encrypted).decode()
    except Exception:
        raise SetupError("一次性公钥加密失败；未输出聊天编号") from None


def main() -> int:
    try:
        token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
        expected = os.environ.get("EXPECTED_USERNAME", "").strip()
        binding_hash = os.environ.get("BINDING_CODE_SHA256", "").strip()
        public_key = os.environ.get("RESULT_PUBLIC_KEY_B64", "").strip()
        if not token or not public_key:
            raise SetupError("缺少机器人密钥或一次性公钥")
        bot = telegram_call(token, "getMe")
        if not isinstance(bot, dict) or bot.get("is_bot") is not True:
            raise SetupError("密钥未对应到有效机器人")
        bot_username = str(bot.get("username", ""))
        if not re.fullmatch(r"[A-Za-z0-9_]{5,32}", bot_username):
            raise SetupError("机器人用户名无效")
        print(f"机器人验证成功：@{bot_username}")
        # 不设置 offset 或 allowed_updates，不确认消费消息，不更改 Webhook。
        webhook = telegram_call(token, "getWebhookInfo")
        if isinstance(webhook, dict) and webhook.get("url"):
            raise SetupError("机器人已有 Webhook 接收消息；不改变原设置，需手动填写聊天编号")
        updates = telegram_call(token, "getUpdates")
        message_rows = [item.get("message") or item.get("edited_message") for item in updates if isinstance(item, dict)] if isinstance(updates, list) else []
        private_rows = [item for item in message_rows if isinstance(item, dict) and isinstance(item.get("chat"), dict) and item["chat"].get("type") == "private"]
        binding_rows = [item for item in private_rows if hashlib.sha256(str(item.get("text", "")).strip().removeprefix("/start ").encode()).hexdigest() == binding_hash] if binding_hash else []
        print("消息检查：" + json.dumps({"updates": len(updates) if isinstance(updates, list) else 0, "private_messages": len(private_rows), "binding_messages": len(binding_rows)}, separators=(",", ":")))
        chat_id = resolve_private_chat(updates, expected, binding_code_sha256=binding_hash)
        result = seal_result({"chat_id": chat_id, "username": expected.removeprefix("@"), "bot_username": bot_username}, public_key)
        print(f"TELEGRAM_SETUP_ENCRYPTED={result}")
        print("指定私聊已匹配；聊天编号仅以一次性公钥加密输出")
        return 0
    except SetupError as error:
        print(f"配置未完成：{error}")
        return 1
    except Exception:
        print("配置未完成：错误详情已隐藏")
        return 1


if __name__ == "__main__":
    sys.exit(main())
