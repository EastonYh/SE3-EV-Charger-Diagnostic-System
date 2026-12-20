"""In-process store, event bus and alert lifecycle for the SE-3 console.

Everything the HTTP layer touches lives behind :class:`Store`.  The store is
thread-safe (one ``RLock``), treats every device payload as untrusted JSON
(wrong types are ignored, missing fields keep their defaults) and guarantees
that alert hooks run **after** the lock is released and can never raise into
the request path.

In-memory only: chargers, units, alerts, events and image metadata are lost
on restart.  Telegram configuration is persisted separately by
``notify.telegram``.
"""

from __future__ import annotations

import copy
import math
import queue
import re
import secrets
import threading
from datetime import datetime, timezone

from diagnosis.engine import FAULT_TITLES, SENSOR_FIELDS, sensor_fields
from ml.inference import model_status

VERSION = "0.2.0"
CONSOLE_NAME = "EV Charger Diagnostic Console"

MAX_EVENTS = 200
MAX_EVENTS_RETURNED = 60
MAX_ALERTS = 100
MAX_IMAGES_SNAPSHOT = 50
MAX_IMAGES_STORED = 200
MAX_EVIDENCE_ITEMS = 50
MAX_TEXT_LEN = 1000

ENTITY_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
MAX_STATION_NAME_LEN = 100
MAX_CHARGER_TEXT_LEN = 80

CHARGER_STATUSES = (
    "available",
    "charging",
    "preparing",
    "suspended",
    "faulted",
    "offline",
    "unknown",
)
POWER_SOURCES = ("mains", "battery", "unknown")
CAMERA_STATES = ("ok", "degraded", "offline", "unknown")
SEVERITIES = ("critical", "major", "minor")
URGENCIES = ("immediate", "soon", "advisory")

ALERT_OPEN = "open"
ALERT_ACKED = "acked"
ALERT_RESOLVED = "resolved"
ACTIVE_ALERT_STATUSES = (ALERT_OPEN, ALERT_ACKED)


class StationError(ValueError):
    """Base error for station / charger registration failures."""

    status = 400


class ValidationError(StationError):
    """Invalid input (HTTP 400)."""

    status = 400


class ConflictError(StationError):
    """Duplicate id or name (HTTP 409)."""

    status = 409


class NotFoundError(StationError):
    """Referenced station does not exist (HTTP 404)."""

    status = 404


def _clean_entity_id(value, field="id"):
    """Validate an entity id; returns the id or raises ``ValidationError``."""
    if not isinstance(value, str) or not ENTITY_ID_RE.fullmatch(value):
        raise ValidationError(
            "%s must match ^[A-Za-z0-9_-]{1,64}$" % field
        )
    return value


def _clean_optional_text(value, field, max_len=MAX_CHARGER_TEXT_LEN):
    """Validate an optional short text field (None is treated as empty)."""
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValidationError("%s must be a string" % field)
    text = value.strip()
    if len(text) > max_len:
        raise ValidationError("%s must be at most %d characters" % (field, max_len))
    return text


# ---------------------------------------------------------------------------
# time / value helpers
# ---------------------------------------------------------------------------


def utc_now():
    return datetime.now(timezone.utc)


def now_iso():
    """Current UTC time as ISO 8601 with seconds, e.g. 2026-12-18T02:31:07+00:00."""
    return utc_now().isoformat(timespec="seconds")


def _finite_number(value):
    """Return an int/float for real finite numbers, else ``None``.

    Booleans are rejected (``True`` is not a voltage) and so are numeric
    strings, NaN and infinities.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def _clean_str(value, max_len=MAX_TEXT_LEN):
    if not isinstance(value, str):
        return None
    return value.strip()[:max_len]


def _clean_enum(value, allowed, default=None):
    if not isinstance(value, str):
        return default
    text = value.strip().lower()
    return text if text in allowed else default


def _clean_evidence(value):
    if not isinstance(value, list):
        return []
    out = []
    for item in value:
        if len(out) >= MAX_EVIDENCE_ITEMS:
            break
        if isinstance(item, str):
            text = item.strip()
        elif isinstance(item, (int, float)) and not isinstance(item, bool):
            text = str(item)
        else:
            # Nested objects / nulls are not evidence lines.
            continue
        if text:
            out.append(text[:MAX_TEXT_LEN])
    return out


def _clean_steps(value):
    if not isinstance(value, list):
        return []
    out = []
    for item in value:
        if len(out) >= 20:
            break
        if isinstance(item, str) and item.strip():
            out.append(item.strip()[:MAX_TEXT_LEN])
    return out


def _clean_action(raw, existing=None):
    """Normalize ``recommended_action``.

    Returns ``(action_or_None, keep_existing: bool)``.  ``None`` clears,
    an invalid type leaves the existing value untouched.
    """
    if raw is None:
        return None, False
    if not isinstance(raw, dict):
        return existing, True
    role = _clean_str(raw.get("role"), 120)
    urgency = _clean_enum(raw.get("urgency"), URGENCIES, default=None)
    steps = _clean_steps(raw.get("steps"))
    if not role and not steps and urgency is None:
        return None, False
    return {
        "role": role or "Unassigned",
        "urgency": urgency or "soon",
        "steps": steps,
    }, False


def _clean_fault(raw, existing=None):
    """Normalize a fault object.

    Returns ``(fault_or_None, keep_existing: bool)``.  ``None`` clears the
    fault, a non-dict is ignored, a dict without any usable field is treated
    as "no fault" so no alert is raised for an empty object.
    """
    if raw is None:
        return None, False
    if not isinstance(raw, dict):
        return existing, True
    raw_class = _clean_str(raw.get("class"), 120)
    title = _clean_str(raw.get("title"), 200)
    summary = _clean_str(raw.get("summary"), MAX_TEXT_LEN)
    evidence = _clean_evidence(raw.get("evidence"))
    severity = _clean_enum(raw.get("severity"), SEVERITIES, default=None)
    if not raw_class and not title and not summary and not evidence and severity is None:
        return None, False
    fault_class = raw_class or "unknown"
    return {
        "class": fault_class,
        "title": title or FAULT_TITLES.get(fault_class, "Fault")[:200],
        "summary": summary or "",
        # The contract default for a missing severity is "major".
        "severity": severity or "major",
        "evidence": evidence,
    }, False


def _clean_metrics(existing, incoming):
    """Merge incoming metrics key-by-key; wrong-typed values are ignored."""
    merged = dict(existing) if isinstance(existing, dict) else {}
    if not isinstance(incoming, dict):
        return merged
    numeric_keys = ("power_w", "voltage_v", "current_a")
    for key in numeric_keys:
        if key in incoming:
            raw = incoming[key]
            if raw is None:
                merged[key] = None
                continue
            value = _finite_number(raw)
            if value is not None:
                merged[key] = value
    if "plugged" in incoming:
        raw = incoming["plugged"]
        if isinstance(raw, bool):
            merged["plugged"] = raw
        elif raw is None:
            merged["plugged"] = None
    if "screen" in incoming:
        raw = incoming["screen"]
        if isinstance(raw, str):
            merged["screen"] = raw.strip()[:80]
        elif raw is None:
            merged["screen"] = None
    # Tolerate extra scalar metrics (e.g. future sensor readings) without
    # letting nested objects or oversized strings into the snapshot.
    known = set(numeric_keys) | {"plugged", "screen"}
    merged.update(sensor_fields(incoming))
    known.update(SENSOR_FIELDS)
    for key, raw in incoming.items():
        if not isinstance(key, str) or key in known:
            continue
        if len(key) > 40:
            continue
        if isinstance(raw, str):
            merged[key] = raw.strip()[:200]
        elif isinstance(raw, (int, float)) and not isinstance(raw, bool):
            if _finite_number(raw) is not None:
                merged[key] = raw
        elif isinstance(raw, bool) or raw is None:
            merged[key] = raw
    return merged


# ---------------------------------------------------------------------------
# event bus
# ---------------------------------------------------------------------------


class EventBus:
    """Fan-out of ``(topic, payload)`` signals to SSE subscribers.

    Each subscriber owns a bounded queue.  ``publish`` never blocks: when a
    slow subscriber's queue is full the new signal is simply dropped (the
    signal is only "something changed"; clients also poll every 5 s).
    """

    def __init__(self, max_queue=100):
        self.max_queue = max_queue
        self._lock = threading.Lock()
        self._subscribers = []

    def subscribe(self):
        q = queue.Queue(maxsize=self.max_queue)
        with self._lock:
            self._subscribers.append(q)
        return q

    def unsubscribe(self, q):
        with self._lock:
            try:
                self._subscribers.remove(q)
            except ValueError:
                pass

    def subscriber_count(self):
        with self._lock:
            return len(self._subscribers)

    def publish(self, topic, payload=None):
        message = {"topic": str(topic)}
        if isinstance(payload, dict):
            for key, value in payload.items():
                if key != "topic":
                    message[key] = copy.deepcopy(value)
        with self._lock:
            subscribers = list(self._subscribers)
        for q in subscribers:
            try:
                q.put_nowait(message)
            except queue.Full:
                pass
            except Exception:
                pass


# ---------------------------------------------------------------------------
# store
# ---------------------------------------------------------------------------


def default_telegram_status():
    """Neutral status object used when no Telegram service is attached."""
    return {
        "configured": False,
        "enabled": False,
        "bot_username": "",
        "token_hint": "",
        "polling": False,
        "listener_running": False,
        "last_ok_at": None,
        "last_error": None,
        "chats": [],
        "bind_code": None,
    }


class Store:
    """Single in-process state container shared by every route."""

    def __init__(self):
        self._lock = threading.RLock()
        self.bus = EventBus()
        self.started_at = now_iso()
        self._stations = {}
        self._chargers = {}
        self._units = {}
        self._alerts = []  # newest first
        self._events = []  # newest first
        self._images = []  # newest first
        self._alert_hooks = []
        self._telegram_status = default_telegram_status
        self._event_seq = 0

    # -- configuration hooks ------------------------------------------------

    def register_alert_hook(self, fn):
        """Register ``fn(kind, alert)`` called for raised / acked / resolved."""
        if not callable(fn):
            return False
        with self._lock:
            if fn not in self._alert_hooks:
                self._alert_hooks.append(fn)
        return True

    def set_telegram_status_provider(self, fn):
        """Let the snapshot embed ``service.status()`` without importing it."""
        if callable(fn):
            with self._lock:
                self._telegram_status = fn

    def _run_hooks(self, kind, alerts):
        """Fire alert hooks outside the lock; a failing hook is swallowed."""
        with self._lock:
            hooks = list(self._alert_hooks)
        for alert in alerts:
            for hook in hooks:
                try:
                    hook(kind, copy.deepcopy(alert))
                except Exception:
                    pass

    def _publish(self, reason):
        self.bus.publish("state", {"reason": reason})

    # -- events -------------------------------------------------------------

    def add_event(self, kind, message, **extra):
        """Append an event (newest first, capped at 200) and return a copy."""
        with self._lock:
            self._event_seq += 1
            event = {
                "id": "ev-%s" % secrets.token_hex(5),
                "seq": self._event_seq,
                "at": now_iso(),
                "kind": str(kind) if isinstance(kind, str) and kind else "system",
                "message": str(message)[:MAX_TEXT_LEN],
            }
            for key, value in extra.items():
                if isinstance(key, str) and key not in event:
                    event[key] = value
            self._events.insert(0, event)
            if len(self._events) > MAX_EVENTS:
                del self._events[MAX_EVENTS:]
            return copy.deepcopy(event)

    def list_events(self, limit=MAX_EVENTS_RETURNED):
        with self._lock:
            if not isinstance(limit, int) or limit < 0:
                limit = MAX_EVENTS_RETURNED
            return [copy.deepcopy(e) for e in self._events[:limit]]

    # -- telemetry ----------------------------------------------------------

    def apply_telemetry(self, unit_id, payload):
        """Merge a heartbeat / sensor snapshot for ``unit_id``.

        Returns a deep copy of the unit record.  ``payload`` must be a dict
        (the route rejects anything else with 400); nested objects of the
        wrong type are ignored rather than failing the request.
        """
        uid = str(unit_id).strip()[:80]
        data = payload if isinstance(payload, dict) else {}
        created = False
        with self._lock:
            unit = self._units.get(uid)
            if unit is None:
                created = True
                stamp = now_iso()
                unit = {
                    "id": uid,
                    "charger_id": "",
                    "status": "online",
                    "firmware": "",
                    "first_seen": stamp,
                    "battery_pct": None,
                    "power_source": "unknown",
                    "lte_signal_dbm": None,
                    "carrier": "",
                    "camera_state": "unknown",
                    "mcu_temp_c": None,
                    "uptime_s": None,
                    "input_voltage_v": None,
                    "camera_frames": None,
                    "transport": "",
                    "last_seen": stamp,
                }
                self._units[uid] = unit
            stamp = now_iso()
            unit["status"] = "online"
            unit["last_seen"] = stamp

            charger_id = _clean_str(data.get("charger_id"), 80)
            if charger_id:
                unit["charger_id"] = charger_id
            firmware = _clean_str(data.get("firmware"), 80)
            if firmware:
                unit["firmware"] = firmware

            unit.update(sensor_fields(data))
            power = data.get("power")
            if isinstance(power, dict):
                source = _clean_enum(power.get("source"), POWER_SOURCES, default=None)
                if source is not None:
                    unit["power_source"] = source
                if "battery_pct" in power:
                    raw = power.get("battery_pct")
                    if raw is None:
                        unit["battery_pct"] = None
                    else:
                        value = _finite_number(raw)
                        if value is not None:
                            unit["battery_pct"] = max(0, min(100, value))
                if "input_voltage_v" in power:
                    raw = power.get("input_voltage_v")
                    if raw is None:
                        unit["input_voltage_v"] = None
                    else:
                        value = _finite_number(raw)
                        if value is not None:
                            unit["input_voltage_v"] = value

            link = data.get("link")
            if isinstance(link, dict):
                if "lte_signal_dbm" in link:
                    raw = link.get("lte_signal_dbm")
                    if raw is None:
                        unit["lte_signal_dbm"] = None
                    else:
                        value = _finite_number(raw)
                        if value is not None:
                            unit["lte_signal_dbm"] = value
                carrier = _clean_str(link.get("carrier"), 80)
                if carrier:
                    unit["carrier"] = carrier
                transport = _clean_str(link.get("transport"), 40)
                if transport:
                    unit["transport"] = transport

            camera = data.get("camera")
            if isinstance(camera, dict):
                state = _clean_enum(camera.get("state"), CAMERA_STATES, default=None)
                if state is not None:
                    unit["camera_state"] = state
                if "frames" in camera:
                    raw = camera.get("frames")
                    value = _finite_number(raw)
                    if value is not None and value >= 0:
                        unit["camera_frames"] = int(value)

            vitals = data.get("vitals")
            if isinstance(vitals, dict):
                if "mcu_temp_c" in vitals:
                    raw = vitals.get("mcu_temp_c")
                    if raw is None:
                        unit["mcu_temp_c"] = None
                    else:
                        value = _finite_number(raw)
                        if value is not None:
                            unit["mcu_temp_c"] = value
                if "uptime_s" in vitals:
                    raw = vitals.get("uptime_s")
                    value = _finite_number(raw)
                    if value is not None and value >= 0:
                        unit["uptime_s"] = int(value)

            if created:
                self.add_event("unit", "Diagnostic unit %s came online" % uid, unit_id=uid)
            result = copy.deepcopy(unit)
        self._publish("unit")
        return result

    # -- chargers & alert lifecycle ----------------------------------------

    def _find_active_alert_locked(self, charger_id, fault_class):
        for alert in self._alerts:
            if (
                alert.get("charger_id") == charger_id
                and alert.get("fault_class") == fault_class
                and alert.get("status") in ACTIVE_ALERT_STATUSES
            ):
                return alert
        return None

    def _raise_alert_locked(self, charger, fault):
        charger_id = charger["id"]
        fault_class = fault["class"]
        # Dedupe covers open AND acked: re-posting the same faulted state
        # after an ack must not spawn a fresh alert.  Only a resolved alert
        # or a different fault class allows a new one.
        existing = self._find_active_alert_locked(charger_id, fault_class)
        if existing is not None:
            return None
        existing_ids = {a["id"] for a in self._alerts}
        alert_id = "al-%s" % secrets.token_hex(4)
        while alert_id in existing_ids:
            alert_id = "al-%s" % secrets.token_hex(4)
        severity = fault["severity"] if fault["severity"] in SEVERITIES else "major"
        alert = {
            "id": alert_id,
            "charger_id": charger_id,
            "station_id": charger.get("station_id"),
            "site": charger.get("site") or "",
            "fault_class": fault_class,
            "title": fault["title"],
            "summary": fault["summary"],
            "severity": severity,
            "evidence": list(fault["evidence"]),
            "action": copy.deepcopy(charger.get("recommended_action")),
            "raised_at": now_iso(),
            "status": ALERT_OPEN,
            "acked_at": None,
            "acked_by": None,
        }
        self._alerts.insert(0, alert)
        if len(self._alerts) > MAX_ALERTS:
            del self._alerts[MAX_ALERTS:]
        self.add_event(
            "alert",
            "[%s] %s at %s (%s)"
            % (severity.upper(), alert["title"], charger_id, charger.get("site") or "unknown site"),
            alert_id=alert_id,
        )
        return alert

    def _resolve_charger_alerts_locked(self, charger_id, keep_class=None):
        due = [
            a
            for a in self._alerts
            if a.get("fault_class") != keep_class
            and a.get("charger_id") == charger_id and a.get("status") in ACTIVE_ALERT_STATUSES
        ]
        stamp = now_iso()
        for alert in due:
            alert["status"] = ALERT_RESOLVED
            alert["resolved_at"] = stamp
            self.add_event(
                "alert",
                "Resolved: %s at %s" % (alert["title"], charger_id),
                alert_id=alert["id"],
            )
        return due

    def ensure_twin(self):
        with self._lock:
            station = self._stations.get("ST-SP")
            owner2 = self._chargers.get("C-SP-02", {}).get("station_id")
            owner1 = self._chargers.get("C-SP-01", {}).get("station_id")
            if owner2 not in (None, "ST-SP") or owner1 not in (None, "ST-SP") or (station and station["name"] != "Sentral Plaza"):
                raise ConflictError("Twin identifiers already assigned to another station")
            if not station:
                self.create_station("ST-SP", "Sentral Plaza")
            if not owner1:
                self.register_charger("ST-SP", "C-SP-01", bay="Bay 01")
            if not owner2:
                self.register_charger("ST-SP", "C-SP-02", bay="Bay 02")

    def upsert_charger(self, charger_id, payload, *, twin=None):
        """Create or update a charger and apply the alert lifecycle.

        Side effects (see DESIGN_BRIEF §8.4):

        * resulting status ``faulted`` with a fault -> raise one alert unless
          an open/acked alert for the same charger and class exists;
        * any other status -> clear the stored fault and action and resolve
          all open/acked alerts of the charger.

        Returns a deep copy of the charger record.
        """
        cid = str(charger_id).strip()[:80]
        data = payload if isinstance(payload, dict) else {}
        raised = []
        resolved = []

        with self._lock:
            charger = self._chargers.get(cid)
            if charger is None:
                charger = {
                    "id": cid,
                    "site": "",
                    "label": "",
                    "station_id": None,
                    "bay": "",
                    "status": "unknown",
                    "metrics": {},
                    "fault": None,
                    "recommended_action": None,
                    "last_seen": None,
                    "updated_at": None,
                }
                self._chargers[cid] = charger

            old_status = charger.get("status") or "unknown"
            stamp = now_iso()

            site = _clean_str(data.get("site"), 200)
            # A registered charger keeps its station ownership and site;
            # device reports can only affect unassigned chargers.
            if site is not None and charger.get("station_id") is None:
                charger["site"] = site
            label = _clean_str(data.get("label"), 80)
            if label is not None:
                charger["label"] = label

            new_status = _clean_enum(data.get("status"), CHARGER_STATUSES, default=None)
            if new_status is not None:
                charger["status"] = new_status
            status = charger["status"]

            charger["metrics"].update(sensor_fields(data))
            if twin:
                charger["twin"] = copy.deepcopy(twin)
            else:
                charger.pop("twin", None)
            if "metrics" in data:
                charger["metrics"] = _clean_metrics(charger.get("metrics"), data.get("metrics"))

            if "fault" in data:
                fault, keep = _clean_fault(data.get("fault"), charger.get("fault"))
                if not keep:
                    previous_class = (charger.get("fault") or {}).get("class")
                    if not fault or fault.get("class") != previous_class:
                        charger["recommended_action"] = None
                    charger["fault"] = fault
            if "recommended_action" in data:
                action, keep = _clean_action(
                    data.get("recommended_action"), charger.get("recommended_action")
                )
                if not keep:
                    charger["recommended_action"] = action

            # A charger that is not faulted never carries a stale fault or a
            # stale action from an earlier incident.
            incident = status == "faulted" or (twin and charger.get("fault"))
            if not incident:
                charger["fault"] = None
                charger["recommended_action"] = None

            charger["last_seen"] = stamp
            charger["updated_at"] = stamp

            if old_status != status:
                self.add_event(
                    "charger",
                    "%s state changed: %s → %s" % (cid, old_status, status),
                    charger_id=cid,
                )

            if twin:
                resolved = self._resolve_charger_alerts_locked(cid, (charger["fault"] or {}).get("class"))
                self.add_event("charger", f"{cid} simulation · {twin['scenario']}", charger_id=cid)
            if incident and isinstance(charger.get("fault"), dict):
                alert = self._raise_alert_locked(charger, charger["fault"])
                if alert is not None:
                    raised.append(alert)

            if not incident and not twin:
                resolved = self._resolve_charger_alerts_locked(cid)

            result = copy.deepcopy(charger)
            raised = [copy.deepcopy(a) for a in raised]
            resolved = [copy.deepcopy(a) for a in resolved]

        self._publish("charger")
        # Hooks fire after the lock is released and never raise into callers.
        for alert in raised:
            self._run_hooks("raised", [alert])
        for alert in resolved:
            self._run_hooks("resolved", [alert])
        return result

    # -- stations & registration -------------------------------------------

    def create_station(self, station_id, name, quiet=False):
        """Create a station and return a copy of it.

        ``quiet=True`` suppresses the event log entry and SSE publish; demo
        seeding uses it so bulk setup does not emit extra signals.
        """
        sid = _clean_entity_id(station_id, "station id")
        if not isinstance(name, str):
            raise ValidationError("name is required and must be a string")
        clean_name = name.strip()
        if not clean_name:
            raise ValidationError("name must not be empty")
        if len(clean_name) > MAX_STATION_NAME_LEN:
            raise ValidationError(
                "name must be at most %d characters" % MAX_STATION_NAME_LEN
            )
        folded = clean_name.casefold()
        with self._lock:
            if sid in self._stations:
                raise ConflictError("Station %s already exists" % sid)
            for existing in self._stations.values():
                if existing["name"].casefold() == folded:
                    raise ConflictError("Station name already exists")
            station = {"id": sid, "name": clean_name}
            self._stations[sid] = station
            if not quiet:
                self.add_event(
                    "charger",
                    "Station %s created: %s" % (sid, clean_name),
                    station_id=sid,
                )
            result = copy.deepcopy(station)
        if not quiet:
            self._publish("station")
        return result

    def register_charger(self, station_id, charger_id, label="", bay="", quiet=False):
        """Register a new charger under a station, or claim an unassigned one.

        A brand new charger starts as ``unknown`` with no ``last_seen``.  An
        unregistered charger that already reported state keeps its telemetry
        and is attached to the station.  Chargers already owned by a station
        are rejected with ``ConflictError``.  Returns a copy of the charger.
        """
        with self._lock:
            station = self._stations.get(station_id)
            if station is None:
                raise NotFoundError("Station not found")
            cid = _clean_entity_id(charger_id, "charger id")
            clean_label = _clean_optional_text(label, "label")
            clean_bay = _clean_optional_text(bay, "bay")
            existing = self._chargers.get(cid)
            if existing is not None and existing.get("station_id") is not None:
                raise ConflictError("Charger %s is already registered" % cid)
            site = station["name"]
            if clean_bay:
                site = "%s \u2014 %s" % (site, clean_bay)
            if existing is None:
                charger = {
                    "id": cid,
                    "site": site,
                    "label": clean_label,
                    "station_id": station["id"],
                    "bay": clean_bay,
                    "status": "unknown",
                    "metrics": {},
                    "fault": None,
                    "recommended_action": None,
                    "last_seen": None,
                    "updated_at": None,
                }
                self._chargers[cid] = charger
            else:
                charger = existing
                charger["station_id"] = station["id"]
                charger["site"] = site
                charger["bay"] = clean_bay
                if clean_label:
                    charger["label"] = clean_label
                # Active incidents follow the charger. Closed reports keep their original location.
                for alert in self._alerts:
                    if alert["charger_id"] == cid and alert["status"] in ACTIVE_ALERT_STATUSES:
                        alert.update(site=site, station_id=station_id)
            if not quiet:
                self.add_event(
                    "charger",
                    "Charger %s registered at %s" % (cid, site),
                    charger_id=cid,
                    station_id=station["id"],
                )
            result = copy.deepcopy(charger)
        if not quiet:
            self._publish("charger")
        return result

    def get_alert(self, alert_id):
        """Return a deep copy of one alert, or ``None`` when unknown."""
        with self._lock:
            for alert in self._alerts:
                if alert.get("id") == alert_id:
                    return copy.deepcopy(alert)
        return None

    def ack_alert(self, alert_id, by="operator"):
        """Move an ``open`` alert to ``acked``.

        Returns the alert copy (``None`` when unknown).  Acking an already
        acked alert is a no-op that still returns the alert; a resolved alert
        is never re-opened or changed.
        """
        who = by.strip()[:80] if isinstance(by, str) and by.strip() else "operator"
        target = None
        changed = False
        with self._lock:
            for alert in self._alerts:
                if alert.get("id") != alert_id:
                    continue
                if alert.get("status") == ALERT_OPEN:
                    alert["status"] = ALERT_ACKED
                    alert["acked_at"] = now_iso()
                    alert["acked_by"] = who
                    self.add_event(
                        "alert",
                        "Acknowledged: %s at %s (by %s)"
                        % (alert.get("title"), alert.get("charger_id"), who),
                        alert_id=alert_id,
                    )
                    changed = True
                target = copy.deepcopy(alert)
                break
        if target is None:
            return None
        if changed:
            self._publish("alert")
            self._run_hooks("acked", [target])
        return target

    # -- images -------------------------------------------------------------

    def record_image(
        self,
        image_id,
        unit_id,
        filename,
        url,
        received_at=None,
        content_type="",
        meta=None,
        prediction=None,
    ):
        """Store image metadata and log an ``image`` event.

        Returns a deep copy of the stored record (with the full prediction).
        """
        stamp = received_at if isinstance(received_at, str) and received_at else now_iso()
        pred = copy.deepcopy(prediction) if isinstance(prediction, dict) else {}
        raw_labels = pred.get("labels")
        labels = [l for l in raw_labels if isinstance(l, dict)] if isinstance(raw_labels, list) else []
        pred["labels"] = labels
        status = pred.get("status")
        if not isinstance(status, str) or not status:
            status = "pending_model"
            pred["status"] = status
        record = {
            "image_id": str(image_id),
            "unit_id": str(unit_id),
            "filename": str(filename),
            "url": str(url),
            "received_at": stamp,
            "content_type": str(content_type or ""),
            "meta": copy.deepcopy(meta) if isinstance(meta, dict) else {},
            "prediction_status": status,
            "model": str(pred.get("model") or ""),
            "labels": copy.deepcopy(labels),
            "prediction": pred,
        }
        with self._lock:
            self._images.insert(0, record)
            if len(self._images) > MAX_IMAGES_STORED:
                del self._images[MAX_IMAGES_STORED:]
            self.add_event(
                "image",
                "Evidence image %s uploaded for %s; vision: %s"
                % (record["filename"], record["unit_id"], status),
                image_id=record["image_id"],
            )
            result = copy.deepcopy(record)
        self._publish("image")
        return result

    def list_images(self, limit=MAX_IMAGES_SNAPSHOT):
        with self._lock:
            if not isinstance(limit, int) or limit < 0:
                limit = MAX_IMAGES_SNAPSHOT
            return [
                {
                    "image_id": img["image_id"],
                    "unit_id": img["unit_id"],
                    "url": img["url"],
                    "received_at": img["received_at"],
                    "prediction_status": img["prediction_status"],
                    "labels": copy.deepcopy(img["labels"]),
                }
                for img in self._images[:limit]
            ]

    # -- snapshot / clear ---------------------------------------------------

    def _telegram_snapshot(self):
        with self._lock:
            provider = self._telegram_status
        try:
            status = provider()
            if isinstance(status, dict):
                return copy.deepcopy(status)
        except Exception:
            pass
        return default_telegram_status()

    def snapshot(self, limit_events=MAX_EVENTS_RETURNED):
        """Return a deep-enough copy of the whole state for ``GET /api/state``."""
        if not isinstance(limit_events, int) or limit_events < 0:
            limit_events = MAX_EVENTS_RETURNED
        limit_events = min(limit_events, MAX_EVENTS_RETURNED)
        stamp = now_iso()
        with self._lock:
            stations = [
                copy.deepcopy(self._stations[k]) for k in sorted(self._stations)
            ]
            chargers = [copy.deepcopy(self._chargers[k]) for k in sorted(self._chargers)]
            for charger in chargers:
                charger.setdefault("station_id", None)
            units = [copy.deepcopy(self._units[k]) for k in sorted(self._units)]
            alerts = [copy.deepcopy(a) for a in self._alerts[:MAX_ALERTS]]
            events = [copy.deepcopy(e) for e in self._events[:limit_events]]
            images = [
                {
                    "image_id": img["image_id"],
                    "unit_id": img["unit_id"],
                    "url": img["url"],
                    "received_at": img["received_at"],
                    "prediction_status": img["prediction_status"],
                    "labels": copy.deepcopy(img["labels"]),
                }
                for img in self._images[:MAX_IMAGES_SNAPSHOT]
            ]
            counts = {
                "chargers": len(self._chargers),
                "units": len(self._units),
                "alerts_open": sum(1 for a in self._alerts if a.get("status") == ALERT_OPEN),
            }
            started_at = self.started_at
        return {
            "meta": {
                "name": CONSOLE_NAME,
                "version": VERSION,
                "started_at": started_at,
                "now": stamp,
                "counts": counts,
                "vision": model_status(),
            },
            "chargers": chargers,
            "stations": stations,
            "units": units,
            "alerts": alerts,
            "events": events,
            "images": images,
            "telegram": self._telegram_snapshot(),
        }

    def clear(self):
        """Wipe chargers, units, alerts, events and image metadata.

        Uploaded files on disk are left untouched (they are harmless orphans
        and deleting files is a destructive operation better kept manual).
        Telegram configuration is owned by the Telegram service and survives.
        """
        with self._lock:
            self._stations.clear()
            self._chargers.clear()
            self._units.clear()
            self._alerts.clear()
            self._events.clear()
            self._images.clear()
        self._publish("clear")
