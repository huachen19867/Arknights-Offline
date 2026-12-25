"""Transaction-local acquisition ledger for future end-of-run scoring.

Stores only what was observed from the current run; historical saves get an
explicit partial baseline. Never edits the native playerDataDelta or awards BP.
"""
from copy import deepcopy


def _initial(current):
    player = (current or {}).get('player') or {}
    return player.get('state') == 'INIT' or any(
        isinstance(row, dict) and str(row.get('type', '')).startswith('GAME_INIT_')
        for row in player.get('pending') or [])


def _snapshot(current):
    inv = current.get('inventory') or {}
    result = {}
    for key, row in (inv.get('relic') or {}).items():
        if isinstance(row, dict) and isinstance(row.get('id'), str):
            result['relic:' + str(key)] = [row['id'], row.get('ts')]
    if current.get('game', {}).get('theme') == 'rogue_6':
        scrap = ((current.get('module') or {}).get('scrap') or {}).get('inventory') or {}
        for key, row in scrap.items():
            if isinstance(row, dict) and isinstance(row.get('id'), str):
                result['scrap:' + str(key)] = [row['id'], row.get('ts')]
    trap = inv.get('trap')
    if (isinstance(trap, dict) and isinstance(trap.get('id'), str)
            and type(trap.get('count')) is int and trap['count'] > 0):
        result['trap'] = [trap['id'], trap.get('ts')]
    return result


def initialize(current, private, *, complete):
    if 'scoreLedger' in private:
        return
    # Do not retroactively treat completed tickets in a legacy run as new.
    receipts = []
    for key, ticket in ((current.get('inventory') or {}).get('recruit') or {}).items():
        if (isinstance(ticket, dict) and ticket.get('state') == 2
                and isinstance(ticket.get('result'), dict)):
            receipts.append(str(key) + ':' + str(ticket.get('id')) + ':' + str(ticket.get('ts')))
    private['scoreLedger'] = {'version': 1, 'startedWithRun': bool(complete),
        'items': 0, 'recruits': 0, 'promotions': 0, 'steps': 0,
        'battles': {'1': 0, '2': 0, '4': 0},
        'lastTraceLength': len((current.get('player') or {}).get('trace') or []),
        'lastItems': _snapshot(current), 'recruitReceipts': sorted(receipts)}


def observe(before, current, private, *, path=None, before_private=None):
    if not isinstance(current, dict) or not (current.get('game') or {}).get('theme'):
        return
    initialize(before or current, private, complete=False)
    ledger = private['scoreLedger']
    last = ledger.get('lastItems') or {}
    now = _snapshot(current)
    init = _initial(before) or _initial(current)
    # Black Tree Sea explicitly excludes all initial carry. Other themes'
    # initial handling still needs verification; don't count squad identities.
    theme = current['game']['theme']
    for key, value in now.items():
        if last.get(key) == value or (theme == 'rogue_6' and init):
            continue
        if key.startswith('relic:') and '_band_' in value[0]:
            continue
        ledger['items'] += 1
    ledger['lastItems'] = deepcopy(now)
    receipts = set(ledger.get('recruitReceipts') or [])
    for key, ticket in ((current.get('inventory') or {}).get('recruit') or {}).items():
        if not isinstance(ticket, dict) or ticket.get('state') != 2 or not isinstance(ticket.get('result'), dict):
            continue
        receipt = str(key) + ':' + str(ticket.get('id')) + ':' + str(ticket.get('ts'))
        if receipt in receipts:
            continue
        receipts.add(receipt)
        if theme == 'rogue_6' and (init or ticket.get('from') == 'initial'):
            continue
        ledger['recruits'] += 1
        if ticket['result'].get('isUpgrade'):
            ledger['promotions'] += 1
    ledger['recruitReceipts'] = sorted(receipts)

    trace = (current.get('player') or {}).get('trace') or []
    old_trace = ((before or {}).get('player') or {}).get('trace') or []
    previous_trace_length = ledger.get('lastTraceLength', len(old_trace))
    if isinstance(trace, list) and type(previous_trace_length) is int:
        ledger['steps'] = ledger.get('steps', 0) + max(0, len(trace) - previous_trace_length)
        ledger['lastTraceLength'] = len(trace)
    # An accepted battleFinish consumes its own in-flight battle and
    # records the authenticated fingerprint. Retried finishes lack this pair.
    old_private = before_private or {}
    battle = old_private.get('battle') or {}
    if path == '/rlv2/battleFinish' and battle and not private.get('battle'):
        old_receipts = set(old_private.get('settlements') or [])
        receipts = set(private.get('settlements') or [])
        node_type = battle.get('nodeType')
        # PRTS documents that Black-flow Tree Sea's 混沌源阶理论 is
        # excluded from the leader-battle score even when entered as a boss.
        excluded = (theme == 'rogue_6' and node_type == 4
                    and battle.get('stageId') == 'ro6_b_5')
        if receipts - old_receipts and node_type in (1, 2, 4) and not excluded:
            counters = ledger.setdefault('battles', {'1': 0, '2': 0, '4': 0})
            key = str(node_type)
            counters[key] = counters.get(key, 0) + 1
