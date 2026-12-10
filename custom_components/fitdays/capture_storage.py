"""Persist the last five weigh-ins and their manual review decisions."""

import asyncio
from collections.abc import Callable
from datetime import datetime

from homeassistant.core import CoreState, HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.storage import Store

from .composition import profile_changes
from .const import CAPTURE_LIMIT, DOMAIN, GARMIN_BODY_FAT_MAX, GARMIN_BODY_FAT_MIN
from .garmin_upload import upload_data

REVIEW_STATES = {
    "ignored": {"pending"},
    "pending": {"ignored"},
    "uploaded": {"check_garmin"},
}


class CaptureStorage:
    """Serialize capture saves and keep enough state to avoid accidental retries."""

    def __init__(self, hass: HomeAssistant, entry_id: str, notify: Callable[[], None]):
        self.hass = hass
        self.store = Store(hass, 1, f"{DOMAIN}.{entry_id}", private=True, atomic_writes=True)
        self.captures: list[dict] = []
        self._notify = notify
        self._lock = asyncio.Lock()
        self.uploading: set[str] = set()

    async def async_load(self) -> None:
        data = await self.store.async_load()
        if data:
            self.captures = data["captures"][:CAPTURE_LIMIT]

    async def _async_save(self, captures: list[dict]) -> None:
        await self.store.async_save({"captures": captures})
        self.captures = captures
        self._notify()

    async def async_append(self, capture: dict) -> None:
        async with self._lock:
            captures = sorted(
                [capture, *self.captures],
                key=lambda item: datetime.fromisoformat(item["timestamp"]),
                reverse=True,
            )
            await self._async_save(captures[:CAPTURE_LIMIT])

    def get_capture(self, capture_id: str) -> dict:
        for capture in self.captures:
            if capture["id"] == capture_id:
                return capture
        raise HomeAssistantError("This capture has expired. Refresh the list.")

    async def _async_replace(self, capture: dict, **changes) -> None:
        updated = {**capture, **changes}
        await self._async_save(
            [updated if item["id"] == updated["id"] else item for item in self.captures]
        )

    async def async_review(self, capture_id: str, status: str) -> None:
        async with self._lock:
            capture = self.get_capture(capture_id)
            if capture_id in self.uploading or capture["status"] not in REVIEW_STATES[status]:
                raise HomeAssistantError("The capture status has changed. Refresh the list.")
            await self._async_replace(capture, status=status)

    async def async_apply_profile(self, capture_id: str, profile: dict) -> None:
        """Calculate missing composition fields for a weigh-in selected for review."""
        async with self._lock:
            capture = self.get_capture(capture_id)
            if capture["status"] != "pending" or capture_id in self.uploading:
                raise HomeAssistantError("Only a capture ready for review can be recalculated.")
            changes = profile_changes(capture, profile)
            if not changes:
                raise HomeAssistantError("The current profile adds no estimates to this capture.")
            await self._async_replace(capture, **changes)

    async def async_set_fitdays_body_fat(self, capture_id: str, percent_fat: float) -> None:
        """Save an app result specifically for the weigh-in awaiting review."""
        if isinstance(percent_fat, bool) or not (
            GARMIN_BODY_FAT_MIN <= percent_fat <= GARMIN_BODY_FAT_MAX
        ):
            raise HomeAssistantError("Enter a body fat percentage between 1 and 70.")
        async with self._lock:
            capture = self.get_capture(capture_id)
            if capture["status"] != "pending" or capture_id in self.uploading:
                raise HomeAssistantError("Only a capture ready for review can be edited.")
            await self._async_replace(
                capture, fitdays_percent_fat=percent_fat, fitdays_body_fat_source="app"
            )

    async def async_begin_upload(self, capture_id: str, account: dict, retry: bool) -> dict:
        async with self._lock:
            if self.hass.state is CoreState.stopping:
                raise HomeAssistantError(
                    "Home Assistant is shutting down. Try again after it restarts."
                )
            capture = self.get_capture(capture_id)
            expected = "check_garmin" if retry else "pending"
            if capture_id in self.uploading or capture["status"] != expected:
                raise HomeAssistantError("This capture is no longer ready for that upload.")
            data = upload_data(capture, account["entity_id"])
            self.uploading.add(capture_id)
            try:
                await self._async_replace(
                    capture, status="check_garmin", garmin_account=account["name"]
                )
                # Store logs write failures. Require a durable retry marker before sending.
                if await self.store.async_load() != {"captures": self.captures}:
                    self.captures = [
                        capture if item["id"] == capture_id else item for item in self.captures
                    ]
                    raise HomeAssistantError(
                        "Could not save the upload status. Try again when storage is available."
                    )
            except BaseException:
                self.uploading.discard(capture_id)
                raise
            return data

    async def async_confirm_upload(self, capture_id: str) -> None:
        async with self._lock:
            for capture in self.captures:
                if capture["id"] == capture_id:
                    await self._async_replace(capture, status="uploaded")
                    return
