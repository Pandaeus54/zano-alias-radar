# Zano Alias Radar

Availability, scoring and a new-alias feed for Zano aliases, from
public data only. Read-only: no wallet, no sign-in, no alias
registration, no purchase.

This is the fifth Zano Quest Ecosystem Contribution tool in this
series (after the fUSD Watch, the fUSD Reserve Verifier, the
Price-Feed & Oracle Consistency Monitor, and the Chain Health &
Fork-Readiness Monitor). Aliases are Zano's human-readable names for
payments: one alias per wallet, stored on-chain, used for payments,
dApp authentication and as identities in Zano Matrix. The explorer
lists 16,594 of them (7 Dec 2026) as a plain paginated list, with no
availability check, no new-alias feed and no quality scoring. This
tool fills that gap.

## What it does

- `alias check <name>` - checks one name live: AVAILABLE or TAKEN
  (exact match, case-insensitive), a 0-100 score with a breakdown,
  near-miss names, and rule warnings. One search (paginated as needed), no snapshot.
- `alias snapshot` - fetches the full alias list (about 830 calls,
  page size 20, 4 parallel workers, about 10-15 minutes) and stores
  `data/snapshot.json`, appending a diff to `data/history.jsonl`.
  Failed pages are retried in whole rounds before the command gives
  up honestly; a partial snapshot is never saved as complete.
- `alias new` - aliases first seen since the previous snapshot, plus
  changed and removed ones.
- `alias history` - stored snapshot rounds.
- `alias report` - builds `data/report.html`: a static page with a
  client-side search box, leaderboards, the full premium list, junk
  patterns and the new-alias feed. Works when opened straight from
  disk; no server, no API key, no wallet.

## Install and run

```sh
python3 -m pip install .
alias check aaron
alias snapshot
alias report
```

Or without installing, from the repo root:

```sh
PYTHONPATH=src python3 -m zano_alias_radar check aaron
```

## Scoring (0-100, public data only)

- Length (0-30): shorter is rarer; under 6 characters is premium.
- Dictionary word (0-25): the name is, or contains, a word from the
  curated wordlist shipped with the tool (`wordlist.txt`).
- Junk pattern (0-20): penalties for all-digit, all dash/dot,
  leading/trailing dash/dot, long repeated runs.
- Confusable (0-15): Levenshtein distance to already registered
  aliases; distance 1 means easy to confuse.
- Brand collision (0-10): 0 when the name matches the small curated
  brand list in `score.py`, which is labelled as curated, not
  official.

The score never claims a registration date, a price, or a market
value: none of that data exists in public sources.

## Data source and honest limits

The alias data comes from the explorer's **undocumented** endpoints,
found in the explorer frontend's own JavaScript and verified live
during the spike (7 Dec 2026):

- `GET https://api.explorer.zano.org/api/get_aliases_count`
- `GET https://api.explorer.zano.org/api/get_aliases/{offset}/{count}?search=...&filter=...`

The explorer's `zano_api` documentation page lists 13 methods and
no alias method. The operator can change or remove these endpoints
without notice. The tool therefore health-checks with a real method
(`get_aliases_count` or `get_info`) on every run, and fails honestly
(DEGRADED, no stale data shown as fresh) when the API does not
answer. A fallback reads the first 20 aliases from the `/aliases`
HTML page (`__NEXT_DATA__`); it only ever yields page 1, so it is a
degraded fallback, never a full snapshot. The bare endpoint
`https://explorer.zano.org/api` returns HTTP 500 even when every
method works, so it is never used as a health signal.

Other limits, stated here so they are not discovered by surprise:

- **No registration date exists.** Alias records carry no date or
  height (`block` and `transaction` are always null), and the record
  `id` is not a time order. "New" means first seen in a snapshot,
  never "registered on this date".
- **Length: docs vs chain.** The docs say aliases are 6-25
  characters. The chain accepts up to 255 (the core tests register
  a 255-character alias; two 255-character aliases exist live).
  This tool validates by the core rules (charset `a-z0-9.-`,
  1-255 accepted) and warns on names over 25 characters.
- **Short names are premium.** Below 6 characters a name cannot be
  registered by a regular user; short names are issued by the core
  team or through the Alias Auction. The auction site
  (`auction.zano.org`) is still `/soon`, not live, so no auction
  prices exist to quote.
- **Registration cost is an estimate.** The core formula is 10x the
  median fee (`get_alias_coast_from_fee`). At the live default fee
  of 0.01 ZANO that is about 0.1 ZANO. An estimate from the core
  formula plus the live fee, never a guaranteed price.
- **Comments are temporary.** Alias comments are stored on-chain
  only until checkpoint pruning, so the tool never treats a comment
  as permanent data.
- **Records can change.** An alias address or comment can change
  through an UPDATE_ALIAS transaction, so snapshot diffs report
  changed records, not only new ones.
- **Search is a substring match.** The explorer search matches
  case-insensitive substrings, so availability is always decided by
  an exact match over the results, never by "the result list is
  empty" alone.

## Files

- `src/zano_alias_radar/fetch.py` - explorer API client (page 20,
  retry 8, HTML fallback)
- `src/zano_alias_radar/score.py` - core-rule validation and scoring
- `src/zano_alias_radar/snapshot.py` - full snapshot, diff, history
- `src/zano_alias_radar/report.py` - static HTML report
- `src/zano_alias_radar/cli.py` - commands
- `wordlist.txt` - curated wordlist for the dictionary component
- `data/snapshot.json` - latest full snapshot (compact)
- `data/history.jsonl` - one entry per snapshot
- `data/report.html` - static report

## License

MIT. See LICENSE.
