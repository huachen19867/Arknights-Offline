"""Native roguelike battle-pass claims using one guarded account transaction.

Only known grant types are allowed; unknown rewards fail the whole claim before
marking any row received. Session receipts share the existing item replay log.
"""
from copy import deepcopy
import time
from . import mailcore as mc
from .itemroutes import _request_sequence, _request_fingerprint

PATH = '/rlv2/battlePass/getReward'
_SIMPLE = {'GOLD', 'CARD_EXP', 'MATERIAL', 'CHAR_SKIN',
           'VOUCHER_SKILL_SPECIALLEVELMAX_6'}
_NATIVE = {'PLAYER_AVATAR', 'HOME_BACKGROUND', 'HOME_THEME', 'FURN'}
_BUNDLES = {'UNI_COLLECTION', 'ITEM_PACK'}


def _operator(user, char_id, characters, items, now):
    from . import normalrecruitroutes as nr
    definition = characters.get(char_id)
    if not isinstance(definition, dict):
        raise ValueError('里程碑干员不存在，未领取奖励')
    troop, chars, building, groups, inventory = nr._instance_maps(user)
    owned = nr._owned_by_id(chars)
    if char_id in owned:
        key, _ = owned[char_id]; inst_id = int(key)
        previous, lower = nr._previous_acquisition_count(user, char_id, inst_id)
        token = definition.get('potentialItemId')
        if not isinstance(token, str) or token not in items:
            raise ValueError('干员信物缺少定义，未领取奖励')
        old = inventory.get(token, 0)
        if type(old) is not int or old < 0:
            raise ValueError('干员信物库存无效，未领取奖励')
        inventory[token] = old + 1
        nr._record_acquisition(user, char_id, inst_id, previous, lower, now)
        return {'type': 'MATERIAL', 'id': token, 'count': 1}
    previous, lower = nr._previous_acquisition_count(user, char_id, None)
    inst_id = nr._next_inst_id(troop, chars, building)
    chars[str(inst_id)] = mc._build_char_instance(inst_id, char_id, definition, 'JP', now)
    building[str(inst_id)] = mc._build_building_char(char_id, now)
    groups.setdefault(char_id, {'favorPoint': 0})
    troop['curCharInstId'] = inst_id + 1
    nr._record_acquisition(user, char_id, inst_id, previous, lower, now)
    return {'type': 'CHAR', 'id': char_id, 'count': 1,
            'charGet': {'charId': char_id, 'charInstId': inst_id, 'isNew': 1, 'itemGet': []}}


def _native_item(user, kind, item_id, count, now):
    if kind == 'FURN':
        building = user.setdefault('building', {})
        furniture = building.setdefault('furniture', {})
        if not isinstance(furniture, dict):
            raise ValueError('家具存档格式无效，未领取奖励')
        entry = furniture.setdefault(item_id, {'count': 0, 'inUse': 0})
        if (not isinstance(entry, dict) or type(entry.get('count')) is not int
                or type(entry.get('inUse')) is not int or entry['count'] < 0
                or not 0 <= entry['inUse'] <= entry['count']):
            raise ValueError('家具数量无效，未领取奖励')
        entry['count'] += count
    elif kind == 'PLAYER_AVATAR':
        icons = user.setdefault('avatar', {}).setdefault('avatar_icon', {})
        if not isinstance(icons, dict):
            raise ValueError('头像存档格式无效，未领取奖励')
        icons.setdefault(item_id, {'ts': now, 'src': 'rlv2'})
    elif kind in ('HOME_BACKGROUND', 'HOME_THEME'):
        root, field = ('background', 'bgs') if kind == 'HOME_BACKGROUND' else ('homeTheme', 'themes')
        unlocked = user.setdefault(root, {}).setdefault(field, {})
        if not isinstance(unlocked, dict):
            raise ValueError('主页场景存档格式无效，未领取奖励')
        unlocked.setdefault(item_id, {'unlock': now})
    else:
        raise ValueError('未接入的外观奖励类型')


def _bundle_contents(item_table, kind, item_id):
    section, field = ('uniCollectionInfo', 'uniqueItem') if kind == 'UNI_COLLECTION' else ('itemPackInfos', 'content')
    row = (item_table.get(section) or {}).get(item_id) or {}
    contents = row.get(field)
    if not isinstance(contents, list) or not contents:
        raise ValueError('奖励包内容缺少定义，未领取奖励')
    for child in contents:
        if (not isinstance(child, dict) or child.get('type') not in {'FURN', 'MATERIAL'}
                or not isinstance(child.get('id'), str) or type(child.get('count')) is not int
                or child['count'] <= 0):
            raise ValueError('奖励包含未知物品，未领取奖励')
        if child['type'] == 'MATERIAL' and child['id'] not in (item_table.get('items') or {}):
            raise ValueError('奖励包材料缺少定义，未领取奖励')
    return contents


def apply(user, body, table, characters, items, *, now):
    if not isinstance(body, dict):
        raise ValueError('领取请求格式无效')
    theme, requested = body.get('theme'), body.get('rewards')
    if not isinstance(theme, str) or theme not in table.get('details', {}):
        raise ValueError('肉鸽主题不存在，未领取奖励')
    if (not isinstance(requested, list) or not requested or len(requested) > 200
            or any(not isinstance(x, str) or not x for x in requested)
            or len(set(requested)) != len(requested)):
        raise ValueError('里程碑列表无效或重复，未领取奖励')
    outer = ((user.get('rlv2') or {}).get('outer') or {}).get(theme)
    bp = (outer or {}).get('bp') if isinstance(outer, dict) else None
    if not isinstance(bp, dict) or type(bp.get('point')) is not int or bp['point'] < 0:
        raise ValueError('主题成长点数无效，未领取奖励')
    received = bp.get('reward')
    if not isinstance(received, dict):
        raise ValueError('里程碑领取状态无效，未领取奖励')
    rows = {row['id']: row for row in table['details'][theme].get('milestones') or []}
    todo = []
    item_table = None
    for rid in requested:
        row = rows.get(rid)
        if not row or type(row.get('tokenNum')) is not int or row['tokenNum'] > bp['point']:
            raise ValueError('里程碑未解锁或不存在，未领取奖励')
        if received.get(rid, 0) not in (0, 1):
            raise ValueError('里程碑领取状态异常，未领取奖励')
        if received.get(rid) == 1:
            continue
        typ, iid, count = row.get('itemType'), row.get('itemID'), row.get('itemCount')
        if typ not in _SIMPLE | _NATIVE | _BUNDLES | {'CHAR'} or not isinstance(iid, str) or type(count) is not int or count <= 0:
            raise ValueError('包含暂未接入的里程碑奖励类型，整单未领取：' + str(typ))
        if typ == 'CHAR' and count != 1:
            raise ValueError('干员奖励数量无效，未领取奖励')
        if typ in {'MATERIAL', 'CARD_EXP', 'VOUCHER_SKILL_SPECIALLEVELMAX_6'} and iid not in items:
            raise ValueError('里程碑道具缺少定义，未领取奖励')
        if typ == 'CHAR_SKIN' and iid not in mc._load_json('skin_table.json').get('charSkins', {}):
            raise ValueError('里程碑皮肤缺少定义，未领取奖励')
        if typ in _BUNDLES:
            item_table = item_table or mc._load_json('item_table.json')
            _bundle_contents(item_table, typ, iid)
        todo.append((rid, typ, iid, count))
    after = deepcopy(user)
    output = []
    for rid, typ, iid, count in todo:
        if typ == 'CHAR':
            output.append(_operator(after, iid, characters, items, now))
        else:
            if typ in _NATIVE:
                _native_item(after, typ, iid, count, now)
            elif typ in _BUNDLES:
                for child in _bundle_contents(item_table, typ, iid):
                    amount = child['count'] * count
                    if child['type'] == 'FURN':
                        _native_item(after, 'FURN', child['id'], amount, now)
                    else:
                        mc.grant_item(after, child['id'], child['type'], amount)
            else:
                mc.grant_item(after, iid, typ, count)
            output.append({'type': typ, 'id': iid, 'count': count})
        after['rlv2']['outer'][theme]['bp']['reward'][rid] = 1
    keys = ('status', 'inventory', 'consumable', 'skin', 'troop', 'building', 'dexNav',
            'exgachadata', 'avatar', 'background', 'homeTheme')
    modified = {key: deepcopy(after[key]) for key in keys if user.get(key) != after.get(key)}
    if todo:
        modified['rlv2'] = {'outer': {theme: {'bp': {'reward':
            {rid: 1 for rid, _, _, _ in todo}}}}}
    return after, {'result': 0, 'items': output, 'playerDataDelta': {'modified': modified, 'deleted': {}}}


def handle(body, uid, *, session, seqnum):
    if type(uid) is not int or uid <= 0 or not isinstance(body, dict):
        raise ValueError('请先登录并提交有效领取请求')
    sequence = _request_sequence(session, seqnum)
    before = mc.get_user_json(uid)
    fingerprint = _request_fingerprint(uid, PATH, body)
    ledger = before.get('_itemReplays') or {}
    if ledger.get('version') != 2 or ledger.get('session') != session:
        ledger = {'version': 2, 'session': session, 'lastSeq': -1, 'requests': {}}
    cached = ledger['requests'].get(str(sequence))
    if cached is not None:
        if cached.get('fingerprint') != fingerprint:
            raise ValueError('请求序号已用于其他操作，未领取奖励')
        response = deepcopy(cached['response'])
        modified = response.get('playerDataDelta', {}).get('modified', {})
        for key in modified:
            if key == 'rlv2':
                theme = body['theme']
                modified[key] = {'outer': {theme: {'bp': {'reward': deepcopy(
                    before['rlv2']['outer'][theme]['bp']['reward'])}}}}
            else:
                modified[key] = deepcopy(before.get(key, {}))
        return 200, response
    if sequence <= ledger.get('lastSeq', -1):
        raise ValueError('请求序号已过期，未领取奖励')
    after, response = apply(before, body, mc.load_roguelike_topic(), mc.load_characters(),
                            mc._load_json('item_table.json')['items'], now=int(time.time()))
    ledger = deepcopy(ledger)
    ledger['requests'][str(sequence)] = {'fingerprint': fingerprint, 'response': deepcopy(response)}
    ledger['requests'] = dict(list(ledger['requests'].items())[-32:])
    ledger['lastSeq'] = sequence
    after['_itemReplays'] = ledger
    mc._save_module_change(uid, before, after, 'coupon_use')
    return 200, response
