import json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from santas_workshop import stations

WL = {"budget": 100, "people": [
    {"name": "A", "likes": ["tea"], "options": [
        {"gift": "cheap", "price": 10, "delight": 1},
        {"gift": "great", "price": 60, "delight": 10}]},
    {"name": "B", "likes": ["maps"], "options": [
        {"gift": "ok", "price": 40, "delight": 6},
        {"gift": "pricey", "price": 90, "delight": 9}]}]}

class TestStations(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
    def test_full_run_and_memory(self):
        stations.intake(self.root, json.loads(json.dumps(WL)))
        plan = stations.plan(self.root)
        # optimal is great(60)+ok(40)=100 delight 16, not greedy pricey
        self.assertEqual(plan["total"], 100)
        self.assertEqual(plan["delight"], 16)
        out = stations.cards(self.root)
        self.assertEqual(out["cards"], 2)
        self.assertTrue(os.path.exists(os.path.join(self.root, "out/dashboard.html")))
        rec = stations.recall(self.root)
        self.assertEqual(rec["people_remembered"], ["A", "B"])
        self.assertEqual(rec["stations"], ["intake", "plan", "cards"])
    def test_add_person_keeps_memory(self):
        stations.intake(self.root, json.loads(json.dumps(WL)))
        stations.add_person(self.root, {"name": "C", "likes": ["snow"],
            "options": [{"gift": "scarf", "price": 5, "delight": 3}]})
        self.assertEqual(stations.recall(self.root)["people_remembered"],
                         ["A", "B", "C"])
    def test_plan_before_intake_fails(self):
        with self.assertRaises(RuntimeError):
            stations.plan(self.root)

if __name__ == "__main__":
    unittest.main()
