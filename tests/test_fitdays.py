"""Verify advertisement decoding and the capture and upload paths."""

import asyncio
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from awesomeversion import AwesomeVersion
from homeassistant.components import frontend
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from custom_components.fitdays import async_setup, config_flow, sensor
from custom_components.fitdays.capture_storage import CaptureStorage
from custom_components.fitdays.composition import capture_metrics, fitdays_n1_body_fat
from custom_components.fitdays.garmin_upload import GARMIN_ACTION, upload_data
from custom_components.fitdays.protocol import Impedance, Weight, decode, manufacturer_payload
from custom_components.fitdays.scale import FitdaysScale

ADDRESS = "02:00:00:00:00:01"
IDLE = bytes.fromhex("010000000002a02ca0a00d99")
IMPEDANCE = bytes.fromhex("010000000002a2b0a0a206ba")
N1_IMPEDANCE = bytes.fromhex("010000000002a2b0a0a306bb")


def weight(grams, settled):
    raw = grams | (int(settled) << 31)
    decoded = raw.to_bytes(4, "big") + b"\xad"
    return IDLE[:6] + bytes(byte ^ 0xA0 for byte in (*decoded, sum(decoded) & 0x1F))


class TestProtocol(unittest.TestCase):
    def test_weight_and_impedance_advertisements(self):
        self.assertEqual(decode(ADDRESS, IDLE), Weight(0, False))
        self.assertEqual(decode(ADDRESS, IMPEDANCE), Impedance(528, 2))
        self.assertEqual(decode(ADDRESS, N1_IMPEDANCE), Impedance(528, 3))
        self.assertIsNone(decode("A0:00:00:00:00:00", IMPEDANCE))
        self.assertIsNone(decode(ADDRESS, IMPEDANCE[:-1] + b"\x00"))
        self.assertIsNone(decode(ADDRESS, IMPEDANCE[:-1]))

    def test_raw_packets_take_precedence_over_merged_manufacturer_data(self):
        raw = bytes.fromhex("0201040303b0ff0fffaca0010000000002a2b0a0a206ba0709414141303031")
        merged = {0xA0AC: IDLE}
        self.assertEqual(manufacturer_payload(raw, merged), IMPEDANCE)
        self.assertEqual(manufacturer_payload(bytes.fromhex("0709414141303031"), merged), b"")
        self.assertEqual(manufacturer_payload(None, merged), IDLE)

    def test_n1_fitdays_standard_and_athlete(self):
        for args, standard, athlete in (
            ((80.4, 181, 36, 518, "male"), 18.1, 13.3),
            ((73.54, 171, 47, 489, "female"), 29.6, 20.3),
        ):
            with self.subTest(args=args):
                self.assertEqual(fitdays_n1_body_fat(*args, "standard"), standard)
                self.assertEqual(fitdays_n1_body_fat(*args, "athlete"), athlete)


class TestIntegration(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.hass = HomeAssistant(self.temp.name)
        self.entry = SimpleNamespace(
            data={"address": ADDRESS},
            options={"height_cm": 175, "birth_date": "1990-05-15", "sex": "male"},
            entry_id="test_scale",
        )
        self.scale = FitdaysScale(self.hass, self.entry)
        self.addAsyncCleanup(self.scale.async_stop)

    def send(self, payload):
        self.scale._advertisement(SimpleNamespace(raw=None, manufacturer_data={0xA0AC: payload}))

    async def test_panel_registration(self):
        self.hass.http = SimpleNamespace(async_register_static_paths=AsyncMock())
        self.assertTrue(await async_setup(self.hass, {}))
        self.assertTrue(frontend.async_panel_exists(self.hass, "fitdays-scale"))
        paths = self.hass.http.async_register_static_paths.await_args.args[0]
        self.assertTrue(all(Path(path.path).is_file() for path in paths))
        manifest = Path(config_flow.__file__).with_name("manifest.json")
        version = json.loads(manifest.read_text(encoding="utf-8"))["version"]
        self.assertEqual(paths[0].url_path, f"/fitdays_static/{version}/fitdays-panel.js")
        if "-dev." in version:
            self.assertLess(AwesomeVersion(version), AwesomeVersion(version.split("-dev.")[0]))
        self.assertEqual(len(sensor.SENSORS), 6)

    async def test_weigh_in_is_combined_and_recent_captures_survive_reload(self):
        self.send(IMPEDANCE)
        self.send(IDLE)
        self.send(weight(80150, False))
        self.send(weight(80900, True))
        self.send(weight(80900, True))
        self.send(IMPEDANCE)
        self.send(IMPEDANCE)
        self.send(weight(80900, True))
        await self.hass.async_block_till_done()

        self.assertEqual(len(self.scale.history.captures), 1)
        first = self.scale.history.captures[0]
        self.assertEqual(first["weight_kg"], 80.9)
        self.assertEqual(first["impedance_ohm"], 528)
        self.assertGreater(first["metrics"]["percent_fat"], 0)
        await self.scale.history.async_review(first["id"], "ignored")

        for _ in range(5):
            self.send(IDLE)
            self.send(weight(80900, True))
            self.send(IDLE)
            await self.hass.async_block_till_done()

        restored = CaptureStorage(self.hass, self.entry.entry_id, lambda: None)
        await restored.async_load()
        self.assertEqual(len(restored.captures), 5)
        self.assertEqual(len({capture["id"] for capture in restored.captures}), 5)
        self.assertTrue(all(capture["impedance_ohm"] is None for capture in restored.captures))
        self.assertNotIn("percent_fat", restored.captures[0]["metrics"])
        self.assertNotIn(first["id"], {capture["id"] for capture in restored.captures})

    async def test_weight_only_timeout(self):
        with patch("custom_components.fitdays.scale.IMPEDANCE_TIMEOUT", 0):
            self.send(weight(72000, True))
        await asyncio.sleep(0.01)
        await self.hass.async_block_till_done()
        self.assertEqual(self.scale.history.captures[0]["weight_kg"], 72)
        self.assertIsNone(self.scale.history.captures[0]["impedance_ohm"])

    async def test_apply_profile_to_an_existing_capture(self):
        profile = self.entry.options
        self.entry.options = {}
        self.send(weight(73500, True))
        self.send(IMPEDANCE)
        await self.hass.async_block_till_done()
        capture = self.scale.history.captures[0]
        self.assertEqual(capture["metrics"], {})

        await self.scale.history.async_apply_profile(capture["id"], profile)
        restored = CaptureStorage(self.hass, self.entry.entry_id, lambda: None)
        await restored.async_load()
        enriched = restored.get_capture(capture["id"])
        self.assertEqual(enriched["status"], "pending")
        self.assertEqual(enriched["timestamp"], capture["timestamp"])
        self.assertEqual(enriched["metrics"]["bmi"], 24.0)
        self.assertGreater(enriched["metrics"]["percent_fat"], 0)
        self.assertNotIn("percent_fat", upload_data(enriched, "sensor.garmin_weight"))

        await self.scale.history.async_review(capture["id"], "ignored")
        with self.assertRaisesRegex(HomeAssistantError, "ready for review"):
            await self.scale.history.async_apply_profile(capture["id"], profile)

    async def test_n1_and_app_results_take_precedence_for_garmin(self):
        self.entry.options["fitdays_mode"] = "standard"
        self.send(weight(80500, True))
        self.send(N1_IMPEDANCE)
        await self.hass.async_block_till_done()
        capture = self.scale.history.captures[0]
        entity = "sensor.garmin_weight"
        self.assertEqual(capture["algorithm_code"], 3)
        self.assertEqual(capture["fitdays_body_fat_source"], "standard")
        self.assertEqual(upload_data(capture, entity)["percent_fat"], capture["fitdays_percent_fat"])

        await self.scale.history.async_set_fitdays_body_fat(capture["id"], 15.5)
        restored = CaptureStorage(self.hass, self.entry.entry_id, lambda: None)
        await restored.async_load()
        reported = restored.get_capture(capture["id"])
        self.assertEqual(reported["fitdays_body_fat_source"], "app")
        self.assertEqual(capture_metrics(reported)["percent_fat"], 15.5)
        self.assertEqual(capture_metrics(reported)["fat_mass"], 12.48)
        self.assertEqual(upload_data(reported, entity)["percent_fat"], 15.5)
        with self.assertRaisesRegex(HomeAssistantError, "no estimates"):
            await self.scale.history.async_apply_profile(capture["id"], self.entry.options)

    async def test_failed_upload_is_persisted_and_only_explicitly_retried(self):
        self.send(weight(80900, True))
        self.send(IMPEDANCE)
        await self.hass.async_block_till_done()
        capture = self.scale.history.captures[0]
        account = {"entity_id": "sensor.garmin_weight", "name": "Garmin"}
        sent = []

        async def fail(call):
            sent.append(call.data)
            raise HomeAssistantError("Response lost")

        self.hass.services.async_register(*GARMIN_ACTION, fail)
        with self.assertRaisesRegex(HomeAssistantError, "could not be confirmed"):
            await self.scale.async_upload(capture["id"], account, retry=False)
        restored = CaptureStorage(self.hass, self.entry.entry_id, lambda: None)
        await restored.async_load()
        self.assertEqual(restored.captures[0]["status"], "check_garmin")
        with self.assertRaisesRegex(HomeAssistantError, "no longer ready"):
            await self.scale.async_upload(capture["id"], account, retry=False)
        self.assertEqual(len(sent), 1)

        async def accept(call):
            sent.append(call.data)

        self.hass.services.async_register(*GARMIN_ACTION, accept)
        await self.scale.async_upload(capture["id"], account, retry=True)
        self.assertEqual(self.scale.history.get_capture(capture["id"])["status"], "uploaded")
        self.assertEqual(sent[-1]["timestamp"], capture["timestamp"])
        self.assertNotIn("percent_fat", sent[-1])
        self.assertNotIn("impedance_ohm", sent[-1])
