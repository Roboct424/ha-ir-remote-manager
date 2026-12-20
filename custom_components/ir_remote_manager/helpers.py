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
