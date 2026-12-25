"""Resolve entered main-area depth independently of native zone identifiers.

Alternate ending areas use sparse IDs (7/8); portals keep a reserved slot.
Only an entered NORMAL main area increases the difficulty's region count.
Existing generated maps provide the same information for pre-fix saves.
"""
import re


def apply_region_values(current, detail, private, config=None):
    """Commit scalar entry rewards once, only from a newly created main area.

    Old saved maps are deliberately not scanned for unclaimed historical
    rewards. Portal entry is not a main-area entry and never calls this hook.
    """
    theme = current.get('game', {}).get('theme')
    if theme not in ('rogue_2', 'rogue_3'):
        return
    zone = current['player']['cursor']['zone']
    area = current['map']['zones'][str(zone)]
    if area.get('zoneType') != 'NORMAL':
        return
    claimed = private.setdefault('numericRegionEntries', [])
    receipt = f'{theme}/{zone}'
    if receipt in claimed:
        return
    if config is None:
        from .mailcore import load_roguelike_topic
        config = load_roguelike_topic()['modules'][theme]
    from .roguenumeric23 import zone_scalar_values
    values = zone_scalar_values(current, detail, config, zone)
    if 'diceCount' in values:
        current['module']['dice']['count'] = values['diceCount']
    if 'visionValue' in values:
        previous_vision = current['module']['vision']['value']
        current['module']['vision'].update(
            value=values['visionValue'], isMax=values['visionIsMax'])
        from .roguechaos import on_vision_drop
        on_vision_drop(current, previous_vision, values['visionValue'], detail)
        from .roguereliceffects import sync
        sync(current, detail, config)
    if theme == 'rogue_3':
        from .roguechaos import on_zone_enter
        on_zone_enter(current, config, private, zone, detail=detail)
    claimed.append(receipt)


def growth_depth(current, private=None, *, stage_id=None):
    cursor = (current.get('player') or {}).get('cursor') or {}
    raw = cursor.get('zone')
    if isinstance(raw, str) and raw.isascii() and raw.isdigit():
        raw = int(raw)
    if type(raw) is not int or raw < 1:
        raise ValueError('战斗区域缺少有效主层进度')
    sky = (private or {}).get('skyReturn') or {}
    if current.get('game', {}).get('theme') == 'rogue_5' and raw == sky.get('skyZoneIndex'):
        raw = (sky.get('origin') or {}).get('zone')
        if type(raw) is not int or not 1 <= raw <= 8:
            raise ValueError('奇境缺少有效宿主主层')
    portal = (private or {}).get('portal') or {}
    if portal and raw == portal.get('zoneIndex'):
        raw = (portal.get('origin') or {}).get('zone')
        if type(raw) is not int or not 1 <= raw <= 5:
            raise ValueError('树洞缺少有效宿主主层，未按保留索引计算难度')
    if raw <= 5:
        return raw
    zones = (current.get('map') or {}).get('zones') or {}
    area = zones.get(str(raw)) or {}
    if area and area.get('zoneType') not in (None, 'NORMAL'):
        # An unrecognized hidden zone needs its actual host, rather than an
        # arbitrary native ID being interpreted as eight area-growth ticks.
        match = re.fullmatch(r'ro[1-6]_[ne]_([1-6])_.+', stage_id or '')
        if match:
            return int(match[1])
        raise ValueError('特殊区域未提供真实宿主层，未额外累计难度')
    entered = []
    for key, zone in zones.items():
        if (isinstance(key, str) and key.isascii() and key.isdigit()
                and 6 <= int(key) <= raw and isinstance(zone, dict)
                and zone.get('zoneType') == 'NORMAL'
                and zone.get('id') == 'zone_' + key):
            entered.append(key)
    # Production saves retain the maps actually entered. A direct V->VIII is
    # therefore the sixth area, while V->VI->VIII is the seventh. Isolated
    # or legacy views with only the current sparse main area still represent
    # one post-V entry, not every omitted numerical ID.
    return 5 + max(1, len(entered))
