"""Static dispositions for legacy demos and sensor fusion for rich reports.

The original seven-entry tables remain the public seed catalogue.
diagnose() preserves the legacy response. diagnose_telemetry() scores
sensor observations using the separate reference model.
"""

from __future__ import annotations

import copy

SEVERITY = {
    "emergency_stop": "critical",
    "supply_trip": "critical",
    "cable_damage": "critical",
    "screen_frozen": "major",
    "hardware_fault": "major",
    "cable_drop": "minor",
    "internet_loss": "minor",
}

FAULT_TITLES = {
    "emergency_stop": "Emergency stop pressed",
    "supply_trip": "Charger supply tripped",
    "cable_damage": "Damaged cable or connector",
    "screen_frozen": "Frozen or error screen",
    "hardware_fault": "Charger hardware fault",
    "cable_drop": "Cable left on the floor",
    "internet_loss": "Site internet lost",
}

# Agreed disposition per fault class: who acts, how urgently, and the first
# concrete steps.  Every step is written so a non-electrician operator can
# execute it or hand it to the right person without guessing.
DISPOSITION = {
    "emergency_stop": {
        "role": "Site staff",
        "urgency": "immediate",
        "steps": [
            "Inspect the bay for any hazard before touching the E-stop.",
            "Release the E-stop only if the operator's SOP allows it.",
            "Confirm the charger returns to Available; escalate to a technician if it does not.",
        ],
    },
    "supply_trip": {
        "role": "Authorised electrician",
        "urgency": "immediate",
        "steps": [
            "Do not reset the breaker; keep the bay clear and mark the charger out of service.",
            "Send an authorised electrician to test the charger supply and isolate the fault.",
            "Restore power only after the electrician confirms the supply is safe.",
        ],
    },
    "cable_damage": {
        "role": "Technician",
        "urgency": "immediate",
        "steps": [
            "Mark the charger unavailable in the operator app and barricade the bay.",
            "Dispatch a technician with the evidence photo and cable / connector spares.",
            "Replace the damaged cable or connector and complete a test charge session before reopening.",
        ],
    },
    "screen_frozen": {
        "role": "Remote operator / technician",
        "urgency": "soon",
        "steps": [
            "Try a remote restart or OCPP reset from the operator platform.",
            "If the screen is still frozen, dispatch a technician with the error code and the latest photo.",
            "Confirm the screen and a test session are normal after the restart.",
        ],
    },
    "hardware_fault": {
        "role": "Technician",
        "urgency": "soon",
        "steps": [
            "Attach the error code and the latest photo to the work order.",
            "Dispatch a technician with the matching spare module for the reported error code.",
            "Replace the faulty module and verify a full charge session before closing the alert.",
        ],
    },
    "cable_drop": {
        "role": "Site staff",
        "urgency": "soon",
        "steps": [
            "Hang the cable back in the holster and check it for damage or a trip hazard.",
            "If the cable or connector is damaged, mark the charger unavailable and escalate to a technician.",
            "Confirm the cable stays holstered and the charger reads Available.",
        ],
    },
    "internet_loss": {
        "role": "Remote operator",
        "urgency": "advisory",
        "steps": [
            "Confirm the site's backup link is up and check the latest OCPP session.",
            "Hold dispatch while the charger itself reports healthy and keep a note of the outage.",
            "If the charger is not healthy or the link stays down, raise a site visit.",
        ],
    },
}

PLACEHOLDER_NOTE = (
    "Placeholder diagnosis: the rule engine and vision fusion are not wired yet. "
    "The fault class is echoed from the evidence and severity / disposition are "
    "static table values; no confidence was computed."
)


def _normalize_class(fault_class):
    if not isinstance(fault_class, str):
        return ""
    return fault_class.strip().lower()


def disposition_for(fault_class):
    """Return a fresh ``{role, urgency, steps}`` copy for a known class, else None."""
    key = _normalize_class(fault_class)
    entry = DISPOSITION.get(key) or SENSOR_ACTIONS.get(key)
    if entry is None:
        return None
    return copy.deepcopy(entry)


def severity_for(fault_class, default="major"):
    """Return the static severity for a known class, else ``default``."""
    key = _normalize_class(fault_class)
    return SEVERITY.get(key, SENSOR_SEVERITY.get(key, default))


def diagnose(evidence):
    """Return the placeholder diagnosis result for an evidence object.

    Unknown or missing classes produce ``fault_class: None``,
    ``severity: "unknown"`` and ``disposition: None``.  ``confidence`` is
    always ``None`` because no model has scored the evidence.
    """
    if not isinstance(evidence, dict):
        evidence = {}
    raw_class = evidence.get("fault_class")
    key = _normalize_class(raw_class)

    if key in SEVERITY or key in SENSOR_SEVERITY:
        fault_class = key
        severity = severity_for(key)
        disposition = disposition_for(key)
    else:
        fault_class = None
        severity = "unknown"
        disposition = None

    return {
        "status": "placeholder",
        "fault_class": fault_class,
        "severity": severity,
        "confidence": None,
        "disposition": disposition,
        "note": PLACEHOLDER_NOTE,
    }


# Keep the seven-class legacy seed catalogue stable.
SENSOR_SEVERITY = {
    "station_blackout": "critical",
    "ac_led_fault": "major",
    "screen_blank": "major",
    "unit_thermal_cutoff": "minor",
}
SENSOR_TITLES = {
    "station_blackout": "Station-wide power outage",
    "ac_led_fault": "AC LED red fault",
    "screen_blank": "DC screen blank",
    "unit_thermal_cutoff": "Battery thermal cutoff",
}
SENSOR_ACTIONS = {
    "station_blackout": dict(
        role="Site Facility / Utility (TNB)",
        urgency="immediate",
        steps=[
            "Confirm site-wide incoming supply loss across all bays at the station.",
            "Keep diagnostic units reporting over 4G on 5 V backup battery (1–2 h runtime).",
            "Coordinate with site facility management / TNB to restore the station main feeder.",
        ],
    ),
    "ac_led_fault": dict(role="Technician", urgency="soon",
                         steps=["Review the LED sequence and ground fault log.", "Check communications before returning to service."]),
    "screen_blank": dict(role="Remote Operator / Technician", urgency="soon",
                         steps=["Check the camera feed and controller heartbeat.", "Dispatch a technician if the LCD stays blank."]),
    "unit_thermal_cutoff": dict(role="Hardware/Maintenance", urgency="advisory",
                                steps=["Review the unit temperature trend.", "Check enclosure ventilation and verify recovery."]),
}
CAUSES = {
    "normal": "No fault detected in the reported signals.",
    "station_blackout": "Entire station lost incoming mains; diagnostic units switched to 5 V backup battery and remain online via 4G LTE.",
    "ac_led_fault": "Red AC indicator suggests a ground or communications fault.",
    "screen_blank": "Mains present, but the DC display is dark with an EV in the bay.",
    "emergency_stop": "OCR detected E-042, the emergency stop code.",
    "supply_trip": "Single charger lost 50 Hz supply while site mains remain active (diagnostic unit still on mains; sibling bay online).",
    "cable_drop": "EV parked without power transfer. Check the docked connector.",
    "unit_thermal_cutoff": "45 °C protection suspended battery charging in the diagnostic unit.",
    "screen_frozen": "The DC display reports an error.",
    "hardware_fault": "The edge unit flagged an unidentified fault.",
}
SENSOR_FIELDS = set("charger_type power_50hz_on site_mains_on car_present car_distance_m led_rgb led_pattern led_status screen_class ocr_code night_light_on battery_temp_c charging_cutoff power_source battery_pct edge_verdict edge_fault".split())


def sensor_fields(data):
    from math import isfinite
    result = {}
    for key in SENSOR_FIELDS.intersection(data):
        v = data[key]
        if key == "led_rgb":
            if isinstance(v, list) and len(v) == 3 and all(type(n) is int and 0 <= n <= 255 for n in v):
                result[key] = v.copy()
        elif key in ("battery_pct", "battery_temp_c", "car_distance_m"):
            if type(v) in (float, int) and abs(v) < 1e10 and isfinite(v):
                result[key] = min(100, max(0, v)) if key == "battery_pct" else v
        elif key in ("power_50hz_on", "site_mains_on", "car_present", "night_light_on", "charging_cutoff", "edge_fault"):
            if isinstance(v, bool):
                result[key] = v
        elif isinstance(v, str):
            value = v.strip()[:100]
            if key == "charger_type":
                value = value.upper()
                if value not in ("AC", "DC"):
                    continue
            elif key == "power_source":
                value = value.lower()
                if value not in ("mains", "battery", "unknown"):
                    continue
            result[key] = value
    if "battery_temp_c" in result:
        result["charging_cutoff"] = result.get("charging_cutoff", False) or result["battery_temp_c"] >= 45
    return result


def diagnose_telemetry(payload):
    from ml.inference import predict_sensors
    from notify.telegram import TelegramService
    data = sensor_fields(payload)
    if isinstance(payload.get("plugged"), bool):
        data["plugged"] = payload["plugged"]
    if type(payload.get("power_w")) in (int, float):
        data["power_w"] = payload["power_w"]
    label, confidence, vision, verdict, alarm = predict_sensors(data)
    title = SENSOR_TITLES.get(label) or FAULT_TITLES.get(label, "Normal Charging")
    action = disposition_for(label) or dict(role="None", urgency="advisory", steps=[])
    if label == "cable_drop":
        title = "Car parked without charging"
        action = dict(role="Site Staff", urgency="soon", steps=["Check bay occupancy and connector position.", "Assist the driver or report a faulty plug."])
    elif label in ("emergency_stop", "supply_trip"):
        action["role"] = action["role"].title()
    severity = severity_for(label, "normal")
    cause = CAUSES[label]
    evidence = [f"{k}: {data[k]}" for k in ("power_50hz_on", "site_mains_on", "car_distance_m", "plugged", "power_w",
                "led_rgb", "screen_class", "ocr_code", "battery_temp_c", "charging_cutoff", "power_source", "battery_pct")
                if k in data and data[k] != ""]
    if payload.get("simulation") is True:
        evidence.insert(0, "SIMULATION · Sentral Plaza twin")
    edge = dict(edge_verdict=verdict, edge_fault=alarm)
    pipeline = dict(edge_esp32=edge, upload_4g=dict(carrier="CelcomDigi", lte_signal_dbm=-74),
                    cloud_ml=dict(model="sensor-1nn", fault_class=label, confidence=confidence),
                    telegram_dispatch=dict(required=label != "normal", role=action["role"]))
    summary = ("[SIMULATION] " if payload.get("simulation") is True else "") + cause
    report = dict(title=title, severity=severity, fault_class=label, summary=summary, action=action,
                  charger_id=payload.get("charger_id"), site=payload.get("site"), evidence=evidence)
    preview = TelegramService.render_report(report) if label != "normal" else "Normal charging · No alert required"
    return dict(status="ok", fault_class=label, title=title, severity=severity, confidence=confidence,
                vision_class=vision, vision_confidence=.96 if vision == "blank" else confidence,
                root_cause=cause, summary=summary, recommended_action=action, disposition=action, evidence=evidence,
                pipeline=pipeline, telegram_preview=preview, note="Synthetic reference model")
