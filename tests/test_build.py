"""The readers for each source, against saved samples, so a change that breaks one isn't published."""

import json
import tempfile
import unittest
from pathlib import Path

import build

FIXTURES = Path(__file__).parent / "fixtures"


def fixture(name):
    return (FIXTURES / name).read_text()


class Quotes(unittest.TestCase):
    def test_drops_rate_limit_notice(self):
        self.assertEqual(build.parse_quotes(json.loads(fixture("zenquotes.json"))), [["Less, but better.", "Dieter Rams"]])

    def test_one_quote_a_day_kept_between_builds(self):
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder) / "quotes.json"
            first = build.quotes_by_day(["2026-11-28", "2026-11-29"], [["A", "a"], ["B", "b"], ["C", "c"]], log)
            self.assertEqual(first, {"2026-11-28": ["A", "a"], "2026-11-29": ["B", "b"]})
            # A later build the same day, with a different batch: the days already chosen keep their quotes,
            # and the new day gets one not used yet.
            later = build.quotes_by_day(["2026-11-28", "2026-11-29", "2026-11-30"], [["A", "a"], ["D", "d"]], log)
            self.assertEqual(later, {"2026-11-28": ["A", "a"], "2026-11-29": ["B", "b"], "2026-11-30": ["D", "d"]})

    def test_reuses_rather_than_leaving_a_day_bare(self):
        with tempfile.TemporaryDirectory() as folder:
            days = build.quotes_by_day(["2026-11-28", "2026-11-29"], [["A", "a"]], Path(folder) / "quotes.json")
            self.assertEqual(set(map(tuple, days.values())), {("A", "a")})


class Passage(unittest.TestCase):
    def setUp(self):
        self.book = fixture("book.txt")

    def test_title_and_author_from_header(self):
        item = build.parse_passage(self.book, seed=3)
        self.assertEqual(item["title"], "Walden, and On The Duty Of Civil Disobedience")
        self.assertEqual(item["author"], "Henry David Thoreau")

    def test_whole_paragraphs_about_the_right_length(self):
        item = build.parse_passage(self.book, seed=3, words=150)
        words = sum(len(p.split()) for p in item["paragraphs"])
        self.assertGreaterEqual(words, 60)
        self.assertLessEqual(words, 150 * 1.4)
        for paragraph in item["paragraphs"]:
            self.assertNotIn("\n", paragraph)
            self.assertNotIn("Gutenberg", paragraph)
            self.assertFalse(paragraph.startswith("CHAPTER"))

    def test_italics_underscores_removed(self):
        for seed in range(40):
            for paragraph in build.parse_passage(self.book, seed=seed)["paragraphs"]:
                self.assertNotIn("_", paragraph)

    def test_same_seed_same_passage(self):
        self.assertEqual(build.parse_passage(self.book, 5), build.parse_passage(self.book, 5))

    def test_long_paragraph_is_trimmed_at_a_sentence(self):
        long = "Title: X\nAuthor: Y\n*** START OF IT ***\n\n" + "\n\n".join(
            [" ".join(["This is one sentence of a very long essay."] * 200)] * 3) + "\n\n*** END OF IT ***"
        item = build.parse_passage(long, seed=1, words=100)
        self.assertEqual(len(item["paragraphs"]), 1)
        self.assertTrue(item["paragraphs"][0].endswith("essay. …"))
        self.assertLess(len(item["paragraphs"][0].split()), 130)


class Poem(unittest.TestCase):
    def test_picks_a_short_poem_and_drops_trailing_blank_lines(self):
        item = build.pick_poem(json.loads(fixture("poems.json")), seed=0)
        self.assertEqual(item["title"], "Ozymandias")
        self.assertEqual(item["lines"][-1], "Half sunk a shattered visage lies, whose frown,")

    def test_nothing_suitable(self):
        self.assertIsNone(build.pick_poem([{"title": "x", "lines": ["one"]}], seed=0))


class Painting(unittest.TestCase):
    def test_reads_artwork(self):
        item = build.parse_painting({"id": 27992, "title": "A Sunday on La Grande Jatte — 1884",
                                     "artist_display": "Georges Seurat\nFrench, 1859–1891", "date_display": "1884–86",
                                     "image_id": "2d484387-2509-5e8e-2c43-22f9981972eb"})
        self.assertEqual(item["author"], "Georges Seurat")
        self.assertEqual(item["link"], "https://www.artic.edu/artworks/27992")
        self.assertEqual(item["image"], "https://www.artic.edu/iiif/2/2d484387-2509-5e8e-2c43-22f9981972eb/full/843,/0/default.jpg")

    def test_no_image(self):
        self.assertIsNone(build.parse_painting({"id": 1, "title": "x", "image_id": None}))


class FeaturedArticle(unittest.TestCase):
    def test_reads_blurb(self):
        item = build.parse_featured(fixture("featured.html"))
        self.assertEqual(item["title"], "Great Molasses Flood")
        self.assertEqual(item["link"], "https://en.wikipedia.org/wiki/Great_Molasses_Flood")
        self.assertTrue(item["extract"].startswith("The Great Molasses Flood occurred"))
        self.assertTrue(item["extract"].endswith("through the streets."))
        self.assertNotIn("[1]", item["extract"])
        self.assertNotIn("Recently featured", item["extract"])
        self.assertEqual(item["image"],
                         "https://upload.wikimedia.org/wikipedia/commons/thumb/a/a9/Example.jpg/960px-Example.jpg")

    def test_raw_wiki_links_become_text(self):
        page = fixture("featured.html").replace("A large storage tank", "An [[ Professional status|amateur]] [[tank]]")
        self.assertIn("An amateur tank", build.parse_featured(page)["extract"])

    def test_empty_page(self):
        self.assertIsNone(build.parse_featured(""))


class News(unittest.TestCase):
    def test_first_three_posts_with_their_site(self):
        posts = build.parse_news(fixture("news.xml"))
        self.assertEqual(len(posts), 3)
        self.assertEqual(posts[0]["title"], "[Vitalik Buterin x-post] Contra Scott on SURA")
        self.assertTrue(posts[0]["link"].startswith("https://www.lesswrong.com/"))
        self.assertEqual(posts[0]["source"], "LessWrong")

    def test_one_post_per_site(self):
        xml = ("<rss xmlns:dc='http://purl.org/dc/elements/1.1/'><channel>"
               + "".join(f"<item><title>{t}</title><link>https://a.b/{t}</link><dc:creator>{s}</dc:creator></item>"
                         for t, s in [("1", "A"), ("2", "A"), ("3", "B"), ("4", "A"), ("5", "C"), ("6", "D")])
               + "</channel></rss>")
        self.assertEqual([(p["title"], p["source"]) for p in build.parse_news(xml)], [("1", "A"), ("3", "B"), ("5", "C")])

    def test_skips_items_without_a_link(self):
        xml = "<rss><channel><item><title>No link</title></item><item><title>Yes</title><link>https://a.b/c</link></item></channel></rss>"
        self.assertEqual(build.parse_news(xml), [{"title": "Yes", "link": "https://a.b/c", "source": ""}])


class Images(unittest.TestCase):
    def test_failed_download_keeps_original_address(self):
        build.fetch_bytes = lambda url, timeout=30: (_ for _ in ()).throw(OSError("blocked"))
        item = {"image": "https://example.org/a.jpg"}
        build.localize_images([item, {"image": ""}])
        self.assertEqual(item["image"], "https://example.org/a.jpg")

    def test_downloaded_image_is_served_locally(self):
        build.fetch_bytes = lambda url, timeout=30: b"jpeg"
        item = {"image": "https://example.org/b.jpg"}
        build.localize_images([item])
        self.assertTrue(item["image"].startswith("img/"))
        self.assertEqual((build.OUT / item["image"]).read_bytes(), b"jpeg")


class Page(unittest.TestCase):
    def test_script_json_cannot_close_the_script(self):
        text = build.script_json({"x": "</script><b>&"})
        self.assertNotIn("</script>", text)
        self.assertEqual(json.loads(text), {"x": "</script><b>&"})

    def test_template_has_data_slot(self):
        self.assertIn("/*DATA*/null", (build.ROOT / "template.html").read_text())


if __name__ == "__main__":
    unittest.main()
