#!/usr/bin/env python3
"""Filter new Meta candidates and maintain an unlimited published lead history."""
from __future__ import annotations

import json
import math
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlsplit, urlunsplit

ROOT = Path(__file__).resolve().parents[1]
RAW_DATA = ROOT / "data" / ".Meta_Scout_raw.json"
DATA = ROOT / "data" / "Meta_Scout.json"
PLATFORM_HOSTS = {
    "facebook.com": "Facebook", "www.facebook.com": "Facebook",
    "m.facebook.com": "Facebook", "web.facebook.com": "Facebook",
    "instagram.com": "Instagram", "www.instagram.com": "Instagram",
    "threads.com": "Threads", "www.threads.com": "Threads",
    "threads.net": "Threads", "www.threads.net": "Threads",
}

# The Drive file's created_at values are 16 hours late (UTC+8 and UTC-8 mixed up).
SOURCE_SHIFT = timedelta(hours=16)
CODE_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
CODE_EPOCH_MS = 1314220021721


def phrase_pattern(phrases: tuple) -> re.Pattern:
    """Match any phrase as whole words, so "rate" does not match "generated"."""
    return re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, phrases)) + r")(?!\w)", re.I)


# Only reject clear disqualifiers. Avoid broad words such as "studio" or
# "closed", which can appear in legitimate client briefs.
EXCLUDED_PHRASES = (
    "commissions open", "commissions are open", "giveaway", "giveaways",
    "contest", "contests", "unpaid", "volunteer", "for exposure",
    "position has been filled", "no longer hiring", "applications are closed",
    "applications closed", "call is closed", "closed call",
    "not accepting applications", "not accepting submissions",
    "royalty share", "revenue share", "profit share", "no guaranteed earnings",
    "tattoo", "tattoos", "vtuber", "vtubers",
)
EXCLUDED = phrase_pattern(EXCLUDED_PHRASES)
# Job types we do not want. These only disqualify a post when they are what is
# being hired for, not when a brief merely mentions them.
OFF_TOPIC = (
    r"(?:logo design(?:er)?|graphic design(?:er)?|ui/ux|"
    r"marketing (?:manager|specialist|assistant|agency|intern|job|role|position))s?\b"
)
OFF_TOPIC_TITLE = re.compile(r"\b" + OFF_TOPIC, re.I)
EXCLUDED_PATTERNS = tuple(re.compile(p, re.I) for p in (
    r"\b(?:studio|agency|corporate)\s+(?:self[- ]promo|portfolio|showcase)\b",
    r"\b(?:artist|illustrator)\s+(?:commissions|slots)\s+(?:are\s+)?open\b",
    r"\b(?:hiring|hire|looking for|seeking|need|needs|wanted:?)\s+(?:an?\s+)?(?:[\w-]+\s+){0,2}" + OFF_TOPIC,
))

# Signs that money is involved. A clear request for art does not need one, but
# vague calls and posts that hint at being unpaid do. The published budget stays
# "unknown" unless a concrete amount is supplied.
PAID_CUES = (
    "paid", "payment", "payments", "pays", "paying", "budget", "budgets", "usd", "eur", "gbp", "cad",
    "aud", "commission fee", "rate", "rates", "pricing", "price", "prices",
    "per illustration", "per character", "will pay", "payment plan",
    "funded", "commission info", "commission details", "commission sheet",
    "commission sheets", "send your portfolio and price",
)
PAID = phrase_pattern(PAID_CUES)
# Removed before looking for paid cues, so "no upfront payment" is not evidence.
NEGATED_PAY = re.compile(
    r"\b(?:no|not|non|without|isn't|isn’t|cannot|can't|can’t|rather than|instead of)[\s-]+(?:(?:an?|any|be|offer|offering|upfront|up-front|monetary)\s+)*"
    r"(?:paid|pay|paying|payments?|budget(?!\s+(?:limit|cap|yet|set|in mind)))\b", re.I)
# Usually unpaid, but acceptable when the post also shows evidence of pay.
UNPAID_HINTS = re.compile(
    r"(?<!asking )\bfor free\b|\bfree of charge\b|\bpro bono\b|\bpassion project\b|\bart trades?\b|"
    r"\bcreative collaboration\b|\bcollab\b|\bexposure\b|\bin exchange\b|\bcash (?:awards?|prizes?)\b|"
    r"\b(?:entry|submission) fees?\b", re.I)
# Words allowed between "looking for a" and the role ("freelance Pokémon card").
# The excluded ones change the meaning, as in "looking for work as an illustrator"
# or "looking for a tattoo artist".
DESCRIBER = (
    r"(?!(?:work|jobs?|gigs?|clients?|commissions?|projects?|opportunit(?:y|ies)|feedback|advice|"
    r"other|fellow|as|from|with|for|by|and|to|of|"
    r"tattoo|makeup|make-up|nail|hair|lash|recording|music|musical|voice|vocal|rap)\b)[\w'’/-]+,?"
)
ROLE = (
    r"(?:artists?|illustrators?|painters?|(?:character|cover|card|creature|concept)\s+designers?)\b"
    r"(?!\s+(?:friends|mutuals|moots|jobs?|work)\b)"
)
REQUEST_PATTERNS = tuple(re.compile(p, re.I) for p in (
    r"\b(?:want|wants|wanting|looking|need|needs|ready|like|love|hoping|wish)\s+to\s+(?:hire|commission)\b",
    rf"\b(?:looking for|seeking|searching for|in search of|needs?|needed:?)\s+(?:an?\s+|some\s+)?(?:{DESCRIBER}\s+){{0,4}}{ROLE}",
    r"\b(?:looking for|seeking|needs?)\s+(?:an?\s+)?designers?\b",
    r"\b(?:looking for|seeking|needs?|want|pay|paying)\s+(?:someone|somebody|anyone)\s+(?:[\w'’-]+\s+){0,4}?to\s+(?:draw|paint|illustrate|design|sketch)\b",
    r"\b(?:artist|illustrator|painter|designer)s?\s+(?:wanted|needed)\b",
    r"\bwanted:\s*(?:an?\s+)?(?:artist|illustrator|painter|designer|book cover)\b",
))
HIRING_PATTERNS = REQUEST_PATTERNS + tuple(re.compile(p, re.I) for p in (
    # "Artist for hire" and "hire me" are artists advertising themselves.
    r"\bhiring\b|(?<!for )\bhire\b(?!\s+me\b)",
    r"\b(?:looking to commission|commission(?:ing)?\s+(?:an?\s+)?(?:artist|artists|artwork|illustrations?))\b",
    r"\bcommission\s+(?:two|three|\d+)\s+artists?\b",
    r"\bopen call\s+for\s+(?:artists|illustrators|creatives)\b",
    r"\bartist\s+(?:applications|applicants)\b",
    r"\b(?:artist|illustrator)\s+to\s+(?:create|design|draw|illustrate)\b",
    r"\banyone\s+(?:is\s+)?welcome\s+to\s+apply\b",
))
# Direct requests, clear enough to accept without any mention of pay. Open calls,
# general applications and talk about hiring are left out on purpose.
CLEAR_REQUESTS = tuple(re.compile(p, re.I) for p in (
    r"\bhiring\b",
    r"\bcommission\s+(?:two|three|\d+)\s+artists?\b",
)) + REQUEST_PATTERNS
ART_WORDS = re.compile(
    r"\b(?:artists?|artworks?|art|illustrat\w+|paint(?:er|ers|ing|ings)|draw(?:ing|ings)?|"
    r"(?:character|cover|card|creature|concept)\s+design\w*)\b", re.I)
NUMBER = r"(?:[0-9]{1,3}(?:[.,][0-9]{3})+(?![0-9])|[0-9]+)(?:[.,][0-9]{1,2}(?![0-9]))?\s?k?(?![\w])"
RANGE = rf"({NUMBER})(?:\s*(?:-|–|—|to)\s*(?:[A-Z]{{0,2}}[$€£]\s*)?({NUMBER}))?"
CODE = r"USD|EUR|GBP|CAD|AUD"
# The currency may come before the amount ("$50", "EUR 20") or after ("20 EUR").
MONEY_BEFORE = re.compile(rf"(?<![A-Z])(US\$|CA?\$|AU?\$|[$€£]|(?:{CODE})\s*[$€£]?)\s*{RANGE}(?:\s*({CODE})\b)?", re.I)
MONEY_AFTER = re.compile(rf"(?<![\w.,]){RANGE}\s*({CODE}|[€£])(?!\w)", re.I)
BARE_NUMBER = re.compile(rf"\s*({NUMBER})\s*", re.I)
SYMBOLS = {
    "$": "$", "US$": "$", "USD": "$", "€": "€", "EUR": "€", "£": "£", "GBP": "£",
    "C$": "C$", "CA$": "C$", "CAD": "C$", "A$": "A$", "AU$": "A$", "AUD": "A$",
}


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
            and parts.hostname in PLATFORM_HOSTS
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


def lead_key(value: str) -> str:
    """Identify a post regardless of host variant or tracking parameters."""
    code = post_code_from_url(value.strip())
    return f"{platform_from_url(value.strip())}-{code}" if code else normalize_url(value)


def parse_time(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        date = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        if date.tzinfo is None:
            date = date.replace(tzinfo=timezone.utc)
        return date.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        return None


def format_time(value: datetime) -> str:
    return value.strftime("%Y-%m-%dT%H:%M:%SZ")


def time_from_post_code(url: object) -> datetime | None:
    """Read the creation time that Instagram and Threads encode in post codes."""
    if not valid_url(url) or platform_from_url(url.strip()) == "Facebook":
        return None
    code = post_code_from_url(url.strip())
    if not code or len(code) != 11:
        return None
    media_id = 0
    for char in code:
        media_id = media_id * 64 + CODE_ALPHABET.index(char)
    return datetime.fromtimestamp(((media_id >> 23) + CODE_EPOCH_MS) / 1000, timezone.utc)


def source_shift(row: dict) -> timedelta | None:
    """Return how late this row's created_at is, or None if it cannot be checked."""
    created, actual = parse_time(row.get("created_at")), time_from_post_code(row.get("url"))
    if created is None or actual is None:
        return None
    # A post can be published somewhat after its code was made, never before.
    late = created - actual >= SOURCE_SHIFT - timedelta(minutes=1)
    return SOURCE_SHIFT if late else timedelta(0)


def correct_times(rows: list) -> list:
    """Return rows with the Drive file's 16-hour created_at error removed.

    Instagram and Threads rows are checked one by one, so this stops correcting
    once the source is fixed. Facebook codes hold no time, so those rows follow
    the newest checkable row in the same file, or the known error without one.
    """
    checked = [
        (time_from_post_code(row["url"]), shift)
        for row in rows
        if isinstance(row, dict) and (shift := source_shift(row)) is not None
    ]
    default = max(checked)[1] if checked else SOURCE_SHIFT
    corrected = []
    for row in rows:
        created = parse_time(row.get("created_at")) if isinstance(row, dict) else None
        if created is not None:
            shift = source_shift(row)
            row = {**row, "created_at": format_time(created - (default if shift is None else shift))}
        corrected.append(row)
    return corrected


def is_recent(value: object, now: datetime) -> bool:
    date = parse_time(value)
    return date is not None and now - timedelta(days=30) <= date <= now


def has_hiring_intent(text: str) -> bool:
    return any(pattern.search(text) for pattern in HIRING_PATTERNS)


def has_paid_evidence(row: dict, text: str) -> bool:
    if normalize_budget(row.get("budget")) != "unknown":
        return True
    return bool(PAID.search(NEGATED_PAY.sub(" ", text)))


def is_acceptable_offer(row: dict, text: str) -> bool:
    """Accept posts with evidence of pay, or clear art requests with no unpaid hint."""
    if has_paid_evidence(row, text):
        return True
    if NEGATED_PAY.search(text) or UNPAID_HINTS.search(text):
        return False
    return bool(
        ART_WORDS.search(text) and any(pattern.search(text) for pattern in CLEAR_REQUESTS)
    )


def is_excluded(row: dict, text: str) -> bool:
    return bool(
        EXCLUDED.search(text)
        or OFF_TOPIC_TITLE.search(str(row.get("title") or ""))
        or any(pattern.search(text) for pattern in EXCLUDED_PATTERNS)
    )


def parse_amount(value: str) -> float:
    """Parse "1,500", "1.500", "12.50" or "1.5k"."""
    value = value.strip().lower()
    thousands = value.endswith("k")
    value = value.rstrip("k ")
    value = re.sub(r"[.,](?=[0-9]{3}(?![0-9]))", "", value).replace(",", ".")
    return float(value) * (1000 if thousands else 1)


def format_amount(symbol: str, amount: float) -> str:
    if not math.isfinite(amount) or round(amount, 2) <= 0:
        return "unknown"
    return symbol + f"{amount:.2f}".removesuffix(".00")


def normalize_budget(value: object) -> str:
    """Return the text budget the Scout app requires, such as "$50" or "unknown".

    A range is published as its lower bound.
    """
    if isinstance(value, bool) or value is None:
        return "unknown"
    if isinstance(value, (int, float)):
        # Numeric source values carry no currency; the app expects a symbol.
        return format_amount("$", value)
    source = str(value)
    if match := MONEY_BEFORE.search(source):
        prefix, low, high, suffix = match.groups()
        currency = prefix.upper().rstrip()
        if currency[:3] in SYMBOLS:  # "CAD $50" and "US$50"
            currency = currency[:3]
        if currency == "$" and suffix:  # "$50 CAD"
            currency = suffix.upper()
    elif match := MONEY_AFTER.search(source):
        low, high, suffix = match.groups()
        currency = suffix.upper()
    elif match := BARE_NUMBER.fullmatch(source):
        low, high, currency = match.group(1), None, "$"
    else:
        return "unknown"
    amount = parse_amount(low)
    if high and high.lower().endswith("k") and not low.lower().endswith("k") and amount < 1000:
        amount *= 1000  # "$5-10k"
    return format_amount(SYMBOLS[currency], amount)


def platform_from_url(value: str) -> str | None:
    return PLATFORM_HOSTS.get((urlsplit(value).hostname or "").lower())


def post_code_from_url(value: str) -> str | None:
    """Extract the post code from a supported post URL; None for other pages."""
    parts = urlsplit(value)
    path = parts.path.rstrip("/")
    platform = platform_from_url(value)
    if platform == "Threads":
        match = re.search(r"/(?:post|t)/([\w-]+)", path)
    elif platform == "Instagram":
        match = re.search(r"/(?:p|reel|reels|tv)/([\w-]+)", path)
    else:
        query = parse_qs(parts.query)
        for key in ("story_fbid", "fbid", "multi_permalinks"):
            if query.get(key):
                return query[key][0]
        if path == "/watch" and query.get("v"):
            return query["v"][0]
        # /posts/ and /videos/ may carry a readable slug before the post code.
        match = (
            re.search(r"/(?:posts|videos)/(?:[^/]+/)?(pfbid\w+|[0-9]+)$", path)
            or re.search(r"/(?:permalink|reel)/([0-9]+)", path)
            or re.search(r"/share/(?:[prv]/)?(\w{6,})$", path)
        )
    return match.group(1) if match else None


def quality_for_record(content: str, budget: str) -> str:
    """Assign one of the app's supported labels using completeness signals."""
    if budget != "unknown" and len(content) >= 120:
        return "High Quality"
    if len(content) >= 60:
        return "Medium"
    return "Low"


def clean_record(row: dict) -> dict | None:
    url = row.get("url")
    clean_url = str(url).strip() if isinstance(url, str) else ""
    if not valid_url(clean_url):
        return None
    platform = platform_from_url(clean_url)
    post_code = post_code_from_url(clean_url)
    if not platform or not post_code:
        return None

    title = str(row.get("title") or "").strip()
    content = str(
        row.get("content") or row.get("raw_text") or row.get("post_text") or ""
    ).strip()
    budget = normalize_budget(row.get("budget"))
    cleaned = {
        "post_id": f"{platform}-{post_code}",
        "platform": platform,
        "source": row.get("source"),
        "author": row.get("author"),
        "title": title,
        "content": content,
        "url": clean_url,
        "budget": budget,
        "quality": quality_for_record(content, budget),
        "created_at": row.get("created_at"),
    }
    required = ("post_id", "platform", "source", "author", "title", "content", "url", "budget", "quality", "created_at")
    if not all(cleaned.get(key) for key in required):
        return None
    return cleaned


def process(rows: list, now: datetime, previous: list | None = None) -> tuple[list, dict]:
    # Retain prior history even after leads pass the 30-day discovery window.
    # A record that no longer cleans is kept as it was, never silently deleted.
    history = []
    seen = set()
    unclean_history = 0
    for row in previous or []:
        cleaned = clean_record(row) if isinstance(row, dict) else None
        if cleaned is None:
            unclean_history += 1
            history.append(row)
            if isinstance(row, dict) and valid_url(row.get("url")):
                seen.add(lead_key(row["url"]))
            continue
        key = lead_key(cleaned["url"])
        if key not in seen:
            seen.add(key)
            history.append(cleaned)

    new_leads = []
    counts = {
        "input": len(rows), "invalid_url": 0, "old_or_invalid_date": 0,
        "excluded": 0, "no_hiring_intent": 0, "unpaid_or_unclear": 0,
        "duplicates": 0, "invalid_record": 0,
        "new_kept": 0, "history_before": len(history),
        "history_unclean": unclean_history,
    }
    for row in correct_times(rows):
        if not isinstance(row, dict):
            counts["invalid_record"] += 1
            continue
        url = row.get("url")
        if not valid_url(url):
            counts["invalid_url"] += 1
            continue
        key = lead_key(url)
        if key in seen:
            counts["duplicates"] += 1
            continue
        if not is_recent(row.get("created_at"), now):
            counts["old_or_invalid_date"] += 1
            continue
        text = text_of(row)
        if is_excluded(row, text):
            counts["excluded"] += 1
            continue
        if not has_hiring_intent(text):
            counts["no_hiring_intent"] += 1
            continue
        if not is_acceptable_offer(row, text):
            counts["unpaid_or_unclear"] += 1
            continue
        cleaned = clean_record(row)
        if not cleaned:
            counts["invalid_record"] += 1
            continue
        seen.add(key)
        new_leads.append(cleaned)

    # No cap: append every new eligible lead to the full historical JSON.
    combined = new_leads + history
    combined.sort(
        key=lambda item: str(item.get("created_at") or "") if isinstance(item, dict) else "",
        reverse=True,
    )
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
        if counts["history_unclean"]:
            print(f"WARNING: kept {counts['history_unclean']} old records the app may reject.")
        if not filtered:
            print("No eligible leads and no existing history; nothing to publish.")
            return 2
        content = json.dumps(filtered, ensure_ascii=False, indent=2) + "\n"
        if DATA.exists() and DATA.read_text(encoding="utf-8") == content:
            print("No history changes to publish.")
            return 0
        temp_path = DATA.with_suffix(".json.tmp")
        temp_path.write_text(content, encoding="utf-8")
        os.replace(temp_path, DATA)
        print(f"Published {counts['new_kept']} new leads; total history: {counts['total_published']}.")
        return 0
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
