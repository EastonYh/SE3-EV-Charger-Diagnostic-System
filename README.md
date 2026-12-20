# SE-3 Remote EV Charger Fault Diagnosis System (Malaysia)

> **Status: Work in Progress**  
> All parts of this project are currently under active iteration. As other modules of the system are refined and completed, further updates and integration changes will be made here.

This repository contains the current prototype for a **non-invasive remote fault diagnosis system** for public AC and DC EV charging stations in Malaysia, including:
1. **3D Physical Station & Enclosure Demo (`/3d-scene`)** — Interactive Three.js / Blender 3D simulation of an outdoor Malaysian EV charging bay featuring the **EVCase R4** CAD enclosure on a zero-contact rear ground pole, switchable **AC Post (50×30 cm, LED-only)** and **DC Pillar (LCD)** modes, and 8 physical scenario triggers.
2. **Remote Cloud Diagnostic Dashboard (`/`)** — Flask + SSE web console receiving ESP32 → 4G LTE telemetry, running cloud fault diagnosis, showing a clean overview with click-for-details drawers, and formatting role-based **Telegram Bot** alerts.

![Sentral Plaza 3D Station Overview](3d_scene/renders/01_front_discreet_ac.png)

---

## Key Module Files

The fault diagnosis rules and machine vision / ML inference code are separated into dedicated files for easy reference:

| Module | File Path | Contents |
| :--- | :--- | :--- |
| **Charger Fault Diagnosis Rules** | [`dashboard/diagnosis/engine.py`](dashboard/diagnosis/engine.py) | Fault classes, severity levels, titles, action dispositions (`SEVERITY`, `FAULT_TITLES`, `DISPOSITION`, `SENSOR_SEVERITY`, `SENSOR_ACTIONS`, `CAUSES`), and multi-sensor fusion (`diagnose_telemetry()`), including separation of single-charger supply trips (`supply_trip`) from station-wide power outages (`station_blackout`). |
| **Machine Vision & ML Inference** | [`dashboard/ml/inference.py`](dashboard/ml/inference.py) | Image vision model interface (`VisionModel` / `PlaceholderVision` for screen classification and OCR), edge pre-check logic (`edge_check()`), and the reference sensor classifier (`predict_sensors()` / `REFERENCE`). |
| **Multi-Bay Scenario Simulator** | [`dashboard/twin.py`](dashboard/twin.py) | Simulated telemetry payloads for Normal Charging, AC LED Red Fault, DC Screen Blank, DC OCR `E-042`, Single Charger Trip, Station Blackout (5 V backup battery), Parked Not Charging, and 45 °C Thermal Cutoff. |
| **Telegram Notifications** | [`dashboard/notify/telegram.py`](dashboard/notify/telegram.py) | Telegram Bot polling, chat binding, and alert report formatting. |
| **Cloud Backend & State Store** | [`dashboard/app.py`](dashboard/app.py), [`dashboard/store.py`](dashboard/store.py) | HTTP ingestion endpoints, SSE live stream (`/api/stream`), alert lifecycle, and station/charger state management. |
| **3D Scene & Enclosure CAD** | [`3d_scene/`](3d_scene/), [`dashboard/static/demo/ev_charger_demo.html`](dashboard/static/demo/ev_charger_demo.html) | EVCase R4 STEP/STL models, Blender 4.5 build scripts, renders, standalone Three.js scene, and English-subtitled demo video (`3d_scene/SE3_EV_Charger_Demo_EN.mp4`). |
| **Device Ingestion Protocol** | [`docs/DEVICE_INTEGRATION.en.md`](docs/DEVICE_INTEGRATION.en.md), [`docs/DEVICE_INTEGRATION.zh-CN.md`](docs/DEVICE_INTEGRATION.zh-CN.md) | HTTP JSON payload specifications for ESP32 / 4G telemetry, charger state, and image uploads. |

---

## System Overview

```text
[ Field Diagnostic Unit (EVCase R4 on Independent Rear Pole) ]
  ├── Non-invasive 50 Hz mains power sensing
  ├── 5 V power supply + backup battery + 45 °C thermal charging cutoff
  ├── Optical sensing: AC RGB LED color sensor / DC screen camera + night light
  ├── Car presence distance sensing
  └── ESP32 local pre-diagnosis + 4G LTE upload
                         │
                HTTP POST (4G LTE)
                         ▼
[ Cloud Server & Remote Dashboard (dashboard/) ]
  ├── dashboard/ml/inference.py     -> Vision / OCR & sensor ML classification
  ├── dashboard/diagnosis/engine.py -> Fault rules & station blackout vs. charger trip logic
  ├── dashboard/store.py + app.py   -> Real-time SSE web console (overview + detail drawer)
  └── dashboard/notify/telegram.py  -> Role-based Telegram Bot alerts
```

---

## Quick Start

### 1. Run the Dashboard & 3D Scene

```bash
cd dashboard
pip install -r requirements.txt
python app.py
```

On Windows, `dashboard/start_dashboard.cmd` launches the server directly.

* **3D Physical Station Simulation**: http://127.0.0.1:8000/3d-scene
* **Remote Cloud Dashboard**: http://127.0.0.1:8000/

### 2. Run Unit Tests

```bash
cd dashboard
python -m unittest discover -s tests -v
```

All **87 unit tests** cover API ingestion, station/charger management, Telegram bot flows, and multi-bay fault/blackout diagnosis.

---

## Repository Structure

```text
SE3-EV-Charger-Diagnostic-System/
├── README.md
├── .gitignore
├── dashboard/
│   ├── app.py
│   ├── store.py
│   ├── twin.py
│   ├── diagnosis/engine.py            # Fault diagnosis rules & dispositions
│   ├── ml/inference.py                # Machine vision & ML inference
│   ├── notify/telegram.py             # Telegram Bot notifications
│   ├── templates/index.html
│   ├── static/
│   │   ├── css/ & js/
│   │   └── demo/ev_charger_demo.html  # Interactive 3D scene (embedded GLB)
│   └── tests/                         # 87 automated tests
├── 3d_scene/
│   ├── assets/cad/                    # EVCase R4 STL meshes
│   ├── assets/cad_step/               # Original STEP CAD files
│   ├── scripts/                       # Blender & video scripts
│   ├── renders/                       # 1280×720 Cycles renders
│   ├── scene_manifest.json
│   ├── SE3_EV_Charger_Demo_EN.mp4     # English-subtitled demo video
│   └── SE3_EV_Charger_Demo_EN.srt
└── docs/
    ├── DEVICE_INTEGRATION.en.md
    └── DEVICE_INTEGRATION.zh-CN.md
```
