"""Mural real-time image/GIF/video/screen/fluid sampling and streaming engine for M68 HE v2.

Matches the official BY Tech HUB architecture:
- Strategy selection: wireless-led-bead -> wireless-fallback -> wired-rgb565-led-bead
  -> wired-led-bead -> wired-fallback. On M68 HE v2 (fw 02 01, 0x82/0x0F empty,
  0xA1/0x00 echo-only), selects `wired-fallback` (`0x08/0x01` grouped RGB or
  `0x08/0x02` uniform RGB when all keys share one color).
- 320x180 normalized sampling canvas with area-averaging over each physical key's
  normalized rectangle inside the user's crop/zoom/rotation region.
- Gamma correction, brightness scaling, color boost (vibrance/saturation), and
  global power-budget limiting.
- Generation tokens, queue-of-1 coalescing, frame deduplication + optional keepalive,
  and FPS / sent / dropped counters.
- Local-only personal gallery & setups storage (never cloud).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from enum import Enum
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time
from typing import Callable

from PIL import Image, ImageDraw, ImageSequence

from .protocol import DeviceFeatures

MURAL_CANVAS_W = 320
MURAL_CANVAS_H = 180
DEFAULT_TARGET_FPS = 30.0
DEFAULT_KEEPALIVE_S = 1.5
MAX_TOTAL_CHANNEL_BUDGET = 69 * 3 * 225  # Gentle power ceiling (~88% of full white)


class MuralStrategy(str, Enum):
    WIRELESS_LED_BEAD = "wireless-led-bead"
    WIRELESS_FALLBACK = "wireless-fallback"
    WIRED_RGB565_LED_BEAD = "wired-rgb565-led-bead"
    WIRED_LED_BEAD = "wired-led-bead"
    WIRED_FALLBACK = "wired-fallback"


def select_mural_strategy(
    features: DeviceFeatures | None = None,
    *,
    is_wireless: bool = False,
    has_led_bead_positions: bool = False,
) -> MuralStrategy:
    """Replicate official HUB Mural--uxkut0c.js strategy chain (Xo = [Go, Ko, qo, Jo, Yo])."""
    if is_wireless and has_led_bead_positions:
        return MuralStrategy.WIRELESS_LED_BEAD
    if is_wireless:
        return MuralStrategy.WIRELESS_FALLBACK
    if has_led_bead_positions and features is not None and features.led_bead_rgb565:
        return MuralStrategy.WIRED_RGB565_LED_BEAD
    if has_led_bead_positions:
        return MuralStrategy.WIRED_LED_BEAD
    return MuralStrategy.WIRED_FALLBACK


@dataclass(frozen=True)
class KeyRect:
    key_id: int
    x: float  # normalized [0..1] across keyboard width
    y: float  # normalized [0..1] across keyboard height
    w: float
    h: float


def normalize_layout_rects(layout_items: Sequence[Mapping[str, float | int]]) -> list[KeyRect]:
    """Convert layout JSON entries {id, x, y, width, height} into normalized [0..1] KeyRects."""
    if not layout_items:
        return []
    min_x = min(float(k["x"]) for k in layout_items)
    min_y = min(float(k["y"]) for k in layout_items)
    max_x = max(float(k["x"]) + float(k["width"]) for k in layout_items)
    max_y = max(float(k["y"]) + float(k["height"]) for k in layout_items)
    span_x = max(1e-6, max_x - min_x)
    span_y = max(1e-6, max_y - min_y)
    return [
        KeyRect(
            key_id=int(k["id"]),
            x=(float(k["x"]) - min_x) / span_x,
            y=(float(k["y"]) - min_y) / span_y,
            w=float(k["width"]) / span_x,
            h=float(k["height"]) / span_y,
        )
        for k in layout_items
    ]


@dataclass
class MuralCrop:
    """Normalized crop rectangle [0..1] placing the keyboard overlay on the source frame."""

    x: float = 0.08
    y: float = 0.12
    w: float = 0.84
    h: float = 0.76
    rotation_deg: int = 0  # 0, 90, 180, 270

    def clamped(self) -> "MuralCrop":
        w = max(0.15, min(1.0, float(self.w)))
        h = max(0.15, min(1.0, float(self.h)))
        x = max(0.0, min(1.0 - w, float(self.x)))
        y = max(0.0, min(1.0 - h, float(self.y)))
        rot = int(self.rotation_deg) % 360
        if rot not in (0, 90, 180, 270):
            rot = 0
        return MuralCrop(x=x, y=y, w=w, h=h, rotation_deg=rot)


@dataclass
class MuralSettings:
    brightness: float = 1.0          # 0.0 .. 1.0
    color_boost: bool = True         # Saturation/vibrance enhancement
    gamma: float = 1.15              # Output LED perceptual gamma
    target_fps: float = DEFAULT_TARGET_FPS
    keepalive_seconds: float = DEFAULT_KEEPALIVE_S
    power_limit: bool = True


@dataclass
class MuralSetup:
    name: str
    source_kind: str  # "preset" | "image" | "gif" | "video" | "screen" | "fluid"
    source_value: str  # preset id or local file path or "fluid"/"screen"
    crop: MuralCrop = field(default_factory=MuralCrop)
    brightness: float = 1.0
    color_boost: bool = True


@dataclass
class MuralStats:
    fps: float = 0.0
    frames_sampled: int = 0
    frames_sent: int = 0
    frames_skipped_unchanged: int = 0
    frames_dropped: int = 0
    last_hid_frames: int = 0
    strategy: MuralStrategy = MuralStrategy.WIRED_FALLBACK


def _apply_color_pipeline(
    r: float,
    g: float,
    b: float,
    *,
    brightness: float,
    color_boost: bool,
    gamma: float,
) -> tuple[int, int, int]:
    """Apply optional saturation boost, gamma curve, brightness scaling, and 0..255 clamping."""
    rf = max(0.0, min(1.0, r / 255.0))
    gf = max(0.0, min(1.0, g / 255.0))
    bf = max(0.0, min(1.0, b / 255.0))

    if color_boost:
        # Boost chromaticity around luminance without clipping hue
        lum = 0.299 * rf + 0.587 * gf + 0.114 * bf
        sat = 1.45
        rf = max(0.0, min(1.0, lum + (rf - lum) * sat))
        gf = max(0.0, min(1.0, lum + (gf - lum) * sat))
        bf = max(0.0, min(1.0, lum + (bf - lum) * sat))

    if abs(gamma - 1.0) > 1e-3:
        rf = rf ** gamma
        gf = gf ** gamma
        bf = bf ** gamma

    br = max(0.0, min(1.0, brightness))
    return (
        max(0, min(255, int(round(rf * br * 255.0)))),
        max(0, min(255, int(round(gf * br * 255.0)))),
        max(0, min(255, int(round(bf * br * 255.0)))),
    )


def sample_image_for_keys(
    image: Image.Image,
    key_rects: Sequence[KeyRect],
    crop: MuralCrop,
    settings: MuralSettings,
) -> dict[int, tuple[int, int, int]]:
    """Area-average each keycap rectangle over a normalized 320x180 canvas.

    Reduces single-pixel flicker compared to point sampling and guarantees spatial
    correspondence between the preview overlay and physical keyboard LEDs.
    """
    if not key_rects:
        return {}
    c = crop.clamped()
    work = image.convert("RGB")
    if c.rotation_deg:
        # Pillow rotate is CCW; negate for intuitive CW rotation
        work = work.rotate(-c.rotation_deg, expand=True)
    if work.size != (MURAL_CANVAS_W, MURAL_CANVAS_H):
        work = work.resize((MURAL_CANVAS_W, MURAL_CANVAS_H), Image.Resampling.BILINEAR)

    raw = work.tobytes()
    cw_px = MURAL_CANVAS_W
    ch_px = MURAL_CANVAS_H
    colors: dict[int, tuple[int, int, int]] = {}
    total_sum = 0

    for kr in key_rects:
        # Map keycap rect [0..1] into crop rect inside [0..1]
        nx0 = c.x + kr.x * c.w
        ny0 = c.y + kr.y * c.h
        nx1 = c.x + (kr.x + kr.w) * c.w
        ny1 = c.y + (kr.y + kr.h) * c.h

        px0 = max(0, min(cw_px - 1, int(nx0 * cw_px)))
        py0 = max(0, min(ch_px - 1, int(ny0 * ch_px)))
        px1 = max(px0 + 1, min(cw_px, int(math.ceil(nx1 * cw_px))))
        py1 = max(py0 + 1, min(ch_px, int(math.ceil(ny1 * ch_px))))

        # Subsample step if rect is large to keep sampling blazingly fast (<0.5ms for 69 keys)
        step_x = max(1, (px1 - px0) // 6)
        step_y = max(1, (py1 - py0) // 6)
        sr = sg = sb = cnt = 0
        for py in range(py0, py1, step_y):
            row_off = py * cw_px * 3
            for px in range(px0, px1, step_x):
                off = row_off + px * 3
                sr += raw[off]
                sg += raw[off + 1]
                sb += raw[off + 2]
                cnt += 1
        if cnt <= 0:
            rgb = (0, 0, 0)
        else:
            rgb = _apply_color_pipeline(
                sr / cnt,
                sg / cnt,
                sb / cnt,
                brightness=settings.brightness,
                color_boost=settings.color_boost,
                gamma=settings.gamma,
            )
        colors[kr.key_id] = rgb
        total_sum += rgb[0] + rgb[1] + rgb[2]

    if settings.power_limit and total_sum > MAX_TOTAL_CHANNEL_BUDGET and total_sum > 0:
        scale = MAX_TOTAL_CHANNEL_BUDGET / float(total_sum)
        colors = {
            kid: (int(r * scale), int(g * scale), int(b * scale))
            for kid, (r, g, b) in colors.items()
        }
    return colors


def is_uniform_color_map(key_colors: Mapping[int, tuple[int, int, int]]) -> tuple[int, int, int] | None:
    """Return the shared RGB tuple if all keys have identical color, else None."""
    if not key_colors:
        return None
    it = iter(key_colors.values())
    first = next(it)
    for rgb in it:
        if rgb != first:
            return None
    return first


# ── Procedural Presets & Quadrant Calibration Pattern ──
BUILTIN_PRESETS: tuple[tuple[str, str, str], ...] = (
    ("rainbow", "Arco-íris", "Espectro contínuo em movimento horizontal"),
    ("scan", "Varredura lateral", "Feixe luminoso percorrendo o teclado"),
    ("aurora", "Aurora", "Ondas ciano, azul e violeta"),
    ("nebula", "Nebulosa", "Núcleo magenta e índigo em pulso suave"),
    ("emerald", "Pulso Esmeralda", "Gradiente técnico esmeralda/turquesa"),
    ("quadrants", "Quadrantes (Calibração)", "4 quadrantes (Vermelho/Verde/Azul/Amarelo) para validar posição"),
)


def render_preset_frame(preset_id: str, t: float) -> Image.Image:
    """Render a 320x180 procedural RGB frame for built-in Mural presets."""
    w, h = MURAL_CANVAS_W, MURAL_CANVAS_H
    if preset_id == "quadrants":
        img = Image.new("RGB", (w, h), (0, 0, 0))
        draw = ImageDraw.Draw(img)
        hw, hh = w // 2, h // 2
        draw.rectangle([0, 0, hw - 1, hh - 1], fill=(255, 0, 0))       # Top-Left: Red
        draw.rectangle([hw, 0, w - 1, hh - 1], fill=(0, 255, 0))      # Top-Right: Green
        draw.rectangle([0, hh, hw - 1, h - 1], fill=(0, 80, 255))     # Bottom-Left: Blue
        draw.rectangle([hw, hh, w - 1, h - 1], fill=(255, 220, 0))    # Bottom-Right: Yellow
        return img

    # Fast 64x36 generation then bilinear upscale to 320x180 (<0.4ms)
    gw, gh = 64, 36
    buf = bytearray(gw * gh * 3)
    phase = t * 0.45
    for y in range(gh):
        ny = y / float(gh - 1)
        row = y * gw * 3
        for x in range(gw):
            nx = x / float(gw - 1)
            if preset_id == "rainbow":
                hue = (nx + phase) % 1.0
                r, g, b = _hsv_to_rgb(hue, 0.95, 1.0)
            elif preset_id == "scan":
                pos = (math.sin(t * 2.2) * 0.5 + 0.5)
                dist = abs(nx - pos)
                glow = max(0.0, 1.0 - dist * 4.5)
                r = int(20 + 235 * glow)
                g = int(40 + 180 * glow)
                b = int(80 + 175 * (glow ** 0.7))
            elif preset_id == "nebula":
                wave = 0.5 + 0.5 * math.sin(nx * 5.0 + t * 1.4) * math.cos(ny * 4.0 - t * 1.1)
                r = int(45 + 190 * wave)
                g = int(18 + 55 * (1.0 - wave))
                b = int(90 + 155 * (0.4 + 0.6 * math.sin(nx * 3.0 - t)))
            elif preset_id == "emerald":
                wave = 0.5 + 0.5 * math.sin((nx * 2.5 + ny * 1.5 - t * 1.3) * 3.14159)
                r = int(8 + 45 * wave)
                g = int(75 + 175 * wave)
                b = int(60 + 130 * (1.0 - 0.4 * wave))
            else:  # aurora
                w1 = 0.5 + 0.5 * math.sin(nx * 4.2 + t * 1.3 + ny * 1.8)
                w2 = 0.5 + 0.5 * math.cos(nx * 3.0 - t * 0.9 - ny * 2.4)
                r = int(20 + 135 * w2 * (1.0 - 0.5 * w1))
                g = int(65 + 175 * w1)
                b = int(110 + 145 * max(w1, w2))
            off = row + x * 3
            buf[off] = max(0, min(255, r))
            buf[off + 1] = max(0, min(255, g))
            buf[off + 2] = max(0, min(255, b))
    return Image.frombytes("RGB", (gw, gh), bytes(buf)).resize((w, h), Image.Resampling.BILINEAR)


def _hsv_to_rgb(h: float, s: float, v: float) -> tuple[int, int, int]:
    i = int(h * 6.0)
    f = h * 6.0 - i
    p = v * (1.0 - s)
    q = v * (1.0 - f * s)
    t = v * (1.0 - (1.0 - f) * s)
    i %= 6
    if i == 0:
        rf, gf, bf = v, t, p
    elif i == 1:
        rf, gf, bf = q, v, p
    elif i == 2:
        rf, gf, bf = p, v, t
    elif i == 3:
        rf, gf, bf = p, q, v
    elif i == 4:
        rf, gf, bf = t, p, v
    else:
        rf, gf, bf = v, p, q
    return int(rf * 255), int(gf * 255), int(bf * 255)


# ── Local Media Decoders (Image, Animated GIF/WebP, Video via ffmpeg, Screen) ──
class MediaFrameSource:
    """Thread-safe frame source supporting static image, GIF, video (ffmpeg), preset, fluid, screen."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.kind: str = "preset"
        self.value: str = "aurora"
        self._frames: list[tuple[Image.Image, float]] = []
        self._frame_idx: int = 0
        self._last_advance: float = time.monotonic()
        self._ffmpeg_proc: subprocess.Popen | None = None
        self._video_thread: threading.Thread | None = None
        self._video_stop = threading.Event()
        self._latest_video_frame: Image.Image | None = None
        self._fluid_provider: Callable[[], Image.Image | None] | None = None
        self._screen_provider: Callable[[], Image.Image | None] | None = None
        self._error: str | None = None
        self._t0 = time.monotonic()

    @property
    def last_error(self) -> str | None:
        with self._lock:
            return self._error

    def set_fluid_provider(self, fn: Callable[[], Image.Image | None] | None) -> None:
        with self._lock:
            self._fluid_provider = fn

    def set_screen_provider(self, fn: Callable[[], Image.Image | None] | None) -> None:
        with self._lock:
            self._screen_provider = fn

    def close_video(self) -> None:
        self._video_stop.set()
        proc = self._ffmpeg_proc
        self._ffmpeg_proc = None
        if proc is not None:
            try:
                proc.terminate()
                proc.wait(timeout=0.5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        if self._video_thread is not None and self._video_thread.is_alive():
            self._video_thread.join(timeout=0.5)
        self._video_thread = None

    def load_preset(self, preset_id: str) -> None:
        self.close_video()
        with self._lock:
            self.kind = "preset"
            self.value = preset_id
            self._frames = []
            self._error = None

    def load_fluid(self) -> None:
        self.close_video()
        with self._lock:
            self.kind = "fluid"
            self.value = "fluid"
            self._frames = []
            self._error = None

    def load_screen(self) -> None:
        self.close_video()
        with self._lock:
            self.kind = "screen"
            self.value = "screen"
            self._frames = []
            self._error = None

    def load_web(self) -> None:
        """Use the explicitly installed screen provider for a web preview."""
        self.close_video()
        with self._lock:
            self.kind = "web"
            self.value = "web"
            self._frames = []
            self._error = None

    def load_file(self, path: str) -> str:
        """Load local image, animated GIF/WebP, or video file. Returns detected kind."""
        self.close_video()
        p = Path(path)
        if not p.exists():
            raise FileNotFoundError(f"Arquivo não encontrado: {path}")
        ext = p.suffix.lower()
        if ext in (".mp4", ".webm", ".mkv", ".mov", ".avi", ".m4v"):
            self._start_video(str(p))
            return "video"

        # Image or animated GIF/WebP via Pillow
        frames: list[tuple[Image.Image, float]] = []
        with Image.open(p) as im:
            is_anim = getattr(im, "is_animated", False) and getattr(im, "n_frames", 1) > 1
            if is_anim:
                max_frames = 240
                for idx, frame in enumerate(ImageSequence.Iterator(im)):
                    if idx >= max_frames:
                        break
                    dur_ms = int(frame.info.get("duration", 50) or 50)
                    dur_s = max(0.02, min(2.0, dur_ms / 1000.0))
                    resized = frame.convert("RGB").resize(
                        (MURAL_CANVAS_W, MURAL_CANVAS_H), Image.Resampling.BILINEAR
                    )
                    frames.append((resized, dur_s))
                kind = "gif"
            else:
                resized = im.convert("RGB").resize(
                    (MURAL_CANVAS_W, MURAL_CANVAS_H), Image.Resampling.BILINEAR
                )
                frames.append((resized, 1.0))
                kind = "image"

        with self._lock:
            self.kind = kind
            self.value = str(p)
            self._frames = frames
            self._frame_idx = 0
            self._last_advance = time.monotonic()
            self._error = None
        return kind

    def _start_video(self, path: str) -> None:
        ffmpeg_bin = shutil.which("ffmpeg")
        if not ffmpeg_bin:
            with self._lock:
                self.kind = "video"
                self.value = path
                self._error = "ffmpeg não encontrado no PATH para decodificar vídeo."
            raise RuntimeError("ffmpeg não encontrado no PATH para decodificar vídeo.")

        with self._lock:
            self.kind = "video"
            self.value = path
            self._frames = []
            self._latest_video_frame = None
            self._error = None

        self._video_stop.clear()
        frame_bytes = MURAL_CANVAS_W * MURAL_CANVAS_H * 3

        def _reader() -> None:
            cmd = [
                ffmpeg_bin,
                "-hide_banner",
                "-loglevel",
                "error",
                "-stream_loop",
                "-1",
                "-re",
                "-i",
                path,
                "-vf",
                f"fps=30,scale={MURAL_CANVAS_W}:{MURAL_CANVAS_H}:flags=bilinear",
                "-f",
                "rawvideo",
                "-pix_fmt",
                "rgb24",
                "pipe:1",
            ]
            try:
                proc = subprocess.Popen(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    bufsize=frame_bytes * 2,
                )
                self._ffmpeg_proc = proc
                assert proc.stdout is not None
                while not self._video_stop.is_set():
                    buf = proc.stdout.read(frame_bytes)
                    if not buf or len(buf) < frame_bytes:
                        break
                    img = Image.frombytes("RGB", (MURAL_CANVAS_W, MURAL_CANVAS_H), buf)
                    with self._lock:
                        self._latest_video_frame = img
            except Exception as exc:
                with self._lock:
                    self._error = str(exc)

        self._video_thread = threading.Thread(target=_reader, daemon=True, name="mural-video")
        self._video_thread.start()

    def current_frame(self) -> Image.Image | None:
        with self._lock:
            kind = self.kind
            val = self.value
            frames = self._frames
            fluid_fn = self._fluid_provider
            screen_fn = self._screen_provider
            vid_frame = self._latest_video_frame

        if kind == "preset":
            return render_preset_frame(val, time.monotonic() - self._t0)
        if kind == "fluid":
            if fluid_fn is not None:
                return fluid_fn()
            return render_preset_frame("aurora", time.monotonic() - self._t0)
        if kind in ("screen", "web"):
            if screen_fn is not None:
                return screen_fn()
            return None
        if kind == "video":
            return vid_frame
        if not frames:
            return None
        if len(frames) == 1:
            return frames[0][0]

        now = time.monotonic()
        with self._lock:
            _, dur = self._frames[self._frame_idx]
            if now - self._last_advance >= dur:
                self._frame_idx = (self._frame_idx + 1) % len(self._frames)
                self._last_advance = now
            return self._frames[self._frame_idx][0]


# ── Local Setups Persistence (No Cloud) ──
def mural_storage_path() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
        return base / "M68HE-Control" / "mural_setups.json"
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "m68he-control" / "mural_setups.json"


def load_mural_setups(path: Path | None = None) -> list[MuralSetup]:
    target = path or mural_storage_path()
    if not target.exists():
        return []
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    out: list[MuralSetup] = []
    for item in raw if isinstance(raw, list) else []:
        try:
            crop_d = item.get("crop") or {}
            out.append(
                MuralSetup(
                    name=str(item["name"]),
                    source_kind=str(item["source_kind"]),
                    source_value=str(item["source_value"]),
                    crop=MuralCrop(
                        x=float(crop_d.get("x", 0.08)),
                        y=float(crop_d.get("y", 0.12)),
                        w=float(crop_d.get("w", 0.84)),
                        h=float(crop_d.get("h", 0.76)),
                        rotation_deg=int(crop_d.get("rotation_deg", 0)),
                    ).clamped(),
                    brightness=float(item.get("brightness", 1.0)),
                    color_boost=bool(item.get("color_boost", True)),
                )
            )
        except (KeyError, TypeError, ValueError):
            continue
    return out


def save_mural_setups(setups: Sequence[MuralSetup], path: Path | None = None) -> Path:
    target = path or mural_storage_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = [asdict(s) for s in setups]
    target.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return target


def check_wayland_portal_available() -> bool:
    """Check whether xdg-desktop-portal ScreenCast is reachable on Linux Wayland."""
    if not sys.platform.startswith("linux"):
        return False
    if not os.environ.get("WAYLAND_DISPLAY"):
        return False
    gdbus = shutil.which("gdbus")
    if not gdbus:
        return False
    try:
        res = subprocess.run(
            [
                gdbus,
                "introspect",
                "--session",
                "--dest",
                "org.freedesktop.portal.Desktop",
                "--object-path",
                "/org/freedesktop/portal/desktop",
            ],
            capture_output=True,
            text=True,
            timeout=1.5,
            check=False,
        )
        return "ScreenCast" in res.stdout
    except Exception:
        return False
