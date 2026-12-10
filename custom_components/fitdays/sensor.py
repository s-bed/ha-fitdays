"""Expose the latest completed Fitdays weigh-in as Home Assistant sensors."""

from dataclasses import dataclass

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorEntityDescription
from homeassistant.const import PERCENTAGE, UnitOfMass
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import FitdaysEntry
from .composition import capture_metrics
from .const import DOMAIN
from .scale import FitdaysScale


@dataclass(frozen=True, kw_only=True)
class FitdaysSensorDescription(SensorEntityDescription):
    estimated: bool = False


SENSORS = (
    FitdaysSensorDescription(
        key="weight_kg",
        translation_key="weight",
        device_class=SensorDeviceClass.WEIGHT,
        native_unit_of_measurement=UnitOfMass.KILOGRAMS,
        suggested_display_precision=2,
    ),
    FitdaysSensorDescription(
        key="impedance_ohm",
        translation_key="impedance",
        native_unit_of_measurement="Ω",
    ),
    FitdaysSensorDescription(key="bmi", translation_key="bmi", estimated=True),
    FitdaysSensorDescription(
        key="percent_fat",
        translation_key="body_fat",
        estimated=True,
        native_unit_of_measurement=PERCENTAGE,
        suggested_display_precision=1,
    ),
    FitdaysSensorDescription(
        key="fat_mass",
        translation_key="fat_mass",
        estimated=True,
        device_class=SensorDeviceClass.WEIGHT,
        native_unit_of_measurement=UnitOfMass.KILOGRAMS,
    ),
    FitdaysSensorDescription(
        key="fat_free_mass",
        translation_key="fat_free_mass",
        estimated=True,
        device_class=SensorDeviceClass.WEIGHT,
        native_unit_of_measurement=UnitOfMass.KILOGRAMS,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: FitdaysEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    async_add_entities(FitdaysSensor(entry.runtime_data, description) for description in SENSORS)


class FitdaysSensor(SensorEntity):
    """One field of the latest captured weigh-in."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    entity_description: FitdaysSensorDescription

    def __init__(self, scale: FitdaysScale, description: FitdaysSensorDescription) -> None:
        self.scale = scale
        self.entity_description = description
        self._attr_unique_id = f"{scale.address}_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, scale.address)},
            manufacturer="ICOMON",
            model="Fitdays AAA series",
            name=scale.entry.title,
        )

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(async_dispatcher_connect(self.hass, self.scale.signal, self._update))

    @callback
    def _update(self) -> None:
        self.async_write_ha_state()

    @property
    def native_value(self) -> float | int | None:
        if not self.scale.history.captures:
            return None
        capture = self.scale.history.captures[0]
        data = capture_metrics(capture) if self.entity_description.estimated else capture
        return data.get(self.entity_description.key)
