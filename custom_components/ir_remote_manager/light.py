"""ИК-свет: light-сущности поверх ИК-бластеров ZG-IR01.

Поддержка зависит от модели (наличия команд в коде):
- on/off — всегда;
- яркость: brighten/dim по списку brightness;
- цветовая температура: colder/warmer по списку colorTemperature.
"""
from __future__ import annotations

import asyncio
import logging

from homeassistant.components.light import (
    ATTR_BRIGHTNESS,
    ATTR_COLOR_TEMP_KELVIN,
    ColorMode,
    LightEntity,
)
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.util import slugify

from . import device_info, entry_area_id, load_code
from .helpers import assign_area, send_ir

_LOGGER = logging.getLogger(__name__)

STEP_DELAY = 0.35


def _closest_index(value: float, levels: list) -> int:
    return min(range(len(levels)), key=lambda i: abs(float(levels[i]) - float(value)))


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
        self._attr_has_entity_name = True
        self._attr_name = None
        self._attr_device_info = device_info(entry, code)
        self._attr_unique_id = f"ir_remote_manager_{entry.entry_id}"
        self.entity_id = f"light.{slugify(entry.data.get('name') or entry.title)}"
        self._cmds = code.get("commands") or {}
        self._brightnesses = list(code.get("brightness") or [])
        self._colortemps = list(code.get("colorTemperature") or [])
        self._has_bright = bool(self._brightnesses) and (
            "brighten" in self._cmds or "dim" in self._cmds
        )
        self._has_ct = bool(self._colortemps) and (
            "colder" in self._cmds or "warmer" in self._cmds
        )

        self._is_on = False
        self._brightness = self._brightnesses[-1] if self._has_bright else None
        self._colortemp = self._colortemps[-1] if self._has_ct else None
        if self._has_ct:
            self._color_mode = ColorMode.COLOR_TEMP
        elif self._has_bright:
            self._color_mode = ColorMode.BRIGHTNESS
        else:
            self._color_mode = ColorMode.ONOFF
        self._attr_supported_color_modes = {self._color_mode}
        self._attr_color_mode = self._color_mode
        if self._has_ct:
            self._attr_min_color_temp_kelvin = min(self._colortemps)
            self._attr_max_color_temp_kelvin = max(self._colortemps)

    # ---- properties ----
    @property
    def is_on(self):
        return self._is_on

    @property
    def brightness(self):
        return self._brightness

    @property
    def color_temp_kelvin(self):
        return self._colortemp

    # ---- lifecycle ----
    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        assign_area(self.hass, self.entity_id, entry_area_id(self.hass, self._entry))
        last = await self.async_get_last_state()
        if last is None:
            return
        self._is_on = last.state == "on"
        b = last.attributes.get("brightness")
        if b is not None:
            try:
                self._brightness = int(b)
            except (TypeError, ValueError):
                pass
        ct = last.attributes.get("color_temp_kelvin")
        if ct is not None:
            try:
                self._colortemp = int(ct)
            except (TypeError, ValueError):
                pass

    # ---- helpers ----
    def _payload(self, key: str):
        return self._cmds.get(key)

    async def _send_steps(self, cmd_key: str, steps: int) -> None:
        payload = self._payload(cmd_key)
        if not payload:
            return
        for _ in range(max(1, steps)):
            send_ir(self.hass, self._entry.data["blaster"], payload)
            await asyncio.sleep(STEP_DELAY)

    # ---- commands ----
    async def async_turn_on(self, **kwargs):
        if not self._is_on:
            self._is_on = True
            send_ir(self.hass, self._entry.data["blaster"], self._payload("on"))

        if ATTR_BRIGHTNESS in kwargs and self._has_bright:
            target = int(kwargs[ATTR_BRIGHTNESS])
            old_i = _closest_index(self._brightness if self._brightness else self._brightnesses[-1], self._brightnesses)
            new_i = _closest_index(target, self._brightnesses)
            steps = new_i - old_i
            if steps != 0:
                cmd = "dim" if steps < 0 else "brighten"
                await self._send_steps(cmd, abs(steps))
            self._brightness = self._brightnesses[new_i]

        if ATTR_COLOR_TEMP_KELVIN in kwargs and self._has_ct:
            target = int(kwargs[ATTR_COLOR_TEMP_KELVIN])
            old_i = _closest_index(self._colortemp if self._colortemp else self._colortemps[-1], self._colortemps)
            new_i = _closest_index(target, self._colortemps)
            steps = new_i - old_i
            if steps != 0:
                cmd = "warmer" if steps < 0 else "colder"
                await self._send_steps(cmd, abs(steps))
            self._colortemp = self._colortemps[new_i]

        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs):
        self._is_on = False
        send_ir(self.hass, self._entry.data["blaster"], self._payload("off"))
        self.async_write_ha_state()
