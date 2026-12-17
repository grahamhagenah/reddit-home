# Elsewhere

**Retired.** [reddit.grahamhagenah.com](https://reddit.grahamhagenah.com) now redirects to
[start.grahamhagenah.com](https://start.grahamhagenah.com) ([its repo](https://github.com/grahamhagenah/start-page)),
which took over the Reddit chart and search, and where Reddit's homepage sends me now. The deploy publishes only
the redirect in `redirect/` (a subreddit's `?r=` goes along); the page below is kept for reference but no longer
built.

It was where Reddit's homepage sent me instead.

A painting filling the screen, with a quiet column beside it:

- A painting or photograph of the day, from the [Art Institute of Chicago](https://api.artic.edu/docs/)'s
  essential public-domain works, served from this site, hung in a real historical frame photographed by
  [The Met](https://www.metmuseum.org/about-the-met/policies-and-documents/open-access) (public domain), the
  same one all day, chosen to suit the painting's shape. The frames are cut out of The Met's photos
  by `tools/cut-frames.py` (run by hand; it needs Pillow), which can tone a black-and-white photo of a gilt
  frame to gold. Eleven frames: gilt, ebony, ebony with gilding, a blue one with silver ornament, and one
  inlaid with stone. On localhost, `?frame=met-461189` hangs a given one, to look at a new frame.
  Click it to look closely in a lightbox it grows into: zoom and drag around it, with a timer, and the time you've spent with
  each painting kept in the browser
- A quote of the day ([ZenQuotes](https://zenquotes.io)), the same all day and not repeated for months
- The newest post from each of three sites on [my news page](https://news.grahamhagenah.com), refreshed
  from its feed on each visit
- A bar chart of my Reddit time each day this past week, against the daily limit, from what the
  [Simple Reddit userscript](https://github.com/grahamhagenah/simple-reddit) records (on localhost, a labeled
  sample), with today's time, and a quiet search line back into Reddit: a single word opens that subreddit
  (`news` opens r/news), `u/name` a user, anything with spaces searches, and it says which as you type.
  With the userscript, it's the only way into a subreddit or a Reddit search. Going in takes a 10-second
  pause (counted only while the page is in view, and stopped by typing, Escape or Cancel), and past the
  userscript's daily limit the search closes until tomorrow. If the userscript's plain Reddit view stops being able
  to read Reddit's pages, a quiet line under the search says so

The build can also make something to read each day, rotating through a passage from a classic book
([Project Gutenberg](https://www.gutenberg.org)), a poem ([PoetryDB](https://poetrydb.org)) and Wikipedia's
featured article. It's set aside for now (`MAKE_READING` in `build.py`), so the build doesn't fetch it.

Reddit's homepage, Popular and All redirect here through that userscript.

## How it's built

`build.py` fetches everything for today and the next week and bakes it into `template.html`, so the page is
plain static HTML. A GitHub Action rebuilds it four times a day and publishes it to GitHub Pages; building
a week ahead means a skipped scheduled run never leaves the page stale.

    python3 build.py            # writes dist/index.html
    python3 build.py --sample   # from built-in sample data, without the network
    python3 -m unittest         # the readers, against saved samples

Each build publishes `status.json` alongside the page: which kind each day got, and anything that failed.

Each day's quote is kept in `cache/quotes.json`, which GitHub keeps between builds along with the books.

Standard library only. The books, rotation and passage length are at the top of `build.py`.
