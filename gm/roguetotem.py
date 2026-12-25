"""Ordinary Sami (rogue_3) two-piece totem declarations and node effects.

Handles combineGroupName == 'normal' (1 LOCATION + 1 EFFECT) without touching
the ending-2 boss totem pair (SCAR + VOID) owned by roguealtendings.py.
Target selection rules and synergy colors are read from modules.rogue_3.totemBuff.
"""
from __future__ import annotations

import random

_NODE_TYPE_MAP = {
    'BATTLE_NORMAL': 1,
    'BATTLE_ELITE': 2,
    'BATTLE_BOSS': 4,
    'SHOP': 8,
    'REST': 16,
    'INCIDENT': 32,
    'TREASURE': 64,
    'ENTERTAINMENT': 128,
    'WISH': 512,
    'SACRIFICE': 1024,
    'EXPEDITION': 2048,
    'BATTLE_SHOP': 4096,
    'PORTAL': 8192,
}

_PROTECTED_TYPES = frozenset((4, 8192, 32768, 65536))

_EXTRA_RANDOM_MANUAL = {
    'rogue_3_totem_R_L3': 1,
    'rogue_3_totem_R_L4': 2,
    'rogue_3_totem_G_L4': 2,
    'rogue_3_totem_B_L5': 2,
}

_AUTO_SAMPLE_LIMIT = {
    'rogue_3_totem_R_L5': 3,
    'rogue_3_totem_G_L5': 3,
    'rogue_3_totem_B_L3': 2,
    'rogue_3_totem_A_L2': 2,
}


def _buff(buff_key, **values):
    return {'key': buff_key, 'blackboard': [
        {'key': name, 'value': 0 if isinstance(value, str) else value,
         'valueStr': value if isinstance(value, str) else None}
        for name, value in values.items()]}


def _has_vert_edge(node):
    pos = node.get('pos') or {}
    x = pos.get('x')
    return any(isinstance(nxt, dict) and nxt.get('x') == x for nxt in (node.get('next') or []))


def _valid_candidates(current, private, loc_def):
    zone = current['player']['cursor']['zone']
    nodes = (current.get('map', {}).get('zones') or {}).get(str(zone), {}).get('nodes') or {}
    cleared = set((private.get('cleared') or {}).get(str(zone)) or ())
    layout = (private.get('zoneLayouts') or {}).get(str(zone)) or {}
    exits = set(layout.get('exits') or ())
    if layout.get('exit'):
        exits.add(layout['exit'])
    cursor_pos = current['player']['cursor'].get('position')
    cur_x = cursor_pos['x'] if isinstance(cursor_pos, dict) and type(cursor_pos.get('x')) is int else -1
    cur_key = (str(cursor_pos['x'] * 100 + cursor_pos['y'])
               if isinstance(cursor_pos, dict) and type(cursor_pos.get('x')) is int
               and type(cursor_pos.get('y')) is int else None)

    linked = loc_def.get('linkedNodeTypeData') or {}
    eff_types = {_NODE_TYPE_MAP[name] for name in (linked.get('effectiveNodeTypes') or []) if name in _NODE_TYPE_MAP}
    dist_min = int(loc_def.get('distanceMin') or 0)
    dist_max = int(loc_def.get('distanceMax') or 0)
    only_vert = bool(loc_def.get('onlyForVert'))

    pair = (private.get('ending23') or {}).get('roadPair') or {}

    def match(ignore_vert=False):
        out = []
        for key, node in sorted(nodes.items(), key=lambda kv: (kv[1]['pos']['x'], kv[1]['pos']['y'])):
            if (key in cleared or key == cur_key or key in exits
                    or (pair.get('zone') == zone and pair.get('battle') == key)
                    or any(f'{zone}/{key}' in (private.get(owner) or {}).get('events', {})
                           for owner in ('altEndingRoute', 'ending23'))):
                continue
            ntype = node.get('type')
            if ntype in _PROTECTED_TYPES:
                continue
            if eff_types and ntype not in eff_types:
                continue
            dx = node['pos']['x'] - cur_x
            if dx <= 0:
                continue
            if dist_min > 0 and dx < dist_min:
                continue
            if dist_max > 0 and dx > dist_max:
                continue
            if only_vert and not ignore_vert and not _has_vert_edge(node):
                continue
            out.append(key)
        return out

    candidates = match(ignore_vert=False)
    if not candidates and only_vert:
        # Compatibility route maps omit vertical edges on most columns; fall back
        # to matching forward nodes so vertical-edge totems stay usable offline.
        candidates = match(ignore_vert=True)
    return nodes, candidates, cur_x


def _apply_transform(node, eff_id, synergy, detail, zone, rng):
    if eff_id == 'rogue_3_totem_G_E2':
        node['type'] = 4096
        node.pop('stage', None)
    elif eff_id == 'rogue_3_totem_G_E4':
        node['type'] = 1024
        node.pop('stage', None)
    elif eff_id == 'rogue_3_totem_G_E6':
        node['type'] = 512 if synergy else 32
        node.pop('stage', None)
    elif eff_id == 'rogue_3_totem_B_E3':
        elites = sorted(s for s in (detail.get('stages') or {}) if s.startswith(f'ro3_e_{zone}_'))
        if elites:
            node['type'] = 2
            node['stage'] = rng.choice(elites)
    elif eff_id == 'rogue_3_totem_B_E5':
        node['type'] = 2048
        node.pop('stage', None)
    elif eff_id == 'rogue_3_totem_B_E7':
        node['type'] = 16
        node.pop('stage', None)


def use_normal_totem(current, detail, config, private, selected, targets, *, now=0, rng=None):
    """Execute an ordinary 2-piece (LOCATION + EFFECT) Sami totem declaration."""
    definitions = (config.get('totemBuff') or {}).get('totemBuffDatas') or {}
    loc_row = next((row for row in selected if (definitions.get(row.get('id')) or {}).get('pos') == 'LOCATION'), None)
    eff_row = next((row for row in selected if (definitions.get(row.get('id')) or {}).get('pos') == 'EFFECT'), None)
    if loc_row is None or eff_row is None:
        raise ValueError('密文宣告必须选择一块本因与一块效果密文板')
    loc_id, eff_id = loc_row['id'], eff_row['id']
    loc_def, eff_def = definitions[loc_id], definitions[eff_id]
    if loc_def.get('combineGroupName') != 'normal' or eff_def.get('combineGroupName') != 'normal':
        raise ValueError('该密文板组合不能以常规方式宣告')
    if private.get('battle') or private.get('preparedNode'):
        raise ValueError('不能在战斗准备或战斗中宣告密文')

    generator = rng or random.SystemRandom()
    nodes, candidates, cur_x = _valid_candidates(current, private, loc_def)
    if not candidates:
        raise ValueError('当前区域没有符合该本因密文板条件的节点')

    affixes = {loc_row.get('affix'), eff_row.get('affix')}
    extra_target = 1 if 'enchant_4' in affixes else 0

    if loc_def.get('isManual'):
        if not isinstance(targets, list) or len(targets) != 1 or targets[0] not in candidates:
            raise ValueError('手动本因密文板需要选择一个有效的目标节点')
        chosen = [targets[0]]
        if loc_id == 'rogue_3_totem_B_L6':
            primary = nodes[targets[0]]
            connected = {str(p['x'] * 100 + p['y']) for p in (primary.get('next') or [])}
            for k, n in nodes.items():
                if any(p['x'] == primary['pos']['x'] and p['y'] == primary['pos']['y'] for p in (n.get('next') or [])):
                    connected.add(k)
            for k in candidates:
                if k in connected and k not in chosen:
                    chosen.append(k)
        extra_cnt = _EXTRA_RANDOM_MANUAL.get(loc_id, 0) + extra_target
        if extra_cnt:
            pool = [k for k in candidates if k not in chosen]
            chosen.extend(generator.sample(pool, min(extra_cnt, len(pool))))
    else:
        if targets and isinstance(targets, list):
            chosen = [k for k in targets if k in candidates]
        else:
            chosen = []
        if not chosen:
            if loc_id == 'rogue_3_totem_B_L4':
                chosen = [k for k in candidates if nodes[k]['pos']['x'] == cur_x + 1] or list(candidates)
            elif loc_id in _AUTO_SAMPLE_LIMIT:
                limit = _AUTO_SAMPLE_LIMIT[loc_id] + extra_target
                chosen = generator.sample(candidates, min(limit, len(candidates)))
            else:
                chosen = list(candidates)
        elif extra_target:
            pool = [k for k in candidates if k not in chosen]
            if pool:
                chosen.append(generator.choice(pool))

    synergy = (loc_def.get('color') == eff_def.get('color')
               or 'ALL' in (loc_def.get('color'), eff_def.get('color')))

    # Consume pieces; enchant_1 preserves a piece once by consuming its affix.
    for row in (loc_row, eff_row):
        if row.get('affix') == 'enchant_1':
            row['affix'] = None
        else:
            row['used'] = True

    chaos_drop = 1
    if eff_id == 'rogue_3_totem_B_E1':
        chaos_drop = 3 if synergy else 2
    elif eff_id == 'rogue_3_totem_G_E4' and synergy:
        chaos_drop = 2
    if synergy and 'enchant_3' in affixes:
        chaos_drop += 1
    from .roguechaos import change as change_chaos
    change_chaos(current, config, -chaos_drop, rng=generator)

    prop = current['player']['property']
    hp = prop['hp']
    if synergy and 'enchant_2' in affixes and hp.get('max', 0) > 0:
        hp['current'] = min(hp['max'], hp['current'] + max(1, hp['max'] // 4))

    # Immediate effects per effect totem definition.
    if eff_id == 'rogue_3_totem_R_E7':
        heal = 2 * len(chosen)
        hp['current'] = min(hp['max'], hp['current'] + heal) if hp.get('max', 0) > 0 else hp['current'] + heal
    elif eff_id == 'rogue_3_totem_G_E7':
        prop['gold'] += 4 * len(chosen)
    elif synergy and eff_id in ('rogue_3_totem_R_E3', 'rogue_3_totem_B_E2', 'rogue_3_totem_B_E7'):
        hp['max'] += 2
        hp['current'] += 2

    zone = current['player']['cursor']['zone']
    stored = private.setdefault('samiTotemNodes', {})
    for key in chosen:
        node = nodes[key]
        _apply_transform(node, eff_id, synergy, detail, zone, generator)
        attach = node.setdefault('attach', [])
        if eff_id not in attach:
            attach.append(eff_id)
        stored.setdefault(f'{zone}/{key}', []).append({'effect': eff_id, 'synergy': synergy})

    return {'nodeIndex': list(chosen)}


def battle_buffs(current, private):
    """Apply declared node battle buffs (R_E1/R_E2/R_E4) for current node."""
    if current.get('game', {}).get('theme') != 'rogue_3' or not isinstance(private, dict):
        return []
    cursor = current['player']['cursor']
    pos = cursor.get('position')
    if not isinstance(pos, dict):
        return []
    entries = (private.get('samiTotemNodes') or {}).get(f"{cursor['zone']}/{pos['x'] * 100 + pos['y']}") or []
    result = []
    for entry in entries:
        eff = entry.get('effect')
        if eff == 'rogue_3_totem_R_E1':
            result.append(_buff('char_attribute_add', attack_speed=50))
        elif eff == 'rogue_3_totem_R_E2':
            result.append(_buff('char_attribute_mul', max_hp=0.5))
        elif eff == 'rogue_3_totem_R_E4':
            result.append(_buff('char_attribute_mul', respawn_time=-0.3))
    return result


def on_node_complete(current, detail, config, private, key, *, now=0, rng=None):
    """Apply pass-through node rewards from declared Sami totems once on clear."""
    if current.get('game', {}).get('theme') != 'rogue_3' or not isinstance(private, dict):
        return
    zone = current['player']['cursor']['zone']
    stored = private.get('samiTotemNodes')
    if not isinstance(stored, dict):
        return
    entries = stored.pop(f'{zone}/{key}', None)
    if not entries:
        return
    from .roguereliceffects import reward
    from .rogueimmediate import board
    generator = rng or random.SystemRandom()
    for entry in entries:
        effect = entry['effect'].removeprefix('rogue_3_totem_')
        synergy = entry.get('synergy')
        if effect in ('B_E3', 'B_E5', 'R_E7', 'G_E7') and not synergy:
            continue
        variants = ['a']
        if synergy and effect in ('R_E5', 'B_E4', 'B_E6'):
            variants = ['b']
        elif synergy and effect in ('G_E1', 'R_E6'):
            variants.append('b')
        for variant in variants:
            definition = detail['relics'].get(f'node_effect_{effect}_{variant}', {})
            for buff in definition.get('buffs') or []:
                if buff['key'] != 'totem_effect_reward':
                    continue
                data = board(buff)
                if data['id'] == 'pool_battle_only':
                    from .roguerewards import relic_pool, unlocked_relic_ids
                    from .rogueengine import add_relic
                    pool = [rid for rid in relic_pool(current, detail, unlocked_ids=unlocked_relic_ids(private))
                            if '_fight_' in rid]
                    if pool:
                        add_relic(current, detail, generator.choice(pool), now, module_config=config, rng=generator)
                else:
                    if effect == 'B_E6' and synergy:
                        data['count'] = max(0, data['count'] - current['module']['vision']['value'])
                    reward(current, detail, data, config)
