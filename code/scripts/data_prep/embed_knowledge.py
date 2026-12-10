"""Embed the 13 reference passages once and store the vectors, so a question needs only one embedding request.

  python3 code/scripts/data_prep/embed_knowledge.py     # one request; rerun whenever data/parcel/knowledge.json changes

Writes data/parcel/knowledge_embeddings.json: the embedding model, the provider host, and for every passage a hash of the
embedded text and its unit-length vector. The app uses the vectors only when the model, host and text hashes still match.
"""
import json
import math
import os
from pathlib import Path
import sys
from urllib.parse import urlsplit

CODE = Path(__file__).resolve().parents[2]; ROOT = CODE.parent; sys.path.insert(0, str(CODE))
import app  # noqa: F401,E402  Loads the optional .env.local configuration.
from parcel import model  # noqa: E402
from parcel.knowledge import DOCS, EMBEDDINGS_PATH, passage_text, text_hash  # noqa: E402


def store(vectors):
    rows = {}
    for doc, vector in zip(DOCS, vectors):
        norm = math.sqrt(sum(x * x for x in vector)) or 1
        rows[doc["id"]] = {"text": text_hash(passage_text(doc)), "vector": [round(x / norm, 5) for x in vector]}
    EMBEDDINGS_PATH.write_text(json.dumps({"model": model.embed_model(), "host": urlsplit(os.environ.get("LLM_BASE_URL", "")).netloc,
                                           "dimensions": len(vectors[0]), "vectors": rows}, separators=(",", ":")) + "\n")


def main():
    if not model.configured(): print("LLM_API_KEY and LLM_MODEL are not configured. No requests made."); return 1
    store(model.embed([passage_text(d) for d in DOCS], timeout=60))
    print("Saved:", EMBEDDINGS_PATH.relative_to(ROOT), f"({len(DOCS)} passages, model {model.embed_model()})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
