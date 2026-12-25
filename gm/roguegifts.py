"""Tree-sea pool gifts and actual zone-entry rewards, without storage IO.

Public tables identify the reward class, but not server weights. Random gifts
use the existing supported item pool; rare moves additionally use item rarity.
"""
import random


# Community pool observations identify members but do not publish an official
# server weight table; the offline picker uses uniform selection.
_SMALL_GIFT_POOL = (
    'rogue_6_relic_legacy_5', 'rogue_6_relic_legacy_8',
    'rogue_6_relic_legacy_12', 'rogue_6_relic_legacy_15',
    'rogue_6_relic_legacy_18', 'rogue_6_relic_legacy_33',
    'rogue_6_relic_legacy_64', 'rogue_6_relic_legacy_68',
    'rogue_6_relic_legacy_70', 'rogue_6_relic_legacy_72',
    'rogue_6_relic_legacy_78', 'rogue_6_relic_legacy_84',
    'rogue_6_relic_legacy_87', 'rogue_6_relic_legacy_114',
    'rogue_6_relic_legacy_130', 'rogue_6_relic_fight_17',
    'rogue_6_relic_fight_27',
)


def board(buff):
    return {entry['key']: entry.get('valueStr') if entry.get('valueStr') is not None
            else entry.get('value') for entry in buff.get('blackboard', [])}


def forget_removed_relic_history(before, after, private):
    """Drop per-instance visit records only after the corresponding relic leaves."""
    old = ((before or {}).get('inventory') or {}).get('relic') or {}
    new = ((after or {}).get('inventory') or {}).get('relic') or {}
    if not isinstance(old, dict) or not isinstance(new, dict) or not isinstance(private, dict):
        return
    histories = {'rogue_6_relic_cargo_14': 'fieldNotesTypes',
                 'rogue_6_relic_cargo_21': 'stampCardTypes',
                 'rogue_6_relic_artifact_1': 'terminalShopVisits'}
    for index, item in old.items():
        if not isinstance(index, str) or not isinstance(item, dict):
            continue
        rid, ts = item.get('id'), item.get('ts', 0)
        if rid not in histories and rid != 'rogue_6_relic_cargo_20':
            continue
        replacement = new.get(index)
        if (isinstance(replacement, dict) and replacement.get('id') == rid
                and replacement.get('ts', 0) == ts):
            continue
        ledger = private.get(histories.get(rid))
        if isinstance(ledger, dict):
            ledger.pop(f'{index}:{rid}:{ts}', None)
        if rid == 'rogue_6_relic_cargo_20':
            ledger = private.get('surveyZoneRewards')
            if isinstance(ledger, list):
                suffix = f'/{index}/{ts}'
                ledger[:] = [entry for entry in ledger
                             if not (isinstance(entry, str) and entry.endswith(suffix))]


def sync_scrap_layers(current, detail):
    """Keep the table-backed scrap-count layer aligned with the inventory."""
    if (current.get('game') or {}).get('theme') != 'rogue_6':
        return
    inventory = ((current.get('module') or {}).get('scrap') or {}).get('inventory')
    relics = (current.get('inventory') or {}).get('relic') or {}
    active = [row for row in relics.values() if isinstance(row, dict)
              and row.get('id') == 'rogue_6_relic_cargo_2' and not row.get('used')]
    if not active:
        return
    if not isinstance(inventory, dict):
        raise ValueError('悲伤的红缺少有效零件背包')
    buffs = [buff for buff in (detail.get('relics', {}).get('rogue_6_relic_cargo_2') or {}).get('buffs', [])
             if isinstance(buff, dict) and buff.get('key') == 'layer_scrap_owned']
    maximum = board(buffs[0]).get('max') if len(buffs) == 1 else None
    if type(maximum) not in (int, float) or not float(maximum).is_integer() or maximum < 0:
        raise ValueError('悲伤的红叠层定义无效')
    for relic in active:
        relic['layer'] = min(len(inventory), int(maximum))


def reward_fully_revealed_zone(current, detail, private):
    """Grant the table's one-time survey reward for an observed main zone."""
    if (current.get('game') or {}).get('theme') != 'rogue_6':
        return
    cursor = (current.get('player') or {}).get('cursor') or {}
    zone = ((current.get('map') or {}).get('zones') or {}).get(str(cursor.get('zone')))
    if not isinstance(zone, dict):
        return
    zone_id, nodes = zone.get('id'), zone.get('nodes')
    if zone_id not in ('zone_1', 'zone_2', 'zone_3', 'zone_4', 'zone_4_1', 'zone_5'):
        return
    active = [(key, item) for key, item in ((current.get('inventory') or {}).get('relic') or {}).items()
              if isinstance(item, dict) and item.get('id') == 'rogue_6_relic_cargo_20'
              and not item.get('used')]
    if not active:
        return
    native = ((((current.get('module') or {}).get('gridZone') or {}).get('zones') or {})
              .get(zone_id, {}).get('nodes'))
    if not isinstance(nodes, dict) or not nodes or not isinstance(native, dict):
        raise ValueError('去踏足缺少区域视野数据')
    if any(not isinstance(node, dict) or node.get('visibility') not in (0, 'NORMAL')
           or not isinstance(native.get(key), dict) or native[key].get('show') is not True
           for key, node in nodes.items()):
        return
    rewards = [board(buff) for buff in (detail.get('relics', {}).get('rogue_6_relic_cargo_20') or {}).get('buffs', [])
               if isinstance(buff, dict) and buff.get('key') == 'zone_clear_reward'
               and board(buff).get('zone_id') == zone_id]
    if len(rewards) != 1 or rewards[0].get('id') != 'rogue_6_gold':
        raise ValueError('去踏足区域奖励定义无效')
    count = rewards[0].get('count')
    if type(count) not in (int, float) or not float(count).is_integer() or count < 0:
        raise ValueError('去踏足区域奖励数量无效')
    ledger = private.setdefault('surveyZoneRewards', [])
    if not isinstance(ledger, list):
        raise ValueError('去踏足奖励记录无效')
    gold = current['player']['property']['gold']
    if type(gold) is not int or gold < 0:
        raise ValueError('去踏足源石锭数据无效')
    for key, item in active:
        receipt = f"{zone_id}/{key}/{item.get('ts', 0)}"
        if receipt not in ledger:
            gold += int(count)
            ledger.append(receipt)
    current['player']['property']['gold'] = gold


def record_battle_layers(current, detail, stage_id, rng, *, perfect=False, stats=None):
    """Update table-backed Tree-Sea relic layers after a victory."""
    if (current.get('game') or {}).get('theme') != 'rogue_6':
        return
    expected = {'rogue_6_relic_legacy_103': 'layer_after_battle_data',
                'rogue_6_relic_cargo_11': 'layer_pass_stage',
                'rogue_6_relic_legacy_136': 'layer_after_perfect_battle',
                'rogue_6_relic_artifact_7': 'layer_after_battle_data'}
    for relic in (current.get('inventory', {}).get('relic') or {}).values():
        if not isinstance(relic, dict) or relic.get('used'):
            continue
        rid = relic.get('id')
        key = expected.get(rid)
        if key is None:
            continue
        definition = (detail.get('relics') or {}).get(rid) or {}
        buffs = [buff for buff in definition.get('buffs', [])
                 if isinstance(buff, dict) and buff.get('key') == key]
        if len(buffs) != 1:
            raise ValueError('战后叠层藏品定义无效')
        values = board(buffs[0])
        maximum = values.get('max')
        initial = values.get('init', 0)
        if type(initial) not in (int, float) or not float(initial).is_integer() or initial < 0:
            raise ValueError('战后叠层藏品初始值无效')
        layer = relic.get('layer', int(initial))
        if (type(maximum) not in (int, float) or not float(maximum).is_integer()
                or maximum < 0 or type(layer) is not int or layer < 0):
            raise ValueError('战后叠层藏品数值无效')
        if layer >= int(maximum):
            continue
        increment = 1
        if rid == 'rogue_6_relic_artifact_7':
            if values.get('suffix') != 'rogue6Relic60KillCnt' or values.get('scale') != 1:
                raise ValueError('仇名录击杀叠层定义无效')
            from .battlelogs import extra_info
            entries = extra_info(stats)
            matching = [value for name, value in entries.items()
                        if name.startswith('SIMPLE,') and name.endswith(',rogue6Relic60KillCnt')]
            if any(value < 0 or value > 999999 for value in matching):
                raise ValueError('仇名录击杀统计无效')
            increment = sum(matching)
            if not increment:
                continue
        elif rid == 'rogue_6_relic_legacy_103':
            probability = values.get('prob')
            if type(probability) not in (int, float) or not 0 <= probability <= 1:
                raise ValueError('圆石祭坛叠层概率无效')
            if rng.random() >= probability:
                continue
        elif rid == 'rogue_6_relic_cargo_11':
            stages = values.get('stage_ids')
            if not isinstance(stages, str):
                raise ValueError('厄运火杆关卡定义无效')
            if stage_id not in stages.split(','):
                continue
        elif not perfect:
            continue
        relic['layer'] = min(int(maximum), layer + increment)


def record_terminal_shop(current, detail, config, private, node_type, shop_key, *, now, rng):
    """Track distinct merchants for the table-backed basic terminal reward."""
    if (current.get('game') or {}).get('theme') != 'rogue_6' or node_type not in (4096, 2097152):
        return
    if not isinstance(private, dict) or not isinstance(shop_key, str) or not shop_key:
        raise ValueError('物联终端缺少商店探索状态')
    from .rogueengine import add_relic
    from .roguerewards import unlocked_relic_ids
    for index, relic in list((current.get('inventory', {}).get('relic') or {}).items()):
        if not isinstance(relic, dict) or relic.get('used') or relic.get('id') != 'rogue_6_relic_artifact_1':
            continue
        definition = (detail.get('relics') or {}).get(relic['id']) or {}
        layers = [board(b) for b in definition.get('buffs', []) if b.get('key') == 'layer_node_in']
        prizes = [board(b) for b in definition.get('buffs', []) if b.get('key') == 'relic_layer_reward']
        if (len(layers) != 1 or len(prizes) != 1
                or layers[0].get('node') != 'BATTLE_SHOP,SCRAP_SHOP'
                or layers[0].get('max') != 2 or prizes[0].get('trig') != 'NODE_INTO'
                or prizes[0].get('target') != 2 or prizes[0].get('id') != 'rogue_6_relic_artifact_2'
                or prizes[0].get('count') != 1 or prizes[0].get('limit') != 1):
            raise ValueError('物联终端的商店奖励定义不匹配')
        layer = relic.get('layer', 0)
        if type(layer) is not int or not 0 <= layer <= 2:
            raise ValueError('物联终端叠层数据无效')
        key = f"{index}:{relic['id']}:{relic.get('ts', 0)}"
        seen = private.setdefault('terminalShopVisits', {}).setdefault(key, [])
        if not isinstance(seen, list) or any(not isinstance(v, str) for v in seen):
            raise ValueError('物联终端商店记录无效')
        if shop_key in seen or layer >= 2:
            continue
        seen.append(shop_key)
        relic['layer'] = layer + 1
        if relic['layer'] == 2:
            add_relic(current, detail, 'rogue_6_relic_artifact_2', now,
                      module_config=config, rng=rng, unlocked_ids=unlocked_relic_ids(private))


def record_stamp_node(current, private, node_type):
    """Count distinct nonbattle node types visited while holding a stamp card.

    The allowlist is an offline interpretation of the table's NOBAT,EMPTY;
    it deliberately excludes duel and battle nodes, which start combat.
    """
    # STORY and STORY_HIDDEN have the same Tree-Sea node name in the topic
    # table. Treat the hidden variant as the same kind, not a second stamp.
    if node_type == 65536:
        node_type = 32768
    types = {8, 16, 32, 64, 128, 512, 1024, 2048, 4096, 8192,
             16384, 32768, 65536, 131072, 524288, 1048576, 2097152,
             4194304, 8388608, 16777216, 33554432, 67108864, 268435456}
    if type(node_type) is not int or node_type not in types:
        return
    for index, relic in (current.get('inventory', {}).get('relic') or {}).items():
        if relic.get('id') != 'rogue_6_relic_cargo_21' or relic.get('used'):
            continue
        layer = relic.get('layer', 0)
        if type(layer) is not int or layer < 0:
            raise ValueError('集点卡叠层数据无效')
        key = f"{index}:{relic['id']}:{relic.get('ts', 0)}"
        seen = private.setdefault('stampCardTypes', {}).setdefault(key, [])
        if node_type not in seen and not (node_type == 32768 and 65536 in seen):
            seen.append(node_type)
            relic['layer'] = min(99, layer + 1)


def record_field_notes_node(current, private, node_type):
    """Track known Tree-Sea node types for the geological squad's notes."""
    # STORY_HIDDEN and STORY both use the same topic-table name; the unknown
    # battle/event appearances still need separate evidence for their count.
    if node_type == 65536:
        node_type = 32768
    # Restrict to supported, identifiable single-node types.
    types = {1, 2, 4, 8, 16, 32, 512, 1024, 2048, 4096, 8192, 32768,
             262144, 2097152, 4194304, 8388608, 16777216, 33554432,
             67108864, 134217728, 268435456}
    if type(node_type) is not int or node_type not in types:
        return
    for index, relic in (current.get('inventory', {}).get('relic') or {}).items():
        if relic.get('id') != 'rogue_6_relic_cargo_14' or relic.get('used'):
            continue
        layer = relic.get('layer', 0)
        if type(layer) is not int or layer < 0:
            raise ValueError('黑流树海笔记叠层数据无效')
        key = f"{index}:{relic['id']}:{relic.get('ts', 0)}"
        seen = private.setdefault('fieldNotesTypes', {}).setdefault(key, [])
        if node_type not in seen and not (node_type == 32768 and 65536 in seen):
            seen.append(node_type)
            relic['layer'] = min(99, layer + 1)


def mark_hide_and_seek(current, zone, rng):
    """Attach the real buoy to one eligible future node for this region."""
    from collections import deque
    names = {1, 2, 4, 16, 32, 512, 1024, 2048, 4096, 8192, 32768,
             65536, 262144, 2097152, 8388608, 16777216, 33554432,
             67108864, 134217728, 268435456}
    position = (current.get('player', {}).get('cursor') or {}).get('position')
    nodes = zone.get('nodes') or {}
    if not isinstance(position, dict) or any(type(position.get(axis)) is not int for axis in ('x', 'y')):
        raise ValueError('迷藏缺少区域入口坐标')
    start = str(position['x'] * 100 + position['y'])
    if start not in nodes:
        raise ValueError('迷藏区域入口不在地图中')
    reachable, pending = {start}, deque([start])
    while pending:
        key = pending.popleft()
        for point in nodes[key].get('next') or []:
            if not isinstance(point, dict) or any(type(point.get(axis)) is not int for axis in ('x', 'y')):
                raise ValueError('迷藏区域地图连接无效')
            neighbor = str(point['x'] * 100 + point['y'])
            if neighbor not in nodes:
                raise ValueError('迷藏区域地图连接缺少节点')
            if neighbor not in reachable:
                reachable.add(neighbor)
                pending.append(neighbor)
    candidates = sorted(k for k, node in nodes.items()
                        if k in reachable and node.get('type') in names and node.get('pos') != position)
    if not candidates:
        raise ValueError('迷藏没有可标记的区域节点')
    node = nodes[(rng or random.SystemRandom()).choice(candidates)]
    attach = node.setdefault('attach', [])
    if 'rogue_6_bubble_07' not in attach:
        attach.append('rogue_6_bubble_07')


def reveal_merchant_nodes(current, detail, config, names):
    """Reveal the two merchant types named by the Tree-Sea relic table."""
    mapping = {'BATTLE_SHOP': 4096, 'SCRAP_SHOP': 2097152}
    if not isinstance(names, str):
        raise ValueError('商店揭示类型缺失')
    kinds = names.split(',')
    if not kinds or any(name not in mapping for name in kinds):
        raise ValueError('商店揭示类型尚未支持')
    if current.get('game', {}).get('theme') != 'rogue_6':
        raise ValueError('商店揭示只能用于黑流树海')
    zone_number = (current.get('player', {}).get('cursor') or {}).get('zone')
    zone = (current.get('map', {}).get('zones') or {}).get(str(zone_number))
    if zone is None:
        return 0
    from .rogueexploration import context, _reveal_keys
    _, zone, native = context(current)
    keys = [key for key, node in zone['nodes'].items() if node.get('type') in
            {mapping[name] for name in kinds}]
    if any(key not in native for key in keys):
        raise ValueError('商店节点缺少对应网格，未揭示地图')
    return _reveal_keys(current, zone, native, keys, detail=detail, config=config)


def grant_pool(current, detail, config, item_id, count, *, now, rng=None, unlocked_ids=()):
    kinds = {'pool_scrap_3': ('MOVE',), 'pool_scrap_6': ('MOVE', 'PASSIVE'),
             'pool_scrap_18': ('MOVE',)}
    if item_id not in kinds and item_id not in ('pool_treasure', 'pool_small_gift'):
        return False
    rng = rng or random.SystemRandom()
    if type(count) is not int or count < 0 or count > 999:
        raise ValueError('获得类效果的数量无效')
    if item_id in ('pool_treasure', 'pool_small_gift'):
        from .roguerewards import relic_pool
        candidates = [rid for rid in relic_pool(current, detail, unlocked_ids=unlocked_ids)
                      if item_id == 'pool_treasure' or rid in _SMALL_GIFT_POOL]
        from .rogueengine import add_relic
        for _ in range(count):
            # Re-evaluate after every acquisition to avoid duplicate grants.
            candidates = [rid for rid in relic_pool(current, detail, unlocked_ids=unlocked_ids)
                          if item_id == 'pool_treasure' or rid in _SMALL_GIFT_POOL]
            if candidates:
                picked = rng.choice(candidates)
            elif ((current.get('game') or {}).get('theme') == 'rogue_6'
                  and 'rogue_6_relic_legacy_1' in (detail.get('relics') or {})
                  and 'rogue_6_relic_legacy_1' in (detail.get('items') or {})):
                # After exhausting this selected pool, the offline fallback
                # keeps the paid acquisition usable. add_relic enforces 100.
                picked = 'rogue_6_relic_legacy_1'
            else:
                raise ValueError('获得类藏品奖池候选不足，未完成发放')
            add_relic(current, detail, picked, now,
                      module_config=config, rng=rng, unlocked_ids=unlocked_ids)
        return True
    else:
        from .roguerewards import supported_scrap_pool
        from .rogue6nodes import scrap_kind
        candidates = [iid for iid in supported_scrap_pool(detail, config)
            if scrap_kind(detail, config, iid) in kinds[item_id]]
        if item_id == 'pool_scrap_18':
            candidates = [iid for iid in candidates
                          if detail['items'][iid].get('rarity') in ('RARE', 'SUPER_RARE')]
    if not candidates:
        raise ValueError('区域奖励缺少已接入的真实主题候选，未消耗奖励')
    for _ in range(count):
        chosen = rng.choice(candidates)
        from .rogue6nodes import grant_scrap
        grant_scrap(current, detail, config, chosen, now=now)
    return True


def zone_entry(current, detail, config, private, *, entry_id, now, rng=None):
    """Award only on actual entry, deduplicated by a host-owned entry ID."""
    if (current.get('game') or {}).get('theme') != 'rogue_6':
        return
    ledger = private.setdefault('zoneGiftEntries', [])
    if entry_id in ledger:
        return
    zone = current['map']['zones'][str(current['player']['cursor']['zone'])]
    from .rogueengine import _immediate
    from .roguerewards import unlocked_relic_ids
    # Snapshot sources: a gift cannot retroactively trigger its own entry buff.
    sources = [owned['id'] for owned in current['inventory']['relic'].values()
               if not owned.get('used')]
    for item_id in sources:
        for buff in detail['relics'].get(item_id, {}).get('buffs', []):
            values = board(buff)
            if buff.get('key') == 'zone_into_node_attach_buff' and values.get('id') == 'rogue_6_bubble_07':
                mark_hide_and_seek(current, zone, rng)
            elif buff.get('key') == 'zone_into_reward':
                allowed = values.get('zone')
                if allowed and zone['id'] not in allowed.split(','):
                    continue
                if values.get('id') == 'employ_6star':
                    from .rogueemploy import grant_six_star
                    count = values.get('count')
                    if type(count) not in (int, float) or not float(count).is_integer():
                        raise ValueError('棋盒应急干员数量无效')
                    grant_six_star(current, detail, int(count), now=now, rng=rng)
                    continue
                _immediate(current, {'buffs': [{'key': 'immediate_reward',
                    'blackboard': buff['blackboard']}]}, detail,
                    now=now, module_config=config, rng=rng,
                    unlocked_ids=unlocked_relic_ids(private))
            elif buff.get('key') == 'map_gen_delta':
                if values.get('force_clear_node_types'):
                    reveal_merchant_nodes(current, detail, config, values['force_clear_node_types'])
                if zone['id'] not in (values.get('force_clear_zones') or '').split(','):
                    continue
                from .rogueexploration import NORMAL
                native = current['module']['gridZone']['zones'][zone['id']]['nodes']
                for key, node in zone['nodes'].items():
                    node['visibility'] = NORMAL
                    native[key]['show'] = True
    ledger.append(entry_id)
