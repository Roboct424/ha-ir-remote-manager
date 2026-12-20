"""Config flow для IR Remote Manager."""
from __future__ import annotations

from typing import Any

import probatio

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult

from . import DOMAIN, find_blasters, load_catalog, load_code


class IRRemoteManagerConfigFlow(ConfigFlow, domain=DOMAIN):
    """Мастер добавления виртуального ИК-устройства (кондиционера)."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        blasters = find_blasters(self.hass)
        catalog = await self.hass.async_add_executor_job(load_catalog, self.hass)
        codes = {
            c["id"]: f'{c["manufacturer"]} — {", ".join((c["models"] or [])[:2])} ({c["id"]})'
            for c in catalog.get("climate", [])
        }

        if not blasters:
            return self.async_abort(reason="no_blasters")
        if not codes:
            return self.async_abort(reason="no_codes")

        if user_input is not None:
            code_id = user_input["code_id"]
            code = await self.hass.async_add_executor_job(
                load_code, self.hass, "climate", code_id
            )
            if code is None:
                errors["base"] = "not_found"
            else:
                name = (user_input.get("name") or "").strip() or (
                    f'Кондиционер {code.get("manufacturer", "")} {code_id}'
                )
                return self.async_create_entry(
                    title=name,
                    data={
                        "blaster": user_input["blaster"],
                        "code_type": "climate",
                        "code_id": code_id,
                        "name": name,
                    },
                )

        schema = probatio.Schema(
            {
                probatio.Required("blaster"): probatio.In(blasters),
                probatio.Required("code_id"): probatio.In(codes),
                probatio.Optional("name", default=""): str,
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)
