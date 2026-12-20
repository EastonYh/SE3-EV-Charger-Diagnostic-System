"""Flask application for the SE-3 EV charger diagnostic console.

Run with ``python app.py`` (honours ``PORT``, default 8000, bound to
127.0.0.1).  Importing this module has no side effects: the app and the
Telegram service are only built by :func:`create_app`.

Wire-up contract with the rest of the package:

* ``create_app()`` returns a Flask app whose ``config['STORE']`` and
  ``config['TELEGRAM']`` hold the live ``Store`` and ``TelegramService``.
* The store publishes every state mutation on ``store.bus`` (``state``
  topic); ``GET /api/stream`` forwards those signals as SSE.
* Telegram routes are registered by ``notify.telegram.register_routes``.
"""

from __future__ import annotations

import base64
import binascii
import json
import os
import queue
import re
import secrets
import time
from pathlib import Path
from threading import Lock

# Some restricted Windows sessions cannot initialize _ctypes. Click can
# still use ordinary Python streams for the Flask server in that case.
if os.name == "nt":
    try:
        import click
    except ImportError as exc:
        if exc.name != "_ctypes" and "importing _ctypes" not in str(exc):
            raise
        import sys
        from types import ModuleType

        console = ModuleType("click._winconsole")
        console._get_windows_console_stream = lambda *args, **kwargs: None
        sys.modules[console.__name__] = console
        try:
            import click
        finally:
            sys.modules.pop(console.__name__, None)


from flask import (
    Flask,
    Response,
    jsonify,
    render_template,
    request,
    send_file,
)
from werkzeug.exceptions import HTTPException, RequestEntityTooLarge

from diagnosis.engine import diagnose, diagnose_telemetry, SENSOR_FIELDS
from twin import SCENARIOS as TWIN_SCENARIOS, simulate
from ml.inference import get_model
from store import (
    VERSION,
    StationError,
    Store,
    now_iso,
)

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_UPLOAD_DIR = BASE_DIR / "data" / "uploads"

MAX_UPLOAD_BYTES = 32 * 1024 * 1024
ALLOWED_EXTENSIONS = (".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tif", ".tiff")
EXTENSION_TYPES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".bmp": "image/bmp",
    ".webp": "image/webp",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
}
# Stored files are always 12 lowercase hex characters plus a whitelisted
# extension; anything else is refused by the read route.
SERVED_FILENAME_RE = re.compile(r"^[0-9a-f]{12}\.(jpg|jpeg|png|bmp|webp|tif|tiff)$")
KEEPALIVE_SECONDS = 15.0
PREDICTION_STATUSES = ("ok", "pending_model", "error")


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------


def _error(message, status):
    return jsonify({"ok": False, "error": str(message)}), status


def _json_object():
    """Return the request body as a dict, or ``None`` when it is not one.

    Accepts a JSON object regardless of Content-Type (firmware devices and
    curl often omit ``application/json``); anything that is not a JSON object
    — malformed JSON, arrays, scalars, form data — yields ``None``.
    """
    data = request.get_json(silent=True, force=True)
    return data if isinstance(data, dict) else None


def _safe_meta(raw):
    """Copy arbitrary ``meta`` extras, keeping only JSON-safe scalar values."""
    if not isinstance(raw, dict):
        return {}
    out = {}
    for key, value in raw.items():
        if not isinstance(key, str) or len(key) > 80:
            continue
        if len(out) >= 50:
            break
        if isinstance(value, str):
            out[key] = value[:500]
        elif isinstance(value, bool) or value is None:
            out[key] = value
        elif isinstance(value, (int, float)):
            if isinstance(value, float) and (value != value or value in (float("inf"), float("-inf"))):
                continue
            out[key] = value
        elif isinstance(value, list):
            items = [v for v in value[:20] if isinstance(v, (str, int, float, bool)) or v is None]
            out[key] = items
        # Nested objects are dropped: meta is an echo field, not a payload.
    return out


def _sanitize_prediction(raw):
    """Normalize whatever the model returned into the public prediction shape."""
    if not isinstance(raw, dict):
        raw = {}
    status = raw.get("status")
    if status not in PREDICTION_STATUSES:
        status = "error" if raw else "pending_model"
    model = raw.get("model")
    if not isinstance(model, str):
        model = ""
    latency = raw.get("latency_ms")
    if isinstance(latency, bool) or not isinstance(latency, (int, float)):
        latency = 0.0
    raw_labels = raw.get("labels")
    labels = []
    if isinstance(raw_labels, list):
        for item in raw_labels[:100]:
            if not isinstance(item, dict):
                continue
            label = item.get("label")
            if not isinstance(label, str) or not label.strip():
                continue
            entry = {"label": label.strip()[:120]}
            confidence = item.get("confidence")
            if isinstance(confidence, (int, float)) and not isinstance(confidence, bool):
                if confidence == confidence and confidence not in (float("inf"), float("-inf")):
                    entry["confidence"] = float(confidence)
            bbox = item.get("bbox")
            if isinstance(bbox, (list, tuple)) and len(bbox) == 4:
                if all(
                    isinstance(v, (int, float)) and not isinstance(v, bool) for v in bbox
                ):
                    entry["bbox"] = list(bbox)
            labels.append(entry)
    prediction = {
        "status": status,
        "model": model,
        "labels": labels,
        "latency_ms": latency,
    }
    note = raw.get("note")
    if isinstance(note, str) and note:
        prediction["note"] = note[:500]
    return prediction


def _run_inference(image_path, meta):
    """Call the configured vision model; failures become an ``error`` result."""
    started = time.perf_counter()
    try:
        raw = get_model().predict(image_path, meta)
    except Exception as exc:  # model failures must never fail the upload
        elapsed = round((time.perf_counter() - started) * 1000.0, 3)
        return {
            "status": "error",
            "model": "unknown",
            "labels": [],
            "latency_ms": elapsed,
            "note": "Vision model failed: %s" % (str(exc) or exc.__class__.__name__),
        }
    return _sanitize_prediction(raw)


def _store_upload(store, upload_dir, unit_id, data, extension, source_meta):
    """Persist bytes as ``<12-hex>.<ext>``, run inference, record metadata."""
    filename = None
    for _ in range(10):
        candidate = "%s%s" % (secrets.token_hex(6), extension)
        target = upload_dir / candidate
        try:
            with open(target, "xb") as handle:
                handle.write(data)
            filename = candidate
            break
        except FileExistsError:
            continue
    if filename is None:
        raise OSError("Could not allocate a unique upload filename")

    url = "/uploads/%s" % filename
    content_type = EXTENSION_TYPES.get(extension, "application/octet-stream")
    meta = _safe_meta(source_meta)
    # Inference runs OUTSIDE the store lock (the store is not even touched
    # until the prediction is ready).
    prediction = _run_inference(target, meta)
    record = store.record_image(
        image_id=filename.rsplit(".", 1)[0],
        unit_id=unit_id,
        filename=filename,
        url=url,
        content_type=content_type,
        meta=meta,
        prediction=prediction,
    )
    return record


# ---------------------------------------------------------------------------
# app factory
# ---------------------------------------------------------------------------


def create_app(upload_dir=None):
    """Build a fully wired Flask application."""
    app = Flask(
        __name__,
        static_folder=str(BASE_DIR / "static"),
        template_folder=str(BASE_DIR / "templates"),
    )
    app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_BYTES
    if upload_dir is not None:
        resolved_upload_dir = Path(upload_dir)
    else:
        resolved_upload_dir = DEFAULT_UPLOAD_DIR
    resolved_upload_dir.mkdir(parents=True, exist_ok=True)
    app.config["UPLOAD_DIR"] = resolved_upload_dir

    try:
        app.json.sort_keys = False
        app.json.ensure_ascii = False
    except Exception:  # pragma: no cover - older Flask
        pass

    store = Store()
    app.config["STORE"] = store

    # The Telegram service owns its own thread(s) and registers its alert hook
    # with the store during construction.
    from notify.telegram import TelegramService, register_routes as register_telegram_routes

    telegram = TelegramService(store)
    app.config["TELEGRAM"] = telegram
    register_telegram_routes(app, telegram, store)
    store.set_telegram_status_provider(telegram.status)

    # -- pages / reads ------------------------------------------------------

    @app.route("/", methods=["GET"])
    def index():
        return render_template("index.html")

    @app.route("/api/health", methods=["GET"])
    def health():
        return jsonify({"ok": True, "time": now_iso(), "version": VERSION})

    @app.route("/api/state", methods=["GET"])
    def state():
        return jsonify(store.snapshot())

    @app.route("/api/stream", methods=["GET"])
    def stream():
        def event_stream():
            subscriber = store.bus.subscribe()
            try:
                yield "retry: 3000\n\n"
                connected = {"topic": "connected", "time": now_iso()}
                yield "event: connected\ndata: %s\n\n" % json.dumps(connected)
                while True:
                    try:
                        item = subscriber.get(timeout=KEEPALIVE_SECONDS)
                    except queue.Empty:
                        yield ": keep-alive\n\n"
                        continue
                    if not isinstance(item, dict):
                        item = {}
                    payload = {
                        "topic": "state",
                        "reason": item.get("reason") or "update",
                    }
                    yield "event: state\ndata: %s\n\n" % json.dumps(payload)
            finally:
                store.bus.unsubscribe(subscriber)

        response = Response(event_stream(), mimetype="text/event-stream")
        response.headers["Cache-Control"] = "no-cache, no-transform"
        response.headers["X-Accel-Buffering"] = "no"
        response.headers["Connection"] = "keep-alive"
        return response

    @app.route("/uploads/<path:filename>", methods=["GET"])
    def uploads(filename):
        if not SERVED_FILENAME_RE.match(filename):
            return _error("Not found", 404)
        target = resolved_upload_dir / filename
        try:
            exists = target.is_file() and target.resolve().parent == resolved_upload_dir.resolve()
        except OSError:
            exists = False
        if not exists:
            return _error("Not found", 404)
        extension = "." + filename.rsplit(".", 1)[1]
        mimetype = EXTENSION_TYPES.get(extension, "application/octet-stream")
        response = send_file(
            str(target),
            mimetype=mimetype,
            as_attachment=False,
            download_name=filename,
            conditional=False,
            etag=False,
            max_age=0,
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        response.headers["Content-Disposition"] = 'inline; filename="%s"' % filename
        return response

    # -- device ingestion ---------------------------------------------------

    @app.route("/api/units/<unit_id>/telemetry", methods=["POST"])
    def unit_telemetry(unit_id):
        body = _json_object()
        if body is None:
            return _error("Request body must be a JSON object", 400)
        unit = store.apply_telemetry(unit_id, body)
        return jsonify({"ok": True, "unit": unit}), 201

    @app.route("/api/chargers/<charger_id>/state", methods=["POST"])
    def charger_state(charger_id):
        body = _json_object()
        if body is None:
            return _error("Request body must be a JSON object", 400)
        charger = store.upsert_charger(charger_id, body)
        return jsonify({"ok": True, "charger": charger}), 201

    @app.route("/api/units/<unit_id>/images", methods=["POST"])
    def unit_images(unit_id):
        if request.is_json or request.mimetype in (
            "application/json",
            "application/octet-stream",
        ):
            return _ingest_image_json(unit_id)
        if request.mimetype == "multipart/form-data" or request.files:
            return _ingest_image_multipart(unit_id)
        return _error(
            "Send multipart/form-data with field 'image' or JSON with 'image_base64'",
            400,
        )

    def _ingest_image_multipart(unit_id):
        file_storage = request.files.get("image")
        if file_storage is None:
            return _error("Missing form field 'image'", 400)
        original = file_storage.filename
        if not isinstance(original, str) or not original.strip():
            return _error("Image filename is required", 400)
        suffix = os.path.splitext(original.strip())[1].lower()
        if suffix not in ALLOWED_EXTENSIONS:
            return _error(
                "Unsupported image extension; allowed: %s" % " ".join(ALLOWED_EXTENSIONS),
                400,
            )
        try:
            data = file_storage.read(MAX_UPLOAD_BYTES + 1)
        except RequestEntityTooLarge:
            raise
        if not isinstance(data, (bytes, bytearray)) or len(data) == 0:
            return _error("Image file is empty", 400)
        if len(data) > MAX_UPLOAD_BYTES:
            return _error("Request body too large (max 32 MB)", 413)
        meta = {}
        raw_meta = request.form.get("meta")
        if isinstance(raw_meta, str) and raw_meta.strip():
            try:
                parsed = json.loads(raw_meta)
            except ValueError:
                parsed = None
            if isinstance(parsed, dict):
                meta = parsed
        try:
            record = _store_upload(store, resolved_upload_dir, unit_id, bytes(data), suffix, meta)
        except OSError:
            return _error("Could not store the uploaded image", 500)
        return _image_response(record)

    def _ingest_image_json(unit_id):
        body = _json_object()
        if body is None:
            return _error("Request body must be a JSON object", 400)
        raw = body.get("image_base64")
        if not isinstance(raw, str) or not raw.strip():
            return _error("image_base64 is required", 400)
        text = raw.strip()
        if text.startswith("data:"):
            marker = text.find(";base64,")
            if marker == -1:
                return _error("Invalid base64 data URI", 400)
            text = text[marker + len(";base64,"):]
        try:
            compact = re.sub(r"\s+", "", text)
            data = base64.b64decode(compact, validate=True)
        except (binascii.Error, ValueError):
            return _error("image_base64 is not valid base64", 400)
        if not data:
            return _error("Image data is empty", 400)
        if len(data) > MAX_UPLOAD_BYTES:
            return _error("Request body too large (max 32 MB)", 413)
        meta = _safe_meta(body.get("meta"))
        try:
            record = _store_upload(store, resolved_upload_dir, unit_id, data, ".jpg", meta)
        except OSError:
            return _error("Could not store the uploaded image", 500)
        return _image_response(record)

    def _image_response(record):
        image = {
            "image_id": record["image_id"],
            "unit_id": record["unit_id"],
            "filename": record["filename"],
            "url": record["url"],
            "received_at": record["received_at"],
            "content_type": record["content_type"],
        }
        if record.get("meta"):
            # Meta extras supplied by the device are echoed back.
            image["meta"] = record["meta"]
        prediction = record.get("prediction") or {}
        return (
            jsonify({"ok": True, "image": image, "prediction": prediction}),
            201,
        )

    # -- operator actions ---------------------------------------------------

    @app.route("/api/alerts/<alert_id>/ack", methods=["POST"])
    def alert_ack(alert_id):
        data = request.get_json(silent=True, force=True)
        who = "operator"
        if isinstance(data, dict):
            raw_by = data.get("by")
            if isinstance(raw_by, str) and raw_by.strip():
                who = raw_by.strip()
        alert = store.ack_alert(alert_id, who)
        if alert is None:
            return _error("Alert not found", 404)
        return jsonify({"ok": True, "alert": alert})

    @app.route("/api/diagnosis/run", methods=["POST"])
    def diagnosis_run():
        body = _json_object()
        if body is None:
            return _error("Request body must be a JSON object", 400)
        metrics = body.get("metrics")
        data = {**metrics, **body} if isinstance(metrics, dict) else body
        result = diagnose_telemetry(data) if SENSOR_FIELDS.intersection(data) else diagnose(body)
        return jsonify(ok=True, result=result)

    twin_lock = Lock()

    @app.get("/3d-scene")
    def scene():
        return send_file(BASE_DIR / "static/demo/ev_charger_demo.html", mimetype="text/html")

    @app.get("/api/twin/scenarios")
    def twin_scenarios():
        return jsonify(ok=True, scenarios=TWIN_SCENARIOS)

    @app.post("/api/twin/simulate")
    def twin_simulate():
        body = _json_object() or {}
        item = next((s for s in TWIN_SCENARIOS if s["id"] == body.get("scenario")), None)
        kind = body.get("charger_type", "AC")
        if not item or kind not in ("AC", "DC"):
            return _error("Select a valid scenario and AC or DC charger", 400)
        try:
            with twin_lock:
                return jsonify(ok=True, **simulate(store, item, kind))
        except StationError as exc:
            return _error(str(exc), 409)

    @app.route("/api/demo/seed", methods=["POST"])
    def demo_seed():
        from demo import SCENARIOS, seed_demo

        scenario = "mixed"
        if request.get_data(cache=True):
            body = _json_object()
            if body is None:
                return _error("Request body must be a JSON object", 400)
            if "scenario" in body:
                scenario = body.get("scenario")
        if not isinstance(scenario, str) or not scenario.strip():
            return _error("scenario must be a non-empty string", 400)
        scenario = scenario.strip()
        known = {
            item.get("id")
            for item in SCENARIOS
            if isinstance(item, dict) and isinstance(item.get("id"), str)
        }
        if scenario not in known:
            return _error("Unknown scenario", 400)
        seeded = seed_demo(store, scenario=scenario)
        return jsonify({"ok": True, "seeded": seeded})

    @app.route("/api/demo/clear", methods=["POST"])
    def demo_clear():
        store.clear()
        return jsonify({"ok": True})

    @app.route("/api/demo/scenarios", methods=["GET"])
    def demo_scenarios():
        from demo import SCENARIOS

        scenarios = []
        for item in SCENARIOS:
            if not isinstance(item, dict):
                continue
            scenarios.append(
                {
                    "id": str(item.get("id") or ""),
                    "title": str(item.get("title") or ""),
                    "description": str(item.get("description") or ""),
                    "expected": str(item.get("expected") or ""),
                }
            )
        return jsonify({"ok": True, "scenarios": scenarios})

    # -- station management -------------------------------------------------

    @app.route("/api/stations", methods=["POST"])
    def station_create():
        body = _json_object()
        if body is None:
            return _error("Request body must be a JSON object", 400)
        try:
            station = store.create_station(body.get("id"), body.get("name"))
        except StationError as exc:
            return _error(exc, exc.status)
        return jsonify({"ok": True, "station": station}), 201

    @app.route("/api/stations/<station_id>/chargers", methods=["POST"])
    def station_charger_create(station_id):
        body = _json_object()
        if body is None:
            return _error("Request body must be a JSON object", 400)
        try:
            charger = store.register_charger(
                station_id,
                body.get("id"),
                label=body.get("label", ""),
                bay=body.get("bay", ""),
            )
        except StationError as exc:
            return _error(exc, exc.status)
        return jsonify({"ok": True, "charger": charger}), 201

    # -- error handling -----------------------------------------------------

    @app.errorhandler(RequestEntityTooLarge)
    def too_large(_exc):
        return _error("Request body too large (max 32 MB)", 413)

    @app.errorhandler(HTTPException)
    def http_error(exc):
        if request.path.startswith("/api/") or request.path.startswith("/uploads/"):
            return _error(exc.description or exc.name, exc.code or 500)
        return exc.get_response()

    @app.errorhandler(Exception)
    def unexpected_error(exc):
        if isinstance(exc, HTTPException):
            return http_error(exc)
        app.logger.exception("Unhandled error on %s", request.path)
        if request.path.startswith("/api/") or request.path.startswith("/uploads/"):
            return _error("Internal server error", 500)
        raise exc

    return app


def main():
    port_raw = os.environ.get("PORT", "8000")
    try:
        port = int(port_raw)
    except (TypeError, ValueError):
        port = 8000
    app = create_app()
    app.run(host="127.0.0.1", port=port, threaded=True, debug=False, use_reloader=False)


if __name__ == "__main__":
    main()
