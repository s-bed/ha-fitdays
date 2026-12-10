"""Reuse the authenticated Garmin Connect integration for scale uploads."""

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, SupportsResponse, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er

from .const import GARMIN_BODY_FAT_MAX, GARMIN_BODY_FAT_MIN

GARMIN_DOMAIN = "garmin_connect"
GARMIN_ACTION = (GARMIN_DOMAIN, "add_body_composition")


@callback
def list_accounts(hass: HomeAssistant) -> list[dict[str, str]]:
    """Return one enabled Garmin Connect weight sensor per loaded account."""
    if not hass.services.has_service(*GARMIN_ACTION):
        return []
    registry = er.async_get(hass)
    accounts = []
    for entry in hass.config_entries.async_entries(GARMIN_DOMAIN):
        if entry.state is not ConfigEntryState.LOADED:
            continue
        sensors = sorted(
            entity.entity_id
            for entity in er.async_entries_for_config_entry(registry, entry.entry_id)
            if entity.platform == GARMIN_DOMAIN
            and entity.domain == "sensor"
            and entity.disabled_by is None
            and (entity.original_device_class == "weight" or entity.device_class == "weight")
        )
        if sensors:
            accounts.append({"id": entry.entry_id, "name": entry.title, "entity_id": sensors[0]})
    return sorted(accounts, key=lambda account: (account["name"].casefold(), account["id"]))


def upload_data(capture: dict, entity_id: str) -> dict:
    """Prepare the timestamp and values accepted by Garmin Connect's service."""
    weight = capture["weight_kg"]
    if not 20 <= weight <= 300:
        raise HomeAssistantError("Garmin Connect accepts weights from 20 to 300 kg.")
    data = {
        "entity_id": entity_id,
        "weight": weight,
        "timestamp": capture["timestamp"],
    }
    bmi = capture["metrics"].get("bmi")
    if bmi is not None and 10 <= bmi <= 60:
        data["bmi"] = bmi
    percent_fat = capture.get("fitdays_percent_fat")
    if percent_fat is not None and GARMIN_BODY_FAT_MIN <= percent_fat <= GARMIN_BODY_FAT_MAX:
        data["percent_fat"] = percent_fat
    return data


async def async_send(hass: HomeAssistant, data: dict) -> None:
    """Send an approved weigh-in to Garmin Connect."""
    response = hass.services.supports_response(*GARMIN_ACTION)
    result = await hass.services.async_call(
        *GARMIN_ACTION,
        data,
        blocking=True,
        return_response=response is not SupportsResponse.NONE,
    )
    if isinstance(result, dict) and (result.get("success") is False or result.get("error")):
        raise HomeAssistantError("Garmin Connect reported an upload failure.")
