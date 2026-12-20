"""Telegram fault-report delivery for the SE-3 diagnostic console.

Design notes
------------
* stdlib only (``urllib``) — no ``requests``, no external dependency.
* Long polling (``getUpdates``) only: no webhook, no inbound port.
* Delivery triggered by the alert hook is **queued**: device ingestion never
  waits on Telegram.  Manual sends (the HTTP routes) are synchronous so the
  caller can receive Telegram's error text and an accurate ``sent`` count.
* Network calls are never made while the service lock is held, so the polling
  thread, a slow send and an API request cannot block each other.
* Every queued item carries the "generation" of the token it was produced for.
  Changing or clearing the token bumps the generation and drains the queue, so
  a report written for the old bot can never leak to the new one.
"""

from __future__ import annotations

import html
import json
import os
import queue
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

DEFAULT_API_BASE = "https://api.telegram.org"
BIND_CODE_TTL_SECONDS = 600
# Uppercase alphanumerics without the ambiguous 0/O/1/I/L characters.
BIND_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"

POLL_LONG_TIMEOUT = 10  # seconds passed to getUpdates
POLL_HTTP_TIMEOUT = 20.0
SEND_TIMEOUT = 15.0
SHORT_TIMEOUT = 10.0
IDLE_POLL_PAUSE = 0.25

SEVERITY_LABEL = {"critical": "CRITICAL", "major": "MAJOR", "minor": "MINOR"}


class TelegramError(Exception):
    """A Bot API failure with a human-readable message."""

    def __init__(self, message, retry_after=None, code=None):
        super().__init__(message)
        self.message = str(message)
        self.retry_after = retry_after
        self.code = code


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------


def utc_now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def mask_token(token):
    """``123456:AAH...OKEN`` -> ``123456:…OKEN`` (never returns the secret)."""
    if not token:
        return ""
    token = str(token)
    if ":" in token:
        head, _, secret = token.partition(":")
        tail = secret[-4:] if len(secret) > 4 else ""
        return "%s:…%s" % (head, tail) if head else "…%s" % tail
    tail = token[-4:] if len(token) > 4 else ""
    return "…%s" % tail


def _scrub(text, token):
    """Remove any literal or URL-quoted token from an error message."""
    text = str(text)
    if not token:
        return text
    for secret in (token, urllib.parse.quote(token, safe=""),
                   urllib.parse.quote(token, safe=":")):
        if secret:
            text = text.replace(secret, mask_token(token))
    return text


def _valid_token(token):
    """Reject tokens that would break out of the Bot API URL path."""
    if not isinstance(token, str) or not token:
        return False
    for ch in token:
        if not (0x21 <= ord(ch) <= 0x7E) or ch in "/?#%\\":
            return False
    return True


def parse_chat_id(value):
    """Accept a JSON number or a numeric string; return int or ``None``."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str):
        text = value.strip()
        if text.lstrip("-").isdigit() and text not in ("-", ""):
            try:
                return int(text)
            except ValueError:
                return None
    return None


def _display_name(chat_obj):
    title = chat_obj.get("title")
    if title:
        return str(title)
    parts = [chat_obj.get("first_name"), chat_obj.get("last_name")]
    name = " ".join(p for p in parts if p)
    if name:
        return name
    return str(chat_obj.get("id", "chat"))


# ---------------------------------------------------------------------------
# service
# ---------------------------------------------------------------------------


class TelegramService:
    """Owns the token, the bound chats, the polling thread and the send queue."""

    def __init__(self, store, config_path=None):
        self.store = store
        self._lock = threading.RLock()

        self._api_base = (
            os.environ.get("TELEGRAM_API_BASE") or DEFAULT_API_BASE
        ).rstrip("/")
        self._console_url = (os.environ.get("CONSOLE_URL") or "").strip()

        if config_path is None:
            config_path = os.environ.get("TELEGRAM_CONFIG") or (
                Path(__file__).resolve().parent.parent / "data" / "telegram.json"
            )
        self._config_path = Path(config_path)

        self._token = ""
        self._bot_username = ""
        self._enabled = True
        self._chats = []  # [{"chat_id", "title", "username", "bound_at"}]
        self._bind_code = None  # {"code", "deep_link", "expires_at"}
        self._offset = 0
        self._last_ok_at = None
        self._last_error = None
        self._delivery_error = None

        # Monotonic token generation: guards queued work against token changes.
        self._generation = 0

        self._shutdown = threading.Event()
        self._poll_stop = threading.Event()
        self._poll_thread = None
        self._poll_generation = -1
        self._sender_thread = None
        self._queue = queue.Queue()

        self._load()
        self._register_hook()
        self._start_sender()
        if self._token and self._enabled:
            self._start_polling()

    # -- lifecycle ---------------------------------------------------------

    def _register_hook(self):
        hook = getattr(self.store, "register_alert_hook", None)
        if callable(hook):
            try:
                hook(self._on_alert)
            except Exception:
                pass

    def _start_sender(self):
        if self._sender_thread and self._sender_thread.is_alive():
            return
        self._shutdown.clear()
        self._sender_thread = threading.Thread(
            target=self._send_loop, name="telegram-sender", daemon=True
        )
        self._sender_thread.start()

    def _start_polling(self):
        self._stop_polling()
        self._poll_stop.clear()
        with self._lock:
            generation = self._generation
        self._poll_thread = threading.Thread(
            target=self._poll_loop,
            args=(generation,),
            name="telegram-poll",
            daemon=True,
        )
        self._poll_generation = generation
        self._poll_thread.start()

    def _stop_polling(self):
        thread = self._poll_thread
        self._poll_stop.set()
        if thread and thread.is_alive():
            thread.join(timeout=3.0)
        self._poll_thread = None
        self._poll_generation = -1

    def stop(self):
        """Stop every thread but keep the stored configuration."""
        self._stop_polling()
        with self._lock:
            self._shutdown.set()
            self._queue.put(None)
            thread = self._sender_thread
            self._sender_thread = None
        if thread and thread.is_alive():
            thread.join(timeout=3.0)

    # -- persistence -------------------------------------------------------

    def _load(self):
        try:
            raw = json.loads(self._config_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(raw, dict):
            return
        token = raw.get("token") or ""
        self._token = str(token) if isinstance(token, str) else ""
        username = raw.get("bot_username") or ""
        self._bot_username = str(username) if isinstance(username, str) else ""
        self._enabled = bool(raw.get("enabled", True))
        chats = raw.get("chats")
        if isinstance(chats, list):
            cleaned = []
            for item in chats:
                if not isinstance(item, dict):
                    continue
                chat_id = parse_chat_id(item.get("chat_id"))
                if chat_id is None:
                    continue
                cleaned.append(
                    {
                        "chat_id": chat_id,
                        "title": str(item.get("title") or chat_id),
                        "username": str(item.get("username") or ""),
                        "bound_at": str(item.get("bound_at") or utc_now_iso()),
                    }
                )
            self._chats = cleaned
        try:
            self._offset = int(raw.get("offset") or 0)
        except (TypeError, ValueError):
            self._offset = 0
        bind = raw.get("bind_code")
        if isinstance(bind, dict) and bind.get("code"):
            try:
                expires_epoch = float(bind.get("expires_epoch") or 0)
            except (TypeError, ValueError):
                expires_epoch = 0.0
            if expires_epoch > time.time():
                self._bind_code = {
                    "code": str(bind.get("code")),
                    "deep_link": str(bind.get("deep_link") or ""),
                    "expires_at": str(bind.get("expires_at") or ""),
                }

    def _save(self):
        data = {
            "token": self._token,
            "bot_username": self._bot_username,
            "enabled": self._enabled,
            "chats": [dict(c) for c in self._chats],
            "offset": self._offset,
            "bind_code": None,
        }
        bind = self._bind_code
        if bind:
            expires_at = bind.get("expires_at") or ""
            try:
                epoch = datetime.fromisoformat(expires_at).timestamp()
            except (TypeError, ValueError):
                epoch = time.time() + BIND_CODE_TTL_SECONDS
            if epoch > time.time():
                data["bind_code"] = {
                    "code": bind.get("code"),
                    "deep_link": bind.get("deep_link"),
                    "expires_at": expires_at,
                    "expires_epoch": epoch,
                }
        try:
            self._config_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._config_path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
            try:
                os.chmod(tmp, 0o600)
            except OSError:
                pass
            os.replace(tmp, self._config_path)
            try:
                os.chmod(self._config_path, 0o600)
            except OSError:
                pass
        except OSError:
            pass

    # -- store helpers -----------------------------------------------------

    def _event(self, message, kind="telegram"):
        add_event = getattr(self.store, "add_event", None)
        if callable(add_event):
            try:
                add_event(kind, message)
            except Exception:
                pass

    def _publish(self):
        bus = getattr(self.store, "bus", None)
        publish = getattr(bus, "publish", None)
        if callable(publish):
            try:
                publish("state", {"reason": "telegram"})
            except Exception:
                pass

    def _set_error(self, message):
        with self._lock:
            self._last_error = str(message) or "Telegram error"

    def _clear_error(self):
        with self._lock:
            self._last_error = None

    # -- HTTP --------------------------------------------------------------

    def _raw_call(self, token, method, payload, timeout, use_proxy=True):
        url = "%s/bot%s/%s" % (self._api_base, token, method)
        body = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            url,
            data=body,
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
                "User-Agent": "se3-console/0.2",
            },
            method="POST",
        )
        if use_proxy:
            opener = urllib.request.build_opener()
        else:
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(request, timeout=timeout) as response:
            raw = response.read()
        try:
            return json.loads(raw.decode("utf-8", "replace"))
        except ValueError:
            raise TelegramError("Telegram returned an unreadable response")

    def _call(self, token, method, payload, timeout=SHORT_TIMEOUT):
        if not token:
            raise TelegramError("Telegram is not configured")
        if not _valid_token(token):
            raise TelegramError("Bot token contains invalid characters")
        try:
            result = self._raw_call(token, method, payload, timeout)
        except urllib.error.HTTPError as exc:
            body = b""
            try:
                body = exc.read()
            except Exception:
                pass
            finally:
                exc.close()
            parsed = None
            if body:
                try:
                    parsed = json.loads(body.decode("utf-8", "replace"))
                except ValueError:
                    parsed = None
            if isinstance(parsed, dict):
                message = _scrub(
                    parsed.get("description") or "Telegram error %s" % exc.code,
                    token,
                )
                retry_after = None
                params = parsed.get("parameters")
                if isinstance(params, dict):
                    retry_after = params.get("retry_after")
                raise TelegramError(message, retry_after=retry_after, code=exc.code)
            raise TelegramError(
                "Telegram returned HTTP %s" % exc.code, code=exc.code
            )
        except TelegramError:
            raise
        except (urllib.error.URLError, OSError, TimeoutError) as exc:
            reason = getattr(exc, "reason", exc)
            if urllib.request.getproxies():
                try:
                    result = self._raw_call(
                        token, method, payload, timeout, use_proxy=False
                    )
                except urllib.error.HTTPError as inner:
                    inner.close()
                    raise TelegramError(
                        "Telegram HTTP %s (proxy retry)" % inner.code
                    )
                except (urllib.error.URLError, OSError, TimeoutError) as inner:
                    raise TelegramError(
                        "Cannot reach Telegram: %s" % getattr(inner, "reason", inner)
                    )
            else:
                raise TelegramError("Cannot reach Telegram: %s" % reason)
        if not isinstance(result, dict) or not result.get("ok", False):
            if isinstance(result, dict):
                message = _scrub(
                    result.get("description") or "Telegram rejected the request",
                    token,
                )
                params = result.get("parameters")
                retry_after = params.get("retry_after") if isinstance(params, dict) else None
                raise TelegramError(message, retry_after=retry_after, code=result.get("error_code"))
            raise TelegramError("Telegram rejected the request")
        return result

    def _send_message(self, token, chat_id, text, parse_mode=None):
        error = None
        try:
            return self._deliver(token, chat_id, text, parse_mode)
        except TelegramError as exc:
            error = exc.message
            raise
        finally:
            with self._lock:
                if token == self._token:
                    self._delivery_error = error

    def _deliver(self, token, chat_id, text, parse_mode=None):
        payload = {
            "chat_id": chat_id,
            "text": text,
            "disable_web_page_preview": True,
        }
        if parse_mode:
            payload["parse_mode"] = parse_mode
        try:
            self._call(token, "sendMessage", payload, timeout=SEND_TIMEOUT)
            return True
        except TelegramError as exc:
            if exc.code == 429 and exc.retry_after:
                try:
                    delay = float(exc.retry_after)
                except (TypeError, ValueError):
                    delay = 1.0
                if self._shutdown.wait(max(delay, 0)) or token != self._token:
                    raise TelegramError("Delivery cancelled")
                self._call(token, "sendMessage", payload, timeout=SEND_TIMEOUT)
                return True
            raise

    # -- polling -----------------------------------------------------------

    def _poll_loop(self, generation):
        while not (self._shutdown.is_set() or self._poll_stop.is_set()):
            with self._lock:
                token = self._token
                enabled = self._enabled
                offset = self._offset
            if not token or not enabled:
                if self._poll_stop.wait(0.5):
                    return
                continue
            if generation != self._generation:
                return
            payload = {
                "offset": offset or 0,
                "timeout": POLL_LONG_TIMEOUT,
                "allowed_updates": ["message"],
            }
            try:
                result = self._call(
                    token, "getUpdates", payload, timeout=POLL_HTTP_TIMEOUT
                )
            except TelegramError as exc:
                if self._shutdown.is_set() or self._poll_stop.is_set():
                    return
                if generation != self._generation:
                    return
                with self._lock:
                    if self._token != token or not self._enabled:
                        return
                self._set_error(exc.message)
                self._event("Telegram polling failed: %s" % exc.message)
                self._publish()
                if self._poll_stop.wait(1.0):
                    return
                continue

            with self._lock:
                if (
                    generation != self._generation
                    or self._token != token
                    or not self._enabled
                ):
                    return
                self._last_ok_at = utc_now_iso()
                self._last_error = None

            updates = result.get("result") or []
            if not isinstance(updates, list):
                updates = []
            for update in updates:
                if (
                    generation != self._generation
                    or self._poll_stop.is_set()
                    or self._shutdown.is_set()
                ):
                    return
                if not isinstance(update, dict):
                    continue
                try:
                    self._handle_update(update)
                except Exception:
                    # Never let a malformed update kill the poller.
                    pass
            if not updates:
                if self._poll_stop.wait(IDLE_POLL_PAUSE):
                    return

    def _handle_update(self, update):
        update_id = update.get("update_id")
        if isinstance(update_id, int):
            with self._lock:
                if update_id < self._offset:
                    return
                self._offset = update_id + 1
                self._save()

        message = update.get("message")
        if not isinstance(message, dict):
            return
        chat = message.get("chat")
        if not isinstance(chat, dict):
            return
        chat_id = parse_chat_id(chat.get("id"))
        if chat_id is None:
            return
        text = message.get("text")
        if not isinstance(text, str):
            return
        text = text.strip()
        if not text.startswith("/"):
            return

        head, _, argument = text.partition(" ")
        command = head.split("@", 1)[0].lower()
        argument = argument.strip()

        if command == "/start":
            if argument:
                self._bind_with_code(chat, chat_id, argument)
            else:
                self._reply(
                    chat_id,
                    "SE-3 diagnostic console bot @%s.\n"
                    "Your chat id is %s.\n"
                    "Send /bind <code> with the code from the console "
                    "Telegram panel to receive fault reports.\n"
                    "/help lists all commands."
                    % (self._bot_username or "unknown", chat_id),
                )
        elif command == "/bind":
            if not argument:
                self._reply(chat_id, "Usage: /bind <code> (6 characters from the console).")
            else:
                self._bind_with_code(chat, chat_id, argument)
        elif command == "/unbind":
            if self._remove_chat(chat_id):
                self._reply(chat_id, "This chat is no longer bound. You will not receive fault reports.")
                self._event("Telegram chat %s unbound via /unbind" % chat_id)
                self._publish()
            else:
                self._reply(chat_id, "This chat is not bound.")
        elif command == "/status":
            if not self._is_bound(chat_id):
                self._reply(
                    chat_id,
                    "This chat is not bound. Send /bind <code> with the code from the console.",
                )
                return
            status = self.status()
            self._reply(
                chat_id,
                "Bot: @%s\nConfigured: %s\nPolling: %s\nBound chats: %d\nLast poll: %s\nLast error: %s"
                % (
                    status["bot_username"] or "unknown",
                    "yes" if status["configured"] else "no",
                    "yes" if status["polling"] else "no",
                    len(status["chats"]),
                    status["last_ok_at"] or "never",
                    status["last_error"] or "none",
                ),
            )
        elif command == "/test":
            try:
                self._send_message(
                    self._token,
                    chat_id,
                    "Test message from the SE-3 diagnostic console. Delivery works.",
                )
            except TelegramError as exc:
                self._event("Telegram test message failed: %s" % exc.message)
        elif command == "/help":
            self._reply(
                chat_id,
                "Commands:\n"
                "/bind <code> - bind this chat with a code from the console\n"
                "/unbind - stop receiving reports here\n"
                "/status - show bot and binding state\n"
                "/test - send yourself a test message\n"
                "/help - this list",
            )
        else:
            self._reply(chat_id, "Unknown command. Send /help for the command list.")

    def _bind_with_code(self, chat, chat_id, code):
        code = (code or "").strip().upper()
        with self._lock:
            pending = self._bind_code
        if not pending or not pending.get("code"):
            self._reply(chat_id, "Invalid or expired code")
            return False
        if code != pending.get("code"):
            self._reply(chat_id, "Invalid or expired code")
            return False
        try:
            expires = datetime.fromisoformat(pending.get("expires_at") or "")
        except (TypeError, ValueError):
            expires = None
        if expires is None or expires <= datetime.now(timezone.utc):
            with self._lock:
                self._bind_code = None
                self._save()
            self._reply(chat_id, "Invalid or expired code")
            self._publish()
            return False

        entry = {
            "chat_id": chat_id,
            "title": _display_name(chat),
            "username": str(chat.get("username") or ""),
            "bound_at": utc_now_iso(),
        }
        with self._lock:
            self._bind_code = None
            self._chats = [c for c in self._chats if c["chat_id"] != chat_id]
            self._chats.append(entry)
            self._save()
        self._event("Telegram chat %s bound (%s)" % (chat_id, entry["title"]))
        self._publish()
        self._reply(
            chat_id,
            "This chat is now bound. Fault reports for the SE-3 chargers will arrive here.",
        )
        return True

    def _reply(self, chat_id, text):
        with self._lock:
            token = self._token
        if not token:
            return
        try:
            self._send_message(token, chat_id, text)
        except TelegramError as exc:
            self._set_error(exc.message)
            self._event("Telegram reply failed: %s" % exc.message)
            self._publish()

    # -- chats -------------------------------------------------------------

    def _is_bound(self, chat_id):
        with self._lock:
            return any(c["chat_id"] == chat_id for c in self._chats)

    def _remove_chat(self, chat_id):
        with self._lock:
            before = len(self._chats)
            self._chats = [c for c in self._chats if c["chat_id"] != chat_id]
            removed = len(self._chats) != before
            if removed:
                self._save()
        return removed

    def add_chat(self, raw_chat_id):
        """Validate with ``getChat`` then bind. Raises ``TelegramError``."""
        chat_id = parse_chat_id(raw_chat_id)
        if chat_id is None:
            raise TelegramError("chat_id must be a number")
        with self._lock:
            token = self._token
        if not token:
            raise TelegramError("Telegram is not configured")
        result = self._call(token, "getChat", {"chat_id": chat_id}, timeout=SHORT_TIMEOUT)
        info = result.get("result") or {}
        if not isinstance(info, dict):
            info = {}
        entry = {
            "chat_id": chat_id,
            "title": _display_name(info) if info else str(chat_id),
            "username": str(info.get("username") or ""),
            "bound_at": utc_now_iso(),
        }
        with self._lock:
            if self._token != token:
                raise TelegramError("Telegram token changed while binding")
            self._chats = [c for c in self._chats if c["chat_id"] != chat_id]
            self._chats.append(entry)
            self._save()
        self._event("Telegram chat %s bound manually (%s)" % (chat_id, entry["title"]))
        self._publish()
        return entry

    def remove_chat(self, chat_id):
        chat_id = parse_chat_id(chat_id)
        if chat_id is None:
            return False
        removed = self._remove_chat(chat_id)
        if removed:
            self._event("Telegram chat %s unbound" % chat_id)
            self._publish()
        return removed

    # -- configuration -----------------------------------------------------

    def set_config(self, bot_token, enabled=None):
        """Validate the token with ``getMe`` and restart polling.

        Raises ``TelegramError`` on an empty or rejected token; nothing is
        persisted in that case.
        """
        token = (bot_token or "").strip()
        if not token:
            raise TelegramError("Bot token is required")
        result = self._call(token, "getMe", {}, timeout=SHORT_TIMEOUT)
        info = result.get("result") or {}
        username = str(info.get("username") or "") if isinstance(info, dict) else ""

        with self._lock:
            changed = token != self._token
            if changed:
                self._generation += 1
                self._delivery_error = self._last_ok_at = None
                self._chats = []
                self._bind_code = None
                self._offset = 0
                self._drain_queue()
            self._token = token
            self._bot_username = username
            self._enabled = True if enabled is None else bool(enabled)
            self._last_error = None
            self._save()
        self._event(
            "Telegram bot connected as @%s%s"
            % (username or "unknown", " (token changed)" if changed else "")
        )
        if self._enabled:
            self._start_polling()
        else:
            self._stop_polling()
        self._publish()
        return self.status()

    def disconnect(self):
        """Forget the token, the chats and any pending bind code; stop polling."""
        self._stop_polling()
        with self._lock:
            self._generation += 1
            self._drain_queue()
            self._token = ""
            self._bot_username = ""
            self._chats = []
            self._bind_code = None
            self._offset = 0
            self._last_error = None
            self._last_ok_at = None
            self._delivery_error = None
            self._save()
        self._event("Telegram bot disconnected")
        self._publish()
        return self.status()

    def _drain_queue(self):
        """Drop queued sends and mark them done so ``join`` never hangs."""
        while True:
            try:
                item = self._queue.get_nowait()
            except queue.Empty:
                return
            try:
                if item is not None:
                    pass
            finally:
                self._queue.task_done()

    # -- bind codes --------------------------------------------------------

    def create_bind_code(self):
        with self._lock:
            token = self._token
            username = self._bot_username
            if not token:
                raise TelegramError("Telegram is not configured")
            code = "".join(secrets.choice(BIND_ALPHABET) for _ in range(6))
            expires = datetime.now(timezone.utc) + timedelta(
                seconds=BIND_CODE_TTL_SECONDS
            )
            deep_link = "https://t.me/%s?start=%s" % (
                username or "bot",
                urllib.parse.quote(code),
            )
            self._bind_code = {
                "code": code,
                "deep_link": deep_link,
                "expires_at": expires.isoformat(timespec="seconds"),
            }
            self._save()
            payload = dict(self._bind_code)
        self._event("Telegram bind code generated")
        self._publish()
        return payload

    def clear_bind_code(self):
        with self._lock:
            had = self._bind_code is not None
            self._bind_code = None
            if had:
                self._save()
        if had:
            self._publish()
        return had

    # -- status ------------------------------------------------------------

    def status(self):
        with self._lock:
            configured = bool(self._token)
            bind = dict(self._bind_code) if self._bind_code else None
            if bind:
                try:
                    expires = datetime.fromisoformat(bind.get("expires_at") or "")
                except (TypeError, ValueError):
                    expires = None
                if expires is not None and expires <= datetime.now(timezone.utc):
                    bind = None
            thread = self._poll_thread
            listener_running = bool(thread and thread.is_alive())
            polling = bool(
                configured
                and self._enabled
                and not self._last_error
                and not self._delivery_error
                and listener_running
                and self._poll_generation == self._generation
            )
            return {
                "configured": configured,
                "enabled": bool(self._enabled),
                "bot_username": self._bot_username,
                "token_hint": mask_token(self._token),
                "polling": polling,
                "listener_running": listener_running,
                "last_ok_at": self._last_ok_at,
                "last_error": self._last_error or self._delivery_error,
                "chats": [dict(c) for c in self._chats],
                "bind_code": bind,
            }

    # -- message rendering -------------------------------------------------

    def format_report(self, alert):
        return self.render_report(alert, self._console_url)

    @staticmethod
    def render_report(alert, console_url=None):
        alert = alert or {}
        severity = str(alert.get("severity") or "major").lower()
        label = SEVERITY_LABEL.get(severity, severity.upper())
        title = alert.get("title") or "Fault"
        lines = [
            "<b>%s — %s</b>" % (
                html.escape(label),
                html.escape(str(title)),
            ),
            "Charger: %s" % html.escape(str(alert.get("charger_id") or "—")),
            "Site: %s" % html.escape(str(alert.get("site") or "—")),
            "Class: %s" % html.escape(str(alert.get("fault_class") or "unknown")),
        ]
        summary = alert.get("summary")
        if summary:
            lines.append("")
            lines.append(html.escape(str(summary)))

        action = alert.get("action") or {}
        if isinstance(action, dict) and (action.get("role") or action.get("steps")):
            role = action.get("role") or "Unassigned"
            urgency = action.get("urgency") or "soon"
            lines.append("")
            lines.append(
                "Who must act: %s (%s)"
                % (html.escape(str(role)), html.escape(str(urgency)))
            )
            steps = action.get("steps") or []
            if isinstance(steps, list):
                for index, step in enumerate(steps, start=1):
                    lines.append("%d. %s" % (index, html.escape(str(step))))

        evidence = alert.get("evidence") or []
        if isinstance(evidence, list) and evidence:
            lines.append("")
            lines.append("Evidence:")
            for item in evidence:
                lines.append("• %s" % html.escape(str(item)))

        lines.append("")
        lines.append("Status: OPEN")
        alert_id = alert.get("id")
        if alert_id:
            lines.append("Alert: %s" % html.escape(str(alert_id)))
        if console_url:
            lines.append(
                '<a href="%s">Open console</a>'
                % html.escape(console_url, quote=True)
            )
        return "\n".join(lines)

    def format_notice(self, kind, alert):
        alert = alert or {}
        title = alert.get("title") or "Fault"
        charger = alert.get("charger_id") or "—"
        if kind == "acked":
            who = alert.get("acked_by") or "operator"
            return "👤 Acknowledged — %s at %s (by %s)" % (title, charger, who)
        return "✅ Resolved — %s at %s" % (title, charger)

    # -- delivery ----------------------------------------------------------

    def _target_chats(self, chat_id=None):
        if chat_id is not None:
            target = parse_chat_id(chat_id)
            return [target] if target is not None else []
        with self._lock:
            return [c["chat_id"] for c in self._chats]

    def send_alert(self, alert, chat_id=None):
        """Synchronous send of the full report. Returns the number delivered."""
        with self._lock:
            token = self._token
            configured = bool(token)
        if not configured:
            raise TelegramError("Telegram is not configured")
        targets = self._target_chats(chat_id)
        if not targets:
            raise TelegramError("No bound chat")
        text = self.format_report(alert)
        sent = 0
        for target in targets:
            self._send_message(token, target, text, parse_mode="HTML")
            sent += 1
        self._event("Telegram: fault report sent to %d chat(s)" % sent)
        return sent

    def send_test(self, chat_id=None):
        with self._lock:
            token = self._token
            configured = bool(token)
        if not configured:
            raise TelegramError("Telegram is not configured")
        targets = self._target_chats(chat_id)
        if not targets:
            raise TelegramError("No bound chat")
        sent = 0
        for target in targets:
            self._send_message(
                token,
                target,
                "Test message from the SE-3 diagnostic console. "
                "Fault reports will arrive in this chat.",
            )
            sent += 1
        self._event("Telegram: test message sent to %d chat(s)" % sent)
        return sent

    def _on_alert(self, kind, alert):
        """Store alert hook: enqueue only, never block, never raise."""
        if kind not in ("raised", "acked", "resolved"):
            return
        try:
            with self._lock:
                if not self._token or not self._enabled or not self._chats:
                    return
                generation = self._generation
                token = self._token
            self._queue.put((generation, token, kind, alert))
        except Exception:
            pass

    def _send_loop(self):
        while not self._shutdown.is_set():
            try:
                item = self._queue.get(timeout=0.2)
            except queue.Empty:
                continue
            try:
                if item is None:
                    return
                generation, token, kind, alert = item
                if generation != self._generation or not token:
                    continue
                with self._lock:
                    if token != self._token:
                        continue
                    targets = [c["chat_id"] for c in self._chats]
                if not targets:
                    continue
                if kind == "raised":
                    text = self.format_report(alert)
                    parse_mode = "HTML"
                else:
                    text = self.format_notice(kind, alert)
                    parse_mode = None
                delivered = 0
                for target in targets:
                    if generation != self._generation or self._shutdown.is_set():
                        break
                    try:
                        self._send_message(token, target, text, parse_mode=parse_mode)
                        delivered += 1
                    except TelegramError as exc:
                        self._set_error(exc.message)
                        self._event("Telegram delivery failed: %s" % exc.message)
                        self._publish()
                if delivered:
                    self._publish()
            except Exception:
                pass
            finally:
                self._queue.task_done()

    def wait_for_idle(self, timeout=5.0):
        """Test helper: block until queued sends are finished."""
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self._queue.unfinished_tasks == 0:
                return True
            time.sleep(0.02)
        return self._queue.unfinished_tasks == 0


# ---------------------------------------------------------------------------
# HTTP routes
# ---------------------------------------------------------------------------


def register_routes(app, service, store):
    """Register every Telegram route on ``app`` (Flask imported lazily)."""
    from flask import jsonify, request

    def _publish(reason="telegram"):
        bus = getattr(store, "bus", None)
        publish = getattr(bus, "publish", None)
        if callable(publish):
            try:
                publish("state", {"reason": reason})
            except Exception:
                pass

    def _json_body():
        data = request.get_json(silent=True)
        return data if isinstance(data, dict) else {}

    def _ok(extra=None, status=200):
        payload = {"ok": True}
        if extra:
            payload.update(extra)
        return jsonify(payload), status

    def _fail(message, status=400):
        return jsonify({"ok": False, "error": message}), status

    @app.route("/api/telegram/status", methods=["GET"])
    def telegram_status():
        return jsonify({"ok": True, "telegram": service.status()})

    @app.route("/api/telegram/config", methods=["POST"])
    def telegram_config():
        body = _json_body()
        token = body.get("bot_token")
        if not isinstance(token, str) or not token.strip():
            return _fail("Bot token is required")
        enabled = body.get("enabled", True)
        try:
            service.set_config(token, enabled=bool(enabled))
        except TelegramError as exc:
            return _fail(exc.message)
        except Exception as exc:  # pragma: no cover - defensive
            return _fail(str(exc) or "Telegram configuration failed")
        _publish()
        return jsonify({"ok": True, "telegram": service.status()})

    @app.route("/api/telegram/config", methods=["DELETE"])
    def telegram_disconnect():
        service.disconnect()
        _publish()
        return jsonify({"ok": True, "telegram": service.status()})

    @app.route("/api/telegram/bind-code", methods=["POST"])
    def telegram_bind_code():
        try:
            bind = service.create_bind_code()
        except TelegramError as exc:
            return _fail(exc.message)
        _publish()
        return jsonify({"ok": True, "bind": bind, "telegram": service.status()})

    @app.route("/api/telegram/bind-code", methods=["DELETE"])
    def telegram_bind_code_clear():
        service.clear_bind_code()
        _publish()
        return jsonify({"ok": True, "telegram": service.status()})

    @app.route("/api/telegram/chats", methods=["POST"])
    def telegram_add_chat():
        body = _json_body()
        raw = body.get("chat_id")
        if parse_chat_id(raw) is None:
            return _fail("chat_id must be a number")
        try:
            service.add_chat(raw)
        except TelegramError as exc:
            return _fail(exc.message)
        _publish()
        return jsonify({"ok": True, "telegram": service.status()})

    @app.route("/api/telegram/chats/<chat_id>", methods=["DELETE"])
    def telegram_remove_chat(chat_id):
        target = parse_chat_id(chat_id)
        if target is None or not service.remove_chat(target):
            return _fail("Chat is not bound", 404)
        _publish()
        return jsonify({"ok": True, "telegram": service.status()})

    @app.route("/api/telegram/test", methods=["POST"])
    def telegram_test():
        body = _json_body()
        chat_id = body.get("chat_id")
        try:
            sent = service.send_test(chat_id)
        except TelegramError as exc:
            return _fail(exc.message)
        _publish()
        return jsonify({"ok": True, "sent": sent})

    @app.route("/api/alerts/<alert_id>/telegram", methods=["POST"])
    def telegram_send_alert(alert_id):
        getter = getattr(store, "get_alert", None)
        alert = getter(alert_id) if callable(getter) else None
        if alert is None:
            return _fail("Unknown alert", 404)
        body = _json_body()
        chat_id = body.get("chat_id")
        try:
            sent = service.send_alert(alert, chat_id)
        except TelegramError as exc:
            return _fail(exc.message)
        _publish()
        return jsonify({"ok": True, "sent": sent})

    return service


__all__ = ["TelegramError", "TelegramService", "register_routes", "mask_token"]
