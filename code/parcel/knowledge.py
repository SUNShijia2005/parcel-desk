"""Retrieval over the 13 reference passages.

Lexical: BM25 plus character/word TF-IDF, fused by reciprocal rank (always available, no requests).
Dense (lecture 18): cosine similarity between the question's embedding and the passages' stored embeddings
(data/parcel/knowledge_embeddings.json, built by scripts/data_prep/embed_knowledge.py). On held-out customer questions dense
retrieval found the right passage in the top 3 for 26/26, lexical for 13/26 (scripts/eval/eval_retrieval.py), so the assistant
uses dense when it can ("auto") and falls back to lexical when the model is not configured or the request fails.
Dense alone rather than fused with BM25: the two tie on the development queries, and fusion lowered held-out recall@3 to
0.96, since BM25 has no signal on questions that share no words with the passage. That choice looked at the held-out set,
so the held-out score for dense is slightly optimistic; a new held-out set would be the clean check."""
from collections import Counter
import hashlib
import json
import math
import os
from pathlib import Path
import re
from urllib.parse import urlsplit

DOCS=json.loads((Path(__file__).resolve().parents[2]/"data/parcel/knowledge.json").read_text())
for doc in DOCS:
    doc["source_url"]=doc["url"]
    doc["source_date"]=doc["date"]


def tokens(text):
    text=text.lower(); words=re.findall(r"[a-z0-9]+",text)
    for run in re.findall(r"[\u4e00-\u9fff]+",text):
        words.extend(run[i:i+2] for i in range(len(run)-1))
    return words


COUNTS=[Counter(tokens(d["title"]+" "+d["keywords"]+" "+d["text"]+" "+d.get("text_en",""))) for d in DOCS]
DF=Counter(t for c in COUNTS for t in c)
AVG=sum(sum(c.values()) for c in COUNTS)/len(COUNTS)


EMBEDDINGS_PATH=Path(__file__).resolve().parents[2]/"data/parcel/knowledge_embeddings.json"
_stored=None
_query_vectors={}


def passage_text(doc):
    """What is embedded for a passage; the stored vectors and scripts/eval/eval_retrieval.py use the same text."""
    return doc["title"]+"\n"+doc["text"]+"\n"+doc.get("text_en","")


def text_hash(text):
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def stored_embeddings():
    global _stored
    if _stored is None:
        _stored=json.loads(EMBEDDINGS_PATH.read_text()) if EMBEDDINGS_PATH.exists() else {}
    return _stored


def dense_ready():
    """Stored vectors exist for every current passage, from the configured provider and embedding model."""
    from . import model
    if os.environ.get("RETRIEVAL","auto").strip().lower()=="lexical" or not model.configured(): return False
    stored=stored_embeddings()
    if not stored or stored.get("model")!=model.embed_model(): return False
    if stored.get("host")!=urlsplit(os.environ.get("LLM_BASE_URL","")).netloc: return False
    return all(stored.get("vectors",{}).get(d["id"],{}).get("text")==text_hash(passage_text(d)) for d in DOCS)


def _dense_ranking(query):
    from . import model
    if query not in _query_vectors:
        _query_vectors[query]=model.embed([query],timeout=6)[0]
    q=_query_vectors[query]; qn=math.sqrt(sum(x*x for x in q)) or 1
    vectors=stored_embeddings()["vectors"]
    scores=[(i,sum(a*b for a,b in zip(q,vectors[d["id"]]["vector"]))/qn) for i,d in enumerate(DOCS)]  # stored vectors are unit length
    return sorted(scores,key=lambda x:(-x[1],x[0]))


def retrieve(query,method="hybrid",limit=3):
    """method: keyword, bm25, tfidf, hybrid (BM25+TF-IDF), dense, or auto (dense when ready, else hybrid)."""
    if not isinstance(query,str) or not query.strip(): return []
    if method not in {"keyword","bm25","tfidf","hybrid","dense","auto"}: raise ValueError("Unknown retrieval method")
    if method in {"dense","auto"}:
        if method=="dense" or dense_ready():
            try:
                ranking=_dense_ranking(query)
                return [dict(DOCS[i],score=round(score,5),retrieval_method="dense") for i,score in ranking[:max(1,min(limit,len(DOCS)))]]
            except Exception:  # an outage, a quota or a bad response: lexical retrieval still answers
                if method=="dense": raise
        method="hybrid"
    q=Counter(tokens(query)); bm=[]; tf=[]; kw=[]; n=len(DOCS)
    idf=lambda t:math.log(1+(n-DF[t]+.5)/(DF[t]+.5))
    for i,c in enumerate(COUNTS):
        overlap=q.keys()&c.keys()
        if not overlap: continue
        score=sum(idf(t)*c[t]*2.2/(c[t]+1.2*(.25+.75*sum(c.values())/AVG)) for t in overlap)
        dot=sum(q[t]*c[t]*idf(t)**2 for t in overlap)
        norm=math.sqrt(sum((v*idf(t))**2 for t,v in q.items())*sum((v*idf(t))**2 for t,v in c.items()))
        bm.append((i,score)); tf.append((i,dot/norm if norm else 0)); kw.append((i,len(overlap)))
    bm.sort(key=lambda x:(-x[1],x[0])); tf.sort(key=lambda x:(-x[1],x[0])); kw.sort(key=lambda x:(-x[1],x[0]))
    if method=="hybrid":
        fused=Counter()
        for ranking in [bm,tf]:
            for rank,(i,s) in enumerate(ranking,1): fused[i]+=1/(60+rank)
        ranking=sorted(fused.items(),key=lambda x:(-x[1],x[0]))
    else: ranking={"keyword":kw,"bm25":bm,"tfidf":tf}[method]
    return [dict(DOCS[i],score=round(score,5),retrieval_method=method) for i,score in ranking[:max(1,min(limit,len(DOCS)))]]


def references(ids):
    return [d for d in DOCS if d["id"] in ids]
