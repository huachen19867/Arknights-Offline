"""Gold-portal battle variety within the existing offline compatibility map.

This does not define portal geometry or an official hidden-zone stage pool.
Use only when constructing a NEW gold map, never to reroll a saved map.
"""
from functools import lru_cache
import hashlib
from pathlib import Path
import re

# These exact DLC level IDs reached battle rewards in the 2026-11-04 local
# session despite having no same-name scene bundle. Do not extrapolate this
# observation to arbitrary variants or a different client installation.
_OBSERVED_DLC_SCENE = {
    '3-3': '2fab75fe0245a52c27f02c35b4a6aaa9fa206e43e2921508ef5ce23c09ea43aa',
    '3-5': '9e944ddd4e5cbda0c30d542bf39986b33bb96f835d39c66879ef935c452d3e51',
    '3-7': '20fc176eb3a6a44d8c1cec4325b7907c43e7e3d2a009798edadd6719f80c9be9',
    '4-3': 'a5fc9116cf1e022cb1aa3a06ab7f186ec44d4460fdfee6dd8fd53bb377c21b0c',
}


@lru_cache(maxsize=256)
def installed_bundle_path(level_id):
    """Resolve a readable installed scene, respecting the hot-update override."""
    if not isinstance(level_id, str):
        return None
    level = level_id.replace('\\', '/').lower()
    if (not level.startswith('obt/roguelike/ro6/')
            or any(part in ('', '.', '..') for part in level.split('/'))):
        return None
    data = Path(__file__).resolve().parents[1] / 'client/Arknights/Arknights_Data'
    relative = Path('scenes') / level / (level.rsplit('/', 1)[-1] + '.ab')
    for root in (data / 'PersistentData/Bundles', data / 'StreamingAssets/AB/Windows'):
        path = root / relative
        if not path.is_file():
            continue
        try:
            with path.open('rb') as stream:
                return path if stream.read(8).startswith(b'UnityFS') else None
        except OSError:
            return None
    return None


def _scene_file_exists(level_id):
    """Distinguish a missing variant from a present but unreadable bundle."""
    level = level_id.replace('\\', '/').lower()
    data = Path(__file__).resolve().parents[1] / 'client/Arknights/Arknights_Data'
    relative = Path('scenes') / level / (level.rsplit('/', 1)[-1] + '.ab')
    return any((root / relative).exists() for root in
               (data / 'PersistentData/Bundles', data / 'StreamingAssets/AB/Windows'))


@lru_cache(maxsize=256)
def _stage_has_scene(level_id):
    if installed_bundle_path(level_id):
        return True
    if not isinstance(level_id, str):
        return False
    match = re.fullmatch(r'obt/roguelike/ro6/dlc1/level_rogue6_(3-3|3-5|3-7|4-3)_dlc1',
                         level_id.replace('\\', '/').lower())
    if not match:
        return False
    # The observed fallback only applies when the variant has no bundle. A
    # corrupt override must not be masked by an intact base scene.
    if _scene_file_exists(level_id):
        return False
    stage = match.group(1)
    path = installed_bundle_path(f'obt/roguelike/ro6/level_rogue6_{stage}')
    if not path:
        return False
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest() == _OBSERVED_DLC_SCENE[stage]
    except OSError:
        return False


def stage_families(detail, host_zone, *, elite=False):
    """Return valid host-floor normal battles, grouping base/DLC1 variants."""
    if type(host_zone) is not int or host_zone not in (1, 2, 3, 4, 5):
        raise ValueError('树洞缺少有效宿主层，未替换其它楼层关卡')
    pattern = re.compile(rf'(ro6_{"e" if elite else "n"}_{host_zone}_[0-9]+)(?:_dlc1)?')
    families = {}
    for stage_id, stage in sorted((detail.get('stages') or {}).items()):
        match = pattern.fullmatch(stage_id)
        if (not match or not isinstance(stage, dict)
                or stage.get('id') != stage_id
                or stage.get('isBoss') != 0 or stage.get('isElite') != int(elite)
                or stage.get('difficulty') != ('FOUR_STAR' if elite else 'NORMAL')
                or not _stage_has_scene(stage.get('levelId'))):
            continue
        families.setdefault(match[1], []).append(stage_id)
    return families


def draw_stages(detail, host_zone, count, rng, *, elite=False):
    """Shuffle real battle families each round; choose a real variant per slot.

    The original map chose one stage outside the node loop, guaranteeing that
    every fight was identical. Uniform family shuffles remove that forced
    repetition without inventing stages or importing ordinary-floor topology.
    The shuffle policy is offline compatibility, not a captured server rule.
    """
    if type(count) is not int or count < 0:
        raise ValueError('金雾作战节点数量无效')
    if count == 0:
        return []
    families = stage_families(detail, host_zone, elite=elite)
    if not families:
        raise ValueError('误入奇境缺少当前层真实普通作战，未替换主题关卡')
    result = []
    while len(result) < count:
        order = sorted(families)
        rng.shuffle(order)
        for family in order[:count - len(result)]:
            result.append(rng.choice(families[family]))
    return result
