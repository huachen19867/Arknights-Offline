"""Pure, table-backed water/Sami scalar calculations; callers own commits.

No account IO, migration or retroactive correction. Region-entry values belong
only to a newly entered region; battle values only to one accepted victory.
"""
from copy import deepcopy


def _board(buff):
    return {row['key']: row.get('valueStr') if row.get('valueStr') is not None else row.get('value')
            for row in buff.get('blackboard') or []}


def _held_buffs(current, detail):
    for owned in (current.get('inventory', {}).get('relic') or {}).values():
        if not isinstance(owned, dict) or owned.get('used'):
            continue
        for buff in (detail.get('relics', {}).get(owned.get('id')) or {}).get('buffs') or []:
            yield buff


def _maximum(config, module, key):
    value = (((config or {}).get(module) or {}).get('moduleConsts') or {}).get(key)
    if type(value) is not int or value < 0:
        raise ValueError('数值效果缺少当前主题明确上限: ' + module + '.' + key)
    return value


def _san_maximum(config):
    values = [row.get('sanMax') for row in ((config or {}).get('sanCheck') or {}).get('sanRanges') or []]
    values = [value for value in values if type(value) is int]
    if not values:
        raise ValueError('水月灯火效果缺少当前主题上限')
    return max(values)


def initial_module_values(current, detail, config):
    """Only new-run base module values, before squad acquisition effects."""
    game = current.get('game') or {}
    if game.get('theme') != 'rogue_2':
        return {}
    result = {}
    if game.get('mode') == 'NORMAL':
        grade = game.get('modeGrade', 0)
        if type(grade) is not int:
            raise ValueError('水月初始灯火缺少有效难度')
        result['sanity'] = max(0, _san_maximum(config) - 15 * (grade >= 6) - 15 * (grade >= 10))
    predefines = ((config or {}).get('dice') or {}).get('dicePredefines') or []
    matching = [row for row in predefines if row.get('modeId') == game.get('mode')
                and row.get('modeGrade') == game.get('modeGrade', 0)
                and row.get('predefinedId') == game.get('predefined')]
    if len(matching) == 1 and type(matching[0].get('initialDiceCount')) is int:
        result['diceCount'] = matching[0]['initialDiceCount']
    return result


def initial_relic_ids(current, detail):
    """N16's explicit starting item, not an invented generic difficulty relic."""
    game = current.get('game') or {}
    if (game.get('theme') == 'rogue_2' and game.get('mode') == 'NORMAL'
            and game.get('modeGrade', 0) >= 16):
        item_id = 'rogue_2_relic_fight_159'
        if item_id not in detail.get('relics', {}):
            raise ValueError('波涛迭起16缺少养育者基因种定义')
        return [item_id]
    return []


def difficulty_buffs(current, detail):
    """Additional N16/N18 battle effects beyond the pinned N0–15 snapshot.

    Source: OpenBachelors commit 4101e6 / rlv2_data blob 50353ac, independently
    matching current difficulty descriptions. Pill drops are settled separately.
    """
    game = current.get('game') or {}
    if game.get('theme') != 'rogue_2' or game.get('mode') != 'NORMAL':
        return []
    grade = game.get('modeGrade', 0)
    if not any(row.get('modeDifficulty') == 'NORMAL' and row.get('grade') == grade
               for row in detail.get('difficulties') or []):
        return []
    result = []
    if grade >= 16 or has_gene_seed(current):
        result.append({'key': 'misc_add_env_system', 'blackboard': [
            {'key': 'key', 'valueStr': 'env_027_rogue2enroll3'},
            {'key': 'buff_key', 'valueStr': 'rogue_2_enroll_3_ascension[core]'},
            {'key': 'damage_resistance', 'value': 0.35},
            {'key': 'def_penetrate', 'value': 0.35},
            {'key': 'magic_resist_penetrate', 'value': 0.35}]})
    if grade >= 18:
        result.append({'key': 'global_buff_normal', 'blackboard': [
            {'key': 'key', 'valueStr': 'rogue_2_enroll_3_difficulty_18'},
            {'key': 'duration', 'value': 20}, {'key': 'atk', 'value': 0.3},
            {'key': 'damage_resistance', 'value': 0.5}]})
    return result


def has_gene_seed(current):
    return any(item.get('id') == 'rogue_2_relic_fight_159' and not item.get('used')
               for item in (current.get('inventory', {}).get('relic') or {}).values())


def gene_drops(current, detail, zone, node_type, rng):
    if not has_gene_seed(current):
        return
    node = {1: 'BATTLE_NORMAL', 2: 'BATTLE_ELITE', 4: 'BATTLE_BOSS'}.get(node_type)
    feature = detail['relics'].get(f'rogue_2_feature_pill_{zone}') or {}
    for buff in feature.get('buffs') or ():
        fields = _board(buff)
        if (buff['key'] == 'battle_extra_drop' and node in fields['node'].split(',')
                and fields['rate'] > 0 and rng.random() < fields['rate']):
            yield fields['id'], int(fields['count'])


def dice_after_gain(current, relic_def, config):
    """Apply exact set_dice / upgrade_dice without resetting roll inventory."""
    if current.get('game', {}).get('theme') != 'rogue_2':
        return None
    relevant = [buff for buff in relic_def.get('buffs') or []
                if buff.get('key') in ('set_dice', 'upgrade_dice')]
    if not relevant:
        return None
    dice = deepcopy((current.get('module') or {}).get('dice'))
    definitions = ((config or {}).get('dice') or {}).get('dice') or {}
    if not isinstance(dice, dict) or type(dice.get('count')) is not int:
        raise ValueError('掷骰效果缺少有效骰子库存')
    for buff in relevant:
        if buff['key'] == 'set_dice':
            target = _board(buff).get('id')
            if target not in definitions:
                raise ValueError('分队骰子缺少当前主题定义')
            dice['id'] = target
        else:
            source = definitions.get(dice.get('id'))
            if not isinstance(source, dict):
                raise ValueError('当前骰子没有可核对的升级定义')
            if source.get('isUpgradeDice'):
                target = source.get('upgradeDiceId')
                if target not in definitions:
                    raise ValueError('骰子升级目标不存在')
                dice['id'] = target
    return dice


def restored_dice(current, detail, config):
    """Recover only a missing legacy dice id from unambiguous owned effects.

    All pinned set_dice effects are starting squads. Their unique base and a
    held upgrade_dice determine the current die without replaying any rewards
    or rolls. Existing valid ids and every inventory counter stay untouched.
    Ambiguous/missing evidence is rejected rather than choosing a default die.
    """
    if current.get('game', {}).get('theme') != 'rogue_2':
        return None
    dice = (current.get('module') or {}).get('dice')
    if not isinstance(dice, dict) or type(dice.get('count')) is not int:
        raise ValueError('旧存档缺少有效骰子库存，未推断骰子')
    definitions = ((config or {}).get('dice') or {}).get('dice') or {}
    if dice.get('id'):
        if dice['id'] not in definitions:
            raise ValueError('旧存档骰子不在当前主题定义中，未覆盖原值')
        return None
    buffs = list(_held_buffs(current, detail))
    bases = {_board(buff).get('id') for buff in buffs if buff.get('key') == 'set_dice'}
    if len(bases) != 1 or not bases.issubset(definitions):
        raise ValueError('旧存档缺少唯一分队骰子来源，未推断骰子')
    result = deepcopy(dice)
    result['id'] = bases.pop()
    if any(buff.get('key') == 'upgrade_dice' for buff in buffs):
        source = definitions[result['id']]
        target = source.get('upgradeDiceId') if source.get('isUpgradeDice') else result['id']
        if target not in definitions:
            raise ValueError('旧存档骰子升级目标不存在，未推断骰子')
        result['id'] = target
    return result


def zone_scalar_values(current, detail, config, zone):
    """One new main-region entry, using its native zone id, not visit depth.

    The caller excludes hidden areas and owns one-time entry bookkeeping.
    zone_7 is an alternate/extra final main region and receives unrestricted
    entry rewards; an explicit zone_6 effect must not leak into zone_7.
    """
    theme = current.get('game', {}).get('theme')
    if theme not in ('rogue_2', 'rogue_3') or type(zone) is not int or zone < 1:
        return {}
    result = {}
    amounts = {}
    for buff in _held_buffs(current, detail):
        if buff.get('key') != 'zone_into_reward':
            continue
        values = _board(buff)
        if values.get('zone') not in (None, '', f'zone_{zone}'):
            continue
        item_id, amount = values.get('id'), values.get('count')
        if type(amount) not in (int, float) or not float(amount).is_integer():
            continue
        amounts[item_id] = amounts.get(item_id, 0) + int(amount)
    if theme == 'rogue_2':
        delta = amounts.get('rogue_2_dice', 0)
        if delta:
            count = current['module']['dice']['count']
            result['diceCount'] = max(0, count + delta)
    else:
        delta = amounts.get('rogue_3_vision', 0)
        game = current['game']
        if game.get('mode') == 'NORMAL' and game.get('modeGrade', 0) >= 12 and zone in (1, 3, 5):
            delta -= 1
        if delta:
            vision = current['module']['vision']
            maximum = _maximum(config, 'vision', 'maxVision')
            # Amber Scars explicitly allows overflow; retain an existing
            # overflow instead of silently deleting it at region transition.
            from .roguereliceffects import overflow
            allow_overflow = overflow(current, detail)
            value = max(0, vision['value'] + delta)
            if not allow_overflow:
                value = min(maximum, value)
            result.update(visionValue=value, visionIsMax=value >= maximum)
    return result


def battle_scalar_values(current, detail, config, hp_damage):
    """Accepted victory's HP/lamp, using HP damage after shield absorption.

    Lamp's low-health test reads battle-end HP before command-squad healing.
    The table's HP item is actual target HP, never the separate SHIELD item.
    """
    theme = current.get('game', {}).get('theme')
    if theme not in ('rogue_2', 'rogue_3'):
        return {}
    if type(hp_damage) is not int or hp_damage < 0:
        raise ValueError('战后数值需要实际目标生命损失')
    hp = current['player']['property']['hp']
    perfect = hp_damage == 0
    amounts = {}
    hp_value = hp['current']
    for buff in _held_buffs(current, detail):
        key = buff.get('key')
        if key != 'battle_extra_reward' and not (key == 'gain_on_perfect' and perfect):
            continue
        values = _board(buff)
        amount = values.get('count')
        if type(amount) in (int, float) and float(amount).is_integer():
            item_id = values.get('id')
            amounts[item_id] = amounts.get(item_id, 0) + int(amount)
            if item_id == theme + '_hp':
                hp_value = max(1, min(hp['max'], hp_value + int(amount)))
    result = {}
    heal = amounts.get(theme + '_hp', 0)
    if heal or hp_value != hp['current']:
        result['hpCurrent'] = hp_value
    prop = current['player']['property']
    gold = amounts.get(theme + '_gold', 0)
    hope = amounts.get(theme + '_population', 0)
    if gold:
        result['gold'] = max(0, prop['gold'] + gold)
    if hope:
        result['populationMax'] = max(prop['population']['cost'], prop['population']['max'] + hope)
    if theme == 'rogue_2':
        sanity = current['module']['san']['sanity']
        delta = (-5 if hp_damage else 0) + (-5 if hp['current'] * 2 < hp['max'] else 0)
        delta += amounts.get('rogue_2_san', 0)
        result['sanity'] = max(0, min(_san_maximum(config), sanity + delta))
        dice = amounts.get('rogue_2_dice', 0)
        if dice:
            result['diceCount'] = max(0, current['module']['dice']['count'] + dice)
    return result


def sami_chaos_battle_delta(current, detail, hp_damage):
    """Exact scalar delta, separate from the unfinished full paradigm engine."""
    if current.get('game', {}).get('theme') != 'rogue_3':
        return 0
    perfect = hp_damage == 0
    game = current['game']
    delta = 0 if perfect else 1 + int(game.get('mode') == 'NORMAL' and game.get('modeGrade', 0) >= 3)
    for buff in _held_buffs(current, detail):
        key = buff.get('key')
        if not ((key == 'cost_on_imperfect' and not perfect) or (key == 'gain_on_perfect' and perfect)):
            continue
        values = _board(buff)
        amount = values.get('count')
        if values.get('id') == 'rogue_3_chaos_purify' and type(amount) in (int, float):
            delta += int(amount) * (-1 if perfect else 1)
    return delta
