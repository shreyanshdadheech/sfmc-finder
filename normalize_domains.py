#!/usr/bin/env python3
"""
Domain List Normalizer
======================
Extracts and normalizes domains from various formats (markdown, CSV, text).
Outputs clean root domains ready for ns_domain_finder.py --input
"""

import re
import sys
from pathlib import Path

def extract_root_domain(domain: str) -> str:
    """
    Extract root domain handling multi-level TLDs like .gov.in, .co.uk, .ac.id
    """
    domain = domain.strip().lower()

    # Remove protocol and path
    domain = re.sub(r'^https?://', '', domain)
    domain = domain.split('/')[0]
    domain = domain.split(':')[0]

    # Remove www prefix
    domain = re.sub(r'^www\.', '', domain)

    parts = domain.split('.')

    # Multi-level TLDs (country code + second-level)
    cc_tlds = {
        # India
        '.gov.in', '.ac.in', '.edu.in', '.res.in', '.nic.in', '.mil.in',
        # UK
        '.co.uk', '.gov.uk', '.ac.uk', '.org.uk', '.me.uk', '.sch.uk',
        # Indonesia
        '.ac.id', '.co.id', '.go.id', '.sch.id',
        # Japan
        '.ac.jp', '.co.jp', '.go.jp', '.ne.jp', '.or.jp',
        # Australia
        '.edu.au', '.gov.au', '.csiro.au',
        # Brazil
        '.gov.br', '.edu.br', '.com.br',
        # China
        '.edu.cn', '.gov.cn', '.ac.cn',
        # Others
        '.gov.au', '.gov.nz', '.gov.za', '.gov.sg', '.gov.my',
        '.ac.nz', '.ac.za', '.ac.sg', '.ac.uk',
    }

    # Check for multi-level TLD match
    domain_lower = '.' + '.'.join(parts[-4:] if len(parts) >= 4 else parts)
    for tld in cc_tlds:
        if domain_lower.endswith(tld):
            # Find the part before the multi-level TLD
            tld_parts = tld.lstrip('.').split('.')
            if len(parts) > len(tld_parts):
                return '.'.join(parts[-(len(tld_parts)+1):])
            return domain

    # Standard TLD - take last 2 parts
    if len(parts) >= 2:
        return '.'.join(parts[-2:])

    return domain


def normalize_file(input_file: str, output_file: str = None,
                   filter_digits: bool = False,
                   filter_underscores: bool = False,
                   min_length: int = 4):
    """
    Normalize a file containing domains in various formats.

    Args:
        input_file: Path to input file (md, txt, csv)
        output_file: Path to output file (default: input_file + .normalized.txt)
        filter_digits: Remove domains containing digits (e.g., 1800flowers.com)
        filter_underscores: Remove domains with underscores
        min_length: Minimum domain length
    """
    domains = set()

    with open(input_file, 'r', encoding='utf-8', errors='ignore') as f:
        content = f.read()

    # Pattern to match domains
    # Handles: "- domain.com", "domain.com", "1,domain.com" (CSV), etc.
    domain_pattern = re.compile(
        r'(?:^[\s\-\*]*|[,\'"]+)'  # Prefix chars
        r'([a-zA-Z][a-zA-Z0-9\-]*(?:\.[a-zA-Z][a-zA-Z0-9\-]*)+)'  # Domain
        r'(?:[,\'"\s]|$)',  # Suffix chars
        re.MULTILINE
    )

    for match in domain_pattern.finditer(content):
        domain = match.group(1).strip().lower()

        # Skip headers/numbers
        if domain.startswith('#') or domain.isdigit():
            continue

        # Apply filters
        if filter_digits and any(c.isdigit() for c in domain):
            continue
        if filter_underscores and '_' in domain:
            continue
        if len(domain) < min_length:
            continue

        # Extract root domain
        root = extract_root_domain(domain)
        if root:
            domains.add(root)

    # Sort and prepare output
    sorted_domains = sorted(domains)

    if output_file is None:
        output_file = input_file.rsplit('.', 1)[0] + '_normalized.txt'

    with open(output_file, 'w', encoding='utf-8') as f:
        for d in sorted_domains:
            f.write(d + '\n')

    print(f"✓ Normalized {len(sorted_domains):,} unique root domains")
    print(f"✓ Output: {output_file}")

    # Show sample
    if sorted_domains:
        print(f"\n  Sample (first 10):")
        for d in sorted_domains[:10]:
            print(f"    {d}")
        if len(sorted_domains) > 10:
            print(f"    ... and {len(sorted_domains)-10:,} more")

    return sorted_domains


def main():
    import argparse
    parser = argparse.ArgumentParser(description="Normalize domain lists")
    parser.add_argument("input", help="Input file (md, txt, csv)")
    parser.add_argument("-o", "--output", help="Output file (default: input_normalized.txt)")
    parser.add_argument("--filter-digits", action="store_true",
                        help="Remove domains containing digits")
    parser.add_argument("--filter-underscores", action="store_true",
                        help="Remove domains with underscores")
    parser.add_argument("--min-length", type=int, default=4,
                        help="Minimum domain length (default: 4)")
    args = parser.parse_args()

    normalize_file(
        args.input,
        args.output,
        filter_digits=args.filter_digits,
        filter_underscores=args.filter_underscores,
        min_length=args.min_length
    )


if __name__ == "__main__":
    main()
