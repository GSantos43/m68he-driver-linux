"""Input-language detection and profile bindings, independent of physical ISO/ANSI."""
import ctypes
import ctypes.util
from functools import lru_cache
import os
import re
import sys

LAYOUT_CHOICES = (
    ('Qualquer layout', '', ''),
    ('Português (Brasil · ABNT2)', 'br', ''),
    ('Português (Portugal)', 'pt', ''),
    ('Inglês (EUA)', 'us', ''),
    ('Inglês (EUA · internacional)', 'us', 'intl'),
    ('Inglês (Reino Unido)', 'gb', ''),
)


def normalize_layout_binding(value=None):
    value = value if isinstance(value, dict) else {}
    layout, variant = value.get('layout', ''), value.get('variant', '')
    if not isinstance(layout, str) or not re.fullmatch(r'[a-zA-Z0-9_-]{0,32}', layout):
        layout = ''
    if not isinstance(variant, str) or not re.fullmatch(r'[a-zA-Z0-9_-]{0,64}', variant):
        variant = ''
    return {'layout': layout, 'variant': variant if layout else '', 'auto': bool(layout) and value.get('auto') is True}


def layout_label(value):
    binding = normalize_layout_binding(value)
    for label, layout, variant in LAYOUT_CHOICES:
        if (layout, variant) == (binding['layout'], binding['variant']):
            return label
    return binding['layout'].upper() + (f" ({binding['variant']})" if binding['variant'] else '')


def layout_key(value):
    binding = normalize_layout_binding(value)
    return binding['layout'], binding['variant']


def automatic_matches(profiles, detected):
    if not detected or not layout_key(detected)[0]:
        return []
    return [p for p in profiles if normalize_layout_binding(p.get('layout_binding'))['auto'] and layout_key(p.get('layout_binding')) == layout_key(detected)]


@lru_cache(maxsize=1)
def _x11():
    lib = ctypes.CDLL(ctypes.util.find_library('X11'))
    lib.XOpenDisplay.argtypes = [ctypes.c_char_p]
    lib.XOpenDisplay.restype = ctypes.c_void_p
    lib.XCloseDisplay.argtypes = [ctypes.c_void_p]
    lib.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
    lib.XDefaultRootWindow.restype = ctypes.c_ulong
    lib.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
    lib.XInternAtom.restype = ctypes.c_ulong
    lib.XkbGetState.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p]
    lib.XGetWindowProperty.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_long, ctypes.c_long, ctypes.c_int, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.POINTER(ctypes.c_ubyte))]
    lib.XFree.argtypes = [ctypes.c_void_p]
    return lib


def parse_rules_names(raw, group):
    fields = raw.split(b'\0')
    if len(fields) < 4:
        return None
    layouts = fields[2].decode('utf-8').split(',')
    variants = fields[3].decode('utf-8').split(',')
    if not 0 <= group < len(layouts) or not layouts[group]:
        return None
    return normalize_layout_binding({'layout': layouts[group], 'variant': variants[group] if group < len(variants) else ''})


def detect_active_layout():
    # XWayland does not necessarily mirror the compositor's active input group.
    # Return unknown rather than auto-applying a profile from unreliable data.
    if os.environ.get('QT_QPA_PLATFORM') == 'offscreen' or os.environ.get('XDG_SESSION_TYPE') == 'wayland':
        return None
    if sys.platform == 'win32':
        try:
            from locale import windows_locale
            user = ctypes.windll.user32
            user.GetForegroundWindow.restype = ctypes.c_void_p
            user.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
            user.GetKeyboardLayout.argtypes = [ctypes.c_uint]
            user.GetKeyboardLayout.restype = ctypes.c_void_p
            thread = user.GetWindowThreadProcessId(user.GetForegroundWindow(), None)
            locale = windows_locale.get(user.GetKeyboardLayout(thread) & 0xffff, '')
            layout = {'pt_BR': 'br', 'pt_PT': 'pt', 'en_US': 'us', 'en_GB': 'gb'}.get(locale)
            return normalize_layout_binding({'layout': layout}) if layout else None
        except (OSError, AttributeError):
            return None
    if not os.environ.get('DISPLAY'):
        return None
    display = None
    data = ctypes.POINTER(ctypes.c_ubyte)()
    try:
        x11 = _x11()
        display = x11.XOpenDisplay(None)
        if not display:
            return None
        state = ctypes.create_string_buffer(128)
        if x11.XkbGetState(display, 0x100, state) != 0:
            return None
        atom = x11.XInternAtom(display, b'_XKB_RULES_NAMES', True)
        if not atom:
            return None
        actual_type, actual_format = ctypes.c_ulong(), ctypes.c_int()
        count, remaining = ctypes.c_ulong(), ctypes.c_ulong()
        result = x11.XGetWindowProperty(display, x11.XDefaultRootWindow(display), atom, 0, 1024, False, 0, ctypes.byref(actual_type), ctypes.byref(actual_format), ctypes.byref(count), ctypes.byref(remaining), ctypes.byref(data))
        if result != 0 or actual_format.value != 8 or not data:
            return None
        return parse_rules_names(ctypes.string_at(data, count.value), state.raw[0])
    except (OSError, TypeError, AttributeError, UnicodeError):
        return None
    finally:
        if data:
            x11.XFree(data)
        if display:
            x11.XCloseDisplay(display)
