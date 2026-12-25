"""Evidence-backed tree-sea item operations and weather metadata.

No network, database, account routing or map generation lives here. Native
identifiers and item classes come from the current topic table. Appraisal
ranges come from the PRTS parts catalogue (浪花 move: -6/+8; cap 0..999).
Callers commit one account snapshot and deduplicate event receipts.
"""
import random
from copy import deepcopy
from uuid import uuid4


def _config(module_config):
    return module_config.get('scrap', module_config)


def _inventory(current):
    if (current.get('game') or {}).get('theme') != 'rogue_6':
        raise ValueError('零件背包仅适用于黑流树海')
    scrap = (current.get('module') or {}).get('scrap')
    if not isinstance(scrap, dict) or not isinstance(scrap.get('inventory'), dict):
        raise ValueError('黑流树海零件背包未初始化')
    return scrap, scrap['inventory']


def scrap_kind(detail, module_config, item_id):
    """GOODS=自然物, MOVE=加工品, PASSIVE=概念体; all are item type SCRAP."""
    if not isinstance(item_id, str) or (detail.get('items') or {}).get(
            item_id, {}).get('type') != 'SCRAP':
        raise ValueError('不是当前主题的有效零件')
    kind = (_config(module_config).get('scrapItemToType') or {}).get(item_id)
    if kind not in ('GOODS', 'MOVE', 'PASSIVE'):
        raise ValueError('零件缺少真实分类定义')
    return kind


def _definition(detail, module_config, item_id):
    kind = scrap_kind(detail, module_config, item_id)
    name = {'GOODS': 'goodsScrapData', 'MOVE': 'moveScrapData',
            'PASSIVE': 'passiveScrapData'}[kind]
    definition = (_config(module_config).get(name) or {}).get(item_id)
    if not definition or type(definition.get('sellPrice')) is not int:
        raise ValueError('零件缺少真实估价定义')
    return kind, definition


def _grant_one(current, detail, module_config, item_id, now):
    kind, definition = _definition(detail, module_config, item_id)
    if type(now) is not int:
        raise ValueError('零件取得时间无效')
    _, inventory = _inventory(current)
    # Existing goods observe the acquisition; the newly obtained good does not
    # retroactively observe itself. Seed/moss child grants are separate gains.
    for owned in inventory.values():
        if owned.get('id') == 'rogue_6_scrap_G_07':
            owned['value'] = max(0, min(999, owned['value'] + 1))
        elif owned.get('id') == 'rogue_6_scrap_G_09':
            owned['value'] = max(0, min(999, owned['value'] + 4))
    # An old loseScrap/shop retry must never target a newly acquired object
    # after its former instance has disappeared. Do not recycle vacant IDs.
    key = f's_{uuid4().hex}'
    while key in inventory:
        key = f's_{uuid4().hex}'
    # The native MOVE view displays useCnt as remaining uses. Starting at
    # zero made every newly bought vehicle look exhausted before its first use.
    uses = definition['count'] if kind == 'MOVE' else 0
    inventory[key] = {'instId': key, 'id': item_id,
                      'value': definition['sellPrice'], 'useCnt': uses, 'ts': now}
    if item_id == 'rogue_6_scrap_G_07':
        for _ in range(3):
            _grant_one(current, detail, module_config, 'rogue_6_scrap_G_08', now)
    return key


def grant_scrap(current, detail, module_config, item_id, *, now):
    """Grant one real SCRAP and return its instance ID; retain overflow items.

Base appraisal uses the current table's sellPrice, not the reference project's
constant value=1. The caller handles native capacity/overflow UI. This helper
does not roll an unverified drop pool or award substitute gold.
"""
    return _grant_one(current, detail, module_config, item_id, now)


def nature_reward_candidates(detail, module_config):
    """Conservative GOODS candidates whose ordinary effects are implemented.

This is an offline supported-item pool, not an official drop pool or weighting.
Special-event-only goods and G16 remain outside this compatibility pool.
"""
    supported = {1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 17, 18, 19}
    return sorted(item_id for item_id in (detail.get('items') or {})
                  if item_id in {f'rogue_6_scrap_G_{number:02}' for number in supported}
                  and scrap_kind(detail, module_config, item_id) == 'GOODS')


def claim_scrap_reward(current, detail, module_config, reward, *, sub=0, now):
    """Claim a SCRAP-only sub bundle, atomically and with the native done flag."""
    if reward.get('done'):
        return []
    if type(sub) is not int or sub < 0:
        raise ValueError('零件奖励子选项无效')
    items = [item for item in reward.get('items', []) if item.get('sub') == sub]
    if not items:
        raise ValueError('所选零件奖励不存在')
    staged = deepcopy(current)
    granted = []
    for item in items:
        count = item.get('count')
        if type(count) is not int or not 1 <= count <= 99:
            raise ValueError('零件奖励数量无效')
        for _ in range(count):
            granted.append(grant_scrap(staged, detail, module_config,
                                       item.get('id'), now=now))
    scrap, _ = _inventory(current)
    scrap['inventory'] = staged['module']['scrap']['inventory']
    reward['done'] = True
    return granted


def _reset_vehicle(scrap, inst_id):
    if (scrap.get('activeVehicle') or {}).get('instId') == inst_id:
        scrap['activeVehicle'] = {'instId': '', 'isWalk': True}


def _has_relic_buff(current, detail, key):
    for owned in (current.get('inventory', {}).get('relic') or {}).values():
        definition = (detail.get('relics') or {}).get(owned.get('id'), {})
        if any(buff.get('key') == key for buff in definition.get('buffs', [])):
            return True
    return False


def _buff_fields(buff):
    fields = {}
    for row in buff.get('blackboard', []):
        if isinstance(row, dict) and isinstance(row.get('key'), str):
            fields[row['key']] = row
    return fields


def _buff_count(fields, key, *, default=None):
    row = fields.get(key)
    value = row.get('value') if isinstance(row, dict) else default
    if type(value) is int:
        return value
    if type(value) is float and value.is_integer():
        return int(value)
    return default


def _owned_relic_buffs(current, detail, key):
    for owned in (current.get('inventory', {}).get('relic') or {}).values():
        if not isinstance(owned, dict) or owned.get('used'):
            continue
        definition = (detail.get('relics') or {}).get(owned.get('id'), {})
        for buff in definition.get('buffs', []):
            if isinstance(buff, dict) and buff.get('key') == key:
                yield buff


def _grant_relic_buff_reward(current, detail, module_config, item_id, count, *, now):
    if not isinstance(item_id, str) or type(count) is not int or count <= 0:
        raise ValueError('分队商店奖励定义无效')
    item = (detail.get('items') or {}).get(item_id)
    if not isinstance(item, dict):
        raise ValueError('分队商店奖励缺少主题道具定义')
    if item_id == 'rogue_6_gold':
        gold = current['player']['property'].get('gold')
        if type(gold) is not int or gold < 0:
            raise ValueError('当前源石锭数值无效，未发放分队奖励')
        current['player']['property']['gold'] = gold + count
    elif item.get('type') == 'SCRAP':
        return [grant_scrap(current, detail, module_config, item_id, now=now)
                for _ in range(count)]
    else:
        raise ValueError('分队商店奖励类型尚未支持')
    return []


def apply_shop_entry_rewards(current, detail, module_config, node_type, *, now,
                             private=None, shop_key=None):
    """Apply node_into_reward on each committed merchant entry.

    Repeat visits are real entries (and cost AP), not a new stock generation.
    The move handler rejects requests while the shop is already pending.
    """
    node_name = {4096: 'BATTLE_SHOP', 2097152: 'SCRAP_SHOP'}.get(node_type)
    if node_name is None:
        return []
    granted = []
    for buff in _owned_relic_buffs(current, detail, 'node_into_reward'):
        fields = _buff_fields(buff)
        targets = (fields.get('node') or {}).get('valueStr')
        if not isinstance(targets, str) or node_name not in targets.split(','):
            continue
        item_id = (fields.get('id') or {}).get('valueStr')
        count = _buff_count(fields, 'count')
        granted = granted + _grant_relic_buff_reward(
            current, detail, module_config, item_id, count, now=now)
    return granted


def apply_shop_recycle_rewards(current, detail, module_config, private,
                               shop_key, node_type, *, sold_count, now):
    """Count successful sales per merchant and pay each native limited reward once."""
    if node_type not in (8, 4096, 2097152) or type(sold_count) is not int or sold_count <= 0:
        return 0
    buffs = list(_owned_relic_buffs(current, detail, 'shop_recycle_reward'))
    if not buffs:
        return 0
    meta = private.setdefault('shopMeta', {}).setdefault(shop_key, {})
    states = meta.setdefault('tradeRecycleRewards', {})
    total_paid = 0
    for buff in buffs:
        fields = _buff_fields(buff)
        item_id = (fields.get('id') or {}).get('valueStr')
        threshold = _buff_count(fields, 'sell_count')
        reward_count = _buff_count(fields, 'count')
        limit = _buff_count(fields, 'limit', default=1)
        if (not isinstance(item_id, str) or threshold is None or threshold <= 0
                or reward_count is None or reward_count <= 0 or limit is None or limit <= 0):
            raise ValueError('多边贸易售卖奖励参数无效')
        state = states.setdefault(item_id, {'sold': 0, 'claimed': 0})
        if (not isinstance(state, dict) or type(state.get('sold')) is not int
                or type(state.get('claimed')) is not int or state['sold'] < 0
                or state['claimed'] < 0):
            raise ValueError('多边贸易商店计数损坏')
        state['sold'] += sold_count
        while state['claimed'] < limit and state['sold'] >= threshold * (state['claimed'] + 1):
            _grant_relic_buff_reward(current, detail, module_config,
                                     item_id, reward_count, now=now)
            state['claimed'] += 1
            total_paid += reward_count
    return total_paid


def drop_scrap(current, detail, module_config, inst_id):
    """Discard by instance, applying supported relic refunds exactly once."""
    if not isinstance(inst_id, str):
        raise ValueError('零件实例编号无效')
    scrap, inventory = _inventory(current)
    item = inventory.get(inst_id)
    if item is None:
        return False  # Retrying a discarded instance cannot pay another reward.
    scrap_kind(detail, module_config, item.get('id'))
    refund = 0
    buffs = list(_owned_relic_buffs(current, detail, 'scrap_discard_reward'))
    if buffs:
        value = item.get('value')
        gold = current['player']['property'].get('gold')
        if type(value) is not int or value < 0 or type(gold) is not int or gold < 0:
            raise ValueError('零件估价或源石锭无效，未丢弃零件')
        for buff in buffs:
            fields = _buff_fields(buff)
            target = (fields.get('id') or {}).get('valueStr')
            ratio = (fields.get('ratio_value') or {}).get('value')
            # The current table specifies 50%. Rounding down is an explicit
            # offline policy until the native server's rounding is confirmed.
            if target != 'rogue_6_gold' or type(ratio) not in (int, float) or ratio != 0.5:
                raise ValueError('弃置返还定义尚未支持，未丢弃零件')
            refund += value // 2
    del inventory[inst_id]
    _reset_vehicle(scrap, inst_id)
    if refund:
        current['player']['property']['gold'] += refund
    return True


def sell_scrap(current, detail, module_config, inst_id, *, offered_price):
    """Sell at a server-owned ShopContent.recycleGoods quote, never body price.

The caller must require an active shop and bind its recycle index to inst_id.
No blanket discount/rounding is inferred from weather descriptions here.
"""
    if type(offered_price) is not int or offered_price < 0:
        raise ValueError('商店回收报价无效')
    if not isinstance(inst_id, str):
        raise ValueError('零件实例编号无效')
    scrap, inventory = _inventory(current)
    item = inventory.get(inst_id)
    if item is None:
        return 0
    scrap_kind(detail, module_config, item.get('id'))
    prop = current['player']['property']
    if type(prop.get('gold')) is not int:
        raise ValueError('当前源石锭数值无效')
    del inventory[inst_id]
    _reset_vehicle(scrap, inst_id)
    prop['gold'] += offered_price
    return offered_price


def on_nature_event(current, detail, module_config, event, *, perfect=None,
                    node_type=None, revealed_count=1, now=None, rng=None):
    """Apply exact appraisal changes from item descriptions (PRTS 数值).

Call once after the actual event is committed, not when opening a preview.
Returns unknown-effect instance IDs so the caller records remaining coverage.
This is appraisal only: e.g. G17's extra enemy life-point damage is not added.
估价的官服边界：不会低于 0 或高于 999（PRTS 引擎配件目录）。
"""
    if event not in ('battle', 'recruit', 'reveal', 'move', 'shop', 'zone'):
        raise ValueError('自然物事件无效')
    if event == 'battle' and type(perfect) is not bool:
        raise ValueError('作战估值更新需要真实完美作战结果')
    if type(revealed_count) is not int or revealed_count < 0:
        raise ValueError('新揭示节点数量无效')
    if event == 'move' and type(node_type) is not int:
        raise ValueError('移动估值更新需要实际目标节点类型')
    if event == 'zone' and type(now) is not int:
        raise ValueError('跨区自然物效果需要真实进入时间')
    _, inventory = _inventory(current)
    values = deepcopy(inventory)
    prop = current['player']['property']
    gold = prop['gold']
    unsupported = []
    for key, item in list(values.items()):
        if scrap_kind(detail, module_config, item.get('id')) != 'GOODS':
            continue
        item_id = item['id']
        delta = 0
        if event == 'battle':
            if item_id == 'rogue_6_scrap_G_02': delta = 2
            elif item_id == 'rogue_6_scrap_G_17': delta = 6
            elif item_id == 'rogue_6_scrap_G_06':
                if perfect: delta = 4
                else:
                    del values[key]
                    continue
        elif event == 'recruit' and item_id == 'rogue_6_scrap_G_04':
            delta = 3
        elif event == 'reveal' and item_id == 'rogue_6_scrap_G_03':
            delta = revealed_count
        elif event == 'shop' and item_id == 'rogue_6_scrap_G_18':
            delta = 10
        elif event == 'move':
            if item_id == 'rogue_6_scrap_G_10': delta = -2
            elif item_id == 'rogue_6_scrap_G_14':
                gold = max(0, gold - 1)
                delta = 3
            elif item_id == 'rogue_6_scrap_G_15' and not node_type & 134217735:
                delta = 2
            elif item_id == 'rogue_6_scrap_G_05':
                # PRTS 引擎配件目录：每次移动估价随机 -6 或 +8。
                delta = (rng or random.SystemRandom()).choice((-6, 8))
            elif item_id == 'rogue_6_scrap_G_16':
                unsupported.append(key)  # 按移动距离提升：每格系数仍缺官服数值。
        if type(item.get('value')) is not int:
            raise ValueError('自然物估价字段无效')
        item['value'] = max(0, min(999, item['value'] + delta))
    staged = deepcopy(current)
    staged['module']['scrap']['inventory'] = values
    staged['player']['property']['gold'] = gold
    granted = []
    if event == 'zone':
        for owned in list(values.values()):
            if owned.get('id') == 'rogue_6_scrap_G_19':
                granted.append(_grant_one(staged, detail, module_config,
                                          'rogue_6_scrap_G_01', now))
    scrap, _ = _inventory(current)
    scrap['inventory'] = staged['module']['scrap']['inventory']
    prop['gold'] = staged['player']['property']['gold']
    return {'unresolved': unsupported, 'granted': granted}


def empty_weather():
    """Native absence of an ideal domain; do not pick the first weather ID."""
    return {'currentMain': None, 'currentSub': None, 'eye': None,
            'effectArea': {}, 'weatherStep': 0}


def weather_phase(topic_table, *, mode='NORMAL', grade=0):
    """Read the actual RL06DifficultyExt display stage, including current N16."""
    for row in topic_table['customizeData']['rogue_6']['difficulties']:
        if row['modeDifficulty'] == mode and row['grade'] == grade:
            phase = {'无': None, '早期': 1, '中期': 2, '晚期': 3}
            label = row.get('leftWeatherDesc')
            if label not in phase:
                raise ValueError('实托邦阶段尚无对应定义')
            return phase[label]
    raise ValueError('该模式难度没有实托邦阶段配置')


def weather_data(topic_table, *, mode='NORMAL', grade=0):
    """Metadata for the verified difficulty stage, not a generated active area."""
    level = weather_phase(topic_table, mode=mode, grade=grade)
    config = topic_table['modules']['rogue_6']['weather']
    return {'phase': level, 'main': {
        key: deepcopy(row) for key, row in config['mainWeatherData'].items()
        if row['level'] == level},
        'sub': deepcopy(config['subWeatherData']) if level and level >= 2 else {}}


def validate_weather(current, topic_table):
    """Report inconsistent native weather state; never invent flags or repair IO."""
    errors = []
    value = (current.get('module') or {}).get('weather')
    if not isinstance(value, dict):
        return ['module.weather is not an object']
    main, sub = value.get('currentMain'), value.get('currentSub')
    config = topic_table['modules']['rogue_6']['weather']
    if main and main not in config['mainWeatherData']:
        errors.append('unknown currentMain weather ID')
    if sub and sub not in config['subWeatherData']:
        errors.append('unknown currentSub weather ID')
    area = value.get('effectArea')
    if not isinstance(area, dict) or any(not isinstance(k, str) or type(v) is not int
                                         for k, v in (area or {}).items()):
        errors.append('effectArea must be a dictionary of integer flags')
    if type(value.get('weatherStep')) is not int or value.get('weatherStep', -1) < 0:
        errors.append('weatherStep must be a nonnegative integer')
    if main:
        if not isinstance(value.get('eye'), str) or not value['eye']:
            errors.append('active weather has no eye node')
        if not area:
            errors.append('active weather has no effect area')
        game = current.get('game') or {}
        level = weather_phase(topic_table, mode=game.get('mode', 'NORMAL'),
                              grade=game.get('modeGrade', 0))
        if not level:
            errors.append('active weather on a difficulty without ideal domains')
        elif main in config['mainWeatherData'] and config['mainWeatherData'][main]['level'] != level:
            errors.append('weather stage does not match current difficulty')
        if sub and level == 1:
            errors.append('early weather cannot carry a sub-weather policy')
    elif sub or value.get('eye') or area:
        errors.append('absent weather retains active eye/policy/area')
    return errors
