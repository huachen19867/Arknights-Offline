"""Read native live-log and uploaded-snapshot dictionaries consistently.

BattleStats.TakeSnapShot copies its internal extraBattleInfoStats at +0x50
into the uploaded extraBattleInfo at +0xd8. Accept both for old captured data,
without summing a counter twice or ignoring conflicting reports.
"""


def extra_info(stats):
    if not isinstance(stats, dict):
        return {}
    merged = {}
    for field in ('extraBattleInfo', 'extraBattleInfoStats'):
        values = stats.get(field)
        if values is None:
            continue
        if not isinstance(values, dict) or len(values) > 10000:
            raise ValueError('原生战斗附加统计格式无效')
        for key, value in values.items():
            if not isinstance(key, str) or type(value) is not int:
                raise ValueError('原生战斗附加统计必须为字符串到整数')
            if key in merged and merged[key] != value:
                raise ValueError('原生战斗快照与内部日志计数冲突')
            merged[key] = value
    return merged
