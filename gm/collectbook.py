"""Collection-book addition checks shared by the rogue progress guard."""

def collect_relic_additions(before_collect: dict, after_collect: dict, theme: str) -> set:
    """Return relic ids newly recorded in `after` that pass shape + table checks.

    藏品收藏簿官方记录形态：collect.relic[id] = {progress: list, state: int}。
    只放行「新增、形态合法、id 存在于主题 relics 表」的条目；改写或删除
    已有条目不在此列（守卫继续拒绝）。
    """
    before_relic = (before_collect or {}).get("relic") or {}
    after_relic = (after_collect or {}).get("relic") or {}
    if not isinstance(after_relic, dict):
        return set()
    additions = set(after_relic) - set(before_relic)
    if not additions:
        return set()
    try:
        from .mailcore import load_roguelike_topic
        detail = load_roguelike_topic()["details"][theme]
    except Exception:  # noqa: BLE001
        return set()
    relics = detail.get("relics") or {}
    valid = set()
    for rid in additions:
        entry = after_relic.get(rid)
        if not isinstance(entry, dict) or rid not in relics:
            continue
        if not isinstance(entry.get("progress"), list):
            continue
        if type(entry.get("state")) is not int or entry['state'] not in (0, 1, 2):
            continue
        valid.add(rid)
    return valid


def collect_relic_acquired_progressions(before_collect, after_collect, before_current, after_current, theme):
    """Allow only existing archive entries advanced to acquired by new inventory instances."""
    before_relics = (before_collect or {}).get('relic') or {}
    after_relics = (after_collect or {}).get('relic') or {}
    old_inventory = ((before_current or {}).get('inventory') or {}).get('relic') or {}
    new_inventory = ((after_current or {}).get('inventory') or {}).get('relic') or {}
    if not all(isinstance(value, dict) for value in
               (before_relics, after_relics, old_inventory, new_inventory)):
        return set()
    if before_relics == after_relics:
        return set()
    from .mailcore import load_roguelike_topic
    detail = (load_roguelike_topic().get('details') or {}).get(theme) or {}
    known = detail.get('relics') or {}
    items = detail.get('items') or {}
    acquired = set()
    for key, item in new_inventory.items():
        if (not isinstance(item, dict) or not isinstance(item.get('id'), str)
                or item['id'] not in known or (items.get(item['id']) or {}).get('type') != 'RELIC'):
            continue
        previous = old_inventory.get(key)
        if (isinstance(previous, dict) and previous.get('id') == item['id']
                and previous.get('ts') == item.get('ts')):
            continue
        acquired.add(item['id'])
    result = set()
    for rid in acquired & before_relics.keys() & after_relics.keys():
        old, new = before_relics[rid], after_relics[rid]
        if (not isinstance(old, dict) or not isinstance(new, dict)
                or type(old.get('state')) is not int or old['state'] not in (0, 1)
                or type(new.get('state')) is not int or new['state'] != 2
                or not (isinstance(old.get('progress'), list)
                        or (theme in ('rogue_1', 'rogue_2', 'rogue_3', 'rogue_4', 'rogue_5')
                            and 'progress' in old and old['progress'] is None))):
            continue
        if {key: value for key, value in old.items() if key != 'state'} == {
                key: value for key, value in new.items() if key != 'state'}:
            result.add(rid)
    return result
