"""Previewable demo scenarios for the SE-3 diagnostic console.

``seed_demo(store)`` loads exactly four chargers, four diagnostic units and
two faults (``emergency_stop`` on C-02, ``supply_trip`` on C-04).  C-01 is
charging and C-03 is available; U-004 tells the "the unit itself is
unhealthy" story (battery, degraded camera, weak signal).

The dataset is deterministic apart from timestamps, which are "now" at seed
time.  Dispositions and severities come from ``diagnosis.engine`` so the demo
and the diagnosis endpoint never drift apart.
"""

from __future__ import annotations

import copy

from diagnosis.engine import DISPOSITION, FAULT_TITLES, SEVERITY

DEMO_CHARGERS = (
    {
        "id": "C-01",
        "site": "KL Sentral — Bay 2",
        "label": "AC 7 kW",
        "status": "charging",
        "metrics": {
            "power_w": 6820,
            "voltage_v": 231.4,
            "current_a": 29.5,
            "plugged": True,
            "screen": "normal",
        },
    },
    {
        "id": "C-02",
        "site": "KL Sentral — Bay 3",
        "label": "AC 7 kW",
        "status": "faulted",
        "metrics": {
            "power_w": 0,
            "voltage_v": 230.8,
            "current_a": 0,
            "plugged": False,
            "screen": "emergency_stop",
        },
        "fault": {
            "class": "emergency_stop",
            "title": FAULT_TITLES["emergency_stop"],
            "summary": (
                'Screen OCR matched "Emergency stop" across 6 consecutive '
                "frames (conf 0.94)."
            ),
            "severity": SEVERITY["emergency_stop"],
            "evidence": [
                "screen_ocr: Emergency stop",
                "ocpp: Faulted",
                "vision: conf 0.94",
            ],
        },
    },
    {
        "id": "C-03",
        "site": "Petaling Jaya — Lot 7",
        "label": "AC 7 kW",
        "status": "available",
        "metrics": {
            "power_w": 0,
            "voltage_v": 232.1,
            "current_a": 0,
            "plugged": False,
            "screen": "normal",
        },
    },
    {
        "id": "C-04",
        "site": "Subang Jaya — Lot 12",
        "label": "AC 7 kW",
        "status": "faulted",
        "metrics": {
            "power_w": 0,
            "voltage_v": 0,
            "current_a": 0,
            "plugged": True,
            "screen": "black",
        },
        "fault": {
            "class": "supply_trip",
            "title": FAULT_TITLES["supply_trip"],
            "summary": (
                "Site voltage is live at 231 V while the charger reads 0 V; "
                "the charger supply breaker has tripped."
            ),
            "severity": SEVERITY["supply_trip"],
            "evidence": [
                "site_voltage: 231 V",
                "charger_voltage: 0 V",
                "site_peer: live",
            ],
        },
    },
)

DEMO_UNITS = (
    {
        "id": "U-001",
        "charger_id": "C-01",
        "payload": {
            "charger_id": "C-01",
            "firmware": "0.1.0",
            "power": {
                "source": "mains",
                "battery_pct": 97,
                "input_voltage_v": 231.2,
            },
            "link": {
                "lte_signal_dbm": -68,
                "carrier": "CelcomDigi",
                "transport": "lte",
            },
            "camera": {"state": "ok", "frames": 1204},
            "vitals": {"mcu_temp_c": 43.1, "uptime_s": 51240},
        },
    },
    {
        "id": "U-002",
        "charger_id": "C-02",
        "payload": {
            "charger_id": "C-02",
            "firmware": "0.1.0",
            "power": {
                "source": "mains",
                "battery_pct": 98,
                "input_voltage_v": 230.8,
            },
            "link": {
                "lte_signal_dbm": -74,
                "carrier": "CelcomDigi",
                "transport": "lte",
            },
            "camera": {"state": "ok", "frames": 1310},
            "vitals": {"mcu_temp_c": 44.8, "uptime_s": 51200},
        },
    },
    {
        "id": "U-003",
        "charger_id": "C-03",
        "payload": {
            "charger_id": "C-03",
            "firmware": "0.1.0",
            "power": {
                "source": "mains",
                "battery_pct": 96,
                "input_voltage_v": 232.1,
            },
            "link": {
                "lte_signal_dbm": -61,
                "carrier": "Maxis",
                "transport": "lte",
            },
            "camera": {"state": "ok", "frames": 998},
            "vitals": {"mcu_temp_c": 41.9, "uptime_s": 49800},
        },
    },
    {
        "id": "U-004",
        "charger_id": "C-04",
        "payload": {
            "charger_id": "C-04",
            "firmware": "0.1.0",
            "power": {
                "source": "battery",
                "battery_pct": 71,
                "input_voltage_v": 0,
            },
            "link": {
                "lte_signal_dbm": -89,
                "carrier": "CelcomDigi",
                "transport": "lte",
            },
            "camera": {"state": "degraded", "frames": 87},
            "vitals": {"mcu_temp_c": 46.2, "uptime_s": 36500},
        },
    },
)


def _action_for(fault_class):
    """Fresh copy of the agreed disposition for a fault class."""
    entry = DISPOSITION[fault_class]
    return {
        "role": entry["role"],
        "urgency": entry["urgency"],
        "steps": list(entry["steps"]),
    }


_STATIONS = (
    {"id": "ST-KL", "name": "KL Sentral"},
    {"id": "ST-PJ", "name": "Petaling Jaya"},
    {"id": "ST-SJ", "name": "Subang Jaya"},
)

_FAULT_SPECS = (
    {
        "id": "emergency_stop",
        "charger_id": "C-02",
        "station": "KL Sentral",
        "bay": "Bay 3",
        "status": "faulted",
        "metrics": {
            "power_w": 0,
            "voltage_v": 230.8,
            "current_a": 0,
            "plugged": False,
            "screen": "emergency_stop",
        },
        "summary": (
            'Screen OCR matched "Emergency stop" across 6 consecutive '
            "frames (conf 0.94)."
        ),
        "evidence": [
            "screen_ocr: Emergency stop",
            "ocpp: Faulted",
            "vision: conf 0.94",
        ],
        "detail": "the screen shows Emergency stop and the charger reports Faulted.",
    },
    {
        "id": "supply_trip",
        "charger_id": "C-04",
        "station": "Subang Jaya",
        "bay": "Lot 12",
        "status": "faulted",
        "metrics": {
            "power_w": 0,
            "voltage_v": 0,
            "current_a": 0,
            "plugged": True,
            "screen": "black",
        },
        "summary": (
            "Site voltage is live at 231 V while the charger reads 0 V; "
            "the charger supply breaker has tripped."
        ),
        "evidence": [
            "site_voltage: 231 V",
            "charger_voltage: 0 V",
            "site_peer: live",
        ],
        "detail": "site voltage is live at 231 V while the charger reads 0 V, so its supply breaker has tripped.",
        "unit_overrides": {
            "U-004": {
                "power": {
                    "source": "battery",
                    "battery_pct": 96,
                    "input_voltage_v": 0,
                },
                "link": {"lte_signal_dbm": -72},
            },
        },
    },
    {
        "id": "cable_damage",
        "charger_id": "C-01",
        "station": "KL Sentral",
        "bay": "Bay 2",
        "status": "faulted",
        "metrics": {
            "power_w": 0,
            "voltage_v": 231.4,
            "current_a": 0,
            "plugged": True,
            "screen": "normal",
        },
        "summary": (
            "Vision detected exposed copper strands and a torn connector "
            "boot on the charging cable."
        ),
        "evidence": [
            "vision: cable damage conf 0.91",
            "cable_photo: exposed copper",
            "ocpp: Faulted",
        ],
        "detail": "vision detected exposed copper strands and a torn connector boot on its cable.",
    },
    {
        "id": "screen_frozen",
        "charger_id": "C-03",
        "station": "Petaling Jaya",
        "bay": "Lot 7",
        "status": "faulted",
        "metrics": {
            "power_w": 0,
            "voltage_v": 232.1,
            "current_a": 0,
            "plugged": False,
            "screen": "frozen",
        },
        "summary": (
            "Screen OCR shows an error frame unchanged for 45 seconds; the "
            "touchscreen does not respond to input."
        ),
        "evidence": [
            "screen_ocr: error frame unchanged 45 s",
            "vision: frozen frame",
            "ocpp: Available",
        ],
        "detail": "its touchscreen is frozen on an error frame and does not respond.",
    },
    {
        "id": "hardware_fault",
        "charger_id": "C-04",
        "station": "Subang Jaya",
        "bay": "Lot 12",
        "status": "faulted",
        "metrics": {
            "power_w": 0,
            "voltage_v": 231.9,
            "current_a": 0,
            "plugged": False,
            "screen": "error",
        },
        "summary": (
            "Charger reports error code E-21 (contactor failure); a charging "
            "session could not start."
        ),
        "evidence": [
            "ocpp: error E-21",
            "self_test: contactor failure",
            "vision: error code E-21",
        ],
        "detail": "it reports hardware error E-21 (contactor failure) and cannot start a session.",
    },
    {
        "id": "cable_drop",
        "charger_id": "C-01",
        "station": "KL Sentral",
        "bay": "Bay 2",
        "status": "faulted",
        "metrics": {
            "power_w": 0,
            "voltage_v": 231.4,
            "current_a": 0,
            "plugged": False,
            "screen": "normal",
        },
        "summary": (
            "Vision detected the charging cable lying on the ground beside "
            "the bay for 3 minutes; the holster sensor reads empty."
        ),
        "evidence": [
            "vision: cable on floor conf 0.88",
            "holster_sensor: empty",
            "bay: trip hazard",
        ],
        "detail": "its charging cable was left on the ground instead of in the holster.",
    },
    {
        "id": "internet_loss",
        "charger_id": "C-03",
        "station": "Petaling Jaya",
        "bay": "Lot 7",
        "status": "faulted",
        "metrics": {
            "power_w": 0,
            "voltage_v": 232.1,
            "current_a": 0,
            "plugged": False,
            "screen": "normal",
        },
        "summary": (
            "The site router lost its uplink 8 minutes ago. The diagnostic "
            "unit can still report over its independent LTE link."
        ),
        "evidence": [
            "site_router: uplink down",
            "diagnostic_lte: connected",
            "ocpp: last seen 8 min ago",
        ],
        "detail": "the site network is down while U-003 remains reachable over LTE.",
    },
)

_FAULT_SPEC_BY_ID = {spec["id"]: spec for spec in _FAULT_SPECS}


def _healthy_chargers():
    """Return the four demo chargers in a clean, fault-free state."""
    chargers = copy.deepcopy(DEMO_CHARGERS)
    for charger in chargers:
        charger.pop("fault", None)
        if charger["id"] == "C-01":
            continue
        voltage = charger["metrics"]["voltage_v"] or 231.9
        charger["status"] = "available"
        charger["metrics"] = {
            "power_w": 0,
            "voltage_v": voltage,
            "current_a": 0,
            "plugged": False,
            "screen": "normal",
        }
    return chargers


def _healthy_units():
    """Return the four demo units with no unrelated degradation."""
    units = copy.deepcopy(DEMO_UNITS)
    for unit in units:
        if unit["id"] == "U-004":
            payload = unit["payload"]
            payload["power"] = {
                "source": "mains",
                "battery_pct": 97,
                "input_voltage_v": 231.9,
            }
            payload["link"]["lte_signal_dbm"] = -72
            payload["camera"] = {"state": "ok", "frames": 1150}
    return units


def _fault_chargers(spec):
    """Apply one fault to an otherwise healthy charger set."""
    chargers = _healthy_chargers()
    for charger in chargers:
        if charger["id"] == spec["charger_id"]:
            charger["status"] = spec["status"]
            charger["metrics"] = copy.deepcopy(spec["metrics"])
            charger["fault"] = {
                "class": spec["id"],
                "title": FAULT_TITLES[spec["id"]],
                "summary": spec["summary"],
                "severity": SEVERITY[spec["id"]],
                "evidence": list(spec["evidence"]),
            }
            break
    return chargers


def _fault_units(spec):
    """Return healthy units with only the scenario-relevant overrides."""
    units = _healthy_units()
    overrides = spec.get("unit_overrides", {})
    for unit in units:
        unit_overrides = overrides.get(unit["id"])
        if not unit_overrides:
            continue
        for key, value in unit_overrides.items():
            current = unit["payload"].get(key)
            if isinstance(value, dict) and isinstance(current, dict):
                current.update(copy.deepcopy(value))
            else:
                unit["payload"][key] = copy.deepcopy(value)
    return units


def _build_scenarios():
    """Build the exported scenario catalog from the shared diagnosis tables."""
    scenarios = []

    emergency = DISPOSITION["emergency_stop"]
    supply = DISPOSITION["supply_trip"]
    scenarios.append(
        {
            "id": "mixed",
            "title": "Mixed demo: two faults",
            "description": (
                "C-02 at KL Sentral (Bay 3) shows Emergency stop pressed and "
                "C-04 at Subang Jaya (Lot 12) has a tripped supply; C-01 is "
                "charging normally, C-03 is available, and U-004 reports a "
                "degraded camera, weak signal and battery power."
            ),
            "expected": (
                "Expected: 2 alerts; responsible roles: "
                f"{emergency['role']} for C-02 and {supply['role']} for C-04; "
                f"first actions: {emergency['steps'][0]} {supply['steps'][0]}"
            ),
        }
    )
    scenarios.append(
        {
            "id": "healthy",
            "title": "Healthy demo: no faults",
            "description": (
                "No charger or unit has a fault: C-01 is charging normally at "
                "KL Sentral (Bay 2), C-02 is available at KL Sentral (Bay 3), "
                "C-03 is available at Petaling Jaya (Lot 7), and C-04 is "
                "available at Subang Jaya (Lot 12); all units report mains "
                "power, good signal and a working camera."
            ),
            "expected": (
                "Expected: 0 alerts; responsible role: none; first action: "
                "none (all chargers and units report normal)."
            ),
        }
    )

    for spec in _FAULT_SPECS:
        disposition = DISPOSITION[spec["id"]]
        scenarios.append(
            {
                "id": spec["id"],
                "title": f"{FAULT_TITLES[spec['id']]} on {spec['charger_id']}",
                "description": (
                    f"{spec['charger_id']} at {spec['station']} "
                    f"({spec['bay']}) reports "
                    f"{FAULT_TITLES[spec['id']]}: {spec['detail']} All other "
                    "chargers and units are healthy."
                ),
                "expected": (
                    f"Expected: 1 alert; responsible role: {disposition['role']}; "
                    f"first action: {disposition['steps'][0]}"
                ),
            }
        )
    return scenarios


SCENARIOS = _build_scenarios()


def _data_for_scenario(scenario):
    """Return fresh ``(chargers, units)`` tuples for a known scenario id."""
    if scenario == "mixed":
        # Mixed keeps every original charger and U-004 degradation untouched.
        return copy.deepcopy(DEMO_CHARGERS), copy.deepcopy(DEMO_UNITS)
    if scenario == "healthy":
        return _healthy_chargers(), _healthy_units()
    spec = _FAULT_SPEC_BY_ID[scenario]
    return _fault_chargers(spec), _fault_units(spec)


def _station_for_charger(charger):
    """Derive the station id from the site prefix before the dash."""
    name = charger["site"].split("—", 1)[0].strip()
    return next(s["id"] for s in _STATIONS if s["name"] == name)


def seed_demo(store, scenario="mixed"):
    """Replace the store contents with the selected demo scenario.

    Raises ``ValueError`` for an unknown scenario before clearing the store.
    Returns the counts the seed endpoint reports: ``{"units": 4, "chargers": 4}``.
    """
    if not isinstance(scenario, str) or scenario not in _FAULT_SPEC_BY_ID and scenario not in {
        "mixed",
        "healthy",
    }:
        raise ValueError(f"Unknown demo scenario: {scenario!r}")

    chargers, units = _data_for_scenario(scenario)

    store.clear()

    for station in _STATIONS:
        store.create_station(station["id"], station["name"], quiet=True)

    for charger in chargers:
        station_id = _station_for_charger(charger)
        bay = charger["site"].split("—", 1)[1].strip()
        store.register_charger(
            station_id,
            charger["id"],
            label=charger["label"],
            bay=bay,
            quiet=True,
        )

    for unit in units:
        store.apply_telemetry(unit["id"], unit["payload"])

    for charger in chargers:
        payload = {
            "site": charger["site"],
            "label": charger["label"],
            "status": charger["status"],
            "metrics": dict(charger["metrics"]),
        }
        fault = charger.get("fault")
        if fault is not None:
            payload["fault"] = dict(fault)
            payload["recommended_action"] = _action_for(fault["class"])
        store.upsert_charger(charger["id"], payload)

    counts = store.snapshot(limit_events=0)["meta"]["counts"]
    return {"units": counts["units"], "chargers": counts["chargers"]}
