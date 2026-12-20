"""Sentral Plaza simulator. Scenarios provide sensor readings only."""
from diagnosis.engine import diagnose_telemetry
from ml.inference import edge_check

SCENARIOS = [
    dict(id="normal", title="Normal Charging", mode="normal", severity="normal"),
    dict(id="ac_led_red_fault", title="AC LED Red Fault", mode="ac_led_fault", severity="major", requires="AC"),
    dict(id="dc_screen_blank", title="DC Screen Blank", mode="dc_screen_blank", severity="major", requires="DC"),
    dict(id="dc_ocr_error_code", title="DC E-042 · E-Stop", mode="dc_ocr_error", severity="critical", requires="DC"),
    dict(id="mains_power_outage", title="Charger Supply Trip", mode="power_outage", severity="critical"),
    dict(id="station_blackout", title="Station Blackout · 5V Backup", mode="station_blackout", severity="critical"),
    dict(id="car_parked_not_charging", title="Parked · Not Charging", mode="car_not_charging", severity="minor"),
    dict(id="battery_thermal_cutoff", title="45 °C Thermal Cutoff", mode="thermal_cutoff", severity="minor"),
]


def _sibling_bay(store, blackout):
    """Update Bay 01 (C-SP-01 / U-SP-01) so station-wide vs single-charger faults are unmistakable."""
    edge1 = dict(
        simulation=True, charger_id="C-SP-01", unit_id="U-SP-01", site="Sentral Plaza — Bay 01",
        charger_type="AC", power_50hz_on=not blackout, site_mains_on=not blackout,
        car_present=True, car_distance_m=0.88, plugged=True,
        power_w=0 if blackout else 11000,
        led_rgb=[0, 0, 0] if blackout else [20, 98, 255],
        led_pattern="off" if blackout else "pulse_blue",
        led_status="Dark" if blackout else "Charging",
        screen_class="unknown", ocr_code="", night_light_on=False,
        battery_temp_c=32.1, charging_cutoff=False,
        power_source="battery" if blackout else "mains",
        battery_pct=86 if blackout else 99,
    )
    _, edge1["edge_fault"], edge1["edge_verdict"] = edge_check(edge1)
    res1 = diagnose_telemetry(edge1)
    edge1["link"] = dict(res1["pipeline"]["upload_4g"], transport="4G LTE")
    store.apply_telemetry(edge1["unit_id"], dict(edge1, camera={"state": "unknown"}))
    fault1 = None
    if res1["fault_class"] != "normal":
        fault1 = {"class": res1["fault_class"], "summary": res1["summary"],
                  **{k: res1[k] for k in ("title", "severity", "evidence")}}
    metrics1 = {k: v for k, v in edge1.items() if k not in ("site", "unit_id", "charger_id", "link")}
    metrics1["screen"] = edge1["led_status"]
    store.upsert_charger("C-SP-01", dict(
        label="AC Post 22 kW", status="faulted" if blackout else "charging",
        metrics=metrics1, fault=fault1, recommended_action=res1["recommended_action"] if fault1 else None,
    ))


def simulate(store, scenario, kind):
    kind = scenario.get("requires", kind)
    mode = scenario["mode"]
    ac = kind == "AC"
    blackout = mode == "station_blackout"
    outage = mode in ("power_outage", "station_blackout")
    parked = mode == "car_not_charging"
    hot = mode == "thermal_cutoff"
    charging = hot or mode == "normal"
    watts = (11000 if ac else 48000) if charging else 0
    rgb, pattern, status, screen = {
        "ac_led_fault": ([245, 38, 38], "blink_red", "Ground / communications error", "unknown"),
        "dc_screen_blank": ([255, 135, 0], "", "Amber", "blank"),
        "dc_ocr_error": ([245, 38, 38], "blink_red", "Red / amber", "error"),
        "power_outage": ([0, 0, 0], "off", "Dark", "blank"),
        "station_blackout": ([0, 0, 0], "off", "Dark", "blank"),
        "car_not_charging": ([0, 255, 85], "solid_green", "Ready", "available"),
    }.get(mode, ([20, 98, 255] if ac else [0, 202, 255], "pulse_blue", "Charging", "charging"))
    edge = dict(simulation=True, charger_id="C-SP-02", unit_id="U-SP-02", site="Sentral Plaza — Bay 02",
                charger_type=kind, power_50hz_on=not outage, site_mains_on=not blackout,
                car_present=True, car_distance_m=.85,
                plugged=not parked, power_w=watts, led_rgb=rgb, led_pattern=pattern, led_status=status,
                screen_class="unknown" if ac else screen, ocr_code="E-042" if screen == "error" else "",
                night_light_on=False, battery_temp_c=46.2 if hot else 32.4, charging_cutoff=hot,
                power_source="battery" if blackout else "mains", battery_pct=84 if blackout else 98)
    _, edge["edge_fault"], edge["edge_verdict"] = edge_check(edge)
    result = diagnose_telemetry(edge)
    edge["link"] = dict(result["pipeline"]["upload_4g"], transport="4G LTE")
    twin = dict(scenario=scenario["id"], charger_type=kind, edge_payload=edge,
                twin_command=dict(type="TWIN_APPLY", chargerType=kind, visualMode=mode),
                cloud_diagnosis=result, telegram_preview=result["telegram_preview"])
    store.ensure_twin()
    _sibling_bay(store, blackout)
    unit = store.apply_telemetry(edge["unit_id"], dict(edge, camera={"state": "ok" if not ac else "unknown"}))
    fault = None
    if result["fault_class"] != "normal":
        fault = {"class": result["fault_class"], "summary": result["summary"],
                 **{k: result[k] for k in ("title", "severity", "evidence")}}
    metrics = {k: v for k, v in edge.items() if k not in ("site", "unit_id", "charger_id", "link")}
    metrics["screen"] = status if ac else screen
    charger = store.upsert_charger(edge["charger_id"], dict(
        label="AC Post 22 kW" if ac else "DC Pillar 60 kW", status="charging" if charging else "faulted",
        metrics=metrics, fault=fault, recommended_action=result["recommended_action"] if fault else None
    ), twin=twin)
    return dict(twin, charger=charger, unit=unit)
