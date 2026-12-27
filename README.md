# Scout_Meta

GitHub distribution repository for Meta Scout lead data.

## Current workflow (manual testing)

1. Meta Scout creates or replaces `Meta_Scout.json` in the Google Drive folder `Scout_Data`.
2. Locate the newest non-trashed JSON file by name and parent folder ID (do not rely on a saved file ID, because Meta recreates the file).
3. Validate the downloaded JSON before publishing it.
4. Replace `data/Meta_Scout.json` with the validated contents.
5. The Scout app reads the published file from the GitHub raw endpoint:

   `https://raw.githubusercontent.com/Jack0fcodes/Scout_Meta/main/data/Meta_Scout.json`

## Google Drive source

- Folder: `Scout_Data`
- Folder ID: `1wRTPU_M6t0Kre0PekC0fua0AzYh2P0ms`
- Filename: `Meta_Scout.json`
- MIME type: `application/json`
- Lookup: `name = 'Meta_Scout.json' and mimeType = 'application/json' and '1wRTPU_M6t0Kre0PekC0fua0AzYh2P0ms' in parents and trashed = false`
- Ordering: `modifiedTime desc`
- Page size: `1`

The Drive file ID is intentionally not stored as a permanent identifier. Always resolve the current file from the folder query.

## Repository layout

- `data/Meta_Scout.json` — latest validated snapshot published for the Scout app.
- `scripts/` — reserved for synchronization and validation utilities.

## Safety rules

- Do not publish empty, malformed, or unexpected JSON.
- Preserve the previous published snapshot if validation fails.
- Do not commit when the content has not changed.
- Keep Drive credentials out of the repository; use secure GitHub Secrets when automation is introduced.
- No scheduled GitHub Actions workflow is configured yet. Synchronization is manual during testing.
