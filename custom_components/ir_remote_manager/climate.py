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

from . import DOMAIN, load_code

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


async def async_setup_platform(hass, config, async_add_entities, discovery_info=None):
    d = hass.data[DOMAIN]
    d["add_climate"] = async_add_entities
    ents = []
    for dev in d["devices"]:
        if dev.get("type") != "climate":
            continue
        code = await hass.async_add_executor_job(
            load_code, hass, dev.get("code_type", "climate"), dev["code_id"]
        )
        if code:
            ents.append(IRClimate(hass, dev, code))
    async_add_entities(ents)


class IRClimate(ClimateEntity):
    _attr_should_poll = False
    _attr_temperature_unit = UnitOfTemperature.CELSIUS

    def __init__(self, hass, dev, code):
        self.hass = hass
        self._dev = dev
        self._code = code
        self._attr_name = dev.get("name")
        self._attr_unique_id = f"ir_remote_manager_{dev['id']}"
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
        st = dev.get("state") or {}
        hv = st.get("hvac_mode", "off")
        try:
            self._attr_hvac_mode = HVACMode(hv)
        except ValueError:
            self._attr_hvac_mode = HVACMode.OFF
        self._attr_target_temperature = float(st.get("target_temperature", 24.0))
        self._attr_fan_mode = st.get("fan_mode") if st.get("fan_mode") in fans else (fans[0] if fans else None)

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
            _LOGGER.warning("IR: нет команды для %s %s %s", self._attr_hvac_mode, self._attr_fan_mode, self._attr_target_temperature)
            return
        topic = f"zigbee2mqtt/{self._dev['blaster']}/set"
        self.hass.async_create_task(mqtt.async_publish(self.hass, topic, payload))

    def _remember(self):
        self._dev["state"] = {
            "hvac_mode": self._attr_hvac_mode.value if self._attr_hvac_mode else "off",
            "target_temperature": self._attr_target_temperature,
            "fan_mode": self._attr_fan_mode,
        }
        from . import _save

        self.hass.async_create_task(_save(self.hass))

    # ---- commands ----
    async def async_set_hvac_mode(self, hvac_mode):
        if hvac_mode == HVACMode.OFF:
            self._send_payload(self._lookup("off", None, None))
        else:
            mode_key = HA_TO_MODE.get(hvac_mode)
            payload = self._lookup(mode_key, self._attr_fan_mode, self._attr_target_temperature)
            self._send_payload(payload)
        self._attr_hvac_mode = hvac_mode
        self._remember()
        self.async_write_ha_state()

    async def async_set_temperature(self, **kwargs):
        if ATTR_TEMPERATURE in kwargs:
            self._attr_target_temperature = float(kwargs[ATTR_TEMPERATURE])
        if self._attr_hvac_mode not in (None, HVACMode.OFF):
            mode_key = HA_TO_MODE.get(self._attr_hvac_mode)
            self._send_payload(self._lookup(mode_key, self._attr_fan_mode, self._attr_target_temperature))
        self._remember()
        self.async_write_ha_state()

    async def async_set_fan_mode(self, fan_mode):
        self._attr_fan_mode = fan_mode
        if self._attr_hvac_mode not in (None, HVACMode.OFF):
            mode_key = HA_TO_MODE.get(self._attr_hvac_mode)
            self._send_payload(self._lookup(mode_key, fan_mode, self._attr_target_temperature))
        self._remember()
        self.async_write_ha_state()
