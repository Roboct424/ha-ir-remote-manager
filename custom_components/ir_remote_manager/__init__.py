"""IR Remote Manager — виртуальные ИК-устройства (кондиционеры) поверх Zigbee IR-бластеров.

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

_LOGGER = logging.getLogger(__name__)

DOMAIN = "ir_remote_manager"
CODES_SUBDIR = "ir_codes"
PLATFORMS = [Platform.CLIMATE]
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
    cat: dict[str, list] = {t: [] for t in CODE_TYPES}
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
                }
            )
    return cat


def find_blasters(hass: HomeAssistant) -> dict[str, str]:
    """{ieee: ieee} для всех ZG-IR01 (text.*_ir_code_to_send)."""
    out: dict[str, str] = {}
    for st in hass.states.async_all("text"):
        eid = st.entity_id
        if eid.endswith("_ir_code_to_send"):
            ieee = eid.split(".")[1][: -len("_ir_code_to_send")]
            out[ieee] = ieee
    return out


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
