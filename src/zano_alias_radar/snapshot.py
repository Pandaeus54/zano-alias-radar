"""Snapshot and diff for the Zano Alias Radar.

A full snapshot fetches every alias through the undocumented
get_aliases endpoint, page size 20, with up to 4 parallel workers
(stdlib ThreadPoolExecutor) and a polite 100-200 ms delay per call.
At ~16,594 aliases that is ~830 calls: about 10-15 minutes with the
retries the flaky VM transport needs (the first full run took 722.9 s). The command says so in its
output; it never pretends to be fast.

The snapshot is the only source of "new alias" information: alias
records carry no registration date or height (block and transaction
are always null), and the record id is NOT a time order, so "new"
means "first seen in this snapshot", never "registered on this
date". A diff also reports changed records (address or comment can
change through an UPDATE_ALIAS transaction) and removed records
(aliases no longer listed).

History is a JSONL file, one entry per snapshot, newest last.
"""

import json
import os
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone

from zano_alias_radar import fetch as fetch_mod

SNAPSHOT_FILE = "snapshot.json"
HISTORY_FILE = "history.jsonl"
WORKERS = 4
POLITE_DELAY = 0.15
# Retry rounds over failed offsets. The VM's egress proxy cuts
# responses mid-body in correlated bad windows (a page can fail 8
# retries in a row, then answer fine minutes later), so one pass is
# not enough: failed offsets are retried in whole rounds, with a
# pause between rounds, before the snapshot gives up honestly.
SNAPSHOT_ROUNDS = 4
ROUND_PAUSE_S = 20.0

__all__ = [
    "SNAPSHOT_FILE",
    "HISTORY_FILE",
    "WORKERS",
    "SnapshotError",
    "compact_record",
    "take_snapshot",
    "load_snapshot",
    "load_history",
    "diff_snapshots",
    "latest_diff",
]


class SnapshotError(Exception):
    """A snapshot could not be completed honestly."""


def compact_record(record):
    """Keep only the fields the tool uses. block/transaction are
    always null in the live API, so they are dropped, not stored."""
    return {
        "id": record.get("id"),
        "alias": record.get("alias"),
        "address": record.get("address"),
        "comment": record.get("comment") or "",
        "enabled": bool(record.get("enabled", True)),
        "matrix": bool(record.get("hasMatrixConnection", False)),
    }


def _fetch_page(offset, delay=POLITE_DELAY):
    time.sleep(delay)
    records, _total = fetch_mod.get_aliases_page(offset, fetch_mod.PAGE_SIZE)
    return offset, records


def _fetch_offsets(offsets, workers):
    """Fetch one round of offsets in parallel.

    Returns (records_by_offset, failed_offsets). A failed offset is
    reported, not raised: the caller decides whether to retry the
    round.
    """
    records = {}
    failed = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {
            pool.submit(_fetch_page, offset): offset for offset in offsets
        }
        for future in as_completed(futures):
            offset = futures[future]
            try:
                _off, page = future.result()
                records[offset] = page
            except fetch_mod.FetchError:
                failed.append(offset)
    return records, failed


def take_snapshot(data_dir, workers=WORKERS):
    """Fetch the full alias list and store it.

    Returns (snapshot, diff) where diff is None on the first snapshot
    (no previous snapshot to compare against) and otherwise a dict
    with "new", "changed" and "removed" alias lists. Raises
    SnapshotError when the fetch cannot be completed (a partial
    snapshot is never saved as if it were complete).

    Resilience: offsets that fail in one round are retried in whole
    later rounds (SNAPSHOT_ROUNDS rounds, ROUND_PAUSE_S pause
    between rounds), because the egress proxy fails in correlated
    windows that outlast a single page's retry budget.
    """
    os.makedirs(data_dir, exist_ok=True)
    total, premium = fetch_mod.get_aliases_count()
    offsets = list(range(0, total, fetch_mod.PAGE_SIZE))
    started = time.time()
    all_records = {}
    remaining = offsets
    for round_no in range(SNAPSHOT_ROUNDS):
        if not remaining:
            break
        if round_no > 0:
            time.sleep(ROUND_PAUSE_S)
        records, failed = _fetch_offsets(remaining, workers)
        all_records.update(records)
        remaining = sorted(failed)
    duration = time.time() - started
    if remaining:
        raise SnapshotError(
            "snapshot incomplete after %d rounds: %d of %d pages still "
            "failing (offsets %s); no snapshot saved"
            % (SNAPSHOT_ROUNDS, len(remaining), len(offsets),
               ",".join(str(o) for o in remaining[:10])))
    records = []
    for offset in offsets:
        records.extend(all_records[offset])
    if len(records) != total:
        raise SnapshotError(
            "snapshot incomplete: got %d records, explorer count says %d; "
            "no snapshot saved" % (len(records), total)
        )
    seen = set()
    unique = []
    for record in records:
        alias = record.get("alias")
        if alias not in seen:
            seen.add(alias)
            unique.append(record)
    fetched_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    snapshot = {
        "fetched_at": fetched_at,
        "total": total,
        "premium": premium,
        "aliases": [compact_record(record) for record in unique],
        "duration_s": round(duration, 1),
    }
    previous = load_snapshot(data_dir)
    snapshot_path = os.path.join(data_dir, SNAPSHOT_FILE)
    with open(snapshot_path, "w", encoding="utf-8") as handle:
        json.dump(snapshot, handle, ensure_ascii=False)
    if previous is None:
        diff = None
    else:
        diff = diff_snapshots(previous, snapshot)
    entry = {
        "ts": fetched_at,
        "total": total,
        "premium": premium,
        "duration_s": round(duration, 1),
        "new": [item["alias"] for item in (diff or {}).get("new", [])],
        "new_count": len((diff or {}).get("new", [])),
        "changed": [item["alias"] for item in (diff or {}).get("changed", [])],
        "changed_count": len((diff or {}).get("changed", [])),
        "removed": [item["alias"] for item in (diff or {}).get("removed", [])],
        "removed_count": len((diff or {}).get("removed", [])),
    }
    history_path = os.path.join(data_dir, HISTORY_FILE)
    with open(history_path, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return snapshot, diff


def load_snapshot(data_dir):
    """Load data/snapshot.json, or None when it does not exist."""
    path = os.path.join(data_dir, SNAPSHOT_FILE)
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def load_history(data_dir):
    """Load data/history.jsonl as a list of entries (oldest first)."""
    path = os.path.join(data_dir, HISTORY_FILE)
    entries = []
    if not os.path.exists(path):
        return entries
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                entries.append(json.loads(line))
    return entries


def diff_snapshots(previous, current):
    """Diff two snapshots by alias name.

    Returns {"new": [...], "changed": [...], "removed": [...]} where
    each item is the compact record from the CURRENT snapshot (for
    "removed", the record from the PREVIOUS snapshot). "changed"
    covers address, comment, enabled or matrix differences; the
    record id is never used as a time order.
    """
    prev_by_alias = {item["alias"]: item for item in previous["aliases"]}
    curr_by_alias = {item["alias"]: item for item in current["aliases"]}
    new = []
    changed = []
    for alias, item in curr_by_alias.items():
        if alias not in prev_by_alias:
            new.append(item)
        else:
            old = prev_by_alias[alias]
            if (item["address"] != old["address"]
                    or item["comment"] != old["comment"]
                    or item["enabled"] != old["enabled"]
                    or item["matrix"] != old["matrix"]):
                changed.append({
                    "alias": alias,
                    "old": old,
                    "new": item,
                })
    removed = [item for alias, item in prev_by_alias.items()
               if alias not in curr_by_alias]
    return {"new": new, "changed": changed, "removed": removed}


def latest_diff(data_dir):
    """Diff between the last two history entries.

    Returns (diff_dict, previous_entry, latest_entry) or
    (None, None, latest_entry) when only one snapshot exists, or
    (None, None, None) when no snapshot exists at all.
    """
    entries = load_history(data_dir)
    if not entries:
        return None, None, None
    if len(entries) == 1:
        return None, None, entries[-1]
    return {
        "new": entries[-1]["new"],
        "changed": entries[-1]["changed"],
        "removed": entries[-1]["removed"],
        "new_count": entries[-1]["new_count"],
        "changed_count": entries[-1]["changed_count"],
        "removed_count": entries[-1]["removed_count"],
    }, entries[-2], entries[-1]
