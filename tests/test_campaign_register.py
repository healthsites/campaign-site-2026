"""Tests for plugins/campaign_register and scripts/africa_counts.py.

Run: python -m unittest discover -s tests -v
No network calls.
"""
import copy
import importlib.util
import io
import json
import re
import sys
import tempfile
import unittest
import urllib.error
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "plugins"))

import campaign_register as reg  # noqa: E402

spec = importlib.util.spec_from_file_location("africa_counts", ROOT / "scripts" / "africa_counts.py")
counts = importlib.util.module_from_spec(spec)
spec.loader.exec_module(counts)

spec = importlib.util.spec_from_file_location("africa_shapes", ROOT / "scripts" / "africa_shapes.py")
shapes_script = importlib.util.module_from_spec(spec)
spec.loader.exec_module(shapes_script)

KEY = "SECRET-KEY-123"


def rows():
    return reg.read_rows(ROOT / reg.REGISTER_FILE)


def problems_after(change):
    """Validate the real register after changing one country with `change(c)`."""
    countries = reg.parse(rows())
    change(next(c for c in countries if c["iso3"] == "SEN"))
    return reg.validate(countries)


class RealRegister(unittest.TestCase):
    def test_register_is_valid(self):
        countries = reg.parse(rows())
        self.assertEqual(reg.validate(countries), [])
        self.assertEqual(len(countries), 54)

    def test_five_regions_hold_every_country(self):
        r = reg.load_register(ROOT)
        sizes = {x["id"]: len(x["countries"]) for x in r["regions"]}
        self.assertEqual(sizes, {"north": 6, "west": 15, "central": 9, "east": 14, "southern": 10})
        self.assertEqual(sum(s["count"] for s in r["statuses"]), 54)

    def test_every_register_page_exists(self):
        slugs = set()
        for md in (ROOT / "content").rglob("*.md"):
            m = re.search(r"^Slug:\s*(\S+)", md.read_text(encoding="utf-8"), flags=re.M | re.I)
            if m:
                slugs.add(m.group(1))
        for c in reg.parse(rows()):
            if c["page"]:
                self.assertIn(c["page"], slugs, f"{c['iso3']}: page {c['page']} has no content file")

    def test_every_campaign_country_page_has_a_status(self):
        pages = {c["page"] for c in reg.parse(rows()) if c["page"]}
        for md in (ROOT / "content" / "campaigns").glob("*.md"):
            text = md.read_text(encoding="utf-8")
            if re.search(r"^campaign_country:\s*true", text, flags=re.M | re.I):
                slug = re.search(r"^Slug:\s*(\S+)", text, flags=re.M | re.I).group(1)
                self.assertIn(slug, pages, f"{md.name} is a campaign country page but not in data/countries.csv")

    def test_uganda_is_open_and_not_on_hold(self):
        uga = reg.load_register(ROOT)["by_iso"]["UGA"]
        self.assertEqual(uga["status"], "open")
        self.assertFalse(uga["on_hold"])

    def test_no_private_names_in_the_public_register(self):
        text = (ROOT / reg.REGISTER_FILE).read_text(encoding="utf-8").lower()
        for name in ("unicef", "world bank", "who ", "ifrc", "enda", "data tank", "dlab", "moyo", "csir", "€"):
            self.assertNotIn(name, text, f"'{name}' should not be in the public register")


class Rules(unittest.TestCase):
    def test_unknown_status(self):
        p = problems_after(lambda c: c.update(status="forming"))
        self.assertTrue(any("not one of" in x for x in p))

    def test_status_needs_evidence(self):
        p = problems_after(lambda c: c.update(evidence=""))
        self.assertTrue(any("no evidence, no status" in x for x in p))

    def test_interest_needs_a_count(self):
        p = problems_after(lambda c: c.update(status="interest", interested_orgs=0, validated_regions=[], regions_validated=0))
        self.assertTrue(any("interested_orgs" in x for x in p))

    def test_regions_validated_says_how_many_of_how_many(self):
        p = problems_after(lambda c: c.update(regions_total=0))
        self.assertTrue(any("regions_total" in x for x in p))
        p = problems_after(lambda c: c.update(regions_total=1))
        self.assertTrue(any("more than regions_total" in x for x in p))
        p = problems_after(lambda c: c.update(validated_regions=[], regions_validated=0))
        self.assertTrue(any("validated_regions" in x for x in p))

    def test_validated_region_names_must_match_the_boundaries(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "data").mkdir()
            text = (ROOT / reg.REGISTER_FILE).read_text(encoding="utf-8")
            (Path(d) / reg.REGISTER_FILE).write_text(text.replace("Saint-Louis;Matam", "Saint Louis;Matam"), encoding="utf-8")
            (Path(d) / reg.SHAPES_FILE).write_text((ROOT / reg.SHAPES_FILE).read_text(encoding="utf-8"), encoding="utf-8")
            with self.assertRaisesRegex(reg.RegisterError, "Saint Louis"):
                reg.load_register(d)

    def test_in_use_needs_a_link(self):
        p = problems_after(lambda c: c.update(in_use_text="Feeds a dashboard", in_use_url=""))
        self.assertTrue(any("in_use_url" in x for x in p))

    def test_tiles_cannot_overlap(self):
        p = problems_after(lambda c: c.update(tile_col=1, tile_row=1))  # Western Sahara's tile
        self.assertTrue(any("already used" in x for x in p))

    def test_build_stops_on_a_bad_register(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "data").mkdir()
            text = (ROOT / reg.REGISTER_FILE).read_text(encoding="utf-8")
            (Path(d) / reg.REGISTER_FILE).write_text(text.replace(",validated,", ",forming,"), encoding="utf-8")
            with self.assertRaises(reg.RegisterError):
                reg.load_register(d)


class Build(unittest.TestCase):
    def setUp(self):
        self.countries = reg.parse(rows())

    def test_counts_prefer_the_weekly_map_file(self):
        hs = {"sen_facilities.geojson": {"total": 1907, "updated_day": "24 November 2026"}}
        cnt = {"SEN": {"facilities": 5}, "NGA": {"facilities": 21000}}
        r = reg.build(copy.deepcopy(self.countries), hs, cnt, "2026-12-08")
        self.assertEqual(r["by_iso"]["SEN"]["osm_facilities"], 1907)
        self.assertEqual(r["by_iso"]["NGA"]["osm_facilities"], 21000)
        self.assertIsNone(r["by_iso"]["KEN"]["osm_facilities"])
        self.assertEqual(r["totals"]["osm_facilities"], 22907)
        self.assertEqual(r["totals"]["osm_countries"], 2)

    def test_calls_to_action(self):
        r = reg.build(copy.deepcopy(self.countries))
        gmb, sen = r["by_iso"]["GMB"], r["by_iso"]["SEN"]
        self.assertEqual(gmb["cta_url"], "https://healthsites.io/contact?ask=register-interest&country=GMB")
        self.assertEqual(sen["cta_url"], reg.API_URL)
        self.assertTrue(r["by_iso"]["COD"]["in_use"])
        self.assertTrue(sen["community_ready"])

    def test_search_finds_aliases_and_codes(self):
        r = reg.build(copy.deepcopy(self.countries))
        self.assertIn("rdc", r["by_iso"]["COD"]["search"].split("|"))
        self.assertIn("ivory coast", r["by_iso"]["CIV"]["search"].split("|"))
        self.assertIn("cote d ivoire", r["by_iso"]["CIV"]["search"].split("|"))
        self.assertIn("swaziland", r["by_iso"]["SWZ"]["search"].split("|"))


class AfricaCounts(unittest.TestCase):
    PAYLOAD = {"facilities": 132, "numbers": {"hospital": 66}, "completeness": {"basic": 90, "complete": 12},
               "last_update": [{"changeset_timestamp": "2026-11-20T10:00:00"},
                               {"changeset_timestamp": "2026-11-28T08:00:00"}]}

    def test_summarise(self):
        s = counts.summarise(self.PAYLOAD)
        self.assertEqual(s, {"facilities": 132, "basic": 90, "complete": 12, "last_edit": "2026-11-28"})

    def test_summarise_rejects_a_bad_response(self):
        with self.assertRaises(ValueError):
            counts.summarise({"error": "not found"})

    def test_failure_keeps_old_count_and_hides_the_key(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "counts.json"
            out.write_text(json.dumps({"countries": {"GMB": {"facilities": 100}}}), encoding="utf-8")

            def fake_fetch(name, key):
                if name == "The Gambia":
                    raise urllib.error.URLError(f"bad request with {key}")
                return self.PAYLOAD

            err = io.StringIO()
            with mock.patch.object(counts, "OUT", out), mock.patch.object(counts, "fetch", fake_fetch), \
                    mock.patch.object(counts, "api_key", lambda: KEY), mock.patch.object(counts, "PAUSE", 0), \
                    redirect_stdout(io.StringIO()), redirect_stderr(err):
                counts.main(["GMB", "SEN"])
            data = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(data["countries"]["GMB"]["facilities"], 100)
            self.assertEqual(data["countries"]["SEN"]["facilities"], 132)
            self.assertNotIn(KEY, err.getvalue())
            self.assertNotIn(KEY, out.read_text(encoding="utf-8"))


class OutlineMap(unittest.TestCase):
    def setUp(self):
        self.shapes = json.loads((ROOT / reg.SHAPES_FILE).read_text(encoding="utf-8"))

    def test_every_country_has_an_outline(self):
        isos = {c["iso3"] for c in reg.parse(rows())}
        self.assertEqual(set(self.shapes["countries"]), isos)
        self.assertEqual(set(self.shapes["disputed"]), {"ESH"})
        for iso, s in self.shapes["countries"].items():
            self.assertTrue(s["d"].startswith("M") and s["d"].endswith("Z"), iso)
            self.assertTrue(0 <= s["x"] <= self.shapes["width"] and 0 <= s["y"] <= self.shapes["height"], iso)

    def test_island_states_get_a_marker(self):
        for iso in ("CPV", "COM", "MUS", "SYC", "STP"):
            self.assertTrue(self.shapes["countries"][iso]["marker"], iso)
        self.assertFalse(self.shapes["countries"]["COD"]["marker"])

    def test_register_carries_the_outlines(self):
        r = reg.load_register(ROOT)
        self.assertEqual(len(r["shapes"]["countries"]), 54)
        self.assertEqual(r["by_iso"]["SEN"]["shape"]["d"], self.shapes["countries"]["SEN"]["d"])

    def test_senegal_shows_two_of_fourteen_regions(self):
        sen = reg.load_register(ROOT)["by_iso"]["SEN"]
        self.assertEqual(sen["status_label"], "Regions validated")
        self.assertEqual(sen["regions_text"], "2 of 14")
        self.assertEqual(sorted(r["name"] for r in sen["region_shapes"]), ["Matam", "Saint-Louis"])
        self.assertEqual(len(self.shapes["regions"]["SEN"]), 14)

    def test_build_stops_if_an_outline_is_missing(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "data").mkdir()
            (Path(d) / reg.REGISTER_FILE).write_text((ROOT / reg.REGISTER_FILE).read_text(encoding="utf-8"), encoding="utf-8")
            broken = dict(self.shapes, countries={k: v for k, v in self.shapes["countries"].items() if k != "GMB"})
            (Path(d) / reg.SHAPES_FILE).write_text(json.dumps(broken), encoding="utf-8")
            with self.assertRaisesRegex(reg.RegisterError, "GMB"):
                reg.load_register(d)

    def test_script_decodes_and_simplifies(self):
        topo = {"transform": {"scale": [1, 1], "translate": [0, 0]},
                "arcs": [[[0, 0], [10, 0], [0, 10]], [[10, 10], [-10, 0], [0, -10]]]}
        arcs = shapes_script.decode_arcs(topo)
        self.assertEqual(arcs[0], [(0, 0), (10, 0), (10, 10)])
        ring = shapes_script.ring(arcs, [0, 1])
        self.assertEqual(ring[0], ring[-1])
        self.assertEqual(len(ring), 5)
        line = [(0, 0), (1, 0.01), (2, 0), (3, 5), (4, 0)]
        self.assertEqual(shapes_script.simplify(line, 0.5), [(0, 0), (2, 0), (3, 5), (4, 0)])
        x, y = shapes_script.project(shapes_script.LON0, shapes_script.LAT0)
        self.assertAlmostEqual(x, 0)
        self.assertAlmostEqual(y, 0)


if __name__ == "__main__":
    unittest.main()
