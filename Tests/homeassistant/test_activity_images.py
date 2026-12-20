"""Image paths survive definitions, calendars and the push contract without embedding files."""

import json
from pathlib import Path
from unittest import TestCase
from zoneinfo import ZoneInfo

import fixtures
import minischema
from harness import core

custom, presets, view = core.custom, core.presets, core.view
ROOT = Path(__file__).resolve().parents[2]


class ImageTests(TestCase):
    def test_calendar_preset_carries_the_exact_dashboard_paths(self):
        definition = custom.validate_definition({"id": "bins", **presets.build("waste_collection", {
            "bio_calendar": "calendar.bio", "residual_calendar": "calendar.residual",
            "paper_calendar": "calendar.paper", "packaging_calendar": "calendar.packaging",
        })})
        self.assertEqual(custom.image_sources(definition), sorted(view.BIN_IMAGES.values()))
        response = {calendar["entity_id"]: {"events": [{"summary": "Collection", "start": "2026-12-21"}]}
                    for calendar in definition["calendars"]}
        events = custom.events_from_calendars(response, definition["calendars"], fixtures.SENT_AT, ZoneInfo("UTC"))
        tiles = [event["tile"] for event in events]
        rendered = custom.build_content(definition, {"blocks": [{"type": "tiles", "items": tiles}]}, ZoneInfo("UTC"))
        self.assertEqual(rendered.warnings, [])
        parsed = view.parse_view(rendered.content)
        self.assertEqual(custom.image_sources(parsed), sorted(view.BIN_IMAGES.values()))
        # A layout-2 app can ignore image and still has its title and symbol.
        items = parsed["blocks"][0]["items"]
        self.assertEqual([tile["symbol"] for tile in items],
                         ["leaf.fill", "shippingbox.fill", "trash.fill", "newspaper.fill"])
        self.assertTrue(all(tile["title"] for tile in items))
        self.assertLess(len(json.dumps(core.contract.content_state(parsed)).encode()), 4096)
        schema = json.loads((ROOT / "schemas/activity-view.v2.schema.json").read_text())
        self.assertEqual(minischema.validate(core.contract.content_state(parsed),
                         {"$ref": "#/$defs/content_state", "$defs": schema["$defs"]}), [])

    def test_only_local_raster_paths_and_uncredentialed_https_urls_are_valid(self):
        for value in ("/local/waste/bio.png", "https://ha.example/local/waste/bio.png", "/local/photo.jpeg"):
            self.assertTrue(view.is_image_source(value), value)
        for value in (None, {}, "/api/states", "http://ha.example/local/bio.png", "//elsewhere/local/bio.png",
                      "https://user:secret@ha.example/local/bio.png", "/local/../secret.png", "/local/%2e%2e/a.png",
                      "/local/a.png?token=secret", "/local/a.png#x", "/local/a.svg", "/local/a\\b.png",
                      "data:image/png;base64,AAAA", "/local/" + "a" * 512 + ".png"):
            self.assertFalse(view.is_image_source(value), repr(value))

    def test_bad_image_uses_symbol_fallback_and_warns(self):
        definition = custom.validate_definition({"id": "bins", "active": True,
            "blocks": [{"type": "tiles", "items": "{{ [] }}"}]})
        rendered = custom.build_content(definition, {"blocks": [{"type": "tiles", "items": [
            {"title": "Bio", "symbol": "leaf.fill", "image": "javascript:alert(1)"}]}]}, ZoneInfo("UTC"))
        self.assertEqual(rendered.content["blocks"][0]["items"], [{"title": "Bio", "symbol": "leaf.fill"}])
        self.assertTrue(any("image" in warning for warning in rendered.warnings))
        with self.assertRaises(core.contract.ContractError):
            custom.validate_definition({"id": "bins", "active": True, "blocks": [
                {"type": "tiles", "items": [{"title": "Bio", "image": "https://user:secret@ha.example/local/bio.png"}]}]})

    def test_layout_two_remains_eligible_until_the_image_app_ships(self):
        self.assertEqual(view.LAYOUT_VERSION, 3)
        self.assertTrue(core.engine.supports({"capabilities": {"activity_types": ["custom"], "custom_layout": 2}}))
        self.assertFalse(core.engine.supports({"capabilities": {"activity_types": ["custom"], "custom_layout": 1}}))

    def test_prefetch_list_deduplicates_and_omits_template_text_and_other_fields(self):
        self.assertEqual(custom.image_sources({"image": "{{ '/local/a.png' }}", "url": "/local/a.png",
            "tiles": [{"image": "/local/waste/bio.png"}]}, {"image": "/local/waste/bio.png"}),
            ["/local/waste/bio.png"])
