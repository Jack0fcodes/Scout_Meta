#!/usr/bin/env python3
"""Fetch recent publicly shared candidate batches from Google Drive.

Authentication:
  Set GOOGLE_DRIVE_API_KEY to an API key restricted to the Google Drive API.
  The Scout_Meta folder and its JSON file must be shared as
  "Anyone with the link" / Viewer.

Run from the repository root:
  pip install -r requirements.txt
  python scripts/fetch_drive.py

Each scan uploads its new candidates as Meta_Scout_<UTC time>.json (plain
Meta_Scout.json also works). Every batch from the last few days is read, because
several scans can finish between two syncs. Already published posts are removed
later by process_leads.py. An unreadable batch is skipped with a warning, and the
previous local snapshot is only replaced when at least one batch is valid.
"""
from __future__ import annotations

import json
import os
import re
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaIoBaseDownload

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "data" / ".Meta_Scout_raw.json"
FOLDER_ID = "1wRTPU_M6t0Kre0PekC0fua0AzYh2P0ms"
# Matches Meta_Scout.json and Meta_Scout_2027-01-02T1014Z.json, not Meta_Scout_seen.json.
BATCH_NAME = re.compile(r"Meta_Scout(?:_\d[\w-]*)?(?: ?\(\d+\))?\.json")
BATCH_WINDOW = timedelta(days=3)


def get_drive_service():
    api_key = os.environ.get("GOOGLE_DRIVE_API_KEY")
    if not api_key:
        raise RuntimeError(
            "Missing GOOGLE_DRIVE_API_KEY. Add it as a GitHub Actions secret."
        )
    return build(
        "drive",
        "v3",
        developerKey=api_key,
        cache_discovery=False,
    )


def select_batches(files: list[dict[str, Any]], now: datetime) -> list[dict[str, Any]]:
    """Pick the newest batch plus every other batch inside the window, newest first."""
    batches = sorted(
        (item for item in files if BATCH_NAME.fullmatch(item["name"])),
        key=lambda item: item["modifiedTime"],
        reverse=True,
    )
    oldest = (now - BATCH_WINDOW).strftime("%Y-%m-%dT%H:%M:%SZ")
    return batches[:1] + [item for item in batches[1:] if item["modifiedTime"] >= oldest]


def find_batches(service) -> list[dict[str, Any]]:
    query = (
        f"name contains 'Meta_Scout' and '{FOLDER_ID}' in parents and trashed = false"
    )
    response = (
        service.files()
        .list(
            q=query,
            orderBy="modifiedTime desc",
            pageSize=1000,
            fields="files(id,name,mimeType,modifiedTime,size)",
        )
        .execute()
    )
    batches = select_batches(response.get("files", []), datetime.now(timezone.utc))
    if not batches:
        raise RuntimeError(
            "No publicly accessible Meta_Scout batch found in Scout_Meta. "
            "Check that the folder is shared as Anyone with the link / Viewer "
            "and that the file is inside that folder."
        )
    return batches


def download_bytes(service, file_id: str) -> bytes:
    request = service.files().get_media(fileId=file_id)
    with tempfile.SpooledTemporaryFile(max_size=8 * 1024 * 1024) as output:
        downloader = MediaIoBaseDownload(output, request)
        done = False
        while not done:
            _, done = downloader.next_chunk()
        output.seek(0)
        return output.read()


def parse_batch(raw: bytes) -> list:
    if not raw.strip():
        raise RuntimeError("the file is empty")
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"not valid UTF-8 JSON: {exc}") from exc
    if not isinstance(data, list):
        raise RuntimeError("expected a JSON array at the top level")
    return data


def read_batches(service, batches: list[dict[str, Any]]) -> list:
    """Combine all readable batches; fail only when none can be read."""
    rows: list = []
    readable = 0
    for batch in batches:
        label = f"{batch['name']} (modified {batch['modifiedTime']})"
        try:
            data = parse_batch(download_bytes(service, batch["id"]))
        except (HttpError, RuntimeError, OSError) as exc:
            print(f"WARNING: skipped {label}: {exc}", file=sys.stderr)
            continue
        readable += 1
        rows.extend(data)
        print(f"Read {len(data)} candidates from {label}")
    if not readable:
        raise RuntimeError("No readable batch; keeping the previous snapshot.")
    return rows


def main() -> int:
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    try:
        service = get_drive_service()
        rows = read_batches(service, find_batches(service))
        temp_path = OUTPUT.with_suffix(".json.tmp")
        temp_path.write_text(
            json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        temp_path.replace(OUTPUT)
        print(f"Fetch successful: {len(rows)} candidates.")
        return 0
    except (HttpError, RuntimeError, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
