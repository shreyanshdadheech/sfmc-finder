# Architecture

## System Overview

```
                        ns_domain_finder.py
                        (main orchestrator)
                               |
        ┌──────────────────────┼──────────────────────┐
        v                      v                      v
   [Stage 1]              [Stage 2]              [Stage 3]
   Domain Collection      Async DNS Scan         RDAP Enrichment
        |                      |                      |
        v                      v                      v
   candidates.json        ResultsWriter          results.json
                          (incremental)          results.csv
```

## Pipeline Stages

### Stage 1: Domain Collection (sync, ~1-5 min)
Gathers root domains from multiple sources, generates subdomain candidates.

```
Sources:
  SEED_DOMAINS (hardcoded)  ─┐
  custom_domains.txt         ├──> domain_set ──> filter digits
  --crtsh (crt.sh API)      │                   & validate format
  --tranco (Tranco top-N)   │                        |
  --majestic (Majestic)     │                        v
  --umbrella (Umbrella)     ─┘              32 PREFIXES x domains
  --input (custom file)                          |
                                                 v
                                          candidates.json
                                        (saved for resume)
```

### Stage 2: Async DNS Scan (async, minutes to hours)
Checks each candidate subdomain for SFMC delegation.

```
candidates ──> AsyncDNSChecker
                    |
              ┌─────┴─────┐
              v            v
          query NS    query CNAME     (parallel per domain)
              |            |
              v            v
         match against   match against
         TARGET_NS       SFMC_CNAME_PATTERNS
              |            |
              └─────┬──────┘
                    v
              if match ──> query A record (must resolve)
                    |
                    v
              ResultsWriter.append()
```

**Concurrency model:**
- `asyncio.Semaphore(5000)` — max concurrent DNS queries
- `aiodns.DNSResolver` — async c-ares based DNS
- `uvloop` — faster event loop (via `uvloop.run()`)
- Chunked processing (5000/chunk) with `asyncio.as_completed`
- `CheckpointManager` saves progress every 45s for resume

### Stage 3: RDAP Enrichment (async, ~1-2 min)
Looks up company info for matched domains.

```
found domains ──> RDAP API (rdap.org)
                      |
                      v
                company name, registrar,
                creation date, country
                      |
                      v
                results.json + results.csv
```

## Key Classes

| Class | Purpose |
|-------|---------|
| `AsyncDNSChecker` | DNS resolution with retry, supports both direct DNS and DoH (DNS-over-HTTPS via proxy) |
| `CheckpointManager` | JSON-based checkpoint for scan resume after Ctrl+C |
| `ResultsWriter` | Incremental JSON writer with async lock |
| `ProxyManager` | Rotating HTTP proxy pool for DoH queries (bypasses DNS rate limits) |

## Files

```
dommain/
├── ns_domain_finder.py        # Main script (all logic)
├── custom_domains.txt          # Curated high-probability SFMC domains
├── normalize_domains.py        # Domain normalization utilities
├── generate_report.py          # Report generation from results
├── export_leads.py             # Export results as leads
├── simple_finder.py            # Simpler/older version of finder
├── candidates.json             # Generated candidates (for resume)
├── checkpoint.json             # Scan progress checkpoint
├── results.json                # Output: matched domains
├── results.csv                 # Output: CSV format
├── problem.md                  # Problem statement
└── architecture.md             # This file
```

## Detection Signals

| Signal | How | Confidence |
|--------|-----|------------|
| NS delegation to `ns1-4.exacttarget.com` | NS query on subdomain | High |
| CNAME to `*.exacttarget.com` / `*.sfmc-content.com` / `*.marketingcloud.com` | CNAME query | High |
| Must also have A record | A query | Required (filters abandoned configs) |

## Performance Characteristics

| Setting | Value | Why |
|---------|-------|-----|
| `MAX_CONCURRENT` | 5000 | Max parallel DNS queries (M-series Mac + uvloop) |
| `DNS_TIMEOUT` | 0.8s | Fast timeout, retry once on failure |
| `CHUNK` | 5000 | Process in chunks for checkpoint granularity |
| `CHECKPOINT_INTERVAL` | 45s | Balance between safety and disk I/O |
| `RDAP_CONCURRENT` | 100 | Conservative — RDAP APIs rate limit aggressively |
