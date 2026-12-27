#!/usr/bin/env python3
"""Manually fetch the newest Meta_Scout.json from the Scout_Data Drive folder.

Authentication:
  Set GOOGLE_SERVICE_ACCOUNT_JSON to the complete service-account JSON document.
  Share the Scout_Data folder with the service account's client_email as Viewer.

Run from the repository root:
  pip install -r requirements.txt
  python scripts/fetch_drive.py

The script only downloads and validates the source file. It never deletes the
previous published JSON when Drive lookup or validation fails.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any

from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaIoBaseDownload

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "data" / "Meta_Scout.json"
FOLDER_ID = "1wRTPU_M6t0Kre0PekC0fua0AzYh2P0ms"
FILE_NAME = "Meta_Scout.json"
SCOPES = ["https://www.googleapis.com/auth/drive.readonly"]


def get_drive_service():
    raw_credentials = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON")
    if not raw_credentials:
        raise RuntimeError(
            "Missing GOOGLE_SERVICE_ACCOUNT_JSON. Set it to the service-account "
            "JSON credentials; do not commit credentials into this repository."
        )
    try:
        info = json.loads(raw_credentials)
    except json.JSONDecodeError as exc:
        raise RuntimeError("GOOGLE_SERVICE_ACCOUNT_JSON is not valid JSON.") from exc

    credentials = service_account.Credentials.from_service_account_info(
        info, scopes=SCOPES
    )
    return build("drive", "v3", credentials=credentials, cache_discovery=False)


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
            supportsAllDrives=True,
            includeItemsFromAllDrives=True,
        )
        .execute()
    )
    matches = response.get("files", [])
    if not matches:
        raise RuntimeError(
            f"No {FILE_NAME} found in the configured Scout_Data folder."
        )
    return matches[0]


def download_bytes(service, file_id: str) -> bytes:
    request = service.files().get_media(
        fileId=file_id, supportsAllDrives=True
    )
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

        # Keep the source JSON bytes/format intact; only normalize a trailing newline.
        content = raw.decode("utf-8-sig").rstrip() + "\n"
        if OUTPUT.exists() and OUTPUT.read_text(encoding="utf-8") == content:
            print("No change: the repository already has the latest JSON.")
            print(f"Drive modified: {source.get('modifiedTime', 'unknown')}")
            return 0

        temp_path = OUTPUT.with_suffix(".json.tmp")
        temp_path.write_text(content, encoding="utf-8")
        temp_path.replace(OUTPUT)

        print("Fetch successful.")
        print(f"Source: {source['name']} (current Drive file ID: {source['id']})")
        print(f"Drive modified: {source.get('modifiedTime', 'unknown')}")
        print(f"Published locally to: {OUTPUT.relative_to(ROOT)}")
        print("Next: review the diff, then commit and push the updated JSON.")
        return 0
    except (HttpError, RuntimeError, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
