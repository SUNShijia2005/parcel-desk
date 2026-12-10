"""Extract factual rate rows from retained FedEx PDFs; preparation needs pypdf.

Run: python3 code/scripts/data_prep/prepare_parcel_data.py --source-dir /path/to/data/air_sources
     python3 code/scripts/data_prep/prepare_parcel_data.py --south-pdf /path/to/fedex-rates-exp-en-cns-2026.pdf
The first writes data/parcel/rates.json (China export, provinces other than Guangdong/Fujian);
the second writes data/parcel/rates_south.json (FedEx's separate Guangdong/Fujian table).
The running application itself uses only the Python standard library.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re

ZONES = list("ABCDEFGH") + ["1", "2"]
SERVICES = [("IPE", 1, "International Priority Express"), ("IP", 2, "International Priority"), ("IE", 4, "International Economy")]
OUT = Path(__file__).resolve().parents[3] / "data/parcel"


def extract_services(source):
    """Ordinary-parcel rows (0.5–20.5 kg × 10 zones) from pages 1, 2 and 4 of a FedEx China export PDF."""
    from pypdf import PdfReader
    reader = PdfReader(source)
    services = []
    for code, page, title in SERVICES:
        rows = {}
        for line in reader.pages[page - 1].extract_text(extraction_mode="layout").splitlines():
            values = re.findall(r"\d[\d,]*\.\d{2}", line)
            if len(values) != 11:
                continue
            weight = float(values[0])
            if .5 <= weight <= 20.5 and weight * 2 == int(weight * 2):
                # Envelope/Pak rows occur first. The later ordinary-parcel row wins.
                rows[weight] = dict(zip(ZONES, [float(v.replace(",", "")) for v in values[1:]]))
        expected = [i / 2 for i in range(1, 42)]
        if sorted(rows) != expected:
            raise ValueError(f"Incomplete {code} extraction: {len(rows)} weight rows")
        services.append({"code": code, "name": title, "source_page": page,
                         "rates": [{"weight_kg": w, "zones": rows[w]} for w in expected]})
    return services


def write(name, source, url, direction, services):
    output = {"currency": "CNY", "effective_from": "2026-01-05", "collected_on": "2026-11-06" if name == "rates.json" else "2026-11-26",
              "source_url": url, "source_sha256": hashlib.sha256(Path(source).read_bytes()).hexdigest(),
              "packaging": "customer packaging", "direction": direction,
              "rate_type": "published promotional reference; eligibility applies", "services": services}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / name).write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-dir", type=Path)
    parser.add_argument("--south-pdf", type=Path, help="FedEx 2026 China export rates for Guangdong & Fujian (…-cns-2026.pdf)")
    args = parser.parse_args()
    if not args.source_dir and not args.south_pdf:
        parser.error("give --source-dir, --south-pdf or both")
    if args.source_dir:
        source = args.source_dir / "raw/fedex_export_other_provinces.pdf"
        services = extract_services(source)
        reference = json.loads((args.source_dir / "public_rate_samples.json").read_text())
        for record in reference:
            if record["direction"] == "China export":
                assert services[1]["rates"][19]["zones"][record["zone"]] == record["base_transport_charge"]
        write("rates.json", source, "https://www.fedex.com/content/dam/fedex/international/rates/fedex-rates-exp-en-cno-2026.pdf",
              "China export excluding Guangdong/Fujian", services)
        print("rates.json: 3 services × 41 weights × 10 zones = 1230 rates; IP samples reconciled.")
    if args.south_pdf:
        services = extract_services(args.south_pdf)
        # Spot values read off the PDF's IP page (zone 2 = US outside the eight western states).
        ip = {r["weight_kg"]: r["zones"] for r in services[1]["rates"]}
        assert (ip[0.5]["1"], ip[6.0]["2"], ip[20.5]["2"]) == (516.0, 2413.0, 6748.0)
        write("rates_south.json", args.south_pdf, "https://www.fedex.com/content/dam/fedex/international/rates/fedex-rates-exp-en-cns-2026.pdf",
              "China export from Guangdong/Fujian", services)
        print("rates_south.json: 3 services × 41 weights × 10 zones = 1230 rates; IP spot values checked.")


if __name__ == "__main__":
    main()
