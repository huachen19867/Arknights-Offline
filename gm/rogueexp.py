"""Current tree-sea floor rewards, from the archived PRTS battle table."""
from decimal import Decimal, ROUND_FLOOR

_NORMAL = {1: (10, 1), 2: (12, 2), 3: (13, 2), 4: (15, 2), 5: (20, 2), 6: (20, 5)}
_ELITE = {1: (12, 2), 2: (18, 2), 3: (25, 3), 4: (30, 3), 5: (36, 5), 6: (36, 5)}
_BOSS = {3: (32, 5), 5: (50, 8), 6: (70, 8)}
EXP_NODES = ('rogue_6_outbuff_3', 'rogue_6_outbuff_27', 'rogue_6_outbuff_42')

# PRTS 傀影与猩红孤钻「作战指挥经验值及源石锭数量」, indexed from floor I.
_CASTLE_NORMAL = ((10, 3), (12, 3), (16, 3), (20, 4), (25, 4), (25, 4))
_CASTLE_ELITE = ((12, 4), (18, 4), (24, 5), (30, 5), (38, 6), (45, 6))
_CASTLE_SPECIAL = {
    'ro1_t_1': (3, 1), 'ro1_t_2': (6, 2), 'ro1_t_3': (7, 3), 'ro1_t_4': (9, 5),
    'ro1_ev_1': (40, 10), 'ro1_ev_2': (24, 5), 'ro1_ev_3': (32, 7),
    'ro1_ev_4': (24, 5), 'ro1_ev_5': (32, 7),
}


def phantom_rewards(current, detail, private, active):
    floor = current['player']['cursor']['zone']
    stage = active['stageId']
    kind = active['nodeType']
    if stage in _CASTLE_SPECIAL:
        exp, gold = _CASTLE_SPECIAL[stage]
    elif kind == 32 and stage.startswith(('ro1_n_1_', 'ro1_e_1_')):
        exp, gold = _CASTLE_ELITE[0]  # 沉睡石像
    elif kind == 4:
        # No published floor VI boss payout in this table. Preserve the old base there.
        exp, gold = {3: (32, 6), 5: (50, 7)}.get(floor, (3, 5))
    else:
        elite = kind == 2 or detail['stages'][stage].get('isElite')
        exp, gold = (_CASTLE_ELITE if elite else _CASTLE_NORMAL)[floor - 1]
    factor = Decimal('1.2') if 'outbuff_27' in private.get('outerUnlocked', ()) else Decimal(1)
    for owned in current['inventory']['relic'].values():
        if owned.get('used'):
            continue
        for buff in detail['relics'].get(owned['id'], {}).get('buffs') or ():
            bkey = buff.get('key')
            fields = {v['key']: v['value'] if v.get('valueStr') is None else v['valueStr']
                      for v in buff['blackboard']}
            if bkey == 'up_reward':
                if fields.get('id') == 'rogue_1_exp' and fields.get('mask') == 'battle':
                    factor *= 1 + Decimal(str(fields['up']))
            elif bkey == 'node_extra_exp':
                if kind == 4 and fields.get('node') == 'BATTLE_BOSS':
                    factor *= 1 + Decimal(str(fields['ratio']))
    # Offline rule requested by owner: unified 2x base battle gold payout.
    return int((exp * factor).to_integral_value(rounding=ROUND_FLOOR)), gold * 2


def base_rewards(zone, node_type):
    rows = _BOSS if node_type == 4 else _ELITE if node_type == 2 else _NORMAL
    if zone not in rows:
        raise ValueError('该区域战斗奖励尚无已核实配置')
    return rows[zone]


def reward_zone(current, private):
    """Resolve a gold portal's host floor instead of its reserved map index.

    Its selected battle stages already come from that host floor. Reusing the
    host's ordinary rewards is explicit offline compatibility, not a published
    special-zone scoring formula.
    """
    zone = current['player']['cursor']['zone']
    if (current.get('game', {}).get('theme') == 'rogue_6' and zone == 7
            and (private.get('ending4Route') or {}).get('zone') == 7):
        # zone_7 is the alternate sixth area, not a seventh visited floor.
        # PRTS labels it (VI), but has no separate reward row for it. Reuse
        # the existing sixth-area rewards as an explicit offline policy.
        return 6
    sky = private.get('skyReturn') or {}
    if current.get('game', {}).get('theme') == 'rogue_5' and sky.get('skyZoneIndex') == zone:
        return sky['origin']['zone']
    portal = private.get('portal') or {}
    if portal and zone == portal.get('zoneIndex'):
        return portal.get('origin', {}).get('zone', zone)
    return zone


def _classic_outer_exp_percent(theme, private):
    unlocked = set((private or {}).get('outerUnlocked') or [])
    if not unlocked:
        return 0
    from .mailcore import load_roguelike_topic
    custom = (load_roguelike_topic().get('customizeData') or {}).get(theme) or {}
    definitions = (custom.get('commonDevelopment') or custom).get('developments') or {}
    pct = 0
    for node_id in unlocked:
        definition = definitions.get(node_id) or {}
        if definition.get('effectType') not in (None, 'BUFF'):
            continue
        for row in definition.get('buffDisplayInfo') or []:
            if row.get('displayType') == 'display_exp':
                val = row.get('displayNum')
                if isinstance(val, (int, float)) and val > 0:
                    pct += int(val)
    return pct


def gain(current, private, node_type, *, normal_pursuit=False, detail=None):
    if normal_pursuit:
        return 0
    theme = current['game']['theme']
    if theme != 'rogue_6':
        raw_zone = reward_zone(current, private) if (current.get('player') or {}).get('cursor') else 1
        zone = max(1, min(6, int(raw_zone or 1)))
        if node_type == 4:
            exp = _BOSS.get(zone, (50, 8))[0]
        elif node_type == 2:
            exp = _CASTLE_ELITE[zone - 1][0]
        else:
            exp = _CASTLE_NORMAL[zone - 1][0]
        factor = Decimal(1) + Decimal(_classic_outer_exp_percent(theme, private)) / Decimal(100)
        if theme == 'rogue_4':
            from .roguesarkaz import active_inspiration
            factor *= {'F_15': Decimal('1.25'), 'F_16': Decimal('1.5')}.get(active_inspiration(current), 1)
        if isinstance(detail, dict):
            exp_id = f'{theme}_exp'
            for owned in (current.get('inventory', {}).get('relic') or {}).values():
                if not isinstance(owned, dict) or owned.get('used'):
                    continue
                for buff in (detail.get('relics', {}).get(owned.get('id')) or {}).get('buffs') or ():
                    if buff.get('key') != 'up_reward':
                        continue
                    fields = {v['key']: v['value'] if v.get('valueStr') is None else v['valueStr']
                              for v in buff.get('blackboard') or ()}
                    if fields.get('id') == exp_id and fields.get('mask') == 'battle':
                        up = fields.get('up')
                        if type(up) in (int, float) and -1 <= up < float('inf'):
                            factor *= Decimal(1) + Decimal(str(up))
        return int((Decimal(exp) * factor).to_integral_value(rounding=ROUND_FLOOR))
    exp, _ = base_rewards(reward_zone(current, private), node_type)
    unlocked = private.get('outerUnlocked', [])
    multiplier = Decimal('1.1') ** sum(key in unlocked for key in EXP_NODES)
    return int((Decimal(exp) * multiplier).to_integral_value(rounding=ROUND_FLOOR))
