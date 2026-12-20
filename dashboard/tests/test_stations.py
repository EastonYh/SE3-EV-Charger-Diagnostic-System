"""Tests for station / charger registration, demo scenarios and data clearing.

The tests use the real Flask app through ``create_app`` and its test client.
Telegram is isolated to a temporary config file and a closed local API port,
so nothing touches the network or the real configuration.
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import app as app_module  # noqa: E402
from diagnosis.engine import FAULT_TITLES  # noqa: E402

# Fault classes that the scenario catalogue exposes as single-fault demos.
FAULT_SCENARIOS = (
    "emergency_stop",
    "supply_trip",
    "cable_damage",
    "screen_frozen",
    "hardware_fault",
    "cable_drop",
    "internet_loss",
)


class StationsTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = self._make_temp_dir()
        self._saved_env = {
            key: os.environ.get(key)
            for key in ("TELEGRAM_CONFIG", "TELEGRAM_API_BASE")
        }
        os.environ["TELEGRAM_CONFIG"] = os.path.join(self._tmp, "telegram.json")
        os.environ["TELEGRAM_API_BASE"] = "http://127.0.0.1:1"
        uploads = Path(self._tmp) / "uploads"
        uploads.mkdir(parents=True, exist_ok=True)
        self.app = app_module.create_app(upload_dir=str(uploads))
        self.app.config["TESTING"] = True
        self.store = self.app.config["STORE"]
        self.telegram = self.app.config["TELEGRAM"]
        self.client = self.app.test_client()

    def tearDown(self):
        self.telegram.stop()
        for key, value in self._saved_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        shutil.rmtree(self._tmp, ignore_errors=True)

    # -- helpers ------------------------------------------------------------

    @staticmethod
    def _make_temp_dir():
        """Create an isolated temp directory, preferring the standard one.

        Some locked-down Windows sandboxes make ``tempfile.mkdtemp`` return a
        directory that is created but cannot be written into. In that case a
        plainly created unique directory is used instead.
        """
        try:
            path = tempfile.mkdtemp(prefix="stations-test-")
            probe = os.path.join(path, "probe")
            os.mkdir(probe)
            os.rmdir(probe)
            return path
        except OSError:
            base = os.path.join(tempfile.gettempdir(), "stations-test-%d" % os.getpid())
            fallback = os.path.join(base, uuid.uuid4().hex[:12])
            os.makedirs(fallback, exist_ok=True)
            return fallback

    def post_json(self, path, payload, expected=201):
        response = self.client.post(path, json=payload)
        self.assertEqual(response.status_code, expected, response.get_data(as_text=True))
        return response.get_json()

    def post_raw(self, path, raw, expected=400):
        response = self.client.post(path, data=raw, content_type="application/json")
        self.assertEqual(response.status_code, expected, response.get_data(as_text=True))
        return response.get_json()

    def state(self):
        response = self.client.get("/api/state")
        self.assertEqual(response.status_code, 200)
        return response.get_json()

    def add_station(self, station_id="ST-1", name="KL Sentral"):
        body = self.post_json("/api/stations", {"id": station_id, "name": name})
        self.assertTrue(body["ok"])
        self.assertEqual(body["station"], {"id": station_id, "name": name})
        return body["station"]

    def add_charger(self, station_id, charger_id="C-01", **extra):
        payload = {"id": charger_id}
        payload.update(extra)
        body = self.post_json("/api/stations/%s/chargers" % station_id, payload)
        self.assertTrue(body["ok"])
        return body["charger"]

    def charger(self, cid):
        for item in self.state()["chargers"]:
            if item["id"] == cid:
                return item
        self.fail("charger %s not found" % cid)

    def fault_payload(self, fault_class="emergency_stop", **extra):
        payload = {
            "status": "faulted",
            "fault": {
                "class": fault_class,
                "title": FAULT_TITLES[fault_class],
                "summary": "Synthetic test fault.",
                "severity": "critical",
                "evidence": ["test: synthetic"],
            },
            "recommended_action": {
                "role": "Site staff",
                "urgency": "immediate",
                "steps": ["Inspect the charger."],
            },
        }
        payload.update(extra)
        return payload

    # -- stations -----------------------------------------------------------

    def test_state_starts_with_empty_stations_and_chargers(self):
        snap = self.state()
        self.assertEqual(snap["stations"], [])
        self.assertEqual(snap["chargers"], [])

    def test_create_station_and_read_it_back(self):
        self.add_station("ST-1", "KL Sentral")
        self.add_station("ST-2", "Petaling Jaya")
        snap = self.state()
        self.assertEqual(
            snap["stations"],
            [
                {"id": "ST-1", "name": "KL Sentral"},
                {"id": "ST-2", "name": "Petaling Jaya"},
            ],
        )
        self.assertEqual(snap["chargers"], [])

    def test_station_name_is_trimmed(self):
        body = self.post_json("/api/stations", {"id": "ST-1", "name": "  KL Sentral  "})
        self.assertEqual(body["station"]["name"], "KL Sentral")

    def test_empty_station_has_no_chargers(self):
        self.add_station("ST-1", "KL Sentral")
        snap = self.state()
        self.assertEqual(len(snap["stations"]), 1)
        self.assertEqual(snap["chargers"], [])

    def test_new_charger_defaults(self):
        self.add_station("ST-1", "KL Sentral")
        charger = self.add_charger("ST-1", "C-01")
        self.assertEqual(charger["id"], "C-01")
        self.assertEqual(charger["station_id"], "ST-1")
        self.assertEqual(charger["site"], "KL Sentral")
        self.assertEqual(charger["status"], "unknown")
        self.assertIsNone(charger["last_seen"])
        self.assertEqual(charger["label"], "")
        self.assertEqual(charger["bay"], "")
        stored = self.charger("C-01")
        self.assertEqual(stored["station_id"], "ST-1")
        self.assertEqual(stored["site"], "KL Sentral")
        self.assertIsNone(stored["last_seen"])

    def test_charge_site_includes_bay_and_optional_fields(self):
        self.add_station("ST-1", "KL Sentral")
        charger = self.add_charger("ST-1", "C-02", label="AC 7 kW", bay="Bay 3")
        self.assertEqual(charger["site"], "KL Sentral \u2014 Bay 3")
        self.assertEqual(charger["label"], "AC 7 kW")
        self.assertEqual(charger["bay"], "Bay 3")
        self.assertEqual(charger["station_id"], "ST-1")
        self.assertEqual(charger["status"], "unknown")
        self.assertIsNone(charger["last_seen"])

    def test_bay_only_site_suffix(self):
        self.add_station("ST-1", "KL Sentral")
        charger = self.add_charger("ST-1", "C-03", bay="Bay 1")
        self.assertEqual(charger["site"], "KL Sentral \u2014 Bay 1")

    def test_cannot_add_charger_without_station(self):
        self.post_json(
            "/api/stations/ghost/chargers", {"id": "C-01"}, expected=404
        )
        self.assertEqual(self.state()["chargers"], [])
        self.assertEqual(self.state()["stations"], [])

    def test_duplicate_station_id_and_name(self):
        self.add_station("ST-1", "KL Sentral")
        self.post_json(
            "/api/stations", {"id": "ST-1", "name": "Other"}, expected=409
        )
        self.post_json(
            "/api/stations", {"id": "ST-2", "name": "kl sentral"}, expected=409
        )
        self.assertEqual(len(self.state()["stations"]), 1)

    def test_duplicate_charger_id_and_already_registered(self):
        self.add_station("ST-1", "KL Sentral")
        self.add_station("ST-2", "Subang Jaya")
        self.add_charger("ST-1", "C-01")
        self.post_json(
            "/api/stations/ST-1/chargers", {"id": "C-01"}, expected=409
        )
        self.post_json(
            "/api/stations/ST-2/chargers", {"id": "C-01"}, expected=409
        )
        stored = self.charger("C-01")
        self.assertEqual(stored["station_id"], "ST-1")
        self.assertEqual(stored["site"], "KL Sentral")

    # -- validation ---------------------------------------------------------

    def test_invalid_station_content(self):
        bad_bodies = [
            {},
            {"id": "ST-1"},
            {"name": "KL Sentral"},
            {"id": "", "name": "KL Sentral"},
            {"id": "has space", "name": "KL Sentral"},
            {"id": "bad/slash", "name": "KL Sentral"},
            {"id": "x" * 65, "name": "KL Sentral"},
            {"id": 123, "name": "KL Sentral"},
            {"id": None, "name": "KL Sentral"},
            {"id": "ST-1", "name": ""},
            {"id": "ST-1", "name": "   "},
            {"id": "ST-1", "name": 42},
            {"id": "ST-1", "name": "n" * 101},
        ]
        for body in bad_bodies:
            with self.subTest(body=body):
                self.post_json("/api/stations", body, expected=400)
        for raw in ("[]", '"text"', "123", "{not json"):
            with self.subTest(raw=raw):
                self.post_raw("/api/stations", raw, expected=400)
        self.assertEqual(self.state()["stations"], [])

    def test_invalid_station_id_unassigned_reports_are_not_affected(self):
        self.post_raw("/api/stations", "null", expected=400)
        self.assertEqual(self.state()["stations"], [])

    def test_valid_boundary_ids(self):
        station_id = "S" + "a" * 63
        charger_id = "C_" + "b-" * 31
        self.assertEqual(len(station_id), 64)
        self.assertEqual(len(charger_id), 64)
        self.add_station(station_id, "Boundary Station")
        charger = self.add_charger(station_id, charger_id)
        self.assertEqual(charger["station_id"], station_id)
        self.assertEqual(self.charger(charger_id)["station_id"], station_id)

    def test_invalid_charger_content(self):
        self.add_station("ST-1", "KL Sentral")
        for charger_id in (
            "",
            "has space",
            "bad/slash",
            "bad.dot",
            "x" * 65,
            123,
            None,
        ):
            with self.subTest(charger_id=charger_id):
                self.post_json(
                    "/api/stations/ST-1/chargers",
                    {"id": charger_id},
                    expected=400,
                )
        bad_extras = [
            {"id": "C-01", "label": 5},
            {"id": "C-01", "bay": 5},
            {"id": "C-01", "label": "l" * 81},
            {"id": "C-01", "bay": "b" * 81},
        ]
        for body in bad_extras:
            with self.subTest(body=body):
                self.post_json("/api/stations/ST-1/chargers", body, expected=400)
        self.post_raw("/api/stations/ST-1/chargers", "[]", expected=400)
        self.post_raw("/api/stations/ST-1/chargers", "{bad", expected=400)
        self.assertEqual(self.state()["chargers"], [])

    def test_missing_body_fields_for_charger(self):
        self.add_station("ST-1", "KL Sentral")
        self.post_json("/api/stations/ST-1/chargers", {}, expected=400)
        self.assertEqual(self.state()["chargers"], [])

    # -- hardware reports and legacy claiming -------------------------------

    def test_hardware_report_creates_unassigned_charger(self):
        payload = {
            "site": "Legacy Site — Bay 9",
            "label": "DC 50 kW",
            "status": "charging",
            "metrics": {"power_w": 4200},
        }
        body = self.post_json("/api/chargers/C-09/state", payload)
        self.assertEqual(body["charger"]["id"], "C-09")
        stored = self.charger("C-09")
        self.assertIsNone(stored["station_id"])
        self.assertEqual(stored["site"], "Legacy Site — Bay 9")
        self.assertEqual(stored["status"], "charging")
        self.assertIsNotNone(stored["last_seen"])
        snap = self.state()
        self.assertEqual(snap["stations"], [])
        self.assertEqual([c["id"] for c in snap["chargers"]], ["C-09"])

    def test_hardware_report_cannot_change_ownership_or_site(self):
        self.add_station("ST-1", "KL Sentral")
        self.add_charger("ST-1", "C-01", label="AC 7 kW", bay="Bay 2")
        payload = {
            "site": "Hijacked Site",
            "label": "Changed",
            "status": "faulted",
            "fault": self.fault_payload()["fault"],
            "recommended_action": self.fault_payload()["recommended_action"],
        }
        self.post_json("/api/chargers/C-01/state", payload)
        stored = self.charger("C-01")
        self.assertEqual(stored["station_id"], "ST-1")
        self.assertEqual(stored["site"], "KL Sentral \u2014 Bay 2")
        self.assertEqual(stored["status"], "faulted")
        # A second report from another site still cannot move the charger.
        self.post_json(
            "/api/chargers/C-01/state",
            {"site": "Another Site", "status": "available"},
        )
        stored = self.charger("C-01")
        self.assertEqual(stored["station_id"], "ST-1")
        self.assertEqual(stored["site"], "KL Sentral \u2014 Bay 2")
        self.assertEqual(stored["status"], "available")
        self.assertEqual(len(self.state()["stations"]), 1)

    def test_claim_legacy_charger_keeps_data_and_uses_station_site(self):
        self.post_json(
            "/api/chargers/C-09/state",
            {"site": "Old Site", "label": "DC 50 kW", "status": "charging"},
        )
        self.add_station("ST-1", "KL Sentral")
        claimed = self.add_charger("ST-1", "C-09", bay="Bay 4")
        self.assertEqual(claimed["station_id"], "ST-1")
        self.assertEqual(claimed["site"], "KL Sentral \u2014 Bay 4")
        self.assertEqual(claimed["label"], "DC 50 kW")
        self.assertEqual(claimed["status"], "charging")
        self.assertIsNotNone(claimed["last_seen"])
        stored = self.charger("C-09")
        self.assertEqual(stored["station_id"], "ST-1")
        self.assertEqual(stored["site"], "KL Sentral \u2014 Bay 4")
        # Hardware report after claiming must not overwrite the site.
        self.post_json(
            "/api/chargers/C-09/state",
            {"site": "Old Site", "status": "available"},
        )
        stored = self.charger("C-09")
        self.assertEqual(stored["station_id"], "ST-1")
        self.assertEqual(stored["site"], "KL Sentral \u2014 Bay 4")
        self.assertEqual(stored["status"], "available")

    def test_claim_legacy_charger_without_label_or_bay(self):
        self.post_json(
            "/api/chargers/C-10/state",
            {"site": "Old Site", "label": "Legacy", "status": "available"},
        )
        self.add_station("ST-1", "KL Sentral")
        claimed = self.add_charger("ST-1", "C-10")
        self.assertEqual(claimed["site"], "KL Sentral")
        self.assertEqual(claimed["label"], "Legacy")
        self.assertEqual(claimed["station_id"], "ST-1")

    def test_claiming_unassigned_charger_links_active_alert_to_station(self):
        self.post_json("/api/chargers/C-11/state", self.fault_payload())
        alerts = self.state()["alerts"]
        self.assertEqual(len(alerts), 1)
        self.assertIsNone(alerts[0]["station_id"])
        self.add_station("ST-1", "KL Sentral")
        self.add_charger("ST-1", "C-11", bay="Bay 5")
        alerts = self.state()["alerts"]
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0]["station_id"], "ST-1")
        self.assertEqual(alerts[0]["site"], "KL Sentral \u2014 Bay 5")

    def test_second_claim_of_registered_charger_is_rejected(self):
        self.add_station("ST-1", "KL Sentral")
        self.add_station("ST-2", "Subang Jaya")
        self.add_charger("ST-1", "C-01", bay="Bay 1")
        self.post_json(
            "/api/stations/ST-2/chargers", {"id": "C-01", "bay": "Bay 9"}, expected=409
        )
        stored = self.charger("C-01")
        self.assertEqual(stored["station_id"], "ST-1")
        self.assertEqual(stored["site"], "KL Sentral \u2014 Bay 1")

    # -- alerts follow the charger's station ---------------------------------

    def test_alert_station_matches_charger_station(self):
        self.add_station("ST-1", "KL Sentral")
        self.add_charger("ST-1", "C-01", bay="Bay 2")
        payload = self.fault_payload("supply_trip")
        self.post_json("/api/chargers/C-01/state", payload)
        snap = self.state()
        charger = self.charger("C-01")
        self.assertEqual(len(snap["alerts"]), 1)
        alert = snap["alerts"][0]
        self.assertEqual(alert["charger_id"], "C-01")
        self.assertEqual(alert["station_id"], charger["station_id"])
        self.assertEqual(alert["site"], charger["site"])
        self.assertEqual(alert["site"], "KL Sentral \u2014 Bay 2")
        self.assertEqual(alert["fault_class"], "supply_trip")
        self.assertEqual(alert["status"], "open")

    def test_unassigned_fault_alert_has_null_station(self):
        self.post_json("/api/chargers/C-99/state", self.fault_payload())
        alert = self.state()["alerts"][0]
        self.assertIsNone(alert["station_id"])
        self.assertEqual(alert["site"], "")

    # -- error scenarios leave data untouched --------------------------------

    def test_errors_do_not_corrupt_existing_data(self):
        self.add_station("ST-1", "KL Sentral")
        self.add_charger("ST-1", "C-01", label="AC 7 kW", bay="Bay 2")
        before = self.state()
        before_stations = before["stations"]
        before_chargers = before["chargers"]

        failures = [
            ("/api/stations", {"id": "ST-1", "name": "Duplicate"}),
            ("/api/stations", {"id": "bad id", "name": "Bad"}),
            ("/api/stations", {"id": "ST-2", "name": ""}),
            ("/api/stations/ST-1/chargers", {"id": "C-01"}),
            ("/api/stations/ST-1/chargers", {"id": "bad id"}),
            ("/api/stations/ST-1/chargers", {"id": "C-02", "label": 7}),
            ("/api/stations/missing/chargers", {"id": "C-03"}),
            ("/api/stations/missing/chargers", {"id": "C-03", "bay": "Bay 1"}),
        ]
        for path, payload in failures:
            with self.subTest(path=path, payload=payload):
                response = self.client.post(path, json=payload)
                self.assertIn(response.status_code, (400, 404, 409))
                self.assertFalse(response.get_json()["ok"])
                snap = self.state()
                self.assertEqual(snap["stations"], before_stations)
                self.assertEqual(snap["chargers"], before_chargers)

        for bad in ({"scenario": "does_not_exist"}, {"scenario": 12}, {"scenario": ""}):
            with self.subTest(bad=bad):
                response = self.client.post("/api/demo/seed", json=bad)
                self.assertEqual(response.status_code, 400)
                snap = self.state()
                self.assertEqual(snap["stations"], before_stations)
                self.assertEqual(snap["chargers"], before_chargers)
        self.post_raw("/api/demo/seed", "[1, 2]", expected=400)
        snap = self.state()
        self.assertEqual(snap["stations"], before_stations)
        self.assertEqual(snap["chargers"], before_chargers)

    # -- scenario catalogue -------------------------------------------------

    def scenarios(self):
        response = self.client.get("/api/demo/scenarios")
        self.assertEqual(response.status_code, 200)
        body = response.get_json()
        self.assertTrue(body["ok"])
        self.assertIsInstance(body["scenarios"], list)
        return body["scenarios"]

    def seed(self, scenario=None):
        if scenario is None:
            response = self.client.post("/api/demo/seed")
        else:
            response = self.client.post("/api/demo/seed", json={"scenario": scenario})
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        return response.get_json()

    def test_scenario_catalogue_has_nine_well_formed_entries(self):
        scenarios = self.scenarios()
        self.assertEqual(len(scenarios), 9)
        ids = [item["id"] for item in scenarios]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertIn("healthy", ids)
        self.assertIn("mixed", ids)
        for fault_class in FAULT_SCENARIOS:
            self.assertIn(fault_class, ids)
        for item in scenarios:
            with self.subTest(scenario=item.get("id")):
                self.assertEqual(
                    set(item.keys()), {"id", "title", "description", "expected"}
                )
                for key in ("id", "title", "description", "expected"):
                    self.assertIsInstance(item[key], str)
                for key in ("title", "description", "expected"):
                    self.assertTrue(item[key].strip(), key)
                self.assertIn(item["id"], ("healthy", "mixed") + FAULT_SCENARIOS)

    def test_seed_returns_original_shape_and_replaces_state(self):
        self.add_station("ST-1", "KL Sentral")
        self.add_charger("ST-1", "C-OLD")
        body = self.seed("healthy")
        self.assertTrue(body["ok"])
        self.assertEqual(set(body["seeded"].keys()), {"units", "chargers"})
        self.assertIsInstance(body["seeded"]["units"], int)
        self.assertIsInstance(body["seeded"]["chargers"], int)
        snap = self.state()
        ids = {c["id"] for c in snap["chargers"]}
        self.assertNotIn("C-OLD", ids)
        self.assertEqual(ids, {"C-01", "C-02", "C-03", "C-04"})
        self.assertTrue(all(c["station_id"] in {s["id"] for s in snap["stations"]} for c in snap["chargers"]))

    def test_healthy_scenario_has_no_alerts(self):
        self.seed("healthy")
        snap = self.state()
        self.assertTrue(snap["chargers"])
        self.assertTrue(snap["stations"])
        self.assertEqual([a for a in snap["alerts"] if a["status"] in ("open", "acked")], [])
        self.assertEqual(snap["alerts"], [])

    def test_default_seed_without_body_is_mixed(self):
        body = self.seed()
        self.assertTrue(body["ok"])
        snap = self.state()
        active = [a for a in snap["alerts"] if a["status"] in ("open", "acked")]
        self.assertEqual(len(active), 2)

    def test_mixed_scenario_has_two_alerts(self):
        self.seed("mixed")
        snap = self.state()
        active = [a for a in snap["alerts"] if a["status"] in ("open", "acked")]
        self.assertEqual(len(active), 2)
        self.assertEqual(
            {a["fault_class"] for a in active}, {"emergency_stop", "supply_trip"}
        )

    def test_each_fault_scenario_has_expected_alert(self):
        self.assertEqual(set(FAULT_SCENARIOS), set(FAULT_TITLES.keys()))
        for fault_class in FAULT_SCENARIOS:
            with self.subTest(scenario=fault_class):
                self.seed(fault_class)
                snap = self.state()
                active = [a for a in snap["alerts"] if a["status"] in ("open", "acked")]
                self.assertEqual(len(active), 1)
                self.assertEqual(active[0]["fault_class"], fault_class)
                chargers = {c["id"]: c for c in snap["chargers"]}
                self.assertIn(active[0]["charger_id"], chargers)
                self.assertTrue(active[0]["charger_id"])
                # A faulted charger backs the alert.
                self.assertEqual(
                    chargers[active[0]["charger_id"]]["status"], "faulted"
                )
                self.assertEqual(
                    chargers[active[0]["charger_id"]]["fault"]["class"], fault_class
                )

    def test_every_seeded_alert_matches_its_charger_station(self):
        for scenario in ("healthy", "mixed") + FAULT_SCENARIOS:
            with self.subTest(scenario=scenario):
                self.seed(scenario)
                snap = self.state()
                stations = {s["id"]: s for s in snap["stations"]}
                chargers = {c["id"]: c for c in snap["chargers"]}
                for charger in snap["chargers"]:
                    station_id = charger["station_id"]
                    self.assertIsNotNone(station_id)
                    self.assertIn(station_id, stations)
                    station = stations[station_id]
                    expected_site = station["name"]
                    if charger.get("bay"):
                        expected_site = "%s \u2014 %s" % (expected_site, charger["bay"])
                    self.assertEqual(charger["site"], expected_site)
                for alert in snap["alerts"]:
                    charger = chargers[alert["charger_id"]]
                    self.assertEqual(alert["station_id"], charger["station_id"])
                    self.assertEqual(alert["site"], charger["site"])
                    self.assertIn(alert["station_id"], stations)

    def test_seed_rejects_unknown_scenario_after_valid_seed(self):
        self.seed("mixed")
        before = self.state()
        response = self.client.post("/api/demo/seed", json={"scenario": "unknown"})
        self.assertEqual(response.status_code, 400)
        after = self.state()
        self.assertEqual(after["stations"], before["stations"])
        self.assertEqual(after["chargers"], before["chargers"])
        self.assertEqual(after["alerts"], before["alerts"])

    # -- clearing -----------------------------------------------------------

    def test_clear_removes_stations_chargers_and_alerts(self):
        self.add_station("ST-1", "KL Sentral")
        self.add_charger("ST-1", "C-01", bay="Bay 2")
        self.post_json("/api/chargers/C-01/state", self.fault_payload())
        self.assertIsNotNone(self.state()["alerts"])
        response = self.client.post("/api/demo/clear")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json()["ok"])
        snap = self.state()
        self.assertEqual(snap["stations"], [])
        self.assertEqual(snap["chargers"], [])
        self.assertEqual(snap["alerts"], [])
        # After clearing, the same ids can be registered again.
        self.add_station("ST-1", "KL Sentral")
        self.add_charger("ST-1", "C-01", bay="Bay 2")
        self.assertEqual(len(self.state()["chargers"]), 1)

    def test_store_clear_removes_registrations(self):
        self.add_station("ST-1", "KL Sentral")
        self.add_charger("ST-1", "C-01")
        self.store.clear()
        snap = self.state()
        self.assertEqual(snap["stations"], [])
        self.assertEqual(snap["chargers"], [])


if __name__ == "__main__":
    unittest.main()
