"""Native retained recruitment tickets; table maps normal to candle tickets."""


def candle_cost_add(current):
    game = current['game']
    if game['theme'] != 'rogue_5':
        return 0
    return -1 if game.get('mode') == 'NORMAL' and game.get('modeGrade', 0) >= 17 else -2


def ensure(current, detail=None):
    inv = current['inventory']
    for member, wire in (('stashedRecruit', 'stashRecruit'), ('stashedRecruitLimit', 'stashRecruitLimit')):
        if wire in inv:
            saved = inv.pop(wire)
            if inv.get(member) is None:
                inv[member] = saved
    if inv.get('stashedRecruit') is None:
        inv['stashedRecruit'] = []
    game = current.get('game') or {}
    if not isinstance(inv['stashedRecruit'], list) or not all(isinstance(item, str) for item in inv['stashedRecruit']):
        raise ValueError('留存券存档格式无效')
    limit = inv.get('stashedRecruitLimit')
    if game.get('theme') == 'rogue_5':
        if detail is None:
            from .mailcore import load_roguelike_topic
            detail = load_roguelike_topic()['details']['rogue_5']
        const = detail['gameConst']
        if type(limit) is not int or limit < const['recruitStashMinNum']:
            from .rogueimmediate import board, reward_count
            high = game.get('mode') == 'NORMAL' and game.get('modeGrade', 0) >= 11
            limit = const['recruitStashMinNum'] if high else 3
            for owned in (inv.get('relic') or {}).values():
                for buff in detail['relics'].get(owned['id'], {}).get('buffs', []):
                    values = board(buff)
                    if (buff['key'] == 'immediate_reward' and values.get('trig_type') in (None, 'GAIN')
                            and detail['items'].get(values.get('id'), {}).get('type') == 'STASH_RECRUIT_LIMIT'):
                        limit += reward_count(values) * owned.get('count', 1)
        inv['stashedRecruitLimit'] = min(const['recruitStashMaxNum'], max(const['recruitStashMinNum'], limit))
    elif type(limit) is not int or limit < 0:
        inv['stashedRecruitLimit'] = 3
    return inv


def repair(current, detail=None):
    inv = current.get('inventory')
    if not isinstance(inv, dict) or (current.get('game') or {}).get('theme') not in ('rogue_5', 'rogue_6'):
        return False
    imported = 'stashRecruit' in inv or 'stashRecruitLimit' in inv
    previous = inv.get('stashedRecruit'), inv.get('stashedRecruitLimit')
    ensure(current, detail)
    changed = imported or previous != (inv['stashedRecruit'], inv['stashedRecruitLimit']) or type(previous[1]) is not int
    player = current.get('player') or {}
    queue = player.get('pending') or []
    for entry in queue:
        if entry.get('type') == 'USE_STASHED_TICKET':
            event = entry['content']['useStashedTicket']
            if (type(event.get('recruitCostAdd')) is not int or
                    (current['game']['theme'] == 'rogue_5' and event['recruitCostAdd'] != candle_cost_add(current))):
                event['recruitCostAdd'] = candle_cost_add(current)
                changed = True
    if queue and queue[0]['type'] == 'RECRUIT':
        key = queue[0]['content']['recruit']['ticket']
        ticket = inv.get('recruit', {}).get(key)
        if ticket and ticket.get('state') == 1:
            if ticket.get('index') != key:
                ticket['index'] = key
                changed = True
            if player.get('state') == 'WAIT_MOVE' and ticket.get('from') != 'initial':
                player['state'] = 'PENDING'
                changed = True
    return changed


def zone_tickets(current, detail, rng):
    from .rogueimmediate import board, reward_count
    from .roguerewards import class_ticket_pool
    inv = ensure(current, detail)
    mapping = detail['stashableTickets']
    for owned in inv['relic'].values():
        if owned.get('used'):
            continue
        for buff in detail['relics'].get(owned['id'], {}).get('buffs', []):
            if buff['key'] != 'zone_into_reward_stash_recruit':
                continue
            values = board(buff)
            pool = class_ticket_pool(current, detail)
            if values['id'] == 'pool_recruit_spband':
                pool = [key + '_sp' for key in pool]
            elif values['id'] == 'pool_recruit_band_23_2':
                pool = sorted(key for key in mapping if len(detail['recruitTickets'][key]['professionList']) > 1)
            choices = [mapping[key]['stashedTicketId'] for key in pool if key in mapping]
            for _ in range(reward_count(values)):
                if len(inv['stashedRecruit']) >= inv['stashedRecruitLimit']:
                    return
                inv['stashedRecruit'].append(rng.choice(choices))


def stash(current, detail, index):
    inv = ensure(current, detail)
    queue = current['player']['pending']
    ticket = inv['recruit'].get(index) if isinstance(index, str) else None
    if (not queue or queue[0]['type'] != 'RECRUIT' or not ticket
            or queue[0]['content']['recruit']['ticket'] != index or ticket['state'] != 1):
        raise ValueError('只能留存当前正在使用的招募券')
    definition = (detail.get('stashableTickets') or {}).get(ticket['id'])
    if not definition or ticket.get('from') in ('initial', 'stash'):
        raise ValueError('初始招募和已取出的留存券不能留存')
    if len(inv['stashedRecruit']) >= inv['stashedRecruitLimit']:
        raise ValueError('留存招募券已达到上限')
    stored = definition['stashedTicketId']
    if stored not in detail.get('recruitTickets', {}):
        raise ValueError('留存券缺少真实招募定义')
    inv['stashedRecruit'].append(stored)
    ticket.update(state=2, list=[], result=None)
    queue.pop(0)


def open_stash(current, *, count=None):
    inv = ensure(current)
    if not inv['stashedRecruit']:
        raise ValueError('没有可用的留存招募券')
    amount = len(inv['stashedRecruit']) if count is None else count
    current['player']['pending'].insert(0, {
        'type': 'USE_STASHED_TICKET', 'content': {
            'useStashedTicket': {'count': amount, 'recruitCostAdd': candle_cost_add(current)}}})
    current['player']['state'] = 'PENDING'


def use(current, detail, ticket_id, *, now):
    inv = ensure(current)
    queue = current['player']['pending']
    if not queue or queue[0]['type'] != 'USE_STASHED_TICKET':
        raise ValueError('请在安全的角落或险路尽头取出留存券')
    event = queue[0]['content']['useStashedTicket']
    if event['count'] <= 0 or ticket_id not in inv['stashedRecruit']:
        raise ValueError('该留存券不存在或已取出')
    if ticket_id not in detail.get('recruitTickets', {}):
        raise ValueError('留存招募定义不存在')
    from .rogueengine import add_ticket
    key = add_ticket(current, ticket_id, now, source='stash')
    inv['stashedRecruit'].remove(ticket_id)
    event['count'] -= 1
    if event['count'] == 0 or not inv['stashedRecruit']:
        queue.pop(0)
    return key
