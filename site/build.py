#!/usr/bin/env python3
"""Compact Index static site builder.

Pure Python (standard library only) generator. Reads data/*.json, renders about
375 server-side HTML pages into site/dist/, plus static CSS/JS, open-data exports,
Atom feed, sitemap, robots.txt, _headers and llms.txt.

Usage:
    python site/build.py
"""

from __future__ import annotations

import csv
import hashlib
import html
import json
import os
import re
import shutil
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
SITE_DIR = Path(__file__).resolve().parent
STATIC_DIR = SITE_DIR / "static"
DIST = Path(os.environ.get("COMPACT_DIST_DIR") or (SITE_DIR / "dist"))
DATA_DIR = ROOT / "data"

sys.path.insert(0, str(SITE_DIR))
sys.path.insert(0, str(ROOT))
import us_map  # noqa: E402
from tools.jobs.residence import describe_residence, enrich_job_residence  # noqa: E402
from tools.production_commerce_gate import routes_config as job_routes_config  # noqa: E402

# ---------------------------------------------------------------------------
# Load data (read-only)
# ---------------------------------------------------------------------------
SITE = json.loads((DATA_DIR / "site.json").read_text(encoding="utf-8"))
STATES = json.loads((DATA_DIR / "states.json").read_text(encoding="utf-8"))["states"]
COMPACTS = json.loads((DATA_DIR / "compacts.json").read_text(encoding="utf-8"))["compacts"]
RECORDS = json.loads((DATA_DIR / "compact-states.json").read_text(encoding="utf-8"))["records"]
CHANGES = json.loads((DATA_DIR / "changes.json").read_text(encoding="utf-8"))["changes"]
ENDORSEMENTS_PAYLOAD = json.loads((DATA_DIR / "endorsements.json").read_text(encoding="utf-8"))
ENDORSEMENTS = ENDORSEMENTS_PAYLOAD["records"]

SITE_URL = SITE["site_url"].rstrip("/")
BRAND = SITE["brand"]
SUPPORT_EMAIL = SITE["support_email"]
CANONICAL_DEFINITION = SITE["canonical_definition"]
DATA_AS_OF = SITE["data_as_of"]
BUILD_UTC_DATE = datetime.now(timezone.utc).strftime("%Y-%m-%d")
MONTH_NAMES_LONG = (
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)
MONTH_NAMES_SHORT = (
    "Jan", "Feb", "Mar", "Apr", "May", "Jun",
    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
)


def _parse_iso_date(iso: str | None = None) -> datetime:
    return datetime.strptime(iso or DATA_AS_OF, "%Y-%m-%d")


def fmt_date_long(iso: str | None = None) -> str:
    dt = _parse_iso_date(iso)
    return f"{MONTH_NAMES_LONG[dt.month - 1]} {dt.day}, {dt.year}"


def fmt_date_short(iso: str | None = None) -> str:
    dt = _parse_iso_date(iso)
    return f"{MONTH_NAMES_SHORT[dt.month - 1]} {dt.day}, {dt.year}"


def data_year(iso: str | None = None) -> int:
    return _parse_iso_date(iso).year

STATE_BY_CODE = {s["code"]: s for s in STATES}
STATE_BY_SLUG = {s["slug"]: s for s in STATES}
COMPACT_BY_SLUG = {c["slug"]: c for c in COMPACTS}
RECORD_BY = {(r["compact_slug"], r["state_code"]): r for r in RECORDS}
ENDORSEMENT_BY = {(e["compact_slug"], e["state_code"]): e for e in ENDORSEMENTS}
COMPACT_ORDER = [c["slug"] for c in COMPACTS]

STATUS_ORDER = ("active", "implementing", "pending_legislation", "not_member")
STATUS_LABEL = {
    "active": "Active",
    "implementing": "Enacted — Not Yet Issuing",
    "pending_legislation": "Pending Legislation",
    "not_member": "Not a Member",
}
STATUS_SHORT = {
    "active": "Active",
    "implementing": "Not yet issuing",
    "pending_legislation": "Pending",
    "not_member": "Not a member",
}
STATUS_DEFINITION = {
    "active": "The compact is in force and the state is issuing or accepting the compact license, privilege, or authorization.",
    "implementing": "The legislature has enacted the compact, but the state is not yet issuing or accepting compact authority. Enacted is not the same as active.",
    "pending_legislation": "A compact bill has been introduced or is pending. The state is not a member yet.",
    "not_member": "The state is not participating in the compact. A compact privilege or multistate license cannot be used there; check the state licensing board's independent application requirements for out-of-state practitioners.",
}
ROLE_LABELS = {
    "non_spl_member": "Non-SPL IMLC member",
    "enacted_with_material_changes": "Enacted with material changes",
    "enacted_not_yet_effective": "Enacted, not yet effective",
    "implementation_in_process": "Implementation in process",
    "implementation_delayed": "Implementation delayed",
    "partial_implementation": "Partial implementation",
    "awaiting_implementation": "Awaiting implementation",
}
UNIT_LABEL = {
    "nlc": "multistate license",
    "psypact": "PSYPACT authorization",
    "counseling": "privilege to practice",
    "social-work": "multistate license",
    "pt": "compact privilege",
    "imlc": "expedited license",
}

SITEMAP_ENTRIES: list[dict] = []
BUILD_STATS = {"html": 0}


# ---------------------------------------------------------------------------
# Basic helpers
# ---------------------------------------------------------------------------
def _clamp_meta_description(text: str, limit: int = 160) -> str:
    cleaned = re.sub(r"\s+", " ", text or "").strip()
    if len(cleaned) <= limit:
        return cleaned
    cut = cleaned[: limit + 1]
    if " " in cut:
        cut = cut[: cut.rfind(" ")]
    cut = cut.rstrip(" ,;:.—–-(")
    if len(cut) >= limit:
        cut = cut[: limit - 1].rstrip(" ,;:.—–-(")
    return cut + "…"


def esc(value) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def fmt_date(iso: str | None, fallback: str = "Not published") -> str:
    if not iso:
        return fallback
    try:
        dt = datetime.strptime(iso, "%Y-%m-%d")
        return f"{dt.strftime('%b')} {dt.day}, {dt.year}"
    except ValueError:
        return esc(iso)


def fmt_fee(value) -> str:
    if value is None:
        return "Not published"
    if isinstance(value, bool):
        return "Not published"
    if isinstance(value, (int, float)):
        if float(value).is_integer():
            return f"${int(value):,}"
        return f"${value:,.2f}"
    return esc(value)


def fmt_money_range(pair) -> str:
    if isinstance(pair, list) and len(pair) == 2:
        return f"{fmt_fee(pair[0])}–{fmt_fee(pair[1])}"
    return "Not published"


def date_attr(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d")


def status_badge(status: str, large: bool = False, short: bool = False) -> str:
    label = STATUS_SHORT[status] if short else STATUS_LABEL[status]
    cls = "badge badge-" + status + (" badge-lg" if large else "")
    return f'<span class="{cls}">{esc(label)}</span>'


def counts_for(slug: str) -> dict:
    c = Counter(r["status"] for r in RECORDS if r["compact_slug"] == slug)
    return {s: c.get(s, 0) for s in STATUS_ORDER}


def territory_members(comp: dict) -> list:
    return [t for t in comp.get("territory_members", []) if t.get("status") in {"active", "implementing"}]


def plural(n: int, one: str, many: str | None = None) -> str:
    return one if n == 1 else (many or one + "s")


VOWEL_SOUND_SHORT_NAMES = {"NLC", "IMLC"}


def _takes_an(comp: dict) -> bool:
    name = comp["short_name"]
    return name in VOWEL_SOUND_SHORT_NAMES or name[:1].upper() in "AEIOU"


def article_short(comp: dict) -> str:
    return ("an " if _takes_an(comp) else "a ") + comp["short_name"]


def article_short_cap(comp: dict) -> str:
    return ("An " if _takes_an(comp) else "A ") + comp["short_name"]


def valid_checkout_url(value: object) -> str | None:
    """Accept only absolute https:// checkout or inquiry URLs."""
    if not isinstance(value, str):
        return None
    raw = value.strip()
    if not raw or any(ch.isspace() for ch in raw):
        return None
    parsed = urlparse(raw)
    if parsed.scheme.lower() != "https" or not parsed.netloc:
        return None
    if parsed.username or parsed.password:
        return None
    return raw


def _resolve_monetization_url(env_name: str, config_value: object) -> str | None:
    env_value = os.environ.get(env_name)
    if env_value is not None and env_value.strip():
        return valid_checkout_url(env_value)
    return valid_checkout_url(config_value)


def checkout_urls() -> dict[str, str | None]:
    mon = SITE.get("monetization", {})
    products = {p.get("id"): p for p in mon.get("paid_products", [])}
    b2b = mon.get("b2b_data", {})
    return {
        "playbook": _resolve_monetization_url(
            "COMPACT_CHECKOUT_PLAYBOOK_URL",
            products.get("state-to-state-playbook", {}).get("checkout_url"),
        ),
        "alerts": _resolve_monetization_url(
            "COMPACT_CHECKOUT_ALERTS_URL",
            products.get("compact-change-alerts", {}).get("checkout_url"),
        ),
        "b2b": _resolve_monetization_url(
            "COMPACT_B2B_INQUIRY_URL",
            b2b.get("inquiry_url"),
        ),
    }


def valid_entity_url(value: object) -> str | None:
    """Accept only clean absolute https:// entity URLs; reject impostor domains."""
    raw = valid_checkout_url(value)
    if not raw:
        return None
    parsed = urlparse(raw)
    host = (parsed.hostname or "").lower()
    if "." not in host:
        return None
    if host == "imlcc.org" or host.endswith(".imlcc.org"):
        return None
    return raw


def valid_doi_url(value: object) -> str | None:
    raw = valid_entity_url(value)
    if not raw:
        return None
    parsed = urlparse(raw)
    host = (parsed.hostname or "").lower()
    if host not in ("doi.org", "www.doi.org"):
        return None
    if not re.match(r"^/10\.\d{4,9}/\S+$", parsed.path):
        return None
    return raw


def _dedupe_urls(items) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for item in items:
        if item and item not in seen:
            seen.add(item)
            out.append(item)
    return out


def _is_channel_url(url: str) -> bool:
    """Channel/video social links belong on the brand Organization, not the Dataset."""
    host = (urlparse(url).hostname or "").lower()
    return host in ("youtube.com", "www.youtube.com", "youtu.be", "www.youtu.be")


def entity_links() -> dict[str, object]:
    """Entity links for JSON-LD and the dataset archive block.

    Environment configuration is merged with (never overrides) the channel and
    entity links stored in data/site.json, so Organization.sameAs keeps the
    YouTube channel while the Dataset exposes archive mirrors only.
    """
    cfg = SITE.get("entity_links") or {}
    site_items = cfg.get("same_as") if isinstance(cfg.get("same_as"), list) else []
    same_env_name = cfg.get("same_as_env") or "COMPACT_SAME_AS_URLS"
    env_same_as = os.environ.get(same_env_name)
    env_items = env_same_as.split(",") if env_same_as is not None and env_same_as.strip() else []
    merged = _dedupe_urls(valid_entity_url(item) for item in list(site_items) + list(env_items))
    organization_same_as = [url for url in merged if url]
    dataset_same_as = [url for url in organization_same_as if not _is_channel_url(url)]
    doi_env_name = cfg.get("doi_env") or "COMPACT_DATASET_DOI_URL"
    env_doi = os.environ.get(doi_env_name)
    if env_doi is not None and env_doi.strip():
        doi = valid_doi_url(env_doi)
    else:
        doi = valid_doi_url(cfg.get("doi"))
        if not doi:
            doi = next((url for url in merged if valid_doi_url(url)), None)
    return {"same_as": organization_same_as, "dataset_same_as": dataset_same_as, "doi": doi}


def cta_link(kind: str, external_label: str, fallback_label: str, cls: str, fallback_href: str = "/pricing/") -> str:
    url = checkout_urls().get(kind)
    if url:
        return f'<a class="{cls}" href="{esc(url)}" target="_blank" rel="noopener">{esc(external_label)} &nearr;</a>'
    return f'<a class="{cls}" href="{fallback_href}">{esc(fallback_label)} &rarr;</a>'


ROUTE_TYPE_LABELS = {
    "endorsement": "License by endorsement",
    "single_state_application": "State license application",
    "independent_application_no_endorsement": "Independent application — no endorsement route",
}

ENTRY_TYPE_LABELS = {
    "application": ("Official application entry", "Official application page"),
    "requirements": ("Official requirements page", "Official license requirements page"),
    "fee_schedule": ("Official fee source", "Official fee schedule"),
    "path_selector": ("Official application path comparison", "Compare application paths"),
}

# Pages with substantive editorial changes after the data release date keep their
# actual modification date in sitemap.xml; all other pages stay on the date of the
# underlying record or source verification.
PAGE_CONTENT_UPDATES = dict(SITE.get("content_updates") or {})
POLICY_UPDATED = SITE.get("policy_updated") or DATA_AS_OF


def route_kind(e: dict | None) -> str:
    """Single source of truth for a state board record's application pathway."""
    if not e:
        return "unverified"
    rt = e.get("route_type")
    if rt not in ROUTE_TYPE_LABELS:
        raise ValueError(f"Unknown route_type: {rt!r}")
    return rt


def is_no_endorsement(e: dict | None) -> bool:
    return route_kind(e) == "independent_application_no_endorsement"


def is_endorsement_route(e: dict | None) -> bool:
    return route_kind(e) == "endorsement"


def is_single_state_application(e: dict | None) -> bool:
    return route_kind(e) == "single_state_application"


def entry_type(e: dict | None) -> str | None:
    if not e:
        return None
    et = e.get("entry_type") or "application"
    return et if et in ENTRY_TYPE_LABELS else "application"


def entry_labels(e: dict | None) -> tuple[str, str]:
    """Return (field label, link label) for the verified official URL."""
    field, label = ENTRY_TYPE_LABELS[entry_type(e) or "application"]
    if e and entry_type(e) == "path_selector" and e.get("entry_label"):
        label = str(e["entry_label"])
    return field, label


def listed_forms(e: dict | None) -> list[dict]:
    """Official application forms listed on a path-comparison page, with their path."""
    if not e or entry_type(e) != "path_selector":
        return []
    return list(e.get("listed_forms") or [])


def path_selector_note(e: dict | None) -> str:
    if not e or entry_type(e) != "path_selector":
        return ""
    return str(e.get("entry_note") or "")


def path_evidence(e: dict | None) -> dict | None:
    if not e or entry_type(e) != "path_selector":
        return None
    return e.get("path_evidence") or None


def conditional_endorsement(e: dict | None) -> dict | None:
    """Official conditional endorsement provision on a single-state application page, if any."""
    if not e or route_kind(e) != "single_state_application":
        return None
    return e.get("endorsement_provision") or None


def purchase_disclaimer_html(dark: bool = False, link_terms: bool = True) -> str:
    dark_link_style = ' style="color:#fff;"' if dark else ''
    refund_text = (
        f'<a href="/terms/#refund-policy"{dark_link_style}>14-day refund policy</a>'
        if link_terms else '14-day refund policy'
    )
    if dark:
        return (
            '<p class="purchase-disclaimer" style="color:rgba(255,255,255,0.82);margin:10px 0 0;">'
            '$39 one-time purchase. Board fees are separate. Review what is included and refund terms before purchase. '
            '<a href="/pricing/#supported-scope" style="color:#fff;">What is included and scope</a> &middot; '
            f'{refund_text}.</p>'
        )
    return (
        '<p class="purchase-disclaimer">$39 one-time purchase. Board fees are separate. '
        'Review what is included and refund terms before purchase. '
        '<a href="/pricing/#supported-scope">What is included and scope</a> &middot; '
        f'{refund_text}.</p>'
    )


def endorsement_panel(e: dict) -> str:
    fee_display = fmt_fee(e.get("application_fee_usd"))
    ev = e["evidence"]
    kind = route_kind(e)
    if kind == "independent_application_no_endorsement":
        heading = "Verified state licensing board and application requirements"
        fee_label = "Application fee"
    elif kind == "single_state_application":
        heading = "Verified state licensing board and state application requirements"
        fee_label = "State application fee"
    else:
        heading = "Verified state licensing board and endorsement fees"
        fee_label = "Endorsement application fee"
    entry_field, entry_label = entry_labels(e)
    fee_html = ""
    fee_ev = e.get("fee_evidence")
    if fee_ev:
        fee_html = quote_block(
            fee_ev["verbatim_quote"], fee_ev["source_url"], fee_ev["checked_at"],
            "Official fee excerpt", small=True,
        )
    provision_html = ""
    prov = conditional_endorsement(e)
    if prov:
        pev = prov["evidence"]
        provision_html = (
            '<div class="endorsement-provision">'
            f'<span class="small muted" style="display:block;font-weight:700;">{esc(prov["label"])}</span>'
            f'<p class="small" style="margin:4px 0 0;">{esc(prov["summary"])}</p>'
            + quote_block(pev["verbatim_quote"], pev["source_url"], pev["checked_at"], "Official endorsement provision excerpt", small=True)
            + "</div>"
        )
    forms_html = ""
    forms = listed_forms(e)
    if forms:
        items = "".join(
            f'<li><b>{esc(f["path"])}</b> &mdash; <a href="{esc(f["url"])}" target="_blank" rel="noopener">{esc(f["label"])} &nearr;</a></li>'
            for f in forms
        )
        forms_html = (
            '<div class="path-forms">'
            f'<p class="small" style="margin:12px 0 4px;"><b>Choose a path first.</b> {esc(path_selector_note(e))}</p>'
            '<p class="small muted" style="margin:0 0 4px;">Forms listed on the official page:</p>'
            f'<ul class="path-form-list">{items}</ul>'
            "</div>"
        )
    path_ev_html = ""
    pev_path = path_evidence(e)
    if pev_path:
        path_ev_html = quote_block(
            pev_path["verbatim_quote"], pev_path["source_url"], pev_path["checked_at"],
            "Official application path listing excerpt", small=True,
        )
    evidence_caption = "Official state board excerpt"
    if ev.get("form_path"):
        evidence_caption += f" — {ev['form_path']} application packet"
    return f"""
<div class="endorsement-data" id="endorsement-data">
  <h3>{esc(heading)}</h3>
  <div class="endorsement-grid">
    <div><span>State licensing board</span><b><a href="{esc(e['board_url'])}" target="_blank" rel="noopener">{esc(e['board_name'])} &nearr;</a></b></div>
    <div><span>{esc(entry_field)}</span><b><a href="{esc(e['endorsement_url'])}" target="_blank" rel="noopener">{esc(entry_label)} &nearr;</a></b></div>
    <div><span>{esc(fee_label)}</span><b>{esc(fee_display)}</b><p class="small muted">{esc(e['fee_note'])}</p></div>
    <div><span>Fingerprint / background check</span><b>{esc(e['fingerprint_or_background_note'])}</b></div>
  </div>
  {provision_html}{forms_html}
  <p class="small muted endorsement-summary">{esc(e['summary'])}</p>
  {quote_block(ev['verbatim_quote'], ev['source_url'], ev['checked_at'], evidence_caption, small=True)}
  {path_ev_html}{fee_html}
</div>"""


def source_domain(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


IMLC_READER_HOME_URL = "https://imlcc.com/"


def reader_source_url(url: str, compact_slug: str | None = None, *, fee: bool = False) -> str:
    """Return a human-readable official page URL for reader-facing links.

    Archival provenance keeps machine-only collection endpoints (for example the
    IMLC ``map.php?map.js`` feed). Pages must not send readers to that endpoint.
    """
    if not url:
        return url
    raw = str(url)
    low = raw.lower()
    if "map.php" in low or "/wp-content/themes/" in low:
        return IMLC_FEE_SOURCE_URL if fee else IMLC_READER_HOME_URL
    return raw


def compact_name_has_duplicate_short(comp: dict) -> bool:
    return comp["short_name"].strip().lower() == comp["name"].strip().lower()


def compact_full_label(comp: dict) -> str:
    return comp["name"] if compact_name_has_duplicate_short(comp) else f"{comp['name']} ({comp['short_name']})"


def role_label(record: dict) -> str | None:
    role = record.get("special_role")
    if not role:
        return None
    return ROLE_LABELS.get(role, str(role).replace("_", " ").capitalize())


def official_total_card_text(comp: dict) -> str:
    names = [t["name"].replace(" (CNMI)", "") for t in territory_members(comp)]
    suffix = (" incl. " + ", ".join(names)) if names else " jurisdictions"
    return f"{comp['official_member_total']}{suffix}"


def bluf_compact(comp: dict) -> str:
    slug = comp["slug"]
    c = counts_for(slug)
    d = fmt_date_long()

    def n_state(n: int) -> str:
        return f"{n} state" if n == 1 else f"{n} states"

    if slug == "social-work":
        enacted_total = c["active"] + c["implementing"]
        return (
            f"The Social Work Licensure Compact has been enacted in {enacted_total} states, but it is not yet issuing "
            f"multistate licenses as of {d}: {c['active']} states are active, {c['implementing']} are implementing, "
            f"{c['pending_legislation']} have pending legislation, and {c['not_member']} are not members."
        )
    if slug == "psypact":
        return (
            f"As of {d}, PSYPACT is active in {c['active']} of 51 jurisdictions ({c['active'] - 1} states and DC), with "
            f"{n_state(c['implementing'])} enacted but not yet effective, "
            f"{n_state(c['pending_legislation'])} with legislation introduced, and {c['not_member']} non-member "
            "states. The official map reports 47 enacted and 44 effective jurisdictions, including the "
            "Northern Mariana Islands."
        )
    if slug == "imlc":
        return (
            f"As of {d}, the Interstate Medical Licensure Compact is active in {c['active']} of 51 "
            f"jurisdictions ({c['active'] - 1} states and DC), with {n_state(c['implementing'])} implementing, "
            f"{n_state(c['pending_legislation'])} with legislation introduced, and {c['not_member']} non-member "
            "states. The official banner reports 44 Member States + 2 U.S. Territories (46 total), including Guam."
        )
    if slug == "pt":
        impl_verb = "has" if c["implementing"] == 1 else "have"
        impl_are = "is" if c["implementing"] == 1 else "are"
        return (
            f"As of {d}, the Physical Therapy Compact is active in {c['active']} of 51 jurisdictions: "
            f"{n_state(c['implementing'])} {impl_verb} enacted legislation but {impl_are} not yet issuing or "
            f"accepting privileges, {c['pending_legislation']} have introduced legislation, and "
            f"{c['not_member']} states are not members. The official map counts "
            f"{c['active'] + c['implementing']} enacted jurisdictions ({c['active']} active + "
            f"{c['implementing']} enacted)."
        )
    if slug == "counseling":
        if c["pending_legislation"] == 0:
            pending_phrase = "no state is in pending-legislation status"
        else:
            pending_verb = "has" if c["pending_legislation"] == 1 else "have"
            pending_phrase = f"{n_state(c['pending_legislation'])} {pending_verb} pending legislation"
        return (
            f"As of {d}, the Counseling Compact is live in {c['active']} of 51 jurisdictions: "
            f"{c['implementing']} member states are still completing implementation, {pending_phrase}, and "
            f"{c['not_member']} states are not members. The official map lists "
            f"{c['active'] + c['implementing']} member jurisdictions in total."
        )
    if slug == "nlc":
        impl_is = "is" if c["implementing"] == 1 else "are"
        pend_verb = "has" if c["pending_legislation"] == 1 else "have"
        return (
            f"As of {d}, the Nurse Licensure Compact is active in {c['active']} of 51 jurisdictions: "
            f"{n_state(c['implementing'])} {impl_is} implementing, "
            f"{n_state(c['pending_legislation'])} {pend_verb} pending legislation, and "
            f"{c['not_member']} states are not members. The official count is 43 NLC jurisdictions, "
            "including Guam and the U.S. Virgin Islands."
        )
    return ""


def bluf_state(state: dict) -> str:
    code = state["code"]
    rows = [RECORD_BY[(slug, code)] for slug in COMPACT_ORDER]
    c = Counter(r["status"] for r in rows)
    active_names = [COMPACT_BY_SLUG[r["compact_slug"]]["short_name"] for r in rows if r["status"] == "active"]
    if active_names:
        active_text = f"active in {len(active_names)} of six health-profession compacts ({', '.join(active_names)})"
    else:
        active_text = "not active in any of the six health-profession compacts"
    return (
        f"As of {fmt_date_long()}, {state['name']} is {active_text}. It is implementing in {c.get('implementing', 0)}, "
        f"has pending legislation in {c.get('pending_legislation', 0)}, and is not a member in {c.get('not_member', 0)}."
    )


def bluf_detail(comp: dict, rec: dict, state: dict) -> str:
    slug = comp["slug"]
    status = rec["status"]
    d = fmt_date_long()
    if status == "active":
        if slug == "nlc":
            return f"Yes — {state['name']} is an active NLC state as of {d}. Multistate licenses are issued here and recognized in other active NLC states."
        if slug == "psypact":
            return f"Yes — {state['name']} is an active PSYPACT state as of {d}. APIT and TAP authorizations are issued and recognized here."
        if slug == "counseling":
            return f"Yes — {state['name']} is live in the Counseling Compact as of {d}. Privileges to practice are issued and accepted here."
        if slug == "pt":
            return f"Yes — {state['name']} is an active PT Compact state as of {d}. Compact privileges are issued and accepted here."
        if slug == "imlc":
            if rec.get("special_role") == "non_spl_member":
                return (
                    f"Yes — {state['name']} is an active IMLC non-SPL member state as of {d}. "
                    f"Within the IMLC, {state['name']} can issue a license but cannot serve as your State of Principal License. "
                    f"{state['name']} cannot accept a Letter of Qualification (LOQ) application as an SPL. A physician must first hold a license "
                    "in another active SPL state, obtain an LOQ through that SPL, and then request a license in this state through the IMLC pathway. "
                    "Physicians can also verify the state medical board's independent traditional application pathway."
                )
            return f"Yes — {state['name']} is an active IMLC member state as of {d}. The state processes applications and issues licenses through the expedited pathway."
        return f"Yes — {state['name']} is active in the {comp['name']} as of {d}."
    if status == "implementing":
        if slug == "social-work":
            return (
                f"Enacted, not yet issuing — {state['name']} has passed the Social Work Licensure Compact, but "
                f"multistate licenses are not yet being issued as of {d}."
            )
        if slug == "psypact":
            return (
                f"Not yet — {state['name']} has enacted PSYPACT, but the law is not yet effective as of "
                f"{d}. Practice under PSYPACT is not yet permitted here."
            )
        return (
            f"Not yet — {state['name']} has enacted {comp['short_name']}, but it is not yet issuing or accepting "
            f"compact authority as of {d}."
        )
    if status == "pending_legislation":
        return (
            f"Not yet — {state['name']} has pending {comp['short_name']} legislation and is not a member of the "
            f"{comp['name']} as of {d}."
        )
    return f"No — {state['name']} is not a member of the {comp['name']} as of {d}."

# ---------------------------------------------------------------------------
# JSON-LD
# ---------------------------------------------------------------------------
def breadcrumb_node(url_path: str, crumbs: list[tuple[str, str]]) -> dict:
    items = []
    for i, (name, path) in enumerate(crumbs, 1):
        items.append({"@type": "ListItem", "position": i, "name": name, "item": SITE_URL + path})
    return {"@type": "BreadcrumbList", "@id": SITE_URL + url_path + "#breadcrumb", "itemListElement": items}


def faq_node(url_path: str, qas: list[tuple[str, str]]) -> dict:
    return {
        "@type": "FAQPage",
        "@id": SITE_URL + url_path + "#faq",
        "mainEntity": [
            {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}}
            for q, a in qas
        ],
    }


def webpage_node(url_path: str, title: str, desc: str, page_type: str = "WebPage", lastmod: str | None = None) -> dict:
    effective = lastmod
    if not effective:
        try:
            effective = page_lastmod_dates().get(url_path)
        except NameError:
            effective = None
        if not effective:
            effective = max(DATA_AS_OF, PAGE_CONTENT_UPDATES.get(url_path, DATA_AS_OF))
    node = {
        "@type": page_type,
        "@id": SITE_URL + url_path + "#webpage",
        "url": SITE_URL + url_path,
        "name": title,
        "description": desc,
        "inLanguage": "en-US",
        "dateModified": effective,
        "isPartOf": {"@id": SITE_URL + "/#website"},
        "publisher": {"@id": SITE_URL + "/#organization"},
    }
    return node


def jsonld_graph(nodes: list[dict]) -> str:
    payload = {"@context": "https://schema.org", "@graph": nodes}
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    return f'<script type="application/ld+json">{raw}</script>'


def organization_nodes() -> list[dict]:
    organization = {
        "@type": "Organization",
        "@id": SITE_URL + "/#organization",
        "name": BRAND,
        "alternateName": ["CompactIndex", "compactindex.com"],
        "url": SITE_URL + "/",
        "description": CANONICAL_DEFINITION,
        "email": SUPPORT_EMAIL,
        "contactPoint": {
            "@type": "ContactPoint",
            "contactType": "customer support",
            "email": SUPPORT_EMAIL,
            "url": SITE_URL + "/terms/#contact-support",
        },
    }
    links = entity_links()
    if links["same_as"]:
        organization["sameAs"] = list(links["same_as"])
    return [
        organization,
        {
            "@type": "WebSite",
            "@id": SITE_URL + "/#website",
            "url": SITE_URL + "/",
            "name": BRAND,
            "alternateName": ["CompactIndex", "compactindex.com"],
            "description": SITE["positioning"]["tagline"],
            "inLanguage": "en-US",
            "publisher": {"@id": SITE_URL + "/#organization"},
        },
    ]


# ---------------------------------------------------------------------------
# SVG map
# ---------------------------------------------------------------------------
def _centroid(ring):
    a = cx = cy = 0.0
    for i in range(len(ring)):
        x1, y1 = ring[i]
        x2, y2 = ring[(i + 1) % len(ring)]
        cr = x1 * y2 - x2 * y1
        a += cr
        cx += (x1 + x2) * cr
        cy += (y1 + y2) * cr
    a /= 2.0
    if abs(a) < 1e-9:
        return (sum(p[0] for p in ring) / len(ring), sum(p[1] for p in ring) / len(ring))
    return cx / (6 * a), cy / (6 * a)


def _path_d(rings) -> str:
    pieces = []
    for ring in rings:
        if not ring:
            continue
        coords = " L ".join(f"{x:g} {y:g}" for x, y in ring)
        pieces.append("M " + coords + " Z")
    return " ".join(pieces)


def build_us_map(comp: dict, rows: dict) -> str:
    slug = comp["slug"]
    callouts = {c[0]: c for c in us_map.CALLOUTS}
    out = []
    out.append(
        f'<svg class="us-map" viewBox="{us_map.VIEWBOX}" role="group" aria-labelledby="us-map-title-{slug}" '
        'xmlns="http://www.w3.org/2000/svg">'
    )
    out.append(
        f'<title id="us-map-title-{slug}">{esc(comp["name"])} status map for the 50 states and the District of Columbia</title>'
    )
    # Background and inset frames / callout header (decorative, outside interactive groups)
    out.append('<rect x="0" y="0" width="720" height="560" rx="14" fill="#eef4f0"/>')
    akx, aky, akw, akh = us_map.AK_BOX
    hix, hiy, hiw, hih = us_map.HI_BOX
    out.append(f'<text class="inset-caption" x="{akx + 5:.0f}" y="{aky - 7:.0f}">ALASKA</text>')
    out.append(f'<rect class="inset-box" x="{akx:.0f}" y="{aky:.0f}" width="{akw:.0f}" height="{akh:.0f}" rx="9"/>')
    out.append(f'<text class="inset-caption" x="{hix + 5:.0f}" y="{hiy - 7:.0f}">HAWAII</text>')
    out.append(f'<rect class="inset-box" x="{hix:.0f}" y="{hiy:.0f}" width="{hiw:.0f}" height="{hih:.0f}" rx="9"/>')
    out.append('<text class="callout-title" x="566" y="46">NORTHEAST DETAIL</text>')

    for st in STATES:
        code = st["code"]
        rec = rows[code]
        status = rec["status"]
        href = f"/compacts/{slug}/{st['slug']}/"
        label = STATUS_LABEL[status]
        aria = f"{st['name']}: {label}. Open the verified record."
        out.append(
            f'<g class="state status-{status}" role="link" tabindex="0" data-href="{href}" aria-label="{esc(aria)}">'
        )
        out.append(f'<title>{esc(st["name"])} — {esc(label)}</title>')
        # Desktop geographic layer
        out.append('<g class="geo-layer">')
        d = _path_d(us_map.STATE_PATHS[code])
        out.append(f'<path class="state-shape" d="{d}"/>')
        if code in callouts:
            _, cx, cy, bx, by = callouts[code]
            out.append(f'<circle class="state-hit" cx="{cx}" cy="{cy}" r="10" pointer-events="all"/>')
            out.append(f'<line class="leader" x1="{cx}" y1="{cy}" x2="{bx}" y2="{by + 10:.0f}"/>')
            out.append(f'<rect class="callout-box" x="{bx:.0f}" y="{by:.0f}" width="46" height="20" rx="5"/>')
            out.append(f'<text class="callout-text" x="{bx + 23:.0f}" y="{by + 10.5:.1f}">{code}</text>')
        elif code in ("AK", "HI"):
            largest = max(us_map.STATE_PATHS[code], key=lambda r: abs(sum(r[i][0] * r[(i + 1) % len(r)][1] - r[(i + 1) % len(r)][0] * r[i][1] for i in range(len(r)))))
            lx, ly = _centroid(largest)
            out.append(f'<text class="inset-code" x="{lx:.1f}" y="{ly:.1f}">{code}</text>')
        else:
            lx, ly = us_map.STATE_LABELS[code]
            out.append(f'<text class="state-code" x="{lx:.1f}" y="{ly:.1f}">{code}</text>')
        out.append("</g>")
        # Mobile tile layer (same interactive group, toggled by CSS below 720px)
        col, row = us_map.TILE_POS[code]
        tx = 32 + col * 60
        ty = 91 + row * 64
        out.append('<g class="tile-layer" aria-hidden="true">')
        out.append(f'<rect class="tile" x="{tx}" y="{ty}" width="56" height="58" rx="8"/>')
        out.append(f'<text class="tile-code" x="{tx + 28}" y="{ty + 30}">{code}</text>')
        out.append("</g>")
        out.append("</g>")
    out.append("</svg>")
    return "".join(out)


# ---------------------------------------------------------------------------
# Jobs mode (single source of truth for the homepage recruitment block)
# ---------------------------------------------------------------------------
JOBS_MODES = ("off", "sample", "live")
JOBS_MODE_ALIASES = {"examples": "sample"}


def jobs_settings() -> dict:
    cfg = SITE.get("jobs")
    return cfg if isinstance(cfg, dict) else {}


def jobs_mode() -> str:
    """Resolve the public jobs mode from env or site.json; invalid -> off."""
    cfg = jobs_settings()
    env_name = str(cfg.get("mode_env") or "COMPACT_JOBS_MODE")
    raw = os.environ.get(env_name)
    if raw is None or not str(raw).strip():
        raw = cfg.get("mode")
    mode = str(raw or "off").strip().lower()
    mode = JOBS_MODE_ALIASES.get(mode, mode)
    return mode if mode in JOBS_MODES else "off"


def jobs_data_dir() -> Path:
    cfg = jobs_settings()
    env_name = str(cfg.get("data_dir_env") or "COMPACT_JOBS_DATA_DIR")
    override = os.environ.get(env_name)
    if override and override.strip():
        return Path(override.strip())
    return DATA_DIR / "jobs"


def _parse_utc(value) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def jobs_now() -> datetime:
    cfg = jobs_settings()
    env_name = str(cfg.get("now_env") or "COMPACT_JOBS_NOW")
    raw = os.environ.get(env_name)
    if raw and raw.strip():
        parsed = _parse_utc(raw)
        if parsed:
            return parsed
    return datetime.now(timezone.utc)


def jobs_ttl_hours() -> int:
    try:
        return int(jobs_settings().get("verification_ttl_hours", 48))
    except (TypeError, ValueError):
        return 48


def jobs_max_items() -> int:
    try:
        return max(1, min(5, int(jobs_settings().get("max_homepage_items", 3))))
    except (TypeError, ValueError):
        return 3


def load_sample_jobs() -> tuple[list[dict], dict]:
    """Load the committed, clearly dated research examples."""
    cfg = jobs_settings()
    path = jobs_data_dir() / str(cfg.get("sample_file") or "samples.json")
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return [], {}
    samples = payload.get("samples") if isinstance(payload, dict) else None
    if not isinstance(samples, list):
        return [], {}
    clean = [enrich_job_residence(j) for j in samples if isinstance(j, dict) and j.get("employer_name") and j.get("title")]
    meta = {
        "label": str(payload.get("label") or "Historical research examples"),
        "note": str(payload.get("note") or "Dated research examples. These roles may have closed."),
        "sample_date": str(payload.get("sample_date") or ""),
    }
    return clean[:jobs_max_items()], meta


def jobs_refresh_minutes() -> int:
    try:
        return max(1, int(jobs_settings().get("frontend_refresh_minutes", 5)))
    except (TypeError, ValueError):
        return 5


COMPACT_RULE_LABELS = {
    "required": "Compact license required",
    "accepted": "Compact license accepted",
    "not_accepted": "Compact license not accepted",
    "unclear": "Compact status not stated — confirm with employer",
}


def _compact_mentions(job: dict) -> bool:
    """True when the posting's own license wording names compact/multistate."""
    for key in ("license_evidence_short", "compact_evidence_short", "specified_licenses"):
        val = job.get(key)
        if isinstance(val, str) and re.search(r"\b(?:compact|multi-?state)\b", val, re.I):
            return True
    return False


def _compact_rule_label(job: dict) -> str:
    """Display label with the three distinct "unclear" situations.

    Identical wording in tools/jobs/edge_render.js and
    site/static/jobs/remote-rn.js (and home-jobs.js):
      - unclear + compact_preferred -> Compact preferred — confirm ...
      - unclear + compact/multistate wording in evidence -> Compact mentioned — ...
      - truly not stated -> Compact status not stated — confirm with employer
    """
    rule = "conflict" if job.get("compact_conflict") else str(job.get("compact_rule") or "unclear")
    if rule == "conflict":
        return "License wording conflicts — verify with employer"
    if rule not in COMPACT_RULE_LABELS:
        rule = "unclear"
    if rule != "unclear":
        return COMPACT_RULE_LABELS[rule]
    if job.get("compact_preferred"):
        return "Compact preferred — confirm license requirement with employer"
    if _compact_mentions(job):
        return "Compact mentioned — wording unclear, confirm with employer"
    return COMPACT_RULE_LABELS["unclear"]
RESIDENCE_RULE_LABELS = {
    "not_stated": "Not stated",
    "required_in_state": "Residence in a specific state required",
    "restricted_states": "Restricted to listed states",
    "restricted_to_posting_locations": "Restricted to posting locations",
}


def _job_value(value, fallback: str = "Not stated") -> str:
    text = str(value or "").strip()
    if not text or text.lower() in {"not stated", "not_stated", "unknown", "n/a"}:
        return fallback
    return text


def _job_residence_text(job: dict) -> str:
    if job.get("residence_parse_status") or job.get("residence_scope"):
        return describe_residence(job)
    rule = str(job.get("residence_rule") or "not_stated")
    states = _job_value(job.get("allowed_residence_states"), "")
    label = RESIDENCE_RULE_LABELS.get(rule, "Not stated")
    if rule == "not_stated":
        return "Not stated"
    if states:
        return f"{label}: {states}"
    return label


def _job_schedule_text(job: dict) -> str:
    shift = _job_value(job.get("shift_text"), "")
    tz = _job_value(job.get("work_timezone"), "")
    if shift and tz:
        return f"{shift} ({tz})"
    if shift:
        if _rn_shift_tz_fallback(shift):
            return shift
        return f"{shift} (Time zone not stated)"
    return tz or "Not stated"


def _job_weekend_text(job: dict) -> str:
    rule = str(job.get("weekend_rule") or "unclear")
    if rule == "required":
        return "Weekend availability required"
    if rule == "explicitly_free":
        return "No weekend requirement stated"
    return "Not stated"


def _job_decisive_text(job: dict) -> str:
    if str(job.get("weekend_rule") or "") == "required":
        return "Weekend availability is required."
    rule = str(job.get("residence_rule") or "not_stated")
    states = _job_value(job.get("allowed_residence_states"), "")
    if rule in {"required_in_state", "restricted_states", "restricted_to_posting_locations"} and (states or job.get("residence_parse_status")):
        return f"Residence is limited: {_job_residence_text(job)}."
    experience = _job_value(job.get("required_experience"), "")
    if experience:
        return experience
    return _job_residence_text(job)


def _job_card(job: dict, *, sample: bool, sample_date: str = "") -> str:
    rule = str(job.get("compact_rule") or "unclear")
    rule_label = _compact_rule_label(job)
    verified = _parse_utc(job.get("last_verified_at"))
    verified_text = verified.strftime("%B %d, %Y").replace(" 0", " ") if verified else "Not stated"
    tag = f'<span class="job-tag is-sample">Research example &middot; checked {esc(verified_text)}</span>' if sample else f'<span class="job-tag is-live">Verified {esc(verified_text)}</span>'
    employer = esc(job.get("employer_name") or "")
    title = esc(job.get("title") or "")
    job_id = esc(job.get("source_job_id") or "")
    evidence = esc(job.get("license_evidence_short") or "")
    preferred = ""
    if job.get("compact_preferred"):
        preferred = '<span class="job-flag">Compact preferred (not required)</span>'
    return f"""
<article class="job-row" data-compact-rule="{esc(rule)}">
  <div class="job-head">
    <div>
      <p class="job-employer">{employer} <span class="job-id">Job ID {job_id}</span></p>
      <h3>{title}</h3>
    </div>
    <div class="job-tags">{tag}{preferred}</div>
  </div>
  <dl class="job-facts">
    <div><dt>License requirement</dt><dd><strong>{esc(rule_label)}</strong>{('<br><span class="job-license">' + esc(_job_value(job.get('specified_licenses'), '')) + '</span>') if _job_value(job.get('specified_licenses'), '') else ''}</dd></div>
    <div><dt>Decisive condition</dt><dd>{esc(_job_decisive_text(job))}</dd></div>
    <div><dt>Residence</dt><dd>{esc(_job_residence_text(job))}</dd></div>
    <div><dt>Schedule &amp; time zone</dt><dd>{esc(_job_schedule_text(job))} &middot; {esc(_job_weekend_text(job))}</dd></div>
  </dl>
  <blockquote class="job-quote">{evidence}</blockquote>
</article>"""


# ---------------------------------------------------------------------------
# M2: Remote RN Job Requirements comparison page (/jobs/remote-rn/)
# ---------------------------------------------------------------------------
JOBS_PAGE_PATH = "/jobs/remote-rn/"
# Wave 2: internal edge-render template fetched from ASSETS for single-job
# detail pages. Never listed in sitemap.xml and never indexable.
JOB_SHELL_PATH = "/jobs/remote-rn/_job-shell.html"
JOBS_PAGE_TITLE = "Remote RN Job Requirements: License, Shifts & Experience | Compact Index"
JOBS_PAGE_DESC = (
    "Compare remote RN job requirements before you apply: compact license wording, residency limits, "
    "work time zones, weekend schedules and experience, with links to the employer's official posting."
)
JOBS_PAGE_H1 = "Remote RN Job Requirements"
JOBS_PAGE_SUBTITLE = "Compare license requirements, residency restrictions and schedules before you apply."
JOBS_COVERAGE_NOTE = (
    "Scope: fully remote RN roles in case management, utilization review and telephone triage that passed "
    "a fresh check against the employer's official posting. This is a curated comparison, not every remote "
    "nursing job in the U.S."
)

WEEKEND_RULE_LABELS = {
    "required": "Weekend availability required",
    "explicitly_free": "No weekends required (stated in the posting)",
    "unclear": "Not stated",
}
ROLE_FAMILY_LABELS = {
    "case_management": "Case management",
    "utilization_review": "Utilization review",
    "telephone_triage": "Telephone triage",
}
RN_MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]


def jobs_timeout_ms() -> int:
    try:
        return max(50, int(jobs_settings().get("frontend_timeout_ms", 10000)))
    except (TypeError, ValueError):
        return 10000


def jobs_nlc_active_states() -> list[str]:
    return sorted({r["state_code"] for r in RECORDS if r.get("compact_slug") == "nlc" and r.get("status") == "active"})


def _rn_fmt_day(value: str | None) -> str:
    dt = _parse_utc(value)
    if dt is None:
        return "Not stated"
    return f"{RN_MONTHS[dt.month - 1]} {dt.day}, {dt.year}"


def _rn_rule_key(job: dict) -> str:
    """Base license conclusion (required / accepted / not_accepted / unclear).

    ``compact_preferred`` is an independent flag: an accepted + preferred or
    unclear + preferred role keeps its base conclusion and is matched by both
    the base filter and the preferred filter.
    """
    if job.get("compact_conflict"):
        return "conflict"
    rule = str(job.get("compact_rule") or "unclear")
    if rule in ("required", "accepted", "not_accepted", "unclear"):
        return rule
    return "unclear"


def _rn_rule_label(job: dict) -> str:
    return _compact_rule_label(job)


def _rn_preferred_note(job: dict) -> str:
    return "Compact preferred (not required)" if job.get("compact_preferred") else ""


def _rn_residence_label(rule: str) -> str:
    return {
        "required_in_state": "Must live in a listed state",
        "restricted_states": "Restricted to listed states",
        "restricted_to_posting_locations": "Restricted to posting locations",
        "not_stated": "Not stated",
    }.get(str(rule or "not_stated"), "Not stated")


def _rn_residence_short(job: dict) -> str:
    if job.get("residence_parse_status") or job.get("residence_scope"):
        return describe_residence(job)
    rule = str(job.get("residence_rule") or "not_stated")
    states = _job_value(job.get("allowed_residence_states"), "")
    if rule == "not_stated" or not states:
        return _rn_residence_label(rule)
    if rule == "required_in_state":
        return f"Must live in: {states}"
    if rule == "restricted_states":
        return f"Restricted to: {states}"
    if rule == "restricted_to_posting_locations":
        return f"Near posted locations: {states}"
    return _rn_residence_label(rule)


def _rn_shift_tz_fallback(shift_text: str) -> str:
    if not shift_text:
        return ""
    tz_map = {
        "EST": "Eastern Time (EST)", "EDT": "Eastern Time (EDT)", "ET": "Eastern Time (ET)", "EASTERN": "Eastern Time",
        "CST": "Central Time (CST)", "CDT": "Central Time (CDT)", "CT": "Central Time (CT)", "CENTRAL": "Central Time",
        "MST": "Mountain Time (MST)", "MDT": "Mountain Time (MDT)", "MT": "Mountain Time (MT)", "MOUNTAIN": "Mountain Time",
        "PST": "Pacific Time (PST)", "PDT": "Pacific Time (PDT)", "PT": "Pacific Time (PT)", "PACIFIC": "Pacific Time",
    }
    found: list[str] = []
    for seg in re.split(r"[;\n]+", shift_text):
        s = seg.strip()
        if not s:
            continue
        if re.search(r"\b(located in|reside|resides|residing|residents?|must live|live in|lives in|residency|based in|must be based)\b", s, re.I):
            continue
        for m in re.finditer(r"\b(eastern|est|edt|central|cst|cdt|mountain|mst|mdt|pacific|pst|pdt)\b", s, re.I):
            lbl = tz_map.get(m.group(1).upper())
            if lbl and lbl not in found:
                found.append(lbl)
        for m in re.finditer(r"\b(?:\d{1,2}(?::\d{2})?\s*(?:[aApP]\.?[mM]\.?)|\d{1,2}:\d{2})(?:\s*(?:[-\u2013\u2014]|to)\s*\d{1,2}(?::\d{2})?\s*(?:[aApP]\.?[mM]\.?)?)?\s+(ET|CT|MT|PT)\b", s):
            lbl = tz_map.get(m.group(1))
            if lbl and lbl not in found:
                found.append(lbl)
    if not found:
        return ""
    return found[0] if len(found) == 1 else "Multiple time zones"


def _rn_schedule_short(job: dict) -> str:
    tz = _job_value(job.get("work_timezone"), "") or _rn_shift_tz_fallback(_job_value(job.get("shift_text"), ""))
    tz_text = tz if tz else "Time zone not stated"
    rule = str(job.get("weekend_rule") or "unclear")
    if rule == "required":
        we = "Weekend availability required"
    elif rule == "explicitly_free":
        we = "No weekends required"
    else:
        we = "Weekends not stated"
    return f"{tz_text} &middot; {we}"


def _rn_min_years(text: str | None) -> int | None:
    """Lowest bound of the highest year requirement stated in the posting text.

    "2–4 years" -> 2, "5+ years" -> 5, "minimum of 5 years ... 2+ years" -> 5.
    Returns None when no year requirement can be read (never guessed).
    """
    import re as _re
    if not text:
        return None
    best = None
    for m in _re.finditer(r"(\d+)(?:\s*(?:–|-|to)\s*(\d+))?\s*\+?\s*(?:years?|yrs?)\b", str(text), flags=_re.I):
        try:
            n = int(m.group(1))
        except ValueError:
            continue
        if best is None or n > best:
            best = n
    return best


def _rn_is_preferred_only_clause(part: str) -> bool:
    pref = bool(re.search(r"\b(preferred|preferably|desirable|a plus|nice to have|bonus)\b", part, re.I))
    req = bool(re.search(r"\b(required|require|requires|minimum|min\.?|at least|must)\b", part, re.I))
    return pref and not req


def _rn_strip_preferred_exp(text: str) -> str:
    cleaned = re.sub(
        r"\bor\s+(?:\d+(?:\.\d+)?|one|two|three|four|five|six|seven|eight|nine|ten)\s*(?:years?|yrs?|months?|mos?)[^,.;]*\b(preferred|preferably|desirable|a plus)\b",
        "",
        text,
        flags=re.I,
    )
    clauses: list[str] = []
    for clause in re.split(r";\s*", cleaned):
        c = clause.strip()
        if not c:
            continue
        raw_parts = re.split(r",\s*", c)
        if len(raw_parts) == 1:
            if not _rn_is_preferred_only_clause(c):
                clauses.append(c)
            continue
        kept: list[str] = []
        for idx, part in enumerate(raw_parts):
            p = part.strip()
            if not p:
                continue
            if _rn_is_preferred_only_clause(p):
                if idx > 0:
                    break
                continue
            kept.append(p)
        if kept:
            clauses.append(", ".join(kept))
    return "; ".join(clauses)


_EXP_NUMBER_WORDS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
    "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17,
    "eighteen": 18, "nineteen": 19, "twenty": 20, "thirty": 30, "forty": 40,
    "fifty": 50, "sixty": 60,
}
_EXP_NUM_WORD_ALT = "one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty"
_EXP_DUR_WORD = r"(?:\d+(?:\.\d+)?|" + _EXP_NUM_WORD_ALT + r")"
_EXP_DUR = r"\b" + _EXP_DUR_WORD + r"\s*(?:years?|yrs?|months?|mos?)\b"


def _exp_number_token(tok) -> float | None:
    t = str(tok or "").strip().lower()
    if not t:
        return None
    if re.fullmatch(r"\d+(?:\.\d+)?", t):
        return float(t)
    if t in _EXP_NUMBER_WORDS:
        return float(_EXP_NUMBER_WORDS[t])
    return None


def _exp_fmt_num(n: float) -> str:
    r = round(float(n) * 100) / 100
    return str(int(r)) if float(r).is_integer() else ("%g" % r)


def _rn_normalize_exp(value) -> str:
    s = str(value or "")
    if not s:
        return ""
    s = re.sub(r"[\u2013\u2014]", "-", s)
    s = re.sub(r"\b(one|two|three|four|five|six|seven|eight|nine|ten)\s*\(\s*\d+\s*\)", lambda m: m.group(1), s, flags=re.I)
    return re.sub(r"\s+", " ", s).strip()


def _rn_has_nested_specialty_years(s: str) -> bool:
    t = re.sub(r"\([^)]*\)", " ", s)
    if len(re.findall(_EXP_DUR, t, flags=re.I)) < 2:
        return False
    return bool(re.search(r"\b(including|of which|thereof|within which)\b", t, flags=re.I))


def _rn_is_complex_exp(text: str) -> bool:
    raw = str(text or "")
    # A requirement ending with a colon points at a list not captured in the
    # text; one short label cannot represent it losslessly.
    if re.search(r":\s*$", raw.strip()):
        return True
    t = re.sub(r"\([^)]*\)", " ", raw)
    t = re.sub(r",\s*or\s+(?:an?\s+)?equivalent combination of education and experience", "", t, flags=re.I)
    if re.search(_EXP_DUR + r"[^.;]*\bor\b[^.;]*?" + _EXP_DUR, t, flags=re.I):
        return True
    # "2 years ... plus 2 years ..." = two separate duration requirements.
    if re.search(_EXP_DUR + r"[^.;]*\bplus\b[^.;]*?" + _EXP_DUR, t, flags=re.I):
        return True
    if re.search(r"\b\d+\s+or\s+\d+\s*(?:years?|yrs?|months?|mos?)\b", t, flags=re.I):
        return True
    for m in re.finditer(r",\s*or\s+([^,.;]+)", t, flags=re.I):
        rhs = m.group(1).strip()
        if re.search(r"\b(degree|bachelor|master|bsn|msn|associate|diploma|graduate|education|equivalent)\b", rhs, flags=re.I):
            continue
        if re.search(r"\b(experience|years?|yrs?|months?)\b", rhs, flags=re.I):
            return True
    return _rn_has_nested_specialty_years(raw)


def _exp_bucket_from_years(y) -> str:
    if y is None:
        return "not_stated"
    if y <= 1:
        return "le1"
    if y <= 4:
        return "y2_4"
    return "y5plus"


def _rn_analyze_experience_detail(value) -> dict | None:
    normalized = _rn_normalize_exp(value)
    if not normalized:
        return None
    cleaned = _rn_strip_preferred_exp(normalized)
    if not cleaned:
        return None
    if _rn_is_complex_exp(cleaned):
        return {"complex": True, "years": None, "display": ""}
    num = r"(\d+(?:\.\d+)?|" + _EXP_NUM_WORD_ALT + r")"
    pat = re.compile(r"\b" + num + r"\s*(?:(?:-|\bto\b)\s*" + num + r")?\s*(\+)?\s*(years?|yrs?|months?|mos?)\b", re.I)
    best = None
    for m in pat.finditer(cleaned):
        low = _exp_number_token(m.group(1))
        if low is None:
            continue
        unit = (m.group(4) or "").lower()
        month = unit.startswith("month") or unit.startswith("mo")
        years = low / 12 if month else low
        if best is None or years > best["years"]:
            high = _exp_number_token(m.group(2)) if m.group(2) else None
            best = {"low": low, "high": high, "plus": bool(m.group(3)), "month": month, "years": years}
    if best is None:
        return {"complex": False, "years": None, "display": ""}
    plural = "months" if best["month"] else "years"
    unit_label = "month" if best["month"] else "year"
    if best["high"] is not None:
        display = f"{_exp_fmt_num(best['low'])}\u2013{_exp_fmt_num(best['high'])} {plural}"
    elif best["plus"]:
        display = f"{_exp_fmt_num(best['low'])}+ {plural}"
    else:
        display = f"{_exp_fmt_num(best['low'])} {unit_label if best['low'] == 1 else plural}"
    return {"complex": False, "years": best["years"], "display": display}


def _rn_experience_label(job: dict) -> str:
    st = str(job.get("experience_parse_status") or "").strip().lower()
    if st in {"see_requirements", "complex", "ambiguous", "conflict", "needs_review", "unclear"}:
        return "See employer requirements"
    sy = job.get("experience_min_years")
    sy_val = None
    if sy is not None and not (isinstance(sy, str) and not sy.strip()):
        try:
            n = float(sy)
            if n >= 0:
                sy_val = n
        except (TypeError, ValueError):
            sy_val = None
    raw = str(job.get("required_experience") or "").strip()
    raw_ok = bool(raw) and raw.lower() not in {"not stated", "not_stated", "unknown", "n/a"}
    if sy_val is not None:
        bucket = _exp_bucket_from_years(sy_val)
    elif st in {"not_stated", "none"} or not raw_ok:
        return "Not stated"
    else:
        detail = _rn_analyze_experience_detail(raw)
        if detail and detail["complex"]:
            return "See employer requirements"
        bucket = _exp_bucket_from_years(detail["years"] if detail else None)
        if bucket == "not_stated":
            return "Not stated"
    if bucket == "see_requirements":
        return "See employer requirements"
    if raw_ok:
        detail = _rn_analyze_experience_detail(raw)
        if (
            detail
            and not detail["complex"]
            and detail["display"]
            and _exp_bucket_from_years(detail["years"]) == bucket
            and (sy_val is None or detail["years"] == sy_val)
        ):
            return detail["display"]
    if sy_val is not None:
        return f"{_exp_fmt_num(sy_val)}+ years"
    return "See employer requirements"


def _rn_residence_strong(job: dict) -> bool:
    rule = str(job.get("residence_rule") or "not_stated")
    scope = str(job.get("residence_scope") or "")
    return rule in {"required_in_state", "restricted_states"} or scope == "nlc_states"


def _rn_job_dom_id(job: dict) -> str:
    import re as _re
    raw = f"{job.get('employer_id') or 'job'}-{job.get('source_job_id') or '0'}"
    return "rn-detail-" + _re.sub(r"[^A-Za-z0-9_-]+", "-", raw).strip("-")


def _rn_sample_card(job: dict) -> str:
    """Server-rendered collapsed card for sample mode (readable without JS).

    JS replaces the list with the full interactive card (details, copy
    questions) when it runs; without JS this summary stays readable.
    """
    rule_key = _rn_rule_key(job)
    preferred = '<span class="job-flag">Compact preferred</span>' if job.get("compact_preferred") else ""
    specified = _job_value(job.get("specified_licenses"), "")
    specified_html = f'<span class="rn-key-sub">{esc(specified)}</span>' if specified else ""
    preferred_html = f'<span class="rn-key-sub rn-preferred-note">{esc(_rn_preferred_note(job))}</span>' if job.get("compact_preferred") else ""
    return f"""
<article class="rn-job" data-job-id="{esc(job.get('source_job_id') or '')}" data-compact-rule="{esc(rule_key)}" data-compact-preferred="{str(bool(job.get('compact_preferred'))).lower()}">
  <div class="rn-job-head">
    <div class="rn-job-heading">
      <h3 class="rn-job-title">{esc(job.get('title') or '')}</h3>
      <p class="rn-job-employer">{esc(job.get('employer_name') or '')} <span class="rn-job-id">Job ID {esc(job.get('source_job_id') or '')}</span></p>
    </div>
    <p class="rn-job-tags"><span class="job-tag is-sample">Research example &middot; checked {esc(_rn_fmt_day(job.get('last_verified_at')))}</span>{preferred}</p>
  </div>
  <dl class="rn-job-key">
    <div class="rn-key"><dt>License</dt><dd><strong>{esc(_rn_rule_label(job))}</strong>{preferred_html}{specified_html}</dd></div>
    <div class="rn-key"><dt>Residency</dt><dd>{('<strong class="rn-res-strong">' + esc(_rn_residence_short(job)) + '</strong>') if _rn_residence_strong(job) else esc(_rn_residence_short(job))}</dd></div>
    <div class="rn-key"><dt>Schedule</dt><dd>{_rn_schedule_short(job)}</dd></div>
    <div class="rn-key"><dt>Experience</dt><dd>{_rn_experience_label(job)}</dd></div>
  </dl>
</article>"""


def _json_for_script(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")


def _sample_embedded_jobs(samples: list[dict]) -> list[dict]:
    """Payload embedded in the sample /jobs/remote-rn/ HTML for the interactive filters.

    Raw schema keys (allowed_residence_state_codes / excluded_residence_state_codes)
    must not appear in reader-facing HTML (gate test_17), so they are embedded
    under presentation-level names that remote-rn.js reads first (the live API
    payload keeps the original names and remote-rn.js still accepts both).
    """
    payload = []
    for job in samples:
        item = {}
        for key, value in job.items():
            if key == "allowed_residence_state_codes":
                item["residence_allowed_codes"] = value
            elif key == "excluded_residence_state_codes":
                item["residence_excluded_codes"] = value
            else:
                item[key] = value
        payload.append(item)
    return payload


def _breadcrumb_node(crumbs: list[tuple[str, str]]) -> dict:
    return {
        "@type": "BreadcrumbList",
        "@id": SITE_URL + JOBS_PAGE_PATH + "#breadcrumb",
        "itemListElement": [
            {"@type": "ListItem", "position": i + 1, "name": name, "item": url}
            for i, (name, url) in enumerate(crumbs)
        ],
    }


def _jobs_static_seo_sections(ttl: int, refresh: int) -> str:
    """Reader-facing static guidance for /jobs/remote-rn/ (no job data).

    Pure semantic HTML (no FAQPage JSON-LD, no dynamic listings) so the page
    stays useful to nurses and readable by crawlers without JavaScript. Shared
    by sample and live builds; live still renders every opening from the API.
    """
    return f"""  <section class="jobs-guide" aria-labelledby="jobs-guide-title">
    <h2 id="jobs-guide-title">A clearer way to compare remote RN requirements</h2>
    <p>Most searches start with a promise that a role is remote. The details that decide whether you can be hired sit further down the posting: multistate or single-state license, states you must live in, time zone and weekend requirements. General job boards rarely separate those conditions, so nurses waste time on roles that cannot hire them.</p>
    <p>Compact Index turns those sentences into a consistent comparison. Every role comes from an official employer careers site or authorized application system and is checked against the official posting. A listing stays visible only while that check is fresh; after {ttl} hours without re-verification, it is removed.</p>
    <p>Each card also shows the wording behind the summary. Filter by compact policy, accepted or excluded states, time zone, weekend expectation and role type. When a posting is vague or conflicts with itself, the card says so instead of guessing. Confirm final details with the employer.</p>
  </section>

  <section class="jobs-scenarios" aria-labelledby="jobs-scenarios-title">
    <h2 id="jobs-scenarios-title">How nurses use this page</h2>
    <div class="jobs-scenario-grid">
      <article class="jobs-scenario">
        <h3><span>Scenario 1</span> Multistate license, residence limits</h3>
        <p>A multistate NLC license does not open every remote role. An employer may still require residence in listed states, exclude states for payroll or tax reasons, or hire only where it operates.</p>
        <p>Use the <a href="/compacts/nlc/">NLC rules and state map</a>, then run the <a href="/tools/checker/?compact=nlc">NLC license checker</a>.</p>
      </article>
      <article class="jobs-scenario">
        <h3><span>Scenario 2</span> Living in a non-NLC state</h3>
        <p>Nurses in California, New York, Illinois, Massachusetts and other non-NLC states can still compete for remote review, case management and triage roles. Some accept a single-state license where you live.</p>
        <p>Filter for states you hold. Review the <a href="/guides/california-rn-endorsement/">California RN endorsement guide</a> if you are licensed there, and browse <a href="/states/">state licensing profiles</a>.</p>
      </article>
      <article class="jobs-scenario">
        <h3><span>Scenario 3</span> Time zones, weekends and shifts</h3>
        <p>Remote teams often work on a fixed time zone, so a role may expect Central, Mountain or Pacific hours, or weekend shifts in a rotating schedule.</p>
        <p>Filter by time zone and weekend requirement. Roles limited to time zones without named states are never matched to a specific state; confirm with the employer before applying. See <a href="/method/#jobs-data">how job listings are checked</a>.</p>
      </article>
    </div>
  </section>

  <section class="jobs-faq" aria-labelledby="jobs-faq-title">
    <h2 id="jobs-faq-title">Frequently asked questions</h2>
    <div class="jobs-faq-grid">
      <article class="jobs-faq-item">
        <h3>Why do listings expire after {ttl} hours?</h3>
        <p>Postings close without notice. If a role cannot be re-checked against the official posting within {ttl} hours, it is removed automatically. Open pages refresh every {refresh} minutes.</p>
      </article>
      <article class="jobs-faq-item">
        <h3>Does &ldquo;compact accepted&rdquo; mean any state can hire me?</h3>
        <p>No. It only describes how the posting treats a multistate license. Employers can still require residence in specific states or exclude states for payroll, tax or operational reasons.</p>
      </article>
      <article class="jobs-faq-item">
        <h3>Why are time-zone-limited roles not matched to a state?</h3>
        <p>Some postings limit applicants to regions such as CT, MT or PT time zones without naming states. Since time zones do not follow state borders, we do not guess; these roles stay out of state-based matches.</p>
      </article>
      <article class="jobs-faq-item">
        <h3>Does Compact Index apply for jobs or collect my resume?</h3>
        <p>No. We summarize public postings and link to the employer&rsquo;s official application page when available. We do not apply, ask for a resume or license number, or require an account.</p>
      </article>
    </div>
  </section>"""


JOBS_ROLE_PAGES = [
    {
        "role_family": "utilization_review",
        "slug": "utilization-review",
        "path": "/jobs/remote-rn/utilization-review/",
        "label": "Utilization Review",
        "h1": "Remote Utilization Review RN Jobs",
        "title": "Remote Utilization Review RN Jobs: Requirements & Verification | Compact Index",
        "description": (
            "Compare remote utilization review RN job requirements: compact license wording, "
            "residency limits, work time zones, weekend schedules and experience, verified against official postings."
        ),
        "subtitle": "Compare license, residency, time zone and schedule requirements for remote utilization review roles.",
        "scope": (
            "Scope: fully remote utilization review RN roles checked against the employer's official posting. "
            "This is a focused role category, not every remote nursing job in the U.S."
        ),
        "guide_title": "What remote utilization review roles ask for",
        "guide_html": (
            "<p>Utilization review nurses at remote health plans and medical management companies compare "
            "treatment requests with the employer&rsquo;s review criteria and the patient&rsquo;s health plan, "
            "while holding an active RN license where required. "
            "Before applying, read the posting&rsquo;s license wording carefully. Some employers accept an active "
            "multistate license issued through the Nurse Licensure Compact, some require a single-state license "
            "where you live, and others say a compact license is preferred but not required. Each listing keeps "
            "the employer&rsquo;s own wording separate from any conclusion so you can see what was actually written.</p>"
            "<p>Residency conditions matter as much as licensure. An employer may limit hiring to people who live "
            "in named states, exclude states for payroll or tax administration, or describe a group of time zones "
            "without naming states. A role limited to time zones is not matched to a specific state on this page; "
            "confirm the condition with the employer. Review the <a href=\"/compacts/nlc/\">NLC rules and state map</a> "
            "and run the <a href=\"/tools/checker/?compact=nlc\">NLC license checker</a> to see how your home state "
            "and license fit together.</p>"
            "<p>Schedules for remote utilization review often follow a fixed time zone and may include weekend "
            "shifts or holiday rotation. Each card lists the posting&rsquo;s stated time zone, weekend wording and "
            "required experience. Use the <a href=\"/jobs/remote-rn/\">remote RN jobs hub</a> to compare every "
            "category, or open the related pages for <a href=\"/jobs/remote-rn/case-management/\">case management</a> "
            "and <a href=\"/jobs/remote-rn/triage/\">telephone triage</a>. Read "
            "<a href=\"/method/#jobs-data\">how job listings are researched and verified</a>, and confirm every "
            "requirement with the employer before you apply.</p>"
        ),
    },
    {
        "role_family": "case_management",
        "slug": "case-management",
        "path": "/jobs/remote-rn/case-management/",
        "label": "Case Management",
        "h1": "Remote Case Management RN Jobs",
        "title": "Remote Case Management RN Jobs: License & Schedule Requirements | Compact Index",
        "description": (
            "Compare remote case management RN job requirements: compact license wording, residency limits, "
            "work time zones, weekend schedules and experience, verified against official postings."
        ),
        "subtitle": "Compare license, residency, time zone and weekend requirements for remote case management roles.",
        "scope": (
            "Scope: fully remote case management RN roles checked against the employer's official posting. "
            "This is a focused role category, not every remote nursing job in the U.S."
        ),
        "guide_title": "What remote case management roles ask for",
        "guide_html": (
            "<p>Remote case management nurses coordinate care plans, benefits and community resources for patients "
            "across a health plan or provider network. Postings usually state a license condition, a resident-state "
            "rule, a working time zone and an experience level. The summary cards on this page repeat the "
            "employer&rsquo;s own words for those points instead of assuming that any multistate license satisfies "
            "every employer. A compact license may be required, accepted, not accepted, preferred, or described "
            "with conflicting terms that need a direct question to the hiring team.</p>"
            "<p>Where you live can decide whether an application is considered. An employer may ask for residents "
            "of listed states, exclude certain states for payroll or tax reasons, or limit hires to time zones "
            "without naming states. Listings limited to time zones are never matched to a specific state here, so "
            "confirm the rule with the employer. The <a href=\"/compacts/nlc/\">NLC rules and state map</a> and the "
            "<a href=\"/tools/checker/?compact=nlc\">NLC license checker</a> help you check your home state and "
            "license status before you spend time on an application.</p>"
            "<p>Case management schedules often run on a fixed time zone and can include weekend or holiday "
            "rotation. Each card shows the stated time zone, weekend wording, license wording and required "
            "experience. Return to the <a href=\"/jobs/remote-rn/\">remote RN jobs hub</a> for every category, or "
            "compare <a href=\"/jobs/remote-rn/utilization-review/\">utilization review</a> and "
            "<a href=\"/jobs/remote-rn/triage/\">telephone triage</a> roles. Read "
            "<a href=\"/method/#jobs-data\">how listings are researched and verified</a> and confirm all "
            "requirements with the employer.</p>"
        ),
    },
    {
        "role_family": "telephone_triage",
        "slug": "triage",
        "path": "/jobs/remote-rn/triage/",
        "label": "Telephone Triage",
        "h1": "Remote Telephone Triage RN Jobs",
        "title": "Remote Telephone Triage RN Jobs: License & Shift Requirements | Compact Index",
        "description": (
            "Compare remote telephone triage RN job requirements: compact license wording, residency limits, "
            "work time zones, weekend schedules and experience, verified against official postings."
        ),
        "subtitle": "Compare license, residency, time zone and shift requirements for remote telephone triage roles.",
        "scope": (
            "Scope: fully remote telephone triage RN roles checked against the employer's official posting. "
            "This is a focused role category, not every remote nursing job in the U.S."
        ),
        "guide_title": "What remote telephone triage roles ask for",
        "guide_html": (
            "<p>Telephone triage nurses assess symptoms by phone and guide callers to the right level of care under "
            "written protocols. Remote triage postings often highlight shift hours, weekend expectations and the "
            "states where the nurse may live or hold a license. Read each listing&rsquo;s license wording before "
            "applying: an employer may require an active multistate license issued through the Nurse Licensure "
            "Compact, accept a single-state license, state that a compact license is not accepted, or leave the "
            "wording unclear. The cards repeat the employer&rsquo;s own terms without promising eligibility.</p>"
            "<p>Residency limits are common in remote triage because schedules follow specific time zones. An "
            "employer may require residence in listed states, exclude states for payroll or tax administration, "
            "or limit hiring to a group of time zones without naming states. Time-zone-only roles are not matched "
            "to any specific state on this page; confirm the condition with the employer. Check the "
            "<a href=\"/compacts/nlc/\">NLC rules and state map</a> and the "
            "<a href=\"/tools/checker/?compact=nlc\">NLC license checker</a> to review your home state and license.</p>"
            "<p>Triage shifts may include evenings, weekends or rotating holidays, so each card lists the stated "
            "time zone, weekend wording, license requirement and minimum experience. Browse the "
            "<a href=\"/jobs/remote-rn/\">remote RN jobs hub</a> for all categories, or compare "
            "<a href=\"/jobs/remote-rn/utilization-review/\">utilization review</a> and "
            "<a href=\"/jobs/remote-rn/case-management/\">case management</a> roles. Read "
            "<a href=\"/method/#jobs-data\">how listings are researched and verified</a> and confirm every "
            "requirement directly with the employer before applying.</p>"
        ),
    },
]
JOBS_ROLE_BY_FAMILY = {r["role_family"]: r for r in JOBS_ROLE_PAGES}


def _jobs_role_nav(current_role: str | None) -> str:
    entries = [("All remote RN roles", JOBS_PAGE_PATH, None)] + [
        (r["label"], r["path"], r["role_family"]) for r in JOBS_ROLE_PAGES
    ]
    items = []
    for label, path, fam in entries:
        is_current = (fam == current_role) if fam is not None else (current_role is None)
        attrs = ' class="is-current" aria-current="page"' if is_current else ""
        items.append(f'<a href="{path}"{attrs}>{esc(label)}</a>')
    return (
        '<nav class="jobs-role-nav" data-jobs-role-nav aria-label="RN role categories">'
        '<span class="jobs-role-nav-label">Role category:</span>'
        + "".join(items)
        + "</nav>"
    )


def _jobs_role_guide(role: dict) -> str:
    return f"""  <section class="jobs-role-guide" aria-labelledby="jobs-role-guide-title">
    <h2 id="jobs-role-guide-title">{esc(role['guide_title'])}</h2>
    {role['guide_html']}
  </section>"""


def page_remote_rn() -> str:
    """Remote RN job comparison page — /jobs/remote-rn/ (indexable in sample/live).

    sample: dated research examples rendered in static HTML (readable without
            JavaScript) plus an embedded JSON copy for the interactive filters.
    live:   static HTML carries only the container, method notes and the
            no-JavaScript notice; remote-rn.js reads the same-origin M5.1.1
            public API with the shared validity/timeout core.
    """
    mode = jobs_mode()
    if mode not in ("sample", "live"):
        raise RuntimeError("page_remote_rn() requires jobs mode sample or live")
    ttl = jobs_ttl_hours()
    refresh = jobs_refresh_minutes()
    timeout = jobs_timeout_ms()
    config = {
        "nlcActiveStates": jobs_nlc_active_states(),
        "states": [{"code": s["code"], "name": s["name"], "slug": s["slug"]} for s in sorted(STATES, key=lambda x: x["name"])],
        "ttlHours": ttl,
        "refreshMinutes": refresh,
        "timeoutMs": timeout,
    }
    config_json = _json_for_script(config)

    if mode == "sample":
        samples, meta = load_sample_jobs()
        sample_date = (_parse_utc(meta.get("sample_date") or "") or _parse_utc(samples[0].get("last_verified_at"))) if samples else None
        checked = f"{RN_MONTHS[sample_date.month - 1]} {sample_date.day}, {sample_date.year}" if sample_date else "Not stated"
        employers = len({j.get("employer_id") or j.get("employer_name") for j in samples})
        summary_text = f"{len(samples)} research examples from {employers} employers &middot; Checked {esc(checked)}. Historical research examples, not live openings; roles may have closed."
        static_cards = "".join(_rn_sample_card(j) for j in samples)
        embedded = f'<script type="application/json" data-jobs-data>{_json_for_script(_sample_embedded_jobs(samples))}</script>'
        state_html = '<div class="jobs-state" data-jobs-state data-state="loading" role="status" aria-live="polite" hidden></div>'
        noscript_note = '<!-- SSR_NOSCRIPT_START --><noscript><p class="jobs-footnote">Filters and requirement details need JavaScript. Each research example above shows its license, residency, schedule and experience without JavaScript.</p></noscript><!-- SSR_NOSCRIPT_END -->'
        count_text = f"Showing {len(samples)} of {len(samples)} research examples"
        summary_attr = 'data-jobs-summary data-static="1"'
    else:
        summary_text = "Verified openings load in your browser. Each role is shown only after a current validity check."
        static_cards = ""
        embedded = ""
        state_html = '<div class="jobs-state" data-jobs-state data-state="loading" role="status" aria-live="polite" hidden></div>'
        noscript_note = (
            '<!-- SSR_NOSCRIPT_START --><noscript><div class="jobs-notice jobs-noscript"><strong>Live job listings need JavaScript.</strong> '
            'Openings are shown only after a live validity check against the employer&rsquo;s official posting, so none are displayed here. '
            'You can still read the <a href="/compacts/nlc/">NLC rules</a> or open the <a href="/tools/checker/?compact=nlc">license checker</a>.</div></noscript><!-- SSR_NOSCRIPT_END -->'
        )
        count_text = "Verified openings load in your browser."
        summary_attr = 'data-jobs-summary'

    browser_attrs = f'data-jobs-browser data-jobs-mode="{mode}"'
    if mode == "live":
        browser_attrs += (
            f' data-jobs-api="/api/jobs/remote-rn" data-jobs-ttl-hours="{ttl}"'
            f' data-jobs-refresh-minutes="{refresh}" data-jobs-timeout-ms="{timeout}"'
        )
    if mode == "sample":
        method_html = f"""  <section class="jobs-method" aria-labelledby="jobs-method-title">
    <h2 id="jobs-method-title">About these research examples</h2>
    <p>These dated examples come from official employer postings and are kept to help you understand how employers describe license, residency, schedule and experience requirements. They are historical research examples, not live openings: a role may have closed since the date shown, and Compact Index does not guarantee that any listed position is still open.</p>
    <p>Each example shows the date it was last checked. Compact Index does not accept applications on your behalf, does not collect r&eacute;sum&eacute;s or license numbers, and does not link to application pages for these historical examples. Confirm current requirements with the employer and the relevant state board before you apply for any role.</p>
    <p>Compact wording reflects the employer&rsquo;s own words. &ldquo;Compact accepted&rdquo; does not confirm you qualify, and &ldquo;remote&rdquo; does not mean the employer accepts applicants from every state. Spot an error? Email <a href="mailto:{esc(SUPPORT_EMAIL)}">{esc(SUPPORT_EMAIL)}</a> or read <a href="/method/#jobs-data">how job listings are researched and verified</a>.</p>
  </section>"""
    else:
        method_html = f"""  <section class="jobs-method" aria-labelledby="jobs-method-title">
    <h2 id="jobs-method-title">How these listings are checked</h2>
    <p>We include fully remote RN roles in case management, utilization review and telephone triage from employers&rsquo; official career sites and their authorized application systems. Each listing must state that the role is remote and accepts RN licensure, and must pass a check of the official posting and application link.</p>
    <p>Each summary is re-checked against the employer&rsquo;s posting and removed automatically after {ttl} hours without re-verification, at any deadline the employer states, or when the employer closes the role. An open page refreshes every {refresh} minutes and re-checks when you return to the tab.</p>
    <p>Compact wording reflects the employer&rsquo;s own words. &ldquo;Compact accepted&rdquo; does not confirm you qualify, and &ldquo;remote&rdquo; does not mean the employer accepts applicants from every state. Confirm requirements with the employer and the relevant state board before you apply.</p>
    <p>Compact Index does not apply on your behalf, collect r&eacute;sum&eacute;s or license numbers, or require an account. Spot an error or a closed posting? Email <a href="mailto:{esc(SUPPORT_EMAIL)}">{esc(SUPPORT_EMAIL)}</a> or read <a href="/method/#jobs-data">how job listings are researched and verified</a>.</p>
  </section>"""
    body = f"""
<div class="wrap jobs-wrap">
  {breadcrumbs([("Home", "/"), (JOBS_PAGE_H1, None)])}
  <header class="jobs-intro">
    <h1>{esc(JOBS_PAGE_H1)}</h1>
    <p class="jobs-lede">{esc(JOBS_PAGE_SUBTITLE)}</p>
    <p class="jobs-summary" {summary_attr} role="status" aria-live="polite"><!-- SSR_SUMMARY_START -->{summary_text}<!-- SSR_SUMMARY_END --></p>
    <div class="jobs-meta-row">
      <p class="jobs-scope">{esc(JOBS_COVERAGE_NOTE)}</p>
      <p class="jobs-intro-links"><a href="/method/">How we verify listings</a> &middot; <a href="/compacts/nlc/">NLC rules</a> &middot; <a href="/tools/checker/?compact=nlc">Open the license checker</a> &middot; <a href="/states/">State licensing profiles</a></p>
    </div>
    {_jobs_role_nav(None)}
  </header>

  <section class="jobs-browser{' is-live-loading' if mode == 'live' else ''}" aria-label="Remote RN job listings" {browser_attrs}>
    {noscript_note}
    <div class="jobs-toolbar">
      <button type="button" class="btn btn-outline jobs-filter-toggle" data-jobs-filter-toggle aria-expanded="false" aria-controls="jobs-filters">All filters<span class="jobs-filter-badge" data-jobs-filter-badge hidden></span></button>
      <label class="jobs-search" for="jobs-search">
        <span class="jobs-search-label">Search</span>
        <input id="jobs-search" type="search" data-jobs-search placeholder="Search title, employer, or Job ID" aria-label="Search title, employer, or Job ID" autocomplete="off">
      </label>
      <p class="jobs-count" data-jobs-count role="status" aria-live="polite"><!-- SSR_COUNT_START -->{count_text}<!-- SSR_COUNT_END --></p>
      <button type="button" class="jobs-clear-all" data-jobs-clear-all hidden>Clear all</button>
      <label class="jobs-sort" for="jobs-sort">Sort
        <select id="jobs-sort" data-jobs-sort>
          <option value="posted" selected>Newest posted</option>
          <option value="verified">Recently verified</option>
        </select>
      </label>
    </div>
    <div class="jobs-quick-filters" data-jobs-quick-filters role="group" aria-label="Quick filters"></div>
    <form class="jobs-filters" id="jobs-filters" data-jobs-filters aria-label="Filter job listings" novalidate>
      <div class="jobs-filters-body" data-jobs-filters-body>
        <div class="jobs-filter-fields" data-jobs-filter-fields></div>
        <div class="jobs-filter-actions">
          <button type="button" class="btn btn-teal jobs-filter-done" data-jobs-filter-done>Show results</button>
        </div>
      </div>
    </form>
    <div class="jobs-active" data-jobs-active aria-label="Active filters" hidden></div>
    <div class="jobs-compare-bar" data-jobs-compare-bar hidden></div>
    <div class="jobs-compare-status" data-jobs-compare-status role="status" aria-live="polite" hidden></div>
    <div class="jobs-compare-panel" id="jobs-compare-panel" data-jobs-compare-panel role="region" aria-label="Selected roles side by side" hidden></div>
    {state_html}
    <div class="jobs-list rn-job-list" data-jobs-list><!-- SSR_LIST_START -->{static_cards}<!-- SSR_LIST_END --></div>
  </section>

  {method_html}
  {_jobs_static_seo_sections(ttl, refresh)}
</div>
{embedded}
<script type="application/json" data-jobs-config>{config_json}</script>
<!-- SSR_JSONLD_SLOT -->"""

    nodes = [
        _breadcrumb_node([("Home", SITE_URL + "/"), (JOBS_PAGE_H1, SITE_URL + JOBS_PAGE_PATH)]),
        webpage_node(JOBS_PAGE_PATH, JOBS_PAGE_TITLE, JOBS_PAGE_DESC, page_type="CollectionPage"),
    ]
    extra_scripts = ["/assets/jobs-validity.js", "/assets/remote-rn.js"] if mode == "live" else ["/assets/remote-rn.js"]
    return render_shell(
        JOBS_PAGE_PATH, JOBS_PAGE_TITLE, JOBS_PAGE_DESC, body,
        current="jobs", jsonld_nodes=nodes, extra_scripts=extra_scripts,
        body_class="page-jobs",
    )


def page_remote_rn_role(role: dict) -> str:
    """Sprint 2B role-family subpage: static SEO shell + edge SSR slots."""
    mode = jobs_mode()
    if mode not in ("sample", "live"):
        raise RuntimeError("page_remote_rn_role() requires jobs mode sample or live")
    role_family = role["role_family"]
    page_path = role["path"]
    ttl = jobs_ttl_hours()
    refresh = jobs_refresh_minutes()
    timeout = jobs_timeout_ms()
    config = {
        "nlcActiveStates": jobs_nlc_active_states(),
        "states": [{"code": s["code"], "name": s["name"], "slug": s["slug"]} for s in sorted(STATES, key=lambda x: x["name"])],
        "ttlHours": ttl,
        "refreshMinutes": refresh,
        "timeoutMs": timeout,
        "roleFamily": role_family,
    }
    config_json = _json_for_script(config)

    if mode == "sample":
        all_samples, meta = load_sample_jobs()
        samples = [j for j in all_samples if j.get("role_family") == role_family]
        sample_date = (_parse_utc(meta.get("sample_date") or "") or (_parse_utc(samples[0].get("last_verified_at")) if samples else None))
        checked = f"{RN_MONTHS[sample_date.month - 1]} {sample_date.day}, {sample_date.year}" if sample_date else "Not stated"
        employers = len({j.get("employer_id") or j.get("employer_name") for j in samples})
        summary_text = (
            f"{len(samples)} {role['label'].lower()} research examples from {employers} employers &middot; Checked {esc(checked)}. "
            "Historical research examples, not live openings; roles may have closed."
        )
        static_cards = "".join(_rn_sample_card(j) for j in samples)
        embedded = f'<script type="application/json" data-jobs-data>{_json_for_script(_sample_embedded_jobs(samples))}</script>'
        state_html = '<div class="jobs-state" data-jobs-state data-state="loading" role="status" aria-live="polite" hidden></div>'
        noscript_note = '<!-- SSR_NOSCRIPT_START --><noscript><p class="jobs-footnote">Filters and requirement details need JavaScript. Each research example above shows its license, residency, schedule and experience without JavaScript.</p></noscript><!-- SSR_NOSCRIPT_END -->'
        count_text = f"Showing {len(samples)} of {len(samples)} research examples"
        summary_attr = 'data-jobs-summary data-static="1"'
    else:
        summary_text = (
            f"Verified {role['label'].lower()} openings load in your browser. "
            "Each role is shown only after a current validity check."
        )
        static_cards = ""
        embedded = ""
        state_html = '<div class="jobs-state" data-jobs-state data-state="loading" role="status" aria-live="polite" hidden></div>'
        noscript_note = (
            '<!-- SSR_NOSCRIPT_START --><noscript><div class="jobs-notice jobs-noscript"><strong>Live job listings need JavaScript.</strong> '
            'Openings are shown only after a live validity check against the employer&rsquo;s official posting, so none are displayed here. '
            'You can still read the <a href="/compacts/nlc/">NLC rules</a> or open the <a href="/tools/checker/?compact=nlc">license checker</a>.</div></noscript><!-- SSR_NOSCRIPT_END -->'
        )
        count_text = "Verified openings load in your browser."
        summary_attr = 'data-jobs-summary'

    browser_attrs = f'data-jobs-browser data-jobs-mode="{mode}" data-jobs-role-lock="{role_family}"'
    if mode == "live":
        browser_attrs += (
            f' data-jobs-api="/api/jobs/remote-rn" data-jobs-ttl-hours="{ttl}"'
            f' data-jobs-refresh-minutes="{refresh}" data-jobs-timeout-ms="{timeout}"'
        )
    if mode == "sample":
        method_html = f"""  <section class="jobs-method" aria-labelledby="jobs-method-title">
    <h2 id="jobs-method-title">About these research examples</h2>
    <p>These dated examples come from official employer postings and are kept to help you understand how employers describe license, residency, schedule and experience requirements for {esc(role['label'].lower())} roles. They are historical research examples, not live openings: a role may have closed since the date shown, and Compact Index does not guarantee that any listed position is still open.</p>
    <p>Each example shows the date it was last checked. Compact Index does not accept applications on your behalf, does not collect r&eacute;sum&eacute;s or license numbers, and does not link to application pages for these historical examples. Confirm current requirements with the employer and the relevant state board before you apply for any role.</p>
    <p>Compact wording reflects the employer&rsquo;s own words. &ldquo;Compact accepted&rdquo; does not confirm you qualify, and &ldquo;remote&rdquo; does not mean the employer accepts applicants from every state. Spot an error? Email <a href="mailto:{esc(SUPPORT_EMAIL)}">{esc(SUPPORT_EMAIL)}</a> or read <a href="/method/#jobs-data">how job listings are researched and verified</a>.</p>
  </section>"""
    else:
        method_html = f"""  <section class="jobs-method" aria-labelledby="jobs-method-title">
    <h2 id="jobs-method-title">How these listings are checked</h2>
    <p>We include fully remote {esc(role['label'].lower())} RN roles from employers&rsquo; official career sites and their authorized application systems. Each listing must state that the role is remote and accepts RN licensure, and must pass a check of the official posting and application link.</p>
    <p>Each summary is re-checked against the employer&rsquo;s posting and removed automatically after {ttl} hours without re-verification, at any deadline the employer states, or when the employer closes the role. An open page refreshes every {refresh} minutes and re-checks when you return to the tab.</p>
    <p>Compact wording reflects the employer&rsquo;s own words. &ldquo;Compact accepted&rdquo; does not confirm you qualify, and &ldquo;remote&rdquo; does not mean the employer accepts applicants from every state. Confirm requirements with the employer and the relevant state board before you apply.</p>
    <p>Compact Index does not apply on your behalf, collect r&eacute;sum&eacute;s or license numbers, or require an account. Spot an error or a closed posting? Email <a href="mailto:{esc(SUPPORT_EMAIL)}">{esc(SUPPORT_EMAIL)}</a> or read <a href="/method/#jobs-data">how job listings are researched and verified</a>.</p>
  </section>"""
    body = f"""
<div class="wrap jobs-wrap">
  {breadcrumbs([("Home", "/"), (JOBS_PAGE_H1, JOBS_PAGE_PATH), (role['h1'], None)])}
  <header class="jobs-intro">
    <h1>{esc(role['h1'])}</h1>
    <p class="jobs-lede">{esc(role['subtitle'])}</p>
    <p class="jobs-summary" {summary_attr} role="status" aria-live="polite"><!-- SSR_SUMMARY_START -->{summary_text}<!-- SSR_SUMMARY_END --></p>
    <div class="jobs-meta-row">
      <p class="jobs-scope">{esc(role['scope'])}</p>
      <p class="jobs-intro-links"><a href="/jobs/remote-rn/">All remote RN roles</a> &middot; <a href="/method/">How we verify listings</a> &middot; <a href="/compacts/nlc/">NLC rules</a> &middot; <a href="/tools/checker/?compact=nlc">Open the license checker</a></p>
    </div>
    {_jobs_role_nav(role_family)}
  </header>

  <section class="jobs-browser{' is-live-loading' if mode == 'live' else ''}" aria-label="{esc(role['label'])} remote RN job listings" {browser_attrs}>
    {noscript_note}
    <div class="jobs-toolbar">
      <button type="button" class="btn btn-outline jobs-filter-toggle" data-jobs-filter-toggle aria-expanded="false" aria-controls="jobs-filters">All filters<span class="jobs-filter-badge" data-jobs-filter-badge hidden></span></button>
      <label class="jobs-search" for="jobs-search">
        <span class="jobs-search-label">Search</span>
        <input id="jobs-search" type="search" data-jobs-search placeholder="Search title, employer, or Job ID" aria-label="Search title, employer, or Job ID" autocomplete="off">
      </label>
      <p class="jobs-count" data-jobs-count role="status" aria-live="polite"><!-- SSR_COUNT_START -->{count_text}<!-- SSR_COUNT_END --></p>
      <button type="button" class="jobs-clear-all" data-jobs-clear-all hidden>Clear all</button>
      <label class="jobs-sort" for="jobs-sort">Sort
        <select id="jobs-sort" data-jobs-sort>
          <option value="posted" selected>Newest posted</option>
          <option value="verified">Recently verified</option>
        </select>
      </label>
    </div>
    <div class="jobs-quick-filters" data-jobs-quick-filters role="group" aria-label="Quick filters"></div>
    <form class="jobs-filters" id="jobs-filters" data-jobs-filters aria-label="Filter job listings" novalidate>
      <div class="jobs-filters-body" data-jobs-filters-body>
        <div class="jobs-filter-fields" data-jobs-filter-fields></div>
        <div class="jobs-filter-actions">
          <button type="button" class="btn btn-teal jobs-filter-done" data-jobs-filter-done>Show results</button>
        </div>
      </div>
    </form>
    <div class="jobs-active" data-jobs-active aria-label="Active filters" hidden></div>
    <div class="jobs-compare-bar" data-jobs-compare-bar hidden></div>
    <div class="jobs-compare-status" data-jobs-compare-status role="status" aria-live="polite" hidden></div>
    <div class="jobs-compare-panel" id="jobs-compare-panel" data-jobs-compare-panel role="region" aria-label="Selected roles side by side" hidden></div>
    {state_html}
    <div class="jobs-list rn-job-list" data-jobs-list><!-- SSR_LIST_START -->{static_cards}<!-- SSR_LIST_END --></div>
  </section>

  {_jobs_role_guide(role)}
  {method_html}
</div>
{embedded}
<script type="application/json" data-jobs-config>{config_json}</script>
<!-- SSR_JSONLD_SLOT -->"""

    nodes = [
        breadcrumb_node(page_path, [("Home", "/"), (JOBS_PAGE_H1, JOBS_PAGE_PATH), (role["h1"], page_path)]),
        webpage_node(page_path, role["title"], role["description"], page_type="CollectionPage"),
    ]
    extra_scripts = ["/assets/jobs-validity.js", "/assets/remote-rn.js"] if mode == "live" else ["/assets/remote-rn.js"]
    return render_shell(
        page_path, role["title"], role["description"], body,
        current="jobs", jsonld_nodes=nodes, extra_scripts=extra_scripts,
        body_class="page-jobs",
    )


def page_job_shell() -> str:
    """Internal edge-render shell for single-job detail pages.

    Served on the same origin as a static file, but carries noindex/nofollow
    meta and is never added to sitemap.xml or BUILD_STATS["html"]. The edge
    Function fills the SSR_JOB_BODY_* and SSR_JSONLD_SLOT markers per job.
    """
    # The detail/error body fragments (edge_render.js jobDetailBodyHtml /
    # jobErrorBodyHtml) already provide the single .wrap.jobs-wrap container,
    # matching minimalJobShell(); no extra wrapper belongs in the shell.
    body = (
        '  <!-- SSR_JOB_BODY_START --><!-- SSR_JOB_BODY_END --><!-- SSR_JSONLD_SLOT -->'
    )
    html = render_shell(
        JOBS_PAGE_PATH,
        "Remote RN Job Details | Compact Index",
        "Remote RN job requirements, license wording, residency limits and application link.",
        body,
        current="jobs",
        jsonld_nodes=[],
        body_class="page-jobs",
        noindex=True,
    )
    return html.replace(
        '<meta name="robots" content="noindex,follow">',
        '<meta name="robots" content="noindex, nofollow">',
    )


# ---------------------------------------------------------------------------
# Shared UI fragments
# ---------------------------------------------------------------------------
NAV_ITEMS = [
    ("checker", "License Checker", "/tools/checker/"),
    ("compacts", "Compacts", "/compacts/"),
    ("states", "States", "/states/"),
    ("changes", "Updates", "/changes/"),
    ("guides", "Guides", "/guides/"),
    ("pricing", "Pricing", "/pricing/"),
]


def nav_items() -> list[tuple[str, str, str]]:
    items = list(NAV_ITEMS)
    mode = jobs_mode()
    if mode != "off":
        label = "RN Job Examples" if mode == "sample" else "Remote RN Jobs"
        # M2: the standalone comparison page is the single jobs route; nav and
        # footer entries point to it whenever the page is built (sample/live).
        items.insert(4, ("jobs", label, JOBS_PAGE_PATH))
    return items


def site_header(current: str) -> str:
    links = []
    for key, label, href in nav_items():
        cls = ' class="is-current"' if key == current else ""
        cur = ' aria-current="page"' if key == current else ""
        links.append(f'<a href="{href}"{cls}{cur}>{esc(label)}</a>')
    return f"""
<a class="skip-link" href="#main-content">Skip to content</a>
<div class="topline">
  <div class="wrap">
    <span class="topline-dot" aria-hidden="true"></span>
    <span class="topline-source">Compiled from official board sources</span>
    <span class="topline-sep">/</span>
    <span><a class="topline-link" href="/method/">Licensure data verified {fmt_date_long()}</a></span>
    <span class="topline-right">Independent reference &middot; Not affiliated with any commission</span>
  </div>
</div>
<header class="site-header">
  <div class="wrap nav-wrap">
    <a href="/" class="brand" aria-label="Compact Index home">
      <span class="brand-mark" aria-hidden="true"></span>
      <span class="brand-text">Compact<span>Index</span></span>
    </a>
    <button class="nav-toggle" type="button" aria-expanded="false" aria-controls="primary-nav" aria-label="Open menu" hidden>
      <span class="nav-toggle-icon" aria-hidden="true"></span>
      <span class="nav-toggle-text">Menu</span>
    </button>
    <nav id="primary-nav" class="main-nav" aria-label="Primary navigation">
      {''.join(links)}
    </nav>
  </div>
</header>"""


def site_footer() -> str:
    mode = jobs_mode()
    job_link = ""
    if mode != "off":
        label = "RN job examples" if mode == "sample" else "Remote RN jobs"
        job_link = f'\n        <a href="{JOBS_PAGE_PATH}">{label}</a>'
    return f"""
<footer class="site-footer">
  <div class="wrap">
    <div class="footer-grid">
      <div class="footer-brand">
        <a href="/" class="brand" aria-label="Compact Index home">
          <span class="brand-mark" aria-hidden="true"></span>
          <span class="brand-text">Compact<span>Index</span></span>
        </a>
        <p>Independent, official-source status, dates, fees and exact quotes for six U.S. interstate health-profession licensure compacts.</p>
        <p class="footer-note">Not affiliated with any state board, compact commission, or employer. Licensure data verified {fmt_date_long()}.</p>
      </div>
      <div class="footer-col">
        <h3>Licensing tools</h3>
        <a href="/tools/checker/">License Checker</a>
        <a href="/compacts/">Explore compacts</a>
        <a href="/states/">States</a>
        <a href="/changes/">Updates</a>
        <a href="/guides/">Guides</a>{job_link}
      </div>
      <div class="footer-col">
        <h3>Reference</h3>
        <a href="/method/">Method &amp; sources</a>
        <a href="/dataset/">Open dataset</a>
        <a href="/brandpack/">Brand pack</a>
        <a href="/pricing/">Pricing &amp; Playbook</a>
        <a href="/changes/feed.xml">Updates Atom feed</a>
      </div>
      <div class="footer-col">
        <h3>About &amp; support</h3>
        <a href="/terms/#about">About</a>
        <a href="/terms/#corrections">Report a correction</a>
        <a href="/terms/">Terms, Privacy &amp; Refunds</a>
        <a href="/terms/#privacy-policy">Privacy policy</a>
        <a href="mailto:{esc(SUPPORT_EMAIL)}">Contact {esc(SUPPORT_EMAIL)}</a>
        <a href="https://www.youtube.com/@CompactIndex" target="_blank" rel="noopener">YouTube channel</a>
      </div>
      <div class="footer-col">
        <h3>Health-profession compacts</h3>
        <a href="/compacts/nlc/">NLC — Nursing</a>
        <a href="/compacts/psypact/">PSYPACT — Psychology</a>
        <a href="/compacts/counseling/">Counseling Compact</a>
        <a href="/compacts/social-work/">Social Work Compact</a>
        <a href="/compacts/pt/">PT Compact</a>
        <a href="/compacts/imlc/">IMLC — Medicine</a>
      </div>
    </div>
    <div class="footer-bottom">
      <span>&copy; {data_year()} Compact Index. Licensure data verified {fmt_date_long()}.</span>
      <span>Independent research reference. Confirm final licensure decisions with the official state board or commission.</span>
      <span>Questions? <a href="mailto:{esc(SUPPORT_EMAIL)}">{esc(SUPPORT_EMAIL)}</a></span>
    </div>
  </div>
</footer>"""


ASSET_HASH_CACHE: dict[str, str] = {}


def _css_minify(text: str) -> str:
    """Conservative quote-aware CSS minify.

    Single pass that strips /* comments */, collapses whitespace and drops
    spaces around { } ; , only outside quoted strings. String contents (e.g.
    content: "a, b; c { d }", URLs with /* inside a string, data:image/svg+xml)
    and calc() operator spacing stay byte-for-byte intact.
    """
    tokens: list[str] = []
    i = 0
    n = len(text)

    def _push_space() -> None:
        # Single separator token: never glue two adjacent tokens together and
        # never emit consecutive spaces (the collapse pass below drops spaces
        # next to { } ; , so a{/*c*/color:red/*c*/} still minifies tightly).
        if not tokens or tokens[-1] != " ":
            tokens.append(" ")

    while i < n:
        ch = text[i]
        if ch == "/" and i + 1 < n and text[i + 1] == "*":
            end = text.find("*/", i + 2)
            i = n if end == -1 else end + 2
            _push_space()
            continue
        if ch in ("'", '"'):
            quote = ch
            start = i
            i += 1
            while i < n:
                c = text[i]
                if c == "\\" and i + 1 < n:
                    i += 2
                    continue
                i += 1
                if c == quote:
                    break
            tokens.append(text[start:i])
            continue
        if ch in " \t\r\n\f":
            j = i + 1
            while j < n and text[j] in " \t\r\n\f":
                j += 1
            _push_space()
            i = j
            continue
        tokens.append(ch)
        i += 1
    skip = "{};,"
    out: list[str] = []
    for idx, tok in enumerate(tokens):
        if tok == " ":
            prev = out[-1] if out else ""
            nxt = tokens[idx + 1] if idx + 1 < len(tokens) else ""
            if not prev or (len(prev) == 1 and prev in skip):
                continue
            if not nxt or (len(nxt) == 1 and nxt in skip):
                continue
            out.append(" ")
        else:
            # Drop a statement-terminating semicolon immediately before "}" at
            # the token level, so quoted strings such as "foo;}bar" and
            # content:"http://a/*b*/c" are never altered by a global replace.
            if tok == "}" and out and out[-1] == ";":
                out.pop()
            out.append(tok)
    compact = "".join(out).strip()
    return compact + ("\n" if compact else "")


def _asset_output_bytes(name: str) -> bytes:
    src = STATIC_DIR / name
    if not src.is_file():
        src = STATIC_DIR / "jobs" / name
    raw = src.read_bytes()
    if name == "site.css":
        return _css_minify(raw.decode("utf-8")).encode("utf-8")
    return raw


def asset_url(path: str) -> str:
    name = path.rsplit("/", 1)[-1]
    version = ASSET_HASH_CACHE.get(name)
    if not version:
        digest = hashlib.sha256(_asset_output_bytes(name)).hexdigest()[:8]
        ASSET_HASH_CACHE[name] = digest
        version = digest
    return f"{path}?v={version}"


def render_shell(
    url_path: str,
    title: str,
    description: str,
    body: str,
    *,
    current: str = "",
    jsonld_nodes: list[dict] | None = None,
    needs_js: bool = False,
    extra_scripts: list[str] | None = None,
    noindex: bool = False,
    alternate_feed: bool = False,
    body_class: str = "",
) -> str:
    canonical = SITE_URL + url_path
    graph: list[dict] = []
    if jsonld_nodes:
        graph.extend(jsonld_nodes)
    else:
        graph.append(webpage_node(url_path, title, description))
    # Self-contained entity graph on every page: publisher/isPartOf @id
    # references must resolve to Organization/WebSite nodes in the same graph.
    present_ids = {node.get("@id") for node in graph}
    graph = [node for node in organization_nodes() if node["@id"] not in present_ids] + graph
    ld = jsonld_graph(graph)
    robots = '\n  <meta name="robots" content="noindex,follow">' if noindex else ""
    feed = '\n  <link rel="alternate" type="application/atom+xml" title="Compact Index verified changes" href="/changes/feed.xml">' if alternate_feed else ""
    js = ""
    # Dependency scripts (e.g. /assets/jobs-validity.js) load before checker.js
    # so the checker's live jobs trust check always finds the shared core.
    for src in (extra_scripts or []):
        js += f'\n  <script src="{esc(asset_url(src))}" defer></script>'
    # V2-UX-NAV-FILTERS: only pages with a filter toolbar, page TOC or jump bar
    # load the tiny progressive-enhancement script (the home page never does).
    if 'class="table-toolbar"' in body or 'class="page-toc-rail"' in body or 'class="page-jump-bar"' in body:
        js += f'\n  <script src="{asset_url("/assets/explore.js")}" defer></script>'
    if needs_js:
        # Wave 2: plain deferred script after dependency scripts (jobs-validity.js)
        # so checker.js always runs in document order; no idle-callback injection.
        js += f'\n  <script src="{asset_url("/assets/checker.js")}" defer></script>'
    body_cls = f' class="{body_class}"' if body_class else ""
    return f"""<!DOCTYPE html>
<html lang="en-US" class="no-js">
<head>
  <meta charset="utf-8">
  <script src="{asset_url("/assets/no-js.js")}"></script>
  <meta name="referrer" content="strict-origin-when-cross-origin">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{esc(title)}</title>
  <meta name="description" content="{esc(description)}">
  <link rel="canonical" href="{canonical}">{robots}{feed}
  <meta property="og:type" content="website">
  <meta property="og:site_name" content="{esc(BRAND)}">
  <meta property="og:title" content="{esc(title)}">
  <meta property="og:description" content="{esc(description)}">
  <meta property="og:url" content="{canonical}">
  <meta property="og:locale" content="en_US">
  <meta property="og:image" content="{SITE_URL}/assets/og-default.png">
  <meta property="og:image:width" content="1200">
  <meta property="og:image:height" content="630">
  <meta name="twitter:card" content="summary_large_image">
  <meta name="twitter:title" content="{esc(title)}">
  <meta name="twitter:description" content="{esc(description)}">
  <meta name="twitter:image" content="{SITE_URL}/assets/og-default.png">
  <meta name="theme-color" content="#0c2527">
  <link rel="icon" type="image/svg+xml" href="/assets/favicon.svg">
  <link rel="preload" as="font" type="font/woff2" href="/assets/fonts/newsreader-latin.woff2" crossorigin>
  <link rel="preload" as="font" type="font/woff2" href="/assets/fonts/plus-jakarta-sans-latin.woff2" crossorigin>
  <link rel="stylesheet" href="{asset_url("/assets/site.css")}">
  <script src="{asset_url("/assets/nav.js")}" defer></script>
  <script src="{asset_url("/assets/funnel.js")}" defer></script>{js}
  {ld}
</head>
<body{body_cls}>
{site_header(current)}
<main id="main-content">
{body}
</main>
{site_footer()}
</body>
</html>
"""


_WRITTEN_OUTPUTS: set[str] = set()


def _mark_written(path: Path) -> Path:
    _WRITTEN_OUTPUTS.add(str(Path(path).resolve()))
    return path


def _prune_stale_outputs() -> None:
    """Remove files in DIST that this build did not write (mode switches etc.).

    Replaces a full recursive wipe so a clean build never mass-deletes files.
    """
    if not DIST.is_dir():
        return
    keep = _WRITTEN_OUTPUTS
    for root, dirs, files in os.walk(DIST, topdown=False):
        for name in files:
            p = Path(root) / name
            if str(p.resolve()) not in keep:
                p.unlink()
        for name in dirs:
            d = Path(root) / name
            try:
                d.rmdir()
            except OSError:
                pass


def write_page(url_path: str, html_text: str, *, priority: str = "0.6", changefreq: str = "weekly", indexable: bool = True, lastmod: str | None = None) -> None:
    if url_path == "/":
        rel = Path("index.html")
    elif url_path.endswith("/"):
        rel = Path(url_path.strip("/")) / "index.html"
    else:
        rel = Path(url_path.lstrip("/"))
    target = DIST / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(html_text, encoding="utf-8")
    _mark_written(target)
    BUILD_STATS["html"] += 1
    if indexable and url_path != "/404.html":
        SITEMAP_ENTRIES.append({"url": SITE_URL + url_path, "path": url_path, "file": str(rel).replace("\\", "/"), "priority": priority, "changefreq": changefreq, "lastmod": lastmod or ""})


def toc_list_html(items: list[tuple[str, str]]) -> str:
    return "".join(f'<li><a href="#{esc(anchor)}">{esc(label)}</a></li>' for anchor, label in items)


def page_toc_rail(items: list[tuple[str, str]]) -> str:
    return f"""
  <aside class="page-toc-rail">
    <nav class="page-toc" aria-label="On this page">
      <h2 class="page-toc-title">On this page</h2>
      <ul>{toc_list_html(items)}</ul>
    </nav>
  </aside>"""


def page_toc_mobile(items: list[tuple[str, str]]) -> str:
    return f"""
    <details class="page-toc-mobile">
      <summary>On this page · Jump to section</summary>
      <nav aria-label="On this page">
        <ul>{toc_list_html(items)}</ul>
      </nav>
    </details>"""


def toc_shell(items: list[tuple[str, str]], content: str) -> str:
    return f"""
<div class="wrap page-toc-shell">
  {page_toc_rail(items)}
  <div class="page-toc-body">{page_toc_mobile(items)}
{content}
  </div>
</div>"""


def breadcrumbs(crumbs: list[tuple[str, str | None]]) -> str:
    items = []
    for i, (name, href) in enumerate(crumbs):
        if i:
            items.append('<span class="sep" aria-hidden="true">/</span>')
        if href:
            items.append(f'<a href="{href}">{esc(name)}</a>')
        else:
            items.append(f'<span aria-current="page">{esc(name)}</span>')
    return f'<nav class="breadcrumbs" aria-label="Breadcrumb">{"".join(items)}</nav>'


def checker_form(prefix: str = "home") -> str:
    compact_opts = '<option value="">Select a compact...</option>' + "".join(
        f'<option value="{c["slug"]}">{esc(c["profession"])} &mdash; {esc(c["short_name"])}'
        + ("" if compact_name_has_duplicate_short(c) else f' ({esc(c["name"])})')
        + '</option>'
        for c in COMPACTS
    )
    home_opts = '<option value="">Select your home state...</option>' + "".join(
        f'<option value="{s["code"]}">{esc(s["name"])}</option>'
        for s in sorted(STATES, key=lambda x: x["name"])
    )
    target_opts = '<option value="">Select a target state...</option>' + "".join(
        f'<option value="{s["code"]}">{esc(s["name"])}</option>'
        for s in sorted(STATES, key=lambda x: x["name"])
    )
    presets = [
        ("tx-ca-nursing", "Example: TX &rarr; CA Nursing"),
        ("tx-fl-nursing", "Example: TX &rarr; FL Nursing"),
        ("ny-fl-psypact", "Example: NY &rarr; FL PSYPACT"),
        ("tx-co-counseling", "Example: TX &rarr; CO Counseling"),
        ("ca-tx-medicine", "Example: CA &rarr; TX Medicine"),
        ("oh-fl-social-work", "Example: OH &rarr; FL Social Work"),
    ]

    def preset_btn(pid: str, label: str) -> str:
        return f'<button type="button" class="preset-btn" data-preset="{pid}" aria-pressed="false">{label}</button>'

    first_presets = "".join(preset_btn(pid, label) for pid, label in presets[:2])
    extra_presets = "".join(preset_btn(pid, label) for pid, label in presets[2:])
    return f"""
<form class="checker-form" data-checker action="/tools/checker/" method="get">
  <div class="field">
    <label for="{prefix}-compact">Profession &amp; compact</label>
    <select id="{prefix}-compact" name="compact" data-checker-compact>{compact_opts}</select>
  </div>
  <div class="field-row">
    <div class="field">
      <label for="{prefix}-home" data-checker-home-label>State where you hold a license</label>
      <select id="{prefix}-home" name="home" data-checker-home aria-describedby="{prefix}-home-hint">{home_opts}</select>
    </div>
    <div class="field">
      <label for="{prefix}-target">Target state</label>
      <select id="{prefix}-target" name="target" data-checker-target>{target_opts}</select>
    </div>
  </div>
  <p class="field-hint field-hint-row" id="{prefix}-home-hint" data-checker-home-hint>Your license state is where you hold an active license. For the NLC, this is your primary residence state. Under the NLC, your primary state of residence determines eligibility, and a single-state RN license is not the same as an NLC multistate license.</p>
  <div class="field nlc-license-field" data-checker-nlc-license hidden>
    <label for="{prefix}-nlc-license" data-checker-nlc-license-label>Do you hold an active NLC multistate license issued by your primary state of residence?</label>
    <select id="{prefix}-nlc-license" data-checker-nlc-license-select aria-describedby="{prefix}-nlc-license-hint">
      <option value="">Not sure / just checking compact rules</option>
      <option value="multistate">Yes &mdash; active NLC multistate license</option>
      <option value="single_state">No &mdash; single-state RN license only</option>
    </select>
    <p class="field-hint" id="{prefix}-nlc-license-hint">Optional. This does not change the compact result; it adds a note on single-state RN licenses and NLC multistate licenses.</p>
  </div>
  <div class="form-actions">
    <button class="btn btn-teal" type="submit">Check pathway &rarr;</button>
    <button class="btn btn-ghost reset-btn" type="button" data-checker-reset>Reset</button>
    <span class="form-note">Free to use. No account or email.</span>
  </div>
  <p class="checker-hint" data-checker-hint>Choose a profession, your license state, and a target state to see the pathway.</p>
  <noscript><p class="checker-hint checker-noscript" role="note">JavaScript is off in this browser, so the interactive result cannot be calculated here. The compact status tables and state pages linked from this page remain fully readable; enable JavaScript to run the checker.</p></noscript>
  <div class="checker-result" data-checker-result data-result-type="idle" aria-live="polite" hidden></div>
  <div class="preset-block">
    <span class="preset-label">Try an example</span>
    <div class="preset-row">{first_presets}</div>
    <details class="preset-more">
      <summary>More examples</summary>
      <div class="preset-row preset-row-extra">{extra_presets}</div>
    </details>
  </div>
</form>"""


def checker_jobs_config_script() -> str:
    """Single mode/config source read by checker.js. Empty in off mode.

    The context entry in the checker result is rendered only from this JSON;
    nothing about job listings is emitted for an off build.
    """
    mode = jobs_mode()
    if mode == "off":
        return ""
    cfg: dict = {"mode": mode, "page": JOBS_PAGE_PATH}
    if mode == "sample":
        _samples, meta = load_sample_jobs()
        date_text = _rn_fmt_day(meta.get("sample_date") or "")
        cfg["sampleDate"] = str(meta.get("sample_date") or "")
        cfg["sampleDateText"] = "" if date_text == "Not stated" else date_text
    else:
        cfg["api"] = "/api/jobs/remote-rn"
        cfg["timeoutMs"] = jobs_timeout_ms()
        cfg["ttlHours"] = jobs_ttl_hours()
        cfg["refreshMinutes"] = jobs_refresh_minutes()
    return (
        f'\n<script type="application/json" data-checker-jobs data-jobs-mode="{mode}">'
        f'{_json_for_script(cfg)}</script>'
    )


def context_jobs_label(mode: str) -> str:
    """Consistent mode-aware link wording for every contextual jobs entry."""
    if mode == "sample":
        return "Compare example RN job requirements"
    return "Compare remote RN job requirements"


def nlc_detail_jobs_note(state: dict, status: str, mode: str) -> str:
    """Compact contextual entry for the 51 NLC state records (mode != off)."""
    if mode == "off":
        return ""
    if status == "active":
        lead = f"{state['name']} is an active NLC state. That is a license rule, not an employer hiring decision."
    elif status == "implementing":
        lead = f"{state['name']} has enacted the NLC but is not yet issuing multistate licenses. That status is separate from any employer's hiring requirements."
    elif status == "pending_legislation":
        lead = f"NLC legislation is pending in {state['name']}. Compact status is separate from any employer's hiring requirements."
    else:
        lead = f"{state['name']} is not an NLC state, so the compact pathway does not apply here. Employer postings may still add their own license, residency and schedule conditions."
    return (
        f'<p class="detail-context-jobs" data-jobs-context="detail"><span class="detail-context-label">Remote RN roles</span> '
        f'{esc(lead)} Remote work does not mean a role accepts applicants from every state. '
        f'<a href="{JOBS_PAGE_PATH}">{esc(context_jobs_label(mode))} &rarr;</a> '
        f'<span class="muted">Checking employer requirements is separate from license status.</span></p>'
    )


PAGE_COPY = {}


def set_copy(key: str, title: str, description: str) -> None:
    PAGE_COPY[key] = (title, description)


# ---------------------------------------------------------------------------
# Home page
# ---------------------------------------------------------------------------
def _home_change_row(ch: dict, upcoming: bool = False) -> str:
    comp = COMPACT_BY_SLUG[ch["compact_slug"]]
    upcoming_badge = ' <span class="badge badge-upcoming">Upcoming &middot; Scheduled</span>' if upcoming else ""
    row_cls = "change-row change-row-upcoming" if upcoming else "change-row"
    return f"""
<a class="{row_cls}" href="/changes/#{esc(ch['id'])}">
  <div class="change-date">{fmt_date(ch['date'])}<small>{esc(comp['short_name'])}</small></div>
  <div>
    <h3>{esc(ch['title'])}{upcoming_badge}</h3>
    <p>{esc(ch['summary'])}</p>
  </div>
</a>"""


def _home_jobs_section(mode: str) -> str:
    if mode == "sample":
        samples, meta = load_sample_jobs()
        note = meta.get("note") or "Dated research examples. These roles may have closed."
        if not samples:
            inner = '<div class="jobs-notice is-error" role="status"><strong>Job examples are temporarily unavailable.</strong> The license checker above is unaffected.</div>'
        else:
            cards = "".join(_job_card(j, sample=True, sample_date=meta.get("sample_date", "")) for j in samples)
            inner = f'<div class="job-list">{cards}</div>' + (
                '<p class="jobs-footnote">Research examples from official employer postings, checked on the dates shown. '
                'They are not a live openings count and may have closed. Remote does not mean open nationwide, and '
                '&ldquo;Compact accepted&rdquo; does not confirm you meet the employer&rsquo;s requirements. '
                'Confirm details with the employer and the relevant board.</p>'
            )
        heading_sub = esc(note)
        right_link = f'<a class="home-more" href="{JOBS_PAGE_PATH}">Compare example RN job requirements &rarr;</a>'
    else:
        # P0-01: live mode never embeds job data in static HTML. The container is
        # filled only by /assets/home-jobs.js from the same-origin M5.1.1 API,
        # which re-checks the latest store, revocation ledger and clock on every
        # request. Without JavaScript (or if the script fails) nothing is shown.
        ttl = jobs_ttl_hours()
        inner = f'''
<div class="jobs-live" data-jobs-live data-jobs-api="/api/jobs/remote-rn" data-jobs-ttl-hours="{ttl}" data-jobs-refresh-minutes="{jobs_refresh_minutes()}" data-jobs-timeout-ms="{jobs_timeout_ms()}" data-jobs-max-items="{jobs_max_items()}">
  <noscript><style>.jobs-live .jobs-live-status{{display:none}}</style></noscript>
  <div class="jobs-notice jobs-live-status" data-jobs-live-status data-state="loading" role="status" aria-live="polite">
    <p><strong>Live listings load in your browser.</strong> Each role is shown only after a current validity check.</p>
  </div>
  <noscript>
    <div class="jobs-notice jobs-live-noscript"><strong>Live job summaries need JavaScript.</strong> Listings are shown only after a live validity check, so none are displayed here. The license checker above works without JavaScript.</div>
  </noscript>
  <div class="job-list" data-jobs-live-list></div>
</div>
<p class="jobs-footnote">Each summary shows the date it was last verified. Roles are removed after {ttl} hours or at the employer&rsquo;s stated deadline. Remote does not mean open nationwide, and &ldquo;Compact accepted&rdquo; does not confirm you meet the employer&rsquo;s requirements. Confirm details with the employer and the relevant board. <a href="/tools/checker/?compact=nlc">Check NLC rules</a>.</p>'''
        heading_sub = "Verified remote RN summaries with license wording, residence limits and the date each role was last checked."
        right_link = f'<a class="home-more" href="{JOBS_PAGE_PATH}">Compare all remote RN roles &rarr;</a>'
    return f"""
<section class="home-section home-jobs" id="rn-examples" data-jobs-mode="{mode}" aria-labelledby="rn-jobs-title">
  <div class="wrap">
    <div class="home-section-head">
      <div>
        <p class="home-eyebrow">Remote RN roles</p>
        <h2 id="rn-jobs-title">What does a remote RN job actually require?</h2>
        <p class="home-sub">{heading_sub}</p>
      </div>
      {right_link}
    </div>
    {inner}
  </div>
</section>"""


def page_home() -> str:
    counts = {c["slug"]: counts_for(c["slug"]) for c in COMPACTS}
    total_records = len(RECORDS)
    total_changes = len(CHANGES)
    mode = jobs_mode()

    # H2: compact directory (compact list, not repeated large cards)
    dir_rows = []
    for c in COMPACTS:
        slug = c["slug"]
        ctr = counts[slug]
        total = sum(ctr.values())
        segs = "".join(
            f'<span class="seg-{s}" style="flex:{ctr[s]} 1 0"></span>'
            for s in STATUS_ORDER if ctr[s] > 0
        )
        dir_rows.append(f"""
<li class="dir-item">
  <a class="dir-row" href="/compacts/{slug}/">
    <span class="dir-abbr"><img class="compact-icon" src="/assets/diagrams/compact-{slug}.svg" width="22" height="22" loading="lazy" decoding="async" alt="">{esc(c['short_name'])}</span>
    <span class="dir-main">
      <span class="dir-name">{esc(c['profession'])}</span>
      <span class="dir-compact">{esc(c['name'])} &middot; Official total {esc(official_total_card_text(c))}</span>
    </span>
    <span class="dir-stats">
      <span class="stacked-bar" aria-hidden="true">{segs}</span>
      <span class="dir-counts">
        <span><b>{ctr['active']}</b> Active</span>
        <span><b>{ctr['implementing']}</b> Implementing</span>
        <span><b>{ctr['pending_legislation']}</b> Pending</span>
        <span><b>{ctr['not_member']}</b> Not a member</span>
      </span>
    </span>
    <span class="dir-action">Open profile &rarr;</span>
  </a>
</li>""")

    state_links = "".join(
        f'<li><a class="state-dir-link" href="/states/{s["slug"]}/">{esc(s["name"])}</a></li>'
        for s in sorted(STATES, key=lambda x: x["name"])
    )
    compact_links = "".join(
        (
            f'<li><a href="/compacts/{c["slug"]}/"><b>{esc(c["name"])}</b> &rarr;</a></li>'
            if c["short_name"].strip().lower() == c["name"].strip().lower()
            else f'<li><a href="/compacts/{c["slug"]}/"><b>{esc(c["short_name"])}</b> {esc(c["name"])} &rarr;</a></li>'
        )
        for c in COMPACTS
    )

    # H4: remote RN block (hidden entirely when mode is off)
    jobs_section = _home_jobs_section(mode) if mode != "off" else ""

    rn_entry = ""
    if mode != "off":
        rn_label = "Compare example RN job requirements" if mode == "sample" else "Explore remote RN jobs"
        rn_entry = f"""
      <div class="home-rn-entry">
        <a class="home-rn-link" href="{JOBS_PAGE_PATH}">{rn_label} &rarr;</a>
        <p>Compare license wording, shifts and experience before you apply.</p>
      </div>"""
    hero_grid_class = "wrap home-hero-grid has-rn" if mode != "off" else "wrap home-hero-grid"

    # H5: licensing changes (recent confirmed + upcoming kept separate)
    confirmed_changes = sorted(
        [ch for ch in CHANGES if ch["date"] <= DATA_AS_OF], key=lambda x: x["date"], reverse=True
    )[:3]
    upcoming_changes = sorted([ch for ch in CHANGES if ch["date"] > DATA_AS_OF], key=lambda x: x["date"])
    change_rows = "".join(_home_change_row(ch) for ch in confirmed_changes)
    if upcoming_changes:
        change_rows += '<p class="change-group-label">Upcoming &middot; scheduled</p>'
        change_rows += "".join(_home_change_row(ch, upcoming=True) for ch in upcoming_changes)

    faqs = [
        (
            "What does Active, Implementing, Pending, or Not a member mean?",
            "Active means the compact is in force and the state is issuing or accepting the compact license, privilege, or authorization. Implementing means the legislature has enacted the compact, but the state is not yet issuing or accepting compact authority. Pending legislation means a bill has been introduced and the state is not a member yet. Not a member means the compact pathway does not apply in that state.",
        ),
        (
            "What is the difference between my license state, residence state, and the state where I practice?",
            "Your license state is where you hold a professional license. Your residence state is where you live, which can matter for compacts such as the NLC. The state where you practice (or where patients are located for telehealth) is the state whose rules apply to the service. Compact Index tracks compact status by state; it does not determine your personal eligibility.",
        ),
        (
            "Does a compact let me practice in every member state?",
            "Not automatically. Each compact has its own rules. For example, the Nurse Licensure Compact uses a multistate license tied to your primary residence state, while other compacts require a separate privilege or authorization for the target state. Check the specific compact page and the official commission source before you practice.",
        ),
        (
            "How current is the data, and where is the official source?",
            f"All six compacts were checked against official commission sources on {fmt_date_long()}. Every state record links to the official source and the exact excerpt used for its status, with the date it was verified. Each compact page and state profile shows the same source links.",
        ),
        (
            "How do I report an error or a change?",
            "Email support@compactindex.com or use the corrections page. Include the state, compact and official source if you have it. Reports are reviewed against the official commission or state board before a record is changed.",
        ),
        (
            "Is a compact the same as licensure by endorsement or state-to-state license reciprocity?",
            "No. A licensure compact is a formal agreement among participating states that creates a shared multistate license, privilege or authorization for eligible licensees. Licensure by endorsement is a separate application to one state board, which reviews your existing license and qualifications before deciding whether to issue its own license. State-to-state license reciprocity is a broad term for when a board recognizes an out-of-state license or credentials, and everyday nursing license reciprocity can mean either the NLC multistate license or a board's endorsement route. Check the specific board's rules; a compact does not apply in a non-member state.",
        ),
    ]
    if mode != "off":
        faqs.insert(
            3,
            (
                "What do the remote RN job labels mean?",
                "Job summaries describe how an employer posting describes the role. Compact accepted means the posting mentions a multistate or compact license as an option; it does not confirm you qualify. Remote describes the work arrangement, not a guarantee that the employer accepts applicants from every state. Always confirm with the employer and the relevant board.",
            ),
        )
    faq_html = "".join(
        f'<details class="faq-item"><summary><h3>{esc(q)}</h3></summary><p>{esc(a)}</p></details>'
        for q, a in faqs
    )

    home_playbook_line = (
        "The $39 one-time State-to-State Licensure Playbook is available now. Change tracking stays free through the verified changes page and Atom feed."
        if checkout_urls().get("playbook") else
        "The $39 one-time State-to-State Licensure Playbook maps verified state licensing routes, fee order and checklists. Change tracking stays free through the verified changes page and Atom feed."
    )
    body = f"""
<section class="home-hero" aria-labelledby="home-title">
  <div class="{hero_grid_class}">
    <div class="home-hero-copy">
      <h1 id="home-title">Check your path to practice in another state.</h1>
      <p class="home-lede">Compare six health-profession compacts across 50 states and DC, with the official source and next step.</p>
    </div>{rn_entry}
    <div class="checker-card home-checker">
      <div class="checker-card-head">
        <h2>Check a licensing pathway</h2>
      </div>
      {checker_form("home")}{checker_jobs_config_script()}
    </div>
    <div class="home-hero-meta">
      <p class="home-trust">Confirm your requirements with the relevant board before you practice.</p>
      <ul class="home-proof">
        <li>{total_records} state-by-state records</li>
        <li>Exact source quotes with dates</li>
        <li>{total_changes} tracked policy changes</li>
      </ul>
    </div>
  </div>
</section>

<section class="home-section" id="professions" aria-labelledby="professions-title">
  <div class="wrap">
    <div class="home-section-head">
      <div>
        <p class="home-eyebrow">Licensing library</p>
        <h2 id="professions-title">Explore licensing by profession</h2>
        <p>Current status for the six interstate compacts. Open a compact for state-by-state rules, fees and official sources.</p>
      </div>
      <a class="home-more" href="/compacts/">Compare all six compacts &rarr;</a>
    </div>
    <p class="library-stats"><b>6</b> compacts &middot; <b>51</b> U.S. jurisdictions &middot; <b>{total_records}</b> verified state-compact records &middot; <b>{total_changes}</b> verified changes &middot; checked <b>{fmt_date_long()}</b></p>
    <ul class="dir-list">{''.join(dir_rows)}</ul>
    <div class="dir-foot">
      <div class="dir-legend" aria-label="Status legend">
        <span class="legend-item"><span class="legend-swatch sw-active"></span> Active</span>
        <span class="legend-item"><span class="legend-swatch sw-implementing"></span> Implementing</span>
        <span class="legend-item"><span class="legend-swatch sw-pending_legislation"></span> Pending legislation</span>
        <span class="legend-item"><span class="legend-swatch sw-not_member"></span> Not a member</span>
      </div>
      <p class="dir-note">Counts cover the 50 states and DC. Official totals may also include territories, shown on each compact page.</p>
    </div>
  </div>
</section>

<section class="home-section home-section-alt" id="explore" aria-labelledby="explore-title">
  <div class="wrap">
    <div class="home-section-head">
      <div>
        <p class="home-eyebrow">States &amp; professions</p>
        <h2 id="explore-title">Start from a state or a compact</h2>
        <p>Know where you want to practice? Open a state profile to see all six compacts and the state board route. Know the profession? Open the compact page for state rules and official sources.</p>
      </div>
    </div>
    <div class="explore-grid">
      <div class="explore-panel">
        <div class="explore-panel-head">
          <h3>By state</h3>
          <a href="/states/">All state profiles &rarr;</a>
        </div>
        <ul class="state-directory">{state_links}</ul>
      </div>
      <div class="explore-panel">
        <div class="explore-panel-head">
          <h3>By compact</h3>
          <a href="/compacts/">All compacts &rarr;</a>
        </div>
        <ul class="compact-link-list">{compact_links}</ul>
        <div class="explore-actions">
          <a class="btn btn-teal" href="/tools/checker/">Open the full checker &rarr;</a>
          <a class="text-link" href="/method/">How official sources are checked</a>
        </div>
      </div>
    </div>
  </div>
</section>
{jobs_section}

<section class="home-section" id="changes" aria-labelledby="changes-title">
  <div class="wrap">
    <div class="home-section-head">
      <div>
        <p class="home-eyebrow">Policy updates</p>
        <h2 id="changes-title">Licensing changes</h2>
        <p>Enactments, effective dates and live launches, each tied to a dated official source and exact quote. Upcoming dates are shown separately.</p>
      </div>
      <a class="home-more" href="/changes/">View all {total_changes} changes &rarr;</a>
    </div>
    <div class="change-list">{change_rows}</div>
  </div>
</section>

<section class="home-section home-section-alt" id="guides" aria-labelledby="guides-title">
  <div class="wrap guide-method-grid">
    <article class="guide-card">
      <p class="home-eyebrow">Free state guide</p>
      <h2 id="guides-title">Applying for a California RN license?</h2>
      <p>California is not an NLC state. If you hold an RN license in another state, use the free <a href="/guides/california-rn-endorsement/">California RN license by endorsement checklist</a> for the official BRN steps, the $350 application fee, fingerprint options and the proof to keep before paying.</p>
      <p class="guide-link"><a href="/guides/california-rn-endorsement/">Open the California RN guide &rarr;</a></p>
    </article>
    <article class="method-card">
      <p class="home-eyebrow">Method &amp; data</p>
      <h2>How these answers are verified</h2>
      <p>Every status is checked against the compact commission or state board and stored with the exact quote and the date it was verified.</p>
      <ul class="link-list">
        <li><a href="/method/">Method &amp; official sources &rarr;</a></li>
        <li><a href="/dataset/">Open dataset &amp; downloads &rarr;</a></li>
        <li><a href="/terms/#corrections">Report a correction &rarr;</a></li>
      </ul>
    </article>
  </div>
</section>

<section class="home-section" id="playbook" aria-labelledby="playbook-title">
  <div class="wrap product-grid">
    <div class="product-copy">
      <p class="home-eyebrow">Playbook</p>
      <h2 id="playbook-title">Take your licensing checklist offline.</h2>
      <p>{home_playbook_line}</p>
      <ul class="product-points">
        <li>One-time $39 purchase. No subscription, no auto-renewal.</li>
        <li>Downloadable checklist of verified routes, fees and documents to keep.</li>
        <li>License checks, official sources and policy updates stay free.</li>
      </ul>
    </div>
    <div class="product-panel">
      <div class="product-price"><span class="product-amount">$39</span><span class="product-billing">one-time</span></div>
      <p class="product-desc">State-to-State Licensure Playbook &mdash; a practical planning guide for moving a license to another state.</p>
      {cta_link("playbook", "Get the Playbook — $39", "See pricing", "btn btn-primary")}
      <a class="product-secondary" href="/pricing/">See what is included &rarr;</a>
      {purchase_disclaimer_html()}
    </div>
  </div>
</section>

<section class="home-section home-section-alt" id="faq" aria-labelledby="faq-title">
  <div class="wrap">
    <div class="home-section-head">
      <div>
        <p class="home-eyebrow">Questions</p>
        <h2 id="faq-title">Questions before you apply</h2>
      </div>
    </div>
    <div class="faq-list home-faq">{faq_html}</div>
  </div>
</section>

<section class="home-section home-trust-section" aria-labelledby="trust-title">
  <div class="wrap">
    <div class="trust-panel">
      <p class="home-eyebrow">Scope &amp; limits</p>
      <h2 id="trust-title">Rules, employer requirements and fees are different things.</h2>
      <p>{esc(CANONICAL_DEFINITION)}</p>
      <p>Compact authority is not the same as state-to-state license reciprocity or licensure by endorsement: a compact creates a shared multistate pathway among member states, licensure by endorsement is a separate state-board application, and nursing license reciprocity in everyday use can refer to either the NLC multistate license or a board endorsement process.</p>
      <p>Compact Index is an independent information service. It is not a government agency, licensing board, compact commission, or employer. Final licensure decisions rest with the official state board or commission, and hiring decisions rest with the employer.</p>
      <p class="trust-links"><a href="/method/">Read the method</a> &middot; <a href="/terms/#corrections">Report an error</a> &middot; <a href="/terms/#about">About &amp; independence</a> &middot; <a href="mailto:{esc(SUPPORT_EMAIL)}">{esc(SUPPORT_EMAIL)}</a></p>
    </div>
  </div>
</section>
"""
    title = "U.S. Licensure Compact Checker — Compare Six Health Profession Compacts | Compact Index"
    desc = "Check whether six U.S. health-profession licensure compacts connect your license state and target state. Official-source status, exact quotes and next steps."
    nodes = organization_nodes() + [
        webpage_node("/", title, desc),
        faq_node("/", faqs),
    ]
    extra_scripts = ["/assets/jobs-validity.js", "/assets/home-jobs.js"] if mode == "live" else None
    return render_shell("/", title, desc, body, current="", jsonld_nodes=nodes, needs_js=True, extra_scripts=extra_scripts, body_class="page-home")


# ---------------------------------------------------------------------------
# Compact pages
# ---------------------------------------------------------------------------
def compact_cards_grid(exclude_slug: str | None = None) -> str:
    cards = []
    for c in COMPACTS:
        if exclude_slug and c["slug"] == exclude_slug:
            continue
        ctr = counts_for(c["slug"])
        pill = '<span class="status-pill is-implementing">Implementing only</span>' if c["compact_operational_status"] == "implementing" else '<span class="status-pill">Active</span>'
        cards.append(f"""
<a class="compact-card card{' is-implementing' if c['compact_operational_status'] == 'implementing' else ''}" href="/compacts/{c['slug']}/">
  <div class="compact-card-top"><span class="compact-abbr">{esc(c['short_name'])}</span>{pill}</div>
  <h3>{esc(c['name'])}</h3>
  <p class="profession">{esc(c['profession'])} &middot; Official total {c['official_member_total']}</p>
  <div class="mini-counts">
    <div class="mini-count c-active"><b>{ctr['active']}</b><span>Active</span></div>
    <div class="mini-count c-implementing"><b>{ctr['implementing']}</b><span>Implementing</span></div>
    <div class="mini-count c-pending"><b>{ctr['pending_legislation']}</b><span>Pending</span></div>
    <div class="mini-count"><b>{ctr['not_member']}</b><span>Not a member</span></div>
  </div>
  <div class="compact-card-foot"><span>Verified {fmt_date_long()}</span><span class="go">Open profile &rarr;</span></div>
</a>""")
    return "".join(cards)


def page_compacts_index() -> str:
    rows = []
    for c in COMPACTS:
        ctr = counts_for(c["slug"])
        op = "Active" if c["compact_operational_status"] == "active" else "Implementing only"
        op_cls = "badge badge-active" if c["compact_operational_status"] == "active" else "badge badge-implementing"
        rows.append(f"""
<tr>
  <td><strong><a href="/compacts/{c['slug']}/" style="text-decoration:none;color:var(--ink);">{esc(c['name'])}</a></strong><small style="display:block;color:var(--muted);font-weight:700;">{esc(c['short_name'])}</small></td>
  <td>{esc(c['profession'])}</td>
  <td><span class="{op_cls}">{op}</span></td>
  <td class="date-cell">{ctr['active']}</td>
  <td class="date-cell">{ctr['implementing']}</td>
  <td class="date-cell">{ctr['pending_legislation']}</td>
  <td class="date-cell">{ctr['not_member']}</td>
  <td class="date-cell"><strong>{c['official_member_total']}</strong></td>
  <td><a class="source-link" href="/compacts/{c['slug']}/">Open &rarr;</a></td>
</tr>""")
    body = f"""
<section class="page-hero">
  <div class="wrap">
    {breadcrumbs([('Home', '/'), ('Compacts', None)])}
    <span class="eyebrow">Compact library</span>
    <h1>Six compacts. One verified standard.</h1>
    <p class="lead">Compact Index covers the six health-profession compacts that matter for cross-state practice. Compare operating status, counts, official totals and territory notes at a glance, then open a compact for its 51-jurisdiction map and full table.</p>
    <div class="hero-meta">
      <span class="meta-pill"><b>306</b> state-compact records</span>
      <span class="meta-pill">Verified <b>{fmt_date_long()}</b></span>
      <span class="meta-pill">50 states + DC</span>
    </div>
  </div>
</section>

<section class="section">
  <div class="wrap">
    <div class="table-panel">
      <div class="table-wrap-head">
        <div><h2>Operating status at a glance</h2><p>Counts below use the 51-jurisdiction matrix. Official totals can include territories; see each compact page.</p></div>
        <span class="table-count"><b>6</b> compacts</span>
      </div>
      <div class="table-scroll">
        <table class="data-table">
          <thead><tr><th>Compact</th><th>Profession</th><th>Operating status</th><th>Active</th><th>Implementing</th><th>Pending</th><th>Not a member</th><th>Official total</th><th>Profile</th></tr></thead>
          <tbody>{''.join(rows)}</tbody>
        </table>
      </div>
      <p class="table-footnote"><strong>Reading the totals:</strong> “Official total” is the commission's published count, which may include territories outside the 50 states and DC. Each compact page explains the reconciliation in plain numbers.</p>
    </div>
    <p class="small muted" style="margin:12px 0 0;">Prefer starting from a jurisdiction? <a href="/states/">Browse all 51 state profiles</a> to compare all six compacts for one state.</p>
  </div>
</section>

<section class="section section-rule">
  <div class="wrap">
    <div class="section-head">
      <div><span class="eyebrow">Jump in</span><h2>Explore each compact</h2></div>
    </div>
    <div class="cards-3">{compact_cards_grid()}</div>
  </div>
</section>
"""
    title = "All Six U.S. Health Licensure Compacts Compared | Compact Index"
    desc = "Compare NLC, PSYPACT, Counseling Compact, Social Work Compact, PT Compact and IMLC: operating status, active states, implementing states and official totals."
    nodes = [
        webpage_node("/compacts/", title, desc),
        breadcrumb_node("/compacts/", [("Home", "/"), ("Compacts", "/compacts/")]),
        {
            "@type": "ItemList",
            "@id": SITE_URL + "/compacts/#list",
            "name": "Six U.S. health profession licensure compacts",
            "itemListElement": [
                {"@type": "ListItem", "position": i, "name": c["name"], "url": SITE_URL + f"/compacts/{c['slug']}/"}
                for i, c in enumerate(COMPACTS, 1)
            ],
        },
    ]
    return render_shell("/compacts/", title, desc, body, current="compacts", jsonld_nodes=nodes)


def fee_boxes(comp: dict) -> str:
    cf = comp["commission_fees"]
    boxes = []
    if cf.get("application_fee_usd") is not None or "application_fee_usd" in cf:
        boxes.append(("Application fee", fmt_fee(cf.get("application_fee_usd"))))
    if "annual_renewal_usd" in cf:
        boxes.append(("Annual renewal", fmt_fee(cf.get("annual_renewal_usd"))))
    if "privilege_fee_usd" in cf:
        boxes.append(("Privilege fee", fmt_fee(cf.get("privilege_fee_usd"))))
    if cf.get("administrative_fee_usd") is not None:
        boxes.append(("Administrative fee", fmt_fee(cf["administrative_fee_usd"])))
    if cf.get("commission_privilege_fee_usd") is not None:
        boxes.append(("Commission fee", fmt_fee(cf["commission_privilege_fee_usd"])))
    if cf.get("live_state_total_fee_range_usd"):
        boxes.append(("Live-state range", fmt_money_range(cf["live_state_total_fee_range_usd"])))
    html_parts = []
    for label, value in boxes:
        cls = "fee-value" + (" not-published" if value == "Not published" else "")
        html_parts.append(f'<div class="fee-box"><div class="fee-label">{esc(label)}</div><div class="{cls}">{esc(value)}</div></div>')
    return "".join(html_parts)


def correction_link() -> str:
    return '<a class="correction-link" href="/terms/#corrections">Report a correction</a>'


def correction_hint() -> str:
    """Plain-text pointer used inside <main>; the footer keeps the real link."""
    return '<span class="correction-hint">To report a data error, use the correction link in the footer.</span>'


def quote_block(quote: str, source_url: str, checked_at: str, label: str = "Official source excerpt", *, small: bool = False, code: bool = False) -> str:
    quote_cls = "quote-block" + (" small" if small else "") + (" code-quote" if code else "")
    resolved_url = reader_source_url(source_url, fee=("fee" in (label or "").lower()))
    return f"""
<div class="{quote_cls}">
  <p class="quote-text">{esc(quote)}</p>
  <div class="quote-meta">
    <span>{esc(label)}</span>
    <span>Checked {fmt_date(checked_at)}</span>
    <a href="{esc(resolved_url)}" target="_blank" rel="noopener">{esc(source_domain(resolved_url))} &nearr;</a>
    {correction_hint()}
  </div>
</div>"""


# Video embeds: user-confirmed mapping (seo-pipeline 02_video_embed.py); data in data/videos.json
_videos_cfg = json.loads((DATA_DIR / "videos.json").read_text(encoding="utf-8"))
VIDEO_EMBEDS = {
    e["page"]: (e["video_id"], e["title"], e["upload_date"])
    for e in _videos_cfg["embeds"]
}
VIDEO_META = {e["page"]: e for e in _videos_cfg["embeds"]}
YOUTUBE_CHANNEL_URL = _videos_cfg.get("channel_url", "https://www.youtube.com/@CompactIndex")


def video_embed_html(url_path: str) -> str:
    v = VIDEO_EMBEDS.get(url_path)
    if not v:
        return ""
    vid, title, _date = v
    thumb = VIDEO_META.get(url_path, {}).get("thumbnail", f"/assets/video-thumbs/{vid}.webp")
    # Click-to-load placeholder: no <iframe> (and therefore no request to
    # youtube-nocookie.com / Google) exists in the initial HTML. The button
    # carries the embed URL as data; nav.js mounts the iframe only on click.
    return f"""
<section class="section section-tight" id="video">
  <div class="wrap">
    <div class="panel content-block">
      <span class="eyebrow">Watch</span>
      <h2>{esc(title)}</h2>
      <div class="video-embed video-placeholder" data-video-placeholder>
        <div class="video-placeholder-card">
          <img class="video-placeholder-thumb" src="{esc(thumb)}" alt="{esc(title)}" width="1280" height="720" loading="lazy" decoding="async">
          <p class="video-placeholder-note">Optional video: clicking the button loads the video from YouTube (youtube-nocookie.com) and sends a network request to Google/YouTube.</p>
          <button type="button" class="btn btn-outline video-load-btn" data-video-load data-embed-src="https://www.youtube-nocookie.com/embed/{vid}" data-video-title="{esc(title)}">Load YouTube video</button>
        </div>
      </div>
      <p class="small muted" style="margin:12px 0 0;">Video summary from the <a href="{esc(YOUTUBE_CHANNEL_URL)}" target="_blank" rel="noopener">Compact Index YouTube channel</a>. The written record on this page, checked against official sources, remains the reference.</p>
    </div>
  </div>
</section>"""


def video_embed_node(url_path: str):
    v = VIDEO_EMBEDS.get(url_path)
    if not v:
        return None
    vid, title, date = v
    meta = VIDEO_META.get(url_path, {})
    return {
        "@type": "VideoObject",
        "name": title,
        "description": meta.get("description", title),
        "duration": meta.get("duration", ""),
        "thumbnailUrl": f"{SITE_URL}{meta.get('thumbnail', f'/assets/video-thumbs/{vid}.webp')}",
        "publisher": {"@type": "Organization", "name": BRAND, "url": f"{SITE_URL}/"},
        "uploadDate": date,
        "embedUrl": f"https://www.youtube-nocookie.com/embed/{vid}",
        "contentUrl": f"https://www.youtube.com/watch?v={vid}",
        "inLanguage": "en",
    }


def page_compact(slug: str) -> str:
    comp = COMPACT_BY_SLUG[slug]
    ctr = counts_for(slug)
    bluf = bluf_compact(comp)
    rows = {r["state_code"]: r for r in RECORDS if r["compact_slug"] == slug}
    map_svg = build_us_map(comp, rows)

    # Static 51-row table
    trs = []
    for st in STATES:
        rec = rows[st["code"]]
        role = role_label(rec)
        role_html = f'<span class="role-label">{esc(role)}</span>' if role else ""
        src_url = reader_source_url(rec['evidence']['source_url'], slug)
        trs.append(f"""
<tr data-state="{esc(st['name'])}" data-code="{esc(st['code'])}" data-status="{esc(rec['status'])}">
  <td class="state-cell"><a href="/compacts/{slug}/{st['slug']}/">{esc(st['name'])}</a><small>{esc(st['code'])}</small></td>
  <td>{status_badge(rec['status'])}</td>
  <td>{role_html}<span class="cell-note">{esc(rec['note'])}</span></td>
  <td class="date-cell">{fmt_date(rec['enacted_date'])}</td>
  <td class="date-cell">{fmt_date(rec['effective_date'])}</td>
  <td class="fee-cell">{state_fee_display(rec)}</td>
  <td><a class="source-link" href="{esc(src_url)}" target="_blank" rel="noopener">Official source &nearr;</a><span class="source-domain">{esc(source_domain(src_url))}</span></td>
</tr>""")

    # Legend
    legend = "".join(
        f'<span class="legend-item"><span class="legend-swatch sw-{s}"></span>{esc(STATUS_SHORT[s])} ({ctr[s]})</span>'
        for s in STATUS_ORDER
    )

    reqs = []
    for i, req in enumerate(comp["core_requirements"], 1):
        reqs.append(f"""
<li>
  <p class="req-summary">{esc(req['summary'])}</p>
  <p class="req-quote">“{esc(req['verbatim_quote'])}” <a href="{esc(req['source_url'])}" target="_blank" rel="noopener">{esc(source_domain(req['source_url']))} &nearr;</a></p>
</li>""")

    territory_lines = ""
    if comp.get("territory_members"):
        items = []
        for t in comp["territory_members"]:
            role_t = ROLE_LABELS.get(t.get("special_role") or "", "")
            items.append(f"<li><strong>{esc(t['name'])}</strong> — {esc(STATUS_LABEL[t['status']])}{' · ' + esc(role_t) if role_t else ''}</li>")
        territory_lines = '<ul style="margin:8px 0 0;padding-left:18px;">' + "".join(items) + "</ul>"

    implementing_alert = ""
    if comp["compact_operational_status"] == "implementing":
        sw_guide_link = (
            ' <a href="/guides/social-work-compact-2027-timeline/">Read the Social Work Compact 2027 timeline and state routes &rarr;</a>'
            if slug == "social-work" else ""
        )
        implementing_alert = f"""
<div class="callout">
  <div class="callout-mark" aria-hidden="true">!</div>
  <div>
    <h2>Enacted — Not Yet Issuing Multistate Licenses</h2>
    <p>All 35 enacted states have passed the Social Work Licensure Compact, but no state is issuing multistate licenses yet. Treat every enacted state below as implementing, not active. The Commission estimates its data system for completion in Spring 2027.{sw_guide_link}</p>
  </div>
</div>"""

    qas = [
        (f"How many states are active in the {comp['short_name']}?", bluf),
        (
            "What does implementing mean for this compact?",
            "Implementing means the legislature has enacted the compact, but the state is not yet issuing or accepting compact authority. Enacted is not the same as active; only an official commission or board confirmation moves a state into active status.",
        ),
    ]
    if slug == "imlc":
        qas.append((
            "Is imlcc.org the official IMLC website?",
            "No. The Interstate Medical Licensure Compact Commission states that it is not affiliated with imlcc.org and that the only official website is imlcc.com.",
        ))
    if slug == "social-work":
        qas[0] = ("Is the Social Work Licensure Compact issuing multistate licenses?", bluf)

    title = f"{compact_full_label(comp)} States & Rules | Compact Index"
    desc = f"{comp['name']}: {ctr['active']} active, {ctr['implementing']} implementing, {ctr['pending_legislation']} pending, {ctr['not_member']} not a member across 51 jurisdictions. Official map, fees, requirements and exact quotes."
    url_path = f"/compacts/{slug}/"
    compact_jobs_section = ""
    if slug == "nlc" and jobs_mode() != "off":
        compact_jobs_section = f"""
<section class="section section-rule jobs-context-band" id="rn-job-requirements" data-jobs-context="compact">
  <div class="wrap">
    <div class="panel content-block context-panel">
      <span class="eyebrow">Remote RN roles</span>
      <h2>Comparing remote RN roles?</h2>
      <p>Employer job postings can add their own license, residency and schedule requirements on top of NLC rules. Remote work does not mean a role accepts nurses from every state; check the employer&rsquo;s wording and confirm with the employer and the relevant state board.</p>
      <p style="margin-bottom:0;"><a class="chip-link" href="{JOBS_PAGE_PATH}">{esc(context_jobs_label(jobs_mode()))} &rarr;</a> <a class="chip-link" href="/method/#jobs-data">How job listings are checked</a></p>
    </div>
  </div>
</section>"""

    compact_guides_html = ""
    if slug == "nlc":
        compact_guides_html = """
    <div class="panel content-block" style="margin-bottom:16px;">
      <span class="eyebrow">Free licensing guides</span>
      <h2>State RN endorsement guides</h2>
      <p>Step-by-step official-source guides for the large non-NLC and newly enacted states: <a href="/guides/">all six Compact Index guides</a> &middot; <a href="/guides/california-rn-endorsement/">California RN endorsement checklist</a> &middot; <a href="/guides/new-york-rn-endorsement/">New York RN Form 1 guide</a> &middot; <a href="/guides/illinois-rn-license-endorsement/">Illinois RN endorsement guide</a> &middot; <a href="/guides/massachusetts-rn-license-endorsement/">Massachusetts RN reciprocity guide</a>.</p>
    </div>"""
    elif slug == "counseling":
        compact_guides_html = """
    <div class="panel content-block" style="margin-bottom:16px;">
      <span class="eyebrow">Free licensing guide</span>
      <h2>Texas LPC license requirements</h2>
      <p>Texas does not offer licensure by endorsement for LPCs. Read the free <a href="/guides/texas-lpc-license-requirements/">Texas LPC license requirements guide</a> for the BHEC independent application steps, or browse <a href="/guides/">all six Compact Index guides</a>.</p>
    </div>"""
    video_html = video_embed_html(url_path)
    toc_items = [("map", "Map")]
    if video_html:
        toc_items.append(("video", "Video"))
    toc_items += [
        ("states", "All 51 jurisdictions"),
        ("fees", "Official fees"),
        ("overview", "Overview & requirements"),
        ("next-steps", "Next steps"),
    ]
    if compact_jobs_section:
        toc_items.append(("rn-job-requirements", "Remote RN jobs"))
    compact_h1_extra = (
        "" if compact_name_has_duplicate_short(comp)
        else f' <span style="color:var(--teal);">({esc(comp["short_name"])})</span>'
    )
    hero_html = f"""
<section class="page-hero compact-tone">
  <div class="wrap">
    {breadcrumbs([('Home', '/'), ('Compacts', '/compacts/'), (comp['name'], None)])}
    <span class="eyebrow">{esc(comp['profession'])} compact &middot; Verified reference</span>
    <h1>{esc(comp['name'])}{compact_h1_extra}</h1>
    <p class="lead">{esc(bluf)}</p>
    <div class="hero-meta">
      <span class="badge badge-{'active' if comp['compact_operational_status'] == 'active' else 'implementing'} badge-lg">{'Active compact' if comp['compact_operational_status'] == 'active' else 'Implementing only'}</span>
      <span class="meta-pill">Official total <b>{comp['official_member_total']}</b></span>
      <span class="meta-pill">Checked <b>{fmt_date_long()}</b></span>
      <a class="meta-pill" href="{esc(comp['official_home_url'])}" target="_blank" rel="noopener">Official site: <b>{esc(source_domain(comp['official_home_url']))} &nearr;</b></a>
    </div>
    {implementing_alert}
    <div class="stat-row">
      <div class="stat-box s-active"><div class="n">{ctr['active']}</div><div class="l">Active</div></div>
      <div class="stat-box s-implementing"><div class="n">{ctr['implementing']}</div><div class="l">Enacted — not yet issuing</div></div>
      <div class="stat-box s-pending"><div class="n">{ctr['pending_legislation']}</div><div class="l">Pending legislation</div></div>
      <div class="stat-box s-not_member"><div class="n">{ctr['not_member']}</div><div class="l">Not a member</div></div>
      <div class="stat-box s-total"><div class="n">{comp['official_member_total']}</div><div class="l">Official total jurisdictions</div></div>
    </div>
  </div>
</section>"""
    content = f"""
<section class="section section-tight" id="map">
  <div class="wrap">
    <div class="panel map-panel">
      <div class="map-head">
        <div>
          <h2>51-jurisdiction status map</h2>
          <p>Select a state to open its record. Desktop view uses callouts for nine small jurisdictions; narrow screens switch to a legible 51-tile grid.</p>
        </div>
        <div class="map-legend" aria-label="Map legend">{legend}</div>
      </div>
      <div class="map-frame">{map_svg}</div>
      <div class="map-caption">
        <span class="map-caption-desktop">Official status verified {fmt_date_long()}. Alaska and Hawaii are inset; nine small jurisdictions use leader lines.</span>
        <span class="map-caption-mobile">Official status verified {fmt_date_long()}. 51-jurisdiction tile grid: tap a state tile to open its record.</span>
        <span>Color key: active, implementing, pending, not a member.</span>
      </div>
    </div>
  </div>
</section>

{video_html}

<section class="section" id="states" style="padding-top:18px;">
  <div class="wrap">
    <div class="table-panel">
      <div class="table-wrap-head">
        <div>
          <h2>All 51 jurisdictions</h2>
          <p>Server-rendered and readable with JavaScript off. Select a state name for its dedicated record and official excerpt.</p>
        </div>
        <span class="table-count"><b>51</b> rows &middot; checked {DATA_AS_OF}</span>
      </div>
      <div class="table-toolbar" role="search" data-explore="compact" data-target="#jurisdictions-table" aria-label="Filter jurisdictions">
        <div class="filter-chips" role="group" aria-label="Filter by status" data-chip-group="status">
          <button type="button" class="filter-chip is-active" data-chip data-value="all" aria-pressed="true">All (51)</button>
          <button type="button" class="filter-chip" data-chip data-value="active" aria-pressed="false">Active ({ctr['active']})</button>
          <button type="button" class="filter-chip" data-chip data-value="implementing" aria-pressed="false">Implementing ({ctr['implementing']})</button>
          <button type="button" class="filter-chip" data-chip data-value="pending_legislation" aria-pressed="false">Pending ({ctr['pending_legislation']})</button>
          <button type="button" class="filter-chip" data-chip data-value="not_member" aria-pressed="false">Not a member ({ctr['not_member']})</button>
        </div>
        <input type="search" class="toolbar-input" data-filter="search" placeholder="Search state or code (e.g. TX)" aria-label="Search jurisdictions by name or two-letter code" autocomplete="off">
        <label class="toolbar-select"><span>Sort</span>
          <select data-filter="sort" aria-label="Sort jurisdictions">
            <option value="az">State A-Z</option>
            <option value="status">Status</option>
          </select>
        </label>
        <button type="button" class="btn btn-ghost btn-sm filter-reset" data-reset>Reset</button>
        <span class="filter-count" data-filter-count aria-live="polite">Showing 51 of 51 jurisdictions</span>
        <div class="table-empty" data-filter-empty hidden><p><strong>No jurisdictions match these filters.</strong> Try a different search term or reset the filters.</p><button type="button" class="btn btn-ghost btn-sm" data-reset>Reset filters</button></div>
      </div>
      <div class="table-scroll">
        <table class="data-table" id="jurisdictions-table">
          <thead><tr><th>State</th><th>Status</th><th>Special note / role</th><th>Enacted date</th><th>Effective date</th><th>State fee</th><th>Official source</th></tr></thead>
          <tbody>{''.join(trs)}</tbody>
        </table>
      </div>
      <p class="table-footnote"><strong>How to read this table:</strong> “Not published” means the official source checked on {fmt_date_long()} does not state that field for this state. “Enacted — Not Yet Issuing” means legislation has passed but compact authority is not yet available. State fees are shown only when the commission publishes a state-specific amount; territory accounting appears below the fee section. {correction_hint()}</p>
    </div>
  </div>
</section>

<section class="section section-rule" id="fees">
  <div class="wrap two-col">
    <div class="panel content-block">
      <span class="eyebrow">Costs &amp; official definition</span>
      <h2>Official fees</h2>
      <p>{esc(comp['commission_fees']['note'])}</p>
      <div class="fee-grid">{fee_boxes(comp)}</div>
      {quote_block(comp['commission_fees']['verbatim_quote'], comp['commission_fees']['source_url'], comp['commission_fees']['checked_at'], 'Official fee statement', small=True)}
      <div class="official-def" id="overview">
        <h2 style="font-size:24px;margin-top:24px;">What the compact is</h2>
        <div class="definition-box">
          <p class="quote-text">“{esc(comp['summary_quote']['verbatim_quote'])}”</p>
          <div class="quote-meta"><span>Official definition</span><span>Checked {fmt_date(comp['summary_quote']['checked_at'])}</span><a href="{esc(comp['summary_quote']['source_url'])}" target="_blank" rel="noopener">{esc(source_domain(comp['summary_quote']['source_url']))} &nearr;</a></div>
        </div>
      </div>
      <div class="territory-box">
        <h3>Official count reconciliation</h3>
        <p>{esc(comp['territories_note'])}</p>
        {territory_lines}
      </div>
    </div>
    <div class="panel content-block" id="requirements">
      <span class="eyebrow">Eligibility</span>
      <h2>Core requirements</h2>
      <p>Key eligibility rules summarized from the official commission page, with the exact supporting excerpt for each item.</p>
      <ol class="requirements">{''.join(reqs)}</ol>
      <div class="territory-box" style="margin-top:22px;">
        <h3>Commission</h3>
        <p><strong>{esc(comp['official_commission_name'])}</strong><br><a href="{esc(comp['official_home_url'])}" target="_blank" rel="noopener">{esc(comp['official_home_url'])} &nearr;</a></p>
      </div>
    </div>
  </div>
</section>

<section class="section section-rule" id="next-steps">
  <div class="wrap">
    {compact_guides_html}
    <div class="cta-band">
      <div>
        <h2>Need the state-to-state steps?</h2>
        <p>The $39 one-time playbook maps verified state licensing routes, official applications, fee order and checklists. Free official changes and launch updates are tracked on the verified changes page and Atom feed.</p>
      </div>
      <div class="cta-actions">
        {cta_link("playbook", "Get the Playbook — $39", "See pricing", "btn btn-light")}
        <a class="btn btn-ghost" style="color:#fff;border-color:rgba(255,255,255,0.35);" href="/tools/checker/">Open the checker</a>
        {purchase_disclaimer_html(dark=True, link_terms=False)}
      </div>
    </div>
  </div>
</section>
{compact_jobs_section}
"""
    body = hero_html + toc_shell(toc_items, content)
    nodes = [
        webpage_node(url_path, title, desc),
        breadcrumb_node(url_path, [("Home", "/"), ("Compacts", "/compacts/"), (comp["name"], url_path)]),
    ]
    _vn = video_embed_node(url_path)
    if _vn:
        nodes.append(_vn)
    return render_shell(url_path, title, desc, body, current="compacts", jsonld_nodes=nodes, needs_js=False, body_class="page-compact")


# ---------------------------------------------------------------------------
# Static U.S. state adjacency (pure constants, zero external maintenance)
# ---------------------------------------------------------------------------
# Land/river borders as commonly recognized for the 50 states + DC. Alaska and
# Hawaii share no land border with another state; they use regional Pacific /
# Western peers and are always labelled non-contiguous.
BORDERING_STATES = {
    "AL": ["FL", "GA", "MS", "TN"],
    "AZ": ["CA", "CO", "NV", "NM", "UT"],
    "AR": ["LA", "MS", "MO", "OK", "TN", "TX"],
    "CA": ["AZ", "NV", "OR"],
    "CO": ["AZ", "KS", "NE", "NM", "OK", "UT", "WY"],
    "CT": ["MA", "NY", "RI"],
    "DE": ["MD", "NJ", "PA"],
    "DC": ["MD", "VA"],
    "FL": ["AL", "GA"],
    "GA": ["AL", "FL", "NC", "SC", "TN"],
    "ID": ["MT", "NV", "OR", "UT", "WA", "WY"],
    "IL": ["IN", "IA", "KY", "MO", "WI"],
    "IN": ["IL", "KY", "MI", "OH"],
    "IA": ["IL", "MN", "MO", "NE", "SD", "WI"],
    "KS": ["CO", "MO", "NE", "OK"],
    "KY": ["IL", "IN", "MO", "OH", "TN", "VA", "WV"],
    "LA": ["AR", "MS", "TX"],
    "ME": ["NH"],
    "MD": ["DE", "PA", "VA", "WV", "DC"],
    "MA": ["CT", "NH", "NY", "RI", "VT"],
    "MI": ["IN", "OH", "WI"],
    "MN": ["IA", "ND", "SD", "WI"],
    "MS": ["AL", "AR", "LA", "TN"],
    "MO": ["AR", "IL", "IA", "KS", "KY", "NE", "OK", "TN"],
    "MT": ["ID", "ND", "SD", "WY"],
    "NE": ["CO", "IA", "KS", "MO", "SD", "WY"],
    "NV": ["AZ", "CA", "ID", "OR", "UT"],
    "NH": ["ME", "MA", "VT"],
    "NJ": ["DE", "NY", "PA"],
    "NM": ["AZ", "CO", "OK", "TX", "UT"],
    "NY": ["CT", "MA", "NJ", "PA", "VT"],
    "NC": ["GA", "SC", "TN", "VA"],
    "ND": ["MN", "MT", "SD"],
    "OH": ["IN", "KY", "MI", "PA", "WV"],
    "OK": ["AR", "CO", "KS", "MO", "NM", "TX"],
    "OR": ["CA", "ID", "NV", "WA"],
    "PA": ["DE", "MD", "NJ", "NY", "OH", "WV"],
    "RI": ["CT", "MA"],
    "SC": ["GA", "NC"],
    "SD": ["IA", "MN", "MT", "NE", "ND", "WY"],
    "TN": ["AL", "AR", "GA", "KY", "MS", "MO", "NC", "VA"],
    "TX": ["AR", "LA", "NM", "OK"],
    "UT": ["AZ", "CO", "ID", "NV", "NM", "WY"],
    "VT": ["MA", "NH", "NY"],
    "VA": ["KY", "MD", "NC", "TN", "WV", "DC"],
    "WA": ["ID", "OR"],
    "WV": ["KY", "MD", "OH", "PA", "VA"],
    "WI": ["IA", "IL", "MI", "MN"],
    "WY": ["CO", "ID", "MT", "NE", "SD", "UT"],
}
NON_CONTIGUOUS_PEERS = {"AK": ["WA", "OR", "CA"], "HI": ["WA", "OR", "CA"]}
NON_CONTIGUOUS_LABEL = "Regional Pacific / Western peers (non-contiguous state)"


def neighboring_states(state: dict) -> tuple[list[dict], bool]:
    code = state["code"]
    if code in NON_CONTIGUOUS_PEERS:
        return [STATE_BY_CODE[c] for c in NON_CONTIGUOUS_PEERS[code]], True
    return [STATE_BY_CODE[c] for c in BORDERING_STATES.get(code, [])], False


def _state_active_slugs(code: str) -> list[str]:
    return [c["slug"] for c in COMPACTS if RECORD_BY[(c["slug"], code)]["status"] == "active"]


def _neighbor_compact_names(slugs: list[str]) -> str:
    return ", ".join(COMPACT_BY_SLUG[s]["short_name"] for s in slugs) or "None"


def state_bordering_section(state: dict) -> str:
    neighbors, noncontig = neighboring_states(state)
    cur_active = _state_active_slugs(state["code"])
    cards = []
    for nb in neighbors:
        nb_active = _state_active_slugs(nb["code"])
        shared = [s for s in nb_active if s in cur_active]
        count = len(nb_active)
        cards.append(f"""
<a class="neighbor-card" href="/states/{nb['slug']}/">
  <span class="neighbor-code">{esc(nb['code'])}</span>
  <b>{esc(nb['name'])}</b>
  <span class="neighbor-meta">{count} active compact{'' if count == 1 else 's'}: {esc(_neighbor_compact_names(nb_active))}</span>
  <span class="neighbor-meta">Shared active with {esc(state['name'])}: {esc(_neighbor_compact_names(shared))}</span>
</a>""")
    if noncontig:
        heading = NON_CONTIGUOUS_LABEL
        intro = (
            f"{esc(state['name'])} shares no land border with another state. The Western regional peers below "
            "are shown for context, not as bordering states."
        )
    elif state["code"] == "DC":
        heading = "Bordering states"
        intro = "The District of Columbia borders two states. Counts below use the six verified health-profession compacts."
    else:
        heading = "Bordering states"
        intro = (
            f"States that share a border with {esc(state['name'])}, with current active compact counts and "
            f"the protocols active in both states. Counts come from the verified 51-jurisdiction matrix."
        )
    return f"""
<section class="section section-rule" id="bordering-states">
  <div class="wrap">
    <div class="section-head">
      <div><span class="eyebrow">Bordering states</span><h2>{heading}</h2></div>
    </div>
    <p class="small muted" style="margin:0;">{intro}</p>
    <div class="neighbor-grid">{''.join(cards)}</div>
  </div>
</section>"""


def detail_bordering_section(comp: dict, state: dict, slug: str) -> str:
    neighbors, noncontig = neighboring_states(state)
    cards = []
    for nb in neighbors:
        nrec = RECORD_BY[(slug, nb["code"])]
        cards.append(f"""
<a class="neighbor-card" href="/compacts/{slug}/{nb['slug']}/">
  <span class="neighbor-code">{esc(nb['code'])}</span>
  <b>{esc(state['name'])} &rarr; {esc(nb['name'])}</b>
  {status_badge(nrec['status'], short=True)}
</a>""")
    if noncontig:
        heading = f"Regional peers in {esc(comp['short_name'])}"
        intro = (
            f"{esc(state['name'])} is a non-contiguous state: {NON_CONTIGUOUS_LABEL} are shown for context. "
            f"Each card links to that state's {esc(comp['short_name'])} record."
        )
    elif state["code"] == "DC":
        heading = f"Bordering states in {esc(comp['short_name'])}"
        intro = f"The District of Columbia borders two states. Each card shows that state's verified {esc(comp['short_name'])} status."
    else:
        heading = f"Bordering states in {esc(comp['short_name'])}"
        intro = (
            f"States that share a border with {esc(state['name'])}, each showing its verified {esc(comp['short_name'])} status "
            "from the same 51-jurisdiction matrix. Open a card for that state's compact record."
        )
    return f"""
<section class="section section-rule" id="bordering-states">
  <div class="wrap">
    <div class="section-head">
      <div><span class="eyebrow">Bordering states</span><h2>{heading}</h2></div>
    </div>
    <p class="small muted" style="margin:0;">{intro}</p>
    <div class="neighbor-grid detail-neighbors">{''.join(cards)}</div>
  </div>
</section>"""


# ---------------------------------------------------------------------------
# States overview + state profile pages
# ---------------------------------------------------------------------------
def page_states_index() -> str:
    rows = []
    for st in STATES:
        recs = [RECORD_BY[(slug, st["code"])] for slug in COMPACT_ORDER]
        c = Counter(r["status"] for r in recs)
        active = [COMPACT_BY_SLUG[r["compact_slug"]]["short_name"] for r in recs if r["status"] == "active"]
        active_slugs = [r["compact_slug"] for r in recs if r["status"] == "active"]
        active_text = ", ".join(active) if active else "None"
        rows.append(f"""
<tr data-state="{esc(st['name'])}" data-code="{esc(st['code'])}" data-region="{esc(st['region'])}" data-compacts="{esc(','.join(active_slugs))}" data-active-count="{len(active_slugs)}">
  <td class="state-cell"><a href="/states/{st['slug']}/">{esc(st['name'])}</a><small>{esc(st['code'])}</small></td>
  <td>{esc(st['region'])}</td>
  <td class="date-cell">{c.get('active', 0)}</td>
  <td class="date-cell">{c.get('implementing', 0)}</td>
  <td class="date-cell">{c.get('pending_legislation', 0)}</td>
  <td class="date-cell">{c.get('not_member', 0)}</td>
  <td>{esc(active_text)}</td>
  <td><a class="source-link" href="/states/{st['slug']}/">View profile &rarr;</a></td>
</tr>""")
    mode = jobs_mode()
    states_index_jobs_band = ""
    if mode != "off":
        states_index_jobs_band = f"""
<section class="section section-tight jobs-context-band" data-jobs-context="states-index">
  <div class="wrap">
    <p class="context-jobs-line"><strong>Nursing roles:</strong> compare how remote RN job postings describe license requirements, residency restrictions and schedules. <a href="{JOBS_PAGE_PATH}">{esc(context_jobs_label(mode))} &rarr;</a> <span class="muted">Job listings are employment research, separate from compact status data.</span></p>
  </div>
</section>"""
    body = f"""
<section class="page-hero">
  <div class="wrap">
    {breadcrumbs([('Home', '/'), ('States', None)])}
    <span class="eyebrow">State directory</span>
    <h1>Every state, every compact, one table.</h1>
    <p class="lead">See how each of the 50 states and the District of Columbia stands across nursing, psychology, counseling, social work, physical therapy and medicine. Active counts cover the six health-profession compacts.</p>
    <div class="hero-meta">
      <span class="meta-pill"><b>51</b> jurisdictions</span>
      <span class="meta-pill"><b>6</b> compacts</span>
      <span class="meta-pill">Checked <b>{fmt_date_long()}</b></span>
    </div>
  </div>
</section>

<section class="section">
  <div class="wrap">
    <div class="table-panel">
      <div class="table-wrap-head">
        <div><h2>Membership by jurisdiction</h2><p>Rows are server-rendered and readable without JavaScript. Select a state for its six-compact profile.</p></div>
        <span class="table-count"><b>51</b> jurisdictions</span>
      </div>
      <div class="table-toolbar" role="search" data-explore="states" data-target="#states-table" aria-label="Filter jurisdictions">
        <input type="search" class="toolbar-input" data-filter="search" placeholder="Search state or code (e.g. TX)" aria-label="Search states by name or two-letter code" autocomplete="off">
        <div class="filter-chips" role="group" aria-label="Filter by region" data-chip-group="region">
          <button type="button" class="filter-chip is-active" data-chip data-value="all" aria-pressed="true">All (51)</button>
          <button type="button" class="filter-chip" data-chip data-value="South" aria-pressed="false">South</button>
          <button type="button" class="filter-chip" data-chip data-value="West" aria-pressed="false">West</button>
          <button type="button" class="filter-chip" data-chip data-value="Midwest" aria-pressed="false">Midwest</button>
          <button type="button" class="filter-chip" data-chip data-value="Northeast" aria-pressed="false">Northeast</button>
        </div>
        <label class="toolbar-select"><span>Active in compact</span>
          <select data-filter="compact" aria-label="Active in compact">
            <option value="all">All compacts</option>
            <option value="nlc">NLC</option>
            <option value="psypact">PSYPACT</option>
            <option value="counseling">Counseling</option>
            <option value="social-work">Social Work</option>
            <option value="pt">PT</option>
            <option value="imlc">IMLC</option>
          </select>
        </label>
        <label class="toolbar-select"><span>Sort</span>
          <select data-filter="sort" aria-label="Sort jurisdictions">
            <option value="az">State A-Z</option>
            <option value="active_desc">Most active compacts</option>
            <option value="active_asc">Fewest active compacts</option>
          </select>
        </label>
        <button type="button" class="btn btn-ghost btn-sm filter-reset" data-reset>Reset</button>
        <span class="filter-count" data-filter-count aria-live="polite">Showing 51 of 51 jurisdictions</span>
        <div class="table-empty" data-filter-empty hidden><p><strong>No jurisdictions match these filters.</strong> Try a different search term or reset the filters.</p><button type="button" class="btn btn-ghost btn-sm" data-reset>Reset filters</button></div>
      </div>
      <div class="table-scroll">
        <table class="data-table" id="states-table">
          <thead><tr><th>Jurisdiction</th><th>Region</th><th>Active</th><th>Implementing</th><th>Pending</th><th>Not a member</th><th>Active compacts</th><th>Profile</th></tr></thead>
          <tbody>{''.join(rows)}</tbody>
        </table>
      </div>
      <p class="table-footnote"><strong>Counts:</strong> each row totals six compacts: NLC, PSYPACT, Counseling Compact, Social Work Compact, PT Compact and IMLC. “Active” means the state is issuing or accepting compact authority for that profession; “Implementing” is not yet active.</p>
    </div>
    <p class="small muted" style="margin:12px 0 0;">Prefer starting from a profession? <a href="/compacts/">Compare all six compact profiles</a> for maps, fees and official excerpts.</p>
  </div>
</section>
{states_index_jobs_band}
"""
    title = "All 51 U.S. Jurisdictions: Licensure Compact Membership | Compact Index"
    desc = "Browse all 50 states and the District of Columbia to see active, implementing, pending and non-member status across six U.S. health licensure compacts."
    nodes = [
        webpage_node("/states/", title, desc),
        breadcrumb_node("/states/", [("Home", "/"), ("States", "/states/")]),
    ]
    return render_shell("/states/", title, desc, body, current="states", jsonld_nodes=nodes)


def page_state(state: dict) -> str:
    code = state["code"]
    slug = state["slug"]
    recs = {s: RECORD_BY[(s, code)] for s in COMPACT_ORDER}
    c = Counter(r["status"] for r in recs.values())
    bluf = bluf_state(state)
    rows = []
    for cs in COMPACT_ORDER:
        comp = COMPACT_BY_SLUG[cs]
        rec = recs[cs]
        role = role_label(rec)
        rows.append(f"""
<tr>
  <td><strong><a href="/compacts/{cs}/" style="text-decoration:none;color:var(--ink);">{esc(comp['name'])}</a></strong><small style="display:block;color:var(--muted);font-weight:700;">{esc(comp['short_name'])}</small></td>
  <td>{status_badge(rec['status'])}</td>
  <td>{f'<span class="role-label">{esc(role)}</span>' if role else '<span class="muted">—</span>'}<span class="cell-note">{esc(rec['note'])}</span></td>
  <td class="date-cell">{fmt_date(rec['enacted_date'])}</td>
  <td class="date-cell">{fmt_date(rec['effective_date'])}</td>
  <td class="fee-cell">{state_fee_display(rec)}</td>
  <td><a class="source-link" href="/compacts/{cs}/{slug}/">Open record &rarr;</a></td>
</tr>""")

    glance = []
    for status in STATUS_ORDER:
        items = []
        for cs in COMPACT_ORDER:
            if recs[cs]["status"] == status:
                comp = COMPACT_BY_SLUG[cs]
                items.append(f'<li><a href="/compacts/{cs}/{slug}/">{esc(comp["name"])}</a>{status_badge(status, short=True)}</li>')
        inner = "<ul>" + "".join(items) + "</ul>" if items else '<p class="small muted" style="margin:0;">None among the six health-profession compacts.</p>'
        glance.append(f'<div class="glance-box"><h3>{esc(STATUS_LABEL[status])} &middot; {c.get(status, 0)}</h3>{inner}</div>')

    end_records = [e for e in ENDORSEMENTS if e["state_code"] == code]
    end_section_title = (
        "Verified state licensing boards &amp; endorsement fees"
        if end_records and all(is_endorsement_route(e) for e in end_records)
        else "Verified state licensing boards &amp; application requirements"
    )
    endorsement_section = ""
    if end_records:
        end_rows = []
        for e in end_records:
            ecomp = COMPACT_BY_SLUG[e["compact_slug"]]
            _entry_field, entry_label = entry_labels(e)
            entry_note = ""
            if entry_type(e) == "path_selector":
                entry_note = '<span class="cell-note">Official page lists Path A and Path B; compare both before choosing a form.</span>'
            source_domain_text = source_domain(e['evidence']['source_url'])
            if e['evidence'].get('form_path'):
                source_domain_text += f" · {e['evidence']['form_path']} packet"
            end_rows.append(f"""
<tr>
  <td><strong><a href="/compacts/{ecomp['slug']}/{slug}/" style="text-decoration:none;color:var(--ink);">{esc(ecomp['name'])}</a></strong><small style="display:block;color:var(--muted);font-weight:700;">{esc(ecomp['short_name'])}</small></td>
  <td><a href="{esc(e['board_url'])}" target="_blank" rel="noopener">{esc(e['board_name'])} &nearr;</a></td>
  <td><a class="source-link" href="{esc(e['endorsement_url'])}" target="_blank" rel="noopener">{esc(entry_label)} &nearr;</a>{entry_note}</td>
  <td class="fee-cell"><span class="fee-amount">{esc(fmt_fee(e.get('application_fee_usd')))}</span><span class="cell-note">{esc(e['fee_note'])}</span></td>
  <td><span class="cell-note">{esc(e['fingerprint_or_background_note'])}</span></td>
  <td><a class="source-link" href="{esc(e['evidence']['source_url'])}" target="_blank" rel="noopener">Official source &nearr;</a><span class="source-domain">{esc(source_domain_text)}</span></td>
</tr>""")
        endorsement_section = f"""
<section class="section section-rule" id="state-boards" style="padding-top:20px;">
  <div class="wrap">
    <div class="table-panel">
      <div class="table-wrap-head">
        <div>
          <h2>{end_section_title}</h2>
          <p>Official state board names, official entry points and verified fees for {esc(state['name'])}'s non-active compact records. This static table works without JavaScript.</p>
        </div>
        <span class="table-count"><b>{len(end_rows)}</b> boards</span>
      </div>
      <div class="table-scroll">
        <table class="data-table endorsement-table">
          <colgroup>
            <col class="col-compact"><col class="col-board"><col class="col-apply">
            <col class="col-fee"><col class="col-fp"><col class="col-source">
          </colgroup>
          <thead><tr><th>Compact</th><th>State licensing board</th><th>Official entry</th><th>Application fee</th><th>Fingerprint / background</th><th>Official source</th></tr></thead>
          <tbody>{''.join(end_rows)}</tbody>
        </table>
      </div>
      <p class="table-footnote"><strong>Fee notes:</strong> each fee was checked on the official state board page on {fmt_date_long()}. “Not published” means the archived official page does not state a single application fee; read the linked board instructions before applying. {correction_hint()}</p>
    </div>
  </div>
</section>
"""

    qas = [
        (f"Which licensure compacts is {state['name']} active in?", bluf),
        (
            f"Can I use a compact to practice in {state['name']}?",
            "Only when the specific compact is active in this state. Implementing, pending and non-member statuses do not provide compact practice authority. For a non-member state, check the state licensing board's independent application requirements for out-of-state practitioners.",
        ),
    ]
    title = f"{state['name']} Licensure Compacts: Full Membership Map | Compact Index"
    desc = f"{state['name']} across six U.S. health licensure compacts: {c.get('active', 0)} active, {c.get('implementing', 0)} implementing, {c.get('pending_legislation', 0)} pending, {c.get('not_member', 0)} not a member. Verified {fmt_date_long()}."
    url_path = f"/states/{slug}/"
    state_jobs_details = ""
    if jobs_mode() != "off":
        state_jobs_details = f"""
<details class="state-jobs-details" data-jobs-context="state">
  <summary>Remote RN roles and {esc(state['name'])} compact status</summary>
  <p>Nursing is one of the six compacts shown on this page. If you are comparing nursing roles, you can see how remote RN postings describe license requirements, residency restrictions and schedules. Employer postings may add their own conditions, and a remote role does not mean the employer accepts applicants from every state. <a href="{JOBS_PAGE_PATH}">{esc(context_jobs_label(jobs_mode()))} &rarr;</a></p>
</details>"""
    state_toc = [("state-compacts", "Six compacts")]
    if end_records:
        state_toc.append(("state-boards", "Verified state boards"))
    state_toc += [("state-by-status", "By status"), ("bordering-states", "Bordering states")]
    hero_html = f"""
<section class="page-hero">
  <div class="wrap">
    {breadcrumbs([('Home', '/'), ('States', '/states/'), (state['name'], None)])}
    <span class="eyebrow">State profile &middot; {esc(state['region'])} &middot; {esc(code)}</span>
    <h1>Which health licensure compacts has {esc(state['name'])} joined?</h1>
    <p class="lead">{esc(bluf)}</p>
    <div class="state-summary-grid">
      <div class="state-summary-box s-active"><div class="n">{c.get('active', 0)}</div><div class="l">Active</div></div>
      <div class="state-summary-box s-implementing"><div class="n">{c.get('implementing', 0)}</div><div class="l">Implementing</div></div>
      <div class="state-summary-box s-pending"><div class="n">{c.get('pending_legislation', 0)}</div><div class="l">Pending legislation</div></div>
      <div class="state-summary-box s-not_member"><div class="n">{c.get('not_member', 0)}</div><div class="l">Not a member</div></div>
    </div>
  </div>
</section>"""
    content = f"""
<section class="section section-tight" id="state-compacts">
  <div class="wrap">
    <div class="table-panel">
      <div class="table-wrap-head">
        <div><h2>{esc(state['name'])} across all six compacts</h2><p>Each row links to the full state-compact record with official excerpt and source.</p></div>
        <span class="table-count"><b>6</b> compacts &middot; checked {DATA_AS_OF}</span>
      </div>
      <div class="table-scroll">
        <table class="data-table">
          <thead><tr><th>Compact</th><th>Status</th><th>Special role / note</th><th>Enacted date</th><th>Effective date</th><th>State fee</th><th>Detailed record</th></tr></thead>
          <tbody>{''.join(rows)}</tbody>
        </table>
      </div>
      <p class="table-footnote"><strong>Reading the statuses:</strong> “Enacted — Not Yet Issuing” is not active practice authority. “Not published” means the official source does not state that date or fee for this state. For a non-member record, the detailed page explains the state board's independent application requirements. {correction_hint()}</p>
    </div>
  </div>
</section>
{endorsement_section}
<section class="section section-rule" id="state-by-status" style="padding-top:20px;">
  <div class="wrap">
    <div class="section-head">
      <div><span class="eyebrow">At a glance</span><h2>{esc(state['name'])} by status</h2></div>
    </div>
    <div class="glance-lists">{''.join(glance)}</div>
    <div class="related-row">
      <div class="related-links">
        <a class="chip-link" href="/states/">&larr; All states</a>
        <a class="chip-link" href="/tools/checker/">Check a state pair &rarr;</a>
        <a class="chip-link" href="/compacts/">Browse compacts</a>
      </div>
      <span class="small muted">Verified {fmt_date_long()} &middot; {correction_hint()}</span>
    </div>
    {state_jobs_details}
  </div>
</section>
{state_bordering_section(state)}
"""
    body = hero_html + toc_shell(state_toc, content)
    nodes = [
        webpage_node(url_path, title, desc),
        breadcrumb_node(url_path, [("Home", "/"), ("States", "/states/"), (state["name"], url_path)]),
    ]
    return render_shell(url_path, title, desc, body, current="states", jsonld_nodes=nodes)


# ---------------------------------------------------------------------------
# Detail pages: /compacts/<slug>/<state>/
# ---------------------------------------------------------------------------
def _strip_source_markup(desc: str) -> str:
    """Remove archived source HTML markup and decode escaped JSON punctuation."""
    text = str(desc or "")
    text = text.replace("\\/", "/").replace('\\"', '"')
    text = re.sub(r"</?font[^>]*>", " ", text, flags=re.I)
    text = re.sub(r"</?strong[^>]*>", " ", text, flags=re.I)
    text = re.sub(r"<br\s*/?>", " ", text, flags=re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    text = " ".join(text.split())
    text = text.replace("Click for bill language", "").strip()
    return text


def display_quote_for_record(rec: dict) -> tuple[str, str | None, str]:
    """Return (visible_quote, exact_excerpt_or_None, label).

    Two official feeds are machine-oriented (CSV rows and JS map data). They are
    presented in readable form with the exact excerpt available in a disclosure
    element so readers can still inspect the source wording.
    """
    q = rec["evidence"]["verbatim_quote"]
    slug = rec["compact_slug"]
    if slug == "social-work":
        try:
            row = next(csv.reader([q]))
            name = row[0] if len(row) > 0 else rec["state_name"]
            status = row[1] if len(row) > 1 else ""
            leg = row[2] if len(row) > 2 else ""
            parts = [f"Official Compact Map record — {name}: {status}."]
            if leg:
                parts.append(f"Legislation listed: {leg}.")
            return " ".join(parts), None, "Official Compact Map record (formatted from the published map data)"
        except Exception:
            return q, None, "Official Compact Map data"
    if slug == "imlc":
        if q.startswith("state_description"):
            return (
                "Official map data default: No Status. The state is not listed in the map's state-status data.",
                None,
                "Official IMLC map data (formatted)",
            )
        m = re.search(r'"description":"(.*?)","color"', q)
        if m:
            return _strip_source_markup(m.group(1)), None, "Official IMLC map data excerpt (formatting simplified)"
        return _strip_source_markup(q), None, "Official IMLC map data excerpt (formatting simplified)"
    return q, None, "Official source excerpt"


def quote_for_record_html(rec: dict) -> str:
    display, exact, label = display_quote_for_record(rec)
    evd = rec["evidence"]
    source_url = reader_source_url(evd["source_url"], rec.get("compact_slug"))
    html_parts = [quote_block(display, source_url, evd["checked_at"], label=label, small=False)]
    if exact is not None and exact != display:
        clean_exact = _strip_source_markup(exact)
        if clean_exact and clean_exact != display and "<font" not in clean_exact.lower():
            html_parts.append(
                f'<details class="exact-source"><summary>View exact official data excerpt</summary><code>{esc(clean_exact)}</code></details>'
            )
    return "".join(html_parts)


IMLC_FEE_SOURCE_URL = "https://imlcc.com/what-does-it-cost/"


def _imlc_fee_breakdown_sorted(rec: dict) -> list[dict]:
    breakdown = rec.get("state_fee_breakdown") or []
    order = {"MD": 0, "DO": 1, "MD/DO": 2}
    return sorted(breakdown, key=lambda part: (order.get(part.get("credential", ""), 9), part.get("board", "")))


def state_fee_display(rec: dict) -> str:
    """Table-cell state fee text; MD/DO dual-fee states show both published amounts."""
    fee = rec.get("state_fee_usd")
    if fee is not None:
        return fmt_fee(fee)
    if rec.get("compact_slug") == "imlc":
        breakdown = _imlc_fee_breakdown_sorted(rec)
        if breakdown:
            fees = {part.get("fee_usd") for part in breakdown}
            if len(fees) == 1:
                return fmt_fee(breakdown[0].get("fee_usd"))
            return " / ".join(
                f"{fmt_fee(part.get('fee_usd'))} {part.get('credential')}" for part in breakdown
            )
    return fmt_fee(fee)


def imlc_fee_state_display(rec: dict) -> str | None:
    """Fact-card state fee text: single amount, or MD/DO amounts for dual-fee states."""
    if rec.get("compact_slug") != "imlc":
        return None
    breakdown = _imlc_fee_breakdown_sorted(rec)
    if not breakdown:
        return None
    fees = {part.get("fee_usd") for part in breakdown}
    if len(fees) == 1 and rec.get("state_fee_usd") is not None:
        return fmt_fee(rec["state_fee_usd"])
    return " / ".join(f"{part['credential']} {fmt_fee(part['fee_usd'])}" for part in breakdown)


def imlc_fee_breakdown_text(rec: dict) -> str:
    """Compact plain-text breakdown with board names for tables and llms-full."""
    breakdown = _imlc_fee_breakdown_sorted(rec)
    if not breakdown:
        return ""
    fees = {part.get("fee_usd") for part in breakdown}
    if len(breakdown) == 1:
        part = breakdown[0]
        return f"{fmt_fee(part['fee_usd'])} ({part['credential']}, {part['board']})"
    if len(fees) == 1:
        inner = "; ".join(f"{part['credential']}, {part['board']}" for part in breakdown)
        return f"{fmt_fee(breakdown[0]['fee_usd'])} ({inner})"
    return " / ".join(
        f"{fmt_fee(part['fee_usd'])} ({part['credential']}, {part['board']})"
        for part in breakdown
    )


def imlc_fee_detail_html(rec: dict) -> str:
    if rec.get("compact_slug") != "imlc":
        return ""
    breakdown = _imlc_fee_breakdown_sorted(rec)
    if not breakdown:
        return ""
    items = "".join(
        f'<li><b>{esc(part["credential"])}</b> &mdash; {esc(fmt_fee(part["fee_usd"]))} &mdash; {esc(part["board"])}</li>'
        for part in breakdown
    )
    return f"""
          <div class="imlc-fee-detail" id="imlc-state-fees">
            <h3>Official state license fees via IMLC</h3>
            <p class="small muted" style="margin:0 0 6px;">Initial state license fee published on the official IMLC fee table, in addition to the $700 IMLC application fee. Renewal fees are set separately by each state board.</p>
            <ul style="margin:0 0 6px;padding-left:18px;">{items}</ul>
            <p class="small muted" style="margin:0;">Official fee source: <a href="{IMLC_FEE_SOURCE_URL}" target="_blank" rel="noopener">IMLC What Does It Cost? &nearr;</a></p>
          </div>"""


def record_fact_extra_rows(rec: dict) -> str:
    """Extra fact-list rows: IMLC board fees, official bill number and map date."""
    rows: list[str] = []
    if rec.get("compact_slug") == "imlc" and rec.get("state_fee_breakdown"):
        rows.append(
            '<div><dt>IMLC fee breakdown</dt>'
            f'<dd>{esc(imlc_fee_breakdown_text(rec))} &middot; '
            f'<a href="{IMLC_FEE_SOURCE_URL}" target="_blank" rel="noopener">Official fee table &nearr;</a></dd></div>'
        )
    if rec.get("bill_number"):
        rows.append(f'<div><dt>Official legislation</dt><dd>{esc(rec["bill_number"])}</dd></div>')
    if rec.get("official_map_date") and not rec.get("enacted_date") and not rec.get("effective_date"):
        iso = rec["official_map_date"]
        rows.append(
            f'<div><dt>Official map date</dt><dd>{esc(fmt_date(iso))} '
            f'<span class="small muted">({esc(iso)})</span></dd></div>'
        )
    return "\n            ".join(rows)


def detail_what_it_means(comp: dict, rec: dict, state: dict) -> str:
    slug = comp["slug"]
    status = rec["status"]
    name = state["name"]
    if status == "active":
        if slug == "nlc":
            text = (
                f"{name} is an active NLC state. A nurse whose primary state of residence is an active NLC state may hold a "
                "multistate license issued by that home-state board of nursing, and that license is recognized in other active "
                "NLC states. Confirm your license type and status with the state board."
            )
        elif slug == "psypact":
            text = (
                f"{name} is an active PSYPACT state. Licensed psychologists may apply to the PSYPACT Commission for an Authority "
                "to Practice Interjurisdictional Telepsychology (APIT) or a Temporary Authorization to Practice (TAP), subject to "
                "the Commission's eligibility rules."
            )
        elif slug == "counseling":
            text = (
                f"{name} is live in the Counseling Compact. Licensed professional counselors in good standing may apply for a "
                "privilege to practice in another live state through CompactConnect; privileges expire on the home-state license cycle."
            )
        elif slug == "pt":
            text = (
                f"{name} is an active PT Compact state. Physical therapists and physical therapist assistants who hold a valid "
                f"home-state license may purchase a compact privilege for {name}; state fee and jurisprudence rules apply."
            )
        elif slug == "imlc":
            if rec.get("special_role") == "non_spl_member":
                text = (
                    f"{name} is an active IMLC non-SPL member state. Within the IMLC, {name} can issue a license but cannot serve as your "
                    "State of Principal License. It cannot accept a Letter of Qualification (LOQ) application as an SPL. A physician must first hold "
                    "a license in another active SPL state, obtain an LOQ through that SPL, and then request a license in this state through the IMLC pathway. "
                    "Physicians can also verify the state medical board's independent traditional application pathway; the IMLC is not the only route to a state license."
                )
            else:
                text = (
                    f"{name} is an active IMLC member state. It can serve as a State of Principal License for eligible physicians "
                    "and process applications through the expedited IMLC pathway; the state board still issues the individual license."
                )
        else:
            text = f"{name} is active in the {comp['name']}."
        return f"<p>{esc(text)}</p>"
    if status == "implementing":
        if slug == "social-work":
            return (
                f"<p><strong>Enacted — Not Yet Issuing.</strong> {esc(name)} has passed the Social Work Licensure Compact, but the compact "
                "is still implementing and multistate licenses are not yet being issued in any state. Do not treat this state as active "
                "or rely on a compact multistate license here yet.</p>"
            )
        if slug == "psypact":
            eff = f" The official map lists an effective date of {fmt_date(rec['effective_date'])}." if rec.get("effective_date") else " No effective date is listed; the official map marks it effective TBD."
            return (
                f"<p><strong>Enacted — Not Yet Effective.</strong> {esc(name)} has enacted PSYPACT, but practice under PSYPACT is not yet "
                f"permitted here.{esc(eff)} Wait for the PSYPACT Commission or state board to confirm that the law is effective.</p>"
            )
        return (
            f"<p><strong>Enacted — Not Yet Issuing.</strong> {esc(name)} has passed the {esc(comp['name'])}, but it is not yet active. "
            "The legislature has acted; the state has not yet completed implementation or opened compact applications.</p>"
        )
    if status == "pending_legislation":
        if slug == "imlc":
            return (
                f"<p><strong>Pending Legislation.</strong> {esc(name)} has introduced IMLC legislation but has not enacted the compact. "
                "It is not an IMLC member state yet and cannot serve as a State of Principal License.</p>"
            )
        return (
            f"<p><strong>Pending Legislation.</strong> {esc(name)} has pending {esc(comp['short_name'])} legislation and is not yet a "
            "member. Compact authority is not available here.</p>"
        )
    return (
        f"<p><strong>Not a Member.</strong> {esc(name)} does not participate in the {esc(comp['name'])}. A compact privilege, "
        "multistate license or authorization from another state cannot be used here.</p>"
    )


def detail_pathway(comp: dict, rec: dict, state: dict) -> str:
    slug = comp["slug"]
    status = rec["status"]
    name = state["name"]
    official = comp["official_home_url"]
    end = ENDORSEMENT_BY.get((slug, state["code"]))
    actions = []
    show_purchase_note = False
    if status == "not_member":
        kind = route_kind(end)
        if kind == "independent_application_no_endorsement":
            steps = [
                f"{name} does not offer reciprocity, licensure-by-endorsement, or temporary licensure for LPCs.",
                "Review the application requirements for applicants licensed in another jurisdiction, including required documentation, the jurisprudence examination, supervised experience and fingerprinting.",
                f"Check the {name} board's instructions and confirm any current fees before submitting an application.",
            ]
            actions = [
                f'<a class="btn btn-primary" href="{esc(end["endorsement_url"])}" target="_blank" rel="noopener">Review Texas LPC requirements &nearr;</a>',
                '<a class="btn btn-ghost" href="/tools/checker/">Check another state pair &rarr;</a>',
            ]
            title = f"Applying for a {name} LPC license from another state"
            intro = (
                f"{name} does not offer licensure by endorsement for LPCs. If you are licensed elsewhere, review the {name} application "
                "requirements for applicants licensed in another jurisdiction. Check the Texas board's instructions before providing services."
            )
            box_cls = "endorsement"
            mark = "i"
        elif kind == "endorsement":
            steps = [
                f"Confirm {name}'s single-state licensure requirements directly with the {name} licensing board. Compact authority from another state does not apply here.",
                f"Apply to the {name} licensing board for a single-state license by endorsement under its official endorsement application requirements.",
                "Check the official compact source for any change in membership before relying on a compact pathway in a future application.",
            ]
            actions = [
                f'<a class="btn btn-primary" href="{esc(official)}" target="_blank" rel="noopener">Official compact site &nearr;</a>',
                cta_link("playbook", "Get the Playbook — $39", "See the $39 playbook", "btn btn-ghost"),
            ]
            title = "License by Endorsement Path"
            intro = (
                f"{name} is not a member of the {comp['name']}. Practitioners licensed elsewhere should apply to the {name} licensing "
                "board for a single-state license by endorsement. No compact privilege or multistate license can be used in this state."
            )
            box_cls = "endorsement"
            mark = "!"
            show_purchase_note = True
        elif kind == "single_state_application":
            prov = conditional_endorsement(end)
            path_note = path_selector_note(end)
            if prov:
                route_step = (
                    f"The official board page also describes a conditional endorsement route: {prov['summary']} "
                    "If you do not meet those conditions, apply for initial licensure under the state's standard requirements."
                )
            elif path_note:
                route_step = (
                    f"{path_note} Confirm the required documents, fees and review steps on the official board page before choosing a form."
                )
            else:
                route_step = (
                    f"Apply for a {name} single-state license under the board's official application requirements for out-of-state practitioners; "
                    "confirm the required documents, fees and review steps on the official page."
                )
            steps = [
                f"Confirm {name}'s state license application requirements directly with the {name} licensing board. Compact authority from another state does not apply here.",
                route_step,
                "Check the official compact source for any change in membership before relying on a compact pathway in a future application.",
            ]
            if entry_type(end) == "path_selector":
                actions = [
                    f'<a class="btn btn-primary" href="{esc(end["endorsement_url"])}" target="_blank" rel="noopener">{esc(end["entry_label"])} &nearr;</a>',
                    cta_link("playbook", "Get the Playbook — $39", "See the $39 playbook", "btn btn-ghost"),
                    f'<a class="btn btn-ghost" href="{esc(official)}" target="_blank" rel="noopener">Official compact site &nearr;</a>',
                ]
            else:
                actions = [
                    f'<a class="btn btn-primary" href="{esc(official)}" target="_blank" rel="noopener">Official compact site &nearr;</a>',
                    cta_link("playbook", "Get the Playbook — $39", "See the $39 playbook", "btn btn-ghost"),
                ]
            title = "State License Application"
            intro = (
                f"{name} is not a member of the {comp['name']}. Practitioners licensed elsewhere apply to the {name} licensing board for a "
                "single-state license under the state's own application requirements for out-of-state practitioners. No compact privilege or "
                "multistate license can be used in this state."
            )
            if path_note:
                intro += " The official board page lists two out-of-state application paths, Path A and Path B; compare both paths on the board page before choosing a form."
            box_cls = "endorsement"
            mark = "!"
            show_purchase_note = True
        else:
            steps = [
                f"Confirm {name}'s independent licensing requirements directly with the {name} licensing board for out-of-state practitioners.",
                "Check the board's official instructions for required documents, fees and review steps before applying.",
                "Check the official compact source for any change in membership before relying on a compact pathway in a future application.",
            ]
            actions = [
                f'<a class="btn btn-primary" href="{esc(official)}" target="_blank" rel="noopener">Official compact site &nearr;</a>',
                '<a class="btn btn-ghost" href="/tools/checker/">Check another state pair &rarr;</a>',
            ]
            title = "Independent State Licensing Requirements"
            intro = (
                f"{name} is not a member of the {comp['name']}. Verify the state licensing board's independent application "
                "requirements for out-of-state practitioners before providing services. State-level application details for this pair "
                "have not yet been individually archived on this page."
            )
            box_cls = "endorsement"
            mark = "i"
    elif status == "implementing":
        steps = [
            f"The legislature has enacted the {comp['name']}, but {name} is not yet issuing or accepting compact authority.",
            "Do not rely on compact authority for practice in this state until the commission or state board confirms that issuance has begun.",
            "Use a single-state license if you need to practice now, or wait for the official launch date.",
        ]
        if rec.get("effective_date"):
            steps[1] = f"Official data lists an effective date of {fmt_date(rec['effective_date'])}. Until that date and official launch confirmation, do not rely on compact authority."
        actions = [
            f'<a class="btn btn-primary" href="{esc(official)}" target="_blank" rel="noopener">Check official launch status &nearr;</a>',
            '<a class="btn btn-ghost" href="/changes/feed.xml">Follow verified changes (Atom) &rarr;</a>',
        ]
        title = "Enacted — Not Yet Issuing"
        intro = (
            f"Legislation has passed in {name}, but enactment is not the same as active practice authority. This record stays in implementing "
            "status until the state is actually issuing or accepting compact authority."
        )
        box_cls = "implementing"
        mark = "!"
    elif status == "pending_legislation":
        steps = [
            f"{name} has not enacted the {comp['name']}; legislation is pending.",
            "Compact authority is not available in this state while it remains a non-member.",
            "If you need to practice now, apply directly to the state licensing board for a single-state license.",
        ]
        actions = [
            f'<a class="btn btn-primary" href="{esc(official)}" target="_blank" rel="noopener">Official compact site &nearr;</a>',
            '<a class="btn btn-ghost" href="/changes/feed.xml">Follow verified changes (Atom) &rarr;</a>',
        ]
        title = "Pending Legislation — Not a Member Yet"
        intro = (
            f"{article_short_cap(comp)} bill is pending in {name}, but the state is not a member. Pending legislation does not create compact practice authority."
        )
        box_cls = "pending"
        mark = "i"
    else:
        if slug == "imlc" and rec.get("special_role") == "non_spl_member":
            steps = [
                f"Confirm a qualifying license in another active IMLC State of Principal License (SPL) state. Within the IMLC, {name} can issue a license but cannot serve as your State of Principal License or accept a Letter of Qualification (LOQ) application.",
                "Obtain a Letter of Qualification (LOQ) from the IMLC through that SPL state.",
                f"Use the LOQ to request a {name} license through the IMLC expedited pathway. Physicians can also verify the {name} medical board's independent traditional application pathway; the IMLC is not the only route to a state license.",
            ]
            actions = [
                f'<a class="btn btn-primary" href="{esc(official)}" target="_blank" rel="noopener">Official IMLC site &nearr;</a>',
                '<a class="btn btn-ghost" href="/tools/checker/">Check another state pair &rarr;</a>',
            ]
            title = "Practice Pathway — IMLC Non-SPL Member"
            intro = (
                f"{name} is an active IMLC non-SPL member state. Within the IMLC, {name} can issue a license but cannot serve as your "
                "State of Principal License (SPL) or accept an LOQ application. A physician must first hold a license in another active SPL state "
                "and obtain a Letter of Qualification through that SPL before requesting a license in this state. Physicians can also verify the "
                "state medical board's independent traditional application pathway; the IMLC is not the only route to a state license."
            )
            box_cls = "active"
            mark = "✓"
        else:
            if slug == "nlc":
                action_text = "Apply for an NLC multistate license through your home-state board of nursing if you live in an active NLC state."
            elif slug == "psypact":
                action_text = "Apply to the PSYPACT Commission for an APIT (telepsychology) or TAP (temporary in-person) authorization using a qualifying home-state license."
            elif slug == "counseling":
                action_text = "Apply for a privilege to practice through CompactConnect using a qualifying home-state license."
            elif slug == "pt":
                action_text = "Purchase a PT Compact privilege for this state through the PT Compact portal and pass any required state jurisprudence exam."
            elif slug == "imlc":
                action_text = "Apply for a Letter of Qualification through your State of Principal License, then obtain the individual state license through the IMLC pathway."
            else:
                action_text = "Apply for the compact authorization through the official commission or state board."
            steps = [
                action_text,
                "Check the official commission page for state-specific requirements, fees and any jurisprudence exam before applying.",
                "Verify your credential or privilege with the official state board or commission before providing services.",
            ]
            actions = [
                f'<a class="btn btn-primary" href="{esc(official)}" target="_blank" rel="noopener">Apply at the official site &nearr;</a>',
                '<a class="btn btn-ghost" href="/tools/checker/">Check another state pair &rarr;</a>',
            ]
            title = f"Practice Pathway — {comp['short_name']} Active"
            intro = f"{name} is active in the {comp['name']}. Compact authority is available subject to the compact's eligibility rules and any state-specific requirements."
            box_cls = "active"
            mark = "✓"

    if end and status == "implementing":
        title = "Current Single-State Licensure Path — Enacted, Not Yet Issuing"
        intro += " Until compact authority is available, use the verified state licensing board path below."
    elif end and status == "pending_legislation":
        title = "Current Single-State Licensure Path — Pending Legislation"
        intro += " The state licensing board below remains the current path to a single-state license."

    steps_html = "".join(f"<li>{esc(s)}</li>" for s in steps)
    endorsement_html = endorsement_panel(end) if end else ""
    fee_breakdown_html = ""
    if slug == "pt" and status == "active":
        cf = comp["commission_fees"]
        commission_fee = fmt_fee(cf.get("commission_privilege_fee_usd"))
        state_fee = fmt_fee(rec.get("state_fee_usd"))
        fee_breakdown_html = f"""
<div class="endorsement-data" id="fee-breakdown">
  <h3>Verified PT Compact fee breakdown</h3>
  <div class="endorsement-grid">
    <div><span>PT Compact Commission fee</span><b>{esc(commission_fee)} per compact privilege</b><p class="small muted">{esc(cf.get('note'))}</p></div>
    <div><span>{esc(name)} state CP fee</span><b>{esc(state_fee)}</b><p class="small muted">{esc(rec.get('note'))}</p></div>
    <div><span>State jurisprudence exam</span><b>State requirement — confirm before applying</b><p class="small muted">Each state has different fees and may require passing a jurisprudence exam. No additional exam amount is stated on the official fee page.</p></div>
  </div>
  {quote_block(cf['verbatim_quote'], cf['source_url'], cf['checked_at'], 'Official PT Compact fee statement', small=True)}
</div>"""
    return f"""
<div class="pathway-box {box_cls}">
  <div class="pathway-badge-row"><span class="badge badge-{rec['status']} badge-lg">{esc(STATUS_LABEL[rec['status']])}</span></div>
  <h2>{esc(title)}</h2>
  <p>{esc(intro)}</p>
  <ol class="pathway-steps">{steps_html}</ol>
  {endorsement_html}
  {fee_breakdown_html}
  <div class="pathway-actions">{''.join(actions)}</div>
  {purchase_disclaimer_html(link_terms=False) if show_purchase_note else ''}
</div>"""

def compact_pathway_fee_text(comp: dict, rec: dict) -> str:
    status = rec["status"]
    if status == "not_member":
        return "Not applicable"
    cf = comp.get("commission_fees", {})
    parts: list[str] = []
    if cf.get("application_fee_usd") is not None:
        parts.append(f"Application fee {fmt_fee(cf['application_fee_usd'])}")
    if cf.get("commission_privilege_fee_usd") is not None:
        parts.append(f"Commission privilege fee {fmt_fee(cf['commission_privilege_fee_usd'])} per compact privilege")
    if cf.get("administrative_fee_usd") is not None:
        parts.append(f"Commission administrative fee {fmt_fee(cf['administrative_fee_usd'])} per privilege")
    if cf.get("privilege_fee_usd") is not None:
        parts.append(f"Privilege fee {fmt_fee(cf['privilege_fee_usd'])}")
    if cf.get("annual_renewal_usd") is not None:
        parts.append(f"Annual renewal {fmt_fee(cf['annual_renewal_usd'])}")
    if status == "active" and comp["slug"] == "imlc" and rec.get("state_fee_breakdown"):
        if rec.get("state_fee_usd") is not None:
            parts.append(f"{comp['short_name']} state fee {fmt_fee(rec['state_fee_usd'])}")
        parts.append(f"IMLC state license fee by board: {imlc_fee_breakdown_text(rec)}")
        parts.append(f"Official fee source: {IMLC_FEE_SOURCE_URL}")
    elif status == "active" and rec.get("state_fee_usd") is not None:
        parts.append(f"{comp['short_name']} state fee {fmt_fee(rec['state_fee_usd'])}")
    if parts:
        return "; ".join(parts)
    if status == "implementing":
        return "No compact fee while not yet issuing; verify with the commission before paying."
    if status == "pending_legislation":
        return "Not applicable — not enacted; no compact fee exists."
    if comp["slug"] == "nlc":
        return "No national commission fee; state board licensure fees vary by state."
    if comp["slug"] == "social-work":
        return "No multistate license fee schedule published; verify with the commission."
    return "No single national fee published; verify the official commission fee page and state board."


def compact_pathway_availability_text(comp: dict, rec: dict, state: dict) -> str:
    status = rec["status"]
    name = state["name"]
    if status == "active":
        if comp["slug"] == "imlc" and rec.get("special_role") == "non_spl_member":
            return f"Available — {name} can issue a license but cannot serve as a State of Principal License (non-SPL member)."
        return f"Available — {name} is active in the {comp['short_name']} compact pathway."
    if status == "implementing":
        return f"Enacted — not yet issuing in {name}."
    if status == "pending_legislation":
        return f"Not yet enacted — legislation is pending in {name}."
    return f"Not available via compact — {name} is not a member of the {comp['name']}."


def compact_pathway_rule_text(comp: dict, rec: dict, state: dict) -> str:
    slug = comp["slug"]
    name = state["name"]
    status = rec["status"]
    if status == "not_member":
        return f"Not available via the compact in {name}; no compact privilege or multistate license can be used here."
    if status == "pending_legislation":
        return f"Not enacted — no compact application route is open in {name}."
    if status == "implementing":
        return f"Enacted — not yet issuing; wait for official launch confirmation before using the compact pathway in {name}."
    if slug == "imlc" and rec.get("special_role") == "non_spl_member":
        return (
            f"Active non-SPL member — obtain a Letter of Qualification through another active SPL state, then request a "
            f"{name} license through the IMLC pathway; {name} cannot serve as your State of Principal License."
        )
    if slug == "nlc":
        return "Apply for an NLC multistate license through your active NLC home-state board of nursing; confirm primary residence and license type."
    if slug == "psypact":
        return "Apply to the PSYPACT Commission for APIT or TAP authorization using a qualifying home-state license."
    if slug == "counseling":
        return "Apply for a privilege to practice through CompactConnect using a qualifying home-state license."
    if slug == "pt":
        return "Purchase a compact privilege through the PT Compact portal and meet any state jurisprudence requirement."
    if slug == "imlc":
        return "Apply for a Letter of Qualification through your State of Principal License, then request the individual state license through the IMLC pathway."
    return "Apply through the official commission or state board and confirm eligibility rules before practicing."


def board_route_fee_text(end: dict | None) -> str:
    if not end:
        return "Verify with state board"
    fee = end.get("application_fee_usd")
    if fee is None:
        return "Not published"
    kind = route_kind(end)
    if kind == "endorsement":
        return f"Endorsement application fee {fmt_fee(fee)}"
    if kind == "single_state_application":
        return f"State application fee {fmt_fee(fee)}"
    return f"Application fee {fmt_fee(fee)}"


def board_route_rule_text(state: dict, rec: dict, end: dict | None) -> str:
    if is_no_endorsement(end):
        return f"Independent BHEC application ({state['name']} does not offer licensure by endorsement for LPCs)"
    if end:
        return str(end["summary"])
    if rec["status"] == "not_member":
        return "Independent state licensing requirements (not individually archived here; verify with the state board)"
    return f"Verify the independent application requirements directly with the {state['name']} state licensing board."


def detail_pathway_comparison(comp: dict, rec: dict, state: dict) -> str:
    end = ENDORSEMENT_BY.get((comp["slug"], state["code"]))
    rows = [
        (
            "Available today?",
            compact_pathway_availability_text(comp, rec, state),
            "Independent state board application required; the board applies its own rules for out-of-state practitioners.",
        ),
        (
            "Governing authority",
            comp["official_commission_name"],
            end["board_name"] if end else f"{state['name']} state licensing board (verify directly)",
        ),
        (
            "Published fees",
            compact_pathway_fee_text(comp, rec),
            board_route_fee_text(end),
        ),
        (
            "Application route / key rule",
            compact_pathway_rule_text(comp, rec, state),
            board_route_rule_text(state, rec, end),
        ),
    ]
    rows_html = "".join(
        f"<tr><td>{esc(label)}</td><td>{esc(left)}</td><td>{esc(right)}</td></tr>"
        for label, left, right in rows
    )
    pathway_column = (
        f"{comp['short_name']} Pathway" if comp["short_name"].endswith("Compact")
        else f"{comp['short_name']} Compact Pathway"
    )
    return f"""
<article class="panel detail-card pathway-compare-card" id="pathway-comparison">
  <h2>Pathway Comparison: {esc(comp['short_name'])} vs. Independent {esc(state['name'])} Board Route</h2>
  <p class="small muted" style="margin-bottom:12px;">Compare the compact pathway with the state board's independent application route for this state pair.</p>
  <div class="table-scroll">
    <table class="data-table pathway-compare-table">
      <thead><tr><th scope="col">Dimension</th><th scope="col">{esc(pathway_column)}</th><th scope="col">Independent {esc(state['name'])} Board Route</th></tr></thead>
      <tbody>{rows_html}</tbody>
    </table>
  </div>
  <p class="table-footnote"><strong>Guide only:</strong> confirm current requirements, fees and eligibility with the official commission or state licensing board before applying or practicing.</p>
</article>"""


def page_detail(comp: dict, state: dict) -> str:
    slug = comp["slug"]
    code = state["code"]
    rec = RECORD_BY[(slug, code)]
    status = rec["status"]
    ans = bluf_detail(comp, rec, state)
    h1 = f"Is {state['name']} {article_short(comp)} state?"
    url_path = f"/compacts/{slug}/{state['slug']}/"
    title = f"Is {state['name']} {article_short(comp)} state? {STATUS_SHORT[status]} | Compact Index"
    end_for_desc = ENDORSEMENT_BY.get((slug, code))
    if status == "not_member":
        if is_no_endorsement(end_for_desc):
            desc = f"{ans} Official Texas BHEC application requirements, excerpt and source for {state['name']} and the {comp['name']}."
        elif is_endorsement_route(end_for_desc):
            desc = f"{ans} Status, dates, fees, official excerpt and license-by-endorsement guidance for {state['name']} and the {comp['name']}."
        elif is_single_state_application(end_for_desc):
            desc = f"{ans} Status, dates, fees, official excerpt and state license application guidance for {state['name']} and the {comp['name']}."
        else:
            desc = f"{ans} Status, dates, fees, official excerpt and independent state board application guidance for {state['name']} and the {comp['name']}."
    else:
        desc = f"{ans} Status, dates, fees, official excerpt and licensing guidance for {state['name']} and the {comp['name']}."
    # Every detail meta description must stay within 160 characters.
    if len(desc) > 160:
        fallback = f"{ans} Status, dates, fees and official source for {state['name']}."
        desc = fallback if len(fallback) <= 160 else ans
    desc = _clamp_meta_description(desc, 160)
    role = role_label(rec) or "Standard"
    if status == "not_member":
        fee_label = f"{comp['short_name']} fee"
        fee_value = "Not applicable"
    else:
        fee_label = "State fee"
        fee_value = imlc_fee_state_display(rec) or fmt_fee(rec["state_fee_usd"])
    fact_extra_rows = record_fact_extra_rows(rec)
    imlc_fee_html = imlc_fee_detail_html(rec)
    quote_html = quote_for_record_html(rec)
    evd = rec["evidence"]

    guide_chip = (
        '<a class="chip-link" href="/guides/california-rn-endorsement/">California RN endorsement checklist &rarr;</a>'
        if slug == "nlc" and code == "CA" else ""
    )
    guide_callout = (
        '<article class="panel detail-card" id="ca-rn-guide">'
        '<h2>Applying for a California RN license by endorsement?</h2>'
        '<p style="margin-bottom:0;">California is not an NLC state. The free <a href="/guides/california-rn-endorsement/">California RN license by endorsement checklist</a> walks through the BRN application, the $350 application fee, Live Scan or $49 fingerprint card options, and the records to keep before paying.</p>'
        '</article>'
        if slug == "nlc" and code == "CA" else ""
    )
    ny_end_for_guide = ENDORSEMENT_BY.get(("nlc", "NY"))
    if slug == "nlc" and code == "NY" and ny_end_for_guide:
        ny_fee = fmt_fee(ny_end_for_guide.get("application_fee_usd"))
        ny_permit = re.search(r"limited permit[^$]*\$(\d+)", ny_end_for_guide.get("fee_note", ""), re.I)
        ny_permit_fee = f"${int(ny_permit.group(1)):,}" if ny_permit else "the published Limited Permit fee"
        guide_callout = (
            '<article class="panel detail-card" id="ny-rn-guide">'
            '<h2>Applying for a New York RN license by endorsement?</h2>'
            f'<p style="margin-bottom:0;">New York is not an NLC state. The free <a href="/guides/new-york-rn-endorsement/">New York RN license by endorsement: Form 1 guide</a> '
            f'walks through the NYSED Form 1 application, the {esc(ny_fee)} application fee, the optional {esc(ny_permit_fee)} Limited Permit, '
            'verification and coursework requirements, and the records to keep before paying.</p>'
            '</article>'
        )
        guide_chip = (
            '<a class="chip-link" href="/guides/new-york-rn-endorsement/">New York RN endorsement Form 1 guide &rarr;</a>'
        )
    if slug == "nlc" and code == "IL":
        il_end_for_guide = ENDORSEMENT_BY.get(("nlc", "IL"))
        il_fee = fmt_fee(il_end_for_guide.get("application_fee_usd") if il_end_for_guide else None)
        guide_callout = (
            '<article class="panel detail-card" id="il-rn-guide">'
            '<h2>Applying for an Illinois RN license by endorsement?</h2>'
            f'<p style="margin-bottom:0;">Illinois is not an NLC member state. The free <a href="/guides/illinois-rn-license-endorsement/">Illinois RN license by endorsement guide</a> '
            f'walks through the IDFPR Board of Nursing application, the {esc(il_fee)} endorsement fee, the optional temporary permit and the Live Scan TCN fingerprint steps.</p>'
            '</article>'
        )
        guide_chip = (
            '<a class="chip-link" href="/guides/illinois-rn-license-endorsement/">Illinois RN endorsement guide &rarr;</a>'
        )
    if slug == "nlc" and code == "MA":
        ma_end_for_guide = ENDORSEMENT_BY.get(("nlc", "MA"))
        ma_fee = fmt_fee(ma_end_for_guide.get("application_fee_usd") if ma_end_for_guide else None)
        guide_callout = (
            '<article class="panel detail-card" id="ma-rn-guide">'
            '<h2>Applying for a Massachusetts RN license by reciprocity?</h2>'
            f'<p style="margin-bottom:0;">Massachusetts has enacted the NLC but is not yet issuing multistate licenses. The free <a href="/guides/massachusetts-rn-license-endorsement/">Massachusetts RN license by reciprocity and endorsement guide</a> '
            f'walks through the Board of Registration in Nursing application, the {esc(ma_fee)} application fee, the $30 per-license verification fee and the background-check checklist.</p>'
            '</article>'
        )
        guide_chip = (
            '<a class="chip-link" href="/guides/massachusetts-rn-license-endorsement/">Massachusetts RN reciprocity guide &rarr;</a>'
        )
    if slug == "counseling" and code == "TX":
        guide_callout = (
            '<article class="panel detail-card" id="tx-lpc-guide">'
            '<h2>Applying for a Texas LPC license from another jurisdiction?</h2>'
            '<p style="margin-bottom:0;">Texas does not offer licensure by endorsement for LPCs. The free <a href="/guides/texas-lpc-license-requirements/">Texas LPC license requirements guide</a> '
            'walks through the BHEC independent application, fingerprint instructions after application, the NPDB self-query report and official transcripts, with the published fee shown as Not published.</p>'
            '</article>'
        )
        guide_chip = (
            '<a class="chip-link" href="/guides/texas-lpc-license-requirements/">Texas LPC license requirements guide &rarr;</a>'
        )
    other_cards = []
    for oslug in COMPACT_ORDER:
        if oslug == slug:
            continue
        ocomp = COMPACT_BY_SLUG[oslug]
        orec = RECORD_BY[(oslug, code)]
        other_cards.append(f"""
<a class="other-card" href="/compacts/{oslug}/{state['slug']}/">
  <span class="other-card-mini">{esc(ocomp['short_name'])}</span>
  <b>{esc(ocomp['name'])}</b>
  {status_badge(orec['status'], short=True)}
</a>""")

    jobs_note = nlc_detail_jobs_note(state, status, jobs_mode()) if slug == "nlc" else ""
    nodes = [
        webpage_node(url_path, title, desc),
        breadcrumb_node(url_path, [("Home", "/"), ("Compacts", "/compacts/"), (comp["name"], f"/compacts/{slug}/"), (state["name"], url_path)]),
    ]
    _vn = video_embed_node(url_path)
    if _vn:
        nodes.append(_vn)

    body = f"""
<section class="detail-hero status-{status}">
  <div class="wrap">
    {breadcrumbs([('Home', '/'), ('Compacts', '/compacts/'), (comp['short_name'], f'/compacts/{slug}/'), (state['name'], None)])}
    <div class="detail-grid-hero">
      <div>
        <span class="eyebrow">{esc(comp['short_name'])} &middot; {esc(state['name'])} &middot; {esc(state['region'])}</span>
        <h1>{esc(h1)}</h1>
        <p class="detail-answer">{esc(ans)}</p>
        <div class="hero-meta">
          {status_badge(status, large=True)}
          <span class="meta-pill">Checked <b>{fmt_date_long()}</b></span>
          <span class="meta-pill">Official total <b>{comp['official_member_total']}</b></span>
        </div>
      </div>
      <aside class="status-ticket" aria-label="{esc(state['name'])} record summary">
        <div class="status-ticket-top">
          <div><div class="ticket-code">{esc(code)}</div><div class="ticket-state">{esc(state['name'])}</div></div>
          {status_badge(status, large=True)}
        </div>
        <div class="ticket-divider"></div>
        <div class="ticket-meta">
          <div><span>Compact</span><b>{esc(comp['short_name'])}</b></div>
          <div><span>Role</span><b>{esc(role)}</b></div>
          <div><span>Effective</span><b>{fmt_date(rec['effective_date'])}</b></div>
          <div><span>{esc(fee_label)}</span><b>{esc(fee_value)}</b></div>
        </div>
      </aside>
    </div>
  </div>
</section>

<section class="section section-tight">
  <div class="wrap">
    <div class="detail-layout">
      <div class="detail-main">
        <article class="panel detail-card">
          <h2>What this status means</h2>
          {detail_what_it_means(comp, rec, state)}
          <h3>Official source excerpt</h3>
          {quote_html}
          {imlc_fee_html}
          <p class="small muted" style="margin:12px 0 0;">Official source checked {fmt_date(evd['checked_at'])}. Status reflects the official participant list as of {fmt_date_long()}. {correction_hint()}</p>
        </article>

        {guide_callout}

        {video_embed_html(url_path)}

        {detail_pathway(comp, rec, state)}

        {detail_pathway_comparison(comp, rec, state)}

        <article class="panel detail-card">
          <h2>Other compacts in {esc(state['name'])}</h2>
          <p class="small muted" style="margin-bottom:12px;">Jump sideways to the same state across the other five health-profession compacts.</p>
          <div class="other-compacts">{''.join(other_cards)}</div>
          <div class="related-row">
            <div class="related-links">
              <a class="chip-link" href="/states/{state['slug']}/">&larr; All six compacts for {esc(state['name'])}</a>
              <a class="chip-link" href="/compacts/{slug}/">All {esc(comp['short_name'])} states</a>
              {guide_chip}
            </div>
          </div>
        </article>
      </div>

      <aside class="detail-side">
        <div class="panel">
          <h2>Record at a glance</h2>
          <dl class="fact-list">
            <div><dt>State</dt><dd><a href="/states/{state['slug']}/">{esc(state['name'])} ({esc(code)})</a></dd></div>
            <div><dt>Compact</dt><dd><a href="/compacts/{slug}/">{esc(comp['name'])}</a></dd></div>
            <div><dt>Status</dt><dd>{status_badge(status)}</dd></div>
            <div><dt>Special role</dt><dd>{esc(role)}</dd></div>
            <div><dt>Enacted</dt><dd>{fmt_date(rec['enacted_date'])}</dd></div>
            <div><dt>Effective</dt><dd>{fmt_date(rec['effective_date'])}</dd></div>
            <div><dt>{esc(fee_label)}</dt><dd>{esc(fee_value)}</dd></div>
            {fact_extra_rows}
            <div><dt>Official total</dt><dd>{comp['official_member_total']} jurisdictions</dd></div>
          </dl>
        </div>
        <div class="panel">
          <h2>Next steps</h2>
          <p class="small muted" style="margin-bottom:12px;">Check a pair or read the full compact profile, fees and eligibility rules.</p>
          <div class="pathway-actions">
            <a class="btn btn-teal btn-sm" href="/tools/checker/?compact={slug}&amp;target={code}">Check from my state &rarr;</a>
            <a class="btn btn-ghost btn-sm" href="/compacts/{slug}/">Compact profile</a>
            <a class="btn btn-ghost btn-sm" href="{esc(comp['official_home_url'])}" target="_blank" rel="noopener">Official site &nearr;</a>
          </div>
        </div>
      </aside>
    </div>
    {jobs_note}
  </div>
</section>
{detail_bordering_section(comp, state, slug)}
"""
    return render_shell(url_path, title, desc, body, current="compacts", jsonld_nodes=nodes, needs_js=False, body_class="page-detail")


# ---------------------------------------------------------------------------
# Checker page
# ---------------------------------------------------------------------------
def page_checker() -> str:
    static_rows = [
        ("TX → CA Nursing", "NLC", "No — California is not an NLC state.", "/compacts/nlc/california/"),
        ("NY → FL PSYPACT", "PSYPACT", "Not yet — New York has enacted PSYPACT, but it is not yet effective.", "/compacts/psypact/new-york/"),
        ("TX → CO Counseling", "Counseling", "No pathway yet — Texas is not a Counseling Compact state, and Colorado has enacted the compact but is not yet issuing.", "/compacts/counseling/colorado/"),
        ("TX → FL Nursing", "NLC", "A compact pathway may be available — both Texas and Florida are active NLC states; verify your multistate license and primary residence.", "/compacts/nlc/florida/"),
        ("CA → TX Medicine", "IMLC", "No — California is not an IMLC member and cannot serve as a State of Principal License.", "/compacts/imlc/california/"),
        ("OH → FL Social Work", "Social Work", "No pathway yet — Ohio has enacted the compact but is not yet issuing, and Florida has pending legislation.", "/compacts/social-work/ohio/"),
    ]
    rows_html = "".join(
        f'<tr><td><strong>{esc(a)}</strong></td><td>{esc(b)}</td><td>{esc(c)}</td><td><a class="source-link" href="{d}">Open record &rarr;</a></td></tr>'
        for a, b, c, d in static_rows
    )
    defs = "".join(
        f'<div class="status-def">{status_badge(s)}<p>{esc(STATUS_DEFINITION[s])}</p></div>' for s in STATUS_ORDER
    )
    qas = [
        ("How does the practice checker decide a result?", "It compares the official status of your home state and target state for the selected compact, and explains each state's role separately. Compact authority may be available only when both states are active and you meet the compact's eligibility rules. Enacted-but-not-yet-issuing and pending states are not active; for a non-member state, the result points to the state licensing board's independent application requirements. When a state board lists more than one application path, the result links to the board's official path comparison page so you can choose the right form before applying."),
        ("Does a non-member state block me from practicing there?", "No. Non-membership means the compact pathway does not apply. Check that state's licensing board for its independent application requirements for out-of-state practitioners, including whether a single-state license is available."),
        ("Why does the checker show “Not yet” for an enacted state?", "Enacted legislation is not the same as active practice authority. Until the state or commission confirms that compact licenses, privileges, or authorizations are being issued and accepted, the status stays implementing."),
        ("Is a compact the same as state-to-state license reciprocity or licensure by endorsement?", "No. A licensure compact is a formal agreement among participating states that creates a shared multistate license, privilege or authorization for eligible licensees. Licensure by endorsement is a separate application to one state board, which reviews your existing license and qualifications before deciding whether to issue its own license. State-to-state license reciprocity is a broad term for when a board recognizes an out-of-state license or credentials, and everyday nursing license reciprocity can mean either the NLC multistate license or a board's endorsement route. Check the specific board's rules; a compact does not apply in a non-member state."),
    ]
    compact_count = len(COMPACTS)
    jurisdiction_count = len(STATES)
    record_count = len(RECORDS)
    route_count = len(ENDORSEMENTS)
    status_count = len(STATUS_ORDER)
    metric_items = [
        (compact_count, "Health Compacts"),
        (jurisdiction_count, "Jurisdictions (50 States + DC)"),
        (record_count, "State-Compact Records"),
        (route_count, "Verified State Board Routes"),
        (status_count, "Official Status Categories"),
        (0, "Account or Login Required"),
    ]
    metrics_html = "".join(
        f'<div class="evidence-metric"><b>{n}</b><span>{esc(label)}</span></div>' for n, label in metric_items
    )
    metrics_aria = (
        f"{compact_count} Health Compacts, {jurisdiction_count} Jurisdictions (50 States + DC), "
        f"{record_count} State-Compact Records, {route_count} Verified State Board Routes, "
        f"{status_count} Official Status Categories, 0 Account or Login Required"
    )
    checker_compare_rows = [
        (
            "Active Compact Pathway",
            "Compact authority is available in active participating states, subject to the compact's eligibility rules and any state-specific requirements.",
            "The compact commission sets shared eligibility rules; the state licensing board issues or accepts the compact license, privilege or authorization.",
            "Commission and state fees vary by compact and state. Check the official commission fee page and the state board before paying.",
            "Confirm your license type, home-state residence or State of Principal License, and any required jurisprudence exam before practicing.",
        ),
        (
            "Enacted / Implementing (Not Yet Issuing)",
            "The legislature has enacted the compact, but the state is not yet issuing or accepting compact authority.",
            "The state licensing board and compact commission during implementation; compact authority begins only after official launch confirmation.",
            "No compact privilege fee is available while the state is not yet issuing. Do not pay a compact fee before launch is confirmed.",
            "Enacted is not active. Wait for official commission or state board confirmation before relying on compact authority.",
        ),
        (
            "Non-Member State (Independent Board Route)",
            "The compact pathway is not available in this state; no compact privilege or multistate license is recognized here.",
            "The state licensing board controls its own independent application, eligibility review and licensure decision.",
            "State board application fees apply separately. Amounts vary by board and are not set by the compact commission.",
            "Verify the state board's independent requirements directly. Some states offer a single-state license by endorsement, some process out-of-state applicants through a state license application with their own conditions, and others, such as Texas LPC licensure, explicitly do not offer licensure by endorsement.",
        ),
    ]
    checker_compare_html = "".join(
        "<tr><td><strong>" + esc(row[0]) + "</strong></td>"
        + "".join(f"<td>{esc(value)}</td>" for value in row[1:])
        + "</tr>"
        for row in checker_compare_rows
    )
    imlc_definition = COMPACT_BY_SLUG["imlc"]["summary_quote"]
    sw_fee_statement = COMPACT_BY_SLUG["social-work"]["commission_fees"]
    imlc_quote_html = quote_block(
        imlc_definition["verbatim_quote"], imlc_definition["source_url"], imlc_definition["checked_at"],
        "Official IMLC Commission definition", small=True,
    )
    sw_quote_html = quote_block(
        sw_fee_statement["verbatim_quote"], sw_fee_statement["source_url"], sw_fee_statement["checked_at"],
        "Official Social Work Licensure Compact Commission statement", small=True,
    )
    url_path = "/tools/checker/"
    title = "Can I Practice in Another State? U.S. Licensure Compact Checker | Compact Index"
    desc = "Can you practice in another state? Check six U.S. health licensure compacts across 50 states and DC with official status, fees and source links. Free, no login."
    body = f"""
<section class="page-hero">
  <div class="wrap">
    {breadcrumbs([('Home', '/'), ('Checker', None)])}
    <span class="eyebrow">Practice checker</span>
    <h1>Can I Practice in Another State? U.S. Licensure Compact Checker</h1>
    <p class="lead checker-direct-answer">A compact pathway may be available when your home license state and target practice state are active in the same health licensure compact. Compact Index compares six U.S. health-profession compacts across 50 states and the District of Columbia, separates active, implementing, pending and non-member states, explains home-state and target-state requirements, and links to official sources. Free, no login.</p>
  </div>
</section>

<nav class="page-jump-bar" aria-label="On this page">
  <div class="wrap page-jump-bar-inner">
    <a href="#checker">Checker</a>
    <a href="#key-numbers">Key numbers</a>
    <a href="#what-this-checker-compares">Scope</a>
    <a href="#pathway-comparison">Pathways</a>
    <a href="#official-excerpts">Excerpts</a>
    <a href="#popular-checks">Popular checks</a>
    <a href="#checker-faq">FAQ</a>
  </div>
</nav>

<section class="section section-tight" id="checker">
  <div class="wrap">
    <div class="checker-page-grid">
      <div class="checker-card">
        <div class="checker-card-head">
          <div><h2>Practice pathway checker</h2><p>Six compacts, 51 jurisdictions, one clear answer.</p></div>
          <span class="checker-tag">Free tool</span>
        </div>
        {checker_form("checker")}{checker_jobs_config_script()}
      </div>
      <div class="info-stack">
        <div class="panel info-tile">
          <h2>How to read a result</h2>
          <p>The result card shows both states' statuses. It is a guide to the pathway, not a license approval.</p>
          <div class="status-defs">{defs}</div>
        </div>
        <div class="callout info" style="margin:0;">
          <div class="callout-mark" aria-hidden="true">i</div>
          <div>
            <h3 style="font-family:var(--font-sans);font-size:14px;font-weight:800;letter-spacing:0;margin-bottom:3px;">Enacted is not active</h3>
            <p>If a state shows “Enacted — Not Yet Issuing,” the law has passed but compact authority is not available yet. Do not confuse a legislative win with permission to practice.</p>
          </div>
        </div>
      </div>
    </div>
  </div>
</section>

<section class="section section-tight checker-metrics-section" id="key-numbers">
  <div class="wrap">
    <div class="evidence-metrics" aria-label="{esc(metrics_aria)}">{metrics_html}</div>
  </div>
</section>

<section class="section section-rule" id="what-this-checker-compares">
  <div class="wrap two-col">
    <div class="panel content-block">
      <span class="eyebrow">Definition &amp; scope</span>
      <h2>What This Checker Compares — and What It Does Not</h2>
      <p>An interstate licensure compact is a formal agreement among participating states, enacted into law by each member state, that creates a shared pathway for licensed professionals who meet common requirements.</p>
      <p>Compact authority differs from state-to-state license reciprocity and licensure by endorsement. A compact creates a shared multistate pathway among member states; licensure by endorsement is a separate application to one state board; and nursing license reciprocity in everyday use can mean either the NLC multistate license or a board's endorsement process. A compact does not apply in a non-member state.</p>
      <p>This checker covers six health-profession compacts: the Nurse Licensure Compact (NLC), the Psychology Interjurisdictional Compact (PSYPACT), the Counseling Compact, the Social Work Licensure Compact, the Physical Therapy Compact (PT), and the Interstate Medical Licensure Compact (IMLC).</p>
      <p><strong>What it does not do:</strong> it does not issue, renew or approve a license, privilege or authorization, does not determine individual eligibility, and does not replace an official commission or state board decision.</p>
      <p class="small muted canonical-definition">{esc(CANONICAL_DEFINITION)}</p>
    </div>
    <div class="panel content-block">
      <span class="eyebrow">How to use</span>
      <h2>How to use this checker</h2>
      <ol class="checker-steps">
        <li>Select your profession / compact (NLC, PSYPACT, Counseling, Social Work, PT, or IMLC).</li>
        <li>Choose your home license state (the state issuing your active license or SPL). For the NLC, choose your primary state of residence; a single-state RN license is not the same as an NLC multistate license.</li>
        <li>Choose your target practice state (where the patient or client is located).</li>
        <li>Review the official status, key verification conditions, and direct link to the commission or state board.</li>
      </ol>
    </div>
  </div>
</section>

<section class="section section-rule" id="pathway-comparison">
  <div class="wrap">
    <div class="table-panel">
      <div class="table-wrap-head">
        <div><h2>Compare three cross-state practice pathways</h2><p>What each status means for authority today, who controls licensing, fees and items to verify.</p></div>
        <span class="table-count"><b>3</b> pathways</span>
      </div>
      <div class="table-scroll">
        <table class="data-table checker-compare-table">
          <thead><tr><th>Pathway</th><th>Authority Today</th><th>Who Controls Licensing</th><th>Fee Structure</th><th>Key Watch-Out</th></tr></thead>
          <tbody>{checker_compare_html}</tbody>
        </table>
      </div>
      <p class="table-footnote"><strong>Reference only:</strong> pathway labels summarize general rules; confirm your state pair in the checker and with the official commission or state board before paying any fee or practicing.</p>
    </div>
  </div>
</section>

<section class="section section-rule" id="official-excerpts">
  <div class="wrap">
    <div class="section-head"><div><span class="eyebrow">Official source excerpts</span><h2>Backed by official commission text.</h2><p>These excerpts are stored from the official commission pages and link to the original source.</p></div></div>
    <div class="source-quote-grid">{imlc_quote_html}{sw_quote_html}</div>
  </div>
</section>

<section class="section section-rule" id="popular-checks">
  <div class="wrap">
    <div class="table-panel">
      <div class="table-wrap-head">
        <div><h2>Popular checks — static reference</h2><p>These examples are server-rendered and work without JavaScript. Click through for the full official excerpt.</p></div>
        <span class="table-count"><b>6</b> examples</span>
      </div>
      <div class="table-scroll">
        <table class="data-table compact-table preset-table">
          <thead><tr><th>Check</th><th>Compact</th><th>Result</th><th>Record</th></tr></thead>
          <tbody>{rows_html}</tbody>
        </table>
      </div>
      <p class="table-footnote"><strong>No guesswork on non-members:</strong> the compact pathway fails in a non-member state. Check that state's licensing board for its independent application requirements; some states offer a single-state license by endorsement and others, such as Texas LPC licensure, explicitly do not offer licensure by endorsement.</p>
    </div>
  </div>
</section>

<section class="section section-rule" id="checker-faq">
  <div class="wrap">
    <div class="section-head"><div><span class="eyebrow">Questions</span><h2>Checker FAQ</h2></div></div>
    <div class="faq-list" style="max-width:860px;">
      {''.join(f'<div class="faq-item"><h3>{esc(q)}</h3><p>{esc(a)}</p></div>' for q, a in qas)}
    </div>
  </div>
</section>
"""
    nodes = organization_nodes() + [
        webpage_node(url_path, title, desc),
        breadcrumb_node(url_path, [("Home", "/"), ("Checker", url_path)]),
        {
            "@type": ["WebApplication", "SoftwareApplication"],
            "@id": SITE_URL + url_path + "#checker-app",
            "name": "Compact Index Practice Checker",
            "url": SITE_URL + url_path,
            "applicationCategory": "ReferenceApplication",
            "operatingSystem": "Any",
            "isAccessibleForFree": True,
            "publisher": {"@id": SITE_URL + "/#organization"},
            "browserRequirements": "Requires JavaScript for instant results; static tables and links remain available without it.",
            "offers": {"@type": "Offer", "price": "0", "priceCurrency": "USD"},
        },
        faq_node(url_path, qas),
    ]
    return render_shell(
        url_path, title, desc, body, current="checker", jsonld_nodes=nodes, needs_js=True,
        extra_scripts=["/assets/jobs-validity.js"] if jobs_mode() == "live" else None,
        body_class="page-checker",
    )


# ---------------------------------------------------------------------------
# Changes page
# ---------------------------------------------------------------------------
def split_changes() -> tuple[list[dict], list[dict]]:
    """Split verified milestones into confirmed (<= DATA_AS_OF) and upcoming (> DATA_AS_OF)."""
    confirmed = sorted(
        (ch for ch in CHANGES if ch["date"] <= DATA_AS_OF),
        key=lambda x: x["date"],
        reverse=True,
    )
    upcoming = sorted(
        (ch for ch in CHANGES if ch["date"] > DATA_AS_OF),
        key=lambda x: x["date"],
    )
    return confirmed, upcoming


def _change_card(ch: dict, upcoming: bool = False) -> str:
    comp = COMPACT_BY_SLUG[ch["compact_slug"]]
    if upcoming:
        badge = "Scheduled — not yet confirmed"
        note = (
            f'<p class="small muted" style="margin:10px 0 0;">Scheduled / planned milestone. '
            f'Confirm official implementation after {fmt_date(ch["date"])} before relying on it.</p>'
        )
    else:
        badge = "Confirmed milestone"
        note = ""
    return f"""
<article class="card timeline-item" id="{esc(ch['id'])}" data-compact="{esc(comp['slug'])}" data-change-group="{'upcoming' if upcoming else 'confirmed'}">
  <div class="timeline-date"><time datetime="{esc(ch['date'])}">{fmt_date(ch['date'])}</time><small>{esc(comp['short_name'])}</small></div>
  <div class="timeline-body">
    <div class="timeline-top">
      <a class="compact-abbr" href="/compacts/{comp['slug']}/" style="text-decoration:none;">{esc(comp['short_name'])}</a>
      <span class="badge badge-plain">{esc(badge)}</span>
    </div>
    <h2>{esc(ch['title'])}</h2>
    <p>{esc(ch['summary'])}</p>
    {note}
    {quote_block(ch['verbatim_quote'], ch['source_url'], ch['checked_at'], 'Official source quote')}
    <div class="related-row" style="margin-top:12px;">
      <div class="related-links">
        <a class="chip-link" href="/compacts/{comp['slug']}/">{esc(comp['name'])} profile &rarr;</a>
        <a class="chip-link" href="{esc(ch['source_url'])}" target="_blank" rel="noopener">{esc(source_domain(ch['source_url']))} &nearr;</a>
      </div>
    </div>
  </div>
</article>"""


def page_changes() -> str:
    confirmed, upcoming = split_changes()
    confirmed_html = "".join(_change_card(ch) for ch in confirmed)
    upcoming_html = "".join(_change_card(ch, upcoming=True) for ch in upcoming)
    ordered = sorted(CHANGES, key=lambda x: x["date"], reverse=True)
    upcoming_section = ""
    if upcoming_html:
        upcoming_section = f"""
<section class="section section-rule" style="padding-top:20px;" id="upcoming" data-change-section="upcoming">
  <div class="wrap">
    <div class="section-head">
      <div>
        <span class="eyebrow">Scheduled / planned</span>
        <h2>Upcoming Scheduled Milestones</h2>
        <p>Scheduled dates after {esc(fmt_date_long())}. These are planned milestones, not confirmed active authority; verify with the official commission after the scheduled date.</p>
      </div>
    </div>
    <div class="timeline">{upcoming_html}</div>
  </div>
</section>"""
    url_path = "/changes/"
    title = "Verified U.S. Licensure Compact Changes & Milestones | Compact Index"
    desc = f"Official-source timeline of {len(CHANGES)} verified U.S. licensure compact milestones: confirmed changes through {fmt_date_long()} and upcoming scheduled dates across six compacts."
    body = f"""
<section class="page-hero">
  <div class="wrap">
    {breadcrumbs([('Home', '/'), ('Changes', None)])}
    <span class="eyebrow">Verified changes</span>
    <h1>What changed, when, and where it says so.</h1>
    <p class="lead">A dated log of official compact milestones: live launches, effective dates, enactments and map updates. Confirmed changes are separated from upcoming scheduled dates. Every entry carries the exact official quote and a link to the source page.</p>
    <div class="hero-meta">
      <span class="meta-pill"><b>{len(confirmed)}</b> confirmed</span>
      <span class="meta-pill"><b>{len(upcoming)}</b> scheduled</span>
      <span class="meta-pill">Checked <b>{fmt_date_long()}</b></span>
      <a class="meta-pill" href="/changes/feed.xml"><b>Atom feed &nearr;</b></a>
    </div>
  </div>
</section>

<section class="section section-tight" style="padding-bottom:0;">
  <div class="wrap">
    <div class="table-toolbar" role="search" data-explore="changes" aria-label="Filter verified changes">
      <div class="filter-chips" role="group" aria-label="Filter by compact" data-chip-group="compact">
        <button type="button" class="filter-chip is-active" data-chip data-value="all" aria-pressed="true">All</button>
        <button type="button" class="filter-chip" data-chip data-value="nlc" aria-pressed="false">NLC</button>
        <button type="button" class="filter-chip" data-chip data-value="psypact" aria-pressed="false">PSYPACT</button>
        <button type="button" class="filter-chip" data-chip data-value="counseling" aria-pressed="false">Counseling</button>
        <button type="button" class="filter-chip" data-chip data-value="social-work" aria-pressed="false">Social Work</button>
        <button type="button" class="filter-chip" data-chip data-value="pt" aria-pressed="false">PT</button>
        <button type="button" class="filter-chip" data-chip data-value="imlc" aria-pressed="false">IMLC</button>
      </div>
      <div class="filter-chips" role="group" aria-label="Filter by change status" data-chip-group="group">
        <button type="button" class="filter-chip is-active" data-chip data-value="all" aria-pressed="true">All</button>
        <button type="button" class="filter-chip" data-chip data-value="confirmed" aria-pressed="false">Confirmed</button>
        <button type="button" class="filter-chip" data-chip data-value="upcoming" aria-pressed="false">Upcoming</button>
      </div>
      <input type="search" class="toolbar-input" data-filter="search" placeholder="Search changes, states or compacts" aria-label="Search verified changes by keyword" autocomplete="off">
      <button type="button" class="btn btn-ghost btn-sm filter-reset" data-reset>Reset</button>
      <span class="filter-count" data-filter-count aria-live="polite">Showing {len(CHANGES)} of {len(CHANGES)} changes</span>
      <div class="table-empty" data-filter-empty hidden><p><strong>No verified changes match these filters.</strong> Try another compact, group or keyword.</p><button type="button" class="btn btn-ghost btn-sm" data-reset>Reset filters</button></div>
    </div>
  </div>
</section>

<section class="section section-tight" id="confirmed" data-change-section="confirmed">
  <div class="wrap">
    <div class="section-head">
      <div>
        <span class="eyebrow">Verified through {esc(fmt_date_long())}</span>
        <h2>Confirmed Official Changes</h2>
        <p>Milestones dated on or before {esc(fmt_date_long())}, ordered newest first, each tied to an official source quote.</p>
      </div>
    </div>
    <div class="timeline">{confirmed_html}</div>
  </div>
</section>
{upcoming_section}
<section class="section section-rule" style="padding-top:20px;">
  <div class="wrap">
    <div class="related-row">
      <div class="related-links">
        <a class="chip-link" href="/compacts/">&larr; All compacts</a>
        <a class="chip-link" href="/tools/checker/">Check a state pair &rarr;</a>
        <a class="chip-link" href="/guides/social-work-compact-2027-timeline/">Social Work Compact 2027 timeline &rarr;</a>
      </div>
      <span class="small muted">Confirmed entries are ordered newest first. Dates reflect the milestone as published by the official source.</span>
    </div>
  </div>
</section>
"""
    nodes = [
        webpage_node(url_path, title, desc),
        breadcrumb_node(url_path, [("Home", "/"), ("Changes", url_path)]),
        {
            "@type": "ItemList",
            "@id": SITE_URL + url_path + "#timeline",
            "name": "Verified compact changes and milestones",
            "itemListElement": [
                {"@type": "ListItem", "position": i, "name": ch["title"], "url": SITE_URL + f"/changes/#{ch['id']}"}
                for i, ch in enumerate(ordered, 1)
            ],
        },
    ]
    return render_shell(url_path, title, desc, body, current="changes", jsonld_nodes=nodes, alternate_feed=True)

# ---------------------------------------------------------------------------
# Terms, privacy & refunds page
# ---------------------------------------------------------------------------
def page_terms() -> str:
    url_path = "/terms/"
    title = "Terms, Privacy & Refunds | Compact Index"
    desc = "Compact Index terms of use, about and editorial independence, corrections process, privacy policy and refund policy for the one-time digital Playbook."
    terms_toc = [
        ("about", "About & Editorial Independence"),
        ("terms-of-use", "Terms of Use & Disclaimer"),
        ("privacy-policy", "Privacy Policy"),
        ("refund-policy", "Digital Products & Refund Policy"),
        ("corrections", "Corrections & How to Report an Error"),
        ("contact-support", "Contact & Support"),
    ]
    terms_mode = jobs_mode()
    terms_jobs_use = ""
    terms_jobs_privacy = ""
    if terms_mode == "live":
        terms_endpoint_intro = " When live remote RN jobs are enabled, the listing page requests job summaries from the same-origin address /api/jobs/remote-rn, and individual job detail pages are server-rendered under /jobs/remote-rn/."
        terms_api_sentence = " The listing page requests job summaries from the same-origin address /api/jobs/remote-rn, and individual job detail pages are server-rendered under /jobs/remote-rn/."
    elif terms_mode == "sample":
        terms_endpoint_intro = " Job listings in the current example mode are static dated research examples embedded in the page; no job API request is made."
        terms_api_sentence = " In this example mode the listed roles are static dated research examples embedded in the page; no job API request is made and no employer feed is contacted."
    else:
        terms_endpoint_intro = ""
        terms_api_sentence = ""
    if terms_mode != "off":
        jobs_label = "RN Job Examples" if terms_mode == "sample" else "Remote RN Jobs"
        sample_note = (
            " In the current example mode, the listed roles are dated historical research examples, not live openings."
            if terms_mode == "sample" else ""
        )
        terms_jobs_use = f"""
      <h3>Remote RN job listings</h3>
      <p>When the <a href="{JOBS_PAGE_PATH}">{jobs_label}</a> feature is available, Compact Index summarizes requirements stated in employers&rsquo; public job postings for general reference.{sample_note} Listings are not licensure advice and are not an employer&rsquo;s offer, decision or endorsement; Compact Index is not affiliated with any employer or state board. Applications are completed on the employer&rsquo;s own website under the employer&rsquo;s terms. Listings may close at any time and are removed when a re-check fails, when a stated deadline passes, or after 48 hours without re-verification. Employer requirements are separate from compact rules; confirm both with the employer and the relevant state board.</p>"""
        terms_jobs_privacy = f"""
      <h3>Job listing search and browser storage</h3>
      <p>When the remote RN job listing page or a job comparison entry is available, the controlled filters and sorting you choose are kept in the page URL so the view can be shared or restored. Free-text search is different: it is kept only in page memory and in your browser&rsquo;s sessionStorage under the key &ldquo;compact-rn-jobs-view&rdquo; for the current tab (cleared when the browser tab is closed) and is never written to the URL. If you open an older link that carries a free-text search parameter, the page applies it once and immediately removes it from the address bar. A stored copy of the view &mdash; the URL query, scroll position, any expanded job cards, shortlisted comparison items, a timestamp and any free-text search &mdash; is kept in sessionStorage under the same key; if your browser blocks sessionStorage, filtering and search still work for the current page view.{terms_api_sentence} Opening an employer&rsquo;s posting or application link takes you to the employer&rsquo;s website under its own privacy policy; Compact Index does not add your search text or filters to that link. We do not ask for a r&eacute;sum&eacute;, license number or account for this feature.</p>"""
    hero_html = f"""
<section class="page-hero">
  <div class="wrap">
    {breadcrumbs([('Home', '/'), ('Terms, Privacy & Refunds', None)])}
    <span class="eyebrow">Policies &amp; support</span>
    <h1>Terms, Privacy &amp; Refunds.</h1>
    <p class="lead">Plain-language policies for using Compact Index and for the optional digital products linked from our pricing page. Last updated {fmt_date_long(POLICY_UPDATED)}.</p>
    <div class="hero-meta">
      <span class="meta-pill">Independent reference</span>
      <span class="meta-pill">No accounts or login</span>
      <span class="meta-pill"><a href="mailto:{esc(SUPPORT_EMAIL)}">{esc(SUPPORT_EMAIL)}</a></span>
    </div>
  </div>
</section>"""
    content = f"""

    <article class="panel content-block legal-block" id="about">
      <h2>About &amp; Editorial Independence</h2>
      <p>Compact Index is an official-source reference website maintained by an independent developer. It is not affiliated with, endorsed by, or operated by any state licensing board or interstate compact commission. We do not retain a licensed attorney or a licensed practitioner to review individual records case by case, and nothing here is legal advice or a licensure approval.</p>
      <p>Every status, date, fee and requirement is checked against official public commission or state board pages by manual and script-assisted review, and each record shows the date it was checked with a link to the exact source. Corrections are logged publicly below. Funding comes from self-funded operations and optional paid digital guide products; we do not sell personal data.</p>
      <dl class="entity-fact-card" aria-label="Compact Index entity fact card">
        <div><dt>Brand Name</dt><dd>Compact Index</dd></div>
        <div><dt>Category</dt><dd>Independent, official-source reference for U.S. health-profession interstate licensure compacts</dd></div>
        <div><dt>Canonical URL</dt><dd><a href="{SITE_URL}/">{SITE_URL}/</a></dd></div>
        <div><dt>One-Line Definition</dt><dd>{esc(CANONICAL_DEFINITION)}</dd></div>
        <div><dt>Scope</dt><dd>{len(COMPACTS)} compacts &middot; {len(STATES)} jurisdictions &middot; {len(RECORDS)} state-compact records &middot; {len(ENDORSEMENTS)} verified state board records</dd></div>
        <div><dt>Pricing</dt><dd>Free public reference; $39 one-time State-to-State Licensure Playbook</dd></div>
        <div><dt>Data Currency</dt><dd>Verified {fmt_date_long()}</dd></div>
        <div><dt>License Boundary</dt><dd>CC BY 4.0 for Compact Index's original compilation; official excerpts, documents, names and marks belong to their respective official commissions or state agencies.</dd></div>
        <div><dt>Support Contact</dt><dd><a href="mailto:{esc(SUPPORT_EMAIL)}">{esc(SUPPORT_EMAIL)}</a></dd></div>
      </dl>
    </article>

    <article class="panel content-block legal-block" id="terms-of-use">
      <h2>Terms of Use &amp; Independent Reference Disclaimer</h2>
      <p>Compact Index is an independent reference website built from official state board and compact commission sources. We are not affiliated with, endorsed by, or operated by any state licensing board or interstate compact commission. Nothing on this site constitutes legal advice or professional licensure advice.</p>
      <p>Statuses, dates, fees and official excerpts are provided for general information only and may change. Your license eligibility, application decisions and multistate practice authority must be confirmed directly with the official state board or the relevant compact commission before you rely on them or pay any fee.</p>
      <p>Compact Index's original compilation &mdash; record structure, status classification, notes, summaries and documentation &mdash; is licensed under CC BY 4.0. Official excerpts, official documents, and commission or state board names and marks remain the property of their respective official commissions or state agencies and are not licensed under Compact Index's CC BY 4.0 license; when reusing them, keep the original official source attribution and follow that agency's terms of use.</p>{terms_jobs_use}
    </article>

    <article class="panel content-block legal-block" id="privacy-policy">
      <h2>Privacy Policy</h2>
      <p>Compact Index is primarily a static reference website. There are no user accounts, no login and no user database. Most pages are pre-built static files.{terms_endpoint_intro} This policy describes what the site and its service providers process when you visit, email us, or buy the optional Playbook.</p>
      <h3>Website operator and contact</h3>
      <p>Compact Index is operated as an independent reference project by an independent developer. A separate registered company name or postal address is not published on this site. Privacy questions and requests can be sent to <a href="mailto:{esc(SUPPORT_EMAIL)}">{esc(SUPPORT_EMAIL)}</a>.</p>
      <h3>Hosting and access logs</h3>
      <p>The site is hosted on Cloudflare Pages. As hosting and content-delivery provider, Cloudflare processes standard technical request data &mdash; such as IP address, request headers, browser or device type, requested URL and timestamps &mdash; in its network and security logs to deliver the site and protect it against abuse. Compact Index does not keep its own server-side visitor database. Cloudflare's handling of that data is governed by Cloudflare's own privacy policy and terms.</p>
      <h3>Analytics</h3>
      <p>Cloudflare Web Analytics is enabled on the production site. It is configured to measure aggregate page views and traffic patterns without cookies and without tracking visitors across other websites. Cloudflare Web Analytics is designed not to build an advertising profile of you, and we do not run third-party advertising trackers or sell personal data. The hosting and access-log statement above still applies: because any web request involves technical data processed by our hosting provider, this policy does not claim that no personal data or technical request data is ever processed. The absence of cookies does not mean that no technical request data is processed.</p>
      <p>The site loads a small first-party funnel script, /assets/funnel.js, on every page. When you open the pricing page, click a pricing link or the Creem checkout link, or finish a checker result, that script sends a same-origin funnel request to /__funnel/pricing_view, /__funnel/pricing_click, /__funnel/creem_checkout_click or /__funnel/checker_result. These requests are used only for aggregate path counting in our hosting provider&rsquo;s zone analytics: they do not confirm that a purchase was completed, and they do not send your search terms, order number or checkout identifier. The browser sends these requests with a no-referrer policy, so the page URL and any query string are not included in a Referer header. The matching browser-side event records (for example in window.dataLayer) contain only the page path and never the full checkout URL or query string.</p>{terms_jobs_privacy}
      <h3>Email, corrections and support</h3>
      <p>When you email <a href="mailto:{esc(SUPPORT_EMAIL)}">{esc(SUPPORT_EMAIL)}</a> for support, a correction report or a privacy request, we receive your email address, message content and any attachments or links you choose to send. We use that information to answer the request, investigate the reported error and keep a record of corrections. Please do not send patient information, license numbers, identity documents or personal application files; if you have sent any of these by mistake, email us and ask us to delete that support correspondence. Our email service provider processes messages sent to the support mailbox on our behalf.</p>
      <h3>Orders, checkout and refunds</h3>
      <p>Optional paid checkout is hosted by Creem, an external payment provider acting as Merchant of Record. Payment and card details are entered on Creem's checkout and are processed by Creem under its own terms and privacy policy; they never pass through Compact Index servers, and we do not store card information. Compact Index may receive the order number, email address and purchase status needed to answer support or refund requests. Refund requests are handled by email to <a href="mailto:{esc(SUPPORT_EMAIL)}">{esc(SUPPORT_EMAIL)}</a> with your order number as described in the refund policy below.</p>
      <h3>Data retention and deletion requests</h3>
      <p>Support, correction and refund correspondence is kept in the support mailbox so we can respond and maintain the public correction log. We do not publish a fixed retention period because it depends on the request and on accounting or dispute needs. You can ask us to delete support correspondence by emailing <a href="mailto:{esc(SUPPORT_EMAIL)}">{esc(SUPPORT_EMAIL)}</a>; we will confirm what can be deleted and what must be kept for an active order, refund or legal obligation.</p>
      <h3>Third-party services</h3>
      <p>The service providers used to operate this site are Cloudflare (hosting and content delivery, plus aggregate web analytics enabled on the production site), Creem (external checkout and Merchant of Record) and the email provider used for the support mailbox. The support email provider's name and the current contractual terms with these providers are not published on this site; you can ask us by email for current details. Official state board and compact commission websites linked from this site are operated by those agencies under their own privacy policies.</p>
      <p>Optional videos on four pages (three compact pages and the California RN endorsement guide) use a click-to-load placeholder. No YouTube iframe, script or image is requested when a page opens; the video cover preview is self-hosted by this site. Only if you click the &ldquo;Load YouTube video&rdquo; button does your browser fetch the video from YouTube&rsquo;s privacy-enhanced embed domain (youtube-nocookie.com), which sends a network request to Google/YouTube under Google&rsquo;s privacy policy. Privacy-enhanced mode reduces what YouTube stores; it does not mean that no data is transmitted when you choose to load the video.</p>
      <h3>Policy updates</h3>
      <p>We update this policy when the site's practices or service providers change. This policy version is dated {fmt_date_long(POLICY_UPDATED)}; the underlying data release remains dated {fmt_date_long()}.</p>
    </article>

    <article class="panel content-block legal-block" id="refund-policy">
      <h2>Digital Products &amp; Refund Policy</h2>
      <p><b>$39 State-to-State Licensure Playbook.</b> This is a one-time digital download. If you are dissatisfied with the files or have questions, email <a href="mailto:{esc(SUPPORT_EMAIL)}">{esc(SUPPORT_EMAIL)}</a> with your order number within 14 days of purchase to request a full refund.</p>
      <p><b>One-time Playbook only; no annual subscription.</b> The only self-serve individual product currently offered is the $39 one-time State-to-State Licensure Playbook. No auto-renewing annual plan is on sale. Change tracking remains free through the verified changes page and Atom feed. If a future paid plan is introduced, its terms and refund rules will be published here before any billing starts.</p>
      <p><b>B2B custom data agreements.</b> Refunds and terms for custom data feeds and webhook agreements follow the signed written agreement for that engagement.</p>
    </article>

    <article class="panel content-block legal-block" id="corrections">
      <h2>Corrections &amp; How to Report an Error</h2>
      <p>Found a status, date, fee, name or quote that looks wrong? Email <a href="mailto:{esc(SUPPORT_EMAIL)}?subject=Correction%20report%20-%20Compact%20Index">{esc(SUPPORT_EMAIL)}</a> with the subject line &ldquo;Correction report&rdquo; and include the page URL, a short description of the issue and a link to the official source you checked.</p>
      <p><b>Please do not include patient information, license numbers, identity documents or personal application files.</b> A page URL, the wording at issue and an official source link are all we need.</p>
      <p>We review reported errors against the archived official source and update the record with a new checked date when a correction is warranted.</p>
      <h3>Public Correction Log</h3>
      <ul class="correction-log">
        <li><b>{POLICY_UPDATED}</b> &mdash; Updated the California counseling (LPCC) and social work (LCSW) state board entries so the primary entry points to the official California BBS application path comparison pages, with Path A and Path B forms labeled separately; the archived PDF excerpts remain linked as the Path B and Path A source packets respectively.</li>
        <li><b>{DATA_AS_OF}</b> &mdash; Corrected the Texas LPC (counseling) record to state that Texas does not offer licensure by endorsement and to point readers to the Texas BHEC application requirements for applicants licensed in another jurisdiction; removed generic endorsement language from non-member pages without archived state board evidence; and clarified that within the IMLC, Hawaii and Vermont can issue a license but cannot serve as a State of Principal License.</li>
      </ul>
    </article>

    <article class="panel content-block legal-block" id="contact-support">
      <h2>Contact &amp; Support</h2>
      <p>Questions about these policies, a product, or a data record? Email <a href="mailto:{esc(SUPPORT_EMAIL)}">{esc(SUPPORT_EMAIL)}</a>. We normally reply within 1&ndash;2 business days.</p>
      <p>Useful pages: <a href="/pricing/">Pricing</a>, <a href="/dataset/">Open dataset</a> and <a href="/method/">Method &amp; sources</a>.</p>
    </article>
"""
    body = hero_html + f"""
<section class="section section-tight">
{toc_shell(terms_toc, content)}
</section>
"""
    nodes = [
        webpage_node(url_path, title, desc),
        breadcrumb_node(url_path, [("Home", "/"), ("Terms, Privacy & Refunds", url_path)]),
    ]
    return render_shell(url_path, title, desc, body, current="terms", jsonld_nodes=nodes)


def page_thanks() -> str:
    url_path = "/thanks/"
    title = "Playbook Delivery Help | Compact Index"
    desc = "Playbook delivery help: if your payment was successful, check the receipt email from Creem for your download link, spam-folder tips and support details."
    body = f"""
<section class="page-hero"><div class="wrap">
{breadcrumbs([('Home', '/'), ('Delivery help', None)])}
<span class="eyebrow">Delivery help</span>
<h1>Looking for your Playbook download?</h1>
<p class="lead">If your payment was successful, check the receipt email from Creem for your State-to-State Licensure Playbook zip download link.</p>
</div></section>
<section class="section section-tight"><div class="wrap">
<article class="panel content-block">
<h2>If the email has not arrived</h2>
<p>Check your spam, junk and promotions folders, and search for &ldquo;Creem&rdquo; or &ldquo;Compact Index&rdquo;. The receipt is sent to the email address you used at checkout. Creem is the Merchant of Record for this purchase and handles payment and delivery.</p>
<p>Still missing? Email <a href="mailto:{esc(SUPPORT_EMAIL)}">{esc(SUPPORT_EMAIL)}</a> with your order number and the email address used at checkout, and we will help you retrieve it. Refund requests follow the <a href="/terms/#refund-policy">14-day refund policy</a>.</p>
<p><a href="/pricing/">Back to pricing</a> &middot; <a href="/tools/checker/">Open the free checker</a></p>
</article>
</div></section>
"""
    nodes=[webpage_node(url_path,title,desc),breadcrumb_node(url_path,[("Home","/"),("Delivery help",url_path)])]
    return render_shell(url_path,title,desc,body,current="",jsonld_nodes=nodes,noindex=True)

PRICING_ROUTE_STATE_ORDER = ("CA", "NY", "FL", "IL", "MA")
PRICING_ROUTE_TYPE_LABELS = {
    "endorsement": "Endorsement route",
    "single_state_application": "State license application",
}


def pricing_route_records() -> list[dict]:
    """The 25 verified state licensing routes covered by the Playbook worksheets."""
    order = {code: idx for idx, code in enumerate(PRICING_ROUTE_STATE_ORDER)}
    records = [
        e for e in ENDORSEMENTS
        if e.get("state_code") in order and route_kind(e) != "independent_application_no_endorsement"
    ]
    records.sort(key=lambda e: (order[e["state_code"]], e["compact_slug"]))
    return records


def pricing_included_routes_html() -> tuple[str, dict]:
    records = pricing_route_records()
    rows = []
    counts = {"total": len(records), "endorsement": 0, "single_state_application": 0}
    for e in records:
        kind = route_kind(e)
        counts[kind] = counts.get(kind, 0) + 1
        comp = COMPACT_BY_SLUG[e["compact_slug"]]
        label = PRICING_ROUTE_TYPE_LABELS[kind]
        detail_href = f"/compacts/{e['compact_slug']}/{e['state_slug']}/"
        rows.append(
            f'<tr data-route-state="{esc(e["state_code"])}" data-route-kind="{esc(kind)}">'
            f'<td><strong>{esc(e["state_name"])}</strong> ({esc(e["state_code"])})</td>'
            f'<td><strong>{esc(comp["short_name"])}</strong> &middot; {esc(comp.get("profession") or "")}</td>'
            f'<td>{esc(label)}</td>'
            f'<td><a href="{detail_href}">{esc(e["board_name"])}</a></td>'
            f'<td>{esc(fmt_fee(e.get("application_fee_usd")))}</td>'
            f'<td>{esc(fmt_date(_endorsement_checked(e)))}</td>'
            f'</tr>'
        )
    return "".join(rows), counts


def indexable_page_count() -> int:
    """Count indexable public pages produced by build() for the current jobs mode."""
    total = (
        1  # home
        + 1  # /compacts/
        + len(COMPACTS)
        + 1  # /states/
        + len(STATES)
        + len(COMPACTS) * len(STATES)
        + 1  # /tools/checker/
        + 1  # /changes/
        + 1  # /pricing/
        + 1  # /guides/
        + 6  # free guide detail pages
        + 1  # /dataset/
        + 1  # /method/
        + 1  # /brandpack/
        + 1  # /terms/
    )
    if jobs_mode() != "off":
        total += 1 + len(JOBS_ROLE_PAGES)
    return total


def page_pricing() -> str:
    urls = checkout_urls()
    any_configured = any(urls.values())
    disabled = '<span class="btn btn-disabled" aria-disabled="true">Purchase temporarily unavailable</span>'
    playbook_action = (
        f'<a class="btn btn-teal" href="{esc(urls["playbook"])}" target="_blank" rel="noopener">Get the Playbook — $39 &nearr;</a>'
        if urls["playbook"] else disabled
    )
    b2b_subject = "mailto:" + SUPPORT_EMAIL + "?subject=Team%20Data%20Feed%20Inquiry"
    if urls["b2b"]:
        b2b_action = f'<a class="btn btn-ghost" href="{esc(urls["b2b"])}" target="_blank" rel="noopener">Request Team Pilot access &nearr;</a>'
    else:
        b2b_action = f'<a class="btn btn-ghost" href="{esc(b2b_subject)}">Contact us about a team pilot &rarr;</a>'
    sample = ENDORSEMENT_BY[("nlc", "CA")]
    sample_ev = sample["evidence"]
    sample_fee_ev = sample.get("fee_evidence")
    sample_fee_quote = ""
    if sample_fee_ev:
        sample_fee_quote = quote_block(
            sample_fee_ev["verbatim_quote"], sample_fee_ev["source_url"], sample_fee_ev["checked_at"],
            "Official fee schedule excerpt", small=True,
        )
    if urls.get("playbook"):
        status_note = "Available now &middot; secure external checkout opens in a new tab"
        hero_payment_pill = "Available now &middot; external checkout"
        checkout_note = (
            "The Playbook button opens Creem's external checkout in a new tab. Compact Index does not host a payment form "
            "or collect card data on this site; payment and card details are handled by Creem as Merchant of Record."
        )
    else:
        status_note = "Purchase link temporarily unavailable in this build"
        hero_payment_pill = "Purchase link unavailable in this build"
        checkout_note = (
            "The Playbook purchase button is disabled because no checkout link is configured for this build, so no payment "
            "can be collected from this page. Compact Index does not host a payment form or collect card data on this site."
        )
    billing_note = (
        "The only self-serve individual product currently offered is the $39 one-time State-to-State Licensure Playbook; change tracking "
        "stays free through the verified changes page and Atom feed, and no auto-renewing subscription is on sale. "
        "Team data pilots start at $199–$499 per month by inquiry."
    )
    faqs = [
        ("Is checkout open right now?", (
            "Yes. The Playbook button opens Creem's external checkout in a new tab. Compact Index does not host a payment form "
            "and does not collect card data on this site; Creem processes payment as Merchant of Record."
            if urls.get("playbook") else
            "Not in this build. The Playbook purchase button is disabled because no checkout link is configured, and no payment "
            "is collected on this site. The free public reference and product details remain available."
        )),
        ("What stays free?", "The 51-jurisdiction status tables, the practice checker, official excerpts, the verified changes timeline, the Atom change feed, the open dataset and the full five-step California RN checklist remain free to read and use."),
        ("Is there a subscription?", "No. The only self-serve individual product currently offered is the $39 one-time State-to-State Licensure Playbook. Change tracking is free through the verified changes page and Atom feed; no auto-renewing subscription is on sale."),
        ("What does the $39 Playbook include?", "The one-time download includes an offline, print-ready HTML manual (open it in a browser and print it or save it as PDF; the HTML file is a static document, not an interactive form, and it does not accept typed input or save entries), a CSV worksheet file for 25 verified state licensing routes that you can fill in locally with Excel, Google Sheets or any spreadsheet tool (preparation status, application date, receipt number, outstanding materials and next review date), the six-compact by 51-jurisdiction status matrix, conditional fee breakdowns, a 5-column executable action checklist, a pre-application verification checklist, official state board links, source excerpts and verification dates. It is a practitioner aid, not legal advice. It is not 25 separately written state-by-state application guides."),
        ("What is the difference between the free California RN guide and the Playbook?", "The free California RN guide contains the complete five-step, five-column checklist for the California RN endorsement route and stays online at no cost. The Playbook is an offline, print-ready workbook that packages that checklist structure with CSV fill-in worksheets for 25 verified state licensing routes, the 306-record status matrix and fee breakdowns for planning across states. Print the HTML manual or fill in the CSV locally with a spreadsheet tool; neither file collects or saves your entries."),
        ("Who is the Playbook not for?", "It is not a filing or representation service, does not assess individual eligibility, does not write 25 separate state-by-state application guides and does not pay state fees. International nursing education, first-time exam candidates, LVNs and APRNs must use the corresponding state board application route."),
    ]
    checklist_rows = [
        (
            "<b>Fingerprint Submission — California RN Endorsement</b><br>Choose Live Scan or a hard fingerprint card; keep the receipt in your application file.",
            "Applicant (RN)",
            "California BRN fingerprint instructions for this application; photo identification for a Live Scan appointment, or a completed fingerprint card.",
            "Live Scan request/response receipt showing the transaction details; or the card-submission receipt plus the $49 manual fingerprint card processing payment record.",
            "Confirm the current California BRN fee schedule before paying: the RN endorsement application fee is $350. The $49 manual fingerprint card processing fee applies only when you submit a hard card; Live Scan fees are paid at the Live Scan site. Do not budget $350 + $49 = $399 as a universal total.",
        ),
        (
            "<b>Verify Application Category</b><br>Confirm the endorsement route before starting the application.",
            "Applicant (RN)",
            "Active RN license in another U.S. state, district or territory; nursing education completed in the United States.",
            "Dated note recording the official BRN application page and the selected RN endorsement category.",
            "Confirm on the official California BRN site that you are applying for RN licensure by endorsement — not the first-time exam, LVN or APRN pathway.",
        ),
        (
            "<b>License &amp; Education Verification</b><br>Arrange official verification through the accepted channels.",
            "Applicant requests; prior state board and nursing school send records",
            "Active license record and official nursing education records.",
            "Verification receipt or school acknowledgment showing records sent directly to the California BRN.",
            "Check BRN instructions for accepted verification methods and current fees; do not pay a third-party service until you confirm it meets the requirement.",
        ),
        (
            "<b>Post-Submission Tracking</b><br>Keep a dated log after the application and fees are submitted.",
            "Applicant (RN)",
            "Submitted application, fee payment receipt and fingerprint record.",
            "Application confirmation plus dated status notes from official BRN channels.",
            "Track status only through official California BRN channels and confirm current posted timelines; ignore unofficial approval promises.",
        ),
    ]
    checklist_html = "".join(
        f"<tr><td>{task}</td><td>{esc(owner)}</td><td>{esc(prereq)}</td><td>{esc(proof)}</td><td>{esc(verify)}</td></tr>"
        for task, owner, prereq, proof, verify in checklist_rows
    )
    compare_rows = [
        ("51-jurisdiction status tables", "Included", "Included", "Included"),
        ("Interactive practice checker", "Included", "Included", "Included"),
        ("Official excerpts and source links", "Included", "Included", "Included"),
        ("Verified changes and Atom feed", "Included", "Included", "Included"),
        ("Offline print-ready HTML manual", "—", "Included", "Custom"),
        ("CSV fill-in worksheets for 25 verified state licensing routes (fill locally with a spreadsheet tool)", "—", "Included", "Custom"),
        ("Six-compact by 51-jurisdiction status matrix (306 rows)", "Public tables", "CSV included", "Custom"),
        ("5-column executable action checklist", "Free 5-step California RN checklist", "Included", "Custom"),
        ("Supported Scope &amp; Exclusions", "Public summary", "Included", "Included"),
        ("Team-ready monthly official change table", "—", "—", "Included"),
        ("Status", "Live", "One-time download", "Pilot by inquiry"),
    ]
    compare_html = "".join(
        f"<tr><td>{a}</td><td>{b}</td><td>{c}</td><td>{d}</td></tr>" for a, b, c, d in compare_rows
    )
    free_vs_paid_rows = [
        ("File type", "Online web pages, interactive checker and public CSV/JSON downloads", "Offline print-ready HTML manual (print or save as PDF from a browser; not an interactive form), plus CSV worksheets and a CSV status matrix that you fill in locally with a spreadsheet tool"),
        ("Who it is for", "Anyone checking compact status, state pairs, official sources or the free California RN checklist online", "U.S.-trained practitioners who already hold an active out-of-state license and want a printable, fill-in planning workbook"),
        ("Who it is not for", "Readers who need an offline printable workbook or fill-in worksheets", "International nursing education, first-time exam candidates, LVNs and APRNs; anyone expecting 25 separately written state-by-state application guides, filing or representation services, eligibility assessments, approval promises or processing-time estimates"),
    ]
    free_vs_paid_html = "".join(
        f"<tr><td><strong>{esc(a)}</strong></td><td>{esc(b)}</td><td>{esc(c)}</td></tr>"
        for a, b, c in free_vs_paid_rows
    )
    disclaimer_line = (
        '$39 one-time purchase. Board fees are separate. This guide does not determine eligibility or guarantee approval. '
        'Review what is included and scope before purchase; see the '
        '<a href="/terms/#refund-policy">14-day refund policy</a> &middot; '
        '<a href="#supported-scope">What is included and scope</a>.'
    )
    included_routes_html, included_route_counts = pricing_included_routes_html()
    csv_preview_keys = [("nlc", "CA"), ("nlc", "NY"), ("nlc", "IL")]
    csv_preview_rows_html = []
    for _cslug, _scode in csv_preview_keys:
        _rec = ENDORSEMENT_BY[(_cslug, _scode)]
        _rkind = route_kind(_rec)
        _rlabel = PRICING_ROUTE_TYPE_LABELS[_rkind]
        _fee_val = _rec.get("application_fee_usd")
        _fee_cell = fmt_fee(_fee_val) if _fee_val is not None else "Not published"
        csv_preview_rows_html.append(
            f'<tr>'
            f'<td><strong>{esc(_rec["state_code"])}</strong></td>'
            f'<td>{esc(_rlabel)} (RN)</td>'
            f'<td>{esc(_rec["board_name"])}</td>'
            f'<td class="fee-cell">{esc(_fee_cell)}</td>'
            f'<td class="date-cell">{esc(_endorsement_checked(_rec))}</td>'
            f'<td class="csv-fill-cell"><em>Fill locally</em></td>'
            f'<td class="csv-fill-cell"><em>Fill locally</em></td>'
            f'<td class="csv-fill-cell"><em>Fill locally</em></td>'
            f'<td class="csv-fill-cell"><em>Fill locally</em></td>'
            f'<td class="csv-fill-cell"><em>Fill locally</em></td>'
            f'</tr>'
        )
    csv_preview_html = "".join(csv_preview_rows_html)
    route_state_counts = {
        code: sum(1 for r in pricing_route_records() if r["state_code"] == code)
        for code in PRICING_ROUTE_STATE_ORDER
    }
    included_routes_section = f"""
<section class="section section-rule" id="included-routes">
  <div class="wrap">
    <div class="table-panel">
      <div class="table-wrap-head">
        <div>
          <span class="eyebrow">Included in the $39 Playbook</span>
          <h2>25 routes across 5 states (CA, NY, FL, IL, MA)</h2>
          <p>These are the {included_route_counts["total"]} verified state licensing routes covered by the Playbook CSV worksheets and checklist rows in California, New York, Florida, Illinois and Massachusetts. The table is generated from the same verified state board records as the public state pages.</p>
        </div>
        <span class="table-count"><b>{included_route_counts["total"]}</b> routes &middot; {included_route_counts["endorsement"]} endorsement + {included_route_counts["single_state_application"]} state license application</span>
      </div>
      <div class="table-toolbar" role="search" data-explore="pricing" data-target="#included-routes-table" aria-label="Filter included routes">
        <div class="filter-chips" role="group" aria-label="Filter by state" data-chip-group="state">
          <button type="button" class="filter-chip is-active" data-chip data-value="all" aria-pressed="true">All ({included_route_counts["total"]})</button>
          <button type="button" class="filter-chip" data-chip data-value="CA" aria-pressed="false">CA ({route_state_counts["CA"]})</button>
          <button type="button" class="filter-chip" data-chip data-value="NY" aria-pressed="false">NY ({route_state_counts["NY"]})</button>
          <button type="button" class="filter-chip" data-chip data-value="FL" aria-pressed="false">FL ({route_state_counts["FL"]})</button>
          <button type="button" class="filter-chip" data-chip data-value="IL" aria-pressed="false">IL ({route_state_counts["IL"]})</button>
          <button type="button" class="filter-chip" data-chip data-value="MA" aria-pressed="false">MA ({route_state_counts["MA"]})</button>
        </div>
        <div class="filter-chips" role="group" aria-label="Filter by route type" data-chip-group="kind">
          <button type="button" class="filter-chip is-active" data-chip data-value="all" aria-pressed="true">All types</button>
          <button type="button" class="filter-chip" data-chip data-value="endorsement" aria-pressed="false">Endorsement ({included_route_counts["endorsement"]})</button>
          <button type="button" class="filter-chip" data-chip data-value="single_state_application" aria-pressed="false">State application ({included_route_counts["single_state_application"]})</button>
        </div>
        <input type="search" class="toolbar-input" data-filter="search" placeholder="Search profession, compact or board" aria-label="Search routes by profession, compact or state board" autocomplete="off">
        <button type="button" class="btn btn-ghost btn-sm filter-reset" data-reset>Reset</button>
        <span class="filter-count" data-filter-count aria-live="polite">Showing {included_route_counts["total"]} of {included_route_counts["total"]} routes</span>
        <div class="table-empty" data-filter-empty hidden><p><strong>No routes match these filters.</strong> Try a different state, route type or search term.</p><button type="button" class="btn btn-ghost btn-sm" data-reset>Reset filters</button></div>
      </div>
      <div class="table-scroll">
        <table class="data-table included-routes-table" id="included-routes-table">
          <thead><tr><th>State</th><th>Compact / Profession</th><th>Route Type</th><th>State Board</th><th>Documented Fee</th><th>Verified Date</th></tr></thead>
          <tbody>{included_routes_html}</tbody>
        </table>
      </div>
      <p class="table-footnote"><strong>State rows in this table:</strong> California ({route_state_counts["CA"]}) &middot; New York ({route_state_counts["NY"]}) &middot; Florida ({route_state_counts["FL"]}) &middot; Illinois ({route_state_counts["IL"]}) &middot; Massachusetts ({route_state_counts["MA"]}).</p>
      <div class="included-routes-notes">
        <h3>How the three record counts differ</h3>
        <ul>
          <li><strong>306 state-compact records</strong> are the six-compact by 51-jurisdiction status matrix, published as <code>six-compacts-state-matrix.csv</code>: every compact is listed against every jurisdiction with its current status.</li>
          <li><strong>26 state board records</strong> on the public site cover the 25 state licensing routes above plus one Texas Counseling record for the Texas BHEC, where the board uses an independent application with no endorsement route.</li>
          <li><strong>25 verified state licensing routes</strong> are the Playbook worksheets: {included_route_counts["endorsement"]} endorsement routes and {included_route_counts["single_state_application"]} state license application routes. They are verified application worksheets and reference sheets, not 25 separately written state-by-state application guides.</li>
        </ul>
        <p class="table-footnote"><strong>Route Type:</strong> <em>Endorsement route</em> means the state board publishes a license-by-endorsement pathway for that compact profession. <em>State license application</em> means the state issues its own single-state license through a state board application rather than a compact endorsement pathway. Documented fees are state application fees only. Verify each fee and requirement on the linked state page and the official board site before paying. {correction_link()}</p>
      </div>
    </div>
  </div>
</section>
"""
    url_path = "/pricing/"
    title = "Pricing: $39 One-Time Playbook \u2014 25 routes across 5 states (CA, NY, FL, IL, MA) | Compact Index"
    desc = "Free official-source licensure reference plus the $39 one-time State-to-State Licensure Playbook covering 25 routes across 5 states (CA, NY, FL, IL, MA): offline printable manual, route worksheets, 306-record matrix and fee breakdowns. No subscription."
    pricing_toc = [
        ("plans", "Plans"),
        ("playbook-preview", "Inside the Playbook"),
        ("free-vs-paid", "Free vs. Paid"),
        ("supported-scope", "Supported scope"),
        ("included-routes", "25 Included routes"),
        ("free-checklist-sample", "Free checklist sample"),
        ("change-tracking", "Change tracking"),
        ("compare-options", "Compare options"),
        ("pricing-faq", "Pricing FAQ"),
    ]
    hero_html = f"""
<section class="page-hero">
  <div class="wrap">
    <div id="checkout-thanks" class="panel content-block" hidden role="status"><h2>Looking for your Playbook download?</h2><p>If your payment was successful, check the receipt email from Creem for your Playbook zip download link. If it has not arrived within a few minutes, check your spam, junk and promotions folders, search for &ldquo;Creem&rdquo; or &ldquo;Compact Index&rdquo;, or email <a href="mailto:{esc(SUPPORT_EMAIL)}">{esc(SUPPORT_EMAIL)}</a> with your order number and the email address used at checkout. <a href="/thanks/">Delivery help</a> &middot; <a href="/terms/#refund-policy">14-day refund policy</a></p></div>
    {breadcrumbs([('Home', '/'), ('Pricing', None)])}
    <span class="status-note">{status_note}</span>
    <h1>One $39 playbook. Public facts stay free.</h1>
    <p class="lead">The 51-jurisdiction status tables, practice checker, official excerpts, verified changes, Atom feed and open dataset stay free. The only self-serve individual product currently offered is the $39 one-time State-to-State Licensure Playbook.</p>
    <p class="canonical-definition">{esc(CANONICAL_DEFINITION)}</p>
    <div class="hero-meta">
      <span class="meta-pill"><b>$39</b> one-time playbook</span>
      <span class="meta-pill"><b>$0</b> public reference and change feed</span>
      <span class="meta-pill">{hero_payment_pill}</span>
    </div>
  </div>
</section>"""
    content = f"""
<section class="section section-tight" id="plans">
  <div class="wrap">
    <div class="pricing-focus">
      <article class="card price-card">
        <div class="plan-tag">Free public reference</div>
        <h2>Public Reference</h2>
        <div class="price">$0</div>
        <div class="price-note">No account needed</div>
        <ul>
          <li>306 verified state-compact records across 51 jurisdictions</li>
          <li>Interactive practice checker</li>
          <li>Official excerpts and source links</li>
          <li>Verified changes timeline and free Atom feed</li>
          <li>Open dataset downloads under CC BY 4.0</li>
          <li>Free {len(checklist_rows)}-row executable checklist sample below</li>
          <li><a href="/guides/">All six free official-source guides</a></li>
          <li><a href="/guides/california-rn-endorsement/">Free California RN endorsement checklist</a></li>
          <li><a href="/guides/new-york-rn-endorsement/">Free New York RN endorsement Form 1 guide</a></li>
          <li><a href="/guides/social-work-compact-2027-timeline/">Free Social Work Compact 2027 timeline and state routes</a></li>
          <li><a href="/guides/texas-lpc-license-requirements/">Free Texas LPC license requirements guide (no endorsement route)</a></li>
          <li><a href="/guides/illinois-rn-license-endorsement/">Free Illinois RN license by endorsement guide</a></li>
          <li><a href="/guides/massachusetts-rn-license-endorsement/">Free Massachusetts RN license by reciprocity and endorsement guide</a></li>
        </ul>
        <div class="price-action"><a class="btn btn-ghost" href="/tools/checker/">Open the free checker &rarr;</a></div>
      </article>

      <article class="card price-card featured">
        <div class="plan-tag">Practitioner &middot; one-time &middot; no subscription</div>
        <h2>State-to-State Licensure Playbook</h2>
        <div class="price">$39 <small>one-time</small></div>
        <div class="price-note">Offline, print-ready HTML manual plus CSV worksheets for 25 verified state licensing routes (fill in the CSV locally with a spreadsheet tool) and the 306-record status matrix.</div>
        <ul>
          <li>Everything in Free</li>
          <li>Offline print-ready HTML manual (print or save as PDF from your browser; static document, not an interactive form)</li>
          <li>CSV worksheets for 25 verified state licensing routes, filled in locally with Excel, Google Sheets or any spreadsheet tool: preparation status, application date, receipt number, outstanding materials and next review date</li>
          <li>Six-compact by 51-jurisdiction status matrix (306 records) as CSV</li>
          <li>Conditional fee breakdowns and fee order</li>
          <li>5-column Executable Action Checklist (Task, Owner, Prerequisite, Proof of Completion, Verify Before Paying)</li>
          <li>Pre-application verification checklist before paying any non-refundable state fee</li>
          <li>Official state board links, source excerpts and verification dates</li>
          <li>Supported Scope &amp; Exclusions stated up front</li>
        </ul>
        <div class="price-action">
          <p class="price-action-links"><a href="#included-routes">See the 25 included routes</a> &middot; <a href="#supported-scope">Supported scope &amp; exclusions</a> &middot; <a href="#free-checklist-sample">Free checklist sample</a></p>
          {playbook_action}
          <p class="purchase-disclaimer">{disclaimer_line}</p>
          <p class="purchase-tax">Applicable local sales tax or VAT is calculated at checkout by billing address.</p>
        </div>
      </article>
    </div>
    <p class="table-footnote" style="margin-top:14px;"><strong>Checkout and billing:</strong> {esc(checkout_note)} See our <a href="/terms/">Terms, Privacy &amp; Refunds</a> for the full policies and refund terms. Questions? <a href="mailto:{esc(SUPPORT_EMAIL)}">{esc(SUPPORT_EMAIL)}</a>.</p>
  </div>
</section>

<section class="section section-rule" id="playbook-preview">
  <div class="wrap">
    <div class="section-head">
      <div>
        <span class="eyebrow">Inside the Playbook</span>
        <h2>What the $39 download looks like.</h2>
        <p>Two real pages from the one-time Playbook: an interior spread of the offline, print-ready HTML manual and the 25-route CSV worksheet.</p>
      </div>
    </div>
    <div class="preview-grid">
      <figure class="preview-card">
        <a class="preview-fullsize" href="/assets/images/playbook-manual-preview.webp" target="_blank" rel="noopener" aria-label="Open full-size sample of the offline HTML manual">
          <img src="/assets/images/playbook-manual-preview.webp" width="1004" height="808" loading="lazy" decoding="async" alt="Interior page of the print-ready State-to-State Licensure Playbook showing the six-compact status table and official commission fees.">
          <span class="preview-open-label">Open full-size sample &nearr;</span>
        </a>
        <figcaption><b>Offline HTML manual</b><span>Print-ready interior pages with compact status counts, official fees and source notes.</span></figcaption>
      </figure>
      <figure class="preview-card">
        <a class="preview-fullsize" href="/assets/images/playbook-csv-preview.webp" target="_blank" rel="noopener" aria-label="Open full-size sample of the 25-route CSV worksheet">
          <img src="/assets/images/playbook-csv-preview.webp" width="1316" height="580" loading="lazy" decoding="async" alt="CSV worksheet preview listing California and New York licensing routes with route type, state board and application fee columns.">
          <span class="preview-open-label">Open full-size sample &nearr;</span>
        </a>
        <figcaption><b>25-route CSV worksheet</b><span>Fill in preparation status, application date, receipt numbers and next review dates locally in any spreadsheet tool.</span></figcaption>
      </figure>
    </div>
    <div class="table-panel playbook-csv-sample">
      <div class="table-wrap-head">
        <div>
          <h3>Excerpt of the 28-column CSV worksheet (California RN first)</h3>
          <p>Three real RN rows from <code>state-licensing-worksheets-ca-ny-fl-il-ma.csv</code> (out of 25 verified routes; the full worksheet ships 28 columns). This excerpt shows the key route fields plus all five local tracking columns &mdash; preparation status, application date, receipt number, outstanding materials and next review date &mdash; which ship blank so you can track status locally in Excel or Google Sheets.</p>
        </div>
        <span class="table-count"><b>3</b> of 25 rows shown</span>
      </div>
      <div class="table-scroll">
        <table class="data-table csv-preview-table">
          <thead>
            <tr>
              <th>State</th>
              <th>Licensing route</th>
              <th>State board</th>
              <th>Application fee</th>
              <th>Verified date</th>
              <th>Preparation status</th>
              <th>Application date</th>
              <th>Receipt number</th>
              <th>Outstanding materials</th>
              <th>Next review date</th>
            </tr>
          </thead>
          <tbody>{csv_preview_html}</tbody>
        </table>
      </div>
      <p class="table-footnote"><strong>California RN note:</strong> the $350 California BRN application fee appears in the Application fee column; the conditional $49 manual fingerprint card fee (and Live Scan distinction) is documented in the worksheet&rsquo;s fee note and fingerprint/background columns. State board fees are paid directly to the board.</p>
    </div>
  </div>
</section>

<section class="section section-rule" id="free-vs-paid">
  <div class="wrap">
    <div class="table-panel">
      <div class="table-wrap-head">
        <div><h2>Free reference vs. $39 Playbook</h2><p>What is actually free, what the one-time download adds, and who each option is for.</p></div>
      </div>
      <div class="table-scroll">
        <table class="data-table free-paid-table">
          <thead><tr><th>Dimension</th><th>Free public reference</th><th>Playbook ($39 one-time)</th></tr></thead>
          <tbody>{free_vs_paid_html}</tbody>
        </table>
      </div>
    </div>
  </div>
</section>

<section class="section section-rule" id="supported-scope">
  <div class="wrap">
    <div class="panel content-block scope-panel">
      <span class="eyebrow">Before you buy</span>
      <h2>Supported Scope &amp; Exclusions</h2>
      <div class="scope-grid">
        <div>
          <h3>Supported scope</h3>
          <ul>
            <li>U.S.-trained practitioners who already hold an active license in another state and need a practical state-to-state application plan.</li>
            <li>The free California RN guide and the Playbook walkthrough use the official California Board of Registered Nursing source; the same checklist structure applies to the other verified state licensing routes listed in the worksheets.</li>
            <li>Readers who want official links, documented fee order, fill-in planning fields, records to keep and a verification column before paying.</li>
          </ul>
        </div>
        <div>
          <h3>Explicit exclusions</h3>
          <ul>
            <li>Applicants with international nursing education, first-time exam candidates, LVNs and APRNs must use the corresponding state board application route; this guide does not cover those paths.</li>
            <li>Not a filing, agency or representation service; we do not submit applications, assess individual eligibility, or promise approval, approval rates or processing times.</li>
            <li>Does not include 25 separately written, state-by-state application guides; the 25 state records are verified application worksheets and reference sheets.</li>
            <li>State board fees are separate and paid directly to the official board or its vendor.</li>
            <li>We never ask you to email identity documents, license scans, transcripts, patient information or personal application files. Worksheet fields are for your own local use; the files do not transmit or collect data. The HTML manual is print-ready and is not an interactive form; it does not accept typed input or save entries. Use the CSV with a spreadsheet tool for local fill-in tracking.</li>
          </ul>
        </div>
      </div>
    </div>
  </div>
</section>

{included_routes_section}

<section class="section section-rule" id="free-checklist-sample">
  <div class="wrap">
    <div class="section-head">
      <div>
        <span class="eyebrow">Free sample &middot; no email required</span>
        <h2>{len(checklist_rows)} real checklist rows, fully expanded.</h2>
        <p>All {len(checklist_rows)} sample tasks from the 5-column Executable Action Checklist are shown in full on this page. Need the complete free five-step version for California? Open the <a href="/guides/california-rn-endorsement/">California RN license by endorsement checklist</a>.</p>
      </div>
    </div>
    <div class="table-panel">
      <div class="table-wrap-head">
        <div><h3 style="font-family:var(--font-sans);font-size:14px;margin:0;">California RN Endorsement — executable checklist sample</h3><p>Task | Owner | Prerequisite | Proof of Completion | Verify Before Paying</p></div>
        <span class="table-count"><b>{len(checklist_rows)}</b> rows shown</span>
      </div>
      <div class="table-scroll">
        <table class="data-table checklist-table">
          <thead><tr><th>Task</th><th>Owner</th><th>Prerequisite</th><th>Proof of Completion</th><th>Verify Before Paying</th></tr></thead>
          <tbody>{checklist_html}</tbody>
        </table>
      </div>
      <p class="table-footnote"><strong>Fee note:</strong> the official California fee schedule lists a $350 RN endorsement application fee. The $49 manual fingerprint card processing fee applies only when submitting fingerprint cards; Live Scan processing fees are paid at the Live Scan site. $350 + $49 = $399 is not a universal total. Verify current amounts on the official California BRN fee schedule before paying.</p>
    </div>
    <div class="sample-source-row">
      {quote_block(sample_ev['verbatim_quote'], sample_ev['source_url'], sample_ev['checked_at'], 'Official California Board of Registered Nursing excerpt', small=True)}
      {sample_fee_quote}
    </div>
  </div>
</section>

<section class="section section-rule" id="change-tracking">
  <div class="wrap two-col">
    <div class="panel content-block">
      <span class="eyebrow">Change tracking &middot; free</span>
      <h2>Track official changes without a subscription.</h2>
      <p>Enactments, effective dates and live launches are published on the free <a href="/changes/">verified changes timeline</a>, each with its official source quote. Follow the same updates through the <a href="/changes/feed.xml">Atom feed</a> in any feed reader.</p>
      <p>No auto-renewing alert subscription is being sold at launch. If a monitoring plan opens in the future, its terms and refund rules will be published here before any billing starts.</p>
      <div class="pathway-actions">
        <a class="btn btn-ghost btn-sm" href="/changes/">Open verified changes &rarr;</a>
        <a class="btn btn-ghost btn-sm" href="/changes/feed.xml">Atom feed &nearr;</a>
      </div>
    </div>
    <div class="panel content-block" id="for-teams">
      <span class="eyebrow">For teams &middot; light entry</span>
      <h2>Team data pilot.</h2>
      <p>For medical workforce and telehealth compliance teams that want a monthly official-change table across the six tracked compacts. Pilot pricing starts at $199–$499 per month depending on seats and update frequency.</p>
      <p class="small muted">Structured JSON and CSV output, official source links and change events for your systems. No webhook or uptime commitment is promised at pilot stage.</p>
      <div class="pathway-actions">{b2b_action}</div>
    </div>
  </div>
</section>

<section class="section section-rule" id="compare-options">
  <div class="wrap">
    <div class="table-panel">
      <div class="table-wrap-head">
        <div><h2>Compare the options</h2><p>What stays free, what the $39 one-time guide adds, and what a team pilot covers.</p></div>
      </div>
      <div class="table-scroll">
        <table class="data-table compare-table">
          <thead><tr><th>Feature</th><th>Free</th><th>Playbook ($39 one-time)</th><th>Team Pilot ($199–$499/mo)</th></tr></thead>
          <tbody>{compare_html}</tbody>
        </table>
      </div>
      <p class="table-footnote"><strong>Billing:</strong> {esc(billing_note)}</p>
    </div>
  </div>
</section>

<section class="section section-rule" id="pricing-faq">
  <div class="wrap">
    <div class="section-head"><div><span class="eyebrow">Pricing questions</span><h2>Checkout, scope and billing</h2></div></div>
    <div class="faq-list" style="max-width:860px;">
      {''.join(f'<div class="faq-item"><h3>{esc(q)}</h3><p>{esc(a)}</p></div>' for q, a in faqs)}
    </div>
  </div>
</section>
"""
    body = hero_html + toc_shell(pricing_toc, content)
    playbook_offer_url = urls["playbook"] or (SITE_URL + url_path)
    product_node = {
        "@type": "Product",
        "@id": SITE_URL + url_path + "#product",
        "name": "Compact Index — State-to-State Licensure Playbook",
        "url": SITE_URL + url_path,
        "image": SITE_URL + "/assets/images/playbook-manual-preview.webp",
        "brand": {"@type": "Brand", "name": "Compact Index"},
        "description": (
            "The $39 one-time State-to-State Licensure Playbook is an offline, print-ready HTML manual plus CSV fill-in worksheets "
            "for 25 verified state licensing routes (fill in the CSV locally with a spreadsheet tool), the six-compact by "
            "51-jurisdiction status matrix, conditional fee breakdowns, a 5-column executable action checklist and a "
            "pre-application verification checklist. It is a practitioner aid, not legal advice, and is not 25 separately "
            "written state-by-state application guides."
        ),
        "offers": {
            "@type": "Offer",
            "price": "39",
            "priceCurrency": "USD",
            "url": playbook_offer_url,
            "availability": "https://schema.org/InStock" if urls["playbook"] else "https://schema.org/OutOfStock",
            "hasMerchantReturnPolicy": {
                "@type": "MerchantReturnPolicy",
                "applicableCountry": "US",
                "returnPolicyCategory": "https://schema.org/MerchantReturnFiniteReturnWindow",
                "merchantReturnDays": 14,
                "returnFees": "https://schema.org/FreeReturn",
            },
        },
    }
    nodes = organization_nodes() + [
        webpage_node(url_path, title, desc),
        breadcrumb_node(url_path, [("Home", "/"), ("Pricing", url_path)]),
        faq_node(url_path, faqs),
        product_node,
    ]
    return render_shell(url_path, title, desc, body, current="pricing", jsonld_nodes=nodes, extra_scripts=["/assets/checkout-thanks.js"])

# ---------------------------------------------------------------------------
# Dataset exports + dataset page
# ---------------------------------------------------------------------------
PUBLIC_FIELDS = [
    ("compact_slug", "string", "Compact identifier: nlc, psypact, counseling, social-work, pt or imlc."),
    ("compact_name", "string", "Full compact name."),
    ("compact_short_name", "string", "Short name used across the site."),
    ("state_code", "string", "Two-letter state or DC code."),
    ("state_slug", "string", "URL slug for the jurisdiction."),
    ("state_name", "string", "Jurisdiction name."),
    ("status", "enum", "One of active, implementing, pending_legislation or not_member."),
    ("status_label", "string", "Publication-ready status label."),
    ("special_role", "string|null", "Official sub-classification when published, otherwise null."),
    ("enacted_date", "date|null", "Enactment date in ISO format when published by the official source."),
    ("effective_date", "date|null", "Implementation or effective date in ISO format when officially printed."),
    ("state_fee_usd", "number|null", "State-specific fee in U.S. dollars where an official state table publishes one."),
    ("note", "string", "Plain-English summary for practitioners."),
    ("source_url", "url", "Official commission or official map URL supporting the record."),
    ("official_quote", "string", "Exact official excerpt supporting the record."),
    ("checked_at", "date", f"Date the official source was checked ({DATA_AS_OF})."),
    ("state_fee_breakdown", "array|null", "Itemized official state fee rows (board, credential, fee_usd) where the official map publishes a breakdown, otherwise null."),
    ("bill_number", "string|null", "Official enacted bill number when the commission map publishes one, otherwise null."),
    ("official_map_date", "date|null", "Date printed next to the record on the official commission map when published, otherwise null."),
]

ENDORSEMENT_PUBLIC_FIELDS = [
    ("state_code", "string", "Two-letter state code for the licensing board record."),
    ("state_slug", "string", "URL slug for the state."),
    ("state_name", "string", "State name."),
    ("compact_slug", "string", "Compact identifier: nlc, psypact, counseling, social-work, pt or imlc."),
    ("board_name", "string", "Official state licensing board name."),
    ("board_url", "url", "Official state licensing board home page."),
    ("endorsement_url", "url", "Official state board application or fee page."),
    ("application_fee_usd", "number|null", "Official application or endorsement fee in U.S. dollars; null when no single fee is published."),
    ("fee_note", "string", "Plain-English explanation of the fee or the reason it is null."),
    ("fingerprint_or_background_note", "string", "Plain-English fingerprint or background-check note from the official page."),
    ("route_type", "string", "Verified route type: endorsement, single_state_application or independent_application_no_endorsement."),
    ("summary", "string", "Short practitioner-facing summary of the state board route."),
    ("source_url", "url", "Official state board source URL supporting the record."),
    ("official_quote", "string", "Exact archived official state board excerpt."),
    ("checked_at", "date", f"Date the official state page was checked ({DATA_AS_OF})."),
    ("fee_source_url", "url|null", "Official fee page URL when a separate fee excerpt is used."),
    ("fee_official_quote", "string|null", "Exact archived official fee excerpt when separately recorded."),
    ("fee_checked_at", "date|null", "Date the separate fee page was checked."),
    ("entry_type", "string", "Official entry type for the linked URL: application, requirements, fee_schedule or path_selector."),
    ("endorsement_note", "string|null", "Plain-English summary of a conditional endorsement provision documented on the official page, otherwise null."),
    ("entry_label", "string|null", "Reader-facing link label for a path comparison entry, otherwise null."),
    ("entry_note", "string|null", "Plain-English note explaining the application path comparison on the official page, otherwise null."),
    ("listed_forms", "array|null", "Official application forms listed on a path comparison page, each with path, label and url; null for other entry types."),
    ("path_source_url", "url|null", "Official application path comparison page URL when a state lists multiple application paths."),
    ("path_official_quote", "string|null", "Exact archived official excerpt listing the application paths."),
    ("path_checked_at", "date|null", "Date the application path comparison page was checked."),
]

EXPORT_STATS: dict[str, int] = {}


def public_record(rec: dict) -> dict:
    comp = COMPACT_BY_SLUG[rec["compact_slug"]]
    return {
        "compact_slug": rec["compact_slug"],
        "compact_name": comp["name"],
        "compact_short_name": comp["short_name"],
        "state_code": rec["state_code"],
        "state_slug": rec["state_slug"],
        "state_name": rec["state_name"],
        "status": rec["status"],
        "status_label": STATUS_LABEL[rec["status"]],
        "special_role": rec.get("special_role"),
        "enacted_date": rec.get("enacted_date"),
        "effective_date": rec.get("effective_date"),
        "state_fee_usd": rec.get("state_fee_usd"),
        "note": rec["note"],
        "source_url": rec["evidence"]["source_url"],
        "official_quote": display_quote_for_record(rec)[0],
        "checked_at": rec["evidence"]["checked_at"],
        "state_fee_breakdown": rec.get("state_fee_breakdown"),
        "bill_number": rec.get("bill_number"),
        "official_map_date": rec.get("official_map_date"),
    }


def public_endorsement(e: dict) -> dict:
    fee_ev = e.get("fee_evidence") or {}
    prov = conditional_endorsement(e)
    pev = path_evidence(e) or {}
    return {
        "state_code": e["state_code"],
        "state_slug": e["state_slug"],
        "state_name": e["state_name"],
        "compact_slug": e["compact_slug"],
        "board_name": e["board_name"],
        "board_url": e["board_url"],
        "endorsement_url": e["endorsement_url"],
        "application_fee_usd": e.get("application_fee_usd"),
        "fee_note": e["fee_note"],
        "fingerprint_or_background_note": e["fingerprint_or_background_note"],
        "route_type": e["route_type"],
        "summary": e["summary"],
        "source_url": e["evidence"]["source_url"],
        "official_quote": e["evidence"]["verbatim_quote"],
        "checked_at": e["evidence"]["checked_at"],
        "fee_source_url": fee_ev.get("source_url"),
        "fee_official_quote": fee_ev.get("verbatim_quote"),
        "fee_checked_at": fee_ev.get("checked_at"),
        "entry_type": entry_type(e),
        "endorsement_note": prov["summary"] if prov else None,
        "entry_label": e.get("entry_label") if entry_type(e) == "path_selector" else None,
        "entry_note": e.get("entry_note") if entry_type(e) == "path_selector" else None,
        "listed_forms": e.get("listed_forms") if entry_type(e) == "path_selector" else None,
        "path_source_url": pev.get("source_url"),
        "path_official_quote": pev.get("verbatim_quote"),
        "path_checked_at": pev.get("checked_at"),
    }


def public_compact(comp: dict) -> dict:
    cf = comp["commission_fees"]
    fees = {k: v for k, v in cf.items() if k not in {"source_url", "raw_file", "verbatim_quote", "checked_at"}}
    fees["source_url"] = cf["source_url"]
    fees["official_quote"] = cf["verbatim_quote"]
    fees["checked_at"] = cf["checked_at"]
    node = {
        "slug": comp["slug"],
        "name": comp["name"],
        "short_name": comp["short_name"],
        "profession": comp["profession"],
        "license_types": comp["license_types"],
        "official_home_url": comp["official_home_url"],
        "official_map_url": comp["official_map_url"],
        "official_commission_name": comp["official_commission_name"],
        "compact_operational_status": comp["compact_operational_status"],
        "checked_at": comp["checked_at"],
        "counts": {**counts_for(comp["slug"]), "official_member_total": comp["official_member_total"]},
        "commission_fees": fees,
        "core_requirements": [
            {
                "summary": r["summary"],
                "official_quote": r["verbatim_quote"],
                "source_url": r["source_url"],
                "checked_at": r["checked_at"],
            }
            for r in comp["core_requirements"]
        ],
        "official_summary_quote": {
            "quote": comp["summary_quote"]["verbatim_quote"],
            "source_url": comp["summary_quote"]["source_url"],
            "checked_at": comp["summary_quote"]["checked_at"],
        },
        "territories_note": comp["territories_note"],
        "territory_members": comp.get("territory_members", []),
        "official_member_total": comp["official_member_total"],
        "official_member_basis": comp["official_member_basis"],
    }
    return node


def build_exports() -> dict:
    data_out = DIST / "assets" / "data"
    data_out.mkdir(parents=True, exist_ok=True)
    pub_records = [public_record(r) for r in RECORDS]
    pub_compacts = [public_compact(c) for c in COMPACTS]

    # CSV
    csv_path = _mark_written(data_out / "compact-states.csv")
    with csv_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=[f[0] for f in PUBLIC_FIELDS], lineterminator="\n")
        writer.writeheader()
        for r in pub_records:
            writer.writerow({
                k: ("" if v is None else (json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else v))
                for k, v in r.items()
            })

    # JSONL
    jsonl_path = _mark_written(data_out / "compact-states.jsonl")
    with jsonl_path.open("w", encoding="utf-8", newline="\n") as fh:
        for r in pub_records:
            fh.write(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n")

    # compacts.json
    compacts_payload = {
        "name": "Compact Index — U.S. health profession licensure compacts",
        "version": SITE["build_version"],
        "data_as_of": DATA_AS_OF,
        "license": "CC BY 4.0",
        "license_url": "https://creativecommons.org/licenses/by/4.0/",
        "compacts": pub_compacts,
    }
    _mark_written(data_out / "compacts.json").write_text(json.dumps(compacts_payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    # checker.json — lean front-end data
    checker_payload = {
        "as_of": DATA_AS_OF,
        "compacts": [
            {
                "slug": c["slug"],
                "short_name": c["short_name"],
                "name": c["name"],
                "profession": c["profession"],
                "operational_status": c["compact_operational_status"],
                "official_home_url": c["official_home_url"],
                "unit_label": UNIT_LABEL[c["slug"]],
                "counts": counts_for(c["slug"]),
            }
            for c in COMPACTS
        ],
        "states": [{"code": s["code"], "slug": s["slug"], "name": s["name"]} for s in STATES],
        "records": [
            {
                "compact_slug": r["compact_slug"],
                "state_code": r["state_code"],
                "state_slug": r["state_slug"],
                "state_name": r["state_name"],
                "status": r["status"],
                "status_label": STATUS_LABEL[r["status"]],
                "special_role": r.get("special_role"),
                "enacted_date": r.get("enacted_date"),
                "effective_date": r.get("effective_date"),
                "state_fee_usd": r.get("state_fee_usd"),
                "note": r["note"],
                "route_type": (ENDORSEMENT_BY.get((r["compact_slug"], r["state_code"])) or {}).get("route_type"),
                "entry_type": entry_type(ENDORSEMENT_BY.get((r["compact_slug"], r["state_code"]))),
                "entry_label": (ENDORSEMENT_BY.get((r["compact_slug"], r["state_code"])) or {}).get("entry_label"),
                "entry_note": (ENDORSEMENT_BY.get((r["compact_slug"], r["state_code"])) or {}).get("entry_note"),
                "endorsement_note": (conditional_endorsement(ENDORSEMENT_BY.get((r["compact_slug"], r["state_code"]))) or {}).get("summary"),
                "board_name": (ENDORSEMENT_BY.get((r["compact_slug"], r["state_code"])) or {}).get("board_name"),
                "board_url": (ENDORSEMENT_BY.get((r["compact_slug"], r["state_code"])) or {}).get("board_url"),
                "endorsement_url": (ENDORSEMENT_BY.get((r["compact_slug"], r["state_code"])) or {}).get("endorsement_url"),
                "source_url": reader_source_url(r["evidence"]["source_url"], r["compact_slug"]),
                "detail_url": f"/compacts/{r['compact_slug']}/{r['state_slug']}/",
                "checked_at": r["evidence"]["checked_at"],
            }
            for r in RECORDS
        ],
    }
    _mark_written(data_out / "checker.json").write_text(json.dumps(checker_payload, separators=(",", ":"), ensure_ascii=False) + "\n", encoding="utf-8")

    # endorsements.csv and endorsements.json (public cleaned state board data)
    pub_endorsements = [public_endorsement(e) for e in ENDORSEMENTS]
    end_csv_path = _mark_written(data_out / "endorsements.csv")
    with end_csv_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=[f[0] for f in ENDORSEMENT_PUBLIC_FIELDS], lineterminator="\n")
        writer.writeheader()
        for r in pub_endorsements:
            writer.writerow({
                k: ("" if v is None else (json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else v))
                for k, v in r.items()
            })
    end_json_payload = {
        "name": "Compact Index — Verified state board licensing records",
        "version": SITE["build_version"],
        "data_as_of": DATA_AS_OF,
        "license": "CC BY 4.0",
        "count": len(pub_endorsements),
        "records": pub_endorsements,
    }
    end_json_path = data_out / "endorsements.json"
    _mark_written(end_json_path).write_text(json.dumps(end_json_payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    # datapackage.json
    def size_of(p: Path) -> int:
        return p.stat().st_size

    resources = [
        {
            "name": "compact-states",
            "path": "compact-states.csv",
            "url": SITE_URL + "/assets/data/compact-states.csv",
            "format": "csv",
            "mediatype": "text/csv",
            "bytes": size_of(csv_path),
            "description": "306 state-compact records with publication-ready fields, official source URL and official quote.",
        },
        {
            "name": "compact-states-jsonl",
            "path": "compact-states.jsonl",
            "url": SITE_URL + "/assets/data/compact-states.jsonl",
            "format": "jsonl",
            "mediatype": "application/x-ndjson",
            "bytes": size_of(jsonl_path),
            "description": "The same 306 records as newline-delimited JSON.",
        },
        {
            "name": "compacts",
            "path": "compacts.json",
            "url": SITE_URL + "/assets/data/compacts.json",
            "format": "json",
            "mediatype": "application/json",
            "bytes": size_of(data_out / "compacts.json"),
            "description": "Six compact profiles with counts, fees, requirements, official quotes and territory reconciliation.",
        },
        {
            "name": "checker",
            "path": "checker.json",
            "url": SITE_URL + "/assets/data/checker.json",
            "format": "json",
            "mediatype": "application/json",
            "bytes": size_of(data_out / "checker.json"),
            "description": "Lean records used by the public practice checker.",
        },
        {
            "name": "endorsements",
            "path": "endorsements.csv",
            "url": SITE_URL + "/assets/data/endorsements.csv",
            "format": "csv",
            "mediatype": "text/csv",
            "bytes": size_of(end_csv_path),
            "description": "26 verified state board licensing records for CA, NY, FL, IL, MA and TX, including the Texas LPC no-endorsement record.",
        },
        {
            "name": "endorsements-json",
            "path": "endorsements.json",
            "url": SITE_URL + "/assets/data/endorsements.json",
            "format": "json",
            "mediatype": "application/json",
            "bytes": size_of(end_json_path),
            "description": "The same 26 verified state board licensing records as JSON.",
        },
    ]
    rights_statement = (
        "CC BY 4.0 covers Compact Index's original compilation: record structure, status classification, "
        "notes, summaries and documentation. Third-party official excerpts, official documents, and "
        "commission or state board names and marks remain the property of their respective official "
        "commissions or state agencies and are not licensed under Compact Index's CC BY 4.0 license; "
        "when reusing official excerpts, keep the original official source attribution and follow that "
        "agency's terms of use."
    )
    datapackage = {
        "name": "compact-index-us-licensure-compacts",
        "title": "Compact Index — U.S. interstate health-profession licensure compacts",
        "description": "Official-source status, dates, fees and quotes for six U.S. interstate health-profession licensure compacts across the 50 states and the District of Columbia.",
        "version": SITE["build_version"],
        "created": DATA_AS_OF,
        "homepage": SITE_URL + "/dataset/",
        "licenses": [{"name": "CC-BY-4.0", "title": "Creative Commons Attribution 4.0 International", "path": "https://creativecommons.org/licenses/by/4.0/"}],
        "rights": rights_statement,
        "sources": [{"title": c["official_commission_name"], "path": c["official_home_url"]} for c in COMPACTS],
        "resources": resources,
        "schema": {
            "fields": [
                {"name": name, "type": typ, "description": desc} for name, typ, desc in PUBLIC_FIELDS
            ],
            "endorsement_fields": [
                {"name": name, "type": typ, "description": desc} for name, typ, desc in ENDORSEMENT_PUBLIC_FIELDS
            ],
        },
    }
    dp_path = data_out / "datapackage.json"
    _mark_written(dp_path).write_text(json.dumps(datapackage, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    EXPORT_STATS.clear()
    for p in sorted(data_out.iterdir()):
        if p.is_file():
            EXPORT_STATS[p.name] = p.stat().st_size
    return dict(EXPORT_STATS)


def page_dataset() -> str:
    files = [
        ("compact-states.csv", "CSV", "306 state-compact records in a flat table with official source URL and quote."),
        ("compact-states.jsonl", "JSONL", "The same 306 records, one JSON object per line."),
        ("compacts.json", "JSON", "Six compact profiles: counts, fees, requirements, official quotes and territory notes."),
        ("checker.json", "JSON", "Lean dataset used by the public practice checker."),
        ("endorsements.csv", "CSV", "26 verified state board licensing records for California, New York, Florida, Illinois, Massachusetts and Texas."),
        ("endorsements.json", "JSON", "The same 26 verified state board licensing records as JSON."),
        ("datapackage.json", "JSON", "Dataset descriptor with license, resource list and field schema."),
    ]
    file_cards = []
    for name, ext, desc in files:
        size = EXPORT_STATS.get(name, 0)
        size_text = f"{size / 1024:.1f} KB" if size >= 1024 else f"{size} B"
        file_cards.append(f"""
<a class="card file-card" href="/assets/data/{name}">
  <span class="file-ext">{ext} &middot; {size_text}</span>
  <b>{name}</b>
  <span>{esc(desc)}</span>
</a>""")
    fields_html = "".join(
        f"<tr><td><code>{esc(n)}</code></td><td>{esc(t)}</td><td>{esc(d)}</td></tr>" for n, t, d in PUBLIC_FIELDS
    )
    end_fields_html = "".join(
        f"<tr><td><code>{esc(n)}</code></td><td>{esc(t)}</td><td>{esc(d)}</td></tr>"
        for n, t, d in ENDORSEMENT_PUBLIC_FIELDS
    )
    stats = {
        "records": len(RECORDS),
        "jurisdictions": len(STATES),
        "compacts": len(COMPACTS),
        "endorsements": len(ENDORSEMENTS),
    }
    url_path = "/dataset/"
    title = "Open Dataset: U.S. Interstate Licensure Compacts (CC BY 4.0) | Compact Index"
    desc = "Download the Compact Index open dataset: 306 state-compact records and 26 verified state board licensing records for CA, NY, FL, IL, MA and TX, published under CC BY 4.0."
    distributions = [
        {
            "@type": "DataDownload",
            "name": name,
            "encodingFormat": "text/csv" if name.endswith(".csv") else ("application/x-ndjson" if name.endswith(".jsonl") else "application/json"),
            "contentUrl": SITE_URL + "/assets/data/" + name,
        }
        for name, _, _ in files
    ]
    dataset_node = {
        "@type": "Dataset",
        "@id": SITE_URL + url_path + "#dataset",
        "name": "Compact Index — U.S. interstate health-profession licensure compacts",
        "description": "Verified official status, dates, fees and quotes for six U.S. interstate health-profession licensure compacts across 50 states and the District of Columbia, plus 26 verified state board licensing records, including the Texas LPC no-endorsement record.",
        "url": SITE_URL + url_path,
        "version": SITE["build_version"],
        "license": "https://creativecommons.org/licenses/by/4.0/",
        "creator": {"@type": "Organization", "name": BRAND, "url": SITE_URL + "/"},
        "publisher": {"@type": "Organization", "@id": SITE_URL + "/#organization", "name": BRAND, "url": SITE_URL + "/"},
        "datePublished": DATA_AS_OF,
        "dateModified": DATA_AS_OF,
        "inLanguage": "en-US",
        "isAccessibleForFree": True,
        "keywords": ["interstate compacts", "licensure", "nursing", "psychology", "counseling", "social work", "physical therapy", "medicine"],
        "distribution": distributions,
    }
    links = entity_links()
    if links.get("dataset_same_as"):
        dataset_node["sameAs"] = list(links["dataset_same_as"])
    if links["doi"]:
        dataset_node["identifier"] = {
            "@type": "PropertyValue",
            "propertyID": "DOI",
            "value": links["doi"],
        }
    if links["doi"]:
        archive_links = "".join(
            f'<li><a href="{esc(url)}" target="_blank" rel="noopener">{esc(url)} &nearr;</a></li>'
            for url in links.get("dataset_same_as", [])
        )
        archive_list = f'<ul class="small muted" style="margin:10px 0 0;padding-left:20px;">{archive_links}</ul>' if archive_links else ""
        release_block = f"""
    <div class="panel content-block release-panel" id="formal-citation" style="margin-top:16px;">
      <h2>Formal citation and archive record</h2>
      <div class="code-sample" role="region" aria-label="Formal dataset citation">Compact Index. ({data_year()}). <span class="c">Compact Index open dataset:</span>
U.S. interstate health-profession licensure compacts (v0.1.0) [Data set].
{esc(links['doi'])}</div>
      <p class="small muted" style="margin-top:12px;">DOI: <a href="{esc(links['doi'])}" target="_blank" rel="noopener">{esc(links['doi'])} &nearr;</a></p>
      {archive_list}
    </div>"""
    else:
        release_block = """
    <div class="panel content-block release-panel" id="release-bundle-note" style="margin-top:16px;">
      <h2>Release bundle v0.1.0</h2>
      <p>Open dataset release bundle v0.1.0 ready for Zenodo DOI, Hugging Face, and Kaggle distribution.</p>
      <p class="small muted" style="margin-bottom:0;">No external archive DOI has been assigned yet. The dataset is published here under CC BY 4.0, and a formal DOI citation will appear here after an archive record is created.</p>
    </div>"""
    dataset_mode = jobs_mode()
    dataset_jobs_note = ""
    if dataset_mode != "off":
        dataset_jobs_note = f"""
      <p class="small muted">The open dataset covers state-compact policy records and verified state board records only. Remote RN job listings on the <a href="{JOBS_PAGE_PATH}">{'RN Job Examples' if dataset_mode == 'sample' else 'Remote RN Jobs'}</a> page are a separate type of employment research, are not part of these files or counts, and are not included in the CC BY 4.0 state-compact compilation.</p>"""
    field_total = len(PUBLIC_FIELDS) + len(ENDORSEMENT_PUBLIC_FIELDS)
    dataset_toc = [
        ("files", "Files in this release"),
        ("license-boundary", "License boundary"),
        ("formal-citation" if links["doi"] else "release-bundle-note", "Formal citation" if links["doi"] else "Release bundle"),
        ("compact-fields", "Compact fields"),
        ("board-fields", "State board fields"),
        ("how-to-cite", "How to cite"),
        ("dataset-scope", "Scope"),
    ]
    hero_html = f"""
<section class="page-hero">
  <div class="wrap">
    {breadcrumbs([('Home', '/'), ('Dataset', None)])}
    <span class="eyebrow">Open data &middot; CC BY 4.0</span>
    <h1>Open data for cleaner licensure decisions.</h1>
    <p class="lead">The entire Compact Index reference is downloadable as clean, publication-ready data: {stats['records']} state-compact records across {stats['compacts']} compacts and {stats['jurisdictions']} jurisdictions, with official source URLs and exact quotes.</p>
    <p class="canonical-definition">{esc(CANONICAL_DEFINITION)}</p>
    <div class="hero-meta">
      <span class="meta-pill"><b>{stats['records']}</b> records</span>
      <span class="meta-pill"><b>{stats['endorsements']}</b> state board records</span>
      <span class="meta-pill"><b>{stats['compacts']}</b> compacts</span>
      <span class="meta-pill"><b>CC BY 4.0</b></span>
      <span class="meta-pill">Checked <b>{fmt_date_long()}</b></span>
    </div>
  </div>
</section>"""
    content = f"""
<section class="section section-tight" id="files">
  <div class="wrap">
    <div class="section-head">
      <div><span class="eyebrow">Downloads</span><h2>Files in this release</h2><p>Every link opens a static file from this site. No key, login or request form.</p></div>
    </div>
    <div class="file-grid">{''.join(file_cards)}</div>
    <div class="license-strip" id="license-boundary">
      <strong>License: CC BY 4.0</strong>
      <span>You may share and adapt Compact Index's original compilation &mdash; record structure, status classification, notes, summaries and documentation &mdash; for any purpose with appropriate credit. <a href="https://creativecommons.org/licenses/by/4.0/" target="_blank" rel="noopener">Read the license &nearr;</a></span>
    </div>
    <div class="panel content-block rights-panel" id="third-party-rights" style="margin-top:16px;">
      <h2>Third-party official excerpts and marks</h2>
      <p>CC BY 4.0 applies only to Compact Index's original compilation: record structure, status classification, notes, summaries and documentation. Official excerpts, official documents, and commission or state board names and marks remain the property of their respective official commissions or state agencies and are not licensed under Compact Index's CC BY 4.0 license. When reusing an official excerpt, keep the original official source attribution and follow that agency's terms of use.</p>
    </div>
    {release_block}
  </div>
</section>

<section class="section section-rule" id="compact-fields" style="padding-top:20px;">
  <div class="wrap">
    <div class="table-toolbar" role="search" data-explore="dataset" aria-label="Search dataset fields">
      <input type="search" class="toolbar-input" data-filter="search" placeholder="Search fields or descriptions (e.g. fee, date, status)" aria-label="Search both field tables by field name or description" autocomplete="off">
      <button type="button" class="btn btn-ghost btn-sm filter-reset" data-reset>Reset</button>
      <span class="filter-count" data-filter-count aria-live="polite">Showing {field_total} of {field_total} fields</span>
      <div class="table-empty" data-filter-empty hidden><p><strong>No fields match that search.</strong> Try another field name or reset the search.</p><button type="button" class="btn btn-ghost btn-sm" data-reset>Reset search</button></div>
    </div>
    <div class="table-panel">
      <div class="table-wrap-head">
        <div><h2>Field dictionary</h2><p>Public exports contain publication-ready fields only. Status values use the site's four-state vocabulary.</p></div>
        <span class="table-count"><b>{len(PUBLIC_FIELDS)}</b> fields</span>
      </div>
      <div class="table-scroll">
        <table class="data-table compact-table" data-field-table>
          <thead><tr><th>Field</th><th>Type</th><th>Meaning</th></tr></thead>
          <tbody>{fields_html}</tbody>
        </table>
      </div>
      <p class="table-footnote"><strong>Nulls:</strong> a null date or fee means the official source does not publish that value for the record. Dates use ISO format (YYYY-MM-DD); fees are in U.S. dollars.</p>
    </div>
  </div>
</section>

<section class="section section-rule" id="board-fields" style="padding-top:20px;">
  <div class="wrap">
    <div class="table-panel">
      <div class="table-wrap-head">
        <div><h2>State board licensing record fields</h2><p>The endorsements exports cover {stats['endorsements']} verified state board records for California, New York, Florida, Illinois, Massachusetts and Texas: 25 endorsement or single-state application routes plus the Texas LPC record, which states that Texas does not offer licensure by endorsement for LPCs.</p></div>
        <span class="table-count"><b>{len(ENDORSEMENT_PUBLIC_FIELDS)}</b> fields</span>
      </div>
      <div class="table-scroll">
        <table class="data-table compact-table" data-field-table>
          <thead><tr><th>Field</th><th>Type</th><th>Meaning</th></tr></thead>
          <tbody>{end_fields_html}</tbody>
        </table>
      </div>
      <p class="table-footnote"><strong>Public exports:</strong> working archive fields are excluded. A null application fee means the official state board page does not publish a single application amount; read fee_note and the linked official page before applying.</p>
    </div>
  </div>
</section>

<section class="section section-rule" style="padding-top:20px;">
  <div class="wrap two-col">
    <div class="panel content-block" id="how-to-cite">
      <h2>How to cite</h2>
      <p>Use this citation in articles, briefings, research notes or briefings.</p>
      <div class="code-sample" role="region" aria-label="Citation example">Compact Index. ({data_year()}). <span class="c">Compact Index open dataset:</span>
U.S. interstate health-profession licensure compacts (v0.1.0) [Data set].
https://compactindex.com/dataset/</div>
      <p class="small muted" style="margin-top:12px;">Link directly to the dataset page or to a specific file under <code>/assets/data/</code>.</p>
    </div>
    <div class="panel content-block" id="dataset-scope">
      <h2>What the dataset is — and is not</h2>
      <p>It is a verified reference snapshot of official compact status as of {fmt_date_long()}. It is not legal advice and it is not a live approval system.</p>
      <p>Each record links to the official commission source and includes the official excerpt used. Where a state has no published fee or date, the value is left empty rather than estimated.</p>{dataset_jobs_note}
      <p class="small muted" style="margin-bottom:0;">Always confirm a final licensure decision with the official state board or compact commission.</p>
    </div>
  </div>
</section>
"""
    body = hero_html + toc_shell(dataset_toc, content)
    nodes = [
        webpage_node(url_path, title, desc),
        breadcrumb_node(url_path, [("Home", "/"), ("Dataset", url_path)]),
        dataset_node,
    ]
    return render_shell(url_path, title, desc, body, current="dataset", jsonld_nodes=nodes)


# ---------------------------------------------------------------------------
# Method page
# ---------------------------------------------------------------------------
def page_method() -> str:
    defs = "".join(f'<div class="definition-card">{status_badge(s)}<h3>{esc(STATUS_LABEL[s])}</h3><p>{esc(STATUS_DEFINITION[s])}</p></div>' for s in STATUS_ORDER)
    steps = [
        ("01", "Read the official source", "Each compact is checked against its commission website, official map, fee page or official embedded map data."),
        ("02", "Archive and quote", "The official text is archived and every record carries an exact excerpt that matches the archived source after whitespace normalization."),
        ("03", "Classify in four states", "Active, implementing, pending legislation or not a member. Enacted law stays implementing until the state is actually issuing or accepting authority."),
        ("04", "Show nulls honestly", "If a date, fee or role is not published by the official source, the record says Not published instead of guessing from memory or a third-party site."),
    ]
    steps_html = "".join(f'<div class="step-card"><div class="step-num">{n}</div><h3>{esc(t)}</h3><p>{esc(d)}</p></div>' for n, t, d in steps)
    src_rows = []
    for c in COMPACTS:
        src_rows.append(f"""
<div class="source-row">
  <div><b>{esc(c['short_name'])}</b><small>{esc(c['profession'])}</small></div>
  <div><p>{esc(c['official_commission_name'])}</p><p class="small muted" style="margin-top:2px;">{esc(c['official_home_url'])}</p></div>
  <a class="source-url" href="{esc(c['official_home_url'])}" target="_blank" rel="noopener">Official site &nearr;</a>
</div>""")
    faqs = [
        ("Why are some dates and fees marked “Not published”?", "Some official pages do not state a state-specific fee or date. Compact Index leaves that field empty and says Not published rather than estimating or pulling a number from a blog or directory."),
        ("Why are territories mentioned in compact totals?", "Some commissions count Guam, the U.S. Virgin Islands or the Northern Mariana Islands in their official totals. Those places sit outside the 50 states and DC, so each compact page shows the official number and reconciles it to the 51-jurisdiction table."),
        ("Is imlcc.org the official IMLC website?", "No. The Interstate Medical Licensure Compact Commission states on its home page that it is not affiliated with imlcc.org and that the only official website is imlcc.com. Compact Index uses imlcc.com for every IMLC record."),
        ("Does Compact Index provide legal or licensure advice?", "No. Compact Index is an independent reference built from official sources. Licensure decisions, eligibility questions and applications must be confirmed with the official state board or compact commission."),
    ]
    url_path = "/method/"
    method_mode = jobs_mode()
    method_jobs_section = ""
    if method_mode != "off":
        method_jobs_section = f"""
<section class="section section-rule" id="jobs-data" data-jobs-context="method">
  <div class="wrap">
    <div class="section-head"><div><span class="eyebrow">Employment listing research</span><h2>Remote RN job listings are a separate data type</h2><p>Job summaries on the <a href="{JOBS_PAGE_PATH}">{'RN Job Examples' if method_mode == 'sample' else 'Remote RN Jobs'}</a> page are employment research. They are not part of the compact policy records, the Atom change feed or the open dataset.</p></div></div>
    <div class="panel content-block">
      <ul>
        <li><strong>Sources:</strong> public employer career pages and authorized application systems.</li>
        <li><strong>What is included:</strong> fully remote RN roles in case management, utilization review and telephone triage from listed employers. Each posting must state that the role is remote and accepts RN licensure, and must pass a check of the official posting and application link. The list is a curated comparison, not every remote nursing job in the U.S.</li>
        <li><strong>License wording:</strong> the employer&rsquo;s own wording is classified as compact required, compact accepted, compact not accepted, unclear or conflicting. A &ldquo;compact preferred&rdquo; note is kept as a separate, optional flag and is not a requirement. The wording is the employer&rsquo;s, not a legal conclusion about eligibility.</li>
        <li><strong>Residence limits:</strong> employer residency wording is kept with its original text. Regional, commuting distance and excluded-state conditions are shown separately and never treated as permission to work from a state.</li>
        <li><strong>Dates:</strong> the original posting date is shown separately from the date the information was last re-checked. A role is removed automatically after 48 hours without re-verification, at any deadline the employer states, or when the employer closes the role.</li>
        <li><strong>Application links:</strong> the employer&rsquo;s posting and application link are re-checked together. Once a role expires or closes it is not shown and its application link is not restored from browser history or storage.</li>
        <li><strong>Unknown or conflicting terms:</strong> details the posting does not state stay marked as not stated and appear as questions to ask the employer. Conflicting license wording is flagged, not resolved.</li>
        <li><strong>Limits:</strong> roles can close at any time; inclusion is not an offer, an employer endorsement or a board approval, and does not mean an applicant meets the employer&rsquo;s requirements. This page and the listings are not legal or licensure advice.</li>
      </ul>
      <p class="small muted" style="margin-bottom:0;">Policy counts, the changes feed and the open dataset cover state-compact policy records only. Employment listings are not counted as policy records and are not mixed into the dataset or the official excerpts.</p>
    </div>
  </div>
</section>"""

    title = "Method & Official Sources | Compact Index"
    desc = "How Compact Index verifies U.S. licensure compact status: official commission sources, four-state classification, exact official quotes and honest nulls for unpublished fields."
    method_toc = [
        ("four-steps", "Four steps"),
        ("four-statuses", "Four statuses"),
        ("official-commissions", "Official commissions"),
        ("what-gets-published", "What gets published"),
        ("limits-corrections", "Limits & corrections"),
    ]
    if method_jobs_section:
        method_toc.append(("jobs-data", "Remote RN jobs data"))
    method_toc.append(("method-faq", "Method FAQ"))
    hero_html = f"""
<section class="page-hero">
  <div class="wrap">
    {breadcrumbs([('Home', '/'), ('Method', None)])}
    <span class="eyebrow">Method &amp; data standards</span>
    <h1>Every status has a receipt.</h1>
    <p class="lead">Compact Index is built for one job: tell a U.S. practitioner whether a compact pathway actually exists between two states, without upgrading enacted law into active authority or filling blanks with guesses.</p>
    <div class="hero-meta">
      <span class="meta-pill"><b>6</b> official commission sources</span>
      <span class="meta-pill"><b>306</b> state records</span>
      <span class="meta-pill">Last checked <b>{fmt_date_long()}</b></span>
    </div>
  </div>
</section>"""
    content = f"""
<section class="section section-tight" id="four-steps">
  <div class="wrap">
    <div class="section-head"><div><span class="eyebrow">Four steps</span><h2>From official page to public record</h2></div></div>
    <div class="steps-grid">{steps_html}</div>
    <figure class="diagram-figure method-diagram">
      <img src="/assets/diagrams/verification-workflow-diagram.svg" width="1040" height="202" loading="lazy" decoding="async" alt="Verification workflow: official commission or board source, exact official excerpt archive, date-stamped cross-check, then public matrix and change feed.">
      <figcaption>Every status follows the same four-step path from the official commission page to the public matrix and change feed.</figcaption>
    </figure>
  </div>
</section>

<section class="section section-rule" id="four-statuses" style="padding-top:20px;">
  <div class="wrap">
    <div class="section-head"><div><span class="eyebrow">Vocabulary</span><h2>The four statuses</h2><p>Only four labels are used for a state-compact record. Nothing is promoted or implied.</p></div></div>
    <div class="definition-grid">{defs}</div>
  </div>
</section>

<section class="section section-rule" id="official-commissions" style="padding-top:20px;">
  <div class="wrap">
    <div class="section-head"><div><span class="eyebrow">Primary sources</span><h2>Official commission sites</h2><p>These are the only sources used to classify a state. Third-party blogs, directories, social posts and encyclopedias are never used for status.</p></div></div>
    <div class="source-list">{''.join(src_rows)}</div>
    <div class="callout info" style="margin-top:16px;">
      <div class="callout-mark" aria-hidden="true">i</div>
      <div>
        <h3 style="font-family:var(--font-sans);font-size:14px;font-weight:800;letter-spacing:0;margin-bottom:3px;">IMLC domain notice</h3>
        <p>The IMLCC home page states that the Commission is not affiliated with imlcc.org and that the only official website is imlcc.com. Compact Index uses imlcc.com exclusively for IMLC records.</p>
      </div>
    </div>
  </div>
</section>

<section class="section section-rule" style="padding-top:20px;">
  <div class="wrap two-col">
    <div class="panel content-block" id="what-gets-published">
      <h2>What gets published</h2>
      <p>Each state-compact record includes a status, dates where published, a state fee where published, a short plain-English note, the official source URL and the exact official excerpt. The open dataset exports the same publication-ready fields under CC BY 4.0.</p>
      <p>Compact counts in the 51-jurisdiction tables cover all 50 states plus the District of Columbia. Where a commission includes territories in its official total, that difference is written out in plain numbers on the compact profile.</p>
      <p style="margin-bottom:0;"><a class="text-link" href="/dataset/">Browse the open dataset &rarr;</a></p>
    </div>
    <div class="panel content-block" id="limits-corrections">
      <h2>Limits and corrections</h2>
      <p>Compact Index is an independent reference, not a licensing board or a law firm. It does not grant licenses, privileges or authorizations and it is not affiliated with any commission.</p>
      <p>Official rules change. A pending bill can pass, an implementing state can open applications, and a board can change a fee. Always confirm the current rule with the official state board or commission before applying or practicing.</p>
      <p style="margin-bottom:0;">Every record shows the date it was checked ({fmt_date_long()}) and links directly to the official page used.</p>
    </div>
  </div>
</section>
{method_jobs_section}
<section class="section section-rule" id="method-faq" style="padding-top:20px;">
  <div class="wrap">
    <div class="section-head"><div><span class="eyebrow">Questions</span><h2>Method FAQ</h2></div></div>
    <div class="faq-list" style="max-width:860px;">
      {''.join(f'<div class="faq-item"><h3>{esc(q)}</h3><p>{esc(a)}</p></div>' for q, a in faqs)}
    </div>
  </div>
</section>
"""
    body = hero_html + toc_shell(method_toc, content)
    nodes = [
        webpage_node(url_path, title, desc),
        breadcrumb_node(url_path, [("Home", "/"), ("Method", url_path)]),
        faq_node(url_path, faqs),
    ]
    return render_shell(url_path, title, desc, body, current="method", jsonld_nodes=nodes)


# ---------------------------------------------------------------------------
# California RN endorsement guide
# ---------------------------------------------------------------------------
def page_guide_ca_rn() -> str:
    url_path = "/guides/california-rn-endorsement/"
    e = ENDORSEMENT_BY[("nlc", "CA")]
    ev = e["evidence"]
    fee_ev = e.get("fee_evidence") or {}
    fee_display = fmt_fee(e.get("application_fee_usd"))
    title = "California RN License by Endorsement Checklist | Compact Index"
    desc = (
        "Free California RN endorsement checklist for nurses licensed in another state: "
        "$350 BRN fee, Live Scan or $49 fingerprint card, official steps and source excerpts."
    )
    checklist_rows = [
        (
            "Confirm California requires endorsement rather than the NLC",
            "You",
            "Active RN license in another state, district or U.S. territory",
            "Checker result showing California is not an NLC state",
            "Confirm California NLC status and the BRN endorsement page",
        ),
        (
            "Submit the California BRN endorsement application and application fee",
            "You",
            "Completed BRN application for an RN licensed in another state",
            "BRN application confirmation and payment record",
            f"Current application fee on the official BRN fee schedule ({fee_display} at last check)",
        ),
        (
            "Arrange license and education verification",
            "You with your prior board and school",
            "Application submitted to the California BRN",
            "Verification records submitted as directed by the BRN",
            "BRN instructions for license and education verification",
        ),
        (
            "Complete the fingerprint requirement",
            "You",
            "Application in progress with the California BRN",
            "Live Scan completion record, or hard card submitted by mail",
            "Live Scan site fees; $49 manual fingerprint card processing fee applies only to hard cards",
        ),
        (
            "Confirm the California RN license before practicing",
            "You",
            "All application items submitted and processed",
            "California RN license issued by the BRN",
            "Official California BRN license record before starting work",
        ),
    ]
    rows_html = "".join(
        "<tr>" + "".join(f"<td>{esc(cell)}</td>" for cell in row) + "</tr>"
        for row in checklist_rows
    )
    qas = [
        (
            "How long does it take to get a California RN license by endorsement?",
            "The official California BRN endorsement and fee pages checked for this record do not state a fixed processing time. Timing depends on when the BRN receives the completed application, license and education verification, and fingerprint results. Check the BRN's official processing times page at https://www.rn.ca.gov/times.shtml or contact the BRN directly for the current status of an application; this checklist does not estimate or guarantee a processing time.",
        ),
        (
            "How much does it cost to get a California RN license by endorsement?",
            f"The California BRN fee schedule lists a {fee_display} Registered Nurse Endorsement Application fee for an RN licensed in another state, district or U.S. territory. Fingerprints are also required: Live Scan processing fees are paid at the Live Scan site, or a $49 manual fingerprint card processing fee applies when submitting a hard card. The total therefore depends on the fingerprint method, so {fee_display} + $49 = $399 is not a universal total. Verify current amounts on the official BRN fee schedule before paying; board fees are paid to the BRN, not to Compact Index.",
        ),
        (
            "How do I endorse an RN license to California?",
            "Five steps: (1) confirm you are applying to the California BRN for licensure by endorsement, because California is not an NLC state; (2) submit the BRN endorsement application with the application fee; (3) arrange license and education verification as directed by the BRN; (4) complete the fingerprint requirement using Live Scan or a hard fingerprint card; (5) confirm the California RN license is issued before practicing. The five-step checklist below lists the proof to keep and what to verify before paying for each step.",
        ),
    ]
    qa_html = "".join(
        f'<div class="faq-item"><h3>{esc(q)}</h3><p>{esc(a)}</p></div>' for q, a in qas
    )
    guide_mode = jobs_mode()
    guide_jobs_section = ""
    if guide_mode != "off":
        guide_jobs_section = f"""
<section class="section section-rule" id="after-california-license" data-jobs-context="guide">
  <div class="wrap two-col">
    <div class="panel content-block">
      <span class="eyebrow">Compact rules</span>
      <h2>After the California RN license: compact rules</h2>
      <p>California issues its own RN license and is not an NLC state, so the California BRN requirements above control. If you are weighing practice in another state, check whether a compact pathway exists there before you rely on it.</p>
      <p style="margin-bottom:0;"><a href="/compacts/nlc/">NLC rules and state map</a> &middot; <a href="/compacts/nlc/california/">California NLC record</a> &middot; <a href="/tools/checker/?compact=nlc">Check an NLC state pair</a></p>
    </div>
    <div class="panel content-block">
      <span class="eyebrow">Employer requirements</span>
      <h2>Comparing remote RN roles?</h2>
      <p>Employer job postings can add their own license, residency and schedule requirements on top of any state license. Remote work does not mean a role accepts nurses from every state. The $39 Playbook covers license steps, not employer hiring decisions.</p>
      <p style="margin-bottom:0;"><a href="{JOBS_PAGE_PATH}">{esc(context_jobs_label(guide_mode))} &rarr;</a></p>
    </div>
  </div>
</section>"""

    guide_video = video_embed_html(url_path)
    guide_toc = [
        ("direct-answer", "Direct answer"),
        ("pathway-diagram", "Decision path"),
    ]
    if guide_video:
        guide_toc.append(("video", "Video"))
    guide_toc += [
        ("questions", "Common questions"),
        ("checklist", "5-step checklist"),
        ("official-sources", "Official BRN sources"),
        ("scope", "Scope limits"),
    ]
    if guide_jobs_section:
        guide_toc.append(("after-california-license", "After California license"))
    hero_html = f"""
<section class="page-hero">
  <div class="wrap">
    {breadcrumbs([('Home', '/'), ('Guides', '/guides/'), ('California RN endorsement', None)])}
    <span class="eyebrow">Free checklist &middot; official sources &middot; checked {fmt_date_long()}</span>
    <h1>California RN License by Endorsement Checklist</h1>
    <p class="lead">This free checklist explains how to get a California RN license by endorsement for registered nurses who completed their nursing education in the United States and already hold an active RN license in another state, district or U.S. territory, and want to apply to the California Board of Registered Nursing (BRN). It does not cover international nursing education, first-time exam candidates, LVNs or APRNs. California is not an NLC state, so the compact pathway does not apply.</p>
    <div class="hero-meta">
      <span class="meta-pill"><b>{esc(fee_display)}</b> BRN endorsement application fee</span>
      <span class="meta-pill"><b>Not an NLC state</b> endorsement required</span>
      <span class="meta-pill"><b>Live Scan or hard card</b> fingerprints required</span>
      <span class="meta-pill"><b>U.S.-trained RNs</b> with an active out-of-state license</span>
    </div>
  </div>
</section>"""
    content = f"""
<section class="section section-tight" id="direct-answer">
  <div class="wrap">
    <div class="panel content-block">
      <h2>Direct answer</h2>
      <p>California does not participate in the Nurse Licensure Compact. A nurse licensed in another state cannot use a multistate license to practice in California and must apply to the California Board of Registered Nursing for licensure by endorsement.</p>
      <p style="margin-bottom:0;">The BRN application fee is {esc(fee_display)}. All applicants must submit fingerprints using either Live Scan or a fingerprint card; the official fee schedule lists a $49 manual fingerprint card processing fee for DOJ and FBI checks, while Live Scan processing fees are paid at the Live Scan site. The $49 card fee applies only when submitting fingerprint cards, so {esc(fee_display)} + $49 is not a universal total.</p>
    </div>
    <div class="evidence-metrics" style="margin-top:16px;">
      <div class="evidence-metric"><b>{esc(fee_display)}</b><span>RN endorsement application fee</span></div>
      <div class="evidence-metric"><b>$49</b><span>Manual fingerprint card fee (hard card only)</span></div>
      <div class="evidence-metric"><b>Not a member</b><span>California NLC status</span></div>
      <div class="evidence-metric"><b>{fmt_date_short(ev['checked_at'])}</b><span>Official BRN source checked</span></div>
    </div>
  </div>
</section>

<section class="section section-rule" id="pathway-diagram">
  <div class="wrap">
    <div class="section-head">
      <div>
        <span class="eyebrow">Decision path</span>
        <h2>Compact or endorsement? Three checks.</h2>
        <p>California is not an NLC state, so the BRN endorsement route applies. Confirm the order before paying a fee.</p>
      </div>
    </div>
    <figure class="diagram-figure">
      <img src="/assets/diagrams/ca-rn-pathway-diagram.svg" width="960" height="232" loading="lazy" decoding="async" alt="Decision path: check Nurse Licensure Compact status, confirm California is a non-compact state, then follow the California BRN endorsement checklist.">
      <figcaption>Three-step decision path: check compact status, confirm California is non-compact, then follow the BRN endorsement checklist.</figcaption>
    </figure>
  </div>
</section>

{guide_video}

<section class="section section-rule" id="questions">
  <div class="wrap">
    <div class="section-head">
      <div>
        <span class="eyebrow">Common questions</span>
        <h2>California RN endorsement: time, cost and steps</h2>
        <p>Direct answers from the official California BRN pages cited on this page. No processing time is estimated or guaranteed.</p>
      </div>
    </div>
    <div class="faq-list" style="max-width:860px;">{qa_html}</div>
  </div>
</section>

<section class="section section-rule" id="checklist">
  <div class="wrap">
    <div class="section-head">
      <div>
        <span class="eyebrow">Executable action checklist</span>
        <h2>Five steps from out-of-state RN license to California endorsement</h2>
        <p>Each row lists the task, who owns it, the prerequisite, the proof to keep, and what to verify before paying.</p>
      </div>
    </div>
    <div class="table-panel">
      <div class="table-wrap-head">
        <div><h3 style="font-family:var(--font-sans);font-size:14px;margin:0;">California RN endorsement checklist</h3><p>Task | Owner | Prerequisite | Proof of Completion | Verify Before Paying</p></div>
        <span class="table-count"><b>5</b> rows</span>
      </div>
      <div class="table-scroll">
        <table class="data-table checklist-table">
          <thead><tr><th>Task</th><th>Owner</th><th>Prerequisite</th><th>Proof of Completion</th><th>Verify Before Paying</th></tr></thead>
          <tbody>{rows_html}</tbody>
        </table>
      </div>
      <p class="table-footnote"><strong>Fee note:</strong> the official California fee schedule lists a {esc(fee_display)} RN endorsement application fee. The $49 manual fingerprint card processing fee applies only when submitting fingerprint cards; Live Scan processing fees are paid at the Live Scan site. Verify current amounts on the official California BRN fee schedule before paying. {correction_hint()}</p>
    </div>
  </div>
</section>

<section class="section section-rule" id="official-sources">
  <div class="wrap">
    <div class="section-head">
      <div>
        <span class="eyebrow">Official sources</span>
        <h2>What the California BRN publishes</h2>
        <p>Excerpts below are copied from the official BRN pages archived when this record was checked.</p>
      </div>
    </div>
    <div class="panel content-block">
      <h3>Application requirements</h3>
      {quote_block(ev['verbatim_quote'], ev['source_url'], ev['checked_at'], 'Official California Board of Registered Nursing excerpt', small=True)}
      <h3 style="margin-top:18px;">Fee schedule</h3>
      {quote_block(fee_ev.get('verbatim_quote', ''), fee_ev.get('source_url', e['endorsement_url']), fee_ev.get('checked_at', ev['checked_at']), 'Official California BRN fee schedule excerpt', small=True)}
      <p class="small muted" style="margin:12px 0 0;">Official pages: <a href="{esc(e['endorsement_url'])}" target="_blank" rel="noopener">California BRN endorsement application &nearr;</a> &middot; <a href="https://www.rn.ca.gov/times.shtml" target="_blank" rel="noopener">California BRN processing times &nearr;</a> &middot; <a href="{esc(e['board_url'])}" target="_blank" rel="noopener">California Board of Registered Nursing &nearr;</a>. Checked {fmt_date(ev['checked_at'])}. The BRN processing times page is linked for current posted timeframes; this checklist does not promise a fixed processing time. {correction_hint()}</p>
    </div>
  </div>
</section>

<section class="section section-rule" id="scope">
  <div class="wrap">
    <div class="panel content-block scope-panel">
      <span class="eyebrow">Scope and limits</span>
      <h2>What this checklist does not cover</h2>
      <div class="scope-grid">
        <div>
          <h3>This checklist is for</h3>
          <ul>
            <li>Registered nurses who already hold an active license in another U.S. state, district or U.S. territory.</li>
            <li>Readers who want the official BRN application route, documented fees and records to keep before paying.</li>
            <li>Practitioners comparing the independent California route with compact membership in other states.</li>
          </ul>
        </div>
        <div>
          <h3>This checklist does not</h3>
          <ul>
            <li>Cover international nursing education, first-time exam candidates, LVNs or APRNs; those applicants must use the corresponding BRN application route.</li>
            <li>Submit applications, assess individual eligibility, or promise approval, approval rates or processing times.</li>
            <li>Collect identity documents, license scans, transcripts or personal application files.</li>
            <li>Replace the official BRN instructions or the BRN fee schedule; state board fees are paid directly to the official board or its vendor.</li>
          </ul>
        </div>
      </div>
    </div>
  </div>
</section>

<section class="section section-rule" id="related-guides">
  <div class="wrap">
    <div class="panel content-block">
      <span class="eyebrow">Related guides</span>
      <h2>Other official-source next-step guides</h2>
      <ul>
        <li><a href="/guides/">All six Compact Index guides</a> &mdash; browse every free official-source guide by profession and state.</li>
        <li><a href="/guides/new-york-rn-endorsement/">New York RN license by endorsement: Form 1 guide</a> &mdash; NYSED Form 1 fee, verification and coursework requirements for the other large non-NLC state.</li>
        <li><a href="/guides/social-work-compact-2027-timeline/">Social Work Compact 2027 timeline and state routes</a> &mdash; what to do while the data system is still being built.</li>
        <li><a href="/guides/illinois-rn-license-endorsement/">Illinois RN license by endorsement guide</a> &mdash; IDFPR application fee, temporary permit and Live Scan TCN steps.</li>
        <li><a href="/guides/massachusetts-rn-license-endorsement/">Massachusetts RN license by reciprocity and endorsement</a> &mdash; Board of Registration in Nursing application and background-check steps.</li>
        <li><a href="/guides/texas-lpc-license-requirements/">Texas LPC license requirements</a> &mdash; BHEC independent application steps where Texas does not offer endorsement for LPCs.</li>
      </ul>
    </div>
  </div>
</section>

{guide_jobs_section}

<section class="section section-rule">
  <div class="wrap">
    <div class="cta-band">
      <div>
        <h2>Want the same checklist as an offline, printable workbook?</h2>
        <p>The free five-step checklist above stays on this page. The $39 one-time State-to-State Licensure Playbook packages an offline printable HTML manual, fill-in state application worksheets for 25 verified state licensing routes, the six-compact by 51-jurisdiction status matrix, conditional fee breakdowns and a pre-application verification checklist. The public facts on this page stay free.</p>
      </div>
      <div class="cta-actions">
        {cta_link("playbook", "Get the Playbook — $39", "See pricing", "btn btn-light")}
        <a class="btn btn-ghost" style="color:#fff;border-color:rgba(255,255,255,0.35);" href="/compacts/nlc/california/">California NLC status</a>
        {purchase_disclaimer_html(dark=True, link_terms=False)}
      </div>
    </div>
  </div>
</section>
"""
    body = hero_html + toc_shell(guide_toc, content)
    nodes = [
        webpage_node(url_path, title, desc),
        breadcrumb_node(url_path, [("Home", "/"), ("Guides", "/guides/"), ("California RN endorsement", url_path)]),
    ]
    _vn = video_embed_node(url_path)
    if _vn:
        nodes.append(_vn)
    return render_shell(url_path, title, desc, body, current="guides", jsonld_nodes=nodes)


def page_guide_ny_rn_endorsement() -> str:
    """Free, official-source Form 1 endorsement guide for New York RNs."""
    url_path = "/guides/new-york-rn-endorsement/"
    e = ENDORSEMENT_BY[("nlc", "NY")]
    rec = RECORD_BY[("nlc", "NY")]
    ev = e["evidence"]
    nlc_ev = rec["evidence"]
    fee_display = fmt_fee(e.get("application_fee_usd"))
    permit_match = re.search(r"limited permit[^$]*\$(\d+)", e.get("fee_note", ""), re.I)
    permit_display = f"${int(permit_match.group(1)):,}" if permit_match else "Not published"
    title = "New York RN License by Endorsement: Form 1 Guide | Compact Index"
    desc = (
        "Free New York RN endorsement guide for out-of-state nurses: $143 Form 1 fee, "
        "optional $35 Limited Permit, NYSED verification and coursework requirements, exact official excerpts."
    )
    checklist_rows = [
        (
            "Confirm New York is not an NLC member state and choose the Form 1 endorsement route",
            "You",
            "Active RN license in another state, district or U.S. territory",
            "Checker result showing New York is not an NLC state, plus the NYSED endorsement page",
            "Current New York NLC status on the official map and the NYSED endorsement page",
        ),
        (
            "Submit Form 1 - Application for Licensure with the Form 1 fee",
            "You",
            "Completed Form 1 and the required application fee",
            "NYSED application confirmation and payment record",
            f"Current Form 1 fee on the official NYSED endorsement page ({fee_display} at last check)",
        ),
        (
            "Arrange nursing education and all prior license verification",
            "You with your school and prior boards",
            "Form 1 application submitted to NYSED",
            "Verification records submitted as directed by NYSED",
            "NYSED instructions for verifying education and every license held",
        ),
        (
            "Complete any required New York coursework and check the official background-check list",
            "You",
            "NYSED review of your education and licensure history",
            "Completion records for Child Abuse Reporting and Infection Control coursework, plus the current official checklist",
            "Official NYSED checklist for current coursework and background-check requirements; the endorsement page checked does not list a fingerprint requirement",
        ),
        (
            "Confirm the New York RN license before practicing; request a Limited Permit only if needed",
            "You",
            "All NYSED application items submitted and processed",
            "New York RN license issued by NYSED, or a Limited Permit if requested",
            f"Current Limited Permit fee on the official NYSED page ({permit_display} at last check, if requested) and the official license record",
        ),
    ]
    rows_html = "".join(
        "<tr>" + "".join(f"<td>{esc(cell)}</td>" for cell in row) + "</tr>"
        for row in checklist_rows
    )
    qas = [
        (
            "Can I use an NLC multistate license to practice nursing in New York?",
            "No. New York is " + STATUS_SHORT[rec["status"]] + " under the Nurse Licensure Compact. "
            + esc(rec["note"]) + " An out-of-state RN must apply to the "
            + esc(e["board_name"]) + " through NYSED Office of the Professions for licensure by endorsement using Form 1. "
            + "The official NLC map excerpt checked on " + esc(fmt_date_short(nlc_ev["checked_at"])) + " states: "
            + esc(nlc_ev["verbatim_quote"]),
        ),
        (
            "How much does New York RN licensure by endorsement cost?",
            f"The official NYSED endorsement page states that Form 1 - Application for Licensure must be submitted with the {fee_display} fee. "
            f"A Limited Permit, if requested, costs an additional {permit_display}. "
            + esc(e["fee_note"]) + " Verify current amounts on the official NYSED page before paying; board fees are paid to NYSED, not to Compact Index.",
        ),
        (
            "What does NYSED verify for a New York RN endorsement application?",
            esc(e["summary"]) + " " + esc(e["fingerprint_or_background_note"])
            + " This guide does not estimate or guarantee a processing time; check the official NYSED checklist for the current requirements before paying.",
        ),
    ]
    qa_html = "".join(
        f'<div class="faq-item"><h3>{esc(q)}</h3><p>{a}</p></div>' for q, a in qas
    )
    guide_mode = jobs_mode()
    guide_jobs_section = ""
    if guide_mode != "off":
        guide_jobs_section = f"""
<section class="section section-rule" id="after-new-york-license" data-jobs-context="guide">
  <div class="wrap two-col">
    <div class="panel content-block">
      <span class="eyebrow">Compact rules</span>
      <h2>After the New York RN license: compact rules</h2>
      <p>New York issues its own RN license and is not an NLC state, so the NYSED requirements above control. If you are weighing practice in another state, check whether a compact pathway exists there before relying on it.</p>
      <p style="margin-bottom:0;"><a href="/compacts/nlc/">NLC rules and state map</a> &middot; <a href="/compacts/nlc/new-york/">New York NLC record</a> &middot; <a href="/tools/checker/?compact=nlc">Check an NLC state pair</a></p>
    </div>
    <div class="panel content-block">
      <span class="eyebrow">Employer requirements</span>
      <h2>Comparing remote RN roles?</h2>
      <p>Employer job postings can add their own license, residency and schedule requirements on top of any state license. Remote work does not mean a role accepts nurses from every state. The $39 Playbook covers license steps, not employer hiring decisions.</p>
      <p style="margin-bottom:0;"><a href="{JOBS_PAGE_PATH}">{esc(context_jobs_label(guide_mode))} &rarr;</a></p>
    </div>
  </div>
</section>"""

    guide_toc = [
        ("direct-answer", "Direct answer"),
        ("questions", "Common questions"),
        ("checklist", "5-step checklist"),
        ("official-sources", "Official NYSED sources"),
        ("scope", "Scope limits"),
        ("related-guides", "Related guides"),
    ]
    if guide_jobs_section:
        guide_toc.append(("after-new-york-license", "After New York license"))
    hero_html = f"""
<section class="page-hero">
  <div class="wrap">
    {breadcrumbs([('Home', '/'), ('Guides', '/guides/'), ('New York RN endorsement', None)])}
    <span class="eyebrow">Free checklist &middot; official sources &middot; checked {fmt_date_short(ev['checked_at'])}</span>
    <h1>New York RN License by Endorsement: Form 1 Guide</h1>
    <p class="lead">This free guide explains how to apply to the {esc(e['board_name'])}, NYSED Office of the Professions, for New York RN licensure by endorsement when you already hold an active RN license in another state. New York is not an NLC member state, so an out-of-state NLC multistate license cannot be used to practice in New York. This guide covers Form 1, official NYSED fees, verification and coursework requirements; it does not cover first-time exam candidates, LVNs or APRNs.</p>
    <div class="hero-meta">
      <span class="meta-pill"><b>{esc(fee_display)}</b> Form 1 application fee</span>
      <span class="meta-pill"><b>{esc(permit_display)}</b> optional Limited Permit, if requested</span>
      <span class="meta-pill"><b>Not a member</b> New York NLC status</span>
      <span class="meta-pill"><b>NYSED</b> education and license verification</span>
    </div>
  </div>
</section>"""
    content = f"""
<section class="section section-tight" id="direct-answer">
  <div class="wrap">
    <div class="panel content-block">
      <h2>Direct answer</h2>
      <p>New York is {STATUS_SHORT[rec['status']]} under the Nurse Licensure Compact. An out-of-state RN cannot use a multistate license to practice in New York and must submit <strong>Form 1 - Application for Licensure</strong> to the {esc(e['board_name'])}, NYSED Office of the Professions, with the {esc(fee_display)} application fee.</p>
      <p style="margin-bottom:0;">A Limited Permit, if requested, costs an additional {esc(permit_display)}. NYSED requires verification of nursing education and all licenses held, and notes that additional coursework in Child Abuse Reporting and Infection Control may be required. The official endorsement page checked does not list a fingerprint requirement; confirm the current NYSED checklist before paying.</p>
    </div>
    <div class="evidence-metrics" style="margin-top:16px;">
      <div class="evidence-metric"><b>{esc(fee_display)}</b><span>Form 1 application fee</span></div>
      <div class="evidence-metric"><b>{esc(permit_display)}</b><span>Optional Limited Permit fee</span></div>
      <div class="evidence-metric"><b>Not a member</b><span>New York NLC status</span></div>
      <div class="evidence-metric"><b>{fmt_date_short(ev['checked_at'])}</b><span>Official NYSED source checked</span></div>
    </div>
  </div>
</section>

<section class="section section-rule" id="questions">
  <div class="wrap">
    <div class="section-head">
      <div>
        <span class="eyebrow">Common questions</span>
        <h2>New York RN endorsement: status, cost and verification</h2>
        <p>Direct answers from the official NYSED and NLC map pages cited below. No processing time is estimated or guaranteed.</p>
      </div>
    </div>
    <div class="faq-list" style="max-width:860px;">{qa_html}</div>
  </div>
</section>

<section class="section section-rule" id="checklist">
  <div class="wrap">
    <div class="section-head">
      <div>
        <span class="eyebrow">Executable action checklist</span>
        <h2>Five steps from out-of-state RN license to New York Form 1</h2>
        <p>Each row lists the task, who owns it, the prerequisite, the proof to keep, and what to verify before paying.</p>
      </div>
    </div>
    <div class="table-panel">
      <div class="table-wrap-head">
        <div><h3 style="font-family:var(--font-sans);font-size:14px;margin:0;">New York RN endorsement checklist</h3><p>Task | Owner | Prerequisite | Proof of Completion | Verify Before Paying</p></div>
        <span class="table-count"><b>5</b> rows</span>
      </div>
      <div class="table-scroll">
        <table class="data-table checklist-table">
          <thead><tr><th>Task</th><th>Owner</th><th>Prerequisite</th><th>Proof of Completion</th><th>Verify Before Paying</th></tr></thead>
          <tbody>{rows_html}</tbody>
        </table>
      </div>
      <p class="table-footnote"><strong>Fee note:</strong> the official NYSED endorsement page lists a {esc(fee_display)} Form 1 application fee and an optional {esc(permit_display)} Limited Permit fee. Board fees are paid to NYSED, not to Compact Index. Verify current amounts on the official NYSED page before paying. {correction_hint()}</p>
    </div>
  </div>
</section>

<section class="section section-rule" id="official-sources">
  <div class="wrap">
    <div class="section-head">
      <div>
        <span class="eyebrow">Official NYSED sources</span>
        <h2>What NYSED and the official NLC map publish</h2>
        <p>Exact excerpts below are copied from the official pages archived when this record was checked on {esc(fmt_date_short(ev['checked_at']))} ({esc(ev['checked_at'])}).</p>
      </div>
    </div>
    <div class="panel content-block">
      <h3>Form 1 and the {esc(fee_display)} fee</h3>
      {quote_block(ev['verbatim_quote'], ev['source_url'], ev['checked_at'], 'Official New York State Board for Nursing excerpt', small=True)}
      <h3 style="margin-top:18px;">New York NLC status</h3>
      {quote_block(nlc_ev['verbatim_quote'], nlc_ev['source_url'], nlc_ev['checked_at'], 'Official NLC map excerpt', small=True)}
      <p class="small muted" style="margin:12px 0 0;">Official pages: <a href="{esc(e['endorsement_url'])}" target="_blank" rel="noopener">{esc(e['board_name'])} endorsement &nearr;</a> &middot; <a href="{esc(e['board_url'])}" target="_blank" rel="noopener">{esc(e['board_name'])} &nearr;</a> &middot; <a href="{esc(nlc_ev['source_url'])}" target="_blank" rel="noopener">Official NLC map &nearr;</a>. Checked {fmt_date(ev['checked_at'])}. {esc(e['fingerprint_or_background_note'])} {correction_hint()}</p>
    </div>
  </div>
</section>

<section class="section section-rule" id="scope">
  <div class="wrap">
    <div class="panel content-block scope-panel">
      <span class="eyebrow">Scope and limits</span>
      <h2>What this guide does not cover</h2>
      <div class="scope-grid">
        <div>
          <h3>This guide is for</h3>
          <ul>
            <li>Registered nurses who already hold an active license in another U.S. state, district or territory and want to apply to NYSED for New York licensure by endorsement.</li>
            <li>Readers who want the official Form 1 fee, verification and coursework requirements plus the records to keep before paying.</li>
            <li>Practitioners checking whether an out-of-state NLC multistate license works in New York (it does not).</li>
          </ul>
        </div>
        <div>
          <h3>This guide does not</h3>
          <ul>
            <li>Cover first-time exam candidates, LVNs, APRNs or international nursing education; those applicants must use the corresponding NYSED route.</li>
            <li>Submit Form 1, assess individual eligibility, or promise approval, approval rates or processing times.</li>
            <li>Collect identity documents, license scans, transcripts or personal application files.</li>
            <li>Replace the official NYSED instructions or fee list; state board fees are paid directly to NYSED or its vendor.</li>
          </ul>
        </div>
      </div>
    </div>
  </div>
</section>

<section class="section section-rule" id="related-guides">
  <div class="wrap">
    <div class="panel content-block">
      <span class="eyebrow">Related guides</span>
      <h2>Other official-source next-step guides</h2>
      <ul>
        <li><a href="/guides/">All six Compact Index guides</a> &mdash; browse every free official-source guide by profession and state.</li>
        <li><a href="/guides/california-rn-endorsement/">California RN license by endorsement checklist</a> &mdash; BRN application, fee and fingerprint options for the other large non-NLC state.</li>
        <li><a href="/guides/social-work-compact-2027-timeline/">Social Work Compact 2027 timeline and state routes</a> &mdash; what to do while the data system is still being built.</li>
        <li><a href="/guides/illinois-rn-license-endorsement/">Illinois RN license by endorsement guide</a> &mdash; IDFPR application fee, temporary permit and Live Scan TCN steps.</li>
        <li><a href="/guides/massachusetts-rn-license-endorsement/">Massachusetts RN license by reciprocity and endorsement</a> &mdash; Board of Registration in Nursing application and background-check steps.</li>
        <li><a href="/guides/texas-lpc-license-requirements/">Texas LPC license requirements</a> &mdash; BHEC independent application steps where Texas does not offer endorsement for LPCs.</li>
      </ul>
    </div>
  </div>
</section>

{guide_jobs_section}

<section class="section section-rule">
  <div class="wrap">
    <div class="cta-band">
      <div>
        <h2>Want the same checklist as an offline, printable workbook?</h2>
        <p>The free five-step New York checklist above stays on this page. The $39 one-time State-to-State Licensure Playbook packages an offline printable HTML manual, fill-in state application worksheets for 25 verified state licensing routes, the six-compact by 51-jurisdiction status matrix, conditional fee breakdowns and a pre-application verification checklist. The public facts on this page stay free.</p>
      </div>
      <div class="cta-actions">
        {cta_link("playbook", "Get the Playbook — $39", "See pricing", "btn btn-light")}
        <a class="btn btn-ghost" style="color:#fff;border-color:rgba(255,255,255,0.35);" href="/compacts/nlc/new-york/">New York NLC status</a>
        {purchase_disclaimer_html(dark=True, link_terms=False)}
      </div>
    </div>
  </div>
</section>
"""
    body = hero_html + toc_shell(guide_toc, content)
    nodes = [
        webpage_node(url_path, title, desc),
        breadcrumb_node(url_path, [("Home", "/"), ("Guides", "/guides/"), ("New York RN endorsement", url_path)]),
    ]
    return render_shell(url_path, title, desc, body, current="guides", jsonld_nodes=nodes)


def page_guide_social_work_2027_timeline() -> str:
    """Free, official-source timeline and state-route guide for the Social Work Compact."""
    url_path = "/guides/social-work-compact-2027-timeline/"
    comp = COMPACT_BY_SLUG["social-work"]
    ctr = counts_for("social-work")
    fees = comp["commission_fees"]
    ch008 = next(ch for ch in CHANGES if ch.get("id") == "chg-008")
    ch009 = next(ch for ch in CHANGES if ch.get("id") == "chg-009")
    milestone_month_label = f"{MONTH_NAMES_LONG[int(ch008['date'][5:7]) - 1]} {data_year(ch008['date'])}"
    sw_records = [r for r in RECORDS if r["compact_slug"] == "social-work"]
    pending_codes = ", ".join(r["state_code"] for r in sw_records if r["status"] == "pending_legislation")
    state_order = ("CA", "NY", "FL", "IL", "MA")
    sw_endorsements = [ENDORSEMENT_BY[("social-work", code)] for code in state_order]
    title = "Social Work Compact 2027 Timeline & State Routes | Compact Index"
    desc = (
        "35 states enacted, 0 issuing multistate licenses: official Social Work Compact data system "
        "timeline for Spring 2027, five core requirements and five verified state endorsement routes."
    )
    req_items = "".join(
        f'<li><p class="req-summary">{esc(req["summary"])}</p>'
        f'<p class="req-quote">{esc(req["verbatim_quote"])} '
        f'<a href="{esc(req["source_url"])}" target="_blank" rel="noopener">{esc(source_domain(req["source_url"]))} &nearr;</a></p></li>'
        for req in comp["core_requirements"]
    )
    checklist_rows = [
        (
            "Confirm that enacted status does not mean an active multistate license",
            "You",
            f"Compact status table showing {ctr['implementing']} implementing and {ctr['active']} active states",
            "Screenshot or note of the official status count and the Commission fee statement",
            "Official Commission news and fee statement before relying on compact authority",
        ),
        (
            "Check whether your home and target states are members, pending or non-members",
            "You",
            f"51-jurisdiction matrix; {pending_codes} are pending legislation",
            "State pair result from the free checker and the official compact map",
            "Current official map before paying any state board fee",
        ),
        (
            "Prepare the five published core qualification items",
            "You with your home-state board and school",
            "Active, unencumbered home-state license or eligibility for one",
            "Home-state background check record, exam result, accredited degree record and fee budget",
            "Official Commission eligibility page and your home-state board instructions",
        ),
        (
            "Use a verified single-state or endorsement route if you need to practice now",
            "You",
            "Target state is not issuing multistate licenses yet",
            "Official target-state application, fee and license verification records",
            "Current target-state board fee schedule and application checklist before paying",
        ),
        (
            "Recheck the Commission data-system timeline before Spring 2027 plans",
            "You",
            "Official Commission update announcing data-system completion and multistate license availability",
            "Updated official Commission announcement and published multistate fee schedule",
            "Official Commission announcement and a published fee schedule; no multistate fee schedule is published yet",
        ),
    ]
    rows_html = "".join(
        "<tr>" + "".join(f"<td>{esc(cell)}</td>" for cell in row) + "</tr>"
        for row in checklist_rows
    )
    route_rows_html = "".join(
        "<tr>" + "".join(f"<td>{cell}</td>" for cell in (
            f'<a href="/compacts/social-work/{esc(en["state_slug"])}/">{esc(en["state_name"])} ({esc(en["state_code"])})</a>',
            esc(ROUTE_TYPE_LABELS[route_kind(en)]),
            esc(fmt_fee(en.get("application_fee_usd"))),
            f'<a href="{esc(en["endorsement_url"])}" target="_blank" rel="noopener">{esc(source_domain(en["endorsement_url"]))} &nearr;</a>',
            esc(fmt_date_short(en["evidence"]["checked_at"])),
        )) + "</tr>"
        for en in sw_endorsements
    )
    guide_toc = [
        ("direct-answer", "Direct answer"),
        ("timeline", f"{milestone_month_label} legislative milestones"),
        ("requirements", "Core requirements"),
        ("before-2027", "What to do before Spring 2027"),
        ("state-routes", "Five verified state routes"),
        ("official-sources", "Official sources"),
        ("scope", "Scope limits"),
        ("related-guides", "Related guides"),
    ]
    hero_html = f"""
<section class="page-hero compact-tone">
  <div class="wrap">
    {breadcrumbs([('Home', '/'), ('Guides', '/guides/'), ('Social Work Compact 2027 timeline', None)])}
    <span class="eyebrow">Free official-source guide &middot; checked {fmt_date_short(comp['checked_at'])}</span>
    <h1>Social Work Compact 2027 Timeline &amp; State Routes</h1>
    <p class="lead">Legislation is not a license. {ctr['implementing']} states have enacted the Social Work Licensure Compact, but {ctr['active']} states are issuing multistate licenses and no multistate fee schedule has been published. The Commission reports its data system is estimated for completion in Spring 2027. This guide turns the official timeline into a practical checklist and lists five verified state licensing routes you can use now.</p>
    <div class="hero-meta">
      <span class="meta-pill"><b>{ctr['implementing']}</b> enacted, not yet issuing</span>
      <span class="meta-pill"><b>{ctr['active']}</b> issuing multistate licenses</span>
      <span class="meta-pill"><b>{ctr['pending_legislation']}</b> pending ({esc(pending_codes)})</span>
      <span class="meta-pill"><b>Spring 2027</b> estimated data-system completion</span>
    </div>
  </div>
</section>"""
    content = f"""
<section class="section section-tight" id="direct-answer">
  <div class="wrap">
    <div class="panel content-block">
      <h2>Direct answer</h2>
      <p>Enacted does not mean issuable. Across the 51-jurisdiction matrix, <strong>{ctr['implementing']} states</strong> have enacted the Social Work Licensure Compact (status: implementing), <strong>{ctr['active']} states</strong> are actively issuing multistate licenses, <strong>{ctr['pending_legislation']} jurisdictions</strong> have legislation pending ({esc(pending_codes)}) and <strong>{ctr['not_member']} states</strong> are not members. {esc(comp['official_member_basis'])}</p>
      <p style="margin-bottom:0;">{esc(fees['note'])} The Commission announced a data-system partnership with Inspiring Apps and estimates completion in Spring 2027. Until the Commission confirms multistate licenses are available, use the official single-state or endorsement route for the state where you plan to practice.</p>
    </div>
    <div class="evidence-metrics" style="margin-top:16px;">
      <div class="evidence-metric"><b>{ctr['implementing']}</b><span>Enacted — not yet issuing</span></div>
      <div class="evidence-metric"><b>{ctr['active']}</b><span>Active / issuing multistate licenses</span></div>
      <div class="evidence-metric"><b>{ctr['pending_legislation']}</b><span>Pending jurisdictions ({esc(pending_codes)})</span></div>
      <div class="evidence-metric"><b>{ctr['not_member']}</b><span>Not-member states</span></div>
    </div>
  </div>
</section>

<section class="section section-rule" id="timeline">
  <div class="wrap">
    <div class="section-head">
      <div>
        <span class="eyebrow">{esc(milestone_month_label)} legislative milestones</span>
        <h2>35 enacted states and the Spring 2027 data system</h2>
        <p>Both excerpts come from the same official Commission announcement, checked {fmt_date_short(ch008['checked_at'])}.</p>
      </div>
    </div>
    <div class="panel content-block">
      <h3>{esc(ch008['title'])}</h3>
      {quote_block(ch008['verbatim_quote'], ch008['source_url'], ch008['checked_at'], 'Official Social Work Compact news excerpt', small=True)}
      <h3 style="margin-top:18px;">{esc(ch009['title'])}</h3>
      {quote_block(ch009['verbatim_quote'], ch009['source_url'], ch009['checked_at'], 'Official Social Work Compact news excerpt', small=True)}
      <h3 style="margin-top:18px;">Multistate fee status</h3>
      {quote_block(fees['verbatim_quote'], fees['source_url'], fees['checked_at'], 'Official Commission fee statement', small=True)}
      <p class="small muted" style="margin:12px 0 0;">Official announcement: <a href="{esc(ch008['source_url'])}" target="_blank" rel="noopener">{esc(source_domain(ch008['source_url']))} &nearr;</a>. Checked {fmt_date_short(comp['checked_at'])}. {correction_hint()}</p>
    </div>
  </div>
</section>

<section class="section section-rule" id="requirements">
  <div class="wrap">
    <div class="section-head">
      <div>
        <span class="eyebrow">Core requirements</span>
        <h2>Five published eligibility requirements</h2>
        <p>The Commission publishes these five core items; no multistate license fee table has been published yet.</p>
      </div>
    </div>
    <div class="panel content-block">
      <ol class="requirements">{req_items}</ol>
      <p class="small muted" style="margin:12px 0 0;">Official requirements: <a href="{esc(comp['official_home_url'])}" target="_blank" rel="noopener">{esc(source_domain(comp['official_home_url']))} &nearr;</a>. {esc(comp['summary_quote']['verbatim_quote'])} Checked {fmt_date_short(comp['summary_quote']['checked_at'])}. {correction_hint()}</p>
    </div>
  </div>
</section>

<section class="section section-rule" id="before-2027">
  <div class="wrap">
    <div class="section-head">
      <div>
        <span class="eyebrow">Executable action checklist</span>
        <h2>What to do before Spring 2027</h2>
        <p>Five practical checks while the Commission data system is under development. Each row lists the proof to keep and what to verify before paying.</p>
      </div>
    </div>
    <div class="table-panel">
      <div class="table-wrap-head">
        <div><h3 style="font-family:var(--font-sans);font-size:14px;margin:0;">Before Spring 2027 checklist</h3><p>Task | Owner | Prerequisite | Proof of Completion | Verify Before Paying</p></div>
        <span class="table-count"><b>5</b> rows</span>
      </div>
      <div class="table-scroll">
        <table class="data-table checklist-table">
          <thead><tr><th>Task</th><th>Owner</th><th>Prerequisite</th><th>Proof of Completion</th><th>Verify Before Paying</th></tr></thead>
          <tbody>{rows_html}</tbody>
        </table>
      </div>
      <p class="table-footnote"><strong>Fee note:</strong> {esc(fees['note'])} State board fees are paid directly to the official board or its vendor, not to Compact Index. {correction_hint()}</p>
    </div>
  </div>
</section>

<section class="section section-rule" id="state-routes">
  <div class="wrap">
    <div class="section-head">
      <div>
        <span class="eyebrow">Verified state routes</span>
        <h2>Five documented single-state and endorsement routes</h2>
        <p>Documented fees, route types and official links for five states with verified social-work records. Fees are state board fees, not multistate compact fees.</p>
      </div>
    </div>
    <div class="table-panel">
      <div class="table-wrap-head">
        <div><h3 style="font-family:var(--font-sans);font-size:14px;margin:0;">Verified social-work state routes</h3><p>State | Route type | Documented fee | Official entry | Verified</p></div>
        <span class="table-count"><b>{len(sw_endorsements)}</b> rows</span>
      </div>
      <div class="table-scroll">
        <table class="data-table">
          <thead><tr><th>State</th><th>Route type</th><th>Documented fee</th><th>Official entry</th><th>Verified</th></tr></thead>
          <tbody>{route_rows_html}</tbody>
        </table>
      </div>
      <p class="table-footnote"><strong>Next step:</strong> compare any state pair in the free <a href="/tools/checker/?compact=social-work">Social Work Compact checker</a>, then confirm the exact fee list and forms with the target state board before paying. {correction_hint()}</p>
    </div>
  </div>
</section>

<section class="section section-rule" id="official-sources">
  <div class="wrap">
    <div class="section-head">
      <div>
        <span class="eyebrow">Official sources</span>
        <h2>What the Social Work Compact Commission publishes</h2>
        <p>Exact excerpts and official links behind the counts, timeline and requirements above.</p>
      </div>
    </div>
    <div class="panel content-block">
      <h3>Official definition</h3>
      {quote_block(comp['summary_quote']['verbatim_quote'], comp['summary_quote']['source_url'], comp['summary_quote']['checked_at'], 'Official Social Work Compact excerpt', small=True)}
      <h3 style="margin-top:18px;">{esc(milestone_month_label)} enactment milestone</h3>
      {quote_block(ch008['verbatim_quote'], ch008['source_url'], ch008['checked_at'], 'Official Social Work Compact news excerpt', small=True)}
      <h3 style="margin-top:18px;">Data system timeline</h3>
      {quote_block(ch009['verbatim_quote'], ch009['source_url'], ch009['checked_at'], 'Official Social Work Compact news excerpt', small=True)}
      <p class="small muted" style="margin:12px 0 0;">Official pages: <a href="{esc(comp['official_home_url'])}" target="_blank" rel="noopener">{esc(comp['official_commission_name'])} &nearr;</a> &middot; <a href="{esc(comp['official_map_url'])}" target="_blank" rel="noopener">Official compact map &nearr;</a> &middot; <a href="{esc(ch008['source_url'])}" target="_blank" rel="noopener">Commission announcement &nearr;</a>. Checked {fmt_date_short(comp['checked_at'])} ({esc(comp['checked_at'])}). {correction_hint()}</p>
    </div>
  </div>
</section>

<section class="section section-rule" id="scope">
  <div class="wrap">
    <div class="panel content-block scope-panel">
      <span class="eyebrow">Scope and limits</span>
      <h2>What this guide does not cover</h2>
      <div class="scope-grid">
        <div>
          <h3>This guide is for</h3>
          <ul>
            <li>Social workers comparing enacted compact status with actual multistate license availability before Spring 2027.</li>
            <li>Readers who need the official five core requirements, the Commission data-system timeline and verified state routes.</li>
            <li>Practitioners preparing documents and fee checks for a current single-state or endorsement application.</li>
          </ul>
        </div>
        <div>
          <h3>This guide does not</h3>
          <ul>
            <li>Claim that any state is already issuing Social Work Compact multistate licenses; {ctr['active']} states are active at last check.</li>
            <li>Publish or estimate a multistate license fee schedule; none has been published by the Commission.</li>
            <li>Submit applications, assess individual eligibility, or promise approval, approval rates or processing times.</li>
            <li>Replace official Commission or state board instructions; state board fees are paid directly to the official board or its vendor.</li>
          </ul>
        </div>
      </div>
    </div>
  </div>
</section>

<section class="section section-rule" id="related-guides">
  <div class="wrap">
    <div class="panel content-block">
      <span class="eyebrow">Related guides</span>
      <h2>Other official-source next-step guides</h2>
      <ul>
        <li><a href="/guides/">All six Compact Index guides</a> &mdash; browse every free official-source guide by profession and state.</li>
        <li><a href="/guides/california-rn-endorsement/">California RN license by endorsement checklist</a> &mdash; official BRN steps, fees and fingerprint options.</li>
        <li><a href="/guides/new-york-rn-endorsement/">New York RN license by endorsement: Form 1 guide</a> &mdash; NYSED fees, verification and coursework requirements.</li>
        <li><a href="/guides/illinois-rn-license-endorsement/">Illinois RN license by endorsement guide</a> &mdash; IDFPR application fee, temporary permit and Live Scan TCN steps.</li>
        <li><a href="/guides/massachusetts-rn-license-endorsement/">Massachusetts RN license by reciprocity and endorsement</a> &mdash; Board of Registration in Nursing application and background-check steps.</li>
        <li><a href="/guides/texas-lpc-license-requirements/">Texas LPC license requirements</a> &mdash; BHEC independent application steps where Texas does not offer endorsement for LPCs.</li>
      </ul>
    </div>
  </div>
</section>

<section class="section section-rule">
  <div class="wrap">
    <div class="cta-band">
      <div>
        <h2>Want the same route checks as an offline, printable workbook?</h2>
        <p>The free checklist and five-state route table above stay on this page. The $39 one-time State-to-State Licensure Playbook packages an offline printable HTML manual, fill-in state application worksheets for 25 verified state licensing routes, the six-compact by 51-jurisdiction status matrix, conditional fee breakdowns and a pre-application verification checklist. The public facts on this page stay free.</p>
      </div>
      <div class="cta-actions">
        {cta_link("playbook", "Get the Playbook — $39", "See pricing", "btn btn-light")}
        <a class="btn btn-ghost" style="color:#fff;border-color:rgba(255,255,255,0.35);" href="/compacts/social-work/">Social Work Compact status</a>
        {purchase_disclaimer_html(dark=True, link_terms=False)}
      </div>
    </div>
  </div>
</section>
"""
    body = hero_html + toc_shell(guide_toc, content)
    nodes = [
        webpage_node(url_path, title, desc),
        breadcrumb_node(url_path, [("Home", "/"), ("Guides", "/guides/"), ("Social Work Compact 2027 timeline", url_path)]),
    ]
    return render_shell(url_path, title, desc, body, current="guides", jsonld_nodes=nodes)


def _guide_hub_card(href: str, eyebrow: str, title: str, profession: str, scope: str,
                    fee_label: str, fee: str, verified: str, use: str) -> str:
    return f"""
      <article class="guide-card">
        <span class="eyebrow">{esc(eyebrow)}</span>
        <h2><a href="{href}">{esc(title)}</a></h2>
        <p><b>Profession:</b> {esc(profession)}<br><b>State / scope:</b> {esc(scope)}<br><b>{esc(fee_label)}:</b> {esc(fee)} <span class="small muted">(verified {fmt_date_short(verified)})</span></p>
        <p>{esc(use)}</p>
        <p class="guide-link"><a href="{href}">Open guide &rarr;</a></p>
      </article>"""


def page_guides_index() -> str:
    """Guide hub: all six free official-source guides in one overview page."""
    url_path = "/guides/"
    title = "Licensure Compact & State Endorsement Guides | Compact Index"
    desc = (
        "Six free official-source guides: California, New York, Illinois and Massachusetts RN "
        "endorsement, Texas LPC license requirements and the Social Work Compact 2027 timeline."
    )
    ca = ENDORSEMENT_BY[("nlc", "CA")]
    ny = ENDORSEMENT_BY[("nlc", "NY")]
    tx = ENDORSEMENT_BY[("counseling", "TX")]
    il = ENDORSEMENT_BY[("nlc", "IL")]
    ma = ENDORSEMENT_BY[("nlc", "MA")]
    sw = COMPACT_BY_SLUG["social-work"]
    guide_specs = [
        dict(
            state="CA",
            href="/guides/california-rn-endorsement/", eyebrow="Nursing · California",
            title="California RN License by Endorsement Checklist", profession="Registered Nurse (RN)",
            scope="California — NLC non-member state; BRN endorsement required",
            fee_label="Official BRN application fee", fee=fmt_fee(ca.get("application_fee_usd")),
            verified=_endorsement_checked(ca) or DATA_AS_OF,
            use="For U.S.-trained RNs licensed in another state who need the BRN application, the $350 fee and Live Scan or $49 fingerprint card steps.",
        ),
        dict(
            state="NY",
            href="/guides/new-york-rn-endorsement/", eyebrow="Nursing · New York",
            title="New York RN License by Endorsement: Form 1 Guide", profession="Registered Nurse (RN)",
            scope="New York — NLC non-member state; NYSED Form 1",
            fee_label="Official Form 1 application fee", fee=fmt_fee(ny.get("application_fee_usd")),
            verified=_endorsement_checked(ny) or DATA_AS_OF,
            use="For out-of-state RNs applying to NYSED with Form 1, the optional Limited Permit and verification and coursework requirements.",
        ),
        dict(
            state=None,
            href="/guides/social-work-compact-2027-timeline/", eyebrow="Social Work · Compact timeline",
            title="Social Work Compact 2027 Timeline & State Routes", profession="Licensed Social Worker",
            scope="Social Work Compact — 35 states enacted, 0 states issuing multistate licenses",
            fee_label="Published multistate license fee", fee="Not published",
            verified=sw.get("checked_at") or DATA_AS_OF,
            use="For social workers comparing enacted status with actual availability, the Spring 2027 data-system estimate and five verified state licensing routes.",
        ),
        dict(
            state="TX",
            href="/guides/texas-lpc-license-requirements/", eyebrow="Counseling · Texas",
            title="Texas LPC License Requirements", profession="Licensed Professional Counselor (LPC)",
            scope="Texas — Counseling Compact non-member state; no endorsement route",
            fee_label="Published BHEC application fee", fee=fmt_fee(tx.get("application_fee_usd")),
            verified=_endorsement_checked(tx) or DATA_AS_OF,
            use="For counselors licensed in another jurisdiction: Texas does not offer licensure by endorsement for LPCs; follow the BHEC independent application requirements.",
        ),
        dict(
            state="IL",
            href="/guides/illinois-rn-license-endorsement/", eyebrow="Nursing · Illinois",
            title="Illinois RN License by Endorsement Guide", profession="Registered Nurse (RN)",
            scope="Illinois — NLC non-member state; IDFPR Board of Nursing",
            fee_label="Official endorsement application fee", fee=fmt_fee(il.get("application_fee_usd")),
            verified=_endorsement_checked(il) or DATA_AS_OF,
            use="For out-of-state RNs applying to IDFPR: the $50 endorsement fee, optional $25 temporary permit and 16-character Live Scan TCN fingerprint steps.",
        ),
        dict(
            state="MA",
            href="/guides/massachusetts-rn-license-endorsement/", eyebrow="Nursing · Massachusetts",
            title="Massachusetts RN License by Reciprocity & Endorsement", profession="Registered Nurse (RN)",
            scope="Massachusetts — NLC enacted, not yet issuing; Board of Registration in Nursing",
            fee_label="Official application fee per application", fee=fmt_fee(ma.get("application_fee_usd")),
            verified=_endorsement_checked(ma) or DATA_AS_OF,
            use="For out-of-state RNs applying to the Massachusetts Board of Registration in Nursing: the $275 application fee, $30 per-license verification fee and background-check checklist.",
        ),
    ]
    cards = [
        _guide_hub_card(
            s["href"], s["eyebrow"], s["title"], s["profession"], s["scope"],
            s["fee_label"], s["fee"], s["verified"], s["use"],
        )
        for s in guide_specs
    ]
    states_covered_in_depth = len({s["state"] for s in guide_specs if s.get("state")})
    collection_node = {
        "@type": "CollectionPage",
        "@id": SITE_URL + url_path + "#collection",
        "url": SITE_URL + url_path,
        "name": title,
        "description": desc,
        "inLanguage": "en-US",
        "isPartOf": {"@id": SITE_URL + "/#website"},
        "publisher": {"@id": SITE_URL + "/#organization"},
        "hasPart": [
            {"@type": "WebPage", "name": "California RN License by Endorsement Checklist", "url": SITE_URL + "/guides/california-rn-endorsement/"},
            {"@type": "WebPage", "name": "New York RN License by Endorsement: Form 1 Guide", "url": SITE_URL + "/guides/new-york-rn-endorsement/"},
            {"@type": "WebPage", "name": "Social Work Compact 2027 Timeline & State Routes", "url": SITE_URL + "/guides/social-work-compact-2027-timeline/"},
            {"@type": "WebPage", "name": "Texas LPC License Requirements", "url": SITE_URL + "/guides/texas-lpc-license-requirements/"},
            {"@type": "WebPage", "name": "Illinois RN License by Endorsement Guide", "url": SITE_URL + "/guides/illinois-rn-license-endorsement/"},
            {"@type": "WebPage", "name": "Massachusetts RN License by Reciprocity & Endorsement", "url": SITE_URL + "/guides/massachusetts-rn-license-endorsement/"},
        ],
    }
    body = f"""
<section class="page-hero">
  <div class="wrap">
    {breadcrumbs([('Home', '/'), ('Guides', None)])}
    <span class="eyebrow">Free guides &middot; official sources &middot; checked {fmt_date_long()}</span>
    <h1>Licensure Compact &amp; State Endorsement Guides</h1>
    <p class="lead">Six free, official-source guides for nurses, professional counselors and social workers moving a license between states. Each guide lists the official application route, the published fee or &ldquo;Not published&rdquo;, the records to keep and the exact official excerpt behind the facts.</p>
    <div class="hero-meta">
      <span class="meta-pill"><b>{len(guide_specs)}</b> free guides</span>
      <span class="meta-pill"><b>{states_covered_in_depth}</b> states covered in depth</span>
      <span class="meta-pill"><b>1</b> compact timeline</span>
      <span class="meta-pill">Checked <b>{fmt_date_long()}</b></span>
    </div>
  </div>
</section>

<section class="section section-tight">
  <div class="wrap">
    <div class="section-head">
      <div>
        <span class="eyebrow">All guides</span>
        <h2>Choose the guide for your profession and state</h2>
        <p>Every card shows the profession, state or scope, the official verified fee or &ldquo;Not published&rdquo;, and who the guide is for.</p>
      </div>
    </div>
    <div class="cards-3">{''.join(cards)}</div>
  </div>
</section>

<section class="section section-rule">
  <div class="wrap">
    <div class="panel content-block">
      <span class="eyebrow">Before you pay</span>
      <h2>Check the pathway, then confirm the official page</h2>
      <p>Use the free checker to see whether a compact pathway exists for a state pair, then open the guide for the state where you plan to practice. State board fees are paid to the official board or its vendor, not to Compact Index. This hub does not assess eligibility or estimate processing times.</p>
      <div class="btn-row">
        <a class="btn btn-teal" href="/tools/checker/">Open the free checker &rarr;</a>
        <a class="btn btn-ghost" href="/pricing/">Pricing &amp; Playbook</a>
      </div>
      <p class="small muted" style="margin:12px 0 0;">{correction_hint()}</p>
    </div>
  </div>
</section>
"""
    guides_node = webpage_node(url_path, title, desc, page_type="CollectionPage")
    guides_node["hasPart"] = collection_node["hasPart"]
    nodes = [
        guides_node,
        breadcrumb_node(url_path, [("Home", "/"), ("Guides", url_path)]),
    ]
    return render_shell(url_path, title, desc, body, current="guides", jsonld_nodes=nodes)


def page_guide_texas_lpc_license_requirements() -> str:
    """Free Texas LPC guide: independent BHEC application, no endorsement route."""
    url_path = "/guides/texas-lpc-license-requirements/"
    e = ENDORSEMENT_BY[("counseling", "TX")]
    rec = RECORD_BY[("counseling", "TX")]
    ev = e["evidence"]
    rec_ev = rec["evidence"]
    fee_display = fmt_fee(e.get("application_fee_usd"))
    title = "Texas LPC License Requirements: No Endorsement Route | Compact Index"
    desc = (
        "Free Texas LPC license guide: Texas does not offer licensure by endorsement for LPCs. "
        "BHEC independent application steps, Not published fee, fingerprint, NPDB self-query and official excerpts."
    )
    checklist_rows = [
        (
            "Confirm Texas does not offer licensure by endorsement for LPCs",
            "You",
            "Active LPC license in another state, district or U.S. territory",
            "Checker result for the counseling compact pair and the official BHEC Licensed in Another Jurisdiction page",
            "Official BHEC statement that Texas does not offer reciprocity, licensure-by-endorsement, or temporary licensure",
        ),
        (
            "Review the BHEC Licensed in Another Jurisdiction requirements and submit the online application",
            "You",
            "Completed BHEC online application for an LPC licensed in another jurisdiction",
            "BHEC online application confirmation",
            "Current BHEC application instructions and any fee shown on the official page before paying",
        ),
        (
            "Arrange official transcripts and the NPDB self-query report",
            "You with your school and NPDB",
            "BHEC application submitted",
            "Official transcripts sent directly to the board and the NPDB self-query report",
            "BHEC instructions for transcripts, education review and the NPDB self-query report",
        ),
        (
            "Complete fingerprinting after BHEC emails the instructions",
            "You",
            "Online application submitted to BHEC",
            "Fingerprint completion record from a nationwide location",
            "Fee paid directly to the fingerprinting facility; confirm the current amount with the facility",
        ),
        (
            "Confirm the Texas LPC license before providing counseling services",
            "You",
            "All BHEC application items submitted and processed",
            "Texas LPC license issued by BHEC",
            "Official BHEC license record before starting work",
        ),
    ]
    rows_html = "".join(
        "<tr>" + "".join(f"<td>{esc(cell)}</td>" for cell in row) + "</tr>"
        for row in checklist_rows
    )
    qas = [
        (
            "Does Texas offer LPC licensure by endorsement or reciprocity?",
            "No. Texas does not offer licensure by endorsement for LPCs, and it does not offer reciprocity or temporary licensure. The official Texas State Board of Examiners of Professional Counselors (BHEC) page states: &ldquo;Texas does not offer reciprocity, licensure-by-endorsement, or temporary licensure.&rdquo; A counselor licensed in another jurisdiction must use the BHEC independent application process for applicants licensed in another jurisdiction.",
        ),
        (
            "How much does the Texas LPC application cost?",
            f"The official BHEC Licensed in Another Jurisdiction page does not publish a single application fee ({fee_display}). After the online application is submitted, fingerprinting instructions are sent by email and the fingerprint fee is paid directly to the fingerprinting facility. Confirm current fees with BHEC before applying; board fees are paid to BHEC or its vendor, not to Compact Index.",
        ),
        (
            "What does BHEC require from an LPC licensed in another jurisdiction?",
            esc(e["summary"]) + " " + esc(e["fingerprint_or_background_note"]) + " This guide does not estimate or guarantee a processing time; confirm the current BHEC checklist before paying.",
        ),
    ]
    qa_html = "".join(
        f'<div class="faq-item"><h3>{esc(q)}</h3><p>{a}</p></div>' for q, a in qas
    )
    guide_toc = [
        ("direct-answer", "Direct answer"),
        ("questions", "Common questions"),
        ("checklist", "5-step checklist"),
        ("official-sources", "Official BHEC sources"),
        ("scope", "Scope limits"),
        ("related-guides", "Related guides"),
    ]
    hero_html = f"""
<section class="page-hero">
  <div class="wrap">
    {breadcrumbs([('Home', '/'), ('Guides', '/guides/'), ('Texas LPC license requirements', None)])}
    <span class="eyebrow">Free guide &middot; official sources &middot; checked {fmt_date_short(ev['checked_at'])}</span>
    <h1>Texas LPC License Requirements</h1>
    <p class="lead">Texas does not offer licensure by endorsement for LPCs. This free guide explains the independent application route for professional counselors licensed in another jurisdiction who apply to the Texas State Board of Examiners of Professional Counselors (BHEC). It covers the official requirements, the &ldquo;{esc(fee_display)}&rdquo; application fee status, fingerprint instructions, the NPDB self-query report and official transcripts. It does not cover first-time license applicants, students or counselors seeking a temporary license, because Texas does not offer temporary licensure.</p>
    <div class="hero-meta">
      <span class="meta-pill"><b>No endorsement</b> Texas does not offer LPC licensure by endorsement</span>
      <span class="meta-pill"><b>{esc(fee_display)}</b> published BHEC application fee</span>
      <span class="meta-pill"><b>BHEC</b> independent application route</span>
      <span class="meta-pill"><b>Not a member</b> Texas Counseling Compact status</span>
    </div>
  </div>
</section>"""
    content = f"""
<section class="section section-tight" id="direct-answer">
  <div class="wrap">
    <div class="panel content-block">
      <h2>Direct answer</h2>
      <p><strong>Texas does not offer licensure by endorsement for LPCs.</strong> The official BHEC page states that Texas does not offer reciprocity, licensure-by-endorsement, or temporary licensure. Texas is also not a member of the Counseling Compact, so a compact privilege cannot be used to practice there. A counselor licensed in another state, district or U.S. territory must apply to BHEC through the independent application process for applicants licensed in another jurisdiction.</p>
      <p style="margin-bottom:0;">The official page does not publish a single application fee ({esc(fee_display)}). After the online application is submitted, BHEC emails fingerprinting instructions and the fingerprint fee is paid directly to the fingerprinting facility. Applicants also submit an NPDB self-query report and official transcripts sent directly to the board.</p>
    </div>
    <div class="evidence-metrics" style="margin-top:16px;">
      <div class="evidence-metric"><b>No endorsement</b><span>Texas does not offer licensure by endorsement for LPCs</span></div>
      <div class="evidence-metric"><b>{esc(fee_display)}</b><span>Published BHEC application fee</span></div>
      <div class="evidence-metric"><b>Not a member</b><span>Texas Counseling Compact status</span></div>
      <div class="evidence-metric"><b>{fmt_date_short(ev['checked_at'])}</b><span>Official BHEC source checked</span></div>
    </div>
  </div>
</section>

<section class="section section-rule" id="questions">
  <div class="wrap">
    <div class="section-head">
      <div>
        <span class="eyebrow">Common questions</span>
        <h2>Texas LPC licensure: route, cost and requirements</h2>
        <p>Direct answers from the official BHEC and Counseling Compact pages cited below. No processing time is estimated or guaranteed.</p>
      </div>
    </div>
    <div class="faq-list" style="max-width:860px;">{qa_html}</div>
  </div>
</section>

<section class="section section-rule" id="checklist">
  <div class="wrap">
    <div class="section-head">
      <div>
        <span class="eyebrow">Executable action checklist</span>
        <h2>Five steps for an out-of-state LPC applying to BHEC</h2>
        <p>Each row lists the task, who owns it, the prerequisite, the proof to keep, and what to verify before paying.</p>
      </div>
    </div>
    <div class="table-panel">
      <div class="table-wrap-head">
        <div><h3 style="font-family:var(--font-sans);font-size:14px;margin:0;">Texas LPC independent application checklist</h3><p>Task | Owner | Prerequisite | Proof of Completion | Verify Before Paying</p></div>
        <span class="table-count"><b>5</b> rows</span>
      </div>
      <div class="table-scroll">
        <table class="data-table checklist-table">
          <thead><tr><th>Task</th><th>Owner</th><th>Prerequisite</th><th>Proof of Completion</th><th>Verify Before Paying</th></tr></thead>
          <tbody>{rows_html}</tbody>
        </table>
      </div>
      <p class="table-footnote"><strong>Fee note:</strong> the official BHEC Licensed in Another Jurisdiction page does not publish a single application fee ({esc(fee_display)}). Fingerprint instructions are emailed after the online application is submitted and the fingerprint fee is paid directly to the fingerprinting facility. Confirm current fees with BHEC before applying. Board fees are paid to BHEC or its vendor, not to Compact Index. {correction_hint()}</p>
    </div>
  </div>
</section>

<section class="section section-rule" id="official-sources">
  <div class="wrap">
    <div class="section-head">
      <div>
        <span class="eyebrow">Official sources</span>
        <h2>What BHEC and the Counseling Compact publish</h2>
        <p>Exact excerpts below are copied from the official pages archived when this record was checked on {fmt_date_short(ev['checked_at'])} ({esc(ev['checked_at'])}).</p>
      </div>
    </div>
    <div class="panel content-block">
      <h3>No endorsement, reciprocity or temporary licensure in Texas</h3>
      {quote_block(ev['verbatim_quote'], ev['source_url'], ev['checked_at'], 'Official Texas BHEC excerpt', small=True)}
      <h3 style="margin-top:18px;">Texas Counseling Compact status</h3>
      {quote_block(rec_ev['verbatim_quote'], rec_ev['source_url'], rec_ev['checked_at'], 'Official Counseling Compact map excerpt', small=True)}
      <p class="small muted" style="margin:12px 0 0;">Official pages: <a href="{esc(e['endorsement_url'])}" target="_blank" rel="noopener">BHEC Licensed in Another Jurisdiction &nearr;</a> &middot; <a href="{esc(e['board_url'])}" target="_blank" rel="noopener">Texas State Board of Examiners of Professional Counselors &nearr;</a> &middot; <a href="{esc(rec_ev['source_url'])}" target="_blank" rel="noopener">Official Counseling Compact map &nearr;</a>. Checked {fmt_date(ev['checked_at'])}. {esc(e['fingerprint_or_background_note'])} {correction_hint()}</p>
    </div>
  </div>
</section>

<section class="section section-rule" id="scope">
  <div class="wrap">
    <div class="panel content-block scope-panel">
      <span class="eyebrow">Scope and limits</span>
      <h2>What this guide does not cover</h2>
      <div class="scope-grid">
        <div>
          <h3>This guide is for</h3>
          <ul>
            <li>Professional counselors who already hold an active LPC license in another U.S. state, district or territory and want to apply to BHEC.</li>
            <li>Readers who need the official Texas position that licensure by endorsement is not offered, plus the independent application steps and records to keep.</li>
            <li>Practitioners checking whether a compact privilege or endorsement route exists for Texas LPCs (it does not).</li>
          </ul>
        </div>
        <div>
          <h3>This guide does not</h3>
          <ul>
            <li>Cover first-time applicants, students or anyone seeking a temporary Texas license; Texas does not offer temporary licensure.</li>
            <li>Submit applications, assess individual eligibility, or promise approval, approval rates or processing times.</li>
            <li>Collect identity documents, license records, transcripts or personal application files.</li>
            <li>Replace official BHEC instructions or fee information; board fees are paid directly to BHEC or its vendor.</li>
          </ul>
        </div>
      </div>
    </div>
  </div>
</section>

<section class="section section-rule" id="related-guides">
  <div class="wrap">
    <div class="panel content-block">
      <span class="eyebrow">Related guides</span>
      <h2>Other official-source next-step guides</h2>
      <ul>
        <li><a href="/guides/">All Compact Index guides</a> &mdash; hub for all six free official-source guides.</li>
        <li><a href="/guides/california-rn-endorsement/">California RN license by endorsement checklist</a> &mdash; California BRN application, $350 fee and Live Scan or $49 fingerprint card options.</li>
        <li><a href="/guides/new-york-rn-endorsement/">New York RN license by endorsement: Form 1 guide</a> &mdash; NYSED Form 1 fee, verification and coursework requirements.</li>
        <li><a href="/guides/illinois-rn-license-endorsement/">Illinois RN license by endorsement guide</a> &mdash; IDFPR $50 fee, optional temporary permit and Live Scan TCN steps.</li>
        <li><a href="/guides/massachusetts-rn-license-endorsement/">Massachusetts RN license by reciprocity and endorsement</a> &mdash; Board of Registration in Nursing fees and verification.</li>
        <li><a href="/guides/social-work-compact-2027-timeline/">Social Work Compact 2027 timeline and state routes</a> &mdash; what to do while the data system is still being built.</li>
      </ul>
    </div>
  </div>
</section>

<section class="section section-rule">
  <div class="wrap">
    <div class="cta-band">
      <div>
        <h2>Check the Texas pathway and confirm the BHEC page</h2>
        <p>Texas does not offer licensure by endorsement for LPCs, so the BHEC independent application route controls. Use the free checker for the counseling compact status of a state pair and open the Texas Counseling Compact record for the official excerpt. The optional $39 State-to-State Licensure Playbook packages general state licensing worksheets; it does not include a Texas LPC endorsement route, because Texas does not offer licensure by endorsement for LPCs. Board fees are separate. See <a href="/pricing/" style="color:#fff;">pricing and refund terms</a>.</p>
      </div>
      <div class="cta-actions">
        <a class="btn btn-light" href="/tools/checker/?compact=counseling">Check the counseling compact &rarr;</a>
        <a class="btn btn-ghost" style="color:#fff;border-color:rgba(255,255,255,0.35);" href="/compacts/counseling/texas/">Texas Counseling Compact record</a>
        {cta_link("playbook", "Get the Playbook — $39", "See pricing", "btn btn-ghost")}
        {purchase_disclaimer_html(dark=True, link_terms=False)}
      </div>
    </div>
  </div>
</section>
"""
    body = hero_html + toc_shell(guide_toc, content)
    nodes = [
        webpage_node(url_path, title, desc),
        breadcrumb_node(url_path, [("Home", "/"), ("Guides", "/guides/"), ("Texas LPC license requirements", url_path)]),
    ]
    return render_shell(url_path, title, desc, body, current="guides", jsonld_nodes=nodes)


def page_guide_illinois_rn_license_endorsement() -> str:
    """Free Illinois RN endorsement guide: IDFPR $50 fee, optional $25 permit, Live Scan TCN."""
    url_path = "/guides/illinois-rn-license-endorsement/"
    e = ENDORSEMENT_BY[("nlc", "IL")]
    rec = RECORD_BY[("nlc", "IL")]
    ev = e["evidence"]
    rec_ev = rec["evidence"]
    fee_display = fmt_fee(e.get("application_fee_usd"))
    permit_match = re.search(r"additional \$(\d+)", e.get("fee_note", ""), re.I)
    permit_display = f"${int(permit_match.group(1)):,}" if permit_match else "Not published"
    if permit_match and isinstance(e.get("application_fee_usd"), (int, float)):
        total_display = f"${int(e['application_fee_usd']) + int(permit_match.group(1)):,}"
    else:
        total_display = "Not published"
    title = "Illinois RN License by Endorsement: IDFPR Guide & Fees | Compact Index"
    desc = (
        "Free Illinois RN endorsement guide: Illinois Board of Nursing (IDFPR) $50 application fee, "
        "$25 optional temporary permit, Live Scan TCN fingerprint steps and official excerpts."
    )
    checklist_rows = [
        (
            "Confirm Illinois is not an NLC member state and choose the IDFPR endorsement route",
            "You",
            "Active RN license in another state, district or U.S. territory",
            "Checker result showing Illinois is not an NLC state, plus the IDFPR Board of Nursing instructions",
            "Current Illinois NLC status on the official map and the IDFPR Registered Nurse user guide",
        ),
        (
            "Submit the online endorsement application to the Illinois Board of Nursing (IDFPR) with the application fee",
            "You",
            "Completed IDFPR online application for licensure by endorsement",
            "IDFPR online application confirmation and payment record",
            f"Current endorsement fee on the official IDFPR user guide ({fee_display} at last check)",
        ),
        (
            "Request a temporary nursing permit only if you need one",
            "You",
            "Endorsement application submitted to IDFPR",
            "Temporary permit request confirmation, if requested",
            f"Optional temporary permit fee ({permit_display} at last check; {total_display} total when requested with the endorsement application)",
        ),
        (
            "Arrange license verification, nursing education documentation and the fingerprint TCN",
            "You with your prior board and school",
            "IDFPR endorsement application in progress",
            "Verification and education records submitted as directed, plus the 16-character Transaction Control Number (TCN) from an Illinois licensed Live Scan vendor or the out-of-state fingerprint process",
            "IDFPR instructions for license verification, education documentation and fingerprint options before paying",
        ),
        (
            "Confirm the Illinois RN license before practicing",
            "You",
            "All IDFPR application items submitted and processed",
            "Illinois RN license issued by IDFPR",
            "Official IDFPR license record before starting work",
        ),
    ]
    rows_html = "".join(
        "<tr>" + "".join(f"<td>{esc(cell)}</td>" for cell in row) + "</tr>"
        for row in checklist_rows
    )
    qas = [
        (
            "Can I use an NLC multistate license to practice nursing in Illinois?",
            "No. Illinois is " + STATUS_SHORT[rec["status"]] + " under the Nurse Licensure Compact. " + esc(rec["note"]) + " An out-of-state RN must apply to the Illinois Board of Nursing through IDFPR for licensure by endorsement. The official NLC map excerpt checked on " + fmt_date_short(rec_ev["checked_at"]) + " states: " + esc(rec_ev["verbatim_quote"]),
        ),
        (
            "How much does Illinois RN licensure by endorsement cost?",
            f"The official IDFPR Registered Nurse user guide lists a {fee_display} endorsement application fee. A temporary nursing permit is optional and costs an additional {permit_display}, for a {total_display} total only when requested with the endorsement application. Confirm current amounts on the official IDFPR user guide before paying; board fees are paid to IDFPR, not to Compact Index.",
        ),
        (
            "What fingerprints and documents does Illinois require?",
            esc(e["fingerprint_or_background_note"]) + " " + esc(e["fee_note"]) + " Check the official IDFPR user guide for the current document checklist before paying; this guide does not estimate or guarantee a processing time.",
        ),
    ]
    qa_html = "".join(
        f'<div class="faq-item"><h3>{esc(q)}</h3><p>{a}</p></div>' for q, a in qas
    )
    guide_toc = [
        ("direct-answer", "Direct answer"),
        ("questions", "Common questions"),
        ("checklist", "5-step checklist"),
        ("official-sources", "Official IDFPR sources"),
        ("scope", "Scope limits"),
        ("related-guides", "Related guides"),
    ]
    hero_html = f"""
<section class="page-hero">
  <div class="wrap">
    {breadcrumbs([('Home', '/'), ('Guides', '/guides/'), ('Illinois RN endorsement', None)])}
    <span class="eyebrow">Free checklist &middot; official sources &middot; checked {fmt_date_short(ev['checked_at'])}</span>
    <h1>Illinois RN License by Endorsement Guide</h1>
    <p class="lead">This free guide explains how a registered nurse licensed in another state applies to the Illinois Board of Nursing (IDFPR) for licensure by endorsement. Illinois is not an NLC member state, so an out-of-state multistate license cannot be used to practice there. The guide covers the {esc(fee_display)} endorsement application fee, the optional {esc(permit_display)} temporary permit, the 16-character Live Scan Transaction Control Number (TCN) fingerprint requirement and the official excerpts behind them. It does not cover first-time exam candidates, LPNs or APRNs.</p>
    <div class="hero-meta">
      <span class="meta-pill"><b>{esc(fee_display)}</b> endorsement application fee</span>
      <span class="meta-pill"><b>{esc(permit_display)}</b> optional temporary permit</span>
      <span class="meta-pill"><b>Not a member</b> Illinois NLC status</span>
      <span class="meta-pill"><b>Live Scan TCN</b> 16-character fingerprint control number</span>
    </div>
  </div>
</section>"""
    content = f"""
<section class="section section-tight" id="direct-answer">
  <div class="wrap">
    <div class="panel content-block">
      <h2>Direct answer</h2>
      <p>Illinois is not an NLC member state. A nurse licensed in another state cannot use an NLC multistate license to practice in Illinois and must apply to the Illinois Board of Nursing (IDFPR) for licensure by endorsement. The official IDFPR Registered Nurse user guide lists a {esc(fee_display)} endorsement application fee. A temporary nursing permit is optional and costs an additional {esc(permit_display)}, for a {esc(total_display)} total when requested with the endorsement application.</p>
      <p style="margin-bottom:0;">Applicants must submit fingerprint information with the 16-character Transaction Control Number (TCN) from an Illinois licensed Live Scan fingerprint vendor, or complete the out-of-state fingerprint process described in the Board instructions. The application also requires license verification and nursing education documentation as directed by IDFPR.</p>
    </div>
    <div class="evidence-metrics" style="margin-top:16px;">
      <div class="evidence-metric"><b>{esc(fee_display)}</b><span>Endorsement application fee</span></div>
      <div class="evidence-metric"><b>{esc(permit_display)}</b><span>Optional temporary permit fee</span></div>
      <div class="evidence-metric"><b>Not a member</b><span>Illinois NLC status</span></div>
      <div class="evidence-metric"><b>{fmt_date_short(ev['checked_at'])}</b><span>Official IDFPR source checked</span></div>
    </div>
  </div>
</section>

<section class="section section-rule" id="questions">
  <div class="wrap">
    <div class="section-head">
      <div>
        <span class="eyebrow">Common questions</span>
        <h2>Illinois RN endorsement: status, cost and fingerprint steps</h2>
        <p>Direct answers from the official IDFPR and NLC map pages cited below. No processing time is estimated or guaranteed.</p>
      </div>
    </div>
    <div class="faq-list" style="max-width:860px;">{qa_html}</div>
  </div>
</section>

<section class="section section-rule" id="checklist">
  <div class="wrap">
    <div class="section-head">
      <div>
        <span class="eyebrow">Executable action checklist</span>
        <h2>Five steps from out-of-state RN license to Illinois endorsement</h2>
        <p>Each row lists the task, who owns it, the prerequisite, the proof to keep, and what to verify before paying.</p>
      </div>
    </div>
    <div class="table-panel">
      <div class="table-wrap-head">
        <div><h3 style="font-family:var(--font-sans);font-size:14px;margin:0;">Illinois RN endorsement checklist</h3><p>Task | Owner | Prerequisite | Proof of Completion | Verify Before Paying</p></div>
        <span class="table-count"><b>5</b> rows</span>
      </div>
      <div class="table-scroll">
        <table class="data-table checklist-table">
          <thead><tr><th>Task</th><th>Owner</th><th>Prerequisite</th><th>Proof of Completion</th><th>Verify Before Paying</th></tr></thead>
          <tbody>{rows_html}</tbody>
        </table>
      </div>
      <p class="table-footnote"><strong>Fee note:</strong> the official IDFPR Registered Nurse user guide lists a {esc(fee_display)} endorsement application fee. A temporary nursing permit is an additional {esc(permit_display)}, for a {esc(total_display)} total when requested with the endorsement application. Board fees are paid to IDFPR, not to Compact Index. Verify current amounts on the official IDFPR user guide before paying. {correction_hint()}</p>
    </div>
  </div>
</section>

<section class="section section-rule" id="official-sources">
  <div class="wrap">
    <div class="section-head">
      <div>
        <span class="eyebrow">Official sources</span>
        <h2>What IDFPR and the NLC map publish</h2>
        <p>Exact excerpts below are copied from the official pages archived when this record was checked on {fmt_date_short(ev['checked_at'])} ({esc(ev['checked_at'])}).</p>
      </div>
    </div>
    <div class="panel content-block">
      <h3>IDFPR Registered Nurse user guide</h3>
      {quote_block(ev['verbatim_quote'], ev['source_url'], ev['checked_at'], 'Official IDFPR Registered Nurse user guide excerpt', small=True)}
      <h3 style="margin-top:18px;">Illinois NLC status</h3>
      {quote_block(rec_ev['verbatim_quote'], rec_ev['source_url'], rec_ev['checked_at'], 'Official NLC map excerpt', small=True)}
      <p class="small muted" style="margin:12px 0 0;">Official pages: <a href="{esc(e['endorsement_url'])}" target="_blank" rel="noopener">IDFPR Registered Nurse user guide &nearr;</a> &middot; <a href="{esc(e['board_url'])}" target="_blank" rel="noopener">Illinois Board of Nursing &nearr;</a> &middot; <a href="{esc(rec_ev['source_url'])}" target="_blank" rel="noopener">Official NLC map &nearr;</a>. Checked {fmt_date(ev['checked_at'])}. {esc(e['fingerprint_or_background_note'])} {correction_hint()}</p>
    </div>
  </div>
</section>

<section class="section section-rule" id="scope">
  <div class="wrap">
    <div class="panel content-block scope-panel">
      <span class="eyebrow">Scope and limits</span>
      <h2>What this guide does not cover</h2>
      <div class="scope-grid">
        <div>
          <h3>This guide is for</h3>
          <ul>
            <li>Registered nurses who already hold an active license in another U.S. state, district or territory and want to apply to IDFPR for Illinois licensure by endorsement.</li>
            <li>Readers who want the official {esc(fee_display)} endorsement fee, the optional {esc(permit_display)} temporary permit, the fingerprint TCN requirement and the records to keep before paying.</li>
            <li>Practitioners checking whether an out-of-state NLC multistate license works in Illinois (it does not).</li>
          </ul>
        </div>
        <div>
          <h3>This guide does not</h3>
          <ul>
            <li>Cover first-time exam candidates, LPNs, APRNs or international nursing education; those applicants must use the corresponding IDFPR application route.</li>
            <li>Submit applications, assess individual eligibility, or promise approval, approval rates or processing times.</li>
            <li>Collect identity documents, license records, transcripts or personal application files.</li>
            <li>Replace the official IDFPR instructions or fee list; state board fees are paid directly to IDFPR or its vendor.</li>
          </ul>
        </div>
      </div>
    </div>
  </div>
</section>

<section class="section section-rule" id="related-guides">
  <div class="wrap">
    <div class="panel content-block">
      <span class="eyebrow">Related guides</span>
      <h2>Other official-source next-step guides</h2>
      <ul>
        <li><a href="/guides/">All Compact Index guides</a> &mdash; hub for all six free official-source guides.</li>
        <li><a href="/guides/california-rn-endorsement/">California RN license by endorsement checklist</a> &mdash; BRN application, $350 fee and Live Scan or $49 fingerprint card options.</li>
        <li><a href="/guides/new-york-rn-endorsement/">New York RN license by endorsement: Form 1 guide</a> &mdash; NYSED Form 1 fee, verification and coursework requirements.</li>
        <li><a href="/guides/massachusetts-rn-license-endorsement/">Massachusetts RN license by reciprocity and endorsement</a> &mdash; Board of Registration in Nursing fees and verification.</li>
        <li><a href="/guides/texas-lpc-license-requirements/">Texas LPC license requirements</a> &mdash; BHEC independent application; Texas does not offer licensure by endorsement for LPCs.</li>
        <li><a href="/guides/social-work-compact-2027-timeline/">Social Work Compact 2027 timeline and state routes</a> &mdash; what to do while the data system is still being built.</li>
      </ul>
    </div>
  </div>
</section>

<section class="section section-rule">
  <div class="wrap">
    <div class="cta-band">
      <div>
        <h2>Want the same checklist as an offline, printable workbook?</h2>
        <p>The free five-step Illinois checklist above stays on this page. The optional $39 one-time State-to-State Licensure Playbook packages an offline printable HTML manual, fill-in state application worksheets for 25 verified state licensing routes, the six-compact by 51-jurisdiction status matrix, conditional fee breakdowns and a pre-application verification checklist. Public facts stay free, board fees are separate, and <a href="/pricing/" style="color:#fff;">pricing</a> lists the 14-day refund policy before purchase.</p>
      </div>
      <div class="cta-actions">
        {cta_link("playbook", "Get the Playbook — $39", "See pricing", "btn btn-light")}
        <a class="btn btn-ghost" style="color:#fff;border-color:rgba(255,255,255,0.35);" href="/compacts/nlc/illinois/">Illinois NLC record</a>
        {purchase_disclaimer_html(dark=True, link_terms=False)}
      </div>
    </div>
  </div>
</section>
"""
    body = hero_html + toc_shell(guide_toc, content)
    nodes = [
        webpage_node(url_path, title, desc),
        breadcrumb_node(url_path, [("Home", "/"), ("Guides", "/guides/"), ("Illinois RN endorsement", url_path)]),
    ]
    return render_shell(url_path, title, desc, body, current="guides", jsonld_nodes=nodes)


def page_guide_massachusetts_rn_license_endorsement() -> str:
    """Free Massachusetts RN reciprocity/endorsement guide: $275 fee, $30 verification."""
    url_path = "/guides/massachusetts-rn-license-endorsement/"
    e = ENDORSEMENT_BY[("nlc", "MA")]
    rec = RECORD_BY[("nlc", "MA")]
    ev = e["evidence"]
    rec_ev = rec["evidence"]
    fee_display = fmt_fee(e.get("application_fee_usd"))
    title = "Massachusetts RN License by Reciprocity & Endorsement | Compact Index"
    desc = (
        "Free Massachusetts RN licensure guide: Board of Registration in Nursing reciprocity application, "
        "$275 application fee, $30 per-license verification, NLC enacted but not yet issuing and official excerpts."
    )
    checklist_rows = [
        (
            "Confirm Massachusetts NLC status and choose the Board of Registration in Nursing reciprocity route",
            "You",
            "Active RN license in another state, district or U.S. territory",
            "Checker result showing Massachusetts is not yet issuing NLC multistate licenses, plus the official reciprocity page",
            "Current Massachusetts NLC status on the official map and the Board of Registration in Nursing reciprocity page",
        ),
        (
            "Submit the online Massachusetts licensure by reciprocity application with the application fee",
            "You",
            "Completed online application for licensure by reciprocity",
            "Massachusetts online application confirmation and payment record",
            f"Current application fee on the official mass.gov reciprocity page ({fee_display} per application at last check)",
        ),
        (
            "Arrange license verification for every license held",
            "You with Nursys or your prior licensing board",
            "Massachusetts reciprocity application submitted",
            "License verification records submitted as directed",
            "Current license verification fee on the official mass.gov page ($30 per license at last check)",
        ),
        (
            "Check the official background-check and document checklist before submitting",
            "You",
            "Massachusetts reciprocity application in progress",
            "Any records requested by the Board of Registration in Nursing under the current checklist",
            "Official Board of Registration in Nursing checklist for current background-check requirements",
        ),
        (
            "Confirm the Massachusetts RN license before practicing",
            "You",
            "All application items submitted and processed",
            "Massachusetts RN license issued by the Board of Registration in Nursing",
            "Official license record before starting work",
        ),
    ]
    rows_html = "".join(
        "<tr>" + "".join(f"<td>{esc(cell)}</td>" for cell in row) + "</tr>"
        for row in checklist_rows
    )
    qas = [
        (
            "Can I use an NLC multistate license to practice nursing in Massachusetts?",
            "Not yet. Massachusetts is " + STATUS_SHORT[rec["status"]] + " under the Nurse Licensure Compact: " + esc(rec["note"]) + " The official NLC map excerpt checked on " + fmt_date_short(rec_ev["checked_at"]) + " states: " + esc(rec_ev["verbatim_quote"]) + " Until Massachusetts issues and accepts NLC multistate licenses, an out-of-state RN applies to the Massachusetts Board of Registration in Nursing for licensure by reciprocity.",
        ),
        (
            "How much does Massachusetts RN licensure by reciprocity cost?",
            f"The official mass.gov reciprocity page lists a {fee_display} application fee per application and a $30 license verification fee per license. Confirm current amounts on the official page before paying; board fees are paid to the Commonwealth of Massachusetts or its vendor, not to Compact Index.",
        ),
        (
            "What does the Massachusetts Board of Registration in Nursing require?",
            esc(e["summary"]) + " " + esc(e["fingerprint_or_background_note"]) + " Confirm the current official checklist before paying; this guide does not estimate or guarantee a processing time.",
        ),
    ]
    qa_html = "".join(
        f'<div class="faq-item"><h3>{esc(q)}</h3><p>{a}</p></div>' for q, a in qas
    )
    guide_toc = [
        ("direct-answer", "Direct answer"),
        ("questions", "Common questions"),
        ("checklist", "5-step checklist"),
        ("official-sources", "Official mass.gov sources"),
        ("scope", "Scope limits"),
        ("related-guides", "Related guides"),
    ]
    hero_html = f"""
<section class="page-hero">
  <div class="wrap">
    {breadcrumbs([('Home', '/'), ('Guides', '/guides/'), ('Massachusetts RN endorsement', None)])}
    <span class="eyebrow">Free checklist &middot; official sources &middot; checked {fmt_date_short(ev['checked_at'])}</span>
    <h1>Massachusetts RN License by Reciprocity &amp; Endorsement</h1>
    <p class="lead">This free guide explains how a registered nurse licensed in another state applies to the Massachusetts Board of Registration in Nursing (mass.gov) for licensure by reciprocity, the route Massachusetts also describes as licensure by endorsement. Massachusetts has enacted the NLC but is not yet issuing or accepting NLC multistate licenses, so out-of-state RNs apply through the Board's reciprocity process. The guide covers the {esc(fee_display)} application fee, the $30 per-license verification fee, the official background-check checklist and the official excerpts behind them. It does not cover first-time exam candidates, LPNs, APRNs or international nursing education.</p>
    <div class="hero-meta">
      <span class="meta-pill"><b>{esc(fee_display)}</b> application fee per application</span>
      <span class="meta-pill"><b>$30</b> license verification per license</span>
      <span class="meta-pill"><b>Not yet issuing</b> Massachusetts NLC status</span>
      <span class="meta-pill"><b>mass.gov</b> Board of Registration in Nursing</span>
    </div>
  </div>
</section>"""
    content = f"""
<section class="section section-tight" id="direct-answer">
  <div class="wrap">
    <div class="panel content-block">
      <h2>Direct answer</h2>
      <p>Massachusetts has enacted the Nurse Licensure Compact but is not yet issuing or accepting NLC multistate licenses ({STATUS_SHORT[rec['status']]}). An out-of-state RN cannot rely on an NLC multistate license to practice in Massachusetts and must apply to the Massachusetts Board of Registration in Nursing for licensure by reciprocity (endorsement). The official mass.gov reciprocity page lists a {esc(fee_display)} application fee per application and a $30 license verification fee per license.</p>
      <p style="margin-bottom:0;">Applicants submit the online application, arrange license verification through Nursys or the licensing board, and should check the official board checklist for current background-check requirements. The official map excerpt checked on {fmt_date_short(rec_ev['checked_at'])} states: &ldquo;{esc(rec_ev['verbatim_quote'])}&rdquo;</p>
    </div>
    <div class="evidence-metrics" style="margin-top:16px;">
      <div class="evidence-metric"><b>{esc(fee_display)}</b><span>Application fee per application</span></div>
      <div class="evidence-metric"><b>$30</b><span>License verification fee per license</span></div>
      <div class="evidence-metric"><b>Not yet issuing</b><span>Massachusetts NLC status</span></div>
      <div class="evidence-metric"><b>{fmt_date_short(ev['checked_at'])}</b><span>Official mass.gov source checked</span></div>
    </div>
  </div>
</section>

<section class="section section-rule" id="questions">
  <div class="wrap">
    <div class="section-head">
      <div>
        <span class="eyebrow">Common questions</span>
        <h2>Massachusetts RN reciprocity: status, cost and checklist</h2>
        <p>Direct answers from the official mass.gov and NLC map pages cited below. No processing time is estimated or guaranteed.</p>
      </div>
    </div>
    <div class="faq-list" style="max-width:860px;">{qa_html}</div>
  </div>
</section>

<section class="section section-rule" id="checklist">
  <div class="wrap">
    <div class="section-head">
      <div>
        <span class="eyebrow">Executable action checklist</span>
        <h2>Five steps from out-of-state RN license to Massachusetts reciprocity</h2>
        <p>Each row lists the task, who owns it, the prerequisite, the proof to keep, and what to verify before paying.</p>
      </div>
    </div>
    <div class="table-panel">
      <div class="table-wrap-head">
        <div><h3 style="font-family:var(--font-sans);font-size:14px;margin:0;">Massachusetts RN reciprocity checklist</h3><p>Task | Owner | Prerequisite | Proof of Completion | Verify Before Paying</p></div>
        <span class="table-count"><b>5</b> rows</span>
      </div>
      <div class="table-scroll">
        <table class="data-table checklist-table">
          <thead><tr><th>Task</th><th>Owner</th><th>Prerequisite</th><th>Proof of Completion</th><th>Verify Before Paying</th></tr></thead>
          <tbody>{rows_html}</tbody>
        </table>
      </div>
      <p class="table-footnote"><strong>Fee note:</strong> the official mass.gov reciprocity page lists a {esc(fee_display)} application fee per application and a $30 license verification fee per license. Board fees are paid to the Commonwealth of Massachusetts or its vendor, not to Compact Index. Verify current amounts on the official mass.gov page before paying. {correction_hint()}</p>
    </div>
  </div>
</section>

<section class="section section-rule" id="official-sources">
  <div class="wrap">
    <div class="section-head">
      <div>
        <span class="eyebrow">Official sources</span>
        <h2>What mass.gov and the NLC map publish</h2>
        <p>Exact excerpts below are copied from the official pages archived when this record was checked on {fmt_date_short(ev['checked_at'])} ({esc(ev['checked_at'])}).</p>
      </div>
    </div>
    <div class="panel content-block">
      <h3>mass.gov licensure by reciprocity fees</h3>
      {quote_block(ev['verbatim_quote'], ev['source_url'], ev['checked_at'], 'Official mass.gov reciprocity page excerpt', small=True)}
      <h3 style="margin-top:18px;">Massachusetts NLC status</h3>
      {quote_block(rec_ev['verbatim_quote'], rec_ev['source_url'], rec_ev['checked_at'], 'Official NLC map excerpt', small=True)}
      <p class="small muted" style="margin:12px 0 0;">Official pages: <a href="{esc(e['endorsement_url'])}" target="_blank" rel="noopener">mass.gov apply for a nursing license by reciprocity &nearr;</a> &middot; <a href="{esc(e['board_url'])}" target="_blank" rel="noopener">Massachusetts Board of Registration in Nursing &nearr;</a> &middot; <a href="{esc(rec_ev['source_url'])}" target="_blank" rel="noopener">Official NLC map &nearr;</a>. Checked {fmt_date(ev['checked_at'])}. {esc(e['fingerprint_or_background_note'])} {correction_hint()}</p>
    </div>
  </div>
</section>

<section class="section section-rule" id="scope">
  <div class="wrap">
    <div class="panel content-block scope-panel">
      <span class="eyebrow">Scope and limits</span>
      <h2>What this guide does not cover</h2>
      <div class="scope-grid">
        <div>
          <h3>This guide is for</h3>
          <ul>
            <li>Registered nurses who already hold an active license in another U.S. state, district or territory and want to apply to the Massachusetts Board of Registration in Nursing by reciprocity.</li>
            <li>Readers who want the official {esc(fee_display)} application fee, the $30 per-license verification fee, the background-check checklist and the records to keep before paying.</li>
            <li>Practitioners checking whether Massachusetts currently issues NLC multistate licenses (it does not yet).</li>
          </ul>
        </div>
        <div>
          <h3>This guide does not</h3>
          <ul>
            <li>Cover first-time exam candidates, LPNs, APRNs or international nursing education; those applicants must use the corresponding Board application route.</li>
            <li>Submit applications, assess individual eligibility, or promise approval, approval rates or processing times.</li>
            <li>Collect identity documents, license records, transcripts or personal application files.</li>
            <li>Replace the official mass.gov instructions or fee list; state board fees are paid directly to the Commonwealth or its vendor.</li>
          </ul>
        </div>
      </div>
    </div>
  </div>
</section>

<section class="section section-rule" id="related-guides">
  <div class="wrap">
    <div class="panel content-block">
      <span class="eyebrow">Related guides</span>
      <h2>Other official-source next-step guides</h2>
      <ul>
        <li><a href="/guides/">All Compact Index guides</a> &mdash; hub for all six free official-source guides.</li>
        <li><a href="/guides/california-rn-endorsement/">California RN license by endorsement checklist</a> &mdash; BRN application, $350 fee and Live Scan or $49 fingerprint card options.</li>
        <li><a href="/guides/new-york-rn-endorsement/">New York RN license by endorsement: Form 1 guide</a> &mdash; NYSED Form 1 fee, verification and coursework requirements.</li>
        <li><a href="/guides/illinois-rn-license-endorsement/">Illinois RN license by endorsement guide</a> &mdash; IDFPR $50 fee, optional temporary permit and Live Scan TCN steps.</li>
        <li><a href="/guides/texas-lpc-license-requirements/">Texas LPC license requirements</a> &mdash; BHEC independent application; Texas does not offer licensure by endorsement for LPCs.</li>
        <li><a href="/guides/social-work-compact-2027-timeline/">Social Work Compact 2027 timeline and state routes</a> &mdash; what to do while the data system is still being built.</li>
      </ul>
    </div>
  </div>
</section>

<section class="section section-rule">
  <div class="wrap">
    <div class="cta-band">
      <div>
        <h2>Want the same checklist as an offline, printable workbook?</h2>
        <p>The free five-step Massachusetts checklist above stays on this page. The optional $39 one-time State-to-State Licensure Playbook packages an offline printable HTML manual, fill-in state application worksheets for 25 verified state licensing routes, the six-compact by 51-jurisdiction status matrix, conditional fee breakdowns and a pre-application verification checklist. Public facts stay free, board fees are separate, and <a href="/pricing/" style="color:#fff;">pricing</a> lists the 14-day refund policy before purchase.</p>
      </div>
      <div class="cta-actions">
        {cta_link("playbook", "Get the Playbook — $39", "See pricing", "btn btn-light")}
        <a class="btn btn-ghost" style="color:#fff;border-color:rgba(255,255,255,0.35);" href="/compacts/nlc/massachusetts/">Massachusetts NLC record</a>
        {purchase_disclaimer_html(dark=True, link_terms=False)}
      </div>
    </div>
  </div>
</section>
"""
    body = hero_html + toc_shell(guide_toc, content)
    nodes = [
        webpage_node(url_path, title, desc),
        breadcrumb_node(url_path, [("Home", "/"), ("Guides", "/guides/"), ("Massachusetts RN endorsement", url_path)]),
    ]
    return render_shell(url_path, title, desc, body, current="guides", jsonld_nodes=nodes)


# ---------------------------------------------------------------------------
# 404
# ---------------------------------------------------------------------------

def page_brandpack() -> str:
    """Canonical brand facts for directories, media, partners and AI systems.

    Every statement here mirrors data/site.json and the live pricing/terms
    pages. Missing assets are labelled missing, never invented.
    """
    short_desc = (
        "Compact Index tracks the verified official status of six U.S. "
        "interstate health-profession licensure compacts across all 50 states "
        "and DC, with a free state-to-state practice checker."
    )
    medium_desc = (
        "Compact Index is an independent, official-source reference for U.S. "
        "interstate health-profession licensure compacts. It covers the Nurse "
        "Licensure Compact, PSYPACT, the Counseling Compact, the Social Work "
        "Compact, the PT Compact and the Interstate Medical Licensure Compact "
        "across the 50 states and the District of Columbia (306 state records). "
        "Every status, date and fee links to the official commission source "
        "with an exact archived quote, and a free checker answers whether a "
        "compact pathway exists between two states."
    )
    long_desc = (
        "Compact Index is an independent, official-source reference tracking six "
        "U.S. health-profession interstate licensure compacts across 50 states "
        "and the District of Columbia, plus 26 verified state board licensing "
        "records. The six compacts are the Nurse Licensure Compact (NLC), "
        "PSYPACT, the Counseling Compact, the Social Work Compact, the PT "
        "Compact and the Interstate Medical Licensure Compact (IMLC). Each of "
        "the 306 state-compact records carries one of four statuses - active, "
        "implementing (enacted but not yet issuing), pending legislation, or "
        "not a member - linked to the official commission source and the exact "
        "official excerpt used; fields the official source does not publish are "
        "left empty rather than estimated. A free practice checker lets a "
        "licensed professional pick a compact, home state and target state and "
        "see the pathway, the requirements and the official fees. The open "
        "dataset is published under CC BY 4.0. A one-time State-to-State "
        "Licensure Playbook is available for $39. Compact Index is not a "
        "government agency, compact commission or licensing board, and does not "
        "provide legal or licensure advice; final decisions must be confirmed "
        "with the official state board or commission."
    )
    compact_rows = "".join(
        f'<div class="source-row"><div><b>{esc(c["short_name"])}</b>'
        f'<small>{esc(c["profession"])}</small></div>'
        f'<div><p>{esc(c["name"])}</p></div>'
        f'<a class="source-url" href="/compacts/{c["slug"]}/">Compact page</a></div>'
        for c in COMPACTS
    )
    url_path = "/brandpack/"
    title = "Brand Pack: Official Facts & Descriptions | Compact Index"
    desc = "Canonical Compact Index brand facts: one-line definition, copy-ready short/medium/long descriptions, official links, pricing, contact and asset downloads for directories, media and AI systems."
    body = f"""
<section class="page-hero">
  <div class="wrap">
    {breadcrumbs([('Home', '/'), ('Brand pack', None)])}
    <span class="eyebrow">Brand pack</span>
    <h1>Compact Index, in one page.</h1>
    <p class="lead">{esc(CANONICAL_DEFINITION)}</p>
    <div class="hero-meta">
      <span class="meta-pill"><b>6</b> compacts</span>
      <span class="meta-pill"><b>306</b> state records</span>
      <span class="meta-pill">Data verified <b>{fmt_date_long()}</b></span>
    </div>
  </div>
</section>

<section class="section section-tight">
  <div class="wrap">
    <div class="section-head"><div><span class="eyebrow">Fact card</span><h2>Canonical facts</h2></div></div>
    <div class="source-list">
      <div class="source-row"><div><b>Name</b></div><div><p>Compact Index</p></div><a class="source-url" href="/">compactindex.com</a></div>
      <div class="source-row"><div><b>Category</b></div><div><p>Independent reference / licensure data tool for U.S. health professionals</p></div><a class="source-url" href="/method/">Method</a></div>
      <div class="source-row"><div><b>Scope</b></div><div><p>Six interstate licensure compacts, 50 states + DC, 306 state records, 26 verified state board licensing records</p></div><a class="source-url" href="/compacts/">All compacts</a></div>
      <div class="source-row"><div><b>Free tool</b></div><div><p>State-to-state practice checker</p></div><a class="source-url" href="/tools/checker/">Open checker</a></div>
      <div class="source-row"><div><b>Pricing</b></div><div><p>Checker and dataset free. State-to-State Licensure Playbook: $39 one-time. No auto-renewing subscription for sale.</p></div><a class="source-url" href="/pricing/">Pricing</a></div>
      <div class="source-row"><div><b>Contact</b></div><div><p><a href="mailto:{esc(SUPPORT_EMAIL)}">{esc(SUPPORT_EMAIL)}</a></p></div><a class="source-url" href="/terms/#contact-support">Support</a></div>
      <div class="source-row"><div><b>Dataset</b></div><div><p>Open data under CC BY 4.0 (CSV, JSONL, JSON)</p></div><a class="source-url" href="/dataset/">Dataset</a></div>
      <div class="source-row"><div><b>YouTube</b></div><div><p>Official Compact Index video channel</p></div><a class="source-url" href="https://www.youtube.com/@CompactIndex" target="_blank" rel="noopener">youtube.com/@CompactIndex</a></div>
    </div>
  </div>
</section>

<section class="section section-rule">
  <div class="wrap">
    <div class="section-head"><div><span class="eyebrow">Copy-ready</span><h2>Descriptions</h2><p>Quote word-for-word with a link to https://compactindex.com/. Do not add user counts, funding, ratings or endorsements - none are claimed.</p></div></div>
    <h3>Short</h3><p>{esc(short_desc)}</p>
    <h3>Medium</h3><p>{esc(medium_desc)}</p>
    <h3>Long</h3><p>{esc(long_desc)}</p>
  </div>
</section>

<section class="section section-rule">
  <div class="wrap">
    <div class="section-head"><div><span class="eyebrow">Official links</span><h2>The six compacts</h2></div></div>
    <div class="source-list">{compact_rows}</div>
  </div>
</section>

<section class="section section-rule">
  <div class="wrap">
    <div class="section-head"><div><span class="eyebrow">Assets</span><h2>Downloads</h2></div></div>
    <div class="source-list">
      <div class="source-row"><div><b>Logo mark</b><small>SVG</small></div><div><p>Site favicon / logo mark</p></div><a class="source-url" href="/assets/favicon.svg" download>Download SVG</a></div>
      <div class="source-row"><div><b>Social card</b><small>PNG 1200x630</small></div><div><p>Open Graph default image</p></div><a class="source-url" href="/assets/og-default.png" download>Download PNG</a></div>
      <div class="source-row"><div><b>Product screenshots</b></div><div><p>Missing - not yet published. Use the live checker page instead of a mockup.</p></div><a class="source-url" href="/tools/checker/">Live checker</a></div>
      <div class="source-row"><div><b>Press kit PDF</b></div><div><p>Missing - this page is the press reference.</p></div><a class="source-url" href="mailto:{esc(SUPPORT_EMAIL)}">Ask us</a></div>
    </div>
    <div class="callout info" style="margin-top:16px;">
      <div class="callout-mark" aria-hidden="true">i</div>
      <div>
        <h3 style="font-family:var(--font-sans);font-size:14px;font-weight:800;letter-spacing:0;margin-bottom:3px;">Usage rules</h3>
        <p>Do not present Compact Index as a government agency, compact commission or licensing board. Do not invent user numbers, revenue, funding, ratings or media endorsements. Statuses change: link to the live page rather than copying a status into static copy.</p>
      </div>
    </div>
  </div>
</section>
"""
    nodes = [webpage_node(url_path, title, desc), breadcrumb_node(url_path, [("Home", "/"), ("Brand pack", url_path)])]
    return render_shell(url_path, title, desc, body, current="", jsonld_nodes=nodes)


def page_404() -> str:
    url_path = "/404.html"
    title = "Page Not Found | Compact Index"
    desc = "The requested Compact Index page was not found. Browse the six compact profiles, 51 state directories, practice checker or verified changes timeline."
    body = """
<section class="notfound">
  <div class="wrap">
    <div class="code" aria-hidden="true">404</div>
    <h1>That page is not in the index.</h1>
    <p>The link may be old, or the state-compact record may have moved. Start from the compact library or the checker.</p>
    <div class="btn-row">
      <a class="btn btn-teal" href="/">Back to home &rarr;</a>
      <a class="btn btn-ghost" href="/compacts/">Browse compacts</a>
      <a class="btn btn-ghost" href="/tools/checker/">Open the checker</a>
    </div>
  </div>
</section>
"""
    nodes = [webpage_node(url_path, title, desc)]
    return render_shell(url_path, title, desc, body, current="", jsonld_nodes=nodes, noindex=True)


# ---------------------------------------------------------------------------
# Feed, sitemap, robots, headers, llms.txt
# ---------------------------------------------------------------------------
ALLOWED_BOTS = [
    "Googlebot", "Bingbot", "OAI-SearchBot", "ChatGPT-User", "PerplexityBot",
    "Claude-SearchBot", "Claude-User", "GPTBot", "ClaudeBot", "CCBot",
    "Google-Extended", "Applebot-Extended", "*",
]
BLOCKED_BOTS = ["Bytespider", "Diffbot", "Omgilibot"]


TRACKING_QUERY_DISALLOWS = [
    "Disallow: /*?utm_*",
    "Disallow: /*?*&utm_*",
    "Disallow: /*?fbclid=",
    "Disallow: /*?*&fbclid=",
    "Disallow: /*?gclid=",
    "Disallow: /*?*&gclid=",
    "Disallow: /*?mc_cid=",
    "Disallow: /*?*&mc_cid=",
    "Disallow: /*?mc_eid=",
    "Disallow: /*?*&mc_eid=",
]


def build_robots() -> str:
    lines = [
        "# Compact Index robots.txt",
        "# Search and AI discovery crawlers are welcome; Cloudflare endpoints and tracking parameters are excluded.",
        "# Tool-state query URLs (for example /tools/checker/?compact=nlc&home=texas&target=california) stay crawlable.",
        "",
    ]
    for bot in ALLOWED_BOTS:
        lines += [f"User-agent: {bot}", "Allow: /", "Disallow: /cdn-cgi/"] + TRACKING_QUERY_DISALLOWS + [""]
    lines += ["# Low-value automated crawlers blocked", ""]
    for bot in BLOCKED_BOTS:
        lines += [f"User-agent: {bot}", "Disallow: /", ""]
    lines += [
        "Sitemap: " + SITE_URL + "/sitemap.xml",
    ]
    # The dynamic jobs sitemap is served by a Pages Function only in live mode;
    # sample/off builds must not advertise a URL that returns nothing.
    if jobs_mode() == "live":
        lines.append("Sitemap: " + SITE_URL + "/jobs/remote-rn/sitemap.xml")
    lines.append("")
    return "\n".join(lines)


def build_headers() -> str:
    return """/*
  X-Content-Type-Options: nosniff
  Referrer-Policy: strict-origin-when-cross-origin
  X-Frame-Options: SAMEORIGIN
  Strict-Transport-Security: max-age=31536000; includeSubDomains
  Permissions-Policy: camera=(), microphone=(), geolocation=(), payment=()
  Content-Security-Policy: default-src 'self'; script-src 'self' https://static.cloudflareinsights.com; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; connect-src 'self' https://cloudflareinsights.com; frame-src https://www.youtube-nocookie.com; object-src 'none'; base-uri 'self'; frame-ancestors 'self'

/__funnel/*
  X-Robots-Tag: noindex, nofollow
  Cache-Control: no-store

/assets/data/*
  X-Robots-Tag: noindex, nofollow
  Cache-Control: public, max-age=300

/assets/site.css
  Cache-Control: public, max-age=3600

/assets/checker.js
  Cache-Control: public, max-age=3600

/assets/nav.js
  Cache-Control: public, max-age=3600

/assets/explore.js
  Cache-Control: public, max-age=3600

/assets/jobs-validity.js
  Cache-Control: public, max-age=3600

/assets/home-jobs.js
  Cache-Control: public, max-age=3600

/assets/remote-rn.js
  Cache-Control: public, max-age=3600

/assets/funnel.js
  Cache-Control: public, max-age=3600

/assets/no-js.js
  Cache-Control: public, max-age=3600

/assets/checkout-thanks.js
  Cache-Control: public, max-age=3600

# Static fallback Cache-Control for the four Remote RN list pages. These rules
# apply only when a page is served as a static asset (off/sample builds); in
# live mode Pages Functions intercept these four routes and set their own
# no-store/must-revalidate headers, so these entries are simply not reached.
/jobs/remote-rn/
  Cache-Control: public, max-age=0, must-revalidate

/jobs/remote-rn/utilization-review/
  Cache-Control: public, max-age=0, must-revalidate

/jobs/remote-rn/case-management/
  Cache-Control: public, max-age=0, must-revalidate

/jobs/remote-rn/triage/
  Cache-Control: public, max-age=0, must-revalidate

/jobs/remote-rn/_job-shell.html
  X-Robots-Tag: noindex, nofollow
  Cache-Control: public, max-age=0, must-revalidate

/assets/favicon.svg
  Cache-Control: public, max-age=3600

/assets/og-default.png
  Cache-Control: public, max-age=3600

/assets/fonts/*
  Cache-Control: public, max-age=31536000, immutable

/assets/images/*
  Cache-Control: public, max-age=86400

/assets/diagrams/*
  Cache-Control: public, max-age=86400

/assets/video-thumbs/*
  Cache-Control: public, max-age=86400
"""


def build_routes() -> dict:
    """Cloudflare Pages Functions route config for the active jobs mode.

    Single source of truth lives in tools/production_commerce_gate.routes_config
    (shared with the production gate and tools/build_m52_preview.py):
    - live: Wave 2 keeps the five list/API routes (/api/jobs/remote-rn, the
      /jobs/remote-rn/ hub and its three role-family pages) plus the single-job
      detail catch-all (/jobs/remote-rn/job/*) and the dynamic jobs sitemap
      (/jobs/remote-rn/sitemap.xml) — 7 include rules, all backed by Functions.
    - off/sample: a schema-valid config whose include rule never matches the
      API path, so Functions are never invoked and /api/jobs/remote-rn returns
      the genuine static 404 (instead of the Function's 503).
    """
    return job_routes_config(jobs_mode())


def build_sitemap() -> bytes:
    import xml.etree.ElementTree as ET

    ns = "http://www.sitemaps.org/schemas/sitemap/0.9"
    ET.register_namespace("", ns)
    root = ET.Element(f"{{{ns}}}urlset")
    ordered = sorted(SITEMAP_ENTRIES, key=lambda e: (0 if e["path"] == "/" else 1, e["path"]))
    for entry in ordered:
        url = ET.SubElement(root, f"{{{ns}}}url")
        ET.SubElement(url, f"{{{ns}}}loc").text = entry["url"]
        if (entry.get("lastmod") or "").strip():
            ET.SubElement(url, f"{{{ns}}}lastmod").text = entry["lastmod"].strip()
        ET.SubElement(url, f"{{{ns}}}changefreq").text = entry["changefreq"]
        ET.SubElement(url, f"{{{ns}}}priority").text = entry["priority"]
    ET.indent(root, space="  ")
    return ET.tostring(root, encoding="utf-8", xml_declaration=True) + b"\n"


def build_atom() -> bytes:
    import xml.etree.ElementTree as ET

    atom = "http://www.w3.org/2005/Atom"
    ET.register_namespace("", atom)
    ordered = sorted(CHANGES, key=lambda x: x["date"], reverse=True)
    past_dates = [DATA_AS_OF] + [c["date"] for c in ordered if c["date"] <= DATA_AS_OF]
    feed_updated = max(past_dates) + "T00:00:00Z"
    feed = ET.Element(f"{{{atom}}}feed")
    ET.SubElement(feed, f"{{{atom}}}id").text = SITE_URL + "/changes/"
    ET.SubElement(feed, f"{{{atom}}}title").text = "Compact Index — Verified compact changes"
    ET.SubElement(feed, f"{{{atom}}}subtitle").text = "Dated official milestones for six U.S. interstate health-profession licensure compacts."
    ET.SubElement(feed, f"{{{atom}}}updated").text = feed_updated
    ET.SubElement(feed, f"{{{atom}}}link", {"rel": "alternate", "type": "text/html", "href": SITE_URL + "/changes/"})
    ET.SubElement(feed, f"{{{atom}}}link", {"rel": "self", "type": "application/atom+xml", "href": SITE_URL + "/changes/feed.xml"})
    author = ET.SubElement(feed, f"{{{atom}}}author")
    ET.SubElement(author, f"{{{atom}}}name").text = BRAND
    ET.SubElement(author, f"{{{atom}}}uri").text = SITE_URL + "/"
    for ch in ordered:
        comp = COMPACT_BY_SLUG[ch["compact_slug"]]
        scheduled = ch["date"] > DATA_AS_OF
        entry = ET.SubElement(feed, f"{{{atom}}}entry")
        entry_url = SITE_URL + "/changes/#" + ch["id"]
        ET.SubElement(entry, f"{{{atom}}}id").text = entry_url
        if scheduled:
            entry_title = f"{ch['title']} (Scheduled — not yet confirmed)"
            entry_updated = min(ch.get("checked_at") or DATA_AS_OF, DATA_AS_OF) + "T00:00:00Z"
            entry_summary = (
                f"Scheduled / not yet confirmed milestone dated {fmt_date(ch['date'])}. "
                f"{ch['summary']} Confirm official implementation after the scheduled date before relying on it."
            )
        else:
            entry_title = ch["title"]
            entry_updated = ch["date"] + "T00:00:00Z"
            entry_summary = ch["summary"]
        ET.SubElement(entry, f"{{{atom}}}title").text = entry_title
        ET.SubElement(entry, f"{{{atom}}}link", {"rel": "alternate", "type": "text/html", "href": entry_url})
        ET.SubElement(entry, f"{{{atom}}}updated").text = entry_updated
        ET.SubElement(entry, f"{{{atom}}}category", {"term": comp["short_name"]})
        ET.SubElement(entry, f"{{{atom}}}summary").text = entry_summary
        content_html = (
            f"<p>{esc(entry_summary)}</p>"
            f"<blockquote>{esc(ch['verbatim_quote'])}</blockquote>"
            f"<p>Official source: <a href=\"{esc(ch['source_url'])}\">{esc(ch['source_url'])}</a> "
            f"(checked {esc(ch['checked_at'])}).</p>"
        )
        ET.SubElement(entry, f"{{{atom}}}content", {"type": "html"}).text = content_html
    ET.indent(feed, space="  ")
    return ET.tostring(feed, encoding="utf-8", xml_declaration=True) + b"\n"


def build_llms() -> str:
    lines = [
        "# Compact Index",
        "",
        f"> {CANONICAL_DEFINITION}",
        "",
        f"Data verified {fmt_date_long()}.",
        "",
        "Compact Index reports one of four statuses for each state-compact pair: active, implementing (enacted but not yet issuing), pending legislation, or not a member. Every record links to the official commission source and the exact official excerpt used.",
        "",
        "## When to use",
        "- Use Compact Index to check whether a state is active, implementing, pending legislation or not a member in a health-profession compact, and to read the official source excerpt behind that status.",
        "- Use a state profile to compare all six compacts for one jurisdiction, or a compact page for the 51-jurisdiction map, fees and official totals.",
        "- Do not use it as legal advice, a license application or a guarantee of eligibility or employment; confirm final decisions with the official commission or state board.",
        "- Job listings, when shown, are employment research separate from policy counts and are not part of the open dataset.",
        "",
        "## Core pages",
        "- [Home and instant checker](https://compactindex.com/): Pick a compact, home state, and target state to see the pathway.",
        "- [All compacts](https://compactindex.com/compacts/): Compare operating status, active counts, implementing counts, pending counts, and official totals.",
        "- [All states](https://compactindex.com/states/): Directory of the 50 states and the District of Columbia across the six health-profession compacts.",
        "- [Practice checker](https://compactindex.com/tools/checker/): Full checker with six one-click examples.",
        f"- [Verified changes](https://compactindex.com/changes/): {len(CHANGES)} dated official milestones with source quotes.",
        "- [Open dataset](https://compactindex.com/dataset/): 306 verified state-compact records, 26 verified state board licensing records and six compact profiles under CC BY 4.0.",
        "- [Method and official sources](https://compactindex.com/method/): Definitions, source list, and limits.",
        "- [Brand pack](https://compactindex.com/brandpack/): Canonical brand facts, copy-ready descriptions, official links and asset downloads for directories, media and AI systems.",
        "- [Pricing](https://compactindex.com/pricing/): Free public reference; the $39 one-time State-to-State Playbook (offline print-ready HTML manual, CSV fill-in worksheets for 25 verified state licensing routes that you fill in locally with a spreadsheet tool, 306-record status matrix, conditional fee breakdowns); free change tracking through the changes page and Atom feed; team data pilots from $199-$499 per month; no on-site payment form.",
        "",
        "## Compacts",
    ]
    for c in COMPACTS:
        ctr = counts_for(c["slug"])
        if c["slug"] == "social-work":
            note = (
                f"enacted in {ctr['active'] + ctr['implementing']} states; {ctr['active']} active, "
                f"{ctr['implementing']} implementing (not yet issuing), {ctr['pending_legislation']} pending, "
                f"{ctr['not_member']} not a member. Multistate licenses are not yet available."
            )
        elif c["slug"] == "psypact":
            note = (
                f"{ctr['active']} active, {ctr['implementing']} implementing, {ctr['pending_legislation']} pending, "
                f"{ctr['not_member']} not a member in the 51-jurisdiction matrix; official map reports 47 enacted and "
                "44 effective, including the Northern Mariana Islands."
            )
        elif c["slug"] == "imlc":
            note = (
                f"{ctr['active']} active, {ctr['implementing']} implementing, {ctr['pending_legislation']} pending, "
                f"{ctr['not_member']} not a member in the 51-jurisdiction matrix; official banner reports 44 Member "
                "States + 2 U.S. Territories (46 total), including Guam."
            )
        elif c["slug"] == "nlc":
            note = (
                f"{ctr['active']} active, {ctr['implementing']} implementing, {ctr['pending_legislation']} pending, "
                f"{ctr['not_member']} not a member in the 51-jurisdiction matrix; official count is 43 jurisdictions "
                "including Guam and the U.S. Virgin Islands."
            )
        elif c["slug"] == "pt":
            note = (
                f"{ctr['active']} active, {ctr['implementing']} implementing, {ctr['pending_legislation']} pending, "
                f"{ctr['not_member']} not a member in the 51-jurisdiction matrix; official count is {ctr['active']} "
                f"active plus {ctr['implementing']} enacted ({ctr['active'] + ctr['implementing']} total)."
            )
        else:
            note = f"{ctr['active']} active, {ctr['implementing']} implementing, {ctr['pending_legislation']} pending, {ctr['not_member']} not a member in the 51-jurisdiction matrix; official total is {c['official_member_total']}."
        lines.append(f"- [{compact_full_label(c)}](https://compactindex.com/compacts/{c['slug']}/): {note}")
    lines += [
        "",
        "## Guides",
        "- [All guides](https://compactindex.com/guides/): Hub for six free official-source guides with profession, scope, verified fee or Not published, and intended use.",
        "- [California RN license by endorsement checklist](https://compactindex.com/guides/california-rn-endorsement/): California BRN endorsement application, $350 fee, Live Scan or $49 fingerprint card options.",
        "- [New York RN license by endorsement: Form 1 guide](https://compactindex.com/guides/new-york-rn-endorsement/): NYSED Form 1 application, $143 fee, optional Limited Permit and verification requirements.",
        "- [Social Work Compact 2027 timeline and state routes](https://compactindex.com/guides/social-work-compact-2027-timeline/): 35 enacted states, 0 issuing multistate licenses, Spring 2027 data-system estimate and five verified state routes.",
        "- [Texas LPC license requirements](https://compactindex.com/guides/texas-lpc-license-requirements/): Texas does not offer licensure by endorsement for LPCs; BHEC independent application steps, fingerprint instructions and Not published fee.",
        "- [Illinois RN license by endorsement guide](https://compactindex.com/guides/illinois-rn-license-endorsement/): IDFPR Board of Nursing $50 endorsement fee, $25 optional temporary permit and Live Scan TCN fingerprint steps.",
        "- [Massachusetts RN license by reciprocity and endorsement](https://compactindex.com/guides/massachusetts-rn-license-endorsement/): Board of Registration in Nursing $275 application fee, $30 per-license verification and background-check checklist.",
    ]
    jobs_mode_now = jobs_mode()
    if jobs_mode_now != "off":
        if jobs_mode_now == "sample":
            _samples, _meta = load_sample_jobs()
            _sample_day = _rn_fmt_day(_meta.get("sample_date") or "")
            jobs_line = (
                f"- [RN Job Examples](https://compactindex.com/jobs/remote-rn/): dated historical research examples from official employer postings "
                f"(checked {_sample_day}); not live openings. Separate from the compact policy records."
            )
        else:
            jobs_line = (
                "- [Remote RN Jobs](https://compactindex.com/jobs/remote-rn/): remote RN job summaries from official employer postings, "
                "re-checked against the employer's posting and application link, and removed when expired or closed. Separate from the compact policy records."
            )
        lines += [
            "",
            "## Remote RN job listings (separate from policy data)",
            jobs_line,
            "- [Utilization review RN roles](https://compactindex.com/jobs/remote-rn/utilization-review/): remote utilization review roles filtered to that job family.",
            "- [Case management RN roles](https://compactindex.com/jobs/remote-rn/case-management/): remote case management roles filtered to that job family.",
            "- [Telephone triage RN roles](https://compactindex.com/jobs/remote-rn/triage/): remote telephone triage roles filtered to that job family.",
            "- Policy counts, the Atom changes feed and the open dataset cover state-compact policy records only. Job listings are employment research, not part of the policy dataset, and are not counted as policy records.",
            "- Employer postings may add their own license, residency and schedule requirements. Remote work does not mean an employer accepts applicants from every state, and a compact rule is not an employer hiring decision.",
        ]
        if jobs_mode_now == "live":
            lines.append(
                "- [Dynamic jobs sitemap](https://compactindex.com/jobs/remote-rn/sitemap.xml): lists currently verified job detail pages generated from the live snapshot; it contains no job data when the snapshot is unavailable or empty."
            )
    lines += [
        "",
        "## Data downloads",
        f"- [llms-full.txt](https://compactindex.com/llms-full.txt): complete pure-policy library with all six compact profiles, the 306-record status matrix, 26 state board licensing records and {len(CHANGES)} verified official milestones.",
        "- [compact-states.csv](https://compactindex.com/assets/data/compact-states.csv): 306 state-compact records in CSV.",
        "- [compact-states.jsonl](https://compactindex.com/assets/data/compact-states.jsonl): 306 records as newline-delimited JSON.",
        "- [compacts.json](https://compactindex.com/assets/data/compacts.json): six compact profiles with counts, fees, requirements, and official quotes.",
        "- [checker.json](https://compactindex.com/assets/data/checker.json): lean data used by the practice checker.",
        "- [endorsements.csv](https://compactindex.com/assets/data/endorsements.csv): 26 verified state board licensing records for CA, NY, FL, IL, MA and TX.",
        "- [endorsements.json](https://compactindex.com/assets/data/endorsements.json): the same 26 state board licensing records as JSON.",
        "- [datapackage.json](https://compactindex.com/assets/data/datapackage.json): license, resource list, and field schema.",
        "- [Atom feed](https://compactindex.com/changes/feed.xml): verified changes timeline.",
        "",
        "## Verified state board licensing records",
        "- The endorsements files list official state licensing board names, application URLs, verified application fees (or null where no single fee is published), fingerprint or background notes, exact official excerpts and checked dates for 26 state-compact pairs in California, New York, Florida, Illinois, Massachusetts and Texas.",
        "- Route types: 14 records are license-by-endorsement routes, 11 are single-state application routes and the Texas LPC counseling record is an independent application with no endorsement route that states Texas does not offer licensure by endorsement for LPCs. Five New York records document a conditional endorsement provision on the official page; five records link to an official fee schedule rather than an application form (CA PT, CA IMLC, MA counseling, MA social work and MA PT). Two California single-state application records (CA counseling LPCC and CA social-work LCSW) use an official application path comparison entry: the primary link is the California BBS page listing both Path A and Path B, while the archived PDF excerpt remains tied to the specific path packet it came from.",
        "- State profile tables: https://compactindex.com/states/california/ , https://compactindex.com/states/new-york/ , https://compactindex.com/states/florida/ , https://compactindex.com/states/illinois/ , https://compactindex.com/states/massachusetts/ , https://compactindex.com/states/texas/",
        "",
        "## Important distinctions",
        "- Active means the state is issuing or accepting compact authority. Implementing means the legislature has enacted the compact, but the state is not yet issuing or accepting authority. Enacted is not the same as active.",
        "- A non-member state does not recognize the compact privilege or multistate license. Check that state licensing board's independent application requirements; some states offer a single-state license by endorsement, some process out-of-state applicants through a state license application with their own conditions (including conditional endorsement provisions where the official page states them), and others, such as Texas LPC licensure, explicitly do not offer licensure by endorsement.",
        "- IMLC official domain: the Interstate Medical Licensure Compact Commission states it is not affiliated with imlcc.org. The only official IMLC website is imlcc.com.",
        "- Values not published by an official source are left empty/null rather than estimated.",
        "",
        "## Reuse",
        "License: CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/).",
        f"Citation: Compact Index. ({data_year()}). Compact Index open dataset: U.S. interstate health-profession licensure compacts (v0.1.0) [Data set]. https://compactindex.com/dataset/",
        "",
    ]
    return "\n".join(lines)


def _llms_fee_summary(rec: dict) -> str:
    if rec.get("compact_slug") == "imlc" and rec.get("state_fee_breakdown"):
        return imlc_fee_breakdown_text(rec)
    if rec.get("state_fee_usd") is not None:
        return fmt_fee(rec["state_fee_usd"])
    if rec.get("status") == "not_member":
        return "Not applicable"
    return "Not published"


def build_llms_full() -> str:
    """Pure policy reference library. No jobs data and never listed in sitemap.xml."""
    lines = [
        "# Compact Index — Full Policy Library",
        "",
        f"Canonical definition: {CANONICAL_DEFINITION}",
        "",
        f"Data verified: {fmt_date_long()} ({DATA_AS_OF}).",
        "",
        "This file is a pure policy reference. It contains compact status records, official requirements, verified state board licensing records and verified official policy milestones. It does not include job listings or employment data.",
        "",
        "## Four status definitions",
        f"- active: {STATUS_DEFINITION['active']}",
        f"- implementing: {STATUS_DEFINITION['implementing']}",
        f"- pending_legislation: {STATUS_DEFINITION['pending_legislation']}",
        f"- not_member: {STATUS_DEFINITION['not_member']}",
        "- The values an official source does not publish are shown as Not published or null rather than estimated.",
        "- IMLC official domain: the only official IMLC website is imlcc.com. The Interstate Medical Licensure Compact Commission states it is not affiliated with imlcc.org.",
        "",
        "## Compact profiles",
    ]
    for comp in COMPACTS:
        ctr = counts_for(comp["slug"])
        cf = comp["commission_fees"]
        reqs = "; ".join(req["summary"] for req in comp.get("core_requirements", []))
        territories = comp.get("territories_note") or ""
        lines += [
            "",
            f"### {compact_full_label(comp)}",
            f"- Profession: {comp['profession']}",
            f"- Official commission: {comp['official_commission_name']}",
            f"- Official website: {comp['official_home_url']}",
            f"- Official map: {comp['official_map_url']}",
            f"- Four-state matrix counts (50 states and the District of Columbia): {ctr['active']} active, {ctr['implementing']} implementing (enacted, not yet issuing), {ctr['pending_legislation']} pending legislation, {ctr['not_member']} not a member.",
            f"- Official member total: {comp['official_member_total']} jurisdictions. {territories}",
            f"- Fee summary: {cf['note']} Official excerpt: \"{cf['verbatim_quote']}\" (source: {cf['source_url']}, checked {cf['checked_at']}).",
            f"- Core requirements summary: {reqs}",
        ]
    lines += [
        "",
        "## State-compact status matrix (306 records, grouped by compact)",
        "",
        "Each row shows the jurisdiction code, jurisdiction name, status label, special role if any, the published state fee summary, the official legislation number when listed by the official map, the Compact Index record page and the official source URL. Status values follow the four definitions above.",
    ]
    for comp in COMPACTS:
        slug = comp["slug"]
        rows = [r for r in RECORDS if r["compact_slug"] == slug]
        lines += [
            "",
            f"### {compact_full_label(comp)} — {len(rows)} records",
            "| State code | State | Status | Special role | Published state fee | Official legislation | Compact Index record | Official source |",
            "| --- | --- | --- | --- | --- | --- | --- | --- |",
        ]
        for r in rows:
            role = ROLE_LABELS.get(r.get("special_role") or "", "") or "Standard"
            record_url = f"{SITE_URL}/compacts/{slug}/{r['state_slug']}/"
            source_url = reader_source_url((r.get("evidence") or {}).get("source_url", ""), r["compact_slug"])
            fee_summary = _llms_fee_summary(r)
            legislation = r.get("bill_number") or "Not published"
            lines.append(
                f"| {r['state_code']} | {r['state_name']} | {STATUS_LABEL[r['status']]} | {role} | {fee_summary} | {legislation} | {record_url} | {source_url} |"
            )
    lines += [
        "",
        "## Verified state board licensing records (26)",
        "",
        "Official state board routes for applicants licensed in another jurisdiction. Published application fees are shown in U.S. dollars or as Not published. Board fees are paid to the official board or its vendor, not to Compact Index.",
    ]
    for e in ENDORSEMENTS:
        comp = COMPACT_BY_SLUG[e["compact_slug"]]
        ev = e["evidence"]
        lines += [
            "",
            f"### {e['state_name']} ({e['state_code']}) — {comp['name']}",
            f"- Route type: {ROUTE_TYPE_LABELS[e['route_type']]}",
            f"- State board: {e['board_name']} — {e['board_url']}",
            f"- Official entry: {e['endorsement_url']}",
            f"- Published application fee: {fmt_fee(e.get('application_fee_usd'))}",
            f"- Fee details: {e['fee_note']}",
            f"- Fingerprint or background notes: {e['fingerprint_or_background_note']}",
            f"- Summary: {e['summary']}",
            f"- Official excerpt: \"{ev['verbatim_quote']}\" (source: {ev['source_url']}, checked {ev['checked_at']}).",
        ]
    lines += [
        "",
        f"## Verified official policy milestones ({len(CHANGES)})",
    ]
    for ch in sorted(CHANGES, key=lambda x: x["date"], reverse=True):
        comp = COMPACT_BY_SLUG[ch["compact_slug"]]
        lines.append(
            f"- {ch['date']} — {comp['short_name']}: {ch['title']}. {ch['summary']} Official excerpt: \"{ch['verbatim_quote']}\" (source: {ch['source_url']}, checked {ch['checked_at']})."
        )
    lines += [
        "",
        "## Copyright and reuse boundary",
        "Compact Index's original compilation, status classifications and editorial annotations are licensed under Creative Commons Attribution 4.0 International (CC BY 4.0): https://creativecommons.org/licenses/by/4.0/",
        "Third-party official excerpts and marks remain the property of their respective official commissions or state agencies and are not licensed under Compact Index's CC BY 4.0 license. When reusing an official excerpt, keep the original official source attribution and link.",
        "Citation: Compact Index. " + f"({data_year()}). Compact Index open dataset: U.S. interstate health-profession licensure compacts (v0.1.0) [Data set]. {SITE_URL}/dataset/",
        "",
    ]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Build orchestration
# ---------------------------------------------------------------------------
def copy_static_assets() -> None:
    assets = DIST / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    for name in ("site.css", "checker.js", "nav.js", "funnel.js", "no-js.js", "checkout-thanks.js", "explore.js", "home-jobs.js", "favicon.svg", "og-default.png"):
        if name == "site.css":
            _mark_written(assets / name).write_bytes(_asset_output_bytes(name))
        else:
            shutil.copy2(STATIC_DIR / name, assets / name)
            _mark_written(assets / name)
    shutil.copy2(STATIC_DIR / "jobs" / "jobs-validity.js", assets / "jobs-validity.js")
    _mark_written(assets / "jobs-validity.js")
    shutil.copy2(STATIC_DIR / "jobs" / "remote-rn.js", assets / "remote-rn.js")
    _mark_written(assets / "remote-rn.js")
    thumbs_src = STATIC_DIR / "video-thumbs"
    if thumbs_src.is_dir():
        thumbs_dst = assets / "video-thumbs"
        thumbs_dst.mkdir(parents=True, exist_ok=True)
        for thumb in sorted(thumbs_src.glob("*.webp")):
            shutil.copy2(thumb, thumbs_dst / thumb.name)
            _mark_written(thumbs_dst / thumb.name)
    # V2-EDITORIAL-POLISH: self-hosted fonts, Playbook previews and information diagrams
    fonts_src = STATIC_DIR / "fonts"
    if fonts_src.is_dir():
        fonts_dst = assets / "fonts"
        fonts_dst.mkdir(parents=True, exist_ok=True)
        for font in sorted(fonts_src.glob("*.woff2")):
            shutil.copy2(font, fonts_dst / font.name)
            _mark_written(fonts_dst / font.name)
    images_src = STATIC_DIR / "images"
    if images_src.is_dir():
        images_dst = assets / "images"
        images_dst.mkdir(parents=True, exist_ok=True)
        for image in sorted(images_src.glob("*.webp")):
            shutil.copy2(image, images_dst / image.name)
            _mark_written(images_dst / image.name)
    diagrams_src = STATIC_DIR / "diagrams"
    if diagrams_src.is_dir():
        diagrams_dst = assets / "diagrams"
        diagrams_dst.mkdir(parents=True, exist_ok=True)
        for diagram in sorted(diagrams_src.glob("*.svg")):
            shutil.copy2(diagram, diagrams_dst / diagram.name)
            _mark_written(diagrams_dst / diagram.name)
    # Funnel beacon paths: lightweight same-origin 200 endpoints counted by
    # Cloudflare zone analytics (GET avoids the Pages 405 console error on POST).
    funnel_dir = DIST / "__funnel"
    funnel_dir.mkdir(parents=True, exist_ok=True)
    for name in ("pricing_view", "creem_checkout_click", "pricing_click", "checker_result"):
        _mark_written(funnel_dir / name).write_text("ok\n", encoding="utf-8", newline="\n")

def _max_date(dates) -> str | None:
    valid = [min(d, DATA_AS_OF) for d in dates if isinstance(d, str) and d]
    return max(valid) if valid else None


def _record_checked(rec: dict) -> str | None:
    return (rec.get("evidence") or {}).get("checked_at")


def _endorsement_checked(e: dict) -> str | None:
    # Unclamped verification date: a re-verified record may legitimately carry a
    # checked_at newer than the frozen data_as_of release date. Sitemap lastmod
    # still caps this through _max_date().
    ev = e.get("evidence") or {}
    fe = e.get("fee_evidence") or {}
    valid = [d for d in (ev.get("checked_at"), fe.get("checked_at")) if isinstance(d, str) and d]
    return max(valid) if valid else None


def page_lastmod_dates() -> dict[str, str]:
    """Per-page sitemap lastmod derived from the source data that feeds each page.

    Pages keep their lastmod when a build changes nothing they depend on; only pages
    whose underlying records were re-verified or changed move forward.
    """
    record_dates = [_record_checked(r) for r in RECORDS]
    endorsement_dates = [_endorsement_checked(e) for e in ENDORSEMENTS]
    change_dates = [c.get("checked_at") for c in CHANGES]
    compact_meta_dates = [
        d
        for c in COMPACTS
        for d in (c.get("checked_at"), (c.get("commission_fees") or {}).get("checked_at"))
    ]
    global_lastmod = _max_date(record_dates + endorsement_dates + change_dates + compact_meta_dates) or DATA_AS_OF
    dates: dict[str, str] = {
        "/": global_lastmod,
        "/compacts/": global_lastmod,
        "/states/": global_lastmod,
        "/tools/checker/": global_lastmod,
        "/dataset/": global_lastmod,
        "/method/": global_lastmod,
        "/brandpack/": DATA_AS_OF,
        "/terms/": DATA_AS_OF,
        "/changes/": _max_date(change_dates) or DATA_AS_OF,
    }
    for comp in COMPACTS:
        slug = comp["slug"]
        compact_dates = [_record_checked(r) for r in RECORDS if r["compact_slug"] == slug]
        compact_dates += [c.get("checked_at") for c in CHANGES if c.get("compact_slug") == slug]
        compact_dates.append(comp.get("checked_at"))
        compact_dates.append((comp.get("commission_fees") or {}).get("checked_at"))
        dates[f"/compacts/{slug}/"] = _max_date(compact_dates) or DATA_AS_OF
    for st in STATES:
        code = st["code"]
        state_dates = [_record_checked(r) for r in RECORDS if r["state_code"] == code]
        state_dates += [_endorsement_checked(e) for e in ENDORSEMENTS if e["state_code"] == code]
        dates[f"/states/{st['slug']}/"] = _max_date(state_dates) or DATA_AS_OF
    for comp in COMPACTS:
        slug = comp["slug"]
        for st in STATES:
            rec = RECORD_BY[(slug, st["code"])]
            detail_dates = [_record_checked(rec)]
            end = ENDORSEMENT_BY.get((slug, st["code"]))
            if end:
                detail_dates.append(_endorsement_checked(end))
            dates[f"/compacts/{slug}/{st['slug']}/"] = _max_date(detail_dates) or DATA_AS_OF
    ca_end = ENDORSEMENT_BY.get(("nlc", "CA"))
    guide_lastmod = _max_date([_endorsement_checked(ca_end) if ca_end else None]) or DATA_AS_OF
    dates["/pricing/"] = guide_lastmod
    dates["/guides/california-rn-endorsement/"] = guide_lastmod
    ny_end = ENDORSEMENT_BY.get(("nlc", "NY"))
    dates["/guides/new-york-rn-endorsement/"] = _max_date([_endorsement_checked(ny_end) if ny_end else None]) or DATA_AS_OF
    sw_comp = COMPACT_BY_SLUG.get("social-work")
    dates["/guides/social-work-compact-2027-timeline/"] = _max_date([sw_comp.get("checked_at") if sw_comp else None]) or DATA_AS_OF
    tx_end = ENDORSEMENT_BY.get(("counseling", "TX"))
    dates["/guides/texas-lpc-license-requirements/"] = _max_date([_endorsement_checked(tx_end) if tx_end else None]) or DATA_AS_OF
    il_end = ENDORSEMENT_BY.get(("nlc", "IL"))
    dates["/guides/illinois-rn-license-endorsement/"] = _max_date([_endorsement_checked(il_end) if il_end else None]) or DATA_AS_OF
    ma_end = ENDORSEMENT_BY.get(("nlc", "MA"))
    dates["/guides/massachusetts-rn-license-endorsement/"] = _max_date([_endorsement_checked(ma_end) if ma_end else None]) or DATA_AS_OF
    guide_date_keys = (
        "/guides/california-rn-endorsement/",
        "/guides/new-york-rn-endorsement/",
        "/guides/social-work-compact-2027-timeline/",
        "/guides/texas-lpc-license-requirements/",
        "/guides/illinois-rn-license-endorsement/",
        "/guides/massachusetts-rn-license-endorsement/",
    )
    dates["/guides/"] = _max_date([dates[k] for k in guide_date_keys]) or DATA_AS_OF
    # Pages whose rendered content was substantively edited after the data release
    # carry the actual edit date; untouched pages keep their data-derived lastmod.
    for path, updated in PAGE_CONTENT_UPDATES.items():
        if updated > dates.get(path, DATA_AS_OF):
            dates[path] = updated
    # Daily remote RN job pages are refreshed on every build. Their JSON-LD
    # dateModified uses the build UTC date, while sitemap.xml omits <lastmod>
    # for them (the live job snapshot changes independently of this build).
    if jobs_mode() != "off":
        dates[JOBS_PAGE_PATH] = BUILD_UTC_DATE
        for role_page in JOBS_ROLE_PAGES:
            dates[role_page["path"]] = BUILD_UTC_DATE
    return dates


def build() -> dict:
    _WRITTEN_OUTPUTS.clear()
    ASSET_HASH_CACHE.clear()
    DIST.mkdir(parents=True, exist_ok=True)
    SITEMAP_ENTRIES.clear()
    BUILD_STATS["html"] = 0
    copy_static_assets()
    export_stats = build_exports()
    lastmods = page_lastmod_dates()

    # Page counts are listed dynamically in main() from the same constants used here.
    write_page("/", page_home(), priority="1.0", changefreq="daily", lastmod=lastmods["/"])
    write_page("/compacts/", page_compacts_index(), priority="0.8", lastmod=lastmods["/compacts/"])
    for comp in COMPACTS:
        slug = comp["slug"]
        write_page(f"/compacts/{slug}/", page_compact(slug), priority="0.9", lastmod=lastmods[f"/compacts/{slug}/"])
    write_page("/states/", page_states_index(), priority="0.8", lastmod=lastmods["/states/"])
    for st in STATES:
        write_page(f"/states/{st['slug']}/", page_state(st), priority="0.7", lastmod=lastmods[f"/states/{st['slug']}/"])
    for comp in COMPACTS:
        slug = comp["slug"]
        for st in STATES:
            path = f"/compacts/{slug}/{st['slug']}/"
            write_page(path, page_detail(comp, st), priority="0.6", lastmod=lastmods[path])
    write_page("/tools/checker/", page_checker(), priority="0.8", lastmod=lastmods["/tools/checker/"])
    write_page("/changes/", page_changes(), priority="0.6", lastmod=lastmods["/changes/"])
    write_page("/pricing/", page_pricing(), priority="0.4", lastmod=lastmods["/pricing/"])
    guide_path = "/guides/california-rn-endorsement/"
    write_page(guide_path, page_guide_ca_rn(), priority="0.7", changefreq="weekly", lastmod=lastmods[guide_path])
    ny_guide_path = "/guides/new-york-rn-endorsement/"
    write_page(ny_guide_path, page_guide_ny_rn_endorsement(), priority="0.7", changefreq="weekly", lastmod=lastmods[ny_guide_path])
    sw_guide_path = "/guides/social-work-compact-2027-timeline/"
    write_page(sw_guide_path, page_guide_social_work_2027_timeline(), priority="0.7", changefreq="weekly", lastmod=lastmods[sw_guide_path])
    write_page("/guides/", page_guides_index(), priority="0.7", changefreq="weekly", lastmod=lastmods["/guides/"])
    tx_guide_path = "/guides/texas-lpc-license-requirements/"
    write_page(tx_guide_path, page_guide_texas_lpc_license_requirements(), priority="0.7", changefreq="weekly", lastmod=lastmods[tx_guide_path])
    il_guide_path = "/guides/illinois-rn-license-endorsement/"
    write_page(il_guide_path, page_guide_illinois_rn_license_endorsement(), priority="0.7", changefreq="weekly", lastmod=lastmods[il_guide_path])
    ma_guide_path = "/guides/massachusetts-rn-license-endorsement/"
    write_page(ma_guide_path, page_guide_massachusetts_rn_license_endorsement(), priority="0.7", changefreq="weekly", lastmod=lastmods[ma_guide_path])
    write_page("/dataset/", page_dataset(), priority="0.6", lastmod=lastmods["/dataset/"])
    write_page("/method/", page_method(), priority="0.4", lastmod=lastmods["/method/"])
    write_page("/brandpack/", page_brandpack(), priority="0.3", lastmod=lastmods["/brandpack/"])
    write_page("/terms/", page_terms(), priority="0.3", lastmod=lastmods["/terms/"])
    write_page("/thanks/", page_thanks(), priority="0.1", indexable=False)
    # M2 + Sprint 2B: jobs hub plus the three role-family subpages. Built only
    # in sample/live; all four are indexable and included in the sitemap.
    if jobs_mode() != "off":
        # Daily job pages omit <lastmod> in the sitemap: their live snapshot
        # changes independently of the static build date.
        write_page(JOBS_PAGE_PATH, page_remote_rn(), priority="0.5", changefreq="daily", lastmod=" ")
        for role_page in JOBS_ROLE_PAGES:
            write_page(role_page["path"], page_remote_rn_role(role_page), priority="0.4", changefreq="daily", lastmod=" ")
        # Wave 2 internal edge template: written directly (not write_page) so it
        # is excluded from sitemap.xml and HTML page counts.
        shell_rel = Path(JOB_SHELL_PATH.lstrip("/"))
        (DIST / shell_rel).parent.mkdir(parents=True, exist_ok=True)
        _mark_written(DIST / shell_rel).write_text(page_job_shell(), encoding="utf-8", newline="\n")
    write_page("/404.html", page_404(), indexable=False)

    # Machine-readable site files
    _mark_written(DIST / "changes" / "feed.xml").write_bytes(build_atom())
    _mark_written(DIST / "sitemap.xml").write_bytes(build_sitemap())
    _mark_written(DIST / "robots.txt").write_text(build_robots(), encoding="utf-8", newline="\n")
    _mark_written(DIST / "_headers").write_text(build_headers(), encoding="utf-8", newline="\n")
    _mark_written(DIST / "_routes.json").write_text(json.dumps(build_routes(), ensure_ascii=False, indent=1) + "\n",
                                      encoding="utf-8", newline="\n")
    _mark_written(DIST / "llms.txt").write_text(build_llms(), encoding="utf-8", newline="\n")
    _mark_written(DIST / "llms-full.txt").write_text(build_llms_full(), encoding="utf-8", newline="\n")
    # IndexNow ownership proof: plain-text key file at the root (public by design).
    _mark_written(DIST / "488156f249584bc58f30da2368bcb2d9.txt").write_text("488156f249584bc58f30da2368bcb2d9", encoding="utf-8", newline="\n")

    _prune_stale_outputs()
    stats = {
        "html_pages": BUILD_STATS["html"],
        "sitemap_urls": len(SITEMAP_ENTRIES),
        "feed_entries": len(CHANGES),
        "exports": export_stats,
        "assets": sorted(p.name for p in (DIST / "assets").iterdir() if p.is_file()),
        "routes": build_routes(),
    }
    return stats


def release_build_requested() -> bool:
    """Production release builds must pass the strict commerce gate."""
    return os.environ.get("COMPACT_RELEASE_BUILD", "").strip().lower() in ("1", "true", "yes", "production")


def main() -> int:
    release = release_build_requested()
    gate = None
    if release:
        from tools import production_commerce_gate as gate  # local import: only release builds need it
        config_errors = gate.check_release_config(SITE, os.environ)
        if config_errors:
            print("RELEASE COMMERCE GATE FAILED (pre-build); refusing to build production release:", file=sys.stderr)
            for err in config_errors:
                print(" - " + err, file=sys.stderr)
            return 2
    stats = build()
    if release:
        result = gate.check_release_dist(DIST)
        if not result["ok"]:
            print("RELEASE COMMERCE GATE FAILED (post-build); refusing to release this build:", file=sys.stderr)
            for err in result["errors"]:
                print(" - " + err, file=sys.stderr)
            return 3
        mode_errors = gate.check_release_mode(DIST, jobs_mode())
        if mode_errors:
            print("RELEASE MODE GATE FAILED (post-build); refusing to release this build:", file=sys.stderr)
            for err in mode_errors:
                print(" - " + err, file=sys.stderr)
            return 4
        print(f"Release commerce gate: PASS (approved $39 Playbook checkout present; no $19 / disabled fallback; jobs.mode={jobs_mode()})")
    print("Compact Index static build complete")
    print(f"Output: {DIST}")
    breakdown = [
        ("home", 1),
        ("compacts index", 1),
        ("compact pages", len(COMPACTS)),
        ("states index", 1),
        ("state pages", len(STATES)),
        ("detail pages", len(COMPACTS) * len(STATES)),
        ("checker", 1),
        ("changes", 1),
        ("pricing", 1),
        ("guides hub", 1),
        ("guides", 6),
        ("dataset", 1),
        ("method", 1),
        ("brandpack", 1),
        ("terms", 1),
        ("thanks", 1),
    ]
    if jobs_mode() != "off":
        breakdown.append(("jobs pages", 1 + len(JOBS_ROLE_PAGES)))
    breakdown.append(("404", 1))
    breakdown_total = sum(count for _name, count in breakdown)
    breakdown_text = ", ".join(f"{name} {count}" for name, count in breakdown)
    print(f"HTML pages: {stats['html_pages']} ({breakdown_text})" + (
        "" if breakdown_total == stats["html_pages"] else f" [breakdown total {breakdown_total}]"
    ))
    print(f"Sitemap URLs: {stats['sitemap_urls']}")
    print(f"Atom feed entries: {stats['feed_entries']}")
    print("Assets: " + ", ".join(stats["assets"]))
    print("Data exports: " + ", ".join(f"{k} ({v} bytes)" for k, v in stats["exports"].items()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
