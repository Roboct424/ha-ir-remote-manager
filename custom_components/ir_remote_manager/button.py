"""ИК-кнопки: дополнительные команды пульта, не входящие в основную сущность.

Основная сущность (climate/fan/light/media_player) реализует стандартные
возможности HA; всё остальное из кода модели (цифры, навигация, таймеры,
ночной режим, звуковые режимы ресивера и т.п.) — отдельные button-сущности
устройства. Кнопка просто отправляет свой ИК-код в бластер.
"""
from __future__ import annotations

import logging
import re

from homeassistant.components.button import ButtonEntity
from homeassistant.util import slugify

from . import device_info, entry_area_id, load_code
from .helpers import assign_area, send_ir

_LOGGER = logging.getLogger(__name__)

# Команды, которые уже реализованы основной сущностью (кнопками не дублируем).
_COVERED: dict[str, set[str]] = {
    "climate": {"off"},
    "fan": {"off", "oscillate"},
    "light": {"on", "off", "brighten", "dim", "colder", "warmer"},
    "media_player": {
        "on",
        "off",
        "volumeUp",
        "volumeDown",
        "mute",
        "nextChannel",
        "previousChannel",
        "sources",
    },
}

LABELS: dict[str, str] = {
    # --- кондиционеры ---
    "on": "Вкл",
    "led": "Подсветка",
    "auto": "Авто",
    "swing": "Качание",
    "on_once": "Вкл однократно",
    "sleep": "Сон",
    "set_angle": "Задать угол",
    "powerchill": "PowerChill",
    "silent": "Тихий режим",
    "economy": "Экономичный режим",
    "min_heat": "Мин. обогрев",
    "step_vertical_vane": "Шаг вертикальной заслонки",
    "clean": "Очистка",
    # --- свет ---
    "night": "Ночной режим",
    "daylight": "Дневной свет",
    "cycle": "Цикл режимов",
    "timer": "Таймер",
    # --- вентиляторы ---
    "1hour timer": "Таймер 1 ч",
    "4hour timer": "Таймер 4 ч",
    "8hour timer": "Таймер 8 ч",
    "reverse": "Реверс",
    "forward": "Прямой ход",
    # --- ТВ / ресиверы ---
    "0": "Цифра 0",
    "1": "Цифра 1",
    "2": "Цифра 2",
    "3": "Цифра 3",
    "4": "Цифра 4",
    "5": "Цифра 5",
    "6": "Цифра 6",
    "7": "Цифра 7",
    "8": "Цифра 8",
    "9": "Цифра 9",
    "Clr": "Очистить (Clr)",
    "NavUp": "Навигация вверх",
    "NavDown": "Навигация вниз",
    "NavLeft": "Навигация влево",
    "NavRight": "Навигация вправо",
    "Enter": "ОК (Enter)",
    "Return": "Назад (Return)",
    "Setup": "Настройки (Setup)",
    "setup": "Настройки",
    "Audio": "Аудио",
    "AudioModeMovieTV": "Звук: Кино/TV",
    "AudioModeMusic": "Звук: Музыка",
    "AudioModeGame": "Звук: Игра",
    "AudioModeStereo": "Звук: Стерео",
    "Guide": "Телегид",
    "5_1chOutput": "Выход 5.1",
    "2_1chOoutput": "Выход 2.1",
    "3dSoundMode": "Звук 3D",
    "reset": "Сброс",
    "bassUp": "Тембр НЧ +",
    "bassDown": "Тембр НЧ −",
    "BassUp": "Тембр НЧ +",
    "BassDown": "Тембр НЧ −",
    "trebleUp": "Тембр ВЧ +",
    "trebleDown": "Тембр ВЧ −",
    "TrebleUp": "Тембр ВЧ +",
    "TrebleDown": "Тембр ВЧ −",
    "volumeUpFront": "Громкость фронт +",
    "volumeDownFront": "Громкость фронт −",
    "volumeUpCenter": "Громкость центр +",
    "volumeDownCenter": "Громкость центр −",
    "volumeUpRear": "Громкость тыл +",
    "volumeDownRear": "Громкость тыл −",
    "volumeUpSubwoofer": "Громкость сабвуфер +",
    "volumeDownSubwoofer": "Громкость сабвуфер −",
    "sound_modes": "Режим звука",
    "sound_mode_movie": "Звук: Кино",
    "sound_mode_music": "Звук: Музыка",
    "sound_mode_game": "Звук: Игра",
    "sound_mode_pure": "Звук: Pure",
    "quick_select_1": "Быстрый выбор 1",
    "quick_select_2": "Быстрый выбор 2",
    "quick_select_3": "Быстрый выбор 3",
    "quick_select_4": "Быстрый выбор 4",
    "info": "Инфо",
    "option": "Опции",
    "back": "Назад",
    "pad_up": "Вверх",
    "pad_down": "Вниз",
    "pad_left": "Влево",
    "pad_right": "Вправо",
    "pad_enter": "ОК",
    "eco": "Эко",
    "previous": "Предыдущий",
    "next": "Следующий",
    "play_pause": "Play/Pause",
    "Zone_2_on_off": "Зона 2 вкл/выкл",
    "AM-FM": "AM/FM",
}


def label_for(key: str) -> str:
    """Человекочитаемое имя кнопки (RU из словаря, иначе — из ключа)."""
    if key in LABELS:
        return LABELS[key]
    human = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", key).replace("_", " ").strip()
    return human[:1].upper() + human[1:] if human else key


async def async_setup_entry(hass, entry, async_add_entities):
    ctype = entry.data.get("code_type", "climate")
    code = await hass.async_add_executor_job(
        load_code, hass, ctype, entry.data["code_id"]
    )
    if code is None:
        return
    cmds = code.get("commands") or {}
    covered = _COVERED.get(ctype, set())
    entities: list[IRButton] = []
    for key, payload in cmds.items():
        if key in covered:
            continue
        if isinstance(payload, (str, list)):
            entities.append(
                IRButton(hass, entry, code, key, label_for(key), payload)
            )
        elif ctype == "media_player" and isinstance(payload, dict):
            # вложенные режимы (напр. sound_modes: {"5.1": ..., "2.1": ...})
            for subkey, subpayload in payload.items():
                if isinstance(subpayload, (str, list)):
                    entities.append(
                        IRButton(
                            hass,
                            entry,
                            code,
                            f"{key}:{subkey}",
                            f"{label_for(key)} {subkey}",
                            subpayload,
                        )
                    )
    if entities:
        async_add_entities(entities)


class IRButton(ButtonEntity):
    _attr_should_poll = False

    def __init__(self, hass, entry, code, key, label, payload):
        self.hass = hass
        self._entry = entry
        self._payload = payload
        self._attr_name = label
        self._attr_has_entity_name = True
        self._attr_unique_id = f"ir_remote_manager_{entry.entry_id}_btn_{key}"
        self._attr_device_info = device_info(entry, code)
        base = entry.data.get("name") or entry.title
        self.entity_id = f"button.{slugify(f'{base} {label}')}"

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        assign_area(self.hass, self.entity_id, entry_area_id(self.hass, self._entry))

    async def async_press(self):
        send_ir(self.hass, self._entry.data["blaster"], self._payload)
