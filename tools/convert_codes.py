#!/usr/bin/env python3
"""Конвертер базы кодов SmartIR -> формат Centek (Tuya/Z2M ИК-бластер).

Вход:  каталог codes/ из репозитория SmartIR (climate, media_player, fan, light)
Выход: каталог с теми же файлами, где:
  - commandsEncoding = "Raw"
  - каждая команда (base64-строка Broadlink) завёрнута в строку
    '{"ir_code_to_send": "<base64>"}'  (формат, который принимает ZG-IR01 через
    zigbee2mqtt/<ieee>/set)

Файлы с исходным commandsEncoding != "Base64" пропускаются (они в другом формате).
"""
import glob
import json
import os
import sys

SRC = sys.argv[1] if len(sys.argv) > 1 else "/mnt/sdcard/smartir-repo/codes"
DST = sys.argv[2] if len(sys.argv) > 2 else "/opt/appdata/homeassistant/ir_codes"
TYPES = ("climate", "media_player", "fan", "light")


def wrap(value):
    """Обернуть все base64-строки (листья) в ir_code_to_send."""
    if isinstance(value, str):
        return json.dumps({"ir_code_to_send": value})
    if isinstance(value, dict):
        return {k: wrap(v) for k, v in value.items()}
    if isinstance(value, list):
        return [wrap(v) for v in value]
    return value


def main() -> None:
    for ctype in TYPES:
        srcdir = os.path.join(SRC, ctype)
        if not os.path.isdir(srcdir):
            continue
        dstdir = os.path.join(DST, ctype)
        os.makedirs(dstdir, exist_ok=True)
        ok = skip = 0
        for path in glob.glob(os.path.join(srcdir, "*.json")):
            try:
                data = json.load(open(path, encoding="utf-8"))
            except Exception:
                skip += 1
                continue
            if data.get("commandsEncoding") != "Base64":
                skip += 1
                continue
            data["commandsEncoding"] = "Raw"
            data["commands"] = wrap(data.get("commands", {}))
            out = os.path.join(dstdir, os.path.basename(path))
            with open(out, "w", encoding="utf-8") as fh:
                json.dump(data, fh, ensure_ascii=False)
            ok += 1
        print(f"{ctype}: converted={ok} skipped={skip}")

    # Centek — ребрендинг AUX FREEDOM AUX-09FH (код SmartIR 1961): отдельная запись в каталоге
    aux = os.path.join(DST, "climate", "1961.json")
    if os.path.isfile(aux):
        centek = json.load(open(aux, encoding="utf-8"))
        centek["manufacturer"] = "Centek"
        centek["supportedModels"] = ["AUX FREEDOM AUX-09FH"]
        with open(os.path.join(DST, "climate", "1961_centek.json"), "w", encoding="utf-8") as fh:
            json.dump(centek, fh, ensure_ascii=False)
        print("centek: climate/1961_centek.json")

    # лёгкий индекс каталога (id/производитель/модели) для мастера добавления
    cat = {t: [] for t in TYPES}
    for ctype in TYPES:
        d = os.path.join(DST, ctype)
        if not os.path.isdir(d):
            continue
        for fn in sorted(os.listdir(d)):
            if not fn.endswith(".json") or fn == "index.json":
                continue
            try:
                data = json.load(open(os.path.join(d, fn), encoding="utf-8"))
            except Exception:
                continue
            cat[ctype].append(
                {
                    "id": fn[:-5],
                    "manufacturer": data.get("manufacturer", ""),
                    "models": data.get("supportedModels", []),
                }
            )
    with open(os.path.join(DST, "index.json"), "w", encoding="utf-8") as fh:
        json.dump(cat, fh, ensure_ascii=False)
    print("index: index.json", {t: len(v) for t, v in cat.items()})


if __name__ == "__main__":
    main()
