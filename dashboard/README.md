# SE-3 EV Charger Diagnostic Console

A local dark-theme triage board for public EV chargers in Malaysia, collecting telemetry, charger state and evidence images to show who must act, how urgently and what to do first. Python 3.10+ and Flask 3.x only, with no CDN or build step.

## Run

On Windows, double-click `start_dashboard.cmd` if Flask is already available. It checks for a virtual environment in this folder, then in its parent, before using the system Python. Keep the window open while using the console. Press Ctrl+C to stop.

```powershell
cd dashboard_alt
pip install -r requirements.txt
python app.py
```

Open `http://127.0.0.1:8000`. `PORT` overrides 8000. The page starts empty.

## Manage stations

1. Choose **Add station** and enter a unique station ID and name.
2. In that station, choose **Add charger**. Enter the charger ID used by the device. Bay and label are optional. A newly registered charger waits for its first report.
3. If a device has already reported, use its exact unassigned ID to attach the existing record to the station. The console retains its readings and links active alerts to the station. A charger can belong to only one station.

**Load demo data** opens a scenario preview. Choose normal operation, a mixed incident or a single fault. Review the expected result before loading. Loading a scenario replaces all in-memory stations, chargers, diagnostic units, alerts, events and image records. **Clear** and server restarts also remove these records.

Hardware and ML integration guides are available in [English](DEVICE_INTEGRATION.en.md) and [简体中文](DEVICE_INTEGRATION.zh-CN.md).

## Tests

```powershell
python -m unittest discover -s tests -v
python tests/test_telegram_mock.py
```

The mock uses `TELEGRAM_API_BASE` and needs no live token.

## HTTP summary

Errors are `{"error": "<message>"}`.

| Method | Path | Purpose |
|---|---|---|
| GET | `/`, `/api/health`, `/api/state` | Page, health, full snapshot |
| GET | `/api/stream` | SSE `state` signal, 5 s polling fallback |
| GET | `/uploads/<file>` | Evidence image |
| POST | `/api/stations`, `/api/stations/<station_id>/chargers` | Create a station, then register or claim a charger |
| GET | `/api/demo/scenarios` | Read descriptions and expected outcomes before loading |
| POST | `/api/units/<id>/telemetry` | Unit heartbeat, 201 |
| POST | `/api/chargers/<id>/state` | Charger state and fault, 201 |
| POST | `/api/units/<id>/images` | Multipart `image` or base64 JSON, 201 |
| POST | `/api/alerts/<id>/ack` | Acknowledge an open alert |
| POST | `/api/alerts/<id>/telegram` | Resend alert report |
| GET | `/api/telegram/status` | Bot and listener status |
| POST/DELETE | `/api/telegram/config`, `/api/telegram/bind-code` | Connect or disconnect, generate or cancel a code |
| POST | `/api/telegram/chats`, `/api/telegram/test` | Add a chat or send a test |
| DELETE | `/api/telegram/chats/<chat_id>` | Unbind a chat |
| POST | `/api/diagnosis/run` | Placeholder diagnosis |
| POST | `/api/demo/seed`, `/api/demo/clear` | Demo data |

## Simple reporting example

```powershell
$body = '{"status":"faulted","site":"KL Sentral","fault":{"class":"supply_trip","title":"Charger supply tripped","severity":"critical"},"recommended_action":{"role":"Authorised electrician","urgency":"immediate","steps":["Do not reset the breaker. Send an authorised electrician."]}}'
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/chargers/C-09/state -ContentType application/json -Body $body
```

Repeat posts do not duplicate an open or acked alert. Posting `available` resolves alerts for that charger.

## Telegram setup

Open the Telegram Fault Reports panel, paste a BotFather token and choose **Save & connect**. The token sits in plaintext at `data/telegram.json` (gitignored) and is never returned by any API. Generate a 6-character bind code and open the deep link, or send `/bind <code>` to the bot. Pasting a chat id also works. Commands are `/start`, `/bind`, `/unbind`, `/status`, `/test` and `/help`. Reports send on raise, ack and resolve, while manual **Send to Telegram** sends synchronously. Changing the token or disconnecting clears chats and bind codes.

Use `TELEGRAM_CONFIG` for a custom local file, `TELEGRAM_API_BASE` for a mock server, and `CONSOLE_URL` to include a link in reports. Use demo data only with an unbound or test bot. Loading it replaces current readings and may send simulated alerts.

## Differences and changes

- Alert dedupe covers `open` and `acked`, so a faulted post after an ack creates no new alert.
- Freshness is new. Units are live within 90 s of `last_seen`, otherwise stale, and stale units dim their charger.
- Evidence appears on alert cards and in an image gallery. The snapshot includes a top-level `images` array capped at 50.
- Vision and diagnosis are explicit placeholders, labeled `placeholder` and `pending_model` with confidence `null`.
- Automatic hooks are asynchronous and ingestion never waits on Telegram. Manual sends are synchronous.
- Fault count tracks chargers reporting `faulted`. Only `open` alerts await acknowledgement. An `acked` alert remains active until recovery, and resolved items stay in the queue.

## Limits

v1 is a local, unauthenticated console on `127.0.0.1` only. It is not production-ready and must not be exposed to the internet without auth, TLS, CSRF protection and rate limits. Telemetry, chargers, alerts, events and images are in memory and lost on restart, except Telegram config. Caps are 200 events, 100 alerts and 50 snapshot images. Uploads allow 32 MB and a `.jpg .jpeg .png .bmp .webp .tif .tiff` whitelist. There is no OCPP, map, SMS or Telegram ack support.

Only the upload index is held in memory. Clearing the console or restarting it leaves evidence files under `data/uploads/` on disk. Review and remove them manually according to site policy. The bot's `/test` command replies to the requesting chat. The operator's test button addresses bound chats.

## Open questions

1. Telegram acknowledgements are out of scope for v1.
2. A resolved alert is raised again if the charger keeps posting the same fault, keeping recurrence visible. Field data should confirm this.
3. Station grouping is available for every fleet size. Registration is in memory.
4. The 90 s freshness window and 25% battery warning are named constants and need field-data tuning.
