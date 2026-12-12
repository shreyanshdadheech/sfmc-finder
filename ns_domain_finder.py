#!/usr/bin/env python3
"""
ExactTarget NS Customer Finder - Async Optimized Version
=========================================================
Finds companies whose email subdomains are delegated to
ExactTarget's nameservers (ns1-4.exacttarget.com).

Features:
- Async DNS resolution with aiodns + uvloop (3-5x faster)
- AUTO-RESUME: Just run the same command again after Ctrl+C
- Optimized for M1 8-core

Usage:
  python3 ns_domain_finder.py                        # seeds only (~1 min)
  python3 ns_domain_finder.py --tranco 20000         # + Tranco top-20k
  python3 ns_domain_finder.py --full                 # all sources (~6-10 hrs)
  python3 ns_domain_finder.py --full                 # (if interrupted, run again to resume)
  python3 ns_domain_finder.py --full --fresh         # start fresh, ignore checkpoint
"""

import argparse
import asyncio
import io
import json
import logging
import os
import re
import sys
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import csv

import aiohttp
import aiodns
import requests
import uvloop
import dns.message
import base64
from tqdm.asyncio import tqdm_asyncio

# uvloop is activated via uvloop.run() in main() instead of deprecated set_event_loop_policy

# Suppress "Future exception was never retrieved" from aiodns timeouts
logging.getLogger("asyncio").setLevel(logging.CRITICAL)

# Valid domain regex: labels are 1-63 chars of [a-z0-9-], not starting/ending with hyphen
_LABEL_RE = re.compile(r'^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$')

def is_valid_domain(domain: str) -> bool:
    """Check if domain is a well-formed DNS name."""
    if not domain or len(domain) > 253:
        return False
    labels = domain.rstrip(".").split(".")
    if len(labels) < 2:
        return False
    return all(_LABEL_RE.match(label) for label in labels)

# ──────────────────────────────────────────────────────────
# CONSTANTS
# ──────────────────────────────────────────────────────────

TARGET_NS = {
    "ns1.exacttarget.com",
    "ns2.exacttarget.com",
    "ns3.exacttarget.com",
    "ns4.exacttarget.com",
}

# 32 SFMC email subdomain prefixes (comprehensive coverage)
PREFIXES = [
    "mail", "email", "e", "em", "send", "click", "track", "go",
    "info", "news", "reply", "bounce", "mkt", "marketing",
    "notifications", "alerts", "offers", "promo", "updates",
    "messages", "engage", "t", "mailer", "em2",
    # Additional SFMC-common prefixes
    "links", "image", "view", "pages", "pub", "link", "r", "m",
]

# Enterprise seed domains
SEED_DOMAINS = [
    "target.com","walmart.com","bestbuy.com","gap.com","macys.com",
    "nordstrom.com","kohls.com","homedepot.com","lowes.com","costco.com",
    "wayfair.com","chewy.com","petco.com","petsmart.com",
    "potterybarn.com","crateandbarrel.com","westelm.com","williams-sonoma.com",
    "anthropologie.com","ae.com","abercrombie.com","hm.com","zara.com",
    "oldnavy.com","bananarepublic.com","jcrew.com","ralphlauren.com",
    "tommyhilfiger.com","calvinklein.com","underarmour.com","nike.com",
    "adidas.com","newbalance.com","vans.com","converse.com","timberland.com",
    "skechers.com","rei.com","patagonia.com","thenorthface.com",
    "victoriassecret.com","bathandbodyworks.com","sephora.com","ulta.com",
    "ikea.com","containerstore.com","staples.com","officedepot.com",
    "qvc.com","overstock.com","etsy.com","ebay.com","zappos.com",
    "tjx.com","rossstores.com","publix.com","kroger.com","sprouts.com",
    "wholefoodsmarket.com","aldi.com","burlington.com",
    "chase.com","bankofamerica.com","wellsfargo.com","citibank.com",
    "usbank.com","capitalone.com","discover.com","amex.com",
    "barclays.com","hsbc.com","fidelity.com","schwab.com","vanguard.com",
    "paypal.com","intuit.com","creditkarma.com","experian.com",
    "equifax.com","transunion.com","lendingtree.com","sofi.com",
    "ally.com","synchrony.com","goldmansachs.com","morganstanley.com",
    "blackrock.com","edwardjones.com","tiaa.org","massmutual.com",
    "americanexpress.com","mastercard.com","visa.com",
    "salesforce.com","microsoft.com","adobe.com","oracle.com","sap.com",
    "ibm.com","hp.com","dell.com","cisco.com","nvidia.com",
    "autodesk.com","zendesk.com","atlassian.com","dropbox.com","box.com",
    "docusign.com","zoom.us","servicenow.com","workday.com","okta.com",
    "datadog.com","splunk.com","paloaltonetworks.com","cloudflare.com",
    "twilio.com","klaviyo.com","braze.com","freshworks.com","intercom.com",
    "gainsight.com","qualtrics.com","hootsuite.com","meltwater.com",
    "shopify.com","squarespace.com","godaddy.com","veeva.com","coupa.com",
    "tableau.com","ringcentral.com","avaya.com","hubspot.com",
    "att.com","verizon.com","tmobile.com","comcast.com","charter.com",
    "cox.com","directv.com","hulu.com","spotify.com","pandora.com",
    "siriusxm.com","espn.com","foxsports.com","nbc.com","cbs.com",
    "cnn.com","foxnews.com","bbc.com","bloomberg.com","wsj.com",
    "nytimes.com","washingtonpost.com","forbes.com","fortune.com",
    "wired.com","cnet.com","condenast.com","hearst.com","meredith.com",
    "discovery.com","peacocktv.com","paramountplus.com","max.com",
    "marriott.com","hilton.com","hyatt.com","ihg.com","fourseasons.com",
    "bestwestern.com","wyndhamhotels.com","choicehotels.com","radisson.com",
    "airbnb.com","booking.com","hotels.com","expedia.com","priceline.com",
    "tripadvisor.com","kayak.com","delta.com","united.com","aa.com",
    "southwest.com","jetblue.com","alaskaair.com","frontier.com",
    "hertz.com","enterprise.com","avis.com","budget.com",
    "carnival.com","royalcaribbean.com","ncl.com",
    "cvs.com","walgreens.com","pfizer.com","jnj.com","abbvie.com",
    "merck.com","lilly.com","amgen.com","astrazeneca.com","novartis.com",
    "roche.com","sanofi.com","gsk.com","bayer.com","abbott.com",
    "medtronic.com","stryker.com","thermofisher.com",
    "uhc.com","aetna.com","cigna.com","humana.com","anthem.com",
    "clevelandclinic.org","mayoclinic.org","hcahealthcare.com","teladoc.com",
    "mcdonalds.com","starbucks.com","chipotle.com","dominos.com",
    "subway.com","wendys.com","burgerking.com","dunkindonuts.com",
    "yum.com","darden.com","olivegarden.com","panera.com","chilis.com",
    "applebees.com","crackerbarrel.com","texasroadhouse.com",
    "cocacola.com","pepsico.com","nestle.com","unilever.com",
    "kraftheinz.com","generalmills.com","kelloggs.com","mondelez.com",
    "pg.com","colgate.com","diageo.com","anheuser-busch.com",
    "gm.com","ford.com","toyota.com","honda.com","bmw.com",
    "mercedes-benz.com","audi.com","volkswagen.com","subaru.com",
    "hyundai.com","kia.com","volvo.com","lexus.com","tesla.com",
    "carmax.com","carvana.com","autonation.com","autotrader.com",
    "edmunds.com","kbb.com",
    "statefarm.com","progressive.com","geico.com","allstate.com",
    "nationwide.com","usaa.com","libertymutual.com","travelers.com",
    "chubb.com","aig.com","metlife.com","prudential.com","manulife.com",
    "sunlife.com","zurich.com","allianz.com",
    "coursera.org","udemy.com","chegg.com","pearson.com","wiley.com",
    "mit.edu","harvard.edu","stanford.edu","columbia.edu","purdue.edu",
    "rosettastone.com","duolingo.com","masterclass.com","skillshare.com",
    "deloitte.com","pwc.com","ey.com","kpmg.com","accenture.com",
    "mckinsey.com","bcg.com","bain.com","cognizant.com","infosys.com",
    "wipro.com","tcs.com","capgemini.com","mercer.com","aon.com",
    "ups.com","fedex.com","dhl.com","maersk.com","xpo.com",
    "flexport.com","chrobinson.com","dsv.com","expeditors.com",
    "vodafone.com","bt.com","sky.com","tesco.com","marksandspencer.com",
    "johnlewis.com","sainsburys.co.uk","orange.com","swisscom.ch",
    "bnpparibas.com","santander.com","bbva.com","lloydsbank.com",
    "natwest.com","standardchartered.com","sony.com","samsung.com",
    "lg.com","panasonic.com","fujitsu.com","hitachi.com",
    "redcross.org","unitedway.org","aarp.org","ymca.org","habitat.org",
    "heart.org","cancer.org","diabetes.org","nrdc.org","wwf.org",
    "genetrix.tech",
]

# Optimized DNS resolvers (8 for load distribution)
DNS_RESOLVERS = [
    "1.1.1.1", "1.0.0.1",      # Cloudflare
    "8.8.8.8", "8.8.4.4",      # Google
    "9.9.9.9", "149.112.112.112",  # Quad9
    "208.67.222.222", "208.67.220.220",  # OpenDNS
]

# Performance settings - auto-detect based on available RAM
import resource
try:
    _mem_gb = os.sysconf('SC_PAGE_SIZE') * os.sysconf('SC_PHYS_PAGES') / (1024**3)
except (ValueError, OSError):
    _mem_gb = 8  # fallback
if _mem_gb >= 14:  # Hetzner 16GB / beefy server
    MAX_CONCURRENT = 15000  # 1Gbps network can handle much more
    DNS_TIMEOUT = 1.2       # Slightly more generous — network is fast, avoid false timeouts
    RDAP_CONCURRENT = 200   # More RDAP parallelism
    CHUNK_SIZE = 20000      # Bigger chunks = less overhead
else:
    MAX_CONCURRENT = 5000
    DNS_TIMEOUT = 0.8
    RDAP_CONCURRENT = 100
    CHUNK_SIZE = 5000
OUTPUT_FILE = "results.json"
CSV_OUTPUT_FILE = "results.csv"
HTML_OUTPUT_FILE = "results.html"
CHECKPOINT_FILE = "checkpoint.json"
CHECKPOINT_INTERVAL = 45  # Save checkpoint every 45 seconds
PROXY_FILE = "proxyscrape_premium_http_proxies.txt"  # Proxy list

# DNS over HTTPS endpoints (for proxy support)
DOH_ENDPOINTS = [
    "https://cloudflare-dns.com/dns-query",
    "https://dns.google/dns-query",
    "https://dns.quad9.net/dns-query",
]

# CNAME patterns for SFMC detection
SFMC_CNAME_PATTERNS = (
    ".exacttarget.com",
    ".et.exacttarget.com",
    ".sfmc-content.com",
    ".exacttarget.net",
    ".salesforce.com",
    ".mc.exacttarget.com",
    ".marketingcloud.com",
    ".sfmc.marketingcloud.com",
)


# ──────────────────────────────────────────────────────────
# CHECKPOINT MANAGER
# ──────────────────────────────────────────────────────────

class CheckpointManager:
    """Manages checkpoint for resume functionality."""

    def __init__(self, path: str):
        self.path = path
        self.data = self._load()

    def _load(self) -> dict:
        if os.path.exists(self.path):
            try:
                with open(self.path) as f:
                    return json.load(f)
            except Exception:
                pass
        return {"scanned": [], "found": [], "last_index": 0}

    def save(self, scanned: set, found: list, last_index: int):
        self.data = {
            "scanned": list(scanned),
            "found": found,
            "last_index": last_index,
            "timestamp": datetime.now(tz=timezone.utc).isoformat()
        }
        tmp = self.path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(self.data, f)
        os.replace(tmp, self.path)

    def get_progress(self) -> tuple:
        return set(self.data.get("scanned", [])), self.data.get("found", []), self.data.get("last_index", 0)

    def clear(self):
        if os.path.exists(self.path):
            os.remove(self.path)


# ──────────────────────────────────────────────────────────
# RESULTS WRITER
# ──────────────────────────────────────────────────────────

class ResultsWriter:
    """Thread-safe incremental JSON + HTML writer."""

    def __init__(self, path: str, html_path: str = HTML_OUTPUT_FILE):
        self.path = path
        self.html_path = html_path
        self.lock = asyncio.Lock()
        self.records: list = []
        self._load_existing()

    def _load_existing(self):
        if os.path.exists(self.path):
            try:
                with open(self.path) as f:
                    data = json.load(f)
                    self.records = data.get("records", [])
            except Exception:
                pass

    async def append(self, record: dict) -> int:
        async with self.lock:
            seq = len(self.records) + 1
            record["seq"] = seq
            self.records.append(record)
            await self._write()
            return seq

    async def _write(self):
        out = {
            "generated_at": datetime.now(tz=timezone.utc).isoformat(),
            "target_ns": sorted(TARGET_NS),
            "records": self.records,
            "total": len(self.records),
        }
        loop = asyncio.get_event_loop()
        tmp = self.path + ".tmp"
        await loop.run_in_executor(None, lambda: self._sync_write(tmp, out))
        os.replace(tmp, self.path)
        # Update HTML
        html_tmp = self.html_path + ".tmp"
        await loop.run_in_executor(None, lambda: self._write_html(html_tmp, self.records))
        os.replace(html_tmp, self.html_path)

    def _sync_write(self, path: str, data: dict):
        with open(path, "w") as f:
            json.dump(data, f, indent=2)

    def _write_html(self, path: str, records: list):
        now = datetime.now(tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
        rows = ""
        for r in records:
            detection = r.get("detection", "").upper()
            badge = '<span class="badge ns">NS</span>' if detection == "NS" else '<span class="badge cname">CNAME</span>'
            domain = r.get("domain", "")
            root = ".".join(domain.split(".")[-2:]) if "." in domain else domain
            ip = r.get("ip") or "—"
            ns = ", ".join(r.get("ns") or []) or "—"
            cname = r.get("cname_target") or "—"
            company = r.get("company") or ""
            registrar = r.get("registrar") or "—"
            country = r.get("country") or "—"
            seq = r.get("seq", "")
            display_company = clean_company_name(company) if company else root
            rows += f"""        <tr>
          <td>{seq}</td>
          <td><a href="https://{root}" target="_blank" style="color: #38bdf8; text-decoration: none; font-weight: bold;">{display_company}</a></td>
          <td><a href="https://{root}" target="_blank" style="color: #7dd3fc;">{root}</a></td>
          <td><code>{domain}</code></td>
          <td>{badge}</td>
          <td><code>{ip}</code></td>
          <td><small>{ns}</small></td>
          <td><small>{cname}</small></td>
          <td>{country}</td>
        </tr>
"""

        html = f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>SFMC Domain Finder Results</title>
    <style>
        body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; background: #0f172a; color: #e2e8f0; margin: 0; padding: 20px; }}
        h1 {{ color: #38bdf8; }}
        table {{ border-collapse: collapse; width: 100%; margin-top: 20px; }}
        th, td {{ padding: 12px; text-align: left; border-bottom: 1px solid #334155; }}
        th {{ background: #1e293b; color: #94a3b8; }}
        tr:hover {{ background: #1e293b; }}
        code {{ background: #1e293b; padding: 2px 6px; border-radius: 4px; }}
        .badge {{ padding: 4px 8px; border-radius: 4px; font-size: 12px; font-weight: bold; }}
        .badge.ns {{ background: #059669; color: white; }}
        .badge.cname {{ background: #7c3aed; color: white; }}
        a {{ color: #38bdf8; }}
    </style>
</head>
<body>
    <h1>SFMC Domain Finder Results</h1>
    <p>Generated: {now} | Total: {len(records)} domains</p>
    <table>
        <tr>
            <th>#</th>
            <th>Company</th>
            <th>Root Domain</th>
            <th>Email Domain</th>
            <th>Type</th>
            <th>IP</th>
            <th>NS</th>
            <th>CNAME</th>
            <th>Country</th>
        </tr>
{rows}
    </table>
</body>
</html>
"""

        with open(path, "w") as f:
            f.write(html)

    def count(self) -> int:
        return len(self.records)


# ──────────────────────────────────────────────────────────
# PROXY MANAGER
# ──────────────────────────────────────────────────────────

class ProxyManager:
    """Rotating proxy manager - uses 10 at a time, rotates on failure."""

    def __init__(self, proxy_file: str, batch_size: int = 10):
        self.proxies: list[str] = []
        self.batch_size = batch_size
        self._index = 0
        self._batch_start = 0
        self._failed: set[int] = set()
        self._load_proxies(proxy_file)

    def _load_proxies(self, path: str):
        if os.path.exists(path):
            with open(path) as f:
                self.proxies = [line.strip() for line in f if line.strip() and ':' in line]
            print(f"  [PROXY] Loaded {len(self.proxies)} proxies (using {self.batch_size} at a time)")

    def get_proxy(self) -> str | None:
        """Get next proxy from current batch."""
        if not self.proxies:
            return None

        # Get current batch
        batch_end = min(self._batch_start + self.batch_size, len(self.proxies))

        # Find next non-failed proxy in batch
        for _ in range(self.batch_size):
            idx = self._index % (batch_end - self._batch_start) + self._batch_start
            self._index += 1
            if idx not in self._failed:
                return f"http://{self.proxies[idx]}"

        # All in batch failed, rotate to next batch
        self.rotate_batch()
        return self.get_proxy()

    def mark_failed(self, proxy: str):
        """Mark a proxy as failed."""
        proxy_host = proxy.replace("http://", "")
        if proxy_host in self.proxies:
            idx = self.proxies.index(proxy_host)
            self._failed.add(idx)

    def rotate_batch(self):
        """Rotate to next batch of proxies."""
        self._batch_start = (self._batch_start + self.batch_size) % len(self.proxies)
        self._index = 0
        self._failed.clear()
        print(f"  [PROXY] Rotated to batch starting at #{self._batch_start}")

    @property
    def count(self) -> int:
        return len(self.proxies)


# ──────────────────────────────────────────────────────────
# ASYNC DNS CHECKER
# ──────────────────────────────────────────────────────────

class AsyncDNSChecker:
    """High-performance async DNS checker with optional DoH proxy support."""

    def __init__(self, proxy_manager: ProxyManager = None, session: aiohttp.ClientSession = None):
        self.resolver = aiodns.DNSResolver(timeout=DNS_TIMEOUT, tries=2)
        self.resolver.nameservers = DNS_RESOLVERS
        self.proxy_manager = proxy_manager
        self.session = session
        self.doh_index = 0

    async def _doh_query(self, domain: str, qtype: str) -> list | None:
        """DNS over HTTPS query through proxy (bypasses rate limits)."""
        if not self.session or not self.proxy_manager:
            return None

        proxy = await self.proxy_manager.get_proxy()
        if not proxy:
            return None

        # Build DNS query
        import dns.message
        query = dns.message.make_query(domain, qtype)
        wire = query.to_wire()
        import base64
        wire_b64 = base64.urlsafe_b64encode(wire).decode().rstrip('=')

        doh_url = DOH_ENDPOINTS[self.doh_index % len(DOH_ENDPOINTS)]
        self.doh_index += 1

        try:
            async with self.session.get(
                f"{doh_url}?dns={wire_b64}",
                proxy=proxy,
                headers={"Accept": "application/dns-message"},
                timeout=aiohttp.ClientTimeout(total=DNS_TIMEOUT + 0.5)
            ) as r:
                if r.status == 200:
                    data = await r.read()
                    response = dns.message.from_wire(data)
                    return response
        except Exception:
            pass
        return None

    async def _query_with_retry(self, domain: str, qtype: str, retries: int = 1):
        """Query DNS with retry logic - retry once with different resolver on failure."""
        for attempt in range(retries + 1):
            try:
                result = await self.resolver.query_dns(domain, qtype)
                return result.answer if result and result.answer else None
            except Exception:
                if attempt < retries:
                    await asyncio.sleep(0.05)  # Tiny delay before retry
                    continue
                return None

    async def check_domain(self, domain: str) -> dict | None:
        """Check if domain is delegated to ExactTarget NS - optimized parallel queries with retry."""
        detection = None
        matched_ns = []
        cname_target = None
        ip = None

        # Query NS and CNAME in parallel for speed
        async def query_ns():
            ans = await self._query_with_retry(domain, "NS")
            if ans:
                ns_set = {r.data.nsdname.rstrip(".").lower() for r in ans}
                matched = ns_set & {n.lower() for n in TARGET_NS}
                return ("ns", sorted(matched)) if matched else None
            return None

        async def query_cname():
            ans = await self._query_with_retry(domain, "CNAME")
            if ans:
                target = ans[0].data.cname.rstrip(".").lower()
                if any(target.endswith(p) for p in SFMC_CNAME_PATTERNS):
                    return ("cname", target)
            return None

        # Run both queries simultaneously
        results = await asyncio.gather(query_ns(), query_cname(), return_exceptions=True)

        ns_result = results[0] if not isinstance(results[0], Exception) else None
        cname_result = results[1] if not isinstance(results[1], Exception) else None

        if ns_result:
            detection, matched_ns = ns_result
        elif cname_result:
            detection, cname_target = cname_result

        if not detection:
            return None

        # Try to get A record, but don't require it — delegated subdomains
        # often don't resolve from public resolvers since NS is ExactTarget's
        ip = None
        try:
            result = await self.resolver.query_dns(domain, "A")
            if result and result.answer:
                ip = result.answer[0].data.addr
        except Exception:
            pass

        return {
            "domain": domain,
            "detection": detection,
            "ns": matched_ns,
            "cname_target": cname_target,
            "ip": ip,
            "mx": None,  # Skip MX for speed, can enrich later
        }


# ──────────────────────────────────────────────────────────
# DOMAIN SOURCES (Sync - run once at startup)
# ──────────────────────────────────────────────────────────

def fetch_with_retry(url: str, desc: str, max_retries: int = 2, timeout: int = 30) -> bytes | None:
    """Fetch URL with retry logic - returns raw bytes."""
    for attempt in range(max_retries):
        try:
            r = requests.get(url, timeout=(5, timeout))
            r.raise_for_status()
            return r.content
        except Exception as e:
            if attempt < max_retries - 1:
                time.sleep(1)
            else:
                print(f"FAILED: {type(e).__name__}")
                return None


def fetch_tranco(n: int) -> list[str]:
    print(f"  Tranco top-{n:,}...", end=" ", flush=True)
    data = fetch_with_retry("https://tranco-list.eu/top-1m.csv.zip", "Tranco")
    if not data:
        return []
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
        csv = zf.read(zf.namelist()[0]).decode()
        out = [line.split(",")[1].strip().lower() for line in csv.splitlines()[:n] if "," in line]
        print(f"OK — {len(out):,} domains")
        return out
    except Exception as e:
        print(f"FAILED: {e}")
        return []


def fetch_majestic(n: int) -> list[str]:
    print(f"  Majestic top-{n:,}...", end=" ", flush=True)
    data = fetch_with_retry("https://downloads.majestic.com/majestic_million.csv", "Majestic", timeout=60)
    if not data:
        return []
    try:
        lines = data.decode(errors="ignore").splitlines()
        out = [line.split(",")[2].strip().lower() for i, line in enumerate(lines) if i > 0 and len(line.split(",")) >= 3][:n]
        print(f"OK — {len(out):,} domains")
        return out
    except Exception as e:
        print(f"FAILED: {e}")
        return []


def fetch_umbrella(n: int) -> list[str]:
    print(f"  Umbrella top-{n:,}...", end=" ", flush=True)
    data = fetch_with_retry(
        "https://s3-us-west-1.amazonaws.com/umbrella-static/top-1m.csv.zip",
        "Umbrella"
    )
    if not data:
        return []
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
        csv_data = zf.read(zf.namelist()[0]).decode(errors="ignore")
        out = [line.split(",")[1].strip().lower() for line in csv_data.splitlines()[:n] if "," in line]
        print(f"OK — {len(out):,} domains")
        return out
    except Exception as e:
        print(f"FAILED: {e}")
        return []


def fetch_crtsh(since_days: int = 365) -> list[str]:
    """Fetch domains from certificate transparency logs for ALL SFMC patterns.
    Only returns domains with certs issued in the last `since_days` days."""
    crtsh_queries = [
        "%.exacttarget.com",
        "%.exacttarget.net",
        "%.sfmc-content.com",
        "%.marketingcloud.com",
        "%.et.exacttarget.com",
        "%.mc.exacttarget.com",
        "%.bounce.exacttarget.com",
        "%.click.exacttarget.com",
        "%.view.exacttarget.com",
        "%.pages.exacttarget.com",
        "%.mta.exacttarget.com",
        "%.etdns.net",
        "%.et.xt.local",
        "%.s7.exacttarget.com",
        "%.s10.exacttarget.com",
        "%.s11.exacttarget.com",
    ]
    cutoff_date = (datetime.now(tz=timezone.utc) - __import__('datetime').timedelta(days=since_days)).strftime("%Y-%m-%d")
    print(f"  crt.sh (filtering certs issued since {cutoff_date})")
    all_roots: set[str] = set()
    for query in crtsh_queries:
        label = query.replace("%.", "*.").split(".")[-2]
        print(f"  crt.sh ({label})...", end=" ", flush=True)
        data = fetch_with_retry(
            f"https://crt.sh/?q={query}&output=json",
            f"crt.sh-{label}", timeout=45
        )
        if not data:
            continue
        try:
            for entry in json.loads(data):
                # Skip certs issued before cutoff date
                not_before = entry.get("not_before", "")
                if not_before and not_before[:10] < cutoff_date:
                    continue
                for name in entry.get("name_value", "").splitlines():
                    name = name.strip().lstrip("*.").lower()
                    if not name or "." not in name:
                        continue
                    # Skip SFMC's own infra domains
                    skip = ("exacttarget.com", "exacttarget.net", "salesforce.com",
                            "sfmc-content.com", "marketingcloud.com")
                    if any(name.endswith(s) for s in skip):
                        continue
                    parts = name.split(".")
                    # Handle multi-level TLDs
                    multi = (".co.uk", ".co.in", ".com.sg", ".com.au", ".co.jp",
                             ".com.br", ".co.nz", ".co.za", ".gov.in", ".ac.uk",
                             ".org.uk", ".gov.uk", ".edu.au", ".gov.au", ".com.my",
                             ".gov.sg", ".edu.sg")
                    root = None
                    for tld in multi:
                        if name.endswith(tld) and len(parts) >= 3:
                            root = ".".join(parts[-3:])
                            break
                    if not root and len(parts) >= 2:
                        root = ".".join(parts[-2:])
                    if root:
                        all_roots.add(root)
            print(f"OK")
        except Exception as e:
            print(f"FAILED: {e}")
        time.sleep(2)  # Rate limit crt.sh

    print(f"  crt.sh total: {len(all_roots)} unique root domains")
    return list(all_roots)


def fetch_builtwith_free() -> list[str]:
    """Scrape free BuiltWith trend pages for ExactTarget/SFMC users."""
    print("  BuiltWith free lists...", end=" ", flush=True)
    urls = [
        "https://trends.builtwith.com/websitelist/ExactTarget",
        "https://trends.builtwith.com/websitelist/Salesforce-Marketing-Cloud",
    ]
    domains: set[str] = set()
    import re as _re
    for url in urls:
        data = fetch_with_retry(url, "BuiltWith", timeout=30)
        if data:
            text = data.decode(errors="ignore")
            # Extract domains from the page (they list domains in plain text)
            for match in _re.findall(r'([a-z0-9][-a-z0-9]*\.[a-z]{2,}(?:\.[a-z]{2,})?)', text.lower()):
                if match and "builtwith" not in match and "googleapis" not in match:
                    domains.add(match)
    print(f"OK — {len(domains)} domains" if domains else "FAILED or empty")
    return list(domains)


def fetch_publicwww_free() -> list[str]:
    """Fetch free results from PublicWWW for ExactTarget snippets."""
    print("  PublicWWW free results...", end=" ", flush=True)
    queries = [
        "exacttarget.com",
        "mc.exacttarget.com",
        "click.exacttarget.com",
    ]
    domains: set[str] = set()
    import re as _re
    for q in queries:
        data = fetch_with_retry(
            f"https://publicwww.com/websites/{q}/",
            "PublicWWW", timeout=30
        )
        if data:
            text = data.decode(errors="ignore")
            for match in _re.findall(r'([a-z0-9][-a-z0-9]*\.[a-z]{2,}(?:\.[a-z]{2,})?)', text.lower()):
                if match and "publicwww" not in match:
                    domains.add(match)
    print(f"OK — {len(domains)} domains" if domains else "skipped (may need browser)")
    return list(domains)


def fetch_country_cctld_domains() -> list[str]:
    """Fetch country-specific domains from free lists to improve IN/SG/UK coverage."""
    print("  Country-specific domain lists...")
    domains: set[str] = set()

    # India: Top .in domains from various free sources
    india_seeds = [
        # Top Indian companies (IT, finance, telecom, retail)
        "tcs.com", "infosys.com", "wipro.com", "hcltech.com", "techm.com",
        "reliance.com", "reliancejio.com", "airtel.in", "vodafone.in", "jio.com",
        "tatamotors.com", "tatapower.com", "tatasteel.com", "tatadigital.com",
        "hdfcbank.com", "icicibank.com", "sbi.co.in", "axisbank.com", "kotak.com",
        "bajajfinserv.in", "bajajfinance.in", "paytm.com", "phonepe.com",
        "flipkart.com", "myntra.com", "nykaa.com", "bigbasket.com", "swiggy.com",
        "zomato.com", "ola.com", "makemytrip.com", "goibibo.com", "cleartrip.com",
        "policybazaar.com", "indiamart.com", "justdial.com", "shaadi.com",
        "byju.com", "unacademy.com", "vedantu.com", "upgrad.com",
        "mahindra.com", "heromotocorp.com", "marutisuzuki.com", "tvs.com",
        "adani.com", "adanigreen.com", "adaniports.com",
        "sunpharma.com", "cipla.com", "drreddy.com", "biocon.com",
        "titan.co.in", "tanishq.co.in", "mrf.co.in",
        "ltimindtree.com", "persistent.com", "mindtree.com", "mphasis.com",
        "godrejgroup.com", "itc.in", "dabur.com", "marico.com", "emami.com",
        "asianpaints.com", "pidilite.com", "nestleindia.com", "amul.com",
        "apollohospitals.com", "fortishealthcare.com", "manipalhospitals.com",
        "hdfc.com", "licin.in", "icicilombard.com", "starhealth.in",
        "bhel.in", "ntpc.co.in", "ongc.co.in", "iocl.com", "bpcl.co.in",
        "irctc.co.in", "indianrailways.gov.in",
        "zerodha.com", "groww.in", "angelone.in", "upstox.com",
        "delhivery.com", "bluedart.com", "dtdc.com", "ecomexpress.in",
        "freshworks.com", "zoho.com", "chargebee.com", "browserstack.com",
        "postman.com", "razorpay.com", "cashfree.com", "instamojo.com",
    ]

    # Singapore: Top SG companies
    sg_seeds = [
        "dbs.com.sg", "ocbc.com", "uob.com.sg", "posb.com.sg",
        "singtel.com", "starhub.com", "m1.com.sg",
        "grab.com", "lazada.sg", "shopee.sg", "qoo10.sg",
        "sia.com.sg", "changiairport.com", "smrt.com.sg",
        "capitaland.com", "mapletree.com.sg", "keppel.com",
        "temasek.com.sg", "gic.com.sg", "sgx.com",
        "ntu.edu.sg", "nus.edu.sg", "smu.edu.sg",
        "ntuc.org.sg", "fairprice.com.sg", "courts.com.sg",
        "great-eastern.com", "prudential.com.sg", "aia.com.sg",
        "sp.com.sg", "spgroup.com.sg", "jtc.gov.sg",
        "garena.com", "sea.com", "razer.com", "ninjavan.co",
        "propertyguru.com.sg", "carousell.sg", "foodpanda.sg",
        "deliveroo.sg", "honestbee.sg", "redmart.com",
        "straitstimes.com", "channelnewsasia.com", "todayonline.com",
        "zalora.sg", "love-bonito.com", "charles-keith.com",
        "breadtalk.com.sg", "oldchangkee.com", "yakuntoast.com",
        "marinabaysands.com", "rwsentosa.com", "mandarin-orchard.com",
        "tigabrokers.com.sg", "phillip.com.sg", "saxo.com.sg",
        "circles.life", "myrepublic.com.sg", "viewqwest.com",
        "flextrade.com", "aspire.com.sg", "funding-societies.com",
    ]

    # UK: Top UK companies
    uk_seeds = [
        "tesco.com", "sainsburys.co.uk", "asda.com", "morrisons.com",
        "marksandspencer.com", "johnlewis.com", "argos.co.uk", "boots.com",
        "next.co.uk", "asos.com", "boohoo.com", "prettylittlething.com",
        "ocado.com", "deliveroo.co.uk", "justeat.co.uk",
        "sky.com", "bt.com", "ee.co.uk", "three.co.uk", "virgin.com",
        "vodafone.co.uk", "o2.co.uk", "talktalk.co.uk",
        "hsbc.co.uk", "barclays.co.uk", "lloydsbank.com", "natwest.com",
        "santander.co.uk", "halifax.co.uk", "nationwide.co.uk", "monzo.com",
        "revolut.com", "starlingbank.com", "wise.com",
        "bp.com", "shell.co.uk", "centrica.com", "britishgas.co.uk",
        "bbc.co.uk", "itv.com", "channel4.com", "guardian.co.uk",
        "telegraph.co.uk", "dailymail.co.uk", "independent.co.uk",
        "rightmove.co.uk", "zoopla.co.uk", "onthemarket.com",
        "autotrader.co.uk", "gumtree.com", "ebay.co.uk",
        "aviva.co.uk", "legalandgeneral.com", "aegon.co.uk",
        "nhs.uk", "gov.uk", "royalmail.com", "parcelforce.com",
        "nationalrail.co.uk", "thetrainline.com", "easyjet.com",
        "britishairways.com", "ryanair.com", "jet2.com",
        "sage.com", "arm.com", "darktrace.com", "deliveroo.co.uk",
        "dyson.co.uk", "rolls-royce.com", "bae-systems.com",
        "unilever.co.uk", "reckitt.com", "diageo.com", "gsk.com",
        "astrazeneca.co.uk", "glaxosmithkline.com",
        "burberry.com", "jdsports.co.uk", "sportsdirect.com",
        "primark.com", "selfridges.com", "harrods.com",
    ]

    domains.update(india_seeds)
    domains.update(sg_seeds)
    domains.update(uk_seeds)
    print(f"  Added {len(india_seeds)} India + {len(sg_seeds)} Singapore + {len(uk_seeds)} UK seeds")

    # Fetch India .in domains from Tranco (filter by TLD)
    print("  Filtering ccTLDs from Tranco...", end=" ", flush=True)
    data = fetch_with_retry("https://tranco-list.eu/top-1m.csv.zip", "Tranco-ccTLD")
    if data:
        try:
            zf = zipfile.ZipFile(io.BytesIO(data))
            csv_text = zf.read(zf.namelist()[0]).decode()
            in_count = sg_count = uk_count = 0
            for line in csv_text.splitlines():
                parts = line.split(",")
                if len(parts) >= 2:
                    d = parts[1].strip().lower()
                    if d.endswith((".in", ".co.in")):
                        domains.add(d)
                        in_count += 1
                    elif d.endswith((".sg", ".com.sg")):
                        domains.add(d)
                        sg_count += 1
                    elif d.endswith((".uk", ".co.uk")):
                        domains.add(d)
                        uk_count += 1
            print(f"OK — .in:{in_count} .sg:{sg_count} .uk:{uk_count}")
        except Exception as e:
            print(f"FAILED: {e}")

    return list(domains)


def fetch_spf_txt_discovery() -> list[str]:
    """Discover SFMC users via SPF/TXT record patterns in DNS.
    Many companies have SPF records including exacttarget - we can find them
    via crt.sh and reverse lookups."""
    print("  SPF/TXT discovery via crt.sh subdomains...", end=" ", flush=True)
    # Look for bounce/return-path subdomains that point to ET
    crtsh_patterns = [
        "%.bounce.exacttarget.com",
        "%.mta.exacttarget.com",
    ]
    domains: set[str] = set()
    for pattern in crtsh_patterns:
        data = fetch_with_retry(
            f"https://crt.sh/?q={pattern}&output=json",
            "crt.sh-spf", timeout=30
        )
        if data:
            try:
                for entry in json.loads(data):
                    for name in entry.get("name_value", "").splitlines():
                        name = name.strip().lstrip("*.").lower()
                        if name and "exacttarget" not in name:
                            parts = name.split(".")
                            if len(parts) >= 2:
                                domains.add(".".join(parts[-2:]))
            except Exception:
                pass
        time.sleep(2)
    print(f"OK — {len(domains)} domains" if domains else "skipped")
    return list(domains)


def fetch_domcop_free(n: int = 100000) -> list[str]:
    """Fetch top domains from Domcop (free sample)."""
    print(f"  Domcop top-{n:,}...", end=" ", flush=True)
    try:
        r = requests.get("https://www.domcop.com/top-10-million-domains", timeout=30)
        text = r.text
        import re as _re
        domains = _re.findall(r'(\d+),([a-z0-9][-a-z0-9]*\.[a-z]{2,})', text.lower())
        out = [d[1] for d in domains[:n]]
        print(f"OK — {len(out):,} domains" if out else "FAILED")
        return out
    except Exception as e:
        print(f"FAILED: {e}")
        return []


def fetch_urlscan_free() -> list[str]:
    """Search urlscan.io for SFMC-related URLs (free, no API key)."""
    print("  urlscan.io SFMC search...", end=" ", flush=True)
    domains: set[str] = set()
    queries = [
        "exacttarget.com",
        "mc.exacttarget.com",
        "sfmc-content.com",
        "marketingcloud.com",
    ]
    try:
        for q in queries:
            try:
                r = requests.get(
                    f"https://urlscan.io/api/v1/search/?q={q}&size=1000",
                    timeout=30
                )
                if r.status_code == 200:
                    data = r.json()
                    for result in data.get("results", []):
                        page = result.get("page", {})
                        domain = page.get("domain", "")
                        if domain and "exacttarget" not in domain and "salesforce" not in domain:
                            domains.add(domain.lower())
            except Exception:
                continue
        print(f"OK — {len(domains)} domains" if domains else "empty")
    except Exception as e:
        print(f"FAILED: {e}")
    return list(domains)


def fetch_cloudflare_radar(n: int = 50000) -> list[str]:
    """Fetch top domains from Cloudflare Radar ranking."""
    print(f"  Cloudflare Radar top-{n:,}...", end=" ", flush=True)
    domains: set[str] = set()
    try:
        r = requests.get(
            "https://radar.cloudflare.com/domains-2/top100Domains.csv",
            timeout=30
        )
        if r.status_code == 200:
            import csv as _csv
            reader = _csv.reader(r.text.splitlines())
            for row in reader:
                if len(row) >= 2:
                    d = row[1].strip().lower()
                    if d and "." in d:
                        domains.add(d)
        print(f"OK — {len(domains)} domains" if domains else "empty")
    except Exception as e:
        print(f"FAILED: {e}")
    return list(domains)


def fetch_hackertarget_reverse() -> list[str]:
    """Find domains linking to exacttarget.com via reverse DNS."""
    print("  HackerTarget reverse lookups...", end=" ", flush=True)
    domains: set[str] = set()
    targets = ["exacttarget.com", "mc.exacttarget.com"]
    try:
        for target in targets:
            try:
                r = requests.get(
                    f"https://api.hackertarget.com/reverseiplookup/?q={target}",
                    timeout=30
                )
                if r.status_code == 200:
                    for line in r.text.splitlines():
                        d = line.strip().lower()
                        if d and "." in d and "exacttarget" not in d:
                            parts = d.split(".")
                            if len(parts) >= 2:
                                domains.add(".".join(parts[-2:]))
            except Exception:
                continue
        print(f"OK — {len(domains)} domains" if domains else "empty")
    except Exception as e:
        print(f"FAILED: {e}")
    return list(domains)


def fetch_wayback_machine() -> list[str]:
    """Search Wayback Machine/Archive.org for SFMC-related domains."""
    print("  Wayback Machine SFMC URLs...", end=" ", flush=True)
    domains: set[str] = set()
    urls = [
        "https://web.archive.org/cdx/search/cdx?url=*.exacttarget.com/*&output=json&fl=original&collapse=urlkey&limit=5000",
    ]
    try:
        for url in urls:
            try:
                r = requests.get(url, timeout=60)
                if r.status_code == 200:
                    data = r.json()
                    for entry in data[1:]:  # Skip header
                        if entry:
                            original = entry[0] if isinstance(entry, list) else entry
                            import re as _re
                            matches = _re.findall(r'://([^/]+)', original)
                            for m in matches:
                                m = m.lower()
                                if "exacttarget" not in m and "." in m:
                                    parts = m.split(".")
                                    if len(parts) >= 2:
                                        domains.add(".".join(parts[-2:]))
            except Exception:
                continue
        print(f"OK — {len(domains)} domains" if domains else "empty")
    except Exception as e:
        print(f"FAILED: {e}")
    return list(domains)


def fetch_whoisxml_free() -> list[str]:
    """Scrape WhoisXML free sample data for SFMC-related domains."""
    print("  WhoisXML free samples...", end=" ", flush=True)
    domains: set[str] = set()
    try:
        r = requests.get(
            "https://www.whoisxmlapi.com/mapping.php",
            timeout=30,
            headers={"User-Agent": "Mozilla/5.0"}
        )
        import re as _re
        matches = _re.findall(r'([a-z0-9][-a-z0-9]*\.[a-z]{2,})', r.text.lower())
        for m in matches:
            if m and len(m) > 4:
                domains.add(m)
        print(f"OK — {len(domains)} domains" if domains else "empty")
    except Exception as e:
        print(f"FAILED: {e}")
    return list(domains)


def fetch_spf_domains() -> list[str]:
    """Discover domains with SPF records including exacttarget.
    Uses DNS TXT lookups on common email domains."""
    print("  SPF/TXT record discovery...", end=" ", flush=True)
    domains: set[str] = set()
    spf_targets = [
        "bounce.exacttarget.com", "mta.exacttarget.com", "et.exacttarget.com"
    ]
    try:
        import dns.resolver as _resolver
        resolver = _resolver.Resolver()
        resolver.timeout = 2
        resolver.lifetime = 2
        for target in spf_targets:
            try:
                answers = resolver.resolve(target, 'TXT', raise_on_no_answer=False)
                for rdata in answers:
                    txt = str(rdata).lower()
                    if 'include:' in txt:
                        import re as _re
                        matches = _re.findall(r'include:([a-z0-9][-a-z0-9.]*\.[a-z]{2,})', txt)
                        for m in matches:
                            if 'exacttarget' not in m and 'salesforce' not in m:
                                domains.add(m)
            except Exception:
                continue
        print(f"OK — {len(domains)} domains" if domains else "empty")
    except Exception as e:
        print(f"FAILED: {e}")
    return list(domains)


def fetch_censys_certificates() -> list[str]:
    """Search Censys certificate transparency logs for SFMC patterns (free)."""
    print("  Censys certificate search...", end=" ", flush=True)
    domains: set[str] = set()
    try:
        patterns = ["exacttarget.com", "sfmc-content.com", "marketingcloud.com"]
        for pattern in patterns:
            try:
                r = requests.get(
                    f"https://search.censys.io/api/v2/certificates/search?q={pattern}&per_page=100",
                    timeout=30,
                    headers={"User-Agent": "Mozilla/5.0"}
                )
                if r.status_code == 200:
                    data = r.json()
                    for result in data.get("result", {}).get("hits", []):
                        names = result.get("names", [])
                        for name in names:
                            name = name.lower().lstrip("*.")
                            if "exacttarget" not in name and "." in name:
                                parts = name.split(".")
                                if len(parts) >= 2:
                                    domains.add(".".join(parts[-2:]))
            except Exception:
                continue
            time.sleep(1)
        print(f"OK — {len(domains)} domains" if domains else "empty")
    except Exception as e:
        print(f"FAILED: {e}")
    return list(domains)


def fetch_github_code_search() -> list[str]:
    """Search GitHub code for SFMC configuration snippets."""
    print("  GitHub code search...", end=" ", flush=True)
    domains: set[str] = set()
    queries = [
        "exacttarget.com extension:json",
        "mc.exacttarget.com extension:yaml",
        "sfmc-content.com extension:config",
    ]
    try:
        for q in queries:
            try:
                r = requests.get(
                    f"https://api.github.com/search/code?q={q}&per_page=100",
                    timeout=30,
                    headers={"User-Agent": "Mozilla/5.0", "Accept": "application/vnd.github.v3+json"}
                )
                if r.status_code == 200:
                    data = r.json()
                    for item in data.get("items", []):
                        repo = item.get("repository", {})
                        full_name = repo.get("full_name", "")
                        if full_name:
                            parts = full_name.split("/")
                            if len(parts) >= 1:
                                repo_name = parts[-1].lower()
                                if repo_name and "." not in repo_name:
                                    continue
                        import re as _re
                        matches = _re.findall(r'([a-z0-9][-a-z0-9]*\.[a-z]{2,})', item.get("path", "").lower())
                        for m in matches:
                            if "exacttarget" not in m and "github" not in m:
                                domains.add(m)
            except Exception:
                continue
            time.sleep(2)
        print(f"OK — {len(domains)} domains" if domains else "empty")
    except Exception as e:
        print(f"FAILED: {e}")
    return list(domains)


def fetch_common_crawl() -> list[str]:
    """Search Common Crawl index for SFMC-related domains."""
    print("  Common Crawl index...", end=" ", flush=True)
    domains: set[str] = set()
    try:
        patterns = ["exacttarget.com", "mc.exacttarget.com"]
        for pattern in patterns:
            try:
                r = requests.get(
                    f"https://index.commoncrawl.org/CC-MAIN-2024-10-index?url=*.{pattern}/*&output=json&limit=500",
                    timeout=30
                )
                if r.status_code == 200:
                    for line in r.text.splitlines():
                        try:
                            data = json.loads(line)
                            url = data.get("url", "")
                            import re as _re
                            matches = _re.findall(r'://([^/]+)', url)
                            for m in matches:
                                m = m.lower()
                                if "exacttarget" not in m and "." in m:
                                    parts = m.split(".")
                                    if len(parts) >= 2:
                                        domains.add(".".join(parts[-2:]))
                        except:
                            continue
            except Exception:
                continue
            time.sleep(1)
        print(f"OK — {len(domains)} domains" if domains else "empty")
    except Exception as e:
        print(f"FAILED: {e}")
    return list(domains)


def fetch_more_prefixes() -> list[str]:
    """Additional email/marketing prefixes to check."""
    return [
        "mail", "email", "e", "em", "send", "click", "track", "go",
        "info", "news", "reply", "bounce", "mkt", "marketing",
        "notifications", "alerts", "offers", "promo", "updates",
        "messages", "engage", "t", "mailer", "em2",
        "links", "image", "view", "pages", "pub", "link", "r", "m",
        "campaigns", "newsletter", "sub", "subscribe", "optout",
        "unsubscribe", "preferences", "manage", "settings", "account",
        "transactional", "system", "noreply", "no-reply", "automated",
        "auto", "trigger", "journey", "automation", "workflow",
        "abtest", "split", "segment", "audience", "contact", "subscriber",
        "member", "user", "customer", "client", "partner", "vendor",
        "internal", "corp", "enterprise", "business", "professional",
        "commercial", "retail", "shop", "store", "buy", "order",
        "purchase", "checkout", "cart", "basket", "confirm", "confirmation",
        "receipt", "invoice", "billing", "payment", "shipping", "delivery",
        "tracking", "status", "update", "alert", "reminder", "notice",
        "announcement", "invitation", "invite", "welcome", "onboard",
        "activation", "verify", "verification", "reset", "password",
        "login", "signin", "signup", "register", "registration",
    ]


# ──────────────────────────────────────────────────────────
# RDAP LOOKUP (Async)
# ──────────────────────────────────────────────────────────

_rdap_cache: dict[str, dict] = {}
_rdap_lock = asyncio.Lock()

async def rdap_lookup(session: aiohttp.ClientSession, domain: str) -> dict:
    parts = domain.split(".")
    root = ".".join(parts[-2:]) if len(parts) >= 2 else domain

    async with _rdap_lock:
        if root in _rdap_cache:
            return _rdap_cache[root]

    info = {"company": None, "registrar": None, "country": None}
    try:
        async with session.get(
            f"https://rdap.org/domain/{root}",
            headers={"Accept": "application/rdap+json"},
            timeout=aiohttp.ClientTimeout(total=8)
        ) as r:
            if r.status == 200:
                data = await r.json()
                for entity in data.get("entities", []):
                    roles = entity.get("roles", [])
                    vcard = entity.get("vcardArray", [])
                    if not vcard or len(vcard) < 2:
                        continue
                    for entry in vcard[1]:
                        if "registrant" in roles:
                            if entry[0] == "org" and not info["company"]:
                                info["company"] = entry[3]
                            elif entry[0] == "fn" and not info["company"]:
                                info["company"] = entry[3]
                            elif entry[0] == "adr":
                                addr = entry[3]
                                if isinstance(addr, list) and len(addr) >= 7:
                                    info["country"] = addr[6]
                        if "registrar" in roles:
                            if entry[0] == "fn" and not info["registrar"]:
                                info["registrar"] = entry[3]
    except Exception:
        pass

    async with _rdap_lock:
        _rdap_cache[root] = info
    return info


# ──────────────────────────────────────────────────────────
# OUTPUT TABLE
# ──────────────────────────────────────────────────────────

def print_table(records: list[dict]):
    W = {"d": 38, "how": 6, "ip": 16, "mx": 38, "co": 32, "ct": 4}
    hdr = (
        f"{'DOMAIN':<{W['d']}} {'HOW':<{W['how']}} {'IP':<{W['ip']}} "
        f"{'MX / CNAME TARGET':<{W['mx']}} {'COMPANY':<{W['co']}} CTRY"
    )
    sep = "─" * len(hdr)
    print(f"\n{hdr}\n{sep}")

    ns_count = sum(1 for r in records if r.get("detection") == "ns")
    cname_count = sum(1 for r in records if r.get("detection") == "cname")

    for r in sorted(records, key=lambda x: x["domain"]):
        co = (r.get("company") or "—")[: W["co"]]
        ct = (r.get("country") or "")[:4]
        ip = (r.get("ip") or "")[: W["ip"]]
        how = r.get("detection", "?").upper()
        mx = (r.get("cname_target") or r.get("mx") or "")[: W["mx"]]
        print(
            f"{r['domain']:<{W['d']}} {how:<{W['how']}} {ip:<{W['ip']}} "
            f"{mx:<{W['mx']}} {co:<{W['co']}} {ct}"
        )
    print(sep)
    print(f"Total: {len(records)}  (NS delegation: {ns_count}  |  CNAME: {cname_count})\n")


# ──────────────────────────────────────────────────────────
# MAIN ASYNC
# ──────────────────────────────────────────────────────────

async def scan_domains(candidates: list[str], checkpoint: CheckpointManager, resume: bool, proxy_manager: ProxyManager = None) -> list[dict]:
    """Async DNS scan with checkpoint support."""
    checker = AsyncDNSChecker()
    writer = ResultsWriter(OUTPUT_FILE)

    # Load progress if resuming
    scanned, found, start_idx = checkpoint.get_progress() if resume else (set(), [], 0)

    if resume and start_idx > 0:
        print(f"  [RESUME] Continuing from index {start_idx:,} ({len(scanned):,} already scanned)")
        writer.records = found.copy()

    semaphore = asyncio.Semaphore(MAX_CONCURRENT)
    found_lock = asyncio.Lock()

    session_scanned = set()
    last_checkpoint = time.time()

    async def check_one(domain: str, idx: int) -> dict | None:
        nonlocal last_checkpoint

        async with semaphore:
            if domain in scanned:
                return None

            session_scanned.add(domain)
            result = await checker.check_domain(domain)

            # Periodic checkpoint
            if time.time() - last_checkpoint > CHECKPOINT_INTERVAL:
                all_scanned = scanned | session_scanned
                checkpoint.save(all_scanned, found, idx)
                last_checkpoint = time.time()

            return result

    print(f"\n[Stage 2/3] Async DNS scan (concurrency={MAX_CONCURRENT}, ~{len(candidates)/1000:.0f}K candidates)")
    print(f"  Started: {datetime.now().strftime('%H:%M:%S')}\n")

    t0 = time.time()
    found_count = len(found)

    CHUNK = CHUNK_SIZE
    total_chunks = (len(candidates) - start_idx + CHUNK - 1) // CHUNK

    with tqdm_asyncio(total=len(candidates) - start_idx, unit="domain") as pbar:
        pbar.set_postfix(found=found_count)

        for chunk_idx in range(total_chunks):
            chunk_start = start_idx + (chunk_idx * CHUNK)
            chunk_end = min(chunk_start + CHUNK, len(candidates))
            chunk = candidates[chunk_start:chunk_end]

            tasks = [check_one(domain, chunk_start + i) for i, domain in enumerate(chunk)]

            for coro in asyncio.as_completed(tasks):
                result = await coro
                if result:
                    async with found_lock:
                        seq = await writer.append(result)
                        found.append(result)
                        found_count = len(found)
                        method = "NS   " if result["detection"] == "ns" else "CNAME"
                        pbar.write(f"  #{seq:<4} [{method}] {result['domain']:<42} {result['ip']}")
                pbar.update(1)
                pbar.set_postfix(found=found_count)

    elapsed = time.time() - t0
    rate = (len(candidates) - start_idx) / elapsed if elapsed > 0 else 0

    print(f"\n  ━━━ Stage 2/3 complete — {elapsed:.1f}s ({rate:.0f} domains/sec) — {found_count} found ━━━\n")

    checkpoint.save(scanned | session_scanned, found, len(candidates))

    return found


async def enrich_domains(found: list[dict]) -> list[dict]:
    """RDAP enrichment with async HTTP."""
    if not found:
        return found

    print(f"[Stage 3/3] RDAP enrichment\n")

    async with aiohttp.ClientSession() as session:
        semaphore = asyncio.Semaphore(20)  # Conservative for RDAP rate limits

        async def enrich_one(rec: dict) -> dict:
            async with semaphore:
                info = await rdap_lookup(session, rec["domain"])
                rec.update(info)
                return rec

        tasks = [enrich_one(rec) for rec in found]
        with tqdm_asyncio(total=len(found), desc="  RDAP", unit="domain") as pbar:
            for coro in asyncio.as_completed(tasks):
                rec = await coro
                if rec.get("company"):
                    pbar.write(f"  {rec['domain']:<42} → {rec['company']}")
                pbar.update(1)

    return found


async def async_main(args):
    print("=" * 65)
    print("  ExactTarget NS Customer Finder (Async + Proxy)")
    print("=" * 65)

    checkpoint = CheckpointManager(CHECKPOINT_FILE)

    # Initialize proxy manager
    proxy_manager = ProxyManager(PROXY_FILE)
    if proxy_manager.count > 0:
        print(f"  [PROXY] {proxy_manager.count} proxies loaded for rate limit bypass")

    # AUTO-RESUME: Check if checkpoint exists and resume automatically
    can_resume = os.path.exists(CHECKPOINT_FILE) and os.path.exists("candidates.json")

    if can_resume:
        scanned_set, found_list, last_idx = checkpoint.get_progress()
        if last_idx > 0:
            print(f"[*] AUTO-RESUME: Found checkpoint at index {last_idx:,}")
            args.resume = True
        else:
            args.resume = False
    else:
        args.resume = False

    # Clear checkpoint only if explicitly starting fresh (no checkpoint files)
    if not args.resume and os.path.exists(CHECKPOINT_FILE):
        checkpoint.clear()
        print("[*] Starting fresh scan")

    # Stage 1: Collect domains
    if not args.resume:
        print("\n[Stage 1/3] Collecting root domains...")
        domain_set: set[str] = set(SEED_DOMAINS)

        # Always fetch country-specific seeds for regional coverage
        domain_set.update(fetch_country_cctld_domains())

        if args.crtsh:
            domain_set.update(fetch_crtsh())
            time.sleep(1)
            domain_set.update(fetch_spf_txt_discovery())

        # Free web sources (no API key needed)
        if args.builtwith:
            domain_set.update(fetch_builtwith_free())
            domain_set.update(fetch_publicwww_free())

        if args.tranco:
            domain_set.update(fetch_tranco(args.tranco))

        if args.majestic:
            domain_set.update(fetch_majestic(args.majestic))

        if args.umbrella:
            domain_set.update(fetch_umbrella(args.umbrella))

        if args.input:
            with open(args.input) as f:
                extra = [l.strip().lower().rstrip(".") for l in f if l.strip()]
            extra = [d for d in extra if is_valid_domain(d)]
            domain_set.update(extra)
            print(f"  Custom input: {len(extra)} domains")

        # Auto-include custom_domains.txt
        custom_file = Path(__file__).parent / "custom_domains.txt"
        if custom_file.exists():
            with open(custom_file) as f:
                custom = [l.strip().lower().rstrip(".") for l in f if l.strip()]
            custom = [d for d in custom if is_valid_domain(d)]
            domain_set.update(custom)
            print(f"  Custom domains (auto): {len(custom):,} domains")

        # Filter domains with digits and validate domain format
        clean_domains = {d.lower().strip().rstrip(".") for d in domain_set if not any(c.isdigit() for c in d)}
        candidates = [f"{p}.{d}" for d in sorted(clean_domains) for p in PREFIXES]

        # Remove malformed domains that would cause DNS errors
        before_validation = len(candidates)
        candidates = [c for c in candidates if is_valid_domain(c)]
        invalid_count = before_validation - len(candidates)

        filtered_out = len(domain_set) - len(clean_domains)
        print(f"\n  ━━━ Stage 1/3 complete — {len(domain_set):,} root domains "
              f"({filtered_out:,} with digits removed, {invalid_count:,} malformed removed) → {len(candidates):,} candidates ━━━\n")

        # Save candidates for resume
        with open("candidates.json", "w") as f:
            json.dump(candidates, f)
    else:
        # Load candidates from checkpoint
        with open("candidates.json") as f:
            candidates = json.load(f)
        print(f"  Loaded {len(candidates):,} candidates from checkpoint")

    # Stage 2: DNS scan with proxy support
    found = await scan_domains(candidates, checkpoint, args.resume, proxy_manager)

    if not found:
        print("[!] No domains found. Try --tranco 20000 or --crtsh.")
        return

    # Stage 3: RDAP enrichment
    found = await enrich_domains(found)

    # Deduplicate by root domain (keep the one with most info)
    MULTI_TLDS = {
        ".co.uk", ".org.uk", ".ac.uk", ".gov.uk", ".me.uk", ".ltd.uk", ".plc.uk",
        ".co.in", ".org.in", ".ac.in", ".gov.in", ".edu.in", ".net.in", ".res.in",
        ".com.au", ".net.au", ".org.au", ".edu.au", ".gov.au", ".asn.au", ".id.au",
        ".co.nz", ".org.nz", ".ac.nz", ".govt.nz", ".edu.nz", ".geek.nz", ".kiwi.nz",
        ".co.za", ".org.za", ".ac.za", ".gov.za", ".edu.za", ".net.za", ".web.za",
        ".com.sg", ".org.sg", ".edu.sg", ".gov.sg", ".net.sg", ".per.sg",
        ".com.my", ".org.my", ".edu.my", ".gov.my", ".net.my", ".biz.my",
        ".co.jp", ".or.jp", ".ac.jp", ".go.jp", ".ne.jp", ".ad.jp", ".ed.jp",
        ".com.br", ".org.br", ".edu.br", ".gov.br", ".net.br", ".adm.br", ".adv.br",
        ".com.mx", ".org.mx", ".edu.mx", ".gov.mx", ".net.mx",
        ".com.tw", ".org.tw", ".edu.tw", ".gov.tw", ".net.tw", ".idv.tw", ".biz.tw",
        ".com.hk", ".org.hk", ".edu.hk", ".gov.hk", ".net.hk", ".idv.hk",
        ".com.cn", ".org.cn", ".edu.cn", ".gov.cn", ".net.cn", ".ac.cn",
        ".com.ru", ".org.ru", ".edu.ru", ".gov.ru", ".net.ru", ".pp.ru",
        ".co.at", ".or.at", ".ac.at", ".gv.at",
        ".co.il", ".org.il", ".ac.il", ".gov.il", ".net.il", ".muni.il",
        ".com.ar", ".org.ar", ".edu.ar", ".gov.ar", ".net.ar", ".int.ar",
        ".com.ph", ".org.ph", ".edu.ph", ".gov.ph", ".net.ph", ".mil.ph",
        ".com.tr", ".org.tr", ".edu.tr", ".gov.tr", ".net.tr", ".bel.tr",
        ".com.vn", ".org.vn", ".edu.vn", ".gov.vn", ".net.vn", ".biz.vn",
        ".com.pk", ".org.pk", ".edu.pk", ".gov.pk", ".net.pk", ".biz.pk",
        ".com.bd", ".org.bd", ".edu.bd", ".gov.bd", ".net.bd",
        ".com.eg", ".org.eg", ".edu.eg", ".gov.eg", ".net.eg", ".sci.eg",
        ".com.ng", ".org.ng", ".edu.ng", ".gov.ng", ".net.ng", ".sch.ng",
        ".co.ke", ".or.ke", ".ac.ke", ".go.ke", ".ne.ke", ".sc.ke",
        ".co.th", ".or.th", ".ac.th", ".go.th", ".net.th", ".in.th",
        ".com.id", ".org.id", ".ac.id", ".go.id", ".net.id", ".sch.id",
        ".com.pe", ".org.pe", ".edu.pe", ".gob.pe", ".net.pe", ".nom.pe",
        ".com.pl", ".org.pl", ".edu.pl", ".gov.pl", ".net.pl", ".waw.pl",
    }

    def get_root_domain(d: str) -> str:
        """Extract root domain properly handling multi-part TLDs and subdomains."""
        if not d or '.' not in d:
            return d
        parts = d.split('.')
        d_lower = d.lower()
        for tld in MULTI_TLDS:
            if d_lower.endswith(tld):
                tld_parts = tld.lstrip('.').split('.')
                if len(parts) > len(tld_parts):
                    return '.'.join(parts[-(len(tld_parts) + 1):])
                return d
        return '.'.join(parts[-2:]) if len(parts) >= 2 else d

    # Deduplicate: keep the record with most information for each root domain
    seen_roots: dict[str, dict] = {}
    for record in found:
        root = get_root_domain(record.get("domain", ""))
        if root not in seen_roots:
            seen_roots[root] = record
        else:
            # Keep the one with more information
            existing = seen_roots[root]
            existing_score = sum(1 for k, v in existing.items() if v and k != "domain")
            new_score = sum(1 for k, v in record.items() if v and k != "domain")
            if new_score > existing_score:
                seen_roots[root] = record

    found = list(seen_roots.values())
    print(f"  ━━ Deduplicated: {len(found)} unique root domains")

    # Export to CSV
    export_to_csv(found)

    # Print final summary
    print(f"\n  ━━━ Scan complete! Found {len(found)} SFMC customers ━━━")
    print(f"  Results saved to: {OUTPUT_FILE}, {CSV_OUTPUT_FILE}, {HTML_OUTPUT_FILE}")
    print(f"  Open {HTML_OUTPUT_FILE} in a browser for interactive view\n")

    # Print table of results
    print_table(found)


def export_to_csv(records: list[dict]):
    """Export results to CSV for lead processing."""
    MULTI_TLDS = {
        ".co.uk", ".org.uk", ".ac.uk", ".gov.uk", ".me.uk", ".ltd.uk", ".plc.uk",
        ".co.in", ".org.in", ".ac.in", ".gov.in", ".edu.in", ".net.in", ".res.in",
        ".com.au", ".net.au", ".org.au", ".edu.au", ".gov.au", ".asn.au", ".id.au",
        ".co.nz", ".org.nz", ".ac.nz", ".govt.nz", ".edu.nz", ".geek.nz", ".kiwi.nz",
        ".co.za", ".org.za", ".ac.za", ".gov.za", ".edu.za", ".net.za", ".web.za",
        ".com.sg", ".org.sg", ".edu.sg", ".gov.sg", ".net.sg", ".per.sg",
        ".com.my", ".org.my", ".edu.my", ".gov.my", ".net.my", ".biz.my",
        ".co.jp", ".or.jp", ".ac.jp", ".go.jp", ".ne.jp", ".ad.jp", ".ed.jp",
        ".com.br", ".org.br", ".edu.br", ".gov.br", ".net.br", ".adm.br", ".adv.br",
        ".com.mx", ".org.mx", ".edu.mx", ".gov.mx", ".net.mx",
        ".com.tw", ".org.tw", ".edu.tw", ".gov.tw", ".net.tw", ".idv.tw", ".biz.tw",
        ".com.hk", ".org.hk", ".edu.hk", ".gov.hk", ".net.hk", ".idv.hk",
        ".com.cn", ".org.cn", ".edu.cn", ".gov.cn", ".net.cn", ".ac.cn",
        ".com.ru", ".org.ru", ".edu.ru", ".gov.ru", ".net.ru", ".pp.ru",
        ".co.at", ".or.at", ".ac.at", ".gv.at",
        ".co.il", ".org.il", ".ac.il", ".gov.il", ".net.il", ".muni.il",
        ".com.ar", ".org.ar", ".edu.ar", ".gov.ar", ".net.ar", ".int.ar",
        ".com.ph", ".org.ph", ".edu.ph", ".gov.ph", ".net.ph", ".mil.ph",
        ".com.tr", ".org.tr", ".edu.tr", ".gov.tr", ".net.tr", ".bel.tr",
        ".com.vn", ".org.vn", ".edu.vn", ".gov.vn", ".net.vn", ".biz.vn",
        ".com.pk", ".org.pk", ".edu.pk", ".gov.pk", ".net.pk", ".biz.pk",
        ".com.bd", ".org.bd", ".edu.bd", ".gov.bd", ".net.bd",
        ".com.eg", ".org.eg", ".edu.eg", ".gov.eg", ".net.eg", ".sci.eg",
        ".com.ng", ".org.ng", ".edu.ng", ".gov.ng", ".net.ng", ".sch.ng",
        ".co.ke", ".or.ke", ".ac.ke", ".go.ke", ".ne.ke", ".sc.ke",
        ".co.th", ".or.th", ".ac.th", ".go.th", ".net.th", ".in.th",
        ".com.id", ".org.id", ".ac.id", ".go.id", ".net.id", ".sch.id",
        ".com.pe", ".org.pe", ".edu.pe", ".gob.pe", ".net.pe", ".nom.pe",
        ".com.pl", ".org.pl", ".edu.pl", ".gov.pl", ".net.pl", ".waw.pl",
    }

    def root_domain(d: str) -> str:
        parts = d.split(".")
        if len(parts) < 2:
            return d
        d_lower = d.lower()
        for tld in MULTI_TLDS:
            if d_lower.endswith(tld):
                # Remove leading dot before splitting to get correct part count
                tld_parts = tld.lstrip(".").split(".")
                if len(parts) > len(tld_parts):
                    return ".".join(parts[-(len(tld_parts) + 1):])
                return d
        return ".".join(parts[-2:]) if len(parts) >= 2 else d

    with open(CSV_OUTPUT_FILE, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow([
            "company_name", "company_website", "email_domain", "detection_type",
            "cname_target", "ip", "registrar", "country"
        ])
        for r in sorted(records, key=lambda x: x["domain"]):
            company = r.get("company") or ""
            root = root_domain(r.get("domain", ""))
            display_company = clean_company_name(company) if company else root
            writer.writerow([
                display_company,
                f"=HYPERLINK(\"https://{root}\",\"{root}\")",
                r.get("domain", ""),
                r.get("detection", ""),
                r.get("cname_target", "") or "",
                r.get("ip", ""),
                r.get("registrar", "") or "",
                r.get("country", "") or "",
            ])



def clean_company_name(company: str) -> str:
    """Extract clean company name from RDAP data, removing TLDs and special chars."""
    if not company:
        return ""
    
    cleaned = company.lower().strip()
    patterns_to_remove = [
        '.com', '.org', '.net', '.gov', '.edu', '.mil', '.int',
        '.co', '.in', '.uk', '.us', '.de', '.fr', '.br', '.mx',
        '.jp', '.cn', '.au', '.ca', '.es', '.it', '.nl', '.se',
        '.be', '.ch', '.at', '.pl', '.ru', '.za', '.fi', '.dk',
        '.no', '.pt', '.gr', '.cz', '.hu', '.il', '.sg', '.hk',
        '.my', '.ph', '.th', '.vn', '.pk', '.bd', '.ng', '.ke',
        '.tr', '.id', '.pe', '.eg', '.ar', '.nz', '.tw',
        '.co.uk', '.org.uk', '.ac.uk', '.gov.uk', '.me.uk', '.ltd.uk', '.plc.uk',
        '.co.in', '.org.in', '.ac.in', '.gov.in', '.net.in', '.res.in', '.gen.in',
        '.com.au', '.net.au', '.org.au', '.edu.au', '.gov.au', '.asn.au', '.id.au',
        '.co.nz', '.org.nz', '.ac.nz', '.govt.nz', '.edu.nz', '.geek.nz', '.kiwi.nz',
        '.co.za', '.org.za', '.ac.za', '.gov.za', '.edu.za', '.net.za', '.web.za',
        '.com.sg', '.org.sg', '.edu.sg', '.gov.sg', '.net.sg', '.per.sg',
        '.com.my', '.org.my', '.edu.my', '.gov.my', '.net.my', '.biz.my',
        '.co.jp', '.or.jp', '.ac.jp', '.go.jp', '.ne.jp', '.ad.jp', '.ed.jp',
        '.com.br', '.org.br', '.edu.br', '.gov.br', '.net.br', '.adm.br', '.adv.br',
        '.com.mx', '.org.mx', '.edu.mx', '.gov.mx', '.net.mx',
        '.com.tw', '.org.tw', '.edu.tw', '.gov.tw', '.net.tw', '.idv.tw', '.biz.tw',
        '.com.hk', '.org.hk', '.edu.hk', '.gov.hk', '.net.hk', '.id.hk',
        '.com.cn', '.org.cn', '.edu.cn', '.gov.cn', '.net.cn', '.ac.cn',
        '.com.ru', '.org.ru', '.edu.ru', '.gov.ru', '.net.ru', '.pp.ru',
        '.co.at', '.or.at', '.ac.at', '.gv.at',
        '.co.il', '.org.il', '.ac.il', '.gov.il', '.net.il', '.muni.il',
        '.com.ar', '.org.ar', '.edu.ar', '.gov.ar', '.net.ar', '.int.ar',
        '.com.ph', '.org.ph', '.edu.ph', '.gov.ph', '.net.ph', '.mil.ph',
        '.com.tr', '.org.tr', '.edu.tr', '.gov.tr', '.net.tr', '.bel.tr',
        '.com.vn', '.org.vn', '.edu.vn', '.gov.vn', '.net.vn', '.biz.vn',
        '.com.pk', '.org.pk', '.edu.pk', '.gov.pk', '.net.pk', '.biz.pk',
        '.com.bd', '.org.bd', '.edu.bd', '.gov.bd', '.net.bd',
        '.com.eg', '.org.eg', '.edu.eg', '.gov.eg', '.net.eg', '.sci.eg',
        '.com.ng', '.org.ng', '.edu.ng', '.gov.ng', '.net.ng', '.sch.ng',
        '.co.ke', '.or.ke', '.ac.ke', '.go.ke', '.ne.ke', '.sc.ke',
        '.co.th', '.or.th', '.ac.th', '.go.th', '.net.th', '.in.th',
        '.com.id', '.org.id', '.ac.id', '.go.id', '.net.id', '.sch.id',
        '.com.pe', '.org.pe', '.edu.pe', '.gob.pe', '.net.pe', '.nom.pe',
    ]
    
    for tld in sorted(patterns_to_remove, key=len, reverse=True):
        if cleaned.endswith(tld):
            cleaned = cleaned[:-len(tld)].rstrip('.')
            break
    
    cleaned = cleaned.strip('. \t-–_')
    
    if not cleaned:
        parts = company.lower().split('.')
        if len(parts) > 0:
            cleaned = parts[0]
    
    words = cleaned.split()
    if words:
        cleaned = ' '.join(w.capitalize() for w in words)
    else:
        cleaned = cleaned.capitalize() if cleaned else ""
    
    return cleaned





def clean_company_name(company: str) -> str:
    """Extract clean company name from RDAP data, removing TLDs and special chars."""
    if not company:
        return ""
    
    cleaned = company.lower().strip()
    patterns_to_remove = [
        '.com', '.org', '.net', '.gov', '.edu', '.mil', '.int',
        '.co', '.in', '.uk', '.us', '.de', '.fr', '.br', '.mx',
        '.jp', '.cn', '.au', '.ca', '.es', '.it', '.nl', '.se',
        '.be', '.ch', '.at', '.pl', '.ru', '.za', '.fi', '.dk',
        '.no', '.pt', '.gr', '.cz', '.hu', '.il', '.sg', '.hk',
        '.my', '.ph', '.th', '.vn', '.pk', '.bd', '.ng', '.ke',
        '.tr', '.id', '.pe', '.eg', '.ar', '.nz', '.tw',
        '.co.uk', '.org.uk', '.ac.uk', '.gov.uk', '.me.uk', '.ltd.uk', '.plc.uk',
        '.co.in', '.org.in', '.ac.in', '.gov.in', '.net.in', '.res.in', '.gen.in',
        '.com.au', '.net.au', '.org.au', '.edu.au', '.gov.au', '.asn.au', '.id.au',
        '.co.nz', '.org.nz', '.ac.nz', '.govt.nz', '.edu.nz', '.geek.nz', '.kiwi.nz',
        '.co.za', '.org.za', '.ac.za', '.gov.za', '.edu.za', '.net.za', '.web.za',
        '.com.sg', '.org.sg', '.edu.sg', '.gov.sg', '.net.sg', '.per.sg',
        '.com.my', '.org.my', '.edu.my', '.gov.my', '.net.my', '.biz.my',
        '.co.jp', '.or.jp', '.ac.jp', '.go.jp', '.ne.jp', '.ad.jp', '.ed.jp',
        '.com.br', '.org.br', '.edu.br', '.gov.br', '.net.br', '.adm.br', '.adv.br',
        '.com.mx', '.org.mx', '.edu.mx', '.gov.mx', '.net.mx',
        '.com.tw', '.org.tw', '.edu.tw', '.gov.tw', '.net.tw', '.idv.tw', '.biz.tw',
        '.com.hk', '.org.hk', '.edu.hk', '.gov.hk', '.net.hk', '.id.hk',
        '.com.cn', '.org.cn', '.edu.cn', '.gov.cn', '.net.cn', '.ac.cn',
        '.com.ru', '.org.ru', '.edu.ru', '.gov.ru', '.net.ru', '.pp.ru',
        '.co.at', '.or.at', '.ac.at', '.gv.at',
        '.co.il', '.org.il', '.ac.il', '.gov.il', '.net.il', '.muni.il',
        '.com.ar', '.org.ar', '.edu.ar', '.gov.ar', '.net.ar', '.int.ar',
        '.com.ph', '.org.ph', '.edu.ph', '.gov.ph', '.net.ph', '.mil.ph',
        '.com.tr', '.org.tr', '.edu.tr', '.gov.tr', '.net.tr', '.bel.tr',
        '.com.vn', '.org.vn', '.edu.vn', '.gov.vn', '.net.vn', '.biz.vn',
        '.com.pk', '.org.pk', '.edu.pk', '.gov.pk', '.net.pk', '.biz.pk',
        '.com.bd', '.org.bd', '.edu.bd', '.gov.bd', '.net.bd',
        '.com.eg', '.org.eg', '.edu.eg', '.gov.eg', '.net.eg', '.sci.eg',
        '.com.ng', '.org.ng', '.edu.ng', '.gov.ng', '.net.ng', '.sch.ng',
        '.co.ke', '.or.ke', '.ac.ke', '.go.ke', '.ne.ke', '.sc.ke',
        '.co.th', '.or.th', '.ac.th', '.go.th', '.net.th', '.in.th',
        '.com.id', '.org.id', '.ac.id', '.go.id', '.net.id', '.sch.id',
        '.com.pe', '.org.pe', '.edu.pe', '.gob.pe', '.net.pe', '.nom.pe',
    ]
    
    for tld in sorted(patterns_to_remove, key=len, reverse=True):
        if cleaned.endswith(tld):
            cleaned = cleaned[:-len(tld)].rstrip('.')
            break
    
    cleaned = cleaned.strip('. 	-–_')
    
    if not cleaned:
        parts = company.lower().split('.')
        if len(parts) > 0:
            cleaned = parts[0]
    
    words = cleaned.split()
    if words:
        cleaned = ' '.join(w.capitalize() for w in words)
    else:
        cleaned = cleaned.capitalize() if cleaned else ""
    
    return cleaned


def main():
    # Raise file descriptor limit for high concurrency (needs root or ulimit -n)
    try:
        import resource
        soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
        target = min(max(MAX_CONCURRENT + 1000, 65536), hard)
        if soft < target:
            resource.setrlimit(resource.RLIMIT_NOFILE, (target, hard))
            print(f"[*] File descriptor limit raised: {soft} → {target}")
    except Exception:
        pass

    parser = argparse.ArgumentParser(description="ExactTarget NS Customer Finder (Async)")
    parser.add_argument("--tranco", type=int, default=0, help="Include Tranco top-N")
    parser.add_argument("--majestic", type=int, default=0, help="Include Majestic top-N")
    parser.add_argument("--umbrella", type=int, default=0, help="Include Umbrella top-N")
    parser.add_argument("--full", action="store_true", help="Use all 3 lists at 1M each + all free sources")
    parser.add_argument("--crtsh", action="store_true", help="Enable crt.sh discovery")
    parser.add_argument("--builtwith", action="store_true", help="Scrape free BuiltWith/PublicWWW lists")
    parser.add_argument("--input", type=str, default=None, help="Custom domain list file")
    parser.add_argument("--fresh", action="store_true", help="Start fresh (ignore checkpoint)")
    args = parser.parse_args()

    # Handle --fresh flag
    if args.fresh:
        for f in [CHECKPOINT_FILE, "candidates.json"]:
            if os.path.exists(f):
                os.remove(f)
        print("[*] Fresh start - checkpoint cleared")

    if args.full:
        args.tranco = 1_000_000
        args.majestic = 1_000_000
        args.umbrella = 1_000_000
        args.crtsh = True
        args.builtwith = True

    uvloop.run(async_main(args))


if __name__ == "__main__":
    main()
