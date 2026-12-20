"""ИК-свет: light-сущности поверх ИК-бластеров ZG-IR01."""
from __future__ import annotations

import logging

from homeassistant.components.light import ColorMode, LightEntity
from homeassistant.helpers.restore_state import RestoreEntity

from . import load_code
from .helpers import assign_area, send_ir

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(hass, entry, async_add_entities):
    if entry.data.get("code_type") != "light":
        return
    code = await hass.async_add_executor_job(load_code, hass, "light", entry.data["code_id"])
    if code is None:
        return
    async_add_entities([IRLight(hass, entry, code)])


class IRLight(LightEntity, RestoreEntity):
    _attr_should_poll = False

    def __init__(self, hass, entry, code):
        self.hass = hass
        self._entry = entry
        self._code = code
        self._attr_name = entry.data.get("name") or entry.title
        self._attr_unique_id = f"ir_remote_manager_{entry.entry_id}"
        self._attr_color_mode = ColorMode.ONOFF
        self._attr_supported_color_modes = {ColorMode.ONOFF}
        self._attr_is_on = False

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        assign_area(self.hass, self.entity_id, self._entry.data.get("area_id"))
        last = await self.async_get_last_state()
        if last is not None:
            self._attr_is_on = last.state == "on"

    def _send(self, key: str):
        payload = (self._code.get("commands") or {}).get(key)
        send_ir(self.hass, self._entry.data["blaster"], payload)

    async def async_turn_on(self, **kwargs):
        self._attr_is_on = True
        self._send("on")
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs):
        self._attr_is_on = False
        self._send("off")
        self.async_write_ha_state()
