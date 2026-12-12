#!/usr/bin/env python3
"""
Duplicheck + Regional CSV Export
=================================
Post-processing script for SFMC domain scanner results.

Features:
- Deduplicates by root domain (duplicheck)
- Categorizes by region using RDAP country + TLD heuristics
- Outputs clean CSV with regional breakdown
- Prints stats: total, by region, duplicates removed

Usage:
  python3 export_leads.py                    # default: results.json → leads_export.csv
  python3 export_leads.py -i results.json    # custom input
  python3 export_leads.py --stats-only       # just show stats, no export
"""

import argparse
import csv
import json
import os
import sys
from collections import Counter
from datetime import datetime


# ──────────────────────────────────────────────────────────
# REGIONAL CLASSIFICATION
# ──────────────────────────────────────────────────────────

# TLD → country mapping
TLD_COUNTRY = {
    # US domains
    ".com": "US", ".net": "US", ".org": "US", ".edu": "US", ".gov": "US",
    ".mil": "US", ".us": "US",
    # UK domains
    ".uk": "UK", ".co.uk": "UK", ".org.uk": "UK", ".ac.uk": "UK",
    ".gov.uk": "UK", ".me.uk": "UK",
    # India domains
    ".in": "IN", ".co.in": "IN", ".gov.in": "IN", ".ac.in": "IN",
    ".edu.in": "IN", ".res.in": "IN",
    # Singapore domains
    ".sg": "SG", ".com.sg": "SG", ".gov.sg": "SG", ".edu.sg": "SG",
    # UAE domains
    ".ae": "AE", ".co.ae": "AE", ".gov.ae": "AE",
    # Other common TLDs
    ".de": "DE", ".fr": "FR", ".jp": "JP", ".cn": "CN", ".au": "AU",
    ".ca": "CA", ".br": "BR", ".it": "IT", ".es": "ES", ".nl": "NL",
    ".ch": "CH", ".se": "SE", ".no": "NO", ".dk": "DK", ".fi": "FI",
    ".ie": "IE", ".nz": "NZ", ".za": "ZA", ".mx": "MX", ".kr": "KR",
    ".ru": "RU", ".pl": "PL", ".at": "AT", ".be": "BE", ".pt": "PT",
}

# RDAP country strings → normalized code
RDAP_COUNTRY_MAP = {
    "united states": "US", "us": "US", "usa": "US", "u.s.": "US",
    "united kingdom": "UK", "uk": "UK", "gb": "UK", "great britain": "UK",
    "england": "UK", "scotland": "UK", "wales": "UK",
    "india": "IN", "in": "IN",
    "singapore": "SG", "sg": "SG",
    "united arab emirates": "AE", "uae": "AE", "ae": "AE",
    "germany": "DE", "de": "DE",
    "france": "FR", "fr": "FR",
    "japan": "JP", "jp": "JP",
    "china": "CN", "cn": "CN",
    "australia": "AU", "au": "AU",
    "canada": "CA", "ca": "CA",
}

# Region groupings
REGION_MAP = {
    "US": "US/UK",
    "UK": "US/UK",
    "SG": "Singapore",
    "IN": "India",
    "AE": "UAE",
}


def classify_country(record: dict) -> str:
    """Determine country code from RDAP data + TLD heuristics."""
    # 1. Try RDAP country first (most accurate)
    rdap_country = (record.get("country") or "").strip().lower()
    if rdap_country and rdap_country in RDAP_COUNTRY_MAP:
        return RDAP_COUNTRY_MAP[rdap_country]

    # 2. Fall back to TLD-based detection
    domain = record.get("domain", "")
    # Check multi-part TLDs first (e.g., .co.uk, .com.sg)
    for tld, country in sorted(TLD_COUNTRY.items(), key=lambda x: -len(x[0])):
        if domain.endswith(tld):
            return country

    # 3. Default: assume US for .com/.net/.org (most SFMC users are US-based)
    return "US"


def classify_region(country_code: str) -> str:
    """Map country code to target region."""
    return REGION_MAP.get(country_code, "Other")


def root_domain(d: str) -> str:
    """Extract root domain from subdomain."""
    # Handle multi-level TLDs
    multi_tlds = [".co.uk", ".org.uk", ".ac.uk", ".gov.uk", ".co.in",
                  ".gov.in", ".ac.in", ".com.sg", ".gov.sg", ".co.ae"]
    for tld in multi_tlds:
        if d.endswith(tld):
            parts = d.split(".")
            tld_parts = tld.lstrip(".").split(".")
            if len(parts) > len(tld_parts):
                return ".".join(parts[-(len(tld_parts) + 1):])
            return d

    parts = d.split(".")
    return ".".join(parts[-2:]) if len(parts) >= 2 else d


# ──────────────────────────────────────────────────────────
# DUPLICHECK
# ──────────────────────────────────────────────────────────

def deduplicate(records: list[dict]) -> tuple[list[dict], int]:
    """
    Deduplicate records by root domain.
    Returns (deduped_list, num_duplicates_removed).
    """
    seen: dict[str, dict] = {}
    for rec in records:
        root = root_domain(rec.get("domain", ""))
        if root not in seen:
            seen[root] = rec
        else:
            # Keep the one with more info (company > no company, NS > CNAME)
            existing = seen[root]
            score_new = (1 if rec.get("company") else 0) + (1 if rec.get("detection") == "ns" else 0)
            score_old = (1 if existing.get("company") else 0) + (1 if existing.get("detection") == "ns" else 0)
            if score_new > score_old:
                seen[root] = rec

    deduped = list(seen.values())
    return deduped, len(records) - len(deduped)


# ──────────────────────────────────────────────────────────
# EXPORT
# ──────────────────────────────────────────────────────────

def export_csv(records: list[dict], output_file: str):
    """Export deduplicated, classified records to CSV."""
    with open(output_file, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow([
            "domain", "root_domain", "country", "region",
            "detection_type", "cname_target", "ip",
            "company", "registrar"
        ])

        for rec in sorted(records, key=lambda x: (x.get("_region", ""), x.get("domain", ""))):
            writer.writerow([
                rec.get("domain", ""),
                rec.get("_root", ""),
                rec.get("_country", ""),
                rec.get("_region", ""),
                rec.get("detection", rec.get("type", "")),
                rec.get("cname_target", rec.get("target", "")) or "",
                rec.get("ip", ""),
                rec.get("company", "") or "",
                rec.get("registrar", "") or "",
            ])


def print_stats(records: list[dict], dupes_removed: int, total_raw: int):
    """Print detailed statistics."""
    region_counts = Counter(r.get("_region", "Other") for r in records)
    country_counts = Counter(r.get("_country", "??") for r in records)
    detection_counts = Counter(r.get("detection", r.get("type", "?")) for r in records)

    total = len(records)

    print("\n" + "=" * 60)
    print("  SFMC Lead Export — Statistics")
    print("=" * 60)

    print(f"\n  📊 Overview")
    print(f"  {'Raw records:':<30} {total_raw:>8,}")
    print(f"  {'Duplicates removed:':<30} {dupes_removed:>8,}")
    print(f"  {'Unique companies:':<30} {total:>8,}")

    print(f"\n  🌍 Region Breakdown")
    print(f"  {'─' * 45}")
    target_pct = {"US/UK": 70, "Singapore": 15, "India": 15}
    for region in ["US/UK", "Singapore", "India", "UAE", "Other"]:
        count = region_counts.get(region, 0)
        pct = (count / total * 100) if total > 0 else 0
        target = target_pct.get(region, "—")
        bar = "█" * int(pct / 2)
        print(f"  {region:<15} {count:>6,}  ({pct:5.1f}%)  {bar}  target: {target}%")

    print(f"\n  🏳️ Top Countries")
    print(f"  {'─' * 45}")
    for country, count in country_counts.most_common(15):
        pct = (count / total * 100) if total > 0 else 0
        print(f"  {country:<8} {count:>6,}  ({pct:5.1f}%)")

    print(f"\n  🔍 Detection Method")
    print(f"  {'─' * 45}")
    for method, count in detection_counts.most_common():
        pct = (count / total * 100) if total > 0 else 0
        method_label = method.upper() if method else "?"
        print(f"  {method_label:<10} {count:>6,}  ({pct:5.1f}%)")

    print(f"\n{'=' * 60}\n")


# ──────────────────────────────────────────────────────────
# MAIN
# ──────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="Duplicheck + Regional CSV Export")
    parser.add_argument("-i", "--input", default="results.json", help="Input JSON file (default: results.json)")
    parser.add_argument("-o", "--output", default="leads_export.csv", help="Output CSV file (default: leads_export.csv)")
    parser.add_argument("--stats-only", action="store_true", help="Show stats only, no export")
    args = parser.parse_args()

    if not os.path.exists(args.input):
        print(f"[!] Input file not found: {args.input}")
        print(f"    Run ns_domain_finder.py first to generate results.")
        sys.exit(1)

    # Load results
    with open(args.input) as f:
        data = json.load(f)

    records = data.get("records", [])
    if not records:
        print("[!] No records found in input file.")
        sys.exit(1)

    total_raw = len(records)
    print(f"[*] Loaded {total_raw:,} records from {args.input}")

    # Step 1: Duplicheck
    records, dupes_removed = deduplicate(records)
    print(f"[*] Duplicheck: {dupes_removed:,} duplicates removed → {len(records):,} unique")

    # Step 2: Classify country & region
    for rec in records:
        rec["_country"] = classify_country(rec)
        rec["_region"] = classify_region(rec["_country"])
        rec["_root"] = root_domain(rec.get("domain", ""))

    # Step 3: Print stats
    print_stats(records, dupes_removed, total_raw)

    # Step 4: Export CSV
    if not args.stats_only:
        export_csv(records, args.output)
        print(f"[+] Exported {len(records):,} leads → {args.output}")
        print(f"[+] Ready for lead processing pipeline")


if __name__ == "__main__":
    main()
