"""Emergency operator hire shop for the Tree-Sea roguelike.

The public PRTS reference documents the roster size, prices, refresh schedule,
floor range, three-hire cap and one-battle mercenary lifetime. Client metadata
confirms the EMPLOY node enum and the existing ShopContent wire fields. The
unpublished server-side candidate generator is represented as an explicit
offline compatibility policy; account-owned operators and the topic's
THIRD/THIRD_LOW exclusive operators are the only candidate sources.
"""
from copy import deepcopy
import random

EMPLOY = 33554432
_FLOORS = {2: (2, 5), 3: (4, 15), 4: (2, 3), 5: (3, 5)}
_REFRESH_LIMIT = 4
_HIRE_LIMIT = 3
_DRAWABLE_TYPES = {1, 2, 16, 32, 512, 4096, 2097152}
_FIXED_POSITIONS = {(3, 3), (6, 6), (2, 3), (4, 3), (3, 4), (3, 2),
                    (1, 5), (5, 3), (5, 6)}


def _shop_key(current):
    cursor = current['player']['cursor']
    pos = cursor['position']
    return f"{cursor['zone']}/{pos['x'] * 100 + pos['y']}"


def _distance(nodes, entrance, destination):
    """Shortest native-map edge distance, used only for the observed node band."""
    start = str(entrance['x'] * 100 + entrance['y'])
    target = str(destination['x'] * 100 + destination['y'])
    pending, distances = [start], {start: 0}
    while pending:
        key = pending.pop(0)
        if key == target:
            return distances[key]
        for point in nodes[key].get('next') or []:
            neighbor = str(point['x'] * 100 + point['y'])
            if neighbor in nodes and neighbor not in distances:
                distances[neighbor] = distances[key] + 1
                pending.append(neighbor)
    return None


def place(current, private, nodes, entrance, zone, weights, rng):
    """Place only within PRTS' floor/distance band using an offline weight.

    The weight is not an official spawn rate. It is sampled independently for
    each eligible non-fixed map position so this optional node does not alter
    the configured ordinary/emergency battle ratio.
    """
    allowed = _FLOORS.get(zone)
    existing = [(key, node) for key, node in nodes.items()
                if node.get('type') == EMPLOY]
    if not allowed:
        for _key, node in existing:
            node['type'] = 32
            node.pop('stage', None)
        return
    if EMPLOY not in weights:
        return
    low, high = allowed
    valid = []
    for key, node in existing:
        distance = _distance(nodes, entrance, node.get('pos') or {})
        if distance is not None and low <= distance <= high:
            valid.append((key, node))
    if valid:
        keep = {key for key, _node in valid}
        for key, node in existing:
            if key not in keep:
                node['type'] = 32
                node.pop('stage', None)
        return
    for _key, node in existing:
        node['type'] = 32
        node.pop('stage', None)

    employ_weight = weights.get(EMPLOY)
    base_weight = sum(max(0, int(weights.get(kind, 0))) for kind in _DRAWABLE_TYPES)
    if type(employ_weight) is not int or employ_weight <= 0 or base_weight <= 0:
        return
    probability = employ_weight / (base_weight + employ_weight)
    candidates = []
    for key, node in sorted(nodes.items()):
        pos = node.get('pos') or {}
        point = (pos.get('x'), pos.get('y'))
        distance = _distance(nodes, entrance, pos)
        # Shops are reserved by the active archive-template generator. Protect
        # their meaning rather than relying on the obsolete grid coordinates.
        if (point in _FIXED_POSITIONS or node.get('type') not in _DRAWABLE_TYPES
                or node.get('type') in (4096, 2097152)
                or distance is None or not low <= distance <= high):
            continue
        candidates.append((key, node))
    for _key, node in candidates:
        if rng.random() < probability:
            node['type'] = EMPLOY
            node.pop('stage', None)


def handles(current):
    if (current.get('game') or {}).get('theme') != 'rogue_6':
        return False
    cursor = (current.get('player') or {}).get('cursor') or {}
    position = cursor.get('position')
    if not isinstance(position, dict):
        return False
    try:
        node = current['map']['zones'][str(cursor['zone'])]['nodes'][
            str(position['x'] * 100 + position['y'])]
    except (KeyError, TypeError):
        return False
    return node.get('type') == EMPLOY


def _char_id(char):
    value = char.get('charId') if isinstance(char, dict) else None
    return value if isinstance(value, str) and value else None


def _rank(value):
    if isinstance(value, str) and value.startswith('TIER_'):
        try:
            return int(value[5:])
        except ValueError:
            return 0
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _phase(value):
    if isinstance(value, str) and value.startswith('PHASE_'):
        value = value[6:]
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _current_char_ids(current):
    return {_char_id(char) for char in (current.get('troop', {}).get('chars') or {}).values()
            if _char_id(char)}


def _valid_char(char_id, definitions, *, allow_configured_exclusive=False):
    definition = definitions.get(char_id)
    return (isinstance(definition, dict)
            and (allow_configured_exclusive or not definition.get('isNotObtainable'))
            and not char_id.startswith(('token_', 'trap_'))
            and isinstance(definition.get('phases'), list)
            and bool(definition['phases']))


def _promote(candidate, definition):
    """Render hired operators at their highest normal promoted phase."""
    phases = definition.get('phases') or []
    phase = min(2, len(phases) - 1)
    phase_data = phases[phase] or {}
    candidate['evolvePhase'] = phase
    candidate['level'] = int(phase_data.get('maxLevel') or candidate.get('level') or 1)
    candidate['exp'] = 0
    candidate['mainSkillLvl'] = 7
    skills = candidate.setdefault('skills', [])
    skill_defs = definition.get('skills') or []
    for index, skill in enumerate(skills):
        source = skill_defs[index] if index < len(skill_defs) else {}
        condition = source.get('unlockCond') or {}
        unlock_phase = _phase(condition.get('phase', 0))
        unlock_level = int(condition.get('level') or 1)
        skill['unlock'] = int(unlock_phase <= phase and unlock_level <= candidate['level'])
        skill['specializeLevel'] = 3 if phase >= 2 and skill['unlock'] else 0
    if skills:
        candidate['defaultSkillIndex'] = next(
            (index for index, skill in enumerate(skills) if skill.get('unlock')), -1)
    candidate['type'] = 'MERCENARY'
    candidate['population'] = 0
    candidate['isUpgrade'] = False
    candidate['upgradePhase'] = int(phase >= 2)
    candidate['upgradeLimited'] = False
    candidate['isCure'] = False
    candidate['troopInstId'] = 0
    candidate.setdefault('charBuff', [])
    return candidate


def _special_ids(topic_table, current, definitions):
    configured = ((topic_table.get('constant') or {}).get('predefinedChars') or {})
    owned = _current_char_ids(current)
    third, low = [], []
    for char_id, row in configured.items():
        # Emergency-hire operators are deliberately marked non-obtainable in
        # the normal gacha/recruit data. Their explicit THIRD/THIRD_LOW topic
        # entries are the authorization to offer them in this one shop.
        if char_id in owned or not _valid_char(
                char_id, definitions, allow_configured_exclusive=True):
            continue
        recruit_type = (row or {}).get('recruitType')
        if recruit_type == 'THIRD':
            third.append(char_id)
        elif recruit_type == 'THIRD_LOW':
            low.append(char_id)
    return sorted(third), sorted(low)


def _normal_sources(user, current, definitions):
    owned = (user.get('troop') or {}).get('chars') or {}
    current_ids = _current_char_ids(current)
    result = {}
    for source in owned.values():
        char_id = _char_id(source)
        if (not char_id or char_id in current_ids or not _valid_char(char_id, definitions)
                or source.get('type') in ('MERCENARY', 9)):
            continue
        result[char_id] = deepcopy(source)
    return result


def grant_six_star(current, detail, count, *, now, rng=None):
    """Grant chess-box mercenaries, using a uniform offline candidate pool."""
    if type(count) is not int or count < 0 or count > 20:
        raise ValueError('应急干员奖励数量无效')
    if count == 0:
        return []
    from .mailcore import load_characters, load_roguelike_topic
    from .rogueengine import _temporary_source
    definitions, topic = load_characters(), load_roguelike_topic()
    existing = _current_char_ids(current)
    items = detail.get('items') or {}
    pool = sorted(cid for cid, definition in definitions.items()
                  if cid not in existing and _valid_char(cid, definitions)
                  and _rank(definition.get('rarity')) == 6
                  and (items.get(cid) or {}).get('type') == 'CHARACTER')
    if len(pool) < count:
        raise ValueError('棋盒应急干员候选不足，未发放奖励')
    chosen = (rng or random.SystemRandom()).sample(pool, count)
    chars = current['troop']['chars']
    staged = []
    for cid in chosen:
        candidate = _promote(_temporary_source(cid, definitions, topic, now), definitions[cid])
        staged.append(candidate)
    for candidate in staged:
        inst = _next_inst(chars)
        candidate['instId'] = inst
        candidate['gainTime'] = now
        chars[str(inst)] = candidate
    return [candidate['charId'] for candidate in staged]


def _price(current, detail, item_rarity):
    # Shop blackboards use RoguelikeItemRarity (e.g. SUPER_RARE), not the
    # operator's TIER_6 rarity. Read the corresponding theme CHARACTER item.
    price = 4
    for item in (current.get('inventory', {}).get('relic') or {}).values():
        if not isinstance(item, dict) or item.get('used'):
            continue
        definition = (detail.get('relics') or {}).get(item.get('id'), {})
        for buff in definition.get('buffs') or []:
            if buff.get('key') != 'shop_discount_item':
                continue
            board = {row.get('key'): row for row in (buff.get('blackboard') or [])}
            if ('prob' in board
                    or board.get('type', {}).get('valueStr') != 'CHARACTER'
                    or board.get('rarity', {}).get('valueStr') != item_rarity):
                continue
            ratio = board.get('ratio', {}).get('value')
            if isinstance(ratio, (int, float)) and 0 <= ratio <= 1:
                price = int((price * ratio) + 0.999999)
    return max(0, price)


def _candidate_rows(user, current, detail, topic_table, definitions, rng, *, private=None):
    # Global predefinedChars also contains operators absent from this theme's
    # shop catalogue. Only actual CHARACTER items can be rendered/offered here.
    items = {char_id: row for char_id, row in (detail.get('items') or {}).items()
             if isinstance(row, dict) and row.get('type') == 'CHARACTER'}
    normal = {char_id: row for char_id, row in
              _normal_sources(user, current, definitions).items() if char_id in items}
    third, low = _special_ids(topic_table, current, definitions)
    third = [char_id for char_id in third if char_id in items]
    low = [char_id for char_id in low if char_id in items]
    # Prefer the topic's 5-star Rhodes Island operators; only fall back to the
    # 3-star reserve operators when fewer than two eligible 5-stars remain.
    special_pool = third if len(third) >= 2 else third + low
    special_count = min(rng.choice((2, 3)), len(special_pool))
    special_ids = rng.sample(special_pool, special_count) if special_count else []
    normal_count = min(8 - len(special_ids), len(normal))
    normal_ids = rng.sample(sorted(normal), normal_count) if normal_count else []
    rows = []
    records = {}
    discount = None
    if 'rogue_6_outbuff_60' in ((private or {}).get('outerUnlocked') or []):
        effects = [b for b in (detail.get('relics', {}).get('rogue_6_employ_discount') or {}).get('buffs', [])
                   if b.get('key') == 'shop_discount_item']
        if len(effects) != 1:
            raise ValueError('应急助力打折科技配置缺失')
        board = {row.get('key'): row for row in effects[0].get('blackboard', [])}
        chance, ratio = board.get('prob', {}).get('value'), board.get('ratio', {}).get('value')
        if (board.get('type', {}).get('valueStr') != 'CHARACTER'
                or type(chance) not in (int, float) or not 0 <= chance <= 1
                or type(ratio) not in (int, float) or not 0 <= ratio <= 1
                or not board.get('rarity', {}).get('valueStr')):
            raise ValueError('应急助力打折科技配置无效')
        discount = (board['rarity']['valueStr'], chance, ratio)
    for char_id in normal_ids:
        definition = definitions[char_id]
        source = normal[char_id]
        candidate = _promote(deepcopy(source), definition)
        rarity = definition.get('rarity', 'TIER_1')
        record_type = 'NORMAL'
        item_rarity = items[char_id].get('rarity')
        price = _price(current, detail, item_rarity)
        if discount and item_rarity == discount[0] and rng.random() < discount[1]:
            import math
            price = math.ceil(price * discount[2])
        rows.append((char_id, record_type, rarity, price))
        records[char_id] = candidate
    for char_id in special_ids:
        definition = definitions[char_id]
        try:
            from .mailcore import _build_char_instance
            candidate = _build_char_instance(0, char_id, definition, 'JP', 0)
        except (ImportError, KeyError, TypeError, ValueError):
            # Keep failures explicit: an incomplete operator shape must not be
            # offered and then fail only after payment.
            continue
        candidate = _promote(candidate, definition)
        rarity = definition.get('rarity', 'TIER_1')
        record_type = 'THIRD'
        rows.append((char_id, record_type, rarity, 0))
        records[char_id] = candidate
    rng.shuffle(rows)
    goods = [{'index': str(index), 'itemId': char_id, 'count': 1,
              'priceId': detail['gameConst']['goldItemId'],
              'priceCount': price, 'origCost': 4 if price else 0,
              'displayPriceChg': price not in (0, 4), 'ban': 0}
             for index, (char_id, _kind, _rarity, price) in enumerate(rows)]
    kinds = {char_id: kind for char_id, kind, _rarity, _price in rows}
    if not goods:
        raise ValueError('应急助力没有可用的干员候选，未打开空商店')
    return goods, records, kinds


def _native_cost(current, detail, used):
    cost = 4 * (used + 1)
    for item in (current.get('inventory', {}).get('relic') or {}).values():
        definition = (detail.get('relics') or {}).get(item.get('id'), {})
        for buff in definition.get('buffs') or []:
            if buff.get('key') != 'shop_refresh_cost_node':
                continue
            board = {row.get('key'): row for row in (buff.get('blackboard') or [])}
            if board.get('node', {}).get('valueStr') == 'EMPLOY':
                delta = board.get('delta', {}).get('value', 0)
                if isinstance(delta, (int, float)):
                    cost += int(delta)
    return max(0, cost)


def open_shop(user, current, detail, private, topic_table, characters, *, rng=None):
    if current['game']['theme'] != 'rogue_6':
        raise ValueError('应急助力仅适用于黑流树海')
    zone = current['player']['cursor']['zone']
    if zone not in _FLOORS:
        raise ValueError('应急助力不在当前楼层开放')
    rng = rng or random.SystemRandom()
    definitions = characters or {}
    if not definitions:
        from .mailcore import load_characters
        definitions = load_characters()
    key = _shop_key(current)
    state = private.setdefault('employShops', {}).get(key)
    if state is None:
        goods, candidates, kinds = _candidate_rows(
            user, current, detail, topic_table, definitions, rng, private=private)
        state = {'goods': goods, 'candidates': candidates, 'kinds': kinds,
                 'hired': 0, 'refreshes': 0, 'version': 1}
        private['employShops'][key] = state
    shop = {'id': current['map']['zones'][str(zone)]['id'] + '_employ_shop',
            'goods': deepcopy(state.get('goods') or []),
            'canBattle': False, 'hasBoss': True, 'showRefresh': True,
            'refreshCnt': max(0, _REFRESH_LIMIT - state['refreshes']),
            'refreshCost': (_native_cost(current, detail, state['refreshes'])
                            if state['refreshes'] < _REFRESH_LIMIT else 0),
            'recycleGoods': [], 'recycleCount': 0,
            'hasBuyLimit': True, 'buyLimit': max(0, _HIRE_LIMIT - state['hired'])}
    if not state.get('goods'):
        goods, candidates, kinds = _candidate_rows(
            user, current, detail, topic_table, definitions, rng, private=private)
        # Preserve the already-consumed per-node limits while repairing an old
        # incomplete shop snapshot; never silently replenish its hire count.
        state.update(candidates=candidates, kinds=kinds, goods=goods)
        shop['goods'] = deepcopy(goods)
    from .rogueshop import cache_shop
    private.setdefault('shopMeta', {}).setdefault(key, {}).update(
        nodeType=EMPLOY, refreshes=state['refreshes'], version=1)
    shop['goods'] = deepcopy(state['goods'])
    cache_shop(current, private, shop)
    # EMPLOY has its own RL06 confirmation controller. In the current client it
    # proceeds only when the pending event is BATTLE_SHOP (enum value 19), and
    # the native data reader uses Content.battleShop for that event.
    pending = {'type': 'BATTLE_SHOP',
               'content': {'battleShop': shop, 'done': False, 'popReport': False}}
    current['player']['pending'] = [pending]
    current['player']['state'] = 'PENDING'


def refresh(current, detail, private, user, characters, topic_table, *, rng=None):
    rng = rng or random.SystemRandom()
    if not handles(current):
        raise ValueError('当前节点不是应急助力')
    key = _shop_key(current)
    state = (private.get('employShops') or {}).get(key)
    if state is None:
        raise ValueError('应急助力名册缺少当前节点上下文')
    used = int(state.get('refreshes', 0))
    if used >= _REFRESH_LIMIT:
        raise ValueError('当前应急助力已无刷新次数')
    price = _native_cost(current, detail, used)
    prop = current['player']['property']
    if prop['gold'] < price:
        raise ValueError('源石锭不足，无法刷新应急助力名册')
    definitions = characters or {}
    if not definitions:
        from .mailcore import load_characters
        definitions = load_characters()
    goods, candidates, kinds = _candidate_rows(
        user, current, detail, topic_table, definitions, rng, private=private)
    prop['gold'] -= price
    state.update(goods=goods, candidates=candidates, kinds=kinds, refreshes=used + 1)
    from .rogueshop import current_shop, cache_shop
    shop = current_shop(current)
    shop['goods'] = deepcopy(goods)
    shop['refreshCnt'] = _REFRESH_LIMIT - state['refreshes']
    shop['refreshCost'] = (_native_cost(current, detail, state['refreshes'])
                           if state['refreshes'] < _REFRESH_LIMIT else 0)
    cache_shop(current, private, shop)
    private.setdefault('shopMeta', {}).setdefault(key, {})['refreshes'] = state['refreshes']
    return {}


def _next_inst(chars):
    numeric = []
    for key in chars:
        try:
            numeric.append(int(key))
        except (TypeError, ValueError):
            continue
    return max(numeric + [0]) + 1


def buy(user, current, detail, private, index, *, now):
    if not handles(current):
        raise ValueError('当前节点不是应急助力')
    if isinstance(index, list):
        if len(index) != 1:
            raise ValueError('请一次选择一名应急干员')
        index = index[0]
    if type(index) not in (str, int) or not str(index).isdigit():
        raise ValueError('应急助力干员选项无效')
    from .rogueshop import current_shop, cache_shop
    shop = current_shop(current)
    good = next((row for row in shop.get('goods') or []
                 if row.get('index') == str(index)), None)
    if not good or good.get('count') != 1 or good.get('ban', 0):
        raise ValueError('该应急干员不存在或已雇佣')
    key = _shop_key(current)
    state = (private.get('employShops') or {}).get(key)
    if state is None:
        raise ValueError('应急助力名册缺少当前节点上下文')
    if state.get('hired', 0) >= _HIRE_LIMIT:
        raise ValueError('每个应急助力节点最多雇佣三名干员')
    char_id = good.get('itemId')
    candidate = deepcopy((state.get('candidates') or {}).get(char_id))
    if candidate is None or char_id not in (state.get('kinds') or {}):
        raise ValueError('应急干员候选已失效，请刷新名册')
    if any(_char_id(char) == char_id for char in current['troop']['chars'].values()):
        raise ValueError('该干员已在本局队伍中')
    if good.get('priceId') != detail['gameConst']['goldItemId']:
        raise ValueError('应急助力货币类型无效')
    price = good.get('priceCount')
    if type(price) is not int or price < 0:
        raise ValueError('应急干员价格无效')
    prop = current['player']['property']
    if prop['gold'] < price:
        raise ValueError('源石锭不足，无法雇佣该干员')
    troop = current['troop']
    inst = _next_inst(troop['chars'])
    candidate['instId'] = inst
    candidate['gainTime'] = now
    candidate['type'] = 'MERCENARY'
    candidate['population'] = 0
    prop['gold'] -= price
    troop['chars'][str(inst)] = candidate
    good['count'] = 0
    state['hired'] = int(state.get('hired', 0)) + 1
    # open_shop restores this roster, while cache_shop stores the native shop.
    # Keep both copies sold so reopening cannot resurrect a hired candidate.
    state['goods'] = deepcopy(shop['goods'])
    shop['buyLimit'] = max(0, _HIRE_LIMIT - state['hired'])
    from .rogueshop import cache_shop
    cache_shop(current, private, shop)
    return {'chars': [deepcopy(candidate)]}


def deployed_mercenaries(current, squad):
    slots = squad.get('slots') if isinstance(squad, dict) else None
    if not isinstance(slots, list):
        return []
    roster = current.get('troop', {}).get('chars') or {}
    result = []
    for slot in slots:
        if not isinstance(slot, dict):
            continue
        inst = str(slot.get('charInstId'))
        char = roster.get(inst)
        if char and char.get('type') in ('MERCENARY', 9):
            result.append(inst)
    return sorted(set(result), key=lambda value: (0, int(value)) if value.isdigit() else (1, value))


def dismiss_after_battle(current, inst_ids):
    """Remove only hired operators actually deployed in the completed battle."""
    troop = current.get('troop') or {}
    chars = troop.get('chars') or {}
    removed = []
    for inst in inst_ids or []:
        char = chars.get(str(inst))
        if char and char.get('type') in ('MERCENARY', 9):
            del chars[str(inst)]
            removed.append(str(inst))
    return removed
