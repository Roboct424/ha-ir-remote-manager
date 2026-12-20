"""ИК-вентиляторы: fan-сущности поверх ИК-бластеров ZG-IR01.

Структура кодов SmartIR: скорости — в commands["default"][speed],
направление — в commands["forward"/"reverse"][speed], вкл/выкл — commands["off"],
осцилляция (если есть) — commands["oscillate"].
"""
from __future__ import annotations

import logging

from homeassistant.components.fan import (
    DIRECTION_FORWARD,
    DIRECTION_REVERSE,
    FanEntity,
    FanEntityFeature,
)
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.util import slugify
from homeassistant.util.percentage import (
    ordered_list_item_to_percentage,
    percentage_to_ordered_list_item,
)

from . import device_info, entry_area_id, load_code
from .helpers import assign_area, send_ir

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(hass, entry, async_add_entities):
    if entry.data.get("code_type") != "fan":
        return
    code = await hass.async_add_executor_job(load_code, hass, "fan", entry.data["code_id"])
    if code is None:
        return
    async_add_entities([IRFan(hass, entry, code)])


class IRFan(FanEntity, RestoreEntity):
    _attr_should_poll = False

    def __init__(self, hass, entry, code):
        self.hass = hass
        self._entry = entry
        self._code = code
        self._attr_has_entity_name = True
        self._attr_name = None
        self._attr_device_info = device_info(entry, code)
        self._attr_unique_id = f"ir_remote_manager_{entry.entry_id}"
        self.entity_id = f"fan.{slugify(entry.data.get('name') or entry.title)}"
        self._speeds = list(code.get("speed") or [])
        cmds = code.get("commands") or {}
        self._has_direction = isinstance(cmds.get(DIRECTION_FORWARD), dict) and isinstance(
            cmds.get(DIRECTION_REVERSE), dict
        )
        self._oscillating = False if "oscillate" in cmds else None
        feats = FanEntityFeature.TURN_ON | FanEntityFeature.TURN_OFF
        if self._speeds:
            feats |= FanEntityFeature.SET_SPEED
        if self._has_direction:
            feats |= FanEntityFeature.DIRECTION
        if self._oscillating is not None:
            feats |= FanEntityFeature.OSCILLATE
        self._attr_supported_features = feats
        self._speed = "off"
        self._direction = DIRECTION_FORWARD if self._has_direction else None

    @property
    def speed_count(self) -> int:
        return len(self._speeds) if self._speeds else 100

    @property
    def is_on(self) -> bool:
        return self._speed != "off"

    @property
    def percentage(self):
        if self._speed == "off":
            return 0
        if self._speeds and self._speed in self._speeds:
            return ordered_list_item_to_percentage(self._speeds, self._speed)
        return None

    @property
    def current_direction(self):
        return self._direction

    @property
    def oscillating(self):
        return self._oscillating

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        assign_area(self.hass, self.entity_id, entry_area_id(self.hass, self._entry))
        last = await self.async_get_last_state()
        if last is not None and last.state == "on":
            if self._speeds:
                pct = last.attributes.get("percentage")
                try:
                    self._speed = (
                        percentage_to_ordered_list_item(self._speeds, int(pct))
                        if pct
                        else self._speeds[0]
                    )
                except Exception:  # noqa: BLE001
                    self._speed = self._speeds[0]
            if self._oscillating is not None:
                self._oscillating = bool(last.attributes.get("oscillating"))

    def _payload(self):
        c = self._code.get("commands") or {}
        if self._speed == "off":
            return c.get("off")
        if self._oscillating:
            return c.get("oscillate")
        key = self._speed
        dirs = ([self._direction] if self._direction else []) + ["default", "forward", "reverse"]
        for d in dirs:
            bucket = c.get(d)
            if isinstance(bucket, dict) and key in bucket:
                return bucket[key]
        v = c.get(key)
        if isinstance(v, (str, list)):
            return v
        return None

    def _send(self):
        send_ir(self.hass, self._entry.data["blaster"], self._payload())

    async def async_set_percentage(self, percentage: int) -> None:
        if percentage == 0:
            self._speed = "off"
        elif self._speeds:
            self._speed = percentage_to_ordered_list_item(self._speeds, percentage)
        self._send()
        self.async_write_ha_state()

    async def async_turn_on(self, percentage=None, preset_mode=None, **kwargs):
        if percentage is None:
            if self._speed == "off":
                percentage = (
                    ordered_list_item_to_percentage(self._speeds, self._speeds[0])
                    if self._speeds
                    else 100
                )
            else:
                percentage = self.percentage or 100
        await self.async_set_percentage(percentage)

    async def async_turn_off(self):
        await self.async_set_percentage(0)

    async def async_set_direction(self, direction: str) -> None:
        self._direction = direction
        if self._speed != "off":
            self._send()
        self.async_write_ha_state()

    async def async_oscillate(self, oscillating: bool) -> None:
        if self._oscillating is None:
            return
        self._oscillating = oscillating
        if self._speed != "off":
            self._send()
        self.async_write_ha_state()
