"""Native terminal event and actual run counts; no invented official rewards."""
from collections import Counter
from copy import deepcopy
from decimal import Decimal, ROUND_FLOOR


def prepare(current, private, *, now, success=False):
    game, player, inv = current['game'], current['player'], current['inventory']
    zone = player['cursor']['zone']
    portal = private.get('portal') or {}
    if (portal and zone == portal.get('zoneIndex')) or (game['theme'] == 'rogue_5' and private.get('skyReturn')):
        # The reserved portal map index is not a cleared main-story floor.
        # Failure inside it reports its actual host floor, just like rewards.
        from .rogueexp import reward_zone
        zone = reward_zone(current, private)
    band = next((r['id'] for r in inv['relic'].values() if '_band_' in r['id']), '')
    brief = {'level': player['property']['level'], 'success': int(success),
        'ending': player.get('toEnding', '') if success else '', 'failEnding': '',
        'theme': game['theme'], 'mode': game['mode'], 'predefined': game.get('predefined'),
        'band': band, 'startTs': game['start'], 'endTs': now, 'endZoneId': f'zone_{zone}',
        'modeGrade': game.get('modeGrade', 0), 'seed': '', 'activity': game.get('activity')}
    # A completed ending clears the current area. A failed run has not
    # cleared it. The black-tree route uses zone_7 for its alternate VI area.
    score_zone = zone
    if game['theme'] in ('rogue_2', 'rogue_3', 'rogue_4', 'rogue_5') and zone in (6, 7, 8):
        from .roguearea import growth_depth
        score_zone = growth_depth(current, private)
    if game['theme'] == 'rogue_6':
        from .rogueexp import reward_zone
        score_zone = min(6, reward_zone(current, private))
    passed_zones = max(0, score_zone if success else score_zone - 1)
    if game['theme'] == 'rogue_6':
        # Each completed cradle counts as one extra floor, capped at six.
        extra = (private.get('scoreLedger') or {}).get('cradles', 0)
        if type(extra) is int and extra > 0:
            passed_zones = min(6, passed_zones + extra)
    if game['theme'] == 'rogue_4':
        # Only a completed and returned 诡谲断章 contributes an extra floor.
        extra = (private.get('scoreLedger') or {}).get('extraFloors', 0)
        if type(extra) is int and extra > 0:
            passed_zones = min(7, passed_zones + extra)
    record = {'cntZone': passed_zones, 'relicList': [r['id'] for r in inv['relic'].values()],
        'capsuleList': [], 'activeToolList': [inv['trap']['id']] if inv.get('trap') else [],
        'charBuff': list(dict.fromkeys(b for c in current['troop']['chars'].values() for b in c.get('charBuff', []))),
        'squadBuff': deepcopy(current.get('buff', {}).get('squadBuff', [])), 'totemList': [],
        'exploreToolList': [v.get('id', k) for k, v in inv.get('exploreTool', {}).items()],
        'fragmentList': [], 'copperCounter': {}, 'legacyList': [],
        'scrapCounter': dict(Counter(s['id'] for s in ((current.get('module') or {}).get('scrap') or {}).get('inventory', {}).values()))}
    modules = current.get('module') or {}
    if game['theme'] == 'rogue_5':
        bag = (modules.get('copper') or {}).get('bag') or {}
        record['copperCounter'] = dict(Counter(coin['id'] for coin in bag.values()))
    elif game['theme'] == 'rogue_4':
        fragments = (modules.get('fragment') or {}).get('fragments') or {}
        record['fragmentList'] = [entry['id'] for entry in fragments.values() if not entry.get('used')]
    elif game['theme'] == 'rogue_3':
        pieces = (modules.get('totem') or {}).get('totemPiece') or []
        record['totemList'] = [entry['id'] for entry in pieces if not entry.get('used')]
    result = {'brief': brief, 'record': record}
    private['endingResult'] = deepcopy(result)
    player['state'] = 'PENDING'
    player['pending'] = [{'type': 'GAME_SETTLE', 'content': {'result': result}}]
    private.pop('vehicleArrival', None)
    return result


def record_victory(record, detail, brief, grade):
    ending = brief['ending']
    counts = record.setdefault('endingCnt', {}).setdefault('NORMAL', {})
    counts[ending] = counts.get(ending, 0) + 1
    band = brief.get('band')
    if (detail.get('items', {}).get(band) or {}).get('type') != 'BAND':
        return
    group = (detail.get('bandRef', {}).get(band) or {}).get('normalBandId') or band
    wins = record.setdefault('bandCnt', {}).setdefault(group, {})
    grades = record.setdefault('bandGrade', {}).setdefault(group, {})
    wins[ending] = wins.get(ending, 0) + 1
    grades[ending] = max(grade, grades.get(ending, 0))


def growth_award(user, detail, private, brief, score):
    """Return a capped BP transition; local score may still undercount."""
    from .mailcore import load_roguelike_topic
    theme = brief['theme']
    bp = user['rlv2']['outer'][theme]['bp']
    before = bp.get('point')
    if type(before) is not int or before < 0 or type(score) is not int or score < 0:
        raise ValueError('肉鸽成长点或分数无效，未修改主题进度')
    table = load_roguelike_topic()
    custom = (table.get('customizeData') or {}).get(theme) or {}
    nodes = (custom.get('commonDevelopment') or custom).get('developments') or {}
    unlocked = set(private.get('outerUnlocked') or [])
    percent = 0
    for node_id in unlocked:
        node = nodes.get(node_id) or {}
        for display in node.get('buffDisplayInfo') or []:
            if display.get('displayType') == 'display_grow_point':
                value = display.get('displayNum')
                if type(value) in (int, float) and 0 <= value <= 100:
                    percent += value
    if theme in ('rogue_5', 'rogue_6'):
        grade = brief.get('modeGrade', 0)
        for threshold, index in ((3, 1), (6, 2), (9, 3)):
            if type(grade) is int and grade >= threshold and f'{theme}_difficulty_{index}' in unlocked:
                percent += 2
    raw = int((Decimal(score) * (Decimal(100) + Decimal(str(percent))) / Decimal(100))
              .to_integral_value(rounding=ROUND_FLOOR))
    levels = [row.get('tokenNum') for row in detail.get('milestones') or []
              if type(row.get('tokenNum')) is int and row['tokenNum'] >= 0]
    if not levels:
        raise ValueError('主题成长等级缺少上限，未修改主题进度')
    cap = max(levels)
    # Existing over-cap balances are never decreased.
    after = max(before, min(cap, before + raw))
    return {'cnt': after - before, 'from': before, 'to': after}


def response(user, current, detail, private, *, now):
    result = private.get('endingResult') or prepare(current, private, now=now)
    brief = result['brief']
    counts = Counter()
    for zone, cleared in private.get('cleared', {}).items():
        nodes = current['map']['zones'].get(zone, {}).get('nodes', {})
        for key in set(cleared):
            node = nodes.get(key, {})
            if node.get('stage'):
                counts[node.get('type')] += 1
    # Scores are reconstructed from observed events, so historical saves and
    # not-yet-instrumented special paths can undercount. No BP is granted here.
    ledger = private.get('scoreLedger') or {}
    has_ledger = isinstance(ledger, dict) and 'startedWithRun' in ledger
    battle_rows = ledger.get('battles') if has_ledger else None
    if isinstance(battle_rows, dict):
        counts = Counter({kind: max(0, int(battle_rows.get(str(kind), 0)))
                          for kind in (1, 2, 4)})
    steps = max(0, int(ledger.get('steps', 0))) if has_ledger else sum(
        len(set(v)) for v in private.get('cleared', {}).values())
    recruits = max(0, int(ledger.get('recruits', 0))) if has_ledger else 0
    upgrades = max(0, int(ledger.get('promotions', 0))) if has_ledger else 0
    items = max(0, int(ledger.get('items', 0))) if has_ledger else 0
    record = {'cntZone': result['record']['cntZone'], 'cntBattle': sum(counts.values()),
        'cntBattleElite': counts[2], 'cntBattleBoss': counts[4],
        'cntArrivedNode': steps, 'cntRecruitChar': recruits, 'cntUpgradeChar': upgrades}
    point = user['rlv2']['outer'][brief['theme']].get('bp', {}).get('point', 0)
    bp = {'cnt': 0, 'from': point, 'to': point}
    factor = 1
    for row in detail.get('difficulties') or []:
        if (row.get('modeDifficulty') == brief.get('mode')
                and row.get('grade') == brief.get('modeGrade')
                and isinstance(row.get('scoreFactor'), (int, float))):
            factor = row['scoreFactor']
            break
    floors = (0, 40, 80, 150, 270, 400, 550) if brief['theme'] == 'rogue_6' else (
        (0, 30, 80, 150, 270, 400, 550) if brief['theme'] == 'rogue_1'
        else (0, 30, 80, 150, 270, 400, 550, 650))
    floor_count = max(0, min(int(record['cntZone']), len(floors) - 1))
    # Native EndingStatsType ordering is crossed, arrived, normal, elite,
    # boss, items, recruitment; TYPE_SCORE is the unscaled contribution.
    detail_rows = [[record['cntZone'], floors[floor_count]], [steps, steps],
                   [counts[1], counts[1] * 10], [counts[2], counts[2] * 20],
                   [counts[4], counts[4] * 30], [items, items * 5],
                   [recruits, recruits * 2]]
    base_score = sum(row[1] for row in detail_rows)
    score = int((Decimal(base_score) * Decimal(str(factor))).to_integral_value(rounding=ROUND_FLOOR))
    return {'game': {'brief': {k: brief[k] for k in ('success', 'ending', 'theme', 'mode', 'band', 'level')},
        'record': record, 'score': {'detail': detail_rows, 'scoreFactor': factor, 'score': score, 'buff': 0,
            'bp': deepcopy(bp), 'gp': 0, 'accumulation': [0, 0]}, 'monthTeam': None, 'challenge': None},
        'outer': {'mission': {'before': [], 'after': []},
            **{k: deepcopy(bp) for k in ('missionBp', 'relicBp', 'totemBp', 'fragmentBp', 'copperBp')},
            **{k: [] for k in ('relicUnlock', 'totemUnlock', 'fragmentUnlock', 'copperUnlock', 'scrapUnlock', 'spOperatorInfo', 'items')}, 'gp': 0}}
