"""RecalRune battle protocol, based on 2.7.81 and OpenDoctoratePy crisis.py.

Pure transitions only. Caller must lock the authenticated UID, back up and
persist the returned user atomically, and hide _matrixOffline from syncData.
No reward claims or inventory grants are performed here.
"""
from copy import deepcopy
import hashlib
import json
import time
import uuid

from .equipmissions import decrypt_data

PATHS = {'/recalRune/battleStart', '/recalRune/battleFinish'}
PRIVATE_KEY = '_matrixOffline'


def _object(parent, key):
    if key not in parent:
        parent[key] = {}
    if not isinstance(parent[key], dict):
        raise ValueError('矩阵存档字段无效: ' + key)
    return parent[key]


def initialize(user, crisis_table, *, now=None):
    """Add only absent open seasons/stages, preserving all existing records."""
    now = int(time.time() if now is None else now)
    updated = deepcopy(user)
    seasons = _object(_object(updated, 'recalRune'), 'seasons')
    added = []
    for sid, definition in crisis_table['recalRuneData']['seasons'].items():
        if definition['startTs'] > now:
            continue
        season = _object(seasons, sid)
        stages = _object(season, 'stage')
        for stage_id in definition['stages']:
            if stage_id not in stages:
                stages[stage_id] = {'state': 0, 'record': 0, 'runes': []}
                added.append(sid + '/' + stage_id)
            elif not isinstance(stages[stage_id], dict):
                raise ValueError('矩阵关卡存档无效')
        reward = _object(season, 'reward')
        reward.setdefault('junior', 0)
        reward.setdefault('senior', 0)
    return updated, {'addedStages': added, 'changed': updated != user}


def _response(updated, response):
    result = deepcopy(response)
    result['playerDataDelta'] = {
        'modified': {'recalRune': deepcopy(updated['recalRune'])}, 'deleted': {}}
    return updated, result


def apply(user, path, body, crisis_table, *, now=None):
    """Return (updated_user, response); ValueError means explicit failed request."""
    if path not in PATHS:
        raise ValueError('未实现的矩阵接口')
    if not isinstance(body, dict):
        raise ValueError('矩阵请求必须为对象')
    now = int(time.time() if now is None else now)
    updated, _ = initialize(user, crisis_table, now=now)
    private = _object(updated, PRIVATE_KEY)
    definitions = crisis_table['recalRuneData']['seasons']
    if path.endswith('/battleStart'):
        sid, stage_id, runes = body.get('seasonId'), body.get('stageId'), body.get('runes')
        if not isinstance(sid, str) or sid not in definitions or definitions[sid]['startTs'] > now:
            raise ValueError('矩阵赛季不存在或未开放')
        stages = definitions[sid]['stages']
        if not isinstance(stage_id, str) or stage_id not in stages:
            raise ValueError('矩阵关卡不属于当前赛季')
        if not isinstance(runes, list) or any(not isinstance(x, str) for x in runes) or len(set(runes)) != len(runes):
            raise ValueError('矩阵条件列表无效或重复')
        rune_defs = stages[stage_id]['runes']
        groups, score = set(), 0
        for rune in runes:
            if rune not in rune_defs:
                raise ValueError('矩阵条件不属于当前关卡')
            definition = rune_defs[rune]
            group = definition.get('exclusiveGroupId')
            if group:
                if group in groups:
                    raise ValueError('矩阵条件互斥')
                groups.add(group)
            score += definition['score']
        slots = body.get('slots')
        if not isinstance(slots, list):
            raise ValueError('矩阵开战缺少编队')
        owned = (updated.get('troop') or {}).get('chars') or {}
        for slot in slots:
            if slot is None:
                continue
            if not isinstance(slot, dict):
                raise ValueError('矩阵编队无效')
            inst = slot.get('charInstId')
            if inst not in (None, 0, '0') and str(inst) not in owned:
                raise ValueError('矩阵编队含未拥有的干员')
        context = {'seasonId': sid, 'stageId': stage_id, 'runes': deepcopy(runes),
                   'score': score, 'slots': deepcopy(slots),
                   'assistFriend': deepcopy(body.get('assistFriend')),
                   'battleId': str(uuid.uuid4()), 'startedAt': now}
        private['active'] = context
        return _response(updated, {'result': 0, 'battleId': context['battleId']})

    flags = updated.get('pushFlags')
    if not isinstance(flags, dict):
        raise ValueError('账号推送标记数据异常')
    decoded = decrypt_data(body.get('data'), flags.get('status', 0))
    fingerprint = hashlib.sha256(json.dumps(decoded, sort_keys=True, separators=(',', ':'),
                                            ensure_ascii=False).encode()).hexdigest()
    previous = private.get('lastSettlement')
    if isinstance(previous, dict) and previous.get('fingerprint') == fingerprint:
        return _response(updated, previous['response'])
    context = private.get('active')
    if not isinstance(context, dict):
        raise ValueError('矩阵缺少已记录的开战；旧的空响应战斗无法安全补结算，请重新进入关卡')
    if decoded.get('stageId') != context['stageId']:
        raise ValueError('矩阵结算关卡与开战不一致')
    battle_data = decoded.get('battleData')
    if not isinstance(battle_data, dict):
        raise ValueError('矩阵结算战斗数据异常')
    stats = battle_data.get('stats') or {}
    begin, end, hp = stats.get('beginTs'), stats.get('endTs'), stats.get('leftHp')
    if (type(begin) is not int or type(end) is not int or begin < context['startedAt'] - 300
            or end < begin or end > now + 300 or type(hp) is not int or hp < 0):
        raise ValueError('矩阵结算时间或生命值无效')
    complete = decoded.get('completeState')
    if type(complete) is not int or decoded.get('giveUp') not in (0, 1) or decoded.get('interrupt') not in (0, 1):
        raise ValueError('矩阵结算缺少完整战斗状态')
    passed = complete == 3 and decoded['giveUp'] == 0 and decoded['interrupt'] == 0
    record = updated['recalRune']['seasons'][context['seasonId']]['stage'][context['stageId']]
    if type(record.get('record')) is not int or record.get('state') not in (0, 1):
        raise ValueError('矩阵历史纪录无效')
    new_record = passed and (record['state'] == 0 or context['score'] > record['record'])
    if passed:
        record['state'] = 1
        if new_record:
            record['record'] = context['score']
            record['runes'] = deepcopy(context['runes'])
    response = {'result': 0, 'seasonId': context['seasonId'], 'stageId': context['stageId'],
                'state': int(passed), 'score': context['score'], 'newRecord': new_record,
                'runes': deepcopy(context['runes']), 'hp': hp, 'ts': now, 'apFailReturn': 0}
    for field in ('itemReturn', 'rewards', 'unusualRewards', 'overrideRewards',
                  'additionalRewards', 'diamondMaterialRewards', 'furnitureRewards'):
        response[field] = []
    private['lastSettlement'] = {'fingerprint': fingerprint, 'response': deepcopy(response)}
    private.pop('active', None)
    return _response(updated, response)
