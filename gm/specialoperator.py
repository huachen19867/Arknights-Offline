"""特勤干员局外特化（SpecialOperator 面板）的本地实现。

客户端协议来自 2.7.81 公共 dump：
  POST /troop/SpecialOperatorUnlockNode  {instId, nodeId}，激活特化树节点
  POST /troop/pinSpecialOperator         {instId}，设置主界面任务标记的特勤干员
存档结构（dump Torappu.PlayerTroop / MissionPlayerData）：
  troop.spOperator[charId][nodeType][nodeId] = {id, state: 0|1, type}
  troop.charMission[charId][taskId] = 0 未完成 / 1 条件达成 / 2 已领奖
  mission.pinnedSpecialOperator = 干员实例号字符串
解锁校验只依据表数据与真实存档状态；节点效果写回本体干员实例
（EVOLVE→evolvePhase、SKILL→技能等级、UNIEQUIP→模组等级、MASTER→masterDict），
TALENT 无本体字段，仅记录节点，局内表现由客户端按已确认节点推导。
局内招募时通过 apply_inrun_tree 把 masterDict 带入肉鸽干员。
"""
from __future__ import annotations

import io
import json
import os
from copy import deepcopy

from . import mailcore as mc
from . import spcharmissions

PATHS = {"/troop/SpecialOperatorUnlockNode", "/troop/SpecialOperatorUnlockNode2",
         "/troop/pinSpecialOperator"}

_TABLE_CACHE = {}

_TAB_TYPES = ('EVOLVE', 'SKILL', 'TALENT', 'UNIEQUIP', 'MASTER')


def load_table():
    if not _TABLE_CACHE:
        path = os.path.join(mc.EXCEL_DIR, 'special_operator_table.json')
        with io.open(path, encoding='utf-8') as fh:
            _TABLE_CACHE.update(json.load(fh))
    return _TABLE_CACHE


def _basic(table):
    return table.get('operatorBasicData') or {}


def _detail(table, char_id):
    return (table.get('operatorDetailData') or {}).get(char_id) or {}


def _phase_number(value):
    if type(value) is int:
        return value
    if isinstance(value, str) and value.startswith('PHASE_'):
        tail = value[6:]
        if tail.isdigit():
            return int(tail)
    return 0


def _node_type(detail, node_id):
    for node in (detail.get('nodeUnlockData') or {}).values():
        if node.get('nodeId') == node_id:
            return node.get('nodeType')
    return None


def _node_record(node_id, node_type, state=1):
    return {'id': node_id, 'state': state, 'type': node_type}


def confirmed_nodes(user):
    """{charId: {nodeId: nodeType}}，来自真实存档。"""
    result = {}
    sp = (user.get('troop') or {}).get('spOperator') or {}
    for char_id, buckets in sp.items():
        if not isinstance(buckets, dict):
            continue
        for node_type, nodes in buckets.items():
            if not isinstance(nodes, dict):
                continue
            for node_id, node in nodes.items():
                if isinstance(node, dict) and node.get('state') == 1:
                    result.setdefault(char_id, {})[node_id] = node.get('nodeType') or node_type
    return result


def _char_rank(char):
    main = char.get('mainSkillLvl', 0)
    specialize = 0
    if main >= 7:
        specialize = max((s.get('specializeLevel', 0) for s in char.get('skills', [])
                          if isinstance(s, dict)), default=0)
    return main, specialize


def _skill_rank_for(node):
    level = node.get('skillLevel', 0)
    return level + (node.get('skillSpLevel', 0) or 0)


def _backfill_nodes(user, char_id, char, detail, sp):
    """按本体既有练度补记等价的已确认节点（数据一致性回填，非进度伪造）。"""
    buckets = sp.setdefault(char_id, {})

    def confirm(node_id, node_type):
        slot = buckets.setdefault(node_type, {})
        if node_id not in slot:
            slot[node_id] = _node_record(node_id, node_type)

    phase = _phase_number(char.get('evolvePhase', 0))
    for node_id, node in (detail.get('evolveNodeData') or {}).items():
        if phase >= _phase_number(node.get('toEvolvePhase')):
            confirm(node_id, 'EVOLVE')
    for node_id, node in (detail.get('skillNodeData') or {}).items():
        skill = next((s for s in char.get('skills', [])
                      if isinstance(s, dict) and s.get('skillId') == node.get('skillKey')), None)
        if not isinstance(skill, dict):
            continue
        main = type(char.get('mainSkillLvl')) is int and char['mainSkillLvl'] or 0
        specialize = skill.get('specializeLevel', 0) if main >= 7 else 0
        if specialize < 0:
            specialize = 0
        if _skill_rank_for(node) <= main + specialize:
            confirm(node_id, 'SKILL')
    for node_id, node in (detail.get('uniEquipNodeData') or {}).items():
        entry = (char.get('equip') or {}).get(node.get('uniEquipId'))
        if (isinstance(entry, dict) and entry.get('locked') == 0
                and entry.get('level', 0) >= node.get('equipLevel', 1)):
            confirm(node_id, 'UNIEQUIP')


def ensure_sections(user):
    """保证三块存档字段存在；返回是否新增。"""
    changed = False
    troop = user.get('troop')
    if not isinstance(troop, dict):
        troop = {}
        user['troop'] = troop
        changed = True
    if not isinstance(troop.get('spOperator'), dict):
        troop['spOperator'] = {}
        changed = True
    if not isinstance(troop.get('charMission'), dict):
        troop['charMission'] = {}
        changed = True
    mission = user.get('mission')
    if not isinstance(mission, dict):
        mission = {}
        user['mission'] = mission
        changed = True
    if 'pinnedSpecialOperator' not in mission:
        mission['pinnedSpecialOperator'] = None
        changed = True
    return changed


def sync_account(user):
    """登录/面板前调用：补字段、回填节点、晋升任务状态。返回变更说明。"""
    table = load_table()
    ensure_sections(user)
    report = {'backfilled': {}, 'missions': {}}
    chars = (user.get('troop') or {}).get('chars') or {}
    sp = user['troop']['spOperator']
    for char_id in _basic(table):
        char = next((c for c in chars.values()
                     if isinstance(c, dict) and c.get('charId') == char_id), None)
        if not char:
            continue
        before = deepcopy(sp.get(char_id))
        _backfill_nodes(user, char_id, char, _detail(table, char_id), sp)
        if before != sp.get(char_id):
            report['backfilled'][char_id] = True
    defs = spcharmissions.load_defs(mc.EXCEL_DIR)
    changed = spcharmissions.fulfilment(user, defs)
    if changed:
        report['missions'] = changed
    return report


def _roster_char(user, inst_id):
    key = str(inst_id)
    if not key.isdigit():
        raise ValueError('无效的干员实例')
    char = (user.get('troop') or {}).get('chars', {}).get(key)
    if not isinstance(char, dict):
        raise ValueError('干员不存在')
    return key, char


def unlock_node(user, body):
    table = load_table()
    char_id_map = _basic(table)
    key, char = _roster_char(user, body.get('instId'))
    char_id = char.get('charId')
    if char_id not in char_id_map:
        raise ValueError('该干员不是特勤干员')
    detail = _detail(table, char_id)
    node_id = body.get('nodeId')
    unlock_def = (detail.get('nodeUnlockData') or {}).get(node_id)
    if not isinstance(unlock_def, dict):
        raise ValueError('特化节点不存在')
    node_type = unlock_def.get('nodeType')
    if node_type not in _TAB_TYPES:
        raise ValueError('特化节点类型异常')
    sp = user['troop'].setdefault('spOperator', {})
    slot = sp.setdefault(char_id, {}).setdefault(node_type, {})
    if slot.get(node_id, {}).get('state') == 1:
        return _delta(user, key, char)  # 丢失响应后的重试不重复生效
    front = unlock_def.get('frontNodeId')
    if front:
        front_type = _node_type(detail, front)
        front_state = (((sp.get(char_id) or {}).get(front_type) or {})
                       .get(front, {}) or {}).get('state', 0)
        if front_state != 1:
            raise ValueError('暂未解锁前置节点')
    if type(unlock_def.get('unlockLevel')) is int and char.get('level', 0) < unlock_def['unlockLevel']:
        raise ValueError('干员等级不足')
    required_phase = _phase_number(unlock_def.get('unlockEvolvePhase'))
    if _phase_number(char.get('evolvePhase', 0)) < required_phase:
        raise ValueError('精英化阶段不足')
    task_id = unlock_def.get('unlockTaskId')
    if task_id:
        state = (((user.get('troop') or {}).get('charMission') or {}).get(char_id) or {}).get(task_id, 0)
        if state == 0:
            raise ValueError('暂未达成解锁条件')
    effect = (detail.get({
        'EVOLVE': 'evolveNodeData', 'SKILL': 'skillNodeData', 'TALENT': 'talentNodeData',
        'UNIEQUIP': 'uniEquipNodeData', 'MASTER': 'masterNodeData'}[node_type]) or {}).get(node_id)
    if not isinstance(effect, dict):
        raise ValueError('特化节点效果定义缺失')
    if node_type == 'EVOLVE':
        target = _phase_number(effect.get('toEvolvePhase'))
        if target <= _phase_number(char.get('evolvePhase', 0)):
            raise ValueError('精英化阶段已达到')
        char['evolvePhase'] = target
    elif node_type == 'SKILL':
        rank = _skill_rank_for(effect)
        skills = char.get('skills') or []
        index = next((i for i, s in enumerate(skills)
                      if isinstance(s, dict) and s.get('skillId') == effect.get('skillKey')), None)
        if index is None:
            raise ValueError('技能数据缺少对应技能')
        skill = skills[index]
        # 本体与肉鸽招募都读干员顶层的 mainSkillLvl；技能条目只有
        # specializeLevel/unlock 是真实字段，逐技能 mainSkillLvl 无人消费。
        current_main = type(char.get('mainSkillLvl')) is int and char['mainSkillLvl'] or 0
        if rank <= 7:
            char['mainSkillLvl'] = max(current_main, rank)
        else:
            char['mainSkillLvl'] = 7
            if type(skill.get('specializeLevel')) is not int or skill['specializeLevel'] < rank - 7:
                skill['specializeLevel'] = rank - 7
        skill['unlock'] = 1
    elif node_type == 'UNIEQUIP':
        equip = char.get('equip')
        if not isinstance(equip, dict):
            equip = {}
            char['equip'] = equip
        entry = equip.get(effect.get('uniEquipId'))
        if not isinstance(entry, dict):
            entry = {'hide': 0, 'locked': 1, 'level': 1}
        entry['locked'] = 0
        entry['hide'] = 0
        entry['level'] = max(entry.get('level', 1), effect.get('equipLevel', 1))
        equip[effect['uniEquipId']] = entry
    elif node_type == 'MASTER':
        master = char.get('masterDict')
        if not isinstance(master, dict):
            master = {}
        master_id = effect.get('masterId')
        master[master_id] = max(master.get(master_id, 0), effect.get('level', 1))
        char['masterDict'] = master
    # TALENT 只记录节点；局内天赋升级由客户端按已确认节点推导。
    slot[node_id] = _node_record(node_id, node_type)
    return _delta(user, key, char)


def _max_special_master_levels(char_id, detail, char_meta):
    """Resolve every mastery ID and cap from the current character metadata."""
    levels = {}
    for effect in (detail.get('masterNodeData') or {}).values():
        if not isinstance(effect, dict):
            continue
        master_id, level = effect.get('masterId'), effect.get('level')
        if isinstance(master_id, str) and type(level) is int and level > 0:
            levels[master_id] = max(levels.get(master_id, 0), level)
    definitions = char_meta.get('charMasterDataMap') or {}
    for master_id in (char_meta.get('charIdMasterListMap') or {}).get(char_id, []):
        definition = definitions.get(master_id) or {}
        if definition.get('charId') != char_id:
            continue
        values = [row.get('level') for row in definition.get('levelList') or []
                  if isinstance(row, dict) and type(row.get('level')) is int]
        if values:
            levels[master_id] = max(levels.get(master_id, 0), max(values))
    return levels


def max_training(user):
    """Return a sparse, pure in-memory patch that maxes owned special operators.

    No task history is fabricated. All five node types are marked confirmed,
    which is enough for the existing special-operator and in-run consumers.
    The input snapshot is never mutated; callers own any transaction or save.
    """
    empty = {'trained': 0, 'operators': [], 'skipped': [],
             'modified': {'troop': {}}}
    if not isinstance(user, dict):
        return empty
    troop = user.get('troop')
    chars = troop.get('chars') if isinstance(troop, dict) else None
    if not isinstance(chars, dict) or not chars:
        return empty

    table = load_table()
    basic = _basic(table)
    character_table = mc.load_characters()
    char_meta = mc._load_json('char_meta_table.json')
    equip_table = mc.load_uniequip()
    battle_equip = mc.load_battle_equip()
    from . import modules as module_helper

    modified_chars = {}
    modified_sp = {}
    original_sp_root = troop.get('spOperator')
    original_sp_root = original_sp_root if isinstance(original_sp_root, dict) else {}
    sp_root = deepcopy(original_sp_root)
    operators = []
    skipped = []

    for inst_id, original in chars.items():
        if not isinstance(original, dict):
            continue
        char_id = original.get('charId')
        if char_id not in basic:
            continue
        char_def = character_table.get(char_id)
        detail = _detail(table, char_id)
        phases = (char_def or {}).get('phases') or []
        if len(phases) <= 2 or type(phases[2].get('maxLevel')) is not int:
            skipped.append({'charId': char_id, 'instId': str(inst_id),
                            'reason': '角色表缺少精二等级上限'})
            continue

        node_data = detail.get('nodeUnlockData') or {}
        node_counts = {node_type: 0 for node_type in _TAB_TYPES}
        for node in node_data.values():
            node_type = node.get('nodeType') if isinstance(node, dict) else None
            if node_type in node_counts:
                node_counts[node_type] += 1
        if any(count == 0 for count in node_counts.values()):
            skipped.append({'charId': char_id, 'instId': str(inst_id),
                            'reason': '特化表未包含全部五类节点'})
            continue

        expected_equip_ids = {
            effect.get('uniEquipId')
            for effect in (detail.get('uniEquipNodeData') or {}).values()
            if isinstance(effect, dict) and isinstance(effect.get('uniEquipId'), str)
        }
        available_equip_ids = set(module_helper.module_ids(char_id, char_id, equip_table))
        if not expected_equip_ids.issubset(available_equip_ids):
            skipped.append({'charId': char_id, 'instId': str(inst_id),
                            'reason': '特化模组与当前干员模组表不一致'})
            continue
        levels_by_equip = {
            equip_id: module_helper.legal_levels(equip_id, equip_table, battle_equip)
            for equip_id in expected_equip_ids
        }
        if any(not levels for levels in levels_by_equip.values()):
            skipped.append({'charId': char_id, 'instId': str(inst_id),
                            'reason': '特化模组缺少合法战斗等级'})
            continue

        trained = deepcopy(original)
        trained['evolvePhase'] = 2
        trained['level'] = phases[2]['maxLevel']
        trained['exp'] = 0
        trained['mainSkillLvl'] = 7
        source_skill_ids = {
            skill.get('skillId') for skill in char_def.get('skills') or []
            if isinstance(skill, dict) and isinstance(skill.get('skillId'), str)
        }
        skilled = 0
        for skill in trained.get('skills') or []:
            if isinstance(skill, dict) and skill.get('skillId') in source_skill_ids:
                skill['unlock'] = 1
                skill['specializeLevel'] = 3
                skilled += 1

        # Reuse the project's table-validated module normalizer on this scope
        # only; do not touch template inventories or unrelated account fields.
        equip_scope = {'charId': char_id,
                       'equip': deepcopy(trained.get('equip') or {}),
                       'currentEquip': deepcopy(trained.get('currentEquip'))}
        module_helper.normalize_operator(equip_scope, equip_table, battle_equip,
                                         maximize=True)
        trained['equip'] = equip_scope['equip']
        trained['currentEquip'] = equip_scope['currentEquip']
        module_levels = {equip_id: levels[-1]
                         for equip_id, levels in levels_by_equip.items()}

        master_levels = _max_special_master_levels(char_id, detail, char_meta)
        master_dict = deepcopy(trained.get('masterDict'))
        if not isinstance(master_dict, dict):
            master_dict = {}
        master_dict.update(master_levels)
        trained['masterDict'] = master_dict

        buckets = sp_root.get(char_id)
        buckets = deepcopy(buckets) if isinstance(buckets, dict) else {}
        for node_id, node in node_data.items():
            node_type = node.get('nodeType')
            slot = buckets.get(node_type)
            slot = deepcopy(slot) if isinstance(slot, dict) else {}
            slot[node_id] = _node_record(node_id, node_type)
            buckets[node_type] = slot
        sp_root[char_id] = buckets

        inst_key = str(inst_id)
        if trained != original:
            modified_chars[inst_key] = trained
        before_sp = original_sp_root.get(char_id)
        if buckets != before_sp:
            modified_sp[char_id] = buckets
        operators.append({
            'charId': char_id,
            'instId': inst_key,
            'level': trained['level'],
            'evolvePhase': trained['evolvePhase'],
            'skillsMaxed': skilled,
            'nodesConfirmed': node_counts,
            'modulesMaxed': module_levels,
            'mastersMaxed': master_levels,
        })

    modified_troop = {}
    if modified_chars:
        modified_troop['chars'] = modified_chars
    if modified_sp:
        modified_troop['spOperator'] = modified_sp
    return {'trained': len(operators), 'operators': operators, 'skipped': skipped,
            'modified': {'troop': modified_troop}}


def pin(user, body):
    table = load_table()
    key, char = _roster_char(user, body.get('instId'))
    if char.get('charId') not in _basic(table):
        raise ValueError('该干员不是特勤干员')
    mission = user.setdefault('mission', {})
    mission['pinnedSpecialOperator'] = key
    return {'playerDataDelta': {'modified': {'mission': {
        'pinnedSpecialOperator': key}}, 'deleted': {}}}


def apply_inrun_tree(candidate, user):
    """招募特勤干员时把 masterDict（战斗精通）带入肉鸽干员。"""
    table = load_table()
    char_id = candidate.get('charId')
    if char_id not in _basic(table):
        return
    detail = _detail(table, char_id)
    nodes = confirmed_nodes(user).get(char_id) or {}
    master = candidate.get('masterDict')
    if not isinstance(master, dict):
        master = {}
    for node_id in nodes:
        effect = (detail.get('masterNodeData') or {}).get(node_id)
        if isinstance(effect, dict):
            master_id = effect.get('masterId')
            master[master_id] = max(master.get(master_id, 0), effect.get('level', 1))
    if master:
        candidate['masterDict'] = master


def _delta(user, key, char):
    modified = {'troop': {'chars': {key: deepcopy(char)}}}
    sp = (user.get('troop') or {}).get('spOperator') or {}
    modified['troop']['spOperator'] = deepcopy(sp)
    missions = (user.get('troop') or {}).get('charMission') or {}
    modified['troop']['charMission'] = deepcopy(missions)
    return {'playerDataDelta': {'modified': modified, 'deleted': {}}}


def handle(path, body, uid):
    route = path.split('?', 1)[0]
    if route not in PATHS:
        raise ValueError('未知特勤干员路由')
    if not isinstance(body, dict):
        raise ValueError('请求必须是对象')
    user = mc.get_user_json(uid)
    before = deepcopy(user)
    sync_account(user)
    if route == '/troop/pinSpecialOperator':
        response = pin(user, body)
        reason = 'pin_special_operator'
    else:
        response = unlock_node(user, body)
        reason = 'special_operator_unlock'
    if user != before:
        mc._save_module_change(uid, before, user, reason)
    return 200, response


def sync_after_login(uid):
    """登录钩子：与 offlineprogress.unlock_rogue 相同的备份事务模式。"""
    user = mc.get_user_json(uid)
    before = deepcopy(user)
    report = sync_account(user)
    if user != before:
        mc._save_module_change(uid, before, user, 'special_operator_sync')
    return report
