"""Signature gameplay systems for Jieyuan (rogue_5).

- /rlv2/copper/gild: GILD_COPPER pending resolution, groupId+gildTypeId lookup
  in modules.rogue_5.copper.copperData, GAIN gild buff grants.
- Wrath (岁时): floor activation in module.wrath.wraths/newWrath, shop/battle hooks.
- Sky (岁兽残识奇境): SPECIAL_ZONE (1048576) entry into zone_sky_1/2 with
  module.sky.zones[idx] (ap, nodes state/type), AP deduction, band_28
  node_finish_all_reward checks, and /rlv2/specialZone/leave return.
"""
from __future__ import annotations

from copy import deepcopy
import math
import random
import re


def _buff(buff_key, **values):
    return {'key': buff_key, 'blackboard': [
        {'key': name, 'value': 0 if isinstance(value, str) else value,
         'valueStr': value if isinstance(value, str) else None}
        for name, value in values.items()]}


# ---------------------------------------------------------------------------
# /rlv2/copper/gild
# ---------------------------------------------------------------------------

def _gild_offer(detail, config, choice):
    row = detail['choices'].get(choice) or {}
    if row.get('type') != 'GILD_COPPER':
        return None
    match = re.search(r'<@ro5\.lose>(\d+)</>源石锭，为通宝附着品相：([^（]+)', row.get('description') or '')
    if not match or row.get('nextSceneId') not in detail['choiceScenes']:
        return None
    gild = next((key for key, spec in config['copper']['copperGildTypeData'].items()
                 if spec['gildName'] == match[2]), None)
    if gild:
        return {'type': gild, 'cost': int(match[1]), 'priceId': detail['gameConst']['goldItemId']}


def gild_scene(current, detail, config, scene_id):
    if scene_id == 'scene_ro5_gild8_enter':
        from .roguebattle import _scene_content
        return _scene_content(scene_id, ['choice_ro5_gild8_4', 'choice_ro5_gild8_5'], detail)
    match = re.fullmatch(r'scene_(ro5_gild\d+)_(enter|2|3|5)', scene_id)
    if not match:
        return None
    slots = {'enter': (1, 2, 3, 4), '2': (5, 6, 7, 8), '3': (9, 10, 11), '5': ()}
    choices = {}
    for slot in slots[match[2]]:
        choice = f'choice_{match[1]}_{slot}'
        offer = _gild_offer(detail, config, choice)
        if offer:
            choices[choice] = current['player']['property']['gold'] >= offer['cost']
        elif (detail['choices'].get(choice) or {}).get('description') == '离开':
            choices[choice] = True
    if not any(choices.values()) or match[2] in ('3', '5'):
        choices['choice_leave'] = True
    from .roguebattle import _scene_content
    content = _scene_content(scene_id, list(choices), detail)
    content['scene']['choices'] = choices
    return content


def _gild_all(current, detail, config, private, row, now, rng):
    from .roguecopper import _buffs, _run_scalar_buffs, capability_reason
    copper = config['copper']
    bag = current['module']['copper']['bag']
    description = row['description']
    random_type = '附着随机品相' in description
    types = {key for key, spec in copper['copperGildTypeData'].items()
             if random_type or '附着品相：' + spec['gildName'] + '（' in description}
    if not types or row['nextSceneId'] not in detail['choiceScenes'] or row['displayData']['costHintType'] != 'NONE':
        raise ValueError('未识别的批量镀金配置')
    targets = {}
    for coin_id, spec in copper['copperData'].items():
        if spec['gildTypeId'] in types and coin_id not in copper.get('changeCopperMap', {}):
            targets.setdefault(spec['groupId'], []).append(coin_id)
    changes = []
    for entry in bag.values():
        old = entry['id']
        source = copper['copperData'].get(old)
        if not source:
            raise ValueError('钱盒中存在未知通宝')
        options = targets.get(source['groupId'], [])
        if not options:
            continue
        target = rng.choice(options) if random_type else options[0]
        if target == old:
            continue
        reason = capability_reason(detail, config, target)
        if reason:
            raise ValueError(reason)
        base = list(_buffs(detail, config, old))
        changes.append((entry, target, [buff for buff in _buffs(detail, config, target) if buff not in base]))
    for entry in bag.values():
        entry['isDrawn'] = False
    for entry, target, buffs in changes:
        entry.update(id=target, ts=now)
        _run_scalar_buffs(current, detail, buffs, 'GAIN', private=private)


def select_gild(current, detail, config, private, choice, *, now, rng):
    queue = current['player']['pending']
    scene = queue[0]['content']['scene']
    if not scene['id'].startswith('scene_ro5_gild') or choice == 'choice_leave':
        return False
    if scene['id'].startswith('scene_ro5_gild8_'):
        from .roguebattle import _scene_content
        row = detail['choices'][choice]
        if choice == 'choice_ro5_gild8_5':
            return False
        if choice == 'choice_ro5_gild8_4':
            slot, branch = rng.choice(((1, 3), (6, 5), (7, 6), (8, 7), (9, 8), (10, 9), (11, 10)))
            scene_id = f'scene_ro5_gild8_{branch}'
            choices = [f'choice_ro5_gild8_{slot}', 'choice_ro5_gild8_2', 'choice_ro5_gild8_3']
            if scene_id not in detail['choiceScenes'] or any(key not in detail['choices'] for key in choices):
                raise ValueError('批量镀金分支缺少配置')
            queue[0]['content'] = _scene_content(scene_id, choices, detail)
        elif row['type'] == 'GILD_COPPER_ALL':
            _gild_all(current, detail, config, private, row, now, rng)
            queue[0]['content'] = _scene_exit(detail, choice)
        elif choice == 'choice_ro5_gild8_3':
            queue[0]['content'] = _scene_exit(detail, choice)
        else:
            raise ValueError('无效的批量镀金选项')
        return True
    offer = _gild_offer(detail, config, choice)
    if not offer:
        if detail['choices'][choice].get('description') != '离开':
            raise ValueError('该镀金选项未开放')
        queue[0]['content'] = _scene_exit(detail, choice)
    else:
        private['gildNextScene'] = detail['choices'][choice]['nextSceneId']
        queue.insert(0, {'type': 'GILD_COPPER', 'content': {'gildCopper': offer}})
    return True


def _scene_exit(detail, choice):
    from .roguebattle import _scene_content
    return _scene_content(detail['choices'][choice]['nextSceneId'], ['choice_leave'], detail)


def gild_copper(current, detail, config, body, *, now=0, private=None):
    if current.get('game', {}).get('theme') != 'rogue_5':
        raise ValueError('通宝镀金仅适用于界园主题')
    queue = current['player']['pending']
    if not queue or queue[0].get('type') != 'GILD_COPPER':
        raise ValueError('当前没有待处理的通宝镀金流程')
    if type(body.get('leave', False)) is not bool:
        raise ValueError('镀金离开标记无效')
    next_scene = private.pop('gildNextScene', None) if private is not None else None
    if body.get('leave'):
        queue.pop(0)
        current['player']['state'] = 'PENDING' if queue else 'WAIT_MOVE'
        return {}
    gild_info = (queue[0].get('content') or {}).get('gildCopper') or {}
    gild_type = gild_info.get('type')
    cost = max(0, int(gild_info.get('cost') or 0))
    price_id = gild_info.get('priceId') or 'rogue_5_gold'
    choice = body.get('choice')
    bag = ((current.get('module') or {}).get('copper') or {}).get('bag')
    if not isinstance(bag, dict) or not isinstance(choice, str) or choice not in bag:
        raise ValueError('指定的通宝不存在于钱盒中')

    copper_data = ((config or {}).get('copper') or {}).get('copperData') or {}
    cur_id = bag[choice].get('id')
    cur_def = copper_data.get(cur_id)
    if not isinstance(cur_def, dict):
        raise ValueError('当前通宝缺少配置定义')
    group_id = cur_def.get('groupId')
    target_id = next(
        (cid for cid, row in copper_data.items()
         if row.get('groupId') == group_id and row.get('gildTypeId') == gild_type),
        None)
    if not target_id or target_id == cur_id:
        raise ValueError('该通宝没有对应的镀金目标形态')

    from .roguecopper import capability_reason, _buffs, _run_scalar_buffs
    reason = capability_reason(detail, config, target_id)
    if reason:
        raise ValueError(reason)

    if cost > 0:
        if price_id == 'rogue_5_gold':
            if current['player']['property']['gold'] < cost:
                raise ValueError('源石锭不足，无法镀金')
            current['player']['property']['gold'] -= cost
        else:
            cons = current.setdefault('inventory', {}).setdefault('consumable', {})
            if int(cons.get(price_id) or 0) < cost:
                raise ValueError('对应货币不足，无法镀金')
            cons[price_id] = int(cons.get(price_id) or 0) - cost

    bag[choice]['id'] = target_id
    bag[choice]['ts'] = now

    base_buffs = list(_buffs(detail, config, cur_id))
    added = [buff for buff in _buffs(detail, config, target_id) if buff not in base_buffs]
    _run_scalar_buffs(current, detail, added, 'GAIN', private=private)
    if next_scene:
        if len(queue) < 2 or queue[1].get('type') != 'SCENE':
            raise ValueError('镀金事件缺少后续场景')
        content = gild_scene(current, detail, config, next_scene)
        if not content or next_scene not in detail['choiceScenes']:
            raise ValueError('镀金后续场景缺少配置')
        queue[1]['content'] = content

    queue.pop(0)
    current['player']['state'] = 'PENDING' if queue else 'WAIT_MOVE'
    return {}


# ---------------------------------------------------------------------------
# Wrath (岁时)
# ---------------------------------------------------------------------------

def activate_wrath_on_zone(current, config, zone, *, rng=None):
    if current.get('game', {}).get('theme') != 'rogue_5' or current['game'].get('mode') != 'NORMAL':
        return None
    wrath_mod = (current.get('module') or {}).get('wrath')
    if not isinstance(wrath_mod, dict):
        return None
    grade = int(current['game'].get('modeGrade') or 0)
    if zone < 2 and grade < 9:
        return None
    tier = 'c' if grade >= 12 else 'b' if grade >= 6 else 'a'
    wdata = ((config or {}).get('wrath') or {}).get('wrathData') or {}
    held = set(wrath_mod.get('wraths') or ())
    held_groups = {wdata[w].get('groupId') for w in held if w in wdata}
    hidden = (((config or {}).get('wrath') or {}).get('moduleConsts') or {}).get('hiddenWrathType')
    candidates = sorted(
        wid for wid, row in wdata.items()
        if not row.get('isPacified')
        and row.get('groupId') not in held_groups
        and row.get('groupId') != hidden
        and (wid.endswith(f'_{tier}') or f'_{tier}_' in wid))
    if not candidates:
        return None
    picked = (rng or random.SystemRandom()).choice(candidates)
    wraths = wrath_mod.setdefault('wraths', [])
    wraths.append(picked)
    wrath_mod['newWrath'] = len(wraths) - 1
    return picked


def shop_price(current, price):
    if current.get('game', {}).get('theme') != 'rogue_5' or price <= 0:
        return price
    wraths = ((current.get('module') or {}).get('wrath') or {}).get('wraths') or ()
    for wid in wraths:
        if wid.startswith('rogue_5_wrath_3_') and not wid.endswith('_d'):
            mult = 1.5 if '_c' in wid else 1.35 if '_b' in wid else 1.25
            return math.ceil(price * mult)
    return price


def battle_buffs(current):
    if current.get('game', {}).get('theme') != 'rogue_5':
        return []
    wraths = ((current.get('module') or {}).get('wrath') or {}).get('wraths') or ()
    result = []
    for wid in wraths:
        if wid.endswith('_d'):
            # Pacified positive wrath grants a light ally boost.
            result.append(_buff('char_attribute_mul', atk=0.1))
            continue
        if wid.startswith('rogue_5_wrath_2_'):
            val = 4 if '_c' in wid else 3 if '_b' in wid else 2
            result.append(_buff('char_attribute_add', cost=val))
        elif wid.startswith('rogue_5_wrath_5_'):
            val = 0.25 if '_c' in wid else 0.15 if '_b' in wid else 0.1
            result.append(_buff('enemy_attribute_mul', atk=val))
        elif wid.startswith('rogue_5_wrath_6_'):
            val = 0.25 if '_c' in wid else 0.15 if '_b' in wid else 0.1
            result.append(_buff('enemy_attribute_mul', max_hp=val))
    return result


# ---------------------------------------------------------------------------
# Sky (岁兽残识奇境): SPECIAL_ZONE (1048576) & /rlv2/specialZone/leave
# ---------------------------------------------------------------------------

def _sky_ap_bonus(current, detail):
    bonus = 0
    for owned in (current.get('inventory', {}).get('relic') or {}).values():
        if not isinstance(owned, dict) or owned.get('used'):
            continue
        for buff in (detail.get('relics', {}).get(owned.get('id')) or {}).get('buffs') or []:
            if buff.get('key') in ('secret_into_reward', 'secret_into_reward_once'):
                bb = {r['key']: r.get('valueStr') if r.get('valueStr') is not None else r.get('value')
                      for r in buff.get('blackboard') or []}
                if bb.get('zone_from') not in (None, 'zone_' + str(current['player']['cursor']['zone'])):
                    continue
                if bb.get('id') == 'rogue_5_sky_ap' and isinstance(bb.get('count'), (int, float)):
                    bonus += int(bb['count'])
    return bonus


def in_sky_zone(current, private):
    if current.get('game', {}).get('theme') != 'rogue_5':
        return False
    sky_meta = (private or {}).get('skyReturn')
    return isinstance(sky_meta, dict) and current['player']['cursor']['zone'] == sky_meta.get('skyZoneIndex')


def enter_sky_zone(current, detail, private, *, rng=None, base_ap=4):
    """Enter a Jieyuan sky special zone (zone_sky_1 or zone_sky_2) from SPECIAL_ZONE (1048576)."""
    if current.get('game', {}).get('theme') != 'rogue_5':
        return False
    generator = rng or random.SystemRandom()
    origin = deepcopy(current['player']['cursor'])
    host_zone = int(origin['zone'])
    from .rogueending45 import _progress, _state as ending_state
    # The same plane survives visits from different main floors. Keep older
    # saves on their existing plane until their current visit ends.
    sky_zone_id = 'zone_sky_1'
    sky_mod = current['module'].get('sky') or {'zones': {}}
    current['module']['sky'] = sky_mod
    layouts = private.setdefault('zoneLayouts', {})
    key = next((k for k, layout in layouts.items()
                if layout.get('version') == 'jieyuan_sky_v2' and k in sky_mod['zones']), None)
    if key is None:
        sky_idx = 2000 + host_zone
        while str(sky_idx) in current['map']['zones']:
            sky_idx += 100
        key = str(sky_idx)
        roles = ending_state(private).setdefault('nodes', {})
        special = {}
        if _progress(private, 'rogue_5'):
            special[(3, 1)] = (256, 'market')
        if _progress(private, 'rogue_5', 1):
            special[(3, 0)] = (2048, 'butterfly')
        if _progress(private, 'rogue_5', 2):
            special[(5, 2)] = (4, 'chess')
        stages = sorted(stage for stage in detail['stages']
                        if stage.startswith('ro5_sv_') and stage[7:].isdigit())
        # Offline layout: central 5x5 plus three treasure cells on each side.
        cells = {(x, y) for x in range(7) for y in range(5)
                 if 0 < x < 6 or 0 < y < 4}
        map_nodes, sky_nodes = {}, {}
        for x, y in sorted(cells):
            idx = str(100 * x + y)
            distance = abs(x - 3) + abs(y - 2)
            if not distance:
                kind = 1
            elif (x, y) in special:
                kind, role = special[x, y]
                roles[f'{key}/{idx}'] = role
            elif (x, y) in ((1, 2), (4, 3)):
                kind = 32
            elif x in (0, 6) or (x, y) == (2, 2):
                kind = 16
            elif (x, y) == (4, 2):
                kind = 2
            else:
                kind = generator.choice((2, 2, 8, 16))
            node = {'pos': {'x': x, 'y': y}, 'type': {1: 16, 2: 1, 16: 512, 32: 4096}.get(kind, 32),
                    'refresh': {'count': 0, 'cost': 0},
                    'next': [{'x': a, 'y': b} for a, b in ((x+1, y), (x, y+1)) if (a, b) in cells]}
            if kind == 2:
                node['stage'] = generator.choice(stages)
            map_nodes[idx] = node
            sky_nodes[idx] = {
                'state': 2 if not distance else int(distance == 1), 'type': kind,
                'sceneSubType': 0, 'battleProgress': [] if kind == 2 else None,
                'shopIsEmpty': False, 'shopGoodIds': [], 'shopRefreshShow': kind == 32,
                'shopRefreshCnt': 4 if kind == 32 else 0, 'shopRefreshCost': int(kind == 32)}
        current['map']['zones'][key] = {
            'id': sky_zone_id, 'zoneType': 1, 'nodes': map_nodes, 'variation': []}
        sky_mod['zones'][key] = {'id': sky_zone_id, 'nodes': sky_nodes,
                                 'mapExPad': {'left': 0, 'right': 0}}
        layouts[key] = {'version': 'jieyuan_sky_v2', 'entrance': '302'}
        private.setdefault('cleared', {})[key] = ['302']
    sky_idx = int(key)
    sky_mod['zones'][key]['ap'] = (base_ap + _sky_ap_bonus(current, detail)
                                   + private.get('copperRun', {}).pop('nextSkyAp', 0))
    private['skyReturn'] = {'origin': origin, 'skyZoneIndex': sky_idx, 'zoneId': sky_zone_id}
    from .roguereliceffects import advance
    advance(current, detail, 'layer_teleport_in')
    current['player']['cursor'] = {'zone': sky_idx, 'position': {'x': 3, 'y': 2}}
    current['player']['state'] = 'WAIT_MOVE'
    return True


def leave_sky_zone(current, private, *, automatic=False):
    if not in_sky_zone(current, private):
        raise ValueError('当前不在岁兽残识奇境中')
    if not automatic and (current['player'].get('pending') or current['player'].get('state') != 'WAIT_MOVE'
                          or private.get('battle') or private.get('preparedNode')):
        raise ValueError('请先完成当前奇境节点')
    meta = private.pop('skyReturn')
    current['module']['sky']['zones'][str(meta['skyZoneIndex'])]['ap'] = 0
    origin = deepcopy(meta['origin'])
    host_zone = str(origin['zone'])
    pos = origin.get('position')
    if isinstance(pos, dict):
        okey = str(pos['x'] * 100 + pos['y'])
        cleared = private.setdefault('cleared', {}).setdefault(host_zone, [])
        if okey not in cleared:
            cleared.append(okey)
    current['player']['cursor'] = origin
    current['player']['state'] = 'PENDING' if current['player']['pending'] else 'WAIT_MOVE'
    return {}


def spend_sky_step(current, private):
    zone = current['module']['sky']['zones'][str(current['player']['cursor']['zone'])]
    zone['ap'] = max(0, zone['ap'] - 1)
    if not zone['ap']:
        leave_sky_zone(current, private, automatic=True)


def on_sky_node_complete(current, detail, config, private, key, *, now=0, rng=None):
    """Spend sky AP, unlock neighbors, award band_28 completion bonuses, and auto-return at 0 AP."""
    if not in_sky_zone(current, private):
        return False
    zkey = str(current['player']['cursor']['zone'])
    sky_zone = (((current.get('module') or {}).get('sky') or {}).get('zones') or {}).get(zkey)
    if not isinstance(sky_zone, dict):
        return False
    sky_nodes = sky_zone.get('nodes') or {}
    snode = sky_nodes[key]
    if snode['type'] not in (32, 64, 128, 256):
        snode['state'] = 2
    map_node = current['map']['zones'][zkey]['nodes'][key]
    if private['zoneLayouts'][zkey].get('version') == 'jieyuan_sky_v2':
        x, y = map_node['pos']['x'], map_node['pos']['y']
        adjacent = [str(a * 100 + b) for a, b in ((x+1, y), (x-1, y), (x, y+1), (x, y-1))]
    else:
        adjacent = [str(p['x'] * 100 + p['y']) for p in map_node.get('next') or []]
    for nkey in adjacent:
        if nkey in sky_nodes and sky_nodes[nkey]['state'] == 0:
            sky_nodes[nkey]['state'] = 1

    # band_28 (天师府满阶): reward on finishing all nodes of a sky category.
    owned = {r.get('id') for r in (current.get('inventory', {}).get('relic') or {}).values()
             if isinstance(r, dict) and not r.get('used')}
    if 'rogue_5_band_28' in owned:
        claimed = private.setdefault('skyBand28Claimed', [])
        checks = (
            ('treasure', {16}, 2),
            ('battle', {2, 512}, 3),
            ('trial', {4}, 2),
        )
        from .roguerewards import relic_pool, unlocked_relic_ids
        from .rogueengine import add_relic
        generator = rng or random.SystemRandom()
        for label, type_set, grant_cnt in checks:
            tag = f'{zkey}:{label}'
            if tag in claimed:
                continue
            matching = [n for n in sky_nodes.values() if n.get('type') in type_set]
            if matching and all(n.get('state') == 2 for n in matching):
                claimed.append(tag)
                for _ in range(grant_cnt):
                    pool = relic_pool(current, detail, unlocked_ids=unlocked_relic_ids(private))
                    if pool:
                        add_relic(current, detail, generator.choice(pool), now, module_config=config, rng=generator)

    spend_sky_step(current, private)
    return True
