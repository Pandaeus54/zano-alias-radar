# Changelog

All notable changes to this project will be documented in this file.

## 0.1.0 - 2026-12-07

- First release.
- Feeds: undocumented explorer endpoints get_aliases_count and
  get_aliases (page 20, retry 8), get_info as a health check, HTML
  __NEXT_DATA__ fallback (page 1 only, degraded).
- Commands: check, new, snapshot, history, report. Exit codes 0 / 1.
- Scoring 0-100: length, dictionary word (curated wordlist),
  junk pattern, confusable (Levenshtein), brand collision (curated
  list). Validation follows the core rules (charset a-z0-9.-, 1-255
  accepted, under 6 is premium, over 25 warns about the docs-vs-chain
  contradiction).
- Snapshot diffing: new / changed / removed, from history.jsonl;
  "new" means first seen in a snapshot, never a registration date.
- Report: static HTML with a client-side search box, leaderboards,
  the full premium list, junk patterns and the new-alias feed.
- 40+ unit tests with mocked fetch and spike fixtures.
