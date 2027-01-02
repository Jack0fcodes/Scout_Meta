# Scout Meta

Publishes paid art-commission leads from Facebook, Instagram and Threads to
`data/Meta_Scout.json`, which the Scout app reads.

1. `scripts/fetch_drive.py` downloads every candidate batch
   from the last 3 days (`Meta_Scout_<UTC time>.json` or `Meta_Scout.json`) from Google Drive.
2. `scripts/process_leads.py` filters new posts, removes duplicates and adds them to the history.
3. `.github/workflows/sync-meta-scout.yml` runs both every 3 hours and commits changes.

The batches come from a scheduled Meta agent; its prompt is in `docs/meta_agent_prompt.md`.

The workflow needs a `GOOGLE_DRIVE_API_KEY` secret, and the Drive folder must be
shared as "Anyone with the link".

## Record format

| Field | Value |
|---|---|
| `post_id` | `platform` + `-` + post code from the URL, e.g. `Threads-Dhf0WK9m8xz` |
| `platform` | `Facebook`, `Instagram` or `Threads` |
| `budget` | Text such as `$50`, `€20` or `C$50` (lower bound of a range), or `unknown` |
| `quality` | `High Quality`, `Medium` or `Low` |
| `source`, `author`, `title`, `content`, `url`, `created_at` | Non-empty text |

`created_at` is the publish time in UTC. The Drive file currently reports it 16
hours late; `process_leads.py` corrects new posts and stops once the source is right.

Published leads are kept permanently. Filter changes affect new posts only.

## Tests

```bash
pip install -r requirements.txt
python -m unittest discover -s tests
```
