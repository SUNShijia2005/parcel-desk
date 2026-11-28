"""FedEx's own general transit-time statements per service, shown beside each reference rate.

These are typical business-day ranges, not a delivery promise for a specific address.
Sources (checked 2026-11-26):
- IP from mainland China to the US, 1–2 business days: FedEx newsroom, June 20, 2023,
  https://newsroom.fedex.com/newsroom/amea/fedex-enhances-international-priority-service-in-mainland-china
- IE from Asia Pacific to the US, 4–5 business days: FedEx newsroom, May 2, 2023,
  https://newsroom.fedex.com/newsroom/asia-english/fedex-boosts-international-delivery-capabilities-with-international-economy-services-in-asia-pacific
- IPE typically 1–3 business days with midday delivery; IP 1–3 and IE 4–6 business days to most
  locations: FedEx international shipping service pages.
"""

TRANSIT = {
    "cn_us": {
        "IPE": {"zh": "FedEx 称通常 1–3 个工作日，中午前送到", "en": "FedEx says usually 1–3 business days, by midday"},
        "IP": {"zh": "FedEx 称通常 1–2 个工作日，当天下班前送到", "en": "FedEx says usually 1–2 business days, by end of day"},
        "IE": {"zh": "FedEx 称通常 4–5 个工作日", "en": "FedEx says usually 4–5 business days"},
    },
    "us_cn": {
        "IPE": {"zh": "FedEx 称通常 1–3 个工作日，中午前送到", "en": "FedEx says usually 1–3 business days, by midday"},
        "IP": {"zh": "FedEx 称通常 1–3 个工作日", "en": "FedEx says usually 1–3 business days"},
        "IE": {"zh": "FedEx 称通常 4–6 个工作日", "en": "FedEx says usually 4–6 business days"},
    },
}


def transit(direction, service):
    """The typical transit text for a service code, or None when FedEx gives none."""
    return TRANSIT.get(direction, {}).get(service)
