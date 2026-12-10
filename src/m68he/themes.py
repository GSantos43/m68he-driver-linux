"""Theme registry, design tokens, and persistent theme preference storage."""

from __future__ import annotations

from dataclasses import dataclass
from importlib import resources
import json
import os
from pathlib import Path
import sys


DEFAULT_THEME_ID = "obsidian"


@dataclass(frozen=True)
class DesignTokens:
    """Compact structural tokens shared across all themes and custom controls."""

    # 4px / 8px spacing rhythm
    space_1: int = 4
    space_2: int = 8
    space_3: int = 12
    space_4: int = 16
    space_5: int = 20

    # Standardized dimensions
    control_height: int = 34
    icon_button_size: int = 30
    nav_icon_size: int = 15
    sidebar_width: int = 260
    titlebar_height: int = 38
    header_height: int = 56
    status_bar_height: int = 34

    # Typography sizes (px)
    font_page_title: int = 20
    font_panel_title: int = 14
    font_body: int = 13
    font_control: int = 12
    font_caption: int = 11
    font_badge: int = 10

    # Motion durations (ms)
    motion_fast: int = 120
    motion_medium: int = 200
    motion_slow: int = 550


TOKENS = DesignTokens()

# Semantic profile markers stay deliberately pastel across the four themes.
PROFILE_CHANGED_BG = "#C7EBD3"
PROFILE_CHANGED_FG = "#173D26"
PROFILE_DEFAULT_BG = "#FFF0B3"
PROFILE_DEFAULT_FG = "#514000"


def prefers_reduced_motion() -> bool:
    """Return True when reduced motion is requested via environment or desktop settings."""
    env = os.environ.get("M68HE_REDUCED_MOTION", "").strip().lower()
    if env in ("1", "true", "yes", "on"):
        return True
    if env in ("0", "false", "no", "off"):
        return False
    gtk_anim = os.environ.get("GTK_ENABLE_ANIMATIONS", "").strip().lower()
    if gtk_anim in ("0", "false", "no"):
        return True
    return False


def motion_duration(ms: int) -> int:
    """Resolve an animation duration in ms respecting reduced motion."""
    return 0 if prefers_reduced_motion() else max(0, int(ms))


def rgba_css(hex_color: str, alpha: float) -> str:
    """Convert a #RRGGBB theme token to a CSS rgba(...) string."""
    h = hex_color.lstrip("#")
    if len(h) == 6:
        r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
        a = max(0.0, min(1.0, float(alpha)))
        return f"rgba({r}, {g}, {b}, {a:.2f})"
    return hex_color


@dataclass(frozen=True)
class ThemeSpec:
    """Design tokens shared between QSS stylesheets and custom QPainter widgets."""

    theme_id: str
    name: str
    tagline: str
    description: str
    qss_file: str

    # Core palette
    canvas_bg: str
    surface_bg: str
    elevated_bg: str
    border_color: str
    accent: str
    accent_hover: str
    accent_text: str
    success: str
    warning: str
    danger: str
    text_primary: str
    text_muted: str

    # Icons & brand mark
    nav_icon_color: str
    nav_icon_active_color: str
    top_icon_color: str
    logo_color: str

    # ToggleSwitch tokens
    toggle_on_track: str
    toggle_on_border: str
    toggle_off_track: str
    toggle_off_border: str
    toggle_disabled_track: str
    toggle_disabled_border: str
    toggle_thumb: str
    toggle_off_thumb: str
    toggle_disabled_thumb: str
    toggle_focus_border: str

    # KeycapButton tokens
    key_bg_top: str
    key_bg_bot: str
    key_border: str
    key_text: str
    key_hover_top: str
    key_hover_bot: str
    key_hover_border: str
    key_selected_top: str
    key_selected_bot: str
    key_selected_border: str
    key_selected_text: str
    key_offline_top: str
    key_offline_bot: str
    key_offline_border: str
    key_offline_text: str
    key_shadow_lip: str | None
    key_radius: float
    key_custom_border: str
    key_indicator_custom: str
    key_indicator_default: str
    key_rt_badge: str

    # SwitchDepthWidget tokens
    viz_bg: str
    viz_border: str
    viz_housing_bg: str
    viz_housing_border: str
    viz_stem_active_bg: str
    viz_stem_idle_bg: str
    viz_stem_border: str
    viz_ruler_bg: str

    # RGB swatch styling & shell layout mode ("obsidian" | "ios" | "shadcn")
    swatch_radius: int
    swatch_palette: tuple[tuple[str, tuple[int, int, int]], ...]
    mural_uses_top_keyboard: bool
    shell_mode: str = "obsidian"

    @property
    def uses_sidebar_shell(self) -> bool:
        return self.shell_mode in ("ios", "shadcn")

    @property
    def is_light(self) -> bool:
        h = self.canvas_bg.lstrip("#")
        if len(h) != 6:
            return False
        r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
        return (0.299 * r + 0.587 * g + 0.114 * b) > 160.0

    @property
    def control_radius(self) -> int:
        return 10 if self.shell_mode == "ios" else 8

    @property
    def popover_radius(self) -> int:
        return 12 if self.shell_mode == "ios" else 10

    @property
    def card_radius(self) -> int:
        return 14 if self.shell_mode == "ios" else 12


IOS_SHADCN_SWATCHES: tuple[tuple[str, tuple[int, int, int]], ...] = (
    ("Vermelho", (255, 66, 69)),
    ("Laranja", (255, 146, 48)),
    ("Amarelo", (255, 214, 10)),
    ("Verde", (48, 209, 88)),
    ("Ciano", (64, 200, 224)),
    ("Azul", (0, 145, 255)),
    ("Roxo", (191, 90, 242)),
)


OBSIDIAN_THEME = ThemeSpec(
    theme_id="obsidian",
    name="Obsidian Dark",
    tagline="Tema padrão · esmeralda técnico",
    description="Superfícies azul-obsidiana com contraste técnico, bordas chanfradas e destaque esmeralda.",
    qss_file="theme.qss",
    canvas_bg="#0b0f1a",
    surface_bg="#111726",
    elevated_bg="#1a2336",
    border_color="#222c42",
    accent="#3ddc97",
    accent_hover="#6ee7b7",
    accent_text="#07130d",
    success="#9ae6b4",
    warning="#f5c542",
    danger="#f87171",
    text_primary="#edf1f8",
    text_muted="#8b9bb4",
    nav_icon_color="#94a3b8",
    nav_icon_active_color="#ffffff",
    top_icon_color="#94a3b8",
    logo_color="#edf1f8",
    toggle_on_track="#23a56d",
    toggle_on_border="#3ddc97",
    toggle_off_track="#1b2438",
    toggle_off_border="#334466",
    toggle_disabled_track="#182032",
    toggle_disabled_border="#253048",
    toggle_thumb="#ffffff",
    toggle_off_thumb="#cbd5e1",
    toggle_disabled_thumb="#4d5a73",
    toggle_focus_border="#6ee7b7",
    key_bg_top="#272b34",
    key_bg_bot="#1f222a",
    key_border="#3a404e",
    key_text="#edf1f8",
    key_hover_top="#333a49",
    key_hover_bot="#262b37",
    key_hover_border="#576785",
    key_selected_top="#1e463a",
    key_selected_bot="#16352c",
    key_selected_border="#3ddc97",
    key_selected_text="#ffffff",
    key_offline_top="#21242c",
    key_offline_bot="#1b1e25",
    key_offline_border="#2e333f",
    key_offline_text="#8e99ad",
    key_shadow_lip="#111319",
    key_radius=5.0,
    key_custom_border="#3ddc97",
    key_indicator_custom="#3ddc97",
    key_indicator_default="#96a2b8",
    key_rt_badge="#ff4d5a",
    viz_bg="#0a0f1a",
    viz_border="#1d263b",
    viz_housing_bg="#141b2b",
    viz_housing_border="#33415c",
    viz_stem_active_bg="#232f47",
    viz_stem_idle_bg="#182032",
    viz_stem_border="#64748b",
    viz_ruler_bg="#283550",
    swatch_radius=6,
    swatch_palette=(
        ("Vermelho", (255, 0, 0)),
        ("Laranja", (255, 107, 0)),
        ("Amarelo", (255, 208, 0)),
        ("Verde", (0, 210, 106)),
        ("Ciano", (0, 194, 255)),
        ("Azul", (37, 99, 235)),
        ("Roxo", (147, 51, 234)),
    ),
    mural_uses_top_keyboard=False,
    shell_mode="obsidian",
)


IOS_THEME = ThemeSpec(
    theme_id="ios",
    name="iOS Dark",
    tagline="Figma · OLED preto e azul sistema",
    description="Inspirado nos 8 designs iOS/macOS do Figma: fundo preto OLED (#000000), cartões #1C1C1E, pílulas arredondadas e azul #0091FF.",
    qss_file="theme_ios.qss",
    canvas_bg="#000000",
    surface_bg="#1C1C1E",
    elevated_bg="#2C2C2E",
    border_color="#38383A",
    accent="#0091FF",
    accent_hover="#33A7FF",
    accent_text="#FFFFFF",
    success="#A7E8BD",
    warning="#FFD60A",
    danger="#FF4245",
    text_primary="#FFFFFF",
    text_muted="#AEAEB2",
    nav_icon_color="#0091FF",
    nav_icon_active_color="#0091FF",
    top_icon_color="#0091FF",
    logo_color="#FFFFFF",
    toggle_on_track="#30D158",
    toggle_on_border="#30D158",
    toggle_off_track="#39393D",
    toggle_off_border="#48484A",
    toggle_disabled_track="#2C2C2E",
    toggle_disabled_border="#38383A",
    toggle_thumb="#FFFFFF",
    toggle_off_thumb="#FFFFFF",
    toggle_disabled_thumb="#636366",
    toggle_focus_border="#0091FF",
    key_bg_top="#2C2C2E",
    key_bg_bot="#2C2C2E",
    key_border="#38383A",
    key_text="#FFFFFF",
    key_hover_top="#3A3A3C",
    key_hover_bot="#3A3A3C",
    key_hover_border="#545458",
    key_selected_top="#0091FF",
    key_selected_bot="#0091FF",
    key_selected_border="#33A7FF",
    key_selected_text="#FFFFFF",
    key_offline_top="#252528",
    key_offline_bot="#252528",
    key_offline_border="#333336",
    key_offline_text="#8E8E93",
    key_shadow_lip=None,
    key_radius=6.0,
    key_custom_border="#A7E8BD",
    key_indicator_custom="#A7E8BD",
    key_indicator_default="#AEAEB2",
    key_rt_badge="#FF4245",
    viz_bg="#141416",
    viz_border="#2C2C2E",
    viz_housing_bg="#1C1C1E",
    viz_housing_border="#38383A",
    viz_stem_active_bg="#2C2C2E",
    viz_stem_idle_bg="#242426",
    viz_stem_border="#636366",
    viz_ruler_bg="#3A3A3C",
    swatch_radius=13,
    swatch_palette=IOS_SHADCN_SWATCHES,
    mural_uses_top_keyboard=True,
    shell_mode="ios",
)


SHADCN_LIGHT_THEME = ThemeSpec(
    theme_id="shadcn_light",
    name="Shadcn Light",
    tagline="Figma · monocromático claro + logo M68",
    description="Interface limpa estilo shadcn/ui claro (#FFFFFF / #FAFAFA), bordas sutis #E5E5E5, controles em #171717 e logo M68 Control.",
    qss_file="theme_shadcn_light.qss",
    canvas_bg="#FFFFFF",
    surface_bg="#FAFAFA",
    elevated_bg="#F5F5F5",
    border_color="#E5E5E5",
    accent="#171717",
    accent_hover="#262626",
    accent_text="#FFFFFF",
    success="#4A9E6B",
    warning="#B45309",
    danger="#DC2626",
    text_primary="#0A0A0A",
    text_muted="#737373",
    nav_icon_color="#171717",
    nav_icon_active_color="#0A0A0A",
    top_icon_color="#171717",
    logo_color="#0A0A0A",
    toggle_on_track="#171717",
    toggle_on_border="#171717",
    toggle_off_track="#E5E5E5",
    toggle_off_border="#D4D4D4",
    toggle_disabled_track="#F5F5F5",
    toggle_disabled_border="#E5E5E5",
    toggle_thumb="#FFFFFF",
    toggle_off_thumb="#FFFFFF",
    toggle_disabled_thumb="#D4D4D4",
    toggle_focus_border="#171717",
    key_bg_top="#F5F5F5",
    key_bg_bot="#F5F5F5",
    key_border="#E5E5E5",
    key_text="#0A0A0A",
    key_hover_top="#EAEAEA",
    key_hover_bot="#EAEAEA",
    key_hover_border="#D4D4D4",
    key_selected_top="#171717",
    key_selected_bot="#171717",
    key_selected_border="#0A0A0A",
    key_selected_text="#FFFFFF",
    key_offline_top="#FAFAFA",
    key_offline_bot="#FAFAFA",
    key_offline_border="#E5E5E5",
    key_offline_text="#737373",
    key_shadow_lip=None,
    key_radius=6.0,
    key_custom_border="#6CC48E",
    key_indicator_custom="#4A9E6B",
    key_indicator_default="#737373",
    key_rt_badge="#EF4444",
    viz_bg="#FAFAFA",
    viz_border="#E5E5E5",
    viz_housing_bg="#F5F5F5",
    viz_housing_border="#D4D4D4",
    viz_stem_active_bg="#E5E5E5",
    viz_stem_idle_bg="#F5F5F5",
    viz_stem_border="#737373",
    viz_ruler_bg="#E5E5E5",
    swatch_radius=13,
    swatch_palette=IOS_SHADCN_SWATCHES,
    mural_uses_top_keyboard=True,
    shell_mode="shadcn",
)


SHADCN_DARK_THEME = ThemeSpec(
    theme_id="shadcn_dark",
    name="Shadcn Dark",
    tagline="Figma · monocromático escuro + logo M68",
    description="Interface shadcn/ui dark (#0A0A0A / #141414), bordas #262626, botões primários #FAFAFA de alto contraste e logo M68 Control.",
    qss_file="theme_shadcn_dark.qss",
    canvas_bg="#0A0A0A",
    surface_bg="#141414",
    elevated_bg="#262626",
    border_color="#262626",
    accent="#FAFAFA",
    accent_hover="#E5E5E5",
    accent_text="#0A0A0A",
    success="#A7E8BD",
    warning="#FDE68A",
    danger="#F87171",
    text_primary="#FAFAFA",
    text_muted="#A3A3A3",
    nav_icon_color="#D4D4D4",
    nav_icon_active_color="#FAFAFA",
    top_icon_color="#FAFAFA",
    logo_color="#FAFAFA",
    toggle_on_track="#FAFAFA",
    toggle_on_border="#FAFAFA",
    toggle_off_track="#262626",
    toggle_off_border="#363636",
    toggle_disabled_track="#171717",
    toggle_disabled_border="#262626",
    toggle_thumb="#0A0A0A",
    toggle_off_thumb="#FAFAFA",
    toggle_disabled_thumb="#525252",
    toggle_focus_border="#FAFAFA",
    key_bg_top="#262626",
    key_bg_bot="#262626",
    key_border="#333333",
    key_text="#FAFAFA",
    key_hover_top="#303030",
    key_hover_bot="#303030",
    key_hover_border="#484848",
    key_selected_top="#FAFAFA",
    key_selected_bot="#FAFAFA",
    key_selected_border="#FFFFFF",
    key_selected_text="#0A0A0A",
    key_offline_top="#1C1C1C",
    key_offline_bot="#1C1C1C",
    key_offline_border="#2A2A2A",
    key_offline_text="#737373",
    key_shadow_lip=None,
    key_radius=6.0,
    key_custom_border="#A7E8BD",
    key_indicator_custom="#A7E8BD",
    key_indicator_default="#A3A3A3",
    key_rt_badge="#EF4444",
    viz_bg="#0F0F0F",
    viz_border="#262626",
    viz_housing_bg="#171717",
    viz_housing_border="#333333",
    viz_stem_active_bg="#262626",
    viz_stem_idle_bg="#1A1A1A",
    viz_stem_border="#737373",
    viz_ruler_bg="#333333",
    swatch_radius=13,
    swatch_palette=IOS_SHADCN_SWATCHES,
    mural_uses_top_keyboard=True,
    shell_mode="shadcn",
)


THEMES: tuple[ThemeSpec, ...] = (
    OBSIDIAN_THEME,
    IOS_THEME,
    SHADCN_LIGHT_THEME,
    SHADCN_DARK_THEME,
)
THEMES_BY_ID: dict[str, ThemeSpec] = {theme.theme_id: theme for theme in THEMES}


def get_theme(theme_id: str | None) -> ThemeSpec:
    if theme_id and theme_id in THEMES_BY_ID:
        return THEMES_BY_ID[theme_id]
    return THEMES_BY_ID[DEFAULT_THEME_ID]


def load_theme_qss(theme: ThemeSpec) -> str:
    return resources.files("m68he").joinpath(theme.qss_file).read_text("utf-8")


def settings_file_path() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
        return base / "M68HE-Control" / "settings.json"
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "m68he-control" / "settings.json"


def load_saved_theme_id(config_path: Path | None = None) -> str:
    path = config_path or settings_file_path()
    try:
        raw = json.loads(path.read_text("utf-8"))
    except (FileNotFoundError, OSError, json.JSONDecodeError):
        return DEFAULT_THEME_ID
    theme_id = raw.get("theme") if isinstance(raw, dict) else None
    return theme_id if isinstance(theme_id, str) and theme_id in THEMES_BY_ID else DEFAULT_THEME_ID


def save_theme_id(theme_id: str, config_path: Path | None = None) -> Path:
    if theme_id not in THEMES_BY_ID:
        raise ValueError(f"Unknown theme: {theme_id}")
    path = config_path or settings_file_path()
    existing: dict = {}
    try:
        loaded = json.loads(path.read_text("utf-8"))
        if isinstance(loaded, dict):
            existing = loaded
    except (FileNotFoundError, OSError, json.JSONDecodeError):
        pass
    existing["theme"] = theme_id
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(existing, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path
