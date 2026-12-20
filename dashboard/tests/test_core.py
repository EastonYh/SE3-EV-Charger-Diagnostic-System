"""Core backend tests for the SE-3 diagnostic console.

Run from ``dashboard_alt/``::

    python tests/test_core.py

The tests never touch the network: ``TELEGRAM_API_BASE`` points at a closed
local port and ``TELEGRAM_CONFIG`` at a temporary file, so the Telegram
service starts unconfigured and only its inert status route is exercised.
The Telegram flows themselves are covered by ``tests/test_telegram_mock.py``.
"""

from __future__ import annotations

import atexit
import base64
import io
import json
import os
import shutil
import sys
import unittest
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

_WORK_DIR = ROOT / "tests" / ".work"
_RUN_DIR = _WORK_DIR / ("run-" + uuid.uuid4().hex[:8])
_RUN_DIR.mkdir(parents=True, exist_ok=True)
os.environ["TELEGRAM_CONFIG"] = str(_RUN_DIR / "telegram.json")
os.environ["TELEGRAM_API_BASE"] = "http://127.0.0.1:9"
os.environ.pop("CONSOLE_URL", None)
atexit.register(shutil.rmtree, str(_RUN_DIR), True)

import app as app_module  # noqa: E402
from diagnosis import engine  # noqa: E402
from ml import inference  # noqa: E402

# A minimal valid 1x1 PNG.
PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)

FAULT_ACTION = {
    "role": "Site staff",
    "urgency": "immediate",
    "steps": [
        "Inspect the bay for any hazard before touching the E-stop.",
        "Release the E-stop only if the operator's SOP allows it.",
        "Confirm the charger returns to Available.",
    ],
}

EMERGENCY_FAULT = {
    "class": "emergency_stop",
    "title": "Emergency stop pressed",
    "summary": "Screen OCR matched Emergency stop.",
    "severity": "critical",
    "evidence": ["screen_ocr: Emergency stop", "ocpp: Faulted"],
}


class CoreTestCase(unittest.TestCase):
    def setUp(self):
        self.upload_path = _RUN_DIR / ("uploads-" + uuid.uuid4().hex[:8])
        self.upload_path.mkdir(parents=True, exist_ok=True)
        self.app = app_module.create_app(upload_dir=str(self.upload_path))
        self.app.config["TESTING"] = True
        self.store = self.app.config["STORE"]
        self.telegram = self.app.config["TELEGRAM"]
        self.client = self.app.test_client()

    def tearDown(self):
        self.telegram.stop()

    # -- helpers ------------------------------------------------------------

    def post_json(self, path, payload):
        return self.client.post(path, data=json.dumps(payload), content_type="application/json")

    def state(self):
        response = self.client.get("/api/state")
        self.assertEqual(response.status_code, 200)
        return response.get_json()

    def post_fault(self, charger_id="C-09", fault=None, status="faulted"):
        payload = {
            "site": "Test Site — Bay 1",
            "label": "AC 7 kW",
            "status": status,
            "metrics": {"power_w": 0, "voltage_v": 230.0, "current_a": 0, "plugged": False},
            "fault": fault if fault is not None else dict(EMERGENCY_FAULT),
            "recommended_action": dict(FAULT_ACTION),
        }
        return self.post_json("/api/chargers/%s/state" % charger_id, payload)

    def alerts_for(self, charger_id):
        return [a for a in self.state()["alerts"] if a["charger_id"] == charger_id]


class HealthAndEmptyStateTests(CoreTestCase):
    def test_health(self):
        body = self.client.get("/api/health").get_json()
        self.assertTrue(body["ok"])
        self.assertEqual(body["version"], "0.2.0")
        self.assertTrue(body["time"].endswith("+00:00"))

    def test_fresh_state_is_empty_and_well_shaped(self):
        snap = self.state()
        self.assertEqual(snap["chargers"], [])
        self.assertEqual(snap["units"], [])
        self.assertEqual(snap["alerts"], [])
        self.assertEqual(snap["events"], [])
        self.assertEqual(snap["images"], [])
        self.assertEqual(
            snap["meta"]["counts"], {"chargers": 0, "units": 0, "alerts_open": 0}
        )
        self.assertEqual(snap["meta"]["vision"]["state"], "placeholder")
        self.assertEqual(snap["meta"]["version"], "0.2.0")
        self.assertIn("telegram", snap)
        self.assertTrue(snap["telegram"]["configured"] is False)

    def test_index_returns_html(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("text/html", response.content_type)

    def test_unknown_api_route_is_json_404(self):
        response = self.client.get("/api/does-not-exist")
        self.assertEqual(response.status_code, 404)
        body = response.get_json()
        self.assertFalse(body["ok"])
        self.assertIn("error", body)


class TelemetryTests(CoreTestCase):
    def test_first_telemetry_creates_unit_and_logs_event(self):
        payload = {
            "charger_id": "C-09",
            "firmware": "0.1.0",
            "power": {"source": "mains", "battery_pct": 97, "input_voltage_v": 231.2},
            "link": {"lte_signal_dbm": -74, "carrier": "CelcomDigi", "transport": "lte"},
            "camera": {"state": "ok", "frames": 1204},
            "vitals": {"mcu_temp_c": 44.8, "uptime_s": 51200},
        }
        response = self.post_json("/api/units/U-009/telemetry", payload)
        self.assertEqual(response.status_code, 201)
        body = response.get_json()
        self.assertTrue(body["ok"])
        unit = body["unit"]
        self.assertEqual(unit["id"], "U-009")
        self.assertEqual(unit["charger_id"], "C-09")
        self.assertEqual(unit["status"], "online")
        self.assertEqual(unit["power_source"], "mains")
        self.assertEqual(unit["battery_pct"], 97)
        self.assertEqual(unit["lte_signal_dbm"], -74)
        self.assertEqual(unit["camera_state"], "ok")
        self.assertEqual(unit["mcu_temp_c"], 44.8)
        self.assertEqual(unit["uptime_s"], 51200)
        self.assertTrue(unit["first_seen"].endswith("+00:00"))
        self.assertTrue(unit["last_seen"].endswith("+00:00"))

        snap = self.state()
        self.assertEqual([u["id"] for u in snap["units"]], ["U-009"])
        events = [e for e in snap["events"] if e["kind"] == "unit"]
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["message"], "Diagnostic unit U-009 came online")

    def test_second_telemetry_merges_and_does_not_log_again(self):
        self.post_json("/api/units/U-009/telemetry", {"charger_id": "C-09", "firmware": "0.1.0"})
        response = self.post_json(
            "/api/units/U-009/telemetry",
            {"power": {"battery_pct": 50}, "camera": {"state": "degraded"}},
        )
        self.assertEqual(response.status_code, 201)
        unit = response.get_json()["unit"]
        self.assertEqual(unit["charger_id"], "C-09")
        self.assertEqual(unit["firmware"], "0.1.0")
        self.assertEqual(unit["battery_pct"], 50)
        self.assertEqual(unit["camera_state"], "degraded")
        events = [e for e in self.state()["events"] if e["kind"] == "unit"]
        self.assertEqual(len(events), 1)

    def test_telemetry_rejects_non_object_bodies(self):
        for data, content_type in (
            ("[]", "application/json"),
            ('"text"', "application/json"),
            ("not json at all", "application/json"),
            ("a=1", "application/x-www-form-urlencoded"),
        ):
            response = self.client.post(
                "/api/units/U-1/telemetry", data=data, content_type=content_type
            )
            self.assertEqual(response.status_code, 400, data)
            body = response.get_json()
            self.assertIn("error", body)
        self.client.get("/api/health")
        self.assertEqual(self.state()["units"], [])

    def test_telemetry_tolerates_wrong_types(self):
        payload = {
            "charger_id": 123,
            "firmware": ["x"],
            "power": "mains",
            "link": {"lte_signal_dbm": "strong", "carrier": 5},
            "camera": {"state": "exploded", "frames": "many"},
            "vitals": {"mcu_temp_c": True, "uptime_s": -5},
        }
        response = self.post_json("/api/units/U-010/telemetry", payload)
        self.assertEqual(response.status_code, 201)
        unit = response.get_json()["unit"]
        self.assertEqual(unit["status"], "online")
        self.assertEqual(unit["power_source"], "unknown")
        self.assertEqual(unit["camera_state"], "unknown")
        self.assertIsNone(unit["lte_signal_dbm"])
        self.assertIsNone(unit["mcu_temp_c"])

        nested_wrong = {
            "power": {"source": "solar", "battery_pct": "full", "input_voltage_v": None},
            "link": [],
            "camera": None,
            "vitals": 7,
        }
        response = self.post_json("/api/units/U-010/telemetry", nested_wrong)
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.get_json()["unit"]["power_source"], "unknown")

    def test_telemetry_battery_clamped_and_enum_lowercased(self):
        response = self.post_json(
            "/api/units/U-011/telemetry",
            {"power": {"source": "MAINS", "battery_pct": 140}, "camera": {"state": "OK"}},
        )
        unit = response.get_json()["unit"]
        self.assertEqual(unit["power_source"], "mains")
        self.assertEqual(unit["battery_pct"], 100)
        self.assertEqual(unit["camera_state"], "ok")


class ChargerLifecycleTests(CoreTestCase):
    def test_charger_rejects_non_object_bodies(self):
        response = self.client.post(
            "/api/chargers/C-1/state", data="[1,2]", content_type="application/json"
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("error", response.get_json())
        self.assertEqual(self.state()["chargers"], [])

    def test_faulted_with_fault_raises_one_alert_and_dedupes(self):
        response = self.post_fault()
        self.assertEqual(response.status_code, 201)
        charger = response.get_json()["charger"]
        self.assertEqual(charger["status"], "faulted")
        self.assertEqual(charger["fault"]["class"], "emergency_stop")

        alerts = self.alerts_for("C-09")
        self.assertEqual(len(alerts), 1)
        alert = alerts[0]
        self.assertEqual(alert["status"], "open")
        self.assertEqual(alert["fault_class"], "emergency_stop")
        self.assertEqual(alert["severity"], "critical")
        self.assertEqual(alert["title"], "Emergency stop pressed")
        self.assertEqual(alert["evidence"], ["screen_ocr: Emergency stop", "ocpp: Faulted"])
        self.assertEqual(alert["action"], FAULT_ACTION)
        self.assertIsNone(alert["acked_at"])
        self.assertIsNone(alert["acked_by"])
        self.assertNotIn("resolved_at", alert)

        # Repeat the same faulted state twice: still exactly one alert.
        self.post_fault()
        self.post_fault()
        self.assertEqual(len(self.alerts_for("C-09")), 1)
        self.assertEqual(self.state()["meta"]["counts"]["alerts_open"], 1)

    def test_faulted_without_fault_raises_nothing(self):
        response = self.post_json(
            "/api/chargers/C-10/state", {"status": "faulted", "metrics": {"power_w": 0}}
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.get_json()["charger"]["status"], "faulted")
        self.assertEqual(self.alerts_for("C-10"), [])

    def test_fault_missing_severity_defaults_to_major(self):
        response = self.post_fault(fault={"class": "mystery_fault", "summary": "Unknown thing"})
        self.assertEqual(response.status_code, 201)
        alert = self.alerts_for("C-09")[0]
        self.assertEqual(alert["fault_class"], "mystery_fault")
        self.assertEqual(alert["severity"], "major")
        self.assertEqual(alert["title"], "Fault")

    def test_ack_flow_and_no_duplicate_after_ack(self):
        self.post_fault()
        alert_id = self.alerts_for("C-09")[0]["id"]

        response = self.post_json("/api/alerts/%s/ack" % alert_id, {"by": "console"})
        self.assertEqual(response.status_code, 200)
        body = response.get_json()
        self.assertTrue(body["ok"])
        self.assertEqual(body["alert"]["status"], "acked")
        self.assertEqual(body["alert"]["acked_by"], "console")
        self.assertTrue(body["alert"]["acked_at"].endswith("+00:00"))

        # Accepting an already acked alert is a no-op, not an error.
        again = self.post_json("/api/alerts/%s/ack" % alert_id, {"by": "someone-else"})
        self.assertEqual(again.status_code, 200)
        self.assertEqual(again.get_json()["alert"]["status"], "acked")
        self.assertEqual(again.get_json()["alert"]["acked_by"], "console")

        # Re-posting the same faulted state after the ack creates NO new alert.
        self.post_fault()
        alerts = self.alerts_for("C-09")
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0]["id"], alert_id)
        self.assertEqual(alerts[0]["status"], "acked")

    def test_ack_defaults_to_operator_and_404(self):
        self.post_fault()
        alert_id = self.alerts_for("C-09")[0]["id"]
        response = self.post_json("/api/alerts/%s/ack" % alert_id, {})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["alert"]["acked_by"], "operator")

        response = self.post_json("/api/alerts/%s/ack" % alert_id, {"by": 42})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["alert"]["acked_by"], "operator")

        missing = self.post_json("/api/alerts/al-nope/ack", {"by": "console"})
        self.assertEqual(missing.status_code, 404)
        self.assertIn("error", missing.get_json())

    def test_ack_accepts_empty_body(self):
        self.post_fault()
        alert_id = self.alerts_for("C-09")[0]["id"]
        response = self.client.post("/api/alerts/%s/ack" % alert_id)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["alert"]["status"], "acked")

    def test_non_faulted_status_resolves_alerts_and_clears_fault(self):
        self.post_fault()
        alert_id = self.alerts_for("C-09")[0]["id"]
        self.post_json("/api/alerts/%s/ack" % alert_id, {"by": "console"})

        response = self.post_json(
            "/api/chargers/C-09/state",
            {"status": "available", "metrics": {"power_w": 0}},
        )
        self.assertEqual(response.status_code, 201)
        charger = response.get_json()["charger"]
        self.assertEqual(charger["status"], "available")
        self.assertIsNone(charger["fault"])
        self.assertIsNone(charger["recommended_action"])

        alerts = self.alerts_for("C-09")
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0]["status"], "resolved")
        self.assertTrue(alerts[0]["resolved_at"].endswith("+00:00"))

        # The alert stays visible as resolved, and the next post is a no-op.
        self.post_json("/api/chargers/C-09/state", {"status": "charging"})
        self.assertEqual(self.alerts_for("C-09")[0]["status"], "resolved")

    def test_recovery_then_new_fault_raises_new_alert(self):
        self.post_fault()
        first = self.alerts_for("C-09")[0]
        self.post_json("/api/alerts/%s/ack" % first["id"], {"by": "console"})
        self.post_json("/api/chargers/C-09/state", {"status": "available"})
        self.post_fault()
        alerts = self.alerts_for("C-09")
        self.assertEqual(len(alerts), 2)
        new_alert = [a for a in alerts if a["status"] == "open"]
        self.assertEqual(len(new_alert), 1)
        self.assertNotEqual(new_alert[0]["id"], first["id"])

    def test_different_fault_class_raises_parallel_alert(self):
        self.post_fault()
        self.post_fault(fault={"class": "cable_drop", "title": "Cable left on the floor", "severity": "minor"})
        alerts = self.alerts_for("C-09")
        self.assertEqual(len(alerts), 2)
        self.assertEqual({a["fault_class"] for a in alerts}, {"emergency_stop", "cable_drop"})

    def test_non_faulted_clears_legacy_fault_and_action(self):
        # A non-faulted update that still carries a fault/action must not keep them.
        response = self.post_json(
            "/api/chargers/C-11/state",
            {
                "status": "available",
                "fault": dict(EMERGENCY_FAULT),
                "recommended_action": dict(FAULT_ACTION),
            },
        )
        self.assertEqual(response.status_code, 201)
        charger = response.get_json()["charger"]
        self.assertIsNone(charger["fault"])
        self.assertIsNone(charger["recommended_action"])
        self.assertEqual(self.alerts_for("C-11"), [])

        # An existing fault is wiped when the charger recovers without a fault field.
        self.post_fault("C-11")
        self.assertEqual(len(self.alerts_for("C-11")), 1)
        self.post_json("/api/chargers/C-11/state", {"status": "offline"})
        charger = self.state()["chargers"][0]
        self.assertEqual(charger["status"], "offline")
        self.assertIsNone(charger["fault"])
        self.assertIsNone(charger["recommended_action"])
        self.assertEqual(self.alerts_for("C-11")[0]["status"], "resolved")

    def test_metrics_merge_and_status_is_lowercased(self):
        self.post_json(
            "/api/chargers/C-12/state",
            {"status": "AVAILABLE", "metrics": {"power_w": 0, "voltage_v": 230.5, "plugged": False}},
        )
        response = self.post_json(
            "/api/chargers/C-12/state",
            {"status": "Charging", "metrics": {"power_w": 6820, "plugged": True, "current_a": 29.5}},
        )
        charger = response.get_json()["charger"]
        self.assertEqual(charger["status"], "charging")
        self.assertEqual(
            charger["metrics"],
            {"power_w": 6820, "voltage_v": 230.5, "plugged": True, "current_a": 29.5},
        )
        kinds = [e for e in self.state()["events"] if e["kind"] == "charger"]
        messages = [e["message"] for e in kinds]
        self.assertIn("C-12 state changed: unknown → available", messages)
        self.assertIn("C-12 state changed: available → charging", messages)

    def test_charger_tolerates_wrong_types(self):
        payload = {
            "site": 12,
            "label": None,
            "status": 4,
            "metrics": "not-a-dict",
            "fault": "not-a-fault",
            "recommended_action": ["not", "an", "action"],
        }
        response = self.post_json("/api/chargers/C-13/state", payload)
        self.assertEqual(response.status_code, 201)
        charger = response.get_json()["charger"]
        self.assertEqual(charger["status"], "unknown")
        self.assertIsNone(charger["fault"])
        self.assertIsNone(charger["recommended_action"])

        payload = {
            "status": "faulted",
            "metrics": {"power_w": "lots", "voltage_v": None, "plugged": "yes", "screen": 5},
            "fault": {"class": 7, "title": None, "summary": 3, "evidence": "oops", "severity": "urgent"},
            "recommended_action": {"role": 5, "urgency": "now", "steps": ["ok", 3, ""]},
        }
        response = self.post_json("/api/chargers/C-13/state", payload)
        self.assertEqual(response.status_code, 201)
        charger = response.get_json()["charger"]
        self.assertEqual(charger["status"], "faulted")
        self.assertIsNone(charger["fault"])
        self.assertEqual(charger["metrics"], {"voltage_v": None})
        self.assertEqual(self.alerts_for("C-13"), [])

    def test_unknown_status_and_urgency_fall_back(self):
        self.post_json(
            "/api/chargers/C-14/state",
            {
                "status": "on-fire",
                "fault": {"class": "emergency_stop", "severity": "catastrophic"},
                "recommended_action": {"role": "Site staff", "urgency": "yesterday", "steps": ["Do a thing."]},
            },
        )
        snap = self.state()
        charger = snap["chargers"][0]
        self.assertEqual(charger["status"], "unknown")
        self.assertIsNone(charger["fault"])

        self.post_json(
            "/api/chargers/C-14/state",
            {
                "status": "faulted",
                "fault": {"class": "emergency_stop", "severity": "catastrophic"},
                "recommended_action": {"role": "Site staff", "urgency": "yesterday", "steps": ["Do a thing."]},
            },
        )
        alert = self.alerts_for("C-14")[0]
        self.assertEqual(alert["severity"], "major")
        self.assertEqual(alert["action"]["urgency"], "soon")

    def test_alert_hooks_fire_after_lock_and_survive_failures(self):
        events = []
        self.store.register_alert_hook(lambda kind, alert: events.append((kind, alert["id"], alert["status"])))

        def broken_hook(kind, alert):
            raise RuntimeError("hook exploded")

        self.store.register_alert_hook(broken_hook)

        self.post_fault()
        alert_id = self.alerts_for("C-09")[0]["id"]
        self.post_json("/api/alerts/%s/ack" % alert_id, {"by": "console"})
        self.post_json("/api/alerts/%s/ack" % alert_id, {"by": "console"})
        self.post_json("/api/chargers/C-09/state", {"status": "available"})
        self.assertEqual(
            events,
            [("raised", alert_id, "open"), ("acked", alert_id, "acked"), ("resolved", alert_id, "resolved")],
        )
        # Snapshot copies are detached from internal state.
        snap = self.state()
        snap["alerts"][0]["status"] = "tampered"
        self.assertEqual(self.state()["alerts"][0]["status"], "resolved")

    def test_alert_ordering_and_dedupe_survive_many_updates(self):
        for index in range(5):
            self.post_fault("C-%02d" % (index + 1), fault={"class": "cable_drop", "title": "Cable left on the floor"})
            self.post_fault("C-%02d" % (index + 1), fault={"class": "cable_drop", "title": "Cable left on the floor"})
        alerts = self.state()["alerts"]
        self.assertEqual(len(alerts), 5)
        self.assertEqual(alerts, sorted(alerts, key=lambda a: a["raised_at"], reverse=True))


class DiagnosisTests(CoreTestCase):
    def test_known_classes_are_echoed_with_static_tables(self):
        expectations = {
            "emergency_stop": ("critical", "Site staff", "immediate"),
            "supply_trip": ("critical", "Authorised electrician", "immediate"),
            "cable_damage": ("critical", "Technician", "immediate"),
            "screen_frozen": ("major", "Remote operator / technician", "soon"),
            "hardware_fault": ("major", "Technician", "soon"),
            "cable_drop": ("minor", "Site staff", "soon"),
            "internet_loss": ("minor", "Remote operator", "advisory"),
        }
        self.assertEqual(len(expectations), 7)
        for fault_class, (severity, role, urgency) in expectations.items():
            response = self.post_json(
                "/api/diagnosis/run",
                {"fault_class": fault_class, "vision": {"labels": []}, "telemetry": {}},
            )
            self.assertEqual(response.status_code, 200)
            body = response.get_json()
            self.assertTrue(body["ok"])
            result = body["result"]
            self.assertEqual(result["status"], "placeholder")
            self.assertEqual(result["fault_class"], fault_class)
            self.assertEqual(result["severity"], severity)
            self.assertEqual(result["confidence"], None)
            self.assertEqual(result["disposition"]["role"], role)
            self.assertEqual(result["disposition"]["urgency"], urgency)
            self.assertEqual(len(result["disposition"]["steps"]), 3)
            self.assertTrue(all(isinstance(s, str) and s.strip() for s in result["disposition"]["steps"]))
            self.assertTrue(result["note"])
            self.assertEqual(
                set(result.keys()), {"status", "fault_class", "severity", "confidence", "disposition", "note"}
            )

    def test_supply_trip_acceptance_example(self):
        body = self.post_json("/api/diagnosis/run", {"fault_class": "supply_trip"}).get_json()
        result = body["result"]
        self.assertEqual(result["severity"], "critical")
        self.assertEqual(result["disposition"]["role"], "Authorised electrician")
        self.assertIsNone(result["confidence"])
        self.assertEqual(result["status"], "placeholder")

    def test_unknown_or_missing_class(self):
        for payload in ({"fault_class": "warp_drive"}, {}, {"fault_class": 12}):
            result = self.post_json("/api/diagnosis/run", payload).get_json()["result"]
            self.assertIsNone(result["fault_class"])
            self.assertEqual(result["severity"], "unknown")
            self.assertIsNone(result["disposition"])
            self.assertEqual(result["status"], "placeholder")
            self.assertIsNone(result["confidence"])

    def test_disposition_returns_fresh_copy(self):
        first = engine.disposition_for("cable_drop")
        first["steps"].append("mutated")
        second = engine.disposition_for("cable_drop")
        self.assertNotIn("mutated", second["steps"])
        self.assertIsNone(engine.disposition_for("nope"))
        self.assertEqual(engine.severity_for("nope"), "major")
        self.assertEqual(engine.severity_for("nope", default="minor"), "minor")
        self.assertEqual(len(engine.DISPOSITION), 7)
        self.assertEqual(set(engine.DISPOSITION), set(engine.SEVERITY))

    def test_non_object_body_is_400(self):
        for data in ("[]", "4", "garbage"):
            response = self.client.post(
                "/api/diagnosis/run", data=data, content_type="application/json"
            )
            self.assertEqual(response.status_code, 400, data)
            self.assertIn("error", response.get_json())


class ImageTests(CoreTestCase):
    def upload_multipart(self, unit_id="U-002", filename="evidence.png", data=PNG_BYTES, extra=None):
        payload = {"image": (io.BytesIO(data), filename)}
        if extra:
            payload.update(extra)
        return self.client.post(
            "/api/units/%s/images" % unit_id,
            data=payload,
            content_type="multipart/form-data",
        )

    def test_multipart_upload_stores_file_and_returns_prediction(self):
        response = self.upload_multipart()
        self.assertEqual(response.status_code, 201)
        body = response.get_json()
        self.assertTrue(body["ok"])
        image = body["image"]
        self.assertEqual(image["unit_id"], "U-002")
        self.assertEqual(image["content_type"], "image/png")
        self.assertRegex(image["image_id"], r"^[0-9a-f]{12}$")
        self.assertEqual(image["filename"], image["image_id"] + ".png")
        self.assertEqual(image["url"], "/uploads/" + image["filename"])
        self.assertTrue(image["received_at"].endswith("+00:00"))

        prediction = body["prediction"]
        self.assertEqual(prediction["status"], "pending_model")
        self.assertEqual(prediction["model"], "placeholder-vision@0.0.0")
        self.assertEqual(prediction["labels"], [])
        self.assertIn("latency_ms", prediction)

        stored = self.upload_path / image["filename"]
        self.assertTrue(stored.is_file())
        self.assertEqual(stored.read_bytes(), PNG_BYTES)

        served = self.client.get(image["url"])
        self.assertEqual(served.status_code, 200)
        self.assertEqual(served.data, PNG_BYTES)
        self.assertEqual(served.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(served.headers.get("Content-Type"), "image/png")
        served.close()

        snap = self.state()
        self.assertEqual(len(snap["images"]), 1)
        entry = snap["images"][0]
        self.assertEqual(
            set(entry.keys()),
            {"image_id", "unit_id", "url", "received_at", "prediction_status", "labels"},
        )
        self.assertEqual(entry["image_id"], image["image_id"])
        self.assertEqual(entry["prediction_status"], "pending_model")
        self.assertEqual(entry["labels"], [])
        image_events = [e for e in snap["events"] if e["kind"] == "image"]
        self.assertEqual(len(image_events), 1)

    def test_base64_upload_with_meta_echo(self):
        raw = base64.b64encode(PNG_BYTES).decode("ascii")
        response = self.post_json(
            "/api/units/U-003/images",
            {"image_base64": raw, "meta": {"note": "screen capture", "frame": 12}},
        )
        self.assertEqual(response.status_code, 201)
        body = response.get_json()
        self.assertEqual(body["image"]["content_type"], "image/jpeg")
        self.assertTrue(body["image"]["filename"].endswith(".jpg"))
        self.assertEqual(body["image"]["meta"], {"note": "screen capture", "frame": 12})
        stored = self.upload_path / body["image"]["filename"]
        self.assertEqual(stored.read_bytes(), PNG_BYTES)

    def test_base64_data_uri_is_accepted(self):
        raw = base64.b64encode(PNG_BYTES).decode("ascii")
        response = self.post_json(
            "/api/units/U-003/images",
            {"image_base64": "data:image/png;base64," + raw},
        )
        self.assertEqual(response.status_code, 201)

    def test_bad_uploads_store_nothing(self):
        bad_cases = [
            self.upload_multipart(filename="malware.exe"),
            self.upload_multipart(filename="noext"),
            self.upload_multipart(data=b""),
            self.post_json("/api/units/U-002/images", {"image_base64": "!!!not base64!!!"}),
            self.post_json("/api/units/U-002/images", {"image_base64": ""}),
            self.post_json("/api/units/U-002/images", {"image_base64": "data:image/png,missing-marker"}),
            self.post_json("/api/units/U-002/images", {"image_base64": ["AAAA"]}),
            self.post_json("/api/units/U-002/images", {"meta": {"x": 1}}),
            self.client.post("/api/units/U-002/images", data="image=abc", content_type="application/x-www-form-urlencoded"),
            self.client.post("/api/units/U-002/images", data="[1]", content_type="application/json"),
        ]
        for response in bad_cases:
            self.assertEqual(response.status_code, 400)
            body = response.get_json()
            self.assertIn("error", body)
        self.assertEqual(list(self.upload_path.iterdir()), [])
        self.assertEqual(self.state()["images"], [])

    def test_upload_without_image_field(self):
        response = self.client.post(
            "/api/units/U-002/images",
            data={"other": (io.BytesIO(PNG_BYTES), "x.png")},
            content_type="multipart/form-data",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("error", response.get_json())

    def test_oversized_body_is_413_with_json_error(self):
        original = self.app.config["MAX_CONTENT_LENGTH"]
        self.app.config["MAX_CONTENT_LENGTH"] = 512
        try:
            response = self.upload_multipart(data=b"\x89PNG" + b"0" * 4096)
            self.assertEqual(response.status_code, 413)
            body = response.get_json()
            self.assertFalse(body["ok"])
            self.assertIn("error", body)
        finally:
            self.app.config["MAX_CONTENT_LENGTH"] = original
        self.assertEqual(list(self.upload_path.iterdir()), [])

    def test_uploads_route_rejects_bad_names_and_missing_files(self):
        for name in ("../app.py", "..%2Fapp.py", "abc.png", "0123456789ab.exe", "data.json"):
            response = self.client.get("/uploads/" + name)
            self.assertEqual(response.status_code, 404, name)
            self.assertIn("error", response.get_json())
        response = self.client.get("/uploads/0123456789ab.png")
        self.assertEqual(response.status_code, 404)

    def test_snapshot_images_capped_at_50_newest_first(self):
        raw = base64.b64encode(PNG_BYTES).decode("ascii")
        ids = []
        for _ in range(55):
            body = self.post_json("/api/units/U-001/images", {"image_base64": raw}).get_json()
            ids.append(body["image"]["image_id"])
        images = self.state()["images"]
        self.assertEqual(len(images), 50)
        self.assertEqual([i["image_id"] for i in images], list(reversed(ids))[:50])

    def test_model_status_endpoint_and_placeholder_shape(self):
        status = inference.model_status()
        self.assertEqual(
            status,
            {
                "name": "placeholder-vision",
                "version": "0.0.0",
                "loaded": True,
                "state": "placeholder",
                "note": inference.PlaceholderVision.note,
            },
        )
        self.assertIs(inference.get_model(), inference.get_model())
        prediction = inference.get_model().predict("whatever.jpg", {})
        self.assertEqual(prediction["status"], "pending_model")
        self.assertEqual(prediction["labels"], [])
        self.assertEqual(prediction["model"], "placeholder-vision@0.0.0")


class DemoAndSnapshotTests(CoreTestCase):
    def test_seed_produces_the_documented_dataset(self):
        response = self.client.post("/api/demo/seed")
        self.assertEqual(response.status_code, 200)
        body = response.get_json()
        self.assertEqual(body, {"ok": True, "seeded": {"units": 4, "chargers": 4}})

        snap = self.state()
        self.assertEqual(snap["meta"]["counts"], {"chargers": 4, "units": 4, "alerts_open": 2})
        self.assertEqual([c["id"] for c in snap["chargers"]], ["C-01", "C-02", "C-03", "C-04"])
        self.assertEqual([u["id"] for u in snap["units"]], ["U-001", "U-002", "U-003", "U-004"])

        chargers = {c["id"]: c for c in snap["chargers"]}
        self.assertEqual(chargers["C-01"]["status"], "charging")
        self.assertEqual(chargers["C-01"]["metrics"]["power_w"], 6820)
        self.assertEqual(chargers["C-01"]["site"], "KL Sentral — Bay 2")
        self.assertIsNone(chargers["C-01"]["fault"])
        self.assertEqual(chargers["C-02"]["status"], "faulted")
        self.assertEqual(chargers["C-02"]["fault"]["class"], "emergency_stop")
        self.assertEqual(chargers["C-02"]["fault"]["severity"], "critical")
        self.assertEqual(chargers["C-02"]["recommended_action"]["role"], "Site staff")
        self.assertEqual(chargers["C-03"]["status"], "available")
        self.assertEqual(chargers["C-04"]["status"], "faulted")
        self.assertEqual(chargers["C-04"]["fault"]["class"], "supply_trip")
        self.assertEqual(chargers["C-04"]["recommended_action"]["role"], "Authorised electrician")

        units = {u["id"]: u for u in snap["units"]}
        self.assertEqual(units["U-001"]["charger_id"], "C-01")
        self.assertEqual(units["U-001"]["power_source"], "mains")
        self.assertEqual(units["U-001"]["camera_state"], "ok")
        self.assertEqual(units["U-001"]["lte_signal_dbm"], -68)
        self.assertEqual(units["U-002"]["lte_signal_dbm"], -74)
        self.assertEqual(units["U-003"]["lte_signal_dbm"], -61)
        self.assertEqual(units["U-004"]["power_source"], "battery")
        self.assertEqual(units["U-004"]["battery_pct"], 71)
        self.assertEqual(units["U-004"]["camera_state"], "degraded")
        self.assertEqual(units["U-004"]["lte_signal_dbm"], -89)

        alerts = snap["alerts"]
        self.assertEqual(len(alerts), 2)
        self.assertEqual({a["status"] for a in alerts}, {"open"})
        self.assertEqual({a["fault_class"] for a in alerts}, {"emergency_stop", "supply_trip"})
        for alert in alerts:
            self.assertTrue(alert["evidence"])
            self.assertTrue(alert["action"]["steps"])

        kinds = {e["kind"] for e in snap["events"]}
        self.assertTrue({"unit", "charger", "alert"} <= kinds)
        self.assertLessEqual(len(snap["events"]), 60)

    def test_seed_is_idempotent_and_clear_wipes(self):
        self.client.post("/api/demo/seed")
        self.client.post("/api/demo/seed")
        snap = self.state()
        self.assertEqual(snap["meta"]["counts"], {"chargers": 4, "units": 4, "alerts_open": 2})
        self.assertEqual(len(snap["alerts"]), 2)

        response = self.client.post("/api/demo/clear")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"ok": True})
        snap = self.state()
        self.assertEqual(snap["chargers"], [])
        self.assertEqual(snap["units"], [])
        self.assertEqual(snap["alerts"], [])
        self.assertEqual(snap["events"], [])
        self.assertEqual(snap["meta"]["counts"], {"chargers": 0, "units": 0, "alerts_open": 0})

    def test_events_capped_at_200_and_returned_up_to_60(self):
        for index in range(230):
            self.store.add_event("charger", "event %d" % index)
        snap = self.state()
        self.assertEqual(len(snap["events"]), 60)
        self.assertEqual(snap["events"][0]["message"], "event 229")
        self.assertEqual(len(self.store._events), 200)

    def test_snapshot_is_sorted_and_detached(self):
        self.post_json("/api/units/U-B/telemetry", {})
        self.post_json("/api/units/U-A/telemetry", {})
        self.post_fault("C-B")
        self.post_fault("C-A")
        snap = self.state()
        self.assertEqual([u["id"] for u in snap["units"]], ["U-A", "U-B"])
        self.assertEqual([c["id"] for c in snap["chargers"]], ["C-A", "C-B"])
        snap["chargers"][0]["site"] = "hacked"
        snap["units"][0]["status"] = "offline"
        fresh = self.state()
        self.assertNotEqual(fresh["chargers"][0]["site"], "hacked")
        self.assertEqual(fresh["units"][0]["status"], "online")


class StreamTests(CoreTestCase):
    def test_stream_sends_connected_then_state_events(self):
        response = self.client.get("/api/stream", buffered=False)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.headers.get("Content-Type").startswith("text/event-stream"))
        self.assertEqual(response.headers.get("Cache-Control"), "no-cache, no-transform")
        iterator = iter(response.response)

        def chunk():
            raw = next(iterator)
            return raw.decode("utf-8") if isinstance(raw, bytes) else raw

        try:
            self.assertEqual(chunk(), "retry: 3000\n\n")
            first = chunk()
            self.assertIn("event: connected", first)
            self.assertIn("data: ", first)
            self.assertEqual(self.store.bus.subscriber_count(), 1)

            self.post_json("/api/units/U-001/telemetry", {"charger_id": "C-01"})
            second = chunk()
            self.assertTrue(second.startswith("event: state\n"))
            data = json.loads(second.split("data: ", 1)[1].strip())
            self.assertEqual(data["topic"], "state")
            self.assertIn("reason", data)

            self.post_fault("C-20")
            third = chunk()
            self.assertTrue(third.startswith("event: state\n"))
        finally:
            iterator.close()
            response.close()
        self.assertEqual(self.store.bus.subscriber_count(), 0)

    def test_publish_never_blocks_on_a_full_queue_and_drops_subscribers(self):
        sub = self.store.bus.subscribe()
        for index in range(self.store.bus.max_queue + 25):
            self.store.bus.publish("state", {"reason": "r%d" % index})
        self.assertEqual(sub.qsize(), self.store.bus.max_queue)
        self.store.bus.unsubscribe(sub)
        self.store.bus.unsubscribe(sub)
        self.assertEqual(self.store.bus.subscriber_count(), 0)

    def test_state_mutations_publish(self):
        sub = self.store.bus.subscribe()

        def drain():
            reasons = []
            while not sub.empty():
                item = sub.get_nowait()
                self.assertEqual(item["topic"], "state")
                reasons.append(item["reason"])
            return reasons

        try:
            self.post_json("/api/units/U-1/telemetry", {})
            self.assertIn("unit", drain())
            self.post_fault("C-1")
            self.assertIn("charger", drain())
            alert_id = self.alerts_for("C-1")[0]["id"]
            self.post_json("/api/alerts/%s/ack" % alert_id, {})
            self.assertIn("alert", drain())
            self.post_json("/api/chargers/C-1/state", {"status": "available"})
            self.assertIn("charger", drain())
            self.client.post("/api/demo/seed")
            self.assertTrue(drain())
            self.client.post("/api/demo/clear")
            self.assertIn("clear", drain())
            self.post_json("/api/units/U-1/images", {"image_base64": "aGVsbG8="})
            self.assertIn("image", drain())
        finally:
            self.store.bus.unsubscribe(sub)


class ImportAndTelegramSeamTests(CoreTestCase):
    def test_telegram_service_wired_into_app(self):
        self.assertIs(self.telegram.store, self.store)
        response = self.client.get("/api/telegram/status")
        self.assertEqual(response.status_code, 200)
        body = response.get_json()
        self.assertTrue(body["ok"])
        status = body["telegram"]
        self.assertFalse(status["configured"])
        self.assertEqual(status["chats"], [])
        self.assertEqual(self.state()["telegram"], status)

    def test_create_app_does_not_mutate_global_state_between_instances(self):
        other = app_module.create_app(upload_dir=str(self.upload_path))
        try:
            other_store = other.config["STORE"]
            self.assertIsNot(other_store, self.store)
            self.post_fault("C-30")
            self.assertEqual(other_store.snapshot()["chargers"], [])
        finally:
            other.config["TELEGRAM"].stop()


if __name__ == "__main__":
    unittest.main(verbosity=2)
