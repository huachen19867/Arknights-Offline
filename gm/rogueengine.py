"""Account-isolated roguelike initialization and recruitment.

Protocol shapes adapted from the downloaded OpenDoctoratePy rlv2.py. Gameplay
values come from the current topic table and the player's own operators; no
upstream all-character, unlimited-HP or unlimited-money presets are imported.
This module has no persistence. The caller commits the returned user once.
"""
from copy import deepcopy
import random

CORE_PATHS = {'/rlv2/' + name for name in (
    'createGame', 'chooseInitialRelic', 'chooseInitialRecruitSet', 'setPinned', 'normal/unlockBuff',
    'activeRecruitTicket', 'recruitChar', 'closeRecruitTicket', 'giveUpGame',
    # 结束一局的入口：客户端在跑完/结算时调，必须接住，否则会卡在结算界面。
    'finishGame', 'gameSettle', 'bankPut', 'bankWithdraw',
    'stashRecruitTicket', 'useStashedTicket', 'nodeMission/closeTip', 'nodeMission/giveUp')}
GROUPS = {'recruit_group_1': ('pioneer', 'sniper', 'special'),
          'recruit_group_2': ('tank', 'caster', 'sniper'),
          'recruit_group_3': ('warrior', 'support', 'medic'),
          'recruit_group_4': ('pioneer', 'support', 'special'),
          'recruit_group_5': ('tank', 'caster', 'medic')}
# PRTS' Black-flow Tree Sea table: rarity order 1* through 6*.
# Other themes use the pinned OpenDoctoratePy rarity map: 0/0/0/2/3/6.
_STANDARD_RECRUIT_COST = (0, 0, 0, 2, 3, 6)
_ROGUE6_RECRUIT_COST = (0, 0, 0, 0, 2, 6)
_STANDARD_UPGRADE_COST = (0, 0, 0, 1, 2, 3)
_ROGUE6_UPGRADE_COST = (0, 0, 0, 1, 1, 3)
# Offline preference, shared by all six themes. Keep the
# baseline rules below so a later preference change does not lose their data.
# 2026-10-31 恢复希望收费（此前按 10-23 要求临时全免）。
ZERO_HOPE_RECRUITMENT = False


def _phase(value):
    return int(value.removeprefix('PHASE_')) if isinstance(value, str) else int(value)


def _carry_sp_progress(previous_private, next_private):
    """跨局保留特勤干员任务进度；结算/放弃/开局都整体重建 _rogueOffline，
    不带走这两个键会让结局类任务在写入的同一请求内丢失。"""
    if not isinstance(previous_private, dict):
        return
    for key in ('spCharProgress', 'spCharSeen'):
        if key in previous_private:
            next_private[key] = deepcopy(previous_private[key])


def _carry_request_receipts(previous_private, next_private):
    """Keep accepted transport identities across terminal/new-run boundaries."""
    if isinstance(previous_private, dict) and 'requestReceipts' in previous_private:
        next_private['requestReceipts'] = deepcopy(previous_private['requestReceipts'])


def _start_carry_slot(private, theme):
    """Accept the real direct slot and the legacy theme-wrapped save shape."""
    carry = private.get('startCarry')
    if not isinstance(carry, dict):
        return {}
    if 'passedZones' in carry or 'legacy' in carry:
        return carry
    slot = carry.get(theme)
    return slot if isinstance(slot, dict) else {}


def _excel_dir():
    from . import mailcore
    return mailcore.EXCEL_DIR


def _rank(value):
    return int(value.removeprefix('TIER_')) - 1 if isinstance(value, str) else int(value)


def _pending(current, kind):
    queue = current['player']['pending']
    if not queue or queue[0].get('type') != kind:
        raise ValueError('当前肉鸽流程不允许该操作，请重新同步')
    return queue[0]['content']


def _modules(theme, init, table):
    # Extended themes are supplied by the table/metadata audited initializer.
    try:
        from .rogueinit import build_modules
    except ImportError:
        build_modules = None
    if build_modules:
        return build_modules(theme, init, table)
    module = {k: None for k in ('san', 'dice', 'totem', 'vision', 'chaos',
              'fragment', 'disaster', 'nodeUpgrade', 'copper', 'wrath', 'sky',
              'weather', 'scrap')}
    if theme == 'rogue_2':
        module.update(san={'sanity': 100}, dice={'id': '', 'count': 1})
    elif theme == 'rogue_3':
        module.update(totem={'totemPiece': [], 'predictTotemId': ''},
                      vision={'value': init['initialKey'], 'isMax': False},
                      chaos={'value': 0, 'level': 0, 'curMaxValue': 4,
                             'chaosList': [], 'predict': '', 'lastBattleGain': 0,
                             'deltaChaos': {'dValue': 0, 'preLevel': 0,
                                            'afterLevel': 0, 'dChaos': []}})
    return module


def _default_ending(detail):
    endings = detail.get('endings') or {}
    first = [key for key, row in endings.items()
             if row.get('priority') == 0 and row.get('id') == key]
    if len(first) != 1:
        raise ValueError('当前主题缺少唯一的默认结局配置')
    return first[0]


def _normalize_legacy_brief(brief, detail):
    """Repair only the exact first-theme ID emitted by our old initializer."""
    if (isinstance(brief, dict) and brief.get('theme') == 'rogue_1'
            and brief.get('success') == 1 and brief.get('ending') == 'ro1_ending_1'
            and 'ro_ending_1' in (detail.get('endings') or {})):
        brief['ending'] = 'ro_ending_1'


def _normalize_legacy_ending(current, private, detail):
    if (current.get('game') or {}).get('theme') != 'rogue_1':
        return
    player = current.get('player') or {}
    if (player.get('toEnding') == 'ro1_ending_1'
            and 'ro_ending_1' in (detail.get('endings') or {})):
        player['toEnding'] = 'ro_ending_1'
    _normalize_legacy_brief((private.get('endingResult') or {}).get('brief'), detail)
    for pending in player.get('pending') or []:
        if pending.get('type') == 'GAME_SETTLE':
            result = (pending.get('content') or {}).get('result') or {}
            _normalize_legacy_brief(result.get('brief'), detail)


def _new_game(user, body, table, now, *, rng=None):
    theme, mode, grade = body.get('theme'), body.get('mode'), body.get('modeGrade')
    if theme not in table['details'] or mode != 'NORMAL' or type(grade) is not int:
        raise ValueError('目前支持各主题普通探索；主题或难度参数无效')
    if body.get('predefinedId') or body.get('activityId'):
        raise ValueError('预设或活动探索尚未支持，请选择普通探索')
    old = user.get('rlv2', {}).get('current') or {}
    previous_private = user.get('_rogueOffline') or {}
    # An explicit request for a new run is a safe consumption boundary for a
    # terminal run whose client never sent finishEvent. Do not resume it as
    # createGame's idempotent response or throw away its carry/mission history.
    old_theme = (old.get('game') or {}).get('theme')
    terminal = (old.get('player') or {}).get('pending') or []
    if (old_theme in table['details'] and previous_private.get('endingResult')
            and any(p.get('type') == 'GAME_SETTLE' for p in terminal)):
        _settle_run(user, old, table['details'][old_theme], previous_private,
                    now=now, consume=True)
        old = user['rlv2']['current'] or {}
        previous_private = user.get('_rogueOffline') or {}
    game = old.get('game') or {}
    if game.get('theme') and (old.get('player') or {}).get('state') not in ('NONE', None):
        if game.get('theme') == theme and game.get('mode') == mode and game.get('modeGrade', game.get('eGrade')) == grade:
            _normalize_legacy_ending(old, previous_private, table['details'][theme])
            return old  # Retry/resume never overwrites an active expedition.
        raise ValueError('已有进行中的探索，请先在游戏中结束该次探索')
    detail = table['details'][theme]
    init = next((i for i in detail['init'] if i['modeId'] == mode
                 and i['modeGrade'] == grade and not i.get('predefinedId')), None)
    if init is None:
        raise ValueError('该难度没有可用的普通探索初始化配置')
    levels = detail['detailConst']['playerLevelTable']
    props = {'exp': 0, 'level': 1, 'maxLevel': max(map(int, levels)),
             'hp': {'current': init['initialHp'], 'max': init['initialMaxHp']},
             'gold': init['initialGold'], 'shield': init['initialShield'],
             'capacity': init['initialSquadCapacity'],
             'population': {'cost': 0, 'max': init['initialPopulation']},
             'conPerfectBattle': 0}
    from .roguebands import initial_bands
    bands = initial_bands(user, theme, init, table)
    groups = [g for g in init['initialRecruitGroup']
              if g in GROUPS or (theme in ('rogue_1', 'rogue_2', 'rogue_3', 'rogue_4', 'rogue_5')
                                 and g == 'recruit_group_random')]
    carry_by_theme = deepcopy(previous_private.get('carryByTheme') or {})
    start_carry = carry_by_theme.pop(theme, {})
    current = {
        'player': {'state': 'INIT', 'property': props, 'innerMission': [],
                   'zoneReward': {}, 'traderReturn': {}, 'nodeMission': None,
                   'cursor': {'zone': 0, 'position': None}, 'trace': [],
                   'status': {'bankPut': 0}, 'toEnding': _default_ending(detail),
                   'chgEnding': False, 'pending': [
                       {'type': 'GAME_INIT_RELIC', 'content': {'initRelic': {
                           'step': [1, 3], 'items': {str(i): {'id': b, 'count': 1}
                                                   for i, b in enumerate(bands)}}}},
                       {'type': 'GAME_INIT_RECRUIT_SET', 'content': {'initRecruitSet': {
                           'step': [2, 3], 'option': groups}}},
                       {'type': 'GAME_INIT_RECRUIT', 'content': {'initRecruit': {
                           'step': [3, 3], 'tickets': [], 'showChar': [], 'team': None}}}]},
        'record': {'brief': None}, 'map': {'zones': {}, 'verticalCostDelta': 0},
        'troop': {'chars': {}, 'expedition': [], 'expeditionReturn': None,
                  'expeditionDetails': {}, 'hasExpeditionReturn': False},
        'inventory': {'relic': {}, 'recruit': {}, 'trap': None,
                      'consumable': {}, 'exploreTool': {}},
        'game': {'mode': mode, 'theme': theme, 'start': now, 'predefined': None,
                 'modeGrade': grade, 'eGrade': grade, 'equivalentGrade': grade,
                 'outerBuff': {}, 'outer': {'support': False}},
        'buff': {'tmpHP': 0, 'capsule': None, 'squadBuff': []},
        'module': _modules(theme, init, table)}
    from .roguenumeric23 import initial_module_values, initial_relic_ids
    numeric_config = table.get('modules', {}).get(theme)
    initial_numbers = initial_module_values(current, detail, numeric_config)
    if 'sanity' in initial_numbers:
        current['module']['san']['sanity'] = initial_numbers['sanity']
    if 'diceCount' in initial_numbers:
        current['module']['dice']['count'] = initial_numbers['diceCount']
    for relic_id in initial_relic_ids(current, detail):
        add_relic(current, detail, relic_id, now, module_config=numeric_config, reserved_indices=('r_0',))
    user.setdefault('rlv2', {})['current'] = current
    from .roguestash import ensure as ensure_stash
    ensure_stash(current, detail)
    unlocked = (((user.get('rlv2') or {}).get('outer') or {}).get(theme, {}).get('buff') or {}).get('unlocked') or {}
    unlocked_snapshot = {k for k, value in unlocked.items() if value}
    if theme == 'rogue_6':
        # Difficulty developments take effect automatically when their grade
        # and a connected prerequisite are satisfied. Older outer saves may
        # contain only paid nodes: match the same table-driven rule used by
        # squad eligibility without writing or inventing account progress.
        development = table['customizeData'][theme]['commonDevelopment']
        for node_id, node in development['developmentsDifficultyNodeInfos'].items():
            threshold = node.get('enableGrade')
            fronts = [front for link in node.get('nodeMap') or []
                      for front in link.get('frontNodes') or []]
            if type(threshold) is int and grade >= threshold and any(
                    type(unlocked.get(front)) is int and unlocked[front] > 0 for front in fronts):
                unlocked_snapshot.add(node_id)
    user['_rogueOffline'] = {'version': 2, 'theme': theme, 'createdAt': now,
                            'scrapUseCountVersion': 2,
                            'outerUnlocked': sorted(unlocked_snapshot),
                            'carryByTheme': carry_by_theme,
                            'startCarry': start_carry}
    from .roguerewards import preserve_dimension_unlock, recover_dimension_collection
    previous_brief = (((previous_private.get('lastSettlement') or {}).get('game') or {}).get('brief'))
    preserve_dimension_unlock(previous_private, user['_rogueOffline'], previous_brief)
    recover_dimension_collection(user, user['_rogueOffline'])
    if isinstance(previous_private.get('lastScoreAward'), dict):
        user['_rogueOffline']['lastScoreAward'] = deepcopy(previous_private['lastScoreAward'])
        if (old_theme in ('rogue_1', 'rogue_2', 'rogue_3', 'rogue_4', 'rogue_5')
                and any(row.get('type') == 'GAME_SETTLE' for row in terminal)
                and isinstance(previous_private.get('lastSettlement'), dict)):
            user['_rogueOffline']['lastSettlement'] = deepcopy(previous_private['lastSettlement'])
    _carry_sp_progress(previous_private, user['_rogueOffline'])
    _carry_request_receipts(previous_private, user['_rogueOffline'])
    from .roguealtendings import initialize as initialize_alt_endings
    initialize_alt_endings(user, detail, user['_rogueOffline'],
                           previous_private=previous_private)
    from .rogueending23 import initialize as initialize23
    initialize23(user, detail, user['_rogueOffline'])
    from .roguesystemmasters import initialize as initialize_system_masters
    initialize_system_masters(user, current, user['_rogueOffline'])
    if theme == 'rogue_5':
        from .roguecopper import initialize as initialize_copper
        initialize_copper(current, detail, table['modules'][theme],
                          user['_rogueOffline'], now=now)
    prior_source = previous_private.get('expeditionEndingUnlockSource')
    if (previous_private.get('expeditionEndingUnlocked') is True
            and prior_source in ('collection', 'successfulSettlement')):
        user['_rogueOffline']['expeditionEndingUnlocked'] = True
        user['_rogueOffline']['expeditionEndingUnlockSource'] = prior_source
    from .rogue6exit import preserve_prayer_unlock
    preserve_prayer_unlock(previous_private, user['_rogueOffline'])
    if theme in ('rogue_1', 'rogue_2', 'rogue_3', 'rogue_4', 'rogue_5', 'rogue_6'):
        from .rogueouter import initialize as initialize_outer
        initialize_outer(current, user['_rogueOffline'], table, now=now)
    if theme == 'rogue_6':
        from .rogue6events import initialize_expedition_ending_unlock
        initialize_expedition_ending_unlock(
            user, detail, user['_rogueOffline'], previous_private=previous_private)
        from .rogue6exit import initialize_prayer_unlock
        initialize_prayer_unlock(user, detail, user['_rogueOffline'],
                                 previous_private=previous_private)
    from .roguescoreledger import initialize as initialize_score_ledger
    initialize_score_ledger(current, user['_rogueOffline'], complete=True)
    if theme == 'rogue_1':
        from .roguephantom import grade_grants
        from .roguerewards import snapshot_phantom_collection
        snapshot_phantom_collection(user, user['_rogueOffline'])
        grade_grants(current, detail, user['_rogueOffline'], 0, now, rng or random.SystemRandom())
    elif theme in ('rogue_2', 'rogue_3', 'rogue_4', 'rogue_5'):
        from .roguerewards import snapshot_theme_collection
        snapshot_theme_collection(user, user['_rogueOffline'], theme)
        bank = ((user.get('rlv2') or {}).get('outer') or {}).get(theme, {}).get('bank')
        if isinstance(bank, dict):
            user['_rogueOffline']['bankSnapshot'] = {
                'record': bank.get('record', 0) if type(bank.get('record')) is int else 0,
                'totalPut': bank.get('totalPut', 0) if type(bank.get('totalPut')) is int else 0,
            }
    return current


def _hope_cost(current, detail, candidate, *, upgrade, private=None, ticket_id=None):
    """Return baseline rarity cost plus the selected theme's real cost buffs."""
    rarity = _rank(candidate.get('rarity', 0))
    if not 0 <= rarity < 6:
        raise ValueError('干员稀有度无效，未消耗希望')
    if ZERO_HOPE_RECRUITMENT:
        return 0
    theme = current['game']['theme']
    char_id = candidate.get('charId')
    if theme == 'rogue_6' and char_id == 'char_4230_mcnist':
        # The Black-flow Tree Sea's featured Mechanist is a 6-star exception:
        # recruit for 3 Hope and promote for 2. Keep other operators on the
        # theme's rarity-based 6/3 pricing.
        amount = 2 if upgrade else 3
    else:
        costs = (_ROGUE6_UPGRADE_COST if theme == 'rogue_6' else _STANDARD_UPGRADE_COST) if upgrade else (
            _ROGUE6_RECRUIT_COST if theme == 'rogue_6' else _STANDARD_RECRUIT_COST)
        amount = costs[rarity]
    wanted = 'upgrade_cost' if upgrade else 'recruit_cost'
    wanted_zone = 'upgrade_cost_zone' if upgrade else 'recruit_cost_zone'
    zone_num = (current.get('player', {}).get('cursor') or {}).get('zone', 0)
    zone_id = f"zone_{zone_num}"
    once_used = set((private or {}).get('phantomRecruitOnceUsed') or ())
    profession = candidate.get('profession')
    for relic_key, owned in (current.get('inventory', {}).get('relic') or {}).items():
        if owned.get('used'):
            continue
        relic = detail.get('relics', {}).get(owned.get('id')) or {}
        for buff in relic.get('buffs', []):
            buff_key = buff.get('key')
            if buff_key == 'recruit_cost_once':
                if not upgrade and relic_key not in once_used:
                    board = {row.get('key'): row for row in buff.get('blackboard', [])}
                    amount += int(board.get('delta', {}).get('value', 0))
                continue
            if buff_key == wanted_zone:
                board = {row.get('key'): row for row in buff.get('blackboard', [])}
                zone_filter = board.get('zone_list', {}).get('valueStr')
                if zone_filter and zone_id not in zone_filter.split(','):
                    continue
                rarity_filter = board.get('rarity', {}).get('valueStr')
                profession_filter = board.get('profession', {}).get('valueStr')
                if rarity_filter and candidate.get('rarity') not in rarity_filter.split(','):
                    continue
                if profession_filter and profession not in profession_filter.split(','):
                    continue
                amount += int(board.get('delta', {}).get('value', 0))
                continue
            if buff_key not in (wanted, wanted + '_char'):
                continue
            board = {row.get('key'): row for row in buff.get('blackboard', [])}
            rarity_filter = board.get('rarity', {}).get('valueStr')
            profession_filter = board.get('profession', {}).get('valueStr')
            char_filter = board.get('char_id_list', {}).get('valueStr')
            if rarity_filter and candidate.get('rarity') not in rarity_filter.split(','):
                continue
            if profession_filter and profession not in profession_filter.split(','):
                continue
            if buff_key.endswith('_char'):
                if not char_id or not char_filter or char_id not in char_filter.split(','):
                    continue
            elif char_filter and (not char_id or char_id not in char_filter.split(',')):
                continue
            amount += int(board.get('delta', {}).get('value', 0))
    if not upgrade and current['game'].get('mode') == 'NORMAL':
        grade = current['game'].get('modeGrade', 0)
        if ((theme == 'rogue_2' and grade >= 4 and rarity >= 2)
                or (theme == 'rogue_3' and grade >= 6 and rarity >= 3)
                or (theme in ('rogue_4', 'rogue_5') and rarity == 5 and grade >= 15)
                or (theme == 'rogue_4' and rarity == 4 and grade >= 13)
                or (theme == 'rogue_5' and rarity == 4 and grade >= 8)):
            amount += 1
    if theme == 'rogue_6' and not upgrade:
        grade = int(current['game'].get('modeGrade', current['game'].get('eGrade', 0)))
        if grade >= 13 and rarity == 4:
            amount += 1
        if grade >= 15 and rarity == 5:
            amount += 1
    if (theme == 'rogue_1' and not upgrade and rarity == 5
            and current['game'].get('mode') == 'NORMAL' and current['game'].get('modeGrade', 0) >= 9
            and current['player']['cursor']['zone'] >= 4):
        amount += 1
    if theme == 'rogue_5' and ticket_id:
        from .mailcore import load_roguelike_topic
        from .roguestash import candle_cost_add
        candle = load_roguelike_topic()['modules']['rogue_5']['candle']
        if ticket_id in candle['candleTicketIdList']:
            amount += candle_cost_add(current)
    return max(0, amount)


def normalize_recruitment_costs(current, detail=None, *, private=None):
    """Re-price saved active offers to the current policy without rerolling
    recruits or refunding hope.

    零希望期把已激活券候选刷成 0；恢复收费后对称地按正式公式重算
    （初始券与 FREE 首次招募保持 0，进阶按 _hope_cost 含藏品减费）。
    """
    if not isinstance(current, dict):
        return 0
    theme = (current.get('game') or {}).get('theme')
    if not theme:
        return 0
    if detail is None:
        try:
            from .mailcore import load_roguelike_topic
            detail = load_roguelike_topic()['details'][theme]
        except Exception:  # noqa: BLE001
            return 0
    from .roguetraining import training_tickets
    training_ids = training_tickets(detail)
    changed = 0
    for ticket in ((current.get('inventory') or {}).get('recruit') or {}).values():
        if not isinstance(ticket, dict) or ticket.get('state') != 1:
            continue
        if ticket.get('id') == 'rogue_2_custom_ticket_purify':
            continue
        initial_free = ticket.get('from') == 'initial'
        for candidate in ticket.get('list') or []:
            if not isinstance(candidate, dict):
                continue
            if (_candle_only(current, ticket, candidate) or ticket.get('id') in training_ids
                    or ticket.get('id') in (detail.get('upgradeTickets') or {})):
                if candidate.get('population') != 0:
                    candidate['population'] = 0
                    changed += 1
                continue
            # A squad can recruit a new operator directly at elite 2. Their
            # phase then equals a promotion's, but this is still a recruit.
            # Older saved lists without an identity retain their prior rule.
            upgrade = bool(candidate.get('isUpgrade', candidate.get('upgradePhase')))
            # FREE describes a temporary operator's identity, not a permanent
            # exemption from promotion cost. Only its initial recruitment is free.
            if initial_free or (candidate.get('type') == 'FREE' and not upgrade):
                continue
            priced = _hope_cost(current, detail, candidate, upgrade=upgrade, private=private,
                                ticket_id=ticket.get('id'))
            if candidate.get('population') != priced:
                candidate['population'] = priced
                changed += 1
    return changed


def _immediate(current, relic, detail, *, now=0, module_config=None, rng=None, unlocked_ids=()):
    """Apply only actual immediate_reward entries; battle buffs stay on relic."""
    prop = current['player']['property']
    from .rogueimmediate import board, reward_count, relic_reason, grant_scalar, apply_cost
    reason = relic_reason(detail, relic)
    if reason:
        raise ValueError(reason)
    if module_config is None and (current.get('game') or {}).get('theme') in (
            'rogue_2', 'rogue_3', 'rogue_4', 'rogue_5', 'rogue_6'):
        # The topic loader is a path/mtime keyed cache; this also covers older
        # event helpers that call add_relic without forwarding module config.
        from .mailcore import load_roguelike_topic
        module_config = load_roguelike_topic()['modules'][current['game']['theme']]
    from .roguenumeric23 import dice_after_gain, restored_dice
    if (current.get('game', {}).get('theme') == 'rogue_2'
            and not current['module']['dice'].get('id')
            and any(b.get('key') == 'upgrade_dice' for b in relic.get('buffs') or [])):
        recovered = restored_dice(current, detail, module_config)
        if recovered is not None:
            current['module']['dice'] = recovered
    changed_dice = dice_after_gain(current, relic, module_config)
    if changed_dice is not None:
        current['module']['dice'] = changed_dice
    for buff in relic.get('buffs', []):
        if buff.get('key') == 'count_a_to_b':
            from .roguereliceffects import convert
            convert(current, detail, board(buff))
            continue
        if buff.get('key') == 'rand_gain_char_buff':
            values = board(buff)
            buff_id, count = values.get('char_buff_list'), values.get('count')
            definition = (detail.get('charBuffData') or {}).get(buff_id)
            chars = (current.get('troop') or {}).get('chars')
            if (not isinstance(definition, dict) or definition.get('buffType') != 'FROM_RELIC'
                    or type(count) not in (int, float) or not float(count).is_integer()
                    or count < 0 or not isinstance(chars, dict)):
                raise ValueError('随机干员增益藏品定义或队伍数据无效')
            candidates = []
            for key, char in chars.items():
                if not isinstance(char, dict) or not char.get('charId'):
                    continue
                char_buffs = char.get('charBuff', [])
                if not isinstance(char_buffs, list) or any(not isinstance(b, str) for b in char_buffs):
                    raise ValueError('干员增益数据无效')
                candidates.append(key)
            selected = (rng or random.SystemRandom()).sample(sorted(candidates), min(int(count), len(candidates)))
            for key in selected:
                char = chars[key]
                char['charBuff'] = list(dict.fromkeys([*char.get('charBuff', []), buff_id]))
            continue
        if buff.get('key') == 'immediate_zone_clear':
            names = board(buff).get('node')
            if names:
                from .roguegifts import reveal_merchant_nodes
                reveal_merchant_nodes(current, detail, module_config, names)
            continue
        if buff.get('key') == 'immediate_mutation':
            from .rogueending23 import apply_immediate_mutation
            raw_cnt = board(buff).get('count')
            cnt = int(raw_cnt) if type(raw_cnt) in (int, float) and float(raw_cnt).is_integer() and raw_cnt >= 0 else 1
            apply_immediate_mutation(current, detail, count=cnt, rng=rng)
            continue
        from .rogueacquisition import apply_buff as apply_acquisition_buff
        if apply_acquisition_buff(current, detail, module_config, buff, now=now):
            continue
        if buff.get('key') == 'immediate_cost':
            apply_cost(current, detail, board(buff), module_config)
            continue
        if buff.get('key') == 'item_cover_set':
            cover = {b['key']: b.get('valueStr') if b.get('valueStr') is not None else b.get('value')
                     for b in buff.get('blackboard', [])}
            if (detail.get('items', {}).get(cover.get('id')) or {}).get('type') == 'HP':
                prop['hp']['current'] = max(0, int(cover.get('count', 0)))
            continue
        if buff.get('key') != 'immediate_reward':
            continue
        bb = board(buff)
        if bb.get('trig_type') not in (None, 'GAIN'):
            continue
        item_id, count = bb.get('id'), reward_count(bb)
        kind = (detail.get('items', {}).get(item_id) or {}).get('type')
        if module_config is not None:
            if current['game']['theme'] == 'rogue_4' and item_id in ('pool_fragment_3', 'pool_fragment_4', 'pool_fragment_5'):
                from .rogueincidents import pool
                from .rogueending45 import grant_fragment
                category = {'pool_fragment_3': 'INSPIRATION', 'pool_fragment_4': 'WISH',
                            'pool_fragment_5': 'IDEA'}[item_id]
                options = pool(current, detail, module_config, {}, category)
                for _ in range(count):
                    grant_fragment(current, module_config, (rng or random.SystemRandom()).choice(options), now)
                continue
            from .roguegifts import grant_pool
            if grant_pool(current, detail, module_config, item_id, count, now=now, rng=rng,
                          unlocked_ids=unlocked_ids):
                continue
            from .rogueacquisition import grant_pool as grant_acquisition_pool
            if grant_acquisition_pool(current, detail, module_config, item_id, count,
                                      now=now, rng=rng):
                continue
        if (item_id in detail.get('upgradeTickets', {}) or item_id in detail.get('recruitTickets', {})
                or item_id == 'rogue_2_custom_ticket_purify'):
            for _ in range(count):
                add_ticket(current, item_id, now, source='relic')
        elif item_id == 'pool_all_totem' and current.get('game', {}).get('theme') == 'rogue_3':
            if module_config is None or not isinstance((current.get('module') or {}).get('totem'), dict):
                raise ValueError('密文板池奖励缺少萨米主题配置')
            totems = sorted(
                tid for tid, row in ((module_config.get('totemBuff') or {}).get('totemBuffDatas') or {}).items()
                if row.get('combineGroupName') == 'normal' and tid in (detail.get('items') or {}))
            if not totems:
                raise ValueError('萨米常规密文板池为空')
            pieces = current['module']['totem']['totemPiece']
            generator = rng or random.SystemRandom()
            for _ in range(count):
                idx = 0
                used_ids = {row.get('instId') for row in pieces}
                while f'totem_{idx}' in used_ids:
                    idx += 1
                pieces.append({'id': generator.choice(totems), 'instId': f'totem_{idx}',
                               'used': False, 'affix': None, 'ts': now})
        elif item_id == 'pool_remix_band' and current.get('game', {}).get('theme') in ('rogue_4', 'rogue_5'):
            cur_theme = current['game']['theme']
            prefix = 'rogue_4_band_22_' if cur_theme == 'rogue_4' else 'rogue_5_band_23_'
            from .roguerewards import unsupported_pool_relics
            blocked = unsupported_pool_relics(detail)
            variants = sorted(
                rid for rid in (detail.get('relics') or {})
                if rid.startswith(prefix) and rid not in blocked and not rid.endswith('_sp'))
            if variants:
                picked_band = (rng or random.SystemRandom()).choice(variants)
                current['inventory']['relic']['r_0'] = {'index': 'r_0', 'id': picked_band, 'count': 1, 'ts': now}
                _immediate(current, detail['relics'][picked_band], detail, now=now,
                           module_config=module_config, rng=rng, unlocked_ids=unlocked_ids)
        elif item_id in ('rogue_5_feature_band_28_1', 'rogue_5_feature_band_28_2',
                         'rogue_5_feature_band_28_3', 'rogue_5_feature_band_28_4'):
            pass  # Tracked directly by roguejieyuan.on_sky_node_complete for rogue_5_band_28.
        elif isinstance(item_id, str) and item_id.startswith('pool_'):
            raise ValueError('当前主题的即时奖励池尚未接入: ' + item_id)
        elif kind == 'RELIC':
            for _ in range(count):
                add_relic(current, detail, item_id, now, module_config=module_config, rng=rng,
                          unlocked_ids=unlocked_ids)
        elif kind == 'FRAGMENT':
            if current.get('game', {}).get('theme') != 'rogue_4' or module_config is None:
                raise ValueError('思绪即时奖励缺少萨卡兹主题配置')
            from .rogueending45 import grant_fragment
            for _ in range(count):
                grant_fragment(current, module_config, item_id, now)
        elif grant_scalar(current, detail, item_id, count, module_config):
            pass
        elif kind == 'SCRAP':
            if module_config is None:
                raise ValueError('零件即时奖励缺少真实主题模块定义，未消耗来源道具')
            from .rogue6nodes import grant_scrap
            for _ in range(count):
                grant_scrap(current, detail, module_config, item_id, now=now)
        elif kind == 'GOLD': prop['gold'] += count
        elif kind == 'POPULATION': prop['population']['max'] += count
        elif kind == 'SQUAD_CAPACITY': prop['capacity'] += count
        elif kind == 'SPECIAL_ZONE_AP' and current.get('module', {}).get('gridZone') is not None:
            current['module']['gridZone']['stepRemain'] += count
            current['module']['gridZone']['needConfirmStepZero'] = False
        elif kind == 'HP':
            prop['hp']['current'] += count
            if prop['hp']['max'] > 0:
                prop['hp']['current'] = min(prop['hp']['max'], prop['hp']['current'])
        elif item_id == detail['gameConst'].get('maxHpItemId'):
            prop['hp']['max'] += count
            prop['hp']['current'] += count
        elif item_id == detail['gameConst'].get('shieldItemId'):
            prop['shield'] += count
        elif item_id == detail['gameConst'].get('keyItemId') and current['module'].get('vision'):
            current['module']['vision']['value'] += count
        elif kind == 'COPPER':
            from .roguecopper import gain
            for _ in range(count):
                gain(current, detail, module_config, item_id, now=now, rng=rng)
        else:
            raise ValueError('即时奖励没有可用的本主题处理器: ' + str(item_id))


def add_ticket(current, ticket_id, now, source='initial'):
    index = 0
    tickets = current['inventory']['recruit']
    while f't_{index}' in tickets: index += 1
    key = f't_{index}'
    tickets[key] = {'index': key, 'id': ticket_id, 'state': 0, 'list': [],
                    'result': None, 'ts': now, 'from': source,
                    'mustExtra': 0, 'needAssist': False, 'assistList': {}, 'starFriendAssistList': {}}
    return key


def add_relic(current, detail, relic_id, now, *, module_config=None, rng=None, unlocked_ids=(),
              reserved_indices=()):
    """把一件藏品放进探索背包，并结算它的即时效果。

    战斗奖励、藏品节点、事件都用这一个入口，保证「拿到藏品」的后续
    buff 计算（_buffs 读 inventory.relic）能立刻生效。
    """
    relic_def = (detail.get('relics') or {}).get(relic_id)
    if not relic_def:
        raise ValueError('藏品不存在')
    from .rogueimmediate import relic_reason
    reason = relic_reason(detail, relic_def, seen=(relic_id,))
    if reason:
        raise ValueError(reason)
    inv = current['inventory']['relic']
    if (relic_id == 'rogue_6_relic_legacy_1'
            and (current.get('game') or {}).get('theme') == 'rogue_6'):
        held = 0
        for item in inv.values():
            if isinstance(item, dict) and item.get('id') == relic_id:
                count = item.get('count', 1)
                if type(count) is not int or count < 0:
                    raise ValueError('热水壶库存数量无效')
                held += count
        if held >= 100:
            # Native catalogue: further acquisitions have no effect. No
            # synthetic inventory instance or immediate effect is created.
            return None
    # A voucher may outlive an exchanged source relic. Reusing its numeric
    # instance key would make the old voucher target a new, unrelated relic.
    reserved = {ticket.get('_relicIndex') for ticket in
                (current.get('inventory', {}).get('recruit') or {}).values()
                if isinstance(ticket, dict) and isinstance(ticket.get('_relicIndex'), str)}
    reserved.update(reserved_indices)
    index = 0
    while f'r_{index}' in inv or f'r_{index}' in reserved:
        index += 1
    key = f'r_{index}'
    entry = {'index': key, 'id': relic_id, 'count': 1, 'ts': now}
    for buff in relic_def.get('buffs', []):
        if not isinstance(buff, dict) or buff.get('key') not in (
                'layer_zone_end_battle', 'layer_meet_node_types', 'layer_after_battle_node',
                'layer_after_battle_data', 'layer_pass_stage',
                'layer_after_perfect_battle', 'layer_node_in',
                'layer_zone_in_up_elite_down', 'layer_pass_sky_battle', 'layer_teleport_in',
                'layer_inspiration', 'layer_battle_cost_inspiration', 'layer_copper_draw'):
            continue
        fields = {row.get('key'): row for row in buff.get('blackboard', [])
                  if isinstance(row, dict)}
        init = fields.get('init', {}).get('value', 0)
        maximum = fields.get('max', {}).get('value', 99)
        if (type(init) in (int, float) and float(init).is_integer()
                and type(maximum) in (int, float) and float(maximum).is_integer()):
            entry['layer'] = max(0, min(int(maximum), int(init)))
        break
    inv[key] = entry
    tickets_before = set(current['inventory']['recruit'])
    _immediate(current, relic_def, detail, now=now, module_config=module_config, rng=rng,
               unlocked_ids=unlocked_ids)
    from .roguereliceffects import sync
    sync(current, detail, module_config)
    if current['game']['theme'] == 'rogue_4':
        from .roguereliceffects import refresh_nodes
        area = current['map']['zones'].get(str(current['player']['cursor']['zone']), {})
        if area.get('zoneType') == 'NORMAL':
            refresh_nodes(current, detail, area['nodes'], acquired=relic_def)
    new_tickets = set(current['inventory']['recruit']) - tickets_before
    if new_tickets:
        from .roguetraining import training_tickets
        training = training_tickets(detail)
        for ticket_key in new_tickets:
            ticket = current['inventory']['recruit'][ticket_key]
            if ticket.get('from') == 'relic' and training.get(ticket.get('id')) == relic_id:
                ticket['_relicIndex'] = key
    return key


def _set_recruit_training(candidate, source, char, characters, limit):
    """Render the owned training snapshot at a recruit/promotion cap."""
    cap = min(source['evolvePhase'], _phase(limit['evolvePhase']), len(char['phases']) - 1)
    candidate['evolvePhase'] = cap
    candidate['level'] = min(source['level'], char['phases'][cap]['maxLevel']) if cap == source['evolvePhase'] else char['phases'][cap]['maxLevel']
    candidate['exp'] = 0
    candidate['mainSkillLvl'] = min(source.get('mainSkillLvl', 1), limit['skillLevel'])
    # Start from owned skills/equipment each time, including a direct-upgrade
    # render after the FREE draw. Reusing E1-capped skills would lose mastery.
    candidate['skills'] = deepcopy(source.get('skills') or [])
    candidate['tmpl'] = deepcopy(source.get('tmpl') or {})
    candidate['currentEquip'] = deepcopy(source.get('currentEquip')) if cap >= 2 else None
    for skill, skilldef in zip(candidate['skills'], char.get('skills', [])):
        skill['unlock'] = int(_phase(skilldef['unlockCond']['phase']) <= cap
                              and skilldef['unlockCond']['level'] <= candidate['level'])
        skill['specializeLevel'] = min(skill.get('specializeLevel', 0), limit['skillSpecializeLevel'])
    if candidate['skills']:
        selected = source.get('defaultSkillIndex')
        candidate['defaultSkillIndex'] = (selected if type(selected) is int and 0 <= selected < len(candidate['skills']) and candidate['skills'][selected]['unlock'] else next((i for i,s in enumerate(candidate['skills']) if s['unlock']), -1))
    for template_id, template in candidate['tmpl'].items():
        template_def = characters.get(template_id)
        if not template_def: continue
        for skill, skilldef in zip(template.get('skills', []), template_def.get('skills', [])):
            skill['unlock'] = int(_phase(skilldef['unlockCond']['phase']) <= cap
                                  and skilldef['unlockCond']['level'] <= candidate['level'])
            skill['specializeLevel'] = min(skill.get('specializeLevel', 0), limit['skillSpecializeLevel'])
        if cap < 2: template['currentEquip'] = None
        if template.get('skills'):
            selected = template.get('defaultSkillIndex')
            template['defaultSkillIndex'] = (selected if type(selected) is int and 0 <= selected < len(template['skills']) and template['skills'][selected]['unlock'] else next((i for i,s in enumerate(template['skills']) if s['unlock']), -1))


def _preview_direct_upgrade(candidate, source, current, detail, private, characters):
    from .roguedirectupgrade import preview
    if (source and source.get('evolvePhase', 0) >= 2
            and preview(current, detail, private, candidate)):
        _set_recruit_training(candidate, source, characters[candidate['charId']],
                              characters, detail['detailConst']['charUpgradeTable']['1'])
        candidate['upgradePhase'] = 1


def _is_elite_protocol(ticket, current):
    return (current.get('game', {}).get('theme') == 'rogue_6'
            and ticket.get('id') in {f'rogue_6_recruit_ticket_double_{i}_vip' for i in range(1, 5)})


def _preview_elite_protocol(candidate, source, ticket, current, detail, characters):
    """Render the four observed Black-flow elite protocol vouchers' new hires.

    Existing recruits remain ordinary promotions; owned training is the cap.
    Ticket identity is explicit because the table's extraEliteNum is zero.
    """
    if (not _is_elite_protocol(ticket, current) or candidate.get('isUpgrade')
            or not source or source.get('evolvePhase', 0) < 2
            or candidate.get('charId') not in characters):
        return
    _set_recruit_training(candidate, source, characters[candidate['charId']], characters,
                          detail['detailConst']['charUpgradeTable']['1'])
    candidate['upgradePhase'] = 1


def _repair_saved_promotion(candidate, current, ticket, detail):
    """Keep old active vouchers from erasing an existing recruit's identity.

    The pre-fix VIP draw also made some promotions free. Only correct that
    identifiable zero-price case; keep saved new-recruit draws untouched.
    """
    if not candidate.get('isUpgrade'):
        return
    previous = current['troop']['chars'].get(str(candidate.get('troopInstId')))
    if not previous or previous.get('charId') != candidate.get('charId'):
        raise ValueError('进阶目标与当前干员不一致，未消耗招募券')
    candidate['type'] = previous.get('type', 'NORMAL')
    from .roguetickets import ticket_definition
    definition = ticket_definition(detail, ticket['id']) or {}
    bonus_rarities = {_rank(r) for r in definition.get('extraFreeRarity') or []}
    from .roguetraining import training_tickets
    if (ticket['id'] in training_tickets(detail)
            or ticket['id'] in (detail.get('upgradeTickets') or {})):
        candidate['population'] = 0
        return
    if (ticket.get('from') != 'initial' and candidate.get('population') == 0
            and _rank(candidate['rarity']) in bonus_rarities):
        candidate['population'] = _hope_cost(current, detail, candidate, upgrade=True, ticket_id=ticket['id'])


def _temporary_source(char_id, characters, topic_table, now=0):
    """Construct a temporary operator independently of account training."""
    from .mailcore import _build_char_instance, _apply_max_training
    definition = characters[char_id]
    source = _build_char_instance(0, char_id, definition, 'JP', now)
    _apply_max_training({}, {'0': source}, characters, [char_id], with_modules=True)
    preferred = ((topic_table.get('constant') or {}).get('predefinedChars') or {}).get(char_id, {}).get('uniEquipId')
    if preferred and (source.get('equip') or {}).get(preferred, {}).get('locked') == 0:
        source['currentEquip'] = preferred
    return source


def _initial_squad_recruits(user, current, detail, topic_table, characters, relic_id, *, now):
    """Apply table-backed starting recruits for the supported squad variants."""
    theme = current['game']['theme']
    supported = {'rogue_4': {'rogue_4_band_3', 'rogue_4_relic_explore_8'},
                 'rogue_5': {'rogue_5_band_3', 'rogue_5_band_4', 'rogue_5_band_23_5'},
                 'rogue_6': {'rogue_6_band_3', 'rogue_6_band_22'}}
    if relic_id not in supported.get(theme, set()):
        return []
    buffs = (detail['relics'].get(relic_id) or {}).get('buffs') or []
    entries = [b for b in buffs if b.get('key') == 'immediate_recruit']
    if not entries:
        raise ValueError('特勤分队初始干员配置异常')
    ids = []
    for entry in entries:
        fields = {row.get('key'): row.get('valueStr') for row in entry.get('blackboard', [])}
        raw = fields.get('char_list')
        if not isinstance(raw, str) or not raw:
            raise ValueError('特勤分队初始干员配置异常')
        ids.extend(raw.split(','))
    predefined = (topic_table.get('constant') or {}).get('predefinedChars') or {}
    if (not ids or len(ids) != len(set(ids)) or any(
            cid not in characters or cid not in predefined or not characters[cid].get('phases')
            or predefined[cid].get('recruitType') not in ('THIRD_LOW', 'THIRD', 'FREE') for cid in ids)):
        raise ValueError('特勤分队初始干员定义异常')
    roster = current['troop']['chars']
    existing = {c.get('charId') for c in roster.values() if isinstance(c, dict)}
    if relic_id == 'rogue_4_relic_explore_8':
        ids = [cid for cid in ids if cid not in existing]
    elif existing.intersection(ids):
        raise ValueError('特勤分队初始干员已存在')
    from .specialoperator import apply_inrun_tree
    from .roguesystemmasters import apply_candidate_snapshot, on_recruit
    from .roguerecruitbuffs import preview
    from . import spcharmissions
    mission_defs = spcharmissions.load_defs(spcharmissions.excel_dir())
    result = []
    for cid in ids:
        definition = characters[cid]
        source = _temporary_source(cid, characters, topic_table, now)
        candidate = deepcopy(source)
        _set_recruit_training(candidate, source, definition, characters,
                              detail['detailConst']['charUpgradeTable']['0'])
        if not candidate.get('skills'):
            candidate['mainSkillLvl'] = 1
        inst = max([int(k) for k in roster] + [0]) + 1
        candidate.update(instId=inst, type=predefined[cid]['recruitType'],
                         rarity=definition['rarity'], profession=definition['profession'],
                         upgradeLimited=False, upgradePhase=0, isUpgrade=False,
                         isCure=False, population=0, charBuff=preview(current, detail),
                         troopInstId=0)
        apply_inrun_tree(candidate, user)
        apply_candidate_snapshot(candidate, current, user.get('_rogueOffline') or {})
        roster[str(inst)] = candidate
        on_recruit(current, user['_rogueOffline'], detail, topic_table['modules'][theme],
                   candidate, ticket_id='initial-squad:' + relic_id + ':' + cid, now=now)
        spcharmissions.recruit(user, user['_rogueOffline'], mission_defs,
                               char_id=cid, upgraded=False,
                               mode_grade=current['game'].get('modeGrade', 0))
        result.append(deepcopy(candidate))
    return result


def _require_supported_recruit_ticket(ticket, detail):
    # Historical active lists from the former normal-only handler are not a
    # valid random temporary candidate. Preserve the ticket without spending.
    item = (detail.get('items') or {}).get(ticket.get('id')) or {}
    if item.get('subType') in ('TEMP_TICKET', 'SINGLE_RAND_FREE') and ticket.get('state') == 1:
        rows = ticket.get('list') or []
        if len(rows) != 1 or rows[0].get('type') != 'FREE' or rows[0].get('isUpgrade'):
            raise ValueError('旧随机临招券候选无效，请关闭招募后重新取得券')


def _natural_temp_chance(current, detail):
    """Compatibility policy: 5% base plus table pa percentage points.

    Official server conversion and weighting are not public. Ignore used
    relics, count each active instance once, and bound chance to [0, 1].
    """
    chance = 0.05
    for owned in (current.get('inventory', {}).get('relic') or {}).values():
        if not isinstance(owned, dict) or owned.get('used'):
            continue
        relic = (detail.get('relics') or {}).get(owned.get('id')) or {}
        for buff in relic.get('buffs') or []:
            if buff.get('key') != 'recruit_extra_prob':
                continue
            board = {row.get('key'): row.get('value') for row in buff.get('blackboard') or []}
            pa = board.get('pa')
            if type(pa) in (int, float) and 0 <= pa <= 100:
                chance += pa / 100
    return min(1.0, chance)


def _candle_only(current, ticket, candidate):
    if current['game']['theme'] != 'rogue_5' or not candidate.get('isUpgrade'):
        return None
    previous = current['troop']['chars'].get(str(candidate.get('troopInstId')))
    if not previous or previous.get('upgradePhase', 0) < 1 or previous['charId'] != candidate['charId']:
        return None
    from .mailcore import load_roguelike_topic
    candle = load_roguelike_topic()['modules']['rogue_5']['candle']
    if ticket['id'] in candle['candleTicketIdList']:
        return previous, candle['moduleConsts']['candleHolderBuffId']
    return None


def _options(user, current, ticket, detail, characters, *, rng=None, allow_natural=True):
    if current['game']['theme'] == 'rogue_2' and ticket['id'] == 'rogue_2_custom_ticket_purify':
        from .rogueending23 import purify_options
        return purify_options(current, detail)
    from .roguetickets import ticket_definition
    definition = ticket_definition(detail, ticket['id'])
    if not definition:
        raise ValueError('招募券不存在')
    professions = definition.get('professionList') or []
    rarities = {_rank(r) for r in definition.get('rarityList', [])}
    existing = {c['charId']: c for c in current['troop']['chars'].values()}
    result = []
    sources = {}
    free_rarities = {_rank(r) for r in (definition.get('extraFreeRarity') or [])}
    initial_free = ticket.get('from') == 'initial'
    from .roguetraining import training_tickets, ticket_buffs
    training_free = ticket['id'] in training_tickets(detail)
    training_char_buffs = ticket_buffs(detail, ticket['id'])
    item = (detail.get('items') or {}).get(ticket['id']) or {}
    random_temp = item.get('subType') in ('TEMP_TICKET', 'SINGLE_RAND_FREE')
    from .mailcore import load_roguelike_topic
    topic_table = load_roguelike_topic()
    candle = (topic_table['modules'].get('rogue_5') or {}).get('candle') or {}
    light = current['game']['theme'] == 'rogue_5' and ticket['id'] in candle.get('candleTicketIdList', ())
    away = set(map(str, current['troop'].get('expedition') or []))
    if random_temp:
        pool = []
        for cid, row in (topic_table.get('constant', {}).get('predefinedChars') or {}).items():
            char = characters.get(cid)
            if (not row.get('canBeFree') or row.get('recruitType') != 'FREE'
                    or cid in existing or not char or char.get('profession') not in professions
                    or _rank(char.get('rarity')) not in rarities or not char.get('phases')):
                continue
            pool.append(cid)
        if not pool:
            return []
        cid = (rng or random.SystemRandom()).choice(sorted(pool))
        source = _temporary_source(cid, characters, topic_table)
        char = characters[cid]
        phase_index = int(item['subType'] == 'TEMP_TICKET')
        candidate = deepcopy(source)
        _set_recruit_training(candidate, source, char, characters,
                              detail['detailConst']['charUpgradeTable'][str(phase_index)])
        candidate.update(instId=0, type='FREE', rarity=char['rarity'],
                         profession=char['profession'], upgradeLimited=False,
                         upgradePhase=phase_index, isUpgrade=False, isCure=False,
                         population=0, charBuff=[], troopInstId=0)
        from .specialoperator import apply_inrun_tree
        from .roguerecruitbuffs import preview
        apply_inrun_tree(candidate, user)
        candidate['charBuff'] = list(dict.fromkeys([*preview(current, detail),
                                                    *training_char_buffs]))
        return [candidate]
    sources_by_id = {source.get('charId'): source for source in
                     (user.get('troop') or {}).get('chars', {}).values() if source.get('charId')}
    # Temporary recruits retain their own fully-trained snapshot even if the
    # player has not obtained them or their account copy is undertrained.
    for cid, previous in existing.items():
        if previous.get('type') == 'FREE' and cid in characters:
            sources_by_id[cid] = _temporary_source(cid, characters, topic_table)
    for source in sources_by_id.values():
        cid = source.get('charId')
        char = characters.get(cid)
        if not char or char.get('profession') not in professions:
            continue
        rarity = _rank(char['rarity'])
        if rarity not in rarities: continue
        previous = existing.get(cid)
        if light and previous and str(previous['instId']) in away:
            continue
        if light and previous and previous.get('upgradePhase', 0) >= 1:
            buff = candle['moduleConsts']['candleHolderBuffId']
            if buff not in previous.get('charBuff', []):
                candidate = deepcopy(previous)
                candidate.update(instId=len(result), troopInstId=int(previous['instId']),
                                 isUpgrade=True, isCure=False, population=0)
                candidate.setdefault('charBuff', []).append(buff)
                result.append(candidate)
            continue
        if ticket['id'] in detail.get('upgradeTickets', {}) and not previous:
            continue
        if previous and (previous.get('upgradePhase', 0) >= 1 or source['evolvePhase'] < 2):
            continue
        phase_index = 1 if previous else 0
        limit = detail['detailConst']['charUpgradeTable'][str(phase_index)]
        candidate = deepcopy(source)
        _set_recruit_training(candidate, source, char, characters, limit)
        sources[cid] = source
        # A pre-recruitment option ID is its stable list index, as in ODPY.
        # Hope modifiers filter by both fields, so price the real operator.
        candidate['rarity'] = char['rarity']
        candidate['profession'] = char['profession']
        hope_cost = _hope_cost(current, detail, candidate, upgrade=bool(previous),
                               private=user.get('_rogueOffline'), ticket_id=ticket['id'])
        if initial_free or training_free or ticket['id'] in (detail.get('upgradeTickets') or {}):
            hope_cost = 0
        # Promotion changes training, not the existing recruit's identity.
        recruit_type = previous.get('type', 'NORMAL') if previous else 'NORMAL'
        candidate.update(instId=len(result), type=recruit_type, rarity=char['rarity'],
                         profession=char['profession'], upgradeLimited=source['evolvePhase'] < 2,
                         upgradePhase=phase_index, isUpgrade=bool(previous), isCure=False,
                         population=hope_cost,
                         charBuff=deepcopy(previous.get('charBuff', [])) if previous else [],
                         troopInstId=int(previous['instId']) if previous else 0)
        from .specialoperator import apply_inrun_tree
        apply_inrun_tree(candidate, user)
        from .roguesystemmasters import apply_candidate_snapshot
        apply_candidate_snapshot(candidate, current, user.get('_rogueOffline') or {})
        from .roguerecruitbuffs import preview
        candidate['charBuff'] = list(dict.fromkeys([*candidate['charBuff'], *preview(current, detail)]))
        candidate['charBuff'] = list(dict.fromkeys([
            *candidate['charBuff'], *training_char_buffs]))
        result.append(candidate)
    # Known guaranteed bonus and ordinary-ticket low-probability appearances.
    # Official server probabilities are unpublished: 5% per ordinary voucher
    # is an explicit offline compatibility policy, not an official rate.
    # Upgrade-only tickets do not create a new recruit.
    temp_rarities = set(free_rarities)
    guaranteed_6 = ((user.get('_rogueOffline') or {}).get('phantomGuaranteeTemp6') or [])
    if ticket.get('index') in guaranteed_6 and 6 in rarities:
        temp_rarities.add(6)
    if (not temp_rarities and allow_natural and ticket['id'] not in detail.get('upgradeTickets', {})
            and item.get('type') == 'RECRUIT_TICKET'):
        generator = rng or random.SystemRandom()
        if generator.random() < _natural_temp_chance(current, detail):
            temp_rarities = rarities.intersection({4, 5, 6})
    if temp_rarities:
        configured = (topic_table.get('constant', {}).get('predefinedChars') or {})
        eligible = sorted(cid for cid, row in configured.items()
                          if row.get('canBeFree') and row.get('recruitType') == 'FREE'
                          and cid not in existing and cid in characters
                          and characters[cid].get('profession') in professions
                          and _rank(characters[cid].get('rarity')) in temp_rarities
                          and characters[cid].get('phases'))
        if eligible:
            cid = (rng or random.SystemRandom()).choice(eligible)
            temp = _temporary_source(cid, characters, topic_table)
            temp_source = deepcopy(temp)
            _set_recruit_training(temp, temp_source, characters[cid], characters,
                                  detail['detailConst']['charUpgradeTable']['0'])
            chosen = next((row for row in result if row['charId'] == cid and not row['isUpgrade']), None)
            if chosen is None:
                temp.update(instId=len(result), rarity=characters[cid]['rarity'],
                            profession=characters[cid]['profession'], upgradePhase=0,
                            isUpgrade=False, isCure=False, charBuff=[], troopInstId=0)
                from .specialoperator import apply_inrun_tree
                from .roguerecruitbuffs import preview
                apply_inrun_tree(temp, user)
                temp['charBuff'] = list(dict.fromkeys([*preview(current, detail),
                                                       *training_char_buffs]))
                result.append(temp)
                chosen = temp
            else:
                for field in ('instId', 'rarity', 'profession', 'upgradePhase', 'isUpgrade',
                              'isCure', 'charBuff', 'troopInstId'):
                    temp[field] = deepcopy(chosen[field])
                chosen.clear()
                chosen.update(temp)
            # Direct-upgrade previews need the uncapped temporary template,
            # including when the random FREE candidate replaces an owned one.
            sources[cid] = temp_source
            chosen.update(type='FREE', population=0, upgradeLimited=False)
    for candidate in result:
        if _candle_only(current, ticket, candidate):
            continue
        if light:
            buff = candle['moduleConsts']['candleHolderBuffId']
            if buff not in candidate['charBuff']:
                candidate['charBuff'].append(buff)
        _preview_elite_protocol(candidate, sources[candidate['charId']], ticket,
                                current, detail, characters)
        _preview_direct_upgrade(candidate, sources[candidate['charId']], current,
                                detail, user.get('_rogueOffline') or {}, characters)
    return result


def _removed_dict_keys(before, after):
    """Native dictionary tombstones; arrays and nulls are replaced by modified.

    Sending the whole surviving dictionary in modified still merges its keys.
    Explicit deleted paths are needed for discarded scraps and replaced maps.
    """
    if not isinstance(before, dict) or not isinstance(after, dict):
        return {}
    removed = {}
    for key, value in before.items():
        if key not in after:
            removed[key] = None
        elif isinstance(value, dict) and isinstance(after[key], dict):
            nested = _removed_dict_keys(value, after[key])
            if nested:
                removed[key] = nested
    return removed


def _wire_deleted(removed):
    """Native map deletions use a list of keys at the map's own path.

    A {instance: null} object is not that list and leaves stale client objects.
    The pinned reference documents bag:["c_N"] for the same native map patch.
    """
    if not isinstance(removed, dict):
        return removed
    if removed and all(value is None for value in removed.values()):
        return list(removed)
    return {key: _wire_deleted(value) for key, value in removed.items()}


def _modified_fields(before, after):
    """Send changed fields only, keeping arrays/scalars as complete values."""
    if not isinstance(before, dict) or not isinstance(after, dict):
        return deepcopy(after)
    modified = {}
    for key, value in after.items():
        if key not in before:
            modified[key] = deepcopy(value)
        elif value != before[key]:
            changed = _modified_fields(before[key], value)
            if changed != {} or not isinstance(value, dict):
                modified[key] = changed
    return modified


def _split_zone_node_deletions(removed, modified):
    """Keep removed node IDs as a native list when retained stages change.

    The node map is a dictionary, while stage is a nullable node field. Mixing
    removed node IDs and nested field deletions produces an object where the
    client expects a list of node IDs. duelStage is an offline-only field.
    """
    zones = (((removed.get('map') or {}).get('zones')) or {})
    for zone_id, zone in zones.items():
        nodes = zone.get('nodes') if isinstance(zone, dict) else None
        if not isinstance(nodes, dict):
            continue
        nested = {key: value for key, value in nodes.items() if value is not None}
        if not nested or any(not isinstance(value, dict)
                             or not set(value).issubset({'stage', 'duelStage'})
                             or any(item is not None for item in value.values())
                             for value in nested.values()):
            continue
        for key, value in nested.items():
            if 'stage' in value:
                target = modified.setdefault('map', {}).setdefault('zones', {}).setdefault(
                    zone_id, {}).setdefault('nodes', {}).setdefault(key, {})
                target['stage'] = None
            del nodes[key]
        if not nodes:
            del zone['nodes']
    map_removed = removed.get('map') or {}
    map_zones = map_removed.get('zones') or {}
    for zone_id in list(map_zones):
        if map_zones[zone_id] == {}:
            del map_zones[zone_id]
    if map_removed.get('zones') == {}:
        del map_removed['zones']
    if removed.get('map') == {}:
        del removed['map']


def _settle_run(updated, current, detail, private, *, now, consume=False):
    """Create one cached ending response and preserve only real carry data.

    官方语义（两份参考实现一致）：gameSettle 只返回结算数据；GAME_SETTLE
    待办由客户端随后的 finishEvent 消费时才清局。经典主题（rogue_1–5）的
    结局 UI 在响应返回后仍在使用当前局数据，同响应清空 rlv2.current 会
    让其卡死（2026-10-23 水月两次战败结算复现）；rogue_6 的 RL06 结局 UI
    对此不敏感。RL06和傀影战败在gameSettle消费，其余保留至关闭或明确新开局。
    """
    _normalize_legacy_ending(current, private, detail)
    queued = next((p.get('content', {}).get('result')
                   for p in (current.get('player', {}).get('pending') or [])
                   if p.get('type') == 'GAME_SETTLE'), None)
    if not any(private.get(key) for key in ('runFailed', 'routeComplete', 'endingResult')):
        if isinstance(queued, dict) and isinstance(queued.get('brief'), dict):
            private['endingResult'] = deepcopy(queued)
            if queued['brief'].get('success'):
                private['routeComplete'] = True
            else:
                private['runFailed'] = True
        else:
            raise ValueError('当前探索尚未结束，不能结算')
    success = bool(private.get('routeComplete') or
                   ((private.get('endingResult') or {}).get('brief') or {}).get('success'))
    if not private.get('endingResult'):
        from .rogueending import prepare as prepare_ending
        prepare_ending(current, private, now=now, success=success)
    from .rogueending import response as ending_response, growth_award
    receipt = private.get('scoreAward')
    if receipt is not None:
        result = deepcopy(receipt['result'])
    else:
        result = ending_response(updated, current, detail, private, now=now)
        brief = result['game']['brief']
        # grade is omitted from the compact response; use the same run value.
        brief_for_growth = {**brief, 'modeGrade': current['game'].get('modeGrade', 0)}
        transition = growth_award(updated, detail, private, brief_for_growth,
                                  result['game']['score']['score'])
        updated['rlv2']['outer'][brief['theme']]['bp']['point'] = transition['to']
        result['game']['score']['bp'] = deepcopy(transition)
        from .roguebank import ending_bonus
        bank_transition = ending_bonus(updated, detail, private, brief_for_growth)
        private['scoreAward'] = {'theme': brief['theme'], 'transition': transition,
                                 'result': deepcopy(result)}
        if bank_transition is not None:
            private['scoreAward']['bankTransition'] = bank_transition
    if not consume:
        return result
    passed = result['game']['record']['cntZone']
    from .roguestart import carry_from_run
    carry = carry_from_run(private, passed_zones=passed)
    _remember_fragments(current, private, carry)
    next_private = {'version': 2, 'carryByTheme': carry,
                    'lastSettlement': deepcopy(result)}
    if isinstance(private.get('scoreLedger'), dict):
        next_private['lastScoreLedger'] = deepcopy(private['scoreLedger'])
    if isinstance(private.get('scoreAward'), dict):
        next_private['lastScoreAward'] = deepcopy(private['scoreAward'])
    prior_source = private.get('expeditionEndingUnlockSource')
    if (private.get('expeditionEndingUnlocked') is True
            and prior_source in ('collection', 'successfulSettlement')):
        next_private['expeditionEndingUnlocked'] = True
        next_private['expeditionEndingUnlockSource'] = prior_source
    brief = (result.get('game') or {}).get('brief') or {}
    brief_theme = brief.get('theme')
    if (brief_theme in ('rogue_1', 'rogue_2', 'rogue_3', 'rogue_4', 'rogue_5', 'rogue_6')
            and brief.get('success') == 1
            and brief.get('mode') == 'NORMAL'
            and brief.get('ending') in (detail.get('endings') or {})):
        outer_topic = ((updated.get('rlv2') or {}).get('outer') or {}).get(brief_theme)
        if isinstance(outer_topic, dict):
            record = outer_topic.setdefault('record', {})
            from .rogueending import record_victory
            record_victory(record, detail, brief, current['game'].get('modeGrade', 0))
    from .roguerewards import preserve_dimension_unlock
    preserve_dimension_unlock(private, next_private, brief)
    from .roguealtendings import preserve_progress as preserve_alt_endings
    preserve_alt_endings(private, next_private, detail, {**brief, 'modeGrade': current['game'].get('modeGrade', 0)})
    if (type(brief.get('success')) is int and brief.get('success') == 1
            and brief.get('theme') == 'rogue_6'
            and brief.get('mode') == 'NORMAL'
            and brief.get('ending') in (detail.get('endings') or {})):
        next_private['expeditionEndingUnlocked'] = True
        next_private['expeditionEndingUnlockSource'] = 'successfulSettlement'
    from .rogue6exit import preserve_prayer_unlock, record_dlc1_success
    preserve_prayer_unlock(private, next_private)
    record_dlc1_success(next_private, detail, brief)
    from . import spcharmissions
    spcharmissions.ending(
        updated, private, spcharmissions.load_defs(_excel_dir()),
        brief=brief, band_id=brief.get('band') or '',
        char_ids=[c.get('charId') for c in current['troop']['chars'].values()],
        mode_grade=current['game'].get('modeGrade', 0))
    updated['rlv2']['current'] = {key: None for key in current}
    _carry_sp_progress(private, next_private)
    _carry_request_receipts(private, next_private)
    updated['_rogueOffline'] = next_private
    return result


def recover_pending_settle(user, topic_table, *, now):
    """登录兜底：结算后客户端未发 finishEvent 就退出的局，补一次清局与交接。

    consume=True 的 _settle_run 从 private.endingResult 幂等重建同一响应，
    不重算奖励；返回是否发生了清局。
    """
    current = (user.get('rlv2') or {}).get('current') or {}
    theme = (current.get('game') or {}).get('theme')
    pending = (current.get('player') or {}).get('pending') or []
    private = user.get('_rogueOffline') or {}
    if not theme or theme not in (topic_table.get('details') or {}):
        return False
    if not any(p.get('type') == 'GAME_SETTLE' for p in pending):
        return False
    if not private.get('endingResult'):
        return False
    _settle_run(user, current, topic_table['details'][theme], private,
                now=now, consume=True)
    return True


def _abandon_run(updated, current, private):
    """Retain verified next-run carry on a genuine give-up, without a win."""
    cursor = current.get('player', {}).get('cursor') or {}
    origin = ((private.get('portal') or {}).get('origin') or {})
    zone = int(origin.get('zone', cursor.get('zone', 0)))
    from .roguestart import carry_from_run
    if current['game']['theme'] == 'rogue_5':
        from .rogueexp import reward_zone
        zone = reward_zone(current, private)
    carry = carry_from_run(private, passed_zones=max(0, zone - 1))
    _remember_fragments(current, private, carry)
    # 建局后未选分队就放弃时，本主题 slot 已被 _new_game 挪进 startCarry；
    # 合并回 carry（passedZones 取大、legacy 去重拼接），否则上局积累静默清零。
    theme = (current.get('game') or {}).get('theme')
    slot = _start_carry_slot(private, theme)
    if isinstance(slot, dict):
        target = carry.setdefault(theme, {'passedZones': 0, 'legacy': []})
        target['passedZones'] = max(int(target.get('passedZones', 0) or 0),
                                    int(slot.get('passedZones', 0) or 0))
        target['legacy'] = list(dict.fromkeys(
            [*target.get('legacy', []), *slot.get('legacy', [])]))
    updated['rlv2']['current'] = {key: None for key in current}
    next_private = {'version': 2, 'carryByTheme': carry}
    from .roguerewards import preserve_dimension_unlock
    preserve_dimension_unlock(private, next_private)
    from .roguealtendings import preserve_progress as preserve_alt_endings
    preserve_alt_endings(private, next_private, None)
    _carry_sp_progress(private, next_private)
    _carry_request_receipts(private, next_private)
    updated['_rogueOffline'] = next_private
    prior_source = private.get('expeditionEndingUnlockSource')
    if (private.get('expeditionEndingUnlocked') is True
            and prior_source in ('collection', 'successfulSettlement')):
        updated['_rogueOffline']['expeditionEndingUnlocked'] = True
        updated['_rogueOffline']['expeditionEndingUnlockSource'] = prior_source
    from .rogue6exit import preserve_prayer_unlock
    preserve_prayer_unlock(private, updated['_rogueOffline'])


def _remember_fragments(current, private, carry):
    if current['game']['theme'] != 'rogue_4':
        return
    slot = carry.setdefault('rogue_4', {'passedZones': 0, 'legacy': []})
    if current['player']['cursor']['zone'] == 0:
        slot['fragments'] = _start_carry_slot(private, 'rogue_4').get('fragments', [])
    else:
        rows = current['module']['fragment']['fragments'].values()
        slot['fragments'] = [row['id'] for row in sorted(rows, key=lambda r: r.get('ts', 0))
                             if not row.get('used')][-5:]


def apply(user, path, body, topic_table, characters, *, now, rng=None):
    """Return (complete copied account, response); never persist or send HTTP."""
    if not isinstance(body, dict): raise ValueError('肉鸽请求必须是对象')
    path = path.split('?', 1)[0]
    if path == '/rlv2/battleFinish':
        private = user.get('_rogueOffline') or {}
        receipt = private.get('lastBattleResponse')
        if isinstance(receipt, dict):
            from .roguebattle import settlement_fingerprint
            from .roguerequestguard import _public_hash
            fingerprint = settlement_fingerprint(user, body)
            if (fingerprint == receipt.get('fingerprint')
                    and fingerprint in private.get('settlements', [])):
                if receipt.get('postPublicHash') == _public_hash(user) and isinstance(receipt.get('response'), dict):
                    from .roguewire import response as project_response
                    return deepcopy(user), project_response(deepcopy(receipt['response']))
                return deepcopy(user), {'result': 0, 'apFailReturn': 0, 'rewards': [],
                    'unusualRewards': [], 'additionalRewards': [],
                    'playerDataDelta': {'modified': {}, 'deleted': {}}}
    updated = deepcopy(user)
    if path in ('/rlv2/setPinned', '/rlv2/normal/unlockBuff'):
        from .rogueprogress import apply_outer_action
        delta = apply_outer_action(updated, topic_table, path, body)
        return updated, {'result': 0, 'playerDataDelta': {'modified': {'rlv2': delta}, 'deleted': {}}}
    extra = {}
    active = updated.get('rlv2', {}).get('current') or {}
    from .roguewire import repair_defaults
    repair_defaults(active)
    active_private = updated.get('_rogueOffline') or {}
    if (active.get('game') or {}).get('theme') == 'rogue_1' and 'phantomUnlockedRelics' not in active_private:
        from .roguerewards import snapshot_phantom_collection
        snapshot_phantom_collection(updated, active_private)
    if (active.get('game') or {}).get('theme') == 'rogue_6':
        from .roguerewards import preserve_dimension_unlock, recover_dimension_collection
        old_brief = (((active_private.get('lastSettlement') or {}).get('game') or {}).get('brief'))
        preserve_dimension_unlock(active_private, active_private, old_brief)
        recover_dimension_collection(updated, active_private)
    if 'startCarry' in active_private:
        active_private['startCarry'] = deepcopy(_start_carry_slot(
            active_private, (active.get('game') or {}).get('theme')))
    normalize_recruitment_costs(active, private=active_private)
    active_theme = (active.get('game') or {}).get('theme')
    if active_theme in ('rogue_2', 'rogue_5'):
        for area in ((active.get('map') or {}).get('zones') or {}).values():
            for node in (area.get('nodes') or {}).values():
                if active_theme == 'rogue_2' and node.get('type') == 32768:
                    node['type'] = 32
                elif active_theme == 'rogue_5' and node.get('type') == 64 and (area.get('id') or '').startswith('zone_sky_'):
                    node['type'] = 512
    if (active.get('game') or {}).get('theme') == 'rogue_3':
        from .roguechaos import sync_visibility
        sync_visibility(active)
    if ((active.get('game') or {}).get('theme') == 'rogue_2'
            and not ((active.get('module') or {}).get('dice') or {}).get('id')):
        detail2 = topic_table['details']['rogue_2']
        has_die_source = any(
            buff.get('key') == 'set_dice'
            for owned in (active.get('inventory', {}).get('relic') or {}).values()
            if isinstance(owned, dict) and not owned.get('used')
            for buff in (detail2['relics'].get(owned.get('id')) or {}).get('buffs') or [])
        if has_die_source:
            from .roguenumeric23 import restored_dice
            recovered = restored_dice(active, detail2, topic_table['modules']['rogue_2'])
            if recovered is not None:
                active['module']['dice'] = recovered
    if (active.get('game') or {}).get('theme') == 'rogue_1':
        _normalize_legacy_ending(active, updated.get('_rogueOffline') or {},
                                 topic_table['details']['rogue_1'])
        from .rogue1ending2 import sync_boss_nodes
        sync_boss_nodes(active, topic_table['details']['rogue_1'],
                        updated.get('_rogueOffline') or {})
    if (active.get('game') or {}).get('theme') in ('rogue_5', 'rogue_6'):
        from .roguestash import repair as repair_stash
        repair_stash(active, topic_table['details'][active['game']['theme']])
    if (active.get('game') or {}).get('theme') == 'rogue_5':
        from .roguecopper import repair_draw_hit_reason
        repair_draw_hit_reason(active, updated.get('_rogueOffline'))
    if (active.get('game') or {}).get('theme') == 'rogue_6':
        from .roguestart import repair_initial_state
        repair_initial_state(active)
        from .rogueportal import repair_saved_zone
        repair_saved_zone(active, updated.get('_rogueOffline') or {})
        from .roguevehicles import normalize_inventory
        normalize_inventory(active, topic_table['modules']['rogue_6'],
                            updated.setdefault('_rogueOffline', {}))
        from .rogueexploration import restore_visibility
        restore_visibility(active)
        from .roguegifts import sync_scrap_layers
        sync_scrap_layers(active, topic_table['details']['rogue_6'])
    if (path in ('/rlv2/gameSettle', '/rlv2/finishGame', '/rlv2/finishEvent')
            and not (updated.get('rlv2', {}).get('current', {}).get('game') or {}).get('theme')
            and (updated.get('_rogueOffline') or {}).get('lastSettlement')):
        cached = updated['_rogueOffline']['lastSettlement']
        if path == '/rlv2/finishEvent':
            return updated, {'result': 0, 'playerDataDelta': {'modified': {}, 'deleted': {}}}
        _normalize_legacy_brief((cached.get('game') or {}).get('brief'),
                                topic_table['details'].get('rogue_1') or {})
        return updated, {'result': 0, **deepcopy(updated['_rogueOffline']['lastSettlement']),
                         'playerDataDelta': {'modified': {}, 'deleted': {}}}
    if path == '/rlv2/createGame':
        current = _new_game(updated, body, topic_table, now, rng=rng)
    else:
        current = updated.get('rlv2', {}).get('current') or {}
        theme = (current.get('game') or {}).get('theme')
        if theme not in topic_table['details']:
            raise ValueError('当前没有可继续的肉鸽探索，请先开始探索')
        detail = topic_table['details'][theme]
        from .roguebank import snapshot as bank_snapshot
        bank_snapshot(updated, current, updated.setdefault('_rogueOffline', {}))
        if path == '/rlv2/useStashedTicket' and body in ({}, {'id': ''}, {'id': None}):
            # The leave callback uses StashedTicketUseResponse too. Never
            # let an empty selection close a different pending event.
            _pending(current, 'USE_STASHED_TICKET')
            path = '/rlv2/finishEvent'
        if path in ('/rlv2/nodeMission/closeTip', '/rlv2/nodeMission/giveUp'):
            mission = current['player'].get('nodeMission') or {}
            if (theme != 'rogue_2' or body or mission.get('id') not in detail['taskData']
                    or updated['_rogueOffline'].get('battle') or updated['_rogueOffline'].get('routeComplete')):
                raise ValueError('当前没有可操作的节点任务')
            if path.endswith('/closeTip'):
                if mission.get('tip') is not True:
                    raise ValueError('任务提示已经关闭')
                mission['tip'] = False
            elif mission.get('state') == 'NOT_COMPLETED' or (type(mission.get('state')) is int and mission['state'] == 0):
                current['player']['nodeMission'] = None
            else:
                raise ValueError('不能放弃已完成的节点任务')
        elif path in ('/rlv2/bankPut', '/rlv2/bankWithdraw'):
            from .roguebank import operate
            operate(updated, current, detail, updated['_rogueOffline'],
                    'put' if path.endswith('/bankPut') else 'withdraw', body,
                    rng=rng, module_config=topic_table.get('modules', {}).get(theme))
        elif path == '/rlv2/stashRecruitTicket':
            from .roguestash import stash
            stash(current, detail, body.get('index'))
            if not current['player']['pending']:
                current['player']['state'] = 'WAIT_MOVE'
        elif path == '/rlv2/useStashedTicket':
            from .roguestash import use
            key = use(current, detail, body.get('id'), now=now)
            updated, nested = apply(updated, '/rlv2/activeRecruitTicket', {'id': key},
                                    topic_table, characters, now=now, rng=rng)
        elif path == '/rlv2/chooseInitialRelic':
            extra['items'] = []
            pending = _pending(current, 'GAME_INIT_RELIC')['initRelic']
            key = str(body.get('select'))
            if key not in pending['items']: raise ValueError('分队选项不存在')
            relic_id = pending['items'][key]['id']
            current['inventory']['relic']['r_0'] = {'index': 'r_0', 'id': relic_id, 'count': 1, 'ts': now}
            _immediate(current, detail['relics'][relic_id], detail, now=now,
                       module_config=topic_table['modules'][theme], rng=rng)
            recruits = _initial_squad_recruits(updated, current, detail, topic_table,
                                               characters, relic_id, now=now)
            if recruits:
                extra['chars'] = recruits
            current['player']['pending'].pop(0)
            if theme == 'rogue_6':
                from .roguestart import queue_after_initial_relic
                queue_after_initial_relic(current, updated['_rogueOffline'], detail,
                                          topic_table['modules'][theme], rng=rng)
        elif path == '/rlv2/chooseInitialRecruitSet':
            pending = _pending(current, 'GAME_INIT_RECRUIT_SET')['initRecruitSet']
            selected = body.get('select')
            if selected not in pending['option']:
                raise ValueError('初始招募组合不存在')
            current['player']['pending'].pop(0)
            target = _pending(current, 'GAME_INIT_RECRUIT')['initRecruit']
            generator = rng or random.SystemRandom()
            all_profs = ('pioneer', 'warrior', 'tank', 'sniper', 'caster', 'support', 'medic', 'special')
            if selected == 'recruit_group_random' and theme in ('rogue_1', 'rogue_2', 'rogue_3', 'rogue_4', 'rogue_5'):
                picked = generator.sample(all_profs, 3)
                sp_slot = generator.randrange(3)
                for idx, profession in enumerate(picked):
                    suffix = '_sp' if idx == sp_slot and f'{theme}_recruit_ticket_{profession}_sp' in detail['recruitTickets'] else ''
                    ticket_id = f'{theme}_recruit_ticket_{profession}{suffix}'
                    if ticket_id not in detail['recruitTickets']:
                        raise ValueError('初始招募券配置缺失')
                    target['tickets'].append(add_ticket(current, ticket_id, now))
            else:
                for profession in GROUPS[selected]:
                    ticket_id = f'{theme}_recruit_ticket_{profession}'
                    if ticket_id not in detail['recruitTickets']: raise ValueError('初始招募券配置缺失')
                    target['tickets'].append(add_ticket(current, ticket_id, now))
            if theme in ('rogue_1', 'rogue_2', 'rogue_3', 'rogue_4', 'rogue_5'):
                for owned in (current.get('inventory', {}).get('relic') or {}).values():
                    if owned.get('used'):
                        continue
                    for buff in (detail.get('relics', {}).get(owned.get('id')) or {}).get('buffs') or []:
                        if buff.get('key') != 'initial_recruit_reward':
                            continue
                        board = {row.get('key'): row for row in buff.get('blackboard', [])}
                        pool_id = board.get('id', {}).get('valueStr')
                        suffix = ('_sp' if pool_id == 'pool_init_recruit_random_sp'
                                  else '_vip' if pool_id == 'pool_init_recruit_random_vip' else None)
                        count = int(board.get('count', {}).get('value', 0))
                        if pool_id in detail['recruitTickets']:
                            for _ in range(count):
                                target['tickets'].append(add_ticket(current, pool_id, now))
                        elif suffix:
                            sp_pool = [f'{theme}_recruit_ticket_{p}{suffix}' for p in all_profs
                                       if f'{theme}_recruit_ticket_{p}{suffix}' in detail['recruitTickets']]
                            for _ in range(max(0, count)):
                                if sp_pool:
                                    target['tickets'].append(add_ticket(current, generator.choice(sp_pool), now))
        elif path == '/rlv2/activeRecruitTicket':
            key = body.get('id')
            ticket = current['inventory']['recruit'].get(key) if isinstance(key, str) else None
            if not ticket or ticket['state'] not in (0, 1): raise ValueError('该招募券已使用或不存在')
            _require_supported_recruit_ticket(ticket, detail)
            if ticket['state'] == 0:
                if current['player']['pending'] and current['player']['pending'][0]['type'] == 'RECRUIT':
                    raise ValueError('请先完成当前招募')
                options = _options(updated, current, ticket, detail, characters, rng=rng)
                if not options:
                    raise ValueError('当前招募券没有可选干员，未消耗该招募券')
                ticket['list'] = options
                ticket['state'] = 1
                current['player']['pending'].insert(0, {'type': 'RECRUIT', 'index': key, 'content': {'recruit': {'ticket': key}}})
                if ticket.get('from') != 'initial' and current['player']['state'] == 'WAIT_MOVE':
                    current['player']['state'] = 'PENDING'
            elif ticket['id'] != 'rogue_2_custom_ticket_purify':
                # Repair deterministic squad training on a pre-fix active
                # voucher without rerolling its saved FREE candidates.
                sources = {c['charId']: c for c in updated.get('troop', {}).get('chars', {}).values()}
                for candidate in ticket.get('list') or []:
                    if _candle_only(current, ticket, candidate):
                        continue
                    _repair_saved_promotion(candidate, current, ticket, detail)
                    source = sources.get(candidate['charId'])
                    if (_is_elite_protocol(ticket, current) and candidate.get('type') == 'FREE'
                            and not candidate.get('isUpgrade') and candidate['charId'] in characters):
                        source = _temporary_source(candidate['charId'], characters, topic_table)
                    _preview_elite_protocol(candidate, source, ticket, current, detail, characters)
                    _preview_direct_upgrade(candidate, sources.get(candidate['charId']),
                                            current, detail, updated.get('_rogueOffline') or {}, characters)
        elif path in ('/rlv2/recruitChar', '/rlv2/closeRecruitTicket'):
            key = body.get('ticketIndex') if path.endswith('/recruitChar') else body.get('id')
            active = _pending(current, 'RECRUIT')['recruit']['ticket']
            if key != active: raise ValueError('招募券与当前招募不一致')
            ticket = current['inventory']['recruit'][key]
            raw = body.get('optionId')
            only = None
            if (path.endswith('/recruitChar') and theme == 'rogue_5' and str(raw).isdecimal()
                    and int(raw) < len(ticket['list'])):
                only = _candle_only(current, ticket, ticket['list'][int(raw)])
            if only:
                previous, buff = only
                if buff in previous.get('charBuff', []) or str(previous['instId']) in map(str, current['troop']['expedition']):
                    raise ValueError('当前干员不可仅秉烛')
                previous.setdefault('charBuff', []).append(buff)
                ticket['result'] = deepcopy(previous)
                extra['chars'] = [deepcopy(previous)]
            elif (path.endswith('/recruitChar') and theme == 'rogue_2'
                    and ticket['id'] == 'rogue_2_custom_ticket_purify'):
                from .rogueending23 import purify_selected
                extra['chars'] = [purify_selected(current, detail, ticket, body.get('optionId'))]
            elif path.endswith('/recruitChar'):
                _require_supported_recruit_ticket(ticket, detail)
                raw = body.get('optionId')
                if not isinstance(raw, (int, str)) or not str(raw).isdigit(): raise ValueError('招募选项无效')
                index = int(raw)
                if not 0 <= index < len(ticket['list']): raise ValueError('招募选项不存在')
                char = deepcopy(ticket['list'][index])
                _repair_saved_promotion(char, current, ticket, detail)
                source = next((c for c in updated.get('troop', {}).get('chars', {}).values()
                               if c.get('charId') == char['charId']), None)
                if (_is_elite_protocol(ticket, current) and char.get('type') == 'FREE'
                        and not char.get('isUpgrade') and char['charId'] in characters):
                    source = _temporary_source(char['charId'], characters, topic_table)
                _preview_elite_protocol(char, source, ticket, current, detail, characters)
                _preview_direct_upgrade(char, source, current, detail,
                                        updated.get('_rogueOffline') or {}, characters)
                from .roguesystemmasters import apply_candidate_snapshot
                apply_candidate_snapshot(char, current, updated.get('_rogueOffline') or {})
                pop = current['player']['property']['population']
                if char['population'] > 0 and char['population'] > pop['max'] - pop['cost']:
                    raise ValueError('希望不足')
                chars = current['troop']['chars']
                inst = char['troopInstId'] if char['isUpgrade'] else max([int(k) for k in chars] + [0]) + 1
                char['instId'] = inst
                from .roguerecruitbuffs import apply_next_recruit_char_buffs
                apply_next_recruit_char_buffs(current, detail, char)
                from .roguetraining import consume_training
                consume_training(current, detail, ticket)
                pop['cost'] += char['population']
                chars[str(inst)] = char
                if not char['isUpgrade'] and ticket.get('from') != 'initial':
                    once_private = updated.setdefault('_rogueOffline', {})
                    once_used = once_private.setdefault('phantomRecruitOnceUsed', [])
                    consumed_once = False
                    for rkey, owned in (current.get('inventory', {}).get('relic') or {}).items():
                        if owned.get('used') or rkey in once_used:
                            continue
                        if any(b.get('key') == 'recruit_cost_once'
                               for b in (detail.get('relics', {}).get(owned.get('id')) or {}).get('buffs') or []):
                            once_used.append(rkey)
                            consumed_once = True
                    if consumed_once:
                        normalize_recruitment_costs(current, detail, private=once_private)
                from .roguesystemmasters import on_recruit as grant_system_master_rewards
                grant_system_master_rewards(current, updated.setdefault('_rogueOffline', {}),
                    detail, topic_table['modules'][theme], char, ticket_id=key, now=now)
                from . import spcharmissions
                spcharmissions.recruit(
                    updated, updated.setdefault('_rogueOffline', {}),
                    spcharmissions.load_defs(spcharmissions.excel_dir()),
                    char_id=char['charId'], upgraded=bool(char.get('upgradePhase')),
                    mode_grade=current['game'].get('modeGrade', 0))
                from .roguedirectupgrade import consume as consume_direct_upgrade
                consume_direct_upgrade(current, detail,
                                       updated.setdefault('_rogueOffline', {}), char)
                if theme == 'rogue_6' and not char['isUpgrade']:
                    from .rogue6nodes import on_nature_event
                    on_nature_event(current, detail, topic_table['modules'][theme], 'recruit')
                ticket['result'] = char
                extra['chars'] = [deepcopy(char)]
            else:
                ticket['result'] = None
            ticket['state'], ticket['list'] = 2, []
            current['player']['pending'].pop(0)
            if theme == 'rogue_5' and ticket.get('from') == 'stash' and not current['player']['pending']:
                from .roguebattle import finish_stash_node
                finish_stash_node(current, detail, updated['_rogueOffline'], rng, now, topic_table['modules'][theme])
            elif not current['player']['pending'] and current['player']['state'] == 'PENDING':
                current['player']['state'] = 'WAIT_MOVE'
        elif path == '/rlv2/gameSettle':
            private = updated.setdefault('_rogueOffline', {})
            # Classic themes' defeat pages can loop on gameSettle without sending finishEvent.
            classic_loss = (theme in ('rogue_1', 'rogue_2', 'rogue_3', 'rogue_4', 'rogue_5')
                            and private.get('runFailed')
                            and not private.get('routeComplete')
                            and not ((private.get('endingResult') or {}).get('brief') or {}).get('success'))
            extra.update(_settle_run(updated, current, detail, private, now=now,
                                     consume=theme == 'rogue_6' or classic_loss))
        elif path == '/rlv2/finishGame':
            private = updated.setdefault('_rogueOffline', {})
            has_queued_settlement = any(
                p.get('type') == 'GAME_SETTLE'
                for p in current.get('player', {}).get('pending', []))
            if (has_queued_settlement or
                    any(private.get(k) for k in ('runFailed', 'routeComplete', 'endingResult'))):
                extra.update(_settle_run(updated, current, detail, private, now=now))
            else:
                raise ValueError('当前探索尚未到结局；如需放弃，请使用 giveUpGame')
        elif path == '/rlv2/giveUpGame':
            _abandon_run(updated, current, updated.get('_rogueOffline') or {})
        else:
            from . import roguebattle
            queue = current['player'].get('pending') or []
            if path == '/rlv2/selectChoice' and queue and queue[0].get('type') in (
                    'GAME_INIT_SUPPORT', 'GAME_INIT_SUPPORT_MULTI'):
                from .roguestart import select_support
                select_support(current, detail, topic_table['modules'][theme],
                               updated.setdefault('_rogueOffline', {}), body.get('choice'), now=now)
            elif path == '/rlv2/finishEvent' and queue and queue[0].get('type') == 'GAME_INIT_GIFT':
                queue.pop(0)
                current['player']['state'] = 'INIT' if queue else 'WAIT_MOVE'
            elif path == '/rlv2/finishEvent' and queue and queue[0].get('type') == 'GAME_SETTLE':
                private = updated.setdefault('_rogueOffline', {})
                extra.update(_settle_run(updated, current, detail, private, now=now,
                                         consume=True))
            else:
                if path not in roguebattle.PATHS: raise ValueError('该肉鸽操作暂未实现')
                old_zone = current['player']['cursor']['zone']
                updated, extra = roguebattle.apply(updated, path, body, topic_table, now=now,
                                                   rng=rng, characters=characters,
                                                   _owned_snapshot=True)
                active_current = updated['rlv2']['current']
                if (updated['_rogueOffline'].get('routeComplete')
                        and active_current['player']['state'] == 'WAIT_MOVE'
                        and not active_current['player']['pending']):
                    from .rogueending import prepare as prepare_ending
                    prepare_ending(active_current, updated['_rogueOffline'], now=now, success=True)
                reentered = updated['_rogueOffline'].pop('reenteredZone', False)
                special = updated['_rogueOffline'].pop('specialZoneTransition', False)
                if theme == 'rogue_6' and (active_current['player']['cursor']['zone'] != old_zone or reentered):
                    config = topic_table['modules'][theme]
                    from .roguevehicles import on_zone_change
                    from .rogue6nodes import on_nature_event
                    if old_zone > 0 and not special:
                        on_zone_change(active_current, detail, config)
                        on_nature_event(active_current, detail, config, 'zone', now=now)
                    updated['_rogueOffline'].pop('vehicleArrival', None)
                    if not special:
                        from .roguegifts import zone_entry
                        private = updated['_rogueOffline']
                        serial = private.get('zoneGiftSerial', 0) + 1
                        zone_entry(active_current, detail, config, private,
                                   entry_id=str(serial), now=now, rng=rng)
                        private['zoneGiftSerial'] = serial
                activate = extra.pop('_activateRecruitTicket', None)
                if activate and theme == 'rogue_1' and path == '/rlv2/selectChoice':
                    ticket = active_current['inventory']['recruit'][activate]
                    if ticket['id'] in detail['upgradeTickets'] and not _options(
                            updated, active_current, ticket, detail, characters, allow_natural=False):
                        updated['_rogueOffline'].setdefault('phantomDeferredTickets', []).append(activate)
                        activate = None
                if activate:
                    updated, nested = apply(updated, '/rlv2/activeRecruitTicket', {'id': activate},
                                            topic_table, characters, now=now, rng=rng)
    active_current = updated['rlv2']['current']
    if (active_current.get('game') or {}).get('theme'):
        if active_current['game']['theme'] == 'rogue_5':
            # An acquisition such as E_06 can reduce goal HP to zero outside
            # battle (including a full-box swap). End that exploration in the
            # same transaction instead of letting a zero-HP run continue.
            before = ((user.get('rlv2') or {}).get('current') or {})
            before_player = before.get('player') or {}
            old_hp = ((before_player.get('property') or {}).get('hp') or {}).get('current')
            new_hp = (active_current.get('player', {}).get('property', {}).get('hp') or {}).get('current')
            pending = active_current['player'].get('pending') or []
            terminal = next((row for row in pending if row.get('type') == 'GAME_SETTLE'), None)
            terminal_success = ((terminal or {}).get('content', {}).get('result', {})
                                .get('brief', {}).get('success'))
            if (type(old_hp) is int and old_hp > 0 and type(new_hp) is int and new_hp <= 0
                    and (terminal is None or terminal_success == 1)):
                from .rogueending import prepare as prepare_failure
                updated['_rogueOffline']['runFailed'] = True
                prepare_failure(active_current, updated['_rogueOffline'], now=now, success=False)
            old_zone = (before_player.get('cursor') or {}).get('zone')
            new_zone = active_current['player']['cursor']['zone']
            zone_data = active_current.get('map', {}).get('zones', {}).get(str(new_zone)) or {}
            if (new_zone and new_zone != old_zone and zone_data.get('zoneType') == 'NORMAL'
                    and not any(row.get('type') == 'GAME_SETTLE'
                                for row in active_current['player'].get('pending') or [])):
                from .roguecopper import on_zone_enter
                on_zone_enter(active_current, topic_table['details']['rogue_5'],
                    topic_table['modules']['rogue_5'], updated['_rogueOffline'], now=now, rng=rng)
        if active_current['game']['theme'] == 'rogue_1':
            from .rogue1ending2 import sync_boss_nodes
            sync_boss_nodes(active_current, topic_table['details']['rogue_1'],
                            updated.get('_rogueOffline') or {})
        if active_current['game']['theme'] == 'rogue_6':
            from .rogue6ending2 import sync_feature
            sync_feature(active_current, updated.setdefault('_rogueOffline', {}))
        from .rogueshop import synchronize_content
        synchronize_content(active_current, updated.get('_rogueOffline'))
        from .roguetraining import repair_rewards, next_ticket, resume_deferred_ticket
        active_detail = topic_table['details'][active_current['game']['theme']]
        if active_current['player']['state'] != 'NONE' and not any(
                p['type'] == 'GAME_SETTLE' for p in active_current['player']['pending']):
            repair_rewards(active_current, active_detail, now=now)
        # Reward selection and successful shop purchases both have native
        # handlers that explicitly process RECRUIT pending. Closing the reward
        # page or arbitrary map actions lack that evidenced callback.
        pending = active_current['player']['pending']
        reward_callback = (path == '/rlv2/chooseBattleReward' and pending
                           and pending[0].get('type') == 'BATTLE_REWARD')
        shop_callback = (path == '/rlv2/shopAction' and isinstance(body.get('buy'), list)
                         and bool(body['buy']) and body.get('leave', 0) == 0
                         and pending and pending[0].get('type') in ('SHOP', 'BATTLE_SHOP'))
        classic_relic_callback = (
            active_current['game']['theme'] in ('rogue_1', 'rogue_2', 'rogue_3', 'rogue_4', 'rogue_5')
            and path in ('/rlv2/buyGoods', '/rlv2/selectChoice',
                         '/rlv2/recruitChar', '/rlv2/closeRecruitTicket', '/rlv2/stashRecruitTicket')
        )
        activate = None
        if reward_callback or shop_callback or classic_relic_callback:
            private = updated.setdefault('_rogueOffline', {})
            has_candidates = lambda ticket: bool(_options(
                updated, active_current, ticket, active_detail, characters, allow_natural=False))
            if active_current['game']['theme'] == 'rogue_1':
                waiting = private.get('phantomDeferredTickets', [])
                tickets = active_current['inventory']['recruit']
                waiting[:] = [k for k in waiting if tickets.get(k, {}).get('state') == 0]
                activate = next((k for k in waiting if has_candidates(tickets[k])), None)
                if activate:
                    waiting.remove(activate)
            if activate is None:
                activate = resume_deferred_ticket(active_current, private, has_candidates=has_candidates)
            if activate is None:
                activate = next_ticket(active_current, active_detail,
                                       has_candidates=has_candidates, private=private)
        if activate:
            updated, _ = apply(updated, '/rlv2/activeRecruitTicket', {'id': activate},
                               topic_table, characters, now=now, rng=rng)
    before_current = user.get('rlv2', {}).get('current')
    active_current = updated.get('rlv2', {}).get('current') or {}
    acquired_relics = {}
    active_theme = (active_current.get('game') or {}).get('theme')
    if active_theme == 'rogue_1':
        from .roguerewards import record_acquired_relics, snapshot_phantom_collection
        acquired_relics = record_acquired_relics(updated, before_current, active_current,
                                                 topic_table['details']['rogue_1'])
        if acquired_relics:
            snapshot_phantom_collection(updated, updated['_rogueOffline'])
    elif active_theme in ('rogue_2', 'rogue_3', 'rogue_4', 'rogue_5'):
        from .roguerewards import record_acquired_relics, snapshot_theme_collection
        acquired_relics = record_acquired_relics(updated, before_current, active_current,
                                                 topic_table['details'][active_theme])
        if acquired_relics:
            snapshot_theme_collection(updated, updated.setdefault('_rogueOffline', {}), active_theme)
    if (active_current.get('game') or {}).get('theme') == 'rogue_6':
        from .roguegifts import (sync_scrap_layers, reward_fully_revealed_zone,
                                 forget_removed_relic_history)
        forget_removed_relic_history(before_current, active_current,
                                     updated.setdefault('_rogueOffline', {}))
        sync_scrap_layers(active_current, topic_table['details']['rogue_6'])
        reward_fully_revealed_zone(active_current, topic_table['details']['rogue_6'],
                                   updated.setdefault('_rogueOffline', {}))
        from .roguerewards import record_acquired_relics, recover_dimension_collection
        acquired_relics = record_acquired_relics(updated, before_current, active_current,
                                                 topic_table['details']['rogue_6'])
        if acquired_relics:
            recover_dimension_collection(updated, updated.setdefault('_rogueOffline', {}))
    active_run = updated['rlv2']['current'] or {}
    active_theme = (active_run.get('game') or {}).get('theme')
    if active_theme in ('rogue_2', 'rogue_3', 'rogue_4', 'rogue_5'):
        if active_theme == 'rogue_4':
            from .roguesarkaz import sync_troop_weights
            gate = 'rogue_4_relic_explore_8'
            private = updated['_rogueOffline']
            memory = 'rogue_4_relic_res_2'
            if not private.get('fragmentMemoryClaimed') and any(
                    row.get('id') == memory and not row.get('used')
                    for row in active_run['inventory']['relic'].values()):
                from .rogueending45 import grant_fragment
                config = topic_table['modules'][active_theme]
                for fid in _start_carry_slot(private, active_theme).get('fragments', [])[:5]:
                    if fid in config['fragment']['fragmentData']:
                        grant_fragment(active_run, config, fid, now)
                private['fragmentMemoryClaimed'] = True
            if not private.get('rhodesGateRecruited') and any(
                    row.get('id') == gate and not row.get('used')
                    for row in active_run['inventory']['relic'].values()):
                _initial_squad_recruits(updated, active_run, topic_table['details'][active_theme],
                                        topic_table, characters, gate, now=now)
                private['rhodesGateRecruited'] = True
            sync_troop_weights(active_run, topic_table['modules'][active_theme], updated.get('_rogueOffline'))
        from .roguereliceffects import sync
        sync(active_run, topic_table['details'][active_theme], topic_table['modules'][active_theme])
    from .roguescoreledger import observe as observe_score_ledger
    observe_score_ledger(before_current, updated['rlv2']['current'], updated.setdefault('_rogueOffline', {}),
                         path=path, before_private=user.get('_rogueOffline'))
    from . import spcharmissions
    active_after = updated['rlv2']['current'] or {}
    spcharmissions.observe(
        updated, active_after, updated.setdefault('_rogueOffline', {}),
        defs=spcharmissions.load_defs(_excel_dir()),
        mode_grade=(active_after.get('game') or {}).get('modeGrade', 0))
    removed = _removed_dict_keys(before_current, updated['rlv2']['current'])
    modified = _modified_fields(before_current, updated['rlv2']['current'])
    was_sky = (user.get('_rogueOffline') or {}).get('skyReturn')
    now_sky = (updated.get('_rogueOffline') or {}).get('skyReturn')
    if active_theme == 'rogue_5' and bool(was_sky) != bool(now_sky):
        player = active_after['player']
        for field in ('cursor', 'state', 'pending'):
            modified.setdefault('player', {})[field] = deepcopy(player[field])
        if now_sky:
            key = str(player['cursor']['zone'])
            for field, block in (('map', active_after['map']), ('sky', active_after['module']['sky'])):
                parent = modified if field == 'map' else modified.setdefault('module', {})
                parent.setdefault(field, {}).setdefault('zones', {})[key] = deepcopy(block['zones'][key])
        else:
            extra.setdefault('pushMessage', []).append({'path': 'rlv2LeaveSkyZone', 'payload': {}})
    if path in ('/rlv2/finishBattleReward', '/rlv2/battleFinish'):
        player = active_after.get('player') or {}
        pending = player.get('pending') or []
        if pending and pending[0]['type'] == 'GAME_SETTLE' and pending[0]['content']['result']['brief']['success']:
            # Both screens use PENDING. Send the terminal context together
            # even when closing the reward did not move the cursor.
            snapshot = modified.setdefault('player', {})
            for field in ('state', 'cursor', 'pending', 'toEnding', 'chgEnding'):
                if field in player:
                    snapshot[field] = deepcopy(player[field])
    if (active_after.get('game') or {}).get('theme') in ('rogue_5', 'rogue_6'):
        queue = active_after['player']['pending']
        if queue and queue[0]['type'] == 'RECRUIT' and 'pending' in modified.get('player', {}):
            index = queue[0]['content']['recruit']['ticket']
            inventory = active_after['inventory']
            modified['player']['state'] = active_after['player']['state']
            snapshot = modified.setdefault('inventory', {})
            snapshot['stashedRecruit'] = list(inventory['stashedRecruit'])
            snapshot['stashedRecruitLimit'] = inventory['stashedRecruitLimit']
            snapshot.setdefault('recruit', {})[index] = deepcopy(inventory['recruit'][index])
    _split_zone_node_deletions(removed, modified)
    removed = _wire_deleted(removed)
    enemy_delta = extra.pop('_dexNavEnemyDelta', None)
    if path == '/rlv2/selectChoice':
        extra.setdefault('items', [])
    response = {'result': 0, **extra,
                'playerDataDelta': {'modified': {'rlv2': {'current': modified}},
                                    'deleted': {'rlv2': {'current': removed}} if removed else {}}}
    from .roguewire import response as project_response
    project_response(response)
    if acquired_relics:
        response['playerDataDelta']['modified']['rlv2'].setdefault('outer', {}).setdefault(
            active_current['game']['theme'], {}).setdefault('collect', {})['relic'] = acquired_relics
    clear_serial = (user.get('_rogueOffline') or {}).get('weatherClearSerial', 0)
    clear_messages = [
        {'path': 'rlv2WeatherClear', 'payload': {'mainId': row['mainId'], 'subId': row.get('subId')}}
        for row in (updated.get('_rogueOffline') or {}).get('weatherClears', [])
        if row.get('serial', 0) > clear_serial]
    if clear_messages:
        response.setdefault('pushMessage', []).extend(clear_messages)
    if path == '/rlv2/recruitChar' and active_after.get('game', {}).get('theme') == 'rogue_6':
        before_scrap = ((before_current or {}).get('module', {}).get('scrap') or {}).get('inventory') or {}
        after_scrap = ((active_after.get('module') or {}).get('scrap') or {}).get('inventory') or {}
        gained = [row['id'] for key, row in after_scrap.items() if key not in before_scrap]
        if gained:
            # Native UIPushMessageHandler maps this path to the gain trigger;
            # idList contains item IDs consumed by GetViewModelByGameData.
            response.setdefault('pushMessage', []).append({
                'path': 'rlv2GotRandScrap', 'payload': {'idList': gained}})
    if (path in ('/rlv2/moveTo', '/rlv2/stepMoveTo', '/rlv2/moveAndBattleStart',
                 '/rlv2/gridZone/moveTo', '/rlv2/gridZone/stepMoveTo',
                 '/rlv2/gridZone/moveAndBattleStart')
            and active_after.get('game', {}).get('theme') == 'rogue_6'):
        from .roguecultivation import new_arrival_scraps
        gained = new_arrival_scraps(user.get('_rogueOffline'), updated.get('_rogueOffline'))
        if gained:
            response.setdefault('pushMessage', []).append({
                'path': 'rlv2GotRandScrap', 'payload': {'idList': gained}})
    if isinstance(enemy_delta, dict) and enemy_delta:
        response['playerDataDelta']['modified']['dexNav'] = {
            'enemy': {'enemies': deepcopy(enemy_delta)}}
    old_outer = (user.get('rlv2') or {}).get('outer') or {}
    new_outer = (updated.get('rlv2') or {}).get('outer') or {}
    for theme in set(old_outer) & set(new_outer):
        if theme in ('rogue_1', 'rogue_2', 'rogue_3', 'rogue_4', 'rogue_5', 'rogue_6'):
            previous = old_outer[theme].get('record') or {}
            record = new_outer[theme].get('record') or {}
            if previous != record:
                changes = _modified_fields(previous, record)
                changes.pop('endingCnt', None)
                if changes:
                    response['playerDataDelta']['modified']['rlv2'].setdefault('outer', {}).setdefault(
                        theme, {})['record'] = changes
        old_bp = (old_outer[theme].get('bp') or {}).get('point')
        new_bp = (new_outer[theme].get('bp') or {}).get('point')
        if old_bp != new_bp:
            response['playerDataDelta']['modified']['rlv2'].setdefault('outer', {}).setdefault(theme, {}).setdefault('bp', {})['point'] = new_bp
        old_bank, new_bank = old_outer[theme].get('bank'), new_outer[theme].get('bank')
        if old_bank != new_bank and isinstance(old_bank, dict) and isinstance(new_bank, dict):
            changes = _modified_fields(old_bank, new_bank)
            response['playerDataDelta']['modified']['rlv2'].setdefault('outer', {}).setdefault(theme, {})['bank'] = changes
    if path in ('/rlv2/bankPut', '/rlv2/bankWithdraw'):
        theme = updated['rlv2']['current']['game']['theme']
        response['playerDataDelta']['modified']['rlv2'].setdefault('outer', {}).setdefault(
            theme, {})['bank'] = deepcopy(updated['rlv2']['outer'][theme]['bank'])
    if path == '/rlv2/battleFinish':
        old_settlements = (user.get('_rogueOffline') or {}).get('settlements') or []
        private = updated.setdefault('_rogueOffline', {})
        new_settlements = private.get('settlements') or []
        if new_settlements and new_settlements[-1] not in old_settlements:
            from .roguerequestguard import _public_hash
            private['lastBattleResponse'] = {'fingerprint': new_settlements[-1],
                'postPublicHash': _public_hash(updated), 'response': deepcopy(response)}
    return updated, response
