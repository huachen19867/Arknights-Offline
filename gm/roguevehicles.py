"""Tree-sea MOVE scrap selection, direct movement, and finite-use receipts.

Native request/state fields are from the public 2.7.81 dump. Movement ranges,
counts, AP costs and target masks are read from the current topic's scrap
module. Plans are server-private values; never serialize them as player data.
The caller owns route/cursor updates, event opening, and account transactions.
"""
from copy import deepcopy

from .rogue6nodes import _config, _inventory, scrap_kind


# Exact Torappu.RoguelikeEventType values, public dump lines 99768..99805.
_NODE_MASKS = {
    'NONE': 0, 'BATTLE_NORMAL': 1, 'BATTLE_ELITE': 2, 'BATTLE_BOSS': 4,
    'SHOP': 8, 'REST': 16, 'INCIDENT': 32, 'TREASURE': 64,
    'ENTERTAINMENT': 128, 'UNKNOWN': 256, 'WISH': 512, 'SACRIFICE': 1024,
    'EXPEDITION': 2048, 'BATTLE_SHOP': 4096, 'PORTAL': 8192,
    'MISSION': 16384, 'STORY': 32768, 'STORY_HIDDEN': 65536,
    'ALCHEMY': 131072, 'DUEL': 262144, 'STASHED_RECRUIT': 524288,
    'SPECIAL_ZONE': 1048576, 'SCRAP_SHOP': 2097152, 'DOOR': 4194304,
    'FINAL': 8388608, 'EVACUATE': 16777216, 'EMPLOY': 33554432,
    'LIGHT': 67108864, 'BATTLE_SAVAGE': 134217728, 'EMPTY': 268435456,
    'BATTLES': 134217735, 'CHOICES': 27127536,
    'EVENTS': 402521848, 'ALL': 536739583,
}


def _mask(value):
    if type(value) is int and value >= 0:
        return value
    if isinstance(value, str) and value in _NODE_MASKS:
        return _NODE_MASKS[value]
    raise ValueError('加工品目标节点类型缺少原生枚举定义')


def _ready(current):
    scrap, inventory = _inventory(current)
    player = current.get('player') or {}
    if player.get('state') != 'WAIT_MOVE' or player.get('pending'):
        raise ValueError('请先完成当前事件再切换或使用加工品')
    grid = (current.get('module') or {}).get('gridZone')
    if not isinstance(grid, dict) or type(grid.get('stepRemain')) is not int:
        raise ValueError('黑流树海行动力未初始化')
    return scrap, inventory, grid


def _move_definition(detail, config, item):
    item_id = item.get('id')
    if scrap_kind(detail, config, item_id) != 'MOVE':
        raise ValueError('该零件不是加工品，不能装载移动')
    definition = (_config(config).get('moveScrapData') or {}).get(item_id)
    if (not isinstance(definition, dict)
            or type(definition.get('count')) is not int or definition['count'] <= 0
            or type(definition.get('step')) is not int or definition['step'] < 0
            or type(item.get('useCnt')) is not int or item['useCnt'] < 0):
        raise ValueError('加工品次数或行动力定义无效')
    if item['useCnt'] == 0:
        raise ValueError('加工品使用次数已耗尽')
    if item['useCnt'] > definition['count']:
        raise ValueError('加工品剩余次数超出定义')
    return definition


def _relic_buffs(current, detail, key):
    return [buff for owned in (current.get('inventory', {}).get('relic') or {}).values()
            if isinstance(owned, dict) and not owned.get('used')
            for buff in (detail.get('relics', {}).get(owned.get('id')) or {}).get('buffs', [])
            if buff.get('key') == key]


def _step_cost(current, detail, item, definition):
    if item['useCnt'] == 1:
        for buff in _relic_buffs(current, detail, 'vehicle_move_no_ap_cost'):
            if any(b.get('key') == 'cond' and b.get('valueStr') == 'LAST_CHANCE'
                   for b in buff.get('blackboard', [])):
                return 0
    return definition['step']


def change_vehicle(current, detail, module_config, body):
    """Apply native scrapInstId/toWalk selection, without spending AP or uses.

    The same request is idempotent. A GOODS/PASSIVE/missing/exhausted instance
    fails before changing the selected vehicle. The exact native URI is
    /rlv2/scrap/changeVehicle (confirmed in current PC metadata).
    """
    scrap, inventory, _ = _ready(current)
    if not isinstance(body, dict):
        raise ValueError('切换移动方式请求无效')
    # Native Boolean defaults to false. The client's default-value omission
    # may send only scrapInstId; requiring an explicit false caused HTTP400.
    to_walk = body.get('toWalk', False)
    if type(to_walk) is int and to_walk in (0, 1):
        to_walk = bool(to_walk)
    if type(to_walk) is not bool:
        raise ValueError('切换移动方式请求无效')
    if to_walk:
        selected = {'instId': '', 'isWalk': True}
    else:
        inst_id = body.get('scrapInstId')
        if not isinstance(inst_id, str) or inst_id not in inventory:
            raise ValueError('所选加工品实例不存在')
        _move_definition(detail, module_config, inventory[inst_id])
        selected = {'instId': inst_id, 'isWalk': False}
    changed = selected != scrap.get('activeVehicle')
    scrap['activeVehicle'] = selected
    return changed


def _context(current):
    cursor = current['player']['cursor']
    zone = (current.get('map', {}).get('zones') or {}).get(str(cursor['zone']))
    if not isinstance(zone, dict) or not isinstance(zone.get('nodes'), dict):
        raise ValueError('当前区域地图未初始化')
    origin = cursor.get('position')
    if (not isinstance(origin, dict)
            or any(type(origin.get(axis)) is not int for axis in ('x', 'y'))):
        raise ValueError('当前网格位置无效')
    return cursor, zone, origin


def _native_nodes(current, zone):
    return ((current['module']['gridZone'].get('zones') or {}).get(
        zone.get('id'), {}) or {}).get('nodes') or {}


def _eligible(origin, node, native, definition, config):
    position = node.get('pos')
    if (not isinstance(position, dict)
            or any(type(position.get(axis)) is not int for axis in ('x', 'y'))
            or position == origin or native.get('show') is False):
        return False
    target_type = _mask(node.get('type'))
    # A resident is a battle overlay on the base grid node. Match the same
    # stage precedence as roguebattle._battle_stage: an explicit stage wins,
    # otherwise a recognized savage overlay determines the actual encounter.
    if node.get('stage') is None:
        from .rogue6roaming import STAGE_REWARDS
        savage = (native.get('content') or {}).get('savage')
        if isinstance(savage, dict) and savage.get('stageId') in STAGE_REWARDS:
            target_type = _NODE_MASKS['BATTLE_SAVAGE']
    masks = definition.get('node')
    if not isinstance(masks, list) or not masks:
        raise ValueError('加工品缺少目标节点定义')
    if not any(target_type & _mask(value) for value in masks):
        return False
    # EVENTS includes BATTLE_SAVAGE in the native union. A real resident battle
    # is still a battle: nonbattle-only teleports must not start one by accident.
    if (set(masks) <= {'EVENTS', 'EMPTY'}
            and target_type & _NODE_MASKS['BATTLES']):
        return False
    dx, dy = position['x'] - origin['x'], position['y'] - origin['y']
    range_type = definition.get('rangeType')
    if range_type == 'FULL_MAP':
        return True
    if range_type == 'FULL_ROW_COL':
        return dx == 0 or dy == 0
    if range_type != 'RANGE':
        raise ValueError('加工品移动范围类型缺少原生定义')
    range_data = (_config(config).get('moveScrapRangeData') or {}).get(
        definition.get('range'))
    if not isinstance(range_data, dict) or not isinstance(range_data.get('grids'), list):
        raise ValueError('加工品移动范围缺少当前表定义')
    # Every current MOVE range is symmetric in row/col, so no guessed rotation
    # or display-coordinate handedness is required here.
    return any(cell.get('col') == dx and cell.get('row') == dy
               for cell in range_data['grids'])


def move_candidates(current, detail, module_config):
    """Return eligible direct destination indices for the selected MOVE scrap.

    Completed destinations remain legal (the caller suppresses one-off rewards).
    Hidden native nodes are excluded. No connectivity or completed-intermediate
    rule is applied: that restriction belongs only to walking.
    """
    scrap, inventory, _ = _ready(current)
    active = scrap.get('activeVehicle') or {}
    if active.get('isWalk', True):
        return []
    inst_id = active.get('instId')
    if inst_id not in inventory:
        raise ValueError('当前装载的加工品已经不存在，请切换为徒步')
    definition = _move_definition(detail, module_config, inventory[inst_id])
    _, zone, origin = _context(current)
    native = _native_nodes(current, zone)
    return [key for key, node in sorted(zone['nodes'].items())
            if _eligible(origin, node, native.get(key) or {}, definition, module_config)]


def plan_move(current, detail, module_config, position=None, *, rng=None):
    """Read-only direct-jump plan; return None when walking is selected.

    Normal vehicles require a real destination position. M07 ignores a clicked
    destination and chooses from actual nonbattle candidates using caller RNG;
    its official server weighting/push animation is unpublished, so uniform
    choice is an explicit offline compatibility rule. No cursor is moved here.
    """
    if (current.get('game') or {}).get('theme') != 'rogue_6':
        return None
    scrap, inventory, grid = _ready(current)
    active = scrap.get('activeVehicle') or {}
    if active.get('isWalk', True):
        return None
    inst_id = active.get('instId')
    if inst_id not in inventory:
        raise ValueError('当前装载的加工品已经不存在，请切换为徒步')
    item = inventory[inst_id]
    definition = _move_definition(detail, module_config, item)
    cost = _step_cost(current, detail, item, definition)
    if grid['stepRemain'] < cost:
        raise ValueError('行动力不足以使用当前加工品')
    cursor, zone, origin = _context(current)
    candidates = move_candidates(current, detail, module_config)
    if definition.get('isRandomMove'):
        if rng is None or not hasattr(rng, 'choice'):
            raise ValueError('随机加工品移动需要服务端随机源')
        if not candidates:
            raise ValueError('当前区域没有该加工品可到达的节点')
        key = rng.choice(candidates)
    else:
        if (not isinstance(position, dict)
                or any(type(position.get(axis)) is not int for axis in ('x', 'y'))):
            raise ValueError('加工品目标网格位置无效')
        key = next((key for key in candidates if zone['nodes'][key]['pos'] == position), None)
        if key is None:
            raise ValueError('该节点不在当前加工品的移动范围内')
    node = zone['nodes'][key]
    return {'zone': cursor['zone'], 'origin': deepcopy(origin),
            'key': key, 'position': deepcopy(node['pos']),
            'instId': inst_id, 'itemId': item['id'], 'useCnt': item['useCnt'],
            'stepCost': cost, 'targetType': node['type'],
            'nodeChangeType': _mask(definition.get('nodeChangeTargetType', 'NONE'))}


def consume_move(current, detail, module_config, plan):
    """Consume one server-created plan before moving cursor/opening a node.

    Reject stale/replayed plans before mutation. Deduct AP, update useCnt,
    destroy exhausted scrap and reset native walk selection. M09 hope+2,
    M10 gold+4 and M12 AP+3 follow the current item descriptions. M16 changes
    actual map type and clears the native preview; caller must invalidate any
    private event/cleared cache for this node and open the converted shop.
    Returns destroyed IDs and conversion info for transaction/cache integration.
    """
    if not isinstance(plan, dict):
        raise ValueError('加工品移动计划无效')
    scrap, inventory, grid = _ready(current)
    cursor, zone, origin = _context(current)
    inst_id = plan.get('instId')
    item = inventory.get(inst_id)
    active = scrap.get('activeVehicle') or {}
    if (not item or active.get('isWalk', True) or active.get('instId') != inst_id
            or cursor['zone'] != plan.get('zone') or origin != plan.get('origin')
            or item.get('id') != plan.get('itemId') or item.get('useCnt') != plan.get('useCnt')):
        raise ValueError('加工品或当前位置已改变，未重复消耗')
    definition = _move_definition(detail, module_config, item)
    node = zone['nodes'].get(plan.get('key'))
    native = _native_nodes(current, zone)
    change_type = _mask(definition.get('nodeChangeTargetType', 'NONE'))
    cost = _step_cost(current, detail, item, definition)
    if (not node or node.get('type') != plan.get('targetType')
            or node.get('pos') != plan.get('position')
            or plan.get('stepCost') != cost
            or plan.get('nodeChangeType') != change_type
            or not _eligible(origin, node, native.get(plan['key']) or {}, definition, module_config)):
        raise ValueError('加工品目标或定义已改变，未消耗零件')
    if grid['stepRemain'] < cost:
        raise ValueError('行动力不足以使用当前加工品')
    prop = current['player']['property']
    prop_key, reward = {'rogue_6_scrap_M_09': ('population', 2),
                        'rogue_6_scrap_M_10': ('gold', 4)}.get(item['id'], (None, 0))
    target_prop = prop.get(prop_key)
    if prop_key == 'population':
        target_prop = target_prop.get('max') if isinstance(target_prop, dict) else None
    if prop_key and type(target_prop) is not int:
        raise ValueError('加工品奖励对应的资源字段无效')
    # All validation precedes mutation. No caller-supplied prices/counts/targets
    # survive the definition/receipt checks above.
    grid['stepRemain'] -= cost
    if item['id'] == 'rogue_6_scrap_M_12':
        grid['stepRemain'] += 3
    grid['needConfirmStepZero'] = grid['stepRemain'] == 0
    if prop_key == 'population':
        prop['population']['max'] += reward
    elif prop_key:
        prop[prop_key] += reward
    item['useCnt'] -= 1
    destroyed = []
    forced_break = any(any(b.get('key') == 'scrap_type' and b.get('valueStr') == 'MOVE'
                          for b in buff.get('blackboard', []))
                       for buff in _relic_buffs(current, detail, 'scrap_broken_on_use'))
    if item['useCnt'] == 0 or forced_break:
        destroyed.append(inst_id)
        del inventory[inst_id]
        scrap['activeVehicle'] = {'instId': '', 'isWalk': True}
    converted = None
    if change_type:
        converted = {'key': plan['key'], 'previousType': node['type'], 'type': change_type}
        node['type'] = change_type
        node.pop('stage', None)
        if plan['key'] in native:
            native[plan['key']]['content'] = {'savage': None, 'shop': None}
            native[plan['key']]['state'] = 0
    return {'destroyed': destroyed, 'converted': converted,
            'stepCost': cost, 'itemId': item['id']}


def on_zone_change(current, detail, module_config, *, special_transition=False):
    """Destroy the two explicitly nonportable MOVE scraps at normal zone entry.

    PRTS explicitly exempts entering/leaving special zones. Call once at the
    actual transition; no other temporary-layer retention rule is inferred.
    """
    scrap, inventory = _inventory(current)
    if special_transition:
        return []
    destroyed = []
    for inst_id, item in list(inventory.items()):
        if item.get('id') in ('rogue_6_scrap_M_04', 'rogue_6_scrap_M_07'):
            _move_definition(detail, module_config, item)
            destroyed.append(inst_id)
    for inst_id in destroyed:
        del inventory[inst_id]
        if (scrap.get('activeVehicle') or {}).get('instId') == inst_id:
            scrap['activeVehicle'] = {'instId': '', 'isWalk': True}
    return destroyed


def normalize_inventory(current, module_config, private):
    """Migrate old used counters once, then discard exhausted MOVE objects.

    The old implementation always granted zero, incremented on use and removed
    at its cap. Therefore remaining=cap-oldUsed recovers genuine unused uses;
    a version marker prevents a second conversion or refilling worn vehicles.
    Unknown/malformed objects are retained for diagnosis, never guessed away.
    """
    if (current.get('game') or {}).get('theme') != 'rogue_6':
        return []
    scrap, inventory = _inventory(current)
    definitions = _config(module_config).get('moveScrapData') or {}
    legacy = private.get('scrapUseCountVersion', 1) < 2
    removed = []
    for inst, item in list(inventory.items()):
        definition = definitions.get(item.get('id'))
        count = (definition or {}).get('count')
        value = item.get('useCnt')
        if type(count) is not int or count <= 0 or type(value) is not int or value < 0:
            continue
        remaining = max(0, count - value) if legacy else value
        if remaining == 0:
            del inventory[inst]
            removed.append(inst)
        else:
            item['useCnt'] = remaining
    if (scrap.get('activeVehicle') or {}).get('instId') in removed:
        scrap['activeVehicle'] = {'instId': '', 'isWalk': True}
    if removed:
        shops = list((private.get('shops') or {}).values())
        for pending in (current.get('player') or {}).get('pending', []):
            if pending.get('type') in ('SHOP', 'BATTLE_SHOP'):
                content = pending.get('content') or {}
                shops.extend(content.get(field) for field in ('shop', 'battleShop')
                             if isinstance(content.get(field), dict))
        for shop in shops:
            if 'recycleGoods' in shop:
                shop['recycleGoods'] = [q for q in shop['recycleGoods']
                                        if q.get('index') not in removed]
                shop['recycleCount'] = sum(1 for q in shop['recycleGoods'] if q.get('count', 0) > 0)
    private['scrapUseCountVersion'] = 2
    return removed
