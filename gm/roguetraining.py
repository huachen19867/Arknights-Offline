"""Resolve the table's immediate training voucher and its specific char buff."""


def training_tickets(detail):
    result = {}
    for rid, definition in detail.get('relics', {}).items():
        for buff in definition.get('buffs', []):
            if buff.get('key') != 'immediate_reward':
                continue
            board = {b['key']: b.get('valueStr') for b in buff.get('blackboard', [])}
            ticket_id = board.get('id')
            if ticket_id in detail.get('upgradeTickets', {}) and ticket_id.endswith('_from_relic'):
                result[ticket_id] = rid
    return result


def ticket_buffs(detail, ticket_id):
    relic_id = training_tickets(detail).get(ticket_id)
    if not relic_id:
        return []
    return [bid for bid, definition in detail.get('charBuffData', {}).items()
            if definition.get('iconId') == relic_id and definition.get('buffType') == 'FROM_RELIC']


def repair_rewards(current, detail, *, now):
    """Backfill missing rewards only for actual held, unused training relics.

    Existing completed vouchers count as issued too: no replay/duplicate award.
    This repairs pre-fix acquisitions without granting arbitrary held items.
    """
    from .rogueengine import add_ticket
    tickets = current['inventory']['recruit']
    for ticket_id, relic_id in training_tickets(detail).items():
        owned = [(index, r) for index, r in current['inventory']['relic'].items()
                 if r['id'] == relic_id]
        issued = [t for t in tickets.values() if t['id'] == ticket_id]
        owned_indices = {index for index, _ in owned}
        linked = {t.get('_relicIndex') for t in issued
                  if isinstance(t.get('_relicIndex'), str)
                  and t['_relicIndex'] in owned_indices}
        # Legacy unlinked vouchers remain ambiguous. Count them as issued,
        # matching used relics first, to avoid creating duplicate vouchers.
        unlinked = sum(1 for t in issued if not isinstance(t.get('_relicIndex'), str))
        unmatched = [(index, relic) for index, relic in owned if index not in linked]
        unmatched.sort(key=lambda row: (not bool(row[1].get('used')), row[0]))
        for index, relic in unmatched[unlinked:]:
            if not relic.get('used'):
                key = add_ticket(current, ticket_id, now, source='relic')
                tickets[key]['_relicIndex'] = index


def consume_training(current, detail, ticket):
    relic_id = training_tickets(detail).get(ticket['id'])
    if relic_id:
        index = ticket.get('_relicIndex')
        if index is not None:
            relic = current['inventory']['relic'].get(index)
            if isinstance(relic, dict) and relic.get('id') == relic_id and not relic.get('used'):
                relic['used'] = True
            # A linked source may have been exchanged; never consume another
            # instance merely because it has the same relic ID.
            return
        for relic in current['inventory']['relic'].values():
            if relic['id'] == relic_id and not relic.get('used'):
                relic['used'] = True
                break


def defer_stranded_recruit(user):
    """Preserve an invisible relic voucher and unblock its stranded map."""
    from copy import deepcopy
    current = (user.get('rlv2') or {}).get('current') or {}
    player = current.get('player') or {}
    queue = player.get('pending') or []
    if (player.get('state') not in ('PENDING', 'WAIT_MOVE') or len(queue) != 1
            or queue[0].get('type') != 'RECRUIT'):
        return False
    key = ((queue[0].get('content') or {}).get('recruit') or {}).get('ticket')
    ticket = ((current.get('inventory') or {}).get('recruit') or {}).get(key)
    if not isinstance(ticket, dict) or ticket.get('from') != 'relic' or ticket.get('state') != 1:
        return False
    private = user.setdefault('_rogueOffline', {})
    if private.get('deferredRelicRecruit'):
        raise ValueError('已有暂存招募券，未覆盖原记录')
    private['deferredRelicRecruit'] = {'key': key, 'ticket': deepcopy(ticket),
                                      'pending': deepcopy(queue[0])}
    ticket['state'] = 0
    ticket['list'] = []
    player['pending'] = []
    player['state'] = 'WAIT_MOVE'
    return True


def _can_open_relic_ticket(current):
    player = current.get('player') or {}
    if player.get('state') == 'NONE':
        return False
    return not any(p['type'] in ('BATTLE', 'RECRUIT', 'GAME_SETTLE', 'DRAW_COPPER', 'CHANGE_COPPER',
                                 'SACRIFICE', 'EXPEDITION', 'GILD_COPPER', 'DICE', 'PREDICT',
                                 'ALCHEMY', 'ALCHEMY_REWARD', 'USE_STASHED_TICKET')
                   or p['type'].startswith('GAME_INIT_')
                   for p in (player.get('pending') or []))


def resume_deferred_ticket(current, private, *, has_candidates):
    """Resume the exact saved voucher only at a caller-proven UI callback."""
    from copy import deepcopy
    if not _can_open_relic_ticket(current):
        return None
    saved = private.get('deferredRelicRecruit') if isinstance(private, dict) else None
    if not isinstance(saved, dict):
        return None
    key, original = saved.get('key'), saved.get('ticket')
    pending = saved.get('pending')
    if not isinstance(key, str) or not isinstance(original, dict) or not isinstance(pending, dict):
        return None
    ticket = ((current.get('inventory') or {}).get('recruit') or {}).get(key)
    if (not isinstance(ticket, dict) or original.get('state') != 1
            or original.get('from') != 'relic' or ticket.get('state') != 0
            or ticket.get('list') != [] or pending.get('type') != 'RECRUIT'
            or ((pending.get('content') or {}).get('recruit') or {}).get('ticket') != key):
        return None
    # Anything else changed since deferral: retain it for diagnosis rather than
    # restoring an unrelated or already consumed voucher.
    if ({k: v for k, v in ticket.items() if k not in ('state', 'list')} !=
            {k: v for k, v in original.items() if k not in ('state', 'list')}):
        return None
    if not has_candidates(ticket):
        return None
    previous = private.get('restoredRelicRecruit')
    if previous is not None:
        history = private.get('restoredRelicRecruitHistory', [])
        if not isinstance(previous, dict) or not isinstance(history, list):
            return None
        private['restoredRelicRecruitHistory'] = [*history, deepcopy(previous)]
    private['restoredRelicRecruit'] = deepcopy(saved)
    del private['deferredRelicRecruit']
    return key


def next_ticket(current, detail, *, has_candidates, private=None):
    """Auto-open usable relic vouchers; retain any empty voucher as CREATE.

    PC's active-recruit recovery opens every ACTIVE voucher before consulting
    its candidate list. Do not activate training until the real recruit filter
    finds a target. Retaining the same CREATE ticket allows a later recruit to
    make it usable, without consuming the relic or issuing a second voucher.
    """
    if not _can_open_relic_ticket(current):
        return None
    deferred = (private or {}).get('deferredRelicRecruit') if isinstance(private, dict) else None
    deferred_key = deferred.get('key') if isinstance(deferred, dict) else None
    if deferred and not isinstance(deferred_key, str):
        return None
    for key, ticket in current['inventory']['recruit'].items():
        if key == deferred_key:
            continue
        if ticket.get('from') != 'relic' or ticket['state'] != 0:
            continue
        if not has_candidates(ticket):
            continue
        return key
    return None
