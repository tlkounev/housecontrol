# housecontrol

Vlastní řízení klimatizací Midea a domácích čidel.

| Složka | Obsah |
|---|---|
| `firmware/` | Firmware pro SMLIGHT SLWF-01pro v2.1 (ESP8266) – web, REST, MQTT, Follow Me |
| `backend/` | Backend v Dockeru (připravuje se) |
| `android/` | Android aplikace (připravuje se) |

## Firmware

Sestavuje se automaticky přes GitHub Actions:

- každý push do `main` – sestavení `dev-<commit>` (Actions → artefakty),
- tag `fw-vX.Y.Z` – vydání v **Releases** se souborem `slwf01pro-X.Y.Z.bin`.

Podrobnosti v [firmware/README.md](firmware/README.md).
