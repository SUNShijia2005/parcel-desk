# Parcel Desk: a China–US shipping assistant with a checked LLM agent

STAT UN3108 Applied Deep Learning and AI · Columbia University · Fall 2026 · Scarlett SUN

## Introduction

Parcel Desk is a shipping website between China and the US whose AI assistant answers customers right away: prices, what can be shipped, the forms, and where a parcel is. Many small China–US shipping services work only through a chat account, so with a 12–16 hour time difference a quote can take until the next day. A language model alone would answer at once, but it also makes up prices and claims to have saved changes it never made.

This repository investigates a result from **τ-bench** (Yao et al., ICLR 2025) [1]. τ-bench evaluates tool-using agents that talk with a simulated user under a domain policy, scores each conversation by the final database state, and introduces **pass^k**: a task counts only if all k runs succeed. Its main finding is that tool-using agents are unreliable and inconsistent across repeated runs. We test this in our own shipping domain, then test whether moving prices and order changes from the model to the program fixes it: the model reads the message and writes the reply, while the program computes every price (in the spirit of PAL [2]), saves only values the customer actually stated, and checks each reply before it is shown (in the spirit of APIGen's execution and semantic checks [3]).

![System architecture](docs/architecture.png)

## Live demo

[![Parcel Desk demo video](https://img.youtube.com/vi/VGAQHvhJ-qo/maxresdefault.jpg)](https://youtu.be/VGAQHvhJ-qo)

A 4-minute walkthrough: https://youtu.be/VGAQHvhJ-qo. The site runs locally (no deployment):

```bash
python3 code/app.py            # then open http://127.0.0.1:8765
```

- `/?trace` shows the agent's working next to each reply (intent, tools called, company rules used, checks); `/?trace=0` hides it.
- `/agent` is the staff console that receives "Talk to a person" handoffs.
- `/?settings` is where a Gemini or OpenAI-compatible API key is entered. Without a key the site runs its rule-based workflow.

## Chosen result

τ-bench, **Figure 4** (pass^k as k grows): in the retail domain gpt-4o has pass^1 of 61.2% (Table 2), but its pass^8 falls below 25%. The result matters because a customer-service agent that is right only some of the time cannot be trusted with orders and prices. We reproduce the measurement (pass@1 and pass^3, scored by code from the end state, the tools called and the reply) on a China–US shipping domain, and compare a model alone, a model given the relevant rules (RAG), and the full agent with program checks.

## GitHub contents

```text
code/                     The site and the agent (Python, standard library only)
  app.py                  HTTP server and API; serves the site, /agent and /project
  parcel/                 Intent gate, guardrails, tools, output checks, retrieval, rates, forms, tracking
  static/                 The site and the staff console (HTML, CSS, JavaScript)
  scripts/eval/           Experiments: compare_models.py, simulate_users.py, eval_understanding.py, eval_retrieval.py, evaluate.py
  scripts/data_prep/      Rebuild the data: rate extraction from PDFs, regions, passage embeddings
  scripts/ship24/         Ship24 tracking API checks
  tests/                  403 offline unit tests (no API key needed) and one Node.js test file
data/                     Rate tables, company rules, 13 retrieval passages, places (see data/README.md)
results/                  Final results, figures and logs (see results/README.md)
poster/                   Presentation slides (PDF)
report/                   Two-page report (PDF)
docs/                     Architecture figure, system details, demo walkthrough, earlier proposal and report
LICENSE, .gitignore, .env.example, run_local.command
```

## Re-implementation details

- **Model:** Gemini 3.1 Flash-Lite through an OpenAI-compatible Chat Completions API, with six tools (`estimate_rates`, `update_shipment`, `shipment_status`, `check_documents`, `search_rules`, `track_demo`), up to four tool rounds. Retrieval uses gemini-embedding-001 (dense, cosine similarity) with BM25 + TF-IDF fused by reciprocal rank as the fallback [4, 5].
- **Program around the model:**
  - An intent gate blocks jailbreak and off-topic requests, tells a change from a what-if, keeps only values the customer stated, and forces the tool a turn needs.
  - Output checks: the required tool was called; nothing was written that the turn did not allow; every amount appears in our data; no internal instructions leak.
  - If a check fails or the model is down, the program undoes the model's changes and answers by itself.
- **Data:** a simulated company built from real forwarders' price lists (sea and air, both directions), FedEx 2026 public rates as a reference [8], 13 bilingual rule passages, and the Ship24 tracking API [9].
- **Evaluation:**
  - **Single-turn:** 12 synthetic cases × 3 runs × 3 setups (same model). As a fourth comparison ("agent, no checks"), the full agent's runs are scored again using the model's own replies and tool calls from before the output checks; this is a rescoring of the same runs, not a separate run. All model experiments used BM25 + TF-IDF retrieval; dense retrieval was added to the site after the retrieval test.
  - **Multi-turn:** a second model plays the customer (as in τ-bench's user simulator).
  - **Understanding:** single messages, checked by which values were saved, on a development set (114 messages generated by combining parts) and a held-out set (32 messages written after the rules were fixed).
  - **Retrieval:** recall@k and MRR on development and held-out questions.
  - Everything is scored by code, not by a model.
- **Differences from τ-bench:**
  - Our own domain and policy.
  - Mostly single-turn tasks.
  - k = 3 rather than 8.
  - One model.
  - Smaller test sets written by the author.
- **Challenges:**
  - Free-tier rate limits (HTTP 429) interrupted runs; scripts resume with `--retry-errors` and pace requests with `--delay`.
  - A first held-out set was used to fix rules and so stopped being held out (0.711 → 0.978); a second one was written and frozen.

## Reproduction steps

Requirements:
- Python 3.9 or later, standard library only. `pypdf` is needed only to re-extract rates from PDFs.
- Node.js only for `code/tests/drafts.test.cjs`.
- No GPU.
- Model experiments need a Gemini API key; the free tier works with `--delay`.

```bash
git clone https://github.com/SUNShijia2005/parcel-desk.git && cd parcel-desk

# Run the site and the offline tests (no API key)
python3 code/app.py
cd code && python3 -m unittest discover -s tests && node tests/drafts.test.cjs && cd ..

# Configure the model (the key stays in the ignored .env.local)
cp .env.example .env.local
#   LLM_API_KEY=<your key>
#   LLM_MODEL=gemini-3.1-flash-lite
#   LLM_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai
#   LLM_API_STYLE=chat_completions

# Experiments; without --run (or --dense) each prints its plan or runs offline, with no requests
python3 code/scripts/eval/compare_models.py --run --repeats 3 --delay 4         # single-turn, three setups
python3 code/scripts/eval/simulate_users.py --run --repeats 3 --delay 5         # multi-turn, simulated customers
python3 code/scripts/eval/eval_understanding.py --split test2 --run --delay 5   # held-out messages, with the model
python3 code/scripts/eval/eval_understanding.py --split dev                     # development set, program only
python3 code/scripts/eval/eval_retrieval.py --dense                             # recall@k and MRR, dense vs lexical
```

Raw outputs go to the ignored `results/private/`; the runs behind the numbers below are in `results/logs/`.

## Results / insights

| | Model only | + Retrieval (RAG) | Agent, no checks | Full agent (tools + checks) |
| --- | --- | --- | --- | --- |
| pass@1 (36 runs) | 0.111 | 0.278 | 0.806 | **1.000** |
| pass^3 (12 cases) | 1/12 | 3/12 | 9/12 | **12/12** |
| Replies with an unsupported price or claim | 25/36 | 5/36 | 3/36 | **0/36** |

![Single-turn comparison](results/figures/single_turn_comparison.png)

- **Single-turn:** without tools we see the same pattern as τ-bench: low and inconsistent success. Without the checks, the agent passed 29 of 36 runs: three made-up prices after a message asked for one, three tracking replies without the note that the sample is not the customer's parcel, and one reply that skipped the rule search. With the checks, every case passed all 3 runs; the checks replaced the model's reply in 6 of 36 runs, and the program adds the tracking note itself. Our test is single-turn and smaller than τ-bench's, so 12/12 is an easier bar than theirs.
- **Versions of the agent:** on the 8 questions that every version completed (the first version lost 8 runs to quota errors), prompt fixes alone moved pass@1 from 0.625 to 0.667 (one more passing run) and left pass^3 at 0.625. Adding program output checks brought both to 1.00. Better prompts did not make the agent more reliable; the checks did.
- **Multi-turn:** with simulated customers, the agent passed 11 of 15 completed runs before fixes, 9 of 9 right after the fixes, and 15 of 17 in a later run (one final price not shown, one weight change not saved). Longer conversations still fail sometimes.

![Iterating on the agent](results/figures/agent_iterations.png)

- **Messages never seen before:**
  - 25 of 32 were saved correctly with the model (0.688 with the program alone, 0.904 on the development set), and one wrong value was saved.
  - Route sentences were the hardest (3 of 8): the goods are often missed.
- **Retrieval:** on held-out customer questions, dense embeddings found the right rule for 26 of 26 (recall@3), BM25 + TF-IDF for 13 of 26, and RRF of BM25 and dense for 19 of 26. The gap comes from vocabulary mismatch: "Will it arrive before Christmas?" ranked 13th with BM25 and 1st with embeddings. The app uses dense retrieval, but it was chosen after seeing these results, so 26 of 26 is probably optimistic. The single-turn and multi-turn experiments ran before this change, with BM25 + TF-IDF.

## Conclusion

The model is good at understanding what the customer means; prices and order changes should come from the program. Giving the model the rules (RAG) cut unsupported claims from 25 to 5 of 36 but did not make it reliable. Program-computed prices and checks on every reply brought them to zero, and the agent was right on every single-turn run; in multi-turn conversations it still failed 2 of 17 runs in the latest test. The remaining weakness is generalization to new phrasings, which a held-out set measures honestly and a development set hides.

## References

1. S. Yao, N. Shinn, P. Razavi, and K. Narasimhan, "τ-bench: A benchmark for tool-agent-user interaction in real-world domains," ICLR 2025.
2. L. Gao et al., "PAL: Program-aided language models," ICML 2023.
3. Z. Liu et al., "APIGen: Automated pipeline for generating verifiable and diverse function-calling datasets," NeurIPS 2024 Datasets and Benchmarks.
4. S. Robertson and H. Zaragoza, "The probabilistic relevance framework: BM25 and beyond," Foundations and Trends in Information Retrieval, 2009.
5. G. V. Cormack, C. L. A. Clarke, and S. Büttcher, "Reciprocal rank fusion outperforms Condorcet and individual rank learning methods," SIGIR 2009.
6. Google, Gemini 3.1 Flash-Lite, Gemini API documentation: https://ai.google.dev/gemini-api/docs/models/gemini-3.1-flash-lite
7. Google, gemini-embedding-001, Gemini API documentation: https://ai.google.dev/gemini-api/docs/models/gemini-embedding-001
8. FedEx, International export rates, China (effective January 5, 2026): https://www.fedex.com/content/dam/fedex/international/rates/fedex-rates-exp-en-cno-2026.pdf
9. Ship24, Getting started, API documentation: https://docs.ship24.com/getting-started

Full system details: [docs/system_details.md](docs/system_details.md). Data sources: [data/README.md](data/README.md).

## Acknowledgements

This project was completed as the final project for STAT UN3108 Applied Deep Learning and AI at Columbia University (Fall 2026), taught by Kenta Takatsu and Chen Wang. The simulated company's prices come from real China–US forwarders' public price lists, with their names removed. Code is released under the MIT License.
