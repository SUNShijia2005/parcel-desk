import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "scripts"))
import eval_retrieval as er  # noqa: E402
from parcel import model  # noqa: E402
from parcel.knowledge import DOCS, retrieve  # noqa: E402


class RetrievalEvalTests(unittest.TestCase):
    def test_every_query_names_a_real_passage_and_splits_do_not_overlap(self):
        ids = {d["id"] for d in DOCS}
        for query, gold in er.DEV + er.HELD_OUT: self.assertIn(gold, ids, query)
        self.assertFalse({q for q, _ in er.DEV} & {q for q, _ in er.HELD_OUT})
        self.assertEqual({g for _, g in er.HELD_OUT}, ids)  # every passage is asked about

    def test_rankings_cover_every_passage(self):
        for method in ("keyword", "bm25", "tfidf", "hybrid"):
            self.assertEqual(sorted(er.lexical("充电宝能寄吗？", method)), sorted(d["id"] for d in DOCS))

    def test_tfidf_is_its_own_arm(self):
        self.assertEqual(retrieve("电池物品可以寄吗？", "tfidf")[0]["id"], "dangerous")
        with self.assertRaises(ValueError): retrieve("x", "dense")

    def test_reciprocal_rank_fusion(self):
        self.assertEqual(er.rrf(["a", "b", "c"], ["b", "a", "c"])[:2], ["a", "b"])  # ties broken by id
        self.assertEqual(er.rrf(["a", "b"], ["b", "c"])[0], "b")

    def test_metrics(self):
        metrics, rows = er.evaluate([("q1", "a"), ("q2", "b")], {"arm": lambda q: ["a", "b", "c"]})
        self.assertEqual(metrics["arm"], {"recall@1": 0.5, "recall@3": 1.0, "mrr": 0.75})
        self.assertEqual(rows[1]["rank"]["arm"], 2)

    def test_prompt_version_is_stable_and_short(self):
        self.assertEqual(model.prompt_version(), model.prompt_version())
        self.assertEqual(len(model.prompt_version()), 10)


if __name__ == "__main__":
    unittest.main()
