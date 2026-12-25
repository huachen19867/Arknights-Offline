"""Table scenes for tree-sea safe exits, AP conversion and retained tickets."""
from copy import deepcopy
import random

_PRAYER_CHOICE = 'choice_ro6_final1_8'
_PRAYER_FOLLOWUP_CHOICE = 'choice_ro6_final1_10'
_PRAYER_RELIC = 'rogue_6_relic_final_7'
_PRAYER_RESULT = 'scene_ro6_final1_4'
_PRAYER_UNLOCK = 'sunPrayerEndingUnlocked'
_PRAYER_UNLOCK_SOURCE = 'sunPrayerEndingUnlockSource'
_PRAYER_UNLOCK_SOURCES = {'postDlc1SuccessfulSettlement', 'outerCollection',
                          'successfulSettlementOnSupportedTable'}
_ENTRY_SCENES = {'scene_ro6_final1_enter', 'scene_ro6_final1_1'}
SCENES = {f'scene_ro6_final1_{suffix}' for suffix in ('enter', '1', '2', '3', '4', '6')}


def _supports_prayer(detail):
    return (_PRAYER_CHOICE in (detail.get('choices') or {})
            and _PRAYER_RELIC in (detail.get('relics') or {})
            and _PRAYER_RESULT in (detail.get('choiceScenes') or {})
            and 'rogue_6_gold' in (detail.get('items') or {}))


def _valid_dlc1_ending(brief, detail):
    return (type(brief.get('success')) is int and brief['success'] == 1
            and brief.get('theme') == 'rogue_6' and brief.get('mode') == 'NORMAL'
            and brief.get('ending') in (detail.get('endings') or {})
            and _supports_prayer(detail))


def initialize_prayer_unlock(user, detail, private, *, previous_private=None):
    """Recover a real successful ending on supported data, or collection proof.

    Older runs predate the dedicated prayer marker. Their last settlement, or
    the strictly validated success source retained for source exploration, is
    still evidence of a completed ending. A collection-only source-exploration
    unlock is insufficient: it does not establish a successful settlement.
    """
    previous = (previous_private if isinstance(previous_private, dict)
                else user.get('_rogueOffline') or {})
    outer = (((user.get('rlv2') or {}).get('outer') or {}).get('rogue_6') or {})
    record = (((outer.get('collect') or {}).get('relic') or {}).get(_PRAYER_RELIC) or {})
    state = record.get('state') if isinstance(record, dict) else None
    source = 'outerCollection' if type(state) is int and state in (1, 2) else None
    old_source = previous.get(_PRAYER_UNLOCK_SOURCE)
    if (source is None and previous.get(_PRAYER_UNLOCK) is True
            and old_source in _PRAYER_UNLOCK_SOURCES):
        source = old_source
    brief = (((previous.get('lastSettlement') or {}).get('game') or {}).get('brief')
             or {})
    if source is None and _valid_dlc1_ending(brief, detail):
        source = 'successfulSettlementOnSupportedTable'
    if (source is None and _supports_prayer(detail)
            and previous.get('expeditionEndingUnlocked') is True
            and previous.get('expeditionEndingUnlockSource') == 'successfulSettlement'):
        source = 'successfulSettlementOnSupportedTable'
    private[_PRAYER_UNLOCK] = bool(_supports_prayer(detail) and source)
    if private[_PRAYER_UNLOCK]:
        private[_PRAYER_UNLOCK_SOURCE] = source
    else:
        private.pop(_PRAYER_UNLOCK_SOURCE, None)
    return private[_PRAYER_UNLOCK]


def sync_prayer_unlock(user, detail, private):
    """Repair older active runs and an already-open exit menu on normal reads.

    No choice is executed here. Floors, funds and unique relic ownership still
    gate the displayed option and are checked again by ``select``.
    """
    current = ((user.get('rlv2') or {}).get('current') or {})
    if (current.get('game') or {}).get('theme') != 'rogue_6':
        return False
    before = (private.get(_PRAYER_UNLOCK), private.get(_PRAYER_UNLOCK_SOURCE))
    initialize_prayer_unlock(user, detail, private, previous_private=private)
    changed = before != (private.get(_PRAYER_UNLOCK), private.get(_PRAYER_UNLOCK_SOURCE))
    if handles(current):
        scene = current['player']['pending'][0]['content']['scene']
        if scene.get('id') in _ENTRY_SCENES:
            refreshed = _entry(current, detail, scene['id'], private)['content']['scene']
            for key in ('choices', 'choiceAdditional'):
                changed = changed or scene.get(key) != refreshed[key]
                scene[key] = refreshed[key]
        changed = repair_paid_prayer_result(current, detail) or changed
    return changed


def preserve_prayer_unlock(source, target):
    if (isinstance(source, dict) and source.get(_PRAYER_UNLOCK) is True
            and source.get(_PRAYER_UNLOCK_SOURCE) in _PRAYER_UNLOCK_SOURCES):
        target[_PRAYER_UNLOCK] = True
        target[_PRAYER_UNLOCK_SOURCE] = source[_PRAYER_UNLOCK_SOURCE]


def record_dlc1_success(target, detail, brief):
    """A successful run on a table containing the DLC1 event unlocks it next run."""
    if _valid_dlc1_ending(brief, detail):
        target[_PRAYER_UNLOCK] = True
        target[_PRAYER_UNLOCK_SOURCE] = 'postDlc1SuccessfulSettlement'
        return True
    return False


def _prayer_available(current, detail, private):
    if (not _supports_prayer(detail)
            or not isinstance(private, dict)
            or private.get(_PRAYER_UNLOCK) is not True
            or private.get(_PRAYER_UNLOCK_SOURCE) not in _PRAYER_UNLOCK_SOURCES
            or current['player']['cursor'].get('zone') not in (1, 2)):
        return False
    return not any(r.get('id') == _PRAYER_RELIC
                   for r in current['inventory']['relic'].values())


def handles(current):
    queue = current['player']['pending']
    return (current['game']['theme'] == 'rogue_6' and bool(queue)
            and queue[0]['type'] == 'SCENE'
            and queue[0]['content']['scene']['id'] in SCENES)


def _pending(current, detail, scene_id, choices, additional=None):
    if scene_id not in detail['choiceScenes'] or any(c not in detail['choices'] for c in choices):
        raise ValueError('险路尽头缺少真实场景或选项')
    choice_additional = {c: {'rewards': [], 'costs': []} for c in choices}
    if additional:
        choice_additional.update(additional)
    return {'type': 'SCENE', 'content': {'scene': {
        'id': scene_id, 'choices': choices,
        'choiceAdditional': choice_additional},
        'popReport': False, 'done': False}}


def _entry(current, detail, scene_id, private):
    # Current PRTS: N16+ removes the processed-item exit gift. Source and pool
    # weighting boundary are documented; all ordinary vehicles are operational.
    depart = 'choice_ro6_final1_6' if current['game'].get('modeGrade', 0) >= 16 else 'choice_ro6_final1_1'
    choices = {depart: True,
        'choice_ro6_final1_2': bool(current['inventory'].get('stashedRecruit')),
        'choice_ro6_final1_4': True}
    additional = None
    if _prayer_available(current, detail, private):
        prayer_choice = (_PRAYER_FOLLOWUP_CHOICE if scene_id == 'scene_ro6_final1_1'
                         and _PRAYER_FOLLOWUP_CHOICE in detail.get('choices', {})
                         and 'scene_ro6_final1_6' in detail.get('choiceScenes', {})
                         else _PRAYER_CHOICE)
        gold = current['player']['property'].get('gold')
        choices[prayer_choice] = type(gold) is int and gold >= 10
        gold_type = (detail.get('items') or {}).get('rogue_6_gold', {}).get('type')
        if gold_type is None:
            raise ValueError('险路尽头缺少源石锭类型，未开放结局藏品选项')
        additional = {prayer_choice: {
            'rewards': [{'id': _PRAYER_RELIC, 'type': 'ITEM'}],
            'costs': [{'id': 'rogue_6_gold', 'instId': '', 'type': gold_type}]}}
    return _pending(current, detail, scene_id, choices, additional)


def open_exit(current, detail, private=None):
    current['player']['pending'] = [_entry(current, detail, 'scene_ro6_final1_enter', private)]
    current['player']['state'] = 'PENDING'


def _has_prayer(current):
    return any(row.get('id') == _PRAYER_RELIC
               for row in current.get('inventory', {}).get('relic', {}).values())


def repair_paid_prayer_result(current, detail):
    """Only add the missing exit control to an already-paid legacy result.

    Do not execute a choice, change floors, or grant/refund any resources.
    """
    if not handles(current) or current['player']['cursor'].get('zone') not in (1, 2):
        return False
    scene = current['player']['pending'][0]['content']['scene']
    if scene.get('id') not in (_PRAYER_RESULT, 'scene_ro6_final1_6') or scene.get('choices') != {} or not _has_prayer(current):
        return False
    scene.update(choices={'choice_leave': True},
                 choiceAdditional={'choice_leave': {'rewards': [], 'costs': []}})
    return True


def finish_prayer_result(current, detail, private):
    """Both result-page exit paths return to the usable, already-paid menu."""
    if not handles(current):
        return False
    scene = current['player']['pending'][0]['content']['scene']
    if scene.get('id') not in (_PRAYER_RESULT, 'scene_ro6_final1_6'):
        return False
    if not _has_prayer(current):
        raise ValueError('谒日之祈结果页缺少已获得藏品，未跳过事件')
    current['player']['pending'][0] = _entry(current, detail, 'scene_ro6_final1_1', private)
    current['player']['state'] = 'PENDING'
    return True


def select(current, detail, config, choice_id, *, now, rng=None, private=None):
    """Return advance/back/None; the caller owns actual layer progression."""
    if not handles(current):
        raise ValueError('当前不是险路尽头')
    queue = current['player']['pending']
    scene = queue[0]['content']['scene']
    if scene['choices'].get(choice_id) is not True:
        raise ValueError('险路尽头选项不可用或已处理')
    if choice_id in (_PRAYER_CHOICE, _PRAYER_FOLLOWUP_CHOICE):
        # Taking retained tickets returns to final1_1, which _entry exposes as
        # the same exit menu. Its displayed prayer must remain actionable.
        if scene['id'] not in _ENTRY_SCENES or not _prayer_available(current, detail, private):
            raise ValueError('谒日之祈尚未解锁或当前楼层不可获得，未扣除源石锭')
        if type(current['player']['property'].get('gold')) is not int or current['player']['property']['gold'] < 10:
            raise ValueError('源石锭不足，未扣除费用')
        staged = deepcopy(current)
        staged['player']['property']['gold'] -= 10
        from .rogueengine import add_relic
        add_relic(staged, detail, _PRAYER_RELIC, now, module_config=config, rng=rng)
        for target, replacement in ((current['player']['property'], staged['player']['property']),
                                    (current['inventory'], staged['inventory']),
                                    (current['module'], staged['module'])):
            target.clear()
            target.update(replacement)
        result_scene = detail['choices'][choice_id]['nextSceneId']
        queue[0] = _pending(current, detail, result_scene, {'choice_leave': True})
    elif choice_id == 'choice_leave' and scene['id'] in (_PRAYER_RESULT, 'scene_ro6_final1_6'):
        finish_prayer_result(current, detail, private)
    elif choice_id == 'choice_ro6_final1_4':
        queue[0] = _pending(current, detail, 'scene_ro6_final1_2', {'choice_leave': True})
    elif choice_id == 'choice_leave' and scene['id'] == 'scene_ro6_final1_2':
        queue.pop(0)
        current['player']['state'] = 'WAIT_MOVE'
        return 'back'
    elif choice_id == 'choice_ro6_final1_2':
        from .roguestash import open_stash
        queue[0] = _entry(current, detail, 'scene_ro6_final1_1', private)
        open_stash(current)
    elif choice_id in ('choice_ro6_final1_1', 'choice_ro6_final1_6'):
        staged = deepcopy(current)
        if choice_id.endswith('_1'):
            from .rogue6nodes import grant_scrap
            pool = sorted(config['scrap']['moveScrapData'])
            grant_scrap(staged, detail, config, (rng or random).choice(pool), now=now)
        grid = staged['module']['gridZone']
        staged['player']['property']['population']['max'] += grid['stepRemain']
        grid.update(stepRemain=0, needConfirmStepZero=False)
        for target, source in ((current['module'], staged['module']),
                               (current['player']['property'], staged['player']['property'])):
            target.clear()
            target.update(source)
        queue[0] = _pending(current, detail, 'scene_ro6_final1_3', {'choice_ro6_final1_3': True})
    elif choice_id == 'choice_ro6_final1_3':
        queue.pop(0)
        return 'advance'
    else:
        raise ValueError('尚未支持该险路尽头分支')
    return None
