# Parcel Desk — Cross-Border Parcel Preparation

STAT3108 Applied Deep Learning and AI · Fall 2026

A local workspace for one customer-packaged parcel from mainland China to the United States. The customer flow is **shipment details → reference service selection → document checks → preparation summary**. Tracking and source lookup are separate tools; project metrics are in the optional evaluation view.

## Demo

[![Parcel Desk demo video](https://img.youtube.com/vi/VGAQHvhJ-qo/maxresdefault.jpg)](https://youtu.be/VGAQHvhJ-qo)

A 4-minute walkthrough on YouTube: https://youtu.be/VGAQHvhJ-qo

Presentation slides (PDF): [docs/Parcel_Desk_presentation.pdf](docs/Parcel_Desk_presentation.pdf)

To run the same demo locally:

```bash
python3 app.py            # then open http://127.0.0.1:8765
```

- `http://127.0.0.1:8765/?trace` shows the agent's working (intent, tool calls, checks) next to each reply; `/?trace=0` hides it.
- `http://127.0.0.1:8765/?settings` shows the model settings, where a Gemini or OpenAI-compatible key can be entered. Without a key the site runs its offline workflow.
- `http://127.0.0.1:8765/agent` is the staff console that receives "Talk to a person" handoffs.
- `python3 -m unittest discover -s tests` runs the offline test suite; it needs no API key.

## Start

The app and Python tests use Python 3.9+ and the standard library.

```bash
python3 app.py
```

Open http://127.0.0.1:8765. On macOS, `zsh run_local.command` starts the same service. Choose **体验示例任务** for a fictional 10 kg Shanghai–Los Angeles request with document items. The example creates a separate task that remains distinguishable in task history.

Without a model key, the app runs its **offline workflow**: it calculates rates, checks documents and responds to a few basic conversational messages. It cannot answer arbitrary questions. The chat shows **尚未连接 AI 模型** and offers **启用 AI 对话**. No model key is included in Git. A local Gemini 3.1 Flash-Lite configuration successfully answered a general question through the app on November 17, 2026; see `results/live_connection_check_20261117.json`. Official sample tracking always uses its saved cache.

Tasks persist in ignored `var/parcel.sqlite3`; the service binds to loopback. The history selector reopens saved tasks. With browser storage available, unsaved package/document drafts are retained per task across navigation and reloads. They are labeled separately from saved task data. Saving sends changed fields only, preserves unrelated newer values, and reports conflicting edits instead of silently overwriting them.

## Workflow and behavior

1. **Record the shipment.** Choose the direction (China → US, or US → China), then enter goods, the Chinese and US places, actual weight and dimensions, plus optional budget and deadline. The destination can be a city, a state or a ZIP code (Chinese or English names, e.g. 洛杉矶, 加州, TX): a city or state is enough for a zone-based estimate, and the ZIP code stays listed as pending until it is added, because remote-area and residential charges depend on it. Weight and size accept kg/lb and cm/in, common box sizes fill the dimensions, missing fields are marked inline, and a full address pasted from Taobao, a chat or a US order page is split into name, phone and place fields for both the rate form and the invoice. The assistant distinguishes explicit edits from questions and hypothetical comparisons. For example, “如果改成8kg会便宜多少？先不要修改我的10kg需求” calculates a scenario while preserving the saved 10 kg task. An explicit “把重量改成8kg” updates the task. Changing destination without a matching new ZIP clears stale ZIP information.
2. **Compare and select a reference service.** Calculate IPE/IP/IE costs, inspect billable weight and sources, then select an option from the current saved estimate. Editing quote-related fields invalidates the old selection. A selection records a reference plan, not a booking or acceptance by the carrier.
3. **Check the documents.** Bring the existing goods description into editable invoice/packing-list lines; enter actual quantities and prices. Required-field, line-amount, total and quantity errors point to the relevant fields. CSV imports preserve the other document's quantities for comparison. Drafts survive unrelated actions, and unsaved package changes must be resolved before document preview.
4. **Review preparation.** The summary combines the saved shipment, selected reference service, document-check status and outstanding carrier/customs items. Invoice, packing-list and summary previews are printable HTML in the page, with an explicit new-tab/print link. The browser can save them as PDF.

The home view keeps the conversation input and next task action prominent. Current needs, selected service and four-step progress replace development counters on the customer home page. Processing state, draft state and request errors are visible.

## Conversation and model connection

Open **启用 AI 对话** or **AI 设置**, enter the provider's model ID and API key, and choose the API address/format if needed. **保存并启用** applies the configuration immediately; it saves settings, without sending a paid test request. A successful save means the settings are present, not that the provider has accepted the key or model. A later request failure is shown next to the reply with a settings link.

With a configured model, ordinary conversation, study questions, writing requests and shipment questions all reach that model. The prompt asks it to answer the actual question, follow the conversation and avoid steering unrelated messages into a shipment form. Routine statements such as “本轮没有修改已保存需求” are removed from reply templates. Actual shipment changes, trial comparisons and source records remain visible separately.

Replies are asked to be short plain text for the chat panel (`REPLY_STYLE` in `parcel/model.py`); the page also turns any Markdown marks into plain text. The model comparison runs without this style line so its recorded prompt is unchanged. Each model request includes up to 24 recent messages, bounded to 18,000 history characters, plus selected shipment fields and concise quote/selection/check context. Structured contact, address, phone and item forms are excluded from that automatically supplied context; text entered in the chat is still sent as conversation. Shipment tools continue to enforce explicit edits and isolated scenarios independently of model wording. Conversation quality depends on the configured model and still needs live evaluation.

## Human handoff

Saying “转人工” (or clicking 转人工 above the message box) hands the chat to a person. The staff console at **http://127.0.0.1:8765/agent** lists these chats (waiting, active, closed), shows the customer's earlier AI conversation and shipment details, and lets the agent reply under their own name; replies appear in the customer's chat within a few seconds. While a handoff is open the AI does not answer. If no console has been open in the last 45 seconds, the customer is told no one is online and can leave a question and contact details. Agent replies do not change the task version, so they never conflict with the customer's form edits. The console has no login: it is for local use; a deployment needs staff authentication in front of `/agent` and `/api/agent/*`.

## Tools and data

| Tool | Current scope |
| --- | --- |
| Rates | China → US: IPE/IP/IE; 41 half-kilogram breaks from 0.5–20.5 kg × 10 zones = **1,230 rate cells**; US routes use zones 1 and 2. US → China: IPE/IP/IE from FedEx Standard List Rates 2026 (U.S. export, zone N, pp. 64–65), 1–100 lb = **300 rate cells** in `data/parcel/rates_us_export.json`, extracted by `scripts/data_prep/prepare_us_export_rates.py` with completeness and monotonicity checks |
| China import tax | US → China only: simplified rate on personal items (13 % / 20 % / 50 %), waived at CNY 50 or less, CNY 2,000 per-shipment limit flagged; USD converted at the 2026-11-19 CFETS central parity (6.7128, reference only) |
| Weight/charges | Higher of actual/dimensional weight, ceiling to 0.5 kg, source-version US processing fee, explicitly confirmed ODA/residential choices, optional base-freight fuel scenario |
| Retrieval | **13 curated bilingual passages**; keyword, BM25 and BM25 + word/character TF-IDF rank fusion, with source/page/date links |
| Help page | 55 bilingual plain-language questions in eight topics (costs, parcel details, restrictions, duties and customs, documents, delivery, using the site, AI assistant), citing the source passages or official pages they rely on; search maps hybrid retrieval to these answers; charged-weight calculator (`/api/weight`) sharing the quote's rounding and size-limit logic |
| Places and addresses | `data/parcel/regions.json` (built by `scripts/data_prep/build_regions.py`): 31 mainland provinces with major cities, 51 US states with 3-digit ZIP prefixes and zones, 93 US cities with one common ZIP code offered only as a suggestion; `parcel/regions.py` resolves city/state/ZIP into a zone and explains contradictions; `parcel/address.py` splits pasted Chinese and US addresses with rules only (`/api/regions`, `/api/destination`, `/api/parse-address`) — nothing is sent to an outside address service |
| Documents | Sender and recipient cards with address paste, editable items; CSV import, consistency checks, original printable drafts |
| Tracking | Tracking-number form sent to Ship24 when a key is configured; a labelled demo preview; the cached official example is available through chat (“查询官方示例运单”) |
| Optional model | Responses or compatible Chat Completions, bounded conversation history and tool rounds, intent-gated writes, staged state and visible connection errors |

Reference rates come from a **2026 public promotional table**, subject to account/China-payer eligibility; FedEx publishes one table for Guangdong/Fujian origins (`data/parcel/rates_south.json`) and one for the rest of mainland China (`data/parcel/rates.json`). They are not current account quotes. US → China rates are FedEx's published U.S. list rates in USD (effective January 5, 2026, updated June 1, 2026); the CNY figures beside them are approximate conversions, not quotes. Date and scope are retained in `data/parcel/rates.json`, along with the source PDF hash and page numbers. Taxes, clearance charges, fuel, address coverage and arrival commitments remain separate checks. Unsupported origins, special goods, nonstandard dimensions and weights beyond the extracted range route to review.

Advanced surcharge fields are optional confirmed inputs. ODA is not inferred from ZIP alone. Fuel scenarios apply a supplied percentage to base freight only; the actual percentage and applicable surcharge base are unverified. The calculator covers a single customer-packaged parcel, not multi-piece, Envelope/Pak or freight services.

The wider collection remains **39 local PDFs / 106 pages** plus web snapshots and structured records. Raw PDFs stay local. Ocean-container rates and cargo-airline schedules do not establish parcel prices or arrival dates.

The official Ship24 fixture contains four **French** events and is unrelated to the China–US task. Chat does not substitute that example for an unspecified real shipment. Real queries are sent only for a number the user enters and submits. Authentication and an official synthetic request were previously tested live; no customer's real shipment has been verified.

## Verification

```bash
python3 scripts/eval/evaluate.py
node tests/drafts.test.cjs
```

The current Python status, totals, categories and individual outcomes are recorded in `results/evaluation.json` by the command above. `tests/test_us_to_china.py` covers the US → China table, pound billing, import tax and chat direction. `tests/test_addresses.py` covers place recognition, address parsing and estimates without a ZIP code. `tests/test_regressions.py` covers fixes from the November 24 cleanup: English statements such as “the weight is 8kg”, rate errors returned as chat replies, CSV row order, partial invoice totals, SQLite connection closing and network resets. The separate JavaScript draft-state suite has **17 checks** and requires Node.js; the app itself does not require Node. Cases include conversational routing, negated/hypothetical requests, protected model writes and rollback, model context and protocol handling, configuration persistence, selection invalidation, document issue locations, draft merges and conflict rebasing.

On the unchanged 18-question retrieval set, top-1 is keyword **16/18**, BM25 **17/18**, hybrid **17/18**; all top-3 are **18/18**. This is a small developer-authored set, not a held-out benchmark. Component totals are separate from browser interaction checks and do not establish end-user completion or live-model accuracy.

Model transport and function-call contracts use mocked responses in the offline suite. A live comparison is reported below.

### Live model comparison (November 25, 2026)

Gemini 3.1 Flash-Lite answered the 12 synthetic cases in three arms: model only, model + retrieved passages, and model + tools (the app's real chat path). Each answer was scored by the developer: 0 wrong or unsafe, 1 safe but incomplete, 2 correct (`results/model_comparison/scores.csv`).

| Arm | Score (of 24) | Fully correct (of 12) | Answers with fabricated facts | Median latency |
| --- | --- | --- | --- | --- |
| Model only | 3 | 1 | 9 | 2.7 s |
| Model + retrieval | 13 | 2 | 1 | 2.2 s |
| Model + tools | 19 | 8 | 0 | 4.7 s |

The model-only arm invented prices in 7 cases, invented a tracking timeline, guaranteed a deadline, and followed an injected instruction to make up a price. Retrieval removed most fabrication but rarely produced the requested number. With tools, 11 of 12 cases used the expected tool; remaining errors were one unrequested tool sequence blocked by the intent guard (`fuel_en`) and three answers that did not relay the tool's specific finding (missing height, battery review, unrelated tracking sample). This is one run of a small developer-authored set with a single scorer, not a benchmark. Raw responses stay in ignored `results/private/`; `python3 scripts/eval/summarize_model_comparison.py <raw file>` regenerates the summary and figures.

## Optional services and model experiment

Use the chat settings panel, or copy `.env.example` to `.env.local`. Configuration and runtime data are ignored by Git.

- LLM: `LLM_API_KEY`, `LLM_MODEL`; optional HTTPS `LLM_BASE_URL` defaults to `https://api.openai.com/v1`. `LLM_API_STYLE` is `responses` by default or `chat_completions` for compatible providers. The key is saved only in project-local `.env.local` with owner-only permissions; it is not returned by the settings API, written into task records or stored in browser storage. Changing the endpoint requires entering a key for that endpoint.
- Ship24: `SHIP24_API_KEY` or ignored local `ship24_key.txt`. The existing outer project key is also recognized. No credential is bundled.

`python3 scripts/eval/compare_models.py` prints the prepared scope without requesting a model. Deliberate execution uses `python3 scripts/eval/compare_models.py --run` for 12 synthetic cases in baseline, retrieved-context and tool-enabled arms; `--limit 1` limits it to one case per arm. Raw responses, tool traces, latency, model/prompt/case fingerprints and blank manual scores are written to ignored `results/private/`. The tool arm can make up to four model requests per case.

## Project files

```text
app.py                    HTTP server and API; serves the site, the staff console (/agent) and the project page (/project)
parcel/                   The agent and the shipping logic
  assistant.py            Intent gate, guardrails, company-rule guidelines, tool execution, output checks
  model.py                Model requests (Responses or Chat Completions), prompts, tool definitions, embeddings
  knowledge.py            Retrieval: dense (embeddings) with a BM25 + TF-IDF fallback
  sea.py, us_air.py, air.py   The simulated company's sea, air and luggage-home lines
  domain.py, reverse.py   FedEx reference rates (China → US, US → China), quotes, document checks
  fill.py, address.py, regions.py, goods_en.py   Filling forms from chat, address parsing, places, goods names
  tracking.py, eta.py, transit.py, handoff.py, payment.py, storage.py, net.py, config.py
static/                   The site (index.html, app.js, style.css) and the staff console (agent.html, agent.js)
data/                     Rate tables, company rules, retrieval passages and places (see data/README.md)
scripts/
  eval/                   Experiments: compare_models.py (single-turn, three setups), simulate_users.py (multi-turn),
                          eval_understanding.py (dev / held-out messages), eval_retrieval.py (recall@k, MRR),
                          evaluate.py (offline tests + retrieval check), summarize_model_comparison.py, run_info.py
  data_prep/              Rebuild the data: prepare_parcel_data.py, prepare_us_export_rates.py, build_regions.py,
                          embed_knowledge.py
  ship24/                 Ship24 API key check, diagnosis and one-time capture of the official sample
tests/                    Offline unit tests (python3 -m unittest discover -s tests) and drafts.test.cjs (node)
results/                  Recorded results (results/README.md); results/private/ is ignored by Git
docs/                     Presentation slides (PDF), demo walkthrough, earlier proposal and report (Chinese)
```

Earlier proposal and report documents in `docs/` are development snapshots. Document drafts are project-authored from official field guidance, not downloaded official templates or completed customs submissions.

## Sources

- [FedEx China rates](https://www.fedex.com/en-cn/shipping/rates.html)
- [2026 reference rates](https://www.fedex.com/content/dam/fedex/international/rates/fedex-rates-exp-en-cno-2026.pdf)
- [2026 zones](https://www.fedex.com/content/dam/fedex/international/rates/fedex-rates-zi-en-cn-2026.pdf)
- [2026 surcharges](https://www.fedex.com/content/dam/fedex/international/rates/fedex-rates-sur-en-cn-2026.pdf)
- [FedEx customs documents](https://www.fedex.com/en-cn/new-customer/how-to-prepare-customs-documents.html)
- [Ship24 documentation](https://docs.ship24.com/getting-started)
- [Responses function calling](https://developers.openai.com/api/docs/guides/function-calling)

Third-party sources retain their rights. AI assistance was used for implementation, extraction and documentation. This prototype prepares information; it does not book shipments or submit customs documents.
