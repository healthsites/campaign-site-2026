"""The campaign register: one status per African country, for every page.

Reads data/countries.csv (one row per country, edited by hand or in a
spreadsheet), data/africa_facility_counts.json (written by
scripts/africa_counts.py) and data/africa_shapes.json (the outline map,
written by scripts/africa_shapes.py). Adds the facility counts that the
healthsites_facilities plugin already read from the country map files.

Templates read REGISTER: the countries, the five regions, the six statuses
with their counts, the tile map and the totals. See load_register().

The build stops with a clear message if the register breaks a rule
(see validate()), so a typo can't reach the live site. This file is public:
never put partner names, amounts or private notes in data/countries.csv.
"""
import csv
import json
import logging
import unicodedata
from pathlib import Path

from pelican import signals

log = logging.getLogger(__name__)

REGISTER_FILE = Path("data") / "countries.csv"
COUNTS_FILE = Path("data") / "africa_facility_counts.json"
SHAPES_FILE = Path("data") / "africa_shapes.json"

CONTACT_URL = "https://healthsites.io/contact"
API_URL = "https://github.com/healthsites/healthsites/wiki/API"

# The six country statuses, in order of commitment. Labels, tooltip lines and
# calls to action follow the design addendum of 3 December 2026.
STATUSES = [
    {"id": "open", "label": "Open", "icon": "fa-map-o",
     "meaning": "No campaign yet.",
     "cta": "Request a facility data check", "ask": "facility-data-check"},
    {"id": "interest", "label": "Interest", "icon": "fa-hand-paper-o",
     "meaning": "Organisations have asked for better facility data here.",
     "cta": "Add your organisation", "ask": "register-interest"},
    {"id": "proposal", "label": "Proposal", "icon": "fa-file-text-o",
     "meaning": "A campaign proposal is being prepared.",
     "cta": "Back this proposal", "ask": "back-proposal"},
    {"id": "ministry-led", "label": "Ministry-led", "icon": "fa-university",
     "meaning": "The Ministry of Health has asked for a campaign and set priorities.",
     "cta": "Fund a priority region", "ask": "fund-region"},
    {"id": "active", "label": "Active", "icon": "fa-map-marker",
     "meaning": "A campaign is funded or in the field.",
     "cta": "Support the next region", "ask": "fund-region"},
    # "validated" means some medical regions, never the whole country: the page
    # always says how many (validated_regions out of regions_total).
    {"id": "validated", "label": "Regions validated", "icon": "fa-check-circle",
     "meaning": "Some medical regions are validated with the Ministry and published openly.",
     "cta": "Use the data (API)", "ask": "use-data"},
]
STATUS_IDS = [s["id"] for s in STATUSES]

REGIONS = [
    {"id": "north", "name": "North Africa"},
    {"id": "west", "name": "West Africa"},
    {"id": "central", "name": "Central Africa"},
    {"id": "east", "name": "East Africa"},
    {"id": "southern", "name": "Southern Africa"},
]
REGION_IDS = [r["id"] for r in REGIONS]

# Disputed territory: drawn on the tile map with hatching, no status, no link.
DISPUTED = [{"id": "ESH", "name": "Western Sahara", "col": 1, "row": 1}]

INT_FIELDS = ["iso_num", "tile_col", "tile_row", "interested_orgs", "ready_communities",
              "facilities_validated", "regions_total"]
REQUIRED = ["iso3", "iso2", "name", "au_region", "who_region", "api_name", "status"]


class RegisterError(ValueError):
    pass


def fold(text):
    """Lower case, accents removed: what the search box matches against."""
    text = unicodedata.normalize("NFD", text or "")
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Mn")
    return " ".join(text.lower().replace("'", " ").replace("’", " ").replace("-", " ").split())


def read_rows(path):
    with Path(path).open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def parse(rows):
    """CSV rows -> country dicts with typed fields. Raises RegisterError."""
    countries = []
    for n, row in enumerate(rows, start=2):  # line 1 is the header
        c = {k: (v or "").strip() for k, v in row.items() if k}
        for k in REQUIRED:
            if not c.get(k):
                raise RegisterError(f"countries.csv line {n}: '{k}' is empty")
        for k in INT_FIELDS:
            try:
                c[k] = int(c.get(k) or 0)
            except ValueError:
                raise RegisterError(f"countries.csv line {n} ({c['iso3']}): '{k}' must be a whole number")
        c["name_local"] = [x.strip() for x in c.get("name_local", "").split(";") if x.strip()]
        c["aliases"] = [x.strip() for x in c.get("aliases", "").split(";") if x.strip()]
        c["validated_regions"] = [x.strip() for x in c.get("validated_regions", "").split(";") if x.strip()]
        c["regions_validated"] = len(c["validated_regions"])
        c["on_hold"] = c.get("on_hold", "").lower() in ("yes", "true", "1")
        c["line"] = n
        countries.append(c)
    return countries


def validate(countries):
    """The rules that keep statuses honest. Returns a list of problems."""
    problems = []
    seen, tiles = {}, {(d["col"], d["row"]): d["id"] for d in DISPUTED}
    for c in countries:
        where = f"countries.csv line {c['line']} ({c['iso3']})"
        if c["iso3"] in seen:
            problems.append(f"{where}: {c['iso3']} appears twice")
        seen[c["iso3"]] = c
        if c["status"] not in STATUS_IDS:
            problems.append(f"{where}: status '{c['status']}' is not one of {', '.join(STATUS_IDS)}")
        if c["au_region"] not in REGION_IDS:
            problems.append(f"{where}: au_region '{c['au_region']}' is not one of {', '.join(REGION_IDS)}")
        if c["who_region"] not in ("AFRO", "EMRO"):
            problems.append(f"{where}: who_region must be AFRO or EMRO")
        if c["status"] != "open" and not (c.get("evidence") and c.get("status_since")):
            problems.append(f"{where}: status '{c['status']}' needs 'evidence' and 'status_since' (no evidence, no status)")
        if c["status"] == "interest" and c["interested_orgs"] < 1:
            problems.append(f"{where}: status 'interest' needs interested_orgs of 1 or more")
        if c.get("in_use_text") and not c.get("in_use_url"):
            problems.append(f"{where}: the In use badge needs in_use_url, a public link to the system using the data")
        if c["regions_validated"] and c["status"] != "validated":
            problems.append(f"{where}: validated_regions is set but the status is not 'validated'")
        if c["status"] == "validated" and c["regions_validated"] < 1:
            problems.append(f"{where}: status 'validated' needs validated_regions: the names of the validated medical regions, separated by ;")
        if c["status"] == "validated" and c["regions_total"] < 1:
            problems.append(f"{where}: status 'validated' needs regions_total, the number of medical regions in the country")
        if c["regions_total"] and c["regions_validated"] > c["regions_total"]:
            problems.append(f"{where}: {c['regions_validated']} validated regions is more than regions_total ({c['regions_total']})")
        if c.get("page") and (c["page"].startswith("/") or c["page"].endswith("/")):
            problems.append(f"{where}: page '{c['page']}' must be a slug without slashes at either end, e.g. campaigns/senegal")
        pos = (c["tile_col"], c["tile_row"])
        if pos in tiles:
            problems.append(f"{where}: tile {pos} is already used by {tiles[pos]}")
        tiles[pos] = c["iso3"]
    if len(seen) != 54:
        problems.append(f"countries.csv has {len(seen)} countries; it should have 54")
    return problems


def read_counts(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return data.get("countries", {}), data.get("downloaded", "")
    except FileNotFoundError:
        return {}, ""
    except (OSError, ValueError, AttributeError) as e:
        log.warning("campaign register: could not read %s: %s", path, e)
        return {}, ""


def read_shapes(path):
    """The outline map. Missing file: the page shows the tile map only."""
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:
        raise RegisterError(f"could not read {path}: {e}")


def contact_url(ask, iso3=None):
    url = f"{CONTACT_URL}?ask={ask}"
    return f"{url}&country={iso3}" if iso3 else url


def build(countries, healthsites=None, counts=None, counts_day="", shapes=None):
    """Everything the templates need, from validated country dicts."""
    healthsites = healthsites or {}
    counts = counts or {}
    shape_by_iso = (shapes or {}).get("countries", {})
    regions_by_iso = (shapes or {}).get("regions", {})
    status_by_id = {s["id"]: s for s in STATUSES}
    for c in countries:
        st = status_by_id[c["status"]]
        c["status_label"], c["status_icon"] = st["label"], st["icon"]
        c["meaning"] = st["meaning"]
        c["cta_label"] = st["cta"]
        c["cta_url"] = API_URL if st["id"] == "validated" else contact_url(st["ask"], c["iso3"])
        c["cta_ask"] = st["ask"]
        c["in_use"] = bool(c.get("in_use_url"))
        c["community_ready"] = c["ready_communities"] > 0
        c["region_name"] = next(r["name"] for r in REGIONS if r["id"] == c["au_region"])
        # Facilities on OpenStreetMap: the country map file first (weekly), then the Africa counts.
        hs = healthsites.get(f"{c['iso3'].lower()}_facilities.geojson")
        cnt = counts.get(c["iso3"]) or {}
        if hs:
            c["osm_facilities"], c["osm_updated"] = hs["total"], hs.get("updated_day", "")
        elif isinstance(cnt.get("facilities"), int):
            c["osm_facilities"], c["osm_updated"] = cnt["facilities"], counts_day
        else:
            c["osm_facilities"], c["osm_updated"] = None, ""
        sub = [c.get("name_fr")] if c.get("name_fr") and c["name_fr"] != c["name"] else []
        c["subname"] = " · ".join(sub + c["name_local"][:1])
        names = [c["name"], c.get("name_fr", ""), c["iso3"], c["iso2"], c["api_name"]] + c["name_local"] + c["aliases"]
        c["search"] = "|".join(dict.fromkeys(fold(x) for x in names if x))
        c["shape"] = shape_by_iso.get(c["iso3"])
        # Outlines of the validated medical regions only, drawn darker on the map
        c["region_shapes"] = [r for r in regions_by_iso.get(c["iso3"], []) if r["name"] in c["validated_regions"]]
        n, total = c["regions_validated"], c["regions_total"]
        c["regions_text"] = (f"{n} of {total}" if total else str(n)) if n else ""
        c["regions_share"] = round(n / total, 3) if n and total else 0
    countries.sort(key=lambda c: fold(c["name"]))

    statuses = [dict(s, count=sum(1 for c in countries if c["status"] == s["id"])) for s in STATUSES]
    regions = [dict(r, countries=[c for c in countries if c["au_region"] == r["id"]]) for r in REGIONS]
    counted = [c for c in countries if c["osm_facilities"] is not None]
    tiles = sorted(countries, key=lambda c: (c["tile_row"], c["tile_col"]))
    return {
        "countries": countries,
        "by_iso": {c["iso3"]: c for c in countries},
        "by_page": {c["page"]: c for c in countries if c.get("page")},
        "regions": regions,
        "statuses": statuses,
        "status_by_id": {s["id"]: s for s in statuses},
        "flags": {
            "in_use": sum(c["in_use"] for c in countries),
            "community_ready": sum(c["community_ready"] for c in countries),
            "on_hold": sum(c["on_hold"] for c in countries),
        },
        "totals": {
            "countries": len(countries),
            "taking_part": sum(c["status"] != "open" for c in countries),
            "osm_facilities": sum(c["osm_facilities"] for c in counted),
            "osm_countries": len(counted),
            "facilities_validated": sum(c["facilities_validated"] for c in countries),
            "regions_validated": sum(c["regions_validated"] for c in countries),
        },
        "tiles": {
            "cols": 1 + max([c["tile_col"] for c in countries] + [d["col"] for d in DISPUTED]),
            "rows": 1 + max([c["tile_row"] for c in countries] + [d["row"] for d in DISPUTED]),
            "countries": tiles,
            "disputed": DISPUTED,
        },
        "shapes": {
            "width": shapes["width"],
            "height": shapes["height"],
            "countries": [c for c in countries if c["shape"]],
            "disputed": [dict(v, id=k) for k, v in shapes.get("disputed", {}).items()],
            "source": shapes.get("source", ""),
        } if shapes else None,
        "counts_updated": counts_day,
        "contact": {s["ask"]: contact_url(s["ask"]) for s in STATUSES},
        "contact_offer": contact_url("offer-campaign"),
        "api_url": API_URL,
    }


def load_register(root=".", healthsites=None):
    root = Path(root)
    countries = parse(read_rows(root / REGISTER_FILE))
    problems = validate(countries)
    if problems:
        raise RegisterError("The campaign register has problems:\n  - " + "\n  - ".join(problems))
    shapes = read_shapes(root / SHAPES_FILE)
    if shapes:
        lost = sorted(c["iso3"] for c in countries if c["iso3"] not in shapes.get("countries", {}))
        if lost:
            raise RegisterError("data/africa_shapes.json has no outline for: " + ", ".join(lost)
                                + ". Run python3 scripts/africa_shapes.py")
        for c in countries:
            known = {r["name"] for r in shapes.get("regions", {}).get(c["iso3"], [])}
            unknown = [r for r in c["validated_regions"] if known and r not in known]
            if unknown:
                raise RegisterError(f"countries.csv line {c['line']} ({c['iso3']}): validated region "
                                    f"{', '.join(unknown)} is not in the {c['iso3'].lower()}_admin1.geojson boundaries "
                                    f"(names there: {', '.join(sorted(known))})")
    counts, day = read_counts(root / COUNTS_FILE)
    return build(countries, healthsites, counts, day, shapes)


def load(pelican):
    root = Path(pelican.settings.get("PATH", "content")).resolve().parent
    register = load_register(root, pelican.settings.get("HEALTHSITES"))
    t = register["totals"]
    log.info("campaign register: %d countries, %d taking part, facility counts for %d",
             t["countries"], t["taking_part"], t["osm_countries"])
    pelican.settings["REGISTER"] = register


def register():
    signals.initialized.connect(load)
