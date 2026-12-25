"""Mechanist's table-backed SYSTEM recruitment mastery, frozen per expedition.

This is not the E2 combat talent or the auto-unlocked reserve mastery. No IO,
unlocks, historical backfill, or extra battle buff injection happens here.
"""
from copy import deepcopy

CHAR_ID = 'char_4230_mcnist'
MASTER_ID = 'master_mcnist_4'
RELIC_BY_LEVEL = {1: 'rogue_6_somaster_4', 2: 'rogue_6_somaster_5',
                  3: 'rogue_6_somaster_6'}
SNAPSHOT_KEY = 'systemRecruitMaster'


def initialize(user, current, private):
    """Called only for a newly created run, never resume or login.

    Explicit confirmed nodes and a saved masterDict are equivalent existing
    progress sources. Evolve phase alone does not unlock this task-based master.
    """
    if current['game']['theme'] != 'rogue_6':
        return
    from . import specialoperator
    levels = []
    for char in (user.get('troop') or {}).get('chars', {}).values():
        if isinstance(char, dict) and char.get('charId') == CHAR_ID:
            value = (char.get('masterDict') or {}).get(MASTER_ID, 0)
            if type(value) is not int or value not in (0, 1, 2, 3):
                raise ValueError('机械师招募精通等级异常，未开启探索')
            levels.append(value)
    detail = specialoperator.load_table()['operatorDetailData'][CHAR_ID]
    for node_id, node_type in specialoperator.confirmed_nodes(user).get(CHAR_ID, {}).items():
        definition = (detail.get('masterNodeData') or {}).get(node_id)
        if node_type == 'MASTER' and definition and definition.get('masterId') == MASTER_ID:
            level = definition.get('level')
            if type(level) is not int or level not in RELIC_BY_LEVEL:
                raise ValueError('机械师已确认精通节点配置异常')
            levels.append(level)
    private[SNAPSHOT_KEY] = {'version': 1, 'charId': CHAR_ID,
                             'level': max(levels, default=0), 'receipts': {}}


def apply_candidate_snapshot(candidate, current, private):
    """The rendered SYSTEM level must match the reward level of this run."""
    if current['game']['theme'] != 'rogue_6' or candidate.get('charId') != CHAR_ID:
        return
    snapshot = private.get(SNAPSHOT_KEY)
    if not snapshot:
        return  # No evidence to infer the starting master level of an old run.
    master = deepcopy(candidate.get('masterDict') or {})
    master.pop(MASTER_ID, None)
    if snapshot['level']:
        master[MASTER_ID] = snapshot['level']
    candidate['masterDict'] = master or None


def on_recruit(current, private, detail, module_config, candidate, *, ticket_id, now):
    """Apply the selected master tier once on a real hire/promotion commit."""
    if current['game']['theme'] != 'rogue_6' or candidate.get('charId') != CHAR_ID:
        return []
    snapshot = private.get(SNAPSHOT_KEY)
    if not snapshot or snapshot.get('level') == 0:
        return []
    level = snapshot.get('level')
    if snapshot.get('version') != 1 or snapshot.get('charId') != CHAR_ID or level not in RELIC_BY_LEVEL:
        raise ValueError('本局机械师精通快照异常，未发放奖励')
    upgrading = candidate.get('isUpgrade')
    phase = candidate.get('upgradePhase')
    if (type(upgrading) is not bool or type(phase) is not int or phase not in (0, 1)
            or not isinstance(ticket_id, str) or not ticket_id or type(now) is not int):
        raise ValueError('机械师招募奖励缺少合法提交上下文')
    identity = {'charId': CHAR_ID, 'instId': candidate['instId'],
                'upgrade': upgrading, 'phase': phase}
    receipts = snapshot['receipts']
    if ticket_id in receipts:
        if receipts[ticket_id]['identity'] != identity:
            raise ValueError('机械师精通奖励凭据与当前招募不一致')
        return deepcopy(receipts[ticket_id]['items'])
    # Select a single tier. Earlier tiers are superseded, never accumulated.
    relic = (detail.get('relics') or {}).get(RELIC_BY_LEVEL[level])
    if not isinstance(relic, dict):
        raise ValueError('机械师招募精通奖励定义缺失')
    wanted = 'upgrade_reward' if upgrading else 'recruit_reward'
    rewards, buffs = [], []
    for buff in relic.get('buffs') or []:
        if buff.get('key') != wanted:
            continue
        fields = {row['key']: row.get('valueStr') if row.get('valueStr') is not None
                  else row.get('value') for row in buff.get('blackboard') or []}
        if fields.get('char_id') != CHAR_ID:
            raise ValueError('机械师招募奖励干员映射异常')
        if 'upgrade_phase' in fields and fields['upgrade_phase'] != phase:
            continue
        amount = fields.get('count')
        if (type(amount) not in (int, float) or not 1 <= amount <= 99
                or int(amount) != amount):
            raise ValueError('机械师招募奖励数量异常')
        item_id = fields.get('id')
        kind = (detail.get('items') or {}).get(item_id, {}).get('type')
        scrap = (current.get('module') or {}).get('scrap')
        if (not isinstance(scrap, dict) or type(scrap.get('limit')) is not int
                or not isinstance(scrap.get('inventory'), dict)):
            raise ValueError('机械师奖励缺少有效零件箱')
        if kind == 'SCRAP':
            from .rogue6nodes import scrap_kind
            if scrap_kind(detail, module_config, item_id) != 'MOVE':
                raise ValueError('机械师奖励缺少真实加工品定义')
        elif kind != 'MAX_WEIGHT':
            raise ValueError('机械师精通出现未核实奖励类型')
        rewards.append({'id': item_id, 'count': int(amount)})
        buffs.append({'key': 'immediate_reward', 'blackboard': [
            {'key': 'id', 'valueStr': item_id}, {'key': 'count', 'value': int(amount)}]})
    # Reuse the exact native MAX_WEIGHT/SCRAP grant path, preserving appraisal,
    # remaining uses, acquisition hooks and overflow instead of replacing items.
    from .rogueengine import _immediate
    _immediate(current, {'buffs': buffs}, detail, now=now, module_config=module_config)
    receipts[ticket_id] = {'identity': identity, 'items': deepcopy(rewards)}
    return rewards
