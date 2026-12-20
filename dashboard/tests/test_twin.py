import os
import unittest
from unittest.mock import patch

from app import create_app
from diagnosis.engine import diagnose_telemetry


class TwinTests(unittest.TestCase):
    def setUp(self):
        with patch.dict(os.environ, TELEGRAM_CONFIG="tests/.work/twin-no-bot.json"):
            app = create_app()
        self.addCleanup(app.config["TELEGRAM"].stop)
        self.store = app.config["STORE"]
        self.client = app.test_client()

    def test_scene(self):
        dashboard = self.client.get("/")
        self.assertEqual(dashboard.status_code, 200)
        self.assertNotIn(b"<iframe", dashboard.data)
        self.assertNotIn(b"twinFrame", dashboard.data)
        self.assertNotIn(b"/static/js/twin.js", dashboard.data)
        self.assertIn(b'role="tablist"', dashboard.data)
        with self.client.get("/3d-scene") as response:
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.content_type, "text/html; charset=utf-8")
            self.assertIn(b"Open Cloud Dashboard", response.data)
            self.assertIn(b"/api/twin/simulate", response.data)
            for item in self.client.get("/api/twin/scenarios").json["scenarios"]:
                self.assertIn(f'value="{item["id"]}"'.encode(), response.data)

    def test_diagnosis(self):
        for data, expected in [
            (dict(battery_temp_c=45), "unit_thermal_cutoff"),
            (dict(battery_temp_c=44.9), "normal"),
            (dict(led_rgb=[245, 38, 38]), "ac_led_fault"),
            (dict(screen_class="blank", power_50hz_on=False, power_source="mains"), "supply_trip"),
            (dict(screen_class="blank", power_50hz_on=False, power_source="battery"), "station_blackout"),
            (dict(ocr_code="E-042"), "emergency_stop"),
            (dict(car_distance_m=.85, plugged=False), "cable_drop"),
        ]:
            result = diagnose_telemetry(data)
            self.assertEqual(result["fault_class"], expected)
            response = self.client.post("/api/diagnosis/run", json=data)
            self.assertEqual(response.json["result"], result)

    def test_live_scenarios(self):
        expected = {
            "normal": ("normal", .99),
            "ac_led_red_fault": ("ac_led_fault", .95),
            "dc_screen_blank": ("screen_blank", .96),
            "dc_ocr_error_code": ("emergency_stop", .94),
            "mains_power_outage": ("supply_trip", .98),
            "station_blackout": ("station_blackout", .99),
            "car_parked_not_charging": ("cable_drop", .91),
            "battery_thermal_cutoff": ("unit_thermal_cutoff", .99),
        }
        catalog = self.client.get("/api/twin/scenarios").json["scenarios"]
        self.assertEqual([s["id"] for s in catalog], list(expected))
        hooks = []
        self.store.register_alert_hook(lambda kind, alert: hooks.append(kind))
        queue = self.store.bus.subscribe()
        self.addCleanup(self.store.bus.unsubscribe, queue)
        for kind in ("AC", "DC"):
            for scenario in [*expected, "normal"]:
                with self.subTest(kind=kind, scenario=scenario):
                    response = self.client.post("/api/twin/simulate", json=dict(scenario=scenario, charger_type=kind))
                    self.assertEqual(response.status_code, 200)
                    data = response.get_json()
                    d = data["cloud_diagnosis"]
                    self.assertEqual((d["fault_class"], d["confidence"]), expected[scenario])
                    self.assertEqual(data["charger"]["station_id"], "ST-SP")
                    self.assertEqual(data["unit"]["led_rgb"], data["charger"]["metrics"]["led_rgb"])
                    self.assertEqual(data["unit"]["status"], "online")
                    self.assertEqual(data["twin_command"]["chargerType"], data["charger_type"])
                    active = [a for a in self.store.snapshot()["alerts"] if a["status"] == "open"]
                    expected_open = 2 if scenario == "station_blackout" else int(scenario != "normal")
                    self.assertEqual(len(active), expected_open)
                    if active:
                        self.assertIn("[SIMULATION]", active[0]["summary"])
                        self.assertEqual(active[0]["fault_class"], d["fault_class"])
                        self.assertIn(active[0]["action"]["role"], data["telegram_preview"])
                    if scenario == "battery_thermal_cutoff":
                        self.assertTrue(data["unit"]["charging_cutoff"])
                        self.assertEqual(data["charger"]["status"], "charging")
                    if scenario == "mains_power_outage":
                        self.assertEqual(data["unit"]["power_source"], "mains")
                    if scenario == "station_blackout":
                        self.assertEqual(data["unit"]["power_source"], "battery")
                        self.assertEqual(data["unit"]["battery_pct"], 84)
        self.assertFalse(queue.empty())
        self.assertEqual(hooks.count("raised"), 16)
        self.assertEqual(hooks.count("resolved"), 16)
        self.assertEqual(self.client.post("/api/twin/simulate", json={"scenario":"bad"}).status_code, 400)
