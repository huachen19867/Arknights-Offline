"""Consume table-backed one-shot recruit relics using the native used flag."""


def _pending(current, detail):
    definitions = detail.get('charBuffData') or {}
    pending = []
    for owned in (current['inventory'].get('relic') or {}).values():
        if owned.get('used'):
            continue
        definition = (detail.get('relics') or {}).get(owned.get('id'), {})
        ids = []
        for buff in definition.get('buffs', []):
            if buff.get('key') != 'next_recruit_upgrade_char_buff':
                continue
            for entry in buff.get('blackboard', []):
                if entry.get('key') == 'char_buff':
                    buff_id = entry.get('valueStr')
                    if buff_id not in definitions:
                        raise ValueError('下次招募藏品缺少真实干员增益定义')
                    ids.append(buff_id)
        if ids:
            pending.append((owned, ids))
    return pending


def preview(current, detail):
    return list(dict.fromkeys(buff_id for _, ids in _pending(current, detail) for buff_id in ids))


def apply_next_recruit_char_buffs(current, detail, recruit_char):
    pending = _pending(current, detail)
    values = list(recruit_char.get('charBuff') or [])
    for _, ids in pending:
        for buff_id in ids:
            if buff_id not in values:
                values.append(buff_id)
    recruit_char['charBuff'] = values
    for owned, _ in pending:
        owned['used'] = True
    return values
