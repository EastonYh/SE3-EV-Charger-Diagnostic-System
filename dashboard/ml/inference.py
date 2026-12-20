"""Vision model interface and the honest placeholder implementation.

``get_model()`` returns a lazily loaded process singleton.  ``predict()``
always returns the shape::

    {"status": "ok" | "pending_model" | "error",
     "model": "name@version",
     "labels": [{"label": str, "confidence": float | None, "bbox": [x, y, w, h]}],
     "latency_ms": float,
     "note"?: str}

The placeholder performs no image analysis and says so: ``status`` is
``pending_model`` and ``labels`` is empty.  It never invents a label or a
confidence value.
"""

from __future__ import annotations

import threading
import time

VALID_STATES = ("placeholder", "ready", "error")


class VisionModel:
    """Minimal interface a real vision model has to satisfy."""

    name = "vision"
    version = "0.0.0"
    state = "ready"
    note = ""

    def __init__(self):
        self.loaded = False
        self._load_lock = threading.Lock()

    # -- lifecycle ---------------------------------------------------------

    def load(self):
        """Load the model once; subsequent calls are no-ops."""
        with self._load_lock:
            if not self.loaded:
                self._load()
                self.loaded = True
        return self

    def _load(self):
        """Subclass hook: acquire weights / warm up.  Must be idempotent."""

    # -- inference ---------------------------------------------------------

    @property
    def model_id(self):
        return "%s@%s" % (self.name, self.version)

    def predict(self, image_path, meta=None):
        """Analyse one stored image and return the prediction dict."""
        raise NotImplementedError

    def status(self):
        return {
            "name": self.name,
            "version": self.version,
            "loaded": bool(self.loaded),
            "state": self.state,
            "note": self.note,
        }


class PlaceholderVision(VisionModel):
    """No-op model used until a real analyser is fitted.

    It is deliberately explicit: ``pending_model`` means "stored, not yet
    analysed", which the UI must not confuse with "analysis found nothing".
    """

    name = "placeholder-vision"
    version = "0.0.0"
    state = "placeholder"
    note = (
        "Placeholder vision model: evidence images are stored but not analysed "
        "until a real model is wired in."
    )

    def _load(self):
        return None

    def predict(self, image_path, meta=None):
        started = time.perf_counter()
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        return {
            "status": "pending_model",
            "model": self.model_id,
            "labels": [],
            "latency_ms": round(elapsed_ms, 3),
            "note": self.note,
        }


_model = None
_model_lock = threading.Lock()


def get_model():
    """Return the process-wide model singleton, loading it on first use."""
    global _model
    if _model is None:
        with _model_lock:
            if _model is None:
                model = PlaceholderVision()
                model.load()
                _model = model
    return _model


def model_status():
    """Return ``{name, version, loaded, state, note}`` for the snapshot.

    Never raises and never returns a blank state: an unusable model reports
    ``state: "error"`` with an explanatory note.
    """
    try:
        model = get_model()
        raw = model.status()
    except Exception as exc:  # pragma: no cover - defensive
        return {
            "name": "vision",
            "version": "0.0.0",
            "loaded": False,
            "state": "error",
            "note": "Vision model status unavailable: %s" % (str(exc) or exc.__class__.__name__),
        }

    if not isinstance(raw, dict):
        raw = {}
    name = raw.get("name")
    version = raw.get("version")
    state = raw.get("state")
    note = raw.get("note")
    return {
        "name": name if isinstance(name, str) and name else "vision",
        "version": version if isinstance(version, str) and version else "0.0.0",
        "loaded": bool(raw.get("loaded", False)),
        "state": state if state in VALID_STATES else "error",
        "note": note if isinstance(note, str) else "",
    }


# One-nearest-neighbour reference samples for the simulator. Columns are
# loss of mains, thermal trip, E-stop OCR, red AC, blank DC, idle parked,
# generic display error, edge alarm and stopped output. Confidence values
# are demo targets, not probabilities calibrated on field observations.
REFERENCE = {
    "normal":               ((0,0,0,0,0,0,0,0,0,0), .99),
    "station_blackout":     ((1,1,0,0,0,1,0,0,1,1), .99),
    "supply_trip":          ((0,1,0,0,0,1,0,0,1,1), .98),
    "unit_thermal_cutoff":  ((0,0,1,0,0,0,0,0,1,0), .99),
    "emergency_stop":       ((0,0,0,1,0,0,0,1,1,1), .94),
    "ac_led_fault":         ((0,0,0,0,1,0,0,0,1,1), .95),
    "screen_blank":         ((0,0,0,0,0,1,0,0,1,1), .96),
    "cable_drop":           ((0,0,0,0,0,0,1,0,1,1), .91),
    "screen_frozen":        ((0,0,0,0,0,0,0,1,1,1), .92),
    "hardware_fault":       ((0,0,0,0,0,0,0,0,1,1), .91),
}


def _is_dc(data):
    default = "DC" if data.get("screen_class") or data.get("ocr_code") else "AC"
    return data.get("charger_type", default) == "DC"


def edge_check(data):
    dc = _is_dc(data)
    rgb = data.get("led_rgb") or [0, 0, 0]
    red = not dc and (data.get("led_pattern") == "blink_red" or
                      rgb[0] > 160 and rgb[0] > 2 * max(rgb[1:]))
    screen = data.get("screen_class", "unknown")
    present = data.get("car_present", data.get("car_distance_m", 99) <= 1.5)
    stopped = data.get("power_w", 0) == 0
    parked = present and stopped and (data.get("plugged") is False or
             ("plugged" not in data and "power_w" in data and
              (screen == "available" or data.get("led_pattern") == "solid_green")))
    outage = not data.get("power_50hz_on", data.get("power_source") != "battery")
    site_outage = outage and (data.get("power_source") == "battery" or data.get("site_mains_on") is False)
    hot = data.get("charging_cutoff", False) or data.get("battery_temp_c", 0) >= 45
    blank = dc and screen == "blank" and data.get("car_present", True)
    error = dc and screen == "error"
    # ESP32 pre-check uses local signals only. OCR is fused in the cloud.
    flags = (site_outage, outage, hot, red, blank, parked, error)
    names = ("station blackout (5V battery)", "charger mains lost", "thermal protection", "red LED", "dark LCD", "plug idle", "display error")
    verdict = next((name for name, flag in zip(names, flags) if flag), "clear")
    alarm = any(flags) or data.get("edge_fault") is True
    return flags, alarm, verdict


def predict_sensors(data):
    flags, alarm, verdict = edge_check(data)
    site_outage, outage, hot, red, blank, parked, error = flags
    dc = _is_dc(data)
    screen = data.get("screen_class", "unknown")
    code = data.get("ocr_code", "").strip().upper() if dc else ""
    stopped = data.get("power_w", 0) == 0
    error = error or bool(code)
    features = (site_outage, outage, hot, code == "E-042", red, blank, parked, error, alarm, stopped)
    weights = (256, 128, 64, 32, 16, 8, 4, 3, 2, 1)

    def distance(label):
        sample, _ = REFERENCE[label]
        return sum(w for w, x, y in zip(weights, features, sample) if x != y)

    label = min(REFERENCE, key=distance)
    vision = ("error" if code else screen) if dc else ("blink_red" if red else data.get("led_pattern", "unknown"))
    return label, REFERENCE[label][1], vision, data.get("edge_verdict") or verdict, alarm
