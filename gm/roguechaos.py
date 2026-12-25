"""Sami collapse state and native consumers, with no account or service IO.

Thresholds and links come from the topic table. At N1+ from 12 collapse,
each eligible upgrade gets one additional draw entry (offline weighting;
the official odds are unpublished).
Native battle keys were checked against the current local bundles/metadata;
see docs/recon/萨米完整坍缩实现与原生契约-20261026.md.
"""
from __future__ import annotations

import math
import random


PREFIX = 'rogue_3_chaos_'
PURIFY = 'rogue_3_chaos_purify'
PROFESSIONS = 'warrior|sniper|tank|medic|support|caster|special|pioneer'


def _is_sami(current):
    return current.get('game', {}).get('theme') == 'rogue_3'


def _chaos(current):
    return (current.get('module') or {}).get('chaos') or {}


def _grade(current):
    game = current.get('game') or {}
    return game.get('modeGrade', 0) if game.get('mode') == 'NORMAL' else 0


def rank(current, family):
    """0 absent, 1 basic, 2 intensified; old duplicate roots never stack."""
    if not _is_sami(current):
        return 0
    active = _chaos(current).get('chaosList') or []
    root = PREFIX + str(family)
    return 2 if root + '_a' in active else int(root in active)


def _board(buff):
    return {row['key']: row.get('valueStr') if row.get('valueStr') is not None
            else row.get('value') for row in buff.get('blackboard') or []}


def _held_buffs(current, detail):
    for owned in (current.get('inventory', {}).get('relic') or {}).values():
        if isinstance(owned, dict) and not owned.get('used'):
            yield from (detail.get('relics', {}).get(owned.get('id')) or {}).get('buffs') or []


def _definitions(config):
    cfg = (config or {}).get('chaos') or {}
    if not cfg.get('chaosDatas') or not cfg.get('levelInfoDict'):
        raise ValueError('萨米坍缩缺少本主题等级和范式定义')
    return cfg


def _choices(active, cfg, *, deepen=False):
    definitions = cfg['chaosDatas']
    occupied = {definitions[key].get('prevChaosId') or key
                for key in active if key in definitions}
    choices = []
    for key in active:
        target = definitions.get(key, {}).get('nextChaosId')
        if target in definitions:
            choices.append((key, target))
            if deepen:
                choices.append((key, target))
    if len(active) < cfg['moduleConsts']['maxChaosSlot']:
        choices.extend((None, key) for key, row in definitions.items()
                       if not row.get('prevChaosId') and key not in occupied)
    return choices


def _normalized_active(active, definitions):
    # Repair duplicate representations of one known family only. An unknown
    # historical entry remains untouched and cannot be drawn or downgraded.
    result = []
    for key in active:
        row = definitions.get(key)
        if row:
            root = row.get('prevChaosId') or key
            peers = [value for value in result if value in definitions
                     and (definitions[value].get('prevChaosId') or value) == root]
            if peers:
                if row.get('prevChaosId'):
                    result[result.index(peers[0])] = key
                continue
        elif key in result:
            continue
        result.append(key)
    return result


def sync_visibility(current):
    if _is_sami(current):
        # Exact JsonProperty name in current metadata attribute data, and
        # Properties.GetHpShowState accepts these two uppercase strings.
        current['player']['property']['hpShowState'] = 'HIDDEN' if rank(current, 9) else 'NORMAL'


def change(current, config, amount, *, rng=None):
    """Apply a signed collapse delta, staging the entire draw before mutation."""
    if not _is_sami(current):
        return 0
    if type(amount) is not int:
        raise ValueError('坍缩变化必须为整数')
    cfg = _definitions(config)
    chaos = _chaos(current)
    old_level, value = chaos.get('level'), chaos.get('value')
    if type(old_level) is not int or type(value) is not int or old_level < 0 or value < 0:
        raise ValueError('萨米坍缩状态无效，保留原状态')
    levels = cfg['levelInfoDict']['rule_1' if _grade(current) == 0 else 'rule_2']
    new_value = max(0, value + amount)
    new_level = max(int(key) for key, row in levels.items()
                    if new_value >= row['chaosLevelBeginNum'])
    definitions = cfg['chaosDatas']
    active = _normalized_active(list(chaos.get('chaosList') or []), definitions)
    changes = []
    generator = rng or random.SystemRandom()
    prediction = chaos.get('predict') or ''
    for level in range(old_level + 1, new_level + 1):
        threshold = levels[str(level)]['chaosLevelBeginNum']
        choices = _choices(active, cfg, deepen=_grade(current) >= 1 and threshold >= 12)
        if not choices:
            # At max four intensified families there is no further effect;
            # preserve legacy lists instead of blocking ordinary exploration.
            break
        predicted = next((pair for pair in choices if pair[1] == prediction), None)
        previous, selected = predicted or generator.choice(choices)
        prediction = ''
        if previous:
            active.remove(previous)
        active.append(selected)
        changes.append(selected)
    for _ in range(max(0, old_level - new_level)):
        candidates = [key for key in active if key in definitions]
        if not candidates:
            break
        selected = generator.choice(candidates)
        active.remove(selected)
        previous = definitions[selected].get('prevChaosId')
        if previous:
            active.append(previous)
        changes.append(selected)
    if prediction and prediction not in {target for _, target in _choices(active, cfg)}:
        # A foresighted upgrade whose basic form faded becomes its basic form.
        predicted_row = definitions.get(prediction, {})
        root = predicted_row.get('prevChaosId')
        prediction = root if root and root in {target for _, target in _choices(active, cfg)} else ''
    if new_level >= cfg['moduleConsts']['maxChaosLevel']:
        prediction = ''
    chaos.update(value=new_value, level=new_level,
                 curMaxValue=levels[str(new_level)]['chaosLevelEndNum'],
                 chaosList=active, predict=prediction,
                 deltaChaos={'dValue': new_value - value, 'preLevel': old_level,
                             'afterLevel': new_level, 'dChaos': changes})
    if new_value > value:
        # The table's cost=99 is a per-cost-event sentinel; its item usage
        # explicitly says +1 gold whenever collapse increases, not per point.
        jewellery = {'rogue_3_relic_legacy_41_' + suffix for suffix in 'abc'}
        extra_gold = sum(1 for owned in (current.get('inventory', {}).get('relic') or {}).values()
                         if isinstance(owned, dict) and owned.get('id') in jewellery
                         and not owned.get('used'))
        if extra_gold:
            current['player']['property']['gold'] += extra_gold
    sync_visibility(current)
    return new_value - value


def predict(current, config, *, rng=None):
    """Freeze one valid next draw at regional foresight; don't reroll on reads."""
    if not _is_sami(current):
        return ''
    cfg = _definitions(config)
    chaos = _chaos(current)
    if not 3 <= chaos.get('level', 0) < cfg['moduleConsts']['maxChaosLevel']:
        return ''
    choices = _choices(chaos.get('chaosList') or [], cfg,
                       deepen=_grade(current) >= 1 and chaos.get('value', 0) >= 12)
    if not choices:
        return ''
    if chaos.get('predict') not in {target for _, target in choices}:
        chaos['predict'] = (rng or random.SystemRandom()).choice(choices)[1]
    return chaos['predict']


def on_zone_enter(current, config, private, zone, *, detail=None, rng=None):
    """Once per newly entered NORMAL main region; caller passes native zone id.

    Existing generated/visited regions establish a no-backfill baseline, so an
    old live run never gains historical collapse merely by loading this module.
    """
    if not _is_sami(current) or type(zone) is not int or zone < 1:
        return 0
    map_zone = (current.get('map', {}).get('zones') or {}).get(str(zone), {})
    if map_zone.get('zoneType') != 'NORMAL':
        return 0
    state = private.setdefault('samiChaos', {})
    entered = state.setdefault('enteredZones', [])
    if zone in entered:
        return 0
    # A caller can seed baseline with the previous cursor before transition.
    # Do not seed from map.zones: some clients generate future maps in advance.
    prior = state.get('baselineZone')
    if type(prior) is int and zone <= prior:
        entered.append(zone)
        return 0
    from .roguearea import growth_depth
    depth = growth_depth(current, private)
    # Native zone_7 (无垠之地) explicitly suppresses the normal entry cost.
    # Its enemy-growth depth still increases; these are separate mechanisms.
    delta = 0 if depth == 1 or zone == 7 else 3 + (depth - 1 if _grade(current) >= 15 else 0)
    if detail:
        for buff in _held_buffs(current, detail):
            if buff.get('key') not in ('zone_into_reward', 'zone_into_cost'):
                continue
            board = _board(buff)
            if board.get('id') != PURIFY or board.get('zone') not in (None, '', f'zone_{zone}'):
                continue
            count = board.get('count')
            if type(count) in (int, float) and float(count).is_integer():
                delta += int(count) * (-1 if buff['key'] == 'zone_into_reward' else 1)
    changed = change(current, config, delta, rng=rng)
    entered.append(zone)
    predict(current, config, rng=rng)
    return changed


def on_battle(current, detail, config, private, hp_damage, battle_key, *, rng=None):
    """One accepted battle result, using real HP damage after shield absorption."""
    if not _is_sami(current):
        return 0
    if type(hp_damage) is not int or hp_damage < 0 or not isinstance(battle_key, str) or not battle_key:
        raise ValueError('坍缩战后结算缺少真实损伤或战斗凭据')
    receipts = private.setdefault('samiChaos', {}).setdefault('battles', [])
    if battle_key in receipts:
        return 0
    from .roguenumeric23 import sami_chaos_battle_delta
    delta = sami_chaos_battle_delta(current, detail, hp_damage)
    result = change(current, config, delta, rng=rng)
    _chaos(current)['lastBattleGain'] = result
    receipts.append(battle_key)
    return result


def on_secret_enter(current, detail, config, private, visit_key, *, rng=None):
    """Real hidden-area entry only; returning to its host is not another entry."""
    if not _is_sami(current):
        return 0
    if not isinstance(visit_key, str) or not visit_key:
        raise ValueError('深埋迷境坍缩奖励缺少本次进入凭据')
    receipts = private.setdefault('samiChaos', {}).setdefault('secretEntries', [])
    if visit_key in receipts:
        return 0
    reduction = 0
    for buff in _held_buffs(current, detail):
        board = _board(buff)
        if buff.get('key') == 'secret_into_reward' and board.get('id') == PURIFY:
            count = board.get('count')
            if type(count) in (int, float) and float(count).is_integer():
                reduction += int(count)
    result = change(current, config, -reduction, rng=rng)
    receipts.append(visit_key)
    return result


def battle_exp_multiplier(current, detail):
    """Table-backed command XP multiplier; caller applies it once before rounding."""
    if not _is_sami(current):
        return 1.0
    amount = 0.0
    for buff in _held_buffs(current, detail):
        if buff.get('key') != 'chaos_player_exp_up':
            continue
        board = _board(buff)
        count, up = board.get('count'), board.get('up')
        if type(count) in (int, float) and count > 0 and type(up) in (int, float):
            amount += (_chaos(current).get('level', 0) // count) * up
    return 1 + amount


def on_vision_drop(current, before, after, detail=None):
    """One actual loss operation triggers 1/2 max-HP loss, floored at one."""
    if after < before and detail is not None:
        from .roguereliceffects import effects, reward
        for data in effects(current, detail, 'extra_gain_on_cost'):
            if data['id1'] == 'rogue_3_vision':
                reward(current, detail, {'id': data['id2'], 'count': data['gain']})
    intensity = rank(current, 8)
    if not intensity or after >= before:
        return 0
    hp = current['player']['property']['hp']
    amount = min(intensity, max(0, hp['max'] - 1))
    hp['max'] -= amount
    hp['current'] = max(1, min(hp['max'], hp['current'] - amount))
    return amount


def event_cost(current, field, amount, *, rng=None):
    """Return a non-combat choice's positive debit, rolling once per resource.

    Caller must validate the returned debit BEFORE charging/rewarding. Do not
    apply to recruitment, shop purchases, region entry, or combat HP damage.
    """
    intensity = rank(current, 1)
    if (not intensity or amount <= 0
            or field not in ('gold', 'hope', 'population', 'chaos', PURIFY)):
        return amount
    return amount + (intensity if (rng or random.SystemRandom()).random() < 0.25 * intensity else 0)


def shop_price(current, price, rarity=None, *, standard_price=None):
    """Collapse merchant surcharge; rare means standard price >=16, not tier."""
    intensity = rank(current, 5)
    if not intensity or price <= 0:
        return price
    standard = price if standard_price is None else standard_price
    multiplier = 1.25 if intensity == 1 else (2 if standard >= 16 else 1.5)
    return math.ceil(price * multiplier)


def _buff(buff_key, **values):
    return {'key': buff_key, 'blackboard': [
        {'key': name, 'value': 0 if isinstance(value, str) else value,
         'valueStr': value if isinstance(value, str) else None}
        for name, value in values.items()]}


def battle_buffs(current):
    """Fresh native battle consumers; callers must include this list once."""
    if not _is_sami(current):
        return []
    result = []
    if intensity := rank(current, 2):
        result.append(_buff('global_buff_normal', key='rogue_3_blackfog[random_tile]',
                            cnt=4 * intensity, attack_speed=-50 if intensity == 1 else -75,
                            **{'rogue_3_blackfog[enemy].attack_speed': 0}))
    if intensity := rank(current, 3):
        amount = .15 if intensity == 1 else .2
        result.append(_buff('enemy_attribute_mul', max_hp=amount, move_speed=amount,
                            **{'selector.tag': 'collapsal'}))
        if intensity == 2:
            result.append(_buff('enemy_attribute_add', attack_speed=20,
                                **{'selector.tag': 'collapsal'}))
    if intensity := rank(current, 4):
        result.append(_buff('global_buff_normal', key='rogue_3_probdoubleenemyhp',
                            prob=.05 * intensity, max_hp=2))
    if intensity := rank(current, 6):
        result.append(_buff('level_cost_increase_time_mul', scale=1 / (1 - .2 * intensity)))
    if intensity := rank(current, 7):
        result.append(_buff('global_buff_normal', key='deploy_damage[once]', hp_ratio=.3 * intensity))
    if intensity := rank(current, 9):
        result.append(_buff('global_buff_normal', key='rogue_3_hideEnemyHUD'))
        result.append(_buff('misc_rogue_message_list', rogue_3_hide_ui_lifepoint=1))
        if intensity == 2:
            result.append(_buff('enemy_attribute_mul', max_hp=.1))
    if intensity := rank(current, 10):
        result.append(_buff('char_ability_new', key='rogue_3_setspinecolorbalck'))
        if intensity == 2:
            result.append(_buff('char_attribute_add', cost=1, **{'selector.profession': PROFESSIONS}))
    return result
