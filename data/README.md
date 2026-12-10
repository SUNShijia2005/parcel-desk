# Data

Everything the app reads at run time is in `data/parcel/`; `data/ship24/` holds one cached tracking response.

| File | What it is | Used by |
| --- | --- | --- |
| `parcel/sea_company.json` | The simulated company's China → US sea lines: zones, price tiers, goods rules, compensation (real forwarder price list, company name removed) | `code/parcel/sea.py` |
| `parcel/us_air_company.json` | The simulated company's China → US air lines (express and dedicated line) | `code/parcel/us_air.py` |
| `parcel/air_return.json` | Luggage home by air, US → China: lines, box rules, insurance, compensation | `code/parcel/air.py` |
| `parcel/rates.json`, `parcel/rates_south.json` | FedEx 2026 China export rates (IPE/IP/IE, 0.5–20.5 kg × 10 zones), shown as a reference price | `code/parcel/domain.py` |
| `parcel/rates_us_export.json` | FedEx US export rates to China, the reference for luggage home | `code/parcel/reverse.py` |
| `parcel/regions.json` | Chinese provinces and cities, US states, cities and ZIP prefixes | `code/parcel/regions.py` |
| `parcel/knowledge.json` | 13 bilingual rule passages for retrieval, each with its source | `code/parcel/knowledge.py` |
| `parcel/knowledge_embeddings.json` | Stored embeddings of those passages (gemini-embedding-001), rebuilt by `code/scripts/data_prep/embed_knowledge.py` | `code/parcel/knowledge.py` |
| `parcel/help.json` | The Help page's questions and answers | `code/app.py` |
| `ship24/official_sample_delivered.json` | Ship24's official synthetic tracking number, captured once through the live API (account identifiers redacted) | `code/parcel/tracking.py` |

The rate files keep their source URL, effective date and SHA-256 of the source PDF. `code/scripts/data_prep/prepare_parcel_data.py` and `code/scripts/data_prep/prepare_us_export_rates.py` re-extract them from the PDFs; `code/scripts/data_prep/build_regions.py` rebuilds the region table.

Earlier reference collections gathered while choosing the project (air cargo schedules, ocean freight rates, sailing feasibility checks) were not used by the app and were removed on December 10, 2026; they remain in the Git history before that date.
