"""Общие хелперы IR Remote Manager."""
from __future__ import annotations

import logging

from homeassistant.components import mqtt
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

_LOGGER = logging.getLogger(__name__)


def send_ir(hass, blaster: str, payload):
    """Опубликовать ИК-код (строку или список строк) в zigbee2mqtt/<ieee>/set."""
    if not payload:
        _LOGGER.warning("IR: пустая команда для бластера %s", blaster)
        return
    topic = f"zigbee2mqtt/{blaster}/set"
    for item in payload if isinstance(payload, list) else [payload]:
        if item:
            hass.async_create_task(mqtt.async_publish(hass, topic, item))


def blaster_sensors(hass, ieee: str) -> tuple[str | None, str | None]:
    """Найти (температура, влажность) на устройстве ИК-бластера в Z2M."""
    if not ieee:
        return None, None
    temp = hum = None
    try:
        ent_reg = er.async_get(hass)
        ent = ent_reg.async_get(f"text.{ieee}_ir_code_to_send")
        if ent is not None and ent.device_id:
            for item in er.async_entries_for_device(
                ent_reg, ent.device_id, include_disabled_entities=False
            ):
                if item.domain != "sensor":
                    continue
                if item.original_device_class == "temperature" and temp is None:
                    temp = item.entity_id
                elif item.original_device_class == "humidity" and hum is None:
                    hum = item.entity_id
    except Exception as err:  # noqa: BLE001
        _LOGGER.warning("IR: не удалось найти датчики бластера %s: %s", ieee, err)
    if temp is None and hass.states.get(f"sensor.{ieee}_temperature") is not None:
        temp = f"sensor.{ieee}_temperature"
    if hum is None and hass.states.get(f"sensor.{ieee}_humidity") is not None:
        hum = f"sensor.{ieee}_humidity"
    return temp, hum


def assign_area(hass, entity_id: str | None, area_id: str | None) -> None:
    """Назначить комнату (area) сущности и всему её устройству."""
    if not area_id or not entity_id:
        return
    try:
        ent_reg = er.async_get(hass)
        ent = ent_reg.async_get(entity_id)
        if ent is None:
            return
        ent_reg.async_update_entity(entity_id, area_id=area_id)
        if ent.device_id:
            dr.async_get(hass).async_update_device(ent.device_id, area_id=area_id)
    except Exception as err:  # noqa: BLE001
        _LOGGER.warning("IR: не удалось назначить комнату %s: %s", area_id, err)
