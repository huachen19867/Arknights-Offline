"""Backed-up account operations for the requested offline progression defaults."""
import json
import os
import time
from functools import lru_cache
from . import mailcore as mc
from . import progression, rogueprogress


def table(name):
    if name == 'roguelike_topic_table':
        return mc.load_roguelike_topic()
    with open(os.path.join(mc.EXCEL_DIR, name + '.json'), encoding='utf-8') as stream:
        return json.load(stream)


def clear_mainline(uid):
    before = mc.get_user_json(uid)
    after, report = progression.mark_mainline_cleared(
        before, table('stage_table'), table('zone_table'), table('chapter_table'),
        story_table=table('story_table'))
    report['backup'] = mc._save_module_change(uid, before, after, 'mainline_clear')
    return {'uid': uid, **report}


@lru_cache(maxsize=1)
def _has_star_event():
    definitions = table('activity_table').get('activity', {}).get('TYPE_ACT9D0', {})
    return 'act56side' in definitions


def unlock_rogue(uid):
    before = mc.get_user_json(uid)
    after, report = rogueprogress.unlock_defaults(
        before, table('roguelike_topic_table'), max_grade=18, now_ts=int(time.time()))
    if _has_star_event():
        after.setdefault('activity', {}).setdefault('TYPE_ACT9D0', {}).setdefault('act56side', {})
        if isinstance(after.get('charRotation'), dict):
            after['charRotation'].setdefault('presetRandom', False)
    crisis_v2 = after.get('crisisV2')
    if isinstance(crisis_v2, dict) and crisis_v2.get('current'):
        seasons_meta = (table('crisis_v2_table') or {}).get('seasonInfoDataMap') or {}
        end_ts = (seasons_meta.get(crisis_v2['current']) or {}).get('endTs')
        if not isinstance(end_ts, int) or end_ts <= int(time.time()):
            crisis_v2['current'] = ''
            report['expiredCrisisV2Cleared'] = True
    from .roguebattle import repair_grid_indices
    report['gridRepairs'] = repair_grid_indices(after.get('rlv2', {}).get('current'))
    current = after.get('rlv2', {}).get('current') or {}
    private = after.get('_rogueOffline') or {}
    from .roguewire import repair_defaults
    report['rogueContractRepairs'] = repair_defaults(current)
    from .rogueengine import normalize_recruitment_costs
    report['recruitmentCostRepairs'] = normalize_recruitment_costs(current, private=private)
    if (current.get('game') or {}).get('theme') in ('rogue_5', 'rogue_6'):
        from .roguestash import repair as repair_stash
        report['stashRepair'] = repair_stash(current)
    if (current.get('game') or {}).get('theme') == 'rogue_5':
        from .roguecopper import repair_draw_hit_reason
        report['drawCopperHitReasonRepair'] = repair_draw_hit_reason(current, private)
    if (current.get('game') or {}).get('theme') == 'rogue_6':
        from .rogue6events import repair_hopeful_soil_preview
        report['redMossPreviewRepair'] = repair_hopeful_soil_preview(current)
        from .rogueportal import repair_saved_zone
        report['portalZoneRepair'] = repair_saved_zone(current, private)
        from .roguevehicles import normalize_inventory
        from .rogueexploration import restore_visibility
        report['visibilityRepairs'] = restore_visibility(current)
        private = after.setdefault('_rogueOffline', {})
        from .rogue6exit import repair_paid_prayer_result
        report['prayerResultRepair'] = repair_paid_prayer_result(
            current, table('roguelike_topic_table')['details']['rogue_6'])
        report['exhaustedScrapsRemoved'] = len(normalize_inventory(
            current, table('roguelike_topic_table')['modules']['rogue_6'], private))
    if (private.get('runFailed') and (current.get('game') or {}).get('theme')
            and not (current.get('player') or {}).get('pending')
            and not private.get('endingResult')):
        from .rogueending import prepare
        prepare(current, private, now=int(time.time()), success=False)
        report['failedRunRecovery'] = True
    from .rogueengine import recover_pending_settle
    if recover_pending_settle(after, table('roguelike_topic_table'), now=int(time.time())):
        report['pendingSettleRecovered'] = True
        current = after.get('rlv2', {}).get('current') or {}
        private = after.setdefault('_rogueOffline', {})
    report['backup'] = mc._save_module_change(uid, before, after, 'offline_defaults')
    return {'uid': uid, **report}
