# Elsewhere

Where Reddit's homepage sends me instead: [reddit.grahamhagenah.com](https://reddit.grahamhagenah.com).

A dashboard:

- A painting or photograph of the day, from the [Art Institute of Chicago](https://api.artic.edu/docs/)'s
  essential public-domain works, served from this site
- Something to read each day, rotating through a passage from a classic book
  ([Project Gutenberg](https://www.gutenberg.org)), a poem ([PoetryDB](https://poetrydb.org)) and Wikipedia's
  featured article
- A quote, different every visit ([ZenQuotes](https://zenquotes.io))
- A button to [my news page](https://news.grahamhagenah.com)
- A Reddit card: a quiet search bar back into Reddit (`r/name` or `u/name` goes straight there, anything else
  searches), and a calendar of my Reddit time this month from what the
  [Simple Reddit userscript](https://github.com/grahamhagenah/simple-reddit) records

Reddit's homepage, Popular and All redirect here through that userscript.

## How it's built

`build.py` fetches everything for today and the next week and bakes it into `template.html`, so the page is
plain static HTML. A GitHub Action rebuilds it four times a day and publishes it to GitHub Pages; building
a week ahead means a skipped scheduled run never leaves the page stale.

    python3 build.py            # writes dist/index.html
    python3 build.py --sample   # from built-in sample data, without the network
    python3 -m unittest         # the readers, against saved samples

Each build publishes `status.json` alongside the page: which kind each day got, and anything that failed.

Standard library only. The books, rotation and passage length are at the top of `build.py`.
