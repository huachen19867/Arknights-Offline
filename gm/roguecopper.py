"""Table-driven, account-free copper draws for the fifth roguelike theme.

Wire fields reuse the pinned openbachelors capture notes and current native
metadata. PUT_BACK follows current table opcodes, rather than the reference's
incompatible discard-three/refill-three shortcut. Unpublished seed/draw/pool
weights use uniform compatible candidates. The caller owns the transaction.
"""
from copy import deepcopy
import random


THEME = 'rogue_5'
PATHS = {'/rlv2/copper/redraw', '/rlv2/copper/confirmDraw', '/rlv2/copper/change',
         '/rlv2/redrawCopper', '/rlv2/drawCopper'}
_BATTLE = {
    'layer_char_attribute_add', 'layer_char_attribute_mul',
    'global_buff_normal', 'char_attribute_add', 'char_attribute_mul',
    'enemy_attribute_add', 'enemy_attribute_mul', 'char_ability_new',
    'enemy_ability_new', 'char_skill_cost_mul', 'level_init_cost_add',
    'level_cost_increase_time_mul', 'level_char_limit_add',
    'misc_shuffle_deck_atk', 'misc_add_env_system', 'misc_insert_token_card',
    'level_life_point_add', 'char_random_target_attribute',
}
_SCALARS = {'GOLD', 'HP', 'HPMAX', 'SHIELD', 'POPULATION', 'SQUAD_CAPACITY',
            'DIVINATION_KIT', 'COPPER_DRAW_NUM'}
_SERVER = {'immediate_reward', 'immediate_cost', 'copper_exchange',
           'copper_unlock_layer', 'copper_layer_reward', 'shop_discount_rarity',
           'gift_on_buy', 'gift_on_sacrifice',
           'node_finish_reward', 'node_finish_cost', 'battle_extra_reward', 'battle_extra_drop',
           'copper_pop_out_prob', 'copper_gain_count_down', 'copper_clear_count_down',
           'change_reward', 'set_force_reroll_type_copper'}


def _board(buff):
    return {v['key']: v.get('valueStr') if v.get('valueStr') is not None else v.get('value')
            for v in buff.get('blackboard') or []}


def _config(config):
    cfg = (config or {}).get('copper')
    if not isinstance(cfg, dict) or not cfg.get('copperData'):
        raise ValueError('通宝缺少当前主题配置')
    return cfg


def _copper(current):
    if current.get('game', {}).get('theme') != THEME:
        raise ValueError('投钱仅适用于岁的界园志异')
    copper = (current.get('module') or {}).get('copper')
    if not isinstance(copper, dict) or not isinstance(copper.get('bag'), dict):
        raise ValueError('通宝钱盒状态无效，未重新生成钱盒')
    return copper


def _state(private):
    return private.setdefault('copperRun', {'version': 1, 'serial': 0, 'visits': [], 'nodes': []})


def _buffs(detail, config, coin_id):
    row = _config(config)['copperData'].get(coin_id)
    if not row:
        raise ValueError('通宝不存在: ' + str(coin_id))
    for item in row.get('buffItemIdList') or []:
        definition = (detail.get('relics') or {}).get(item)
        if not definition:
            raise ValueError('通宝效果缺少定义: ' + item)
        yield from definition.get('buffs') or []


def capability_reason(detail, config, coin_id):
    """Exact eligibility reason; use before offering a band or new coin."""
    coin_id = _config(config).get('changeCopperMap', {}).get(coin_id, coin_id)
    try:
        buffs = list(_buffs(detail, config, coin_id))
    except ValueError as error:
        return str(error)
    for buff in buffs:
        key, values = buff.get('key'), _board(buff)
        if (key in ('immediate_reward', 'secret_into_reward_once') and values.get('trig_type') == 'GAIN'
                and values.get('id') == (config.get('sky') or {}).get('moduleConsts', {}).get('skyApItemId')
                and values.get('id') and values.get('count') == 1):
            continue
        if key in _BATTLE:
            continue
        if key not in _SERVER:
            return '通宝效果尚未接入: ' + str(key) + ' (' + coin_id + ')'
        if key in ('immediate_reward', 'immediate_cost', 'node_finish_reward', 'gift_on_buy', 'gift_on_sacrifice',
                   'node_finish_cost', 'battle_extra_reward', 'battle_extra_drop'):
            kind = detail.get('items', {}).get(values.get('id'), {}).get('type')
            if kind not in _SCALARS:
                return '通宝资源效果尚未接入: ' + str(values.get('id'))
            try:
                _count(abs(values['count']) if key == 'battle_extra_reward' else values.get('count'))
            except ValueError as error:
                return str(error)
        if key == 'copper_exchange':
            target = values.get('id')
            if target not in _config(config)['copperData'] and target not in (
                    'pool_reroll_copper', 'pool_reroll_copper_high', 'pool_reroll_copper_low'):
                return '通宝变化目标缺少定义: ' + str(target)
    return None


def _count(value):
    if type(value) not in (int, float) or not float(value).is_integer() or not 0 <= value <= 99999:
        raise ValueError('通宝效果数量无效')
    return int(value)


def _consumable(current, item_id):
    value = current['inventory'].setdefault('consumable', {}).get(item_id, 0)
    if type(value) is not int or value < 0:
        raise ValueError('通宝票券计数无效，未覆盖原有状态')
    return value


def _scalar(current, detail, item_id, amount):
    kind = detail.get('items', {}).get(item_id, {}).get('type')
    if type(amount) is not int or kind not in _SCALARS:
        raise ValueError('通宝资源效果未接入: ' + str(item_id))
    prop = current['player']['property']
    if kind in ('DIVINATION_KIT', 'COPPER_DRAW_NUM'):
        current['inventory'].setdefault('consumable', {})[item_id] = max(0, _consumable(current, item_id) + amount)
    elif kind == 'GOLD':
        prop['gold'] = max(0, prop['gold'] + amount)
    elif kind == 'SHIELD':
        prop['shield'] = max(0, prop['shield'] + amount)
    elif kind == 'POPULATION':
        prop['population']['max'] = max(prop['population']['cost'], prop['population']['max'] + amount)
    elif kind == 'SQUAD_CAPACITY':
        prop['capacity'] = max(1, prop['capacity'] + amount)
    elif kind == 'HPMAX':
        hp = prop['hp']
        hp['max'] = max(1, hp['max'] + amount)
        hp['current'] = max(0, min(hp['max'], hp['current'] + amount))
    elif kind == 'HP':
        hp = prop['hp']
        hp['current'] = max(0, min(hp['max'], hp['current'] + amount))


def _run_scalar_buffs(current, detail, buffs, trigger, *, private=None):
    for buff in buffs:
        values = _board(buff)
        if values.get('trig_type', 'TAKE_OUT') != trigger:
            continue
        if values.get('id') == 'rogue_5_sky_ap' and trigger == 'GAIN':
            cursor = current['player']['cursor']
            sky = ((current.get('module') or {}).get('sky') or {}).get('zones') or {}
            active = sky.get(str(cursor['zone']))
            if active is not None and buff.get('key') == 'immediate_reward':
                active['ap'] += _count(values['count'])
            elif active is None and buff.get('key') == 'secret_into_reward_once':
                if private is None:
                    raise ValueError('缺少下一奇境烛火记录')
                state = _state(private)
                state['nextSkyAp'] = state.get('nextSkyAp', 0) + _count(values['count'])
            continue
        if buff.get('key') in ('immediate_reward', 'immediate_cost'):
            amount = _count(values.get('count')) * (-1 if buff['key'] == 'immediate_cost' else 1)
            _scalar(current, detail, values.get('id'), amount)


def _layer(entry, detail, config, event, *, battle=None, bag=None):
    for buff in _buffs(detail, config, entry['id']):
        if buff['key'] != 'copper_unlock_layer':
            continue
        data = _board(buff)
        trigger = data.get('trig_layer', data['trig_type'])
        value = entry['layer'] if entry['layer'] >= 0 else int(data['init'])
        if trigger == 'COPPER_OWN' and bag is not None:
            value = data['min'] + _lucky_counts(detail, config, bag, bag)[data['lucky_level']] * data['delta']
        elif trigger == event and (event != 'NODE_FINISH' or data['node'] == ('BAT' if battle else 'NOBAT')):
            value += data.get('delta', 1)
        entry['layer'] = int(max(data.get('min', 0), min(data['max'], value)))


def _loss_rewards(current, detail, config, private, entry, now, rng):
    from .roguerewards import relic_pool, unlocked_relic_ids
    from .rogueengine import add_relic
    buffs = list(_buffs(detail, config, entry['id']))
    layer = next((_board(buff) for buff in buffs if buff['key'] == 'copper_unlock_layer'), None)
    for buff in buffs:
        data = _board(buff)
        if buff['key'] != 'copper_layer_reward' or data['trig_type'] != 'COST' or data['id'] != 'pool_relic_rdm':
            continue
        value = entry['layer'] if entry['layer'] >= 0 else layer['init']
        count = min(layer['max'], value + (data['count'] if layer['delta'] > 0 else 0))
        unlocked = unlocked_relic_ids(private)
        for _ in range(int(count)):
            pool = relic_pool(current, detail, unlocked_ids=unlocked)
            if not pool:
                break
            add_relic(current, detail, rng.choice(pool), now, module_config=config, rng=rng, unlocked_ids=unlocked)


def _entry(coin_id, now):
    return {'id': coin_id, 'isDrawn': False, 'layer': -1, 'countDown': -1, 'ts': now}


def _index(bag):
    return 'c_' + str(max((int(k[2:]) for k in bag if isinstance(k, str)
                           and k.startswith('c_') and k[2:].isdigit()), default=-1) + 1)


def bag_limit(current, detail):
    # Squad extra starting coins expand the initial seven-place box. The
    # current bands encode that count in concrete COPPER grants, not a module
    # bagLimit field. Preserve it after leaving the initial sequence.
    count = 0
    for entry in current.get('inventory', {}).get('relic', {}).values():
        if not str(entry.get('id')).startswith('rogue_5_band_'):
            continue
        for buff in detail.get('relics', {}).get(entry['id'], {}).get('buffs') or []:
            values = _board(buff)
            if (buff.get('key') == 'immediate_reward'
                    and detail.get('items', {}).get(values.get('id'), {}).get('type') == 'COPPER'):
                count += _count(values.get('count'))
    return 6 + max(1, count) + 3 * int(current['game'].get('modeGrade', 0) >= 3)


def _pool(detail, config, target='pool_reroll_copper'):
    lucky = {'pool_reroll_copper_high': 'HIGH', 'pool_reroll_copper_low': 'LOW'}.get(target)
    return sorted(iid for iid, row in _config(config)['copperData'].items()
                  if iid == row.get('id') and iid.endswith('_a')
                  and (not lucky or row.get('luckyLevel') == lucky)
                  and not capability_reason(detail, config, iid))


def initialize(current, detail, config, private, *, now, rng=None):
    """New runs only: six basic coins plus separately granted squad coins."""
    copper = _copper(current)
    state = _state(private)
    if state.get('initialized'):
        return
    grade = current['game'].get('modeGrade', 0)
    numbers = [6, 7, 8, 9, 1, 10]
    if grade >= 3:
        numbers.extend([1, 1, 1])
    if grade >= 7:
        numbers[4], numbers[6:] = 2, [3, 5, 4]
    for number in numbers:
        iid = f'rogue_5_copper_B_{number:02d}_a'
        if capability_reason(detail, config, iid):
            raise ValueError('初始通宝候选缺少可靠定义')
        copper['bag'][_index(copper['bag'])] = _entry(iid, now)
    copper['redrawFreeze'] = 'rogue_5_outbuff_55' in private.get('outerUnlocked', [])
    copper['redrawFreezeCnt'] = 0
    copper['redrawCost'] = _redraw_cost(current, 0)
    state['initialized'] = True


def gain(current, detail, config, coin_id, *, now, rng=None, private=None):
    """Grant a supported copper; a full bag requires an actual swap choice."""
    token_target = _config(config).get('changeCopperMap', {}).get(coin_id)
    if token_target:
        coin_id = token_target
    reason = capability_reason(detail, config, coin_id)
    if reason:
        raise ValueError(reason)
    copper = _copper(current)
    limit = bag_limit(current, detail)
    if token_target or len(copper['bag']) >= limit:
        current['player']['pending'].append({'type': 'CHANGE_COPPER',
            'content': {'changeCopper': {'newCopper': coin_id}}})
        if current['player']['state'] != 'INIT':
            current['player']['state'] = 'PENDING'
        return None
    key = _index(copper['bag'])
    copper['bag'][key] = _entry(coin_id, now)
    _layer(copper['bag'][key], detail, config, 'GAIN', bag=copper['bag'])
    _run_scalar_buffs(current, detail, _buffs(detail, config, coin_id), 'GAIN', private=private)
    return key


def draw_count(current, detail, config):
    total = 3 + sum(_consumable(current, iid) for iid, row in detail.get('items', {}).items()
                    if row.get('type') == 'COPPER_DRAW_NUM')
    const = _config(config)['moduleConsts']
    return max(const['copperDrawMinNum'], min(const['copperDrawMaxNum'], total))


def _redraw_cost(current, count):
    grade = current['game'].get('modeGrade', 0)
    if grade >= 18:
        return (1, 2, 2, 4, 6, 9)[min(count, 5)]
    return (0 if count == 0 else 1) + int(grade >= 12)


def _transform(current, detail, config, key, *, now, rng):
    copper = _copper(current)
    old = copper['bag'][key]
    target = None
    for buff in _buffs(detail, config, old['id']):
        values = _board(buff)
        if buff.get('key') == 'copper_exchange' and values.get('trig_type') == 'PUT_BACK':
            target = values.get('id')
    old['isDrawn'] = False
    if not target:
        return
    if target.startswith('pool_'):
        pool = _pool(detail, config, target)
        if not pool:
            raise ValueError('通宝回盒变化没有可执行的候选')
        target = rng.choice(pool)
    reason = capability_reason(detail, config, target)
    if reason:
        raise ValueError(reason)
    # A change of face in the same instance is PUT_BACK, not removal from bag:
    # do not pay COST rewards or re-run GAIN on the transformed coin.
    copper['bag'][key] = _entry(target, now)


def _lucky_counts(detail, config, bag, keys):
    result = {'HIGH': 0, 'MID': 0, 'LOW': 0}
    for key in keys:
        row = _config(config)['copperData'][bag[key]['id']]
        for lucky in result:
            result[lucky] += int(row.get('isAllLuckyLevel') or row.get('luckyLevel') == lucky)
    return result


def _owned_buffs(current, detail):
    for owned in current.get('inventory', {}).get('relic', {}).values():
        if not owned.get('used'):
            yield from detail.get('relics', {}).get(owned.get('id'), {}).get('buffs') or []


def _draw(current, detail, config, private, *, now, rng, freeze=()):
    copper = _copper(current)
    for key, entry in copper['bag'].items():
        if key not in freeze and entry.get('isDrawn'):
            _transform(current, detail, config, key, now=now, rng=rng)
    for entry in copper['bag'].values():
        reason = capability_reason(detail, config, entry['id'])
        if reason:
            raise ValueError(reason)
    candidates = [key for key, entry in copper['bag'].items() if key not in freeze
                  and _config(config)['copperData'][entry['id']]['groupId'] not in
                  {'rogue_5_copper_E_23', 'rogue_5_copper_E_28'}]
    chosen = rng.sample(candidates, min(max(0, draw_count(current, detail, config) - len(freeze)), len(candidates)))
    extra = []
    base_prob = sum(_board(buff).get('prob', 0) for buff in _owned_buffs(current, detail)
                    if buff.get('key') == 'copper_pop_out_prob_base')
    maximum = _config(config)['moduleConsts']['copperDrawMaxNum']
    for key in candidates:
        if key in chosen or len(chosen) + len(extra) + len(freeze) >= maximum:
            continue
        prob = base_prob + sum(_board(buff).get('prob', 0) for buff in _buffs(detail, config, copper['bag'][key]['id'])
                               if buff.get('key') == 'copper_pop_out_prob')
        if prob > 0 and rng.random() < min(1, prob):
            extra.append(key)
    all_keys = [*freeze, *chosen, *extra]
    counts = _lucky_counts(detail, config, copper['bag'], all_keys)
    from .roguereliceffects import advance
    advance(current, detail, 'layer_copper_draw', lambda data: 1 + (
        data['rule_bonus'] if all_keys and counts[data['rule_lucky_level_all']] == len(all_keys) else 0))
    for key in [*chosen, *extra]:
        copper['bag'][key]['isDrawn'] = True
        _layer(copper['bag'][key], detail, config, 'TAKE_OUT', bag=copper['bag'])
        coin_id = copper['bag'][key]['id']
        group = _config(config)['copperData'][coin_id]['groupId']
        if group == 'rogue_5_copper_E_01':
            # Item text: -30 ingots, +15 for each LOW coin drawn (including
            # this coin and retained coins). Apply the net once so a low
            # balance cannot lose part of the offset to intermediate clamping.
            _scalar(current, detail, detail['gameConst']['goldItemId'], -30 + 15 * counts['LOW'])
        else:
            _run_scalar_buffs(current, detail, _buffs(detail, config, coin_id), 'TAKE_OUT')
    for buff in _owned_buffs(current, detail):
        if buff.get('key') != 'copper_draw_reward_lucky_level':
            continue
        values = _board(buff)
        if values.get('divine_type') not in (None, 'DIVINE'):
            continue
        if all(values.get(lucky.lower() + '_min', 0) <= counts[lucky]
               <= values.get(lucky.lower() + '_max', 999) for lucky in counts):
            _scalar(current, detail, values['id'], _count(values['count']))
    event = 'rogue_5_levelEVE_' + ('1' if counts['HIGH'] >= 3 and not counts['LOW']
                                  else '3' if counts['LOW'] >= 3 and not counts['HIGH'] else '2')
    # Torappu.PlayerRoguelikePendingEvent.DrawCopper.hitReason is Dictionary<string, int>
    # (DrawCopperHitReason: NORMAL=0, BUFF_EXTRA=1, FREEZE=2).
    reason = {key: 2 if key in freeze else 1 if key in extra else 0 for key in all_keys}
    payload = {'copper': all_keys, 'divineEventId': event, 'hitReason': reason, 'exchangeInfo': []}
    state = _state(private)
    state['serial'] = state.get('serial', 0) + 1
    state['lastDraw'] = deepcopy(payload)
    current['player']['pending'].insert(0, {'type': 'DRAW_COPPER', 'content': {'drawCopper': payload}})
    current['player']['state'] = 'PENDING'
    return deepcopy(payload)


_HIT_REASON_MAP = {'NORMAL': 0, 'BUFF_EXTRA': 1, 'FREEZE': 2}


def repair_hit_map(hit_map):
    changed = False
    if isinstance(hit_map, dict):
        for key, value in hit_map.items():
            if isinstance(value, str) and value in _HIT_REASON_MAP:
                hit_map[key] = _HIT_REASON_MAP[value]
                changed = True
    return changed


def repair_draw_hit_reason(current, private=None):
    """Convert legacy string hitReason values in DRAW_COPPER to native int enum values."""
    if not isinstance(current, dict) or (current.get('game') or {}).get('theme') != THEME:
        return False
    changed = False

    for item in (current.get('player') or {}).get('pending') or []:
        if isinstance(item, dict) and item.get('type') == 'DRAW_COPPER':
            dc = (item.get('content') or {}).get('drawCopper')
            if isinstance(dc, dict):
                changed |= repair_hit_map(dc.get('hitReason'))
    if isinstance(private, dict):
        last_draw = (private.get('copper') or {}).get('lastDraw')
        if isinstance(last_draw, dict):
            changed |= repair_hit_map(last_draw.get('hitReason'))
    return changed


def on_zone_enter(current, detail, config, private, *, now, visit_key=None, rng=None):
    """Call after a real region transition, after its map/other pending setup."""
    if current.get('game', {}).get('theme') != THEME:
        return False
    state = _state(private)
    zone = current['player']['cursor']['zone']
    if not zone:
        return False
    key = visit_key if visit_key is not None else str(zone)
    if key in state.setdefault('visits', []):
        return False
    if current['player']['pending']:
        raise ValueError('新层投钱前仍有未完成事件，未覆盖待办')
    from .roguestash import zone_tickets
    zone_tickets(current, detail, rng or random.SystemRandom())
    copper = _copper(current)
    state['redraws'] = 0
    copper['redrawCost'] = _redraw_cost(current, 0)
    copper['redrawFreezeCnt'] = 0
    _draw(current, detail, config, private, now=now, rng=rng or random.SystemRandom())
    state['visits'].append(key)
    return True


def apply(current, detail, config, private, path, body, *, now, rng=None):
    if path not in PATHS:
        raise ValueError('通宝操作不存在')
    copper = _copper(current)
    state = _state(private)
    queue = current['player']['pending']
    if not isinstance(body, dict):
        raise ValueError('投钱请求必须为对象')
    generator = rng or random.SystemRandom()
    if path.endswith('confirmDraw'):
        if queue and queue[0].get('type') == 'DRAW_COPPER':
            queue.pop(0)
            current['player']['state'] = 'PENDING' if queue else 'WAIT_MOVE'
        elif not queue and state.get('lastDraw'):
            return {}  # Confirmation retry pays no reward and never rerolls.
        else:
            raise ValueError('当前没有待确认的投钱')
        return {}
    if path.endswith('/change'):
        if not queue or queue[0].get('type') != 'CHANGE_COPPER':
            raise ValueError('当前没有可用的换钱机会')
        key = body.get('index')
        if key in ('', None):
            queue.pop(0)  # Native cancel sends an empty index.
        else:
            if not isinstance(key, str) or key not in copper['bag']:
                raise ValueError('换钱实例不存在，未移除通宝')
            target = queue[0]['content']['changeCopper']['newCopper']
            reason = capability_reason(detail, config, target)
            if reason:
                raise ValueError(reason)
            _run_scalar_buffs(current, detail, _buffs(detail, config, copper['bag'][key]['id']), 'COST')
            removed = copper['bag'].pop(key)
            queue.pop(0)
            added = gain(current, detail, config, target, now=now, rng=generator, private=private)
            if added is None:
                raise ValueError('换钱后钱盒仍无空间')
            for other_key, entry in copper['bag'].items():
                if other_key != added:
                    _layer(entry, detail, config, 'COPPER_CHANGE', bag=copper['bag'])
            _loss_rewards(current, detail, config, private, removed, now, generator)
            for buff in _owned_buffs(current, detail):
                if buff.get('key') == 'copper_change_reward':
                    values = _board(buff)
                    _scalar(current, detail, values['id'], _count(values['count']))
        current['player']['state'] = 'PENDING' if queue else 'WAIT_MOVE'
        return {}
    if queue or current['player']['state'] != 'WAIT_MOVE' or not current['player']['cursor']['zone']:
        raise ValueError('请完成当前事件后再重新投钱')
    freeze = body.get('freezeIndexes', [])
    if (not isinstance(freeze, list) or len(freeze) > 2
            or any(not isinstance(key, str) or key not in copper['bag']
                   or not copper['bag'][key].get('isDrawn') for key in freeze)
            or len(set(freeze)) != len(freeze)):
        raise ValueError('留钱必须选择至多两枚不同的已投出通宝')
    if freeze and not copper.get('redrawFreeze'):
        raise ValueError('尚未解锁留钱，未消耗资源')
    freeze_cost = _config(config)['moduleConsts']['copperDrawFreezeCostCount'][len(freeze) - 1] if freeze else 0
    ticket = detail['gameConst']['divinationKitItemId']
    cost = _redraw_cost(current, state.get('redraws', 0))
    if _consumable(current, ticket) < cost or current['player']['property']['gold'] < freeze_cost:
        raise ValueError('重新投钱所需票券或留钱源石锭不足')
    _scalar(current, detail, ticket, -cost)
    _scalar(current, detail, detail['gameConst']['goldItemId'], -freeze_cost)
    payload = _draw(current, detail, config, private, now=now, rng=generator, freeze=freeze)
    state['redraws'] = state.get('redraws', 0) + 1
    copper['redrawCost'] = _redraw_cost(current, state['redraws'])
    copper['redrawFreezeCnt'] = len(freeze)
    return payload


def battle_buffs(current, detail, config, stage_id=None):
    """Native GetRelicFeatures reads inventory.relic, not module.copper.bag."""
    if current.get('game', {}).get('theme') != THEME:
        return []
    result = []
    stage = detail.get('stages', {}).get(stage_id, {})
    event = 'BATTLE_BOSS' if stage.get('type') in ('BATTLE_BOSS', 4) or str(stage_id).startswith('ro5_b_') else 'BATTLE_ELITE' if str(stage_id).startswith('ro5_e_') else 'BATTLE_NORMAL'
    for entry in _copper(current)['bag'].values():
        for buff in _buffs(detail, config, entry['id']):
            values = _board(buff)
            trigger = values.get('trig_type', 'TAKE_OUT')
            active = entry.get('isDrawn') if trigger == 'TAKE_OUT' else trigger == 'GAIN'
            if not active or buff.get('key') not in _BATTLE:
                continue
            if values.get('validator.roguelike_event_type') not in (None, event):
                continue
            # Sky is a distinct region owner. Never apply its validator to a
            # normal battle merely because the copied native buff has a key.
            if values.get('validator.roguelike_sky_zone_event_type') is not None:
                continue
            clone = deepcopy(buff)
            if clone['key'].startswith('layer_char_attribute_'):
                if entry['layer'] <= 0:
                    continue
                clone['key'] = clone['key'].removeprefix('layer_')
                for field in clone['blackboard']:
                    if field.get('valueStr') is None:
                        field['value'] *= entry['layer']
            clone['blackboard'] = [row for row in clone.get('blackboard') or []
                                   if row['key'] not in ('trig_type', 'validator.roguelike_event_type',
                                                         'validator.roguelike_sky_zone_event_type')]
            # These two table rows encode deltas; the native global template
            # takes a complete multiplier. Their item text specifies -30% and
            # -45%; keep other rows (already complete multipliers) unchanged.
            group = _config(config)['copperData'][entry['id']]['groupId']
            expected_delta = {'rogue_5_copper_B_10': -0.3,
                              'rogue_5_copper_F_15': -0.45}.get(group)
            if expected_delta is not None and values.get('key') == 'enemy_max_hp_down':
                for row in clone['blackboard']:
                    if row['key'] == 'max_hp' and row.get('value') == expected_delta:
                        row['value'] = round(1 + expected_delta, 2)
            result.append(clone)
    return result


def on_node_finish(current, detail, config, private, *, receipt, node_type, success=True):
    """One accepted normal-region node; battle rewards require real success."""
    if current.get('game', {}).get('theme') != THEME:
        return
    state = _state(private)
    if not isinstance(receipt, str) or not receipt:
        raise ValueError('通宝节点奖励缺少真实凭据')
    if receipt in state.setdefault('nodes', []):
        return
    battle = node_type in (1, 2, 4)
    if battle and not success:
        state['nodes'].append(receipt)
        return
    for entry in _copper(current)['bag'].values():
        _layer(entry, detail, config, 'NODE_FINISH', battle=battle)
        for buff in _buffs(detail, config, entry['id']):
            values = _board(buff)
            if values.get('trig_type', 'TAKE_OUT') == 'TAKE_OUT' and not entry.get('isDrawn'):
                continue
            if buff.get('key') in ('battle_extra_reward', 'battle_extra_drop') and battle:
                from .roguereliceffects import reward
                reward(current, detail, values, config)
            elif buff.get('key') in ('node_finish_reward', 'node_finish_cost'):
                matches = values.get('node') in ('BAT', 'BATTLE_NORMAL,BATTLE_ELITE,BATTLE_BOSS') if battle else values.get('node') in (None, 'NOBAT')
                if matches:
                    _scalar(current, detail, values['id'], _count(values['count']) * (-1 if buff['key'] == 'node_finish_cost' else 1))
    state['nodes'].append(receipt)
