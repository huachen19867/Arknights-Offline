"""Hopeful Soil effects on a genuinely generated native ideal-domain area.

The red-moss feature is consumed by rogueweather.generate on a new map.
Coverage uses the node keys consumed by the installed native client.
"""

HOPEFUL_SOIL = '希望的沃土'
FEATURE_ID = 'rogue_6_next_weather_1'
FEATURE_KEY = 'utopiaNextZone'


def queue_hopeful_soil(detail, private, zone):
    """Persist the exact table feature for one following generated zone."""
    if type(zone) is not int or zone < 1:
        raise ValueError('希望的沃土目标楼层无效')
    feature = (detail.get('relics') or {}).get(FEATURE_ID)
    if not isinstance(feature, dict) or not any(
            isinstance(buff, dict) and buff.get('key') == 'zone_into_force_weather'
            and any(isinstance(row, dict) and row.get('key') == 'id'
                    and row.get('valueStr') == 'rogue_6_weather_8'
                    for row in buff.get('blackboard', []))
            for buff in feature.get('buffs', [])):
        raise ValueError('当前主题表缺少希望的沃土强制天气定义')
    private[FEATURE_KEY] = {'feature': FEATURE_ID, 'zone': zone}


def apply_to_zone(current, private, zone):
    """Legacy label-only helper; production generation uses rogueweather."""
    pending = private.get(FEATURE_KEY) if isinstance(private, dict) else None
    if not isinstance(pending, dict) or pending.get('zone') != zone:
        return False
    if pending.get('feature') != FEATURE_ID:
        raise ValueError('下层天气生成记录与真实主题表不一致')
    map_zone = (current.get('map', {}).get('zones') or {}).get(str(zone))
    if not isinstance(map_zone, dict):
        raise ValueError('希望的沃土目标地图尚未生成')
    variation = map_zone.setdefault('variation', [])
    if not isinstance(variation, list):
        raise ValueError('地图实托邦字段格式无效')
    if HOPEFUL_SOIL not in variation:
        variation.append(HOPEFUL_SOIL)
    private.pop(FEATURE_KEY, None)
    return True


def active(current, *, position=None, stage_id=None):
    """Require Hopeful Soil and actual key-based coverage, never a label."""
    weather = (current.get('module') or {}).get('weather') or {}
    if weather.get('currentMain') not in {
            'rogue_6_weather_8_a', 'rogue_6_weather_8_b', 'rogue_6_weather_8_c'}:
        return False
    from .rogueweather import covers
    return covers(current, position=position, stage_id=stage_id)


def on_move(current, detail, module_config, position):
    """Apply the positive policy once per actual traversal at a proven cell."""
    cursor = (current.get('player') or {}).get('cursor') or {}
    if (position == cursor.get('position') or not active(current, position=position)
            or current['module']['weather'].get('currentSub') != 'rogue_6_subweather_4'):
        return 0
    from .rogue6nodes import scrap_kind
    inventory = current['module']['scrap']['inventory']
    targets = [item for item in inventory.values()
               if scrap_kind(detail, module_config, item.get('id')) == 'GOODS']
    if any(type(item.get('value')) is not int for item in targets):
        raise ValueError('自然物估价字段无效')
    # Positive policy explicitly bypasses the civilization squad's immunity.
    for item in targets:
        item['value'] += 2
    return len(targets)


def battle_buffs(current, stage_id=None):
    """Build the exact three-tier attribute change documented by the table."""
    if not active(current, stage_id=stage_id):
        return []
    # The native ID already identifies the phase, including non-normal modes.
    phase = {'a': 1, 'b': 2, 'c': 3}[current['module']['weather']['currentMain'][-1]]
    atk, hp = {1: (0.10, 0.10), 2: (0.15, 0.20),
               3: (0.20, 0.30)}[phase]
    return [{'key': 'char_attribute_mul', 'blackboard': [
        {'key': 'atk', 'value': atk}, {'key': 'max_hp', 'value': hp}]}]
