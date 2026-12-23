"""Keep a rolling file of DAILY prices (NAV) in data/daily.js.

data/funds.js only carries month-end history. This file adds one price per fund
per trading day for the last KEEP_DAYS days, so other pages (the Public Mutual
Tracker) can work out profit day by day even for days nobody opened them.

Each run:
  * first run: back-fills --backfill calendar days (default 180);
  * later runs: fetches every weekday since the last day already saved, and
    re-fetches the last RECHECK_DAYS days, because Public Mutual sometimes
    publishes a day's prices in parts (see CLAUDE.md).

Usage:  python scripts/fetch_daily.py [--backfill 180]
Stdlib only. Reuses the session / token handling in fetch_data.py.
"""
import argparse
import json
import re
import sys
import time
from datetime import date, datetime, timedelta, timezone

from fetch_data import ROOT, SCHEMES, Client

OUT = ROOT / "data" / "daily.js"
KEEP_DAYS = 400      # calendar days kept in the file
RECHECK_DAYS = 7     # recent days fetched again on every run


def load():
    """Existing file -> {iso date: {abbr: nav}}."""
    if not OUT.exists():
        return {}
    m = re.search(r"=\s*(\{.*\})\s*;?\s*$", OUT.read_text(encoding="utf-8"), re.S)
    if not m:
        return {}
    data = json.loads(m.group(1))
    days = {d: {} for d in data.get("dates", [])}
    for abbr, navs in data.get("nav", {}).items():
        for d, v in zip(data["dates"], navs):
            if v is not None:
                days[d][abbr] = v
    return days


def save(days):
    dates = sorted(d for d in days if days[d])
    abbrs = sorted({a for d in dates for a in days[d]})
    payload = {
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "dates": dates,
        "nav": {a: [days[d].get(a) for d in dates] for a in abbrs},
    }
    OUT.write_text("window.FUND_DAILY = " + json.dumps(payload, separators=(",", ":")) + ";\n", encoding="utf-8")
    return len(dates), len(abbrs)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--backfill", type=int, default=180, help="calendar days to fetch when starting from nothing")
    args = ap.parse_args()

    days = load()
    c = Client()
    fetched = 0
    for scheme in SCHEMES.values():
        keep = scheme["keep"]
        latest_rows = [f for f in c.prices(scheme) if keep(f)]
        if not latest_rows:
            print(f"{scheme['label']}: no latest prices", file=sys.stderr)
            continue
        latest = datetime.fromisoformat(latest_rows[0]["Date"]).date()
        wanted = {f["FundAbbr"] for f in latest_rows}
        have = sorted(d for d in days if wanted & days[d].keys())
        start = date.fromisoformat(have[-1]) - timedelta(days=RECHECK_DAYS) if have else latest - timedelta(days=args.backfill)
        todo = [start + timedelta(days=i) for i in range((latest - start).days)]
        todo = [d for d in todo if d.weekday() < 5]
        print(f"{scheme['label']}: latest {latest}, fetching {len(todo)} day(s) from {start}")
        for d in todo:
            rows = c.prices(scheme, d)
            time.sleep(0.25)
            fetched += 1
            for f in rows:
                if keep(f) and f.get("Nav"):
                    # file each price under the date the row itself carries
                    days.setdefault(datetime.fromisoformat(f["Date"]).date().isoformat(), {})[f["FundAbbr"]] = f["Nav"]
        for f in latest_rows:
            if f.get("Nav"):
                days.setdefault(latest.isoformat(), {})[f["FundAbbr"]] = f["Nav"]

    cutoff = (date.today() - timedelta(days=KEEP_DAYS)).isoformat()
    days = {d: v for d, v in days.items() if d >= cutoff}
    n_dates, n_funds = save(days)
    print(f"Wrote {OUT} ({n_dates} days, {n_funds} funds, {fetched} requests)")


if __name__ == "__main__":
    main()
