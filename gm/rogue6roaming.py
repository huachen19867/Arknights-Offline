"""Tree-Sea roaming residents; native savage overlay, never a node-type rewrite.

PRTS snapshot rules and native stage ids are documented in the accompanying
20261022 audit. Direction/stage selection is an explicit offline policy: the
server's random weights and t8/t9 b/c selection conditions are not public.
"""
from collections import deque
from decimal import Decimal, ROUND_FLOOR

EMPTY = 268435456
SETTLEMENT = 134217728
FORBIDDEN = {8, 4096, 2097152, 4194304, 8388608, 16777216,
             32768, 65536, SETTLEMENT}
BASE_STAGES = ('ro6_t_8', 'ro6_t_9')
STAGE_REWARDS = {stage: reward
                 for base, reward in (('ro6_t_8', (15, 3)), ('ro6_t_9', (18, 5)))
                 for stage in (base, base + '_b', base + '_c')}


def _context(current):
    zone_id = str(current['player']['cursor']['zone'])
    zone = current['map']['zones'][zone_id]
    native = current['module']['gridZone']['zones'][zone['id']]['nodes']
    return zone_id, zone['nodes'], native


def _key(position):
    return str(position['x'] * 100 + position['y'])


def _neighbors(nodes, key):
    return sorted({_key(point) for point in nodes[key].get('next', [])
                   if _key(point) in nodes})


def occupied(current):
    if current.get('game', {}).get('theme') != 'rogue_6':
        return {}
    _, _, native = _context(current)
    return {key: data['content']['savage']['stageId']
            for key, data in native.items()
            if isinstance(data.get('content', {}).get('savage'), dict)
            and data['content']['savage'].get('stageId') in STAGE_REWARDS}


def battle_stage(current, key):
    """Resolve a temporary battle without changing the conceptual node type."""
    return occupied(current).get(key)


def initialize(current, private, detail, rng, *, from_memory=False):
    """Seed a newly generated floor once, after grid and cleared initialization.

    Normal maps fill up to three reachable natural EMPTY nodes within five
    actual edges of a camp. Memory replacement maps choose a 0..3 cap. Callers
    rebuilding the same zone must clear this helper's private zone entry first.
    Never seed a legacy save implicitly while loading it.
    """
    if current.get('game', {}).get('theme') != 'rogue_6':
        return []
    zone_id, nodes, native = _context(current)
    states = private.setdefault('roamingResidents', {})
    if zone_id in states:
        return []
    camps = [key for key, node in nodes.items() if node.get('type') == SETTLEMENT]
    stages = [stage for stage in BASE_STAGES if stage in detail.get('stages', {})]
    if not camps or not stages:
        return []
    cleared = set(private.get('cleared', {}).get(zone_id, []))
    distance, todo = {key: 0 for key in camps}, deque(camps)
    while todo:
        key = todo.popleft()
        if distance[key] == 5:
            continue
        for neighbor in _neighbors(nodes, key):
            if neighbor not in distance:
                distance[neighbor] = distance[key] + 1
                todo.append(neighbor)
    candidates = sorted(key for key in distance if nodes[key].get('type') == EMPTY
                        and key not in cleared
                        and not native[key].get('content', {}).get('savage'))
    cap = rng.choice([0, 1, 2, 3]) if from_memory else 3
    selected = []
    while candidates and len(selected) < cap:
        key = rng.choice(candidates)
        candidates.remove(key)
        native[key].setdefault('content', {})['savage'] = {'stageId': rng.choice(stages)}
        selected.append(key)
    states[zone_id] = {'initialized': True, 'fromMemory': bool(from_memory)}
    return selected


def advance(current, private, rng, *, protected=()):
    """One successful movement tick, along one actual edge per resident.

    Call after each real route edge (not on failed requests or zero-length
    moves). Protect the player's arrival/battle target to keep its encounter
    stable; occupancy collisions are resolved in sorted source order. Both are
    explicit compatibility policies pending a native move response capture.
    """
    residents = occupied(current)
    if not residents:
        return []
    zone_id, nodes, native = _context(current)
    cleared = set(private.get('cleared', {}).get(zone_id, []))
    blocked = set(protected) | {_key(current['player']['cursor']['position'])}
    reserved = set(residents)
    moves = []
    for source, stage in sorted(residents.items()):
        if source in blocked:
            continue
        choices = [key for key in _neighbors(nodes, source)
                   if key not in cleared and key not in blocked and key not in reserved
                   and nodes[key].get('type') not in FORBIDDEN
                   and not native[key].get('content', {}).get('savage')]
        if not choices:
            continue
        destination = rng.choice(choices)
        reserved.remove(source)
        reserved.add(destination)
        native[source]['content']['savage'] = None
        native[destination].setdefault('content', {})['savage'] = {'stageId': stage}
        moves.append((source, destination))
    return moves


def assert_walkable(current, keys):
    """Reject crossing occupied intermediates; battle destination is excluded."""
    if any(key in occupied(current) for key in keys):
        raise ValueError('不能徒步穿越流窜居民占领的节点')


def victory(current, private, key, stage_id):
    """Consume only a matching successful roaming battle, leaving an EMPTY.

    Call before normal node completion, which owns reward flow/exit handling.
    Defeats must not call this hook. Repeated settlement is an inert no-op.
    """
    if battle_stage(current, key) != stage_id:
        return False
    zone_id, nodes, native = _context(current)
    native[key]['content']['savage'] = None
    nodes[key]['type'] = EMPTY
    nodes[key].pop('stage', None)
    cleared = private.setdefault('cleared', {}).setdefault(zone_id, [])
    if key not in cleared:
        cleared.append(key)
    native[key]['state'] = 2
    return True


def clear_region(current):
    """On settlement victory remove all overlays without destroying base nodes."""
    residents = occupied(current)
    if not residents:
        return []
    _, _, native = _context(current)
    for key in residents:
        native[key]['content']['savage'] = None
    return sorted(residents)


def experience(stage_id, private):
    from .rogueexp import EXP_NODES
    base, _ = STAGE_REWARDS[stage_id]
    multiplier = Decimal('1.1') ** sum(
        key in private.get('outerUnlocked', []) for key in EXP_NODES)
    return int((Decimal(base) * multiplier).to_integral_value(rounding=ROUND_FLOOR))


def battle_rewards(active):
    _, gold = STAGE_REWARDS[active['stageId']]
    return [{'index': '0', 'items': [{'sub': 0, 'id': 'rogue_6_gold', 'count': gold * 2}],
             'done': False, 'exDrop': False, 'exDropSrc': ''}]
