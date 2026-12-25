"""Account-isolated, backed-up roguelike routes and unsupported-action guard.

The Java rlv2 controller has no routes. Its generic 404 handler returns 200
with an empty playerDataDelta, allowing createGame's success callback to open
an uninitialised dungeon. This guard deliberately never reads/writes accounts.
See docs/recon/肉鸽玩法入口-20261017.md for evidence and implementation boundary.
"""
from __future__ import annotations

import time

from . import mailcore as mc


CREATE_PATH = '/rlv2/createGame'
NOOP_PATHS = frozenset({'/rlv2/readEndingChange'})


def handles(path: str) -> bool:
    """Match the namespace boundary, including future unsupported actions."""
    route = path.split('?', 1)[0]
    return route == '/rlv2' or route.startswith('/rlv2/')


def request_summary(path: str, body: object) -> dict:
    """Return bounded protocol metadata, never tokens, battle data or accounts.

    The caller can JSON-encode this into the existing proxy log. Do not log the
    original body: recruitment and battle payloads can carry account data.
    """
    route = path.split('?', 1)[0]
    summary = {'path': route[:120]}
    if route == '/rlv2/useStashedTicket' and isinstance(body, dict):
        selected = body.get('id')
        summary['selection'] = ('missing' if 'id' not in body else 'null' if selected is None
                                else 'empty' if selected == '' else 'ticket' if isinstance(selected, str)
                                else 'invalid')
    if route == CREATE_PATH and isinstance(body, dict):
        for key in ('theme', 'mode', 'modeGrade'):
            value = body.get(key)
            if isinstance(value, str):
                summary[key] = value[:64]
            elif type(value) is int and -(2**31) <= value < 2**31:
                summary[key] = value
    if isinstance(body, dict):
        if route.endswith('/scrap/changeVehicle'):
            summary['fields'] = sorted(str(k)[:40] for k in body)[:16]
            summary['toWalkType'] = type(body.get('toWalk')).__name__
            if type(body.get('toWalk')) in (bool, int):
                summary['toWalk'] = body['toWalk']
        if route.rsplit('/', 1)[-1] in ('chooseInitialRecruitSet', 'activeRecruitTicket', 'recruitChar', 'closeRecruitTicket'):
            for key in ('select', 'id', 'ticketIndex', 'optionId'):
                value = body.get(key)
                if isinstance(value, str):
                    summary[key] = value[:64]
                elif type(value) is int:
                    summary[key] = value
        if route.endswith('/selectChoice') and isinstance(body.get('choice'), str):
            summary['choice'] = body['choice'][:120]
        if route.endswith('/expeditionChoice'):
            from .rogue6special import selector_diagnostic
            facts = selector_diagnostic({}, {}, body)
            for key in ('leavePresent', 'leaveType', 'leaveFlag',
                        'choicePresent', 'choiceType', 'choiceEmpty'):
                summary[key] = facts[key]
        if route.rsplit('/', 1)[-1] in ('moveTo', 'stepMoveTo', 'moveAndBattleStart', 'emptyStep'):
            summary['fields'] = sorted(str(key)[:40] for key in body)[:20]
            if isinstance(body.get('route'), list):
                summary['route'] = [x[:16] if isinstance(x, str) else '?' for x in body['route'][:32]]
            if isinstance(body.get('to'), dict):
                summary['to'] = {key: body['to'][key] for key in ('x', 'y')
                                 if type(body['to'].get(key)) is int}
    return summary


def handle(path: str, body: object = None, uid: int | None = None, *,
           session: str | None = None, seqnum: str | None = None) -> tuple[int, dict]:
    """Calculate once, snapshot-check the locked row, then commit once."""
    if not handles(path):
        raise ValueError('非肉鸽接口不能交给肉鸽路由')
    from . import rogueengine, roguebattle
    route = path.split('?', 1)[0]
    from . import roguemilestones
    if route == roguemilestones.PATH:
        return roguemilestones.handle(body, uid, session=session, seqnum=seqnum)
    if route in NOOP_PATHS:
        _log(f'  肉鸽只读兼容动作: {route}')
        return 200, {'result': 0, 'playerDataDelta': {'modified': {}, 'deleted': {}}}
    if route in rogueengine.CORE_PATHS | roguebattle.PATHS:
        if type(uid) is not int or uid <= 0:
            raise ValueError('请先登录游戏账号')
        if not isinstance(body, dict):
            raise ValueError('肉鸽请求必须是对象')
        from . import roguerequestguard
        request_identity = roguerequestguard.identity(
            route, session=session, seqnum=seqnum)
        started = time.perf_counter()
        before = mc.get_user_json(uid)
        read_done = time.perf_counter()
        request_context, replay = roguerequestguard.prepare(
            before, uid, route, body, request_identity)
        if replay is not None:
            from .roguewire import response as project_response
            return 200, project_response(replay)
        if route == '/rlv2/expeditionChoice':
            from .rogue6special import selector_diagnostic
            import json
            _log('  先行一步提交前: ' + json.dumps(selector_diagnostic(
                (before.get('rlv2') or {}).get('current'),
                before.get('_rogueOffline'), body), ensure_ascii=False))
        topic_table = mc.load_roguelike_topic()
        table_done = time.perf_counter()
        engine_input = (roguerequestguard.release_special_finish_receipts(before, request_context)
                        if route == roguerequestguard.PATH else before)
        after, response = rogueengine.apply(
            engine_input, route, body, topic_table,
            mc.load_characters(), now=int(time.time()))
        if route == roguerequestguard.PATH:
            roguerequestguard.mark_special_finish_receipts(before, after, request_context)
        roguerequestguard.remember(after, request_context, response)
        engine_done = time.perf_counter()
        # The only permitted account-level side effect is unlocking handbook
        # enemies proven by positive ENCOUNTER rows in a validated battle finish.
        from . import enemyhandbook
        if not enemyhandbook.only_unlocks_enemies(before, after):
            raise ValueError('肉鸽操作意外修改探索之外的数据，已停止保存')
        from .roguebank import progress_unchanged
        if not progress_unchanged(before, after, route, body=body, table=topic_table):
            raise ValueError('肉鸽操作意外修改主题进度，已停止保存')
        guard_done = time.perf_counter()
        save_timings = {}
        mc._save_module_change(uid, before, after, 'rogue_run', timings=save_timings)
        saved = time.perf_counter()
        import json
        if route == '/rlv2/expeditionChoice':
            _log('  先行一步已保存: ' + json.dumps(selector_diagnostic(
                (after.get('rlv2') or {}).get('current'),
                after.get('_rogueOffline'), body), ensure_ascii=False))
        _log('  肉鸽耗时: ' + json.dumps({'path': route,
            'readMs': round((read_done - started) * 1000, 1),
            'tableMs': round((table_done - read_done) * 1000, 1),
            'engineMs': round((engine_done - table_done) * 1000, 1),
            'guardMs': round((guard_done - engine_done) * 1000, 1),
            'saveMs': round((saved - guard_done) * 1000, 1),
            'savePartsMs': save_timings}))
        current = after['rlv2'].get('current') or {}
        queue = (current.get('player') or {}).get('pending') or []
        if route.endswith('/moveAndBattleStart') and queue and queue[0].get('type') == 'BATTLE':
            battle = (queue[0].get('content') or {}).get('battle') or {}
            _log('  肉鸽战斗随机组输入: ' + json.dumps({
                'theme': (current.get('game') or {}).get('theme'),
                'stage': (after.get('_rogueOffline', {}).get('battle') or {}).get('stageId'),
                'chestCnt': battle.get('chestCnt'), 'goldTrapCnt': battle.get('goldTrapCnt'),
                'seed': battle.get('seed')}, ensure_ascii=False))
        if queue and queue[0].get('type') in ('SHOP', 'BATTLE_SHOP'):
            # Record only UI controls, never goods, account data or raw bodies.
            from .rogueshop import current_shop
            import json
            shop = current_shop(current)
            bank = shop.get('bank') or {}
            controls = {'path': route, 'pending': queue[0]['type'],
                        'hasBoss': shop.get('hasBoss'),
                        'showRefresh': shop.get('showRefresh'),
                        'refreshCnt': shop.get('refreshCnt'),
                        'refreshCost': shop.get('refreshCost'),
                        'recycleCount': shop.get('recycleCount'),
                        'bankOpen': bank.get('open'),
                        'bankCanPut': bank.get('canPut'),
                        'bankCanWithdraw': bank.get('canWithdraw')}
            _log('  肉鸽商店控件已提交: ' + json.dumps(controls, ensure_ascii=False))
        if route.rsplit('/', 1)[-1] in ('chooseInitialRecruitSet', 'activeRecruitTicket'):
            current = after['rlv2']['current']
            progress = {'path': route, 'uid': uid,
                        'pending': [p.get('type') for p in current['player']['pending']],
                        'tickets': {k: v.get('state') for k, v in current['inventory']['recruit'].items()}}
            import json
            _log('  肉鸽招募已提交: ' + json.dumps(progress, ensure_ascii=False))
        return 200, response
    # Never acknowledge an unknown action as successful. The empty-success
    # fallback hid missing mechanics and let the client advance with stale
    # state. Reject before reading or writing the account so no fake progress
    # is reported; the exact operation remains explicitly unsupported.
    _log(f'  肉鸽动作未实现，已拒绝: {route}')
    return 501, {'result': 501, 'error': '该肉鸽操作尚未实现，本次未修改存档'}


def _log(msg: str) -> None:
    """借代理层的日志写一条记录（延迟导入避免循环依赖）。"""
    try:
        from . import shim
        shim.log(msg)
    except Exception:  # noqa: BLE001
        pass
