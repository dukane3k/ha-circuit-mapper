"""Config and options flow for Circuit Mapper."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_NAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import selector

from .const import (
    CONF_BRANCH_SENSORS,
    CONF_MAINS_SENSORS,
    CONF_NOTIFY_SERVICE,
    CONF_SETTLE_SECONDS,
    DEFAULT_NAME,
    DEFAULT_SETTLE_SECONDS,
    DOMAIN,
)

# notify services that need a target entity rather than a message alone
_SKIP_NOTIFY = {"send_message"}


def _notify_options(hass: HomeAssistant) -> list[str]:
    return sorted(
        s for s in hass.services.async_services_for_domain("notify") if s not in _SKIP_NOTIFY
    )


def _power_sensors(multiple: bool) -> selector.EntitySelector:
    return selector.EntitySelector(
        selector.EntitySelectorConfig(
            domain="sensor", device_class="power", multiple=multiple
        )
    )


def _options_schema(hass: HomeAssistant, current: dict[str, Any]) -> vol.Schema:
    notify = current.get(CONF_NOTIFY_SERVICE)
    return vol.Schema(
        {
            vol.Required(
                CONF_BRANCH_SENSORS, default=current.get(CONF_BRANCH_SENSORS, [])
            ): _power_sensors(True),
            vol.Optional(
                CONF_MAINS_SENSORS, default=current.get(CONF_MAINS_SENSORS, [])
            ): _power_sensors(True),
            vol.Optional(
                CONF_NOTIFY_SERVICE,
                description={"suggested_value": notify} if notify else None,
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=_notify_options(hass),
                    custom_value=True,
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
            vol.Required(
                CONF_SETTLE_SECONDS,
                default=current.get(CONF_SETTLE_SECONDS, DEFAULT_SETTLE_SECONDS),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=5,
                    max=120,
                    step=1,
                    unit_of_measurement="s",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
        }
    )


def _validate(user_input: dict[str, Any]) -> tuple[dict[str, str], dict[str, Any]]:
    errors: dict[str, str] = {}
    branch = list(user_input.get(CONF_BRANCH_SENSORS) or [])
    mains = list(user_input.get(CONF_MAINS_SENSORS) or [])
    if not branch:
        errors[CONF_BRANCH_SENSORS] = "no_branch"
    elif set(branch) & set(mains):
        errors[CONF_MAINS_SENSORS] = "overlap"
    options = {
        CONF_BRANCH_SENSORS: branch,
        CONF_MAINS_SENSORS: mains,
        CONF_SETTLE_SECONDS: int(user_input.get(CONF_SETTLE_SECONDS, DEFAULT_SETTLE_SECONDS)),
    }
    notify = (user_input.get(CONF_NOTIFY_SERVICE) or "").strip()
    if notify:
        options[CONF_NOTIFY_SERVICE] = notify.removeprefix("notify.")
    return errors, options


class CircuitMapperConfigFlow(ConfigFlow, domain=DOMAIN):
    """Set up a Circuit Mapper for one energy monitor (or panel)."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            errors, options = _validate(user_input)
            if not errors:
                return self.async_create_entry(
                    title=user_input.get(CONF_NAME) or DEFAULT_NAME,
                    data={},
                    options=options,
                )
        schema = vol.Schema(
            {vol.Required(CONF_NAME, default=DEFAULT_NAME): str}
        ).extend(_options_schema(self.hass, user_input or {}).schema)
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> CircuitMapperOptionsFlow:
        return CircuitMapperOptionsFlow()


class CircuitMapperOptionsFlow(OptionsFlowWithReload):
    """Change sensors, notifications or timing; reloads the entry."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            errors, options = _validate(user_input)
            if not errors:
                return self.async_create_entry(data=options)
        current = user_input or dict(self.config_entry.options)
        return self.async_show_form(
            step_id="init",
            data_schema=_options_schema(self.hass, current),
            errors=errors,
        )
