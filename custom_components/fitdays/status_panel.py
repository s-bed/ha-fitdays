"""Register the Fitdays sidebar and authenticated review commands."""

import json
from pathlib import Path

import voluptuous as vol
from homeassistant.components import frontend, panel_custom, websocket_api
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError

from .capture_storage import REVIEW_STATES
from .composition import capture_metrics, profile_changes
from .const import CONF_BIRTH_DATE, CONF_HEIGHT, CONF_SEX, DOMAIN
from .garmin_upload import GARMIN_ACTION, list_accounts
from .scale import FitdaysScale

PANEL_PATH = "fitdays-scale"
CAPTURE_ID = vol.Match(r"^[0-9a-f]{32}$")


@callback
def _scale(hass: HomeAssistant, entry_id: str) -> FitdaysScale:
    entry = hass.config_entries.async_get_entry(entry_id)
    if entry is None or entry.domain != DOMAIN or entry.state is not ConfigEntryState.LOADED:
        raise HomeAssistantError("This scale is unavailable. Refresh the list.")
    return entry.runtime_data


@websocket_api.websocket_command({"type": f"{DOMAIN}/captures/list"})
@websocket_api.require_admin
@callback
def _list(hass, connection, msg):
    scales = []
    for entry in hass.config_entries.async_loaded_entries(DOMAIN):
        scale: FitdaysScale = entry.runtime_data
        scales.append(
            {
                "id": entry.entry_id,
                "name": entry.title,
                "address": scale.address,
                "profile_configured": all(
                    key in entry.options for key in (CONF_HEIGHT, CONF_BIRTH_DATE, CONF_SEX)
                ),
                "captures": [
                    {
                        **capture,
                        "metrics": capture_metrics(capture),
                        "uploading": capture["id"] in scale.history.uploading,
                        "can_estimate": capture["status"] == "pending"
                        and bool(profile_changes(capture, entry.options)),
                    }
                    for capture in scale.history.captures
                ],
            }
        )
    connection.send_result(
        msg["id"],
        {
            "scales": scales,
            "garmin_available": hass.services.has_service(*GARMIN_ACTION),
            "accounts": list_accounts(hass),
        },
    )


@websocket_api.websocket_command(
    {
        "type": f"{DOMAIN}/captures/fitdays_body_fat",
        vol.Required("entry_id"): str,
        vol.Required("capture_id"): CAPTURE_ID,
        vol.Required("percent_fat"): vol.Any(float, int),
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def _fitdays_body_fat(hass, connection, msg):
    try:
        scale = _scale(hass, msg["entry_id"])
        await scale.history.async_set_fitdays_body_fat(msg["capture_id"], msg["percent_fat"])
    except (HomeAssistantError, OSError) as err:
        connection.send_error(msg["id"], "save_failed", str(err))
    else:
        connection.send_result(msg["id"])


@websocket_api.websocket_command(
    {
        "type": f"{DOMAIN}/captures/estimate",
        vol.Required("entry_id"): str,
        vol.Required("capture_id"): CAPTURE_ID,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def _estimate(hass, connection, msg):
    try:
        scale = _scale(hass, msg["entry_id"])
        await scale.history.async_apply_profile(msg["capture_id"], scale.entry.options)
    except (HomeAssistantError, OSError) as err:
        connection.send_error(msg["id"], "calculation_failed", str(err))
    else:
        connection.send_result(msg["id"])


@websocket_api.websocket_command(
    {
        "type": f"{DOMAIN}/captures/review",
        vol.Required("entry_id"): str,
        vol.Required("capture_id"): CAPTURE_ID,
        vol.Required("status"): vol.In(REVIEW_STATES),
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def _review(hass, connection, msg):
    try:
        scale = _scale(hass, msg["entry_id"])
        await scale.history.async_review(msg["capture_id"], msg["status"])
    except (HomeAssistantError, OSError) as err:
        connection.send_error(msg["id"], "review_failed", str(err))
    else:
        connection.send_result(msg["id"])


@websocket_api.websocket_command(
    {
        "type": f"{DOMAIN}/captures/upload",
        vol.Required("entry_id"): str,
        vol.Required("capture_id"): CAPTURE_ID,
        vol.Required("account_id"): str,
        vol.Optional("retry", default=False): bool,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def _upload(hass, connection, msg):
    try:
        scale = _scale(hass, msg["entry_id"])
        account = next(
            (item for item in list_accounts(hass) if item["id"] == msg["account_id"]), None
        )
        if account is None:
            raise HomeAssistantError("The selected Garmin Connect account is unavailable.")
        await scale.async_upload(msg["capture_id"], account, msg["retry"])
    except (HomeAssistantError, OSError) as err:
        connection.send_error(msg["id"], "upload_failed", str(err))
    else:
        connection.send_result(msg["id"])


async def async_setup_panel(hass: HomeAssistant) -> None:
    if frontend.async_panel_exists(hass, PANEL_PATH):
        return
    directory = Path(__file__).parent
    manifest_text = await hass.async_add_executor_job(
        (directory / "manifest.json").read_text, "utf-8"
    )
    version = json.loads(manifest_text)["version"]
    url = f"/fitdays_static/{version}/fitdays-panel.js"
    path = directory / "frontend" / "fitdays-panel.js"
    await hass.http.async_register_static_paths([StaticPathConfig(url, str(path), False)])
    for command in (_list, _review, _estimate, _fitdays_body_fat, _upload):
        websocket_api.async_register_command(hass, command)
    await panel_custom.async_register_panel(
        hass,
        frontend_url_path=PANEL_PATH,
        webcomponent_name="fitdays-scale-panel",
        sidebar_title="Fitdays Scale",
        sidebar_icon="mdi:scale-bathroom",
        module_url=url,
        embed_iframe=False,
        trust_external=False,
        require_admin=True,
    )
