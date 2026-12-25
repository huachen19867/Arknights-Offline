"""Preview or apply the gold item notice to the offline JSON tables only."""
import argparse
import json
import os
import re
import tempfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXCEL = ROOT / "server/LocalArknights/LocalArknights_rootlocation/data/excel"
NOTICE = "项目为开源个人项目，请勿商用。如果你在某些渠道购买到了这个内容，请直接压力商家。联系方式：huachen_baidai"


def patch(raw, legacy=False):
    text = raw.decode("utf-8")
    table = json.loads(text)
    if legacy:
        entries = {"gold": table["itemTable"]["items"]["gold"]}
    else:
        entries = {}
        for name, theme in table["details"].items():
            key = theme["gameConst"]["goldItemId"]
            if key != name + "_gold":
                raise ValueError(f"Unexpected gold ID in {name}")
            entries[key] = theme["items"][key]
        if not entries:
            raise ValueError("Missing themes")
    for key, item in entries.items():
        if (item["id"], item["name"], item["type"]) != (key, "源石锭", "GOLD"):
            raise ValueError(f"Unexpected definition for {key}")
        if item.get("description") == NOTICE and item.get("usage") == NOTICE:
            continue
        if item.get("description") is not None or item.get("usage") != "源石锭":
            raise ValueError(f"Existing custom text in {key}, refusing to overwrite")
        # Keep the original whitespace, line endings and unrelated text intact.
        pattern = (r'("id"\s*:\s*"' + re.escape(key) +
                   r'"\s*,\s*"name"\s*:\s*"源石锭"\s*,\s*"description"\s*:\s*)'
                   r'null(\s*,\s*"usage"\s*:\s*)"源石锭"')
        value = json.dumps(NOTICE, ensure_ascii=False)
        text, count = re.subn(pattern, lambda m: m[1] + value + m[2] + value, text)
        if count != 1:
            raise ValueError(f"Expected a single matching record for {key}")
        item.update(description=NOTICE, usage=NOTICE)
    if json.loads(text) != table:
        raise ValueError("Unrelated changes detected")
    return text.encode("utf-8"), len(entries)


def replace(path, raw):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        out.write(raw)
    os.replace(out.name, path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--excel", type=Path, default=EXCEL)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    changes = {}
    for name in ("roguelike_topic_table.json", "roguelike_table.json"):
        path = args.excel / name
        legacy = name == "roguelike_table.json"
        if legacy and not path.exists():
            continue
        before = path.read_bytes()
        after, count = patch(before, legacy)
        print(name, count, "pending" if after != before else "verified")
        if after != before:
            changes[path] = (before, after)
    if not args.apply or not changes:
        return
    backup = ROOT / "server/backups" / datetime.now().strftime("gold-%Y%m%d-%H%M%S-%f")
    backup.mkdir(parents=True)
    for path, (before, _) in changes.items():
        (backup / path.name).write_bytes(before)
    print("Backup", backup)
    written = []
    try:
        for path, (before, after) in changes.items():
            if path.read_bytes() != before:
                raise RuntimeError(f"{path.name} changed during update")
            replace(path, after)
            written.append(path)
            if path.read_bytes() != after:
                raise RuntimeError(f"Read-back failed for {path.name}")
    except Exception:
        for path in written:
            replace(path, changes[path][0])
        raise


if __name__ == "__main__":
    main()
