"""Real tree-sea level box catalogues and bounded native spawn allowances.

The level's random groups/weights perform spawning in the client. boxInfo is
used as a finite compatibility allowance, never a server-side spawn roll or a
claim that a player opened a box. Snapshot rows are preserved without guessing
their integer-column encoding. This module does not grant any game resources.
"""
from copy import deepcopy
import json

_TRAP_KEYS = ('normBoxTrapId', 'rareBoxTrapId', 'badBoxTrapId', 'toolBoxTrapId')


def _trap_ids(detail):
    constants = detail.get('gameConst') or {}
    return {constants[key] for key in _TRAP_KEYS
            if isinstance(constants.get(key), str) and constants[key]}


def catalogue_level(detail, level_data, *, level_id):
    """Derive real action coordinates, weight groups and finite per-trap caps.

    Supports the actual current RO6 format: fixed or independent random-group
    ACTIVATE_PREDEFINED actions. Unknown box hidden-groups/action packs fail
    rather than inventing their combination rule. Values never exceed the
    level's actual possible box instances. Input dictionaries remain unchanged.
    """
    if not isinstance(level_id, str) or not isinstance(level_data, dict):
        raise ValueError('箱子分析缺少真实关卡数据')
    traps = _trap_ids(detail)
    if not traps:
        raise ValueError('当前主题没有真实箱子定义')
    predefines = {}
    for field in ('predefines', 'hardPredefines'):
        for token in (level_data.get(field) or {}).get('tokenInsts', []):
            alias = token.get('alias')
            trap = (token.get('inst') or {}).get('characterKey')
            if not isinstance(alias, str):
                continue
            if alias in predefines and predefines[alias]['trapId'] != trap:
                raise ValueError('普通与紧急预定义别名冲突，未猜测箱子来源')
            predefines[alias] = {'trapId': trap, 'position': deepcopy(token.get('position'))}
    actions = []
    groups = {}
    fixed = []
    for wave_index, wave in enumerate(level_data.get('waves') or []):
        for fragment_index, fragment in enumerate(wave.get('fragments') or []):
            for action_index, action in enumerate(fragment.get('actions') or []):
                key = action.get('key')
                predefined = predefines.get(key) or {}
                trap_id = predefined.get('trapId', key)
                is_box = trap_id in traps
                group_key = action.get('randomSpawnGroupKey')
                if is_box:
                    if (action.get('actionType') != 'ACTIVATE_PREDEFINED'
                            or action.get('hiddenGroup')
                            or action.get('randomSpawnGroupPackKey')
                            or type(action.get('count')) is not int or action['count'] < 1):
                        raise ValueError('箱子使用了尚未核对的关卡组合规则')
                    record = {'wave': wave_index, 'fragment': fragment_index,
                              'action': action_index, 'alias': key, 'trapId': trap_id,
                              'position': deepcopy(predefined.get('position')),
                              'count': action['count'], 'randomGroup': group_key,
                              'weight': action.get('weight')}
                    actions.append(record)
                    if not group_key:
                        fixed.append(record)
                if group_key:
                    identifier = (wave_index, fragment_index, group_key)
                    groups.setdefault(identifier, []).append({
                        'action': action_index, 'trapId': trap_id if is_box else None,
                        'count': action.get('count'), 'weight': action.get('weight'),
                        'isEmpty': not key or action.get('actionType') == 'EMPTY'})
    caps = {}
    slot_cap = 0
    for action in fixed:
        caps[action['trapId']] = caps.get(action['trapId'], 0) + action['count']
        slot_cap += action['count']
    result_groups = []
    for (wave, fragment, key), choices in sorted(groups.items()):
        if not any(choice['trapId'] for choice in choices):
            continue
        if any(type(choice['weight']) is not int or choice['weight'] < 0 for choice in choices):
            raise ValueError('箱子随机点缺少真实整数权重')
        for trap_id in traps:
            maximum = max((choice['count'] for choice in choices
                           if choice['trapId'] == trap_id and choice['weight'] > 0), default=0)
            if maximum:
                caps[trap_id] = caps.get(trap_id, 0) + maximum
        slot_cap += max((choice['count'] for choice in choices
                         if choice['trapId'] and choice['weight'] > 0), default=0)
        result_groups.append({'wave': wave, 'fragment': fragment, 'key': key,
                              'totalWeight': sum(choice['weight'] for choice in choices),
                              'choices': choices})
    return {'levelId': level_id, 'boxInfo': dict(sorted(caps.items())),
            'maximumBoxSlots': slot_cap, 'groups': result_groups, 'actions': actions}


def prepare_boxes(detail, stage_id, catalogue):
    """Return only native BATTLE fields, using the selected stage's levelId.

    The checked-in catalogue binds each record to the fixed official-data
    extraction and its file hash. Caller loads that data, then this function
    performs no IO or random roll. Missing records fail explicitly.

    The installed native scheduler treats chestCnt=0 as pruning all mimic
    visitors. A negative value bypasses its quotas and keeps level-authored
    random weights; a single upstream capture's zero is not a global rule.
    Positive boxInfo caps remain a bounded compatibility interpretation, not
    a proven original-server quota formula.
    """
    stage = (detail.get('stages') or {}).get(stage_id)
    level_id = stage.get('levelId') if isinstance(stage, dict) else None
    if not isinstance(level_id, str):
        raise ValueError('所选作战缺少真实levelId')
    record = (catalogue.get('levels') or {}).get(level_id)
    if not isinstance(record, dict) or record.get('levelId') != level_id:
        raise ValueError('该作战尚未保存真实箱子关卡目录')
    caps = record.get('boxInfo')
    if not isinstance(caps, dict) or any(
            trap_id not in _trap_ids(detail) or type(count) is not int or count < 0
            for trap_id, count in caps.items()):
        raise ValueError('关卡箱子上限目录无效')
    from .roguebattle import NATURAL_VISITOR_COUNT
    return {'chestCnt': NATURAL_VISITOR_COUNT, 'goldTrapCnt': 0, 'boxInfo': deepcopy(caps)}


def action_source(detail, stage_id, catalogue, *, wave, fragment, action):
    """Look up explicit level coordinates, without interpreting snapshot rows.

    A matching action means that a box CAN be activated there. It proves
    neither that random selection spawned it nor that its skill was used.
    """
    if any(type(value) is not int or value < 0 for value in (wave, fragment, action)):
        raise ValueError('关卡动作坐标无效')
    stage = (detail.get('stages') or {}).get(stage_id) or {}
    record = (catalogue.get('levels') or {}).get(stage.get('levelId')) or {}
    return next((deepcopy(row) for row in record.get('actions', [])
                 if (row['wave'], row['fragment'], row['action']) == (wave, fragment, action)), None)


def inspect_finish_snapshot(body):
    """Read the native HTTP body's rlv2Data.battleSnapshot, without rewards.

    Native output declares List<List<int>> actionKill, while ActionID contains
    four named coordinates and the manager stores a separate killed count.
    Column order/count/finish-reason encoding cannot be inferred from that.
    Do not reinterpret this as three coordinates or as opened-tree counts.
    """
    if not isinstance(body, dict):
        raise ValueError('战斗结束请求无效')
    output = body.get('rlv2Data')
    if output is None:
        return {'present': False, 'actionKill': [], 'interpreted': False}
    if not isinstance(output, dict):
        raise ValueError('原生rlv2Data必须是对象')
    snapshot = output.get('battleSnapshot')
    if snapshot in (None, ''):
        return {'present': False, 'actionKill': [], 'interpreted': False}
    if not isinstance(snapshot, str) or len(snapshot) > 2_000_000:
        raise ValueError('原生战斗快照不是有效字符串')
    try:
        data = json.loads(snapshot)
    except (ValueError, RecursionError) as exc:
        raise ValueError('原生战斗快照JSON无效') from exc
    rows = data.get('actionKill') if isinstance(data, dict) else None
    if (not isinstance(rows, list) or len(rows) > 10000
            or any(not isinstance(row, list) or len(row) > 32
                   or any(type(value) is not int or not -(2 ** 31) <= value < 2 ** 31
                          for value in row) for row in rows)):
        raise ValueError('原生actionKill必须是Int32二维列表')
    return {'present': True, 'actionKill': deepcopy(rows), 'interpreted': False}
