"""Backed-up, account-scoped persistence for the pure matrix protocol."""
from . import mailcore as mc, matrixroutes

PATHS = matrixroutes.PATHS


def _uid(uid):
    if type(uid) is not int or uid <= 0:
        raise ValueError('请先登录游戏账号')


def _save(uid, before, after):
    scope = ('recalRune', matrixroutes.PRIVATE_KEY)
    if ({k: v for k, v in before.items() if k not in scope} !=
            {k: v for k, v in after.items() if k not in scope}):
        raise ValueError('矩阵操作修改了模式之外的数据，已停止保存')
    return mc._save_module_change(uid, before, after, 'matrix_battle')


def initialize_account(uid):
    _uid(uid)
    before = mc.get_user_json(uid)
    after, report = matrixroutes.initialize(before, mc._load_json('crisis_v2_table.json'))
    report['backup'] = _save(uid, before, after)
    return report


def handle(path, body, uid):
    _uid(uid)
    before = mc.get_user_json(uid)
    after, response = matrixroutes.apply(
        before, path, body, mc._load_json('crisis_v2_table.json'))
    _save(uid, before, after)
    return 200, response
