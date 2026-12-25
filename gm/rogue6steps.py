"""有限实现黑流树海的行动力耗尽与零步确认。

PC dump 证明 emptyStep 请求没有字段，并由零件侧栏的完成按钮调用；但没有
服务端方法体，因此将“直接耗尽剩余行动力”标为离线兼容语义，而非官服已证实。
readStepZero 仅清 needConfirmStepZero；不推进楼层、不触发战斗或天气效果。
所有函数只修改调用方传入的 current 快照，不访问数据库、网络或真实账号。
"""


def _grid_zone(current):
    if not isinstance(current, dict):
        raise ValueError('肉鸽当前局数据无效')
    if (current.get('game') or {}).get('theme') != 'rogue_6':
        raise ValueError('行动力操作仅适用于黑流树海')
    module = current.get('module')
    grid = module.get('gridZone') if isinstance(module, dict) else None
    if not isinstance(grid, dict):
        return None
    return grid


def empty_step(current):
    """将 WAIT_MOVE 且无 pending 的黑流树海当前层行动力耗尽。

    首次从正值归零时置 needConfirmStepZero。重复请求不会重新置位已确认的
    零步标志，也不清理 pending、游标、节点或天气状态。
    """
    player = current.get('player') if isinstance(current, dict) else None
    if not isinstance(player, dict) or player.get('state') != 'WAIT_MOVE':
        raise ValueError('当前不在可直接耗尽行动力的移动状态')
    pending = player.get('pending')
    if not isinstance(pending, list) or pending:
        raise ValueError('请先完成当前挂起操作')

    grid = _grid_zone(current)
    if grid is None:
        raise ValueError('黑流树海网格行动力未初始化')
    remain = grid.get('stepRemain')
    if type(remain) is not int or remain < 0:
        raise ValueError('当前行动力数值无效')
    if remain > 0:
        grid['stepRemain'] = 0
        grid['needConfirmStepZero'] = True
        return True
    return False


def read_step_zero(current):
    """清除黑流树海的零步确认标志，不推进探索状态。"""
    grid = _grid_zone(current)
    if grid is None:
        return False
    if grid.get('needConfirmStepZero') is not False:
        grid['needConfirmStepZero'] = False
        return True
    return False
