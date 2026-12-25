"""Unlock handbook entries from enemies recorded in accepted battle settlements.

The client handbook uses ``dexNav.enemy.enemies`` as a dictionary of unlocked
enemy IDs. Positive encounter, defeat or exit counters in an accepted,
decrypted settlement establish presence; unknown and hidden rows are ignored.
No stage-completion or account-wide unlocks are inferred.
"""
from __future__ import annotations

from copy import deepcopy
from functools import lru_cache

ENCOUNTER_COUNTER_TYPE = 3
PRESENCE_COUNTERS = frozenset((0, 1, 2, 3, 4))
PRESENCE_COUNTER_NAMES = frozenset(('HP_ZERO', 'FALLDOWN', 'REACH_EXIT',
                                    'ENCOUNTER', 'DEADLIKE_REACH_EXIT'))


@lru_cache(maxsize=1)
def valid_enemy_ids() -> frozenset[str]:
    from . import mailcore as mc

    rows = (mc._load_json('enemy_handbook_table.json').get('enemyData') or {})
    return frozenset(
        enemy_id for enemy_id, row in rows.items()
        if isinstance(enemy_id, str) and enemy_id.startswith('enemy_')
        and isinstance(row, dict) and row.get('hideInHandbook') is not True)


def encountered_enemy_ids(decoded: object, known_ids=None) -> set[str]:
    """Extract positively observed enemies from a decrypted battle payload."""
    if known_ids is None:
        known_ids = valid_enemy_ids()
    if not isinstance(decoded, dict):
        return set()
    stats = ((decoded.get('battleData') or {}).get('stats') or {})
    if not isinstance(stats, dict):
        return set()
    rows = stats.get('enemyStats')
    if not isinstance(rows, list):
        return set()
    result = set()
    for row in rows:
        if not isinstance(row, dict) or type(row.get('Value')) is not int or row['Value'] <= 0:
            continue
        key = row.get('Key')
        if not isinstance(key, dict):
            continue
        reason = key.get('counterType')
        if not ((type(reason) is int and reason in PRESENCE_COUNTERS)
                or (type(reason) is str and reason in PRESENCE_COUNTER_NAMES)):
            continue
        enemy_id = key.get('enemyId')
        if isinstance(enemy_id, str) and enemy_id in known_ids:
            result.add(enemy_id)
    return result


def merge_encounters(user: dict, decoded: object, known_ids=None) -> dict[str, int]:
    """Merge newly encountered entries into an account snapshot in place."""
    found = encountered_enemy_ids(decoded, known_ids)
    if not found or not isinstance(user, dict):
        return {}
    dex_nav = user.get('dexNav')
    if dex_nav is None:
        dex_nav = {}
        user['dexNav'] = dex_nav
    if not isinstance(dex_nav, dict):
        return {}
    enemy = dex_nav.get('enemy')
    if enemy is None:
        enemy = {}
        dex_nav['enemy'] = enemy
    if not isinstance(enemy, dict):
        return {}
    enemies = enemy.get('enemies')
    if enemies is None:
        enemies = {}
        enemy['enemies'] = enemies
    if not isinstance(enemies, dict):
        return {}

    changed = {}
    for enemy_id in sorted(found):
        current = enemies.get(enemy_id)
        if type(current) is int and current > 0:
            continue
        if enemy_id in enemies and current != 0:
            continue
        enemies[enemy_id] = 1
        changed[enemy_id] = 1
    return changed


def only_unlocks_enemies(before: dict, after: dict) -> bool:
    """Guard rogue saves: permit only additions/0-to-1 changes in enemy dex."""
    if not isinstance(before, dict) or not isinstance(after, dict):
        return False
    ignored = {'rlv2', '_rogueOffline', 'dexNav'}
    if ({k: v for k, v in before.items() if k not in ignored} !=
            {k: v for k, v in after.items() if k not in ignored}):
        return False

    old_dex = before.get('dexNav') or {}
    new_dex = after.get('dexNav') or {}
    if not isinstance(old_dex, dict) or not isinstance(new_dex, dict):
        return False
    old_enemy = old_dex.get('enemy') or {}
    new_enemy = new_dex.get('enemy') or {}
    if not isinstance(old_enemy, dict) or not isinstance(new_enemy, dict):
        return False
    old_rest, new_rest = deepcopy(old_dex), deepcopy(new_dex)
    old_rest_enemy, new_rest_enemy = old_rest.get('enemy'), new_rest.get('enemy')
    if isinstance(old_rest_enemy, dict):
        old_rest_enemy.pop('enemies', None)
        if not old_rest_enemy:
            old_rest.pop('enemy', None)
    if isinstance(new_rest_enemy, dict):
        new_rest_enemy.pop('enemies', None)
        if not new_rest_enemy:
            new_rest.pop('enemy', None)
    if old_rest != new_rest:
        return False

    old_rows = old_enemy.get('enemies') or {}
    new_rows = new_enemy.get('enemies') or {}
    if not isinstance(old_rows, dict) or not isinstance(new_rows, dict):
        return False
    if any(enemy_id not in new_rows for enemy_id in old_rows):
        return False
    known = valid_enemy_ids()
    for enemy_id, value in new_rows.items():
        previous = old_rows.get(enemy_id, None)
        if enemy_id in old_rows and value == previous:
            continue
        if (enemy_id not in known or value != 1
                or (enemy_id in old_rows and previous != 0)):
            return False
    return True


def commit_quest_settlement(uid: int, prepared, response: dict) -> dict:
    """Persist normal-battle encounter unlocks after the upstream accepts it.

    ``prepared`` is the existing shim battle context tuple: (start context,
    decrypted payload, raw context). A stale account snapshot is retried once;
    failures never replace the already-authoritative battle response.
    """
    if not isinstance(prepared, tuple) or len(prepared) < 2:
        return {}
    if not isinstance(response, dict) or response.get('result') != 0:
        return {}
    decoded = prepared[1]
    if not encountered_enemy_ids(decoded):
        return {}

    from . import mailcore as mc
    for attempt in range(2):
        before = mc.get_user_json(uid)
        after = deepcopy(before)
        delta = merge_encounters(after, decoded)
        if not delta:
            return {}
        try:
            backup = mc._save_module_change(uid, before, after, 'enemy_handbook')
        except RuntimeError:
            if attempt == 0:
                continue
            return {'conflict': True}
        if not backup:
            return {}
        modified = response.setdefault('playerDataDelta', {}).setdefault('modified', {})
        enemies = (modified.setdefault('dexNav', {}).setdefault('enemy', {})
                   .setdefault('enemies', {}))
        enemies.update(delta)
        return {'backup': backup, 'unlocked': len(delta)}
    return {'conflict': True}
