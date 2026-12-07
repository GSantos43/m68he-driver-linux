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
import threading

from .protocol import (
    CustomRgbWriteResult,
    DeviceFeatures,
    MainRgb,
    activate_custom_rgb_mode,
    get_custom_main_rgb,
    get_device_features,
    get_main_rgb,
    set_custom_main_rgb,
    set_main_rgb,
    update_full_keys_rgb,
    update_live_rgb,
    write_custom_main_rgb_checked,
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
