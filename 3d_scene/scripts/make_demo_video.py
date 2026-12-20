"""Build a polished 1280x720 H.264 MP4 demo video with burned-in English subtitles
and a companion .srt file using Pillow (frame rendering) + Blender 4.5 VSE (H.264 encode).
"""
from pathlib import Path
import subprocess
import textwrap
from PIL import Image, ImageDraw, ImageFont

BASE = Path(r"d:\dsh-mnemo\gemini workplace\ev_charger_demo")
SHOT_DIR = Path(r"C:\Users\Cyhd3\.gemini\antigravity\brain\69fa421e-d6ea-4b24-8f36-7aeccfcd5495\browser_sandbox\screenshots")
OUT_VIDEO = BASE / "SE3_EV_Charger_Demo_EN.mp4"
OUT_SRT = BASE / "SE3_EV_Charger_Demo_EN.srt"
WORK_DIR = BASE / "dist" / "video_frames"
WORK_DIR.mkdir(parents=True, exist_ok=True)

W, H = 1280, 720
FPS = 24
FADE_FRAMES = 10  # ~0.42s smooth crossfade

FONT_BOLD = r"C:\Windows\Fonts\segoeuib.ttf"
FONT_REG = r"C:\Windows\Fonts\segoeui.ttf"


def load_font(path, size):
    try:
        return ImageFont.truetype(path, size)
    except Exception:
        return ImageFont.load_default()


F_TITLE = load_font(FONT_BOLD, 44)
F_SUBTITLE_HERO = load_font(FONT_REG, 24)
F_BADGE = load_font(FONT_BOLD, 16)
F_CAP = load_font(FONT_REG, 22)
F_SMALL = load_font(FONT_REG, 17)


def make_card(title, subtitle, bullets, badge="SE-3 · MALAYSIA EV DIAGNOSTIC SYSTEM"):
    img = Image.new("RGBA", (W, H), (11, 18, 28, 255))
    draw = ImageDraw.Draw(img)
    # Subtle teal radial-like accent strip
    for i in range(0, W, 8):
        alpha = int(18 * (1 - abs(i - W * 0.5) / (W * 0.5)))
        draw.line([(i, 0), (i, H)], fill=(20, 184, 166, alpha), width=8)
    draw.rounded_rectangle([(84, 74), (520, 114)], radius=20, fill=(16, 42, 54, 230), outline=(45, 212, 191, 170), width=2)
    draw.text((106, 84), badge, font=F_BADGE, fill=(94, 234, 212, 255))
    draw.text((84, 150), title, font=F_TITLE, fill=(241, 245, 249, 255))
    draw.text((84, 218), subtitle, font=F_SUBTITLE_HERO, fill=(148, 163, 184, 255))
    draw.line([(84, 272), (W - 84, 272)], fill=(45, 212, 191, 110), width=2)
    y = 308
    for b in bullets:
        draw.ellipse([(88, y + 9), (100, y + 21)], fill=(45, 212, 191, 255))
        draw.text((118, y), b, font=F_CAP, fill=(226, 232, 240, 255))
        y += 52
    return img.convert("RGB")


def fit_screenshot(path):
    src = Image.open(path).convert("RGB")
    # Fit 1280x800 cleanly into 1280x720 with dark letterbox/pillarbox so nothing is cropped
    scale = min(W / src.width, H / src.height)
    nw, nh = int(round(src.width * scale)), int(round(src.height * scale))
    resized = src.resize((nw, nh), Image.Resampling.LANCZOS)
    canvas = Image.new("RGB", (W, H), (10, 15, 24))
    canvas.paste(resized, ((W - nw) // 2, (H - nh) // 2))
    return canvas


def overlay_hud(img, chapter, subtitle):
    base = img.convert("RGBA")
    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    # Subtle top-right chapter tag (avoids colliding with top-left brand/logo)
    if chapter:
        bbox = draw.textbbox((0, 0), chapter, font=F_BADGE)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        pad_x, pad_y = 16, 8
        rx2 = W - 22
        rx1 = rx2 - tw - pad_x * 2
        ry1 = 16
        ry2 = ry1 + th + pad_y * 2
        draw.rounded_rectangle([(rx1, ry1), (rx2, ry2)], radius=14,
                               fill=(9, 17, 28, 215), outline=(45, 212, 191, 180), width=2)
        draw.text((rx1 + pad_x, ry1 + pad_y - 1), chapter, font=F_BADGE, fill=(153, 246, 228, 255))

    # Broadcast-style bottom English subtitle bar
    if subtitle:
        lines = textwrap.wrap(subtitle, width=82)
        line_h = 30
        box_h = len(lines) * line_h + 24
        y1 = H - box_h - 18
        y2 = H - 18
        draw.rounded_rectangle([(44, y1), (W - 44, y2)], radius=14,
                               fill=(7, 12, 20, 225), outline=(56, 189, 248, 120), width=1)
        cy = y1 + 12
        for ln in lines:
            lb = draw.textbbox((0, 0), ln, font=F_CAP)
            lw = lb[2] - lb[0]
            draw.text(((W - lw) // 2, cy), ln, font=F_CAP, fill=(248, 250, 252, 255))
            cy += line_h

    return Image.alpha_composite(base, overlay).convert("RGB")


SCENES = [
    (
        None,
        "TITLE",
        4.0,
        "",
        "SE-3 Remote EV Charger Fault Diagnosis System: non-invasive edge sensing, 4G cloud ML diagnosis, and Telegram alerts.",
        make_card(
            "SE-3 Remote EV Charger Fault Diagnosis",
            "Non-Invasive Edge-to-Cloud Monitoring Demo · Malaysia",
            [
                "Field Hardware: Rear-tucked EVCase R4 on an independent ground pole (zero drilling)",
                "Adaptive Sensing: AC RGB LED Sensor / DC Screen Camera + 50 Hz Power + Car Sensor",
                "Power Resilience: 5 V Backup Battery (1–2 h) + 45 °C Thermal Charging Cutoff",
                "Cloud Pipeline: ESP32 Edge -> 4G LTE -> Cloud ML Diagnosis -> Telegram Alerts",
            ],
        ),
    ),
    (
        SHOT_DIR / "step_30_shot_1_shot_01_3d_overview_ac.png",
        "01 · PHYSICAL SITE (3D)",
        4.5,
        "01 · PHYSICAL SITE · AC POST",
        "At the physical Malaysian EV station, our diagnostic unit mounts discreetly behind the charger on an independent ground pole—zero drilling and minimal footprint.",
        None,
    ),
    (
        SHOT_DIR / "step_37_shot_1_shot_02_3d_evcase_exploded.png",
        "02 · EVCASE R4 CAD",
        4.0,
        "02 · EVCASE R4 ENCLOSURE",
        "Exploded CAD view of EVCase R4: ASA housing, silicone seal, lid with 16 M2 bolts, internal carrier, and PCB—positioned low and protected behind the charger.",
        None,
    ),
    (
        SHOT_DIR / "step_30_shot_3_shot_03_dash_normal.png",
        "03 · CLOUD DASHBOARD (NORMAL)",
        4.5,
        "03 · REMOTE CLOUD CONSOLE",
        "Remote operators view a clean, decluttered Cloud Dashboard—no live car park camera needed. Both Sentral Plaza bays report healthy charging (2/2 Online, 0 Open Faults).",
        None,
    ),
    (
        SHOT_DIR / "step_37_shot_2_shot_04_3d_ac_led_fault.png",
        "04 · SCENARIO 1: AC LED FAULT (SITE)",
        4.5,
        "04 · SCENARIO 1 · AC LED FAULT",
        "Scenario 1 (AC Wallbox): The screenless AC charger blinks red. Our optical RGB LED sensor detects the red pattern locally on ESP32 and uploads via 4G LTE.",
        None,
    ),
    (
        SHOT_DIR / "step_37_shot_3_shot_05_dash_ac_led_fault.png",
        "05 · SCENARIO 1: DASHBOARD ALERT",
        4.0,
        "05 · SCENARIO 1 · CLOUD ALERT",
        "The Cloud Dashboard immediately updates via SSE: Bay 02 turns Faulted (1/2 Online) and raises a clean, scannable alert routed to the Technician.",
        None,
    ),
    (
        SHOT_DIR / "step_37_shot_4_shot_06_dash_ac_led_drawer.png",
        "06 · SCENARIO 1: DETAIL DRAWER",
        5.0,
        "06 · CLICK FOR FULL EVIDENCE",
        "Clicking the alert opens the detail drawer with full ESP32 -> 4G -> Cloud ML diagnosis (95% confidence), RGB (245, 38, 38), 50 Hz ON, Car Sensor 0.85 m, and Telegram preview.",
        None,
    ),
    (
        SHOT_DIR / "step_47_shot_1_shot_07_3d_dc_e042.png",
        "07 · SCENARIO 2: DC E-042 FAULT",
        4.0,
        "07 · SCENARIO 2 · DC PILLAR OCR",
        "Scenario 2 (DC Pillar): When switched to a DC fast charger, a side-hugging micro-camera reads screen error code E-042 while remaining protected alongside the pillar.",
        None,
    ),
    (
        SHOT_DIR / "step_47_shot_2_shot_08_dash_dc_e042_drawer.png",
        "08 · SCENARIO 2: DC OCR DIAGNOSIS",
        4.5,
        "08 · CLOUD OCR + CRITICAL ALERT",
        "Cloud ML fuses OCR code E-042 with 0 kW output to diagnose an Emergency Stop (94% confidence), immediately alerting Site Staff via Telegram.",
        None,
    ),
    (
        SHOT_DIR / "step_47_shot_3_shot_09_dash_charger_trip.png",
        "09 · SCENARIO 3: SINGLE CHARGER TRIP",
        5.5,
        "09 · SINGLE CHARGER SUPPLY TRIP",
        "Scenario 3 (Single Charger Trip): Bay 02 loses 50 Hz mains, but its diagnostic unit stays on mains and Bay 01 keeps charging (1/2 Online)—confirming a single-charger trip for an Electrician.",
        None,
    ),
    (
        SHOT_DIR / "step_49_shot_1_shot_10_dash_station_blackout.png",
        "10 · SCENARIO 4: STATION BLACKOUT",
        5.5,
        "10 · STATION-WIDE BLACKOUT",
        "Scenario 4 (Station Blackout): When the entire station loses power, both bays go offline (0/2 Online) and both units switch to 5 V backup battery (84%/86%)—still reporting over 4G LTE.",
        None,
    ),
    (
        SHOT_DIR / "step_49_shot_2_shot_11_dash_blackout_drawer.png",
        "11 · SCENARIO 4: BACKUP BATTERY PROOF",
        5.5,
        "11 · UTILITY ESCALATION (TNB)",
        "Combining 50 Hz OFF, site mains loss, and 5 V backup battery switchover, Cloud ML confirms a Station-Wide Power Outage (99%) and escalates immediately to Site Facility / Utility (TNB).",
        None,
    ),
    (
        None,
        "OUTRO",
        4.0,
        "",
        "SE-3 delivers fast, accurate, non-invasive remote fault diagnosis—separating charger faults from site blackouts with live Cloud ML and Telegram alerts.",
        make_card(
            "End-to-End Remote Fault Diagnosis",
            "Built for Malaysian AC & DC Public EV Charging Stations",
            [
                "Zero Charger Intrusion: Independent rear pole & protected sensor arms",
                "Accurate Fault Isolation: AC LED RGB, DC Screen OCR, 50 Hz Power & Car Presence",
                "True Blackout Detection: 5 V Backup Battery + multi-bay correlation over 4G LTE",
                "Operator-First UI: Clean overview at a glance, rich Cloud ML evidence on click",
            ],
            badge="SE-3 · SUMMARY",
        ),
    ),
]


def fmt_srt_time(sec):
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = int(sec % 60)
    ms = int(round((sec - int(sec)) * 1000))
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def main():
    # Clean previous frames
    for f in WORK_DIR.glob("*.png"):
        f.unlink()

    rendered_slides = []
    srt_lines = []
    t_cursor = 0.0

    for idx, (shot_path, _name, dur, chapter, subtitle, custom_img) in enumerate(SCENES, 1):
        if custom_img is not None:
            slide_img = overlay_hud(custom_img, "", subtitle)
        else:
            assert shot_path.exists(), f"Missing screenshot: {shot_path}"
            slide_img = overlay_hud(fit_screenshot(shot_path), chapter, subtitle)
        rendered_slides.append((slide_img, int(round(dur * FPS))))
        srt_lines.append(f"{idx}\n{fmt_srt_time(t_cursor)} --> {fmt_srt_time(t_cursor + dur - 0.15)}\n{subtitle}\n")
        t_cursor += dur

    OUT_SRT.write_text("\n".join(srt_lines), encoding="utf-8")

    # Write PNG frame sequence with smooth crossfades between slides
    frame_idx = 0
    for i, (img, n_frames) in enumerate(rendered_slides):
        hold = n_frames - (FADE_FRAMES if i < len(rendered_slides) - 1 else 0)
        for _ in range(hold):
            frame_idx += 1
            img.save(WORK_DIR / f"frame_{frame_idx:05d}.png", compress_level=1)
        if i < len(rendered_slides) - 1:
            next_img = rendered_slides[i + 1][0]
            for f in range(1, FADE_FRAMES + 1):
                alpha = f / (FADE_FRAMES + 1)
                blended = Image.blend(img, next_img, alpha)
                frame_idx += 1
                blended.save(WORK_DIR / f"frame_{frame_idx:05d}.png", compress_level=1)

    total_frames = frame_idx
    print(f"Rendered {total_frames} frames ({total_frames / FPS:.1f}s) to {WORK_DIR}")

    # Encode to H.264 MP4 using Blender 4.5.5 LTS VSE built-in FFmpeg
    blender_script = WORK_DIR / "encode_mp4.py"
    blender_script.write_text(f"""
import bpy, os
scene = bpy.context.scene
scene.render.resolution_x = {W}
scene.render.resolution_y = {H}
scene.render.resolution_percentage = 100
scene.render.fps = {FPS}
scene.frame_start = 1
scene.frame_end = {total_frames}
scene.render.image_settings.file_format = 'FFMPEG'
scene.render.ffmpeg.format = 'MPEG4'
scene.render.ffmpeg.codec = 'H264'
scene.render.ffmpeg.constant_rate_factor = 'MEDIUM'
scene.render.ffmpeg.ffmpeg_preset = 'GOOD'
scene.render.filepath = r"{str(OUT_VIDEO)}"
scene.view_settings.view_transform = 'Standard'

if not scene.sequence_editor:
    scene.sequence_editor_create()
seq = scene.sequence_editor
files = sorted(f for f in os.listdir(r"{str(WORK_DIR)}") if f.startswith("frame_") and f.endswith(".png"))
strip = seq.sequences.new_image(
    name="DemoFrames",
    filepath=os.path.join(r"{str(WORK_DIR)}", files[0]),
    channel=1,
    frame_start=1,
)
for fn in files[1:]:
    strip.elements.append(fn)

bpy.ops.render.render(animation=True)
print("ENCODED_OK:", r"{str(OUT_VIDEO)}")
""", encoding="utf-8")

    blender_exe = r"C:\Program Files\Blender Foundation\Blender 4.5\blender.exe"
    cmd = [blender_exe, "-b", "--factory-startup", "--python-exit-code", "1", "-P", str(blender_script)]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        print(res.stdout[-2000:])
        print(res.stderr[-2000:])
        raise SystemExit(res.returncode)
    print(f"SUCCESS: {OUT_VIDEO} ({OUT_VIDEO.stat().st_size} bytes)")
    print(f"SRT: {OUT_SRT} ({OUT_SRT.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
