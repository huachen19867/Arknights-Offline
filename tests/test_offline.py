"""Self-contained examples. No accounts, assets, database or network."""
import json
import random
import unittest

from gm import rogue6maps, roguevisitorrewards, roguewire
from tools.gold_notice import NOTICE, patch


class OfflineTest(unittest.TestCase):
    def test_gold_notice_keeps_name_and_ignores_unrelated_text(self):
        data = {"details": {}, "other": "源石锭"}
        for number in range(1, 7):
            theme = f"rogue_{number}"
            key = theme + "_gold"
            item = dict(id=key, name="源石锭", description=None, usage="源石锭", type="GOLD")
            data["details"][theme] = {"gameConst": {"goldItemId": key}, "items": {key: item}}
        raw = json.dumps(data, ensure_ascii=False, indent=2).encode()
        out, count = patch(raw)
        self.assertEqual(count, 6)
        self.assertEqual(patch(out), (out, 6))
        self.assertEqual(json.loads(out)["other"], "源石锭")
        for theme, block in json.loads(out)["details"].items():
            item = block["items"][theme + "_gold"]
            self.assertEqual((item["name"], item["description"], item["usage"]), ("源石锭", NOTICE, NOTICE))
        with self.assertRaises(ValueError):
            patch(raw.replace(b"null", b'"custom"', 1))

    def test_chorus_exit_and_defeat_never_double_count(self):
        enemy = "enemy_2093_skzams"
        def count(*events):
            stats = {"enemyStats": [{"Key": {"enemyId": enemy, "counterType": k}, "Value": 1}
                                    for k in events]}
            return roguevisitorrewards.visitor_kills({}, stats, include_chorus=True)
        self.assertEqual(count("ENCOUNTER"), {})
        self.assertEqual(count("HP_ZERO"), {enemy: 1})
        self.assertEqual(count("REACH_EXIT", "DEADLIKE_REACH_EXIT"), {enemy: 1})

    def test_maps_are_deterministic_and_independent(self):
        for floor in range(1, 6):
            key, shape = rogue6maps.choose(floor, random.Random(7))
            expected = rogue6maps.choose(floor, random.Random(7))
            self.assertEqual((key, shape), expected)
            shape.clear()
            self.assertEqual(rogue6maps.choose(floor, random.Random(7)), expected)

    def test_client_projection(self):
        data = {"map": {"zones": {"1": {"zoneType": 1, "nodes": {"0": {"type": 32}}}}}}
        roguewire.project(data)
        zone = data["map"]["zones"]["1"]
        self.assertEqual(zone["type"], "SP")
        self.assertEqual(zone["nodes"]["0"]["type"], "INCIDENT")


if __name__ == "__main__":
    unittest.main()
