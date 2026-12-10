"""Retrieval evaluation in the terms of lecture 18: recall@1, recall@3 and MRR, on a development set and a held-out set.

Arms (each returns a full ranking of the 13 reference passages):
  keyword       count of shared terms
  bm25          lexical BM25 (k1 = 1.2, b = 0.75) over words and Chinese character bigrams
  tfidf         cosine similarity of TF-IDF vectors (the same terms)
  bm25+tfidf    reciprocal rank fusion of the two, c = 60 — what the app uses
  dense         cosine similarity of embedding vectors from the configured provider's /embeddings endpoint (--dense)
  bm25+dense    reciprocal rank fusion of lexical and dense: the hybrid retrieval of lecture 18 (--dense)

The development queries are the ones the retriever was built with (scripts/eval/evaluate.py). The held-out queries were
written afterwards in a customer's own words, mostly without the passage's keywords, and must not be used to tune terms.

  python3 code/scripts/eval/eval_retrieval.py            # lexical arms only, no requests
  python3 code/scripts/eval/eval_retrieval.py --dense    # adds the embedding arms (one request per uncached text; cached in results/private)
"""
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import sys
from urllib.error import HTTPError, URLError
from urllib.request import Request

CODE = Path(__file__).resolve().parents[2]; ROOT = CODE.parent; sys.path.insert(0, str(CODE))
import app  # noqa: F401,E402  Loads the optional .env.local configuration.
from parcel.knowledge import DOCS, passage_text, retrieve  # noqa: E402
from parcel.net import opener  # noqa: E402
from evaluate import QUESTIONS as DEV  # noqa: E402
from run_info import run_info  # noqa: E402

HELD_OUT = [
    ("箱子很大但很轻，按什么算钱？", "weight"), ("Why am I charged for more than what my box weighs on the scale?", "weight"),
    ("寄到90210属于哪个区？", "us-zone"), ("Does shipping to Oregon cost differently from Texas?", "us-zone"),
    ("我在深圳，能用这个价格吗？", "rate-scope"), ("Is this price available to anyone or only some customers?", "rate-scope"),
    ("油价涨了运费会变吗？", "fuel"), ("Is there an extra charge that changes every week?", "fuel"),
    ("收件地址在乡下会多收钱吗？", "remote"), ("Is there an extra fee for delivering to a house instead of a business?", "remote"),
    ("我的箱子有130厘米长，能寄吗？", "nonstandard"), ("My box is really long, over four feet", "nonstandard"),
    ("到了美国还要交什么手续费？", "inbound"), ("Is there a fee when the package enters the US?", "inbound"),
    ("报关的单据要写哪些信息？", "invoice"), ("What do I need to put on the customs paperwork?", "invoice"),
    ("品名写礼物可以吗？", "description"), ("Can I just write 'stuff' as the item name?", "description"),
    ("两份单子上的件数对不上怎么办？", "packing"), ("The quantity on my list doesn't match the invoice", "packing"),
    ("我的包裹现在到哪了？", "tracking"), ("How do I follow my parcel's progress?", "tracking"),
    ("寄过去要多久？", "transit"), ("Will it arrive before Christmas?", "transit"),
    ("充电宝能寄吗？", "dangerous"), ("Can I send perfume?", "dangerous"),
]

DOC_TEXT = [passage_text(d) for d in DOCS]


def rrf(*rankings, c=60):
    fused = Counter()
    for ranking in rankings:
        for rank, doc_id in enumerate(ranking, 1): fused[doc_id] += 1 / (c + rank)
    return [doc_id for doc_id, _ in sorted(fused.items(), key=lambda x: (-x[1], x[0]))]


def lexical(query, method, matched_only=False):
    ranked = [d["id"] for d in retrieve(query, method, limit=len(DOCS))]
    if matched_only: return ranked
    return ranked + [d["id"] for d in DOCS if d["id"] not in ranked]  # passages with no shared term come last, in file order


class Embedder:
    """The provider's OpenAI-compatible /embeddings endpoint, with a cache so every text is embedded once."""

    def __init__(self):
        self.model = os.environ.get("EMBED_MODEL", "gemini-embedding-001")
        self.base = os.environ.get("LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/")
        self.path = ROOT / f"results/private/embeddings-{self.model.replace('/', '_')}.json"
        self.cache = json.loads(self.path.read_text()) if self.path.exists() else {}

    def __call__(self, texts):
        missing = [t for t in dict.fromkeys(texts) if self.key(t) not in self.cache]
        for start in range(0, len(missing), 50):
            batch = missing[start:start + 50]
            req = Request(self.base + "/embeddings", data=json.dumps({"model": self.model, "input": batch}).encode(),
                          headers={"Authorization": "Bearer " + os.environ["LLM_API_KEY"], "Content-Type": "application/json"}, method="POST")
            with opener().open(req, timeout=60) as response: data = json.load(response)["data"]
            # Some providers (Gemini's OpenAI-compatible endpoint) leave out "index"; the rows are then in input order.
            rows = sorted(enumerate(data), key=lambda pair: pair[1].get("index", pair[0]))
            if len(rows) != len(batch): raise RuntimeError(f"Asked for {len(batch)} embeddings, got {len(rows)}")
            for text, (_, row) in zip(batch, rows): self.cache[self.key(text)] = row["embedding"]
            self.path.parent.mkdir(parents=True, exist_ok=True); self.path.write_text(json.dumps(self.cache))
        return [self.cache[self.key(t)] for t in texts]

    @staticmethod
    def key(text): return hashlib.sha256(text.encode()).hexdigest()[:16]


def cosine(a, b):
    return sum(x * y for x, y in zip(a, b)) / (math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b)) or 1)


def evaluate(queries, arms):
    rows = []
    for query, gold in queries:
        ranks = {}
        for name, rank_fn in arms.items():
            ranking = rank_fn(query)
            ranks[name] = ranking.index(gold) + 1 if gold in ranking else None
        rows.append({"query": query, "expected": gold, "rank": ranks})
    metrics = {}
    for name in arms:
        r = [row["rank"][name] for row in rows]
        metrics[name] = {"recall@1": round(sum(x == 1 for x in r) / len(r), 3), "recall@3": round(sum(bool(x and x <= 3) for x in r) / len(r), 3),
                         "mrr": round(sum(1 / x for x in r if x) / len(r), 3)}
    return metrics, rows


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dense", action="store_true", help="Add the embedding arms (requests to the configured provider)")
    parser.add_argument("--show", action="store_true", help="Print the held-out queries the app's retriever ranks below 3")
    args = parser.parse_args()
    arms = {"keyword": lambda q: lexical(q, "keyword"), "bm25": lambda q: lexical(q, "bm25"), "tfidf": lambda q: lexical(q, "tfidf"),
            "bm25+tfidf": lambda q: lexical(q, "hybrid")}
    embedder = None
    if args.dense:
        if not os.environ.get("LLM_API_KEY"): print("LLM_API_KEY is not configured. No requests made."); return 1
        embedder = Embedder()
        try:
            doc_vectors = embedder(DOC_TEXT)
            embedder([q for q, _ in DEV + HELD_OUT])  # one batched request for all queries
        except HTTPError as error:
            print(f"The embeddings request failed: HTTP {error.code} {error.read()[:300].decode(errors='replace')}"); return 1
        except (URLError, OSError) as error:
            print(f"Could not reach the embeddings endpoint: {error}"); return 1

        def dense(q):
            v = embedder([q])[0]
            return [DOCS[i]["id"] for i in sorted(range(len(DOCS)), key=lambda i: -cosine(v, doc_vectors[i]))]
        arms["dense"] = dense
        # Fusing the full BM25 list also fuses its tail, the passages with no shared term in file order: noise, not a
        # ranking. The second arm fuses only the passages BM25 actually matched.
        arms["bm25+dense"] = lambda q: rrf(lexical(q, "bm25"), dense(q))
        arms["bm25+dense (matched)"] = lambda q: rrf(lexical(q, "bm25", matched_only=True), dense(q))
    out = {"generated_at": datetime.now(timezone.utc).isoformat(), "run_info": run_info(False),
           "embedding_model": embedder.model if embedder else None, "passages": len(DOCS), "splits": {}}
    print(f"{'':10s} {'arm':22s} {'recall@1':>9s} {'recall@3':>9s} {'MRR':>6s}")
    for split, queries in (("dev", DEV), ("held_out", HELD_OUT)):
        metrics, rows = evaluate(queries, arms)
        out["splits"][split] = {"n": len(queries), "metrics": metrics, "rows": rows}
        for name, m in metrics.items():
            print(f"{split + f' ({len(queries)})':14s} {name:22s} {m['recall@1']:9.3f} {m['recall@3']:9.3f} {m['mrr']:6.3f}")
        print()
    if args.show:
        for row in out["splits"]["held_out"]["rows"]:
            if not row["rank"]["bm25+tfidf"] or row["rank"]["bm25+tfidf"] > 3: print(f"  {row['query']}  →  {row['expected']}  {row['rank']}")
    path = ROOT / f"results/private/retrieval-{datetime.now(timezone.utc):%Y%m%d-%H%M%S}.json"
    path.parent.mkdir(parents=True, exist_ok=True); path.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n")
    print("Saved:", path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
