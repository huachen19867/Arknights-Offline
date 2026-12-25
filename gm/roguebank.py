"""Investment and withdrawals, persisted per theme, without database IO.

PRTS tree-sea rules: cumulative deposits unlock withdrawal at 15; withdrawal
cost grows 1..7 and stops after 12 per node. Investment interruption probability
is unpublished; this offline implementation does not randomly lock deposits.
Tree-Sea withdrawals credit the full reserve debit per the owner's preference;
the public rule instead describes one coin received per withdrawal.
"""
from copy import deepcopy


def reconcile_rewards(bank, detail):
    """Record earned investment milestones without altering balances."""
    if not isinstance(bank, dict) or not isinstance(detail, dict):
        raise ValueError('投资奖励数据无效')
    mode = (detail.get('gameConst') or {}).get('bankRewardCountType')
    key = {'TOTAL_SUM': 'totalPut', 'HIGHEST_RECORD': 'record'}.get(mode)
    if key is None:
        raise ValueError('投资奖励计算方式尚未支持')
    count = bank.get(key)
    if type(count) is not int or count < 0:
        raise ValueError('投资奖励累计数值无效')
    rows = detail.get('bankRewards') or []
    reward = bank.get('reward')
    if not isinstance(rows, list) or not isinstance(reward, dict):
        raise ValueError('投资奖励记录无效')
    earned = []
    for row in rows:
        if (not isinstance(row, dict) or not isinstance(row.get('rewardId'), str)
                or type(row.get('unlockGoldCnt')) is not int or row['unlockGoldCnt'] < 0):
            raise ValueError('投资奖励配置无效')
        if count >= row['unlockGoldCnt'] and row['rewardId'] not in reward:
            earned.append(row['rewardId'])
    for reward_id in earned:
        reward[reward_id] = 1
    return earned


def snapshot(user, current, private):
    theme = current['game']['theme']
    bank = user.get('rlv2', {}).get('outer', {}).get(theme, {}).get('bank')
    if not isinstance(bank, dict):
        raise ValueError('当前主题缺少投资存档')
    for key in ('current', 'record', 'totalPut'):
        if type(bank.get(key)) is not int or bank[key] < 0:
            raise ValueError('投资存档数值无效')
    private['bankSnapshot'] = deepcopy(bank)
    if theme == 'rogue_1':
        private.setdefault('phantomBankStartingRecord', bank['record'])
    return bank


def milestone_reached(detail, saved, reward_type):
    metric = {'HIGHEST_RECORD': 'record', 'TOTAL_SUM': 'totalPut'}.get(detail['gameConst']['bankRewardCountType'])
    count = saved.get(metric)
    return type(count) is int and any(row['rewardType'] == reward_type and count >= row['unlockGoldCnt']
                                      for row in detail['bankRewards'])


def update_fields(current, detail, private, shop, node_type):
    saved = private.get('bankSnapshot') or {}
    previous = shop.get('bank') or {}
    withdrawals = previous.get('withdraw', 0)
    phantom = current.get('game', {}).get('theme') == 'rogue_1'
    if type(withdrawals) is not int or withdrawals < 0 or (not phantom and withdrawals > 12):
        raise ValueError('商店取款次数无效')
    balance, total = saved.get('current', 0), saved.get('totalPut', 0)
    cost = min(7, withdrawals + 1)
    opened = node_type != 2097152 and shop.get('hasBoss') is not False
    if phantom:
        opened = opened and current['game'].get('mode') == 'NORMAL'
        cost = 2 ** min(withdrawals, 5)
        unlock = next(row['unlockGoldCnt'] for row in detail['bankRewards']
                      if row['rewardType'] == 'UNLOCK_WITHDRAW')
        shop['bank'] = {
            'open': opened,
            'canPut': opened and balance < detail['gameConst']['bankMaxGold']
                      and current['player']['property']['gold'] > 0,
            'canWithdraw': opened and private.get('phantomBankStartingRecord', saved.get('record', 0)) >= unlock
                           and balance >= cost,
            'withdraw': withdrawals, 'cost': cost, 'withdrawLimit': detail['gameConst']['bankDrawLimit']}
        return
    if current.get('game', {}).get('theme') == 'rogue_2':
        const = detail.get('gameConst') or {}
        key_id = const.get('bankCostId')
        inventory = (current.get('inventory') or {}).get('consumable')
        record = saved.get('record')
        unlock_rows = [row for row in detail.get('bankRewards') or []
                       if row.get('rewardType') == 'UNLOCK_WITHDRAW']
        if (key_id != 'rogue_2_key' or not isinstance(inventory, dict)
                or type(inventory.get(key_id, 0)) is not int or inventory.get(key_id, 0) < 0
                or type(record) is not int or record < 0 or len(unlock_rows) != 1
                or type(unlock_rows[0].get('unlockGoldCnt')) is not int
                or const.get('bankDrawCount') != 8 or const.get('bankDrawLimit') != 0):
            raise ValueError('水月投资或钥匙配置无效')
        shop['bank'] = {'open': opened,
                        'canPut': opened and balance < const['bankMaxGold']
                                  and current['player']['property']['gold'] > 0,
                        'canWithdraw': opened and record >= unlock_rows[0]['unlockGoldCnt']
                                       and inventory.get(key_id, 0) > 0 and balance > 0,
                        'withdraw': withdrawals, 'cost': 1, 'withdrawLimit': 0}
        return
    shop['bank'] = {
        'open': opened,
        'canPut': opened and balance < detail['gameConst']['bankMaxGold']
                  and current['player']['property']['gold'] > 0,
        'canWithdraw': opened and milestone_reached(detail, saved, 'UNLOCK_WITHDRAW') and withdrawals < 12 and balance >= cost,
        'withdraw': withdrawals, 'cost': cost, 'withdrawLimit': 12}


def operate(user, current, detail, private, action, body, *, rng=None, module_config=None):
    from .rogueshop import current_shop, shop_key, cache_shop
    shop = current_shop(current)
    if current['game']['theme'] == 'rogue_5' and shop.get('id') == 'zone_sky_1_sacrifice':
        raise ValueError('易与没有银行服务')
    saved = snapshot(user, current, private)
    node_type = private.get('shopMeta', {}).get(shop_key(current), {}).get('nodeType', 4096)
    if node_type not in (8, 4096, 2097152):
        # 应急助力（EMPLOY）等非银行商店没有银行界面；不写入原生不使用的
        # bank 字段，也不允许在其 pending 上存取款。
        raise ValueError('当前商店不支持银行存取')
    update_fields(current, detail, private, shop, node_type)
    # Native requests have no fields and mean one transaction, never a client
    # supplied count that could bypass escalating withdrawal costs.
    water_withdraw = action == 'withdraw' and current['game']['theme'] == 'rogue_2'
    if water_withdraw:
        if (not isinstance(body, dict) or set(body) != {'count'}
                or type(body['count']) is not int
                or not 1 <= body['count'] <= detail['gameConst']['bankDrawCount']):
            raise ValueError('水月取款数量须为1至8')
    elif body:
        raise ValueError('投资接口仅支持原生单次操作')
    prop = current['player']['property']
    bank = shop['bank']
    previous_total = saved['totalPut']
    if action == 'put':
        if not bank['canPut']:
            raise ValueError('当前无法投资，请检查源石锭及投资余额上限')
        prop['gold'] -= 1
        current['player']['status']['bankPut'] += 1
        saved['current'] += 1
        saved['totalPut'] += 1
        saved['record'] = max(saved['record'], saved['current'])
    elif action == 'withdraw':
        if not bank['canWithdraw']:
            if current['game']['theme'] == 'rogue_1':
                raise ValueError('历史最高投资200后开放取款，请检查本次所需余额')
            if water_withdraw:
                raise ValueError('历史最高投资25后可消耗钥匙取款，请检查钥匙和余额')
            raise ValueError('请检查本主题取款解锁条件、余额及本店取款次数')
        if water_withdraw:
            count = body['count']
            if count > saved['current']:
                raise ValueError('投资余额不足')
            key_id = detail['gameConst']['bankCostId']
            current['inventory']['consumable'][key_id] -= 1
            saved['current'] -= count
            prop['gold'] += count
        else:
            saved['current'] -= bank['cost']
        # Owner preference for the offline Tree-Sea mode: the amount taken
        # from the reserve is the amount received, including the 7-coin cap.
            prop['gold'] += bank['cost'] if current['game']['theme'] == 'rogue_6' else 1
            bank['withdraw'] += 1
    else:
        raise ValueError('未知投资操作')
    saved['show'] = True
    earned = reconcile_rewards(saved, detail)
    private['bankSnapshot'] = deepcopy(saved)
    if action == 'put' and node_type == 4096 and earned:
        unlocked = sum(1 for row in detail.get('bankRewards') or []
                       if row.get('rewardId') in earned and row.get('rewardType') == 'ADD_SHOP_POS'
                       and previous_total < row['unlockGoldCnt'] <= saved['totalPut'])
        if unlocked:
            from .rogueshop import add_investment_goods
            add_investment_goods(current, detail, private, shop, unlocked,
                                 rng=rng, module_config=module_config)
    update_fields(current, detail, private, shop, node_type)
    if current['game']['theme'] in ('rogue_2', 'rogue_3', 'rogue_4', 'rogue_5'):
        from .rogueshop import battle_available
        shop['canBattle'] = battle_available(current, detail, private, node_type)
    cache_shop(current, private, shop)


def ending_bonus(user, detail, private, brief):
    """Apply the black-tree development-tree ending deposit once per receipt."""
    if (brief.get('theme') != 'rogue_6' or brief.get('mode') != 'NORMAL'
            or brief.get('success') != 1):
        return None
    unlocked = set(private.get('outerUnlocked') or [])
    amount = 5 * len(unlocked.intersection({
        'rogue_6_outbuff_21', 'rogue_6_outbuff_58', 'rogue_6_outbuff_62',
        'rogue_6_outbuff_63', 'rogue_6_outbuff_64'}))
    if not amount:
        return None
    bank = (((user.get('rlv2') or {}).get('outer') or {}).get('rogue_6') or {}).get('bank')
    cap = (detail.get('gameConst') or {}).get('bankMaxGold')
    if (not isinstance(bank, dict) or type(bank.get('current')) is not int
            or type(bank.get('record')) is not int or type(bank.get('totalPut')) is not int
            or min(bank['current'], bank['record'], bank['totalPut']) < 0
            or type(cap) is not int or cap < 0):
        raise ValueError('结局投资奖励缺少有效银行数据')
    before = {'current': bank['current'], 'record': bank['record']}
    bank['current'] = max(bank['current'], min(cap, bank['current'] + amount))
    bank['record'] = max(bank['record'], bank['current'])
    return {'from': before, 'to': {'current': bank['current'], 'record': bank['record']},
            'amount': amount}


def progress_unchanged(before, after, path, *, body=None, table=None):
    """Allow a validated bank operation or exact terminal BP transition only."""
    if path in ('/rlv2/setPinned', '/rlv2/normal/unlockBuff'):
        from .rogueprogress import apply_outer_action
        if not body or not table:
            return False
        expected = {'rlv2': deepcopy(before.get('rlv2'))}
        apply_outer_action(expected, table, path, body)
        return expected['rlv2'] == after.get('rlv2')
    left = {key: value for key, value in before.get('rlv2', {}).items() if key != 'current'}
    right = {key: value for key, value in after.get('rlv2', {}).items() if key != 'current'}
    if path in ('/rlv2/bankPut', '/rlv2/bankWithdraw'):
        theme = (after.get('rlv2', {}).get('current', {}).get('game') or {}).get('theme')
        if theme:
            for value in (left, right):
                # Copy only the filtered dictionary path. Values are compared,
                # never mutated: no full copies of both exploration histories.
                outer = dict(value.get('outer', {}))
                outer[theme] = {key: item for key, item in outer.get(theme, {}).items()
                                if key != 'bank'}
                value['outer'] = outer
    if path in ('/rlv2/gameSettle', '/rlv2/finishGame', '/rlv2/finishEvent', '/rlv2/createGame'):
        current = (before.get('rlv2') or {}).get('current') or {}
        theme = (current.get('game') or {}).get('theme')
        pending = (current.get('player') or {}).get('pending') or []
        prior = before.get('_rogueOffline') or {}
        terminal = (any(row.get('type') == 'GAME_SETTLE' for row in pending)
                    or any(prior.get(key) for key in ('runFailed', 'routeComplete', 'endingResult')))
        after_private = after.get('_rogueOffline') or {}
        proof = after_private.get('scoreAward') or after_private.get('lastScoreAward') or {}
        settled = after_private.get('lastSettlement') or {}
        brief = (settled.get('game') or {}).get('brief') or {}
        if (terminal and theme in ('rogue_1', 'rogue_2', 'rogue_3', 'rogue_4', 'rogue_5', 'rogue_6')
                and proof.get('result') == settled
                and brief.get('theme') == theme and brief.get('success') == 1
                and brief.get('mode') == 'NORMAL'):
            from .mailcore import load_roguelike_topic
            detail = load_roguelike_topic()['details'][theme]
            endings = detail.get('endings') or {}
            if brief.get('ending') in endings and isinstance((left.get('outer') or {}).get(theme), dict):
                outer = dict(left.get('outer') or {})
                topic = dict(outer[theme])
                record = deepcopy(topic.get('record') or {})
                from .rogueending import record_victory
                record_victory(record, detail, brief, current['game'].get('modeGrade', 0))
                topic['record'] = record
                outer[theme] = topic
                left['outer'] = outer
        transition = proof.get('transition') or {}
        left_bp = ((left.get('outer') or {}).get(theme) or {}).get('bp') or {}
        right_bp = ((right.get('outer') or {}).get(theme) or {}).get('bp') or {}
        if (terminal and theme and proof.get('theme') == theme
                and type(transition.get('from')) is int and type(transition.get('to')) is int
                and transition['from'] == left_bp.get('point')
                and transition['to'] == right_bp.get('point')
                and transition['to'] >= transition['from']):
            for value in (left, right):
                outer = dict(value.get('outer', {}))
                topic = dict(outer.get(theme, {}))
                bp = dict(topic.get('bp') or {})
                bp.pop('point', None)
                topic['bp'] = bp
                outer[theme] = topic
                value['outer'] = outer
        # Allow only the exact ending deposit recorded in the same transaction;
        # totalPut and every other bank field remain protected.
        bank_proof = proof.get('bankTransition') or {}
        prior_bank = ((left.get('outer') or {}).get(theme) or {}).get('bank') or {}
        next_bank = ((right.get('outer') or {}).get(theme) or {}).get('bank') or {}
        start, end = bank_proof.get('from') or {}, bank_proof.get('to') or {}
        if (terminal and theme == 'rogue_6' and proof.get('theme') == theme
                and all(type(start.get(k)) is int and type(end.get(k)) is int
                        and start[k] == prior_bank.get(k) and end[k] == next_bank.get(k)
                        and end[k] >= start[k] for k in ('current', 'record'))):
            for value in (left, right):
                outer = dict(value.get('outer', {}))
                topic = dict(outer.get(theme, {}))
                bank = dict(topic.get('bank') or {})
                bank.pop('current', None)
                bank.pop('record', None)
                topic['bank'] = bank
                outer[theme] = topic
                value['outer'] = outer
    # 收藏簿纯新增豁免：领取藏品时官方会把新藏品记入 outer.collect.relic
    # （{progress: [], state: 2}，由收藏簿记录批次引入）。只放行「新增且
    # 形态合法且 id 真实存在于主题表」的条目——改写/删除/伪造 id 仍拒绝。
    theme_now = (after.get('rlv2', {}).get('current', {}).get('game') or {}).get('theme')
    if theme_now:
        from .collectbook import collect_relic_additions, collect_relic_acquired_progressions
        added = collect_relic_additions(
            ((left.get('outer') or {}).get(theme_now) or {}).get('collect') or {},
            ((right.get('outer') or {}).get(theme_now) or {}).get('collect') or {},
            theme_now)
        before_current = (before.get('rlv2') or {}).get('current') or {}
        after_current = (after.get('rlv2') or {}).get('current') or {}
        if ((before_current.get('game') or {}).get('theme') == theme_now
                or (theme_now in ('rogue_1', 'rogue_2', 'rogue_3', 'rogue_4', 'rogue_5')
                    and path == '/rlv2/createGame')):
            added |= collect_relic_acquired_progressions(
                ((left.get('outer') or {}).get(theme_now) or {}).get('collect') or {},
                ((right.get('outer') or {}).get(theme_now) or {}).get('collect') or {},
                before_current, after_current, theme_now)
        if added:
            for value in (left, right):
                outer = dict(value.get('outer', {}))
                topic = dict(outer.get(theme_now, {}))
                collect = dict(topic.get('collect') or {})
                relic = dict(collect.get('relic') or {})
                for rid in added:
                    relic.pop(rid, None)
                collect['relic'] = relic
                topic['collect'] = collect
                outer[theme_now] = topic
                value['outer'] = outer
    return left == right
