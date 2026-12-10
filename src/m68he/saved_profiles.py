"""Named local keyboard snapshots, independent of the three onboard slots."""
from __future__ import annotations
from copy import deepcopy
import json
import os
from pathlib import Path
from uuid import uuid4
from .protocol import get_key_travel, set_key_travel, get_keymaps, set_keymaps
from .keymap import VISIBLE_LAYERS, VISIBLE_SYSTEMS
from .profile_background import normalize_background
from .layout_detection import normalize_layout_binding


def profile_directory():
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "m68he-control" / "profiles"


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def validate_snapshot(data, key_ids):
    if not key_ids or any(type(k) is not int or not 1 <= k <= 0xffff for k in key_ids):
        raise ValueError("Layout de teclas inválido.")
    expected = {str(k) for k in key_ids}
    pairs = {f"{int(s)}:{int(l)}" for s, _ in VISIBLE_SYSTEMS for l, _, _ in VISIBLE_LAYERS}
    if set(data["maps"]) != pairs:
        raise ValueError("O perfil precisa conter as três camadas de Windows e Mac.")
    travel = data["travel"]
    if set(travel) != expected or any(type(v) is not int or not 10 <= v <= 340 for v in travel.values()):
        raise ValueError("Alturas de ativação inválidas ou layout incompatível.")
    for system, _ in VISIBLE_SYSTEMS:
        for layer, _, _ in VISIBLE_LAYERS:
            codes = data["maps"][f"{int(system)}:{int(layer)}"]
            if set(codes) != expected or any(type(v) is not int or not 0 <= v <= 0xffffffff for v in codes.values()):
                raise ValueError("Mapeamento incompleto ou inválido.")
    return data


def capture(transport, key_ids, progress=None):
    total = len(key_ids) + len(VISIBLE_SYSTEMS)*len(VISIBLE_LAYERS)
    done = 0
    data = {"travel": {}, "maps": {}}
    for key in key_ids:
        data["travel"][str(key)] = get_key_travel(transport, key)
        done += 1
        if progress:
            progress("Lendo alturas de ativação…", done, total)
    for system, _ in VISIBLE_SYSTEMS:
        for layer, label, _ in VISIBLE_LAYERS:
            data["maps"][f"{int(system)}:{int(layer)}"] = {
                str(k): v for k, v in get_keymaps(transport, key_ids, layer=int(layer), system=int(system)).items()}
            done += 1
            if progress:
                progress(f"Lendo {label}…", done, total)
    return validate_snapshot(data, key_ids)


def apply(transport, data, key_ids, progress=None):
    validate_snapshot(data, key_ids)
    units = len(key_ids) + len(data["maps"])
    backup_progress = (lambda stage, current, total: progress("Backup · " + stage, current, units*2)) if progress else None
    before = capture(transport, key_ids, progress=backup_progress)
    write_json(profile_directory().parent / "profile-restore-backup.json", before)
    try:
        write_progress = (lambda stage, current, total: progress(stage, units+current, units*2)) if progress else None
        _write(transport, data, progress=write_progress)
    except (OSError, ValueError, TimeoutError) as exc:
        try:
            rollback_progress = (lambda stage, current, total: progress("Restaurando backup · " + stage, current, total)) if progress else None
            _write(transport, before, progress=rollback_progress)
        except (OSError, ValueError, TimeoutError) as rollback:
            raise OSError(f"Aplicação falhou: {exc}. Restauração incompleta: {rollback}. Backup preservado.") from exc
        raise OSError(f"Aplicação falhou; estado anterior restaurado: {exc}") from exc


def _write(transport, data, progress=None):
    total = len(data["travel"]) + len(data["maps"])
    done = 0
    for key, value in data["travel"].items():
        set_key_travel(transport, int(key), value)
        done += 1
        if progress:
            progress("Gravando e verificando alturas de ativação…", done, total)
    for pair, codes in data["maps"].items():
        system, layer = map(int, pair.split(":"))
        set_keymaps(transport, {int(k): v for k, v in codes.items()}, system=system, layer=layer, verify=True)
        done += 1
        if progress:
            progress(f"Gravando e verificando camada {layer+1}…", done, total)


def profile_defaults(profile):
    """Initial profile reference, never guessed or presented as firmware factory data."""
    snapshot = profile["snapshot"]
    defaults = profile.get("defaults", snapshot)
    source = profile.get("defaults_source", "legacy_saved" if "defaults" not in profile else "profile_initial")
    try:
        validate_snapshot(defaults, [int(k) for k in snapshot["travel"]])
    except (ValueError, KeyError, TypeError):
        defaults, source = snapshot, "legacy_saved"
    return deepcopy(defaults), source


def changed_keys(snapshot, defaults, pair):
    keys = set(snapshot["travel"]) | set(defaults["travel"])
    current, initial = snapshot["maps"].get(pair, {}), defaults["maps"].get(pair, {})
    return {key for key in keys if snapshot["travel"].get(key) != defaults["travel"].get(key) or current.get(key) != initial.get(key)}


def load_profiles():
    profiles = []
    for path in sorted(profile_directory().glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if data.get("version") == 1 and data.get("id") == path.stem and isinstance(data.get("name"), str):
                validate_snapshot(data["snapshot"], [int(k) for k in data["snapshot"]["travel"]])
                data["background"] = normalize_background(data.get("background"))
                data["layout_binding"] = normalize_layout_binding(data.get("layout_binding"))
                data["defaults"], data["defaults_source"] = profile_defaults(data)
                profiles.append(data)
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return sorted(profiles, key=lambda p: p["name"].casefold())


def save_profile(name, snapshot, identity=None, *, background=None, layout_binding=None, defaults=None, shortcut=None):
    identity = identity or uuid4().hex
    previous = {}
    if background is None or layout_binding is None or defaults is None or shortcut is None:
        try:
            previous = json.loads((profile_directory() / f"{identity}.json").read_text(encoding="utf-8"))
            if not isinstance(previous, dict):
                previous = {}
        except (OSError, ValueError, TypeError):
            pass
    if background is None:
        background = previous.get("background")
    if layout_binding is None:
        layout_binding = previous.get("layout_binding")
    if defaults is None:
        reference = previous if previous else {"snapshot": snapshot, "defaults": snapshot, "defaults_source": "profile_initial"}
        defaults, defaults_source = profile_defaults(reference)
    else:
        validate_snapshot(defaults, [int(k) for k in snapshot["travel"]])
        defaults_source = previous.get("defaults_source", "legacy_saved" if previous and "defaults" not in previous else "profile_initial")
    data = {"version": 1, "id": identity, "name": name.strip(), "snapshot": snapshot, "background": normalize_background(background), "layout_binding": normalize_layout_binding(layout_binding)}
    from .profile_shortcuts import normalize_shortcut
    shortcut = normalize_shortcut(previous.get('shortcut', '') if shortcut is None else shortcut)
    if shortcut:
        for other in load_profiles():
            if other['id'] != identity and other.get('shortcut') == shortcut:
                raise ValueError('Este atalho já está associado ao perfil ' + other['name'])
    data['shortcut'] = shortcut
    data["defaults"] = deepcopy(defaults)
    data["defaults_source"] = defaults_source
    write_json(profile_directory() / f"{identity}.json", data)
    return data
