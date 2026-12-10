"""Read active X11 character legends without changing the user's input settings."""
import ctypes
import ctypes.util
import os

# USB keyboard usages -> evdev XKB keycodes (Linux input keycode + 8).
HID_XKB = dict(zip(range(4,30), [38,56,54,40,26,41,42,43,31,44,45,46,58,57,32,33,24,27,39,28,30,55,25,53,29,52]))
HID_XKB.update(dict(zip(range(0x1e,0x28), range(10,20))))
HID_XKB.update({0x2d:20,0x2e:21,0x2f:34,0x30:35,0x31:51,0x32:51,0x33:47,0x34:48,0x35:49,0x36:59,0x37:60,0x38:61,0x64:94,0x87:97})


def active_character_labels():
    """Return base/Shift legends for ordinary HID keys, or {} if unavailable."""
    if not os.environ.get('DISPLAY') or os.environ.get('QT_QPA_PLATFORM') == 'offscreen':
        return {}
    display = None
    try:
        x11 = ctypes.CDLL(ctypes.util.find_library('X11'))
        xkb = ctypes.CDLL(ctypes.util.find_library('xkbcommon'))
        x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
        x11.XOpenDisplay.restype = ctypes.c_void_p
        x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
        x11.XkbGetState.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p]
        x11.XkbKeycodeToKeysym.argtypes = [ctypes.c_void_p, ctypes.c_ubyte, ctypes.c_int, ctypes.c_int]
        x11.XkbKeycodeToKeysym.restype = ctypes.c_ulong
        xkb.xkb_keysym_to_utf8.argtypes = [ctypes.c_uint, ctypes.c_void_p, ctypes.c_size_t]
        display = x11.XOpenDisplay(None)
        if not display:
            return {}
        state = ctypes.create_string_buffer(128)
        if x11.XkbGetState(display, 0x100, state) != 0:
            return {}
        group = state.raw[0]
        labels = {}
        for hid, code in HID_XKB.items():
            values = []
            for level in (0,1):
                symbol = x11.XkbKeycodeToKeysym(display, code, group, level)
                output = ctypes.create_string_buffer(32)
                if xkb.xkb_keysym_to_utf8(symbol, output, len(output)) > 1:
                    text = output.value.decode('utf-8')
                    if text.isprintable() and text not in values:
                        values.append(text)
            if values:
                labels[hid] = ' '.join(values)
        return labels
    except (OSError, AttributeError, TypeError, UnicodeError):
        return {}
    finally:
        if display:
            x11.XCloseDisplay(display)


class _RuleNames(ctypes.Structure):
    _fields_ = [(name, ctypes.c_char_p) for name in ('rules', 'model', 'layout', 'variant', 'options')]


def character_labels_for_layout(layout, variant=''):
    """Preview a profile's chosen layout without switching the desktop layout."""
    if not layout:
        return active_character_labels()
    context = keymap = None
    try:
        lib = ctypes.CDLL(ctypes.util.find_library('xkbcommon'))
        lib.xkb_context_new.argtypes = [ctypes.c_int]
        lib.xkb_context_new.restype = ctypes.c_void_p
        lib.xkb_context_unref.argtypes = [ctypes.c_void_p]
        lib.xkb_keymap_new_from_names.argtypes = [ctypes.c_void_p, ctypes.POINTER(_RuleNames), ctypes.c_int]
        lib.xkb_keymap_new_from_names.restype = ctypes.c_void_p
        lib.xkb_keymap_unref.argtypes = [ctypes.c_void_p]
        lib.xkb_keymap_key_get_syms_by_level.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint, ctypes.c_uint, ctypes.POINTER(ctypes.POINTER(ctypes.c_uint))]
        lib.xkb_keysym_to_utf8.argtypes = [ctypes.c_uint, ctypes.c_void_p, ctypes.c_size_t]
        lib.xkb_keysym_get_name.argtypes = [ctypes.c_uint, ctypes.c_void_p, ctypes.c_size_t]
        context = lib.xkb_context_new(0)
        if not context:
            return {}
        names = _RuleNames(b'evdev', b'pc105', layout.encode(), variant.encode(), b'')
        keymap = lib.xkb_keymap_new_from_names(context, ctypes.byref(names), 0)
        if not keymap:
            return {}
        dead_keys = {'dead_acute': '´', 'dead_grave': '`', 'dead_tilde': '~', 'dead_circumflex': '^', 'dead_diaeresis': '¨'}
        labels = {}
        for hid, code in HID_XKB.items():
            values = []
            for level in (0,1):
                symbols = ctypes.POINTER(ctypes.c_uint)()
                if lib.xkb_keymap_key_get_syms_by_level(keymap, code, 0, level, ctypes.byref(symbols)) < 1:
                    continue
                output = ctypes.create_string_buffer(64)
                text = ''
                if lib.xkb_keysym_to_utf8(symbols[0], output, len(output)) > 1:
                    text = output.value.decode('utf-8')
                else:
                    lib.xkb_keysym_get_name(symbols[0], output, len(output))
                    text = dead_keys.get(output.value.decode(), '')
                if text and text.isprintable() and text not in values:
                    values.append(text)
            if values:
                labels[hid] = ' '.join(values)
        return labels
    except (OSError, AttributeError, TypeError, UnicodeError):
        return {}
    finally:
        if keymap:
            lib.xkb_keymap_unref(keymap)
        if context:
            lib.xkb_context_unref(context)
