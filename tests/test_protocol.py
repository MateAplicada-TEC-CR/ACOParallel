"""Protocol tests. They do not run an optimizer or ship experimental results."""

import unittest
from collections import Counter
from tempfile import TemporaryDirectory
from pathlib import Path

from campaigns.design import (choose, inventory, schedule, verify_release,
                              verify_sources, warmup_count, warmups)
from campaigns.phases import masks
from campaigns.storage import read_json, write_json
from campaigns.trial import independent_inertia


def platform_map(threads):
    records = []
    for core in range(20):
        for _ in range(threads if core < 8 else 1):
            records.append(dict(group=0, logical=len(records), core=core, efficiency=int(core < 8)))
    return records, list(range(len(records)))


class Protocol(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = inventory()
        cls.first = schedule("primary", cls.data)
        cls.second = schedule("replica", cls.data)
        cls.replica_ids = {r["run_id"] for r in cls.second}

    def test_release(self):
        verify_release()
        self.assertTrue(verify_sources().is_dir())

    def test_design(self):
        self.assertEqual(len(self.data), 18)
        self.assertEqual(len(self.first), 7368)
        self.assertEqual(len(self.second), 2324)
        for plan in (self.first, self.second):
            self.assertEqual(len(plan), len({r["run_id"] for r in plan}))
            for name in {r["dataset"] for r in plan if r["stage"] == "main"}:
                pairs = [(r["seed"], r["p"]) for r in plan
                         if r["stage"] == "main" and r["dataset"] == name]
                self.assertCountEqual(pairs, [(s,p) for s in range(1001,1051)
                                              for p in (0,1,3,6,8,12,24)])
        self.assertEqual([r for r in self.second if r["block"] != "HT"],
                         [r for r in self.first if r["run_id"] in
                          self.replica_ids])
        self.assertEqual(Counter(r["block"] for r in self.first),
                         {"V2":6840,"H1":144,"R1":84,"Q1":300})
        self.assertEqual(len(choose(self.second, ht=False)), 2244)
        self.assertEqual(len(choose(self.first, smoke=True)), 14)
        self.assertEqual(len(choose(self.second, smoke=True)), 11)

    def test_warmups(self):
        self.assertEqual([warmup_count(s*10**9) for s in (9,10,119,120)], [5,2,2,1])
        self.assertEqual([r["seed"] for r in warmups(self.first[0])], list(range(4999,4994,-1)))
        self.assertEqual([r["p"] for r in warmups(self.second[0])], [0,1,3,6,8])
        self.assertFalse(list(warmups(self.second[-1])))

    def test_siblings(self):
        records, available = platform_map(2)
        used = Counter()
        for seed in range(1001,1011):
            host, workers = masks("6ht", records, available, seed)
            self.assertEqual(host, [0])
            counts = Counter(records[w[0]]["core"] for w in workers)
            self.assertNotIn(0, counts)
            self.assertEqual(list(counts.values()), [2,2,2])
            used.update(counts.keys())
        self.assertEqual(used, {i:5 for i in range(1,7)})
        self.assertRaises(RuntimeError, masks, "6ht", *platform_map(1), 1001)
        self.assertRaises(RuntimeError, masks, "6p", records, available[:-1], 1001)
        self.assertEqual(masks("6free", records, available)[1][0], available[2:])

    def test_labels(self):
        self.assertEqual(independent_inertia([[0],[2],[4]], [1,1,2], 2), (2/3,2))
        self.assertIsNone(independent_inertia([[1],[2]], [0,2], 2)[0])

    def test_checkpoint(self):
        with TemporaryDirectory() as folder:
            target = Path(folder) / "state.json"
            write_json(target, {"counter":1})
            write_json(target, {"counter":2})
            self.assertEqual(read_json(target), {"counter":2})


if __name__ == "__main__":
    unittest.main()
