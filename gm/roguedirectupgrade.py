"""Guaranteed first-recruit upgrades for the four Black-flow tactic squads.

PRTS's pinned topic explains when their shared, two-profession use is spent.
Random direct_upgrade/count policies remain separate from this proven rule.
The counter is private per relic/buff: Relic.used would disable cost discounts.
"""

import hashlib

SQUADS = frozenset(f'rogue_6_band_{i}' for i in range(8, 12))
PHANTOM_SQUADS = frozenset(f'rogue_1_band_{i}' for i in range(5, 9))
_LIMITED_THEMES = frozenset(('rogue_4', 'rogue_5', 'rogue_6'))
_PROB_THEMES = frozenset(('rogue_2', 'rogue_3', 'rogue_4', 'rogue_5'))


def _phantom_direct_upgrade(current, detail, candidate):
    """Phantom's four tactic squads grant unlimited E2 promotion on recruit
    for their two matching professions via dynamic_update(recruit_upgrade_<prof>=1).
    """
    if (current['game']['theme'] != 'rogue_1' or candidate.get('isUpgrade')
            or candidate.get('type') != 'NORMAL'):
        return False
    prof = (candidate.get('profession') or '').lower()
    if not prof:
        return False
    target_key = f'recruit_upgrade_{prof}'
    for owned in (current['inventory'].get('relic') or {}).values():
        if owned.get('used'):
            continue
        definition = (detail.get('relics') or {}).get(owned.get('id')) or {}
        for buff in definition.get('buffs') or []:
            if buff.get('key') != 'dynamic_update':
                continue
            board = {row['key']: row for row in buff.get('blackboard') or []}
            if (board.get('key', {}).get('valueStr') == target_key
                    and (board.get('value', {}).get('value') or 0) >= 1):
                return True
    return False


def _matches_rarity(board, candidate_rarity):
    entry = board.get('rarity') or {}
    val_str = entry.get('valueStr')
    if isinstance(val_str, str) and val_str:
        return candidate_rarity in val_str.split(',')
    val = entry.get('value')
    if isinstance(val, (int, float)) and val > 0:
        return candidate_rarity == f'TIER_{int(val)}'
    return False


def _classic_direct_upgrade(current, detail, candidate):
    """Support direct_upgrade on rogue_2-5 tactic & high-spec squads.

    Rules with pr >= 1.0 (e.g. rogue_4_band_12, rogue_5_band_13/14) are
    deterministic; rules with 0 < pr < 1 (e.g. rogue_2/3 tactic squads) use a
    stable hash keyed by run start, issued ticket count and charId so preview
    and commit remain consistent on retries.
    """
    theme = current['game']['theme']
    if (theme not in _PROB_THEMES or candidate.get('isUpgrade')
            or candidate.get('type') != 'NORMAL'):
        return False
    cand_rarity = candidate.get('rarity')
    cand_prof = candidate.get('profession')
    best_pr = 0.0
    for owned in (current['inventory'].get('relic') or {}).values():
        if owned.get('used') or '_band_' not in (owned.get('id') or ''):
            continue
        definition = (detail.get('relics') or {}).get(owned['id']) or {}
        for buff in definition.get('buffs') or []:
            if buff.get('key') != 'direct_upgrade':
                continue
            board = {row['key']: row for row in buff.get('blackboard') or []}
            profs = (board.get('profession', {}).get('valueStr') or '').split(',')
            if cand_prof not in profs or not _matches_rarity(board, cand_rarity):
                continue
            pr = float(board.get('pr', {}).get('value') or 0.0)
            if pr > best_pr:
                best_pr = pr
    if best_pr <= 0.0:
        return False
    if best_pr >= 1.0:
        return True
    seed = f"{current['game'].get('start', 0)}:{len(current['inventory'].get('recruit') or {})}:{candidate.get('charId', '')}"
    roll = int(hashlib.sha256(seed.encode()).hexdigest()[:8], 16) / 0x100000000
    return roll < best_pr


def _matching_rules(current, detail, private, candidate):
    theme = current['game']['theme']
    if (theme not in _LIMITED_THEMES or candidate.get('isUpgrade')
            or candidate.get('type') != 'NORMAL'):
        return
    uses = private.get('directUpgradeUses') or {}
    for index, owned in (current['inventory'].get('relic') or {}).items():
        relic_id = owned.get('id') or ''
        if owned.get('used'):
            continue
        if theme == 'rogue_6' and relic_id not in SQUADS:
            continue
        if theme != 'rogue_6' and '_band_' not in relic_id:
            continue
        definition = (detail.get('relics') or {}).get(relic_id) or {}
        for buff_index, buff in enumerate(definition.get('buffs') or []):
            if buff.get('key') != 'limited_direct_upgrade':
                continue
            board = {row['key']: row for row in buff.get('blackboard') or []}
            if (board.get('count', {}).get('value') != 99999
                    or board.get('pr', {}).get('value') != 1
                    or board.get('limit', {}).get('value') != 1):
                if theme == 'rogue_6':
                    raise ValueError('分队直升配置发生变化，未消耗招募券')
                continue
            rarities = (board.get('rarity', {}).get('valueStr') or '').split(',')
            professions = (board.get('profession', {}).get('valueStr') or '').split(',')
            key = f'{index}:{relic_id}:{buff_index}'
            if (not uses.get(key) and candidate.get('rarity') in rarities
                    and candidate.get('profession') in professions):
                yield key


def preview(current, detail, private, candidate):
    """Read only; a not-yet-E2 owned operator cannot preview E2 training."""
    if candidate.get('upgradeLimited'):
        return False
    if _phantom_direct_upgrade(current, detail, candidate):
        return True
    if _classic_direct_upgrade(current, detail, candidate):
        return True
    return next(_matching_rules(current, detail, private, candidate), None) is not None


def consume(current, detail, private, candidate):
    """Spend only after an actual matching ordinary new hire is committed.

    Both professions share this buff's counter. Closing a voucher, promotion,
    FREE/assist hire and nonmatching hires do not spend it. Relic.used stays
    untouched, so the squad's permanent hope discounts remain active.
    """
    keys = list(_matching_rules(current, detail, private, candidate))
    if keys:
        uses = private.setdefault('directUpgradeUses', {})
        for key in keys:
            uses[key] = 1
    return keys
