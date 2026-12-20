"""Config flow для IR Remote Manager."""
from __future__ import annotations

from typing import Any

import probatio

from homeassistant.config_entries import (
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)

from . import (
    DOMAIN,
    SENSOR_OFF,
    blaster_area_id,
    find_blasters,
    load_catalog,
    load_code,
    register_services,
)
from .helpers import blaster_sensors

TYPE_TITLES = {
    "climate": "Кондиционер (термостат)",
    "fan": "Вентилятор",
    "light": "Свет (ИК)",
    "media_player": "ТВ / ресивер / медиа",
}


def _dropdown(options: list[SelectOptionDict]) -> SelectSelector:
    """Выпадающий список (HA по умолчанию рисует мало опций радиокнопками)."""
    return SelectSelector(
        SelectSelectorConfig(options=options, mode=SelectSelectorMode.DROPDOWN)
    )


def _sensor_choices(hass, state, device_class: str, auto_entity: str | None) -> list[SelectOptionDict]:
    """Варианты выбора датчика: «Авто» + все сенсоры нужного класса."""
    if auto_entity:
        auto_label = f"Авто — датчик бластера ({auto_entity})"
    else:
        auto_label = "Авто — у бластера нет такого датчика"
    out = [
        SelectOptionDict(value="", label=auto_label),
        SelectOptionDict(value=SENSOR_OFF, label="Отключено"),
    ]
    for st in hass.states.async_all("sensor"):
        if st.attributes.get("device_class") != device_class:
            continue
        name = st.attributes.get("friendly_name") or st.entity_id
        out.append(
            SelectOptionDict(value=st.entity_id, label=f"{name} ({st.entity_id})")
        )
    if state and state not in [o["value"] for o in out]:
        out.append(SelectOptionDict(value=state, label=f"{state} (не найден)"))
    return out


class IROptionsFlow(OptionsFlowWithReload):
    """Настройки записи: датчики температуры/влажности для кондиционера."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        entry = self.config_entry
        if entry.data.get("code_type", "climate") != "climate":
            return self.async_abort(reason="not_climate")
        if user_input is not None:
            data: dict[str, Any] = {}
            for key in ("temperature_sensor", "humidity_sensor"):
                val = user_input.get(key) or ""
                if val:
                    # entity_id или SENSOR_OFF; пусто = авто по бластеру
                    data[key] = val
            return self.async_create_entry(data=data)

        blaster = entry.data.get("blaster", "")
        auto_temp, auto_hum = blaster_sensors(self.hass, blaster)
        opts = entry.options or {}
        cur_temp = opts.get("temperature_sensor") or ""
        cur_hum = opts.get("humidity_sensor") or ""
        schema = probatio.Schema(
            {
                probatio.Optional("temperature_sensor", default=cur_temp): _dropdown(
                    _sensor_choices(self.hass, cur_temp, "temperature", auto_temp)
                ),
                probatio.Optional("humidity_sensor", default=cur_hum): _dropdown(
                    _sensor_choices(self.hass, cur_hum, "humidity", auto_hum)
                ),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)


class IRRemoteManagerConfigFlow(ConfigFlow, domain=DOMAIN):
    """Мастер добавления виртуального ИК-устройства."""

    VERSION = 1

    def __init__(self) -> None:
        self._code_type: str | None = None

    @staticmethod
    @callback
    def async_get_options_flow(config_entry) -> IROptionsFlow:
        return IROptionsFlow()

    async def _catalog(self) -> dict:
        """Каталог кодов: читается с диска один раз за запуск HA."""
        data = self.hass.data.setdefault(DOMAIN, {})
        catalog = data.get("_catalog")
        if catalog is None:
            catalog = await self.hass.async_add_executor_job(load_catalog, self.hass)
            data["_catalog"] = catalog
        return catalog

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Шаг 1: тип устройства."""
        register_services(self.hass)
        if user_input is not None:
            self._code_type = user_input["code_type"]
            return await self.async_step_device()
        return self.async_show_form(
            step_id="user",
            data_schema=probatio.Schema(
                {
                    probatio.Required("code_type"): _dropdown(
                        [
                            SelectOptionDict(value=k, label=v)
                            for k, v in TYPE_TITLES.items()
                        ]
                    )
                }
            ),
        )

    async def async_step_device(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Шаг 2: бластер, модель, название (комната — автоматически по бластеру)."""
        errors: dict[str, str] = {}
        ctype = self._code_type or "climate"
        blasters = find_blasters(self.hass)
        catalog = await self._catalog()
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
                        # комната назначается автоматически по комнате бластера
                        "area_id": blaster_area_id(self.hass, user_input["blaster"]),
                    },
                )

        schema = probatio.Schema(
            {
                probatio.Required("blaster"): _dropdown(
                    [
                        SelectOptionDict(value=ieee, label=label)
                        for ieee, label in blasters.items()
                    ]
                ),
                probatio.Required("code_id"): _dropdown(
                    [
                        SelectOptionDict(value=code_id, label=label)
                        for code_id, label in codes.items()
                    ]
                ),
                probatio.Optional("name", default=""): str,
            }
        )
        return self.async_show_form(
            step_id="device",
            data_schema=schema,
            errors=errors,
        )
