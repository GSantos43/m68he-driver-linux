"""32-bit keycode codec, layer metadata, and catalog for FURYCUBE / BY Tech M68 HE v2.

Keycode families and catalog entries come directly from the official HUB bundle
(`vendor-bytech-LsHfqGFv.js`) and read-only snapshots of the M68 HE v2 ISO pt-BR
hardware across all 8 internal layer/system parameters. Unknown or undocumented
special families (e.g., 0x07, 0x09, 0x11) are preserved verbatim as full 32-bit
values and never truncated to 8 bits or auto-replaced.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum
from typing import Iterable

from .protocol import (
    LAYER_FN1,
    LAYER_FN2,
    LAYER_NORMAL,
    LAYER_TAP,
    SYSTEM_MAC,
    SYSTEM_WINDOWS,
    encode_layer_and_system,
)


class KeymapLayer(IntEnum):
    """Internal protocol layer indices (note UI label mapping differs!)."""

    NORMAL = LAYER_NORMAL  # UI: "Camada padrão"
    FN1 = LAYER_FN1        # UI: "Camada Fn"
    FN2 = LAYER_FN2        # UI: "Camada Fn1"
    TAP = LAYER_TAP        # Internal Tap layer (not shown in 3-layer UI dock)


class KeymapSystem(IntEnum):
    WINDOWS = SYSTEM_WINDOWS
    MAC = SYSTEM_MAC


# Verified from official HUB session bundle (`Cr = [{layers.default: Normal}, {layers.fn: Fn1}, {layers.fn1: Fn2}]`).
VISIBLE_LAYERS: tuple[tuple[KeymapLayer, str, str], ...] = (
    (KeymapLayer.NORMAL, "Camada padrão", "Normal (0)"),
    (KeymapLayer.FN1, "Camada Fn", "Fn1 (1)"),
    (KeymapLayer.FN2, "Camada Fn1", "Fn2 (2)"),
)

VISIBLE_SYSTEMS: tuple[tuple[KeymapSystem, str], ...] = (
    (KeymapSystem.WINDOWS, "Windows"),
    (KeymapSystem.MAC, "Mac"),
)


def layer_ui_label(layer: int) -> str:
    for enum_val, label, _ in VISIBLE_LAYERS:
        if int(enum_val) == int(layer):
            return label
    if int(layer) == int(KeymapLayer.TAP):
        return "Camada Tap (interna)"
    return f"Camada {layer}"


def system_ui_label(system: int) -> str:
    if int(system) == int(KeymapSystem.MAC):
        return "Mac"
    return "Windows"


def layer_protocol_param(layer: int, system: int = 0) -> int:
    return encode_layer_and_system(int(layer), int(system))


@dataclass(frozen=True)
class KeycodeEntry:
    keycode: int
    label: str
    short_label: str
    category: str
    family: str
    description: str = ""
    raw_only: bool = False


@dataclass(frozen=True)
class RapidFireSpec:
    normal_keycode: int  # 8-bit HID Keyboard/Keypad usage
    count: int           # 0..255
    interval_ms: int     # 0..255


@dataclass(frozen=True)
class DecodedKeycode:
    raw: int
    family: str
    label: str
    short_label: str
    category: str
    description: str
    raw_only: bool = False
    rapid_fire: RapidFireSpec | None = None
    macro_index: int | None = None

    @property
    def hex_code(self) -> str:
        return f"0x{self.raw:08X}"


# ── Rapid Fire codec (0x10KKCCII) from vendor-bytech IKeymapService ──
def is_rapid_fire_keycode(keycode: int) -> bool:
    return ((keycode >> 24) & 0xFF) == 0x10


def encode_rapid_fire_keycode(normal_keycode: int, count: int, interval_ms: int) -> int:
    if not 0 <= normal_keycode <= 0xFF:
        raise ValueError("HID usage for Rapid Fire must be 0..255")
    if not 0 <= count <= 0xFF:
        raise ValueError("Rapid Fire count must be 0..255")
    if not 0 <= interval_ms <= 0xFF:
        raise ValueError("Rapid Fire interval must be 0..255 ms")
    return (0x10 << 24) | ((normal_keycode & 0xFF) << 16) | ((count & 0xFF) << 8) | (interval_ms & 0xFF)


def decode_rapid_fire_keycode(keycode: int) -> RapidFireSpec | None:
    if not is_rapid_fire_keycode(keycode):
        return None
    return RapidFireSpec(
        normal_keycode=(keycode >> 16) & 0xFF,
        count=(keycode >> 8) & 0xFF,
        interval_ms=keycode & 0xFF,
    )


# ── Macro keycode codec (0x03XXXXXX) ──
def is_macro_keycode(keycode: int) -> bool:
    return ((keycode >> 24) & 0xFF) == 0x03


def encode_macro_keycode(macro_index: int) -> int:
    if not 0 <= macro_index <= 0xFFFFFF:
        raise ValueError("Macro index out of 24-bit range")
    return (0x03 << 24) | (macro_index & 0xFFFFFF)


def decode_macro_keycode(keycode: int) -> int | None:
    if not is_macro_keycode(keycode):
        return None
    return keycode & 0xFFFFFF


# ── HID Keyboard/Keypad Usage Table (Page 0x07, including ISO pt-BR specifics) ──
HID_USAGE_LABELS: dict[int, tuple[str, str]] = {
    0x00: ("Desabilitada (Nenhuma)", "—"),
    0x01: ("Erro RollOver", "Err"),
    0x04: ("A", "A"),
    0x05: ("B", "B"),
    0x06: ("C", "C"),
    0x07: ("D", "D"),
    0x08: ("E", "E"),
    0x09: ("F", "F"),
    0x0A: ("G", "G"),
    0x0B: ("H", "H"),
    0x0C: ("I", "I"),
    0x0D: ("J", "J"),
    0x0E: ("K", "K"),
    0x0F: ("L", "L"),
    0x10: ("M", "M"),
    0x11: ("N", "N"),
    0x12: ("O", "O"),
    0x13: ("P", "P"),
    0x14: ("Q", "Q"),
    0x15: ("R", "R"),
    0x16: ("S", "S"),
    0x17: ("T", "T"),
    0x18: ("U", "U"),
    0x19: ("V", "V"),
    0x1A: ("W", "W"),
    0x1B: ("X", "X"),
    0x1C: ("Y", "Y"),
    0x1D: ("Z", "Z"),
    0x1E: ("1 !", "1"),
    0x1F: ("2 @", "2"),
    0x20: ("3 #", "3"),
    0x21: ("4 $", "4"),
    0x22: ("5 %", "5"),
    0x23: ("6 ¨", "6"),
    0x24: ("7 &", "7"),
    0x25: ("8 *", "8"),
    0x26: ("9 (", "9"),
    0x27: ("0 )", "0"),
    0x28: ("Enter", "Enter"),
    0x29: ("Esc", "Esc"),
    0x2A: ("Backspace", "Bksp"),
    0x2B: ("Tab", "Tab"),
    0x2C: ("Espaço (Space)", "Space"),
    0x2D: ("- _", "-"),
    0x2E: ("= +", "="),
    0x2F: ("´ ` (Acento agudo / [)", "´`"),
    0x30: ("[ { (Colchete esq.)", "[{"),
    0x31: ("\\ | (Barra invertida ANSI)", "\\|"),
    0x32: ("] } (Colchete dir. ISO / #~)", "]}"),
    0x33: ("Ç (Cedilha ISO pt-BR / ;:)", "Ç"),
    0x34: ("~ ^ (Til / Circunflexo / '\")", "~^"),
    0x35: ("' \" (Aspas ISO pt-BR / `~)", "'\""),
    0x36: (", <", ",<"),
    0x37: (". >", ".>"),
    0x38: ("; : (Ponto e vírgula pt-BR / /?)", ";:"),
    0x39: ("Caps Lock", "Caps"),
    0x3A: ("F1", "F1"),
    0x3B: ("F2", "F2"),
    0x3C: ("F3", "F3"),
    0x3D: ("F4", "F4"),
    0x3E: ("F5", "F5"),
    0x3F: ("F6", "F6"),
    0x40: ("F7", "F7"),
    0x41: ("F8", "F8"),
    0x42: ("F9", "F9"),
    0x43: ("F10", "F10"),
    0x44: ("F11", "F11"),
    0x45: ("F12", "F12"),
    0x46: ("Print Screen", "PrtSc"),
    0x47: ("Scroll Lock", "ScrLk"),
    0x48: ("Pause / Break", "Pause"),
    0x49: ("Insert", "Ins"),
    0x4A: ("Home", "Home"),
    0x4B: ("Page Up", "PgUp"),
    0x4C: ("Delete", "Del"),
    0x4D: ("End", "End"),
    0x4E: ("Page Down", "PgDn"),
    0x4F: ("Seta Direita", "→"),
    0x50: ("Seta Esquerda", "←"),
    0x51: ("Seta Baixo", "↓"),
    0x52: ("Seta Cima", "↑"),
    0x53: ("Num Lock", "NumLk"),
    0x54: ("Num /", "Num/"),
    0x55: ("Num *", "Num*"),
    0x56: ("Num -", "Num-"),
    0x57: ("Num +", "Num+"),
    0x58: ("Num Enter", "Num↵"),
    0x59: ("Num 1", "Num1"),
    0x5A: ("Num 2", "Num2"),
    0x5B: ("Num 3", "Num3"),
    0x5C: ("Num 4", "Num4"),
    0x5D: ("Num 5", "Num5"),
    0x5E: ("Num 6", "Num6"),
    0x5F: ("Num 7", "Num7"),
    0x60: ("Num 8", "Num8"),
    0x61: ("Num 9", "Num9"),
    0x62: ("Num 0", "Num0"),
    0x63: ("Num Del / .", "Num."),
    0x64: ("\\ | / < > (ISO Non-US)", "\\|"),
    0x65: ("Menu / App", "App"),
    0x68: ("F13", "F13"),
    0x69: ("F14", "F14"),
    0x6A: ("F15", "F15"),
    0x6B: ("F16", "F16"),
    0x6C: ("F17", "F17"),
    0x6D: ("F18", "F18"),
    0x6E: ("F19", "F19"),
    0x6F: ("F20", "F20"),
    0x70: ("F21", "F21"),
    0x71: ("F22", "F22"),
    0x72: ("F23", "F23"),
    0x73: ("F24", "F24"),
    0x87: ("/ ? (ABNT2 Int1)", "/?"),
}

# Modifier bitmask in byte 2 (0x00MM0000)
MODIFIER_BITS: tuple[tuple[int, str, str], ...] = (
    (0x01, "L-Ctrl", "LCtrl"),
    (0x02, "L-Shift", "LShift"),
    (0x04, "L-Alt", "LAlt"),
    (0x08, "L-Win", "LWin"),
    (0x10, "R-Ctrl", "RCtrl"),
    (0x20, "R-Shift", "RShift"),
    (0x40, "R-Alt (AltGr)", "AltGr"),
    (0x80, "R-Win", "RWin"),
)


def _build_catalog() -> list[KeycodeEntry]:
    entries: list[KeycodeEntry] = []

    def add(code: int, label: str, short: str, cat: str, family: str, desc: str = "") -> None:
        entries.append(KeycodeEntry(code, label, short, cat, family, desc))

    # ── Chave básica (HID usages + Modifiers + ISO pt-BR + Fn) ──
    add(0x00000000, "Desabilitada (Nenhuma)", "—", "Chave básica", "hid", "Desativa a tecla nesta camada")
    add(0x0D000000, "Fn", "Fn", "Chave básica", "fn", "Ativa a camada Fn enquanto pressionada")
    add(0x0D010000, "Fn1", "Fn1", "Chave básica", "fn", "Ativa a camada Fn1 enquanto pressionada")

    # Modifiers (exact 32-bit codes from vendor-bytech)
    for mask, lbl, short in MODIFIER_BITS:
        add(mask << 16, lbl, short, "Chave básica", "modifier", f"Modificador {lbl}")

    # All standard HID usages + ISO pt-BR
    for usage, (lbl, short) in sorted(HID_USAGE_LABELS.items()):
        if usage in (0x00, 0x01):
            continue
        add(usage, lbl, short, "Chave básica", "hid", f"HID Keyboard/Keypad 0x{usage:02X}")

    # ── Mouse (Rato) — family 0x01 ──
    for code, lbl, short in (
        (0x01010100, "Mouse Esquerdo", "M-Esq"),
        (0x01020100, "Mouse Direito", "M-Dir"),
        (0x01030100, "Mouse Meio", "M-Meio"),
        (0x01040100, "Mouse Voltar", "M-Voltar"),
        (0x01050100, "Mouse Avançar", "M-Avançar"),
    ):
        add(code, lbl, short, "Mouse", "mouse", "Botão de mouse (família 0x01)")

    # ── Editar — official shortcuts from vendor-bytech ──
    for code, lbl, short in (
        (0x00010600, "Copiar (Ctrl + C)", "Ctrl+C"),
        (0x00011900, "Colar (Ctrl + V)", "Ctrl+V"),
        (0x00011B00, "Recortar (Ctrl + X)", "Ctrl+X"),
        (0x00011D00, "Desfazer (Ctrl + Z)", "Ctrl+Z"),
        (0x00011C00, "Refazer (Ctrl + Y)", "Ctrl+Y"),
        (0x00010400, "Selecionar tudo (Ctrl + A)", "Ctrl+A"),
        (0x00011600, "Salvar (Ctrl + S)", "Ctrl+S"),
        (0x00010900, "Localizar (Ctrl + F)", "Ctrl+F"),
        (0x00011100, "Novo (Ctrl + N)", "Ctrl+N"),
        (0x00011200, "Abrir (Ctrl + O)", "Ctrl+O"),
        (0x00011700, "Nova aba (Ctrl + T)", "Ctrl+T"),
        (0x00011A00, "Fechar aba (Ctrl + W)", "Ctrl+W"),
        (0x00012700, "Zoom 100% (Ctrl + 0)", "Ctrl+0"),
        (0x00013300, "Ctrl + ;", "Ctrl+;"),
        (0x00013700, "Ctrl + .", "Ctrl+."),
    ):
        add(code, lbl, short, "Editar", "combo", "Atalho de edição")

    # ── Navegação ──
    for code, lbl, short in (
        (0x00045000, "Voltar (Alt + Seta Esq.)", "Alt+←"),
        (0x00044F00, "Avançar (Alt + Seta Dir.)", "Alt+→"),
    ):
        add(code, lbl, short, "Navegação", "combo", "Atalho de navegação")

    # ── Windows ──
    for code, lbl, short in (
        (0x00082B00, "Visão de tarefas (Win + Tab)", "Win+Tab"),
        (0x00080007, "Mostrar área de trabalho (Win + D)", "Win+D"),
        (0x0008000F, "Bloquear PC (Win + L)", "Win+L"),
        (0x00080800, "Explorador de Arquivos (Win + E)", "Win+E"),
        (0x00080C00, "Configurações (Win + I)", "Win+I"),
        (0x00081500, "Executar (Win + R)", "Win+R"),
        (0x00081600, "Pesquisar (Win + S)", "Win+S"),
        (0x00081B00, "Menu rápido (Win + X)", "Win+X"),
        (0x00080400, "Central de ações (Win + A)", "Win+A"),
        (0x00080500, "Bandeja do sistema (Win + B)", "Win+B"),
        (0x00080A00, "Barra de jogos (Win + G)", "Win+G"),
        (0x00080E00, "Transmitir (Win + K)", "Win+K"),
        (0x00081700, "Barra de tarefas (Win + T)", "Win+T"),
        (0x00081800, "Acessibilidade (Win + U)", "Win+U"),
        (0x00083700, "Painel de emojis (Win + .)", "Win+."),
        (0x00082E00, "Lupa (Win + =)", "Win+="),
        (0x00095800, "Win + Ctrl + NumEnter", "Win+C+↵"),
    ):
        add(code, lbl, short, "Windows", "combo", "Atalho do Windows")

    # ── Eficiência ──
    for code, lbl, short in (
        (0x00032900, "Gerenciador de tarefas (Ctrl + Shift + Esc)", "TaskMgr"),
        (0x00010029, "Menu Iniciar (Ctrl + Esc)", "Ctrl+Esc"),
        (0x00042B00, "Alternar janela (Alt + Tab)", "Alt+Tab"),
        (0x00043D00, "Fechar janela (Alt + F4)", "Alt+F4"),
        (0x00042900, "Circular janelas (Alt + Esc)", "Alt+Esc"),
    ):
        add(code, lbl, short, "Eficiência", "combo", "Atalho de produtividade")

    # ── Sistema ──
    for code, lbl, short in (
        (0x00054C00, "Tela de segurança (Ctrl + Alt + Del)", "CtrlAltDel"),
        (0x00012E00, "Aumentar zoom (Ctrl + =)", "Zoom+"),
        (0x00012D00, "Diminuir zoom (Ctrl + -)", "Zoom-"),
        (0x0200006F, "Brilho da tela +", "Tela+"),
        (0x02000070, "Brilho da tela -", "Tela-"),
        (0x02000223, "Navegador", "Web"),
        (0x02000192, "Calculadora", "Calc"),
        (0x0200018A, "E-mail", "Mail"),
        (0x02000194, "Meu Computador", "PC"),
        (0x0200022A, "Favoritos", "Fav"),
    ):
        fam = "consumer" if ((code >> 24) & 0xFF) == 0x02 else "combo"
        add(code, lbl, short, "Sistema", fam, "Comando de sistema / ferramenta")

    # ── Multimídia — family 0x02 ──
    for code, lbl, short in (
        (0x020000CD, "Reproduzir / Pausar", "Play"),
        (0x020000B7, "Parar mídia", "Stop"),
        (0x020000B6, "Faixa anterior", "Prev"),
        (0x020000B5, "Próxima faixa", "Next"),
        (0x020000E9, "Volume +", "Vol+"),
        (0x020000EA, "Volume -", "Vol-"),
        (0x020000E2, "Mudo", "Mute"),
        (0x02000183, "Player de mídia", "Mídia"),
    ):
        add(code, lbl, short, "Multimídia", "consumer", "Controle multimídia (família 0x02)")

    # ── Iluminação — family 0x08 (all official main-light controls from vendor-bytech) ──
    for code, lbl, short in (
        (0x08000000, "Alternar efeito principal", "RGB Efeito"),
        (0x08000100, "Próximo efeito principal", "RGB Ef+"),
        (0x08000200, "Efeito principal anterior", "RGB Ef-"),
        (0x08010000, "Alternar direção RGB", "RGB Dir"),
        (0x08010100, "Direção RGB esquerda", "RGB Dir←"),
        (0x08010200, "Direção RGB direita", "RGB Dir→"),
        (0x08020000, "Alternar cor RGB", "RGB Cor"),
        (0x08020100, "Próxima cor RGB", "RGB Cor+"),
        (0x08020200, "Cor RGB anterior", "RGB Cor-"),
        (0x08030000, "Alternar brilho RGB", "RGB Br"),
        (0x08030100, "Aumentar brilho RGB", "RGB Br+"),
        (0x08030200, "Diminuir brilho RGB", "RGB Br-"),
        (0x08040000, "Alternar velocidade RGB", "RGB Vel"),
        (0x08040100, "Aumentar velocidade RGB", "RGB Vel+"),
        (0x08040200, "Diminuir velocidade RGB", "RGB Vel-"),
    ):
        add(code, lbl, short, "Iluminação", "lighting", "Controle de iluminação a bordo (família 0x08)")

    return entries


KEYCODE_CATALOG: tuple[KeycodeEntry, ...] = tuple(_build_catalog())
CATALOG_BY_CODE: dict[int, KeycodeEntry] = {}
for _entry in KEYCODE_CATALOG:
    # Preserve first canonical entry when duplicates exist across categories (e.g. Ctrl+C)
    CATALOG_BY_CODE.setdefault(_entry.keycode, _entry)

KEYCODE_CATEGORIES: tuple[str, ...] = (
    "Chave completa",
    "Chave básica",
    "Mouse",
    "Editar",
    "Navegação",
    "Windows",
    "Eficiência",
    "Sistema",
    "Multimídia",
    "Iluminação",
)


def catalog_for_category(category: str, search: str = "") -> list[KeycodeEntry]:
    query = search.strip().lower()
    if category == "Chave completa":
        items = list(KEYCODE_CATALOG)
    else:
        items = [e for e in KEYCODE_CATALOG if e.category == category]
    if not query:
        return items
    return [
        e
        for e in items
        if query in e.label.lower()
        or query in e.short_label.lower()
        or query in f"0x{e.keycode:08x}"
        or query in e.category.lower()
        or query in e.description.lower()
    ]


def _decode_modifier_combo(keycode: int) -> DecodedKeycode | None:
    b3 = (keycode >> 24) & 0xFF
    b2 = (keycode >> 16) & 0xFF
    b1 = (keycode >> 8) & 0xFF
    b0 = keycode & 0xFF
    if b3 != 0x00 or b2 == 0x00:
        return None
    mods = [short for mask, _lbl, short in MODIFIER_BITS if b2 & mask]
    usage = b1 if b1 != 0 else b0
    if usage == 0:
        if len(mods) == 1:
            lbl = next(lbl for mask, lbl, _s in MODIFIER_BITS if b2 & mask)
            return DecodedKeycode(
                raw=keycode,
                family="modifier",
                label=lbl,
                short_label=mods[0],
                category="Chave básica",
                description=f"Modificador {lbl}",
            )
        joined = " + ".join(mods)
        return DecodedKeycode(
            raw=keycode,
            family="modifier",
            label=joined,
            short_label=joined,
            category="Chave básica",
            description="Combinação de modificadores",
        )
    key_lbl, key_short = HID_USAGE_LABELS.get(usage, (f"HID 0x{usage:02X}", f"0x{usage:02X}"))
    full = " + ".join([*mods, key_lbl])
    short = "+".join([*mods, key_short])
    return DecodedKeycode(
        raw=keycode,
        family="combo",
        label=full,
        short_label=short[:12],
        category="Editar",
        description=f"Atalho modificador (0x{keycode:08X})",
    )


def decode_keycode(keycode: int) -> DecodedKeycode:
    """Decode any 32-bit M68 HE keycode into a structured descriptor without inventing meanings."""
    if not 0 <= keycode <= 0xFFFFFFFF:
        raise ValueError(f"Keycode must be unsigned 32-bit, got {keycode:#x}")

    # 1. Rapid Fire family 0x10KKCCII
    rf = decode_rapid_fire_keycode(keycode)
    if rf is not None:
        key_lbl, key_short = HID_USAGE_LABELS.get(
            rf.normal_keycode, (f"HID 0x{rf.normal_keycode:02X}", f"0x{rf.normal_keycode:02X}")
        )
        return DecodedKeycode(
            raw=keycode,
            family="rapid_fire",
            label=f"Rapid Fire ({key_lbl}, {rf.count}x, {rf.interval_ms}ms)",
            short_label=f"RF:{key_short}",
            category="Especial",
            description=f"Disparo rápido (família 0x10): uso 0x{rf.normal_keycode:02X}, {rf.count} repetições, {rf.interval_ms} ms",
            rapid_fire=rf,
        )

    # 2. Macro family 0x03XXXXXX
    macro_idx = decode_macro_keycode(keycode)
    if macro_idx is not None:
        return DecodedKeycode(
            raw=keycode,
            family="macro",
            label=f"Macro #{macro_idx + 1} (G{macro_idx + 1})",
            short_label=f"M{macro_idx + 1}",
            category="Macro",
            description=f"Macro a bordo (família 0x03, índice {macro_idx})",
            macro_index=macro_idx,
        )

    # 3. Exact known catalog entry (includes HID, Mouse 0x01, Consumer 0x02, Lighting 0x08, Fn 0x0D)
    known = CATALOG_BY_CODE.get(keycode)
    if known is not None:
        return DecodedKeycode(
            raw=keycode,
            family=known.family,
            label=known.label,
            short_label=known.short_label,
            category=known.category,
            description=known.description,
            raw_only=known.raw_only,
        )

    b3 = (keycode >> 24) & 0xFF
    b2 = (keycode >> 16) & 0xFF
    b1 = (keycode >> 8) & 0xFF
    b0 = keycode & 0xFF

    # 4. Standard HID usage (0x000000XX) not in catalog
    if b3 == 0x00 and b2 == 0x00 and b1 == 0x00:
        lbl, short = HID_USAGE_LABELS.get(b0, (f"HID 0x{b0:02X}", f"0x{b0:02X}"))
        return DecodedKeycode(
            raw=keycode,
            family="hid",
            label=lbl,
            short_label=short,
            category="Chave básica",
            description=f"Uso HID Keyboard/Keypad 0x{b0:02X}",
        )

    # 5. Modifier / combo (0x00MM....)
    combo = _decode_modifier_combo(keycode)
    if combo is not None:
        return combo

    # 6. Lighting family 0x08 (side/logo variants not listed in main catalog)
    if b3 == 0x08:
        zones = {0: "Principal", 1: "Lateral", 2: "Logo"}
        actions = {0: "Efeito", 1: "Direção", 2: "Cor", 3: "Brilho", 4: "Velocidade"}
        dirs = {0: "Alternar", 1: "+", 2: "-"}
        z = zones.get(b0, f"Zona {b0}")
        a = actions.get(b2, f"Ação {b2:02X}")
        d = dirs.get(b1, f"Modo {b1:02X}")
        return DecodedKeycode(
            raw=keycode,
            family="lighting",
            label=f"RGB {z}: {a} {d}",
            short_label=f"RGB {a[:3]}",
            category="Iluminação",
            description=f"Controle de iluminação (família 0x08, bruto 0x{keycode:08X})",
        )

    # 7. Fn family 0x0D
    if b3 == 0x0D:
        return DecodedKeycode(
            raw=keycode,
            family="fn",
            label=f"Função Fn (0x{keycode:08X})",
            short_label="Fn",
            category="Chave básica",
            description="Tecla de camada Fn (família 0x0D)",
        )

    # 8. Undocumented special hardware families (0x07, 0x09, 0x11, etc.) — preserve raw 32-bit value!
    special_notes = {
        0x07: "Comando especial de firmware (família 0x07 observada na camada Fn; preservado como bruto)",
        0x09: "Comando especial de sistema/perfil (família 0x09 observada na camada Fn; preservado como bruto)",
        0x11: "Comando especial de hardware (família 0x11 observada na camada Fn; preservado como bruto)",
    }
    desc = special_notes.get(
        b3,
        f"Código de função especial não decodificado (família 0x{b3:02X}; preservado integralmente em 32 bits)",
    )
    return DecodedKeycode(
        raw=keycode,
        family=f"special_0x{b3:02X}",
        label=f"Especial 0x{keycode:08X}",
        short_label=f"0x{b3:02X}:{b0:02X}",
        category="Especial (bruto)",
        description=desc,
        raw_only=True,
    )


def serialize_keycode(decoded: DecodedKeycode) -> int:
    """Round-trip serialization back to the exact unsigned 32-bit firmware keycode."""
    if decoded.rapid_fire is not None:
        return encode_rapid_fire_keycode(
            decoded.rapid_fire.normal_keycode,
            decoded.rapid_fire.count,
            decoded.rapid_fire.interval_ms,
        )
    if decoded.macro_index is not None:
        return encode_macro_keycode(decoded.macro_index)
    return int(decoded.raw) & 0xFFFFFFFF


def summarize_layer_diff(
    baseline: dict[int, int],
    draft: dict[int, int],
    key_ids: Iterable[int] | None = None,
) -> dict[int, tuple[int, int]]:
    """Return {key_id: (old_code, new_code)} for every key changed in draft."""
    ids = key_ids if key_ids is not None else sorted(set(baseline) | set(draft))
    return {
        kid: (baseline.get(kid, 0), draft.get(kid, 0))
        for kid in ids
        if baseline.get(kid) != draft.get(kid)
    }
