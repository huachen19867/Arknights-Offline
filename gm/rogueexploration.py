"""Tree-sea doors and lookout nodes, using native cursor/visibility fields.

Coordinates use Manhattan diamonds (4/12/24 surrounding cells), never an
invented encoded area. Placement/weights are explicitly offline compatibility
rules; already generated floors are not regenerated or hidden retroactively.
"""
from copy import deepcopy
import random

DOOR = 4194304
LIGHT = 67108864
PORTAL = 8192
NORMAL = 0
HIDE_EVENT = 3
HIDE_BATTLE = 2
_BATTLE_MASK = 134217735
_ALWAYS_VISIBLE = {268435456, 8388608, DOOR, LIGHT}


def context(current):
    cursor = current['player']['cursor']
    zone = current['map']['zones'][str(cursor['zone'])]
    native = current['module']['gridZone']['zones'][zone['id']]['nodes']
    return cursor, zone, native


def expanded(current, private):
    return (current['game'].get('modeGrade', 0) >= 3
            and 'rogue_6_difficulty_1' in private.get('outerUnlocked', []))


def diamond(nodes, position, radius):
    return [key for key, node in nodes.items()
            if abs(node['pos']['x'] - position['x'])
            + abs(node['pos']['y'] - position['y']) <= radius]


def reveal(current, position, radius, *, detail=None, config=None):
    _, zone, native = context(current)
    return _reveal_keys(current, zone, native, diamond(zone['nodes'], position, radius),
                        detail=detail, config=config)


def reveal_after_vehicle(current, detail, config, rng):
    """Apply the Tree-Sea survey squad's table-backed vehicle reveal."""
    if (current.get('game') or {}).get('theme') != 'rogue_6':
        return 0
    count = 0
    for relic in (current.get('inventory', {}).get('relic') or {}).values():
        if not isinstance(relic, dict) or relic.get('used') or relic.get('id') != 'rogue_6_band_24':
            continue
        buffs = [buff for buff in (detail.get('relics', {}).get(relic['id']) or {}).get('buffs', [])
                 if isinstance(buff, dict) and buff.get('key') == 'random_node_clear_on_vehicle_move']
        from .roguegifts import board
        value = board(buffs[0]).get('count') if len(buffs) == 1 else None
        if type(value) not in (int, float) or not float(value).is_integer() or value < 0:
            raise ValueError('踏足遍历分队揭示数量配置无效')
        count += int(value)
    if not count:
        return 0
    _, zone, native = context(current)
    from .rogueweatherlocal import blocks_reveal
    candidates = []
    for key, node in zone['nodes'].items():
        state = native.get(key)
        if not isinstance(state, dict):
            raise ValueError('踏足遍历分队缺少网格视野数据')
        if ((state.get('show') is False or node.get('visibility') not in (None, NORMAL, 'NORMAL'))
                and not (state.get('state') == 0 and blocks_reveal(current, node['pos']))):
            candidates.append(key)
    chosen = (rng or random.SystemRandom()).sample(sorted(candidates), min(count, len(candidates)))
    return _reveal_keys(current, zone, native, chosen, detail=detail, config=config)


def _reveal_keys(current, zone, native, keys, *, detail=None, config=None):
    count = 0
    for key in keys:
        node, state = zone['nodes'][key], native[key]
        from .rogueweatherlocal import blocks_reveal
        if state.get('state') == 0 and blocks_reveal(current, node['pos']):
            # Keep the occupied unknown placeholder visible. A completed or
            # currently occupied node retains its already observed content.
            state['show'] = True
            continue
        if state.get('show') is False or node.get('visibility') not in (None, NORMAL, 'NORMAL'):
            count += 1
        state['show'] = True
        node['visibility'] = NORMAL
    if count and detail is not None and config is not None:
        from .rogue6nodes import on_nature_event
        on_nature_event(current, detail, config, 'reveal', revealed_count=count)
    return count


def place(nodes, zone, entrance, private, weights, rng):
    """One lookout II..V; a paired door III..V. No singleton door sampling."""
    private['lookoutVisited'] = [r for r in private.get('lookoutVisited', [])
                                 if not r.startswith(f'{zone}/')]
    distance = lambda n: abs(n['pos']['x'] - entrance['x']) + abs(n['pos']['y'] - entrance['y'])
    candidates = [key for key, n in nodes.items() if n['type'] in (1, 2, 16, 32, 512)
                  and distance(n) >= 3]
    if zone in (2, 3, 4, 5) and LIGHT in weights and candidates:
        key = rng.choice(candidates)
        nodes[key]['type'] = LIGHT
        nodes[key].pop('stage', None)
        candidates.remove(key)
    pairs = {}
    if zone in (3, 4, 5) and DOOR in weights and len(candidates) >= 2:
        first = rng.choice(candidates)
        candidates.remove(first)
        # The second entrance stays away from the first where possible.
        p = nodes[first]['pos']
        second = max(candidates, key=lambda key: (
            abs(nodes[key]['pos']['x'] - p['x']) + abs(nodes[key]['pos']['y'] - p['y']), key))
        for key in (first, second):
            nodes[key]['type'] = DOOR
            nodes[key].pop('stage', None)
        pairs = {first: second, second: first}
    private.setdefault('doorPairs', {})[str(zone)] = pairs


def _unknown_visibility(node):
    """Use the native hidden-event/battle foresight values, never a fake enum."""
    node_type = node.get('type')
    if type(node_type) is not int:
        raise ValueError('地图节点类型无效，不能初始化迷雾占位')
    return HIDE_BATTLE if node_type & _BATTLE_MASK else HIDE_EVENT


def initialize_visibility(current, private, *, detail=None, config=None, rng=None):
    """Show fogged nodes as native unknown-event/battle placeholders.

    The client distinguishes a node being present (`gridZone.show`) from its
    information being observed (`visibility`). Unobserved event and battle
    nodes stay on the map; their native foresight values render the two unknown
    placeholders. Initial observation follows paths, not geometric proximity.
    """
    _, zone, native = context(current)
    hidden_exit = None
    exits = [key for key, node in zone['nodes'].items() if node.get('type') == 8388608]
    if current['game'].get('modeGrade', 0) >= 3 and exits:
        # PRTS N3 removes the advance reveal of one danger-end, not the exit
        # itself. No source gives per-terminal weights: use the map RNG for
        # an explicit offline uniform choice; natural observation still works.
        hidden_exit = (rng or random).choice(exits)
    for key, node in zone['nodes'].items():
        state = native.get(key)
        if not isinstance(state, dict):
            raise ValueError('网格节点缺少原生显示状态')
        state['show'] = True
        node['visibility'] = (NORMAL if node.get('type') in _ALWAYS_VISIBLE and key != hidden_exit
                              else _unknown_visibility(node))

    cursor = current['player']['cursor']
    if cursor.get('position') is not None:
        # The screenshot's F1-T02 entrance has occupied cells immediately to
        # either side, but no paths to them: those cells must remain unknown.
        position = cursor['position']
        key = str(position['x'] * 100 + position['y'])
        entrance = zone['nodes'].get(key)
        if entrance is not None:
            keys = {key}
            keys.update(str(point['x'] * 100 + point['y'])
                        for point in entrance.get('next', []))
            _reveal_keys(current, zone, native, keys, detail=detail, config=config)
    for node in zone['nodes'].values():
        if node.get('type') == LIGHT:
            # 出生时基础揭示4格；N3+科技提升到12格，抵达时再扩大范围。
            reveal(current, node['pos'], 2 if expanded(current, private) else 1,
                   detail=detail, config=config)


def restore_visibility(current, *, force=False):
    """Migrate old invisible fog cells into visible native unknown placeholders."""
    if (current.get('game') or {}).get('theme') != 'rogue_6':
        return 0
    grid = (current.get('module') or {}).get('gridZone') or {}
    changed = 0
    for zone in (current.get('map') or {}).get('zones', {}).values():
        # HIDE_INVISIBLE=1 is a real client enum, but every occupied cell in this
        # offline map must render as PRESAGE=3 or HIDE_BATTLE=2 while unexplored.
        # Normalize legacy string enum names too; repeated reveals must not count
        # an old "NORMAL" string as a newly discovered cell.
        native = grid.get('zones', {}).get(zone.get('id'), {}).get('nodes', {})
        for key, node in zone.get('nodes', {}).items():
            state = native.get(key)
            old = node.get('visibility')
            value = ({'NORMAL': 0, 'HIDE_INVISIBLE': 1,
                      'HIDE_BATTLE': 2, 'PRESAGE': 3}.get(old, old)
                     if isinstance(old, str) else old)
            if (isinstance(state, dict) and state.get('show') is False
                    and type(state.get('state')) is int and state['state'] == 0
                    and (value is None or (type(value) is int and value == NORMAL))):
                # Old saves may hide an unexplored node only via show=False,
                # even with a missing/normal visibility value. Preserve its
                # fog before enabling the occupied native grid cell.
                node['visibility'] = (NORMAL if node.get('type') in _ALWAYS_VISIBLE
                                      else _unknown_visibility(node))
                changed += 1
            elif type(value) is int and value == 1:
                node['visibility'] = (NORMAL if node.get('type') in _ALWAYS_VISIBLE
                                      else _unknown_visibility(node))
                changed += 1
            elif type(value) is int and value in (NORMAL, HIDE_BATTLE, HIDE_EVENT):
                if old != value:
                    node['visibility'] = value
                    changed += 1
            if isinstance(state, dict) and state.get('show') is not True:
                state['show'] = True
                changed += 1
    return changed


def arrive(current, private, node, *, detail=None, config=None):
    """First lookout visit grants AP even when savage occupies the node."""
    if current['game']['theme'] != 'rogue_6' or node.get('type') != LIGHT:
        return False
    cursor, zone, native = context(current)
    key = str(node['pos']['x'] * 100 + node['pos']['y'])
    receipt = f"{cursor['zone']}/{key}"
    visited = private.setdefault('lookoutVisited', [])
    if receipt in visited:
        return False
    visited.append(receipt)
    grid = current['module']['gridZone']
    grid['stepRemain'] += 1
    grid['needConfirmStepZero'] = False
    reveal(current, node['pos'], 3 if expanded(current, private) else 2,
           detail=detail, config=config)
    return True


def enter_door(current, private, node, *, detail=None, config=None):
    if node.get('type') != DOOR:
        return False
    cursor, zone, native = context(current)
    key = str(node['pos']['x'] * 100 + node['pos']['y'])
    target = private.get('doorPairs', {}).get(str(cursor['zone']), {}).get(key)
    if target not in zone['nodes'] or zone['nodes'][target].get('type') != DOOR:
        raise ValueError('曲折密道缺少成对出口，未传送')
    cleared = private.setdefault('cleared', {}).setdefault(str(cursor['zone']), [])
    for index in (key, target):
        native[index]['state'] = 1  # native RECURSIVE, never a spent one-off
        if index not in cleared:
            cleared.append(index)
    cursor['position'] = deepcopy(zone['nodes'][target]['pos'])
    trace = current['player'].setdefault('trace', [])
    if not trace or trace[-1] != cursor:
        trace.append(deepcopy(cursor))
    reveal(current, cursor['position'], 1, detail=detail, config=config)
    current['player']['state'] = 'WAIT_MOVE'
    return True
