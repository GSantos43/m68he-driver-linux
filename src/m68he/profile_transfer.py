"""Portable JSON profile interchange; imports never access hardware."""
from copy import deepcopy
import json
import os
from pathlib import Path
import tempfile
from uuid import uuid4
from . import saved_profiles
from .profile_background import normalize_background
from .layout_detection import normalize_layout_binding

FORMAT = 'm68he-profile'
MAX_FILE_BYTES = 2 * 1024 * 1024


def _snapshot(value, key_ids=None):
    if not isinstance(value, dict) or not isinstance(value.get('travel'), dict) or not isinstance(value.get('maps'), dict):
        raise ValueError('Perfil inválido: alturas ou mapeamentos ausentes.')
    if not 1 <= len(value['travel']) <= 256 or any(not isinstance(k,str) for k in value['travel']):
        raise ValueError('Quantidade ou identificação de teclas inválida.')
    if any(not isinstance(layer,dict) for layer in value['maps'].values()):
        raise ValueError('Camadas de mapeamento inválidas.')
    try:
        own_ids = [int(k) for k in value['travel']]
        saved_profiles.validate_snapshot(value, own_ids if key_ids is None else key_ids)
    except (ValueError, KeyError, TypeError) as exc:
        raise ValueError('Alturas, camadas ou layout de teclas incompatíveis.') from exc
    return deepcopy(value)


def portable_profile(profile, key_ids=None):
    from .profile_shortcuts import normalize_shortcut
    if not isinstance(profile,dict) or type(profile.get('version')) is not int or profile['version'] != 1:
        raise ValueError('Versão de perfil não suportada.')
    name = profile.get('name')
    if not isinstance(name,str) or not name.strip() or len(name.strip()) > 80:
        raise ValueError('O nome do perfil deve ter de 1 a 80 caracteres.')
    snapshot = _snapshot(profile.get('snapshot'), key_ids)
    ids = [int(k) for k in snapshot['travel']]
    defaults = _snapshot(profile.get('defaults',snapshot), ids)
    source = profile.get('defaults_source','legacy_saved' if 'defaults' not in profile else 'profile_initial')
    if source not in ('profile_initial','legacy_saved'):
        raise ValueError('Referência de padrões inválida.')
    shortcut = profile.get('shortcut','')
    if not isinstance(shortcut,str):
        raise ValueError('Atalho de perfil inválido.')
    background = profile.get('background')
    binding = profile.get('layout_binding')
    for label, value in (('Fundo', background), ('Layout', binding)):
        if value is not None and not isinstance(value,dict):
            raise ValueError(label + ' do perfil inválido.')
    from .profile_background import BACKGROUND_OPTIONS
    if background and (not isinstance(background.get('kind','none'),str) or background.get('kind','none') not in {kind for _,kind in BACKGROUND_OPTIONS}):
        raise ValueError('Fundo de perfil não suportado.')
    normalized_binding = normalize_layout_binding(binding)
    if binding and any(binding.get(key,'') != normalized_binding[key] for key in ('layout','variant')):
        raise ValueError('Identificação de layout inválida.')
    return {'version':1, 'name':name.strip(), 'snapshot':snapshot,
            'defaults':defaults, 'defaults_source':source,
            'background':normalize_background(profile.get('background')),
            'layout_binding':normalized_binding,
            'shortcut':normalize_shortcut(shortcut)}


def export_profile(profile, destination, *, overwrite=False):
    path = Path(destination).expanduser()
    if path.parent.resolve() == saved_profiles.profile_directory().resolve():
        raise ValueError('Exporte para outra pasta, fora do armazenamento interno de perfis.')
    payload = {'format':FORMAT, 'version':1, 'profile':portable_profile(profile)}
    encoded = (json.dumps(payload,ensure_ascii=False,indent=2)+'\n').encode('utf-8')
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent,prefix='.m68-profile-',suffix='.tmp',delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(encoded)
        if overwrite:
            os.replace(temporary,path)
        else:
            # Atomic no-replace: an existing export is never overwritten silently.
            os.link(temporary,path)
        return path
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def import_profile(source, key_ids):
    path = Path(source).expanduser()
    with path.open('rb') as stream:
        raw = stream.read(MAX_FILE_BYTES+1)
    if len(raw) > MAX_FILE_BYTES:
        raise ValueError('O arquivo de perfil excede o limite de 2 MB.')
    try:
        data = json.loads(raw.decode('utf-8-sig'))
    except (ValueError,UnicodeError,RecursionError) as exc:
        raise ValueError('O arquivo não contém um JSON de perfil válido.') from exc
    if not isinstance(data,dict):
        raise ValueError('Formato de perfil inválido.')
    if 'format' in data:
        if data.get('format') != FORMAT or type(data.get('version')) is not int or data['version'] != 1:
            raise ValueError('Formato ou versão de exportação não suportado.')
        data = data.get('profile')
    profile = portable_profile(data,key_ids)
    existing = saved_profiles.load_profiles()
    names = {p['name'].casefold() for p in existing}
    original = profile['name']
    number = 1
    while profile['name'].casefold() in names:
        suffix = ' (importado)' if number == 1 else f' (importado {number})'
        profile['name'] = original[:80-len(suffix)]+suffix
        number += 1
    notes = []
    if profile['name'] != original:
        notes.append('Nome ajustado para preservar o perfil existente.')
    if profile['shortcut'] and any(p.get('shortcut') == profile['shortcut'] for p in existing):
        profile['shortcut'] = ''
        notes.append('Atalho removido porque já está em uso por outro perfil.')
    if profile['layout_binding']['auto']:
        profile['layout_binding']['auto'] = False
        notes.append('Ativação automática por layout desativada na importação.')
    profile['id'] = uuid4().hex
    saved_profiles.write_json(saved_profiles.profile_directory()/f"{profile['id']}.json",profile)
    return profile, notes
