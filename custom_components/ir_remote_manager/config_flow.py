"""Config flow для IR Remote Manager."""
from __future__ import annotations

from typing import Any

import probatio

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult

from . import DOMAIN, find_blasters, list_areas, load_catalog, load_code

TYPE_TITLES = {
    "climate": "Кондиционер (термостат)",
    "fan": "Вентилятор",
    "light": "Свет (ИК)",
    "media_player": "ТВ / ресивер / медиа",
}


class IRRemoteManagerConfigFlow(ConfigFlow, domain=DOMAIN):
    """Мастер добавления виртуального ИК-устройства."""

    VERSION = 1

    def __init__(self) -> None:
        self._code_type: str | None = None

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Шаг 1: тип устройства."""
        if user_input is not None:
            self._code_type = user_input["code_type"]
            return await self.async_step_device()
        return self.async_show_form(
            step_id="user",
            data_schema=probatio.Schema(
                {probatio.Required("code_type"): probatio.In(TYPE_TITLES)}
            ),
        )

    async def async_step_device(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Шаг 2: бластер, код, название, комната."""
        errors: dict[str, str] = {}
        ctype = self._code_type or "climate"
        blasters = find_blasters(self.hass)
        areas = list_areas(self.hass)
        catalog = await self.hass.async_add_executor_job(load_catalog, self.hass)
        codes = {
            c["id"]: f'{c["manufacturer"]} — {", ".join((c["models"] or [])[:2])} ({c["id"]})'
            for c in catalog.get(ctype, [])
        }
        if not blasters:
            return self.async_abort(reason="no_blasters")
        if not codes:
            return self.async_abort(reason="no_codes")

        if user_input is not None:
            code_id = user_input["code_id"]
            code = await self.hass.async_add_executor_job(
                load_code, self.hass, ctype, code_id
            )
            if code is None:
                errors["base"] = "not_found"
            else:
                name = (user_input.get("name") or "").strip() or (
                    f'{TYPE_TITLES.get(ctype, ctype)} {code.get("manufacturer", "")} {code_id}'
                )
                return self.async_create_entry(
                    title=name,
                    data={
                        "blaster": user_input["blaster"],
                        "code_type": ctype,
                        "code_id": code_id,
                        "name": name,
                        "area_id": user_input.get("area_id") or None,
                    },
                )

        schema = probatio.Schema(
            {
                probatio.Required("blaster"): probatio.In(blasters),
                probatio.Required("code_id"): probatio.In(codes),
                probatio.Optional("name", default=""): str,
                probatio.Optional("area_id", default=""): probatio.In(areas),
            }
        )
        return self.async_show_form(
            step_id="device",
            data_schema=schema,
            errors=errors,
        )
