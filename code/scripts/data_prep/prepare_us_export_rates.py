"""Extract the U.S. export rates to zone N (mainland China) from FedEx Standard List Rates 2026.

Run: python3 code/scripts/data_prep/prepare_us_export_rates.py path/to/FedEx_Standard_List_Rates_2026.pdf
Needs the poppler `pdftotext` command. Reads printed pages 64–65 (PDF pages 65–66), checks that every
weight from 1 to 100 lb is present once and that each service's rates never fall as weight rises, and
writes data/parcel/rates_us_export.json.
"""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[3]  # the repository root
PDF_PAGES = [65, 66]  # printed page numbers 64 and 65
COLUMNS = ["IF", "IPE", "IP", "IE", "FICP"]  # International First, Priority Express, Priority, Economy, Connect Plus
ROW = re.compile(r"^\s*(\d{1,3})\s*(?:lbs?\.)?\s+((?:\$?\s*[\d,]+\.\d\d\s+){4}\$?\s*[\d,]+\.\d\d)")


def extract(pdf):
    rows = {}
    for page in PDF_PAGES:
        text = subprocess.run(["pdftotext", "-f", str(page), "-l", str(page), "-layout", str(pdf), "-"],
                              check=True, capture_output=True, text=True).stdout
        if "International package rates to zone N: U.S. export" not in text or "China" not in text:
            raise SystemExit(f"PDF page {page} is not the zone N (China) table.")
        for line in text.splitlines():
            match = ROW.match(line)
            if not match: continue
            weight = int(match.group(1))
            if weight in rows: raise SystemExit(f"Duplicate row for {weight} lb.")
            rows[weight] = [float(x.replace(",", "")) for x in re.findall(r"[\d,]+\.\d\d", match.group(2))]
    if sorted(rows) != list(range(1, 101)):
        raise SystemExit("Expected one row for every weight from 1 to 100 lb.")
    for index, code in enumerate(COLUMNS):
        if any(rows[w][index] < rows[w - 1][index] for w in range(2, 101)):
            raise SystemExit(f"{code} rates fall as weight rises; check the extraction.")
    return rows


def main():
    pdf = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "FedEx_Standard_List_Rates_2026.pdf"
    rows = extract(pdf)
    names = {"IPE": "FedEx International Priority Express", "IP": "FedEx International Priority",
             "IE": "FedEx International Economy"}
    data = {
        "title": "FedEx Standard List Rates (U.S. export to zone N, mainland China)",
        "source_url": "https://www.fedex.com/content/dam/fedex/us-united-states/services/FedEx_Standard_List_Rates_2026.pdf",
        "source_sha256": hashlib.sha256(pdf.read_bytes()).hexdigest(),
        "effective_from": "2026-01-05", "updated": "2026-06-01", "collected_on": "2026-11-26",
        "currency": "USD", "zone": "N", "source_pages": [64, 65],
        "weight_rule": "Each package weight is rounded up to the next whole pound; rates cover 1–100 lb, heavier shipments use multiweight pricing (p. 68).",
        "dimensional_rule": "Dimensional weight = length × width × height in inches (each rounded up) ÷ 139, rounded up to the next pound (FedEx Service Guide).",
        "services": [{"code": code, "name": names[code], "source_page": "64–65",
                      "rates": [{"weight_lb": w, "usd": rows[w][COLUMNS.index(code)]} for w in range(1, 101)]}
                     for code in ["IPE", "IP", "IE"]],
        "other_columns": {code: [rows[w][COLUMNS.index(code)] for w in range(1, 101)] for code in ["IF", "FICP"]},
    }
    out = ROOT / "data/parcel/rates_us_export.json"
    out.write_text(json.dumps(data, indent=1) + "\n")
    print("Wrote", out, "100 weights × 3 services; sha256", data["source_sha256"][:12])


if __name__ == "__main__":
    main()
