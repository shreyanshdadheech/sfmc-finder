# sfmc-finder

**Find every company that uses Salesforce Marketing Cloud (ExactTarget) by scanning DNS at internet scale.**

`sfmc-finder` is an open source technographic discovery tool. Give it a list of domains and it tells you which companies run their email marketing on **Salesforce Marketing Cloud (SFMC)**, the platform formerly known as **ExactTarget**. It is built for sales teams, growth engineers, and researchers who want a verified, first party account list instead of stale scraped data.

## Why this works (the detection logic)

When a company sends email through SFMC, it delegates email subdomains such as `email.company.com`, `click.company.com`, or `mail.company.com` to ExactTarget's infrastructure. That delegation is visible in public DNS and cannot be faked. `sfmc-finder` detects it two ways:

1. **NS delegation**: the subdomain's nameservers point to `ns1.exacttarget.com` through `ns4.exacttarget.com`.
2. **CNAME fingerprint**: the subdomain is CNAME'd to SFMC infrastructure (`*.exacttarget.com`, `*.exacttarget.net`, `*.sfmc-content.com`, `*.marketingcloud.com`, and related domains).

Because this reads live DNS, every match is a company that is actually using SFMC right now, not a guess from a page scrape.

## Features

- **Async DNS at scale** using `aiodns` + `uvloop`, tuned for multi core machines.
- **Multiple candidate sources**: your own seed list, certificate transparency logs (crt.sh), and the Tranco, Majestic, and Umbrella top site lists.
- **32 SFMC subdomain prefixes** (`mail`, `email`, `click`, `track`, `news`, and more) combined with every root domain for broad coverage.
- **Auto resume**: interrupt with Ctrl+C and rerun the same command to continue from a checkpoint.
- **RDAP enrichment** to attach company name and registration details to each hit.
- **Export to JSON and CSV** for your CRM or sales workflow.
- Optional **rotating proxy support** (bring your own proxy list).

## Quick start

```bash
pip install -r requirements.txt   # aiohttp, aiodns, uvloop, dnspython, requests

# Seed domains only (about 1 minute)
python3 ns_domain_finder.py

# Add the Tranco top 20k
python3 ns_domain_finder.py --tranco 20000

# Certificate transparency scan (recommended: finds active SFMC certs)
python3 ns_domain_finder.py --crtsh

# Everything (2.5M+ domains, several hours)
python3 ns_domain_finder.py --full
```

Then build a report:

```bash
python3 generate_report.py     # summarize matches
python3 export_leads.py        # export enriched leads to CSV
```

## Scale guide

| Command | Root domains | Candidates | Est. time |
|---|---|---|---|
| `--tranco 400000` | ~400k | ~9.6M | ~20 min |
| `--tranco 1000000` | ~1M | ~24M | ~45 min |
| `--full` | ~2.5M unique + crt.sh | ~60M+ | 2 to 3 hrs |

For active SFMC users specifically, `--crtsh` is the highest signal source because it surfaces domains with live SFMC related TLS certificates.

## How it is organized

- `ns_domain_finder.py` main async scanner (NS + CNAME detection, sources, resume, enrichment)
- `simple_finder.py` minimal single file version for small lists
- `normalize_domains.py` clean and dedupe input domains
- `generate_report.py` summarize results
- `export_leads.py` export enriched leads to CSV
- `architecture.md`, `problem.md` design notes and detection rationale

## Notes

- You supply your own seed domains and (optionally) your own proxy list. No lead data or proxies ship with this repo.
- Use responsibly and within the terms of service of any data source you query.

## License

MIT
