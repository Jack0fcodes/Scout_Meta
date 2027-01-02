import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import fetch_drive as f

NOW = datetime(2027, 1, 10, tzinfo=timezone.utc)


def item(name, modified):
    return {"id": name, "name": name, "modifiedTime": modified}


class BatchTests(unittest.TestCase):
    def test_selects_recent_batches_only(self):
        names = [b["name"] for b in f.select_batches([
            item("Meta_Scout_2027-01-01T0014Z.json", "2027-01-01T00:17:00.000Z"),
            item("Meta_Scout_2027-01-09T0914Z.json", "2027-01-09T09:17:00.000Z"),
            item("Meta_Scout_seen.json", "2027-01-09T10:20:00.000Z"),
            item("Meta_Scout.json", "2027-01-09T10:17:00.000Z"),
        ], NOW)]
        self.assertEqual(names, ["Meta_Scout.json", "Meta_Scout_2027-01-09T0914Z.json"])

    def test_old_newest_batch_is_still_used(self):
        old = item("Meta_Scout.json", "2026-12-01T00:00:00.000Z")
        self.assertEqual(f.select_batches([old], NOW), [old])

    def read(self, *contents):
        batches = [item(str(n), "2027-01-09T00:00:00.000Z") for n in range(len(contents))]
        with mock.patch.object(f, "download_bytes", side_effect=contents), \
                mock.patch("sys.stderr"), mock.patch("builtins.print"):
            return f.read_batches(None, batches)

    def test_bad_batch_does_not_block_the_others(self):
        self.assertEqual(self.read(b'[{"a": 1}]', b"[{broken", b"", b"{}", b'[{"b": 2}]'),
                         [{"a": 1}, {"b": 2}])

    def test_fails_when_nothing_is_readable(self):
        with self.assertRaises(RuntimeError):
            self.read(b"", b"nope")


if __name__ == "__main__":
    unittest.main()
