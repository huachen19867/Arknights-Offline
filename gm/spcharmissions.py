"""特勤干员（电弧/机械师）局外解锁任务的局内进度追踪。

进度只写进 _rogueOffline.spCharProgress（肉鸽守卫允许的私有区），晋升到
troop.charMission 由 shim 层负责（登录钩子与特化面板路由）。任务定义来自
special_operator_table.nodeUnlockMissionData，模板语义按其 param 重建：
  Rlv2PassZoneSpec       [ver, topic, mode, grade, count, zoneId] 到达指定层
  Rlv2BandGradeCnt       [ver, topic, grade, count] 难度≥grade 通关结局
  Rlv2PassNodeSpec       [ver, topic, mode, grade, nodeTypes, count] 通过指定节点
  Rlv2EndingWithBandChar [ver, topic, mode, grade, bands, charId] 指定分队招募指定干员达成结局
  Rlv2RecruitSpecificChar [ver, topic, charId, count] 累计招募指定干员
  Rlv2UpgradeSpecificChar [ver, topic, charId, count] 累计进阶指定干员
  Rlv2GainItem           [ver, count, itemType] 累计获得指定类型物品（SCRAP 零件）
  Rlv2ShopRecycle        [ver, itemType, count] 累计出售指定类型物品
  Rlv2MoveCostAp         [ver, topic, mode, grade, count] 累计移动实际消耗的行动点

grade 过滤按当前局 modeGrade（难度等级）比较；表格里"保密等级·N"按此重建。
Rlv2MeetBandit、Rlv2EliteBattleWithChar、Rlv2CandleTimes、Rlv2SpZoneSteps、
Rlv2EndingBandGradeCnt、Rlv2EndingWithCandleChar、
Rlv2EndingWithCharPassSpBattle、Rlv2StageSimpleEventMore、Rlv2EndingModeGrade
缺少可靠事件源，暂不追踪，对应节点保持锁定。
"""
import io
import json
import os

_TABLE_CACHE = {}


def excel_dir():
    from . import mailcore
    return mailcore.EXCEL_DIR

_NODE_NAMES = {
    1: 'BATTLE_NORMAL', 2: 'BATTLE_ELITE', 4: 'BATTLE_BOSS', 8: 'SHOP',
    16: 'REST', 32: 'INCIDENT', 64: 'TREASURE', 128: 'ENTERTAINMENT',
    512: 'WISH', 1024: 'SACRIFICE', 2048: 'EXPEDITION', 4096: 'BATTLE_SHOP',
    8192: 'PORTAL', 16384: 'MISSION', 32768: 'STORY', 65536: 'STORY_HIDDEN',
    131072: 'ALCHEMY', 262144: 'DUEL', 524288: 'STASHED_RECRUIT',
    1048576: 'SPECIAL_ZONE', 2097152: 'SCRAP_SHOP', 4194304: 'DOOR',
    8388608: 'FINAL', 33554432: 'EMPLOY', 134217728: 'BATTLE_SAVAGE',
}

# 各模板 param 里"目标次数"的下标； EndingWithBandChar 固定一次。
_TARGET_INDEX = {
    'Rlv2PassZoneSpec': 4,
    'Rlv2BandGradeCnt': 3,
    'Rlv2PassNodeSpec': 5,
    'Rlv2RecruitSpecificChar': 3,
    'Rlv2UpgradeSpecificChar': 3,
    'Rlv2GainItem': 1,
    'Rlv2ShopRecycle': 2,
    'Rlv2MoveCostAp': 4,
}


def load_defs(excel_dir):
    """{charId: {taskId: {template, param, target}}}，带文件指纹缓存。"""
    path = os.path.join(excel_dir, 'special_operator_table.json')
    stat = os.stat(path)
    key = (path, stat.st_mtime_ns, stat.st_size)
    if key not in _TABLE_CACHE:
        with io.open(path, encoding='utf-8') as fh:
            table = json.load(fh)
        defs = {}
        for task_id, mission in (table.get('nodeUnlockMissionData') or {}).items():
            char_id = mission.get('missionGroup')
            if not char_id:
                continue
            template = mission.get('template')
            param = mission.get('param') or []
            target = 1
            index = _TARGET_INDEX.get(template)
            if index is not None and len(param) > index:
                try:
                    target = max(1, int(param[index]))
                except (TypeError, ValueError):
                    target = 1
            defs.setdefault(char_id, {})[task_id] = {
                'template': template, 'param': param, 'target': target,
            }
        _TABLE_CACHE[key] = defs
    return _TABLE_CACHE[key]


def _grade_ok(param, mode_grade, *, grade_index=3):
    if len(param) <= grade_index:
        return True
    try:
        required = int(param[grade_index])
    except (TypeError, ValueError):
        return True
    return (mode_grade or 0) >= required


def _bump(user, private, defs, char_id, task_id, step):
    bucket = private.setdefault('spCharProgress', {}).setdefault(char_id, {})
    bucket[task_id] = min(bucket.get(task_id, 0) + step, 99999)


def observe(user, current, private, *, defs, mode_grade):
    """每次肉鸽操作后调用：按状态差量推进层/节点/零件计数。"""
    if not defs or not isinstance(current, dict):
        return
    theme = (current.get('game') or {}).get('theme')
    seen = private.setdefault('spCharSeen', {})
    cleared = private.get('cleared') or {}
    seen_cleared = seen.setdefault('cleared', {})
    zones = (current.get('map') or {}).get('zones') or {}
    for zone, keys in sorted(cleared.items()):
        known = seen_cleared.setdefault(str(zone), [])
        nodes = (zones.get(str(zone)) or {}).get('nodes') or {}
        for key in keys:
            if key in known:
                continue
            known.append(key)
            node = nodes.get(key) or {}
            node_type = node.get('type')
            name = _NODE_NAMES.get(node_type) if type(node_type) is int else None
            if not name:
                continue
            for cid, tasks in defs.items():
                for task_id, mission in tasks.items():
                    if (mission['template'] == 'Rlv2PassNodeSpec'
                            and name in _csv(mission['param'], 4)
                            and _grade_ok(mission['param'], mode_grade)
                            and _topic(mission['param']) == theme):
                        _bump(user, private, defs, cid, task_id, 1)
    scrap_ids = _scrap_ids(current)
    if scrap_ids is not None:
        # Migrate old count-only observers by seeding the current instance IDs.
        # This deliberately does not backfill a pre-existing inventory as newly
        # gained; subsequent transactions count only newly allocated instances.
        base_ids = seen.get('scrapIds')
        if isinstance(base_ids, list) and all(isinstance(item, str) for item in base_ids):
            gained = len(scrap_ids - set(base_ids))
        else:
            gained = 0
        if gained:
            for cid, tasks in defs.items():
                for task_id, mission in tasks.items():
                    if (mission['template'] == 'Rlv2GainItem'
                            and len(mission['param']) > 2
                            and mission['param'][2] == 'SCRAP'):
                        _bump(user, private, defs, cid, task_id, gained)
        seen['scrapIds'] = sorted(scrap_ids)
    cursor = (current.get('player') or {}).get('cursor') or {}
    zone_now = cursor.get('zone')
    if type(zone_now) is int and zone_now > 0:
        deepest = seen.get('maxZone', 0)
        if zone_now > deepest:
            seen['maxZone'] = zone_now
            for cid, tasks in defs.items():
                for task_id, mission in tasks.items():
                    param = mission['param']
                    if (mission['template'] == 'Rlv2PassZoneSpec'
                            and _topic(param) == theme
                            and _grade_ok(param, mode_grade) and len(param) >= 6):
                        try:
                            wanted = int(str(param[5]).rsplit('_', 1)[-1])
                        except ValueError:
                            continue
                        if zone_now >= wanted:
                            _bump(user, private, defs, cid, task_id, 1)


def _topic(param):
    return param[1] if len(param) > 1 else None


def _csv(param, index):
    if len(param) <= index:
        return set()
    return {n.strip() for n in str(param[index]).split(',') if n.strip()}


def _scrap_ids(current):
    inventory = ((current.get('module') or {}).get('scrap') or {}).get('inventory')
    if not isinstance(inventory, dict):
        return None
    # 零件条目以实例 ID 唯一标识。按新实例差分，即使同一操作先消费/替换
    # 旧零件再获得新零件、库存总数不变，也能记录真实新增；旧库存只作迁移基线。
    return {inst_id for inst_id in inventory if isinstance(inst_id, str)}


def move_cost_ap_spent(current, private, defs, *, amount):
    """Record an exact positive movement AP debit; never infer from net state."""
    if type(amount) is not int or amount <= 0 or not isinstance(current, dict):
        return 0
    game = current.get('game') or {}
    theme, mode = game.get('theme'), game.get('mode')
    mode_grade = game.get('modeGrade', 0)
    if type(mode_grade) is not int:
        return 0
    recorded = 0
    for cid, tasks in defs.items():
        for task_id, mission in tasks.items():
            param = mission.get('param') or []
            if (mission.get('template') != 'Rlv2MoveCostAp'
                    or len(param) < 5
                    or _topic(param) != theme
                    or param[2] != mode
                    or not _grade_ok(param, mode_grade, grade_index=3)):
                continue
            _bump(None, private, defs, cid, task_id, amount)
            recorded += amount
    return recorded


def recruit(user, private, defs, *, char_id, upgraded, mode_grade):
    for cid, tasks in defs.items():
        for task_id, mission in tasks.items():
            param = mission['param']
            if mission['template'] == 'Rlv2RecruitSpecificChar':
                if len(param) >= 4 and param[2] == char_id:
                    _bump(user, private, defs, cid, task_id, 1)
            elif (mission['template'] == 'Rlv2UpgradeSpecificChar'
                    and upgraded and len(param) >= 4 and param[2] == char_id):
                _bump(user, private, defs, cid, task_id, 1)


def scrap_sold(user, private, defs, *, count):
    if count <= 0:
        return
    for cid, tasks in defs.items():
        for task_id, mission in tasks.items():
            if (mission['template'] == 'Rlv2ShopRecycle'
                    and len(mission['param']) > 1
                    and mission['param'][1] == 'SCRAP'):
                _bump(user, private, defs, cid, task_id, count)


def ending(user, private, defs, *, brief, band_id, char_ids, mode_grade):
    if not brief.get('success'):
        return
    theme = brief.get('theme')
    for cid, tasks in defs.items():
        for task_id, mission in tasks.items():
            param = mission['param']
            template = mission['template']
            if template == 'Rlv2BandGradeCnt':
                # param 布局 [ver, topic, grade, count]：难度在下标 2。
                if _topic(param) == theme and _grade_ok(param, mode_grade, grade_index=2):
                    _bump(user, private, defs, cid, task_id, 1)
            elif (template == 'Rlv2EndingWithBandChar' and len(param) >= 6
                    and _topic(param) == theme
                    and _grade_ok(param, mode_grade)
                    and band_id in _csv(param, 4)
                    and param[5] in char_ids):
                _bump(user, private, defs, cid, task_id, 1)


def fulfilment(user, defs):
    """shim 层调用：把已达标计数晋升为 troop.charMission FULLFILLED(1)。

    返回 {charId: {taskId: 1}}；只改 troop.charMission。
    """
    progress = (user.get('_rogueOffline') or {}).get('spCharProgress') or {}
    changed = {}
    troop = user.get('troop')
    if not isinstance(troop, dict):
        return changed
    char_missions = troop.get('charMission')
    if not isinstance(char_missions, dict):
        char_missions = {}
        troop['charMission'] = char_missions
    for cid, tasks in defs.items():
        bucket = progress.get(cid) or {}
        for task_id, mission in tasks.items():
            value = bucket.get(task_id)
            if type(value) is not int or value < mission['target']:
                continue
            per_char = char_missions.setdefault(cid, {})
            if per_char.get(task_id, 0) == 0:
                per_char[task_id] = 1
                changed.setdefault(cid, {})[task_id] = 1
    return changed
