"""Read-only lookup of installed Windows scene bundles. No client execution."""
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import re

DEFAULT = Path(__file__).resolve().parents[1] / "client/Arknights"
ROOTS = ("PersistentData/Bundles", "StreamingAssets/AB/Windows")
# Digest of sorted V080 main-scene names, unpacked lengths and manifest checksums.
REFERENCE = "d16d3be83774d184f494022b2a89f0d47d12d24059d87d6fe7aa9ff02f2dc17c"


def configured():
    return Path(os.environ.get("ARK_CLIENT_DIR") or DEFAULT)


def local_file(base, relative):
    if not base.is_absolute() or str(base).startswith("\\\\"):
        raise ValueError("需要本机绝对路径")
    path = base / "Arknights_Data" / relative
    if not path.resolve().is_relative_to(base.resolve() / "Arknights_Data"):
        raise ValueError("资源路径超出游戏目录")
    return path


@lru_cache(maxsize=4)
def scene_index(base):
    for sub in ROOTS:
        path = local_file(base, Path(sub) / "hot_update_list.json")
        if not path.exists():
            continue
        if path.stat().st_size > 32 * 1024 * 1024:
            raise ValueError("清单过大")
        raw = json.loads(path.read_bytes())
        if not isinstance(raw, dict) or raw.get("manifestVersion") != "V080":
            raise ValueError("资源清单与 V080 不匹配")
        entries = raw.get("abInfos")
        if not isinstance(entries, list):
            raise ValueError("缺少场景索引")
        scenes = {}
        for item in entries:
            name = item.get("name") if isinstance(item, dict) else None
            if isinstance(name, str) and re.fullmatch(
                    r"scenes/obt/roguelike/ro6/(?:[a-z0-9_-]+/)*([a-z0-9_-]+)/\1\.ab", name):
                scenes[name] = [item.get("abSize"), item.get("md5")]
        if hashlib.sha256(json.dumps(scenes, sort_keys=True).encode()).hexdigest() != REFERENCE:
            raise ValueError("黑流主场景清单与本项目基线不一致")
        return scenes
    raise ValueError("找不到游戏资源清单")


def scene_path(base, name, *, exists_only=False):
    try:
        if not exists_only and (os.getenv("ARK_CLIENT_DIR") or base != DEFAULT):
            entry = scene_index(base).get(name)
            if not entry:
                return None
            expected = entry[0]
        else:
            expected = None
        for sub in ROOTS:
            path = local_file(base, Path(sub) / name)
            if not path.exists():
                continue
            if exists_only:
                return path
            if not path.is_file() or (expected and path.stat().st_size != expected):
                return None
            with path.open("rb") as stream:
                return path if stream.read(8).startswith(b"UnityFS") else None
    except (OSError, ValueError, RuntimeError):
        return None


def inspect_install(base):
    if base is None:
        return False, "未找到 PC 客户端"
    try:
        entries = scene_index(base)
        found = sum(scene_path(base, key) is not None for key in entries)
        return bool(found), f"V080 黑流主场景可读取 {found}/{len(entries)}"
    except (OSError, ValueError, RuntimeError):
        return False, "安装目录可见，但资源清单不可读或与 V080 黑流场景不匹配"
