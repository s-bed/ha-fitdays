"""Bluetooth discovery, manual setup, and estimation profile options."""

import re

import voluptuous as vol
from homeassistant.components import bluetooth
from homeassistant.config_entries import ConfigEntry, ConfigFlow, OptionsFlow
from homeassistant.const import CONF_ADDRESS
from homeassistant.core import callback
from homeassistant.helpers import selector
from homeassistant.util import dt as dt_util

from .const import CONF_BIRTH_DATE, CONF_FITDAYS_MODE, CONF_HEIGHT, CONF_SEX, DOMAIN, MANUFACTURER_ID
from .protocol import decode

ADDRESS = re.compile(r"(?:[0-9A-F]{2}:){5}[0-9A-F]{2}")


class FitdaysConfigFlow(ConfigFlow, domain=DOMAIN):
    """Configure one local scale by Bluetooth address."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return FitdaysOptionsFlow()

    async def async_step_bluetooth(self, discovery_info: bluetooth.BluetoothServiceInfoBleak):
        address = discovery_info.address.upper()
        if (
            not ADDRESS.fullmatch(address)
            or decode(address, discovery_info.manufacturer_data.get(MANUFACTURER_ID, b"")) is None
        ):
            return self.async_abort(reason="unsupported_device")
        await self.async_set_unique_id(address)
        self._abort_if_unique_id_configured()
        self._discovery = {CONF_ADDRESS: address, "name": discovery_info.name}
        self.context["title_placeholders"] = {"name": discovery_info.name}
        return await self.async_step_confirm()

    async def async_step_confirm(self, user_input=None):
        if user_input is not None:
            return self.async_create_entry(title=self._discovery["name"], data=self._discovery)
        self._set_confirm_only()
        return self.async_show_form(step_id="confirm", description_placeholders=self._discovery)

    async def async_step_user(self, user_input=None):
        errors = {}
        if user_input is not None:
            address = user_input[CONF_ADDRESS].strip().upper().replace("-", ":")
            if ADDRESS.fullmatch(address):
                await self.async_set_unique_id(address)
                self._abort_if_unique_id_configured()
                info = bluetooth.async_last_service_info(self.hass, address, connectable=False)
                name = info.name if info and info.name != address else "Fitdays Scale"
                return self.async_create_entry(title=name, data={CONF_ADDRESS: address})
            errors[CONF_ADDRESS] = "invalid_address"
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema({vol.Required(CONF_ADDRESS): str}),
            errors=errors,
        )


class FitdaysOptionsFlow(OptionsFlow):
    """Set an optional profile for the person whose weigh-ins will be reviewed."""

    async def async_step_init(self, user_input=None):
        errors = {}
        if user_input is not None:
            has_height = CONF_HEIGHT in user_input
            has_birth_date = CONF_BIRTH_DATE in user_input
            has_sex = CONF_SEX in user_input
            if (has_birth_date or has_sex or CONF_FITDAYS_MODE in user_input) and not (
                has_height and has_birth_date and has_sex
            ):
                errors["base"] = "incomplete_profile"
            elif (
                has_birth_date
                and dt_util.parse_date(user_input[CONF_BIRTH_DATE]) >= dt_util.now().date()
            ):
                errors[CONF_BIRTH_DATE] = "invalid_birth_date"
            else:
                return self.async_create_entry(title="", data=user_input)

        schema = vol.Schema(
            {
                vol.Optional(CONF_HEIGHT): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=80, max=250, step=0.1, mode="box", unit_of_measurement="cm"
                    )
                ),
                vol.Optional(CONF_BIRTH_DATE): selector.DateSelector(),
                vol.Optional(CONF_SEX): selector.SelectSelector(
                    selector.SelectSelectorConfig(options=["female", "male"], translation_key="sex")
                ),
                vol.Optional(CONF_FITDAYS_MODE): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=["standard", "athlete"], translation_key="fitdays_mode"
                    )
                ),
            }
        )
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                schema, self.config_entry.options if user_input is None else user_input
            ),
            errors=errors,
        )
