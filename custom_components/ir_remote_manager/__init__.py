"""IR Remote Manager — виртуальные ИК-устройства поверх Zigbee IR-бластеров (ZG-IR01).

Каталог кодов: /config/ir_codes/<type>/<id>.json (формат Z2M/Tuya:
команды — строки '{"ir_code_to_send": "<base64>"}').
При первом запуске на чистой системе каталог автоматически распаковывается
из встроенного архива ir_codes_bundle.tar.gz.
Устройства создаются через config flow (Настройки → Устройства и службы → Добавить интеграцию).
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import tarfile
import tempfile

import aiohttp

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.device_registry import DeviceInfo

_LOGGER = logging.getLogger(__name__)

DOMAIN = "ir_remote_manager"
SENSOR_OFF = "__off__"  # значение option: датчик отключён
CODES_SUBDIR = "ir_codes"
BUNDLE_NAME = "ir_codes_bundle.tar.gz"  # встроенный архив каталога кодов
SERVICE_UPDATE_CATALOG = "update_catalog"
CATALOG_UPDATE_URL = (
    "https://github.com/Roboct424/ha-ir-remote-manager/releases/latest/download/"
    + BUNDLE_NAME
)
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


def ensure_codes(hass: HomeAssistant) -> bool:
    """Распаковать встроенный каталог кодов в /config/ir_codes, если его ещё нет.

    Не трогает уже существующий каталог пользователя (свои/обновлённые коды).
    """
    base = codes_dir(hass)
    if os.path.isfile(os.path.join(base, "index.json")):
        return True
    # если коды уже есть (без индекса) — не перезаписываем, индекс соберёт load_catalog
    for ctype in CODE_TYPES:
        d = os.path.join(base, ctype)
        if os.path.isdir(d) and any(fn.endswith(".json") for fn in os.listdir(d)):
            return True
    bundle = os.path.join(os.path.dirname(__file__), BUNDLE_NAME)
    if not os.path.isfile(bundle):
        _LOGGER.warning(
            "IR: каталог %s отсутствует, а встроенный архив %s не найден",
            base,
            BUNDLE_NAME,
        )
        return False
    try:
        with tarfile.open(bundle, "r:gz") as archive:
            archive.extractall(hass.config.config_dir, filter="data")
        _LOGGER.info("IR: каталог кодов распакован из %s в %s", BUNDLE_NAME, base)
        return True
    except Exception as err:  # noqa: BLE001
        _LOGGER.error("IR: не удалось распаковать %s: %s", BUNDLE_NAME, err)
        return False


def load_code(hass: HomeAssistant, ctype: str, code_id: str):
    path = os.path.join(codes_dir(hass), ctype, f"{code_id}.json")
    if not os.path.isfile(path):
        ensure_codes(hass)
    if not os.path.isfile(path):
        return None
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception as err:  # noqa: BLE001
        _LOGGER.warning("Не удалось загрузить код %s/%s: %s", ctype, code_id, err)
        return None


def _build_index(base: str) -> dict:
    """Просканировать ir_codes и записать index.json; вернуть каталог."""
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
        with open(os.path.join(base, "index.json"), "w", encoding="utf-8") as fh:
            json.dump(cat, fh, ensure_ascii=False)
    except Exception as err:  # noqa: BLE001
        _LOGGER.warning("IR: не удалось сохранить index.json: %s", err)
    return cat


def load_catalog(hass: HomeAssistant) -> dict:
    """Лёгкий индекс каталога (id/производитель/модели), без чтения 70+ МБ команд.

    Читает ir_codes/index.json; если его нет — сканирует папки и сохраняет индекс.
    При отсутствии каталога распаковывает встроенный архив кодов.
    """
    ensure_codes(hass)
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
    return _build_index(base)


def _apply_catalog_archive(hass: HomeAssistant, data: bytes) -> dict:
    """Распаковать tar.gz с каталогом в /config/ir_codes (слиянием) и пересобрать индекс.

    В архиве ожидается папка ir_codes/<type>/<id>.json либо сразу <type>/<id>.json.
    Файлы с чужими/небезопасными путями игнорируются.
    """
    base = codes_dir(hass)
    with tempfile.TemporaryDirectory(prefix="irm_catalog_") as tmp:
        arc_path = os.path.join(tmp, "catalog.tar.gz")
        with open(arc_path, "wb") as fh:
            fh.write(data)
        extract_dir = os.path.join(tmp, "unpacked")
        os.makedirs(extract_dir, exist_ok=True)
        count = 0
        with tarfile.open(arc_path, "r:gz") as archive:
            for member in archive.getmembers():
                if not member.isfile():
                    continue
                name = member.name.replace("\\", "/").lstrip("./")
                if name.startswith("/"):
                    continue
                parts = [p for p in name.split("/") if p]
                if not parts or any(p == ".." for p in parts):
                    continue
                if parts[0] == CODES_SUBDIR:
                    parts = parts[1:]
                if len(parts) < 2 or parts[0] not in CODE_TYPES:
                    continue
                if not parts[-1].endswith(".json") or len(parts) != 2:
                    continue
                dest_dir = os.path.join(extract_dir, parts[0])
                os.makedirs(dest_dir, exist_ok=True)
                src = archive.extractfile(member)
                if src is None:
                    continue
                with src, open(os.path.join(dest_dir, parts[1]), "wb") as out:
                    shutil.copyfileobj(src, out)
                count += 1
        if count == 0:
            raise ValueError(
                "в архиве не найдено файлов кодов (<type>/<id>.json или ir_codes/<type>/<id>.json)"
            )
        os.makedirs(base, exist_ok=True)
        for ctype in CODE_TYPES:
            srcd = os.path.join(extract_dir, ctype)
            if not os.path.isdir(srcd):
                continue
            dstd = os.path.join(base, ctype)
            os.makedirs(dstd, exist_ok=True)
            for fn in os.listdir(srcd):
                if fn.endswith(".json"):
                    shutil.copy2(os.path.join(srcd, fn), os.path.join(dstd, fn))
    cat = _build_index(base)
    cache = hass.data.get(DOMAIN)
    if isinstance(cache, dict):
        cache.pop("_catalog", None)  # сбросить кэш каталога в памяти
    return {"files": count, "counts": {t: len(v) for t, v in cat.items()}}


async def async_update_catalog(hass: HomeAssistant, url: str | None = None) -> dict:
    """Скачать tar.gz с каталогом (по умолчанию — последний релиз на GitHub) и применить."""
    url = (url or CATALOG_UPDATE_URL).strip()
    session = async_get_clientsession(hass)
    async with session.get(url, timeout=aiohttp.ClientTimeout(total=180)) as resp:
        resp.raise_for_status()
        data = await resp.read()
        final_url = str(resp.url)
    result = await hass.async_add_executor_job(_apply_catalog_archive, hass, data)
    result["source"] = final_url
    return result


def register_services(hass: HomeAssistant) -> None:
    """Зарегистрировать сервис ir_remote_manager.update_catalog (идемпотентно)."""
    if hass.services.has_service(DOMAIN, SERVICE_UPDATE_CATALOG):
        return

    async def _handle_update_catalog(call: ServiceCall) -> None:
        try:
            result = await async_update_catalog(hass, call.data.get("url"))
        except Exception as err:  # noqa: BLE001
            _LOGGER.error("IR: не удалось обновить каталог кодов: %s", err)
            raise HomeAssistantError(f"Не удалось обновить каталог кодов: {err}") from err
        _LOGGER.info(
            "IR: каталог кодов обновлён из %s: файлов %s, %s",
            result.get("source"),
            result.get("files"),
            result.get("counts"),
        )

    hass.services.async_register(DOMAIN, SERVICE_UPDATE_CATALOG, _handle_update_catalog)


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
    register_services(hass)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
