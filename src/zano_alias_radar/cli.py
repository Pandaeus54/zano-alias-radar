"""Command-line interface for the Zano Alias Radar.

Commands:
  check <name>  check one alias live (1 search call, no snapshot)
  new           show aliases first seen since the previous snapshot
  snapshot      fetch the full alias list (~830 calls, 2-4 min parallel)
  history       show stored snapshot rounds
  report        render a static HTML report from the snapshot

Exit codes: 0 success, 1 fatal (a feed is dead, no snapshot exists
when one is required, or the snapshot could not be completed).
`check` prints a verdict, a 0-100 score with a breakdown, near-miss
names and rule warnings. It is read-only: no wallet, no sign-in, no
alias registration, no purchase.
"""

import argparse
import os
import sys

from zano_alias_radar import __version__
from zano_alias_radar import fetch as fetch_mod
from zano_alias_radar import score as score_mod
from zano_alias_radar.report import write_report
from zano_alias_radar.snapshot import (
    SnapshotError,
    latest_diff,
    load_history,
    load_snapshot,
    take_snapshot,
)

__all__ = ["main"]


def _data_dir(args):
    """Resolve the data directory: explicit flag, else ./data."""
    if args.data_dir is not None:
        return args.data_dir
    return os.path.join(os.getcwd(), "data")


def cmd_check(args):
    """Check one name live against the explorer search API."""
    name = args.name
    valid, issues = score_mod.validate_name(name)
    for severity, text in issues:
        print("%s: %s" % (severity.upper(), text))
    if not valid:
        return 1
    try:
        verdict, matched, candidates, total = fetch_mod.check_availability(name)
    except fetch_mod.FetchError as exc:
        print("DEGRADED: alias API did not answer: %s" % exc)
        print("No stale data is shown as fresh. Try again later, or check "
              "the explorer status.")
        return 1
    print("name: %s" % name)
    print("verdict: %s" % verdict)
    if matched is not None:
        print("registered to: %s" % matched.get("address", ""))
        if matched.get("comment"):
            print("comment: %s" % matched.get("comment"))
        print("matrix: %s" % bool(matched.get("hasMatrixConnection")))
    known = [str(record.get("alias", "")) for record in candidates]
    total_score, breakdown = score_mod.score_alias(name, known)
    print("score: %d/100 (length %d, word %d, junk %d, confusable %d, "
          "brand %d)" % (
              total_score,
              breakdown["length"], breakdown["word"], breakdown["junk"],
              breakdown["confusable"], breakdown["brand"]))
    if breakdown["closest"] is not None:
        print("closest registered alias: %s (edit distance %s)" % (
            breakdown["closest"], breakdown["closest_distance"]))
    near = [alias for alias in known
            if alias.lower() != name.lower()][:10]
    if near:
        print("near-matches: %s" % ", ".join(near))
    print("search matches: %d total" % total)
    return 0


def cmd_new(args):
    """Show what changed since the previous snapshot."""
    data_dir = _data_dir(args)
    diff, previous, latest = latest_diff(data_dir)
    if latest is None:
        print("no snapshots yet; run `alias snapshot` first")
        return 1
    if diff is None:
        print("baseline snapshot taken at %s" % latest["ts"])
        print("Only one snapshot exists, so there is nothing to compare "
              "against yet.")
        print("Baseline made today; the new-alias feed is available after "
              "the next snapshot.")
        return 0
    print("since %s (previous snapshot) to %s:" % (previous["ts"], latest["ts"]))
    print("new: %d, changed: %d, removed: %d" % (
        diff["new_count"], diff["changed_count"], diff["removed_count"]))
    if diff["new"]:
        print("new aliases:")
        for alias in diff["new"][:50]:
            print("  + %s" % alias)
    if diff["changed"]:
        print("changed aliases (address or comment updated):")
        for alias in diff["changed"][:50]:
            print("  ~ %s" % alias)
    if diff["removed"]:
        print("removed from listing:")
        for alias in diff["removed"][:50]:
            print("  - %s" % alias)
    return 0


def cmd_snapshot(args):
    """Fetch the full alias list and store it."""
    data_dir = _data_dir(args)
    print("Fetching the full alias list from the explorer API...")
    print("This takes about 10-15 minutes (around 830 calls, "
          "page size 20, with retries for the flaky transport).")
    try:
        snapshot, diff = take_snapshot(data_dir)
    except fetch_mod.FetchError as exc:
        print("DEGRADED: alias API did not answer: %s" % exc)
        print("No snapshot was saved.")
        return 1
    except SnapshotError as exc:
        print("DEGRADED: %s" % exc)
        return 1
    print("snapshot saved: %d aliases (%d premium) at %s, took %.1fs" % (
        snapshot["total"], snapshot["premium"], snapshot["fetched_at"],
        snapshot["duration_s"]))
    if diff is None:
        print("This is the first snapshot: it is the baseline.")
        print("The new-alias feed is available after the next snapshot.")
    else:
        print("since previous snapshot: %d new, %d changed, %d removed" % (
            len(diff["new"]), len(diff["changed"]), len(diff["removed"])))
    return 0


def cmd_history(args):
    """Show stored snapshot rounds."""
    data_dir = _data_dir(args)
    entries = load_history(data_dir)
    if not entries:
        print("no snapshots yet; run `alias snapshot` first")
        return 1
    for entry in entries:
        print("%s  total %d (premium %d)  new %d  changed %d  removed %d  "
              "took %.1fs" % (
                  entry["ts"], entry["total"], entry["premium"],
                  entry["new_count"], entry["changed_count"],
                  entry["removed_count"], entry["duration_s"]))
    return 0


def cmd_report(args):
    """Render the static HTML report."""
    data_dir = _data_dir(args)
    try:
        path = write_report(data_dir)
    except FileNotFoundError as exc:
        print("cannot build report: %s" % exc)
        return 1
    snapshot = load_snapshot(data_dir)
    print("report written: %s" % path)
    print("snapshot in report: %d aliases as of %s" % (
        snapshot["total"], snapshot["fetched_at"]))
    return 0


def build_parser():
    """Build the argument parser."""
    parser = argparse.ArgumentParser(
        prog="alias",
        description="Zano Alias Radar: availability, scoring and a "
                    "new-alias feed for Zano aliases, from public data.")
    parser.add_argument("--version", action="version",
                        version="%(prog)s " + __version__)
    parser.add_argument("--data-dir", default=None,
                        help="data directory (default: ./data)")
    sub = parser.add_subparsers(dest="command", required=True)

    check = sub.add_parser("check", help="check one alias live")
    check.add_argument("name", help="alias name to check")
    check.set_defaults(func=cmd_check)

    new = sub.add_parser("new", help="aliases first seen since the "
                         "previous snapshot")
    new.set_defaults(func=cmd_new)

    snapshot = sub.add_parser("snapshot", help="fetch the full alias list")
    snapshot.set_defaults(func=cmd_snapshot)

    history = sub.add_parser("history", help="show stored snapshot rounds")
    history.set_defaults(func=cmd_history)

    report = sub.add_parser("report", help="render the static HTML report")
    report.set_defaults(func=cmd_report)

    return parser


def main(argv=None):
    """CLI entry point."""
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)
