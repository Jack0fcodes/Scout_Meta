#!/usr/bin/env python3
"""Fetch the newest publicly shared Meta_Scout.json from Google Drive.

Authentication:
  Set GOOGLE_DRIVE_API_KEY to an API key restricted to the Google Drive API.
  The Scout_Meta folder and its JSON file must be shared as
  "Anyone with the link" / Viewer.

Run from the repository root:
  pip install -r requirements.txt
  python scripts/fetch_drive.py

The script discovers the newest matching file on every run, so it does not
depend on a permanent Drive file ID. It never overwrites the previous local
snapshot unless the downloaded content passes JSON validation.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any

from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaIoBaseDownload

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "data" / ".Meta_Scout_raw.json"
FOLDER_ID = "1wRTPU_M6t0Kre0PekC0fua0AzYh2P0ms"
FILE_NAME = "Meta_Scout.json"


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


def find_latest_file(service) -> dict[str, Any]:
    query = (
        f"name = '{FILE_NAME}' and mimeType = 'application/json' "
        f"and '{FOLDER_ID}' in parents and trashed = false"
    )
    response = (
        service.files()
        .list(
            q=query,
            orderBy="modifiedTime desc",
            pageSize=1,
            fields="files(id,name,mimeType,modifiedTime,size)",
        )
        .execute()
    )
    matches = response.get("files", [])
    if not matches:
        raise RuntimeError(
            f"No publicly accessible {FILE_NAME} found in Scout_Meta. "
            "Check that the folder is shared as Anyone with the link / Viewer "
            "and that the file is inside that folder."
        )
    return matches[0]


def download_bytes(service, file_id: str) -> bytes:
    request = service.files().get_media(fileId=file_id)
    with tempfile.SpooledTemporaryFile(max_size=8 * 1024 * 1024) as output:
        downloader = MediaIoBaseDownload(output, request)
        done = False
        while not done:
            _, done = downloader.next_chunk()
        output.seek(0)
        return output.read()


def validate_json(raw: bytes) -> Any:
    if not raw or not raw.strip():
        raise RuntimeError("The Drive file is empty; keeping the previous snapshot.")
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError(
            f"The Drive file is not valid UTF-8 JSON: {exc}. "
            "Keeping the previous snapshot."
        ) from exc

    if data is None or data == {} or data == []:
        raise RuntimeError(
            "The Drive JSON has an empty top-level value; keeping the previous snapshot."
        )
    if not isinstance(data, (dict, list)):
        raise RuntimeError(
            "Expected a JSON object or array at the top level; "
            "keeping the previous snapshot."
        )
    return data


def main() -> int:
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    try:
        service = get_drive_service()
        source = find_latest_file(service)
        raw = download_bytes(service, source["id"])
        validate_json(raw)

        content = raw.decode("utf-8-sig").rstrip() + "\n"
        if OUTPUT.exists() and OUTPUT.read_text(encoding="utf-8") == content:
            print("No change: the repository already has the latest JSON.")
            print(f"Drive modified: {source.get('modifiedTime', 'unknown')}")
            return 0

        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="",
            dir=OUTPUT.parent,
            prefix=".Meta_Scout.",
            suffix=".tmp",
            delete=False,
        ) as temp_file:
            temp_file.write(content)
            temp_path = Path(temp_file.name)
        temp_path.replace(OUTPUT)

        print("Fetch successful.")
        print(f"Source: {source['name']} (current Drive file ID: {source['id']})")
        print(f"Drive modified: {source.get('modifiedTime', 'unknown')}")
        print(f"Published locally to: {OUTPUT.relative_to(ROOT)}")
        return 0
    except (HttpError, RuntimeError, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
