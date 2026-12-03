#!/usr/bin/env python3
"""Count the health facilities on OpenStreetMap in every African country.

Writes data/africa_facility_counts.json, which the /campaigns/ page reads
(through plugins/campaign_register) to show "Facilities on OpenStreetMap"
on each country card and the total in the counter band.

One call per country to the healthsites.io statistic endpoint
(GET /api/v3/facilities/statistic/?country=<API name>), so 54 calls in all.
The country names come from the api_name column of data/countries.csv.

Usage:
    python3 scripts/africa_counts.py                 count every country
    python3 scripts/africa_counts.py SEN GMB         count some countries
    python3 scripts/africa_counts.py --dry-run       list what would be called

The API key comes from HEALTHSITES_API_KEY (as in GitHub Actions) or from
~/.healthsites/api-key, the same as scripts/healthsites_facilities.py. The key
is never printed or written to the output file.

If a country fails, its previous count is kept and the script says so.
"""
import argparse
import csv
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REGISTER = ROOT / "data" / "countries.csv"
OUT = ROOT / "data" / "africa_facility_counts.json"
API = "https://healthsites.io/api/v3/facilities/statistic/"
KEY_FILE = Path.home() / ".healthsites" / "api-key"
PAUSE = 0.5  # seconds between calls, to be gentle with the API


def die(msg):
    print(f"Error: {msg}", file=sys.stderr)
    sys.exit(1)


def api_key():
    key = os.environ.get("HEALTHSITES_API_KEY", "").strip()
    if not key and KEY_FILE.exists():
        key = KEY_FILE.read_text(encoding="utf-8").strip()
    if not key:
        die("no API key. Set HEALTHSITES_API_KEY, or save it with: "
            "python3 scripts/healthsites_facilities.py save-key")
    return key


def countries(codes):
    with REGISTER.open(newline="", encoding="utf-8") as f:
        rows = {r["iso3"]: r["api_name"] for r in csv.DictReader(f)}
    codes = [c.upper() for c in codes] or sorted(rows)
    unknown = [c for c in codes if c not in rows]
    if unknown:
        die(f"not in data/countries.csv: {', '.join(unknown)}")
    return {c: rows[c] for c in codes}


def summarise(payload):
    """The parts of the statistic response the site uses."""
    if not isinstance(payload, dict):
        raise ValueError("unexpected response")
    total = payload.get("facilities", payload.get("localities"))
    if not isinstance(total, int):
        raise ValueError("no facility count in the response")
    completeness = payload.get("completeness") or {}
    last = None
    for item in payload.get("last_update") or []:
        if isinstance(item, dict):
            for k, v in item.items():
                if "timestamp" in k or k in ("date_modified", "modified"):
                    if isinstance(v, str) and (last is None or v > last):
                        last = v
    return {
        "facilities": total,
        "basic": completeness.get("basic") if isinstance(completeness.get("basic"), int) else None,
        "complete": completeness.get("complete") if isinstance(completeness.get("complete"), int) else None,
        "last_edit": (last or "")[:10],
    }


def fetch(name, key):
    query = urllib.parse.urlencode({"country": name, "api-key": key})
    req = urllib.request.Request(f"{API}?{query}", headers={"User-Agent": "campaigns.healthsites.io"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read().decode("utf-8"))


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("codes", nargs="*", help="ISO3 codes (default: every country in data/countries.csv)")
    p.add_argument("--dry-run", action="store_true", help="list the countries and stop; no API calls")
    args = p.parse_args(argv)
    todo = countries(args.codes)
    if args.dry_run:
        for iso3, name in todo.items():
            print(f"{iso3}  {name}")
        print(f"{len(todo)} countries, {len(todo)} API calls")
        return 0
    key = api_key()
    try:
        previous = json.loads(OUT.read_text(encoding="utf-8")).get("countries", {})
    except (OSError, ValueError):
        previous = {}
    result, failed = dict(previous), []
    for iso3, name in todo.items():
        try:
            result[iso3] = dict(summarise(fetch(name, key)), api_name=name)
            print(f"{iso3}  {name}: {result[iso3]['facilities']:,} facilities")
        except (urllib.error.URLError, TimeoutError, ValueError) as e:
            reason = str(e).replace(key, "***")
            failed.append(iso3)
            kept = "kept the previous count" if iso3 in previous else "no count yet"
            print(f"{iso3}  {name}: FAILED ({reason}); {kept}", file=sys.stderr)
        time.sleep(PAUSE)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({
        "downloaded": date.today().isoformat(),
        "source": "healthsites.io API v3, /facilities/statistic/",
        "attribution": "healthsites.io / (c) OpenStreetMap contributors",
        "licence": "ODbL 1.0",
        "countries": dict(sorted(result.items())),
    }, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    shown = OUT.relative_to(ROOT) if OUT.is_relative_to(ROOT) else OUT
    print(f"\nWrote {shown}: {len(result)} countries"
          + (f"; failed: {', '.join(failed)}" if failed else ""))
    return 1 if failed and len(failed) == len(todo) else 0


if __name__ == "__main__":
    sys.exit(main())
