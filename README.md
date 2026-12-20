# SE-3 Remote EV Charger Fault Diagnosis System (Malaysia)

> **Status: Work in Progress (Active Iteration)**  
> All modules of this project are currently under active development and modification. Once other team members finalize their respective subsystems (non-invasive 50 Hz power detection, 5 V battery backup & 45 °C thermal cutoff, camera vision / OCR model, and ESP32 fault-logic firmware), further revisions and full hardware integration will be made in this repository.

An end-to-end **non-invasive remote fault diagnosis system** for Malaysian public AC and DC EV charging stations, combining:
1. **3D Physical Station & Enclosure Demo (`/3d-scene`)** — Interactive Three.js / Blender 3D simulation of **Sentral Plaza · EV Charging Hub** featuring the real **EVCase R4** CAD enclosure mounted on a discreet, zero-contact rear ground pole, switchable **AC Post (50×30 cm, screenless LED)** and **DC Pillar (LCD)** modes, and 8 physical fault triggers.
2. **Remote Cloud Diagnostic Dashboard (`/`)** — Clean, operator-first Flask + SSE web console receiving ESP32 → 4G LTE telemetry, running cloud multi-sensor & ML diagnosis, displaying scannable at-a-glance cards with click-for-details drawers, and dispatching role-based **Telegram Bot** alerts.

![Sentral Plaza 3D Station Overview](3d_scene/renders/01_front_discreet_ac.png)

---

## Core Modules for Team Reference & Modification

To make collaboration straightforward, the **fault diagnosis rules** and **machine vision / ML inference** logic are isolated into two dedicated files so the teammates responsible for fault logic and machine learning can inspect, reference, and modify them independently:

### 1. Charger Fault Diagnosis Rules — [`dashboard/diagnosis/engine.py`](dashboard/diagnosis/engine.py)
* **For the teammate responsible for fault logic & alert routing (Yee Thong / Fault Table owner)**:
  * **Legacy & Extended Fault Catalogues**:
    * `SEVERITY`, `FAULT_TITLES`, `DISPOSITION` — core 7 fault classes (`emergency_stop`, `supply_trip`, `cable_damage`, `screen_frozen`, `hardware_fault`, `cable_drop`, `internet_loss`).
    * `SENSOR_SEVERITY`, `SENSOR_TITLES`, `SENSOR_ACTIONS`, `CAUSES` — sensor-fusion fault classes including `station_blackout` (station-wide power outage on 5 V backup battery), `ac_led_fault` (AC optical RGB LED red error), `screen_blank` (DC blank screen with EV present), and `unit_thermal_cutoff` (≥ 45 °C battery charging cutoff).
  * **Multi-Sensor Fusion Entry Point**: `diagnose_telemetry(payload)` combines ESP32 edge fields (`power_50hz_on`, `site_mains_on`, `car_present`, `car_distance_m`, `led_rgb`, `led_pattern`, `screen_class`, `ocr_code`, `battery_temp_c`, `charging_cutoff`, `power_source`, `battery_pct`) and formats the structured diagnosis + Telegram dispatch action (`role`, `urgency`, `steps`).
  * **How to customize**: Edit the severity/title/action tables or update `diagnose_telemetry()` to match your final signed fault table (`sensor readings -> fault -> who to send`).

### 2. Machine Vision & ML Inference — [`dashboard/ml/inference.py`](dashboard/ml/inference.py)
* **For the teammate responsible for camera vision & machine learning (Qi Huang / ML owner)**:
  * **Image Vision Model Interface (`VisionModel` & `PlaceholderVision`)**:
    * Subclass `VisionModel`, load your trained screen classifier / OCR weights in `_load()`, and implement `predict(image_path, meta=None)` returning `{"status": "ok", "model": "...", "labels": [...], "latency_ms": ...}`.
    * Wire your subclass in `get_model()` so uploaded camera snapshots (`POST /api/units/<unit_id>/images`) are classified automatically into `available`, `charging`, `error`, `blank`, or `unknown` (plus extracted fault codes such as `E-042`).
  * **Edge Pre-Check & Cloud Sensor Classifier**:
    * `edge_check(data)` — mirrors the lightweight ESP32 local pre-diagnosis (charger mains loss, station blackout on 5 V battery, ≥ 45 °C thermal cutoff, AC red LED RGB detection, DC dark LCD, parked-not-charging).
    * `predict_sensors(data)` & `REFERENCE` — current reference nearest-neighbour fusion classifier used for simulation and integration testing; ready to be replaced or augmented with trained cloud ML models once field datasets are collected.

---

## System Architecture

```text
[ Field Hardware (EVCase R4 on Independent Rear Pole) ]
  ├── Faris:    Non-invasive 50 Hz mains power sensor
  ├── Humaira:  5 V supply + 1–2 h backup battery + 45 °C thermal charging cutoff
  ├── Qi Huang: DC screen camera + night light  /  AC optical RGB LED sensor
  ├── Hao Dong: Bumper-height car presence sensor + EVCase R4 enclosure
  └── Yee Thong: ESP32 controller (local fast pre-diagnosis) + 4G LTE upload
                                  │
                         HTTP POST (4G LTE)
                                  ▼
[ Cloud Server & Remote Dashboard (dashboard/) ]
  ├── dashboard/ml/inference.py     -> Vision / OCR & sensor ML classification
  ├── dashboard/diagnosis/engine.py -> Fault rules, station blackout vs. single-charger trip
  ├── dashboard/store.py + app.py   -> Real-time SSE web console (clean overview + detail drawer)
  └── dashboard/notify/telegram.py  -> Role-based Telegram Bot alerts (Electrician / Technician / Site Staff / TNB)
```

---

## Quick Start

### 1. Run the Cloud Dashboard & 3D Station Simulator

```bash
cd dashboard
pip install -r requirements.txt
python app.py
```

On Windows, you can also double-click `dashboard/start_dashboard.cmd`.

* **3D Physical Station Simulator**: http://127.0.0.1:8000/3d-scene  
  Switch between **AC Post (50×30)** and **DC Pillar**, explore the **EVCase R4** exploded CAD, trigger any of the 8 physical scenarios (including **Charger Trip** vs. **Station Blackout on 5 V Backup Battery**), and click **`Open Cloud Dashboard ↗`**.
* **Remote Cloud Dashboard**: http://127.0.0.1:8000/  
  Receives live SSE updates from `/3d-scene` (or real ESP32 HTTP posts). Click any station card, alert row, or diagnostic unit to open the full slide-over evidence drawer.

### 2. Run Automated Tests

```bash
cd dashboard
python -m unittest discover -s tests -v
```

All **87 unit tests** cover core API ingestion, station/bay management, Telegram bot flows, and multi-bay fault/blackout diagnosis.

---

## Repository Structure

```text
SE3-EV-Charger-Diagnostic-System/
├── README.md                          # Project overview, WIP notice, and module guide
├── .gitignore
├── dashboard/                         # Flask cloud dashboard & backend
│   ├── app.py                         # HTTP API, SSE stream, and /3d-scene route
│   ├── store.py                       # In-memory state, alert lifecycle, and event bus
│   ├── twin.py                        # Multi-bay Sentral Plaza fault simulator
│   ├── diagnosis/
│   │   └── engine.py                  # ★ Fault diagnosis rules & action dispositions
│   ├── ml/
│   │   └── inference.py               # ★ Vision model interface & ML sensor classifier
│   ├── notify/
│   │   └── telegram.py                # Telegram Bot long-polling & alert formatter
│   ├── templates/index.html           # Decluttered operator dashboard UI
│   ├── static/
│   │   ├── css/ & js/                 # Frontend styles, SSE client, station dialogs
│   │   └── demo/ev_charger_demo.html  # Standalone Three.js 3D scene (embedded GLB)
│   └── tests/                         # 87 unit & integration tests
├── 3d_scene/                          # Blender 4.5 3D scene source, CAD, renders & video
│   ├── assets/cad/                    # EVCase R4 STL meshes (Body, Lid, Carrier, PCB, Seal)
│   ├── assets/cad_step/               # Original STEP CAD models (Body, Lid, Carrier)
│   ├── scripts/                       # Blender Python build scripts & video builder
│   ├── renders/                       # 1280×720 Cycles verification renders
│   ├── scene_manifest.json            # Exact coordinates & verified clearances
│   ├── SE3_EV_Charger_Demo_EN.mp4     # 60s English-subtitled presentation demo video
│   └── SE3_EV_Charger_Demo_EN.srt     # English subtitles
└── docs/
    ├── DEVICE_INTEGRATION.en.md       # ESP32 / 4G HTTP ingestion contract (English)
    └── DEVICE_INTEGRATION.zh-CN.md    # ESP32 / 4G HTTP ingestion contract (Chinese)
```
