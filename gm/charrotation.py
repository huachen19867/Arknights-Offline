"""Native home-assistant presets; adapted from OpenDoctoratePy charrotation.py.

Use the account's existing presets, owned operators/skins, backgrounds and themes.
Only changing the active preset changes the displayed home assistant.
"""
from copy import deepcopy
from . import mailcore as mc
from . import skins

PATHS = {'/charRotation/updatePreset', '/charRotation/setCurrent',
         '/charRotation/setPresetRandom',
         '/charRotation/createPreset', '/charRotation/deletePreset',
         '/background/setBackground', '/homeTheme/change', '/user/changeSecretary'}

_FLAGS = {'PRESET_NAME': 1, 'HOME_BACKGROUND': 2, 'HOME_THEME': 4,
          'PRESET_SECRETARY': 8, 'PRESET_SLOTS': 16}
_FIELD_FLAGS = {'name': 1, 'background': 2, 'homeTheme': 4,
                'profile': 8, 'profileInst': 8, 'profileSp': 8, 'slots': 16}
_ALIASES = {'secretarySkinId': 'profile', 'secretaryCharInstId': 'profileInst',
            'secretaryShowSpDynIllust': 'profileSp'}


def _display_bool(value, *, default=False):
    """Normalize the legacy numeric/null display flag, without truthy strings."""
    if value is None:
        return default
    if type(value) is bool:
        return value
    if type(value) is int and value in (0, 1):
        return bool(value)
    raise ValueError('助理动态立绘标记必须为布尔值或0/1')


def _normalize_slots(slots, previous):
    if not isinstance(slots, list):
        raise ValueError('助理列表必须为数组')
    old = {s.get('skinId'): s for s in previous if isinstance(s, dict)}
    result = []
    for slot in slots:
        if not isinstance(slot, dict):
            raise ValueError('助理列表包含空项或无效内容')
        row = deepcopy(slot)
        prior = old.get(row.get('skinId'), {})
        row['skinSp'] = _display_bool(row.get('skinSp'),
                                      default=_display_bool(prior.get('skinSp')))
        result.append(row)
    return result


def _changes(data, flag=None):
    if not isinstance(data, dict):
        raise ValueError('缺少助理配置内容')
    if flag is not None:
        if isinstance(flag, str) and not flag.isdigit():
            parts = [x.strip() for x in flag.split(',')]
            if any(p not in _FLAGS for p in parts):
                raise ValueError('助理更新标记无效')
            flag = sum(set(_FLAGS[p] for p in parts))
        elif isinstance(flag, str):
            flag = int(flag)
        if type(flag) is not int or flag <= 0 or flag & ~31:
            raise ValueError('助理更新标记无效')
    result = {}
    for key, value in data.items():
        target = _ALIASES.get(key, key)
        if target not in _FIELD_FLAGS:
            raise ValueError('包含未知助理配置字段')
        if flag is not None and not flag & _FIELD_FLAGS[target]:
            continue  # Serialized default false/null must not edit unrelated fields.
        if value is not None:
            if target in result and result[target] != value:
                raise ValueError('助理配置的新旧字段互相冲突')
            result[target] = deepcopy(value)
    return result


def _validate_preset(user, preset, skin_table):
    slots = preset.get('slots')
    if not isinstance(slots, list) or not slots:
        raise ValueError('助理列表不能为空')
    operators = list((user.get('troop') or {}).get('chars', {}).values())
    owned = (user.get('skin') or {}).get('characterSkins') or {}
    for slot in slots:
        if not isinstance(slot, dict) or type(slot.get('skinSp', False)) is not bool:
            raise ValueError('助理配置格式错误')
        cid, sid = slot.get('charId'), slot.get('skinId')
        definition = skin_table.get('charSkins', {}).get(sid)
        if not isinstance(definition, dict):
            raise ValueError('助理皮肤不存在')
        candidates = [op for op in operators if op.get('charId') == cid
                      or cid in (op.get('tmpl') or {})]
        valid = False
        for op in candidates:
            tmpl = definition.get('tmplId')
            if definition.get('charId') != op.get('charId'):
                continue
            if tmpl and tmpl != op.get('charId') and tmpl not in (op.get('tmpl') or {}):
                continue
            if cid not in (op.get('charId'), tmpl):
                continue
            if '@' in sid:
                valid = sid in owned
            else:
                phases = skin_table.get('buildinEvolveMap', {}).get(tmpl or op['charId'], {})
                valid = any(str(p).isdigit() and int(p) <= op.get('evolvePhase', 0)
                            and value == sid for p, value in phases.items())
                valid = valid or bool(tmpl in (op.get('tmpl') or {}) and not phases)
            if valid:
                break
        if not valid:
            raise ValueError('助理或所选皮肤尚未拥有，或不属于该形态')
    if preset.get('profile') not in [slot.get('skinId') for slot in slots]:
        raise ValueError('展示皮肤必须位于助理列表中')
    for field, root, collection in [('background', 'background', 'bgs'),
                                     ('homeTheme', 'homeTheme', 'themes')]:
        if preset.get(field) not in (user.get(root) or {}).get(collection, {}):
            raise ValueError('所选背景或主题尚未解锁')
    if not isinstance(preset.get('name'), str) or len(preset['name']) > 100:
        raise ValueError('助理配置名称无效')
    if type(preset.get('profileSp', False)) is not bool:
        raise ValueError('助理展示模式无效')


def apply(user, path, body, skin_table):
    if not isinstance(body, dict) or path not in PATHS:
        raise ValueError('无效的助理配置请求')
    updated = deepcopy(user)
    rotation = updated.get('charRotation')
    if not isinstance(rotation, dict) or not isinstance(rotation.get('preset'), dict):
        raise ValueError('账号缺少助理配置，请先重新登录')
    presets = rotation['preset']
    if path == '/charRotation/setPresetRandom':
        enabled = body.get('enabled')
        if type(enabled) is not bool:
            raise ValueError('助理随机轮换开关必须为布尔值')
        current = body.get('instId')
        if current not in (None, ''):
            updated, response = apply(updated, '/charRotation/setCurrent',
                                      {'instId': current}, skin_table)
        else:
            response = {'result': 0, 'pushMessage': [],
                        'playerDataDelta': {'modified': {}, 'deleted': {}}}
        updated['charRotation']['presetRandom'] = enabled
        response['playerDataDelta']['modified']['charRotation'] = deepcopy(updated['charRotation'])
        return updated, response
    if path == '/user/changeSecretary':
        inst = body.get('charInstId')
        if type(inst) is not int or inst <= 0:
            raise ValueError('助理干员实例编号无效')
        operator = updated.get('troop', {}).get('chars', {}).get(str(inst))
        skin_id = body.get('skinId')
        definition = skin_table.get('charSkins', {}).get(skin_id) if isinstance(skin_id, str) else None
        if not isinstance(operator, dict) or not isinstance(definition, dict):
            raise ValueError('助理干员或皮肤不存在')
        char_id = definition.get('tmplId') or operator['charId']
        if char_id != operator['charId'] and char_id not in (operator.get('tmpl') or {}):
            raise ValueError('所选皮肤不属于该助理干员形态')
        current = presets.get(str(rotation.get('current')))
        if not isinstance(current, dict):
            raise ValueError('当前助理配置不存在')
        slots = deepcopy(current.get('slots') or [])
        old_index = next((i for i,s in enumerate(slots) if s.get('skinId') == current.get('profile')), None)
        skin_sp = _display_bool(body.get('skinSp'))
        new_slot = {'charId': char_id, 'skinId': skin_id, 'skinSp': skin_sp}
        if old_index is None:
            slots.append(new_slot)
        else:
            slots[old_index] = new_slot
        return apply(user, '/charRotation/updatePreset',
                     {'instId': str(rotation['current']), 'data': {
                         'profile': skin_id, 'profileSp': skin_sp, 'slots': slots}}, skin_table)
    if path in ('/background/setBackground', '/homeTheme/change'):
        field, request_field = ('background', 'bgID') if path.startswith('/background/') else ('homeTheme', 'themeId')
        if not isinstance(body.get(request_field), str):
            raise ValueError('缺少背景或主题编号')
        return apply(user, '/charRotation/updatePreset',
                     {'instId': str(rotation.get('current')), 'data': {field: body[request_field]}}, skin_table)
    extra = {}
    deleted = {}
    if path.endswith('/createPreset'):
        current = presets.get(str(rotation.get('current')))
        if not isinstance(current, dict):
            raise ValueError('当前助理配置不存在')
        new_id = str(max([int(k) for k in presets if str(k).isdigit()] + [0]) + 1)
        presets[new_id] = deepcopy(current)
        presets[new_id]['name'] = '新助理配置'
        extra['instId'] = new_id
    else:
        raw_id = body.get('instId')
        if isinstance(raw_id, bool) or not str(raw_id).isdigit():
            raise ValueError('无效的助理配置编号')
        target = str(int(raw_id))
        if target not in presets:
            raise ValueError('助理配置不存在')
        if path.endswith('/deletePreset'):
            if target == str(rotation.get('current')) or len(presets) <= 1:
                raise ValueError('不能删除正在使用或唯一的助理配置')
            del presets[target]
            # Dictionary deletion deltas encode removed keys as a list. A
            # ``target: None`` value is a null assignment and leaves a stale
            # preset in clients that merge rather than replace this subtree.
            deleted = {'charRotation': {'preset': [target]}}
        elif path.endswith('/setCurrent'):
            _validate_preset(updated, presets[target], skin_table)
            rotation['current'] = target
        else:
            data = _changes(body.get('data'), body.get('flag'))
            if 'slots' in data:
                data['slots'] = _normalize_slots(data['slots'], presets[target].get('slots') or [])
                if data['slots'] and 'profile' not in data and not any(
                        slot.get('skinId') == presets[target].get('profile') for slot in data['slots']):
                    data['profile'] = data['slots'][0].get('skinId')
                    data['profileSp'] = data['slots'][0]['skinSp']
            if 'profileSp' in data:
                data['profileSp'] = _display_bool(data['profileSp'])
            presets[target].update(data)
            _validate_preset(updated, presets[target], skin_table)
    active = presets.get(str(rotation.get('current')))
    modified = {'charRotation': deepcopy(rotation)}
    if path.endswith(('/setCurrent', '/updatePreset')) and target == str(rotation.get('current')):
        profile = active['profile']
        slot = next(slot for slot in active['slots'] if slot['skinId'] == profile)
        fields = {'secretary': slot['charId'], 'secretarySkinId': profile,
                  'secretarySkinSp': active.get('profileSp', slot.get('skinSp', False))}
        if 'profileInst' in active:
            old_inst = updated['status'].get('profileInst')
            value = active['profileInst']
            if isinstance(old_inst, str) and old_inst.isdigit() and str(value).isdigit() and int(old_inst) == int(value):
                fields['profileInst'] = old_inst
            else:
                fields['profileInst'] = str(value) if isinstance(old_inst, str) else value
        updated['status'].update(fields)
        modified['status'] = fields
        for field in ('background', 'homeTheme'):
            updated[field]['selected'] = active[field]
            modified[field] = {'selected': active[field]}
    return updated, {'result': 0, 'pushMessage': [], **extra,
                     'playerDataDelta': {'modified': modified, 'deleted': deleted}}


def handle(path, body, uid):
    before = mc.get_user_json(uid)
    after, response = apply(before, path, body, skins._skin_data())
    mc._save_module_change(uid, before, after, 'char_rotation')
    return 200, response
