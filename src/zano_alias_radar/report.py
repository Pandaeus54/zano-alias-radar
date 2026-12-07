"""Static HTML report for the Zano Alias Radar.

The report is the main product of this tool: a single self-contained
page that works when opened straight from disk, with no server, no
API key and no wallet. The snapshot is embedded in the page as JSON
(so file:// works; fetching snapshot.json over file:// is blocked by
browsers), and the same compact snapshot is also written to
data/snapshot.json for the CLI commands.

The client-side search box mirrors the Python scoring (length, word,
junk, confusable Levenshtein, brand) so a name can be checked
without a server round-trip. All honest limits are stated on the
page: "new" means first seen in a snapshot, never a registration
date; the alias endpoints are undocumented; comments are temporary.
"""

import html
import json
import os

from zano_alias_radar import score as score_mod
from zano_alias_radar.snapshot import HISTORY_FILE, SNAPSHOT_FILE, load_history, load_snapshot

REPORT_FILE = "report.html"

__all__ = ["REPORT_FILE", "write_report"]


def _leaderboards(snapshot, wordlist):
    aliases = snapshot["aliases"]
    by_length = sorted(aliases, key=lambda item: (len(item["alias"]), item["alias"]))
    shortest = by_length[:15]
    words = [item for item in aliases if item["alias"].lower() in wordlist][:15]
    numeric = [item for item in aliases
               if item["alias"].isdigit()][:15]
    premium = [item for item in aliases if len(item["alias"]) < 6]
    junk = [item for item in aliases
            if score_mod.is_junk(item["alias"])][:15]
    junk_count = sum(1 for item in aliases if score_mod.is_junk(item["alias"]))
    matrix_count = sum(1 for item in aliases if item["matrix"])
    commented = sum(1 for item in aliases if item["comment"])
    return {
        "shortest": shortest,
        "words": words,
        "numeric": numeric,
        "premium": premium,
        "junk": junk,
        "junk_count": junk_count,
        "matrix_count": matrix_count,
        "commented": commented,
    }


def _alias_link(item):
    alias = html.escape(item["alias"])
    address = html.escape(item["address"] or "")
    flags = []
    if len(item["alias"]) < 6:
        flags.append("premium")
    if item["matrix"]:
        flags.append("matrix")
    if item["comment"]:
        flags.append("comment: " + item["comment"])
    flag_text = (" [" + ", ".join(flags) + "]") if flags else ""
    return "<li><code>%s</code> <span class=\"addr\">%s</span>%s</li>" % (
        alias, address, html.escape(flag_text))


def _section(title, items, empty_text="none"):
    if not items:
        body = "<p>%s</p>" % html.escape(empty_text)
    else:
        body = "<ul>\n" + "\n".join(_alias_link(item) for item in items) + "\n</ul>"
    return "<h2>%s</h2>\n%s" % (html.escape(title), body)


JS_SCORE = r"""
var WORDS = window.ALIAS_WORDS || [];
var BRANDS = window.ALIAS_BRANDS || [];
var ALIASES = (window.ALIAS_SNAPSHOT && window.ALIAS_SNAPSHOT.aliases) || [];
function lev(a, b) {
  if (a === b) return 0;
  var prev = [], cur = [], i, j;
  for (j = 0; j <= b.length; j++) prev[j] = j;
  for (i = 1; i <= a.length; i++) {
    cur = [i];
    for (j = 1; j <= b.length; j++) {
      cur[j] = Math.min(prev[j] + 1, cur[j - 1] + 1,
        prev[j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1));
    }
    prev = cur;
  }
  return prev[b.length];
}
function scoreName(name) {
  var len = name.length, pts = {length: 0, word: 0, junk: 0, confusable: 0, brand: 0};
  if (len < 6) pts.length = 30;
  else if (len <= 8) pts.length = 26;
  else if (len <= 12) pts.length = 20;
  else if (len <= 16) pts.length = 14;
  else if (len <= 25) pts.length = 8;
  else pts.length = 2;
  var parts = name.split(/[.\-]+/).filter(function (p) { return p; });
  if (WORDS.indexOf(name) >= 0) pts.word = 25;
  else if (parts.some(function (p) { return p.length >= 3 && WORDS.indexOf(p) >= 0; })) pts.word = 12;
  else if (WORDS.some(function (w) { return w.length >= 4 && name.indexOf(w) >= 0; })) pts.word = 12;
  pts.junk = 20;
  if (/^[0-9]+$/.test(name)) pts.junk -= 10;
  if (/^[.\-]+$/.test(name)) pts.junk -= 12;
  if (/^[.\-]/.test(name) || /[.\-]$/.test(name)) pts.junk -= 8;
  if (/(.)\1{3,}/.test(name)) pts.junk -= 6;
  if (name.indexOf("---") >= 0 || name.indexOf("...") >= 0) pts.junk -= 6;
  if (pts.junk < 0) pts.junk = 0;
  var best = null, bestName = null;
  ALIASES.forEach(function (item) {
    var d = lev(name, item.alias.toLowerCase());
    if (best === null || d < best) { best = d; bestName = item.alias; }
  });
  if (best === null) pts.confusable = 15;
  else if (best <= 1) pts.confusable = 0;
  else if (best === 2) pts.confusable = 7;
  else pts.confusable = 15;
  pts.brand = 10;
  if (BRANDS.indexOf(name) >= 0 || parts.some(function (p) { return BRANDS.indexOf(p) >= 0; })) pts.brand = 0;
  pts.total = pts.length + pts.word + pts.junk + pts.confusable + pts.brand;
  pts.closest = bestName;
  pts.closestDistance = best;
  return pts;
}
function doCheck() {
  var q = document.getElementById("q").value.trim().toLowerCase();
  var out = document.getElementById("result");
  if (!q) { out.innerHTML = ""; return; }
  var bad = q.split("").filter(function (c) { return "abcdefghijklmnopqrstuvwxyz0123456789.-".indexOf(c) < 0; });
  if (bad.length) { out.innerHTML = "<p><b>Invalid:</b> characters not allowed by the core alias rules: " + bad.join(" ") + " (allowed: a-z, 0-9, dot, hyphen).</p>"; return; }
  var exact = null, cands = [];
  ALIASES.forEach(function (item) {
    var a = item.alias.toLowerCase();
    if (a === q) exact = item;
    else if (a.indexOf(q) >= 0) cands.push(item.alias);
  });
  var s = scoreName(q);
  var warn = "";
  if (q.length < 6) warn += "<p>Warning: shorter than 6 characters, cannot be registered by a regular user (short names are issued by the core team or through the Alias Auction).</p>";
  if (q.length > 25) warn += "<p>Warning: longer than 25 characters. The docs say 25 is the maximum, but the chain accepts up to 255; valid on-chain, hard to type and remember.</p>";
  var h = "<p><b>" + q + "</b>: " + (exact ? "TAKEN" : "AVAILABLE") + "</p>";
  h += "<p>Score " + s.total + "/100 (length " + s.length + ", word " + s.word + ", junk " + s.junk + ", confusable " + s.confusable + ", brand " + s.brand + ").</p>";
  if (s.closest) h += "<p>Closest registered alias: <code>" + s.closest + "</code> (edit distance " + s.closestDistance + ").</p>";
  if (cands.length) h += "<p>Near-matches: " + cands.slice(0, 10).map(function (c) { return "<code>" + c + "</code>"; }).join(", ") + "</p>";
  h += warn;
  out.innerHTML = h;
}
document.getElementById("q").addEventListener("input", doCheck);
"""


def write_report(data_dir):
    """Build data/report.html from data/snapshot.json + history.

    Raises FileNotFoundError when no snapshot exists yet (run
    `alias snapshot` first).
    """
    snapshot = load_snapshot(data_dir)
    if snapshot is None:
        raise FileNotFoundError(
            "no snapshot in %s yet; run `alias snapshot` first" % data_dir
        )
    history = load_history(data_dir)
    wordlist = sorted(score_mod.load_wordlist())
    boards = _leaderboards(snapshot, set(wordlist))
    latest = history[-1] if history else None

    feed_html = ""
    if latest is None:
        feed_html = "<p>No snapshot history yet.</p>"
    elif latest.get("new_count", 0) == 0 and latest.get("changed_count", 0) == 0 \
            and latest.get("removed_count", 0) == 0:
        feed_html = "<p>No new, changed or removed aliases since the previous snapshot.</p>"
    else:
        feed_html = "<p>Since the previous snapshot (%s): %d new, %d changed, %d removed.</p>" % (
            html.escape(str(latest["ts"])),
            latest.get("new_count", 0),
            latest.get("changed_count", 0),
            latest.get("removed_count", 0),
        )
        if latest.get("new"):
            feed_html += "<p>New: " + ", ".join(
                "<code>%s</code>" % html.escape(a) for a in latest["new"][:30]) + "</p>"
        if latest.get("changed"):
            feed_html += "<p>Changed: " + ", ".join(
                "<code>%s</code>" % html.escape(a) for a in latest["changed"][:30]) + "</p>"
        if latest.get("removed"):
            feed_html += "<p>Removed from listing: " + ", ".join(
                "<code>%s</code>" % html.escape(a) for a in latest["removed"][:30]) + "</p>"

    # The snapshot is embedded as JSON inside a <script> block, so a
    # "</" sequence in the data (for example a comment containing
    # "</script>") must be escaped, or it would close the script tag.
    # "\/" is a valid JSON escape and keeps the data intact.
    embedded = json.dumps(snapshot, ensure_ascii=False).replace("</", "<\\/")
    words_json = json.dumps(wordlist, ensure_ascii=False).replace("</", "<\\/")
    brands_json = json.dumps(sorted(score_mod.BRANDS),
                             ensure_ascii=False).replace("</", "<\\/")

    page = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Zano Alias Radar</title>
<style>
body { font-family: sans-serif; max-width: 900px; margin: 2em auto; padding: 0 1em; }
code { background: #f0f0f0; padding: 0 3px; }
.addr { color: #666; font-size: 0.85em; word-break: break-all; }
input { width: 100%%; padding: 0.6em; font-size: 1.1em; }
.warn { background: #fff8e1; border-left: 4px solid #f0ad4e; padding: 0.5em 1em; }
</style>
</head>
<body>
<h1>Zano Alias Radar</h1>
<p>Availability, scoring and a live feed for Zano aliases (the human-readable names for private payments). Data as of <b>%s</b>, from the public explorer API. Total <b>%d</b> aliases, <b>%d</b> premium, <b>%d</b> connected to Zano Matrix, <b>%d</b> with a comment.</p>
<div class="warn">
<p><b>Read this first.</b> "New" below means first seen in a snapshot, never a registration date: alias records carry no registration date or height. Alias data comes from the explorer's <i>undocumented</i> get_aliases endpoint; if that endpoint changes, this page goes stale honestly instead of pretending to be fresh. Comments are temporary (pruned at checkpoints). Registration costs about 0.1 ZANO by the core formula (10x the median fee): an estimate, not a guaranteed price. The Alias Auction is not live yet, so no auction prices exist.</p>
</div>
<h2>Check a name</h2>
<p><input id="q" type="text" placeholder="type an alias, e.g. valkyra" autocomplete="off"></p>
<div id="result"></div>
<h2>New since the previous snapshot</h2>
%s
%s
%s
%s
%s
%s
<p>Snapshots stored: %d. Scoring: length 0-30, dictionary word 0-25, junk pattern 0-20, confusable 0-15, brand 0-10. The brand list is small and curated, not an official registry. The wordlist is a hand-curated list of common English words and first names, used only as a heuristic.</p>
<script>
window.ALIAS_SNAPSHOT = %s;
window.ALIAS_WORDS = %s;
window.ALIAS_BRANDS = %s;
%s
</script>
</body>
</html>
""" % (
        html.escape(str(snapshot["fetched_at"])),
        snapshot["total"],
        snapshot["premium"],
        boards["matrix_count"],
        boards["commented"],
        feed_html,
        _section("Shortest aliases (top 15)", boards["shortest"]),
        _section("Dictionary-word aliases (top 15)", boards["words"]),
        _section("Numeric aliases (top 15)", boards["numeric"]),
        _section("Premium aliases (all %d, under 6 characters)" % len(boards["premium"]),
                 boards["premium"]),
        _section("Junk-pattern aliases (%d total, top 15)" % boards["junk_count"],
                 boards["junk"]),
        len(history),
        embedded,
        words_json,
        brands_json,
        JS_SCORE,
    )
    report_path = os.path.join(data_dir, REPORT_FILE)
    with open(report_path, "w", encoding="utf-8") as handle:
        handle.write(page)
    return report_path
