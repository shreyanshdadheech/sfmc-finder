"""
Fix for 3 issues in ns_domain_finder.py:
1. Company name has TLD at end (should be clean name)
2. Duplicates showing for same root domain
3. Root domain extraction incorrect for .org.br, .co.uk, etc.
"""

import re

def clean_company_name(company: str) -> str:
    """Extract clean company name from RDAP data, removing TLDs and special chars."""
    if not company:
        return ""
    
    # Convert to lowercase for processing
    cleaned = company.lower().strip()
    
    # Remove common TLDs/suffixes at the end
    tlds = ['.com', '.org', '.net', '.co', '.in', '.uk', '.us', '.de', '.fr', 
              '.br', '.mx', '.jp', '.cn', '.au', '.ca', '.es', '.it', 
              '.nl', '.se', '.be', '.ch', '.at', '.pl', '.ru', '.za',
              '.ltd', '.plc', '.gmbh', '.ag', '.sa', '.corp', '.inc']
    
    for tld in sorted(tlds, key=len, reverse=True):
        if cleaned.endswith(tld):
            cleaned = cleaned[:-len(tld)].rstrip('.')
            break
    
    # Remove leading/trailing whitespace and special chars
    cleaned = cleaned.strip('. \t-–_')
    
    # If empty after cleaning, return original
    if not cleaned:
        cleaned = company.lower()
    
    # Capitalize first letter of each word
    words = cleaned.split()
    if words:
        cleaned = ' '.join(w.capitalize() for w in words)
    else:
        cleaned = cleaned.capitalize() if cleaned else ""
    
    return cleaned


def root_domain_fixed(d: str) -> str:
    """Extract root domain properly handling multi-part TLDs and subdomains."""
    if not d or '.' not in d:
        return d
    
    # Known multi-part TLDs (must match exact)
    MULTI_TLDS = {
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
    }
    
    d_lower = d.lower()
    
    # Check for known multi-part TLDs
    for tld in sorted(MULTI_TLDS, key=len, reverse=True):
        if d_lower.endswith(tld):
            parts = d.split('.')
            tld_parts = tld.split('.')
            # We need at least one subdomain + the multi-part TLD
            if len(parts) > len(tld_parts):
                return '.'.join(parts[-(len(tld_parts) + 1):])
    
    # Default: last 2 parts for simple TLDs
    parts = d.split('.')
    if len(parts) >= 2:
        return '.'.join(parts[-2:])
    
    return d


# Test the functions
print("=" * 60)
print("Testing fix:")
print("=" * 60)

test_cases = [
    ("news.aasp.org.br", "aasp.org.br", "Aasp"),
    ("email.ab-inbev.com", "ab-inbev.com", "Ab-inbev"),
    ("go.ab-inbev.com", "ab-inbev.com", "Ab-inbev"),
    ("mail.aarons.com", "aarons.com", "Aarons"),
    ("reply.aava.fi", "aava.fi", "Aava"),
    ("promo.abarth.com", "abarth.com", "Abarth"),
]

for domain, expected_root, expected_company in test_cases:
    root = root_domain_fixed(domain)
    company = clean_company_name(root)
    print(f"  {domain:30} -> root: {root:20} -> company: {company:15}")
    print(f"     Expected: root={expected_root:20}, company={expected_company:15}")
    print()
