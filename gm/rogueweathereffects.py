"""Verified Stop Point and four traversal policies for native ideal domains.

Scope is deliberately explicit: no unknown enemy groups, perception ability
names or battlefield templates are synthesized. Native area keys are owned
by rogueweather; callers own actual movement transactions and retry receipts.
"""
from .rogueweather import covers


def battle_buffs(current, stage_id=None):
    """Stop Point changes the native DP regeneration interval, not its rate."""
    weather = (current.get('module') or {}).get('weather') or {}
    rates = {'rogue_6_weather_7_a': .20, 'rogue_6_weather_7_b': .25,
             'rogue_6_weather_7_c': .40}
    rate = rates.get(weather.get('currentMain'))
    if rate is None or not covers(current, stage_id=stage_id):
        return []
    # LCostIncreaseTimeMul multiplies the interval. The reciprocal is proven
    # by the existing native gas-pressure inspection, reused here.
    return [{'key': 'level_cost_increase_time_mul', 'blackboard': [
        {'key': 'scale', 'value': 1 / (1 - rate), 'valueStr': None}]}]


def _immune(current, detail):
    """Read actual held relic ban_buff, including both civilization squads."""
    for owned in (current.get('inventory', {}).get('relic') or {}).values():
        if not isinstance(owned, dict) or owned.get('used'):
            continue
        definition = (detail.get('relics') or {}).get(owned.get('id')) or {}
        for buff in definition.get('buffs') or []:
            if buff.get('key') == 'ban_buff' and any(
                    row.get('key') == 'buff_key'
                    and row.get('valueStr') == 'immediate_cost_on_weather_step'
                    for row in buff.get('blackboard') or []):
                return True
    return False


def on_move(current, detail, module_config, position):
    """Apply one actual newly traversed covered cell; return material deltas.

    Gold/shield stop at zero, aggressive HP stops at one (PRTS explicitly
    documents that boundary), positive appraisal stops at the proven 999 cap.
    Calling before moving the cursor is required to reject stationary reentry.
    The caller invokes once for each committed traversal and deduplicates HTTP.
    """
    cursor = (current.get('player') or {}).get('cursor') or {}
    if position == cursor.get('position') or not covers(current, position=position):
        return {}
    weather = current['module']['weather']
    policy = weather.get('currentSub')
    if policy == 'rogue_6_subweather_4':
        if weather.get('currentMain') not in {
                'rogue_6_weather_8_a', 'rogue_6_weather_8_b', 'rogue_6_weather_8_c'}:
            return {}  # This positive policy is exclusive to Hopeful Soil.
        # Positive policy intentionally ignores the civilization ban_buff.
        from .rogue6nodes import scrap_kind
        inventory = ((current.get('module') or {}).get('scrap') or {}).get('inventory') or {}
        targets = {key: item for key, item in inventory.items()
                   if scrap_kind(detail, module_config, item.get('id')) == 'GOODS'}
        if any(type(item.get('value')) is not int or not 0 <= item['value'] <= 999
               for item in targets.values()):
            raise ValueError('自然物估价字段无效')
        deltas = {}
        for key, item in targets.items():
            new_value = min(999, item['value'] + 2)
            deltas[key] = new_value - item['value']
            item['value'] = new_value
        return {'scrapAppraisal': deltas} if targets else {}
    costs = {'rogue_6_subweather_1': ('rogue_6_gold', 'gold', 2),
             'rogue_6_subweather_2': ('rogue_6_shield', 'shield', 1),
             'rogue_6_subweather_3': ('rogue_6_hp', 'hp', 1)}
    if policy not in costs or _immune(current, detail):
        return {}
    item_id, field, count = costs[policy]
    prop = current['player']['property']
    before = prop['hp']['current'] if field == 'hp' else prop[field]
    if type(before) is not int or before < 0:
        raise ValueError('方针消耗目标资源字段无效')
    if field == 'hp':
        count = min(count, max(0, before - 1))
    if count == 0:
        return {}
    from .rogueimmediate import apply_cost
    apply_cost(current, detail, {'id': item_id, 'count': count}, module_config)
    after = prop['hp']['current'] if field == 'hp' else prop[field]
    return {field: after - before} if after != before else {}
