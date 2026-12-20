"""IR Remote Manager — виртуальные ИК-устройства поверх Zigbee IR-бластеров (ZG-IR01).

Каталог кодов: /config/ir_codes/<type>/<id>.json (формат Centek:
команды — строки '{"ir_code_to_send": "<base64>"}').
Устройства создаются через config flow (Настройки → Устройства и службы → Добавить интеграцию).
"""
from __future__ import annotations

import json
import logging
import os

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo

_LOGGER = logging.getLogger(__name__)

DOMAIN = "ir_remote_manager"
SENSOR_OFF = "__off__"  # значение option: датчик отключён
CODES_SUBDIR = "ir_codes"
CODE_TYPES = ("climate", "fan", "light", "media_player")
PLATFORMS = [
    Platform.CLIMATE,
    Platform.FAN,
    Platform.LIGHT,
    Platform.MEDIA_PLAYER,
    Platform.BUTTON,
]

_TYPE_TITLES = {
    "climate": "Кондиционер (термопульт)",
    "fan": "Вентилятор",
    "light": "Свет",
    "media_player": "ТВ / ресивер",
}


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
    """Лёгкий индекс каталога (id/производитель/модели), без чтения 70+ МБ команд.

    Читает ir_codes/index.json; если его нет — сканирует папки и сохраняет индекс.
    """
    base = codes_dir(hass)
    index_path = os.path.join(base, "index.json")
    if os.path.isfile(index_path):
        try:
            with open(index_path, encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, dict) and all(t in data for t in CODE_TYPES):
                return {t: list(data.get(t) or []) for t in CODE_TYPES}
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("IR: не удалось прочитать index.json: %s", err)

    cat: dict[str, list] = {t: [] for t in CODE_TYPES}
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
                }
            )
    try:
        with open(index_path, "w", encoding="utf-8") as fh:
            json.dump(cat, fh, ensure_ascii=False)
    except Exception as err:  # noqa: BLE001
        _LOGGER.warning("IR: не удалось сохранить index.json: %s", err)
    return cat


def find_blasters(hass: HomeAssistant) -> dict[str, str]:
    """{ieee: 'Имя — Комната'} для всех ZG-IR01 (text.*_ir_code_to_send)."""
    ent_reg = er.async_get(hass)
    dev_reg = dr.async_get(hass)
    area_reg = ar.async_get(hass)
    out: dict[str, str] = {}
    for st in hass.states.async_all("text"):
        eid = st.entity_id
        if not eid.endswith("_ir_code_to_send"):
            continue
        ieee = eid.split(".")[1][: -len("_ir_code_to_send")]
        label = ieee
        ent = ent_reg.async_get(eid)
        if ent is not None and ent.device_id:
            dev = dev_reg.async_get(ent.device_id)
            if dev is not None:
                name = dev.name_by_user or dev.name or ieee
                area_name = ""
                if dev.area_id:
                    area = area_reg.async_get_area(dev.area_id)
                    if area is not None:
                        area_name = area.name
                label = f"{name} — {area_name} ({ieee})" if area_name else f"{name} ({ieee})"
        out[ieee] = label
    return out


def blaster_area_id(hass: HomeAssistant, ieee: str) -> str | None:
    """area_id бластера (из его устройства в Z2M) или None."""
    ent_reg = er.async_get(hass)
    dev_reg = dr.async_get(hass)
    ent = ent_reg.async_get(f"text.{ieee}_ir_code_to_send")
    if ent is not None and ent.device_id:
        dev = dev_reg.async_get(ent.device_id)
        if dev is not None:
            return dev.area_id
    return None


def device_info(entry, code=None) -> DeviceInfo:
    """Общее устройство для основной сущности и её ИК-кнопок."""
    data = entry.data
    ctype = data.get("code_type", "climate")
    mfr = (code or {}).get("manufacturer") or "IR Remote Manager"
    models = (code or {}).get("supportedModels") or []
    model = models[0] if models else f"ИК-устройство ({_TYPE_TITLES.get(ctype, ctype)})"
    return DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        name=data.get("name") or entry.title,
        manufacturer=mfr,
        model=model,
    )


def entry_area_id(hass: HomeAssistant, entry) -> str | None:
    """Комната устройства = текущая комната бластера (запасной вариант — из записи)."""
    blaster = entry.data.get("blaster")
    if blaster:
        area_id = blaster_area_id(hass, blaster)
        if area_id:
            return area_id
    return entry.data.get("area_id")


def list_areas(hass: HomeAssistant) -> dict[str, str]:
    """{area_id: name} + пустой пункт 'без комнаты'."""
    area_reg = ar.async_get(hass)
    out: dict[str, str] = {"": "— без комнаты —"}
    try:
        for area in area_reg.async_list_areas():
            out[area.id] = area.name
    except Exception:  # noqa: BLE001
        for area_id, area in area_reg.areas.items():
            out[area_id] = area.name
    return out


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
