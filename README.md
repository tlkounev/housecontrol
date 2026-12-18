# housecontrol

Vlastní řízení klimatizací Midea a domácích čidel.

| Složka | Obsah |
|---|---|
| `firmware/` | Firmware pro SMLIGHT SLWF-01pro v2.1 (ESP8266) – web, REST, MQTT, Follow Me |
| `backend/` | Backend v Dockeru (připravuje se) |
| `android/` | Android aplikace (připravuje se) |

## Firmware

**[⬇ Stáhnout firmware 0.1.0 (slwf01pro-0.1.0.bin)](https://github.com/tlkounev/housecontrol/releases/download/fw-v0.1.0/slwf01pro-0.1.0.bin)** · [všechny verze](https://github.com/tlkounev/housecontrol/releases)

Nahrává se přes webové rozhraní modulu (tovární ESPHome: *OTA Update*, náš firmware: záložka *Firmware*).

Sestavuje se automaticky přes GitHub Actions:

- každý push do `main` – testovací sestavení `dev-<commit>` (Actions → artefakty),
- změna verze v `firmware/VERSION` – vydání v **Releases** (tag `fw-v0.1.x`, soubor `slwf01pro-0.1.x.bin`).

Verze se číslují `0.1.x`.

Podrobnosti v [firmware/README.md](firmware/README.md).
