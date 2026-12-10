import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "scripts" / "eval" / "eval"))
import eval_retrieval as er  # noqa: E402
from parcel import model  # noqa: E402
from parcel import knowledge  # noqa: E402
from parcel.knowledge import DOCS, passage_text, retrieve, text_hash  # noqa: E402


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
        with self.assertRaises(ValueError): retrieve("x", "semantic")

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


ENV = {"LLM_API_KEY": "test-only", "LLM_MODEL": "test-model", "LLM_BASE_URL": "https://embed.example/v1", "EMBED_MODEL": "test-embed", "RETRIEVAL": "auto"}


def stored(dimensions=len(DOCS)):
    """One axis per passage, so a question embedded on axis i retrieves passage i."""
    return {"model": "test-embed", "host": "embed.example", "dimensions": dimensions,
            "vectors": {d["id"]: {"text": text_hash(passage_text(d)), "vector": [1.0 if j == i else 0.0 for j in range(dimensions)]} for i, d in enumerate(DOCS)}}


class DenseRetrievalTests(unittest.TestCase):
    def setUp(self):
        knowledge._query_vectors.clear()
        self.addCleanup(knowledge._query_vectors.clear)

    def axis(self, doc_id):
        i = [d["id"] for d in DOCS].index(doc_id)
        return lambda texts, timeout=6: [[1.0 if j == i else 0.1 for j in range(len(DOCS))] for _ in texts]

    def test_auto_uses_dense_when_the_stored_vectors_match(self):
        with patch.dict(os.environ, ENV), patch.object(knowledge, "stored_embeddings", return_value=stored()), \
                patch.object(model, "embed", side_effect=self.axis("dangerous")) as embed:
            found = retrieve("充电宝能寄吗？", "auto")
            retrieve("充电宝能寄吗？", "auto")
        self.assertEqual((found[0]["id"], found[0]["retrieval_method"]), ("dangerous", "dense"))
        self.assertEqual(embed.call_count, 1)  # the question's vector is reused

    def test_auto_falls_back_to_lexical(self):
        cases = [({}, stored(), None),                                       # works: dense
                 ({"RETRIEVAL": "lexical"}, stored(), "hybrid"),              # switched off
                 ({"LLM_BASE_URL": "https://other.example/v1"}, stored(), "hybrid"),  # vectors from another provider
                 ({"EMBED_MODEL": "other-embed"}, stored(), "hybrid"),        # another embedding model
                 ({}, dict(stored(), vectors={}), "hybrid")]                  # passages changed since embedding
        for extra, vectors, expected in cases:
            with patch.dict(os.environ, dict(ENV, **extra)), patch.object(knowledge, "stored_embeddings", return_value=vectors), \
                    patch.object(model, "embed", side_effect=self.axis("dangerous")):
                knowledge._query_vectors.clear()
                method = retrieve("电池可以寄吗", "auto")[0]["retrieval_method"]
            self.assertEqual(method, expected or "dense", extra)

    def test_a_failed_request_falls_back_to_lexical(self):
        with patch.dict(os.environ, ENV), patch.object(knowledge, "stored_embeddings", return_value=stored()), \
                patch.object(model, "embed", side_effect=OSError("quota")):
            found = retrieve("电池物品可以寄吗？", "auto")
        self.assertEqual((found[0]["id"], found[0]["retrieval_method"]), ("dangerous", "hybrid"))

    def test_the_stored_vectors_match_the_passages(self):
        data = knowledge.stored_embeddings()
        self.assertEqual(set(data["vectors"]), {d["id"] for d in DOCS})
        for d in DOCS: self.assertEqual(data["vectors"][d["id"]]["text"], text_hash(passage_text(d)), d["id"])


if __name__ == "__main__":
    unittest.main()
