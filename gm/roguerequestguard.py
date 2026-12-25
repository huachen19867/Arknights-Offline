"""Account-owned receipts for event closure and paid copper interactions.

No network, database, timing window, invented request fields or account replay.
The router validates identity before reading an account. Run-boundary owners
must preserve requestReceipts when rebuilding _rogueOffline.
"""
from copy import deepcopy
import hashlib
import json

from .itemroutes import _request_fingerprint, _request_sequence
from .roguecopper import PATHS as COPPER_PATHS


KEY = 'requestReceipts'
LIMIT = 32
PATH = '/rlv2/finishEvent'
CREATE_PATH = '/rlv2/createGame'
SETTLE_PATHS = {'/rlv2/gameSettle', '/rlv2/finishGame'}
BATTLE_PATH = '/rlv2/battleFinish'
MOVE_PATHS = {'/rlv2/moveTo', '/rlv2/stepMoveTo',
              '/rlv2/gridZone/moveTo', '/rlv2/gridZone/stepMoveTo',
              '/rlv2/moveAndBattleStart', '/rlv2/gridZone/moveAndBattleStart'}
CONSUMPTION_PATHS = {'/rlv2/scrap/identify', '/rlv2/buyGoods',
                     '/rlv2/setPinned', '/rlv2/normal/unlockBuff', '/rlv2/shopBattleStart',
                     '/rlv2/nodeMission/closeTip', '/rlv2/nodeMission/giveUp',
                     '/rlv2/refreshShop', '/rlv2/shopAction', '/rlv2/leaveShop',
                     '/rlv2/bankPut', '/rlv2/bankWithdraw',
                     '/rlv2/chooseBattleReward', '/rlv2/finishBattleReward',
                     '/rlv2/activeRecruitTicket', '/rlv2/recruitChar',
                     '/rlv2/closeRecruitTicket',
                     '/rlv2/selectChoice', '/rlv2/sacrificeChoice',
                     '/rlv2/expeditionChoice', '/rlv2/useTotem', '/rlv2/diceChoice',
                     '/rlv2/confirmPredict', '/rlv2/chooseInitialExploreTool',
                     '/rlv2/loseFragment', '/rlv2/rerollNode', '/rlv2/setTroopCarry',
                     '/rlv2/useInspiration', '/rlv2/upgradeNode', '/rlv2/alchemy',
                     '/rlv2/alchemyReward', '/rlv2/copper/gild', '/rlv2/specialZone/leave',
                     '/rlv2/stashRecruitTicket', '/rlv2/useStashedTicket',
                     '/rlv2/chooseInitialRelic', '/rlv2/chooseInitialRecruitSet',
                     '/rlv2/giveUpGame', '/rlv2/game/confirmExpeditonReturn'}

# These guards protect a just-granted fixed reward when callers lack a request
# identity. A later independently sequenced finishEvent is a new action, not a
# retry; only receipts created with a known session/sequence can be released.
SPECIAL_FINISH_RECEIPTS = ('specialFinishReceipt', 'dogDanceFinishReceipt')


def release_special_finish_receipts(user, context):
    if not context or context.get('kind') != 'finish':
        return user
    ledger = context['ledger']
    private = user.get('_rogueOffline') or {}
    pending = ((((user.get('rlv2') or {}).get('current') or {}).get('player') or {}).get('pending') or [])
    scene = (((pending[0].get('content') or {}).get('scene') or {})
             if pending and isinstance(pending[0], dict) and pending[0].get('type') == 'SCENE' else {})
    scene_id = scene.get('id') if isinstance(scene, dict) else None
    if not isinstance(scene_id, str) or not scene_id:
        return user
    removable = []
    for key in SPECIAL_FINISH_RECEIPTS:
        receipt = private.get(key)
        if (isinstance(receipt, dict) and receipt.get('sceneId') == scene_id
                and receipt.get('_session') == ledger.get('session')
                and type(receipt.get('_sequence')) is int
                and receipt['_sequence'] < context['sequence']):
            removable.append(key)
    if not removable:
        return user
    staged = deepcopy(user)
    for key in removable:
        staged['_rogueOffline'].pop(key, None)
    return staged


def mark_special_finish_receipts(before, after, context):
    if not context or context.get('kind') != 'finish':
        return
    prior = before.get('_rogueOffline') or {}
    private = after.get('_rogueOffline') or {}
    for key in SPECIAL_FINISH_RECEIPTS:
        receipt = private.get(key)
        if isinstance(receipt, dict) and receipt != prior.get(key):
            receipt['_session'] = context['ledger']['session']
            receipt['_sequence'] = context['sequence']


def identity(route, *, session=None, seqnum=None):
    """Keep identity-free internal callers; supplied identity must be complete."""
    if route not in {PATH, CREATE_PATH, BATTLE_PATH, *SETTLE_PATHS, *COPPER_PATHS, *MOVE_PATHS, *CONSUMPTION_PATHS} or (session is None and seqnum is None):
        return None
    return {'session': session, 'sequence': _request_sequence(session, seqnum)}


def _current_hash(user):
    wire = json.dumps((user.get('rlv2') or {}).get('current'),
                      sort_keys=True, separators=(',', ':'), ensure_ascii=False)
    return hashlib.sha256(wire.encode('utf-8')).hexdigest()


def _public_hash(user):
    # A start response may also include a previous run's BP/bank delta.
    # Do not replay that delta after any account-visible state has advanced.
    public = {key: value for key, value in user.items() if not key.startswith('_')}
    wire = json.dumps(public, sort_keys=True, separators=(',', ':'), ensure_ascii=False)
    return hashlib.sha256(wire.encode('utf-8')).hexdigest()


def _outer_hash(user):
    wire = json.dumps((user.get('rlv2') or {}).get('outer'),
                      sort_keys=True, separators=(',', ':'), ensure_ascii=False)
    return hashlib.sha256(wire.encode('utf-8')).hexdigest()


def _has_outer_delta(response):
    delta = response.get('playerDataDelta') or {}
    for side in ('modified', 'deleted'):
        rlv2 = (delta.get(side) or {}).get('rlv2') or {}
        if 'outer' in rlv2:
            return True
    return False


def prepare(user, uid, route, body, request_identity):
    """Return (commit context, cached response), without changing input."""
    if request_identity is None:
        return None, None
    session, sequence = request_identity['session'], request_identity['sequence']
    ledger = (user.get('_rogueOffline') or {}).get(KEY) or {}
    if not isinstance(ledger, dict):
        raise ValueError('肉鸽事件请求回执格式无效，本次未关闭事件')
    if ledger.get('version') != 1 or ledger.get('session') != session:
        ledger = {'version': 1, 'session': session, 'lastSeq': -1,
                  'runFloor': -1, 'requests': {}}
    elif (type(ledger.get('lastSeq')) is not int or ledger['lastSeq'] < -1
          or type(ledger.get('runFloor', -1)) is not int
          or ledger.get('runFloor', -1) < -1
          or not isinstance(ledger.get('requests'), dict)
          or not isinstance(ledger.get('createRequests', {}), dict)
          or type(ledger.get('lastCreateSeq', -1)) is not int
          or ledger.get('lastCreateSeq', -1) < -1):
        raise ValueError('肉鸽事件请求回执格式无效，本次未关闭事件')
    if route == CREATE_PATH:
        fingerprint = _request_fingerprint(uid, route, body)
        cached = ledger.get('createRequests', {}).get(str(sequence))
        if cached is not None:
            if (not isinstance(cached, dict) or cached.get('fingerprint') != fingerprint
                    or not isinstance(cached.get('response'), dict)
                    or cached['response'].get('result') != 0):
                raise ValueError('开局请求序号已用于其它内容，请重新同步')
            # Identical public snapshots can recur in different runs. The
            # newer run boundary wins even when their hashes happen to match.
            if (sequence >= ledger.get('runFloor', -1)
                    and cached.get('postPublicHash') == _public_hash(user)):
                return None, deepcopy(cached['response'])
            return None, {'result': 0,
                          'playerDataDelta': {'modified': {}, 'deleted': {}}}
        if sequence <= max(ledger['lastSeq'], ledger.get('runFloor', -1),
                           ledger.get('lastCreateSeq', -1)):
            raise ValueError('开局请求序号已过期，请重新同步')
        current = (user.get('rlv2') or {}).get('current') or {}
        game = current.get('game') or {}
        pending = (current.get('player') or {}).get('pending') or []
        return {'ledger': deepcopy(ledger), 'sequence': sequence, 'kind': 'create',
                'fingerprint': fingerprint,
                'beforeRun': {'theme': game.get('theme'), 'start': game.get('start')},
                'beforeTerminal': any(row.get('type') == 'GAME_SETTLE' for row in pending)}, None
    fingerprint = _request_fingerprint(uid, route, body)
    cached = ledger['requests'].get(str(sequence))
    if cached is not None:
        if (not isinstance(cached, dict) or cached.get('fingerprint') != fingerprint):
            raise ValueError('请求序号已用于其它事件内容，本次未关闭事件')
        response = cached.get('response')
        if not isinstance(response, dict) or response.get('result') != 0:
            raise ValueError('肉鸽事件成功回执无效，本次未关闭事件')
        # Recover a genuinely lost first response only while the exact
        # resulting current is still present. A later scene/run must never
        # receive an old delta that could restore or clear its pending event.
        if (sequence > ledger.get('runFloor', -1)
                and cached.get('postCurrentHash') == _current_hash(user)
                and (not _has_outer_delta(response)
                     or cached.get('postOuterHash') == _outer_hash(user))
                and (route not in (BATTLE_PATH, '/rlv2/setPinned') or cached.get('postPublicHash') == _public_hash(user))):
            return None, deepcopy(response)
        if route == BATTLE_PATH:
            return None, {'result': 0, 'apFailReturn': 0, 'rewards': [],
                          'unusualRewards': [], 'additionalRewards': [],
                          'playerDataDelta': {'modified': {}, 'deleted': {}}}
        return None, {'result': 0,
                      'playerDataDelta': {'modified': {}, 'deleted': {}}}
    if sequence <= ledger.get('runFloor', -1):
        raise ValueError('肉鸽事件请求早于本局开始，本次未关闭事件')
    if sequence <= ledger['lastSeq']:
        raise ValueError('肉鸽事件请求序号已过期，请重新同步；本次未关闭事件')
    return {'ledger': deepcopy(ledger), 'sequence': sequence,
            'kind': 'battle' if route == BATTLE_PATH else 'pin' if route == '/rlv2/setPinned' else 'finish',
            'fingerprint': fingerprint}, None


def remember(user, context, response):
    """Attach the receipt to the router-owned snapshot, before one guarded save."""
    if context is None:
        return
    if response.get('result') != 0:
        raise ValueError('不能为未成功的肉鸽事件保存关闭回执')
    ledger = context['ledger']
    if context['kind'] == 'create':
        game = (((user.get('rlv2') or {}).get('current') or {}).get('game') or {})
        after_run = {'theme': game.get('theme'), 'start': game.get('start')}
        is_new = bool(game.get('theme')) and (
            not context['beforeRun']['theme'] or context['beforeTerminal']
            or context['beforeRun'] != after_run)
        if is_new:
            ledger['runFloor'] = max(ledger.get('runFloor', -1), context['sequence'])
        requests = ledger.setdefault('createRequests', {})
        requests[str(context['sequence'])] = {
            'fingerprint': context['fingerprint'], 'response': deepcopy(response),
            'postPublicHash': _public_hash(user)}
        ledger['createRequests'] = dict(list(requests.items())[-LIMIT:])
        ledger['lastCreateSeq'] = context['sequence']
        user.setdefault('_rogueOffline', {})[KEY] = ledger
        return
    ledger['requests'][str(context['sequence'])] = {
        'fingerprint': context['fingerprint'], 'response': deepcopy(response),
        'postCurrentHash': _current_hash(user),
        'postOuterHash': _outer_hash(user) if _has_outer_delta(response) else None,
        'postPublicHash': _public_hash(user) if context['kind'] in ('battle', 'pin') else None}
    ledger['requests'] = dict(list(ledger['requests'].items())[-LIMIT:])
    ledger['lastSeq'] = context['sequence']
    user.setdefault('_rogueOffline', {})[KEY] = ledger
