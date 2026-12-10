"""Receive passive advertisements and combine the frames from one weigh-in."""

import asyncio
import logging
from datetime import datetime
from uuid import uuid4

from homeassistant.components import bluetooth
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_ADDRESS
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.util import dt as dt_util

from .capture_storage import CaptureStorage
from .composition import profile_changes
from .const import DOMAIN
from .garmin_upload import async_send
from .protocol import Impedance, decode, manufacturer_payload

LOGGER = logging.getLogger(__name__)
IMPEDANCE_TIMEOUT = 15
SESSION_GAP = 8


class FitdaysScale:
    """Track a scale's weigh-in, save completed captures and manage uploads."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self.address = entry.data[CONF_ADDRESS]
        self.signal = f"{DOMAIN}_capture_{entry.entry_id}"
        self.history = CaptureStorage(hass, entry.entry_id, self._notify)
        self._last_packet: float | None = None
        self._completed = False
        self._pending: tuple[int, datetime] | None = None
        self._timer: asyncio.TimerHandle | None = None
        self._unsubscribe = None
        self._tasks: set[asyncio.Task] = set()
        self._stopping = False

    @callback
    def _notify(self) -> None:
        async_dispatcher_send(self.hass, self.signal)

    @callback
    def start(self) -> None:
        self._unsubscribe = bluetooth.async_register_advertisement_callback(
            self.hass, self._advertisement, self.address
        )

    async def async_stop(self) -> None:
        self._stopping = True
        if self._unsubscribe:
            self._unsubscribe()
            self._unsubscribe = None
        self._finish()
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)

    @callback
    def _advertisement(self, info: bluetooth.BluetoothServiceInfoBleak) -> None:
        frame = decode(self.address, manufacturer_payload(info.raw, info.manufacturer_data))
        if frame is None:
            return

        now = self.hass.loop.time()
        if self._pending is None and (
            self._last_packet is None or now - self._last_packet >= SESSION_GAP
        ):
            self._completed = False
        self._last_packet = now

        if isinstance(frame, Impedance):
            if self._pending and 0 < frame.ohms < 0xFFFF:
                self._finish(frame)
            return

        if not frame.grams:
            self._finish()
            self._completed = False
            return

        if not frame.settled:
            if self._pending is None:
                self._completed = False
            return

        if not self._completed and self._pending is None:
            self._pending = (frame.grams, dt_util.now())
            self._timer = self.hass.loop.call_later(IMPEDANCE_TIMEOUT, self._finish)

    @callback
    def _finish(self, impedance: Impedance | None = None) -> None:
        if self._timer:
            self._timer.cancel()
            self._timer = None
        if self._pending is None:
            return

        grams, timestamp = self._pending
        self._completed = True
        self._pending = None
        weight = grams / 1000
        capture = {
            "id": uuid4().hex,
            "timestamp": timestamp.isoformat(),
            "weight_kg": weight,
            "impedance_ohm": impedance.ohms if impedance else None,
            "algorithm_code": impedance.algorithm_code if impedance else None,
            "metrics": {},
            "status": "pending",
        }
        capture.update(profile_changes(capture, self.entry.options))
        task = self.hass.async_create_task(self._async_save(capture), "Save Fitdays capture")
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _async_save(self, capture: dict) -> None:
        try:
            await self.history.async_append(capture)
        except HomeAssistantError, OSError:
            LOGGER.exception("Could not save a Fitdays scale capture")

    async def async_upload(self, capture_id: str, account: dict, retry: bool) -> None:
        if self._stopping:
            raise HomeAssistantError(
                "The scale integration is unloading. Try again when it is ready."
            )
        task = self.hass.async_create_task(
            self._async_upload(capture_id, account, retry), "Send Fitdays capture to Garmin"
        )
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        await asyncio.shield(task)

    async def _async_upload(self, capture_id: str, account: dict, retry: bool) -> None:
        data = await self.history.async_begin_upload(capture_id, account, retry)
        try:
            await async_send(self.hass, data)
            await self.history.async_confirm_upload(capture_id)
        except Exception as err:
            LOGGER.debug("Garmin Connect could not confirm the Fitdays upload", exc_info=True)
            raise HomeAssistantError(
                "The upload could not be confirmed. Check Garmin Connect before retrying."
            ) from err
        finally:
            self.history.uploading.discard(capture_id)
