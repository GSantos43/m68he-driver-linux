"""Dedicated RGB lighting service separated from the UI layer.

Wraps the verified legacy BY Tech main-light protocol (0x84/0x01 read,
0x04/0x01 write + readback verification) and exposes effect metadata,
state tracking, validation, and thread-safe transport access shared by
Linux and Windows.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from enum import Enum
import math
import threading

from .protocol import (
    CustomRgbWriteResult,
    DeviceFeatures,
    MainRgb,
    activate_custom_rgb_mode,
    get_custom_main_rgb,
    get_device_features,
    get_main_rgb,
    resume_main_rgb,
    set_custom_main_rgb,
    set_main_rgb,
    update_full_keys_rgb,
    update_live_rgb,
    write_custom_main_rgb_checked,
    write_main_rgb_step,
)
from .transport import HidTransport


CUSTOM_EFFECT_ID = 19
MAX_EDITABLE_EFFECT_ID = 18
BRIGHTNESS_MIN = 0
BRIGHTNESS_MAX = 20
SPEED_MIN = 1
SPEED_MAX = 4
COLOR_INDEX_FIXED = 0
COLOR_INDEX_RANDOM = 7


class LightingStatus(str, Enum):
    DISCONNECTED = "disconnected"
    LOADING = "loading"
    READY = "ready"
    SAVING = "saving"
    UNSUPPORTED_MODE = "unsupported_mode"
    ERROR = "error"


@dataclass(frozen=True)
class EffectSpec:
    """Metadata for a main-light effect in the BY Tech legacy service."""

    effect_id: int
    code: str
    label: str
    supports_color: bool
    supports_random: bool
    supports_brightness: bool
    supports_speed: bool
    editable: bool = True


# Effect IDs 0-18 are selectable on the main RGB screen; 19 is per-key CustomMode (read-only here).
# Parameter flags come from the official lighting module (lighting-C1mV-a8N.js).
MAIN_RGB_EFFECTS: tuple[EffectSpec, ...] = (
    EffectSpec(0, "Off", "Desligado", False, False, False, False, True),
    EffectSpec(1, "SteadyMode", "Luz fixa", True, True, True, False, True),
    EffectSpec(2, "BreathingMode", "Respiração", True, True, True, True, True),
    EffectSpec(3, "DreamRainbow", "Arco-íris", False, True, True, True, True),
    EffectSpec(4, "InstantTrigger", "Gatilho instantâneo", True, True, True, True, True),
    EffectSpec(5, "WalkingInRain", "Caminhada na chuva", True, True, True, True, True),
    EffectSpec(6, "RainbowWheel", "Roda arco-íris", True, True, True, True, True),
    EffectSpec(7, "RippleEffect", "Onda", True, True, True, True, True),
    EffectSpec(8, "StarryNight", "Noite estrelada", True, True, True, True, True),
    EffectSpec(9, "SnowTrail", "Rastro de neve", True, True, True, True, True),
    EffectSpec(10, "EndlessFlow", "Fluxo contínuo", True, True, True, True, True),
    EffectSpec(11, "FollowingWaves", "Ondas seguidoras", True, True, True, True, True),
    EffectSpec(12, "ShadowFollowing", "Sombra", True, True, True, True, True),
    EffectSpec(13, "LightWave", "Onda luminosa", True, True, True, True, True),
    EffectSpec(14, "LeftRightScan", "Varredura lateral", True, True, True, True, True),
    EffectSpec(15, "SpinningWindmill", "Catavento", False, True, True, True, True),
    EffectSpec(16, "ColorfulWaterfall", "Cascata colorida", False, True, True, True, True),
    EffectSpec(17, "BlossomProsperity", "Florescer", True, True, True, True, True),
    EffectSpec(18, "SpinningStorm", "Tempestade giratória", True, True, True, True, True),
    EffectSpec(19, "CustomMode", "Modo personalizado", True, False, True, False, True),
)

EFFECT_BY_ID: dict[int, EffectSpec] = {spec.effect_id: spec for spec in MAIN_RGB_EFFECTS}

# 7 quick-pick color swatches; selecting any swatch sends fixed RGB (color_index=0).
PRESET_COLORS: tuple[tuple[str, tuple[int, int, int]], ...] = (
    ("Vermelho", (255, 0, 0)),
    ("Laranja", (255, 107, 0)),
    ("Amarelo", (255, 208, 0)),
    ("Verde", (0, 210, 106)),
    ("Ciano", (0, 194, 255)),
    ("Azul", (37, 99, 235)),
    ("Roxo", (147, 51, 234)),
)


@dataclass(frozen=True)
class LightingState:
    status: LightingStatus = LightingStatus.DISCONNECTED
    hardware_setting: MainRgb | None = None
    last_confirmed_at: datetime | None = None
    error: str | None = None

    @property
    def is_connected(self) -> bool:
        return self.status != LightingStatus.DISCONNECTED

    @property
    def is_editable_on_hardware(self) -> bool:
        if self.hardware_setting is None:
            return False
        return is_editable_record(self.hardware_setting)


def get_effect_spec(effect_id: int) -> EffectSpec | None:
    return EFFECT_BY_ID.get(effect_id)


def effect_name(effect_id: int) -> str:
    spec = EFFECT_BY_ID.get(effect_id)
    return spec.label if spec else f"Efeito {effect_id}"


def is_editable_record(setting: MainRgb) -> bool:
    return (
        0 <= setting.effect <= CUSTOM_EFFECT_ID
        and 0 <= setting.color_index <= COLOR_INDEX_RANDOM
    )


def format_rgb_summary(setting: MainRgb) -> str:
    name = effect_name(setting.effect)
    if setting.effect == 0:
        return f"{name} · Brilho {setting.brightness}/{BRIGHTNESS_MAX}"
    if setting.effect == CUSTOM_EFFECT_ID:
        return f"{name} (por tecla) · Brilho {setting.brightness}/{BRIGHTNESS_MAX}"
    if setting.color_index == COLOR_INDEX_RANDOM:
        color_desc = "Cor aleatória"
    elif setting.color_index == COLOR_INDEX_FIXED:
        r, g, b = setting.color
        color_desc = f"Cor fixa #{r:02X}{g:02X}{b:02X}"
    else:
        r, g, b = setting.color
        color_desc = f"Preset {setting.color_index} (#{r:02X}{g:02X}{b:02X})"
    return (
        f"{name} · {color_desc} · "
        f"Brilho {setting.brightness}/{BRIGHTNESS_MAX} · "
        f"Velocidade {setting.speed}/{SPEED_MAX}"
    )


class LightingService:
    """Thread-safe lighting controller backed by the shared HID transport."""

    def __init__(self, lock: threading.RLock | None = None) -> None:
        self._lock = lock or threading.RLock()
        self._transport: HidTransport | None = None
        self._state = LightingState()

    @property
    def state(self) -> LightingState:
        with self._lock:
            return self._state

    @property
    def connected(self) -> bool:
        with self._lock:
            return self._transport is not None

    def attach(self, transport: HidTransport) -> None:
        with self._lock:
            self._transport = transport
            self._state = LightingState(status=LightingStatus.LOADING)

    def detach(self) -> None:
        with self._lock:
            self._transport = None
            self._state = LightingState(status=LightingStatus.DISCONNECTED)

    def read_main_rgb(self) -> MainRgb:
        with self._lock:
            if self._transport is None:
                self._state = LightingState(
                    status=LightingStatus.DISCONNECTED,
                    error="Teclado desconectado",
                )
                raise RuntimeError("Teclado desconectado")
            self._state = replace(self._state, status=LightingStatus.LOADING, error=None)
            try:
                setting = get_main_rgb(self._transport)
            except (OSError, ValueError, TimeoutError) as exc:
                self._state = replace(
                    self._state,
                    status=LightingStatus.ERROR,
                    error=str(exc),
                )
                raise
            status = (
                LightingStatus.READY
                if is_editable_record(setting)
                else LightingStatus.UNSUPPORTED_MODE
            )
            self._state = LightingState(
                status=status,
                hardware_setting=setting,
                last_confirmed_at=datetime.now(),
                error=None,
            )
            return setting

    def build_target(
        self,
        *,
        effect: int,
        random_color: bool,
        color: tuple[int, int, int],
        brightness: int,
        speed: int,
    ) -> MainRgb:
        """Build a validated MainRgb target from UI inputs, preserving firmware semantics."""
        if not 0 <= effect <= MAX_EDITABLE_EFFECT_ID:
            raise ValueError(
                f"Efeito {effect} não é editável nesta tela (permitidos: 0 a {MAX_EDITABLE_EFFECT_ID})."
            )
        if not BRIGHTNESS_MIN <= brightness <= BRIGHTNESS_MAX:
            raise ValueError(f"Brilho deve estar entre {BRIGHTNESS_MIN} e {BRIGHTNESS_MAX}.")
        if not SPEED_MIN <= speed <= SPEED_MAX:
            raise ValueError(f"Velocidade deve estar entre {SPEED_MIN} e {SPEED_MAX}.")
        if len(color) != 3 or any(not 0 <= c <= 255 for c in color):
            raise ValueError("Canais RGB devem estar entre 0 e 255.")

        with self._lock:
            previous = self._state.hardware_setting

        direction = previous.direction if previous is not None else None
        if random_color:
            color_index = COLOR_INDEX_RANDOM
            target_color = previous.color if previous is not None else color
        else:
            target_color = color
            if (
                previous is not None
                and previous.color_index in range(1, COLOR_INDEX_RANDOM)
                and target_color == previous.color
            ):
                color_index = previous.color_index
            else:
                color_index = COLOR_INDEX_FIXED

        setting = MainRgb(
            effect=effect,
            color_index=color_index,
            color=target_color,
            brightness=brightness,
            speed=speed,
            direction=direction,
        )
        # Validate serialization before touching hardware.
        setting.to_bytes()
        return setting

    def apply_main_rgb(self, setting: MainRgb) -> MainRgb:
        """Write MainRgb through 0x04/0x01 and verify readback via 0x84/0x01."""
        setting.to_bytes()
        with self._lock:
            if self._transport is None:
                self._state = LightingState(
                    status=LightingStatus.DISCONNECTED,
                    error="Teclado desconectado",
                )
                raise RuntimeError("Teclado desconectado")
            self._state = replace(self._state, status=LightingStatus.SAVING, error=None)
            try:
                actual = set_main_rgb(self._transport, setting)
            except (OSError, ValueError, TimeoutError) as exc:
                self._state = replace(
                    self._state,
                    status=LightingStatus.ERROR,
                    error=str(exc),
                )
                raise
            self._state = LightingState(
                status=LightingStatus.READY,
                hardware_setting=actual,
                last_confirmed_at=datetime.now(),
                error=None,
            )
            return actual

    def activate_custom_mode(self, brightness: int | None = None) -> MainRgb:
        with self._lock:
            if self._transport is None:
                raise RuntimeError("Teclado desconectado")
            actual = activate_custom_rgb_mode(self._transport, brightness)
            self._state = LightingState(
                status=LightingStatus.READY,
                hardware_setting=actual,
                last_confirmed_at=datetime.now(),
                error=None,
            )
            return actual

    def read_custom_keys(self, key_ids: Sequence[int]) -> dict[int, tuple[int, int, int]]:
        with self._lock:
            if self._transport is None:
                raise RuntimeError("Teclado desconectado")
            return get_custom_main_rgb(self._transport, key_ids)

    def write_custom_keys(
        self,
        key_colors: Mapping[int, tuple[int, int, int]],
        *,
        verify: bool = False,
    ) -> dict[int, tuple[int, int, int]]:
        with self._lock:
            if self._transport is None:
                raise RuntimeError("Teclado desconectado")
            return set_custom_main_rgb(self._transport, key_colors, verify=verify)

    def write_custom_keys_checked(
        self,
        key_colors: Mapping[int, tuple[int, int, int]],
        *,
        retries: int = 1,
    ) -> CustomRgbWriteResult:
        with self._lock:
            if self._transport is None:
                raise RuntimeError("Teclado desconectado")
            return write_custom_main_rgb_checked(self._transport, key_colors, retries=retries)

    def read_device_features(self) -> DeviceFeatures:
        with self._lock:
            if self._transport is None:
                raise RuntimeError("Teclado desconectado")
            return get_device_features(self._transport)

    def stream_live_rgb(self, key_colors: Mapping[int, tuple[int, int, int]]) -> int:
        with self._lock:
            if self._transport is None:
                raise RuntimeError("Teclado desconectado")
            return update_live_rgb(self._transport, key_colors)

    def stream_uniform_rgb(self, color: tuple[int, int, int]) -> int:
        with self._lock:
            if self._transport is None:
                raise RuntimeError("Teclado desconectado")
            return update_full_keys_rgb(self._transport, color)

    def stream_main_rgb_step(
        self,
        setting: MainRgb,
        brightness: int,
        *,
        enter_effect: bool = False,
    ) -> None:
        with self._lock:
            if self._transport is None:
                raise RuntimeError("Teclado desconectado")
            write_main_rgb_step(self._transport, setting, brightness, enter_effect=enter_effect)

    def resume_main_rgb(self, setting: MainRgb) -> MainRgb:
        with self._lock:
            if self._transport is None:
                raise RuntimeError("Teclado desconectado")
            actual = resume_main_rgb(self._transport, setting)
            self._state = LightingState(
                status=LightingStatus.READY,
                hardware_setting=actual,
                last_confirmed_at=datetime.now(),
                error=None,
            )
            return actual


# ── Connection RGB Handshake Effect (Volatile RAM 0x08/0x02 & 0x08/0x01) ──

CONNECT_FX_BLACKOUT_S = 0.10
CONNECT_FX_EXPAND_S = 0.62
CONNECT_FX_HOLD_S = 0.60   # 'M' rises from dim glow to full bright emerald peak
CONNECT_FX_FADE_S = 0.24   # Smooth fade-out of the 'M'
CONNECT_FX_RESUME_S = 0.26  # Fast hardware brightness fade-in (0 -> saved.brightness) of normal RGB
CONNECT_FX_TOTAL_S = CONNECT_FX_BLACKOUT_S + CONNECT_FX_EXPAND_S + CONNECT_FX_HOLD_S + CONNECT_FX_FADE_S
CONNECT_FX_EMERALD: tuple[int, int, int] = (0, 240, 96)
CONNECT_FX_BLUE: tuple[int, int, int] = (0, 120, 255)


def compute_resume_brightness(target_brightness: int, progress: float) -> int:
    """Compute smooth ease-out brightness step [0..target_brightness] for normal RGB fade-in."""
    target = max(0, min(BRIGHTNESS_MAX, int(target_brightness)))
    if target == 0:
        return 0
    u = max(0.0, min(1.0, float(progress)))
    if u <= 0.0:
        return 0
    if u >= 1.0:
        return target
    eased = 1.0 - (1.0 - u) ** 1.6
    return max(0, min(target, int(round(target * eased))))


def _quantize_channel(value: float) -> int:
    v = int(round(max(0.0, min(255.0, value))))
    if v <= 3:
        return 0
    if v >= 248:
        return 255
    return (v // 8) * 8


def compute_key_radial_distances(
    layout_items: Sequence[Mapping[str, float | int]],
) -> dict[int, float]:
    """Return each key's normalized [0.0..1.0] distance from the physical keyboard center."""
    if not layout_items:
        return {}
    min_x = min(float(k["x"]) for k in layout_items)
    min_y = min(float(k["y"]) for k in layout_items)
    max_x = max(float(k["x"]) + float(k["width"]) for k in layout_items)
    max_y = max(float(k["y"]) + float(k["height"]) for k in layout_items)
    mid_x = 0.5 * (min_x + max_x)
    mid_y = 0.5 * (min_y + max_y)

    raw: dict[int, float] = {}
    for k in layout_items:
        cx = float(k["x"]) + float(k["width"]) * 0.5
        cy = float(k["y"]) + float(k["height"]) * 0.5
        # Slight vertical weighting keeps the expanding wavefront organic across the 65% matrix.
        raw[int(k["id"])] = math.hypot(cx - mid_x, (cy - mid_y) * 1.15)
    max_d = max(raw.values(), default=1.0)
    if max_d <= 1e-6:
        return {kid: 0.0 for kid in raw}
    return {kid: d / max_d for kid, d in raw.items()}


def compute_center_m_key_ids(
    layout_items: Sequence[Mapping[str, float | int]],
) -> frozenset[int]:
    """Return the 16-key full-height slanted 'M' across rows y=0..4 (ISO pt-BR & ANSI).

    Matches: 4$, 8* (y=0); E, R, U, I (y=1); S, F, H, K (y=2); Z, V, B, ,< (y=3); Win, AltGr (y=4).
    """
    if not layout_items:
        return frozenset()
    min_x = min(float(k["x"]) for k in layout_items)

    # Exact (x_center - min_x, row_y) targets across all 5 physical rows
    targets: tuple[tuple[float, int], ...] = (
        (4.5, 0), (8.5, 0),
        (4.0, 1), (5.0, 1), (8.0, 1), (9.0, 1),
        (3.25, 2), (5.25, 2), (7.25, 2), (9.25, 2),
        (2.75, 3), (5.75, 3), (6.75, 3), (9.75, 3),
        (1.88, 4), (10.5, 4),
    )
    by_row: dict[int, list[tuple[float, int]]] = {}
    for k in layout_items:
        ry = int(round(float(k["y"])))
        cx = float(k["x"]) + float(k["width"]) * 0.5
        by_row.setdefault(ry, []).append((cx, int(k["id"])))

    picked: set[int] = set()
    for tx_rel, ry in targets:
        row_keys = by_row.get(ry)
        if not row_keys:
            continue
        tx = min_x + tx_rel
        best_cx, best_id = min(row_keys, key=lambda item: abs(item[0] - tx))
        if abs(best_cx - tx) <= 0.75:
            picked.add(best_id)
    return frozenset(picked)


def render_connect_wave_frame(
    key_distances: Mapping[int, float],
    elapsed_s: float,
    m_key_ids: frozenset[int] | set[int] = frozenset(),
) -> tuple[tuple[int, int, int] | None, dict[int, tuple[int, int, int]] | None]:
    """Compute one volatile RAM RGB frame for the connection handshake effect.

    Phases:
      1. Blackout (all LEDs off via 0x08/0x02)
      2. Center-out emerald green + interwoven cobalt-blue radial waves (0x08/0x01)
      3. Full-height 16-key green 'M' rises from dim glow to full bright emerald peak
      4. Smooth fade-out right before immediate hardware lighting restoration
    """
    if elapsed_s < 0.0:
        return ((0, 0, 0), None)
    if elapsed_s < CONNECT_FX_BLACKOUT_S:
        return ((0, 0, 0), None)

    t_expand = elapsed_s - CONNECT_FX_BLACKOUT_S
    if t_expand < CONNECT_FX_EXPAND_S:
        if not key_distances:
            return (CONNECT_FX_EMERALD, None)
        u = max(0.0, min(1.0, t_expand / CONNECT_FX_EXPAND_S))
        softness = 0.22
        wave_r = (1.0 - (1.0 - u) ** 2.1) * (1.0 + softness)
        blue_r1 = wave_r - 0.36
        blue_r2 = wave_r - 0.72
        # Gently clear the wave field near the end of Phase 2 so the 'M' can begin dim in Phase 3
        tail_clear = max(0.0, min(1.0, (u - 0.72) / 0.28))
        field_scale = 1.0 - 0.78 * (tail_clear * tail_clear)

        frame: dict[int, tuple[int, int, int]] = {}
        for kid, dist in key_distances.items():
            edge = max(0.0, min(1.0, (wave_r - dist) / softness))
            if edge <= 0.0:
                frame[kid] = (0, 0, 0)
                continue
            fill = edge * edge * (3.0 - 2.0 * edge)
            crest = math.sin(edge * math.pi) * (1.0 - 0.35 * u)

            # Distinct cobalt-blue wave rings rippling cleanly behind the primary emerald wavefront
            ring1 = math.exp(-((dist - blue_r1) / 0.16) ** 2) if blue_r1 > -0.10 else 0.0
            ring2 = math.exp(-((dist - blue_r2) / 0.18) ** 2) if blue_r2 > -0.12 else 0.0
            blue_wave = min(1.0, (ring1 * 0.95 + ring2 * 0.78) * fill)

            green_amt = fill * (1.0 - 0.78 * blue_wave)

            r_f = (40.0 * crest * fill + 8.0 * blue_wave) * field_scale
            g_f = (245.0 * green_amt + 24.0 * crest * fill + 72.0 * blue_wave) * field_scale
            b_f = (40.0 * green_amt + 24.0 * crest * fill + 255.0 * blue_wave) * field_scale

            frame[kid] = (_quantize_channel(r_f), _quantize_channel(g_f), _quantize_channel(b_f))
        return (None, frame)

    t_hold = t_expand - CONNECT_FX_EXPAND_S
    if t_hold < CONNECT_FX_HOLD_S:
        if not key_distances:
            return (CONNECT_FX_EMERALD, None)
        u = max(0.0, min(1.0, t_hold / CONNECT_FX_HOLD_S))
        # 'M' starts with dim emerald brightness (0.14) and builds smoothly to full bright peak (1.0)
        ramp_u = min(1.0, u / 0.82)
        eased = ramp_u * ramp_u * (3.0 - 2.0 * ramp_u)
        m_bright = 0.14 + 0.86 * eased
        # Extra bright mint highlight only as it hits strong peak brightness
        peak_bloom = max(0.0, (eased - 0.65) / 0.35)

        frame = {}
        for kid, dist in key_distances.items():
            if kid in m_key_ids:
                frame[kid] = (
                    _quantize_channel(24.0 * peak_bloom),
                    _quantize_channel(255.0 * m_bright),
                    _quantize_channel(56.0 * m_bright + 32.0 * peak_bloom),
                )
            else:
                # Subtle blue waves receding softly into deep dark sapphire behind the rising green 'M'
                ripple = 0.5 + 0.5 * math.sin(dist * 7.0 - u * 4.8)
                aura = (0.26 + 0.20 * ripple) * (1.0 - 0.65 * u)
                frame[kid] = (
                    0,
                    _quantize_channel(76.0 * aura),
                    _quantize_channel(232.0 * aura),
                )
        return (None, frame)

    t_fade = t_hold - CONNECT_FX_HOLD_S
    if t_fade < CONNECT_FX_FADE_S:
        u = max(0.0, min(1.0, t_fade / CONNECT_FX_FADE_S))
        intensity = (1.0 - u) ** 1.6
        if not key_distances or not m_key_ids:
            return (
                (
                    _quantize_channel(CONNECT_FX_EMERALD[0] * intensity),
                    _quantize_channel(CONNECT_FX_EMERALD[1] * intensity),
                    _quantize_channel(CONNECT_FX_EMERALD[2] * intensity),
                ),
                None,
            )
        frame = {}
        for kid, dist in key_distances.items():
            if kid in m_key_ids:
                frame[kid] = (
                    _quantize_channel(20.0 * intensity * intensity),
                    _quantize_channel(255.0 * intensity),
                    _quantize_channel(72.0 * intensity),
                )
            else:
                bg_i = intensity * 0.14 * (0.65 + 0.35 * math.cos(dist * 4.5 - u * 2.5))
                frame[kid] = (
                    0,
                    _quantize_channel(64.0 * bg_i),
                    _quantize_channel(216.0 * bg_i),
                )
        return (None, frame)

    return (None, None)
