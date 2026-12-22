# Firmware pro SLWF-01pro v2.1 (Midea klimatizace)

Vlastní firmware pro dongle SMLIGHT SLWF-01pro v2.1 (ESP8266, ESP-12E). Nahrazuje tovární ESPHome. Ovládá jednotku Midea přes UART a nepotřebuje žádný server ani Home Assistant.

- Webové rozhraní v češtině: ovládání, nastavení, aktualizace firmwaru a log.
- REST API pro vlastní backend.
- MQTT je volitelné. Zapne se, jakmile vyplníš adresu brokeru.
- Nastavitelné jméno zařízení (s diakritikou) a hostname. Hostname se použije pro DHCP, mDNS, AP, MQTT client ID a topic.
- OTA aktualizace přes web. Záložní AP s captive portálem.
- Follow Me: jednotka může regulovat podle teploty z externího čidla, kterou jí firmware posílá přes IR pad.
- Vlhkost se zobrazuje jen tehdy, když ji jednotka podle autoconf hlásí. Spotřeba se nezobrazuje vůbec.

## Sestavení

Potřebuješ [PlatformIO](https://platformio.org/install/cli). Stačí CLI nebo rozšíření do VS Code.

```bash
cd slwf-midea-fw
pio run
```

Výsledek najdeš v `.pio/build/slwf01pro/firmware.bin`. Hotové soubory jsou také v GitHub Releases (nové vydání vznikne změnou verze v `firmware/VERSION`).

Knihovny se stáhnou automaticky:

- MideaUART: fork remcom, připnutý na konkrétní commit.
- PubSubClient 2.8.
- ArduinoJson 7.

Platforma je `espressif8266` (Arduino core 3.1.x). Překládá se s C++20, který MideaUART vyžaduje.

## První nahrání (z továrního ESPHome)

1. Otevři webové rozhraní modulu (například `http://10.0.0.202`).
2. Dole v sekci **OTA Update** vyber `firmware.bin` a nahraj ho. Modul se restartuje.
3. Firmware se pokusí převzít Wi-Fi uloženou v SDK. ESPHome ji tam ale obvykle neukládá, takže počítej s druhou variantou:
   - Objeví se AP **`klima-xxxxxx`**. Poslední 3 bajty jsou z MAC adresy. Heslo je `slwf01pro`.
   - Po připojení se otevře captive portál. Když se neotevře, jdi ručně na `http://192.168.4.1`.
   - V záložce **Nastavení** vyplň Wi-Fi a zvol hostname, například `klima-obyvak` nebo `klima-loznice`. Zobrazované jméno může být „Obývák“. Ulož, modul se restartuje.
4. Modul je pak dostupný na `http://klima-obyvak.local`. Dostupný zůstává i na IP adrese z DHCP, takže rezervace 10.0.0.202/203 na routeru dál platí, protože MAC se nemění.

Další aktualizace řešíš v záložce **Firmware**:

- **Aktualizace z GitHubu:** „Zkontrolovat“ načte `firmware/manifest.json` z repozitáře (HTTPS s ověřením certifikátu). Je-li tam novější verze, „Nainstalovat“ ji stáhne z GitHub Releases, ověří MD5 z manifestu a teprve pak ji aktivuje a restartuje modul. Bez MQTT volitelně jednou denně kontroluje sám, ale jen oznámí (v rozhraní a v MQTT stavu `update`), neinstaluje. S MQTT o kontrole rozhoduje backend a modul se kvůli ní sám nerestartuje.
- **Ruční nahrání** souboru `.bin` (`POST /update`).

**Podepsané aktualizace.** Je-li v repozitáři `firmware/signing/public.pem`, firmware ho obsahuje a přijme jen soubor podepsaný odpovídajícím soukromým klíčem (RSA-2048, SHA-256, formát `signing.py` z Arduino core: data + podpis + délka podpisu). Platí pro nahrání z webu i pro aktualizaci z GitHubu. CI podepisuje secretem `FW_SIGNING_KEY` a před vydáním podpis ověří veřejným klíčem. Podepsaný soubor jde nahrát i do starších verzí a přes USB.

Zdroj aktualizací (adresa manifestu) jde v Nastavení změnit, např. na vlastní fork.

**Záložní AP.** Připojování k Wi-Fi běží pořád dál, AP se k němu jen přidá:

- bez uložené Wi-Fi (první nastavení, Wi-Fi z ESPHome nefunguje 30 s): AP s výchozím heslem `slwf01pro`,
- uložená Wi-Fi je nedostupná 15 minut (změněné heslo, jiný router): AP s **heslem zařízení**. To je náhodné, vznikne při prvním startu a ukazuje ho nastavení modulu i backend (Nastavení → Moduly → nastavení modulu),
- podržení tlačítka 3 s: AP s výchozím heslem.

Jakmile Wi-Fi funguje a k AP není nikdo připojený, AP se po 30 s sám vypne.

**Přístup k webu.** Modul odpovídá jen na adresu IP, `hostname`, `hostname.local` (a `.lan`, `.home`, `.localdomain`, `.home.arpa`, `.internal`) – ochrana před DNS rebindingem. Zápisy (POST) s hlavičkou `Origin` jiné stránky odmítne, takže je nemůže poslat cizí web otevřený v prohlížeči.

Zdroj aktualizací (adresa manifestu) jde v Nastavení změnit, např. na vlastní fork.

## Tlačítko na modulu

- Podržení 3–9 s a puštění: záložní AP s výchozím heslem `slwf01pro` a do restartu modul přijme i **nepodepsaný** firmware (záchrana bez USB, když by se podpis rozbil).
- Podržení 10 s: tovární nastavení. Smaže se Wi-Fi, jméno i MQTT a modul se spustí jako AP.

## Záchrana přes USB-C

Když nové nahrání selže a modul nenaběhne:

1. Vytáhni modul z klimatizace.
2. Drž tlačítko a připoj USB-C.
3. Nahraj firmware přes `esptool.py` nebo webový flasher SMLIGHT:

```bash
esptool.py --port /dev/ttyUSB0 --baud 460800 write_flash 0x0 .pio/build/slwf01pro/firmware.bin
```

Případně `pio run -t upload`. Sériový log je na stejném portu, 115200 Bd.

## REST API

Pokud je nastavené heslo webu, všechna volání kromě `/api/hello` vyžadují HTTP Basic auth s uživatelem `admin`.

| Metoda | Cesta | Popis |
|---|---|---|
| GET | `/api/hello` | Bez přihlášení: `device`, `fw`, `hostname`, `auth` (je nastavené heslo). Backend podle něj pozná modul dřív, než pošle heslo. |
| GET | `/api/status` | Kompletní stav (viz níže) |
| POST | `/api/control` | Příkaz, JSON (viz níže) |
| POST | `/api/followme` | `{"temp": 21.4}`: teplota pro Follow Me |
| GET/POST | `/api/settings` | Nastavení. Hesla Wi-Fi, MQTT a webu se nevracejí, jen příznak `*_set`; vrací heslo záložního AP (`ap_pass`) a `signed_updates`. |
| GET | `/api/wifi/scan` | Sken Wi-Fi. Vrací 202, dokud sken běží. |
| GET | `/api/logs?since=N` | Log od pořadového čísla N |
| POST | `/api/reboot` | Restart |
| POST | `/api/factory-reset` | Tovární nastavení |
| POST | `/api/update/check` | Kontrola GitHubu (restart do aktualizačního režimu, ~20 s) |
| POST | `/api/update/install` | Instalace verze nalezené kontrolou; od 0.1.10 volitelně JSON `{"version","url","md5","size"}` z manifestu, který zná backend – modul pak GitHub nekontroluje |
| GET | `/api/update/log` | Log posledního aktualizačního režimu (text) |
| POST | `/update` | OTA, multipart s polem `firmware` (s klíčem jen podepsaný soubor) |

### Příkaz (`/api/control`, MQTT `…/set`)

Pošli libovolnou kombinaci polí:

```json
{"power": true, "mode": "heat", "target": 22.5, "fan": "auto", "swing": "vertical", "preset": "none"}
```

- `power`: `true`/`false`, případně `"on"`/`"off"`. Zapnutí bez `mode` obnoví poslední režim.
- `mode`: `off`, `auto`, `cool`, `dry`, `heat`, `fan_only`.
- `target`: zaokrouhlí se na 0,5 °C a ořízne na rozsah, který hlásí jednotka. Bez autoconf je rozsah 17–30 °C.
- `fan`: `auto`, `silent`, `low`, `medium`, `high`, `turbo`.
- `swing`: `off`, `vertical`, `horizontal`, `both`.
- `preset`: `none`, `sleep`, `eco`, `turbo`, `freeze_protection`.
- `display`: `false` = displej trvale zhasnutý (volba se uloží; když ho jednotka po zapnutí rozsvítí, modul ho znovu zhasne), `true` = svítí. `display_toggle`: `true` volbu obrátí. Ve stavu je volba jako `display_off` a skutečný stav displeje jako `display`.

Když jednotka ještě zpracovává předchozí příkaz, nový se nezahodí. Počká ve frontě a sloučí se s dalšími.

### Stav (`/api/status`, MQTT `…/state`)

```json
{"name":"Obývák","hostname":"klima-obyvak","fw":"0.1.0","link":true,
 "power":true,"mode":"heat","target":22.5,"indoor":21.0,"outdoor":4.0,
 "fan":"auto","swing":"off","preset":"none","beeper":false,
 "followme":{"enabled":true,"active":true,"temp":21.4,"age":35},
 "wifi":{"connected":true,"ssid":"…","rssi":-58,"ip":"10.0.0.202","ap":false},
 "mqtt":"connected","uptime":12345,
 "caps":{"ok":true,"modes":["auto","cool","heat","dry","fan_only"],"swing":["off","vertical"],
         "presets":["none","sleep","eco","turbo"],"fan":true,"min":17,"max":30}}
```

`link` říká, jestli jednotka v posledních 15 s odpověděla po UART. `humidity` se objeví jen u jednotek, které vlhkost hlásí. Do MQTT se posílá bez `caps`.

## MQTT

Základní topic je hostname. V nastavení ho můžeš změnit.

| Topic | Směr | Obsah |
|---|---|---|
| `<base>/state` | modul → | JSON stavu. Retained, posílá se při změně a jinak každých 60 s. |
| `<base>/availability` | modul → | `online` / `offline`. Retained, `offline` je LWT. |
| `<base>/set` | → modul | JSON příkazu, stejný jako u REST |
| `<base>/followme` | → modul | Teplota jako prosté číslo, například `21.4` |

Bez dostupného brokeru firmware funguje normálně dál. Spojení zkouší znovu, interval se prodlužuje od 10 s až na 2 min.

## Follow Me

Při Follow Me jednotka reguluje podle teploty, kterou jí posíláš, a ne podle čidla ve výparníku.

1. Propoj pad **FOLLOW ME** na SLWF-01pro v2.1 s IR přijímačem jednotky podle návodu SMLIGHT.
2. V nastavení zapni **Posílat teplotu do jednotky přes IR pad**.
3. Backend posílá teplotu přes `POST /api/followme` nebo MQTT `<base>/followme`, ideálně při každé změně z čidla.

Jak firmware s teplotou zachází:

- Teplota se posílá jako celé číslo od 0 do 37 °C. Jednotka jiné hodnoty neumí.
- Změněná hodnota se odešle hned, nejčastěji jednou za 5 s.
- Teplota se opakuje každé 2 minuty, jinak se jednotka vrátí na vlastní čidlo.
- Když backend nepošle novou hodnotu déle, než je nastavený timeout (výchozí 600 s), opakování se zastaví a jednotka se vrátí na vlastní čidlo.

Volbu **Invertovaný výstup** zapni, jen pokud jednotka na výchozí nastavení nereaguje.

## Struktura

```
platformio.ini
src/main.cpp         – Wi-Fi/AP, web, REST, MQTT, řízení jednotky, Follow Me
src/settings.*       – nastavení v LittleFS (/config.json)
src/logbuf.*         – kruhový log pro web + Serial
src/followme_ir.*    – IR rámec Midea Follow Me (bit-bang, bez nosné)
src/web_ui.h         – webové rozhraní
```
