import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import process_leads as p

NOW = datetime(2027, 1, 2, tzinfo=timezone.utc)


def lead(**changes):
    row = {
        "post_id": "[STRIPPED 76 bytes]", "platform": "meta", "source": "s", "author": "a",
        "title": "Hiring an artist", "content": "Paid work", "budget": None,
        "url": "https://www.threads.com/@a/post/Dhf0WK9m8xz",
        "created_at": "2027-01-01T00:00:00Z",
    }
    row.update(changes)
    return row


def kept(*rows, previous=None):
    return p.process(list(rows), NOW, previous)[0]


class SchemaTests(unittest.TestCase):
    def test_output_matches_scout_app_schema(self):
        row = kept(lead(budget=50))[0]
        self.assertEqual(row["post_id"], "Threads-Dhf0WK9m8xz")
        self.assertEqual(row["platform"], "Threads")
        self.assertEqual(row["budget"], "$50")
        self.assertIn(row["quality"], {"High Quality", "Medium", "Low"})

    def test_reprocessing_is_stable(self):
        for budget in (None, 50, 1234, 12.5, "C$50", "20 EUR", "A$1,500", "£20"):
            once = kept(lead(budget=budget))
            self.assertEqual(kept(previous=once), once)

    def test_budgets(self):
        cases = {
            None: "unknown", 0: "unknown", 50: "$50", 12.5: "$12.50", 1234: "$1234",
            float("nan"): "unknown", "": "unknown", "0": "unknown", "$0": "unknown",
            "not stated": "unknown", "50": "$50", "$50": "$50", "US$50": "$50",
            "EUR 20": "€20", "20 EUR": "€20", "20€": "€20", "£20": "£20",
            "C$50": "C$50", "CAD 100": "C$100", "CAD $100": "C$100", "$50 CAD": "C$50",
            "AU$70": "A$70", "$1.5k": "$1500", "$1,500": "$1500", "€1.000": "€1000",
            "100 USD": "$100", "100-200 USD": "$100", "$50-$100": "$50",
            "$5-10k": "$5000", "$1000/month": "$1000", "up to $100 USD": "$100",
            "$12.50": "$12.50", "100,000-140,000": "unknown",
        }
        for source, expected in cases.items():
            with self.subTest(source=source):
                self.assertEqual(p.normalize_budget(source), expected)

    def test_post_codes(self):
        fb = "https://www.facebook.com/"
        cases = {
            fb + "u/posts/pfbid0abc": "pfbid0abc",
            fb + "permalink.php?story_fbid=pfbid0abc&id=1": "pfbid0abc",
            fb + "DragonArt/posts/123": "123",
            fb + "u/posts/some-title/123/": "123",
            fb + "groups/12/posts/345": "345",
            fb + "groups/12/permalink/345/": "345",
            fb + "photo.php?fbid=678": "678",
            fb + "share/p/1AbCdEf/": "1AbCdEf",
            fb + "DragonArt": None,
            "https://www.instagram.com/reel/Eabc_-1/": "Eabc_-1",
            "https://www.instagram.com/someone/p/Dabc/": "Dabc",
            "https://www.instagram.com/Dragon/": None,
            "https://www.threads.net/@Dragon/post/Cabc": "Cabc",
            "https://www.threads.net/@Dragon": None,
        }
        for url, expected in cases.items():
            with self.subTest(url=url):
                self.assertEqual(p.post_code_from_url(url), expected)


class FilterTests(unittest.TestCase):
    def assertKept(self, **changes):
        self.assertEqual(len(kept(lead(**changes))), 1, changes)

    def assertRejected(self, **changes):
        self.assertEqual(kept(lead(**changes)), [], changes)

    def test_paid_evidence_uses_whole_words(self):
        self.assertFalse(p.has_paid_evidence({}, "illustrate pirates. no ai-generated art."))
        self.assertTrue(p.has_paid_evidence({}, "send your rates."))
        self.assertTrue(p.has_paid_evidence({}, "details on payments in the survey."))
        self.assertTrue(p.has_paid_evidence({"budget": 20}, "no details yet"))

    def test_clear_requests_do_not_need_pay(self):
        for text in (
            "Looking for an artist for my book cover, DM me",
            "I want to commission art of my character",
            "Need someone to draw my Pokémon card. No budget limit.",
            "Hiring illustrators for a TCG",
        ):
            self.assertKept(title="Post", content=text)

    def test_unpaid_or_unclear_posts_need_pay(self):
        for text in (
            "Looking for an artist, this is a passion project",
            "Looking for an artist to draw me for free",
            "Looking for an artist in exchange for credit",
            "Open call for artists for our exhibition",
            "Should I hire an artist or learn to draw?",
            "We are hiring a warehouse assistant",
        ):
            self.assertRejected(title="Post", content=text)
        self.assertKept(title="Post", content="Looking for an artist, passion project but paid")
        self.assertKept(title="Post", content="Open call for artists, paid")

    def test_negated_payment(self):
        self.assertRejected(content="No upfront payment.")
        self.assertRejected(content="This is not paid")
        self.assertRejected(content="Paid by royalty share")
        self.assertRejected(content="A creative collaboration rather than a paid commission.")
        self.assertKept(content="No upfront payment, paid on completion.")

    def test_artist_self_promotion(self):
        self.assertRejected(title="Artist for hire", content="DM for prices")
        self.assertRejected(title="Open", content="Hire me! Cheap rates")
        self.assertKept(title="Cover", content="I want to hire an artist, paid")

    def test_hiring_intent(self):
        for text in (
            "Looking for a Pokémon card artist", "looking for a freelance illustrator",
            "Need someone to draw my custom trading card", "Artists wanted for a TCG",
            "Seeking a dark fantasy artist", "looking for a book cover designer",
        ):
            with self.subTest(text=text):
                self.assertTrue(p.has_hiring_intent(text))
        for text in (
            "Artist looking for work as an illustrator", "looking for other artists to follow",
            "looking for artist friends", "looking for a tattoo artist", "need a web designer",
            "looking for commissions, I'm an artist",
        ):
            with self.subTest(text=text):
                self.assertFalse(p.has_hiring_intent(text))

    def test_off_topic_jobs(self):
        self.assertRejected(title="Hiring a graphic designer")
        self.assertRejected(title="Job", content="Paid. Hiring a marketing manager")
        self.assertRejected(title="Job", content="Paid, looking for a good logo designer")
        self.assertKept(content="Paid cover for a book about marketing")
        self.assertKept(content="Paid. I have a graphic design background")


class HistoryTests(unittest.TestCase):
    def test_same_post_is_published_once(self):
        self.assertEqual(len(kept(
            lead(),
            lead(url="https://threads.com/@a/post/Dhf0WK9m8xz"),
            lead(url="https://www.threads.net/@a/post/Dhf0WK9m8xz?x=1"),
        )), 1)

    def test_history_is_never_dropped(self):
        old = lead(created_at="2020-01-01T00:00:00Z", content="no longer eligible")
        broken = lead(url="https://www.facebook.com/someone", author=None)
        rows, counts = p.process([], NOW, [old, broken])
        self.assertEqual(len(rows), 2)
        self.assertIn(broken, rows)
        self.assertEqual(counts["history_unclean"], 1)


class TimeTests(unittest.TestCase):
    IG = "https://www.instagram.com/p/DhBfgkViLFo/"
    FB = "https://www.facebook.com/u/posts/pfbid0abc"
    REAL, LATE = "2026-12-16T20:45:16Z", "2026-12-17T12:45:16Z"

    def times(self, *rows):
        return [r["created_at"] for r in p.correct_times([lead(url=u, created_at=c) for u, c in rows])]

    def test_late_source_is_corrected(self):
        self.assertEqual(self.times((self.IG, self.LATE)), [self.REAL])
        self.assertEqual(self.times((self.IG, "2026-12-17T20:45:16+08:00")), [self.REAL])

    def test_correct_source_is_left_alone(self):
        self.assertEqual(self.times((self.IG, self.REAL)), [self.REAL])

    def test_facebook_follows_the_rest_of_the_file(self):
        self.assertEqual(self.times((self.FB, self.LATE), (self.IG, self.LATE)), [self.REAL] * 2)
        self.assertEqual(self.times((self.FB, self.LATE), (self.IG, self.REAL)), [self.LATE, self.REAL])
        self.assertEqual(self.times((self.FB, self.LATE)), [self.REAL])

    def test_history_is_not_shifted_again(self):
        once = kept(lead(url=self.FB))
        self.assertEqual(kept(previous=once), once)

    def test_future_dates_are_rejected(self):
        self.assertTrue(p.is_recent("2027-01-02T00:00:00Z", NOW))
        self.assertFalse(p.is_recent("2027-01-02T00:00:01Z", NOW))
        self.assertEqual(kept(lead(url=self.FB, created_at="2027-01-02T16:00:01Z")), [])


if __name__ == "__main__":
    unittest.main()
