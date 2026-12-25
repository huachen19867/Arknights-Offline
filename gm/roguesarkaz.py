"""Signature gameplay systems for Sarkaz (rogue_4).

- /rlv2/setTroopCarry + troopWeights + limitWeight/overWeight sync
- /rlv2/useInspiration (currInspiration + battle buff + clear after battle)
- /rlv2/upgradeNode (REST / BATTLE_SHOP / ALCHEMY perm + temp upgrades)
- ALCHEMY (131072) pending + /rlv2/alchemy + /rlv2/alchemyReward
- Disaster (时代系统): floor activation, step dispersion, battle/shop/weight effects
"""
from __future__ import annotations

import math
import random


_NODE_UPGRADE_KEYS = {
    'REST': 'REST', 16: 'REST', '16': 'REST',
    'BATTLE_SHOP': 'BATTLE_SHOP', 4096: 'BATTLE_SHOP', '4096': 'BATTLE_SHOP',
    'ALCHEMY': 'ALCHEMY', 131072: 'ALCHEMY', '131072': 'ALCHEMY',
}


def _buff(buff_key, **values):
    return {'key': buff_key, 'blackboard': [
        {'key': name, 'value': 0 if isinstance(value, str) else value,
         'valueStr': value if isinstance(value, str) else None}
        for name, value in values.items()]}


def _frag_mod(current):
    frag = (current.get('module') or {}).get('fragment')
    if not isinstance(frag, dict) or not isinstance(frag.get('fragments'), dict):
        raise ValueError('萨卡兹思绪模块缺失')
    return frag


def _recompute_total_weight(current, config):
    from .rogueending45 import _fragment_weights
    _fragment_weights(current, config)



def _apply_carry_delta(frag, config, delta):
    constants = config['fragment']['moduleConsts']
    frag['limitWeight'] = max(1, int(frag['limitWeight']) + delta)
    frag['overWeight'] = max(constants['overWeightThresholdValue'], frag['limitWeight'] * 3 // 2)


def sync_troop_weights(current, config, private=None):
    """Update troopWeights from current troop chars and adjust limitWeight/overWeight."""
    if current.get('game', {}).get('theme') != 'rogue_4':
        return
    frag = (current.get('module') or {}).get('fragment')
    if not isinstance(frag, dict):
        return
    chars = (current.get('troop') or {}).get('chars') or {}
    from .rogueengine import _rank
    game = current['game']
    unlocked = set((private or {}).get('outerUnlocked', ())) if game.get('mode') == 'NORMAL' else set()
    advanced = game.get('modeGrade', 0) >= 9 and unlocked.intersection(
        ('rogue_4_difficulty_3', 'rogue_4_outbuff_39', 'rogue_4_outbuff_40', 'rogue_4_outbuff_41'))
    weights = {}
    for inst_str, ch in chars.items():
        if not isinstance(ch, dict) or not str(inst_str).isdecimal():
            continue
        phase = ch.get('evolvePhase', 0)
        if isinstance(phase, str):
            phase = int(phase.removeprefix('PHASE_')) if phase.startswith('PHASE_') else 0
        rarity = ch.get('rarity')
        if rarity is None:
            from .mailcore import load_characters
            rarity = load_characters().get(ch.get('charId'), {}).get('rarity', 0)
        stars = _rank(rarity) + 1
        weight = max(2, stars - 2) + 2 * int(stars >= 4 and phase >= 2)
        weight += int(stars in (4, 5) and 'rogue_4_outbuff_52' in unlocked)
        weight += int(stars >= 4 and bool(advanced))
        if ch.get('charId') == 'char_4151_tinman' and phase >= 1:
            weight += (9 if phase >= 2 else 3) + int(ch.get('potentialRank', 0) >= 2)
        weights[str(inst_str)] = weight
    old_carry = list(dict.fromkeys(int(inst) for inst in (frag.get('troopCarry') or []) if str(inst).isdigit()))
    old_weights = frag.get('troopWeights') or {}
    old_bonus = sum(int(old_weights.get(str(x), 0)) for x in old_carry)
    slot_cap = int(((config or {}).get('fragment', {}).get('moduleConsts') or {}).get('charWeightSlot') or 3)
    new_carry = [inst for inst in old_carry if str(inst) in weights][:slot_cap]
    new_bonus = sum(weights[str(x)] for x in new_carry)
    frag['troopWeights'] = weights
    frag['troopCarry'] = new_carry
    _apply_carry_delta(frag, config, new_bonus - old_bonus)


def set_troop_carry(current, config, body, private=None):
    if current.get('game', {}).get('theme') != 'rogue_4':
        raise ValueError('干员背负思绪仅适用于萨卡兹主题')
    frag = _frag_mod(current)
    if current['player'].get('state') != 'WAIT_MOVE' or current['player'].get('pending') or (private or {}).get('battle'):
        raise ValueError('只能在节点地图调整负荷干员')
    raw = body.get('troopCarry')
    if not isinstance(raw, list) or any(not isinstance(inst, str) for inst in raw):
        raise ValueError('干员背负列表格式无效')
    slot_cap = int(((config or {}).get('fragment', {}).get('moduleConsts') or {}).get('charWeightSlot') or 3)
    if len(set(raw)) != len(raw) or len(raw) > slot_cap:
        raise ValueError('负荷干员重复或超出槽位')
    sync_troop_weights(current, config, private)
    weights = frag.get('troopWeights') or {}
    old_bonus = sum(int(weights.get(str(x), 0)) for x in (frag.get('troopCarry') or []))
    parsed = []
    for item in raw:
        key = str(item)
        if key not in weights or not key.isdecimal() or str(int(key)) != key:
            raise ValueError('指定的背负干员不在队伍中')
        parsed.append(int(key))
    new_bonus = sum(int(weights[str(x)]) for x in parsed)
    frag['troopCarry'] = parsed
    _apply_carry_delta(frag, config, new_bonus - old_bonus)
    _recompute_total_weight(current, config)
    return {}


def check_weight_on_move(current, config=None):
    """Apply Sarkaz LIMIT (-1 HP min 1) / OVERWEIGHT (block) on node movement."""
    if current.get('game', {}).get('theme') != 'rogue_4':
        return
    frag = (current.get('module') or {}).get('fragment')
    if not isinstance(frag, dict):
        return
    if config:
        _recompute_total_weight(current, config)
    total = int(frag.get('totalWeight') or 0)
    limit = int(frag.get('limitWeight') or 5)
    over = int(frag.get('overWeight') or (limit + 5))
    if total > over:
        raise ValueError('思绪负荷严重超载，请先丢弃、背负或使用思绪')
    if total > limit:
        hp = current['player']['property']['hp']
        if hp.get('current', 1) > 1:
            hp['current'] -= 1


def consume_fragment(current, entry):
    if entry.get('used'):
        raise ValueError('思绪已消耗')
    entry['used'] = True
    if entry['id'] == 'rogue_4_fragment_D_09':
        current['player']['property']['gold'] += 3


def use_inspiration(current, config, body):
    if current.get('game', {}).get('theme') != 'rogue_4':
        raise ValueError('使用灵感仅适用于萨卡兹主题')
    frag = _frag_mod(current)
    if frag.get('currInspiration') is not None:
        raise ValueError('已有待生效的灵感，请先完成战斗')
    idx = body.get('fragmentIndex')
    entry = frag['fragments'].get(idx) if isinstance(idx, str) else None
    if not isinstance(entry, dict) or entry.get('used'):
        raise ValueError('指定的灵感不存在或已消耗')
    fdef = (config.get('fragment', {}).get('fragmentData') or {}).get(entry.get('id')) or {}
    if (fdef.get('type') != 'INSPIRATION' or
            config['fragment']['fragmentBuffData'].get(entry['id'], {}).get('maskType') != 'BATTLES'):
        raise ValueError('只有灵感类思绪可以直接使用')
    entry['used'] = True
    frag['currInspiration'] = {'instId': idx, 'id': entry['id']}
    _recompute_total_weight(current, config)
    return {}


def enter_wishes(current, config, rng, now):
    from .rogueending45 import grant_fragment
    definitions = config['fragment']['fragmentData']
    ranks = sorted({row['value'] for row in definitions.values() if row['type'] == 'WISH'})
    for entry in list(_frag_mod(current)['fragments'].values()):
        item = entry['id']
        if entry.get('used'):
            if item == 'rogue_4_fragment_D_07':
                entry['used'] = False
            continue
        if item in ('rogue_4_fragment_D_03', 'rogue_4_fragment_D_05'):
            entry['value'] = min(ranks[-1], entry['value'] + (1 if item.endswith('_03') else 2))
        elif item == 'rogue_4_fragment_D_04':
            entry['value'] = rng.choice(ranks)
        elif item == 'rogue_4_fragment_D_06':
            entry['_floorLoss'] = entry.get('_floorLoss', 0) + 1
        elif item == 'rogue_4_fragment_D_08':
            grant_fragment(current, config, item, now)
    _recompute_total_weight(current, config)


def vertical_cost(current, detail):
    game = current['game']
    cost = 1 + int(game.get('mode') == 'NORMAL' and game.get('modeGrade', 0) >= 16)
    current['map']['verticalCostDelta'] = cost - detail['gameConst']['unlockRouteItemCount']
    return cost


def spend_ideas(current, config, cost):
    if type(cost) is not int or cost < 0:
        raise ValueError('构想消耗数量无效')
    frag = _frag_mod(current)
    defs = config['fragment']['fragmentData']
    ideas = [item for _, item in sorted(frag['fragments'].items())
             if not item.get('used') and defs.get(item.get('id'), {}).get('type') == 'IDEA']
    if len(ideas) < cost:
        raise ValueError('构想不足，无法开通通路或升级节点')
    for item in ideas[:cost]:
        item['used'] = True
    _recompute_total_weight(current, config)


def sync_rest_edges(current, nodes):
    upgrades = (current['module'].get('nodeUpgrade') or {}).get('nodeTypeInfoMap') or {}
    if 'node_update_5' not in (upgrades.get('REST') or {}).get('upgradeList', []):
        return
    positions = {(node['pos']['x'], node['pos']['y']): node for node in nodes.values()}
    for (column, row), node in positions.items():
        for adjacent in (row - 1, row + 1):
            neighbor = positions.get((column, adjacent))
            if not neighbor:
                continue
            if 16 in (node['type'], neighbor['type']):
                node['next'] = [edge for edge in node['next']
                                if (edge['x'], edge['y']) != (column, adjacent)]
                node['next'].append(dict(neighbor['pos']))


def upgrade_node(current, config, body, *, rng=None):
    if current.get('game', {}).get('theme') != 'rogue_4':
        raise ValueError('节点升级仅适用于萨卡兹主题')
    raw_type = body.get('nodeType')
    key = _NODE_UPGRADE_KEYS.get(raw_type) if type(raw_type) in (int, str) else None
    if not key:
        raise ValueError('不支持升级该节点类型')
    nu_cfg = (config.get('nodeUpgrade') or {}).get('nodeUpgradeDataMap') or {}
    spec = nu_cfg.get(key)
    if not isinstance(spec, dict):
        raise ValueError('缺少节点升级定义')
    nu_mod = (current.get('module') or {}).get('nodeUpgrade')
    if not isinstance(nu_mod, dict):
        raise ValueError('当前探索缺少节点升级模块')
    info = nu_mod.setdefault('nodeTypeInfoMap', {}).setdefault(key, {'tempUpgrade': None, 'upgradeList': []})
    upg_list = info.setdefault('upgradeList', [])
    perm_items = spec.get('permItemList') or []
    temp_items = spec.get('tempItemList') or []

    if len(upg_list) < len(perm_items):
        target = perm_items[len(upg_list)]
        is_temp = False
    elif not info.get('tempUpgrade') and temp_items:
        target = (rng or random.SystemRandom()).choice(temp_items)
        is_temp = True
    else:
        raise ValueError('该类型节点已达当前升级上限')

    cost = max(1, int(target.get('costItemCount') or 1))
    spend_ideas(current, config, cost)
    if is_temp:
        info['tempUpgrade'] = target['upgradeId']
    else:
        upg_list.append(target['upgradeId'])
        if target['upgradeId'] == 'node_update_5':
            zone = str(current['player']['cursor']['zone'])
            sync_rest_edges(current, current['map']['zones'][zone]['nodes'])
    return {}


def open_alchemy_node(current, config=None, *, rng=None, now=0):
    if current.get('game', {}).get('theme') != 'rogue_4':
        return False
    upgrades = current['module']['nodeUpgrade']['nodeTypeInfoMap']['ALCHEMY']
    kind = {'temp_update_7': 'WISH', 'temp_update_8': 'INSPIRATION', 'temp_update_9': 'IDEA'}.get(upgrades.get('tempUpgrade'))
    if kind:
        from .rogueending45 import _config, grant_fragment
        config = _config(current, config)
        candidates = sorted(key for key, row in config['fragment']['fragmentData'].items() if row['type'] == kind)
        grant_fragment(current, config, (rng or random.SystemRandom()).choice(candidates), now)
    frag = _frag_mod(current)
    unused = [v for v in (frag.get('fragments') or {}).values() if isinstance(v, dict) and not v.get('used')]
    current['player']['pending'].insert(0, {
        'type': 'ALCHEMY',
        'content': {'alchemy': {'canAlchemy': len(unused) >= 2}}
    })
    current['player']['state'] = 'PENDING'
    return True


def start_alchemy(current, detail, config, private, body, *, now=0, rng=None):
    if current.get('game', {}).get('theme') != 'rogue_4':
        raise ValueError('思绪解读仅适用于萨卡兹主题')
    queue = current['player']['pending']
    if not queue or queue[0].get('type') != 'ALCHEMY':
        raise ValueError('当前没有打开思绪解读界面')
    leave = body.get('leave', False)
    if type(leave) not in (bool, int) or leave not in (0, 1):
        raise ValueError('解读离开标记无效')
    if leave:
        queue.pop(0)
        return 'advance'
    indices = body.get('fragmentIndex')
    fields = config['fragment']['moduleConsts']['maxAlchemyField']
    if (not isinstance(indices, list) or len(indices) != fields
            or any(not isinstance(index, str) for index in indices) or len(set(indices)) != fields):
        raise ValueError('思绪解读需要选择两份不同的思绪')
    frag = _frag_mod(current)
    selected = [frag['fragments'].get(idx) for idx in indices]
    if any(not isinstance(row, dict) or row.get('used') for row in selected):
        raise ValueError('所选思绪不存在或已消耗')
    generator = rng or random.SystemRandom()
    frag_cfg = config.get('fragment') or {}
    defs = frag_cfg.get('fragmentData') or {}
    id1, id2 = selected[0]['id'], selected[1]['id']
    if id1 not in defs or id2 not in defs:
        raise ValueError('思绪缺少当前版本解读定义')
    pair = sorted((id1, id2))
    # 1) Check deterministic alchemyFormulaData first.
    formula = None
    for row in (frag_cfg.get('alchemyFormulaData') or {}).values():
        req = sorted(row.get('fragmentIds') or ())
        if len(req) == 2 and req == pair:
            formula = row
            break

    items = []
    is_ssr = False
    is_fail = False
    if formula and formula.get('rewardId'):
        items = [{'id': formula['rewardId'], 'count': int(formula.get('rewardCount') or 1)}]
    else:
        d1, d2 = defs.get(id1) or {}, defs.get(id2) or {}
        sq_sum = sum(int(row['value']) ** 2 for row in selected)
        types = sorted((d1.get('type', 'IDEA'), d2.get('type', 'IDEA')))
        recipes = [r for r in (frag_cfg.get('alchemyData') or {}).values()
                   if sorted(r.get('fragmentTypeList') or ()) == types
                   and sq_sum >= int(r.get('fragmentSquareSum', 0))]
        recipes.sort(key=lambda r: int(r.get('fragmentSquareSum', 0)), reverse=True)
        if not recipes:
            raise ValueError('思绪组合缺少解读规则')
        recipe = recipes[0]
        bands = {entry['id'] for entry in current['inventory']['relic'].values() if not entry.get('used')}
        if bands.intersection(recipe.get('overrideConditionBandIds') or ()):
            recipe = frag_cfg['alchemyData'][recipe['overrideRecipeId']]
        dis = ((current.get('module') or {}).get('disaster') or {}).get('curDisasterId') or ''
        fail_prob = 0.25 if dis.startswith('rogue_4_disaster_7_') else 0.0
        if fail_prob and generator.random() < fail_prob:
            is_fail = True
            items = [{'id': 'rogue_4_fragment_D_15', 'count': 1}]
        else:
            from .roguerewards import relic_pool, unlocked_relic_ids
            pool = relic_pool(current, detail, unlocked_ids=unlocked_relic_ids(private))
            relics = [item for item in pool if detail['items'][item]['rarity'] == recipe['poolRarity']]
            weights = [recipe['relicProp'] if relics else 0, recipe['shieldProp'], recipe['populationProp']]
            if not any(weights):
                raise ValueError('解读奖励池已空，未消耗思绪')
            reward = generator.choices(('RELIC', 'SHIELD', 'POPULATION'), weights=weights, k=1)[0]
            quantity = {'NORMAL': 1, 'RARE': 2, 'SUPER_RARE': 3}[recipe['poolRarity']]
            is_ssr = recipe['poolRarity'] == 'SUPER_RARE' and reward == 'RELIC' and len(relics) >= 2
            if reward == 'RELIC':
                items = [{'id': rid, 'count': 1} for rid in generator.sample(relics, 2 if is_ssr else 1)]
            elif reward == 'SHIELD':
                items = [{'id': 'rogue_4_shield', 'count': quantity}]
            else:
                items = [{'id': 'rogue_4_population', 'count': quantity}]

    for row in selected:
        consume_fragment(current, row)
    from .roguereliceffects import gift
    gift(current, detail, 'alchemy_extra_reward', config)
    _recompute_total_weight(current, config)
    queue.insert(0, {
        'type': 'ALCHEMY_REWARD',
        'content': {'alchemyReward': {'items': items, 'isSSR': is_ssr, 'isFail': is_fail}}
    })
    current['player']['state'] = 'PENDING'
    return 'stay'


def claim_alchemy_reward(current, detail, config, private, body, *, now=0, rng=None):
    if current.get('game', {}).get('theme') != 'rogue_4':
        raise ValueError('领取解读奖励仅适用于萨卡兹主题')
    queue = current['player']['pending']
    if not queue or queue[0].get('type') != 'ALCHEMY_REWARD':
        raise ValueError('当前没有可领取的解读奖励')
    reward_block = queue[0].get('content', {}).get('alchemyReward') or {}
    items = reward_block.get('items') or []
    idx = body.get('index')
    if type(idx) is not int or not 0 <= idx < len(items):
        raise ValueError('解读奖励选项索引无效')
    chosen = items[idx]
    item_id, count = chosen['id'], int(chosen.get('count') or 1)
    kind = (detail.get('items') or {}).get(item_id, {}).get('type')
    if item_id in (detail.get('relics') or {}):
        from .rogueengine import add_relic
        from .roguerewards import unlocked_relic_ids
        add_relic(current, detail, item_id, now, module_config=config, rng=rng,
                  unlocked_ids=unlocked_relic_ids(private))
    elif kind == 'FRAGMENT':
        from .rogueending45 import grant_fragment
        for _ in range(count):
            grant_fragment(current, config, item_id, now)
        _recompute_total_weight(current, config)
    elif kind == 'GOLD':
        current['player']['property']['gold'] += count
    elif kind == 'SHIELD':
        current['player']['property']['shield'] += count
    elif kind == 'POPULATION':
        current['player']['property']['population']['max'] += count
    elif kind == 'HP':
        hp = current['player']['property']['hp']
        hp['current'] = min(hp['max'], hp['current'] + count) if hp.get('max', 0) > 0 else hp['current'] + count
    else:
        raise ValueError('解读奖励类型未接入，未领取')
    queue.pop(0)
    _recompute_total_weight(current, config)
    current['player']['state'] = 'PENDING' if queue else 'WAIT_MOVE'
    return {}


# ---------------------------------------------------------------------------
# Disaster (时代系统)
# ---------------------------------------------------------------------------

def activate_disaster_on_zone(current, config, zone, *, rng=None, detail=None):
    if current.get('game', {}).get('theme') != 'rogue_4' or current['game'].get('mode') != 'NORMAL':
        return None
    dis_mod = (current.get('module') or {}).get('disaster')
    if not isinstance(dis_mod, dict) or dis_mod.get('curDisasterId'):
        return None
    grade = int(current['game'].get('modeGrade') or 0)
    tier = 'c' if grade >= 12 else 'b' if grade >= 6 else 'a'
    data = ((config or {}).get('disaster') or {}).get('disasterData') or {}
    candidates = sorted(k for k in data if k.endswith(f'_{tier}'))
    if not candidates:
        candidates = sorted(data.keys())
    if not candidates:
        return None
    picked = (rng or random.SystemRandom()).choice(candidates)
    dis_mod['curDisasterId'] = picked
    from .roguereliceffects import effects
    dis_mod['disperseStep'] = 4 + sum(int(data['step']) for data in effects(current, detail or {}, 'extend_disaster'))
    _recompute_total_weight(current, config)
    return picked


def clear_disaster(current, config):
    current['module']['disaster'].update(curDisasterId=None, disperseStep=0)
    _recompute_total_weight(current, config)


def on_node_complete(current, config, node_type, *, detail=None, rng=None):
    if current.get('game', {}).get('theme') != 'rogue_4':
        return
    dis_mod = (current.get('module') or {}).get('disaster')
    if not isinstance(dis_mod, dict):
        return
    if not dis_mod.get('curDisasterId'):
        from .roguereliceffects import effects
        zone = current['player']['cursor']['zone']
        if not 1 <= zone <= 6 or current['game'].get('mode') != 'NORMAL':
            return
        rate = (0, 0, .1, .15, .2, .2, .2)[zone] if current['game']['modeGrade'] >= 2 else 0
        for data in effects(current, detail or {}, 'disaster_rate_up'):
            rate += float(data['rate'].split(',')[zone])
        generator = rng or random.SystemRandom()
        if rate and generator.random() < rate:
            activate_disaster_on_zone(current, config, zone, rng=generator, detail=detail)
        return
    steps = int(dis_mod.get('disperseStep') or 0) - 1
    if steps <= 0:
        clear_disaster(current, config)
    else:
        dis_mod['disperseStep'] = steps


def shop_price(current, price):
    if current.get('game', {}).get('theme') != 'rogue_4' or price <= 0:
        return price
    dis = ((current.get('module') or {}).get('disaster') or {}).get('curDisasterId') or ''
    if dis.startswith('rogue_4_disaster_4_'):
        mult = 1.5 if dis.endswith('_c') else 1.35 if dis.endswith('_b') else 1.2
        return math.ceil(price * mult)
    return price


def battle_buffs(current):
    if current.get('game', {}).get('theme') != 'rogue_4':
        return []
    result = []
    inspiration = active_inspiration(current)
    if inspiration == 'F_01':
        result.append(_buff('global_buff_normal', key='damage_block[stack]'))
    elif inspiration in ('F_02', 'F_19'):
        result.append(_buff('char_attribute_add', attack_speed=35 if inspiration == 'F_02' else 15))
    elif inspiration == 'F_03':
        result.append(_buff('global_buff_normal', key='rogue_2_camouflage', **{'selector.buildable': 'ranged'}))
    elif inspiration == 'F_04':
        result.append(_buff('global_buff_normal', key='rogue_3_atk_speed_boost[when_take_dmg]',
                            attack_speed=50, duration=5, **{'selector.buildable': 'melee',
                            'selector.profession': 'warrior|sniper|tank|medic|support|caster|special|pioneer'}))
    elif inspiration in ('F_05', 'F_07'):
        result.append(_buff('char_attribute_add', base_force_level=2 if inspiration == 'F_05' else 1))
    elif inspiration == 'F_09':
        result.append(_buff('level_char_limit_add', value=1))
    elif inspiration in ('F_10', 'F_11', 'F_12', 'F_13', 'F_14', 'F_20'):
        attributes = {'F_10': {'max_hp': .15}, 'F_11': {'max_hp': .30},
                      'F_12': {'atk': .10}, 'F_13': {'atk': .20},
                      'F_14': {'atk': .30, 'max_hp': .50}, 'F_20': {'respawn_time': -.20}}
        result.append(_buff('char_attribute_mul', **attributes[inspiration]))
    elif inspiration in ('F_21', 'F_22'):
        result.append(_buff('char_attribute_add', cost=-2 if inspiration == 'F_21' else -3))
    elif inspiration in ('F_23', 'F_24'):
        result.append(_buff('global_buff_normal', key='character_trigger_heal_limit_time', duration=20,
                            hp_ratio=.02 if inspiration == 'F_23' else .05))
    elif inspiration == 'F_25':
        result.append(_buff('char_attribute_mul', max_hp=-.5,
                            **{'selector.profession': 'trap', 'selector.char': 'trap_760_skztzs'}))
    # Active disaster battle modifiers
    dis = ((current.get('module') or {}).get('disaster') or {}).get('curDisasterId') or ''
    if dis.startswith('rogue_4_disaster_2_'):
        val = 0.5 if dis.endswith('_c') else 0.35 if dis.endswith('_b') else 0.2
        result.append(_buff('enemy_attribute_mul', atk=val, **{'selector.tag': 'sarkaz'}))
    elif dis.startswith('rogue_4_disaster_4_'):
        result.append(_buff('char_attribute_add', cost={'a': 2, 'b': 3, 'c': 5}[dis[-1]]))
    elif dis.startswith('rogue_4_disaster_5_'):
        val = 0.5 if dis.endswith('_c') else 0.3 if dis.endswith('_b') else 0.2
        result.append(_buff('enemy_attribute_mul', max_hp=val))
    elif dis.startswith('rogue_4_disaster_6_'):
        val = -3 if dis.endswith('_c') else -2 if dis.endswith('_b') else -1
        result.append(_buff('level_char_limit_add', value=val))
    elif dis.startswith('rogue_4_disaster_8_'):
        val = 0.5 if dis.endswith('_c') else 0.3 if dis.endswith('_b') else 0.2
        result.append(_buff('char_attribute_mul', max_hp=val))
    return result


def apply_duel_inspiration(current, battle, slots, previous, rng):
    if active_inspiration(current) != 'F_26':
        return
    roster = current['troop']['chars']
    candidates = sorted({roster[str(slot['charInstId'])]['charId'] for slot in slots if slot is not None})
    chosen = (previous or {}).get('inspirationTargets')
    if chosen is None:
        chosen = (rng or random.SystemRandom()).sample(candidates, min(3, len(candidates)))
    battle['inspirationTargets'] = chosen
    selector = {'selector.char': '|'.join(chosen)}
    buffs = current['player']['pending'][0]['content']['battle']['unKeepBuff']
    buffs.append(_buff('char_attribute_add', attack_speed=100, magic_resistance=25, **selector))
    buffs.append(_buff('char_attribute_mul', **{'def': .5, **selector}))


def active_inspiration(current):
    active = ((current.get('module') or {}).get('fragment') or {}).get('currInspiration') or {}
    return active.get('id', '').removeprefix('rogue_4_fragment_')


def on_battle_finish(current, detail=None, config=None):
    if current.get('game', {}).get('theme') != 'rogue_4':
        return
    frag = (current.get('module') or {}).get('fragment')
    if isinstance(frag, dict) and frag.get('currInspiration') is not None:
        frag['currInspiration'] = None
    if detail and config:
        from .roguereliceffects import advance
        def consume(data):
            for entry in frag['fragments'].values():
                definition = config['fragment']['fragmentData'].get(entry['id'], {})
                if not entry.get('used') and definition.get('type') == 'INSPIRATION':
                    consume_fragment(current, entry)
                    return 1
            return 0
        advance(current, detail, 'layer_battle_cost_inspiration', consume)
        _recompute_total_weight(current, config)
