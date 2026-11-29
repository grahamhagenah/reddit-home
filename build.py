"""Builds the page Reddit's homepage sends you to: a quote, something worth reading each day, a button to
the news, and a search bar back into Reddit for when you actually mean to go.

Everything is fetched here, at build time, for today and the next week, so the page itself is plain static
HTML that loads instantly and keeps working on days a scheduled build doesn't run.

    python3 build.py            # writes dist/index.html
    python3 build.py --sample   # the same page from built-in sample data, without the network

Standard library only.
"""

import hashlib
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from html.parser import HTMLParser
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).parent
OUT = ROOT / "dist"
DOMAIN = "reddit.grahamhagenah.com"
TZ = ZoneInfo("America/New_York")
BUILD_SECONDS = 240  # Stop fetching more days after this, so one slow source can't stall a build.
DAYS_AHEAD = 7  # Days built in advance, so a missed scheduled build doesn't leave the page stale.
USER_AGENT = f"reddit-home/1.0 (https://{DOMAIN}; a personal homepage)"
CACHE = ROOT / "cache" / "books"  # Books already downloaded; GitHub keeps this folder between builds.

# A different kind of reading each day, in this order. A work of art has its own card every day.
ROTATION = ["passage", "poem", "wikipedia"]
# The page doesn't show the day's reading for now, so the build doesn't fetch it (Gutenberg is slow). Set
# True to make it again; the page would also need the reading's place back (see renderDaily in the page).
MAKE_READING = False

# The daily passage comes from one of these (Project Gutenberg ids). Title and author come from the book's
# own header, so these names are only for reading this list.
BOOKS = [
    (205, "Walden, Thoreau"),
    (2680, "Meditations, Marcus Aurelius"),
    (3600, "Essays, Montaigne"),
    (2944, "Essays, First Series, Emerson"),
    (2500, "Siddhartha, Hesse"),
    (145, "Middlemarch, George Eliot"),
    (1399, "Anna Karenina, Tolstoy"),
    (2701, "Moby-Dick, Melville"),
    (1342, "Pride and Prejudice, Austen"),
    (84, "Frankenstein, Mary Shelley"),
]
PASSAGE_WORDS = 450

FALLBACK_QUOTES = [
    ["Clarity comes from subtraction.", "Greg McKeown"],
    ["Less, but better.", "Dieter Rams"],
    ["It is not daily increase but daily decrease; hack away the unessential.", "Bruce Lee"],
    ["A man is rich in proportion to the number of things he can afford to let alone.", "Henry David Thoreau"],
    ["You have power over your mind, not outside events. Realize this, and you will find strength.",
     "Marcus Aurelius"],
    ["Perfection is achieved not when there is nothing more to add, but when there is nothing left to take "
     "away.", "Antoine de Saint-Exupéry"],
]


ERRORS = []  # What went wrong this build, published as status.json for a look without the Actions logs.


def note_error(where, error):
    message = f"{where}: {type(error).__name__}: {error}"
    print(message, file=sys.stderr)
    ERRORS.append(message)


_host_failures = {}  # A host that has failed twice in this build isn't asked again, so a slow one can't stall it.


def read_within(response, seconds):
    """Read a response, giving up if the whole download takes longer than `seconds` (a slow server can
    otherwise trickle a big book for minutes without ever tripping the per-read timeout)."""
    started, chunks = time.monotonic(), []
    while True:
        chunk = response.read(65536)
        if not chunk:
            return b"".join(chunks)
        chunks.append(chunk)
        if time.monotonic() - started > seconds:
            raise TimeoutError(f"download took over {seconds}s")


def fetch(url, timeout=20, total=60):
    host = urllib.parse.urlsplit(url).netloc
    if _host_failures.get(host, 0) >= 2:
        raise RuntimeError(f"skipping {host}: failed twice already this build")
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "AIC-User-Agent": USER_AGENT,
                                                   "Accept": "*/*"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return read_within(response, total).decode("utf-8", "replace")
    except urllib.error.HTTPError as error:
        if error.code != 404:
            _host_failures[host] = _host_failures.get(host, 0) + 1
        raise
    except Exception:
        _host_failures[host] = _host_failures.get(host, 0) + 1
        raise


def fetch_bytes(url, timeout=30):
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "AIC-User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def localize_images(items):
    """Copy each item's picture into the site, so it loads from our own address. Some museums' servers turn
    away browsers they don't recognize; this way only the build has to get through. On failure the item
    keeps the original address."""
    folder = OUT / "img"
    folder.mkdir(parents=True, exist_ok=True)
    for item in items:
        for key in ("image", "large"):
            url = item.get(key) or ""
            if not url.startswith("http"):
                continue
            name = hashlib.sha1(url.encode()).hexdigest()[:16] + ".jpg"
            try:
                if not (folder / name).exists():
                    (folder / name).write_bytes(fetch_bytes(url, timeout=60))
                item[key] = f"img/{name}"
            except Exception as error:
                note_error(f"image {url}", error)


def fetch_json(url, timeout=30):
    return json.loads(fetch(url, timeout))


# --- Quotes ---------------------------------------------------------------------------------------------

def parse_quotes(data):
    """ZenQuotes' batch, minus the fake quote it sends back when rate-limited."""
    return [[d["q"].strip(), d["a"].strip()] for d in data
            if isinstance(d, dict) and d.get("q") and d.get("a") and d["a"] != "zenquotes.io"]


def quotes():
    try:
        found = parse_quotes(fetch_json("https://zenquotes.io/api/quotes"))
        if found:
            return found
    except Exception as error:
        note_error("quotes", error)
    return FALLBACK_QUOTES


QUOTE_LOG = ROOT / "cache" / "quotes.json"  # Each day's quote once chosen, kept between builds like the books.
QUOTE_MEMORY_DAYS = 120  # A quote isn't used again within this many days.


def quotes_by_day(days, found, log_path=QUOTE_LOG):
    """One quote for each of `days` (ISO dates). A day that already has one keeps it, so the quote doesn't change
    when the page is rebuilt later that day; a new day gets the first of `found` not used recently."""
    try:
        log = json.loads(log_path.read_text())
    except Exception:
        log = {}
    first = min(days) if days else ""
    oldest = (datetime.fromisoformat(first) - timedelta(days=QUOTE_MEMORY_DAYS)).date().isoformat() if first else ""
    log = {day: quote for day, quote in log.items() if day >= oldest}
    used = {quote[0] for quote in log.values()}
    fresh = [quote for quote in found if quote[0] not in used]
    for day in sorted(days):
        if day not in log:
            # Out of new ones (a small batch, or the fallbacks): reuse, by date, rather than leave a day bare.
            log[day] = fresh.pop(0) if fresh else found[datetime.fromisoformat(day).toordinal() % len(found)]
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text(json.dumps(log, ensure_ascii=False, indent=1, sort_keys=True))
    except Exception as error:
        note_error("quote log", error)
    return {day: log[day] for day in days}


# --- Passage from a book --------------------------------------------------------------------------------

def is_heading(paragraph):
    return bool(re.match(r"(CHAPTER|BOOK|PART|LETTER|ESSAY|SECTION)\b", paragraph, re.I)) or (
        paragraph.isupper() and len(paragraph) < 100)


def is_prose(paragraph):
    return (len(paragraph) >= 250 and not paragraph.isupper() and not paragraph.startswith("[")
            and "gutenberg" not in paragraph.lower())


def trim_to_words(paragraph, words):
    """Cut a long paragraph at the end of the sentence that reaches about `words` words."""
    sentences = re.split(r"(?<=[.!?;])\s+", paragraph)
    kept, count = [], 0
    for sentence in sentences:
        kept.append(sentence)
        count += len(sentence.split())
        if count >= words:
            break
    text = " ".join(kept)
    return text if len(kept) == len(sentences) else text + " …"


def parse_passage(text, seed, words=PASSAGE_WORDS):
    """A run of whole paragraphs, about `words` long, from a Gutenberg plain-text book, chosen by `seed`."""
    title = re.search(r"^Title:\s*(.+?)\s*$", text, re.M)
    author = re.search(r"^Author:\s*(.+?)\s*$", text, re.M)
    start = re.search(r"\*\*\*\s*START OF.*?\*\*\*", text)
    end = re.search(r"\*\*\*\s*END OF", text)
    body = text[start.end() if start else 0: end.start() if end else len(text)]

    paragraphs = [re.sub(r"\s+", " ", p).strip() for p in re.split(r"\r?\n\s*\r?\n", body)]
    paragraphs = [re.sub(r"_([^_]+)_", r"\1", p) for p in paragraphs if p]
    # Skip the front and back matter: contents, prefaces' lists, indexes.
    low, high = len(paragraphs) // 20, len(paragraphs) - len(paragraphs) // 20
    starts = [i for i in range(low, high) if is_prose(paragraphs[i])]
    if not starts:
        return None

    i = starts[(seed * 7919) % len(starts)]
    chosen, count = [], 0
    while i < len(paragraphs) and count < words:
        paragraph = paragraphs[i]
        if chosen and is_heading(paragraph):
            break
        size = len(paragraph.split())
        if not chosen and size > words * 1.4:
            chosen.append(trim_to_words(paragraph, words))
            break
        if chosen and count + size > words * 1.4:
            break
        if not paragraph.startswith("["):
            chosen.append(paragraph)
            count += size
        i += 1

    return {"kind": "passage", "title": title.group(1) if title else "", "author": author.group(1) if author else "",
            "paragraphs": chosen}


_books = {}

# Gutenberg's main site sometimes turns away servers like GitHub's, so its mirrors are tried too.
GUTENBERG_URLS = [
    "https://www.gutenberg.org/cache/epub/{id}/pg{id}.txt",
    "https://gutenberg.pglaf.org/cache/epub/{id}/pg{id}.txt",
    "https://aleph.pglaf.org/cache/epub/{id}/pg{id}.txt",
    "https://www.gutenberg.org/files/{id}/{id}-0.txt",
]


_unreachable = set()  # Hosts that failed this build, so they aren't waited on again for every day.


def gutenberg_text(book_id):
    last = RuntimeError("no Gutenberg mirror reachable")
    for pattern in GUTENBERG_URLS:
        url = pattern.format(id=book_id)
        host = urllib.parse.urlsplit(url).netloc
        if host in _unreachable:
            continue
        try:
            return fetch(url, timeout=15, total=40)
        except Exception as error:
            note_error(url, error)
            if not isinstance(error, urllib.error.HTTPError) or error.code != 404:
                _unreachable.add(host)
            last = error
    raise last


def book_text(book_id):
    """A book's text from the cache, or from Gutenberg (then cached). None if neither can be had."""
    cached = CACHE / f"{book_id}.txt"
    if cached.exists():
        return cached.read_text()
    if book_id not in _books:
        try:
            _books[book_id] = gutenberg_text(book_id)
            CACHE.mkdir(parents=True, exist_ok=True)
            cached.write_text(_books[book_id])
        except Exception as error:
            note_error(f"book {book_id}", error)
            _books[book_id] = None
    return _books[book_id]


def passage(seed):
    """The day's book, or if it can't be had, the next one along that can."""
    for step in range(len(BOOKS)):
        book_id = BOOKS[(seed + step) % len(BOOKS)][0]
        text = book_text(book_id)
        item = parse_passage(text, seed) if text else None
        if item:
            item["link"] = f"https://www.gutenberg.org/ebooks/{book_id}"
            item["source"] = "Project Gutenberg"
            return item
    return None


# --- Painting from the Art Institute of Chicago --------------------------------------------------------

AIC = "https://api.artic.edu/api/v1/artworks/search"
AIC_FIELDS = ["id", "title", "artist_display", "date_display", "image_id"]
_paintings = []


def aic_search(query):
    params = json.dumps({"fields": AIC_FIELDS + ["artwork_type_title"], "limit": 100, **query}, separators=(",", ":"))
    return fetch_json(f"{AIC}?params={urllib.parse.quote(params)}").get("data") or []


def parse_painting(art):
    if not art.get("image_id"):
        return None
    artist = (art.get("artist_display") or "Unknown artist").split("\n")[0].strip()
    return {"kind": "painting", "title": art.get("title", ""), "author": artist,
            "date": art.get("date_display", ""),
            "type": art.get("artwork_type_title", ""),
            "image": f"https://www.artic.edu/iiif/2/{art['image_id']}/full/843,/0/default.jpg",
            # Twice the size, for the painting shown full screen. The museum's server turns browsers away, so
            # this is copied into the site like the smaller one.
            "large": f"https://www.artic.edu/iiif/2/{art['image_id']}/full/1686,/0/default.jpg",
            "link": f"https://www.artic.edu/artworks/{art['id']}", "source": "the Art Institute of Chicago"}


def painting(seed):
    """A painting or photograph from the museum's essentials: the works it counts among its best and most
    important, in the public domain. Real art, not stock landscapes."""
    if not _paintings:
        essentials = [{"term": {"is_public_domain": True}}, {"term": {"is_boosted": True}}]
        kinds = {"bool": {"should": [{"match": {"artwork_type_title": "Painting"}},
                                     {"match": {"artwork_type_title": "Photograph"}}],
                          "minimum_should_match": 1}}
        found = []
        for page in (1, 2, 3):
            try:
                found += aic_search({"query": {"bool": {"must": essentials + [kinds]}}, "page": page})
            except Exception as error:
                note_error(f"art page {page}", error)
                break
        if len(found) < 20:  # Fall back to the essential paintings alone, which is known to work.
            found += aic_search({"query": {"bool": {"must": essentials + [{"term": {"artwork_type_id": 1}}]}}})
        seen = set()
        for art in found:
            item = parse_painting(art)
            if item and item["link"] not in seen:
                seen.add(item["link"])
                _paintings.append(item)
        _paintings.sort(key=lambda p: p["link"])  # A stable order, so a day's pick doesn't change between builds.
    return _paintings[(seed * 37) % len(_paintings)] if _paintings else None


# --- Poem -----------------------------------------------------------------------------------------------

def pick_poem(poems, seed):
    """A short poem (4 to 40 lines) from PoetryDB's random batch."""
    fits = sorted((p for p in poems if isinstance(p, dict) and isinstance(p.get("lines"), list)
                   and 4 <= len(p["lines"]) <= 40), key=lambda p: p.get("title", ""))
    if not fits:
        return None
    poem = fits[seed % len(fits)]
    lines = [line.rstrip() for line in poem["lines"]]
    while lines and not lines[-1]:
        lines.pop()
    return {"kind": "poem", "title": poem.get("title", ""), "author": poem.get("author", ""), "lines": lines,
            "link": "https://en.wikipedia.org/wiki/Special:Search?search="
                    + urllib.parse.quote(poem.get("author", "")),
            "source": "PoetryDB"}


_poem_list = []


def poem(seed):
    """One light list of random poems per build (titles and lengths only), then just the chosen poem's text."""
    if not _poem_list:
        found = fetch_json("https://poetrydb.org/random/60/title,author,linecount")
        _poem_list.extend(p for p in found if isinstance(p, dict) and 4 <= int(p.get("linecount") or 0) <= 40)
    if not _poem_list:
        return None
    choice = sorted(_poem_list, key=lambda p: p.get("title", ""))[seed % len(_poem_list)]
    found = fetch_json("https://poetrydb.org/title/" + urllib.parse.quote(choice["title"] + ":abs"))
    same_author = [p for p in found if isinstance(p, dict) and p.get("author") == choice.get("author")]
    return pick_poem(same_author or found, 0)


# --- Wikipedia's featured article -----------------------------------------------------------------------

class FeaturedArticle(HTMLParser):
    """Reads the blurb on a "Today's featured article" page: its first paragraph's text, the bold link to the
    article, and the first picture."""

    def __init__(self):
        super().__init__()
        self.depth = {"p": 0, "b": 0, "sup": 0, "style": 0}
        self.paragraphs_seen = 0
        self.text = []
        self.title = self.href = self.image = ""

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "img" and not self.image and int(attrs.get("width") or 100) >= 60:
            self.image = attrs.get("src", "")
        if tag in self.depth:
            self.depth[tag] += 1
            if tag == "p":
                self.paragraphs_seen += 1
        if (tag == "a" and self.in_first_paragraph() and self.depth["b"] and not self.href
                and (attrs.get("href") or "").startswith("/wiki/")):
            self.href, self.title = attrs["href"], attrs.get("title", "")

    def handle_endtag(self, tag):
        if tag in self.depth and self.depth[tag]:
            self.depth[tag] -= 1

    def handle_data(self, data):
        if self.in_first_paragraph() and not self.depth["sup"] and not self.depth["style"]:
            self.text.append(data)

    def in_first_paragraph(self):
        return self.paragraphs_seen == 1 and self.depth["p"] > 0


def parse_featured(page_html):
    reader = FeaturedArticle()
    reader.feed(page_html)
    extract = re.sub(r"\s+", " ", "".join(reader.text)).strip()
    extract = re.sub(r"\s*\(\s*Full\s+article\s*\.*\s*\)\s*$", "", extract)
    extract = re.sub(r"\[\[[^\]|]*\|\s*([^\]]*?)\s*\]\]", r"\1", extract)  # [[Target|text]] -> text
    extract = re.sub(r"\[\[\s*([^\]]*?)\s*\]\]", r"\1", extract)            # [[text]] -> text
    if not extract or not reader.href:
        return None
    image = reader.image
    if image.startswith("//"):
        image = "https:" + image
    if "/thumb/" in image:
        image = re.sub(r"/\d+px-", "/960px-", image.split("?")[0])  # one of Wikimedia's standard widths
    return {"kind": "wikipedia", "title": reader.title or urllib.parse.unquote(reader.href[6:]).replace("_", " "),
            "extract": extract, "image": image, "link": "https://en.wikipedia.org" + reader.href,
            "source": "Wikipedia"}


def wikipedia(day):
    page = f"Wikipedia:Today's featured article/{day.strftime('%B')} {day.day}, {day.year}"
    found = fetch_json("https://en.wikipedia.org/w/api.php?action=parse&format=json&formatversion=2"
                       "&prop=text&redirects=1&page=" + urllib.parse.quote(page))
    return parse_featured(found.get("parse", {}).get("text", ""))


# --- The news page's latest posts ---------------------------------------------------------------------

NEWS_FEED = "https://news.grahamhagenah.com/feed.xml"
NEWS_COUNT = 3


def parse_news(xml_text, count=NEWS_COUNT):
    """The newest post from each of `count` different sites in the news page's RSS feed (newest first):
    title, link and the site's name, so one busy site doesn't fill the list."""
    import xml.etree.ElementTree as ET
    creator = "{http://purl.org/dc/elements/1.1/}creator"
    posts = []
    for item in ET.fromstring(xml_text).iter("item"):
        title, link = (item.findtext("title") or "").strip(), (item.findtext("link") or "").strip()
        source = (item.findtext(creator) or "").strip()
        if title and link.startswith("http") and source not in {post["source"] for post in posts}:
            posts.append({"title": title, "link": link, "source": source})
        if len(posts) == count:
            break
    return posts


def news():
    """Baked in so the card has headlines at once; the page fetches the feed again on each visit for newer ones."""
    try:
        return parse_news(fetch(NEWS_FEED))
    except Exception as error:
        note_error("news", error)
        return []


# --- Putting it together --------------------------------------------------------------------------------

def daily_item(day):
    """The day's kind from the rotation, or the next kind along if that one can't be had today."""
    seed = day.toordinal()
    makers = {"passage": lambda: passage(seed), "poem": lambda: poem(seed), "wikipedia": lambda: wikipedia(day)}
    for step in range(len(ROTATION)):
        kind = ROTATION[(seed + step) % len(ROTATION)]
        try:
            item = makers[kind]()
            if item:
                return item
        except Exception as error:
            note_error(f"{day} {kind}", error)
    return None


def script_json(data):
    """JSON that's safe inside a <script> element."""
    return (json.dumps(data, ensure_ascii=False, separators=(",", ":"))
            .replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026"))


def frames():
    """The museum frames the painting can hang in (made by tools/cut-frames.py), copied into the site."""
    folder = ROOT / "frames"
    try:
        found = json.loads((folder / "frames.json").read_text())
    except Exception as error:
        note_error("frames", error)
        return []
    (OUT / "frames").mkdir(parents=True, exist_ok=True)
    for frame in found:
        (OUT / "frames" / frame["file"]).write_bytes((folder / frame["file"]).read_bytes())
    return found


def write_page(data):
    OUT.mkdir(exist_ok=True)
    data = {**data, "frames": frames()}
    page = (ROOT / "template.html").read_text().replace("/*DATA*/null", script_json(data))
    (OUT / "index.html").write_text(page)
    (OUT / "CNAME").write_text(DOMAIN + "\n")
    (OUT / "status.json").write_text(json.dumps(
        {"built": data["built"], "days": {k: v["kind"] for k, v in data["days"].items()},
         "art": {k: f"{v['title']} — {v['author']}" for k, v in data.get("art", {}).items()}, "errors": ERRORS},
        indent=1))
    print(f"wrote {OUT / 'index.html'}: {len(data['quotes'])} quotes, days {sorted(data['days'])}")


def build():
    today = datetime.now(TZ).date()
    days, art = {}, {}
    # From yesterday, for anywhere it's still yesterday, through the next week.
    started = time.monotonic()
    for offset in range(-1, DAYS_AHEAD):
        if time.monotonic() - started > BUILD_SECONDS:
            ERRORS.append(f"stopped after {BUILD_SECONDS}s with {len(days)} days made")
            break
        day = today + timedelta(days=offset)
        item = daily_item(day) if MAKE_READING else None
        if item:
            days[day.isoformat()] = item
        try:
            work = painting(day.toordinal())
            if work:
                art[day.isoformat()] = work
        except Exception as error:
            note_error(f"{day} art", error)
    OUT.mkdir(exist_ok=True)
    localize_images(list(art.values()) + list(days.values()))
    dates = [(today + timedelta(days=offset)).isoformat() for offset in range(-1, DAYS_AHEAD)]
    write_page({"quotes": quotes_by_day(dates, quotes()), "days": days, "art": art, "news": news(),
                "built": datetime.now(TZ).isoformat(timespec="minutes")})


def build_sample():
    """The page with made-up data, to look at a change without the network."""
    today = datetime.now(TZ).date()
    samples = [
        {"kind": "passage", "title": "Walden", "author": "Henry David Thoreau",
         "paragraphs": ["I went to the woods because I wished to live deliberately, to front only the essential "
                        "facts of life, and see if I could not learn what it had to teach, and not, when I came "
                        "to die, discover that I had not lived."] * 3,
         "link": "https://www.gutenberg.org/ebooks/205", "source": "Project Gutenberg"},
        {"kind": "poem", "title": "Ozymandias", "author": "Percy Bysshe Shelley",
         "lines": ["I met a traveller from an antique land,", "Who said—“Two vast and trunkless legs of stone",
                   "Stand in the desert. . . . Near them, on the sand,", "",
                   "Half sunk a shattered visage lies…"],
         "link": "https://en.wikipedia.org/wiki/Ozymandias", "source": "PoetryDB"},
        {"kind": "wikipedia", "title": "Sample article",
         "extract": "A sample of what Wikipedia's featured article looks like here: a paragraph or so of summary.",
         "image": "", "link": "https://en.wikipedia.org/wiki/Main_Page", "source": "Wikipedia"},
    ]
    work = {"kind": "painting", "title": "A Sunday on La Grande Jatte — 1884", "author": "Georges Seurat",
            "date": "1884–86", "type": "Painting", "image": "", "link": "https://www.artic.edu/artworks/27992",
            "source": "the Art Institute of Chicago"}
    dates = [(today + timedelta(days=n)) for n in range(-1, 7)]
    days = {d.isoformat(): samples[d.toordinal() % len(samples)] for d in dates}
    sample_news = [{"title": "A sample headline from the news page", "link": "https://news.grahamhagenah.com",
                    "source": "NYTimes"},
                   {"title": "Another post, long enough that its title runs onto a second line in the card",
                    "link": "https://news.grahamhagenah.com", "source": "The Verge"},
                   {"title": "A third", "link": "https://news.grahamhagenah.com", "source": "LessWrong"}]
    sample_quotes = {d.isoformat(): FALLBACK_QUOTES[d.toordinal() % len(FALLBACK_QUOTES)] for d in dates}
    write_page({"quotes": sample_quotes, "days": days, "art": {d.isoformat(): work for d in dates},
                "news": sample_news, "built": "sample"})


if __name__ == "__main__":
    build_sample() if "--sample" in sys.argv else build()
