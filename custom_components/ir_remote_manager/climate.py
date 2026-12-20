"""Виртуальные кондиционеры: climate-сущности поверх ИК-бластеров ZG-IR01."""
from __future__ import annotations

import logging

from homeassistant.components import mqtt
from homeassistant.components.climate import (
    ClimateEntity,
    ClimateEntityFeature,
    HVACMode,
)
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.core import callback
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.util import slugify

from . import DOMAIN, SENSOR_OFF, device_info, entry_area_id, load_code
from .helpers import assign_area, blaster_sensors, send_ir

_LOGGER = logging.getLogger(__name__)

MODE_TO_HA = {
    "cool": HVACMode.COOL,
    "heat": HVACMode.HEAT,
    "dry": HVACMode.DRY,
    "fan": HVACMode.FAN_ONLY,
    "heat_cool": HVACMode.HEAT_COOL,
    "auto": HVACMode.AUTO,
}
HA_TO_MODE = {v: k for k, v in MODE_TO_HA.items()}


async def async_setup_entry(hass, entry, async_add_entities):
    if entry.data.get("code_type", "climate") != "climate":
        return
    code = await hass.async_add_executor_job(
        load_code, hass, "climate", entry.data["code_id"]
    )
    if code is None:
        _LOGGER.error("IR: код %s не найден", entry.data.get("code_id"))
        return
    async_add_entities([IRClimate(hass, entry, code)])


class IRClimate(ClimateEntity, RestoreEntity):
    _attr_should_poll = False
    _attr_temperature_unit = UnitOfTemperature.CELSIUS

    def __init__(self, hass, entry, code):
        self.hass = hass
        self._entry = entry
        self._code = code
        data = entry.data
        self._attr_has_entity_name = True
        self._attr_name = None
        self._attr_device_info = device_info(entry, code)
        self._attr_unique_id = f"ir_remote_manager_{entry.entry_id}"
        self.entity_id = f"climate.{slugify(data.get('name') or entry.title)}"
        modes = [MODE_TO_HA[m] for m in (code.get("operationModes") or []) if m in MODE_TO_HA]
        self._attr_hvac_modes = [HVACMode.OFF] + modes
        fans = list(code.get("fanModes") or [])
        self._attr_fan_modes = fans or None
        feats = ClimateEntityFeature.TARGET_TEMPERATURE
        if fans:
            feats |= ClimateEntityFeature.FAN_MODE
        self._attr_supported_features = feats
        self._attr_min_temp = float(code.get("minTemperature", 16))
        self._attr_max_temp = float(code.get("maxTemperature", 32))
        self._attr_target_temperature_step = float(code.get("precision", 0.5))
        self._attr_hvac_mode = HVACMode.OFF
        self._attr_target_temperature = 24.0
        self._attr_fan_mode = fans[0] if fans else None
        self._blaster = data.get("blaster", "")
        # Датчики из настроек записи («Настроить»):
        #   пусто = авто по бластеру; SENSOR_OFF = отключено; иначе entity_id
        options = dict(entry.options or {})
        raw_temp = options.get("temperature_sensor") or ""
        raw_hum = options.get("humidity_sensor") or ""
        self._temp_off = raw_temp == SENSOR_OFF
        self._hum_off = raw_hum == SENSOR_OFF
        self._temp_sensor = None if (self._temp_off or not raw_temp) else raw_temp
        self._hum_sensor = None if (self._hum_off or not raw_hum) else raw_hum

    def _sensor_value(self, entity_id: str | None):
        if not entity_id:
            return None
        st = self.hass.states.get(entity_id)
        if st is None:
            return None
        try:
            return float(st.state)
        except (TypeError, ValueError):
            return None

    @property
    def current_temperature(self):
        return self._sensor_value(self._temp_sensor)

    @property
    def current_humidity(self):
        return self._sensor_value(self._hum_sensor)

    @callback
    def _on_sensor_change(self, event) -> None:
        self.async_write_ha_state()

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        assign_area(self.hass, self.entity_id, entry_area_id(self.hass, self._entry))
        if self._blaster and (not self._temp_off or not self._hum_off):
            auto_temp, auto_hum = blaster_sensors(self.hass, self._blaster)
            if not self._temp_off and not self._temp_sensor:
                self._temp_sensor = auto_temp
            if not self._hum_off and not self._hum_sensor:
                self._hum_sensor = auto_hum
        tracked = [x for x in (self._temp_sensor, self._hum_sensor) if x]
        if tracked:
            self.async_on_remove(
                async_track_state_change_event(self.hass, tracked, self._on_sensor_change)
            )
        last = await self.async_get_last_state()
        if last is None:
            return
        try:
            if last.state in [m.value for m in self._attr_hvac_modes]:
                self._attr_hvac_mode = HVACMode(last.state)
        except ValueError:
            pass
        t = last.attributes.get("temperature")
        if t is not None:
            try:
                self._attr_target_temperature = float(t)
            except (TypeError, ValueError):
                pass
        fm = last.attributes.get("fan_mode")
        if fm in (self._attr_fan_modes or []):
            self._attr_fan_mode = fm

    # ---- helpers ----
    def _lookup(self, mode_key, fan, temp):
        cmds = self._code.get("commands", {})
        if mode_key == "off":
            v = cmds.get("off")
            return v if isinstance(v, str) else None
        m = cmds.get(mode_key)
        if not isinstance(m, dict):
            return None
        fan_key = fan if fan in m else next(iter(m), None)
        if fan_key is None:
            return None
        temps = m.get(fan_key)
        if isinstance(temps, str):
            return temps
        if not isinstance(temps, dict):
            return None
        best, best_d = None, 1e9
        for k, v in temps.items():
            try:
                kf = float(k)
            except (TypeError, ValueError):
                continue
            dd = abs(kf - float(temp))
            if dd < best_d:
                best, best_d = v, dd
        return best if isinstance(best, str) else None

    def _send_payload(self, payload):
        if not payload:
            _LOGGER.warning(
                "IR: нет команды для %s %s %s",
                self._attr_hvac_mode, self._attr_fan_mode, self._attr_target_temperature,
            )
            return
        topic = f"zigbee2mqtt/{self._entry.data['blaster']}/set"
        self.hass.async_create_task(mqtt.async_publish(self.hass, topic, payload))

    # ---- commands ----
    async def async_set_hvac_mode(self, hvac_mode):
        if hvac_mode == HVACMode.OFF:
            self._send_payload(self._lookup("off", None, None))
        else:
            mode_key = HA_TO_MODE.get(hvac_mode)
            self._send_payload(self._lookup(mode_key, self._attr_fan_mode, self._attr_target_temperature))
        self._attr_hvac_mode = hvac_mode
        self.async_write_ha_state()

    async def async_set_temperature(self, **kwargs):
        if ATTR_TEMPERATURE in kwargs:
            self._attr_target_temperature = float(kwargs[ATTR_TEMPERATURE])
        if self._attr_hvac_mode not in (None, HVACMode.OFF):
            mode_key = HA_TO_MODE.get(self._attr_hvac_mode)
            self._send_payload(self._lookup(mode_key, self._attr_fan_mode, self._attr_target_temperature))
        self.async_write_ha_state()

    async def async_set_fan_mode(self, fan_mode):
        self._attr_fan_mode = fan_mode
        if self._attr_hvac_mode not in (None, HVACMode.OFF):
            mode_key = HA_TO_MODE.get(self._attr_hvac_mode)
            self._send_payload(self._lookup(mode_key, fan_mode, self._attr_target_temperature))
        self.async_write_ha_state()
