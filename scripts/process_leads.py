#!/usr/bin/env python3
"""Filter new Meta candidates and maintain an unlimited published lead history."""
from __future__ import annotations

import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

ROOT = Path(__file__).resolve().parents[1]
RAW_DATA = ROOT / "data" / ".Meta_Scout_raw.json"
DATA = ROOT / "data" / "Meta_Scout.json"
ALLOWED_HOSTS = {
    "facebook.com", "www.facebook.com", "instagram.com", "www.instagram.com",
    "threads.com", "www.threads.com", "threads.net", "www.threads.net",
}

# Only reject clear disqualifiers. Avoid broad words such as "studio" or
# "closed", which can appear in legitimate client briefs.
EXCLUDED_PHRASES = (
    "commissions open", "commissions are open", "giveaway", "giveaways",
    "contest", "contests", "unpaid", "volunteer", "for exposure",
    "position has been filled", "no longer hiring", "applications are closed",
    "applications closed", "call is closed", "closed call",
    "not accepting applications", "not accepting submissions",
    "logo design", "graphic design", "ui/ux", "marketing", "tattoo", "vtuber",
)
EXCLUDED_PATTERNS = tuple(re.compile(p, re.I) for p in (
    r"\b(?:studio|agency|corporate)\s+(?:self[- ]promo|portfolio|showcase)\b",
    r"\b(?:artist|illustrator)\s+(?:commissions|slots)\s+(?:are\s+)?open\b",
))

# A request for pricing/rates is treated as a potential paid commission,
# not as proof of a confirmed payment. The published budget remains null
# unless a concrete amount is supplied.
PAID_CUES = (
    "paid", "payment", "paying", "budget", "usd", "eur", "gbp", "cad",
    "aud", "commission fee", "rate", "rates", "pricing", "price",
    "per illustration", "per character", "will pay", "payment plan",
    "funded", "commission info", "commission details", "commission sheet",
    "commission sheets", "send your portfolio and price",
)
HIRING_PATTERNS = tuple(re.compile(p, re.I) for p in (
    r"\b(?:hiring|hire)\b",
    r"\blooking for\s+(?:an?\s+)?(?:artist|artists|illustrator|illustrators|painter|designer|character designer|cover artist)\b",
    r"\bseeking\s+(?:an?\s+)?(?:artist|artists|illustrator|illustrators|painter|designer|character designer|cover artist)\b",
    r"\bneed\s+(?:an?\s+)?(?:artist|illustrator|painter|designer)\b",
    r"\b(?:artist|illustrator|painter|designer)\s+wanted\b",
    r"\bwanted:\s*(?:an?\s+)?(?:artist|illustrator|painter|designer|book cover)\b",
    r"\b(?:looking to commission|commission(?:ing)?\s+(?:an?\s+)?(?:artist|artists|artwork|illustrations?))\b",
    r"\bcommission\s+(?:two|three|\d+)\s+artists?\b",
    r"\bopen call\s+for\s+(?:artists|illustrators|creatives)\b",
    r"\bartist\s+(?:applications|applicants)\b",
    r"\b(?:artist|illustrator)\s+to\s+(?:create|design|draw|illustrate)\b",
    r"\banyone\s+(?:is\s+)?welcome\s+to\s+apply\b",
))
CURRENCY = re.compile(
    r"(?i)(?:\$|€|£|\b(?:USD|EUR|GBP|CAD|AUD)\b)\s*([0-9][0-9,]*(?:\.\d{1,2})?)"
)


def text_of(row: dict) -> str:
    return " ".join(
        str(row.get(k) or "")
        for k in ("title", "content", "raw_text", "post_text", "description")
    ).lower()


def valid_url(value: object) -> bool:
    if not isinstance(value, str):
        return False
    try:
        parts = urlsplit(value.strip())
        return (
            parts.scheme == "https"
            and parts.hostname in ALLOWED_HOSTS
            and bool(parts.path)
        )
    except ValueError:
        return False


def normalize_url(value: str) -> str:
    parts = urlsplit(value.strip())
    return urlunsplit((
        parts.scheme.lower(), (parts.hostname or "").lower(),
        parts.path.rstrip("/"), parts.query, "",
    ))


def is_recent(value: object, now: datetime) -> bool:
    if not isinstance(value, str):
        return False
    try:
        date = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if date.tzinfo is None:
            date = date.replace(tzinfo=timezone.utc)
        date = date.astimezone(timezone.utc)
        return now - timedelta(days=30) <= date <= now + timedelta(hours=24)
    except (ValueError, TypeError):
        return False


def has_hiring_intent(text: str) -> bool:
    return any(pattern.search(text) for pattern in HIRING_PATTERNS)


def has_paid_evidence(row: dict, text: str) -> bool:
    budget = row.get("budget")
    if isinstance(budget, (int, float)) and not isinstance(budget, bool) and budget > 0:
        return True
    if isinstance(budget, str) and (
        CURRENCY.search(budget) or re.fullmatch(r"\s*[0-9][0-9,]*(?:\.\d{1,2})?\s*", budget)
    ):
        return True
    return any(cue in text for cue in PAID_CUES)


def is_excluded(text: str) -> bool:
    return (
        any(phrase in text for phrase in EXCLUDED_PHRASES)
        or any(pattern.search(text) for pattern in EXCLUDED_PATTERNS)
    )


def normalize_budget(value: object):
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value if value > 0 else None
    source = str(value or "")
    match = CURRENCY.search(source)
    if not match:
        bare = re.fullmatch(r"\s*([0-9][0-9,]*(?:\.\d{1,2})?)\s*", source)
        match = bare
    if not match:
        return None
    try:
        amount = match.group(1).replace(",", "")
        return float(amount) if "." in amount else int(amount)
    except ValueError:
        return None


def clean_record(row: dict) -> dict | None:
    url = row.get("url")
    cleaned = {
        "post_id": row.get("post_id"),
        "platform": "meta",
        "source": row.get("source"),
        "author": row.get("author"),
        "title": str(row.get("title") or "").strip(),
        "content": str(
            row.get("content") or row.get("raw_text") or row.get("post_text") or ""
        ).strip(),
        "url": str(url).strip() if isinstance(url, str) else "",
        "budget": normalize_budget(row.get("budget")),
        "created_at": row.get("created_at"),
    }
    required = ("post_id", "source", "author", "title", "content", "url", "created_at")
    if not all(cleaned.get(key) for key in required) or not valid_url(cleaned["url"]):
        return None
    return cleaned


def process(rows: list, now: datetime, previous: list | None = None) -> tuple[list, dict]:
    # Retain prior history even after leads pass the 30-day discovery window.
    history = []
    seen = set()
    for row in previous or []:
        if not isinstance(row, dict):
            continue
        cleaned = clean_record(row)
        if cleaned:
            key = normalize_url(cleaned["url"])
            if key not in seen:
                seen.add(key)
                history.append(cleaned)

    new_leads = []
    counts = {
        "input": len(rows), "invalid_url": 0, "old_or_invalid_date": 0,
        "excluded": 0, "no_hiring_intent": 0, "no_paid_evidence": 0,
        "duplicates": 0, "invalid_record": 0,
        "new_kept": 0, "history_before": len(history),
    }
    for row in rows:
        if not isinstance(row, dict):
            counts["invalid_record"] += 1
            continue
        url = row.get("url")
        if not valid_url(url):
            counts["invalid_url"] += 1
            continue
        key = normalize_url(url)
        if key in seen:
            counts["duplicates"] += 1
            continue
        if not is_recent(row.get("created_at"), now):
            counts["old_or_invalid_date"] += 1
            continue
        text = text_of(row)
        if is_excluded(text):
            counts["excluded"] += 1
            continue
        if not has_hiring_intent(text):
            counts["no_hiring_intent"] += 1
            continue
        if not has_paid_evidence(row, text):
            counts["no_paid_evidence"] += 1
            continue
        cleaned = clean_record(row)
        if not cleaned:
            counts["invalid_record"] += 1
            continue
        seen.add(key)
        new_leads.append(cleaned)

    # No cap: append every new eligible lead to the full historical JSON.
    combined = new_leads + history
    combined.sort(key=lambda item: item["created_at"], reverse=True)
    counts["new_kept"] = len(new_leads)
    counts["total_published"] = len(combined)
    return combined, counts


def main() -> int:
    try:
        raw = json.loads(RAW_DATA.read_text(encoding="utf-8"))
        if not isinstance(raw, list):
            raise ValueError("Expected the Drive snapshot to be a JSON array.")
        previous = []
        if DATA.exists():
            existing = json.loads(DATA.read_text(encoding="utf-8"))
            if not isinstance(existing, list):
                raise ValueError("Expected the published lead history to be a JSON array.")
            previous = existing
        filtered, counts = process(raw, datetime.now(timezone.utc), previous)
        print(f"Lead filtering report: {json.dumps(counts, sort_keys=True)}")
        if not filtered:
            print("No eligible leads and no existing history; nothing to publish.")
            return 2
        content = json.dumps(filtered, ensure_ascii=False, indent=2) + "\n"
        if DATA.exists() and DATA.read_text(encoding="utf-8") == content:
            print("No history changes to publish.")
            return 0
        DATA.write_text(content, encoding="utf-8")
        print(f"Published {counts['new_kept']} new leads; total history: {counts['total_published']}.")
        return 0
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
