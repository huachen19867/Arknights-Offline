"""Pinned IS5/IS6 grade combat effects, without persistence or run mutation.

The source snapshot's children are already a flat replacement-aware set:
never recursively expand them or sum every preceding grade. Recruitment,
initial resources and exploration-only rows are deliberately excluded from
this battle-only excerpt. See the adjacent data provenance and 2026-10-25 recon.

Keep source blackboards verbatim: enemy_attribute_mul/char_attribute_mul hold
relative deltas (0.2 means +20%), whereas global_buff_normal's enemy_*_down
templates hold direct factors. Converting one convention into the other would
silently change native combat arithmetic and selector/condition behavior.
"""
from copy import deepcopy
from functools import lru_cache
import json
from pathlib import Path

THEMES = frozenset(('rogue_4', 'rogue_5'))
_SP_KEY = 'rogue_5_enemy_sp_zone_attri_up'


@lru_cache(maxsize=1)
def _data():
    source = Path(__file__).with_name('data') / 'roguegrade45.json'
    return json.loads(source.read_text(encoding='utf-8'))['themes']


def _board(buff):
    return {row.get('key'): row.get('valueStr') if row.get('valueStr') is not None
            else row.get('value') for row in buff.get('blackboard') or []}


def is_special_zone(current):
    """Identify the actual local zone object, never its reserved integer index."""
    if not isinstance(current, dict):
        return False
    if (current.get('game') or {}).get('theme') != 'rogue_5':
        return False
    cursor = (current.get('player') or {}).get('cursor') or {}
    zone = (((current.get('map') or {}).get('zones') or {}).get(str(cursor.get('zone'))) or {})
    return (str(zone.get('id', '')).startswith('zone_sky_')
            or zone.get('zoneType') in ('SP', 'SPZONE'))


def static_buffs(theme, grade, *, special_zone=False, mode='NORMAL'):
    """Return fresh, context-correct battle rows for exactly one known grade.

    ``special_zone`` gates the source's sky-only enemy weakness templates.
    It never adds a new floor-growth tick; area growth has its own state owner.
    """
    if theme not in THEMES or mode != 'NORMAL':
        return []
    if type(grade) is not int or str(grade) not in _data()[theme]:
        raise ValueError('该主题难度没有已核对的固定战斗效果')
    if type(special_zone) is not bool:
        raise ValueError('特殊区域标记无效')
    rows = _data()[theme]
    selected = rows[str(grade)]
    tiers = []
    for tier in (*selected['children'], grade):
        if type(tier) is not int or str(tier) not in rows:
            raise ValueError('难度效果引用了缺失档位')
        if tier not in tiers:
            tiers.append(tier)
    result = []
    for tier in tiers:
        for buff in rows[str(tier)]['buffs']:
            if _board(buff).get('key') == _SP_KEY and not special_zone:
                continue
            result.append(deepcopy(buff))
    return result
