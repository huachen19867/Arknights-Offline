"""Native static Tree-Sea resident settlements with bounded compatibility odds."""

BATTLE_SAVAGE = 134217728
_RANGES = {2: (4, 15), 4: (4, 15), 5: (5, 15)}
_DRAWABLE_TYPES = {1, 2, 16, 32, 512, 4096, 2097152}
_REPLACEABLE_TYPES = {16, 32, 512}
_MIN_MODE_GRADE = 4
STAGE_REWARDS = {'ro6_t_10': (25, 5), 'ro6_t_11': (30, 5)}


def _node_key(position):
    if (not isinstance(position, dict) or type(position.get('x')) is not int
            or type(position.get('y')) is not int):
        raise ValueError('居民据点候选节点坐标无效')
    return str(position['x'] * 100 + position['y'])


def _distance(nodes, entrance, destination):
    start, target = _node_key(entrance), _node_key(destination)
    if start not in nodes or target not in nodes:
        return None
    distances, todo = {start: 0}, [start]
    while todo:
        key = todo.pop(0)
        if key == target:
            return distances[key]
        for point in nodes[key].get('next') or []:
            neighbor = _node_key(point)
            if neighbor in nodes and neighbor not in distances:
                distances[neighbor] = distances[key] + 1
                todo.append(neighbor)
    return None


def place(nodes, entrance, exits, zone, weights, rng, *, mode_grade=0,
          available_stages=()):
    """Optionally place at most one static resident battle on a floor.

    ``nodes`` is the newly generated native node dictionary. ``entrance`` is a
    native position and ``exits`` may be positions or native node keys; neither
    is ever changed. ``zone`` is the
    1-based floor. ``weights`` is the node-weight map already loaded by the
    caller, and ``rng`` supplies ``random`` and ``choice``. ``mode_grade`` is
    the selected secrecy grade and ``available_stages`` is the current theme's
    stage table.

    Candidates are only existing ordinary noncombat nodes within PRTS's
    observed floor/distance bands. Settlements use the dedicated ``ro6_t_10``
    / ``ro6_t_11`` stages and do not use the separate roaming-resident overlay
    in ``gridZone.content.savage``. The local frequency reuses node weights as
    an explicit compatibility policy; it is not an official probability.
    """
    if not isinstance(nodes, dict) or not isinstance(weights, dict):
        raise ValueError('居民据点地图或权重无效')
    if (type(zone) is not int or type(mode_grade) is not int
            or mode_grade < 0):
        raise ValueError('居民据点楼层或保密等级无效')
    allowed = _RANGES.get(zone)
    weight = weights.get(BATTLE_SAVAGE)
    if (mode_grade < _MIN_MODE_GRADE or not allowed
            or type(weight) is not int or weight <= 0
            or any(node.get('type') == BATTLE_SAVAGE for node in nodes.values())):
        return []
    fixed = {_node_key(entrance)}
    for position in exits or []:
        if isinstance(position, str) and position in nodes:
            fixed.add(position)
        else:
            fixed.add(_node_key(position))
    low, high = allowed
    candidates = []
    for key, node in sorted(nodes.items()):
        if (key in fixed or not isinstance(node, dict)
                or node.get('type') not in _REPLACEABLE_TYPES
                or node.get('stage')):
            continue
        distance = _distance(nodes, entrance, node.get('pos'))
        if distance is not None and low <= distance <= high:
            candidates.append(key)
    if not candidates:
        return []

    base_weight = sum(max(0, value) for node_type, value in weights.items()
                      if node_type in _DRAWABLE_TYPES and type(value) is int)
    if base_weight <= 0:
        return []
    per_candidate = weight / (base_weight + weight)
    chance = 1 - (1 - per_candidate) ** len(candidates)
    if rng.random() >= chance:
        return []
    stage_set = set(available_stages)
    stages = sorted(stage for stage in STAGE_REWARDS if stage in stage_set)
    if not stages:
        return []
    selected = rng.choice(candidates)
    node = nodes[selected]
    node['type'] = BATTLE_SAVAGE
    node['stage'] = rng.choice(stages)
    return [selected]


def battle_rewards(active):
    """Return the documented settlement reward without normal-battle extras."""
    stage_id = active.get('stageId') if isinstance(active, dict) else None
    if stage_id not in STAGE_REWARDS:
        raise ValueError('居民据点缺少真实枯枝/败叶关卡')
    _, gold = STAGE_REWARDS[stage_id]
    return [{'index': '0', 'items': [{'sub': 0, 'id': 'rogue_6_gold',
                                      'count': gold * 2}],
             'done': False, 'exDrop': False, 'exDropSrc': ''}]


def experience(stage_id, private):
    """Apply the existing Tree-Sea experience tech to the table reward."""
    if stage_id not in STAGE_REWARDS:
        raise ValueError('居民据点缺少真实枯枝/败叶关卡')
    from decimal import Decimal, ROUND_FLOOR
    from .rogueexp import EXP_NODES
    base, _ = STAGE_REWARDS[stage_id]
    unlocked = private.get('outerUnlocked', []) if isinstance(private, dict) else []
    multiplier = Decimal('1.1') ** sum(item in unlocked for item in EXP_NODES)
    return int((Decimal(base) * multiplier).to_integral_value(rounding=ROUND_FLOOR))
