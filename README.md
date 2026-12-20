# HA IR Remote Manager

Локальный проект: виртуальные ИК-устройства для Home Assistant (Zigbee IR-бластеры ZG-IR01 / Zigbee2MQTT).

## Как работает

- Каталог кодов: `/config/ir_codes/<type>/<id>.json` (формат Centek: команды — строки `{"ir_code_to_send": "<base64>"}`),
  получается конвертером `tools/convert_codes.py` из базы SmartIR (climate/media_player/fan/light).
- Интеграция `custom_components/ir_remote_manager` с config flow:
  Настройки → Устройства и службы → Добавить интеграцию → **IR Remote Manager** →
  выбрать ИК-бластер (ZG-IR01), модель кондиционера из каталога, название →
  создаётся запись и climate-сущность (термостат).
- Команды публикуются в `zigbee2mqtt/<ieee>/set` как `{"ir_code_to_send": ...}`.
- Состояние термостата восстанавливается после перезапуска HA (RestoreEntity).

## Статус

- [x] конвертер кодов
- [x] интеграция: config flow + climate (кондиционер → термостат)
- [ ] ТВ-пульты (media_player-коды в каталоге есть; платформа remote/button — TODO)
- [ ] проверка реальной отправки ИК на Centek
