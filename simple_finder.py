#!/usr/bin/env python3
"""
Simple ExactTarget NS Finder - Fixed version.
"""

import asyncio
import json
import re
import sys
import time
import warnings
from datetime import datetime

warnings.filterwarnings("ignore")

import aiodns

# Targets
TARGET_NS = {"ns1.exacttarget.com", "ns2.exacttarget.com", "ns3.exacttarget.com", "ns4.exacttarget.com"}
CNAME_TARGETS = (".exacttarget.com", ".et.exacttarget.com", ".sfmc-content.com", ".mc.exacttarget.com", ".exacttarget.net")

# Prefixes
PREFIXES = ["mail", "email", "e", "em", "send", "click", "track", "go", "info", "news", "reply", "bounce", "mkt", "marketing"]

CONCURRENT = 400
found = []
found_lock = asyncio.Lock()

# Domain validation
VALID_DOMAIN = re.compile(r'^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$')


def is_valid(d):
    if not d or len(d) > 253 or '..' in d or d.startswith('.') or d.endswith('.'):
        return False
    return bool(VALID_DOMAIN.match(d))


async def check_domain(resolver, domain):
    """Check NS then CNAME if needed."""
    if not is_valid(domain):
        return None

    # Check NS first
    try:
        ans = await resolver.query(domain, "NS")
        ns_set = {str(r).rstrip(".").lower() for r in ans}
        if ns_set & TARGET_NS:
            try:
                a_ans = await resolver.query(domain, "A")
                return {"domain": domain, "ip": str(a_ans[0]), "type": "NS"}
            except:
                pass
    except:
        pass

    # Check CNAME
    try:
        ans = await resolver.query(domain, "CNAME")
        target = str(ans.cname).rstrip(".").lower()
        if any(target.endswith(t) for t in CNAME_TARGETS):
            try:
                a_ans = await resolver.query(domain, "A")
                return {"domain": domain, "ip": str(a_ans[0]), "type": "CNAME", "target": target}
            except:
                pass
    except:
        pass

    return None


async def worker(resolver, queue, progress, total):
    global found
    while True:
        domain = await queue.get()
        if domain is None:
            queue.task_done()
            break

        try:
            result = await check_domain(resolver, domain)
            if result:
                async with found_lock:
                    found.append(result)
                    print(f"\n  ✓ [{result['type']}] {result['domain']} -> {result['ip']}")
        except Exception:
            pass

        progress[0] += 1
        queue.task_done()


async def main(domains_file=None, tranco_n=0):
    print("=" * 60)
    print("  ExactTarget NS Finder")
    print("=" * 60)

    domains = set()

    # Add seed domains (known ExactTarget users)
    SEED_DOMAINS = [
        "target.com", "walmart.com", "bestbuy.com", "gap.com", "macys.com",
        "nordstrom.com", "kohls.com", "homedepot.com", "lowes.com", "costco.com",
        "wayfair.com", "chewy.com", "petco.com", "petsmart.com",
        "potterybarn.com", "crateandbarrel.com", "westelm.com",
        "victoriassecret.com", "bathandbodyworks.com", "sephora.com", "ulta.com",
        "ikea.com", "staples.com", "officedepot.com",
        "qvc.com", "overstock.com", "etsy.com", "ebay.com", "zappos.com",
        "chase.com", "bankofamerica.com", "wellsfargo.com", "citibank.com",
        "capitalone.com", "discover.com", "amex.com",
        "barclays.com", "hsbc.com", "fidelity.com", "schwab.com", "vanguard.com",
        "paypal.com", "intuit.com",
        "salesforce.com", "microsoft.com", "adobe.com", "oracle.com", "sap.com",
        "ibm.com", "hp.com", "dell.com", "cisco.com", "nvidia.com",
        "atlassian.com", "dropbox.com", "box.com", "docusign.com", "zoom.us",
        "servicenow.com", "workday.com", "okta.com",
        "shopify.com", "godaddy.com", "hubspot.com",
        "att.com", "verizon.com", "tmobile.com", "comcast.com",
        "hulu.com", "spotify.com",
        "marriott.com", "hilton.com", "hyatt.com", "ihg.com",
        "airbnb.com", "booking.com", "hotels.com", "expedia.com",
        "tripadvisor.com", "kayak.com", "delta.com", "united.com", "aa.com",
        "southwest.com", "jetblue.com",
        "cvs.com", "walgreens.com", "pfizer.com",
        "mcdonalds.com", "starbucks.com", "chipotle.com", "dominos.com",
        "cocacola.com", "pepsico.com", "nestle.com",
        "gm.com", "ford.com", "toyota.com", "honda.com", "bmw.com", "tesla.com",
        "statefarm.com", "progressive.com", "geico.com", "allstate.com",
        "ups.com", "fedex.com", "dhl.com",
        "sony.com", "samsung.com", "lg.com",
        "redcross.org", "aarp.org",
    ]
    domains.update(SEED_DOMAINS)
    print(f"  Added {len(SEED_DOMAINS)} seed domains")

    if domains_file:
        with open(domains_file) as f:
            for line in f:
                d = line.strip().lower()
                if d and not any(c.isdigit() for c in d) and is_valid(d):
                    domains.add(d)
        print(f"  Loaded {len(domains):,} domains from file")

    if tranco_n > 0:
        print(f"  Downloading Tranco top {tranco_n:,}...")
        import requests
        import io
        import zipfile
        try:
            r = requests.get("https://tranco-list.eu/top-1m.csv.zip", timeout=60)
            zf = zipfile.ZipFile(io.BytesIO(r.content))
            csv = zf.read(zf.namelist()[0]).decode()
            count = 0
            for line in csv.splitlines():
                parts = line.split(",")
                if len(parts) >= 2:
                    d = parts[1].strip().lower()
                    if d and not any(c.isdigit() for c in d) and is_valid(d):
                        domains.add(d)
                        count += 1
                        if count >= tranco_n:
                            break
            print(f"  Added {count:,} from Tranco")
        except Exception as e:
            print(f"  Tranco failed: {e}")

    if not domains:
        print("No domains!")
        return

    candidates = [f"{p}.{d}" for d in sorted(domains) for p in PREFIXES]
    # Filter candidates
    candidates = [c for c in candidates if is_valid(c)]
    print(f"\n  {len(candidates):,} candidates\n")

    resolver = aiodns.DNSResolver()
    resolver.nameservers = ["1.1.1.1", "8.8.8.8", "9.9.9.9"]

    queue = asyncio.Queue()
    for c in candidates:
        await queue.put(c)

    progress = [0]
    start = time.time()

    workers_list = [asyncio.create_task(worker(resolver, queue, progress, len(candidates))) for _ in range(CONCURRENT)]

    # Monitor
    while not queue.empty():
        done = progress[0]
        total = len(candidates)
        rate = done / (time.time() - start) if done > 0 else 0
        eta = (total - done) / rate / 60 if rate > 0 else 0
        print(f"\r  {done:,}/{total:,} | {rate:.0f}/s | ETA: {eta:.0f}min | Found: {len(found)}", end="", flush=True)
        await asyncio.sleep(1)

    await queue.join()
    for _ in range(CONCURRENT):
        await queue.put(None)
    await asyncio.gather(*workers_list)

    elapsed = time.time() - start
    print(f"\n\n  Done! {len(found)} found in {elapsed/60:.1f}min ({len(candidates)/elapsed:.0f}/s)")

    if found:
        with open("results.json", "w") as f:
            json.dump({"generated": datetime.now().isoformat(), "total": len(found), "records": found}, f, indent=2)
        print(f"  Saved to results.json")


if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument("--file", help="Domains file")
    p.add_argument("--tranco", type=int, default=0, help="Tranco top N")
    args = p.parse_args()

    if not args.file and args.tranco == 0:
        print("Usage: python3 simple_finder.py --file custom_domains.txt")
        print("       python3 simple_finder.py --tranco 500000")
        sys.exit(1)

    asyncio.run(main(args.file, args.tranco))
