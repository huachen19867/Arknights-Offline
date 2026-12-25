"""Playable offline battle-route maps for six roguelike themes.

Map/node and pending-event shapes reuse OpenDoctoratePy and the public 2.7.81
client fields. Stages are always taken from the selected theme's current table.
This is a documented battle-route compatibility mode, not the official map/event
generator. No database/network IO; only current expedition/private state change.
"""
from copy import deepcopy
import hashlib
import json
import os
import random
import re

from .equipmissions import decrypt_data
from . import roguephantom

PATHS = {'/rlv2/' + name for name in (
    'finishEvent', 'moveTo', 'stepMoveTo', 'moveAndBattleStart', 'battleFinish',
    'chooseBattleReward', 'finishBattleReward', 'shopBattleStart',
    # 商店场景：走进商店节点后客户端会弹「买 / 离开」，这两个是它的回调。
    'buyGoods', 'leaveShop', 'shopAction', 'refreshShop', 'scrap/loseScrap',
    'scrap/changeVehicle', 'scrap/identify',
    'gridZone/emptyStep', 'gridZone/readStepZero',
    # 事件场景：不期而遇的选项回调。
    'selectChoice', 'sacrificeChoice', 'expeditionChoice', 'useTotem',
    'loseFragment', 'rerollNode', 'diceChoice',
    'confirmPredict', 'chooseInitialExploreTool',
    'useInspiration', 'setTroopCarry', 'upgradeNode', 'alchemy', 'alchemyReward',
    'copper/gild', 'specialZone/leave',
    'game/confirmExpeditonReturn')}
from .roguecopper import PATHS as COPPER_PATHS
PATHS |= COPPER_PATHS

# 黑流树海（网格探索）用的是一套带 gridZone 前缀的路径，
# 语义和普通地图的移动完全一致，这里做别名归一。
PATH_ALIASES = {
    '/rlv2/gridZone/moveTo': '/rlv2/moveTo',
    '/rlv2/gridZone/moveAndBattleStart': '/rlv2/moveAndBattleStart',
    '/rlv2/gridZone/stepMoveTo': '/rlv2/stepMoveTo',
}
PATHS |= set(PATH_ALIASES)


_EVENT_CHOICES_CACHE = None


def _event_choices():
    """加载事件机制数据（取自开源项目 OpenDoctoratePy 的 event_choices.json）。

    只作前两主题手工规则源。第三至五主题空规则由 rogueincidents 的
    V080 菜单和效果替代，黑流树海走独立的 rogue6events。
    """
    global _EVENT_CHOICES_CACHE
    if _EVENT_CHOICES_CACHE is None:
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            'rlv2', 'data', 'event_choices.json')
        try:
            with open(path, encoding='utf-8') as fh:
                _EVENT_CHOICES_CACHE = json.load(fh)
        except (OSError, ValueError):
            _EVENT_CHOICES_CACHE = {}
    return _EVENT_CHOICES_CACHE


def _event_scenes(theme):
    from . import rogueincidents
    if theme in rogueincidents.ENTRIES:
        return rogueincidents.menus(theme)
    if theme == 'rogue_6':
        from .rogue6events import incident_entries
        return incident_entries()
    entries = _event_choices()[theme]['enter']
    allowed = {
        'rogue_1': 'hp gold population recruit1 recruit2 up1 up2 trade1 trade2 trade3 exchange 1 2 3 4 5 6 bat1 bat2 bat3 bat4 t1 t2 t3 t4 blood1 blood2 bottle1 bottle2 bottle3 bottle4',
        'rogue_2': 'dice grace recruit1 recruit2 up1 up2 trade3 2 trade2 4 1 5 6 blood1 blood2 trade1 hp exchange hp2 key dice2 suit trade4 7 8 9 10 11 king liar1 liar2 san1 bat1 bat2 t1 t2 t3 t4 t5',
    }
    prefix = 'scene_' if theme == 'rogue_1' else 'scene_ro2_'
    return {sid: entries[sid] for name in allowed[theme].split()
            if entries.get(sid := prefix + name + '_enter')}


def _grant_event_item(current, detail, theme, item_id, now, extra, rng, *, unlocked_ids=()):
    """结算事件「获得」项。数据里的 id 有精确值，也有 `xxx_` 这种前缀。"""
    from .rogueengine import add_relic, add_ticket
    tickets = detail['recruitTickets']
    from .roguetickets import ticket_definition, grant_ticket
    if ticket_definition(detail, item_id):
        if theme == 'rogue_2' and item_id in detail['upgradeTickets']:
            grant_ticket(current, detail, item_id, now, source='relic')
            return
        extra['_activateRecruitTicket'] = grant_ticket(
            current, detail, item_id, now, source='event')
        return
    if item_id in detail['relics']:
        add_relic(current, detail, item_id, now)
        return
    if item_id.endswith('_recruit_ticket_'):
        pool = sorted(t for t, definition in tickets.items()
                      if t.startswith(f'{theme}_recruit_ticket_')
                      and len(definition.get('professionList') or []) == 1)
        if theme == 'rogue_5':
            pool = [key for key in pool if key in detail['stashableTickets']]
        if pool:
            extra['_activateRecruitTicket'] = add_ticket(
                current, rng.choice(pool), now, source='event')
        return
    if item_id.endswith('_upgrade_ticket_'):
        pool = sorted(t for t in detail.get('upgradeTickets', {}) if t.startswith(f'{theme}_upgrade_ticket_'))
        if pool:
            extra['_activateRecruitTicket'] = grant_ticket(
                current, detail, rng.choice(pool), now, source='event')
        return
    if item_id == 'rogue_2_relic_curse_':
        from .roguerewards import curse_pool
        pool = curse_pool(current, detail)
        if not pool:
            raise ValueError('没有可发放的遭诅古物')
        add_relic(current, detail, rng.choice(pool), now, rng=rng)
        return
    if item_id.endswith('_relic_'):
        from .roguerewards import relic_pool
        pool = relic_pool(current, detail, unlocked_ids=unlocked_ids)
        if not pool and theme == 'rogue_1':
            pool = ['rogue_1_relic_r01']
        if not pool:
            raise ValueError('没有可发放的随机收藏品')
        add_relic(current, detail, rng.choice(pool), now, rng=rng, unlocked_ids=unlocked_ids)
        return
    # 兜底：当成属性道具处理
    prop = current['player']['property']
    kind = (detail.get('items') or {}).get(item_id, {}).get('type')
    if kind == 'GOLD':
        prop['gold'] += 1
    elif kind == 'HP':
        prop['hp']['current'] += 1
    elif kind == 'POPULATION':
        prop['population']['max'] += 1
    elif kind == 'SQUAD_CAPACITY':
        prop['capacity'] += 1


def _as_int(value, default=0):
    """把事件数据里的各种数值形态统一成整数。

    实测形态：int、数字字符串、以及 {"current": 1} 这种嵌套字典
    （例如 lose 写成 {"hp": {"current": 1}}）。
    """
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)):
        return int(value)
    if isinstance(value, dict):
        for key in ('current', 'count', 'value', 'max'):
            if key in value:
                return _as_int(value[key], default)
        return default
    if isinstance(value, str):
        try:
            return int(value)
        except ValueError:
            return default
    return default


def _event_price(prop, theme, choice_id, lose):
    gold = _as_int(lose.get('gold'))
    hope = _as_int(lose.get('population'))
    if theme == 'rogue_2' and choice_id == 'choice_ro2_5_1':
        gold = max(1, prop['gold'])
    if theme == 'rogue_1':
        if choice_id == 'choice_5_1':
            gold = max(1, prop['gold'])
        if choice_id == 'choice_side1_1':
            hope = 1
    return gold, _as_int(lose.get('hp')), hope


def _apply_choice(current, detail, theme, choice_id, now, extra, rng, *, module_config=None, unlocked_ids=()):
    """结算一次事件选项：先校验并扣除花费，再发放收益。

    数据形态不统一（int / 嵌套 dict / 列表），这里统一容错处理。
    """
    definition = ((_event_choices().get(theme) or {}).get('choices') or {}).get(choice_id)
    if definition is None:
        return None
    if theme == 'rogue_2':
        from .rogueincidents import water_rule
        definition = water_rule(detail, choice_id, definition, rng)
    if theme == 'rogue_1':
        from .rogue1ending2 import apply_choice_effect
        if apply_choice_effect(current, detail, choice_id):
            return definition
    # Legacy event_choices describes module and inventory effects separately.
    # Only the native water-theme key reward has a verified storage field.
    if definition.get('i_lose'):
        raise ValueError('该事件的库存道具效果尚未接入，未扣除资源')
    inventory_gain = definition.get('i_get') or {}
    if not isinstance(inventory_gain, dict):
        raise ValueError('事件库存奖励配置无效')
    if inventory_gain:
        key_id = (detail.get('gameConst') or {}).get('keyItemId')
        key_def = (detail.get('items') or {}).get(key_id) or {}
        if (theme != 'rogue_2' or key_id != 'rogue_2_key'
                or key_def.get('type') != 'KEY_POINT'
                or set(inventory_gain) != {key_id}):
            raise ValueError('该事件的库存道具效果尚未接入，未扣除资源')
        key_amount = inventory_gain[key_id]
        inventory = (current.get('inventory') or {}).get('consumable')
        if (type(key_amount) is not int or key_amount <= 0
                or not isinstance(inventory, dict)
                or type(inventory.get(key_id, 0)) is not int
                or inventory.get(key_id, 0) < 0):
            raise ValueError('事件钥匙数量或库存无效，未扣除资源')
    lose = definition.get('lose') or {}
    relic_cost = None
    if theme == 'rogue_2' and choice_id == 'choice_ro2_blood2_1' and lose == 'rogue_2_relic_grace_76':
        inventory = (current.get('inventory') or {}).get('relic')
        if not isinstance(inventory, dict) or lose not in (detail.get('relics') or {}):
            raise ValueError('事件藏品消耗配置无效，未扣除资源')
        candidates = [(inst, row) for inst, row in inventory.items()
                      if isinstance(row, dict) and row.get('id') == lose and not row.get('used')]
        if len(candidates) != 1:
            raise ValueError('事件需要一件有效的指定藏品，未扣除资源')
        inst, row = candidates[0]
        count = row.get('count', 1)
        if type(count) is not int or count < 1:
            raise ValueError('事件藏品数量无效，未扣除资源')
        relic_cost = (inst, count)
        lose = {}
    if not isinstance(lose, dict):
        raise ValueError('该事件的藏品消耗尚未接入，未扣除资源')
    module_changes = []
    for field, sign in (('m_lose', -1), ('m_get', 1)):
        effects = definition.get(field) or {}
        if not isinstance(effects, dict):
            raise ValueError('事件模块效果配置无效')
        for kind, value in effects.items():
            key = 'sanity' if kind == 'san' else 'count' if kind == 'dice' else None
            if theme != 'rogue_2' or key is None:
                raise ValueError('事件模块效果尚未接入，未扣除资源')
            amount = value.get(key) if isinstance(value, dict) else value
            if type(amount) is not int or amount < 0:
                raise ValueError('事件模块效果数量无效')
            module_changes.append((kind, sign * amount))
    gain = definition.get('get')
    if isinstance(gain, dict):
        for kind, key in (('san', 'sanity'), ('dice', 'count')):
            if kind in gain:
                value = gain[kind]
                amount = value.get(key) if isinstance(value, dict) else value
                if theme != 'rogue_2' or type(amount) is not int or amount < 0:
                    raise ValueError('事件模块奖励数量无效')
                module_changes.append((kind, amount))
    module = current.get('module') or {}
    for kind, amount in module_changes:
        key = 'sanity' if kind == 'san' else 'count'
        entry = module.get(kind)
        if not isinstance(entry, dict) or type(entry.get(key)) is not int:
            raise ValueError('事件缺少有效肉鸽模块')
        if amount < 0 and entry[key] < -amount:
            raise ValueError('事件模块资源不足')
    prop = current['player']['property']
    need_gold, need_hp, need_pop = _event_price(prop, theme, choice_id, lose)
    from .roguechaos import event_cost
    need_gold = event_cost(current, 'gold', need_gold, rng=rng)
    need_pop = event_cost(current, 'population', need_pop, rng=rng)
    if need_gold > prop['gold']:
        raise ValueError('金币不足，无法选择该选项')
    if need_hp and need_hp >= prop['hp']['current']:
        raise ValueError('目标生命不足，无法选择该选项')
    if need_pop > prop['population']['max'] - prop['population']['cost']:
        raise ValueError('希望不足，无法选择该选项')
    prop['gold'] -= need_gold
    prop['hp']['current'] -= need_hp
    prop['population']['max'] -= need_pop

    if inventory_gain:
        inventory[key_id] = inventory.get(key_id, 0) + key_amount

    if relic_cost:
        inst, count = relic_cost
        if count == 1:
            del current['inventory']['relic'][inst]
        else:
            current['inventory']['relic'][inst]['count'] = count - 1

    if module_changes:
        from .rogueimmediate import grant_scalar
        for kind, amount in module_changes:
            item_id = 'rogue_2_san' if kind == 'san' else 'rogue_2_dice'
            if not grant_scalar(current, detail, item_id, amount, module_config):
                raise ValueError('事件模块资源定义无效')
    if definition.get('get_id'):
        for reward in definition['get_id']:
            _grant_event_item(current, detail, theme, reward['get'], now, extra, rng, unlocked_ids=unlocked_ids)
    elif isinstance(gain, dict):
        for key, count in gain.items():
            if not isinstance(count, (int, float, str, dict)):
                continue
            amount = _as_int(count)
            if key in ('san', 'dice'):
                continue
            if key == 'gold':
                prop['gold'] += amount
            elif key == 'hp':
                hp = prop['hp']
                if isinstance(count, dict):
                    if set(count) - {'current', 'max'} or any(
                            type(value) is not int or value < 0 for value in count.values()):
                        raise ValueError('事件生命奖励配置无效')
                    hp['max'] += count.get('max', 0)
                    hp['current'] += count.get('current', 0)
                else:
                    hp['current'] += amount
                if hp['max'] > 0:
                    hp['current'] = min(hp['current'], hp['max'])
            elif key == 'population':
                prop['population']['max'] += amount
            elif key == 'shield':
                prop['shield'] += amount
            elif key == 'capacity':
                prop['capacity'] += amount
            else:
                # 值本身是道具 id 的情况，交给道具发放
                _grant_event_item(current, detail, theme, key, now, extra, rng, unlocked_ids=unlocked_ids)
    elif isinstance(gain, str) and gain:
        _grant_event_item(current, detail, theme, gain, now, extra, rng, unlocked_ids=unlocked_ids)
    elif isinstance(gain, list) and gain:
        # 列表型：几件里随机给一件（事件里的「择其一」）
        _grant_event_item(current, detail, theme, rng.choice(list(gain)), now, extra, rng, unlocked_ids=unlocked_ids)
    return definition


_ROGUE6_CACHE = None


def _rogue6_weights():
    """从 `gm/rogue6_node_types.json` 读黑流树海可用的节点类型与权重。

    枚举已由公开客户端核对；enabled 只开启已有离线兼容交互的种类。
    权重不代表官方地图概率。改完配置要重启代理层（10030）才生效。
    """
    global _ROGUE6_CACHE
    if _ROGUE6_CACHE is None:
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            'rogue6_node_types.json')
        try:
            with open(path, encoding='utf-8') as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            data = {}
        weights = {}
        for _name, cfg in (data.get('nodes') or {}).items():
            if not isinstance(cfg, dict) or not cfg.get('enabled'):
                continue
            value = cfg.get('value')
            if not isinstance(value, int) or value <= 0:
                continue
            weights[value] = int(cfg.get('weight') or 10)
        _ROGUE6_CACHE = weights or None
    return _ROGUE6_CACHE


def _make_goods(current, detail, theme, rng, count=4):
    """商店货架：从该主题的藏品里抽几件，用主题金币计价。"""
    from .roguerewards import relic_pool
    price_id = f'{theme}_gold'
    pool = relic_pool(current, detail)
    if not pool:
        return []
    rng.shuffle(pool)
    goods = []
    for index, relic_id in enumerate(pool[:count]):
        price = 4 + index * 2
        goods.append({'index': str(index), 'itemId': relic_id, 'count': 1,
                      'priceId': price_id, 'priceCount': price,
                      'origCost': price, 'displayPriceChg': False,
                      '_retainDiscount': 1})
    return goods


# 节点 type 是客户端认的位掩码：
#   1 普通战 / 2 精英 / 4 Boss / 8 商店(IS1) / 16 休息 / 32 事件
#   64 藏品(IS1) / 128 娱乐 / 256 UNKNOWN / 512 藏品(IS2+) / 4096 商店(IS2+)
# 兼容权重沿用已有配置；后两项历史尺寸保留，实际拓扑由专用布局函数生成。
_THEME_MAPS = {
    'rogue_1': ({1: 60, 2: 15, 4: 10, 8: 10, 16: 20, 32: 20, 64: 20, 128: 10}, 5, 2),
    'rogue_2': ({1: 60, 2: 15, 4: 10, 16: 20, 32: 20, 512: 20, 4096: 10}, 5, 3),
    'rogue_3': ({1: 60, 2: 15, 4: 10, 16: 20, 32: 25, 512: 20, 4096: 10}, 6, 3),
    'rogue_4': ({1: 60, 2: 15, 4: 10, 16: 20, 32: 25, 512: 20, 4096: 10}, 6, 4),
    'rogue_5': ({1: 60, 2: 15, 4: 10, 16: 20, 32: 25, 512: 20, 4096: 10}, 6, 4),
    'rogue_6': ({1: 60, 2: 15, 4: 10, 16: 20, 32: 25, 512: 20, 4096: 10}, 5, 3),
}

# 未有完整场景机制的非战斗节点仍使用明确的离线兼容即时效果。
GOLD_PER_SHOP = 8
# Native scheduler sentinel: leave visitor groups on their level-authored
# random weights. Zero prunes every mimicEnemyIds candidate, including ducks
# and Gopnik; a huge positive allowance would force spawns instead.
NATURAL_VISITOR_COUNT = -1
HEAL_PER_REST = 2


def _key(position):
    if (not isinstance(position, dict) or type(position.get('x')) is not int
            or type(position.get('y')) is not int):
        raise ValueError('肉鸽节点坐标无效')
    return str(position['x'] * 100 + position['y'])


def _grid(current, zone):
    zone_id = current['map']['zones'][str(zone)]['id']
    return (current['module'].get('gridZone') or {}).get('zones', {}).get(zone_id)


def repair_grid_indices(current):
    """Repair this project's old grid keys without regenerating a live route."""
    if not isinstance(current, dict) or (current.get('game') or {}).get('theme') != 'rogue_6':
        return []
    zones = (current.get('map') or {}).get('zones') or {}
    grid = ((current.get('module') or {}).get('gridZone') or {}).get('zones')
    if not isinstance(grid, dict):
        return []
    changed = []
    scrap = (current.get('module') or {}).get('scrap')
    if isinstance(scrap, dict) and scrap.get('limit') == 0:
        # Only repair this project's former zero-capacity initializer. The
        # public native createGame sample starts at ten; do not guess bonuses.
        scrap['limit'] = 10
        changed.append('repair-zero-scrap-capacity')
    for index, zone in zones.items():
        zone_id = zone.get('id')
        if not isinstance(zone_id, str):
            continue
        if index in grid and zone_id not in grid:
            grid[zone_id] = grid.pop(index)
            changed.append(f'grid-zone:{index}->{zone_id}')
        entrance = zone.get('nodes', {}).get('0')
        if entrance and entrance.get('type') == 0 and not entrance.get('stage'):
            entrance['type'] = 268435456
            changed.append(f'empty-root:{zone_id}')
        for node_key, node in zone.get('nodes', {}).items():
            content = ((grid.get(zone_id) or {}).get('nodes', {}).get(node_key) or {}).get('content')
            if (node.get('type') in (1, 2, 4) and node.get('stage')
                    and isinstance(content, dict)
                    and content.get('savage') == {'stageId': node['stage']}):
                # This project's former generator incorrectly marked every
                # ordinary battle as a roaming-resident occupation overlay.
                content['savage'] = None
                changed.append(f'ordinary-not-savage:{zone_id}/{node_key}')
    weather = (current.get('module') or {}).get('weather')
    if (isinstance(weather, dict) and weather.get('currentMain') == 'rogue_6_weather_1_a'
            and not weather.get('eye') and not weather.get('effectArea')
            and not weather.get('currentSub') and weather.get('weatherStep') == 0):
        from .rogue6nodes import empty_weather
        current['module']['weather'] = empty_weather()
        changed.append('remove-unplaced-default-weather')
    return changed


def _route_bosses(theme, stages, zone):
    """Keep normal exploration off alternate-ending and challenge bosses."""
    number = theme.split('_')[1]
    if zone == 3:
        ids = range(1, 6) if theme == 'rogue_1' else range(1, 4)
    elif zone == 5:
        ids = (6,) if theme == 'rogue_1' else (4,)
    else:
        ids = ()
    return [s for i in ids if (s := f'ro{number}_b_{i}') in stages]


def _route_node(x, y, node_type, normal, elite, bosses, rng):
    node = {'pos': {'x': x, 'y': y}, 'next': [], 'type': node_type,
            'refresh': {'count': 0, 'cost': 0}}
    if node_type in (1, 2, 4):
        pool = bosses if node_type == 4 else elite if node_type == 2 else normal
        if not pool:
            node['type'], pool = 1, normal
        node['stage'] = rng.choice(pool)
    return node


def _phantom_bonus_nodes(zone, count, rng):
    # Floor six has no eligible incidents. Draw with replacement, without quotas.
    pool = (8, 16, 64, 128) if zone == 6 else (8, 16, 32, 64, 128)
    return rng.choices(pool, k=count)


def _branch_nodes(theme, zone, normal, elite, bosses, weights, rng):
    """Create a complete, randomized emergency route in the offline map.

    Every real emergency stage for this floor appears exactly once along one
    continuous branch. This compatibility layout does not claim to reproduce
    the official server's procedural map generator.
    """
    shop = 8 if theme == 'rogue_1' else 4096
    emergency_stages = list(elite)
    rng.shuffle(emergency_stages)
    if theme in ('rogue_1', 'rogue_2', 'rogue_3', 'rogue_4', 'rogue_5') and emergency_stages:
        # Cap combat length within the native camera envelope while keeping a
        # continuous randomized emergency branch.
        cap = 3 if zone <= 2 else 4
        emergency_stages = emergency_stages[:cap]
    if emergency_stages:
        # The client builds layers from a dynamic list. Give each emergency
        # stage its own column; random bends stay on one side of the map.
        columns = [[0]] + [[0, 1, 2] for _ in emergency_stages] + [[0]]
        side = rng.choice((0, 2))
        lane_rows = [side]
        for _ in emergency_stages[1:]:
            previous = lane_rows[-1]
            if rng.random() < 0.35:
                previous = 1 if previous == side else side
            lane_rows.append(previous)
        emergency_route = {
            (index + 1, lane_rows[index]): emergency_stages[index]
            for index in range(len(emergency_stages))
        }
    else:
        # Keep a small playable route for any future floor without an
        # emergency-stage pool, without inventing emergency encounters.
        columns = [[0], [0, 2], [0]]
        emergency_route = {}
    nodes = {}
    supported = {1, 2, 16, 32, 64, 512, 8, 4096}
    bonus_columns = {}
    if theme == 'rogue_1':
        supported.add(128)
        if zone == 1:
            columns.insert(1, [0, 1, 2])
            emergency_route = {(x+1, y): stage for (x,y),stage in emergency_route.items()}
        for _ in range(2):
            bonus_columns[len(columns) - 1] = _phantom_bonus_nodes(zone, 3, rng)
            columns.insert(-1, [0, 1, 2])
    types = [t for t, w in weights.items() if t in supported and w > 0]
    # Do not let weighted sampling place a second emergency route elsewhere.
    other_types = [t for t in types if t != 2]
    if not other_types:
        other_types = [1]
    for x, column in enumerate(columns):
        for y in column:
            if x == 0:
                node_type = 1
            elif x == len(columns) - 1:
                node_type = shop if zone == 1 else 4 if bosses else 64 if theme == 'rogue_1' else 1
            elif x in bonus_columns:
                node_type = bonus_columns[x][y]
            elif (x, y) in emergency_route:
                node_type = 2
            elif x == 1:
                node_type = rng.choice((32,128)) if theme == 'rogue_1' else 32
            else:
                node_type = rng.choices(
                    other_types, weights=[weights[t] for t in other_types], k=1)[0]
            node = _route_node(x, y, node_type, normal, elite, bosses, rng)
            if (x, y) in emergency_route:
                node['stage'] = emergency_route[(x, y)]
            if theme == 'rogue_4' and x < len(columns) - 1 and node['type'] not in (4, 32768, 65536):
                node['refresh'] = {'count': 1, 'cost': 1}
            nodes[str(x * 100 + y)] = node
    # Planar forward edges: zero crossings, every node reachable, and the
    # emergency branch stays continuously connected.
    for x, column in enumerate(columns[:-1]):
        next_column = columns[x + 1]
        if len(column) == 1:
            for y in column:
                nodes[str(x * 100 + y)]['next'] = [{'x': x + 1, 'y': ny} for ny in next_column]
            continue
        if len(next_column) == 1:
            for y in column:
                nodes[str(x * 100 + y)]['next'] = [{'x': x + 1, 'y': next_column[0]}]
            continue
        edge_map = {y: {y} for y in column if y in next_column}
        for y in column:
            edge_map.setdefault(y, set())
        if column == [0, 1, 2] and next_column == [0, 1, 2]:
            em_from = next((y for y in column if (x, y) in emergency_route), None)
            em_to = next((ny for ny in next_column if (x + 1, ny) in emergency_route), None)
            for low, high in ((0, 1), (1, 2)):
                if em_from == low and em_to == high:
                    edge_map[low].add(high)
                elif em_from == high and em_to == low:
                    edge_map[high].add(low)
                else:
                    roll = rng.random()
                    if roll < 0.28:
                        edge_map[low].add(high)
                    elif roll < 0.56:
                        edge_map[high].add(low)
        else:
            covered = set()
            for y in column:
                ny = min(next_column, key=lambda value: (abs(value - y), value))
                edge_map[y].add(ny)
                covered.add(ny)
            for ny in next_column:
                if ny not in covered:
                    y = min(column, key=lambda value: (abs(value - ny), value))
                    edge_map[y].add(ny)
        for y in column:
            nodes[str(x * 100 + y)]['next'] = [
                {'x': x + 1, 'y': ny} for ny in sorted(edge_map[y])]
    if theme in ('rogue_2', 'rogue_3', 'rogue_4', 'rogue_5'):
        for x, column in enumerate(columns):
            if column == [0, 1, 2] and x in (1, 2):
                for y1, y2 in ((0, 1), (1, 2)):
                    nodes[str(x * 100 + y1)]['next'].append({'x': x, 'y': y2, 'key': True})
                    nodes[str(x * 100 + y2)]['next'].append({'x': x, 'y': y1, 'key': True})
    # Ensure signature floor 2+ special nodes appear naturally on non-emergency slots:
    # rogue_3 PORTAL(8192), rogue_4 ALCHEMY(131072), rogue_5 SPECIAL_ZONE(1048576).
    special_by_theme = {'rogue_3': 8192, 'rogue_4': 131072, 'rogue_5': 1048576}
    special_type = special_by_theme.get(theme)
    if special_type and zone >= 2:
        slot = next(
            (n for k, n in sorted(nodes.items())
             if 1 <= n['pos']['x'] <= len(columns) - 2
             and (n['pos']['x'], n['pos']['y']) not in emergency_route
             and n['type'] not in (2, 4, 32768, 65536)),
            None)
        if slot is not None:
            slot['type'] = special_type
            slot.pop('stage', None)
    return nodes


def _cross_grid_nodes(normal, elite, bosses, weights, rng):
    """Bounded four-direction grid with a central entrance and NE exit.

    This compatibility layout follows the observed topology, rather than
    claiming to reproduce the unpublished procedural tree-sea map generator.
    Coordinates stay nonnegative for the native decimal node-index routes.
    """
    rows = {1: (1, 2, 3, 5), 2: (1, 3, 5, 6), 3: tuple(range(7)),
            4: (1, 3, 5), 5: (1, 2, 3, 5, 6), 6: (3, 4, 5, 6)}
    points = {(x, y) for y, xs in rows.items() for x in xs}
    entrance, exit_pos = (3, 3), (6, 6)
    fixed = {entrance: 268435456, exit_pos: 4 if bosses else 8388608,
             (2, 3): 1, (4, 3): 1, (3, 4): 32, (3, 2): 16,
             (1, 5): 2097152, (5, 3): 4096,
             (5, 6): 2}
    supported = {1, 2, 16, 32, 512, 4096, 2097152, 268435456}
    types = [t for t, w in weights.items() if t in supported and w > 0]
    if not types:
        types, weights = [1, 2, 16, 32], {1: 60, 2: 15, 16: 20, 32: 25}
    nodes = {}
    for x, y in sorted(points):
        node_type = fixed.get((x, y))
        if node_type is None:
            node_type = rng.choices(types, weights=[weights[t] for t in types], k=1)[0]
        node = _route_node(x, y, node_type, normal, elite, bosses, rng)
        # Ordinary dead ends retain a return edge; only FINAL leaves the floor.
        if (x, y) != exit_pos:
            node['next'] = [{'x': nx, 'y': ny} for nx, ny in
                            ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1))
                            if (nx, ny) in points]
        nodes[str(x * 100 + y)] = node
    return nodes, {'x': entrance[0], 'y': entrance[1]}, '606'


def _ensure_grid_shops(nodes, protected, weights, rng):
    """Restore the old offline grid's two shop guarantees on new maps only.

    Archive templates describe topology, not official shop spawn guarantees.
    Prefer ordinary noncombat slots; a duplicate shop or random battle is a
    fallback for otherwise all-combat/all-shop draws. Fixed archive nodes stay.
    """
    for kind in (4096, 2097152):
        if weights.get(kind, 0) <= 0 or any(n['type'] == kind for n in nodes.values()):
            continue
        candidates = [n for key, n in nodes.items() if key not in protected]
        ordinary = [n for n in candidates if n['type'] in (16, 32, 512)]
        duplicates = [n for n in candidates if n['type'] in (4096, 2097152)
                      and sum(other['type'] == n['type'] for other in nodes.values()) > 1]
        battles = [n for n in candidates if n['type'] in (1, 2)]
        pool = ordinary or duplicates or battles
        if not pool:
            raise ValueError('黑流树海新地图没有安全的商店位置')
        node = rng.choice(pool)
        node['type'] = kind
        node.pop('stage', None)


def _lubiao_grid_nodes(normal, elite, bosses, weights, zone, rng):
    """Materialize an observed tree-sea topology as native grid nodes."""
    from .rogue6maps import choose
    template_id, shape = choose(zone, rng)
    occupied = [tuple(slot) for slot in shape['occupiedSlots']]
    start = tuple(shape['startSlot'])
    terminals = [tuple(slot) for slot in shape['terminalSlots']]
    fixed = {tuple(item['slot']): item['type'] for item in shape.get('fixedNodes', [])}
    fixed_types = {'rogue-trader': 4096}
    terminal_type = {'danger-end': 8388608, 'danger-enemy': 4}.get(shape['terminalType'])
    if terminal_type is None:
        raise ValueError('路标地图终点类型尚未实现')
    if terminal_type == 4 and not bosses:
        raise ValueError('路标地图危险终点缺少当前楼层Boss关卡')
    supported = {1, 2, 16, 32, 512, 4096, 2097152, 268435456}
    if zone in (4, 5):
        supported.add(262144)  # 狭路相逢: only its documented normal floors.
    types = [node_type for node_type, weight in weights.items()
             if node_type in supported and weight > 0]
    if not types:
        raise ValueError('黑流树海节点类型权重没有可用节点')
    type_weights = [weights[node_type] for node_type in types]
    nodes = {}
    for x, y in occupied:
        slot = (x, y)
        if slot == start:
            node_type = 268435456
        elif slot in terminals:
            node_type = terminal_type
        elif slot in fixed:
            node_type = fixed_types[fixed[slot]]
        else:
            node_type = rng.choices(types, weights=type_weights, k=1)[0]
        nodes[str(x * 100 + y)] = _route_node(
            x, y, node_type, normal, elite, bosses, rng)
        if node_type == 262144:
            from .rogueportalduel import STAGES
            nodes[str(x * 100 + y)]['duelStage'] = rng.choice(STAGES)
    protected = {str(x * 100 + y) for x, y in [start, *terminals, *fixed]}
    _ensure_grid_shops(nodes, protected, weights, rng)
    for edge in shape['edges']:
        left, right = tuple(edge[0]), tuple(edge[1])
        nodes[str(left[0] * 100 + left[1])]['next'].append({'x': right[0], 'y': right[1]})
        nodes[str(right[0] * 100 + right[1])]['next'].append({'x': left[0], 'y': left[1]})
    for node in nodes.values():
        node['next'].sort(key=lambda point: (point['x'], point['y']))
    exits = [str(x * 100 + y) for x, y in terminals]
    return nodes, {'x': start[0], 'y': start[1]}, exits, template_id


def _make_zone(current, detail, private, zone, rng, *, module_config=None,
               from_memory=False):
    theme = current['game']['theme']
    number = theme.split('_')[1]
    stages = detail['stages']
    normal = sorted(s for s in stages if s.startswith(f'ro{number}_n_{zone}_'))
    elite = sorted(s for s in stages if s.startswith(f'ro{number}_e_{zone}_'))
    if not normal:
        raise ValueError('该主题楼层缺少真实战斗关卡，未生成替代主题内容')
    bosses = _route_bosses(theme, stages, zone)
    if theme == 'rogue_6' and zone == 3:
        from .roguepursuit import normal_boss_stages
        bosses = normal_boss_stages(current, detail, zone, bosses)
    weights = _THEME_MAPS.get(theme, _THEME_MAPS['rogue_1'])[0]
    grid_mode = theme == 'rogue_6'
    template_id = None
    exit_keys = []
    if grid_mode:
        weights = _rogue6_weights() or weights
        nodes, entrance, exit_keys, template_id = _lubiao_grid_nodes(
            normal, elite, bosses, weights, zone, rng)
        exit_key = exit_keys[0]
        from .rogueexploration import place
        place(nodes, zone, entrance, private, weights, rng)
        from .rogue6special import place as place_special
        place_special(current, private, nodes, entrance, zone, weights, rng)
        from .rogueportal import place as place_portal
        place_portal(current, private, nodes, entrance, zone, weights, rng)
        from .rogueemploy import place as place_employ
        place_employ(current, private, nodes, entrance, zone, weights, rng)
        from .rogue6ending2 import place_nodes as place_ending2_nodes
        place_ending2_nodes(current, detail, private, nodes, entrance,
                            exit_keys, rng=rng, zone=zone)
        from .rogue6ending3 import place_preparation_battle
        place_preparation_battle(current, private, nodes, entrance, exit_keys,
                                 zone, rng)
        from .rogue6resident import place as place_resident_settlement
        place_resident_settlement(nodes, entrance, exit_keys, zone, weights,
                                  rng,
                                  mode_grade=current['game'].get('modeGrade', 0),
                                  available_stages=stages)
        from .rogue6sunpath import place_nodes as place_sunpath_nodes
        place_sunpath_nodes(current, detail, private, nodes, zone, rng=rng)
        # A newly generated visit must not reuse this floor's previous shortcut
        # state, particularly when 回忆 regenerates the same numeric zone.
        shortcut_states = private.get('evacuateNodes')
        if isinstance(shortcut_states, dict):
            for token in list(shortcut_states):
                if token.startswith(f'{zone}/'):
                    del shortcut_states[token]
        from .rogue6evacuate import place as place_shortcut
        shortcut = place_shortcut(nodes, entrance, exit_keys, zone, rng)
        if shortcut is not None:
            exit_keys.append(shortcut)
        entrance_key = _key(entrance)
        layout_version = 'grid_lubiao_v1'
    else:
        if theme == 'rogue_1' and zone == 6:
            boss = roguephantom.final_boss(current)
            if boss not in stages:
                raise ValueError('渴欲大厅缺少已开启的结局')
            nodes = {}
            route = (8, 16, 1, *_phantom_bonus_nodes(zone, 2, rng), 4)
            for x, kind in enumerate(route):
                node = _route_node(x, 0, kind, normal, elite, [boss], rng)
                if x < len(route) - 1:
                    node['next'] = [{'x': x+1, 'y': 0}]
                nodes[str(x*100)] = node
        else:
            nodes = _branch_nodes(theme, zone, normal, elite, bosses, weights, rng)
        from .roguealtendings import place_nodes as place_alt_ending_nodes
        place_alt_ending_nodes(current, detail, private, zone, nodes)
        from .rogueending23 import place_nodes as place23
        place23(current, detail, private, zone, nodes)
        from .rogueending45 import place_nodes as place45, return_candle_expeditions
        place45(current, detail, module_config, private, zone, nodes)
        return_candle_expeditions(current, module_config, private, zone)
        if theme in ('rogue_2', 'rogue_3', 'rogue_4', 'rogue_5'):
            from .rogueclassicspecial import place_nodes as place_classic_special
            place_classic_special(current, private, zone, nodes)
        if theme == 'rogue_4':
            from .roguesarkaz import sync_rest_edges, vertical_cost
            vertical_cost(current, detail)
            sync_rest_edges(current, nodes)
        entrance_node = min(nodes.values(), key=lambda n: (n['pos']['x'], n['pos']['y']))
        exit_node = max(nodes.values(), key=lambda n: (n['pos']['x'], -n['pos']['y']))
        entrance, entrance_key = None, _key(entrance_node['pos'])
        exit_key = _key(exit_node['pos'])
        layout_version = 'branch_route_v3'
    current['map'].setdefault('zones', {})[str(zone)] = {
        'id': f'zone_{zone}', 'nodes': nodes, 'variation': [], 'zoneType': 'NORMAL'}
    if grid_mode:
        grid = current['module'].setdefault('gridZone', {})
        grid.setdefault('zones', {})[f'zone_{zone}'] = {'nodes': {
            index: {'content': {'savage': None, 'shop': None},
                    'state': 2 if index == entrance_key else 0, 'show': True}
            for index, node in nodes.items()}}
        # Current-theme floor AP, unlocked first-floor wings, and the one-time
        # penalty earned by winning the preceding pursuit.
        from .roguepursuit import initial_steps
        grid['stepRemain'] = initial_steps(private, zone)
        grid['needConfirmStepZero'] = False
    current['player']['cursor'] = {'zone': zone, 'position': entrance}
    if grid_mode:
        from .mailcore import load_roguelike_topic
        from .rogueweather import generate
        from .rogueweatherlocal import SUPPORTED_TYPES
        generate(current, load_roguelike_topic(), zone, private, rng=rng,
                 supported_types=SUPPORTED_TYPES,
                 protected=[entrance_key, *exit_keys])
        from .rogueexploration import initialize_visibility
        initialize_visibility(current, private, detail=detail, config=module_config, rng=rng)
    _record_cursor(current)
    private['mapMode'] = layout_version
    private.setdefault('zoneLayouts', {})[str(zone)] = {
        'version': layout_version, 'entrance': entrance_key, 'exit': exit_key,
        **({'exits': exit_keys, 'templateId': template_id} if grid_mode else {})}
    private.setdefault('cleared', {})[str(zone)] = [entrance_key] if grid_mode else []
    if grid_mode:
        from .rogue6roaming import initialize as initialize_roaming_residents
        initialize_roaming_residents(current, private, detail, rng,
                                     from_memory=from_memory)
    if theme == 'rogue_1':
        from .rogue1ending2 import sync_boss_nodes
        sync_boss_nodes(current, detail, private)
        chosen_vars = roguephantom.assign_floor_variations(current, detail, private, zone, rng=rng)
        if 'variation_3' in chosen_vars and normal:
            # 暴怒保留出口前两列新增的非战斗节点。
            for nkey, nd in nodes.items():
                if nd['pos']['x'] >= exit_node['pos']['x'] - 2:
                    continue
                if nkey not in (entrance_key, exit_key) and nd.get('type') in (16, 32, 128):
                    if rng.random() < 0.6:
                        nd['type'] = 1
                        nd['stage'] = rng.choice(normal)
    elif theme in ('rogue_2', 'rogue_3', 'rogue_4', 'rogue_5'):
        from .roguealtendings import sync_boss_nodes
        sync_boss_nodes(current, detail, private)
        if theme == 'rogue_4':
            for nd in nodes.values():
                if nd.get('type') in (4, 32768, 65536):
                    nd['refresh'] = {'count': 0, 'cost': 0}
            from .roguereliceffects import refresh_nodes
            refresh_nodes(current, detail, nodes)
    from .roguearea import apply_region_values
    apply_region_values(current, detail, private, module_config)


def _node(current, position):
    zone = current['player']['cursor']['zone']
    nodes = current['map']['zones'][str(zone)]['nodes']
    key = _key(position)
    if key not in nodes or nodes[key].get('pos') != {'x': position['x'], 'y': position['y']}:
        raise ValueError('所选节点不属于当前肉鸽楼层')
    return key, nodes[key]


def _battle_stage(current, private, key, node):
    """Resolve a native node stage or a temporary roaming-resident overlay."""
    stage = node.get('stage')
    if stage is not None:
        return stage, False
    if current.get('game', {}).get('theme') == 'rogue_6':
        from .rogue6roaming import battle_stage
        stage = battle_stage(current, key)
        if stage is not None:
            return stage, True
    return None, False


def _record_cursor(current):
    """The native RL06 cursor renderer tracks traceCount/trace position."""
    cursor = current['player']['cursor']
    trace = current['player'].setdefault('trace', [])
    if cursor.get('position') is not None and (not trace or trace[-1] != cursor):
        trace.append(deepcopy(cursor))


def _move_cursor(current, position):
    current['player']['cursor']['position'] = deepcopy(position)
    _record_cursor(current)


def _portal_move_tick(current, detail, private, rng, key, *, destination=None):
    if detail is None:
        return
    from .rogueportalvariants import refresh_blind_nodes
    refresh_blind_nodes(current, detail, private, rng or random.SystemRandom(),
                        protected=[key, *([destination] if destination else [])])


def _walk_route(current, private, route, *, on_step=None, rng=None, detail=None):
    """Validate native grid indices and traverse only completed intermediates."""
    nodes = current['map']['zones'][str(current['player']['cursor']['zone'])]['nodes']
    if (current['game']['theme'] != 'rogue_6' or not isinstance(route, list)
            or not route or len(route) > 32
            or any(not isinstance(index, str) or len(index) > 16 or index not in nodes for index in route)):
        raise ValueError('网格移动路线无效')
    positions = []
    previous = current['player']['cursor']['position']
    for index in route:
        position = deepcopy(nodes[index]['pos'])
        if position == previous:
            continue
        positions.append(position)
        previous = position
    if not positions:
        return deepcopy(previous), 0
    for number, position in enumerate(positions):
        key, node = _reachable(current, private, position)
        if number < len(positions) - 1 and current['game']['theme'] == 'rogue_6':
            from .rogue6roaming import assert_walkable
            assert_walkable(current, [key])
        if on_step is not None:
            on_step(node)
        if number < len(positions) - 1:
            cleared = private.get('cleared', {}).get(str(current['player']['cursor']['zone']), [])
            if key not in cleared and node.get('type') != 4194304:
                raise ValueError('不能穿越尚未完成的网格节点')
            _move_cursor(current, position)
            _portal_move_tick(current, detail, private, rng, key, destination=route[-1])
            if current['game']['theme'] == 'rogue_6':
                from .rogue6roaming import advance
                advance(current, private, rng or random.SystemRandom(), protected=[key])
        elif current['game']['theme'] == 'rogue_6':
            # The caller commits the final cursor after route validation. Use
            # its destination only while computing this movement tick.
            cursor = current['player']['cursor']
            origin = deepcopy(cursor.get('position'))
            cursor['position'] = deepcopy(position)
            try:
                _portal_move_tick(current, detail, private, rng, key, destination=route[-1])
                from .rogue6roaming import advance
                advance(current, private, rng or random.SystemRandom(), protected=[key])
            finally:
                cursor['position'] = origin
    return position, len(positions)


def _spend_grid_steps(current, steps):
    if type(steps) is not int or steps <= 0:
        return 0
    if _grid(current, current['player']['cursor']['zone']):
        grid = current['module']['gridZone']
        before = grid['stepRemain']
        grid['stepRemain'] = max(0, before - steps)
        if steps > 0:
            grid['needConfirmStepZero'] = grid['stepRemain'] == 0
        return max(0, before - grid['stepRemain'])
    return 0


def _record_move_ap_spent(current, private, amount):
    game = current.get('game') or {}
    if (game.get('theme') != 'rogue_6'
            or type(amount) is not int or amount <= 0):
        return
    from . import spcharmissions
    spcharmissions.move_cost_ap_spent(
        current, private,
        spcharmissions.load_defs(spcharmissions.excel_dir()),
        amount=amount)


def _charge_classic_move(current, detail, config, private, position, rng):
    theme = current['game']['theme']
    if theme == 'rogue_5' and private.get('skyReturn'):
        return  # Sky steps spend candles on completion, never vertical tickets.
    if theme == 'rogue_4':
        from .roguesarkaz import check_weight_on_move
        check_weight_on_move(current, config)
    if theme not in ('rogue_2', 'rogue_3', 'rogue_4', 'rogue_5'):
        return
    from .roguemix23 import charge_vertical_move
    cursor = current['player']['cursor']
    zone = str(cursor['zone'])
    nodes = current['map']['zones'][zone]['nodes']
    cleared = private.get('cleared', {}).get(zone) or []
    parent = nodes.get(cleared[-1]) if cleared else None
    if not parent or not any(_key(edge) == _key(position) for edge in parent['next']):
        if cursor.get('position') is None:
            return
        parent = nodes[_key(cursor['position'])]
    charge_vertical_move(current, detail, config, parent['pos'], position, parent, rng=rng)


def _reachable(current, private, position, *, for_battle=False):
    key, node = _node(current, position)
    cursor = current['player']['cursor']
    if current['game']['theme'] == 'rogue_5' and private.get('skyReturn'):
        sky = current['module']['sky']['zones'][str(cursor['zone'])]
        if sky['ap'] <= 0 or sky['nodes'].get(key, {}).get('state') != 1:
            raise ValueError('奇境节点未点亮或已完成')
        return key, node
    cleared = private.get('cleared', {}).get(str(cursor['zone']), [])
    grid_mode = current['game']['theme'] == 'rogue_6'
    if key in cleared and (not grid_mode or for_battle):
        raise ValueError('该战斗节点已经完成，不能重复领取奖励')
    if grid_mode:
        origin = cursor['position']
        if origin is None:
            allowed = position['x'] == 0
        else:
            _, parent = _node(current, origin)
            allowed = any(p['x'] == position['x'] and p['y'] == position['y'] for p in parent['next'])
            if not private.get('zoneLayouts', {}).get(str(cursor['zone'])):
                allowed = allowed or abs(origin['x'] - position['x']) + abs(origin['y'] - position['y']) == 1
    else:
        # 路线主题：从「视图锚点（战后回入口列）」或「最近完成节点」任一
        # 相邻即可推进。真实客户端单步移动时两者一致；多跳路径（客户端
        # 一次请求跨已清节点）则靠 cleared[-1] 放行。
        allowed = False
        if cleared:
            nodes = current['map']['zones'].get(str(cursor['zone']), {}).get('nodes') or {}
            parent = nodes.get(cleared[-1]) or {}
            allowed = any(p['x'] == position['x'] and p['y'] == position['y']
                          for p in parent.get('next') or [])
        origin = cursor.get('position')
        if not allowed and origin is not None:
            nodes = current['map']['zones'].get(str(cursor['zone']), {}).get('nodes') or {}
            parent = nodes.get(str(origin['x'] * 100 + origin['y'])) or {}
            allowed = any(p['x'] == position['x'] and p['y'] == position['y']
                          for p in parent.get('next') or [])
        if not allowed and origin is None and not cleared:
            allowed = position['x'] == 0
    if not allowed:
        raise ValueError('该节点尚不可到达')
    return key, node


def _enter_ending_extension(current, detail, private, rng, *, now=0, module_config=None):
    """Check native route-changing relics after a real V-floor exit."""
    if current['game']['theme'] == 'rogue_1':
        if not roguephantom.final_boss(current):
            return False
        _enter_next_zone(current, detail, private, 6, rng, now=now, module_config=module_config)
        return True
    if current.get('game', {}).get('theme') != 'rogue_6':
        from .rogueclassicspecial import return_expeditions as return_classic_expeditions
        return_classic_expeditions(current, detail, module_config, private, now=now, rng=rng)
        from .roguealtendings import enter_extension
        if not enter_extension(current, detail, private, rng):
            return False
        destination = current['player']['cursor']['zone']
        from .rogueending45 import return_candle_expeditions
        return_candle_expeditions(current, module_config, private, destination)
        _on_floor_enter(current, detail, private, destination, rng, now, module_config)
        return True
    # Returned explorers can bring the beacon; resolve them before selecting
    # the final area. The Sun Contract has priority over the third-ending route.
    from .rogue6special import return_expeditions
    return_expeditions(current, detail, module_config, private, now=now, rng=rng)
    from .rogue6ending4 import eligible as eligible_ending4, enter_zone7
    if eligible_ending4(current):
        enter_zone7(current, detail, private, now=now,
                    module_config=module_config, rng=rng)
        _ending_region_weather(current, private, rng)
        return True
    from .rogue6ending3 import eligible as eligible_ending3, enter_zone6
    if eligible_ending3(current):
        enter_zone6(current, detail, private, now=now,
                    module_config=module_config, rng=rng)
        _ending_region_weather(current, private, rng)
        return True
    return False


def _ending_region_weather(current, private, rng):
    """A manual ending map must not inherit the preceding area's eye/keys."""
    from .mailcore import load_roguelike_topic
    from .rogueweather import generate
    from .rogueweatherlocal import SUPPORTED_TYPES
    zone = current['player']['cursor']['zone']
    layout = private.get('zoneLayouts', {}).get(str(zone)) or {}
    protected = [layout.get('entrance'), layout.get('exit'), *layout.get('exits', [])]
    generate(current, load_roguelike_topic(), zone, private, rng=rng,
             supported_types=SUPPORTED_TYPES, protected=[key for key in protected if key])


def _advance(current, detail, private, rng, *, now=0, module_config=None,
             defer_pursuit=False):
    if current['player'].get('pending') and current['player']['pending'][0]['type'] == 'CHANGE_COPPER':
        private['copperAdvance'] = deepcopy(current['player']['cursor'])
        current['player']['state'] = 'PENDING'
        return
    if private.get('roamingReward'):
        from .rogue6roaming import victory as roaming_victory
        reward_context = private['roamingReward']
        if (current['player']['cursor']['zone'] != reward_context['zone']
                or not roaming_victory(current, private, reward_context['node'],
                                      reward_context['stageId'])):
            raise ValueError('流窜居民领奖上下文不一致')
        private.pop('roamingReward')
    if private.get('blackBirthReward'):
        from .rogue6ordinary import finish_event_reward
        finish_event_reward(current, private)
    if private.get('ordinaryEventBattleReward'):
        from .rogue6eventcombat import finish_reward
        finish_reward(current, private)
    if private.pop('pursuitVictory', False):
        from .roguepursuit import restore, record_victory
        context = restore(current, private)
        if context is None:
            raise ValueError('追猎结算上下文缺失，未推进探索')
        record_victory(current, detail, private, private.pop('pursuitFinishedAt'), context)
        zone = context['zone']
        current['player']['state'] = 'WAIT_MOVE'
        if zone < 5 and f'zone_{zone + 1}' in detail['zones']:
            from .rogueweather import queue_pursuit_weather
            queue_pursuit_weather(current, detail, private, zone + 1)
            _enter_next_zone(current, detail, private, zone + 1, rng,
                             now=now, module_config=module_config)
        elif zone == 5 and _enter_ending_extension(
                current, detail, private, rng, now=now, module_config=module_config):
            pass
        else:
            private['routeComplete'] = True
            current['player']['state'] = 'WAIT_MOVE'
        return
    cursor = current['player']['cursor']
    origin_zone = cursor['zone']
    key, node = _node(current, cursor['position'])
    shortcut_carry = private.get('evacuateCarry')
    if shortcut_carry is not None and node.get('type') != 16777216:
        raise ValueError('险路小径传承与当前位置不一致')
    if current['game']['theme'] == 'rogue_1' and node.get('type') == 128:
        roguephantom.on_entertainment_leave_capsule(current, private, rng=rng or random.SystemRandom())
    if current['game']['theme'] == 'rogue_6':
        from .rogueportal import on_complete
        on_complete(current, private, key)
    cleared = private.setdefault('cleared', {}).setdefault(str(cursor['zone']), [])
    if key not in cleared:
        cleared.append(key)
        if current['game']['theme'] == 'rogue_3':
            from .roguetotem import on_node_complete as totem_node_complete
            totem_node_complete(current, detail, module_config, private, key, now=now, rng=rng)
        if current['game']['theme'] == 'rogue_4':
            from .roguesarkaz import on_node_complete as sarkaz_node_complete
            sarkaz_node_complete(current, module_config, node.get('type'), detail=detail, rng=rng)
        if current['game']['theme'] == 'rogue_5':
            from .roguecopper import on_node_finish
            on_node_finish(current, detail, module_config, private,
                receipt=f"{cursor['zone']}/{key}", node_type=node.get('type'))
            if current['player']['property']['hp']['current'] <= 0:
                from .rogueending import prepare
                private['runFailed'] = True
                prepare(current, private, now=now, success=False)
                return
        if current['game']['theme'] == 'rogue_6':
            if 'rogue_6_bubble_07' in (node.get('attach') or []):
                from .rogueacquisition import grant_pool
                grant_pool(current, detail, module_config, 'pool_scrap_7', 1,
                           now=now, rng=rng)
            from .rogueweatherlocal import complete_source
            complete_source(current, detail, private, key, now=now, rng=rng)
            node['visibility'] = 0
    grid = _grid(current, cursor['zone'])
    if grid and key in grid['nodes']:
        # RECURSIVE=1 preserves shops on the map; FINISHED=2 hides one-offs.
        grid['nodes'][key]['state'] = 1 if node.get('type') in (8, 4096, 2097152) else 2
    current['player']['state'] = 'WAIT_MOVE'
    from .rogueending45 import on_node_cleared as cleared45
    outcome45 = cleared45(current, detail, module_config, private, key, now=now, rng=rng)
    if outcome45 in ('handled', 'terminal'):
        return
    layout = private.get('zoneLayouts', {}).get(str(cursor['zone']), {})
    exit_keys = layout.get('exits') or ([layout['exit']] if layout.get('exit') else [])
    is_exit = key in exit_keys if exit_keys else not node['next']
    if current['game']['theme'] == 'rogue_3':
        from .roguemix23 import leave_sami_portal_if_exit
        if leave_sami_portal_if_exit(current, private, key, is_exit):
            return
    if current['game']['theme'] == 'rogue_5':
        from .roguejieyuan import on_sky_node_complete
        if on_sky_node_complete(current, detail, module_config, private, key, now=now, rng=rng):
            return
    ending2_boss_node = ((private.get('ending2Boss') or {}).get('node') == key)
    from .rogue6ending2 import after_node_cleared
    ending2_complete = after_node_cleared(current, detail, private, key)
    from .rogue6ending3 import after_node_cleared as after_ending3_node_cleared
    ending3_complete = after_ending3_node_cleared(current, detail, private, key)
    from .rogue6ending4 import after_node_cleared as after_ending4_node_cleared
    ending4_complete = after_ending4_node_cleared(current, detail, private, key)
    from .rogue1ending2 import after_node_cleared as after_phantom_ending2_node
    phantom_ending2_complete = False
    if current['game']['theme'] == 'rogue_1' and not roguephantom.final_boss(current):
        phantom_ending2_complete = after_phantom_ending2_node(current, detail, private, key)
    if current['game']['theme'] == 'rogue_1' and is_exit and cursor['zone'] == 6:
        if private.get('phantomFinalVictory') != [key, node.get('stage')] or node.get('stage') not in ('ro1_b_8','ro1_b_9'):
            raise ValueError('渴欲大厅缺少对应首领胜利记录')
        current['player']['toEnding'] = 'ro_ending_4' if node['stage']=='ro1_b_9' else 'ro_ending_3'
        current['player']['chgEnding'] = True
    from .roguealtendings import after_node_cleared as after_alt_ending_node
    alt_ending_complete = after_alt_ending_node(current, detail, private, key)
    from .roguealtendings import continues_after_zone as alt_continues_after_zone
    if (current['game']['theme'] == 'rogue_6' and cursor['zone'] in (3, 5)
            and node.get('type') == 4 and not ending2_boss_node):
        # Also repair progression for the previous layout's nonterminal boss.
        is_exit = True
    if ending2_complete or ending3_complete or ending4_complete or phantom_ending2_complete or alt_ending_complete:
        private['routeComplete'] = True
    elif is_exit and cursor['zone'] < 5 and f"zone_{cursor['zone'] + 1}" in detail['zones']:
        _enter_next_zone(current, detail, private, cursor['zone'] + 1, rng,
                         now=now, module_config=module_config)
    elif is_exit and cursor['zone'] == 5:
        if not _enter_ending_extension(current, detail, private, rng,
                                       now=now, module_config=module_config):
            private['routeComplete'] = True
    elif is_exit and alt_continues_after_zone(current):
        if current['game']['theme'] in ('rogue_4', 'rogue_5') and outcome45 != 'continue':
            raise ValueError('额外结局层缺少当前首领胜利记录')
        _enter_ending_extension(current, detail, private, rng,
                                now=now, module_config=module_config)
    elif is_exit:
        if layout.get('version') in ('evidenced_ending_columns_v1', 'ending45_extension_v1',
                                     'ending3_linear_v1', 'ending4_linear_v2'):
            raise ValueError('额外结局层缺少当前首领胜利记录')
        private['routeComplete'] = True
    if shortcut_carry is not None:
        destination = current['player']['cursor']['zone']
        if not is_exit or origin_zone not in (2, 4) or destination not in (origin_zone, origin_zone + 1):
            raise ValueError('险路小径未能进入有效的下一探索区域')
        from .rogue6evacuate import take_carry
        steps = take_carry(private, zone=origin_zone, node=key)
        new_grid = current['module']['gridZone']
        new_grid['stepRemain'] += steps
        if new_grid['stepRemain'] > 0:
            new_grid['needConfirmStepZero'] = False
    if (current['game']['theme'] == 'rogue_6' and is_exit
            and node.get('type') in (8388608, 16777216)
            and type(origin_zone) is int and 1 <= origin_zone <= 5
            and current['player']['cursor']['zone'] > origin_zone
            and type(current['game'].get('modeGrade')) is int
            and current['game']['modeGrade'] >= 9
            and 'rogue_6_difficulty_3' in (private.get('outerUnlocked') or [])):
        # 胎生 only grants this after a real exit into a later area, not on
        # pursuit, portal return, a same-floor recollection or final ending.
        hp = current['player']['property']['hp']
        hp['max'] += 2
        hp['current'] += 2
    # 路线主题（rogue_1–rogue_5）均已收窄至 5–6 列平面图，战后/事件收尾必须保留真实
    # 当前格位，否则客户端只开放 cursor.position 的 next 邻接列，导致无法推进到下一关。
    if not defer_pursuit and not private.get('routeComplete') and (private.get('portal') or current['player']['cursor']['zone'] < 6):
        _maybe_pursuit(current, detail, private, rng)


def _floor_effects(current, detail, private, zone, rng, now, config):
    game = current['game']
    theme = game['theme']
    if game.get('mode') != 'NORMAL' or theme not in ('rogue_2', 'rogue_4'):
        return
    if theme == 'rogue_2' and zone >= 2 and zone not in private.get('mutationFloors', []):
        from .roguenumeric23 import _held_buffs, _board
        from .rogueending23 import apply_immediate_mutation
        for buff in _held_buffs(current, detail):
            if buff.get('key') == 'zone_into_mutation':
                apply_immediate_mutation(current, detail, int(_board(buff)['count']), private=private, rng=rng)
        private.setdefault('mutationFloors', []).append(zone)
    threshold = 2 if theme == 'rogue_2' else 17
    if zone != 3 or game.get('modeGrade', 0) < threshold or private.get('thirdFloorCurse'):
        return
    from .rogueengine import add_relic
    from .roguerewards import curse_pool
    pool = curse_pool(current, detail, exclude_used=True)
    if pool:
        selected = rng.choice(pool)
        add_relic(current, detail, selected, now, module_config=config, rng=rng)
        private['thirdFloorCurse'] = selected
    else:
        private['thirdFloorCurse'] = True


def _enter_next_zone(current, detail, private, next_zone, rng, *, now=0, module_config=None):
    """The actual one-shot Recollection relic reenters this region once."""
    zone = current['player']['cursor']['zone']
    repeat = next((r for r in current['inventory']['relic'].values()
                   if r['id'] == 'rogue_6_relic_artifact_5' and not r.get('used')), None)
    from_memory = False
    if current['game']['theme'] == 'rogue_6' and repeat is not None:
        repeat['used'] = True
        if private.get('pursuitWeatherNextZone') == next_zone:
            # Recollection replaces the upcoming map with a fresh visit to
            # this region; do not leave a one-shot bonus for a later map.
            private['pursuitWeatherNextZone'] = zone
        next_zone = zone
        from_memory = True
        # This is a new visit to a region, not reentering an existing shop.
        # Old shop instances must not survive a newly generated same-ID map.
        for field in ('shops', 'shopMeta', 'employShops'):
            cache = private.get(field, {})
            for key in list(cache):
                if key.startswith(f'{zone}/'):
                    del cache[key]
        private['reenteredZone'] = True
        private.setdefault('roamingResidents', {}).pop(str(zone), None)
        private.setdefault('ending4Sunpaths', {}).pop(str(zone), None)
    if current['game']['theme'] == 'rogue_6':
        from .rogue6special import return_expeditions
        return_expeditions(current, detail, module_config, private, now=now, rng=rng)
    elif current['game']['theme'] in ('rogue_2', 'rogue_3', 'rogue_4', 'rogue_5'):
        from .rogueclassicspecial import return_expeditions as return_classic_expeditions
        return_classic_expeditions(current, detail, module_config, private, now=now, rng=rng)
    if current['game']['theme'] == 'rogue_1':
        roguephantom.leave_floor_variations(current, private)
    _make_zone(current, detail, private, next_zone, rng,
               module_config=module_config, from_memory=from_memory)
    _on_floor_enter(current, detail, private, next_zone, rng, now, module_config)


def _on_floor_enter(current, detail, private, next_zone, rng, now, module_config):
    _floor_effects(current, detail, private, next_zone, rng, now, module_config)
    if current['game']['theme'] == 'rogue_1':
        from .roguephantom import clear_capsule, grade_grants, on_zone_enter
        clear_capsule(current)
        on_zone_enter(current, detail)
        grade_grants(current, detail, private, next_zone, now, rng)
    elif current['game']['theme'] == 'rogue_2' and next_zone >= 2:
        from .roguemix23 import start_san_check
        start_san_check(current, detail, module_config, private, rng=rng)
    elif current['game']['theme'] == 'rogue_3' and next_zone >= 2:
        from .roguemix23 import trigger_sami_predict
        trigger_sami_predict(current, detail, module_config, rng=rng)
    elif current['game']['theme'] == 'rogue_4':
        from .roguereliceffects import enter_sarkaz
        enter_sarkaz(current, detail, module_config, private, next_zone, rng, now)
    elif current['game']['theme'] == 'rogue_5':
        from .roguejieyuan import activate_wrath_on_zone
        activate_wrath_on_zone(current, module_config, next_zone, rng=rng)


def _maybe_pursuit(current, detail, private, rng):
    if current['game']['theme'] == 'rogue_6':
        if private.get('portal'):
            from .rogueportal import maybe_return
            maybe_return(current, private)
            return
        from .roguepursuit import prepare
        pursuit = prepare(current, detail, private, rng)
        if pursuit:
            _prepare_battle_node(current, detail, private, *pursuit)


def _scene_content(scene_id, choice_ids, detail, *, current=None, rng=None):
    if scene_id not in detail.get('choiceScenes', {}):
        raise ValueError('事件场景不属于当前主题')
    if (not isinstance(choice_ids, list) or not choice_ids
            or any(not isinstance(cid, str) or cid not in detail['choices'] for cid in choice_ids)):
        raise ValueError('事件后续选项配置无效')
    if (current is not None and current.get('game', {}).get('theme') == 'rogue_1'
            and scene_id in ('scene_exchange_enter', 'scene_6_1')):
        leave = 'choice_exchange_6'
        candidates = [cid for cid in choice_ids if cid != leave]
        sampled = (rng or random.SystemRandom()).sample(candidates, 3)
        choice_ids = [cid for cid in choice_ids if cid == leave or cid in sampled]
    enabled = dict.fromkeys(choice_ids, True)
    if current is not None and current.get('game', {}).get('theme') == 'rogue_2':
        from .rogueincidents import water_cost_rule
        from .roguerewards import curse_pool
        rules = _event_choices()['rogue_2']['choices']
        prop = current['player']['property']
        module = current.get('module') or {}
        for cid in choice_ids:
            rule = water_cost_rule(detail, cid, rules.get(cid) or {})
            if cid in ('choice_ro2_10_2', 'choice_ro2_11_1') and not curse_pool(current, detail):
                enabled[cid] = False
                continue
            lose = rule.get('lose') or {}
            if not isinstance(lose, dict):
                continue  # Relic payments are checked separately below.
            gold, hp, hope = _event_price(prop, 'rogue_2', cid, lose)
            costs = rule.get('m_lose') or {}
            enabled[cid] = (gold <= prop['gold'] and (not hp or hp < prop['hp']['current'])
                            and hope <= prop['population']['max'] - prop['population']['cost']
                            and _as_int(costs.get('dice')) <= (module.get('dice') or {}).get('count', 0)
                            and (costs.get('san') or {}).get('sanity', 0) <= (module.get('san') or {}).get('sanity', 0))
    if current is not None and scene_id == 'scene_ro2_blood2_enter' and 'choice_ro2_blood2_1' in enabled:
        enabled['choice_ro2_blood2_1'] = sum(
            row.get('id') == 'rogue_2_relic_grace_76' and not row.get('used')
            for row in current['inventory']['relic'].values()) == 1
    if current is not None and current.get('game', {}).get('theme') == 'rogue_1':
        rules = _event_choices()['rogue_1']['choices']
        prop = current['player']['property']
        for cid in choice_ids:
            gold, hp, hope = _event_price(prop, 'rogue_1', cid, (rules.get(cid) or {}).get('lose') or {})
            enabled[cid] = (gold <= prop['gold'] and hp < prop['hp']['current']
                            and hope <= prop['population']['max'] - prop['population']['cost']
                            and all(roguephantom.PREFIX + suffix in roguephantom.held(current)
                                    for suffix in roguephantom.REQUIRED.get(cid, ())))
    return {'scene': {'id': scene_id, 'choices': enabled,
                      'choiceAdditional': {cid: {'rewards': [], 'costs': []} for cid in choice_ids}},
            'popReport': False, 'done': False}


def _fail_protection(current, detail, private, node_type, stage_id, *, boss_pursuit=False):
    from .rogueimmediate import board
    stage = (detail.get('stages') or {}).get(stage_id)
    if node_type is None:
        cursor = current['player']['cursor']
        zone = current['map']['zones'].get(str(cursor['zone'])) or {}
        position = cursor.get('position')
        if isinstance(position, dict):
            node_type = (zone.get('nodes', {}).get(_key(position)) or {}).get('type')
    if (not stage or node_type in (None, 4) or stage.get('isBoss') or boss_pursuit
            or (private.get('pursuit') or {}).get('boss')):
        return None
    relics = current['inventory']['relic']
    for index in sorted(relics):
        owned = relics[index]
        if not isinstance(owned, dict) or owned.get('used') or owned.get('count', 1) == 0:
            continue
        definition = detail['relics'].get(owned.get('id')) or {}
        for buff in definition.get('buffs') or ():
            if buff.get('key') == 'battle_fail_protect':
                fields = board(buff)
                if 'portal' not in fields and fields.get('hp', 0) > 0:
                    return owned, int(fields['hp'])
    return None


def _prepare_battle_node(current, detail, private, key, node, *,
                         stage_id=None, roaming_resident=False):
    from .roguealtendings import sync_boss_nodes as sync_alt_boss_nodes
    sync_alt_boss_nodes(current, detail, private)
    stage_id = stage_id or node.get('stage')
    from .roguealtendings import validate_preparation as validate_alt_preparation
    validate_alt_preparation(current, private, stage_id)
    if not isinstance(stage_id, str) or not stage_id:
        raise ValueError('战斗节点缺少有效关卡，未准备战斗')
    current['player']['state'] = 'PENDING'
    dice_buffs, dice_roll, battle_sanity = ([], [], 0)
    if current['game']['theme'] == 'rogue_2':
        from .roguemix23 import battle_dice_setup
        dice_buffs, dice_roll, battle_sanity = battle_dice_setup(current, detail)
    current['player']['pending'] = [{'type': 'BATTLE', 'content': {'battle': {
        'isFailProtect': bool(_fail_protection(current, detail, private, node['type'], stage_id)),
        'state': 0, 'chestCnt': NATURAL_VISITOR_COUNT, 'goldTrapCnt': 0, 'diceRoll': dice_roll, 'boxInfo': {},
        'enemyHpInfo': {},
        'tmpChar': [], 'sanity': battle_sanity, 'unKeepBuff': _buffs(current, detail, stage_id, private=private) + _arrival_buffs(current, private) + dice_buffs},
        'done': False, 'popReport': False}}]
    private['preparedNode'] = key
    private['preparedStageId'] = stage_id
    private['preparedRoamingResident'] = bool(roaming_resident)
    grid = _grid(current, current['player']['cursor']['zone'])
    if grid:
        grid['nodes'][key]['state'] = 1


def _shop_key(current):
    cursor = current['player']['cursor']
    return f"{cursor['zone']}/{_key(cursor['position'])}"


def _cache_shop(current, private, shop):
    from .rogueshop import cache_shop
    cache_shop(current, private, shop)


def _open_node(current, detail, node, now, rng, *, module_config=None, private=None,
               user=None, topic_table=None, characters=None):
    """进入商店、休整或事件时挂起对应原生 pending。

    返回 True 表示已经挂起交互事件，调用方**不要**立刻推进楼层——
    等客户端退出商店（/rlv2/leaveShop）时再推进。
    """
    from .roguealtendings import open_node as open_alt_ending_node
    if open_alt_ending_node(current, detail, private, node):
        return True
    node_type = node.get('type') or 0
    theme = current['game']['theme']
    if theme == 'rogue_6' and node_type == 16777216:
        from .rogue6evacuate import open_node
        # Repair an old/synthetic map containing a valid shortcut without
        # disturbing its existing terminal or other map nodes.
        zone = current['player']['cursor']['zone']
        key = _key(node['pos'])
        layout = private.setdefault('zoneLayouts', {}).setdefault(str(zone), {})
        exits = layout.setdefault('exits', [layout['exit']] if layout.get('exit') else [])
        if key not in exits:
            exits.append(key)
        open_node(current, detail, private, rng)
        return True
    if theme == 'rogue_6' and node_type == 262144:
        from .rogueportalduel import open_node as open_duel_node
        return open_duel_node(current, detail, private, node, rng)
    if theme == 'rogue_6' and node_type == 33554432:
        from .rogueemploy import open_shop
        if user is None or topic_table is None:
            raise ValueError('应急助力缺少账号或主题数据，未开启商店')
        open_shop(user, current, detail, private, topic_table, characters or {}, rng=rng)
        grid = _grid(current, current['player']['cursor']['zone'])
        if grid:
            grid['nodes'][_key(current['player']['cursor']['position'])]['state'] = 1
        from .rogueshop import synchronize_content
        synchronize_content(current)
        return True
    if theme == 'rogue_6' and node_type in (1024, 2048):
        from .rogue6special import open_node
        open_node(current, detail, module_config, private, node_type)
        return True
    if theme == 'rogue_6' and node_type == 8192:
        from .rogueportal import open_portal
        open_portal(current, detail, module_config, private, rng)
        return True
    if theme == 'rogue_6' and node_type == 8388608:
        from .rogue6exit import open_exit
        open_exit(current, detail, private)
        return True
    if theme == 'rogue_6' and node_type in (32768, 65536):
        from .rogue6sunpath import open_button as open_sunpath_button
        if open_sunpath_button(current, detail, private, node):
            return True
        from .rogue6ending4 import open_node as open_ending4_node
        if open_ending4_node(current, detail, private, node):
            return True
        from .rogue6ending3 import open_node as open_ending3_node
        if open_ending3_node(current, detail, private, node):
            return True
        from .rogue6ending2 import open_node
        if not open_node(current, detail, private, node,
                         module_config=module_config, rng=rng):
            raise ValueError('黑流树海命运所指节点未就绪，未消耗行动力')
        return True
    if theme == 'rogue_6' and node_type in (16, 32, 512):
        if node_type == 32:
            from .rogue6ending4scenes import open_cartography_node
            if open_cartography_node(current, detail, private, node):
                return True
        from .rogue6events import open_event
        if not open_event(current, detail, node_type, rng=rng, private=private, module_config=module_config):
            raise ValueError('黑流树海节点场景未就绪，未消耗行动力')
        if node_type == 16 and 'rogue_6_outbuff_31' in ((private or {}).get('outerUnlocked') or []):
            hp = current['player']['property']['hp']
            hp['current'] = min(hp['max'], hp['current'] + 3)
        return True
    if theme == 'rogue_1' and node_type in (16,64,128):
        roguephantom.open_scene(current, detail, node_type, rng, private=private, now=now)
        return True
    if theme == 'rogue_3' and node_type == 8192:
        from .roguemix23 import open_sami_portal_node
        if open_sami_portal_node(current, detail, private, rng=rng):
            return True
    if theme == 'rogue_4' and node_type == 131072:
        from .roguesarkaz import open_alchemy_node
        if open_alchemy_node(current, module_config, rng=rng, now=now):
            return True
    if theme == 'rogue_5' and node_type == 1048576:
        from .roguejieyuan import enter_sky_zone
        if enter_sky_zone(current, detail, private, rng=rng):
            return True
    if theme in ('rogue_2', 'rogue_3', 'rogue_4', 'rogue_5') and node_type in (1024, 2048):
        from .rogueclassicspecial import open_node as open_classic_special
        if open_classic_special(current, detail, module_config, private, node_type):
            return True
    if theme in ('rogue_2', 'rogue_3', 'rogue_4', 'rogue_5') and node_type in (16, 512):
        from .rogueclassicrooms import open_room
        open_room(current, detail, module_config, private, node_type, rng)
        return True
    if node_type == 128 and theme != 'rogue_6':
        from .rogueclassicspecial import _pending_scene
        entries = [sid for sid in detail['choiceScenes'] if '_ent' in sid[:-6] and sid.endswith('_enter')]
        current['player']['pending'].insert(0, _pending_scene(detail, rng.choice(entries), {'choice_leave': True}))
        current['player']['state'] = 'PENDING'
        return True
    if node_type in (32, 256) and theme != 'rogue_6':
        from . import rogueincidents
        scenes = {sid: choices for sid, choices in _event_scenes(theme).items()
                  if sid in detail['choiceScenes'] and choices and any(cid != 'choice_leave' for cid in choices)
                  and all(cid.startswith('choice_' + sid[6:-6] + '_') and cid in detail['choices']
                          for cid in choices)}
        if theme == 'rogue_1':
            roguephantom.on_incident_enter_capsule(current, detail, private, rng=rng, now=now)
            hp = current['player']['property']['hp']
            if hp['current'] >= hp['max']:
                scenes.pop('scene_hp_enter', None)
            special = rogueincidents.phantom_route(current, detail, private, user, scenes, rng,
                                                  _event_choices()[theme]['enter'])
            if special:
                scenes = special
        while scenes:
            sid = (roguephantom.incident(current, private, scenes, rng, user)
                   if theme == 'rogue_1' else rng.choice(sorted(scenes)))
            choices = scenes.pop(sid)
            if theme in rogueincidents.ENTRIES:
                pending = rogueincidents.scene(current, detail, module_config, private, sid, choices, rng=rng)
                if not pending:
                    continue
            else:
                content = _scene_content(sid, choices, detail, current=current, rng=rng)
                pending = {'type': 'SCENE', 'content': content}
            current['player']['pending'].insert(0, pending)
            current['player']['state'] = 'PENDING'
            return True
        raise ValueError('当前主题缺少有效的不期而遇入口')
    if node_type in (8, 4096, 2097152):
        if theme == 'rogue_6' and module_config is not None:
            from .rogue6nodes import on_nature_event, apply_shop_entry_rewards
            from .rogueshop import shop_key as _shop_key_of
            if node_type in (4096, 2097152):
                on_nature_event(current, detail, module_config, 'shop')
            from .roguegifts import record_terminal_shop
            record_terminal_shop(current, detail, module_config, private, node_type,
                                 _shop_key_of(current), now=now, rng=rng)
            apply_shop_entry_rewards(current, detail, module_config, node_type,
                                     now=now, private=private,
                                     shop_key=_shop_key_of(current))
        from .rogueshop import open_shop, pending_type
        shop = open_shop(current, detail, private, node_type, rng=rng, module_config=module_config)
        grid = _grid(current, current['player']['cursor']['zone'])
        if grid:
            grid['nodes'][_key(current['player']['cursor']['position'])]['state'] = 1
        event_type = pending_type(current, node_type)
        shop_field = 'battleShop' if event_type == 'BATTLE_SHOP' else 'shop'
        current['player']['pending'].insert(0, {'type': event_type, 'content': {
            shop_field: shop, 'popReport': False, 'done': False}})
        from .rogueshop import synchronize_content
        synchronize_content(current)
        current['player']['state'] = 'PENDING'
        return True
    if theme != 'rogue_6':
        raise ValueError(f'经典节点没有可用的原生事件，未推进: {theme}/{node_type}')
    return False


def finish_stash_node(current, detail, private, rng, now, config):
    origin = private.pop('stashOrigin', None)
    if origin is not None and origin != current['player']['cursor']:
        raise ValueError('留存招募位置已变化')
    current['player']['state'] = 'WAIT_MOVE'
    if origin is not None:
        _advance(current, detail, private, rng or random.SystemRandom(), now=now, module_config=config)


def _enter_node(current, detail, node, now, rng, *, private=None, module_config=None):
    """走进非战斗节点时的即时收益。

    已有场景的商店/事件先由 _open_node 接管；没有完整场景机制的节点
    使用明确的离线兼容收益，藏品格只抽普通正向藏品候选。
    """
    node_type = node.get('type') or 0
    prop = current['player']['property']
    theme = current['game']['theme']
    gained = []
    if node_type & 64 or node_type & 512:              # 藏品
        from .rogueengine import add_relic
        from .roguerewards import relic_pool, unlocked_relic_ids
        unlocked = unlocked_relic_ids(private)
        pool = relic_pool(current, detail, unlocked_ids=unlocked)
        if pool:
            relic_id = rng.choice(pool)
            index = add_relic(current, detail, relic_id, now, module_config=module_config,
                              rng=rng, unlocked_ids=unlocked)
            if index is not None:
                gained.append({'id': relic_id, 'type': 'RELIC'})
    elif node_type & 8 or node_type & 4096:            # 商店
        prop['gold'] += GOLD_PER_SHOP
        gained.append({'id': f'{theme}_gold', 'type': 'GOLD', 'count': GOLD_PER_SHOP})
    elif node_type & 16:                               # 休息
        healed = min(HEAL_PER_REST, max(0, prop['hp']['max'] - prop['hp']['current']))
        prop['hp']['current'] += healed
        if healed:
            gained.append({'id': f'{theme}_hp', 'type': 'HP', 'count': healed})
        else:
            # 满血时休息不该白跑，改为换资源。
            prop['gold'] += GOLD_PER_SHOP // 2
            gained.append({'id': f'{theme}_gold', 'type': 'GOLD',
                           'count': GOLD_PER_SHOP // 2})
    elif node_type & 32 or node_type & 128:            # 事件 / 娱乐
        prop['gold'] += GOLD_PER_SHOP // 2
        gained.append({'id': f'{theme}_gold', 'type': 'GOLD', 'count': GOLD_PER_SHOP // 2})
    return gained


def _buffs(current, detail, stage_id=None, *, private=None):
    from .roguebuffs import build_battle_buffs
    from .rogueportal import battle_buffs
    buffs = build_battle_buffs(current, detail, stage_id=stage_id, private=private) + battle_buffs(current)
    from .roguealtendings import battle_buffs as alt_ending_buffs
    buffs += alt_ending_buffs(current)
    if current.get('game', {}).get('theme') == 'rogue_3':
        from .roguetotem import battle_buffs as totem_battle_buffs
        buffs += totem_battle_buffs(current, private)
    if current.get('game', {}).get('theme') == 'rogue_4':
        from .roguesarkaz import battle_buffs as sarkaz_battle_buffs
        buffs += sarkaz_battle_buffs(current)
    if current.get('game', {}).get('theme') == 'rogue_5':
        from .roguecopper import battle_buffs as copper_battle_buffs
        from .roguejieyuan import battle_buffs as wrath_battle_buffs
        from .mailcore import load_roguelike_topic
        buffs += copper_battle_buffs(current, detail,
            load_roguelike_topic()['modules']['rogue_5'], stage_id)
        buffs += wrath_battle_buffs(current)
    if current['game']['theme'] == 'rogue_6' and isinstance(private, dict):
        from .rogue6utopia import battle_buffs as utopia_battle_buffs
        buffs += utopia_battle_buffs(current, stage_id=stage_id)
        from .rogueweathereffects import battle_buffs as weather_battle_buffs
        buffs += weather_battle_buffs(current, stage_id=stage_id)
        from .rogueweathercombat import battle_buffs as weather_combat_buffs
        buffs += weather_combat_buffs(current, stage_id=stage_id)
        from .roguescrapbattle import battle_buffs as scrap_battle_buffs
        buffs += scrap_battle_buffs(current)
        from .roguevisitorrewards import battle_buffs as explorer_battle_buffs
        buffs += explorer_battle_buffs(current, detail, private)
        from .rogue6ending3 import battle_buffs as ending3_battle_buffs
        buffs += ending3_battle_buffs(detail, private, stage_id)
    return buffs


def _arrival_buffs(current, private):
    arrival = private.get('vehicleArrival') or {}
    cursor = current['player']['cursor']
    if arrival.get('zone') == cursor['zone'] and arrival.get('position') == cursor['position']:
        return deepcopy(arrival.get('battleBuffs', []))
    return []


def _vehicle_travel(current, detail, module_config, private, body, now, rng):
    """A vehicle jumps directly; walking alone traverses completed edges."""
    if current['game']['theme'] != 'rogue_6':
        return None
    from .roguevehicles import plan_move, consume_move
    position = body.get('to')
    route = body.get('route')
    if route is not None:
        nodes = current['map']['zones'][str(current['player']['cursor']['zone'])]['nodes']
        if not isinstance(route, list) or not route or not isinstance(route[-1], str) or route[-1] not in nodes:
            raise ValueError('加工品目标路线无效')
        position = nodes[route[-1]]['pos']
    plan = plan_move(current, detail, module_config, position, rng=rng)
    if plan is None:
        private.pop('vehicleArrival', None)
        return None
    from .rogue6sunpath import record_vehicle_transfer
    record_vehicle_transfer(current, private, plan['position'])
    effect = consume_move(current, detail, module_config, plan)
    # The wheel triggers on exhausted uses, not merely on every removal (some
    # other effects can break a vehicle early). The request guard owns retries;
    # this runs inside the same staged movement transaction as consumption.
    if effect['destroyed'] and plan['useCnt'] == 1:
        from .roguegifts import grant_pool
        for owned in list((current.get('inventory', {}).get('relic') or {}).values()):
            if not isinstance(owned, dict) or owned.get('used'):
                continue
            definition = (detail.get('relics') or {}).get(owned.get('id')) or {}
            for buff in definition.get('buffs') or []:
                if buff.get('key') != 'immediate_reward_on_vehicle_broken':
                    continue
                pools = [row.get('valueStr') for row in buff.get('blackboard') or []
                         if row.get('key') == 'id']
                if pools != ['pool_scrap_3']:
                    raise ValueError('加工品耗尽奖励池配置无效')
                grant_pool(current, detail, module_config, pools[0], 1, now=now, rng=rng)
    # The consumed vehicle's actual stepCost is the debit. M12's later +3 AP
    # refund is separate and must not cancel the amount spent for mission credit.
    _record_move_ap_spent(current, private, effect.get('stepCost'))
    if effect['converted']:
        cleared = private.get('cleared', {}).get(str(plan['zone']), [])
        if plan['key'] in cleared:
            cleared.remove(plan['key'])
        cache_key = f"{plan['zone']}/{plan['key']}"
        private.get('shops', {}).pop(cache_key, None)
        private.get('shopMeta', {}).pop(cache_key, None)
    key, node = _node(current, plan['position'])
    _portal_move_tick(current, detail, private, rng, key)
    _nature_move(current, detail, module_config, node, private)
    from uuid import uuid4
    receipt = uuid4().hex
    from .roguecultivation import on_vehicle_arrival
    # A roaming resident temporarily overlays the node with a battle, but
    # concept activations use the underlying node type. See the fixed PRTS
    # Black-Flow node description referenced by the local ecology audit.
    effects = on_vehicle_arrival(current, detail, module_config, private,
        node_type=node['type'], now=now,
        receipt_id=receipt, using_vehicle=True,
        rng=rng, move_ids=tuple(module_config['scrap']['moveScrapData']))
    if effects['revealed']:
        from .rogue6nodes import on_nature_event
        on_nature_event(current, detail, module_config, 'reveal',
                        revealed_count=effects['revealed'])
    from .rogueexploration import reveal_after_vehicle
    reveal_after_vehicle(current, detail, module_config, rng)
    private['vehicleArrival'] = {'receipt': receipt, 'zone': plan['zone'],
        'position': deepcopy(plan['position']), 'battleBuffs': effects['battleBuffs']}
    return plan['position']


def _nature_move(current, detail, module_config, node, private):
    if current['game']['theme'] == 'rogue_6':
        from .roguegifts import record_stamp_node, record_field_notes_node
        # A roaming resident can turn an otherwise nonbattle map node into a
        # real fight. Count the encountered content rather than its base icon.
        stage, roaming = _battle_stage(current, private, _key(node['pos']), node)
        relics = (current.get('inventory', {}).get('relic') or {}).values()
        held = {r.get('id') for r in relics if isinstance(r, dict) and not r.get('used')}
        if held.intersection({'rogue_6_relic_cargo_21', 'rogue_6_relic_cargo_14'}):
            if 'rogue_6_relic_cargo_21' in held and not stage:
                record_stamp_node(current, private, node['type'])
            if 'rogue_6_relic_cargo_14' in held and not roaming:
                record_field_notes_node(current, private, node['type'])
        from .rogueexploration import reveal
        reveal(current, node['pos'], 1, detail=detail, config=module_config)
    if current['game']['theme'] == 'rogue_6' and module_config is not None:
        from .rogue6nodes import on_nature_event
        on_nature_event(current, detail, module_config, 'move',
                        node_type=134217728 if roaming else node['type'])
        from .rogueweathereffects import on_move as weather_on_move
        weather_on_move(current, detail, module_config, node['pos'])


def _scrap_quotes(current, detail, module_config):
    from .rogueshop import _quotes
    return _quotes(current, detail, module_config)


def _start(current, detail, private, body, now, *, module_config=None, rng=None, characters=None):
    from .roguepursuit import require_capacity
    require_capacity(current)
    queue = current['player']['pending']
    prepared = private.get('preparedNode')
    active_battle = private.get('battle') if isinstance(private.get('battle'), dict) else None
    cursor = current['player']['cursor']
    cursor_key = _key(cursor.get('position')) if isinstance(cursor.get('position'), dict) else None
    cleared_zone = private.get('cleared', {}).get(str(cursor.get('zone')), [])
    resuming_battle = (
        not prepared and len(queue) == 1 and queue[0]['type'] == 'BATTLE'
        and queue[0]['content']['battle'].get('state') == 1
        and active_battle is not None
        and active_battle.get('zone') == cursor.get('zone')
        and cursor_key is not None and active_battle.get('node') == cursor_key
        and cursor_key not in cleared_zone
    )
    if queue and not (prepared and len(queue) == 1 and queue[0]['type'] == 'BATTLE'
                      and queue[0]['content']['battle']['state'] == 0) and not resuming_battle:
        raise ValueError('请先完成当前招募或奖励流程')
    reusing_node = bool(prepared) or resuming_battle
    steps = 0
    vehicle = (_vehicle_travel(current, detail, module_config, private, body, now, rng)
               if not reusing_node else None)
    sunpath_transfer = None
    if not reusing_node and vehicle is None and 'route' in body:
        from .rogue6sunpath import route_transfer_target, commit_transfer
        sunpath_transfer = route_transfer_target(current, private, body['route'])
        if sunpath_transfer is not None:
            commit_transfer(private, sunpath_transfer)
    if vehicle is not None:
        position = vehicle
    elif sunpath_transfer is not None:
        position = sunpath_transfer['position']
    elif 'route' in body and not reusing_node:
        position, steps = _walk_route(current, private, body['route'],
                                     on_step=lambda n: _nature_move(current, detail, module_config, n, private),
                                     rng=rng, detail=detail)
    else:
        position = body.get('to') or cursor.get('position')
    if not reusing_node and vehicle is None and 'route' not in body:
        from .rogue6sunpath import transfer_target, commit_transfer
        sunpath_transfer = transfer_target(current, private, position)
        if sunpath_transfer is not None:
            position = sunpath_transfer['position']
            key, node = sunpath_transfer['key'], sunpath_transfer['node']
            steps = 0
            commit_transfer(private, sunpath_transfer)
    if prepared:
        if position != cursor.get('position'):
            raise ValueError('待开始战斗节点位置不匹配')
        key, node = _node(current, position)
        if key != prepared:
            raise ValueError('待开始战斗节点不匹配')
    elif resuming_battle:
        if position != cursor.get('position'):
            raise ValueError('未完成战斗节点位置不匹配')
        key, node = _node(current, position)
        if key != active_battle.get('node'):
            raise ValueError('未完成战斗节点不匹配')
    else:
        if sunpath_transfer is not None:
            key, node = sunpath_transfer['key'], sunpath_transfer['node']
        else:
            key, node = (_node(current, position) if vehicle is not None else
                         _reachable(current, private, position, for_battle=True))
        if vehicle is not None and key in cleared_zone:
            raise ValueError('该战斗节点已完成')
        if (sunpath_transfer is not None
                and sunpath_transfer.get('kind') == 'enter'
                and key in cleared_zone):
            raise ValueError('熄日余径入口战斗已完成，不能重复进入')
        if 'route' not in body and vehicle is None and sunpath_transfer is None:
            steps = 1
            _nature_move(current, detail, module_config, node, private)
    if prepared and private.get('preparedStageId'):
        stage_id = private['preparedStageId']
        roaming_resident = bool(private.get('preparedRoamingResident'))
    elif resuming_battle and active_battle.get('stageId'):
        stage_id = active_battle['stageId']
        roaming_resident = bool(active_battle.get('roamingResident'))
    else:
        stage_id, roaming_resident = _battle_stage(current, private, key, node)
    from .roguealtendings import validate_preparation as validate_alt_preparation
    validate_alt_preparation(current, private, stage_id)
    if body.get('stageId') != stage_id:
        raise ValueError('战斗关卡与当前节点不一致')
    squad = body.get('squad')
    slots = squad.get('slots') if isinstance(squad, dict) else None
    roster = current['troop']['chars']
    if not isinstance(slots, list) or not any(s is not None for s in slots):
        raise ValueError('请先招募并编入干员')
    from .rogueending45 import validate_squad
    validate_squad(current, private, stage_id, slots)
    if sum(s is not None for s in slots) > current['player']['property']['capacity']:
        raise ValueError('出战干员超过当前编队上限')
    for slot in slots:
        if slot is not None and (not isinstance(slot, dict) or str(slot.get('charInstId')) not in roster):
            raise ValueError('出战干员不属于当前肉鸽探索')
        if slot is not None and str(slot.get('charInstId')) in current['troop'].get('expedition', []):
            raise ValueError('干员正在先行探索，不可编入出战队伍')
    origin_position = deepcopy(cursor.get('position'))
    if not reusing_node and origin_position != position:
        _charge_classic_move(current, detail, module_config, private, position, rng)
    _move_cursor(current, position)
    if current['game']['theme'] == 'rogue_1' and not reusing_node:
        roguephantom.enter_node(current, detail, private, key, combat=True,
                                node_type=node.get('type', 0))
        roguephantom.on_move_variation(current, private)
    if not reusing_node and steps > 0 and 'route' not in body and vehicle is None:
        _portal_move_tick(current, detail, private, rng, key)
    spent_ap = _spend_grid_steps(current, steps)
    _record_move_ap_spent(current, private, spent_ap)
    if (current['game']['theme'] == 'rogue_6' and steps > 0
            and 'route' not in body and vehicle is None
            and origin_position != position):
        from .rogue6roaming import advance
        advance(current, private, rng or random.SystemRandom(),
                protected=[key])
    if current['game']['theme'] == 'rogue_6' and not resuming_battle:
        from .rogueexploration import arrive
        arrive(current, private, node, detail=detail, config=module_config)
    current['player']['state'] = 'PENDING'
    capsule_buffs = (roguephantom.capsule_battle_buffs(current, node_type=node['type'])
                     if current['game']['theme'] == 'rogue_1' else [])
    tmp_chars = (roguephantom.capsule_tmp_chars(current, detail, characters, rng=rng or random.SystemRandom())
                 if current['game']['theme'] == 'rogue_1' and node['type'] == 2 else [])
    dice_buffs, dice_roll, battle_sanity = ([], [], 0)
    if current['game']['theme'] == 'rogue_2':
        from .roguemix23 import battle_dice_setup
        dice_buffs, dice_roll, battle_sanity = battle_dice_setup(current, detail, module_config, rng=rng)
    current['player']['pending'] = [{'type': 'BATTLE', 'content': {'battle': {
        'isFailProtect': bool(_fail_protection(current, detail, private, node['type'], stage_id)),
        'state': 1, 'chestCnt': NATURAL_VISITOR_COUNT, 'goldTrapCnt': 0, 'diceRoll': dice_roll, 'boxInfo': {},
        'tmpChar': tmp_chars, 'sanity': battle_sanity,
        'unKeepBuff': _buffs(current, detail, stage_id, private=private) + _arrival_buffs(current, private) + capsule_buffs + dice_buffs,
        'seed': now % 2147483647}, 'done': False, 'popReport': False}}]
    prop = current['player']['property']
    private['battle'] = {'stageId': stage_id, 'zone': current['player']['cursor']['zone'],
                         'node': key, 'startedAt': now,
                         'life': prop['hp']['current'] + prop['shield'],
                         'nodeType': node['type'],
                         'isFailProtect': current['player']['pending'][0]['content']['battle']['isFailProtect'],
                         'roamingResident': roaming_resident}
    if current['game']['theme'] == 'rogue_4':
        from .roguesarkaz import apply_duel_inspiration
        private['battle']['gateSquad'] = [str(s['charInstId']) for s in slots if s is not None]
        apply_duel_inspiration(current, private['battle'], slots, active_battle if resuming_battle else None, rng)
    if current['game']['theme'] == 'rogue_1' and not resuming_battle:
        roguephantom.on_battle_start_capsule(current, private, node_type=node['type'])
        roguephantom.on_battle_start_variation(current, private)
        private['battle']['life'] = prop['hp']['current'] + prop['shield']
    if node['type'] == 262144:
        private['battle']['squadCharIds'] = list({roster[str(s['charInstId'])]['charId']
                                                 for s in slots if s is not None})
    if current['game']['theme'] == 'rogue_6':
        from .rogueemploy import deployed_mercenaries
        private['battle']['employedInstIds'] = deployed_mercenaries(current, squad)
    from .rogueequipment import battle_summary
    private['battle']['equipmentSummary'] = battle_summary(current, body)
    if private.get('pursuit'):
        private['battle']['pursuit'] = True
        private['battle']['bossPursuit'] = private['pursuit']['boss']
    if _arrival_buffs(current, private):
        private['battle']['arrivalReceipt'] = private['vehicleArrival']['receipt']
    private.pop('preparedNode', None)
    private.pop('preparedStageId', None)
    private.pop('preparedRoamingResident', None)
    grid = _grid(current, current['player']['cursor']['zone'])
    if grid:
        grid['nodes'][key]['state'] = 1


def settlement_fingerprint(user, body):
    decoded = decrypt_data(body.get('data'), user.get('pushFlags', {}).get('status'))
    return hashlib.sha256(json.dumps(decoded, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def _finish(user, current, detail, private, body, now, rng=None, *, module_config=None):
    rng = rng or random.SystemRandom()
    decoded = decrypt_data(body.get('data'), user.get('pushFlags', {}).get('status'))
    fingerprint = hashlib.sha256(json.dumps(decoded, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    if fingerprint in private.get('settlements', []):
        # Old battleReplays contain pending-page rows, not the top-level
        # CommonFinishBattleResponse rewards. Never send them as that type.
        # The router's request receipt replays the full response when the
        # request identity and resulting account state still match.
        return None, None
    active = private.get('battle')
    if not active or decoded.get('stageId') != active['stageId']:
        expected = active.get('stageId') if isinstance(active, dict) else None
        raise ValueError(f'结算与正在进行的肉鸽战斗不一致: expected={expected!r}, received={decoded.get("stageId")!r}')
    queue = current['player']['pending']
    if not queue or queue[0]['type'] != 'BATTLE':
        raise ValueError('当前没有待结算的肉鸽战斗')
    stats = (decoded.get('battleData') or {}).get('stats') or {}
    begin, end = stats.get('beginTs'), stats.get('endTs')
    if (type(begin) is not int or type(end) is not int or end < begin
            or begin < active['startedAt'] - 300):
        raise ValueError('结算时间不属于本次肉鸽战斗')
    left_hp = stats.get('leftHp')
    if current['game']['theme'] == 'rogue_2':
        from .roguemix23 import consume_battle_dice
        consume_battle_dice(current, detail, decoded)
    if type(left_hp) is not int or left_hp < 0:
        raise ValueError('真实结算缺少有效剩余生命，未修改探索')
    from .rogueportalduel import result as duel_result
    duel = duel_result(stats, decoded, active)
    if duel is None:
        from .rogueending45 import duel_result as result45
        duel = result45(stats, decoded, active)
    if duel is not None:
        if duel.get('ending45'):
            from .rogueending45 import duel_rewards
            duel_loot = duel_rewards(current, detail, module_config, duel, rng)
        else:
            from .rogueportalduel import rewards as duel_rewards
            from .roguerewards import unlocked_relic_ids
            duel_loot = duel_rewards(current, detail, module_config, duel, rng,
                                     unlocked_ids=unlocked_relic_ids(private))
    from . import enemyhandbook
    enemy_delta = enemyhandbook.merge_encounters(user, decoded)
    prop = current['player']['property']
    sky_battle = current['game']['theme'] == 'rogue_5' and private.get('skyReturn')
    damage = 0 if duel is not None or sky_battle else max(0, active['life'] - left_hp)
    absorbed = min(prop['shield'], damage)
    hp_damage = max(0, damage - absorbed)
    prop['shield'] -= absorbed
    prop['hp']['current'] = max(0, prop['hp']['current'] - damage + absorbed)
    success = (decoded.get('completeState') in (2, 3) and decoded.get('giveUp') == 0
               and decoded.get('interrupt') == 0 and prop['hp']['current'] > 0)
    if duel is not None:
        # A fair-duel defeat is a completed node, never a failed exploration.
        success = True
    if current['game']['theme'] == 'rogue_6':
        from .roguevisitorrewards import apply_explorer_events
        apply_explorer_events(private, stats, detail=detail)
    from .rogueemploy import dismiss_after_battle
    active['departedMercenaries'] = dismiss_after_battle(
        current, active.get('employedInstIds', []))
    queue.pop(0)
    private.setdefault('settlements', []).append(fingerprint)
    private['settlements'] = private['settlements'][-128:]
    private.pop('battle', None)
    arrival_receipt = active.get('arrivalReceipt')
    if arrival_receipt and (private.get('vehicleArrival') or {}).get('receipt') == arrival_receipt:
        private.pop('vehicleArrival', None)
    black_birth = False
    ordinary_event_battle = False
    from .roguechaos import battle_exp_multiplier, on_battle as on_collapse_battle
    collapse_exp_factor = battle_exp_multiplier(current, detail)
    if current['game']['theme'] == 'rogue_3':
        if module_config is None:
            from .mailcore import load_roguelike_topic
            module_config = load_roguelike_topic()['modules']['rogue_3']
        on_collapse_battle(current, detail, module_config, private, hp_damage, fingerprint, rng=rng)
    if current['game']['theme'] in ('rogue_2', 'rogue_3', 'rogue_4', 'rogue_5'):
        from .roguealtendings import on_battle as on_alt_ending_battle
        on_alt_ending_battle(current, detail, private,
                             node_key=active.get('node'), stage_id=active['stageId'],
                             success=success, stats=stats, now=now)
        from .rogueending23 import on_battle as battle23
        battle23(current, detail, private, node_key=active.get('node'),
                 stage_id=active['stageId'], success=success, stats=stats, now=now)
        from .rogueending45 import on_battle as battle45
        battle45(current, detail, module_config, private, node_key=active.get('node'),
                 stage_id=active['stageId'], success=(duel['win'] if duel is not None else success),
                 stats=stats, now=now)
    if current['game']['theme'] == 'rogue_6':
        from .rogue6events import restore_event_battle
        black_birth = restore_event_battle(current, private, node_key=active.get('node'),
                                           stage_id=active['stageId'],
                                           defer_reward=success)
        from .rogue6eventcombat import restore as restore_ordinary_event_battle
        ordinary_event_battle = restore_ordinary_event_battle(
            current, private, node_key=active.get('node'),
            stage_id=active['stageId'], defer_reward=success)
    if not success:
        if sky_battle:
            from .roguejieyuan import spend_sky_step
            current['player']['state'] = 'WAIT_MOVE'
            spend_sky_step(current, private)
            return enemy_delta, None
        if current['game']['theme'] == 'rogue_4':
            from .roguesarkaz import on_battle_finish
            on_battle_finish(current, detail, module_config)
        protection = _fail_protection(current, detail, private, active.get('nodeType'),
                                      active['stageId'], boss_pursuit=active.get('bossPursuit'))
        if protection:
            owned, heal = protection
            owned['used'] = True
            maximum = prop['hp']['max']
            prop['hp']['current'] = max(1, min(maximum, heal) if maximum > 0 else heal)
            if isinstance(current.get('buff'), dict):
                current['buff']['tmpHP'] = 0
            if active.get('pursuit'):
                from .roguepursuit import restore
                context = restore(current, private)
                current['player']['state'] = 'WAIT_MOVE'
                _enter_next_zone(current, detail, private, context['zone'] + 1, rng,
                                 now=now, module_config=module_config)
            elif active.get('roamingResident'):
                current['player']['state'] = 'WAIT_MOVE'
                _maybe_pursuit(current, detail, private, rng)
            else:
                _advance(current, detail, private, rng, now=now, module_config=module_config)
            return enemy_delta, None
        if current['game']['theme'] == 'rogue_6':
            from .rogue6ending3 import on_battle as on_ending3_battle
            on_ending3_battle(current, private, node_key=active.get('node'),
                              stage_id=active['stageId'], success=False)
            from .rogue6ending4 import on_battle as on_ending4_battle
            on_ending4_battle(current, private, node_key=active.get('node'),
                              stage_id=active['stageId'], success=False,
                              stats=stats, detail=detail, now=now)
        if active.get('pursuit'):
            from .roguepursuit import restore
            restore(current, private)
        private['runFailed'] = True
        from .rogueending import prepare
        prepare(current, private, now=now, success=False)
        return enemy_delta, None
    if (ordinary_event_battle and active['stageId'] in ('ro6_t_4', 'ro6_e_t_4')
            and hp_damage <= 3):
        # PRTS: win Partner Meeting with at most three target life lost.
        # Shield absorption has already been accounted for in hp_damage.
        private['partnerMeetingRelicUnlocked'] = True
    if current['game']['theme'] == 'rogue_6' and (duel is None or duel['win']):
        from .roguegifts import record_battle_layers
        record_battle_layers(current, detail, active['stageId'], rng,
                             perfect=hp_damage == 0, stats=stats)
    from .roguereliceffects import victory
    if current['game']['theme'] == 'rogue_4':
        from .rogueclassicspecial import gate_expedition
        gate_expedition(user, current, detail, private, active, stats)
    previous_hp, previous_shield = prop['hp']['current'], prop['shield']
    if duel is None or duel['win']:
        victory(current, detail, module_config, active.get('nodeType'), perfect=hp_damage == 0,
                stats=stats, rng=rng, sky=bool(private.get('skyReturn')))
    battle_hp_gain = prop['hp']['current'] - previous_hp
    battle_shield_gain = prop['shield'] - previous_shield
    battle_population_gain = 0
    if current['game']['theme'] in ('rogue_2', 'rogue_3'):
        if module_config is None:
            from .mailcore import load_roguelike_topic
            module_config = load_roguelike_topic()['modules'][current['game']['theme']]
        from .roguenumeric23 import battle_scalar_values
        values = battle_scalar_values(current, detail, module_config, hp_damage)
        if 'hpCurrent' in values:
            battle_hp_gain = values['hpCurrent'] - prop['hp']['current']
            prop['hp']['current'] = values['hpCurrent']
        if 'gold' in values:
            prop['gold'] = values['gold']
        if 'populationMax' in values:
            battle_population_gain = values['populationMax'] - prop['population']['max']
            prop['population']['max'] = values['populationMax']
        if 'sanity' in values:
            current['module']['san']['sanity'] = values['sanity']
        if 'diceCount' in values:
            current['module']['dice']['count'] = values['diceCount']
    if current['game']['theme'] == 'rogue_1':
        if active.get('nodeType') == 2 or (detail['stages'].get(active['stageId']) or {}).get('isElite'):
            roguephantom.on_elite_victory(current, detail)
        from .rogue1ending2 import after_battle as after_phantom_ending2_battle
        if current['player']['cursor']['zone']==6 and active['nodeType']==4 and active['stageId'] in ('ro1_b_8','ro1_b_9'):
            private['phantomFinalVictory'] = [active['node'], active['stageId']]
        after_phantom_ending2_battle(current, detail, private,
                                    node_key=active.get('node'),
                                    stage_id=active['stageId'], success=True)
    if current['game']['theme'] == 'rogue_6' and private.get('ending2Boss'):
        from .rogue6ending2 import after_battle
        after_battle(current, private, node_key=active.get('node'),
                     stage_id=active['stageId'], success=True)
    if current['game']['theme'] == 'rogue_6' and private.get('ending3Route'):
        from .rogue6ending3 import on_battle as on_ending3_battle
        on_ending3_battle(current, private, node_key=active.get('node'),
                          stage_id=active['stageId'], success=True)
    if current['game']['theme'] == 'rogue_6' and private.get('ending4Route'):
        from .rogue6ending4 import on_battle as on_ending4_battle
        on_ending4_battle(current, private, node_key=active.get('node'),
                          stage_id=active['stageId'], success=True,
                          stats=stats, detail=detail, now=now)
    if current['game']['theme'] == 'rogue_6':
        from .rogue6sunpath import on_battle as on_sunpath_battle
        on_sunpath_battle(current, detail, private,
                          node_key=active.get('node'),
                          stage_id=active['stageId'], success=True,
                          stats=stats, now=now)
        if active.get('roamingResident') is True:
            # Keep the native overlay's stage available to the reward page;
            # consume it only when the validated reward is closed.
            private['roamingReward'] = {
                'zone': current['player']['cursor']['zone'],
                'node': active['node'], 'stageId': active['stageId']}
        if active.get('nodeType') == 134217728:
            from .rogue6roaming import clear_region
            clear_region(current)
    if current['game']['theme'] == 'rogue_6' and module_config is not None:
        from .rogue6nodes import on_nature_event
        # Duel losses do not deduct the exploration HP, but are not perfect
        # battles: in particular the Frostcrystal Tree must break on loss.
        on_nature_event(current, detail, module_config, 'battle',
                        perfect=hp_damage == 0 and (duel is None or duel['win']))
    # Explicit offline compatibility rewards, not an invented official drop table.
    theme = current['game']['theme']
    elite = (active['nodeType'] in (2, 4) or
             (ordinary_event_battle and active['stageId'].startswith('ro6_e_t_')))
    normal_pursuit = active.get('pursuit') and not active.get('bossPursuit')
    from .rogueexp import gain
    phantom_gold = None
    if duel is not None:
        if duel.get('ending45'):
            exp = gain(current, private, 1, detail=detail) if duel['win'] else 0
        else:
            from .rogueportalduel import experience as duel_experience
            exp = duel_experience(private, active['stageId']) if duel['win'] else 0
    elif theme == 'rogue_1':
        from .rogueexp import phantom_rewards
        exp, phantom_gold = phantom_rewards(current, detail, private, active)
        cap_id = roguephantom.active_capsule_id(current)
        if cap_id == 'rogue_1_capsule_2':
            phantom_gold = (phantom_gold * 3) // 2
        elif cap_id == 'rogue_1_capsule_3':
            exp = exp * 2
    elif black_birth:
        from .rogue6ordinary import black_birth_exp
        exp = black_birth_exp(private)
    elif ordinary_event_battle:
        from .rogue6eventcombat import experience
        exp = experience(active['stageId'], private)
    elif current['game']['theme'] == 'rogue_6' and active.get('roamingResident') is True:
        from .rogue6roaming import experience as roaming_experience
        exp = roaming_experience(active['stageId'], private)
    elif current['game']['theme'] == 'rogue_6' and active['nodeType'] == 134217728:
        from .rogue6resident import experience as resident_experience
        exp = resident_experience(active['stageId'], private)
    else:
        exp = gain(current, private, 2 if ordinary_event_battle and elite else
                   1 if ordinary_event_battle else active['nodeType'],
                   normal_pursuit=normal_pursuit, detail=detail)
    if collapse_exp_factor != 1:
        from decimal import Decimal, ROUND_FLOOR
        exp = int((Decimal(exp) * Decimal(str(collapse_exp_factor))).to_integral_value(rounding=ROUND_FLOOR))
    if current['game']['theme'] == 'rogue_6':
        from decimal import Decimal, ROUND_FLOOR
        from .roguerewards import battle_reward_bonus
        exp = int((Decimal(exp) * (1 + battle_reward_bonus(
            current, detail, 'rogue_6_exp'))).to_integral_value(rounding=ROUND_FLOOR))
    previous_level = prop['level']
    prop['exp'] += exp
    population_up = capacity_up = hp_up = 0
    levels = detail['detailConst']['playerLevelTable']
    while str(prop['level'] + 1) in levels:
        level_data = levels[str(prop['level'] + 1)]
        if prop['exp'] < level_data['exp']:
            break
        prop['exp'] -= level_data['exp']
        prop['level'] += 1
        population_up += level_data['populationUp']
        capacity_up += level_data['squadCapacityUp']
        hp_up += level_data['maxHpUp']
    prop['population']['max'] += population_up
    prop['capacity'] += capacity_up
    prop['hp']['max'] += hp_up
    prop['hp']['current'] += hp_up
    if current['game']['theme'] == 'rogue_4' and prop['level'] > previous_level:
        frag_mod = (current.get('module') or {}).get('fragment')
        if isinstance(frag_mod, dict):
            if module_config is None:
                from .mailcore import load_roguelike_topic
                module_config = load_roguelike_topic()['modules']['rogue_4']
            level_weights = ((module_config or {}).get('fragment') or {}).get('fragmentLevelData') or {}
            weight_up = sum(
                int((level_weights.get(str(lvl)) or {}).get('weightUp') or 0)
                for lvl in range(previous_level + 1, prop['level'] + 1))
            if weight_up > 0:
                from .roguesarkaz import _apply_carry_delta
                _apply_carry_delta(frag_mod, module_config, weight_up)
    if current['game']['theme'] == 'rogue_4':
        from .roguereliceffects import effects, reward
        for data in effects(current, detail, 'player_level_rewards'):
            if previous_level < data['level'] <= prop['level']:
                reward(current, detail, data, module_config)
    if current['game']['theme'] == 'rogue_6' and previous_level < 10 <= prop['level']:
        for relic in (current.get('inventory', {}).get('relic') or {}).values():
            if not isinstance(relic, dict) or relic.get('used') or relic.get('id') != 'rogue_6_relic_legacy_93':
                continue
            definitions = [buff for buff in detail['relics'][relic['id']].get('buffs', [])
                           if buff.get('key') == 'player_level_rewards']
            from .roguegifts import board
            values = board(definitions[0]) if len(definitions) == 1 else {}
            if values.get('level') != 10 or values.get('id') != 'rogue_6_gold' or values.get('count') != 50:
                raise ValueError('失落之钥等级奖励定义无效')
            prop['gold'] += 50
    from .roguerewards import generate, unlocked_relic_ids
    if duel is not None:
        rewards = duel_loot
    elif black_birth:
        from .rogue6ordinary import black_birth_rewards
        rewards = black_birth_rewards(current, detail, active['stageId'], rng,
                                       module_config=module_config,
                                       unlocked_ids=unlocked_relic_ids(private),
                                       private=private)
    elif theme == 'rogue_6' and active.get('roamingResident') is True:
        from .rogue6roaming import battle_rewards as roaming_rewards
        from .roguerewards import append_resident_rewards
        rewards = roaming_rewards(active)
        kind = 'forced' if active['stageId'].startswith('ro6_t_8') else 'convergence'
        append_resident_rewards(current, detail, module_config, private, rewards,
                                rng=rng, kind=kind)
    elif theme == 'rogue_6' and active['nodeType'] == 134217728:
        from .rogue6resident import battle_rewards
        from .roguerewards import append_resident_rewards
        rewards = battle_rewards(active)
        append_resident_rewards(current, detail, module_config, private, rewards,
                                rng=rng, kind='settlement')
    elif normal_pursuit:
        from .roguepursuit import normal_rewards
        rewards = normal_rewards(current, detail, rng)
    else:
        from .rogueexp import reward_zone
        from .rogue6eventcombat import base_rewards as event_base_rewards
        event_gold = (event_base_rewards(active['stageId'], rng=rng, private=private)[1] * 2
                      if ordinary_event_battle else phantom_gold)
        event_floor = (private.get('ordinaryEventBattleReward') or {}).get('nextFloor')
        rewards = generate(current, detail, active['stageId'],
                           node_type=(2 if elite else 1) if ordinary_event_battle else active['nodeType'], rng=rng,
                           module_config=module_config, reward_zone=event_floor or reward_zone(current, private),
                           unlocked_ids=unlocked_relic_ids(private), base_gold=event_gold,
                           perfect=hp_damage == 0, private=private)
    if (theme == 'rogue_6' and (duel is not None or active.get('roamingResident') is True
                                or active['nodeType'] == 134217728)):
        from .roguerewards import battle_gold_with_relics
        gold_id = (detail.get('gameConst') or {}).get('goldItemId', 'rogue_6_gold')
        for row in rewards:
            for item in row.get('items', []):
                if item.get('id') == gold_id:
                    item['count'] = battle_gold_with_relics(current, detail, item['count'])
    if (theme == 'rogue_6' and (duel is None or duel['win'])
            and (duel is not None or normal_pursuit)):
        # These branches supply their own rewards instead of generate().
        # Black Birth already calls generate() and must not add this twice.
        # Resident battles already added notebook relics inside
        # append_resident_rewards; adding them here would double the layers.
        from .roguerewards import add_note_relic_rewards
        add_note_relic_rewards(current, detail, rewards, rng=rng,
                               unlocked_ids=unlocked_relic_ids(private))
    from .rogueending23 import append_battle_rewards as ending23_rewards
    ending23_rewards(current, detail, private, active, rewards)
    if theme == 'rogue_6':
        from .rogue6ending3 import add_preparation_reward
        add_preparation_reward(current, detail, private, active, rewards)
    if arrival_receipt:
        # White bird's extra relic is a visible, persisted reward choice, never
        # silently inserted into inventory or repeated in a later pursuit.
        from .roguecultivation import append_bird_rewards
        count = private.get('cultivation', {}).get('battleDrops', {}).pop(arrival_receipt, 0)
        if duel is not None and not duel['win']:
            count = 0
        append_bird_rewards(current, detail, rewards, count, rng,
                            unlocked_ids=unlocked_relic_ids(private))
    if active.get('pursuit'):
        private['pursuitVictory'] = True
        private['pursuitFinishedAt'] = now
    if duel is None or duel['win']:
        from .roguescrapbattle import append_rewards as append_box_rewards
        box_receipt = append_box_rewards(current, detail, module_config, active,
            stats, rewards, rng=rng, body=body)
        if box_receipt.get('granted'):
            receipts = private.setdefault('boxSettlements', {})
            receipts[fingerprint] = box_receipt
            private['boxSettlements'] = dict(list(receipts.items())[-32:])
        from .roguevisitorrewards import append_rewards
        receipt = append_rewards(current, detail, active, stats, rewards, rng=rng,
                                 explorer_reward_count=1,
                                 unlocked_ids=unlocked_relic_ids(private))
        if (receipt['visitorKills'] or receipt['granted']
                or receipt['explorers']['alive'] or receipt['explorers']['dead']):
            receipts = private.setdefault('visitorSettlements', {})
            receipts[fingerprint] = receipt
            private['visitorSettlements'] = dict(list(receipts.items())[-32:])
    from .roguerewards import add_scrap_alternatives, add_ticket_alternatives, add_relic_alternatives
    add_ticket_alternatives(current, detail, rewards, rng=rng, duel=duel)
    add_relic_alternatives(current, detail, rewards, rng=rng,
                           unlocked_ids=unlocked_relic_ids(private), duel=duel)
    add_scrap_alternatives(current, detail, module_config, private, rewards, rng=rng, duel=duel)
    if theme == 'rogue_4':
        from .roguesarkaz import on_battle_finish
        on_battle_finish(current, detail, module_config)
    if theme == 'rogue_1':
        roguephantom.battle_reward(current, active, rewards)
        roguephantom.on_battle_finish_variation(current, private)
        roguephantom.on_battle_finish_capsule(
            current, detail, private,
            node_type=active.get('nodeType', 1), hp_damage=hp_damage,
            exp=exp, gold=phantom_gold or 0, rewards=rewards, rng=rng, now=now)
        roguephantom.roll_capsule(current, detail, user, active['stageId'], now=now, rng=rng)
    if active['nodeType'] == 4096:
        from .rogueshop import robbery_victory
        robbery_victory(current, private, active)
    queue.append({'type': 'BATTLE_REWARD', 'content': {'battleReward': {
        'earn': {'exp': exp, 'populationMax': population_up + battle_population_gain,
                 'squadCapacity': capacity_up,
                 'hp': battle_hp_gain, 'shield': battle_shield_gain - absorbed, 'maxHpUp': hp_up},
        'rewards': rewards, 'show': '1', 'state': 0,
        'isPerfect': int(hp_damage == 0 and (duel is None or duel['win']))}}})
    if duel is None or duel['win']:
        prop['conPerfectBattle'] = prop['conPerfectBattle'] + 1 if hp_damage == 0 else 0
    if (os.getenv('RLV2_AUTO_FINAL_REWARD') == '1' and active['nodeType'] == 4
            and active['zone'] >= 5 and detail['stages'][active['stageId']]['isBoss']):
        _try_direct_ending(current, detail, private, now, module_config)
    return enemy_delta, None


def _close_reward(current, detail, private, rng, now, config):
    from .rogueshop import return_to_loot
    current['player']['pending'].pop(0)
    if return_to_loot(current, private):
        return False
    if current['game']['theme'] == 'rogue_6':
        from .rogue6ending4scenes import stage_revival_scene
        if stage_revival_scene(current, detail, private):
            return False
    _advance(current, detail, private, rng, now=now, module_config=config)
    return True


def _try_direct_ending(current, detail, private, now, config):
    from .roguerewards import claim, unlocked_relic_ids
    queue = current['player']['pending']
    if len(queue) != 1 or queue[0]['type'] != 'BATTLE_REWARD':
        return
    staged, state = deepcopy(current), deepcopy(private)
    rewards = staged['player']['pending'][0]['content']['battleReward']['rewards']
    try:
        for reward in rewards:
            if not reward.get('items'):
                return
            claim(staged, detail, reward, sub=reward['items'][0]['sub'], now=now,
                  module_config=config, unlocked_ids=unlocked_relic_ids(state))
        if len(staged['player']['pending']) != 1:
            return
        if not _close_reward(staged, detail, state, random.SystemRandom(), now, config):
            return
    except ValueError:
        return
    player = staged['player']
    if (state.get('routeComplete') and not state.get('runFailed') and not player['pending']
            and player['state'] == 'WAIT_MOVE' and player['toEnding'] in detail['endings']):
        current.clear()
        current.update(staged)
        private.clear()
        private.update(state)


def apply(user, path, body, topic_table, *, now, rng=None, characters=None,
          _owned_snapshot=False):
    path = PATH_ALIASES.get(path, path)
    # The public entry still isolates its caller. Engine already owns an
    # isolated full snapshot, so that internal hand-off must not copy it again.
    updated = user if _owned_snapshot else deepcopy(user)
    current = updated['rlv2']['current']
    theme = current['game']['theme']
    detail = topic_table['details'][theme]
    module_config = topic_table.get('modules', {}).get(theme)
    private = updated.setdefault('_rogueOffline', {})
    if theme == 'rogue_6':
        from .rogue6exit import sync_prayer_unlock
        sync_prayer_unlock(updated, detail, private)
    rng = rng or random.SystemRandom()
    extra = {}
    queue = current['player']['pending']
    if theme == 'rogue_4':
        from .roguesarkaz import sync_troop_weights
        from .rogueending45 import _fragment_weights
        sync_troop_weights(current, module_config, private)
        _fragment_weights(current, module_config, detail)
        if path in ('/rlv2/loseFragment', '/rlv2/useInspiration', '/rlv2/upgradeNode') and (
                private.get('battle') or queue and queue[0]['type'] in ('BATTLE', 'GAME_SETTLE')):
            raise ValueError('战斗或结算期间不可调整思绪')
    if path in COPPER_PATHS:
        from .roguecopper import apply as apply_copper
        extra.update(apply_copper(current, detail, module_config, private, path, body, now=now, rng=rng))
        if not current['player']['pending'] and 'copperAdvance' in private:
            expected = private.pop('copperAdvance')
            if current['player']['cursor'] != expected:
                raise ValueError('换钱结束位置与待完成节点不一致')
            _advance(current, detail, private, rng, now=now, module_config=module_config)
    elif path == '/rlv2/useTotem':
        from .roguealtendings import use_totem
        extra.update(use_totem(current, detail, module_config, private, body, now=now, rng=rng))
    elif path == '/rlv2/loseFragment':
        if theme != 'rogue_4' or module_config is None:
            raise ValueError('丢弃思绪仅适用于萨卡兹主题')
        frag_idx = body.get('fragmentIndex')
        from .rogueending45 import _fragment_module, _fragment_weights
        frag_mod = _fragment_module(current)
        entry = frag_mod['fragments'].get(frag_idx) if isinstance(frag_idx, str) else None
        if not isinstance(entry, dict) or entry.get('used'):
            raise ValueError('指定的思绪不存在或已消耗')
        from .roguesarkaz import consume_fragment
        consume_fragment(current, entry)
        _fragment_weights(current, module_config)
    elif path == '/rlv2/rerollNode':
        if theme != 'rogue_4' or module_config is None:
            raise ValueError('刷新节点仅适用于萨卡兹主题')
        if queue or current['player'].get('state') != 'WAIT_MOVE':
            raise ValueError('请先完成当前事件或战斗再刷新节点')
        node_idx = body.get('nodeIndex')
        zone = current['player']['cursor']['zone']
        nodes = (current.get('map', {}).get('zones') or {}).get(str(zone), {}).get('nodes') or {}
        node = nodes.get(node_idx) if isinstance(node_idx, str) else None
        cleared = set((private.get('cleared') or {}).get(str(zone)) or ())
        layout = (private.get('zoneLayouts') or {}).get(str(zone)) or {}
        exits = set(layout.get('exits') or ()) | ({layout['exit']} if layout.get('exit') else set())
        if (not isinstance(node, dict) or node_idx in cleared or node_idx in exits
                or private.get('battle') or private.get('preparedNode')
                or f'{zone}/{node_idx}' in (private.get('ending45') or {}).get('nodes', {})
                or node.get('pos') == current['player']['cursor'].get('position')
                or node.get('type') in (4, 32768, 65536)):
            raise ValueError('该节点不可刷新')
        refresh = node.get('refresh') or {}
        if int(refresh.get('count') or 0) <= 0:
            raise ValueError('该节点已无可用刷新次数')
        from .roguesarkaz import spend_ideas
        cost = refresh.get('cost', 1)
        if type(cost) is not int or cost < 0:
            raise ValueError('节点刷新费用无效')
        groups = ((detail.get('rollNodeData') or {}).get(f'zone_{zone}') or {}).get('groups') or {}
        type_map = {'BATTLE_NORMAL': 1, 'BATTLE_ELITE': 2, 'INCIDENT': 32,
                    'BATTLE_SHOP': 4096, 'WISH': 512, 'REST': 16}
        candidates = [type_map[k] for k in groups if k in type_map and type_map[k] != node.get('type')]
        if not candidates:
            raise ValueError('本区域缺少可用的节点刷新配置')
        from .roguereliceffects import refresh_rules
        extra_refresh, costs, first = refresh_rules(current, detail)
        forced = first and zone not in private.get('usedZoneRefresh', [])
        from .roguereliceffects import effects
        weights = {type_map[row['node_type']]: int(row['weight'])
                   for row in effects(current, detail, 'set_node_refresh_weight')
                   if row['node_type'] in type_map}
        # The original base weights are unavailable. Keep equal base weights,
        # double the favoured type at weight 100 and honour zero exclusions.
        weighted = [kind for kind in candidates for _ in range(weights.get(kind, 50))] if weights else candidates
        new_type = type_map[first['node_type']] if forced else rng.choice(weighted)
        spend_ideas(current, module_config, cost)
        node['type'] = new_type
        if new_type in (1, 2):
            prefix = f'ro4_e_{zone}_' if new_type == 2 else f'ro4_n_{zone}_'
            pool = sorted(s for s in detail.get('stages', {}) if s.startswith(prefix))
            if pool:
                node['stage'] = rng.choice(pool)
            else:
                node['type'] = 32
                node.pop('stage', None)
        else:
            node.pop('stage', None)
        remaining = refresh['count'] - 1
        if forced:
            private.setdefault('usedZoneRefresh', []).append(zone)
            for other in nodes.values():
                if (other.get('refresh') or {}).get('count'):
                    other['refresh']['cost'] = costs[0] if costs else 1
            cost = 1
        used = 1 + extra_refresh - remaining
        if 0 <= used < len(costs):
            cost = costs[used]
        node['refresh'] = {'count': remaining, 'cost': cost}
        from .roguesarkaz import sync_rest_edges
        sync_rest_edges(current, nodes)
    elif path == '/rlv2/diceChoice':
        from .roguemix23 import dice_choice
        extra.update(dice_choice(current, detail, module_config, private, body, rng=rng, now=now))
    elif path == '/rlv2/confirmPredict':
        from .roguemix23 import confirm_predict
        extra.update(confirm_predict(current))
    elif path == '/rlv2/chooseInitialExploreTool':
        from .roguemix23 import choose_initial_explore_tool
        extra.update(choose_initial_explore_tool(current, detail, body, now=now))
    elif path == '/rlv2/useInspiration':
        from .roguesarkaz import use_inspiration
        extra.update(use_inspiration(current, module_config, body))
        from .roguereliceffects import advance, gift
        advance(current, detail, 'layer_inspiration')
        gift(current, detail, 'inspiration_extra_reward', module_config)
    elif path == '/rlv2/setTroopCarry':
        from .roguesarkaz import set_troop_carry
        extra.update(set_troop_carry(current, module_config, body, private))
    elif path == '/rlv2/upgradeNode':
        from .roguesarkaz import upgrade_node
        extra.update(upgrade_node(current, module_config, body, rng=rng))
    elif path == '/rlv2/alchemy':
        from .roguesarkaz import start_alchemy
        outcome = start_alchemy(current, detail, module_config, private, body, now=now, rng=rng)
        if outcome == 'advance':
            _advance(current, detail, private, rng, now=now, module_config=module_config)
    elif path == '/rlv2/alchemyReward':
        from .roguesarkaz import claim_alchemy_reward
        extra.update(claim_alchemy_reward(current, detail, module_config, private, body, now=now, rng=rng))
    elif path == '/rlv2/copper/gild':
        from .roguejieyuan import gild_copper
        extra.update(gild_copper(current, detail, module_config, body, now=now, private=private))
    elif path == '/rlv2/specialZone/leave':
        from .roguejieyuan import leave_sky_zone
        extra.update(leave_sky_zone(current, private))
    elif path in ('/rlv2/gridZone/emptyStep', '/rlv2/gridZone/readStepZero'):
        from .rogue6steps import empty_step, read_step_zero
        handler = empty_step if path.endswith('/emptyStep') else read_step_zero
        handler(current)
    elif path == '/rlv2/sacrificeChoice':
        from .rogueclassicspecial import choose_sacrifice as choose_classic_sacrifice
        if choose_classic_sacrifice(current, detail, module_config, private, body, rng=rng):
            return updated, extra
        from .rogue6special import choose_sacrifice
        choose_sacrifice(current, detail, module_config, private, body, rng=rng)
    elif path == '/rlv2/expeditionChoice':
        from .rogueending45 import choose_expedition as expedition45
        if expedition45(current, detail, module_config, private, body, now=now,
                        user=updated, characters=characters):
            return updated, extra
        from .rogueclassicspecial import choose_expedition as choose_classic_expedition
        if choose_classic_expedition(updated, current, detail, module_config, private, body,
                                     characters=characters):
            return updated, extra
        from .rogue6special import choose_expedition
        choose_expedition(updated, current, detail, module_config, private, body)
    elif path == '/rlv2/game/confirmExpeditonReturn':
        from .rogue6special import confirm_return
        confirm_return(current)
    elif path == '/rlv2/finishEvent':
        if queue and queue[0]['type'] == 'DRAW_COPPER':
            from .roguecopper import apply as apply_copper
            extra.update(apply_copper(current, detail, module_config, private,
                '/rlv2/copper/confirmDraw', {}, now=now, rng=rng))
            return updated, extra
        if queue and queue[0]['type'] == 'USE_STASHED_TICKET':
            queue.pop(0)
            if queue and queue[0]['content'].get('scene', {}).get('id') == 'scene_ro5_rest1_8':
                from .rogueclassicspecial import _pending_scene
                queue[0] = _pending_scene(detail, 'scene_ro5_rest1_8', {'choice_leave': True})
            if theme == 'rogue_5' and not queue:
                finish_stash_node(current, detail, private, rng, now, module_config)
                return updated, extra
            current['player']['state'] = 'PENDING' if queue else 'WAIT_MOVE'
            return updated, extra
        if queue and queue[0]['type'] == 'GAME_SETTLE':
            queue.pop(0)
            current['player']['state'] = 'NONE'
            return updated, extra
        if queue and queue[0]['type'] == 'GAME_INIT_RECRUIT':
            tickets = queue[0]['content']['initRecruit']['tickets']
            if any(current['inventory']['recruit'][key]['state'] != 2 for key in tickets):
                raise ValueError('请先完成或放弃初始招募')
            queue.pop(0)
        # 事件场景：客户端有时直接关掉场景而不发 choice_leave，这里兜住。
        if queue and queue[0]['type'] == 'SCENE':
            if theme in ('rogue_2', 'rogue_3', 'rogue_4', 'rogue_5'):
                from .rogueclassicrooms import handles
                if handles(current):
                    if queue[0]['content']['scene']['choices'] == {'choice_ro5_rest1_10': True}:
                        from .rogueclassicrooms import select_room
                        select_room(current, detail, module_config, private, 'choice_ro5_rest1_10', now, rng, {})
                        return updated, extra
                    queue.pop(0)
                    _advance(current, detail, private, rng, now=now, module_config=module_config)
                    return updated, extra
                from .roguealtendings import handles as handles_alt_ending, select_choice as select_alt_ending
                if handles_alt_ending(current, private):
                    scene_choices = queue[0]['content']['scene'].get('choices') or {}
                    if scene_choices != {'choice_leave': True}:
                        raise ValueError('结局事件仍需选择，不能跳过前置或支付')
                    select_alt_ending(current, detail, private, 'choice_leave', now=now, rng=rng)
                    _advance(current, detail, private, rng, now=now, module_config=module_config)
                    return updated, extra
                from .rogueclassicspecial import finish_scene as finish_classic_special
                if finish_classic_special(current, private) == 'advance':
                    queue.pop(0)
                    _advance(current, detail, private, rng, now=now, module_config=module_config)
                    return updated, extra
            if theme == 'rogue_6':
                from .rogue6tasks import handles as handles_task
                if handles_task(current, private):
                    choices = queue[0]['content']['scene'].get('choices') or {}
                    if choices != {'choice_leave': True}:
                        raise ValueError('任务事件仍需选择，不能跳过')
                    from .rogue6tasks import select as select_task
                    select_task(current, detail, module_config, private, 'choice_leave', now=now, rng=rng)
                    _advance(current, detail, private, rng, now=now, module_config=module_config)
                    return updated, extra
                from .rogue6encounters import finish_scene as finish_ordinary_encounter
                outcome = finish_ordinary_encounter(current, detail, module_config,
                                                    private, now=now, rng=rng)
                if outcome is not None:
                    if outcome == 'advance':
                        queue.pop(0)
                        _advance(current, detail, private, rng, now=now, module_config=module_config)
                    return updated, extra
                from .rogue6evacuate import handles as handles_shortcut, finish_scene as finish_shortcut
                if handles_shortcut(current):
                    outcome = finish_shortcut(current, detail, private)
                    if outcome == 'back':
                        _maybe_pursuit(current, detail, private, rng)
                    return updated, extra
                from .rogueportalduel import handles as handles_duel, select as select_duel
                if handles_duel(current, private):
                    if queue[0]['content']['scene']['choices'] != {'choice_leave': True}:
                        raise ValueError('狭路相逢仍有待选择选项')
                    select_duel(current, detail, private, 'choice_leave')
                    _advance(current, detail, private, rng, now=now, module_config=module_config)
                    return updated, extra
                from .rogue6exit import finish_prayer_result
                if finish_prayer_result(current, detail, private):
                    return updated, extra
                from .rogue6special import finish_scene
                from .rogue6ordinary import finish_dance
                for finish_paid_scene in (finish_scene, finish_dance):
                    outcome = finish_paid_scene(current, detail, module_config,
                                                private, now=now, rng=rng)
                    if outcome is not None:
                        if outcome == 'advance':
                            queue.pop(0)
                            _advance(current, detail, private, rng,
                                     now=now, module_config=module_config)
                        return updated, extra
                from .rogue6sunpath import (handles_button as handles_sunpath_button,
                                            finish_button_event)
                if handles_sunpath_button(current, private):
                    finish_button_event(current, private)
                    return updated, extra
                from .rogue6ending4scenes import (
                    handles_cartography, finish_cartography,
                    handles_revival, finish_revival_scene)
                if handles_cartography(current, private):
                    outcome = finish_cartography(current, private)
                    if outcome == 'advance':
                        _advance(current, detail, private, rng,
                                 now=now, module_config=module_config)
                    return updated, extra
                if handles_revival(current, private):
                    outcome = finish_revival_scene(current, private, None)
                    if outcome == 'advance':
                        _advance(current, detail, private, rng,
                                 now=now, module_config=module_config)
                    return updated, extra
                from .rogue6ending4 import handles as handles_ending4, finish_event as finish_ending4_event
                if handles_ending4(current, private):
                    outcome = finish_ending4_event(current, private)
                    if outcome == 'advance':
                        _advance(current, detail, private, rng,
                                 now=now, module_config=module_config)
                    return updated, extra
                from .rogue6ending3 import handles as handles_ending3, finish_event as finish_ending3_event
                if handles_ending3(current, private):
                    outcome = finish_ending3_event(current, private)
                    if outcome == 'advance':
                        _advance(current, detail, private, rng,
                                 now=now, module_config=module_config)
                    return updated, extra
                from .rogue6ending2 import handles as handles_ending2, finish_event
                if handles_ending2(current, private):
                    outcome = finish_event(current, detail, private)
                    if outcome == 'advance':
                        _advance(current, detail, private, rng,
                                 now=now, module_config=module_config)
                    return updated, extra
            if private.get('sacrificeOffer'):
                raise ValueError('请先领取失与得已支付的交换奖励')
            from .rogueportal import handles as handles_portal
            if handles_portal(current) and private.get('portalPaid'):
                raise ValueError('请确认误入奇境传送，不能跳过已经支付的入口')
            from .rogue6exit import handles as handles_exit
            if handles_exit(current) and queue[0]['content']['scene']['id'] != 'scene_ro6_final1_3':
                queue.pop(0)
                current['player']['state'] = 'WAIT_MOVE'
                return updated, extra
            if theme == 'rogue_3':
                private.pop('samiPortalScene', None)
            queue.pop(0)
            _advance(current, detail, private, rng, now=now, module_config=module_config)
            return updated, extra
        if queue:
            raise ValueError('当前事件尚未完成')
        if not current['map']['zones']:
            _make_zone(current, detail, private, 1, rng, module_config=module_config)
            if theme == 'rogue_4':
                from .roguereliceffects import enter_sarkaz
                enter_sarkaz(current, detail, module_config, private, 1, rng, now)
        current['player']['state'] = 'WAIT_MOVE'
    elif path == '/rlv2/moveAndBattleStart':
        _start(current, detail, private, body, now, module_config=module_config, rng=rng, characters=characters)
    elif path == '/rlv2/battleFinish':
        enemy_delta, replay = _finish(updated, current, detail, private, body, now, rng,
                                      module_config=module_config)
        if enemy_delta:
            extra['_dexNavEnemyDelta'] = enemy_delta
        if replay is not None:
            extra.update(replay)  # 重试回放缓存的首结奖励
        else:
            extra.update(apFailReturn=0, rewards=[], unusualRewards=[], additionalRewards=[])
    elif path in ('/rlv2/moveTo', '/rlv2/stepMoveTo'):
        from .roguepursuit import require_capacity
        require_capacity(current)
        if queue: raise ValueError('请先完成当前事件')
        vehicle = _vehicle_travel(current, detail, module_config, private, body, now, rng)
        sunpath_transfer = None
        if vehicle is not None:
            position, steps = vehicle, 0
        elif path.endswith('/stepMoveTo') or 'route' in body:
            from .rogue6sunpath import route_transfer_target, commit_transfer
            sunpath_transfer = route_transfer_target(current, private, body.get('route'))
            if sunpath_transfer is not None:
                position, steps = sunpath_transfer['position'], 0
                commit_transfer(private, sunpath_transfer)
            else:
                position, steps = _walk_route(current, private, body.get('route'),
                                             on_step=lambda n: _nature_move(current, detail, module_config, n, private),
                                             rng=rng, detail=detail)
        else:
            position = body.get('to')
            steps = 1
            from .rogue6sunpath import transfer_target, commit_transfer
            sunpath_transfer = transfer_target(current, private, position)
            if sunpath_transfer is not None:
                position = sunpath_transfer['position']
                steps = 0
                commit_transfer(private, sunpath_transfer)
        grid = _grid(current, current['player']['cursor']['zone'])
        if grid and position == current['player']['cursor']['position']:
            key, node = _node(current, position)
            from .rogue6sunpath import button_at as sunpath_button_at
            island_button = (theme == 'rogue_6'
                             and sunpath_button_at(private,
                                 current['player']['cursor']['zone'], key) is not None
                             and key not in private.get('cleared', {}).get(
                                 str(current['player']['cursor']['zone']), []))
            story_repeat = (theme == 'rogue_6'
                and node.get('type') in (32768, 65536)
                and (key == ((private.get('rogue6Ending2') or {}).get('targetNode'))
                     or key == ((private.get('ending4Route') or {}).get('buttonNode'))
                     or island_button)
                and key not in private.get('cleared', {}).get(str(current['player']['cursor']['zone']), []))
            if node.get('type') not in (8, 4096, 2097152, 4194304, 8388608, 16777216) and not story_repeat:
                return updated, extra
            # Native repeatable nodes allow entering in place for one AP.
            steps = 0 if node.get('type') == 8388608 or story_repeat else 1
        else:
            if sunpath_transfer is not None:
                key, node = sunpath_transfer['key'], sunpath_transfer['node']
            else:
                key, node = (_node(current, position) if vehicle is not None else
                             _reachable(current, private, position))
        if (vehicle is None and sunpath_transfer is None and 'route' not in body
                and not path.endswith('/stepMoveTo')
                and position != current['player']['cursor']['position']):
            _nature_move(current, detail, module_config, node, private)
        origin_position = deepcopy(current['player']['cursor'].get('position'))
        if origin_position != position:
            _charge_classic_move(current, detail, module_config, private, position, rng)
            if theme == 'rogue_4':
                from .roguereliceffects import enter_sarkaz_node
                enter_sarkaz_node(current, detail, module_config, node['type'], now)
        _move_cursor(current, position)
        if (steps > 0 and vehicle is None and 'route' not in body
                and not path.endswith('/stepMoveTo') and origin_position != position):
            _portal_move_tick(current, detail, private, rng, key)
        spent_ap = _spend_grid_steps(current, steps)
        _record_move_ap_spent(current, private, spent_ap)
        if (theme == 'rogue_6' and steps > 0 and vehicle is None
                and 'route' not in body and not path.endswith('/stepMoveTo')
                and origin_position != position):
            from .rogue6roaming import advance
            advance(current, private, rng or random.SystemRandom(),
                    protected=[key])
        if grid:
            from .rogueexploration import arrive, enter_door
            arrive(current, private, node, detail=detail, config=module_config)
            if enter_door(current, private, node, detail=detail, config=module_config):
                _maybe_pursuit(current, detail, private, rng)
                return updated, extra
        cleared = private.get('cleared', {}).get(str(current['player']['cursor']['zone']), [])
        if grid and key in cleared and node.get('type') not in (8, 4096, 2097152):
            # Backtracking must never reopen combat, shops or one-off loot.
            current['player']['state'] = 'WAIT_MOVE'
            return updated, extra
        stage_id, roaming_resident = _battle_stage(current, private, key, node)
        if theme == 'rogue_1':
            roguephantom.enter_node(current, detail, private, key, combat=bool(stage_id),
                                    node_type=node.get('type', 0))
            roguephantom.on_move_variation(current, private)
        if stage_id:
            _prepare_battle_node(current, detail, private, key, node,
                                 stage_id=stage_id,
                                 roaming_resident=roaming_resident)
            return updated, extra
        # 商店节点会挂起交互，等客户端「离开」时再推进楼层。
        if _open_node(current, detail, node, now, rng, module_config=module_config,
                      private=private, user=updated, topic_table=topic_table,
                      characters=characters):
            return updated, extra
        _enter_node(current, detail, node, now, rng, private=private,
                    module_config=module_config)
        _advance(current, detail, private, rng, now=now, module_config=module_config)
    elif path == '/rlv2/shopBattleStart':
        from .rogueshop import start_robbery
        start_robbery(current, detail, private, body)
    elif path == '/rlv2/chooseBattleReward':
        if not queue or queue[0]['type'] != 'BATTLE_REWARD': raise ValueError('当前没有战斗奖励')
        rewards = queue[0]['content']['battleReward']['rewards']
        reward = next((r for r in rewards if r['index'] == str(body.get('index'))), None)
        if reward is None: raise ValueError('所选战斗奖励不存在')
        from .roguerewards import claim, unlocked_relic_ids
        extra.update(claim(current, detail, reward, sub=body.get('sub', 0), now=now,
                           module_config=module_config, unlocked_ids=unlocked_relic_ids(private)))
    elif path == '/rlv2/finishBattleReward':
        if not queue or queue[0]['type'] != 'BATTLE_REWARD': raise ValueError('当前战斗奖励流程不匹配')
        if not _close_reward(current, detail, private, rng, now, module_config):
            return updated, extra
    elif path == '/rlv2/buyGoods':
        from .rogueending45 import buy_box
        box_result = buy_box(current, detail, module_config, private, body.get('select'), now=now)
        if box_result is not None:
            extra.update(box_result)
            return updated, extra
        from .rogueemploy import buy as buy_employ, handles as handles_employ
        if handles_employ(current):
            extra.update(buy_employ(updated, current, detail, private,
                                    body.get('select'), now=now))
            if theme == 'rogue_6':
                from .rogue6nodes import on_nature_event
                on_nature_event(current, detail, module_config, 'recruit')
        else:
            from .rogueshop import buy_good
            extra.update(buy_good(current, detail, private, body.get('select'),
                                  now=now, module_config=module_config))
    elif path == '/rlv2/refreshShop':
        from .rogueemploy import handles as handles_employ, refresh as refresh_employ
        if handles_employ(current):
            refresh_employ(current, detail, private, updated, characters or {},
                           topic_table, rng=rng)
        else:
            from .rogueshop import refresh_shop
            extra.update(refresh_shop(current, detail, private, rng=rng,
                                      module_config=module_config))
    elif path == '/rlv2/shopAction':
        if not queue or queue[0]['type'] not in ('SHOP', 'BATTLE_SHOP'):
            raise ValueError('当前没有打开商店')
        buy, recycle, leave = body.get('buy', []), body.get('recycle', []), body.get('leave', 0)
        if (any(not isinstance(v, list) or len(v) > 99
                or any(not isinstance(i, str) for i in v) or len(set(v)) != len(v)
                for v in (buy, recycle)) or type(leave) is not int or leave not in (0, 1)):
            raise ValueError('商店操作参数无效')
        from .rogueshop import current_shop
        shop = current_shop(current)
        # A recycle operation may refresh the merchandise. Indexes are reused
        # on the new shelf, so remember which items the player actually saw.
        def goods_terms(row):
            return tuple(row.get(field) for field in ('itemId', 'priceId', 'priceCount', 'count', 'ban'))
        displayed_goods = {row.get('index'): goods_terms(row)
                           for row in shop.get('goods', []) if isinstance(row, dict)}
        if theme in ('rogue_1', 'rogue_2') and (len(buy) > 1 or leave or recycle):
            from .rogueshop import phantom_refresh_entry
            if any(g['index'] in buy and phantom_refresh_entry(current, g) for g in shop['goods']):
                raise ValueError('请单独选择刷新，换货后再购买或离开')
        sale_refreshed = False
        if recycle:
            if theme != 'rogue_6' or module_config is None:
                raise ValueError('该主题回收尚未接入')
            from .rogue6nodes import sell_scrap
            from .roguecultivation import on_nature_sale
            from .rogueshop import refresh_shop, _quotes
            from uuid import uuid4
            quotes = {row['index']: row for row in shop.get('recycleGoods', [])}
            refresh_on_sale = 0
            sold_count = 0
            for inst in recycle:
                quote = quotes.get(inst)
                if quote is None:
                    raise ValueError('零件不在当前商店回收报价内')
                if not quote['count']:
                    continue
                owned = current['module']['scrap']['inventory'].get(inst)
                if not owned or owned['id'] != quote['itemId']:
                    raise ValueError('零件已改变，请重新打开商店')
                item_id = owned['id']
                on_nature_sale(current, detail, module_config, private,
                    item_id=item_id, price=quote['priceCount'], now=now,
                    receipt_id=uuid4().hex, rng=rng)
                sell_scrap(current, detail, module_config, inst, offered_price=quote['priceCount'])
                sold_count += 1
                if item_id == 'rogue_6_scrap_G_18' and private['shopMeta'][_shop_key(current)]['nodeType'] == 4096:
                    refresh_on_sale += 1
                quote['count'] = 0
                shop['recycleCount'] = max(0, shop.get('recycleCount', 0) - 1)
            if sold_count:
                from . import spcharmissions
                spcharmissions.scrap_sold(updated, private,
                                          spcharmissions.load_defs(spcharmissions.excel_dir()),
                                          count=sold_count)
                from .rogue6nodes import apply_shop_recycle_rewards
                key = _shop_key(current)
                node_type = private['shopMeta'][key]['nodeType']
                apply_shop_recycle_rewards(current, detail, module_config, private,
                    key, node_type, sold_count=sold_count, now=now)
            for _ in range(refresh_on_sale):
                if private['shopMeta'][_shop_key(current)].get('refreshes', 0) < 4:
                    refresh_shop(current, detail, private, rng=rng,
                                 module_config=module_config, free=True)
                    sale_refreshed = True
            shop['recycleGoods'] = _quotes(current, detail, module_config)
            shop['recycleCount'] = len(shop['recycleGoods'])
            from .roguebank import update_fields
            update_fields(current, detail, private, shop,
                          private['shopMeta'][_shop_key(current)]['nodeType'])
            _cache_shop(current, private, shop)
        if sale_refreshed and buy:
            current_goods = {row.get('index'): goods_terms(row)
                             for row in shop.get('goods', []) if isinstance(row, dict)}
            if any(index not in displayed_goods or current_goods.get(index) != displayed_goods[index]
                   for index in buy):
                raise ValueError('售卖触发刷新，购买商品已变化，请重新选择')
        for index in buy:
            updated, bought = apply(updated, '/rlv2/buyGoods', {'select': [index]},
                                    topic_table, now=now, rng=rng, characters=characters,
                                    _owned_snapshot=True)
            if '_activateRecruitTicket' in extra and '_activateRecruitTicket' in bought:
                raise ValueError('请分别购买招募券并完成招募')
            extra.update(bought)
        if leave:
            if '_activateRecruitTicket' in extra:
                raise ValueError('请先完成购买招募券的招募')
            updated, _ = apply(updated, '/rlv2/leaveShop', {}, topic_table, now=now, rng=rng,
                               characters=characters, _owned_snapshot=True)
    elif path == '/rlv2/scrap/changeVehicle':
        from .roguevehicles import change_vehicle
        change_vehicle(current, detail, module_config, body)
    elif path == '/rlv2/scrap/identify':
        from .roguecultivation import identify
        from uuid import uuid4
        if (module_config or {}).get('scrap', {}) is None or not (
                module_config['scrap'] or {}).get('moveScrapData'):
            raise ValueError('当前主题没有加工品鉴定')  # rogue_1–5 的 scrap 配置为 None
        extra.update(identify(current, detail, module_config, private, body, now=now,
            receipt_id=uuid4().hex, rng=rng, move_ids=tuple(module_config['scrap']['moveScrapData'])))
        from .rogueshop import current_shop, _quotes
        shop = current_shop(current)
        shop['recycleGoods'] = _quotes(current, detail, module_config)
        shop['recycleCount'] = len(shop['recycleGoods'])
        _cache_shop(current, private, shop)
    elif path == '/rlv2/scrap/loseScrap':
        from .rogue6nodes import drop_scrap
        inst = body.get('instId')
        if drop_scrap(current, detail, module_config, inst) and queue and queue[0]['type'] in ('SHOP', 'BATTLE_SHOP'):
            from .rogueshop import current_shop
            shop = current_shop(current)
            for quote in shop.get('recycleGoods', []):
                if quote['index'] == inst and quote['count']:
                    quote['count'] = 0
                    shop['recycleCount'] = max(0, shop.get('recycleCount', 0) - 1)
            _cache_shop(current, private, shop)
    elif path == '/rlv2/leaveShop':
        if not queue or queue[0]['type'] not in ('SHOP', 'BATTLE_SHOP'):
            raise ValueError('当前没有打开商店')
        from .rogueshop import current_shop
        _cache_shop(current, private, current_shop(current))
        queue.pop(0)
        if theme == 'rogue_1':
            roguephantom.on_shop_leave_capsule(current, private)
        _advance(current, detail, private, rng, now=now, module_config=module_config)
    elif path == '/rlv2/selectChoice':
        if not queue or queue[0]['type'] != 'SCENE':
            raise ValueError('当前没有待选择的事件')
        from .rogueclassicrooms import handles, select_room
        if handles(current):
            if select_room(current, detail, module_config, private, body.get('choice'), now, rng, extra):
                _advance(current, detail, private, rng, now=now, module_config=module_config)
            return updated, extra
        if theme == 'rogue_3':
            from .roguemix23 import handles_sami_portal_scene, select_sami_portal_choice
            if handles_sami_portal_scene(current, private):
                outcome = select_sami_portal_choice(current, detail, module_config, private,
                                                    body.get('choice'), now=now, rng=rng)
                if outcome == 'advance':
                    _advance(current, detail, private, rng, now=now, module_config=module_config)
                return updated, extra
        if theme in ('rogue_2', 'rogue_3', 'rogue_4', 'rogue_5'):
            from .roguealtendings import handles as handles_alt_ending, select_choice as select_alt_ending
            if handles_alt_ending(current, private):
                outcome = select_alt_ending(current, detail, private, body.get('choice'), now=now, rng=rng)
                if outcome == 'advance':
                    _advance(current, detail, private, rng, now=now, module_config=module_config)
                return updated, extra
            from .rogueclassicspecial import handles as handles_classic_special, select_choice as select_classic_special
            if handles_classic_special(current, private):
                if select_classic_special(current, detail, module_config, private,
                                          body.get('choice'), now=now, rng=rng):
                    _advance(current, detail, private, rng, now=now, module_config=module_config)
                return updated, extra
        if theme == 'rogue_6':
            from .rogue6evacuate import handles as handles_shortcut, select as select_shortcut
            if handles_shortcut(current):
                outcome = select_shortcut(current, detail, module_config, private,
                                          body.get('choice'), now=now, rng=rng)
                if outcome == 'advance':
                    _advance(current, detail, private, rng, now=now, module_config=module_config)
                elif outcome == 'back':
                    _maybe_pursuit(current, detail, private, rng)
                return updated, extra
            from .rogueportalduel import handles as handles_duel, select as select_duel
            if handles_duel(current, private):
                if select_duel(current, detail, private, body.get('choice')) == 'advance':
                    _advance(current, detail, private, rng, now=now, module_config=module_config)
                return updated, extra
            from .rogue6special import handles as handles_special, select as select_special
            if handles_special(current):
                if select_special(current, detail, module_config, private,
                                  body.get('choice'), now=now, rng=rng):
                    _advance(current, detail, private, rng, now=now, module_config=module_config)
                return updated, extra
            from .rogue6sunpath import handles_button as handles_sunpath_button, select_button
            if handles_sunpath_button(current, private):
                select_button(current, detail, private, body.get('choice'))
                return updated, extra
            from .rogue6ending4scenes import (
                handles_cartography, select_cartography_choice,
                handles_revival, select_revival_choice,
                finish_revival_scene, REVIVE_ENTER)
            if handles_cartography(current, private):
                outcome = select_cartography_choice(
                    current, detail, private, body.get('choice'), now=now)
                if outcome == 'advance':
                    _advance(current, detail, private, rng,
                             now=now, module_config=module_config)
                return updated, extra
            if handles_revival(current, private):
                scene_id = queue[0]['content']['scene']['id']
                if scene_id == REVIVE_ENTER:
                    outcome = select_revival_choice(
                        current, detail, private, body.get('choice'), now=now)
                else:
                    outcome = finish_revival_scene(
                        current, private, body.get('choice'))
                if outcome == 'advance':
                    _advance(current, detail, private, rng,
                             now=now, module_config=module_config)
                return updated, extra
            from .rogue6ending4 import handles as handles_ending4, select_choice as select_ending4
            if handles_ending4(current, private):
                outcome = select_ending4(current, detail, private, body.get('choice'))
                if outcome == 'advance':
                    _advance(current, detail, private, rng,
                             now=now, module_config=module_config)
                return updated, extra
            from .rogueportal import handles as handles_portal, select as select_portal
            if handles_portal(current):
                outcome = select_portal(current, detail, module_config, private,
                                        body.get('choice'), rng, now=now)
                if outcome == 'complete':
                    _advance(current, detail, private, rng, now=now, module_config=module_config)
                return updated, extra
            from .rogue6exit import handles as handles_exit, select as select_exit
            if handles_exit(current):
                outcome = select_exit(current, detail, module_config,
                    body.get('choice'), now=now, rng=rng, private=private)
                if outcome == 'advance':
                    _advance(current, detail, private, rng, now=now, module_config=module_config)
                return updated, extra
            from .rogue6ending3 import handles as handles_ending3, select_choice as select_ending3
            if handles_ending3(current, private):
                outcome = select_ending3(current, detail, private, body.get('choice'))
                if outcome == 'advance':
                    _advance(current, detail, private, rng,
                             now=now, module_config=module_config)
                return updated, extra
            from .rogue6ending2 import handles as handles_ending2, select_choice as select_ending2
            if handles_ending2(current, private):
                outcome = select_ending2(current, detail, module_config, private,
                    body.get('choice'), now=now, rng=rng)
                if outcome == 'advance':
                    _advance(current, detail, private, rng,
                             now=now, module_config=module_config)
                return updated, extra
            from .rogue6tasks import handles as handles_task, select as select_task
            if handles_task(current, private):
                outcome, target = select_task(current, detail, module_config, private,
                                              body.get('choice'), now=now, rng=rng)
                if outcome == 'advance':
                    if target:
                        from .rogueexploration import reveal
                        reveal(current, target['position'], 0, detail=detail, config=module_config)
                    moving = bool(target and target['move'])
                    _advance(current, detail, private, rng, now=now,
                             module_config=module_config, defer_pursuit=moving)
                    if moving:
                        if (current['player']['cursor']['zone'] != target['zone']
                                or current['player']['pending'] or private.get('routeComplete')):
                            raise ValueError('任务事件结束后目标区域已变化，未传送')
                        key, node = _node(current, target['position'])
                        if key != target['key']:
                            raise ValueError('任务事件目标节点已变化，未传送')
                        # Event-directed travel still arrives at a real node:
                        # preserve the same reveal, relic and nature callbacks
                        # used by other direct movement, without charging AP.
                        _nature_move(current, detail, module_config, node, private)
                        _move_cursor(current, target['position'])
                        from .rogueexploration import arrive
                        arrive(current, private, node, detail=detail, config=module_config)
                        stage, roaming = _battle_stage(current, private, key, node)
                        if stage:
                            _prepare_battle_node(current, detail, private, key, node,
                                                 stage_id=stage, roaming_resident=roaming)
                        elif not _open_node(current, detail, node, now, rng,
                                            module_config=module_config, private=private,
                                            user=updated, topic_table=topic_table,
                                            characters=characters):
                            raise ValueError('任务事件目标无法进入，未传送')
                return updated, extra
            from .rogue6events import handles, select_choice
            if handles(current):
                selected, finished = select_choice(
                    current, detail, module_config, body.get('choice'), now=now,
                    rng=rng, private=private)
                extra.update(selected)
                if finished:
                    _advance(current, detail, private, rng, now=now, module_config=module_config)
                return updated, extra
        scene = queue[0]['content']['scene']
        choice_id = body.get('choice')
        if not isinstance(choice_id, str) or not choice_id:
            raise ValueError('未指定事件选项')
        if not scene['choices'].get(choice_id):
            raise ValueError('该选项不属于当前事件')
        if theme == 'rogue_5':
            from .roguejieyuan import select_gild
            if select_gild(current, detail, module_config, private, choice_id, now=now, rng=rng):
                return updated, extra
        if theme == 'rogue_1' and any(roguephantom.PREFIX + suffix not in roguephantom.held(current)
                                     for suffix in roguephantom.REQUIRED.get(choice_id, ())):
            raise ValueError('缺少该选项所需的收藏品')
        if choice_id == 'choice_leave':
            queue.pop(0)
            _advance(current, detail, private, rng, now=now, module_config=module_config)
            return updated, extra
        if theme == 'rogue_1' and roguephantom.select(current, detail, private, choice_id, now, rng, extra):
            return updated, extra
        from . import rogueincidents
        if theme in rogueincidents.ENTRIES:
            if rogueincidents.select(current, detail, module_config, private, choice_id, now, rng, extra):
                _advance(current, detail, private, rng, now=now, module_config=module_config)
            return updated, extra
        from .roguerewards import unlocked_relic_ids
        definition = _apply_choice(current, detail, theme, choice_id, now, extra, rng,
                                   module_config=module_config,
                                   unlocked_ids=unlocked_relic_ids(private))
        if not isinstance(definition, dict):
            raise ValueError('该事件选项缺少效果定义')
        follow = definition.get('choices')
        next_scene = detail['choices'].get(choice_id, {}).get('nextSceneId')
        if theme == 'rogue_2' and choice_id == 'choice_ro2_8_3':
            # The repeat roll has no static nextSceneId. Use the same outcome
            # as water_rule so the client actually redraws the new menu.
            next_scene = 'scene_ro2_8_4' if follow == ['choice_ro2_8_8'] else 'scene_ro2_8_1'
        if isinstance(follow, str) or 'battleStages' in definition:
            # A terminal event battle is a stage ID (or a documented stage
            # prefix), never an iterable of one-character choice IDs.
            if 'battleStages' in definition:
                stage_ids = definition['battleStages']
            else:
                stage_ids = ([follow] if follow in detail['stages'] else
                             sorted(s for s in detail['stages'] if follow.endswith('_') and s.startswith(follow)))
            if not stage_ids or next_scene or any(stage not in detail['stages'] for stage in stage_ids):
                raise ValueError('事件战斗分支配置无效')
            key, node = _node(current, current['player']['cursor']['position'])
            node['stage'] = rng.choice(stage_ids)
            _prepare_battle_node(current, detail, private, key, node)
        elif next_scene:
            # Scene identity and enabled choices must move together, or native
            # UI keeps showing the previous scene and submits stale options.
            queue[0]['content'] = _scene_content(next_scene, follow or ['choice_leave'], detail, current=current, rng=rng)
        elif isinstance(follow, list) and follow and follow != ['choice_leave']:
            queue[0]['content'] = _scene_content(scene['id'], follow, detail, current=current)
        else:
            queue.pop(0)
            _advance(current, detail, private, rng, now=now, module_config=module_config)
    else:
        raise ValueError('未知肉鸽地图操作')
    if not private.get('routeComplete') and (
            private.get('portal') or current['player']['cursor']['zone'] < 6):
        # 与 _advance 内同款守卫：结局区（第六/七层）不准备追猎——
        # 该层 type-4 节点是结局 Boss，追猎战斗结算必然节点不匹配而死锁。
        _maybe_pursuit(current, detail, private, rng)
    return updated, extra
