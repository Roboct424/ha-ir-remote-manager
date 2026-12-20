"""IR Remote Manager — виртуальные ИК-устройства для Zigbee IR-бластеров (ZG-IR01/Tuya).

Каталог кодов лежит в /config/ir_codes/<type>/<id>.json (формат Centek:
команды — строки '{"ir_code_to_send": "<base64>"}').
"""
from __future__ import annotations

import json
import logging
import os
import uuid

import probatio

from homeassistant.components import websocket_api
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import discovery
from homeassistant.helpers.storage import Store

_LOGGER = logging.getLogger(__name__)

DOMAIN = "ir_remote_manager"
STORAGE_VERSION = 1
STORAGE_KEY = "ir_remote_manager"
CODES_SUBDIR = "ir_codes"
CODE_TYPES = ("climate", "media_player", "fan", "light")


def codes_dir(hass: HomeAssistant) -> str:
    return hass.config.path(CODES_SUBDIR)


def load_code(hass: HomeAssistant, ctype: str, code_id: str):
    path = os.path.join(codes_dir(hass), ctype, f"{code_id}.json")
    if not os.path.isfile(path):
        return None
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception as err:  # noqa: BLE001
        _LOGGER.warning("Не удалось загрузить код %s/%s: %s", ctype, code_id, err)
        return None


def load_catalog(hass: HomeAssistant) -> dict:
    cat = {t: [] for t in CODE_TYPES}
    base = codes_dir(hass)
    for ctype in CODE_TYPES:
        d = os.path.join(base, ctype)
        if not os.path.isdir(d):
            continue
        for fn in sorted(os.listdir(d)):
            if not fn.endswith(".json"):
                continue
            try:
                with open(os.path.join(d, fn), encoding="utf-8") as fh:
                    data = json.load(fh)
            except Exception:  # noqa: BLE001
                continue
            cat[ctype].append(
                {
                    "id": fn[:-5],
                    "manufacturer": data.get("manufacturer", ""),
                    "models": data.get("supportedModels", []),
                    "modes": data.get("operationModes", []),
                    "fanModes": data.get("fanModes", []),
                }
            )
    return cat


async def _save(hass: HomeAssistant) -> None:
    d = hass.data[DOMAIN]
    await d["store"].async_save({"devices": d["devices"]})


@websocket_api.websocket_command({probatio.Required("type"): "ir_remote_manager/list"})
@websocket_api.async_response
async def ws_list(hass, connection, msg):
    d = hass.data[DOMAIN]
    blasters = []
    for st in hass.states.async_all("text"):
        eid = st.entity_id
        if eid.endswith("_ir_code_to_send"):
            ieee = eid.split(".")[1][: -len("_ir_code_to_send")]
            blasters.append({"ieee": ieee, "entity_id": eid})
    connection.send_result(
        msg["id"],
        {"blasters": blasters, "devices": d["devices"], "catalog": d["catalog"]},
    )


@websocket_api.websocket_command(
    {
        probatio.Required("type"): "ir_remote_manager/create",
        probatio.Required("blaster"): str,
        probatio.Required("code_type"): str,
        probatio.Required("code_id"): str,
        probatio.Required("name"): str,
    }
)
@websocket_api.async_response
async def ws_create(hass, connection, msg):
    d = hass.data[DOMAIN]
    ctype = msg["code_type"]
    code = await hass.async_add_executor_job(load_code, hass, ctype, msg["code_id"])
    if code is None:
        connection.send_error(msg["id"], "not_found", "Код не найден")
        return
    dev = {
        "id": f"{ctype}_{msg['code_id']}_{uuid.uuid4().hex[:6]}",
        "type": "climate" if ctype == "climate" else ctype,
        "name": msg["name"].strip() or f"{code.get('manufacturer','')} {msg['code_id']}",
        "blaster": msg["blaster"],
        "code_type": ctype,
        "code_id": msg["code_id"],
        "state": {},
    }
    d["devices"].append(dev)
    await _save(hass)
    if ctype == "climate" and d.get("add_climate"):
        from .climate import IRClimate

        d["add_climate"]([IRClimate(hass, dev, code)])
    connection.send_result(msg["id"], dev)


@websocket_api.websocket_command(
    {
        probatio.Required("type"): "ir_remote_manager/delete",
        probatio.Required("device_id"): str,
    }
)
@websocket_api.async_response
async def ws_delete(hass, connection, msg):
    d = hass.data[DOMAIN]
    dev = next((x for x in d["devices"] if x["id"] == msg["device_id"]), None)
    if dev is None:
        connection.send_error(msg["id"], "not_found", "Устройство не найдено")
        return
    d["devices"].remove(dev)
    await _save(hass)
    # удалить сущность из реестра, если она есть
    try:
        from homeassistant.helpers import entity_registry as er

        ent_reg = er.async_get(hass)
        ent = ent_reg.async_get_entity_id("climate", DOMAIN, f"ir_remote_manager_{dev['id']}")
        if ent:
            ent_reg.async_remove(ent)
    except Exception:  # noqa: BLE001
        pass
    connection.send_result(msg["id"], {"ok": True})


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    store = Store(hass, STORAGE_VERSION, STORAGE_KEY)
    saved = await store.async_load() or {}
    hass.data[DOMAIN] = {
        "store": store,
        "devices": saved.get("devices", []),
        "catalog": await hass.async_add_executor_job(load_catalog, hass),
    }
    websocket_api.async_register_command(hass, ws_list)
    websocket_api.async_register_command(hass, ws_create)
    websocket_api.async_register_command(hass, ws_delete)

    # платформа climate загружается всегда: она регистрирует callbacks для
    # динамически создаваемых из панели устройств
    hass.async_create_task(
        discovery.async_load_platform(hass, Platform.CLIMATE, DOMAIN, {}, config)
    )
    return True
