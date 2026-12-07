"""Validation and scoring for Zano aliases.

Rules come from the Zano core source and docs (spike, 7 Dec 2026),
not from guesses:

- Charset: a-z, 0-9, dot, hyphen only. Core validate_alias_name()
  checks size <= ALIAS_NAME_MAX_LEN and that byte alphabet; there is
  no minimum length in that function, and uppercase letters are
  rejected by the core (the explorer search API is case-insensitive,
  so "AARON" still finds "aaron", but "Aaron" cannot be registered
  as typed).
- Length: docs say minimum 6, maximum 25. The chain accepts up to
  255 (core tests register a 255-character alias; two 255-character
  aliases exist live). So 26-255 is VALID on-chain but gets a low
  pattern score, and the docs-vs-chain contradiction is stated, not
  hidden.
- Short names below 6 characters are premium: they cannot be
  registered by a regular user and are issued by the core team or
  through the Alias Auction (auction.zano.org is still /soon, not
  live, so no auction prices exist to quote).
- Registration cost is 10x the median fee (core
  get_alias_coast_from_fee). At the live default fee of 0.01 ZANO
  that is about 0.1 ZANO: an ESTIMATE from the core formula plus the
  live fee, never a guaranteed price.

Scoring is 0-100 from public data only. It never claims a
registration date (no record carries one), a price, or a market
value. Components:

- length (0-30): shorter is rarer; under 6 is premium.
- dictionary word (0-25): exact word, or a wordlist word inside the
  name, from the curated wordlist shipped with the tool.
- junk pattern (0-20): penalties for all-digit, all dash/dot,
  leading/trailing dash/dot, long repeated runs.
- confusable (0-15): Levenshtein distance to already registered
  aliases; distance 1 means easy to confuse.
- brand collision (0-10): 0 when the name (or a part of it) matches
  the small curated brand list, which is labelled as curated, not
  official.
"""

import os
import re

VALID_CHARS = set("abcdefghijklmnopqrstuvwxyz0123456789.-")
CHAIN_MAX_LEN = 255
DOCS_MAX_LEN = 25
PUBLIC_MIN_LEN = 6

# Curated brand / project names. This is a small hand-made list, NOT
# an official registry, and the report labels it as such.
BRANDS = {
    "zano", "bitcoin", "ethereum", "monero", "binance", "coinbase",
    "kraken", "google", "apple", "amazon", "microsoft", "facebook",
    "meta", "twitter", "telegram", "discord", "paypal", "visa",
    "mastercard", "tesla", "netflix", "spotify", "nike", "adidas",
    "coca", "pepsi", "samsung", "sony", "intel", "nvidia", "tether",
    "usdt", "usdc", "dai", "solana", "cardano", "polkadot", "dogecoin",
    "litecoin", "ripple", "xrp", "chainlink", "uniswap", "opensea",
    "ledger", "trezor", "metamask", "trustwallet", "exodus",
}

__all__ = [
    "VALID_CHARS",
    "CHAIN_MAX_LEN",
    "DOCS_MAX_LEN",
    "PUBLIC_MIN_LEN",
    "BRANDS",
    "validate_name",
    "levenshtein",
    "load_wordlist",
    "default_wordlist_path",
    "is_junk",
    "score_alias",
]


def validate_name(name):
    """Validate a name against the core rules.

    Returns (valid, issues) where issues is a list of
    (severity, text) with severity "error" or "warning". `valid` is
    False when any error is present; warnings do not block.
    """
    issues = []
    if not name:
        return False, [("error", "empty name")]
    if len(name) > CHAIN_MAX_LEN:
        issues.append(("error", "longer than %d characters: the chain "
                      "accepts at most %d" % (CHAIN_MAX_LEN, CHAIN_MAX_LEN)))
    bad = sorted(set(ch for ch in name if ch not in VALID_CHARS))
    if bad:
        if any(ch.isupper() for ch in bad):
            issues.append(("error", "uppercase letters are rejected by "
                          "the core alias rules (a-z, 0-9, dot, hyphen "
                          "only); the explorer search is case-insensitive, "
                          "so the lowercase form can still be checked"))
        else:
            issues.append(("error", "invalid characters: %s (allowed: "
                          "a-z, 0-9, dot, hyphen)" % "".join(bad)))
    if len(name) < PUBLIC_MIN_LEN:
        issues.append(("warning", "shorter than %d characters: cannot be "
                      "registered by a regular user; short names are "
                      "issued by the core team or through the Alias "
                      "Auction" % PUBLIC_MIN_LEN))
    if len(name) > DOCS_MAX_LEN:
        issues.append(("warning", "longer than %d characters: the docs "
                      "say %d is the maximum, but the chain accepts up "
                      "to %d (two %d-character aliases exist live); "
                      "valid on-chain, but hard to type and remember"
                      % (DOCS_MAX_LEN, DOCS_MAX_LEN, CHAIN_MAX_LEN,
                         CHAIN_MAX_LEN)))
    valid = not any(sev == "error" for sev, _text in issues)
    return valid, issues


def levenshtein(a, b):
    """Plain edit distance (stdlib only, no dependencies)."""
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i]
        for j, cb in enumerate(b, 1):
            current.append(min(
                previous[j] + 1,
                current[j - 1] + 1,
                previous[j - 1] + (0 if ca == cb else 1),
            ))
        previous = current
    return previous[len(b)]


def default_wordlist_path():
    """Path of the wordlist shipped with the tool.

    Tries, in order: ./wordlist.txt (current directory), the repo
    root (two levels above this package), and this package's own
    directory (so an installed copy still finds one). Returns the
    first path that exists, or the repo-root path when none does.
    """
    here = os.path.dirname(os.path.abspath(__file__))
    repo_root = os.path.dirname(os.path.dirname(here))
    candidates = [
        os.path.join(os.getcwd(), "wordlist.txt"),
        os.path.join(repo_root, "wordlist.txt"),
        os.path.join(here, "wordlist.txt"),
    ]
    for path in candidates:
        if os.path.exists(path):
            return path
    return candidates[1]


def load_wordlist(path=None):
    """Load the curated wordlist; returns a set of lowercase words."""
    path = path or default_wordlist_path()
    words = set()
    try:
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                word = line.strip().lower()
                if word and not word.startswith("#"):
                    words.add(word)
    except OSError:
        return set()
    return words


def _parts(name):
    """Split a name on dots and hyphens into non-empty parts."""
    return [part for part in re.split(r"[.\-]+", name) if part]


def is_junk(name):
    """True when the name looks like junk: no letters, or only
    repeated punctuation/digits. Seen live: '------', '---000',
    '000000000000'."""
    if not name:
        return True
    if re.fullmatch(r"[0-9]+", name):
        return True
    if re.fullmatch(r"[.\-]+", name):
        return True
    if re.fullmatch(r"[0-9.\-]+", name) and not re.search(r"[a-z]", name):
        return True
    return False


def _length_score(name):
    length = len(name)
    if length < PUBLIC_MIN_LEN:
        return 30
    if length <= 8:
        return 26
    if length <= 12:
        return 20
    if length <= 16:
        return 14
    if length <= DOCS_MAX_LEN:
        return 8
    return 2


def _word_score(name, wordlist):
    lowered = name.lower()
    if lowered in wordlist:
        return 25
    for part in _parts(lowered):
        if len(part) >= 3 and part in wordlist:
            return 12
    for word in wordlist:
        if len(word) >= 4 and word in lowered:
            return 12
    return 0


def _junk_score(name):
    score = 20
    if re.fullmatch(r"[0-9]+", name):
        score -= 10
    if re.fullmatch(r"[.\-]+", name):
        score -= 12
    if name[:1] in ".-" or name[-1:] in ".-":
        score -= 8
    if re.search(r"(.)\1{3,}", name):
        score -= 6
    if "---" in name or "..." in name:
        score -= 6
    return max(0, score)


def _confusable_score(name, known_aliases):
    lowered = name.lower()
    best = None
    best_match = None
    for other in known_aliases:
        other_lower = str(other).lower()
        if other_lower == lowered:
            return 0, other
        distance = levenshtein(lowered, other_lower)
        if best is None or distance < best:
            best = distance
            best_match = other
    if best is None:
        return 15, None
    if best <= 1:
        return 0, best_match
    if best == 2:
        return 7, best_match
    return 15, best_match


def _brand_score(name):
    lowered = name.lower()
    if lowered in BRANDS:
        return 0
    for part in _parts(lowered):
        if part in BRANDS:
            return 0
    return 10


def score_alias(name, known_aliases=None, wordlist=None, brands=None):
    """Score a name 0-100 from public data only.

    known_aliases: iterable of already registered alias strings used
    for the confusable check (search results for `check`, the full
    snapshot for `report`). wordlist: set of words; when None, the
    shipped wordlist is loaded. brands: set of brand names; when
    None, the curated BRANDS list is used.

    Returns (total, breakdown) where breakdown maps each component
    name to its points, plus "closest" (nearest registered alias or
    None) and "closest_distance" (int or None).
    """
    known_aliases = list(known_aliases or [])
    wordlist = wordlist if wordlist is not None else load_wordlist()
    brands = brands if brands is not None else BRANDS
    lowered = name.lower()

    length_points = _length_score(name)
    word_points = _word_score(name, wordlist)
    junk_points = _junk_score(name)
    confusable_points, closest = _confusable_score(name, known_aliases)
    if closest is not None:
        closest_distance = levenshtein(lowered, str(closest).lower())
    else:
        closest_distance = None
    if lowered in brands or any(part in brands for part in _parts(lowered)):
        brand_points = 0
    else:
        brand_points = 10

    total = (length_points + word_points + junk_points
             + confusable_points + brand_points)
    breakdown = {
        "length": length_points,
        "word": word_points,
        "junk": junk_points,
        "confusable": confusable_points,
        "brand": brand_points,
        "closest": closest,
        "closest_distance": closest_distance,
    }
    return total, breakdown
