"""Daily work report formatting and Telegram user-account sending (Telethon)."""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from . import atomic_write_json, read_json

TELEGRAM_CONFIG_PATH = Path("data") / "telegram_config.json"
TELEGRAM_SESSION_PATH = Path("data") / "telegram"
REPORT_DRAFT_PATH = Path("data") / "report_draft.json"

DEFAULT_TELEGRAM_CONFIG = {
    "api_id": "",
    "api_hash": "",
    "phone": "",
    "chat_id": "Day Павел",
    "employee_name": "Павел",
    "work_format": "офис",
    "proxy_enabled": False,
    "proxy_type": "mtproto",
    "proxy_host": "",
    "proxy_port": "",
    "proxy_secret": "",
    "proxy_user": "",
    "proxy_pass": "",
}


@dataclass
class DailyReport:
    date: str
    employee: str
    work_format: str
    start_time: str
    end_time: str
    tasks: list[str] = field(default_factory=list)


def load_telegram_config() -> dict[str, Any]:
    data = read_json(TELEGRAM_CONFIG_PATH, default={})
    if not isinstance(data, dict):
        data = {}
    merged = dict(DEFAULT_TELEGRAM_CONFIG)
    merged.update({key: data[key] for key in DEFAULT_TELEGRAM_CONFIG if key in data})
    return merged


def save_telegram_config(payload: dict[str, Any]) -> None:
    TELEGRAM_CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    current = load_telegram_config()
    for key, value in payload.items():
        if key in DEFAULT_TELEGRAM_CONFIG:
            current[key] = value
    atomic_write_json(TELEGRAM_CONFIG_PATH, current)


def load_report_draft() -> dict[str, Any]:
    data = read_json(REPORT_DRAFT_PATH, default={})
    return data if isinstance(data, dict) else {}


def save_report_draft(payload: dict[str, Any]) -> None:
    REPORT_DRAFT_PATH.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(REPORT_DRAFT_PATH, payload)


def session_exists() -> bool:
    return TELEGRAM_SESSION_PATH.with_suffix(".session").exists()


def _ru_plural(n: int, one: str, few: str, many: str) -> str:
    n_abs = abs(n) % 100
    n1 = n_abs % 10
    if 11 <= n_abs <= 14:
        return many
    if n1 == 1:
        return one
    if 2 <= n1 <= 4:
        return few
    return many


def parse_hhmm(value: str) -> tuple[int, int] | None:
    text = (value or "").strip()
    match = re.fullmatch(r"(\d{1,2}):(\d{2})", text)
    if not match:
        return None
    hour, minute = int(match.group(1)), int(match.group(2))
    if hour > 23 or minute > 59:
        return None
    return hour, minute


def format_worked_duration(start_time: str, end_time: str) -> str:
    start = parse_hhmm(start_time)
    end = parse_hhmm(end_time)
    if start is None or end is None:
        return "—"
    start_m = start[0] * 60 + start[1]
    end_m = end[0] * 60 + end[1]
    if end_m < start_m:
        end_m += 24 * 60
    total = end_m - start_m
    hours, minutes = divmod(total, 60)
    parts: list[str] = []
    if hours:
        parts.append(f"{hours} {_ru_plural(hours, 'час', 'часа', 'часов')}")
    if minutes:
        parts.append(f"{minutes} {_ru_plural(minutes, 'минута', 'минуты', 'минут')}")
    if not parts:
        return "0 часов"
    return " ".join(parts)


def format_daily_report(report: DailyReport) -> str:
    tasks = [str(item).strip() for item in report.tasks if str(item).strip()]
    if tasks:
        task_block = "\n".join(f"{index}. {text}" for index, text in enumerate(tasks, 1))
    else:
        task_block = "1. —"

    worked = format_worked_duration(report.start_time, report.end_time)
    work_format = (report.work_format or "офис").strip()
    return (
        "📅 ЕЖЕДНЕВНЫЙ ОТЧЁТ\n"
        f"Дата: {report.date}\n"
        "\n"
        f"👤 Сотрудник: {report.employee}\n"
        f"🏢 Формат работы: {work_format}\n"
        f"⏰ Период работы: {report.start_time}-{report.end_time}\n"
        f"⌛️ Фактически отработано: {worked}\n"
        "\n"
        "✅ ДВИЖЕНИЕ ПО ЗАДАЧАМ:\n"
        f"{task_block}"
    )


def default_work_times(*, now: datetime | None = None) -> tuple[str, str]:
    stamp = now or datetime.now()
    start = stamp.strftime("%H:%M")
    end_dt = stamp + timedelta(hours=8)
    return start, end_dt.strftime("%H:%M")


def _require_telethon() -> None:
    try:
        from telethon import TelegramClient  # noqa: F401
    except ImportError as error:
        raise RuntimeError(
            "Не установлен пакет telethon.\n\n"
            "Выполните в папке программы:\n"
            "pip install telethon"
        ) from error


def _friendly_telegram_error(error: BaseException) -> str:
    text = str(error or "")
    lower = text.lower()
    if "connection to telegram failed" in lower or ("failed" in lower and "time" in lower):
        return (
            "Не удалось подключиться к серверам Telegram.\n\n"
            "У вас MTProto-прокси (ссылка t.me/proxy?…).\n"
            "В Настройки → Telegram:\n"
            "1) Включите «Использовать прокси»\n"
            "2) Тип = mtproto\n"
            "3) Вставьте ссылку кнопкой «Из ссылки t.me/proxy»\n"
            "4) Убедитесь, что локальный прокси 127.0.0.1:1443 запущен\n"
            "   (тот же, что использует Telegram Desktop)\n\n"
            f"Техническая ошибка: {text}"
        )
    return text


def parse_telegram_proxy_link(value: str) -> dict[str, str]:
    """Parse https://t.me/proxy?server=…&port=…&secret=… into config fields."""
    from urllib.parse import parse_qs, unquote, urlparse

    text = (value or "").strip()
    if not text:
        raise RuntimeError("Пустая ссылка прокси.")
    if "://" not in text and "server=" in text:
        text = "https://t.me/proxy?" + text.lstrip("?")
    parsed = urlparse(text)
    query = parse_qs(parsed.query)
    server = (query.get("server") or [""])[0].strip()
    port = (query.get("port") or [""])[0].strip()
    secret = unquote((query.get("secret") or [""])[0].strip())
    if not server or not port or not secret:
        raise RuntimeError(
            "Не удалось разобрать ссылку.\n"
            "Нужен формат: https://t.me/proxy?server=…&port=…&secret=…"
        )
    return {
        "proxy_type": "mtproto",
        "proxy_host": server,
        "proxy_port": port,
        "proxy_secret": secret,
    }


def apply_telegram_proxy_link(value: str) -> dict[str, Any]:
    parsed = parse_telegram_proxy_link(value)
    payload = {
        "proxy_enabled": True,
        "proxy_type": "mtproto",
        "proxy_host": parsed["proxy_host"],
        "proxy_port": parsed["proxy_port"],
        "proxy_secret": parsed["proxy_secret"],
        "proxy_user": "",
        "proxy_pass": "",
    }
    save_telegram_config(payload)
    return load_telegram_config()


def _proxy_bundle(cfg: dict[str, Any]) -> tuple[Any, Any]:
    """Return (connection_class_or_None, proxy_arg_or_None)."""
    if not bool(cfg.get("proxy_enabled")):
        return None, None
    host = str(cfg.get("proxy_host") or "").strip()
    port_raw = str(cfg.get("proxy_port") or "").strip()
    if not host or not port_raw:
        return None, None
    try:
        port = int(port_raw)
    except ValueError as error:
        raise RuntimeError("Порт прокси должен быть числом.") from error

    proxy_type = str(cfg.get("proxy_type") or "socks5").strip().lower()
    if proxy_type in {"mtproto", "mtproxy", "mtp"}:
        secret = str(cfg.get("proxy_secret") or "").strip()
        if not secret:
            raise RuntimeError("Для MTProto-прокси нужен secret (из ссылки t.me/proxy).")
        from telethon.network.connection import (
            ConnectionTcpMTProxyIntermediate,
            ConnectionTcpMTProxyRandomizedIntermediate,
        )

        secret_l = secret.lower()
        if secret_l.startswith("dd"):
            connection = ConnectionTcpMTProxyRandomizedIntermediate
        elif secret_l.startswith("ee"):
            # ee = fake TLS; Telethon support is limited — try randomized intermediate path
            connection = ConnectionTcpMTProxyRandomizedIntermediate
        else:
            connection = ConnectionTcpMTProxyIntermediate
        return connection, (host, port, secret)

    try:
        import socks
    except ImportError as error:
        raise RuntimeError(
            "Для SOCKS/HTTP прокси нужен пакет PySocks.\n\n"
            "Выполните:\npip install PySocks"
        ) from error
    kind = {
        "socks5": socks.SOCKS5,
        "socks4": socks.SOCKS4,
        "http": socks.HTTP,
    }.get(proxy_type, socks.SOCKS5)
    user = str(cfg.get("proxy_user") or "").strip() or None
    password = str(cfg.get("proxy_pass") or "").strip() or None
    return None, (kind, host, port, True, user, password)


def _client_from_config(config: dict[str, Any] | None = None):
    _require_telethon()
    from telethon import TelegramClient
    from telethon.network import ConnectionTcpFull

    cfg = config or load_telegram_config()
    api_id = str(cfg.get("api_id") or "").strip()
    api_hash = str(cfg.get("api_hash") or "").strip()
    if not api_id or not api_hash:
        raise RuntimeError("Укажите api_id и api_hash в Настройки → Telegram.")
    try:
        api_id_int = int(api_id)
    except ValueError as error:
        raise RuntimeError("api_id должен быть числом.") from error
    TELEGRAM_SESSION_PATH.parent.mkdir(parents=True, exist_ok=True)
    connection_cls, proxy = _proxy_bundle(cfg)
    kwargs: dict[str, Any] = {
        "connection_retries": 8,
        "retry_delay": 2,
        "timeout": 20,
        "request_retries": 5,
        "auto_reconnect": True,
        "flood_sleep_threshold": 60,
    }
    if connection_cls is not None:
        return TelegramClient(
            str(TELEGRAM_SESSION_PATH),
            api_id_int,
            api_hash,
            connection=connection_cls,
            proxy=proxy,
            **kwargs,
        )
    return TelegramClient(
        str(TELEGRAM_SESSION_PATH),
        api_id_int,
        api_hash,
        connection=ConnectionTcpFull,
        proxy=proxy,
        **kwargs,
    )


async def _connect(client) -> None:
    try:
        await client.connect()
    except Exception as error:
        raise RuntimeError(_friendly_telegram_error(error)) from error


async def _login_async(phone: str, code_callback, password_callback) -> str:
    from telethon.errors import SessionPasswordNeededError

    config = load_telegram_config()
    client = _client_from_config(config)
    await _connect(client)
    try:
        if await client.is_user_authorized():
            me = await client.get_me()
            name = " ".join(part for part in (me.first_name, me.last_name) if part) or (me.username or "OK")
            return f"Уже авторизован: {name}"
        phone_value = (phone or config.get("phone") or "").strip()
        if not phone_value:
            raise RuntimeError("Укажите номер телефона Telegram.")
        await client.send_code_request(phone_value)
        code = code_callback()
        if not code:
            raise RuntimeError("Код не введён.")
        try:
            await client.sign_in(phone_value, code.strip())
        except SessionPasswordNeededError:
            password = password_callback()
            if not password:
                raise RuntimeError("Нужен пароль двухфакторной защиты Telegram.")
            await client.sign_in(password=password.strip())
        me = await client.get_me()
        name = " ".join(part for part in (me.first_name, me.last_name) if part) or (me.username or "OK")
        return f"Вход выполнен: {name}"
    except RuntimeError:
        raise
    except Exception as error:
        raise RuntimeError(_friendly_telegram_error(error)) from error
    finally:
        await client.disconnect()


def login_telegram_account(*, code_callback, password_callback) -> str:
    config = load_telegram_config()
    phone = str(config.get("phone") or "").strip()
    return asyncio.run(_login_async(phone, code_callback, password_callback))


async def _list_dialogs_async(query: str = "", *, limit: int = 80) -> list[dict[str, Any]]:
    client = _client_from_config()
    await _connect(client)
    try:
        if not await client.is_user_authorized():
            raise RuntimeError("Сначала войдите в Telegram в Настройки → Telegram.")
        needle = (query or "").strip().casefold()
        found: list[dict[str, Any]] = []
        async for dialog in client.iter_dialogs(limit=max(20, limit)):
            title = str(dialog.name or "").strip()
            if not title:
                continue
            if needle and needle not in title.casefold():
                continue
            found.append(
                {
                    "id": str(dialog.id),
                    "title": title,
                    "is_group": bool(dialog.is_group or dialog.is_channel),
                }
            )
            if len(found) >= limit:
                break
        return found
    finally:
        await client.disconnect()


def list_telegram_dialogs(query: str = "", *, limit: int = 80) -> list[dict[str, Any]]:
    try:
        return asyncio.run(_list_dialogs_async(query, limit=limit))
    except Exception as error:
        raise RuntimeError(_friendly_telegram_error(error)) from error


def resolve_telegram_chat(title: str = "Day Павел") -> dict[str, Any]:
    """Find a dialog by title (exact preferred) and save its id to config."""
    query = (title or "").strip() or "Day Павел"
    matches = list_telegram_dialogs(query, limit=50)
    if not matches:
        raise RuntimeError(
            f"Чат «{query}» не найден среди ваших диалогов.\n"
            "Откройте группу в Telegram Desktop и повторите поиск."
        )
    exact = [item for item in matches if item["title"].casefold() == query.casefold()]
    chosen = exact[0] if exact else matches[0]
    save_telegram_config({"chat_id": str(chosen["id"])})
    return chosen


async def _send_async(text: str, chat_id: str | None = None) -> str:
    config = load_telegram_config()
    target = (chat_id if chat_id is not None else str(config.get("chat_id") or "")).strip()
    if not target:
        raise RuntimeError(
            "Не выбран чат для отчёта.\n"
            "В Настройки → Telegram нажмите «Найти Day Павел» "
            "или укажите ID группы."
        )
    client = _client_from_config(config)
    await _connect(client)
    try:
        if not await client.is_user_authorized():
            raise RuntimeError("Сначала войдите в Telegram в Настройки → Telegram.")
        # Numeric id, @username, or resolve by title among dialogs
        if re.fullmatch(r"-?\d+", target):
            entity: Any = int(target)
        elif target.startswith("@"):
            entity = target
        else:
            needle = target.casefold()
            entity = None
            async for dialog in client.iter_dialogs(limit=120):
                name = str(dialog.name or "")
                if name.casefold() == needle or needle in name.casefold():
                    entity = dialog.id
                    save_telegram_config({"chat_id": str(dialog.id)})
                    break
            if entity is None:
                raise RuntimeError(f"Не найден чат «{target}». Откройте его в Telegram и повторите.")
        await client.send_message(entity, text)
        return "Отчёт отправлен в Telegram"
    except RuntimeError:
        raise
    except Exception as error:
        raise RuntimeError(_friendly_telegram_error(error)) from error
    finally:
        await client.disconnect()


def send_report_message(text: str, *, chat_id: str | None = None) -> str:
    return asyncio.run(_send_async(text, chat_id=chat_id))


async def _status_async() -> str:
    if not session_exists():
        return "Сессия не найдена — нужен вход"
    client = _client_from_config()
    await _connect(client)
    try:
        if not await client.is_user_authorized():
            return "Сессия есть, но вход не завершён"
        me = await client.get_me()
        name = " ".join(part for part in (me.first_name, me.last_name) if part) or (me.username or "аккаунт")
        return f"Авторизован: {name}"
    finally:
        await client.disconnect()


def telegram_auth_status() -> str:
    try:
        return asyncio.run(_status_async())
    except Exception as error:
        return _friendly_telegram_error(error)
