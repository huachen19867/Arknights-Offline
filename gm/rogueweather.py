"""Tree-sea ideal domains with native key-based area membership.

Current PC _LoadWeatherData discards effectArea's integer values and copies
its keys into a HashSet; the area renderer tests actual node IDs against it.
Zero below is an offline payload, NOT a decoded native flag. Source sampling
and equal type weights are offline policies. PRTS explicitly gives x-1/x-3
as the exploration area; these offsets match the current range table.
"""
import random

from .rogue6nodes import empty_weather, weather_phase


HOPEFUL = 'rogue_6_weather_8'
NEW_WORLD = 'rogue_6_weather_10'
# Table range IDs x-1/x-3: literal row/col offsets, not route-edge distance.
_RANGES = {
    1: ((2, 0), (1, -1), (1, 0), (1, 1), (0, -2), (0, -1),
        (0, 0), (0, 1), (0, 2), (-1, -1), (-1, 0), (-1, 1), (-2, 0)),
    3: ((3, 0), (2, -1), (2, 0), (2, 1), (1, -2), (1, -1),
        (1, 0), (1, 1), (1, 2), (0, -3), (0, -2), (0, -1),
        (0, 0), (0, 1), (0, 2), (0, 3), (-1, -2), (-1, -1),
        (-1, 0), (-1, 1), (-1, 2), (-2, -1), (-2, 0), (-2, 1), (-3, 0)),
}
_PROBABILITIES = {
    1: (0, .10, .15, .20, .20, 0),
    2: (.10, .20, .30, .30, .30, .30),
    3: (.10, .20, .40, .40, .40, .30),
}


def _zone(current, zone=None):
    cursor = (current.get('player') or {}).get('cursor') or {}
    number = cursor.get('zone') if zone is None else zone
    return (current.get('map', {}).get('zones') or {}).get(str(number)) or {}


def _type(main_id):
    return main_id.rsplit('_', 1)[0] if isinstance(main_id, str) else None


def covers(current, *, position=None, stage_id=None):
    """Area membership follows native dictionary keys, independent of values."""
    if (current.get('game') or {}).get('theme') != 'rogue_6':
        return False
    zone = _zone(current)
    if zone.get('zoneType') != 'NORMAL' or str(zone.get('id', '')).startswith('zone_portal_'):
        return False
    weather = (current.get('module') or {}).get('weather') or {}
    nodes = zone.get('nodes') or {}
    if not weather.get('currentMain') or weather.get('eye') not in nodes:
        return False
    cursor = (current.get('player') or {}).get('cursor') or {}
    position = cursor.get('position') if position is None else position
    if not isinstance(position, dict):
        return False
    area = weather.get('effectArea')
    if not isinstance(area, dict):
        return False
    return any(key in area and node.get('pos') == position
               and (stage_id is None or node.get('stage') == stage_id)
               for key, node in nodes.items() if isinstance(node, dict))


def is_eye(current, node_key=None):
    """True only for a real source node on the current normal map."""
    if (current.get('game') or {}).get('theme') != 'rogue_6':
        return False
    weather = (current.get('module') or {}).get('weather') or {}
    zone = _zone(current)
    if zone.get('zoneType') != 'NORMAL' or not weather.get('currentMain'):
        return False
    eye = weather.get('eye')
    node = (zone.get('nodes') or {}).get(eye)
    if not isinstance(node, dict):
        return False
    if node_key is not None:
        return node_key == eye
    cursor = (current.get('player') or {}).get('cursor') or {}
    return node.get('pos') == cursor.get('position')


def clear(current, node_key):
    """Call after actually completing the source, never on entry/preview.

    Hopeful Soil cannot be removed. The caller owns completion receipts,
    squad rewards and the verified push envelope; this returns only its data.
    """
    if not is_eye(current, node_key):
        return None
    weather = current['module']['weather']
    if _type(weather.get('currentMain')) == HOPEFUL:
        return None
    result = {'mainId': weather['currentMain'], 'subId': weather.get('currentSub')}
    current['module']['weather'] = empty_weather()
    return result


def generation_probability(phase, zone):
    """PRTS per-floor observations; N12 enlargement has its own rates."""
    if phase not in _PROBABILITIES or type(zone) is not int or not 1 <= zone <= 6:
        return 0
    return _PROBABILITIES[phase][zone - 1]


def queue_pursuit_weather(current, detail, private, next_zone):
    """Apply the enhanced civilization squad's table-backed next-floor feature."""
    if current.get('game', {}).get('theme') != 'rogue_6':
        return False
    if not any(isinstance(row, dict) and row.get('id') == 'rogue_6_band_25'
               and not row.get('used') for row in
               (current.get('inventory', {}).get('relic') or {}).values()):
        return False
    buffs = (detail.get('relics', {}).get('rogue_6_band_25') or {}).get('buffs') or []
    feature = (detail.get('relics', {}).get('rogue_6_bad_weather_force') or {}).get('buffs') or []
    if not any(b.get('key') == 'battle_extra_reward' and
               any(x.get('key') == 'id' and x.get('valueStr') == 'rogue_6_bad_weather_force'
                   for x in b.get('blackboard', [])) and
               any(x.get('key') == 'is_zone_end_battle' and x.get('value') == 1
                   for x in b.get('blackboard', [])) for b in buffs):
        raise ValueError('文明开化分队追猎奖励定义无效')
    if not any(b.get('key') == 'weather_prob_up_once' and
               any(x.get('key') == 'prob' and x.get('value') == 1
                   for x in b.get('blackboard', [])) for b in feature):
        raise ValueError('文明开化分队下层实托邦定义无效')
    private['pursuitWeatherNextZone'] = next_zone
    return True


def _blackflow_eyes(nodes, main_id, phase, protected, range_table):
    """Only place hidden-wave weather where every covered fight has real waves."""
    from .rogueweathercombat import allows_stage
    range_id = 'x-3' if phase == 3 else 'x-1'
    offsets = (set(_RANGES[3 if phase == 3 else 1]) if range_table is None else
               {(row['row'], row['col']) for row in range_table[range_id]['grids']})
    result = []
    for key, source in nodes.items():
        origin = source.get('pos')
        if key in protected or source.get('type') != 2 or not isinstance(origin, dict):
            continue
        covered = [node for node in nodes.values() if isinstance(node.get('pos'), dict)
                   and (node['pos']['y'] - origin['y'], node['pos']['x'] - origin['x']) in offsets]
        if all(allows_stage(main_id, node['stage']) for node in covered if node.get('stage')):
            result.append(key)
    return sorted(result)


def generate(current, topic_table, zone, private=None, *, rng=None,
             supported_types=(), range_table=None, protected=(), force_type=None):
    """Generate only on a newly materialized NORMAL floor.

    supported_types contains base IDs whose actual effects the caller supports.
    Hopeful Soil is event-only; New World's unknown very-low natural weight is
    excluded from normal draws. A matched real red-moss FEATURE overrides the
    draw. Only a forced Hopeful floor without ordinary fights can reserve one
    existing emergency slot with its matching real normal stage, before play.
    Returns the native weather dictionary also assigned to module.weather.
    """
    if (current.get('game') or {}).get('theme') != 'rogue_6':
        raise ValueError('实托邦生成仅适用于黑流树海')
    if type(zone) is not int or zone < 1:
        raise ValueError('实托邦生成楼层无效')
    map_zone = _zone(current, zone)
    if not map_zone or map_zone.get('zoneType') != 'NORMAL':
        raise ValueError('实托邦仅能在已生成的正常区域安放')
    game = current['game']
    phase = weather_phase(topic_table, mode=game.get('mode', 'NORMAL'),
                          grade=game.get('modeGrade', 0))
    config = topic_table['modules']['rogue_6']['weather']
    pending = private.get('utopiaNextZone') if isinstance(private, dict) else None
    pursuit_forced = (isinstance(private, dict)
                      and private.get('pursuitWeatherNextZone') == zone)
    force_pending = isinstance(pending, dict) and pending.get('zone') == zone
    if force_pending:
        if pending.get('feature') != 'rogue_6_next_weather_1':
            raise ValueError('强制天气来源与当前主题表不一致')
        feature = topic_table['details']['rogue_6']['relics'].get(pending['feature']) or {}
        if not any(buff.get('key') == 'zone_into_force_weather'
                   and any(row.get('key') == 'id' and row.get('valueStr') == HOPEFUL
                           for row in buff.get('blackboard', []))
                   for buff in feature.get('buffs', [])):
            raise ValueError('当前主题表缺少红苔强制希望沃土定义')
        force_type = HOPEFUL
    result = empty_weather()
    if not phase:
        if pursuit_forced:
            private.pop('pursuitWeatherNextZone', None)
            private['pursuitWeatherUnapplied'] = {'zone': zone, 'reason': 'no_weather_phase'}
        if force_type:
            if not isinstance(private, dict):
                raise ValueError('当前难度没有实托邦阶段，无法生成强制天气')
            private['legacyUnappliedWeather'] = {
                'zone': zone, 'type': force_type, 'reason': 'difficulty_has_no_weather_phase'}
        current.setdefault('module', {})['weather'] = result
        return result
    candidates = {row['type']: key for key, row in config['mainWeatherData'].items()
                  if row['level'] == phase and row['type'] in supported_types
                  and row['type'] not in (HOPEFUL, NEW_WORLD)}
    nodes = map_zone.get('nodes') or {}
    protected = set(protected)
    blackflow = 'rogue_6_weather_1'
    if blackflow in candidates and (zone == 1 or not _blackflow_eyes(
            nodes, candidates[blackflow], phase, protected, range_table)):
        del candidates[blackflow]
    rng = rng or random.SystemRandom()
    if force_type:
        matches = [key for key, row in config['mainWeatherData'].items()
                   if row['level'] == phase and row['type'] == force_type]
        if len(matches) != 1:
            raise ValueError('强制天气缺少当前阶段定义')
        main_id = matches[0]
    elif not candidates or (not pursuit_forced and rng.random() >= generation_probability(phase, zone)):
        current.setdefault('module', {})['weather'] = result
        if pursuit_forced:
            private.pop('pursuitWeatherNextZone', None)
            private['pursuitWeatherUnapplied'] = {'zone': zone, 'reason': 'no_supported_weather'}
        return result
    else:
        main_id = candidates[rng.choice(sorted(candidates))]
    positive = _type(main_id) == HOPEFUL
    expected_type = 1 if positive else 2
    detail = topic_table['details']['rogue_6']
    source_keys = sorted(key for key, node in nodes.items()
                         if key not in protected and node.get('type') == expected_type
                         and node.get('stage') in detail['stages']
                         and isinstance(node.get('pos'), dict))
    if _type(main_id) == blackflow:
        source_keys = ([] if zone == 1 else _blackflow_eyes(
            nodes, main_id, phase, protected, range_table))
    converted = None
    if force_type == HOPEFUL and not source_keys:
        # New-map-only reservation agreed with the map generator. Preserve
        # coordinates/edges; pair an existing _e_ stage to a real _n_ stage.
        # Never rewrite an in-progress map or a special event to make an eye.
        convertible = sorted(key for key, node in nodes.items()
                             if key not in protected and node.get('type') == 2
                             and isinstance(node.get('stage'), str)
                             and node['stage'].startswith(f'ro6_e_{zone}_')
                             and node['stage'].replace('_e_', '_n_', 1) in detail['stages']
                             and isinstance(node.get('pos'), dict))
        if convertible:
            converted = rng.choice(convertible)
            nodes[converted]['stage'] = nodes[converted]['stage'].replace('_e_', '_n_', 1)
            nodes[converted]['type'] = 1
            source_keys = [converted]
    if not source_keys:
        if force_type:
            raise ValueError('当前区域没有可安放强制实托邦的真实作战节点')
        current.setdefault('module', {})['weather'] = result
        if pursuit_forced:
            private.pop('pursuitWeatherNextZone', None)
            private['pursuitWeatherUnapplied'] = {'zone': zone, 'reason': 'no_source_node'}
        return result
    eye = rng.choice(source_keys)
    origin = nodes[eye]['pos']
    range_id = 'x-3' if phase == 3 else 'x-1'
    offsets = (_RANGES[3 if phase == 3 else 1] if range_table is None else
               tuple((row['row'], row['col']) for row in range_table[range_id]['grids']))
    offsets = set(offsets)
    # Native area renderer only consumes keys. This integer is explicitly a
    # local payload; unknown server meanings are neither inferred nor claimed.
    area = {key: 0 for key, node in nodes.items()
            if isinstance(node.get('pos'), dict)
            and (node['pos']['y'] - origin['y'], node['pos']['x'] - origin['x']) in offsets}
    sub = None
    if phase >= 2:
        if _type(main_id) == HOPEFUL:
            sub = 'rogue_6_subweather_4'
        else:
            sub_candidates = sorted(key for key, row in config['subWeatherData'].items()
                                    if not row.get('isPositive'))
            if sub_candidates:
                sub = rng.choice(sub_candidates)
    result = {'currentMain': main_id, 'currentSub': sub, 'eye': eye,
              'effectArea': area, 'weatherStep': 0}
    current.setdefault('module', {})['weather'] = result
    if isinstance(private, dict):
        if pursuit_forced:
            private.pop('pursuitWeatherNextZone', None)
            private.pop('pursuitWeatherUnapplied', None)
        private.setdefault('weatherGenerationPolicy', {})[str(zone)] = {
            'area': range_id, 'integerPayload': 'offline_zero_keys_drive_native_area',
            'source': 'uniform_existing_battle' if positive else 'uniform_existing_emergency',
            'typeWeights': 'uniform_supported_subset', 'forced': bool(force_type),
            'reservedNormalBattle': converted}
        if force_pending:
            private.pop('utopiaNextZone', None)
    return result
