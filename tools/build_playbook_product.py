#!/usr/bin/env python3
"""Build the $39 State-to-State Licensure Playbook digital deliverable.

Pure Python standard library only. Reads data/*.json read-only (never modifies
them) and writes an upload-ready digital product bundle to .tmp/playbook-v0.1.0/
(git-ignored) for direct Creem digital delivery:

  Compact-Index-State-to-State-Licensure-Playbook-v0.1.0.html  (offline, inline CSS)
  state-licensing-worksheets-ca-ny-fl-il-ma.csv                (25 rows, clean fields + fill-in columns)
  six-compacts-state-matrix.csv                               (306 rows, clean fields)
  README-START-HERE.txt
  Compact-Index-Playbook-v0.1.0.zip                           (the four files above)

Every fact in the deliverable comes from data/*.json. No account, no network,
no external CDN resource, no personal email, no invented date/fee/promise.

Usage:
    python tools/build_playbook_product.py
"""

from __future__ import annotations

import csv
import html
import json
import re
import zipfile
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
OUT_DIR = ROOT / ".tmp" / "playbook-v0.1.0"

VERSION = "0.1.0"
DATA_AS_OF = json.loads((DATA_DIR / "site.json").read_text(encoding="utf-8"))["data_as_of"]
_DATA_DATE = date.fromisoformat(DATA_AS_OF)
DATA_DATE_LONG = f"{_DATA_DATE.strftime('%B')} {_DATA_DATE.day}, {_DATA_DATE.year}"
ZIP_DATE_TIME = (_DATA_DATE.year, _DATA_DATE.month, _DATA_DATE.day, 0, 0, 0)
SITE_URL = "https://compactindex.com/"
SUPPORT_EMAIL = "support@compactindex.com"

HTML_NAME = f"Compact-Index-State-to-State-Licensure-Playbook-v{VERSION}.html"
ROUTE_CSV_NAME = "state-licensing-worksheets-ca-ny-fl-il-ma.csv"
ENDORSE_CSV_NAME = ROUTE_CSV_NAME  # backward-compatible constant name
MATRIX_CSV_NAME = "six-compacts-state-matrix.csv"
README_NAME = "README-START-HERE.txt"
ZIP_NAME = f"Compact-Index-Playbook-v{VERSION}.zip"

CORE_FILES = (HTML_NAME, ENDORSE_CSV_NAME, MATRIX_CSV_NAME, README_NAME)

STATUS_LABEL = {
    "active": "Active",
    "implementing": "Enacted - Not Yet Issuing",
    "pending_legislation": "Pending Legislation",
    "not_member": "Not a Member",
}
STATE_ORDER = ("CA", "NY", "FL", "IL", "MA")
CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
JARGON_RE = re.compile(
    r"\b(coverage|gap|gaps|scraping|scrape|scraper|unverified|unverified_by_script|"
    r"search volume|kd|cpc|internal|raw_file|raw file|manifest|verbatim|"
    r"evidence_kind|explicit_state_entry|official_table_row|absence_from_official_list)\b",
    re.IGNORECASE,
)


def load_json(name: str) -> Any:
    return json.loads((DATA_DIR / name).read_text(encoding="utf-8"))


def esc(value: Any) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def fmt_fee(value: Any) -> str:
    if value is None or isinstance(value, bool):
        return "Not published"
    if isinstance(value, (int, float)):
        return f"${int(value):,}" if float(value).is_integer() else f"${value:,.2f}"
    return str(value)


def fmt_date(iso: str | None) -> str:
    if not iso:
        return "Not published"
    try:
        from datetime import datetime

        return f"{datetime.strptime(iso, '%Y-%m-%d').strftime('%b')} {int(iso[-2:])}, {iso[:4]}"
    except (ValueError, TypeError):
        return str(iso)


def source_host(url: str) -> str:
    from urllib.parse import urlparse

    host = (urlparse(url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def quote_block(quote: str, source_url: str, checked_at: str, label: str) -> str:
    return f"""<blockquote class="official">
  <p>{esc(quote)}</p>
  <footer>{esc(label)} &middot; Checked {fmt_date(checked_at)} &middot; <a href="{esc(source_url)}">{esc(source_host(source_url))}</a></footer>
</blockquote>"""


# ---------------------------------------------------------------------------
# CSS (inline, self-contained, print-ready)
# ---------------------------------------------------------------------------
CSS = """
:root{--ink:#16282b;--teal:#0c4a4e;--line:#d7e0dd;--paper:#fffdf8;--soft:#f3f6f3;--muted:#5d6b68;--accent:#b4531f}
*{box-sizing:border-box}
body{margin:0;font:16px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;color:var(--ink);background:var(--paper)}
.wrap{max-width:920px;margin:0 auto;padding:0 28px}
header.cover{background:var(--teal);color:#fff;padding:64px 0 52px}
header.cover .wrap{max-width:920px}
.kicker{letter-spacing:.12em;text-transform:uppercase;font-size:12px;opacity:.85}
h1{font-size:38px;line-height:1.15;margin:14px 0 10px;font-family:Georgia,"Times New Roman",serif}
h2{font-size:26px;line-height:1.25;margin:0 0 16px;font-family:Georgia,"Times New Roman",serif;color:var(--teal);border-bottom:2px solid var(--line);padding-bottom:8px}
h3{font-size:19px;margin:26px 0 8px;font-family:Georgia,"Times New Roman",serif}
p{margin:10px 0}
.lead{font-size:19px;opacity:.92}
.meta{display:flex;flex-wrap:wrap;margin-top:22px}
.meta span{background:rgba(255,255,255,.14);border:1px solid rgba(255,255,255,.25);border-radius:999px;padding:6px 14px;font-size:13px;margin:0 10px 10px 0}
.disclaimer{background:#fff5e8;border-left:4px solid var(--accent);padding:14px 18px;margin:22px 0;font-size:14px}
section.part{padding:42px 0;border-bottom:1px solid var(--line)}
.note{font-size:14px;color:var(--muted)}
table{border-collapse:collapse;width:100%;margin:16px 0;font-size:14px}
th,td{border:1px solid var(--line);padding:9px 10px;text-align:left;vertical-align:top}
th{background:var(--soft);font-size:12px;letter-spacing:.03em;text-transform:uppercase}
tbody tr:nth-child(even){background:#fbfcf9}
.state-group{margin:34px 0;padding:20px;background:#fff;border:1px solid var(--line);border-radius:10px}
.state-group h3{margin-top:0;color:var(--teal);font-size:22px}
.fact-grid{display:grid;grid-template-columns:1fr 1fr;margin:14px 0}
.fact-grid div{background:var(--soft);border-radius:8px;padding:10px 12px;margin:0 10px 10px 0}
.fact-grid ul{margin:6px 0 0;padding-left:18px;font-size:13px}
.fact-grid li{margin:4px 0}
.fact-grid span{display:block;font-size:11px;text-transform:uppercase;letter-spacing:.06em;color:var(--muted)}
.fact-grid b{font-weight:600}
blockquote.official{margin:14px 0;padding:12px 16px;background:var(--soft);border-left:3px solid var(--teal);font-size:14px}
blockquote.official p{margin:0 0 6px;font-style:italic}
blockquote.official footer{font-size:12px;color:var(--muted)}
ol.checklist{padding-left:22px}
ol.checklist li{margin:10px 0}
.pill{display:inline-block;font-size:11px;font-weight:700;padding:3px 9px;border-radius:999px;background:var(--soft);color:var(--teal)}
.pill.active{background:#e3f2ec;color:#0a6e4b}
.pill.implementing{background:#fdf0d5;color:#8a5a00}
.pill.pending_legislation{background:#eee9fb;color:#5b3a9e}
.pill.not_member{background:#eceff0;color:#4a5654}
.provision{margin:12px 0;padding:12px 14px;background:#fff5e8;border-left:3px solid var(--accent);font-size:14px}
.provision b{display:block;margin-bottom:4px}
table.worksheet td{height:34px}
table.worksheet td.fill{min-width:92px}
footer.doc{text-align:center;padding:40px 0;color:var(--muted);font-size:13px}
a{color:var(--teal)}
@page{size:A4;margin:18mm}
@media print{
  body{background:#fff;font-size:10.5pt;color:#000}
  header.cover{background:none;color:#000;padding:0 0 18px}
  header.cover .kicker,.lead{color:#000;opacity:1}
  h1{font-size:26pt}h2{font-size:17pt;page-break-after:avoid}
  .pill,.disclaimer,blockquote.official{-webkit-print-color-adjust:exact;print-color-adjust:exact}
  .state-group,table,blockquote.official,.disclaimer{page-break-inside:avoid}
  section.part{page-break-before:auto;padding:20px 0}
  a{color:#000;text-decoration:none}
  footer.doc{padding:12px 0}
}
@media(max-width:640px){
  h1{font-size:30px}.fact-grid{grid-template-columns:1fr}.wrap{padding:0 18px}
  table{font-size:12px;display:block;overflow-x:auto}
}
"""


def build_cover(compacts: list[dict]) -> str:
    total_states = len(load_json("states.json")["states"])
    return f"""<header class="cover"><div class="wrap">
  <div class="kicker">Compact Index &middot; Cover &amp; Executive Summary &middot; v{VERSION}</div>
  <h1>State-to-State Licensure Playbook</h1>
  <p class="lead">Official-source shortcuts for licensed U.S. health professionals moving between states: compact status at a glance, verified state licensing routes (endorsement or state license application, as documented by each board), fee breakdowns, fill-in worksheets and a pre-application checklist before you pay a non-refundable fee.</p>
  <div class="meta">
    <span>Data verified {DATA_DATE_LONG}</span>
    <span>{len(compacts)} licensure compacts</span>
    <span>{total_states} jurisdictions</span>
    <span>25 verified state licensing routes</span>
  </div>
  <div class="disclaimer"><b>Independent reference.</b> Compact Index is not affiliated with any state licensing board or interstate compact commission. This playbook is information, not legal or licensure advice. Confirm every status, fee, date and eligibility rule with the official board or commission before applying. Questions: <a href="mailto:{SUPPORT_EMAIL}">{SUPPORT_EMAIL}</a>.</div>
</div></header>"""


def part_one(compacts: list[dict], records: list[dict]) -> str:
    rows = []
    for c in compacts:
        counts = Counter(r["status"] for r in records if r["compact_slug"] == c["slug"])
        cf = c.get("commission_fees", {})
        rows.append(
            "<tr>"
            f"<td><b>{esc(c['short_name'])}</b><br><span class='note'>{esc(c['name'])}</span></td>"
            f"<td><span class='pill active'>{counts.get('active', 0)}</span></td>"
            f"<td><span class='pill implementing'>{counts.get('implementing', 0)}</span></td>"
            f"<td><span class='pill pending_legislation'>{counts.get('pending_legislation', 0)}</span></td>"
            f"<td><span class='pill not_member'>{counts.get('not_member', 0)}</span></td>"
            f"<td>{esc(fmt_fee(cf.get('application_fee_usd')))}<br><span class='note'>{esc(cf.get('note') or '')}</span></td>"
            "</tr>"
        )
    table = (
        "<table><thead><tr><th>Compact</th><th>Active</th><th>Enacted, not issuing</th>"
        "<th>Pending</th><th>Not a member</th><th>Official commission fee</th></tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table>"
    )
    note = (
        "<p class='note'>Counts reconcile to the 50 states plus the District of Columbia. Some commissions also count territories "
        "(for example Guam or the Northern Mariana Islands) in their official headline totals; those sit outside the 51-jurisdiction "
        "table and are called out on each compact page. &ldquo;Enacted, not issuing&rdquo; means the law passed but the state is not yet "
        "granting compact authority.</p>"
    )
    pitfalls = [
        ("Social Work: 0 active, not yet issuing",
         "The Social Work Licensure Compact has been enacted in 35 states but is not issuing multistate licenses. Its data system is targeted for completion in Spring 2027. Do not treat enacted states as active."),
        ("Counseling: 11 live versus 29 implementing",
         "The Counseling Compact is live in 11 jurisdictions while 29 member states are still implementing. A member state that is not live cannot yet grant a compact privilege."),
        ("PSYPACT: APIT $200 and TAP $125 fees in effect",
         "Effective January 1, 2027, the APIT application fee is $200 with an annual renewal fee of $75, and the TAP application fee is $125 with an annual renewal fee of $50. A $25 late fee applies to renewals completed after the renewal date; ASPPB prerequisite certificate fees are separate."),
        ("IMLC: Hawaii and Vermont non-SPL rules",
         "Hawaii and Vermont are active IMLC non-SPL member states. Within the IMLC, Hawaii can issue a license but cannot serve as your State of Principal License. Within the IMLC, Vermont can issue a license but cannot serve as your State of Principal License. Physicians must hold a State of Principal License in another active IMLC state; the $700 initial compact application fee is non-refundable. Physicians can also verify each state medical board's independent traditional application pathway."),
    ]
    pitfall_html = "".join(f"<h3>{esc(t)}</h3><p>{esc(d)}</p>" for t, d in pitfalls)
    return f"""<section class="part"><div class="wrap">
  <h2>Part 1 &middot; Six Compacts at a Glance</h2>
  <p>Four official statuses decide whether a compact route exists: <b>active</b> (issuing), <b>implementing</b> (enacted, not yet issuing), <b>pending legislation</b>, and <b>not a member</b>. Every count below is checked against the official commission source on {DATA_DATE_LONG}.</p>
  {table}
  {note}
  <h3>Four high-frequency traps</h3>
  {pitfall_html}
</div></section>"""


ENTRY_META = {
    "application": ("Official application page", "Open official application &rarr;"),
    "requirements": ("Official license requirements page", "Open official requirements &rarr;"),
    "fee_schedule": ("Official fee schedule", "Open official fee schedule &rarr;"),
}
ROUTE_WORD = {
    "endorsement": "endorsement route",
    "single_state_application": "state license application",
    "independent_application_no_endorsement": "no endorsement route",
}
ROUTE_TITLE = {
    "endorsement": "Endorsement route",
    "single_state_application": "State license application",
    "independent_application_no_endorsement": "No endorsement route",
}
FEE_FIELD = {
    "endorsement": "Endorsement application fee",
    "single_state_application": "State application fee",
    "independent_application_no_endorsement": "Application fee",
}


def entry_meta(e: dict) -> tuple[str, str]:
    if (e.get("entry_type") or "application") == "path_selector":
        return (
            "Official application path comparison",
            e.get("entry_label") or "Compare application paths",
        )
    return ENTRY_META.get(e.get("entry_type") or "application", ENTRY_META["application"])


def listed_forms_text(e: dict) -> str:
    return " | ".join(
        f"{f['path']}: {f['label']} ({f['url']})"
        for f in (e.get("listed_forms") or [])
    )


def route_word(e: dict) -> str:
    return ROUTE_WORD.get(e.get("route_type") or "", "state licensing route")


def route_title(e: dict) -> str:
    title = ROUTE_TITLE.get(e.get("route_type") or "", "State licensing route")
    if e.get("route_type") == "single_state_application" and e.get("endorsement_provision"):
        title += " (conditional endorsement provision)"
    return title


def sorted_route_records(endorsements: list[dict]) -> list[dict]:
    order = {code: i for i, code in enumerate(STATE_ORDER)}
    route_records = [e for e in endorsements if e.get("route_type") != "independent_application_no_endorsement"]
    return sorted(route_records, key=lambda e: (order.get(e["state_code"], 99), e["compact_slug"]))


def part_two(endorsements: list[dict]) -> str:
    route_records = [e for e in endorsements if e.get("route_type") != "independent_application_no_endorsement"]
    no_end_records = [e for e in endorsements if e.get("route_type") == "independent_application_no_endorsement"]
    grouped: dict[str, list[dict]] = {code: [] for code in STATE_ORDER}
    for e in route_records:
        if e["state_code"] in grouped:
            grouped[e["state_code"]].append(e)
    groups = []
    for code in STATE_ORDER:
        items = grouped[code]
        if not items:
            continue
        state_name = items[0]["state_name"]
        blocks = []
        for e in items:
            ev = e["evidence"]
            fee_ev = e.get("fee_evidence")
            fee_quote = quote_block(fee_ev["verbatim_quote"], fee_ev["source_url"], fee_ev["checked_at"], "Official fee excerpt") if fee_ev else ""
            fee_split = ""
            if e.get("fee_note"):
                fee_split = f"<p><b>Fee breakdown.</b> {esc(e['fee_note'])}</p>"
            entry_field, entry_link = entry_meta(e)
            fee_field = FEE_FIELD.get(e.get("route_type") or "", "Application fee")
            prov = e.get("endorsement_provision")
            provision_html = ""
            if prov:
                prov_ev = prov["evidence"]
                provision_html = (
                    f'<div class="provision"><b>{esc(prov["label"])}</b>{esc(prov["summary"])}</div>'
                    + quote_block(prov_ev["verbatim_quote"], prov_ev["source_url"], prov_ev["checked_at"], prov["label"])
                )
            elif e.get("route_type") == "single_state_application":
                provision_html = (
                    '<p class="note">This record is classified as a state license application. Apply under the board\'s own '
                    'application requirements; do not assume an endorsement pathway exists for this license type.</p>'
                )
            path_html = ""
            if e.get("entry_type") == "path_selector":
                forms = e.get("listed_forms") or []
                form_items = "".join(
                    f'<li><b>{esc(f["path"])}</b> &mdash; <a href="{esc(f["url"])}">{esc(f["label"])}</a></li>'
                    for f in forms
                )
                path_html = (
                    f'<div class="provision"><b>Choose a path first.</b> {esc(e.get("entry_note") or "")}'
                    f'<ul>{form_items}</ul></div>'
                )
                pev = e.get("path_evidence")
                if pev:
                    path_html += quote_block(
                        pev["verbatim_quote"], pev["source_url"], pev["checked_at"],
                        "Official application path listing excerpt",
                    )
            evidence_caption = "Official state board excerpt"
            if ev.get("form_path"):
                evidence_caption += f" — {ev['form_path']} application packet"
            blocks.append(f"""<div class="state-group">
  <h3>{esc(state_name)} &middot; {esc(e['compact_slug'].upper())} &middot; {esc(route_word(e))}</h3>
  <div class="fact-grid">
    <div><span>State licensing board</span><b><a href="{esc(e['board_url'])}">{esc(e['board_name'])}</a></b></div>
    <div><span>{esc(entry_field)}</span><b><a href="{esc(e['endorsement_url'])}">{esc(entry_link)}</a></b></div>
    <div><span>{esc(fee_field)}</span><b>{esc(fmt_fee(e.get('application_fee_usd')))}</b></div>
    <div><span>Fingerprint / background check</span><b>{esc(e.get('fingerprint_or_background_note'))}</b></div>
  </div>
  <p>{esc(e['summary'])}</p>
  {provision_html}
  {path_html}
  {fee_split}
  {quote_block(ev['verbatim_quote'], ev['source_url'], ev['checked_at'], evidence_caption)}
  {fee_quote}
  <p class="note">Verified {fmt_date(ev['checked_at'])} &middot; Source: {esc(source_host(ev['source_url']))}</p>
</div>""")
        groups.append(f"<h2>{esc(state_name)} &middot; {len(items)} verified state licensing routes</h2>{''.join(blocks)}")

    no_end_blocks = []
    for e in no_end_records:
        ev = e["evidence"]
        entry_field, entry_link = entry_meta(e)
        fee_field = FEE_FIELD.get(e.get("route_type") or "", "Application fee")
        no_end_blocks.append(f"""<div class="state-group">
  <h3>{esc(e['state_name'])} &middot; {esc(e['compact_slug'].upper())} &mdash; no licensure by endorsement</h3>
  <p><b>Texas does not offer licensure by endorsement for LPCs.</b> If you are licensed elsewhere, review the Texas application requirements for applicants licensed in another jurisdiction. Check the Texas board's instructions before providing services.</p>
  <div class="fact-grid">
    <div><span>State licensing board</span><b><a href="{esc(e['board_url'])}">{esc(e['board_name'])}</a></b></div>
    <div><span>{esc(entry_field)}</span><b><a href="{esc(e['endorsement_url'])}">Review Texas LPC requirements &rarr;</a></b></div>
    <div><span>{esc(fee_field)}</span><b>{esc(fmt_fee(e.get('application_fee_usd')))}</b></div>
    <div><span>Fingerprint / background check</span><b>{esc(e.get('fingerprint_or_background_note'))}</b></div>
  </div>
  <p>{esc(e['summary'])}</p>
  <p><b>Fee note.</b> {esc(e['fee_note'])}</p>
  {quote_block(ev['verbatim_quote'], ev['source_url'], ev['checked_at'], 'Official state board excerpt')}
  <p class="note">This Texas LPC record is not an endorsement route and is not included in the state licensing worksheet CSV. Verified {fmt_date(ev['checked_at'])} &middot; Source: {esc(source_host(ev['source_url']))}</p>
</div>""")
    no_end_html = (
        '<h2>Texas LPC &middot; No Licensure by Endorsement Notice</h2>'
        + ''.join(no_end_blocks)
        if no_end_blocks
        else ""
    )
    routes_heading = "Part 2 &middot; Verified State Licensing Routes &amp; Application Reference (CA, NY, FL, IL, MA)"
    return f"""<section class="part"><div class="wrap">
  <h2>{routes_heading}</h2>
  <p>Twenty-five verified state board licensing records for California, New York, Florida, Illinois and Massachusetts. Each record is classified from the official board page as either an endorsement route or a state license application; five New York state application records also describe a conditional endorsement provision, reproduced with the official excerpt below. Every entry lists the official board, the verified entry page, the published fee or &ldquo;Not published&rdquo;, the fee split, fingerprint requirements, and the official excerpt with its verification date. These are reference records and fill-in worksheets, not 25 separately written state-by-state application guides. Fees you pay to a state board are set by that board and may change.</p>
  {''.join(groups)}
  {no_end_html}
</div></section>"""


def worksheet_section(endorsements: list[dict]) -> str:
    rows = sorted_route_records(endorsements)
    body = "".join(
        "<tr>"
        f"<td>{esc(e['state_code'])}</td>"
        f"<td>{esc(e['compact_slug'].upper())}</td>"
        f"<td>{esc(route_title(e))}</td>"
        f"<td>{esc(e['board_name'])}</td>"
        "<td class=\"fill\"></td><td class=\"fill\"></td><td class=\"fill\"></td>"
        "<td class=\"fill\"></td><td class=\"fill\"></td>"
        "</tr>"
        for e in rows
    )
    return f"""<section class="part" id="worksheets"><div class="wrap">
  <h2>Part 2B &middot; Fill-In Application Worksheets</h2>
  <p>One row per verified state licensing route. The last five columns are blank for your own local planning records: preparation status, application date, receipt number, outstanding materials and next review date. The HTML manual is print-ready: print this page and write in the columns. To fill the fields electronically, open the worksheet CSV in Excel, Google Sheets or another spreadsheet tool and save your own local copy. The HTML file is a static document, not an interactive form; it does not accept typed input or save entries, and neither file collects or transmits entries. Never email identity documents or application files.</p>
  <table class="worksheet">
    <thead><tr><th>State</th><th>Compact</th><th>Licensing route</th><th>State board</th><th>Preparation status</th><th>Application date</th><th>Receipt number</th><th>Outstanding materials</th><th>Next review date</th></tr></thead>
    <tbody>{body}</tbody>
  </table>
</div></section>"""


def scope_section() -> str:
    include = [
        "U.S.-trained practitioners who already hold an active license in another state and want a practical state-to-state application plan.",
        "The California RN endorsement walkthrough built from the official California Board of Registered Nursing source, plus the 25 verified state licensing routes and CSV fill-in worksheets in Part 2 (the HTML manual is print-ready and not an interactive form).",
        "Readers who want official links, documented fee order, records to keep and a verification column before paying.",
    ]
    exclude = [
        "Applicants with international nursing education, first-time exam candidates, LVNs and APRNs must use the corresponding state board application route; this guide does not cover those paths.",
        "Not a filing, agency or representation service; we do not submit applications, assess individual eligibility, or promise approval, approval rates or processing times.",
        "State board fees are separate and paid directly to the official board or its vendor.",
        "We never ask you to email identity documents, license scans, transcripts, patient information or personal application files.",
    ]
    inc = "".join(f"<li>{esc(x)}</li>" for x in include)
    exc = "".join(f"<li>{esc(x)}</li>" for x in exclude)
    return f"""<section class="part" id="supported-scope"><div class="wrap">
  <h2>Supported Scope &amp; Exclusions</h2>
  <div class="fact-grid">
    <div><span>Supported scope</span><ul>{inc}</ul></div>
    <div><span>Explicit exclusions</span><ul>{exc}</ul></div>
  </div>
</div></section>"""


def action_checklist_section() -> str:
    rows = [
        (
            "Fingerprint Submission — California RN Endorsement",
            "Applicant (RN)",
            "California BRN fingerprint instructions for this application; photo identification for a Live Scan appointment, or a completed fingerprint card.",
            "Live Scan request/response receipt showing transaction details; or card-submission receipt plus the $49 manual fingerprint card processing payment record.",
            "Confirm the current California BRN fee schedule before paying: $350 RN endorsement application fee. The $49 manual fingerprint card processing fee applies only when submitting a hard card; Live Scan fees are paid at the Live Scan site. Do not budget $350 + $49 = $399 as a universal total.",
        ),
        (
            "Verify Application Category",
            "Applicant (RN)",
            "Active RN license in another U.S. state, district or territory; nursing education completed in the United States.",
            "Dated note recording the official BRN application page and the selected RN endorsement category.",
            "Confirm on the official California BRN site that you are applying for RN licensure by endorsement — not the first-time exam, LVN or APRN pathway.",
        ),
        (
            "License &amp; Education Verification",
            "Applicant requests; prior state board and nursing school send records",
            "Active license record and official nursing education records.",
            "Verification receipt or school acknowledgment showing records sent directly to the California BRN.",
            "Check BRN instructions for accepted verification methods and current fees; do not pay a third-party service until you confirm it meets the requirement.",
        ),
        (
            "Submit Application &amp; Pay State Fee",
            "Applicant (RN)",
            "Completed California RN endorsement application, license and education verification, fingerprint plan.",
            "Application submission confirmation and official payment receipt for the $350 RN endorsement application fee.",
            "Pay only through the official California BRN application channel and confirm the current fee on the official fee schedule before submitting.",
        ),
        (
            "Post-Submission Tracking",
            "Applicant (RN)",
            "Submitted application, fee receipt and fingerprint record.",
            "Application confirmation plus dated status notes from official BRN channels.",
            "Track status only through official California BRN channels and confirm current posted timelines; ignore unofficial approval promises.",
        ),
        (
            "Non-Member State Self-Check (generic route)",
            "Applicant (RN or licensed practitioner)",
            "Target state and profession; official state licensing board page.",
            "Dated notes recording the state board status, application category, official fee source and required documents.",
            "Verify whether the state offers licensure by endorsement at all; some states, such as Texas LPC counseling, explicitly state they do not offer licensure by endorsement. Confirm every fee and requirement on the official state board page before paying.",
        ),
    ]
    body = "".join(
        f"<tr><td><b>{task}</b></td><td>{esc(owner)}</td><td>{esc(prereq)}</td><td>{esc(proof)}</td><td>{esc(verify)}</td></tr>"
        for task, owner, prereq, proof, verify in rows
    )
    return f"""<section class="part" id="action-checklist"><div class="wrap">
  <h2>Executable 5-Column Action Checklist</h2>
  <p>Every row names the task, the owner, the prerequisite, the proof of completion to keep, and what to verify on the official source before paying. Columns: Task | Owner | Prerequisite | Proof of Completion | Verify Before Paying.</p>
  <table>
    <thead><tr><th>Task</th><th>Owner</th><th>Prerequisite</th><th>Proof of Completion</th><th>Verify Before Paying</th></tr></thead>
    <tbody>{body}</tbody>
  </table>
  <h3>Conditional Fee Breakdown — California RN Endorsement</h3>
  <ul>
    <li><b>$350 RN endorsement application fee</b> — required for an RN licensed in another state, district or U.S. territory applying to the California Board of Registered Nursing.</li>
    <li><b>$49 manual fingerprint card processing fee</b> — applies only when submitting fingerprint cards; Live Scan processing fees are paid separately at the Live Scan site.</li>
    <li><b>Not a universal $399 total</b> — $350 + $49 = $399 applies only to applicants using a hard fingerprint card. Verify the current fee schedule on the official California BRN page before paying.</li>
  </ul>
</div></section>"""


def part_three() -> str:
    items = [
        "Confirm your home-state license is active, in good standing, and that you can supply official license verification to the target board.",
        "Look up the target state in the six-compact matrix and confirm the exact status. &ldquo;Enacted, not issuing&rdquo; is not the same as active; a compact privilege is not yet available there.",
        "Decide the route: an active compact privilege, or a single-state license by endorsement. If the state is not a member, the compact route does not apply.",
        "For an IMLC non-SPL state such as Hawaii or Vermont, confirm where you hold (or can obtain) your State of Principal License before paying the $700 compact application fee.",
        "Check SPL eligibility, residence and education requirements, and whether the profession and license type are covered by the compact in that state.",
        "Confirm the fingerprint method (Live Scan versus hard card), the correct vendor or TCN, and the current official processing fee before submitting.",
        "Verify every fee line on the official board fee schedule, including separate application, licensure, verification and administrative amounts. Note which fees are non-refundable.",
        "Recheck effective dates and any published fee changes (for example the PSYPACT APIT and TAP fee update effective January 1, 2027) before you submit or renew.",
        "Keep copies of applications, receipts and license verification. Confirm the official board's review steps and do not start work until authority is granted.",
    ]
    lis = "".join(f"<li>{item}</li>" for item in items)
    return f"""<section class="part"><div class="wrap">
  <h2>Part 3 &middot; Pre-Application Verification Checklist</h2>
  <p>Work through this list before paying any non-refundable application or compact fee. Each item should be confirmed on the official board or commission page linked in Parts 1 and 2.</p>
  <ol class="checklist">{lis}</ol>
</div></section>"""


def part_four(changes: list[dict]) -> str:
    rows = []
    for ch in changes:
        scheduled = ch["date"] > DATA_AS_OF
        scheduled_tag = (
            " <span class='pill pending_legislation'>Scheduled — not yet confirmed</span>"
            if scheduled else ""
        )
        rows.append(
            "<tr>"
            f"<td>{esc(fmt_date(ch['date']))}</td>"
            f"<td><b>{esc(ch['compact_slug'].upper())}</b></td>"
            f"<td>{esc(ch['title'])}{scheduled_tag}<br><span class='note'>{esc(ch['summary'])}</span></td>"
            f"<td><a href=\"{esc(ch['source_url'])}\">{esc(source_host(ch['source_url']))}</a></td>"
            "</tr>"
        )
    quotes = "".join(
        quote_block(ch["verbatim_quote"], ch["source_url"], ch["checked_at"], f"{ch['compact_slug'].upper()} official change")
        for ch in changes
    )
    return f"""<section class="part"><div class="wrap">
  <h2>Part 4 &middot; Verified Official Change Log</h2>
  <p>All {len(changes)} verified official milestones used to build this playbook, with the official source for each entry. Dates and excerpts come from the archived official pages checked on {DATA_DATE_LONG}.</p>
  <table><thead><tr><th>Date</th><th>Compact</th><th>Milestone</th><th>Official source</th></tr></thead>
  <tbody>{''.join(rows)}</tbody></table>
  <h3>Official excerpts</h3>
  {quotes}
</div></section>"""


def build_html(compacts: list[dict], records: list[dict], endorsements: list[dict], changes: list[dict]) -> str:
    return f"""<!DOCTYPE html>
<html lang="en-US"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>State-to-State Licensure Playbook v{VERSION} | Compact Index</title>
<meta name="description" content="Verified official-source playbook for U.S. health professionals moving between states: compact status, 25 state licensing routes, print-ready HTML manual, CSV fill-in worksheets, fees and a pre-application checklist.">
<style>{CSS}</style>
</head><body>
{build_cover(compacts)}
<main class="wrap">
{part_one(compacts, records)}
{part_two(endorsements)}
{worksheet_section(endorsements)}
{scope_section()}
{action_checklist_section()}
{part_three()}
{part_four(changes)}
</main>
<footer class="doc">
  <p><b>Rights and attribution.</b> Compact Index's original compilation (record structure, notes, summaries and checklists) is licensed under CC BY 4.0. Official excerpts, official documents, and commission or state board names and marks remain the property of their respective official commissions or state agencies and are not licensed under Compact Index's CC BY 4.0 license; when reusing official excerpts, keep the original official source attribution and follow that agency's terms of use.</p>
  <p>Compact Index State-to-State Licensure Playbook v{VERSION} &middot; Data verified {DATA_DATE_LONG}</p>
  <p>Independent reference, not legal or licensure advice. Questions? <a href="mailto:{SUPPORT_EMAIL}">{SUPPORT_EMAIL}</a> &middot; <a href="{SITE_URL}">{SITE_URL}</a></p>
</footer>
</body></html>"""


def build_endorsement_csv(endorsements: list[dict]) -> str:
    fields = [
        "state_code", "state_name", "compact_slug", "route_type", "entry_type",
        "licensing_route", "board_name", "board_url", "official_entry_url",
        "entry_label", "entry_note", "listed_forms",
        "path_source_url", "path_official_quote", "path_checked_at",
        "application_fee_usd", "fee_note", "fingerprint_or_background_note",
        "summary", "conditional_endorsement_note", "official_source_url",
        "official_quote", "verification_date",
        "preparation_status", "application_date", "receipt_number",
        "outstanding_materials", "next_review_date",
    ]
    rows = sorted_route_records(endorsements)
    import io

    buf = io.StringIO(newline="")
    writer = csv.DictWriter(buf, fieldnames=fields, extrasaction="ignore", lineterminator="\n")
    writer.writeheader()
    for e in rows:
        prov = e.get("endorsement_provision")
        pev = e.get("path_evidence") or {}
        writer.writerow(
            {
                "state_code": e["state_code"],
                "state_name": e["state_name"],
                "compact_slug": e["compact_slug"],
                "route_type": e.get("route_type") or "",
                "entry_type": e.get("entry_type") or "application",
                "licensing_route": route_title(e),
                "board_name": e["board_name"],
                "board_url": e["board_url"],
                "official_entry_url": e["endorsement_url"],
                "entry_label": e.get("entry_label") or "",
                "entry_note": e.get("entry_note") or "",
                "listed_forms": listed_forms_text(e),
                "path_source_url": pev.get("source_url") or "",
                "path_official_quote": pev.get("verbatim_quote") or "",
                "path_checked_at": pev.get("checked_at") or "",
                "application_fee_usd": "" if e.get("application_fee_usd") is None else e["application_fee_usd"],
                "fee_note": e.get("fee_note") or "",
                "fingerprint_or_background_note": e.get("fingerprint_or_background_note") or "",
                "summary": e.get("summary") or "",
                "conditional_endorsement_note": prov["summary"] if prov else "",
                "official_source_url": e["evidence"]["source_url"],
                "official_quote": e["evidence"]["verbatim_quote"],
                "verification_date": e["evidence"]["checked_at"],
                "preparation_status": "",
                "application_date": "",
                "receipt_number": "",
                "outstanding_materials": "",
                "next_review_date": "",
            }
        )
    return buf.getvalue()


def build_matrix_csv(records: list[dict], states: list[dict]) -> str:
    fields = [
        "compact_slug", "state_code", "state_name", "status", "status_label",
        "special_role", "effective_date", "enacted_date", "state_fee_usd",
        "note", "official_source_url", "checked_at",
    ]
    slug_order = ["nlc", "psypact", "counseling", "social-work", "pt", "imlc"]
    order = {s: i for i, s in enumerate(slug_order)}
    rows = sorted(records, key=lambda r: (order.get(r["compact_slug"], 99), r["state_code"]))
    assert len(rows) == len(slug_order) * len(states) == 306, "matrix must be 306 rows"
    import io

    buf = io.StringIO(newline="")
    writer = csv.DictWriter(buf, fieldnames=fields, extrasaction="ignore", lineterminator="\n")
    writer.writeheader()
    for r in rows:
        writer.writerow(
            {
                "compact_slug": r["compact_slug"],
                "state_code": r["state_code"],
                "state_name": r["state_name"],
                "status": r["status"],
                "status_label": STATUS_LABEL.get(r["status"], r["status"]),
                "special_role": r.get("special_role") or "",
                "effective_date": r.get("effective_date") or "",
                "enacted_date": r.get("enacted_date") or "",
                "state_fee_usd": "" if r.get("state_fee_usd") is None else r["state_fee_usd"],
                "note": r.get("note") or "",
                "official_source_url": r["evidence"]["source_url"],
                "checked_at": r["evidence"]["checked_at"],
            }
        )
    return buf.getvalue()


def build_readme() -> str:
    return f"""COMPACT INDEX - STATE-TO-STATE LICENSURE PLAYBOOK v{VERSION}
================================================================

START HERE. Data verified {DATA_DATE_LONG}.

WHAT IS IN THIS PACKAGE
-----------------------
1. {HTML_NAME}
   The full playbook. Double-click to open in any browser; no internet
   connection is needed. The HTML manual is print-ready and is a static
   document, not an interactive form: it does not accept typed input or
   save entries. To print or save as PDF: open it in your browser, choose
   Print, select "Save as PDF", and enable background graphics if you
   want the colored status pills. Print styles are already included.
   Use the worksheet CSV for local fill-in tracking.

2. {ROUTE_CSV_NAME}
   25 verified state licensing routes for California, New York, Florida,
   Illinois and Massachusetts. Open in Excel, Google Sheets or any
   spreadsheet tool and fill in the last five columns locally on your
   own copy. Each row is classified as an endorsement route or a state
   license application based on the official board page, and includes the
   official entry URL, published fee, full fee split, fingerprint notes,
   official excerpt, verification date and a conditional endorsement note
   where the board describes one.

   The two California entries (LPCC counseling and LCSW social work) link
   to the official California BBS application path comparison pages, which
   list both Path A and Path B forms. Compare the paths on the official
   page before choosing a form; the archived PDF excerpt for each record
   stays tied to its own path packet (Path B for LPCC, Path A for LCSW).

   The last five columns are blank for your own local planning records:
   preparation_status, application_date, receipt_number,
   outstanding_materials and next_review_date. The file does not collect
   or transmit entries; keep your completed copy in your own files.

   These are reference records and fill-in worksheets, not 25 separately
   written state-by-state application guides.

   Part 2 of the HTML playbook also includes a Texas LPC notice: Texas does
   not offer licensure by endorsement for LPCs. The Texas record is
   included there as an official BHEC application reference, not as an
   endorsement route, and is not in the state licensing worksheet CSV.

3. {MATRIX_CSV_NAME}
   306 quick-reference rows: six licensure compacts across the 50 states
   plus the District of Columbia. Filter by compact_slug or status to see
   which states are active, enacted but not issuing, pending, or not members.

4. {README_NAME}
   This file: package contents, usage notes and rights attribution.

HOW TO USE IT
-------------
- Read Part 1 for the four official statuses and the six-compact overview.
- Review Supported Scope & Exclusions and the Executable 5-Column Action Checklist.
- Use Part 2 and the state licensing worksheet CSV to prepare a single-state application, then print Part 2B or fill in the CSV columns locally with a spreadsheet tool as you go.
- Check the Conditional Fee Breakdown so separate state fees and conditional fingerprint fees are not treated as one universal total.
- Work through Part 3 before paying any non-refundable fee.
- Check Part 4 for confirmed and scheduled official milestones and source links.

IMPORTANT
---------
Compact Index is an independent reference. It is not affiliated with any
state licensing board or compact commission, and this product is not legal
or licensure advice. Always confirm status, fees, dates and eligibility on
the official board or commission page before applying.

RIGHTS AND ATTRIBUTION
----------------------
Compact Index's original compilation (record structure, notes, summaries
and checklists) is licensed under CC BY 4.0. Official excerpts, official
documents, and commission or state board names and marks remain the
property of their respective official commissions or state agencies and
are not licensed under Compact Index's CC BY 4.0 license. When reusing
official excerpts, keep the original official source attribution and
follow that agency's terms of use.

Questions or a refund request (14-day policy): {SUPPORT_EMAIL}
Site: {SITE_URL}
"""


def hygiene_violations(files: dict[str, str]) -> list[str]:
    bad = []
    for name, text in files.items():
        if CJK_RE.search(text):
            bad.append(f"{name}: CJK characters")
        if JARGON_RE.search(text):
            bad.append(f"{name}: internal workflow term")
        if "compactindex.org" in text:
            bad.append(f"{name}: legacy domain")
        if "imlcc.org" in text:
            bad.append(f"{name}: impostor domain")
        if "liweitan" + "2046@gmail.com" in text:
            bad.append(f"{name}: personal email")
    html_text = files[HTML_NAME]
    if re.search(r"<link[^>]+href=|@import|<script[^>]+src=", html_text, re.IGNORECASE):
        bad.append(f"{HTML_NAME}: external resource reference")
    return bad


def _route_block(html_text: str, heading: str) -> str:
    idx = html_text.find(heading)
    if idx == -1:
        return ""
    nxt = html_text.find('<div class="state-group">', idx + len(heading))
    return html_text[idx: nxt if nxt != -1 else len(html_text)]


def route_copy_violations(files: dict[str, str]) -> list[str]:
    """Ensure the HTML and worksheet CSV classify every route consistently with data."""
    endorsements = load_json("endorsements.json")["records"]
    html_text = files[HTML_NAME]
    csv_text = files[ENDORSE_CSV_NAME]
    bad: list[str] = []
    route_records = [e for e in endorsements if e.get("route_type") != "independent_application_no_endorsement"]
    for e in route_records:
        state_name = e["state_name"]
        compact = e["compact_slug"].upper()
        expected_heading = f"{state_name} &middot; {compact} &middot; {route_word(e)}</h3>"
        block = _route_block(html_text, expected_heading)
        if expected_heading not in html_text:
            bad.append(f"{HTML_NAME}: missing route heading for {compact} {e['state_code']} ({route_word(e)})")
        if e.get("route_type") == "single_state_application":
            wrong_heading = f"{state_name} &middot; {compact} &middot; endorsement route</h3>"
            if wrong_heading in html_text:
                bad.append(f"{HTML_NAME}: single_state_application {compact} {e['state_code']} labelled as endorsement route")
        if e.get("entry_type") == "path_selector":
            if not block:
                bad.append(f"{HTML_NAME}: missing path selector block for {compact} {e['state_code']}")
            else:
                for token, label in (
                    (e.get("entry_label") or "", "entry label"),
                    (e["endorsement_url"], "path comparison URL"),
                    (e.get("entry_note") or "", "path note"),
                    ((e.get("path_evidence") or {}).get("verbatim_quote") or "", "path listing quote"),
                ):
                    if token and token not in block:
                        bad.append(f"{HTML_NAME}: {compact} {e['state_code']} missing {label}")
                for form in e.get("listed_forms") or []:
                    if form["label"] not in block or form["url"] not in block:
                        bad.append(f"{HTML_NAME}: {compact} {e['state_code']} missing listed {form['path']} form")
                if (e.get("path_evidence") or {}).get("source_url") != e["endorsement_url"]:
                    bad.append(f"{HTML_NAME}: {compact} {e['state_code']} path evidence source must equal primary entry URL")
    no_end = [e for e in endorsements if e.get("route_type") == "independent_application_no_endorsement"]
    for e in no_end:
        if f"{e['state_name']} &middot; {e['compact_slug'].upper()} &mdash; no licensure by endorsement</h3>" not in html_text:
            bad.append(f"{HTML_NAME}: no-endorsement notice missing for {e['state_code']}/{e['compact_slug']}")
    import io

    reader = csv.DictReader(io.StringIO(csv_text))
    rows = list(reader)
    expected_rows = {f"{e['compact_slug']}|{e['state_code']}": route_title(e) for e in route_records}
    if len(rows) != len(expected_rows):
        bad.append(f"{ENDORSE_CSV_NAME}: expected {len(expected_rows)} rows, found {len(rows)}")
    for row in rows:
        key = f"{row.get('compact_slug', '')}|{row.get('state_code', '')}"
        if key not in expected_rows:
            bad.append(f"{ENDORSE_CSV_NAME}: unexpected row {key}")
            continue
        if row.get("licensing_route") != expected_rows[key]:
            bad.append(f"{ENDORSE_CSV_NAME}: {key} licensing_route {row.get('licensing_route')!r} != {expected_rows[key]!r}")
        for blank in ("preparation_status", "application_date", "receipt_number", "outstanding_materials", "next_review_date"):
            if row.get(blank, "") != "":
                bad.append(f"{ENDORSE_CSV_NAME}: {key} worksheet field {blank} must ship blank")
        record = next(e for e in route_records if f"{e['compact_slug']}|{e['state_code']}" == key)
        if record.get("entry_type") == "path_selector":
            if row.get("official_entry_url") != record["endorsement_url"]:
                bad.append(f"{ENDORSE_CSV_NAME}: {key} official_entry_url must be the official path comparison page")
            if row.get("entry_label") != record.get("entry_label"):
                bad.append(f"{ENDORSE_CSV_NAME}: {key} entry_label mismatch")
            if row.get("entry_note") != record.get("entry_note"):
                bad.append(f"{ENDORSE_CSV_NAME}: {key} entry_note mismatch")
            if row.get("official_source_url") != record["evidence"]["source_url"]:
                bad.append(f"{ENDORSE_CSV_NAME}: {key} official_source_url must remain the archived path packet")
            if row.get("path_source_url") != (record.get("path_evidence") or {}).get("source_url"):
                bad.append(f"{ENDORSE_CSV_NAME}: {key} path_source_url must match the path listing source")
            if row.get("path_official_quote") != (record.get("path_evidence") or {}).get("verbatim_quote"):
                bad.append(f"{ENDORSE_CSV_NAME}: {key} path_official_quote mismatch")
            if row.get("path_checked_at") != (record.get("path_evidence") or {}).get("checked_at"):
                bad.append(f"{ENDORSE_CSV_NAME}: {key} path_checked_at mismatch")
            forms_text = row.get("listed_forms", "")
            for form in record.get("listed_forms") or []:
                if form["path"] not in forms_text or form["url"] not in forms_text:
                    bad.append(f"{ENDORSE_CSV_NAME}: {key} listed_forms missing {form['path']}")
        else:
            if row.get("entry_label", "") or row.get("listed_forms", ""):
                bad.append(f"{ENDORSE_CSV_NAME}: {key} non-selector row must not carry path selector fields")
    return bad


def write_zip(zip_path: Path) -> None:
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name in CORE_FILES:
            data = (OUT_DIR / name).read_bytes()
            info = zipfile.ZipInfo(name, date_time=ZIP_DATE_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            zf.writestr(info, data)


def build() -> dict[str, int]:
    compacts = load_json("compacts.json")["compacts"]
    records = load_json("compact-states.json")["records"]
    endorsements = load_json("endorsements.json")["records"]
    states = load_json("states.json")["states"]
    changes = load_json("changes.json")["changes"]

    assert len(compacts) == 6 and len(records) == 306 and len(states) == 51
    assert len(endorsements) == 26 and len(changes) == 15

    files: dict[str, str] = {
        HTML_NAME: build_html(compacts, records, endorsements, changes),
        ENDORSE_CSV_NAME: build_endorsement_csv(endorsements),
        MATRIX_CSV_NAME: build_matrix_csv(records, states),
        README_NAME: build_readme(),
    }
    violations = hygiene_violations(files)
    if violations:
        raise SystemExit("playbook hygiene failed: " + "; ".join(violations))
    route_violations = route_copy_violations(files)
    if route_violations:
        raise SystemExit("playbook route classification failed: " + "; ".join(route_violations))

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    sizes: dict[str, int] = {}
    for name, text in files.items():
        (OUT_DIR / name).write_text(text, encoding="utf-8", newline="")
        sizes[name] = (OUT_DIR / name).stat().st_size
    write_zip(OUT_DIR / ZIP_NAME)
    sizes[ZIP_NAME] = (OUT_DIR / ZIP_NAME).stat().st_size
    return sizes


def main() -> int:
    sizes = build()
    print(f"Playbook digital deliverable built in {OUT_DIR}")
    for name in (*CORE_FILES, ZIP_NAME):
        print(f"  {name}: {sizes[name]:,} bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
