"""Materialize observed Tree-Sea portal maps, keeping evidence and policy apart.

Geometry, visible node kinds and AP are transcribed real footage. Fogged slot
contents and template weights are explicitly offline sampling; evidence JSON
is never rewritten to assert that those hidden contents were observed.
"""
from copy import deepcopy
from functools import lru_cache
import json
from pathlib import Path
import re

LAYOUT_VERSION = 'portal_observed_v3'
EMPTY, NORMAL, ELITE = 268435456, 1, 2
TYPES = {'EMPTY': EMPTY, 'BATTLE_NORMAL': 1, 'BATTLE_ELITE': 2,
         'SHOP': 8, 'BATTLE_SHOP': 4096, 'REST': 16, 'INCIDENT': 32,
         'WISH': 512, 'SACRIFICE': 1024, 'DUEL': 262144,
         'BATTLE_SAVAGE': 134217728}


@lru_cache(maxsize=1)
def observed_layouts():
    path = Path(__file__).with_name('data') / 'rogue6_portal_layouts.json'
    rows = json.loads(path.read_text(encoding='utf-8'))['layouts']
    return tuple(row for row in rows if row.get('completeGeometry') is True)


def variation_of_scene(scene_id):
    match = re.fullmatch(r'scene_ro6_portal([1-9])(?:[abc])?_(?:enter|[123])', scene_id or '')
    return 'variation_' + match[1] if match else None


def entry_for_variation(detail, variation):
    number = variation.removeprefix('variation_')
    scenes = sorted(key for key in detail['choiceScenes']
                    if re.fullmatch(r'scene_ro6_portal' + number + r'(?:[abc])?_enter', key))
    if not scenes:
        raise ValueError('树洞种类缺少真实入口场景')
    # a/b/c identities have not been captured alongside their map IDs. Their
    # entry text is identical per variation; do not invent a floor mapping.
    return scenes[0]


def supported_layouts(detail, host_zone, *, enabled_variations):
    if type(host_zone) is not int or host_zone not in (3, 4, 5):
        return []
    rows = []
    for row in observed_layouts():
        variation = row['variation']
        if variation not in enabled_variations:
            continue
        if variation in ('variation_7', 'variation_8') and host_zone not in (4, 5):
            continue
        if variation == 'variation_9' and host_zone != 3:
            continue
        if variation not in detail.get('variationData', {}):
            continue
        rows.append(row)
    return rows


def choose_layout(detail, host_zone, rng, *, enabled_variations):
    rows = supported_layouts(detail, host_zone, enabled_variations=enabled_variations)
    if not rows:
        raise ValueError('当前楼层没有已接通的树洞构型')
    # Sample variations first: two captured views of one variation must not
    # silently double that variation's chance. Weights are not official odds.
    variation = rng.choice(sorted({row['variation'] for row in rows}))
    row = rng.choice([row for row in rows if row['variation'] == variation])
    return deepcopy(row)


def _unknown_kind(slot, variation, rng):
    if variation == 'variation_5' and slot.get('observedDisplay') == 'NOT_CAPTURED':
        # The footage proves the slot, not its initial contents. The current
        # rollNodeData lists these five groups without published weights.
        kind = rng.choice((32, NORMAL, ELITE, 4096, 512))
        return kind, 2 if kind in (NORMAL, ELITE) else 3
    if slot.get('observedDisplay') == 'UNKNOWN_DANGEROUS':
        # Bosses/settlements have distinct known icons; use the user's existing
        # ordinary/emergency compatibility weights only within this fog class.
        return rng.choices([NORMAL, ELITE], weights=[15, 60], k=1)[0], 2
    if slot.get('observedDisplay') == 'UNKNOWN_MYSTERIOUS':
        if variation == 'variation_9':
            return rng.choice([TYPES['SACRIFICE'], TYPES['WISH']]), 3
        if variation == 'variation_8':
            return TYPES['DUEL'], 3
        return TYPES['INCIDENT'], 3
    raise ValueError('树洞未知节点缺少可证实的预示类别')


def build_map(detail, host_zone, layout, rng):
    from .rogueportalmap import draw_stages, installed_bundle_path
    variation = layout['variation']
    entrance = dict(zip(('x', 'y'), layout['entrance']))
    nodes, overlays = {}, {}
    for slot in layout['nodes']:
        x, y = slot['x'], slot['y']
        if any(type(v) is not int or v < 0 or v >= 100 for v in (x, y)):
            raise ValueError('树洞实机坐标无法编码')
        key = str(x * 100 + y)
        if key in nodes:
            raise ValueError('树洞实机坐标重复')
        node_type, visibility = (TYPES[slot['type']], 0) if slot.get('type') else _unknown_kind(slot, variation, rng)
        nodes[key] = {'pos': {'x': x, 'y': y}, 'next': [], 'type': node_type,
                      'visibility': visibility, 'refresh': {'count': 0, 'cost': 0}}
        if slot.get('roamingResident'):
            pool = [stage for stage in ('ro6_t_8', 'ro6_t_9')
                    if installed_bundle_path(detail['stages'].get(stage, {}).get('levelId'))]
            if not pool:
                raise ValueError('树洞居民缺少已安装的真实关卡')
            overlays[key] = rng.choice(pool)
    for left, right in layout['edges']:
        a, b = str(left[0] * 100 + left[1]), str(right[0] * 100 + right[1])
        if a not in nodes or b not in nodes or a == b:
            raise ValueError('树洞实机路线端点无效')
        for source, target in ((a, b), (b, a)):
            point = nodes[target]['pos']
            if point not in nodes[source]['next']:
                nodes[source]['next'].append(deepcopy(point))
    entrance_key = str(entrance['x'] * 100 + entrance['y'])
    if entrance_key not in nodes or nodes[entrance_key]['type'] != EMPTY:
        raise ValueError('树洞实机入口缺失或不是林间空地')
    reached, todo = set(), [entrance_key]
    while todo:
        key = todo.pop()
        if key not in reached:
            reached.add(key)
            todo.extend(str(p['x'] * 100 + p['y']) for p in nodes[key]['next'])
    if reached != set(nodes):
        raise ValueError('树洞实机路线存在孤立节点')
    for elite, kind in ((False, NORMAL), (True, ELITE)):
        keys = [key for key, node in nodes.items() if node['type'] == kind]
        for key, stage in zip(keys, draw_stages(detail, host_zone, len(keys), rng, elite=elite)):
            nodes[key]['stage'] = stage
    for node in nodes.values():
        if node['type'] == TYPES['DUEL']:
            pool = [sid for sid in ('ro6_duel_1', 'ro6_duel_2')
                    if installed_bundle_path(detail['stages'].get(sid, {}).get('levelId'))]
            if not pool:
                raise ValueError('狭路相逢缺少已安装的真实关卡')
            node['duelStage'] = rng.choice(pool)
    camps = [key for key, node in nodes.items() if node['type'] == TYPES['BATTLE_SAVAGE']]
    if camps:
        pool = [stage for stage in ('ro6_t_10', 'ro6_t_11')
                if installed_bundle_path(detail['stages'].get(stage, {}).get('levelId'))]
        if not pool:
            raise ValueError('树洞居民据点缺少已安装的真实关卡')
        for key in camps:
            nodes[key]['stage'] = rng.choice(pool)
    return nodes, overlays, entrance, entrance_key


def refresh_blind_nodes(current, detail, private, rng, *, protected=()):
    """One actual movement tick, without changing geometry or the arrival."""
    portal = private.get('portal') or {}
    cursor = current['player']['cursor']
    if (portal.get('variation') != 'variation_5'
            or cursor['zone'] != portal.get('zoneIndex')):
        return 0
    from .rogueportalmap import draw_stages
    zone = current['map']['zones'][str(cursor['zone'])]
    native = current['module']['gridZone']['zones'][zone['id']]['nodes']
    excluded = set(private.get('cleared', {}).get(str(cursor['zone']), []))
    excluded.update(protected)
    excluded.add(str(cursor['position']['x'] * 100 + cursor['position']['y']))
    for trace in current['player'].get('trace', []):
        if trace.get('zone') == cursor['zone'] and isinstance(trace.get('position'), dict):
            pos = trace['position']
            excluded.add(str(pos['x'] * 100 + pos['y']))
    host = portal['origin']['zone']
    changed = 0
    for key, node in zone['nodes'].items():
        if key in excluded or native[key].get('state') in (1, 2):
            continue
        # Reuse the same five native roll groups. Uniform selection is an
        # explicit offline policy; no source exposes the official weights.
        kind = rng.choice((32, NORMAL, ELITE, 4096, 512))
        node['type'] = kind
        node.pop('stage', None)
        if kind in (NORMAL, ELITE):
            node['stage'] = draw_stages(detail, host, 1, rng, elite=kind == ELITE)[0]
        node['visibility'] = 2 if kind in (NORMAL, ELITE) else 3
        node['refresh'] = {'count': 0, 'cost': 0}
        native[key].update(content={'savage': None, 'shop': None}, state=0, show=True)
        for name in ('shops', 'shopMeta', 'employShops'):
            private.get(name, {}).pop(f"{cursor['zone']}/{key}", None)
        changed += 1
    return changed
