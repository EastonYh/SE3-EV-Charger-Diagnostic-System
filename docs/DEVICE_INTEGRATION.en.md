# SE-3 EV Charger Diagnostic Console Device Integration Guide

This guide is for embedded developers connecting diagnostic-unit firmware to the SE-3 console. The console is an English Flask application with no login or authentication; data lives in process memory and is lost on restart. Every curl below is copy-ready. Examples use station `ST-KL` (KL Sentral), charger `C-09` (Bay 9), unit `U-009`, and fault `supply_trip`.

## 1. Connection and transport conventions

The service listens only on loopback, `http://127.0.0.1:8000` by default. Set `PORT` to change the port; it never binds `0.0.0.0`. On POSIX (Linux/macOS), running `python app.py` without `PORT` listens on 8000; for a preview or demo, start it on 8010 with `PORT=8010 python app.py`. On Windows, `start_dashboard.cmd` also defaults to 8000; for a preview run `set PORT=8010` in cmd (or `$env:PORT=8010` in PowerShell) before `python app.py`. Commands below use 8000; replace the port when using 8010. The unit must run on the Flask host and run curl there. If the unit is on another machine, set up a secure tunnel and use the local forwarded port.

```sh
ssh -N -L 8000:127.0.0.1:8000 user@console-host
curl -sS http://127.0.0.1:8000/api/health
```

The health check returns `ok`, the server UTC time, and the version:

```json
{
  "ok": true,
  "time": "2026-12-18T02:20:00+00:00",
  "version": "0.2.0"
}
```

Do not map port 8000 to the public internet or a LAN. The service has no authentication and no TLS; anyone who can reach the port can change state, read images, and trigger Telegram notifications. In production, place it behind a reverse proxy with identity checks on a trusted intranet. That is a deployment change, not a current capability.

The protocol is HTTP/1.1. Request and response bodies are UTF-8 JSON, except image downloads. Send `Content-Type: application/json` explicitly on requests with JSON bodies. Telemetry and state endpoints parse JSON even without that header, but the base64 image endpoint requires `application/json` or `application/octet-stream`, and multipart endpoints require `multipart/form-data`. Timestamps are generated server-side in UTC ISO 8601 with seconds, for example `2026-12-18T02:31:07+00:00`; units must not send their own.

The request-body limit is 32 MiB (`MAX_CONTENT_LENGTH`, matching the image read limit). Larger bodies return 413 `{"ok":false,"error":"Request body too large (max 32 MB)"}`. Errors always use `{"ok":false,"error":"..."}`. Common statuses: 400 (body is not a JSON object, or an ID/text field is invalid), 404 (station or alert not found), 409 (duplicate), 413 (too large), 500 (server error). Unknown `/api/` paths also return JSON errors.

Entity IDs must match `^[A-Za-z0-9_-]{1,64}$`, at most 64 characters. Station IDs are unique among stations; charger IDs are unique across all stations and cannot be registered to two stations.

## 2. Create a station, then a charger

Create a station with `POST /api/stations`. `name` is required, 1 to 100 characters after trimming, and must not match an existing name case-insensitively. Success returns 201.

```sh
curl -sS -X POST http://127.0.0.1:8000/api/stations \
  -H 'Content-Type: application/json' \
  -d '{"id":"ST-KL","name":"KL Sentral"}'
```

```json
{
  "ok": true,
  "station": {
    "id": "ST-KL",
    "name": "KL Sentral"
  }
}
```

Adding a charger to a missing station returns 404 `{"ok":false,"error":"Station not found"}`. An invalid station ID returns 400 `{"ok":false,"error":"station id must match ^[A-Za-z0-9_-]{1,64}$"}` and an invalid charger ID returns 400 `{"ok":false,"error":"charger id must match ^[A-Za-z0-9_-]{1,64}$"}`; a missing or non-string name, an empty name, and a name over 100 characters return 400 `name is required and must be a string`, `name must not be empty`, and `name must be at most 100 characters` respectively. Duplicates return 409, for example `{"ok":false,"error":"Station ST-KL already exists"}` or `{"ok":false,"error":"Station name already exists"}`. Path `station_id` is checked only for existence; if absent, the result is 404.

Register a charger under a station with `POST /api/stations/<station_id>/chargers`. The body requires `id`; `label` and `bay` are optional, and when non-empty both must be strings of at most 80 characters. A wrong type returns 400 (for example `label must be a string` or `bay must be a string`); an over-long value returns 400 (for example `label must be at most 80 characters` or `bay must be at most 80 characters`). A new charger starts with `status` `unknown`, `last_seen` and `updated_at` `null`. Its `site` is the station name; if `bay` is present, append a space, an em dash (U+2014), a space, and the bay value.

```sh
curl -sS -X POST http://127.0.0.1:8000/api/stations/ST-KL/chargers \
  -H 'Content-Type: application/json' \
  -d '{"id":"C-09","label":"AC 7 kW","bay":"Bay 9"}'
```

```json
{
  "ok": true,
  "charger": {
    "id": "C-09",
    "site": "KL Sentral — Bay 9",
    "label": "AC 7 kW",
    "station_id": "ST-KL",
    "bay": "Bay 9",
    "status": "unknown",
    "metrics": {},
    "fault": null,
    "recommended_action": null,
    "last_seen": null,
    "updated_at": null
  }
}
```

Registering the same charger ID again returns 409 `{"ok":false,"error":"Charger C-09 is already registered"}` if that charger already belongs to a station, in any station. If the charger only reported state while unregistered (`station_id` `null`), the same call claims it: it returns 201 and attaches the existing record to this station instead of returning 409. Duplicate station IDs also return 409, and so do duplicate station names. Retrying station or charger creation after a timeout is safe; on 409, read `/api/state` once to confirm the object exists. Do not retry a 400. When `bay` is empty, `site` is just the station name.

## 3. Device reporting

Use `POST /api/units/<unit_id>/telemetry` for heartbeats and telemetry; success returns 201. The first report creates the unit: `id` comes from the path and is trimmed to 80 characters, `status` is fixed to `online`, and `first_seen` and `last_seen` are server-written. Only `charger_id`, `firmware`, and the defined fields inside the four nested objects `power`, `link`, `camera`, and `vitals` are recognised; unknown fields (unknown top-level scalars and unknown nested keys) and wrong-typed values are ignored and not echoed. The unit links to a charger via `charger_id`; send it on the first heartbeat. Without it, the unit is first created unlinked, and a later telemetry report can add the link; `charger_id` need not name an existing charger.

```sh
curl -sS -X POST http://127.0.0.1:8000/api/units/U-009/telemetry \
  -H 'Content-Type: application/json' \
  -d '{
    "charger_id": "C-09",
    "firmware": "0.1.0",
    "power": {"source": "mains", "battery_pct": 96, "input_voltage_v": 231.2},
    "link": {"lte_signal_dbm": -68, "carrier": "CelcomDigi", "transport": "lte"},
    "camera": {"state": "ok", "frames": 1204},
    "vitals": {"mcu_temp_c": 43.1, "uptime_s": 51240}
  }'
```

```json
{
  "ok": true,
  "unit": {
    "id": "U-009",
    "charger_id": "C-09",
    "status": "online",
    "firmware": "0.1.0",
    "first_seen": "2026-12-18T02:31:07+00:00",
    "battery_pct": 96,
    "power_source": "mains",
    "lte_signal_dbm": -68,
    "carrier": "CelcomDigi",
    "camera_state": "ok",
    "mcu_temp_c": 43.1,
    "uptime_s": 51240,
    "input_voltage_v": 231.2,
    "camera_frames": 1204,
    "transport": "lte",
    "last_seen": "2026-12-18T02:31:07+00:00"
  }
}
```

`power.source` accepts only `mains`, `battery`, `unknown`; battery percentage is clamped to 0-100. `camera.state` accepts only `ok`, `degraded`, `offline`, `unknown`. Units and chargers each have their own independent `last_seen`: a unit's is refreshed only by telemetry, a charger's only by reports to `/api/chargers/<charger_id>/state`. The front end checks them separately and marks either one stale after more than 90 seconds without its own report; a telemetry heartbeat never rewrites a charger's `last_seen` or status. When a linked unit is stale, the UI only adds a note to the charger and lowers its sort order; the charger's own `last_seen` is not treated as expired because of it. Send unit heartbeats every 30-60 seconds, at least once per 90 seconds, and report charger state on a similar cadence. No extra endpoint is needed to stop a heartbeat; the UI shows stale automatically.

Charger status and faults use `POST /api/chargers/<charger_id>/state`, which returns 201. It works for registered and unregistered chargers alike: the first report from an unregistered charger creates an unassigned record with `station_id` `null` and `bay` an empty string, taking `site` from the report; a registered charger keeps its ownership, `bay`, and `site`, and report `site` is ignored. The example below assumes `C-09` was registered under `ST-KL` (Bay 9) as in Section 2, so the normal charging report returns `station_id` `ST-KL` and `bay` `Bay 9`.

```sh
curl -sS -X POST http://127.0.0.1:8000/api/chargers/C-09/state \
  -H 'Content-Type: application/json' \
  -d '{
    "site": "KL Sentral — Bay 9",
    "label": "AC 7 kW",
    "status": "charging",
    "metrics": {"power_w": 6820, "voltage_v": 231.4, "current_a": 29.5, "plugged": true, "screen": "normal"}
  }'
```

```json
{
  "ok": true,
  "charger": {
    "id": "C-09",
    "site": "KL Sentral — Bay 9",
    "label": "AC 7 kW",
    "station_id": "ST-KL",
    "bay": "Bay 9",
    "status": "charging",
    "metrics": {
      "power_w": 6820,
      "voltage_v": 231.4,
      "current_a": 29.5,
      "plugged": true,
      "screen": "normal"
    },
    "fault": null,
    "recommended_action": null,
    "last_seen": "2026-12-18T02:35:20+00:00",
    "updated_at": "2026-12-18T02:35:20+00:00"
  }
}
```

If a charger reported state while unregistered and later needs a station, call the station charger endpoint with the same ID to claim it. Claiming keeps reported `status`, `metrics`, `fault`, and `last_seen`, writes `station_id`, `bay`, and the new `site`, and overwrites `label` only when registration supplies a non-empty value. Active alerts (`open`/`acked`) follow the charger to the new station and site; closed alerts keep their original location. Later reports cannot change a registered charger's ownership or `site`; report `site` is ignored. A successful claim returns 201 and the record, with the charger-creation response shape but the actual pre-claim status values.

For a fault report, set `status` to `faulted` and provide `fault` with `class`, `title`, `summary`, `severity`, and `evidence`. `evidence` is a string array, at most 50 entries of at most 1000 characters each. `recommended_action` contains `role`, `urgency` (`immediate`, `soon`, `advisory`), and `steps`, a string array. Missing `class` defaults to `unknown`; missing `severity` defaults to `major` (provided `fault` has at least one usable field; an empty object means no fault). Only `faulted` with a valid `fault` raises an alert. There is at most one `open` or `acked` alert per charger and fault class; repeated reports add none, and a new alert appears only after recovery or with a different class. The authoritative `supply_trip` action text lives in `diagnosis/engine.py`; the report below follows it.

```sh
curl -sS -X POST http://127.0.0.1:8000/api/chargers/C-09/state \
  -H 'Content-Type: application/json' \
  -d '{
    "status": "faulted",
    "metrics": {"power_w": 0, "voltage_v": 0, "current_a": 0, "plugged": true, "screen": "black"},
    "fault": {
      "class": "supply_trip",
      "title": "Charger supply tripped",
      "summary": "Site voltage is live at 231 V while the charger reads 0 V; the charger supply breaker has tripped.",
      "severity": "critical",
      "evidence": ["site_voltage: 231 V", "charger_voltage: 0 V", "site_peer: live"]
    },
    "recommended_action": {
      "role": "Authorised electrician",
      "urgency": "immediate",
      "steps": [
        "Do not reset the breaker; keep the bay clear and mark the charger out of service.",
        "Send an authorised electrician to test the charger supply and isolate the fault.",
        "Restore power only after the electrician confirms the supply is safe."
      ]
    }
  }'
```

```json
{
  "ok": true,
  "charger": {
    "id": "C-09",
    "site": "KL Sentral — Bay 9",
    "label": "AC 7 kW",
    "station_id": "ST-KL",
    "bay": "Bay 9",
    "status": "faulted",
    "metrics": {
      "power_w": 0,
      "voltage_v": 0,
      "current_a": 0,
      "plugged": true,
      "screen": "black"
    },
    "fault": {
      "class": "supply_trip",
      "title": "Charger supply tripped",
      "summary": "Site voltage is live at 231 V while the charger reads 0 V; the charger supply breaker has tripped.",
      "severity": "critical",
      "evidence": [
        "site_voltage: 231 V",
        "charger_voltage: 0 V",
        "site_peer: live"
      ]
    },
    "recommended_action": {
      "role": "Authorised electrician",
      "urgency": "immediate",
      "steps": [
        "Do not reset the breaker; keep the bay clear and mark the charger out of service.",
        "Send an authorised electrician to test the charger supply and isolate the fault.",
        "Restore power only after the electrician confirms the supply is safe."
      ]
    },
    "last_seen": "2026-12-18T02:40:02+00:00",
    "updated_at": "2026-12-18T02:40:02+00:00"
  }
}
```

Alerts appear in `/api/state` under `alerts` with `id` (random `al-` plus 8 hex digits), `charger_id`, `station_id`, `site`, `fault_class`, `title`, `summary`, `severity`, `evidence`, `action`, `raised_at`, and `status`. `acked_at` and `acked_by` are present from creation as `null` and filled in on acknowledgement; `resolved_at` is added on resolution. `action` is a copy of the charger's `recommended_action` at the time the alert was raised.

Acknowledge an alert with `POST /api/alerts/<alert_id>/ack`, before it is resolved. `by` is optional, defaults to `operator`, and is capped at 80 characters after trimming. Only an `open` alert becomes `acked`, with `acked_at` and `acked_by` written. Acknowledging an already `acked` alert returns 200 without changing fields; a `resolved` alert is untouched; an unknown alert returns 404 `{"ok":false,"error":"Alert not found"}`. Acknowledgement does not resolve; recovery still needs a non-faulted charger report.

```sh
curl -sS -X POST http://127.0.0.1:8000/api/alerts/al-1a2b3c4d/ack \
  -H 'Content-Type: application/json' -d '{"by":"technician-01"}'
```

```json
{
  "ok": true,
  "alert": {
    "id": "al-1a2b3c4d",
    "charger_id": "C-09",
    "station_id": "ST-KL",
    "site": "KL Sentral — Bay 9",
    "fault_class": "supply_trip",
    "title": "Charger supply tripped",
    "summary": "...",
    "severity": "critical",
    "evidence": [
      "site_voltage: 231 V",
      "charger_voltage: 0 V",
      "site_peer: live"
    ],
    "action": {
      "role": "Authorised electrician",
      "urgency": "immediate",
      "steps": [
        "..."
      ]
    },
    "raised_at": "2026-12-18T02:40:02+00:00",
    "status": "acked",
    "acked_at": "2026-12-18T02:46:30+00:00",
    "acked_by": "technician-01"
  }
}
```

To recover, post any non-`faulted` status. The service clears `fault` and `recommended_action` and sets every `open` or `acked` alert for that charger to `resolved` with `resolved_at`.

```sh
curl -sS -X POST http://127.0.0.1:8000/api/chargers/C-09/state \
  -H 'Content-Type: application/json' \
  -d '{"status":"available","metrics":{"power_w":0,"voltage_v":231.2,"current_a":0,"plugged":false,"screen":"normal"}}'
```

```json
{
  "ok": true,
  "charger": {
    "id": "C-09",
    "site": "KL Sentral — Bay 9",
    "label": "AC 7 kW",
    "station_id": "ST-KL",
    "bay": "Bay 9",
    "status": "available",
    "metrics": {
      "power_w": 0,
      "voltage_v": 231.2,
      "current_a": 0,
      "plugged": false,
      "screen": "normal"
    },
    "fault": null,
    "recommended_action": null,
    "last_seen": "2026-12-18T02:52:11+00:00",
    "updated_at": "2026-12-18T02:52:11+00:00"
  }
}
```

`status` accepts only `available`, `charging`, `preparing`, `suspended`, `faulted`, `offline`, and `unknown`; any other value is ignored and the previous status kept. Repeating the same status refreshes only `last_seen` and `updated_at` and creates no duplicate event or alert, so state reports and heartbeats can be retried safely.

## 4. Image evidence and vision prediction

Upload images to `POST /api/units/<unit_id>/images`. The unit ID need not exist beforehand; success returns 201. In multipart form, use field `image`; the filename must have an allowed extension: `.jpg`, `.jpeg`, `.png`, `.bmp`, `.webp`, `.tif`, or `.tiff`. `meta` is an optional form field holding a JSON object string (if it fails to parse or is not an object, it is treated as an empty object).

```sh
curl -sS -X POST http://127.0.0.1:8000/api/units/U-009/images \
  -F 'image=@photo.jpg;type=image/jpeg' \
  -F 'meta={"charger_id":"C-09","captured_at":"2026-12-18T02:39:50Z","camera":"front"}'
```

```json
{
  "ok": true,
  "image": {
    "image_id": "a1b2c3d4e5f6",
    "unit_id": "U-009",
    "filename": "a1b2c3d4e5f6.jpg",
    "url": "/uploads/a1b2c3d4e5f6.jpg",
    "received_at": "2026-12-18T02:41:15+00:00",
    "content_type": "image/jpeg",
    "meta": {
      "charger_id": "C-09",
      "captured_at": "2026-12-18T02:39:50Z",
      "camera": "front"
    }
  },
  "prediction": {
    "status": "pending_model",
    "model": "placeholder-vision@0.0.0",
    "labels": [],
    "latency_ms": 0.012,
    "note": "Placeholder vision model: evidence images are stored but not analysed until a real model is wired in."
  }
}
```

The JSON form uses `image_base64`: raw base64 or a data URI such as `data:image/jpeg;base64,`. The server strips the prefix and ignores whitespace. Files from this path always get the `.jpg` extension. `meta` must be an optional object; the sanitizer keeps at most 50 keys, drops keys over 80 characters or non-string keys, truncates strings to 500 characters, keeps at most 20 scalar list items, and drops nested objects, which are never echoed. When `meta` is an empty object, the response omits the `meta` field. The literal below sends raw base64 without the data URI prefix and is a 1x1 JPEG; prefixing the same characters with `data:image/jpeg;base64,` also works.

```sh
curl -sS -X POST http://127.0.0.1:8000/api/units/U-009/images \
  -H 'Content-Type: application/json' \
  -d '{"image_base64":"/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRofHh0aHBwgJC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPC4zNDL/wAALCAABAAEBAREA/8QAFAABAAAAAAAAAAAAAAAAAAAACf/EABQQAQAAAAAAAAAAAAAAAAAAAAD/2gAIAQEAAD8AKp//2Q==","meta":{"charger_id":"C-09","source":"firmware"}}'
```

```json
{
  "ok": true,
  "image": {
    "image_id": "7c8d9e0f1a2b",
    "unit_id": "U-009",
    "filename": "7c8d9e0f1a2b.jpg",
    "url": "/uploads/7c8d9e0f1a2b.jpg",
    "received_at": "2026-12-18T02:42:30+00:00",
    "content_type": "image/jpeg",
    "meta": {
      "charger_id": "C-09",
      "source": "firmware"
    }
  },
  "prediction": {
    "status": "pending_model",
    "model": "placeholder-vision@0.0.0",
    "labels": [],
    "latency_ms": 0.009,
    "note": "Placeholder vision model: evidence images are stored but not analysed until a real model is wired in."
  }
}
```

Missing fields or bad formats return 400, for example `{"ok":false,"error":"Missing form field 'image'"}` and `{"ok":false,"error":"Image filename is required"}` (multipart), `{"ok":false,"error":"image_base64 is required"}` (JSON), `{"ok":false,"error":"Unsupported image extension; allowed: .jpg .jpeg .png .bmp .webp .tif .tiff"}`, and `{"ok":false,"error":"image_base64 is not valid base64"}`. An empty multipart file returns `{"ok":false,"error":"Image file is empty"}`; empty decoded JSON data returns `{"ok":false,"error":"Image data is empty"}`. Bodies over 32 MiB, or base64 decoding past the limit, return 413. `image_id` is 12 lowercase hex characters and the filename is that ID plus the extension. Image records are capped at the newest 200; `/api/state` `images` lists only the newest 50.

Fetch images with `GET /uploads/<filename>`, for example:

```sh
curl -sS -D - -o C-09.jpg http://127.0.0.1:8000/uploads/7c8d9e0f1a2b.jpg
```

Replace the entire `/uploads/…` path with `image.url` from your upload response. Each upload generates a new filename.

Success returns the raw bytes and the key response headers below (`Date`, `Server`, and similar are added by the server); the file is 160 bytes:

```text
HTTP/1.1 200 OK
Content-Type: image/jpeg
Content-Length: 160
Cache-Control: no-store
X-Content-Type-Options: nosniff
Content-Disposition: inline; filename="7c8d9e0f1a2b.jpg"
```

A filename not matching 12 hex digits plus a whitelisted extension, or a missing file, returns 404 JSON `{"ok":false,"error":"Not found"}`.

Vision inference currently runs in-process. Flask route `unit_images` picks `_ingest_image_multipart` or `_ingest_image_json`; both call `_store_upload`. That function writes bytes to the upload directory (default `data/uploads/`), generates `image_id`, `filename`, `url`, and `meta` via `_safe_meta`, then calls `_run_inference(target, meta)` outside the store lock. `_run_inference` runs `raw = get_model().predict(image_path, meta)`. `get_model()` in `ml/inference.py` returns a process-wide singleton loaded on first use; `image_path` is an on-disk `Path` and `meta` the cleaned dict. Today `get_model()` returns `PlaceholderVision`, whose `predict` does no image analysis and always returns status `pending_model`, model `placeholder-vision@0.0.0`, empty `labels`, and a note; it never invents labels or confidence. `_run_inference` catches all exceptions and turns them into `{"status":"error","model":"unknown","labels":[],"latency_ms":...,"note":"Vision model failed: ..."}`, so model failure never fails the upload. `_sanitize_prediction` then normalizes: `status` is only `ok`, `pending_model`, or `error`; `labels` holds at most 100 entries; `confidence` is kept only when finite, `bbox` only when four numbers. Finally `store.record_image` stores the record and broadcasts an event. The code exists, but no real vision model is wired in and there is no standalone ML HTTP service. Model output appears only in the upload response's `prediction` and the state snapshot image summary; it never creates alerts or changes charger state.

The example below runs from the project root in the same Python interpreter as the Flask process, calling `get_model().predict` and `diagnose` directly. It needs no HTTP service and makes no network request; the path should point to an image already uploaded to `data/uploads/`, and `latency_ms` can vary slightly between runs:

```python
import json
from pathlib import Path

from diagnosis.engine import diagnose
from ml.inference import get_model

prediction = get_model().predict(
    Path("data/uploads/7c8d9e0f1a2b.jpg"),
    {"charger_id": "C-09"},
)
result = diagnose({
    "fault_class": " supply_trip ",
    "evidence": ["site_voltage: 231 V"],
    "vision": prediction,
    "telemetry": {"metrics": {"power_w": 0}},
})
print(json.dumps(prediction, ensure_ascii=False, indent=2))
print(json.dumps(result, ensure_ascii=False, indent=2))
```

`prediction` result:

```json
{
  "status": "pending_model",
  "model": "placeholder-vision@0.0.0",
  "labels": [],
  "latency_ms": 0.0,
  "note": "Placeholder vision model: evidence images are stored but not analysed until a real model is wired in."
}
```

`result` result:

```json
{
  "status": "placeholder",
  "fault_class": "supply_trip",
  "severity": "critical",
  "confidence": null,
  "disposition": {
    "role": "Authorised electrician",
    "urgency": "immediate",
    "steps": [
      "Do not reset the breaker; keep the bay clear and mark the charger out of service.",
      "Send an authorised electrician to test the charger supply and isolate the fault.",
      "Restore power only after the electrician confirms the supply is safe."
    ]
  },
  "note": "Placeholder diagnosis: the rule engine and vision fusion are not wired yet. The fault class is echoed from the evidence and severity / disposition are static table values; no confidence was computed."
}
```

## 5. Reading state, event stream, and operator actions

`GET /api/state` returns the full snapshot with top-level `meta`, `chargers`, `stations`, `units`, `alerts`, `events`, `images`, and `telegram`. `meta.counts` counts only `chargers`, `units`, and `alerts_open`; `meta.vision` describes the model. `stations` is an array of `{id,name}`. Every charger carries `station_id`, `null` when unassigned. At most 60 events and 100 alerts are returned.

```sh
curl -sS http://127.0.0.1:8000/api/state
```

```json
{
  "meta": {
    "name": "EV Charger Diagnostic Console",
    "version": "0.2.0",
    "started_at": "2026-12-18T02:20:00+00:00",
    "now": "2026-12-18T02:45:10+00:00",
    "counts": {
      "chargers": 2,
      "units": 1,
      "alerts_open": 1
    },
    "vision": {
      "name": "placeholder-vision",
      "version": "0.0.0",
      "loaded": true,
      "state": "placeholder",
      "note": "Placeholder vision model: evidence images are stored but not analysed until a real model is wired in."
    }
  },
  "chargers": [
    {
      "id": "C-08",
      "site": "Sunway — Lot 3",
      "label": "",
      "station_id": null,
      "bay": "",
      "status": "available",
      "metrics": {},
      "fault": null,
      "recommended_action": null,
      "last_seen": "2026-12-18T02:44:55+00:00",
      "updated_at": "2026-12-18T02:44:55+00:00"
    },
    {
      "id": "C-09",
      "site": "KL Sentral — Bay 9",
      "label": "AC 7 kW",
      "station_id": "ST-KL",
      "bay": "Bay 9",
      "status": "faulted",
      "metrics": {
        "power_w": 0,
        "voltage_v": 0,
        "current_a": 0,
        "plugged": true,
        "screen": "black"
      },
      "fault": {
        "class": "supply_trip",
        "title": "Charger supply tripped",
        "summary": "...",
        "severity": "critical",
        "evidence": [
          "site_voltage: 231 V",
          "charger_voltage: 0 V",
          "site_peer: live"
        ]
      },
      "recommended_action": {
        "role": "Authorised electrician",
        "urgency": "immediate",
        "steps": [
          "..."
        ]
      },
      "last_seen": "2026-12-18T02:40:02+00:00",
      "updated_at": "2026-12-18T02:40:02+00:00"
    }
  ],
  "stations": [
    {
      "id": "ST-KL",
      "name": "KL Sentral"
    }
  ],
  "units": [
    {
      "id": "U-009"
    }
  ],
  "alerts": [
    {
      "id": "al-1a2b3c4d",
      "charger_id": "C-09",
      "station_id": "ST-KL",
      "site": "KL Sentral — Bay 9",
      "fault_class": "supply_trip",
      "title": "Charger supply tripped",
      "severity": "critical",
      "evidence": [
        "site_voltage: 231 V",
        "charger_voltage: 0 V",
        "site_peer: live"
      ],
      "action": {
        "role": "Authorised electrician",
        "urgency": "immediate",
        "steps": [
          "..."
        ]
      },
      "raised_at": "2026-12-18T02:40:02+00:00",
      "status": "open",
      "acked_at": null,
      "acked_by": null
    }
  ],
  "events": [],
  "images": [],
  "telegram": {}
}
```

This snapshot is abridged: in a real response `units`, `alerts`, `images`, and `telegram` carry their complete fields, `events` would include records from earlier calls, and each `images` entry holds only the summary fields `image_id`, `unit_id`, `url`, `received_at`, `prediction_status`, and `labels`. `GET /api/stream` is SSE (`text/event-stream`). On connect it first sends `retry: 3000` and `event: connected`; every state change then sends `event: state` with `data` a JSON object containing `topic` and a `reason` of `station`, `charger`, `unit`, `alert`, `image`, or `clear`. When idle it sends a `: keep-alive` comment every 15 seconds. There are no event IDs and no replay; after a disconnect, fetch `/api/state` again.

```sh
curl -sS -N http://127.0.0.1:8000/api/stream
```

```text
retry: 3000

event: connected
data: {"topic": "connected", "time": "2026-12-18T02:45:00+00:00"}

event: state
data: {"topic": "state", "reason": "charger"}

: keep-alive
```

Alert acknowledgement uses `POST /api/alerts/<alert_id>/ack` and must happen before resolution; field rules and a request example are in Section 3. Acknowledgement does not recover an alert; a non-faulted charger report resolves it and sets every `open` and `acked` alert for that charger to `resolved`.

The diagnosis endpoint is `POST /api/diagnosis/run`. The body must be a JSON object. The front end sends `fault_class`, `evidence`, `vision`, and `telemetry`; the server reads only the `fault_class` string and ignores the rest. Known fault classes: `emergency_stop`, `supply_trip`, `cable_damage`, `screen_frozen`, `hardware_fault`, `cable_drop`, `internet_loss`.

```sh
curl -sS -X POST http://127.0.0.1:8000/api/diagnosis/run \
  -H 'Content-Type: application/json' \
  -d '{"fault_class":"supply_trip","evidence":["site_voltage: 231 V","charger_voltage: 0 V","site_peer: live"],"vision":{"labels":[],"status":"pending_model"},"telemetry":{"metrics":{"power_w":0,"voltage_v":0},"units":[]}}'
```

```json
{
  "ok": true,
  "result": {
    "status": "placeholder",
    "fault_class": "supply_trip",
    "severity": "critical",
    "confidence": null,
    "disposition": {
      "role": "Authorised electrician",
      "urgency": "immediate",
      "steps": [
        "Do not reset the breaker; keep the bay clear and mark the charger out of service.",
        "Send an authorised electrician to test the charger supply and isolate the fault.",
        "Restore power only after the electrician confirms the supply is safe."
      ]
    },
    "note": "Placeholder diagnosis: the rule engine and vision fusion are not wired yet. The fault class is echoed from the evidence and severity / disposition are static table values; no confidence was computed."
  }
}
```

`diagnose(evidence)` takes the request-body object and returns the `result` above. It does one step: read `evidence.get("fault_class")`, strip whitespace, lowercase. A static-table match supplies `severity` and `disposition`; a missing or unknown class returns `fault_class` `null`, `severity` `unknown`, and `disposition` `null`, still with HTTP 200. `confidence` is always `null`; no rule engine, vision fusion, or model is involved. A non-object body returns 400 `{"ok":false,"error":"Request body must be a JSON object"}`.

The demo data endpoint `GET /api/demo/scenarios` returns `{"ok":true,"scenarios":[{"id":"...","title":"...","description":"...","expected":"..."}]}`. All four fields are English strings; the current catalog is `mixed`, `healthy`, and the seven fault classes (9 in total), and the live endpoint is authoritative. `POST /api/demo/seed` accepts `{"scenario":"<id>"}`; an empty body or empty object equals the original default `mixed`, and the response stays `{"ok":true,"seeded":{"units":4,"chargers":4}}`. An unknown scenario returns 400 `{"ok":false,"error":"Unknown scenario"}`; a non-string or empty string returns 400 `{"ok":false,"error":"scenario must be a non-empty string"}`. Seeding first clears stations, chargers, units, alerts, events, and image records, then creates three demo stations (`ST-KL`, `ST-PJ`, `ST-SJ`) and registers four chargers (`C-01` to `C-04`) under them: `C-01` and `C-02` belong to `ST-KL`, `C-03` to `ST-PJ`, and `C-04` to `ST-SJ`. Seeded chargers therefore do belong to stations. Files on disk are untouched.

```sh
curl -sS -X POST http://127.0.0.1:8000/api/demo/seed \
  -H 'Content-Type: application/json' -d '{"scenario":"mixed"}'
```

```json
{
  "ok": true,
  "seeded": {
    "units": 4,
    "chargers": 4
  }
}
```

## 6. Proposed protocol for a future standalone model service (not implemented)

Currently Flask passes `image_path` and `meta` directly to the in-process `predict`; there is no standalone ML HTTP service, and no code calls an external model. A remote model service is only a future option, not an implemented capability. If the model is split into a separate process later, it should listen only on loopback and expose `POST /predict`. Request body: `{"image_path":"/abs/path/a1b2c3d4e5f6.jpg","meta":{"charger_id":"C-09"}}`; response: `{"status":"ok","model":"vision@0.1.0","labels":[{"label":"screen_blackout","confidence":0.94,"bbox":[0,0,640,480]}],"latency_ms":118.2}`. `status` uses only `ok`, `pending_model`, or `error`. `confidence` must be a finite number from 0 to 1, and `bbox` four numbers `[x,y,w,h]`. On failure, return `status` `error` and explain in `note`. The `RemoteVision` adapter below subclasses `VisionModel` from `ml/inference.py`, inheriting `load()`, `model_id`, `status()` and the rest of the lifecycle; only `predict` needs implementing. It only illustrates the protocol and must not be treated as a live capability; `get_model()` still returns `PlaceholderVision`, and the adapter takes effect only after replacing the model-selection logic in `ml/inference.py`.

```python
import json, urllib.request

from ml.inference import VisionModel


class RemoteVision(VisionModel):
    name = "remote-vision"
    version = "0.1.0"
    state = "ready"
    note = ""

    def predict(self, image_path, meta=None):
        body = json.dumps({"image_path": str(image_path), "meta": meta or {}}).encode("utf-8")
        request = urllib.request.Request(
            "http://127.0.0.1:8100/predict", data=body,
            headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                raw = json.loads(response.read().decode("utf-8"))
        except Exception as exc:
            return {"status": "error", "model": self.model_id, "labels": [],
                    "latency_ms": 0.0, "note": "Vision model failed: %s" % exc}
        if not isinstance(raw, dict):
            return {"status": "error", "model": self.model_id, "labels": [],
                    "latency_ms": 0.0, "note": "Expected a JSON object"}
        raw.setdefault("model", self.model_id)
        raw.setdefault("latency_ms", 0.0)
        return raw
```

To enable this adapter after deploying the service, define the class in `ml/inference.py`, omit the self-import and replace `PlaceholderVision()` in `get_model()` with `RemoteVision()`. Restart Flask. Both processes must see the same upload directory. Restrict model reads to that directory. A host without shared storage needs an authenticated transport for image bytes.

The adapter's returned dictionary still passes through `_sanitize_prediction`; invalid protocol fields are downgraded or dropped. It also never creates alerts; predictions must still become action through `/api/diagnosis/run` or a manual process.

## 7. Heartbeat, retry, and idempotency summary

Units send `/api/units/U-009/telemetry` every 30-60 seconds, and chargers report `/api/chargers/C-09/state` on a similar cadence. Units and chargers each have their own independent `last_seen`: a unit's is refreshed only by telemetry, a charger's only by `/state` reports. Either becomes stale after more than 90 seconds without its own report; a stale unit only adds a UI note and lowers its charger's sort order, and never refreshes or overwrites the charger's `last_seen` or status. Timestamps are server-written, so units need no clock sync. Retries: telemetry, charger state, and alert acknowledgement can all be resent. The server merges by ID; repeated state raises no duplicate alert, and repeated acknowledgement changes nothing. Acknowledge before recovery; once resolved, an alert cannot be acknowledged. Station and charger creation should be retried only after a connection failure or 5xx; 409 means the object exists, 400 means the request is wrong, so do not resend it unchanged. Image uploads have no idempotency key: a timeout retry creates a new image record and file, so firmware must deduplicate or accept duplicates. After SSE disconnect, reconnect using `retry: 3000` and fetch `/api/state` again. All data is in memory; a restart loses stations, chargers, alerts, image records, and events. Firmware should treat registration order and necessary historical state as rebuildable data.
