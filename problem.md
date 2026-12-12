# Problem Statement

## Goal
Find companies that use **Salesforce Marketing Cloud (SFMC)**, formerly ExactTarget, for their email marketing — so we can build a lead list for sales outreach.

## How We Detect SFMC Usage
When a company uses SFMC for email, they delegate email subdomains (e.g., `email.company.com`, `click.company.com`) to ExactTarget's infrastructure. We detect this via:

1. **NS delegation** — subdomain NS records point to `ns1-4.exacttarget.com`
2. **CNAME records** — subdomain CNAMEs point to `*.exacttarget.com`, `*.sfmc-content.com`, `*.marketingcloud.com`, etc.

## Approach
1. **Gather candidate root domains** from multiple sources (seed list, custom list, crt.sh certificate transparency logs, Tranco/Majestic top-site lists)
2. **Generate subdomains** by combining 32 common SFMC prefixes (`mail`, `email`, `click`, `track`, etc.) with each root domain
3. **Async DNS scan** all candidates checking for NS/CNAME matches
4. **RDAP enrichment** to get company name and contact info for matches
5. **Export results** as JSON/CSV for the sales team

## Key Challenges

### 1. Too Many Candidates, Too Few Hits
Using full Tranco/Majestic/Umbrella lists (1M each) generates ~56M candidates. Most are irrelevant — scanning takes hours and finds nothing because the vast majority of websites don't use SFMC.

**Solution**: Focus on high-probability sources:
- **crt.sh** (certificate transparency) — the only source that specifically finds domains with SFMC-related SSL certs. Filter to last 12 months for active users only.
- **Curated custom list** — hand-picked enterprise brands in verticals known to use SFMC (retail, finance, travel, hospitality).
- **Seed domains** — known SFMC users.

### 2. Malformed Domain Names
Some sources return garbage domain names (special chars, empty labels, etc.) that cause `aiodns.DNSError: Misformatted domain name` errors, flooding stdout and stalling progress.

**Solution**: Validate all domains against DNS label rules before scanning.

### 3. Performance
Need to scan thousands of DNS queries quickly while respecting rate limits.

**Solution**: Async DNS with aiodns + uvloop, semaphore-controlled concurrency (5000), chunked processing with checkpoints for resume on interrupt.

## Recommended Run Command
```bash
# Best for finding actual SFMC users quickly:
python3 ns_domain_finder.py --crtsh --fresh

# Seeds + custom list only (fastest, ~1 min):
python3 ns_domain_finder.py --fresh

# Full scan (hours, mostly noise):
python3 ns_domain_finder.py --full --fresh
```

## Output
- `results.json` / `results.csv` — matched domains with company info
- Every 200 results batched for manager review
