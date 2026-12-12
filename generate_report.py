#!/usr/bin/env python3
"""
Generate a nice HTML report from results.json
Usage: python3 generate_report.py
Opens: report.html  (double-click to open in any browser)
"""

import json
import os
import sys
import webbrowser
from datetime import datetime

INPUT  = "results.json"
OUTPUT = "report.html"

with open(INPUT) as f:
    data = json.load(f)

records = data.get("records", [])
total   = data.get("total", len(records))
ns_count    = sum(1 for r in records if r.get("detection") == "ns")
cname_count = sum(1 for r in records if r.get("detection") == "cname")

# Group unique companies (by root domain)
def root(d): return ".".join(d.split(".")[-2:])
unique_companies = len({root(r["domain"]) for r in records})

# Build table rows
rows = []
for r in sorted(records, key=lambda x: x["domain"]):
    detection = r.get("detection","").upper()
    badge_color = "#2563eb" if detection == "NS" else "#7c3aed"
    mx_or_cname = r.get("cname_target") or r.get("mx") or "—"
    company = r.get("company") or "—"
    registrar = r.get("registrar") or "—"
    country = r.get("country") or "—"
    domain_root = root(r["domain"])

    rows.append(f"""
      <tr>
        <td class="seq">{r.get("seq","")}</td>
        <td class="domain">
          <a href="https://{r['domain']}" target="_blank">{r['domain']}</a>
          <span class="root">({domain_root})</span>
        </td>
        <td><span class="badge" style="background:{badge_color}">{detection}</span></td>
        <td class="mono">{r.get("ip","—")}</td>
        <td class="mono small">{mx_or_cname}</td>
        <td>{company}</td>
        <td class="small">{registrar}</td>
        <td class="center">{country}</td>
      </tr>""")

rows_html = "\n".join(rows)
generated = data.get("generated_at", datetime.utcnow().isoformat())

html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Salesforce / ExactTarget Customer Report</title>
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
         background: #f1f5f9; color: #1e293b; }}

  header {{ background: linear-gradient(135deg, #0ea5e9 0%, #6366f1 100%);
            color: white; padding: 28px 32px; }}
  header h1 {{ font-size: 1.6rem; font-weight: 700; margin-bottom: 6px; }}
  header p  {{ opacity: .8; font-size: .9rem; }}

  .stats {{ display: flex; gap: 16px; padding: 20px 32px; flex-wrap: wrap; }}
  .stat  {{ background: white; border-radius: 12px; padding: 16px 24px;
            box-shadow: 0 1px 3px rgba(0,0,0,.08); flex: 1; min-width: 140px; }}
  .stat .num {{ font-size: 2rem; font-weight: 800; color: #0ea5e9; }}
  .stat .lbl {{ font-size: .8rem; color: #64748b; margin-top: 2px; }}

  .controls {{ padding: 0 32px 16px; display: flex; gap: 12px; align-items: center; flex-wrap: wrap; }}
  .controls input {{ flex: 1; min-width: 200px; padding: 10px 16px;
                     border: 1px solid #cbd5e1; border-radius: 8px;
                     font-size: .95rem; outline: none; }}
  .controls input:focus {{ border-color: #0ea5e9; box-shadow: 0 0 0 3px rgba(14,165,233,.15); }}
  .controls select {{ padding: 10px 14px; border: 1px solid #cbd5e1;
                      border-radius: 8px; font-size: .9rem; outline: none;
                      background: white; cursor: pointer; }}

  .table-wrap {{ padding: 0 32px 40px; overflow-x: auto; }}
  table {{ width: 100%; border-collapse: collapse; background: white;
           border-radius: 12px; overflow: hidden;
           box-shadow: 0 1px 3px rgba(0,0,0,.08); font-size: .875rem; }}
  thead th {{ background: #f8fafc; padding: 12px 14px; text-align: left;
              font-weight: 600; color: #475569; border-bottom: 2px solid #e2e8f0;
              white-space: nowrap; cursor: pointer; user-select: none; }}
  thead th:hover {{ background: #f1f5f9; }}
  thead th.sorted-asc::after  {{ content: " ▲"; color: #0ea5e9; }}
  thead th.sorted-desc::after {{ content: " ▼"; color: #0ea5e9; }}
  tbody tr {{ border-bottom: 1px solid #f1f5f9; transition: background .1s; }}
  tbody tr:hover {{ background: #f8fafc; }}
  tbody tr:last-child {{ border-bottom: none; }}
  td {{ padding: 11px 14px; vertical-align: middle; }}

  .seq   {{ color: #94a3b8; font-size: .8rem; width: 42px; }}
  .domain a {{ color: #0ea5e9; text-decoration: none; font-weight: 500; }}
  .domain a:hover {{ text-decoration: underline; }}
  .root  {{ color: #94a3b8; font-size: .78rem; margin-left: 4px; }}
  .mono  {{ font-family: "SF Mono", monospace; font-size: .82rem; color: #475569; }}
  .small {{ font-size: .8rem; color: #64748b; }}
  .center {{ text-align: center; }}
  .badge {{ display: inline-block; padding: 2px 8px; border-radius: 99px;
            color: white; font-size: .72rem; font-weight: 700; letter-spacing: .04em; }}

  .count-bar {{ padding: 0 32px 8px; color: #64748b; font-size: .85rem; }}
  .hidden {{ display: none !important; }}

  @media (max-width: 768px) {{
    header, .stats, .controls, .table-wrap, .count-bar {{ padding-left: 16px; padding-right: 16px; }}
  }}
</style>
</head>
<body>

<header>
  <h1>Salesforce Marketing Cloud — Customer Report</h1>
  <p>Generated: {generated} &nbsp;·&nbsp; Source: results.json</p>
</header>

<div class="stats">
  <div class="stat"><div class="num">{total}</div><div class="lbl">Total domains found</div></div>
  <div class="stat"><div class="num">{unique_companies}</div><div class="lbl">Unique companies</div></div>
  <div class="stat"><div class="num">{ns_count}</div><div class="lbl">NS delegation</div></div>
  <div class="stat"><div class="num">{cname_count}</div><div class="lbl">CNAME detection</div></div>
</div>

<div class="controls">
  <input type="text" id="search" placeholder="🔍  Search domain, company, country, IP..." oninput="filterTable()">
  <select id="detectionFilter" onchange="filterTable()">
    <option value="">All types</option>
    <option value="NS">NS only</option>
    <option value="CNAME">CNAME only</option>
  </select>
  <select id="stackFilter" onchange="filterTable()">
    <option value="">All ET stacks</option>
    {chr(10).join(f'<option value="s{i}">Stack s{i}</option>' for i in [1,4,6,7,8,10,11,12,13,50,51])}
  </select>
</div>

<div class="count-bar" id="countBar">Showing {total} records</div>

<div class="table-wrap">
<table id="mainTable">
  <thead>
    <tr>
      <th onclick="sortTable(0)">#</th>
      <th onclick="sortTable(1)">Domain</th>
      <th onclick="sortTable(2)">Type</th>
      <th onclick="sortTable(3)">IP</th>
      <th onclick="sortTable(4)">MX / CNAME Target</th>
      <th onclick="sortTable(5)">Company</th>
      <th onclick="sortTable(6)">Registrar</th>
      <th onclick="sortTable(7)">Country</th>
    </tr>
  </thead>
  <tbody id="tableBody">
{rows_html}
  </tbody>
</table>
</div>

<script>
let sortCol = -1, sortAsc = true;

function filterTable() {{
  const q = document.getElementById('search').value.toLowerCase();
  const det = document.getElementById('detectionFilter').value;
  const stk = document.getElementById('stackFilter').value;
  const rows = document.querySelectorAll('#tableBody tr');
  let visible = 0;
  rows.forEach(row => {{
    const text = row.innerText.toLowerCase();
    const matchQ   = !q   || text.includes(q);
    const matchDet = !det || text.includes(det.toLowerCase());
    const matchStk = !stk || text.includes(stk + '.');
    if (matchQ && matchDet && matchStk) {{ row.classList.remove('hidden'); visible++; }}
    else {{ row.classList.add('hidden'); }}
  }});
  document.getElementById('countBar').textContent = `Showing ${{visible}} of {total} records`;
}}

function sortTable(col) {{
  const tbody = document.getElementById('tableBody');
  const rows = Array.from(tbody.querySelectorAll('tr'));
  if (sortCol === col) sortAsc = !sortAsc; else {{ sortCol = col; sortAsc = true; }}
  document.querySelectorAll('thead th').forEach((th, i) => {{
    th.classList.remove('sorted-asc','sorted-desc');
    if (i === col) th.classList.add(sortAsc ? 'sorted-asc' : 'sorted-desc');
  }});
  rows.sort((a, b) => {{
    const av = a.cells[col]?.innerText.trim() || '';
    const bv = b.cells[col]?.innerText.trim() || '';
    const n = parseFloat(av) - parseFloat(bv);
    const cmp = isNaN(n) ? av.localeCompare(bv) : n;
    return sortAsc ? cmp : -cmp;
  }});
  rows.forEach(r => tbody.appendChild(r));
}}
</script>
</body>
</html>"""

with open(OUTPUT, "w") as f:
    f.write(html)

print(f"[+] Report saved → {OUTPUT}")
print(f"[+] {total} records, {unique_companies} unique companies")
print(f"[+] Opening in browser...")

webbrowser.open(f"file://{os.path.abspath(OUTPUT)}")
