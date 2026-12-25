"""Pure assembly of the roguelike buffs attached to a battle request.

The difficulty snapshots in :mod:`gm._roguebuffdata` are pinned copies of
OpenDoctoratePy's rogue_2/rogue_3 tables and the public openbachelors rogue_6
enemy-only extract. Unknown theme mappings and rogue_6 trap snapshots are
deliberately omitted; see docs/recon/refs/rogue6-difficulty-20261017/README.md.
"""

from copy import deepcopy

from ._roguebuffdata import ROGUE_2_3_DIFFICULTY, ROGUE_6_DIFFICULTY


def _buff_rows(value):
    return value if isinstance(value, list) else []


def _append_item_buffs(result, item, relics):
    if isinstance(item, dict):
        if item.get('used'):
            return
        item_id = item.get('id')
    else:
        item_id = item
    definition = relics.get(item_id) if isinstance(item_id, str) else None
    if not isinstance(definition, dict):
        return
    result.extend(deepcopy(buff) for buff in _buff_rows(definition.get('buffs'))
                  if isinstance(buff, dict) and buff.get('key') not in ('immediate_reward', 'scrap_fill_up'))


def _owned_item_buffs(result, inventory, relics):
    # Native GetRelicFeatures already reads inventory.relic (with its layer)
    # into RoguelikeInput.relicBuffs. unKeepBuff becomes extraBuffs and is
    # processed separately, so copying owned relics here applies them twice.
    # Trap/exploreTool are outside that native relic inventory traversal.
    trap = inventory.get('trap')
    if trap:
        _append_item_buffs(result, trap, relics)

    tools = inventory.get('exploreTool')
    if isinstance(tools, dict):
        for item_key, item in tools.items():
            if isinstance(item, dict) and not item.get('id'):
                item = {**item, 'id': item_key}
            _append_item_buffs(result, item if item else item_key, relics)
    elif isinstance(tools, list):
        for item in tools:
            _append_item_buffs(result, item, relics)

def _grade(game):
    value = game.get('eGrade', game.get('modeGrade', 0))
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def _static_grade_buffs(theme, grade):
    result = []
    table = ROGUE_2_3_DIFFICULTY.get(theme)
    if table:
        last = min(grade, len(table) - 1)
        replaced = set()
        for tier in range(last + 1):
            _, replaced_grades = table[tier]
            replaced.update(int(value) for value in replaced_grades if isinstance(value, int))
        for tier in range(last + 1):
            if tier not in replaced:
                result.extend(deepcopy(buff) for buff in _buff_rows(table[tier][0])
                              if isinstance(buff, dict))
        return result

    if theme == 'rogue_6':
        rows = ROGUE_6_DIFFICULTY
        # The pinned public table stops at N15 while the current local topic
        # table opens N16. Its source helper falls back to the nearest earlier
        # row, so N16 keeps the known N15 base effects; N16-exclusive effects
        # remain unknown. Do not generalize this fallback to arbitrary grades.
        selected = 15 if grade == 16 else grade
        if str(selected) not in rows:
            return result
        row = rows[str(selected)]
        tiers = []
        for child in row.get('child_mode_grade_lst', []):
            try:
                child = int(child)
            except (TypeError, ValueError):
                continue
            if child != selected and str(child) in rows and child not in tiers:
                tiers.append(child)
        tiers.append(selected)
        for tier in tiers:
            result.extend(deepcopy(buff) for buff in _buff_rows(rows[str(tier)].get('buff_lst'))
                          if isinstance(buff, dict))
    return result


def _difficulty_record(detail, mode, grade):
    difficulties = detail.get('difficulties')
    if not isinstance(difficulties, list):
        return None
    for record in difficulties:
        if (isinstance(record, dict) and record.get('modeDifficulty') == mode
                and record.get('grade') == grade):
            return record
    return None


def _global_enemy_pair(atk, max_hp, *, zone_into=False):
    if zone_into:
        return [
            {'key': 'zone_into_buff', 'blackboard': [
                {'key': 'buff', 'valueStr': 'global_buff_normal'},
                {'key': 'key', 'valueStr': 'enemy_atk_down'},
                {'key': 'atk', 'value': atk},
                {'key': 'selector.profession', 'valueStr': 'none'},
            ]},
            {'key': 'zone_into_buff', 'blackboard': [
                {'key': 'buff', 'valueStr': 'global_buff_normal'},
                {'key': 'key', 'valueStr': 'enemy_max_hp_down'},
                {'key': 'max_hp', 'value': max_hp},
                {'key': 'selector.profession', 'valueStr': 'none'},
            ]},
        ]
    return [
        {'key': 'global_buff_normal', 'blackboard': [
            {'key': 'key', 'valueStr': 'enemy_atk_down'}, {'key': 'atk', 'value': atk},
        ]},
        {'key': 'global_buff_normal', 'blackboard': [
            {'key': 'key', 'valueStr': 'enemy_max_hp_down'}, {'key': 'max_hp', 'value': max_hp},
        ]},
    ]


def _floor_rates(detail, theme, mode, grade):
    record = _difficulty_record(detail, mode, grade)
    if record is None:
        return None
    if theme == 'rogue_2':
        if 0 < grade < 16:
            rate = 1 + 0.01 * grade
            return rate, rate
        # Current difficulty addDesc explicitly separates ATK/HP at N17/18.
        # Old ODPY leaves N16 uncovered and calculates N17/18 ATK incorrectly.
        if grade in (16, 17, 18):
            return 1.2, {16: 1.2, 17: 1.25, 18: 1.3}[grade]
    elif theme in ('rogue_1', 'rogue_3', 'rogue_4', 'rogue_5'):
        # Prefer current per-theme data over old approximations, especially the
        # later N16-18 expansions that changed the growth rates.
        value = record.get('bossValue')
        if isinstance(value, (int, float)) and value > 0:
            rate = 1 + value * 0.01
            return rate, rate
    return None


def _floor_buffs(current, detail, theme, mode, grade, *, private=None, stage_id=None):
    cursor = (current.get('player') or {}).get('cursor') or {}
    try:
        zone = max(0, int(cursor.get('zone', 0)))
    except (TypeError, ValueError):
        return []

    if theme == 'rogue_6':
        record = _difficulty_record(detail, mode, grade)
        try:
            floor_difficulty = int((record or {}).get('bossValue', 0))
        except (TypeError, ValueError):
            floor_difficulty = 0
        if not floor_difficulty:
            return []
        from .roguearea import growth_depth
        zone = growth_depth(current, private, stage_id=stage_id)
        from decimal import Decimal
        total = float((Decimal(1) + Decimal(floor_difficulty) / 100) ** zone)
        # Emit the proven global templates exactly once. Do not retain the
        # zone_into marker as well, which could apply a second growth source.
        return _global_enemy_pair(total, total)

    rates = _floor_rates(detail, theme, mode, grade)
    if rates is None:
        return []
    from .roguearea import growth_depth
    zone = growth_depth(current, private, stage_id=stage_id)
    from decimal import Decimal
    extra_mul = Decimal(1)
    if theme == 'rogue_1' and mode == 'NORMAL' and grade >= 10 and stage_id:
        stage_def = (detail.get('stages') or {}).get(stage_id) or {}
        if (stage_def.get('isElite') or stage_def.get('isBoss')
                or stage_id.startswith(('ro1_e_', 'ro1_b_'))):
            extra_mul = Decimal('1.15')
    totals = [float((Decimal(str(rate)) ** zone) * extra_mul) for rate in rates]
    # A complete per-battle multiplier avoids depending on duplicate global
    # template IDs accumulating across entries or across separate battles.
    return _global_enemy_pair(*totals)


def build_battle_buffs(current, detail, stage_id=None, *, private=None):
    """Return fresh buff objects for a battle, without mutating the run state.

    ``stage_id`` is accepted for callers that already have the target stage;
    the current run cursor is the authoritative floor index for the supported
    route model.
    """
    if not isinstance(current, dict) or not isinstance(detail, dict):
        return []

    result = []
    game = current.get('game') if isinstance(current.get('game'), dict) else {}
    theme = game.get('theme')
    inventory = current.get('inventory') if isinstance(current.get('inventory'), dict) else {}
    relics = detail.get('relics') if isinstance(detail.get('relics'), dict) else {}
    _owned_item_buffs(result, inventory, relics)
    squad_buff_data = detail.get('squadBuffData')
    squad_buff_data = squad_buff_data if isinstance(squad_buff_data, dict) else {}
    run_buff = current.get('buff')
    squad_buffs = run_buff.get('squadBuff', []) if isinstance(run_buff, dict) else []
    if isinstance(squad_buffs, list):
        for buff_id in squad_buffs:
            definition = squad_buff_data.get(buff_id)
            if isinstance(definition, dict):
                result.extend(deepcopy(buff) for buff in _buff_rows(definition.get('buffs'))
                              if isinstance(buff, dict) and buff.get('key') not in ('immediate_reward', 'scrap_fill_up'))

    grade = _grade(game)
    mode = game.get('mode', 'NORMAL')
    if theme == 'rogue_1' and mode == 'NORMAL' and grade >= 5:
        result.append({'key': 'global_buff_normal', 'blackboard': [
            {'key': 'key', 'valueStr': 'enemy_max_hp_down'},
            {'key': 'max_hp', 'value': 1.2},
            {'key': 'selector.enemy_level_type', 'valueStr': 'ELITE|BOSS'}]})
    if theme in ('rogue_4', 'rogue_5'):
        from .roguegrade45 import static_buffs, is_special_zone
        rows = static_buffs(theme, grade, mode=mode, special_zone=is_special_zone(current))
        fragment = (current.get('module') or {}).get('fragment')
        if theme == 'rogue_4' and fragment and fragment['totalWeight'] <= fragment['limitWeight']:
            rows = [row for row in rows if not any(field.get('key') == 'condition_key'
                    and field.get('valueStr') == 'OVERWEIGHT' for field in row['blackboard'])]
        result.extend(rows)
    else:
        result.extend(_static_grade_buffs(theme, grade))
    from .roguenumeric23 import difficulty_buffs
    result.extend(difficulty_buffs(current, detail))
    result.extend(_floor_buffs(current, detail, theme, mode, grade,
                               private=private, stage_id=stage_id))
    if theme == 'rogue_1':
        from .roguephantom import variation_battle_buffs
        result.extend(variation_battle_buffs(current, detail))
    return result


# Kept as a descriptive alias for code that calls this a collection step.
collect_battle_buffs = build_battle_buffs
