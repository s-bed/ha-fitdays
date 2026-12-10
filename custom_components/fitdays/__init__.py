"""Support ICOMON/Fitdays AAA-series Bluetooth scales in Home Assistant."""

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .scale import FitdaysScale
from .status_panel import async_setup_panel

PLATFORMS = [Platform.SENSOR]
type FitdaysEntry = ConfigEntry[FitdaysScale]


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    await async_setup_panel(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: FitdaysEntry) -> bool:
    scale = FitdaysScale(hass, entry)
    await scale.history.async_load()
    entry.runtime_data = scale
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    scale.start()
    return True


async def async_unload_entry(hass: HomeAssistant, entry: FitdaysEntry) -> bool:
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    await entry.runtime_data.async_stop()
    return True


async def async_remove_entry(hass: HomeAssistant, entry: FitdaysEntry) -> None:
    await FitdaysScale(hass, entry).history.store.async_remove()
