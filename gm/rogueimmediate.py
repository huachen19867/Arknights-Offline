"""Shared acquisition capability checks; no battle-buff allowlist or IO.

Only immediate_reward is classified here. A relic with combat/conditional
buffs and no acquisition reward stays eligible. FEATURE targets are inspected
by their concrete definition; their type alone is not a reason to reject one.
"""


def board(buff):
    return {row['key']: row.get('valueStr') if row.get('valueStr') is not None
            else row.get('value') for row in buff.get('blackboard') or []}


def reward_count(values, *, cost=False):
    count = values.get('count', 0)
    if (type(count) not in (int, float) or not float(count).is_integer()
            or not (0 if cost else -999) <= count <= (99999 if cost else 999)):
        raise ValueError('即时奖励数量无效')
    return int(count)


def unsupported_reason(detail, item_id, *, seen=()):
    """Return why this reward cannot execute, or None for implemented grants."""
    if item_id in seen:
        return '即时奖励定义循环引用: ' + str(item_id)
    items = detail.get('items') or {}
    kind = items.get(item_id, {}).get('type')
    if (kind == 'CUSTOM_TICKET' and item_id == 'rogue_2_custom_ticket_purify'
            and detail.get('customTickets', {}).get(item_id, {}).get('subType') == 'PURIFY'):
        return None
    if item_id in (detail.get('upgradeTickets') or {}) or item_id in (detail.get('recruitTickets') or {}):
        return None
    if isinstance(item_id, str) and item_id.startswith('pool_'):
        if item_id in ('pool_fragment_3', 'pool_fragment_4', 'pool_fragment_5') and 'rogue_4_fragment_I_1' in items:
            return None
        if item_id == 'pool_all_totem' and 'rogue_3_vision' in items:
            return None
        if item_id == 'pool_remix_band' and ('rogue_4_fragment_I_1' in items or 'rogue_5_divinationkit' in items):
            return None
        # These pools all require the tree-sea scrap configuration. The old
        # checker accepted their names in any theme even without that module.
        tree_sea = 'rogue_6_max_weight' in items
        supported = {'pool_scrap_3', 'pool_scrap_6', 'pool_scrap_18',
                     'pool_treasure', 'pool_small_gift', 'pool_scrap_7',
                     'pool_scrap_8', 'pool_scrap_9'}
        if tree_sea and item_id in supported:
            return None
        return '当前主题的即时奖励池尚未接入: ' + item_id
    if kind == 'FEATURE':
        definition = (detail.get('relics') or {}).get(item_id)
        keys = {buff.get('key') for buff in (definition or {}).get('buffs') or []}
        if item_id in ('rogue_5_feature_band_28_1', 'rogue_5_feature_band_28_2',
                       'rogue_5_feature_band_28_3', 'rogue_5_feature_band_28_4'):
            return None
        if 'spzone_node_rand_unlock' in keys:
            return '岁兽残识节点解锁尚未接入: ' + item_id
        if 'node_finish_all_reward' in keys:
            return '岁兽残识节点完成奖励尚未接入: ' + item_id
        # FEATURE is server-side progress, not an inventory relic. The named
        # ending and adventurer definitions need their dedicated state owner;
        # do not manufacture an inventory instance as a substitute.
        return '即时机制奖励需由对应流程处理: ' + str(item_id)
    if kind == 'RELIC':
        definition = (detail.get('relics') or {}).get(item_id)
        if not definition:
            return '即时藏品奖励缺少定义: ' + str(item_id)
        return relic_reason(detail, definition, seen=(*seen, item_id))
    if kind in {'GOLD', 'POPULATION', 'SQUAD_CAPACITY', 'HP', 'HPMAX',
                'SHIELD', 'DICE_POINT', 'SAN_POINT', 'STASH_RECRUIT_LIMIT',
                'VISION', 'MAX_WEIGHT', 'SPECIAL_ZONE_AP', 'SCRAP', 'CHAOS_PURIFY'}:
        return None
    if kind == 'KEY_POINT' and item_id == 'rogue_2_key':
        if (detail.get('gameConst') or {}).get('keyItemId') == item_id:
            return None
        return '当前主题钥匙定义不匹配: ' + item_id
    if kind == 'FRAGMENT':
        if 'rogue_4_fragment_I_1' in items:
            return None
        return '思绪仅适用于萨卡兹主题: ' + str(item_id)
    if kind == 'COPPER':
        # 界园铜币授予进 module.copper.bag（bag 条目形态取自 pinned 参考
        # OpenDoctoratePy ro5_drawCopper：c_{n} → {id,isDrawn,layer,countDown,ts}）。
        # 主题是否具备铜币系统按表判定：定义了 COPPER 物品即有该系统。
        if any(item.get('type') == 'COPPER' for item in items.values()):
            from .mailcore import load_roguelike_topic
            from .roguecopper import capability_reason
            return capability_reason(detail, load_roguelike_topic()['modules']['rogue_5'], item_id)
        return '当前主题缺少铜币系统定义: ' + str(item_id)
    if kind in ('DIVINATION_KIT', 'COPPER_DRAW_NUM'):
        if any(item.get('type') == 'COPPER' for item in items.values()):
            return None
        return '当前主题没有通宝资源系统: ' + str(item_id)
    return '即时奖励类型尚未接入: ' + str(kind) + ' (' + str(item_id) + ')'


def relic_reason(detail, relic, *, seen=()):
    for buff in relic.get('buffs') or []:
        key = buff.get('key')
        if key == 'immediate_mutation':
            if not any(row.get('buffType') == 'MUTATION'
                       for row in (detail.get('charBuffData') or {}).values()):
                return '当前主题缺少真实排异反应定义，未取得来源藏品'
            continue
        if key not in ('immediate_reward', 'immediate_cost'):
            continue
        values = board(buff)
        if values.get('trig_type') not in (None, 'GAIN'):
            # Copper TAKE_OUT is a later trigger, not acquisition.
            continue
        try:
            reward_count(values, cost=key == 'immediate_cost')
        except ValueError as error:
            return str(error)
        item_id = values.get('id')
        if (key == 'immediate_reward' and item_id == 'rogue_4_fragment_I_1'
                and reward_count(values) <= 0):
            return '构想即时奖励数量无效'
        if key == 'immediate_cost':
            if item_id == 'rogue_6_feature_adventurer_dead_1':
                # select_revival_choice validates and removes this private
                # FEATURE in the same staged transaction as the reward.
                continue
            kind = (detail.get('items') or {}).get(item_id, {}).get('type')
            if kind not in {'GOLD', 'POPULATION', 'SQUAD_CAPACITY', 'HP',
                            'HPMAX', 'SHIELD', 'SAN_POINT', 'VISION', 'CHAOS_PURIFY', 'BAND'}:
                return '即时消耗类型尚未接入: ' + str(item_id)
            continue
        reason = unsupported_reason(detail, item_id, seen=seen)
        if reason:
            return reason
    return None


def apply_cost(current, detail, values, config):
    if values.get('trig_type') not in (None, 'GAIN'):
        return
    item_id = values.get('id')
    if item_id == 'rogue_6_feature_adventurer_dead_1':
        return  # Exact dedicated owner: rogue6ending4scenes.select_revival_choice.
    count = reward_count(values, cost=True)
    kind = detail['items'][item_id]['type']
    prop = current['player']['property']
    if kind == 'CHAOS_PURIFY':
        from .roguechaos import change
        change(current, config, count)
    elif kind in ('SAN_POINT', 'VISION'):
        grant_scalar(current, detail, item_id, -count, config)
    elif kind == 'HPMAX':
        hp = prop['hp']
        hp['max'] = max(1, hp['max'] - count)
        hp['current'] = min(hp['current'], hp['max'])
    elif kind == 'HP':
        prop['hp']['current'] = max(0, prop['hp']['current'] - count)
    elif kind == 'POPULATION':
        pop = prop['population']
        pop['max'] = max(pop['cost'], pop['max'] - count)
    elif kind == 'SQUAD_CAPACITY':
        prop['capacity'] = max(1, prop['capacity'] - count)
    elif kind == 'BAND':
        pass  # Handled by pool_remix_band replacement in rogueengine._immediate.
    else:
        field = {'GOLD': 'gold', 'SHIELD': 'shield'}[kind]
        prop[field] = max(0, prop[field] - count)


def grant_scalar(current, detail, item_id, count, config):
    """Apply native scalar module fields, returning False for other kinds."""
    kind = (detail.get('items') or {}).get(item_id, {}).get('type')
    module = current.get('module') or {}
    if kind == 'CHAOS_PURIFY':
        from .roguechaos import change
        change(current, config, -count)
    elif kind in ('DIVINATION_KIT', 'COPPER_DRAW_NUM'):
        if current.get('game', {}).get('theme') != 'rogue_5':
            raise ValueError('通宝资源只适用于界园')
        resources = current['inventory'].setdefault('consumable', {})
        if not isinstance(resources, dict) or type(resources.get(item_id, 0)) is not int:
            raise ValueError('通宝资源计数格式无效')
        resources[item_id] = max(0, resources.get(item_id, 0) + count)
    elif kind == 'KEY_POINT' and item_id == 'rogue_2_key':
        if (current.get('game', {}).get('theme') != 'rogue_2'
                or (detail.get('gameConst') or {}).get('keyItemId') != item_id
                or type(count) is not int or count < 0):
            raise ValueError('钥匙即时奖励的主题或数量无效')
        resources = current['inventory'].get('consumable')
        if (not isinstance(resources, dict) or type(resources.get(item_id, 0)) is not int
                or resources.get(item_id, 0) < 0):
            raise ValueError('钥匙库存无效，未取得奖励')
        resources[item_id] = resources.get(item_id, 0) + count
    elif kind == 'STASH_RECRUIT_LIMIT':
        from .roguestash import ensure
        inv = ensure(current, detail)
        inv['stashedRecruitLimit'] = max(0, inv['stashedRecruitLimit'] + count)
        ensure(current, detail)
    elif kind == 'DICE_POINT':
        if not isinstance(module.get('dice'), dict):
            raise ValueError('骰子即时奖励缺少本主题模块')
        module['dice']['count'] = max(0, module['dice']['count'] + count)
    elif kind == 'SAN_POINT':
        if not isinstance(module.get('san'), dict):
            raise ValueError('灯火即时奖励缺少本主题模块')
        ranges = ((config or {}).get('sanCheck') or {}).get('sanRanges') or []
        maximum = max((row['sanMax'] for row in ranges), default=None)
        if type(maximum) is not int:
            raise ValueError('灯火即时奖励缺少真实上限定义')
        module['san']['sanity'] = max(0, min(maximum, module['san']['sanity'] + count))
    elif kind == 'VISION':
        if not isinstance(module.get('vision'), dict):
            raise ValueError('抗干扰即时奖励缺少本主题模块')
        maximum = (((config or {}).get('vision') or {}).get('moduleConsts') or {}).get('maxVision')
        if type(maximum) is not int:
            raise ValueError('抗干扰即时奖励缺少真实上限定义')
        vision = module['vision']
        before = vision['value']
        from .roguereliceffects import overflow, sync
        vision['value'] = max(0, before + count)
        if not overflow(current, detail):
            vision['value'] = min(maximum, vision['value'])
        vision['isMax'] = vision['value'] >= maximum
        from .roguechaos import on_vision_drop
        on_vision_drop(current, before, vision['value'], detail)
        sync(current, detail, config)
    elif kind == 'MAX_WEIGHT':
        if isinstance(module.get('scrap'), dict):
            module['scrap']['limit'] = max(0, module['scrap']['limit'] + count)
        elif isinstance(module.get('fragment'), dict):
            from .roguesarkaz import _apply_carry_delta
            if config is None:
                from .mailcore import load_roguelike_topic
                config = load_roguelike_topic()['modules']['rogue_4']
            _apply_carry_delta(module['fragment'], config, count)
        else:
            raise ValueError('负荷即时奖励缺少本主题模块')
    else:
        return False
    return True
