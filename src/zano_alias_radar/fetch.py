"""Fetch layer for the Zano Alias Radar.

Reads alias data from the Zano explorer's public API. The alias
endpoints are NOT documented on the explorer's zano_api page (13
methods, no alias method); they were found in the explorer frontend's
own JavaScript and verified live during the spike (7 Dec 2026):

  GET https://api.explorer.zano.org/api/get_aliases_count
      -> {"aliasesAmount": 16594, "premiumAliasesAmount": 38}
  GET https://api.explorer.zano.org/api/get_aliases/{offset}/{count}
      ?search=...&filter=...
      -> JSON array of alias records, X-Total-Count header

The bare endpoint https://explorer.zano.org/api returns HTTP 500, so
a health check must call a real method (get_aliases_count or
get_info), never the bare /api path.

Transport note (spike, 7 Dec 2026): page size 100 fails 6/6 through
urllib from this VM (IncompleteRead / RemoteDisconnected) while the
same request succeeds through curl, so this is a local transport
artifact, not a server limit. This module therefore uses page size 20
with up to 8 retries and backoff. Do not raise the page size.
Retries were raised from 5 to 8 during the build verification
(7 Dec 2026): a full parallel snapshot run lost one page (offset
320) after 5 retries in a bad connection window, while the same
offset answered fine minutes later through both curl and urllib.
The longer backoff (up to 16 s, about 31 s total window) covers
those windows; the tool still fails honestly when a page cannot be
fetched at all.
"""

import http.client
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser

API_BASE = "https://api.explorer.zano.org/api"
PUBLIC_BASE = "https://explorer.zano.org/api"
ALIASES_PAGE_URL = "https://explorer.zano.org/aliases"

PAGE_SIZE = 20
MAX_RETRIES = 8
RETRY_BACKOFF = (0.5, 1.0, 2.0, 4.0, 8.0, 16.0, 16.0)
USER_AGENT = "zano-alias-radar/0.1.0 (read-only public API client)"

__all__ = [
    "API_BASE",
    "PUBLIC_BASE",
    "PAGE_SIZE",
    "MAX_RETRIES",
    "FetchError",
    "http_get",
    "http_get_json",
    "get_aliases_count",
    "get_aliases_page",
    "search_aliases",
    "check_availability",
    "get_info",
    "health_check",
    "fetch_aliases_html_fallback",
]


class FetchError(Exception):
    """A fetch failed after all retries, or the response was unusable."""


def http_get(url, timeout=30):
    """GET a URL, return (body_bytes, headers_dict).

    Retries up to MAX_RETRIES on transient failures (connection
    reset, incomplete read, timeout, HTTP 429 / 5xx). HTTP 4xx other
    than 429 is a hard failure and is not retried.
    """
    last_error = None
    for attempt in range(MAX_RETRIES):
        try:
            request = urllib.request.Request(
                url, headers={"User-Agent": USER_AGENT}
            )
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return response.read(), dict(response.headers)
        except urllib.error.HTTPError as exc:
            last_error = FetchError(
                "HTTP %s for %s" % (exc.code, url)
            )
            if exc.code == 429 or 500 <= exc.code < 600:
                pass  # retryable below
            else:
                raise last_error
        except (urllib.error.URLError, TimeoutError, ConnectionError,
                OSError, http.client.HTTPException) as exc:
            # http.client.HTTPException covers IncompleteRead and
            # RemoteDisconnected, the two failures seen live from this
            # VM when a response is cut short mid-read.
            last_error = FetchError("request failed for %s: %s" % (url, exc))
        if attempt < MAX_RETRIES - 1:
            time.sleep(RETRY_BACKOFF[min(attempt, len(RETRY_BACKOFF) - 1)])
    raise last_error


def http_get_json(url, timeout=30):
    """GET a URL and parse the body as JSON."""
    body, _headers = http_get(url, timeout=timeout)
    try:
        return json.loads(body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise FetchError("bad JSON from %s: %s" % (url, exc))


def get_aliases_count(base=API_BASE):
    """Return (total_aliases, premium_aliases) from get_aliases_count."""
    data = http_get_json(base + "/get_aliases_count")
    try:
        return int(data["aliasesAmount"]), int(data["premiumAliasesAmount"])
    except (KeyError, TypeError, ValueError) as exc:
        raise FetchError("unexpected get_aliases_count body: %r (%s)" % (data, exc))


def get_aliases_page(offset, count=PAGE_SIZE, search="all", filter="all",
                     base=API_BASE):
    """Fetch one page of alias records.

    Returns (records, total) where total comes from the X-Total-Count
    response header. `search` is a case-insensitive substring match
    server-side; `filter` is "all" or "premium" (any other value is
    silently ignored by the server, so only those two are used here).
    """
    query = urllib.parse.urlencode({"search": search, "filter": filter})
    url = "%s/get_aliases/%d/%d?%s" % (base, offset, count, query)
    body, headers = http_get(url)
    try:
        records = json.loads(body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise FetchError("bad JSON from %s: %s" % (url, exc))
    if not isinstance(records, list):
        raise FetchError("unexpected get_aliases body from %s: %r" % (url, records))
    total = None
    for key, value in headers.items():
        if key.lower() == "x-total-count":
            try:
                total = int(value)
            except ValueError:
                total = None
    return records, total


def search_aliases(name, base=API_BASE, max_pages=100):
    """Search for a name; return (records, total).

    The server matches case-insensitive substrings, so the result
    list contains near-misses as well as any exact match. Pages are
    fetched until the total is covered or max_pages is reached.
    """
    records, total = get_aliases_page(0, PAGE_SIZE, search=name, base=base)
    all_records = list(records)
    if total is None:
        return all_records, len(all_records)
    offset = PAGE_SIZE
    pages = 1
    while len(all_records) < total and pages < max_pages:
        page, _total = get_aliases_page(offset, PAGE_SIZE, search=name, base=base)
        if not page:
            break
        all_records.extend(page)
        offset += PAGE_SIZE
        pages += 1
    return all_records, total


def check_availability(name, base=API_BASE):
    """Check one name.

    Returns (verdict, matched_record, candidates, total) where verdict
    is "AVAILABLE" or "TAKEN". Availability is an exact match,
    case-insensitive, over the search results: an empty result list is
    NOT enough on its own, because the search is a substring match.
    """
    records, total = search_aliases(name, base=base)
    lowered = name.lower()
    matched = None
    for record in records:
        if str(record.get("alias", "")).lower() == lowered:
            matched = record
            break
    verdict = "TAKEN" if matched is not None else "AVAILABLE"
    return verdict, matched, records, total


def get_info(base=PUBLIC_BASE):
    """Fetch explorer get_info (used as a health check and for the live fee)."""
    data = http_get_json(base + "/get_info/4294967295")
    try:
        result = data["result"]
    except (KeyError, TypeError) as exc:
        raise FetchError("unexpected get_info body: %r (%s)" % (data, exc))
    return result


def health_check():
    """Check the feeds this tool depends on.

    Returns a dict: {"aliases_count": bool, "get_info": bool, ...}.
    The bare /api path is deliberately NOT used: it returns 500 even
    when every method works, so it cannot be a health signal.
    """
    status = {"aliases_count": False, "get_info": False}
    try:
        get_aliases_count()
        status["aliases_count"] = True
    except FetchError:
        pass
    try:
        get_info()
        status["get_info"] = True
    except FetchError:
        pass
    status["ok"] = status["aliases_count"] and status["get_info"]
    return status


class _NextDataParser(HTMLParser):
    """Extract the __NEXT_DATA__ JSON blob from an explorer HTML page."""

    def __init__(self):
        super().__init__()
        self._in_next_data = False
        self.next_data = None

    def handle_starttag(self, tag, attrs):
        if tag == "script":
            attrs_dict = dict(attrs)
            if attrs_dict.get("id") == "__NEXT_DATA__":
                self._in_next_data = True

    def handle_data(self, data):
        if self._in_next_data and self.next_data is None:
            try:
                self.next_data = json.loads(data)
            except ValueError:
                self.next_data = None

    def handle_endtag(self, tag):
        if tag == "script":
            self._in_next_data = False


def fetch_aliases_html_fallback():
    """Fallback: first 20 aliases from the explorer HTML page.

    Parses __NEXT_DATA__ pageProps.aliases from /aliases. This only
    ever yields page 1 (the server ignores ?page=), so it is a
    degraded fallback, never a full snapshot. Returns
    (records, total, premium) or raises FetchError.
    """
    body, _headers = http_get(ALIASES_PAGE_URL)
    parser = _NextDataParser()
    try:
        parser.feed(body.decode("utf-8"))
    except UnicodeDecodeError as exc:
        raise FetchError("bad HTML from %s: %s" % (ALIASES_PAGE_URL, exc))
    if parser.next_data is None:
        raise FetchError("no __NEXT_DATA__ found in %s" % ALIASES_PAGE_URL)
    try:
        props = parser.next_data["props"]["pageProps"]
        records = props["aliases"]
        total = int(props["aliasesAmount"])
        premium = int(props["premiumAliasesAmount"])
    except (KeyError, TypeError, ValueError) as exc:
        raise FetchError("unexpected __NEXT_DATA__ shape: %s" % exc)
    return records, total, premium
