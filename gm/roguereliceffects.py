'''Acquisition and victory are events; inventory and vision layers are projections.'''
from collections import Counter

from .rogueimmediate import board, grant_scalar
from .roguenumeric23 import _held_buffs


def effects(current, detail, key):
    for buff in _held_buffs(current, detail):
        if buff['key'] == key:
            yield board(buff)


def overflow(current, detail):
    return next(effects(current, detail, 'vision_limitation_up'), None) is not None


def refresh_rules(current, detail):
    extra = sum(int(data['count']) for data in effects(current, detail, 'add_node_refresh_count'))
    schedule = next(effects(current, detail, 'set_node_refresh_cost'), None)
    costs = list(map(int, schedule['cost'].split(','))) if schedule else []
    first = next(effects(current, detail, 'zone_node_refresh'), None)
    return extra, costs, first


def enter_sarkaz(current, detail, config, private, zone, rng, now):
    from .rogueincidents import pool
    from .rogueending45 import grant_fragment
    area = current['map']['zones'][str(zone)]
    claimed = private.setdefault('sarkazRelicFloors', [])
    if area.get('zoneType') not in ('NORMAL', 'SP') or zone in claimed:
        return
    from .roguesarkaz import enter_wishes
    enter_wishes(current, config, rng, now)
    secret = area['zoneType'] == 'SP'
    for data in effects(current, detail, 'secret_into_reward' if secret else 'zone_into_reward'):
        if (not secret and data['zone'] != area['id']) or data.get('trader_return'):
            continue
        if data['id'] == 'pool_fragment_3':
            candidates = pool(current, detail, config, private, 'INSPIRATION')
            for _ in range(int(data['count'])):
                grant_fragment(current, config, rng.choice(candidates), now)
        elif data['id'] in ('rogue_4_gold', 'rogue_4_max_weight'):
            reward(current, detail, data, config)
    claimed.append(zone)


def enter_sarkaz_node(current, detail, config, node_type, now):
    from .roguevehicles import _NODE_MASKS
    from .rogueending45 import grant_fragment
    if node_type & _NODE_MASKS['BATTLES']:
        return
    if node_type == _NODE_MASKS['BATTLE_SHOP']:
        upgrades = current['module']['nodeUpgrade']['nodeTypeInfoMap']['BATTLE_SHOP']
        if upgrades.get('tempUpgrade') == 'temp_update_6':
            current['player']['property']['gold'] += 3
    for data in effects(current, detail, 'condition_node_into_reward'):
        if (data.get('node') == 'NOBAT' and data.get('condition_fragments_total_weight')
                and current['module']['fragment']['totalWeight'] >= data['condition_count']):
            reward(current, detail, data, config)
    for data in effects(current, detail, 'node_into_reward'):
        if data.get('id') == 'pool_fragment_5' and _NODE_MASKS.get(data['node']) == node_type:
            for _ in range(int(data['count'])):
                grant_fragment(current, config, 'rogue_4_fragment_I_1', now)


def refresh_nodes(current, detail, nodes, *, acquired=None):
    extra, costs, first = refresh_rules(current, detail)
    if acquired is not None:
        extra = sum(int(board(buff)['count']) for buff in acquired['buffs']
                    if buff['key'] == 'add_node_refresh_count')
        if not extra:
            return
    for node in nodes.values():
        refresh = node.get('refresh') or {}
        if node['type'] in (4, 32768, 65536) or not refresh.get('count'):
            continue
        refresh['count'] += extra
        if acquired is None:
            if first:
                refresh['cost'] = int(first['cost'])
            elif costs:
                refresh['cost'] = costs[0]


def sync(current, detail, config=None):
    if current.get('game', {}).get('theme') == 'rogue_4' and current.get('module', {}).get('fragment'):
        from .rogueending45 import _config, _fragment_weights
        _fragment_weights(current, _config(current, config), detail)
    owned = [row for row in (current.get('inventory', {}).get('relic') or {}).values()
             if isinstance(row, dict) and not row.get('used')]
    counts = Counter()
    for row in owned:
        item = detail.get('items', {}).get(row.get('id'), {})
        if item.get('type') == 'RELIC':
            counts[item.get('subType')] += row.get('count', 1)
    for row in owned:
        for buff in detail.get('relics', {}).get(row.get('id'), {}).get('buffs') or []:
            key = buff['key']
            if key == 'layer_copper_owned':
                from .roguecopper import _lucky_counts
                if config is None:
                    from .mailcore import load_roguelike_topic
                    config = load_roguelike_topic()['modules']['rogue_5']
                bag = current['module']['copper']['bag']
                data = board(buff)
                count = _lucky_counts(detail, config, bag, bag)[data['lucky_level']]
                row['layer'] = min(int(data['max']), count)
            elif key == 'layer_portal_change_layer':
                zone = current['player']['cursor']['zone']
                area = current['map']['zones'].get(str(zone), {})
                row['layer'] = int(area.get('id') in detail['gameConst']['portalZones'])
            elif key in ('layer_vision', 'layer_relic_owned'):
                data = board(buff)
                if data['src'] != row['id']:
                    continue
                if key == 'layer_vision':
                    if config is None:
                        from .mailcore import load_roguelike_topic
                        config = load_roguelike_topic()['modules']['rogue_3']
                    maximum = config['vision']['moduleConsts']['maxVision']
                    vision = current['module']['vision']
                    vision['isMax'] = vision['value'] >= maximum
                    value = vision['value'] - maximum
                else:
                    value = sum(counts[sub] for sub in data['sub_type'].split(',')) * data['scale']
                row['layer'] = int(max(0, min(value, data['max'])))


def convert(current, detail, data):
    prop = current['player']['property']
    hp = prop['hp']
    items = detail['items']
    source = items[data['id_a']]['type']
    if source not in ('HP', 'HPMAX') or items[data['id_b']]['type'] != 'SHIELD':
        raise ValueError('Unsupported relic conversion')
    if source == 'HPMAX':
        prop['shield'] += hp['max']
        hp['max'] = 1
    else:
        prop['shield'] += max(0, hp['current'] - 1)
    hp['current'] = min(hp['current'], 1)


def reward(current, detail, data, config=None):
    item_id, amount = data['id'], int(data['count'])
    kind = detail['items'][item_id]['type']
    if kind == 'HP':
        hp = current['player']['property']['hp']
        hp['current'] = max(1, min(hp['max'], hp['current'] + amount))
    elif kind == 'MAX_WEIGHT' and item_id == 'rogue_4_max_weight':
        from .roguesarkaz import _apply_carry_delta
        _apply_carry_delta(current['module']['fragment'], config, amount)
    elif kind in ('GOLD', 'SHIELD', 'POPULATION'):
        from .roguecopper import _scalar
        _scalar(current, detail, item_id, amount)
    elif not grant_scalar(current, detail, item_id, amount, config):
        raise ValueError('Unsupported relic reward: ' + item_id)


def gift(current, detail, key, config):
    for data in effects(current, detail, key):
        reward(current, detail, data, config)
    if current['game']['theme'] == 'rogue_5' and config:
        from .roguecopper import _buffs
        for coin in current['module']['copper']['bag'].values():
            if coin['isDrawn']:
                for buff in _buffs(detail, config, coin['id']):
                    if buff['key'] == key and board(buff)['id'] in detail['items']:
                        reward(current, detail, board(buff), config)


def advance(current, detail, key, increment=1):
    for row in current['inventory']['relic'].values():
        if row.get('used'):
            continue
        for buff in detail['relics'].get(row['id'], {}).get('buffs') or []:
            if buff['key'] != key:
                continue
            data = board(buff)
            layer = row.get('layer', int(data.get('init', 0)))
            if layer < data['max']:
                delta = increment(data) if callable(increment) else increment
                row['layer'] = min(int(data['max']), layer + int(delta))


def victory(current, detail, config, node_type, *, perfect=False, stats=None, rng=None, sky=False):
    if current['game']['theme'] == 'rogue_4' and perfect:
        for data in effects(current, detail, 'gain_on_perfect'):
            if data['id'] == 'rogue_4_max_weight':
                reward(current, detail, data, config)
    if current['game']['theme'] not in ('rogue_2', 'rogue_3'):
        for data in effects(current, detail, 'battle_extra_reward'):
            if not data.get('is_zone_end_battle') and 'trig_type' not in data:
                reward(current, detail, data, config)
    def battle_increment(data):
        if 'suffix' in data:
            from .battlelogs import extra_info
            matches = [count for name, count in extra_info(stats).items()
                       if name.startswith('SIMPLE,') and name.endswith(',' + data['suffix'])]
            if any(count < 0 or count > 999999 for count in matches):
                raise ValueError('Invalid relic battle count')
            return sum(matches) * data['scale']
        if 'prob' in data:
            return int(rng.random() < data['prob'])
        return 1

    if current['game']['theme'] != 'rogue_6':
        advance(current, detail, 'layer_after_battle_data', battle_increment)
        if perfect:
            advance(current, detail, 'layer_after_perfect_battle')
        if sky:
            advance(current, detail, 'layer_pass_sky_battle')
        if node_type == 2:
            advance(current, detail, 'layer_after_battle_node', lambda data: data['node'] == 'BATTLE_ELITE')
    else:
        for data in effects(current, detail, 'battle_extra_drop'):
            if (data.get('id') == 'rogue_6_shield' and 'has_less' in data
                    and current['player']['property']['shield'] < data['has_less']):
                reward(current, detail, data, config)
    sync(current, detail, config)
