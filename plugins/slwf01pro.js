/* housecontrol-plugin
{
  "api": 1,
  "id": "slwf01pro",
  "name": "Klimatizace SLWF-01pro",
  "version": "1.0.3",
  "author": "tlkounev",
  "description": "Klimatizace Midea a příbuzné značky s Wi-Fi modulem SMLIGHT SLWF-01pro a firmwarem Housecontrol.",
  "setup": "Modul s firmwarem Housecontrol připoj k domácí Wi-Fi. Pak ho najdeš v Administraci pod Klimatizace tlačítkem Hledat moduly.",
  "kinds": ["ac"],
  "mqtt_topics": ["+/state", "+/+/state", "+/availability", "+/+/availability"],
  "mqtt_publish": ["+/set", "+/+/set", "+/followme", "+/+/followme"],
  "i18n": {
    "ar": {"Klimatizace SLWF-01pro": "مكيف SLWF-01pro", "Klimatizace Midea a příbuzné značky s Wi-Fi modulem SMLIGHT SLWF-01pro a firmwarem Housecontrol.": "مكيفات Midea والعلامات المرتبطة بها مع وحدة Wi-Fi ‏SMLIGHT SLWF-01pro والبرنامج الثابت Housecontrol.", "Modul s firmwarem Housecontrol připoj k domácí Wi-Fi. Pak ho najdeš v Administraci pod Klimatizace tlačítkem Hledat moduly.": "صِل الوحدة ذات البرنامج الثابت Housecontrol بشبكة Wi-Fi المنزلية. ثم ابحث عنها في الإدارة ضمن الوحدات بالزر البحث عن الوحدات."},
    "bn": {"Klimatizace SLWF-01pro": "এসি SLWF-01pro", "Klimatizace Midea a příbuzné značky s Wi-Fi modulem SMLIGHT SLWF-01pro a firmwarem Housecontrol.": "SMLIGHT SLWF-01pro Wi-Fi মডিউল ও Housecontrol ফার্মওয়্যারসহ Midea ও সংশ্লিষ্ট ব্র্যান্ডের এসি।", "Modul s firmwarem Housecontrol připoj k domácí Wi-Fi. Pak ho najdeš v Administraci pod Klimatizace tlačítkem Hledat moduly.": "Housecontrol ফার্মওয়্যারসহ মডিউলটি বাড়ির Wi-Fi-তে সংযুক্ত করুন। তারপর প্রশাসনের মডিউল অংশে মডিউল খুঁজুন বোতাম দিয়ে খুঁজে নিন।"},
    "de": {"Klimatizace SLWF-01pro": "Klimaanlage SLWF-01pro", "Klimatizace Midea a příbuzné značky s Wi-Fi modulem SMLIGHT SLWF-01pro a firmwarem Housecontrol.": "Klimaanlagen von Midea und verwandten Marken mit dem WLAN-Modul SMLIGHT SLWF-01pro und der Firmware Housecontrol.", "Modul s firmwarem Housecontrol připoj k domácí Wi-Fi. Pak ho najdeš v Administraci pod Klimatizace tlačítkem Hledat moduly.": "Verbinde das Modul mit der Firmware Housecontrol mit dem Heim-WLAN. Dann findest du es in der Verwaltung unter Module mit Module suchen."},
    "en": {"Klimatizace SLWF-01pro": "Air conditioner SLWF-01pro", "Klimatizace Midea a příbuzné značky s Wi-Fi modulem SMLIGHT SLWF-01pro a firmwarem Housecontrol.": "Midea air conditioners and related brands with the SMLIGHT SLWF-01pro Wi-Fi module and the Housecontrol firmware.", "Modul s firmwarem Housecontrol připoj k domácí Wi-Fi. Pak ho najdeš v Administraci pod Klimatizace tlačítkem Hledat moduly.": "Connect the module with the Housecontrol firmware to the home Wi-Fi. Then find it in Administration under Modules with the button Search for modules."},
    "es": {"Klimatizace SLWF-01pro": "Aire acondicionado SLWF-01pro", "Klimatizace Midea a příbuzné značky s Wi-Fi modulem SMLIGHT SLWF-01pro a firmwarem Housecontrol.": "Aires acondicionados Midea y de marcas afines con el módulo Wi-Fi SMLIGHT SLWF-01pro y el firmware Housecontrol.", "Modul s firmwarem Housecontrol připoj k domácí Wi-Fi. Pak ho najdeš v Administraci pod Klimatizace tlačítkem Hledat moduly.": "Conecta el módulo con el firmware Housecontrol a la Wi-Fi de casa. Después búscalo en Administración, en Módulos, con el botón Buscar módulos."},
    "fr": {"Klimatizace SLWF-01pro": "Climatiseur SLWF-01pro", "Klimatizace Midea a příbuzné značky s Wi-Fi modulem SMLIGHT SLWF-01pro a firmwarem Housecontrol.": "Climatiseurs Midea et de marques apparentées avec le module Wi-Fi SMLIGHT SLWF-01pro et le firmware Housecontrol.", "Modul s firmwarem Housecontrol připoj k domácí Wi-Fi. Pak ho najdeš v Administraci pod Klimatizace tlačítkem Hledat moduly.": "Connecte le module avec le firmware Housecontrol au Wi-Fi de la maison. Trouve-le ensuite dans l’Administration, sous Modules, avec le bouton Rechercher les modules."},
    "hi": {"Klimatizace SLWF-01pro": "एसी SLWF-01pro", "Klimatizace Midea a příbuzné značky s Wi-Fi modulem SMLIGHT SLWF-01pro a firmwarem Housecontrol.": "SMLIGHT SLWF-01pro Wi-Fi मॉड्यूल और Housecontrol फ़र्मवेयर वाले Midea और संबंधित ब्रांड के एसी।", "Modul s firmwarem Housecontrol připoj k domácí Wi-Fi. Pak ho najdeš v Administraci pod Klimatizace tlačítkem Hledat moduly.": "Housecontrol फ़र्मवेयर वाले मॉड्यूल को घर के Wi-Fi से जोड़ें। फिर प्रशासन के मॉड्यूल भाग में मॉड्यूल खोजें बटन से उसे खोजें।"},
    "id": {"Klimatizace SLWF-01pro": "AC SLWF-01pro", "Klimatizace Midea a příbuzné značky s Wi-Fi modulem SMLIGHT SLWF-01pro a firmwarem Housecontrol.": "AC Midea dan merek sejenis dengan modul Wi-Fi SMLIGHT SLWF-01pro dan firmware Housecontrol.", "Modul s firmwarem Housecontrol připoj k domácí Wi-Fi. Pak ho najdeš v Administraci pod Klimatizace tlačítkem Hledat moduly.": "Hubungkan modul dengan firmware Housecontrol ke Wi-Fi rumah. Lalu temukan di Administrasi pada bagian Modul dengan tombol Cari modul."},
    "it": {"Klimatizace SLWF-01pro": "Climatizzatore SLWF-01pro", "Klimatizace Midea a příbuzné značky s Wi-Fi modulem SMLIGHT SLWF-01pro a firmwarem Housecontrol.": "Climatizzatori Midea e di marchi affini con il modulo Wi-Fi SMLIGHT SLWF-01pro e il firmware Housecontrol.", "Modul s firmwarem Housecontrol připoj k domácí Wi-Fi. Pak ho najdeš v Administraci pod Klimatizace tlačítkem Hledat moduly.": "Collega il modulo con il firmware Housecontrol al Wi-Fi di casa. Poi trovalo in Amministrazione, alla voce Moduli, con il pulsante Cerca moduli."},
    "ja": {"Klimatizace SLWF-01pro": "エアコン SLWF-01pro", "Klimatizace Midea a příbuzné značky s Wi-Fi modulem SMLIGHT SLWF-01pro a firmwarem Housecontrol.": "SMLIGHT SLWF-01pro Wi-Fi モジュールと Housecontrol ファームウェアを搭載した Midea と関連ブランドのエアコン。", "Modul s firmwarem Housecontrol připoj k domácí Wi-Fi. Pak ho najdeš v Administraci pod Klimatizace tlačítkem Hledat moduly.": "Housecontrol ファームウェアを入れたモジュールを自宅の Wi-Fi に接続します。その後「管理」の「モジュール」で「モジュールを検索」ボタンを使って見つけます。"},
    "ko": {"Klimatizace SLWF-01pro": "에어컨 SLWF-01pro", "Klimatizace Midea a příbuzné značky s Wi-Fi modulem SMLIGHT SLWF-01pro a firmwarem Housecontrol.": "SMLIGHT SLWF-01pro Wi-Fi 모듈과 Housecontrol 펌웨어를 쓰는 Midea 및 관련 브랜드 에어컨.", "Modul s firmwarem Housecontrol připoj k domácí Wi-Fi. Pak ho najdeš v Administraci pod Klimatizace tlačítkem Hledat moduly.": "Housecontrol 펌웨어가 설치된 모듈을 집 Wi-Fi에 연결하세요. 그런 다음 관리의 모듈에서 모듈 검색 버튼으로 찾으세요."},
    "pl": {"Klimatizace SLWF-01pro": "Klimatyzacja SLWF-01pro", "Klimatizace Midea a příbuzné značky s Wi-Fi modulem SMLIGHT SLWF-01pro a firmwarem Housecontrol.": "Klimatyzatory Midea i pokrewnych marek z modułem Wi-Fi SMLIGHT SLWF-01pro i oprogramowaniem Housecontrol.", "Modul s firmwarem Housecontrol připoj k domácí Wi-Fi. Pak ho najdeš v Administraci pod Klimatizace tlačítkem Hledat moduly.": "Podłącz moduł z oprogramowaniem Housecontrol do domowego Wi-Fi. Potem znajdź go w Administracji w sekcji Moduły przyciskiem Szukaj modułów."},
    "pt": {"Klimatizace SLWF-01pro": "Ar condicionado SLWF-01pro", "Klimatizace Midea a příbuzné značky s Wi-Fi modulem SMLIGHT SLWF-01pro a firmwarem Housecontrol.": "Ares condicionados Midea e de marcas relacionadas com o módulo Wi-Fi SMLIGHT SLWF-01pro e o firmware Housecontrol.", "Modul s firmwarem Housecontrol připoj k domácí Wi-Fi. Pak ho najdeš v Administraci pod Klimatizace tlačítkem Hledat moduly.": "Liga o módulo com o firmware Housecontrol à Wi-Fi de casa. Depois encontra-o na Administração, em Módulos, com o botão Procurar módulos."},
    "ru": {"Klimatizace SLWF-01pro": "Кондиционер SLWF-01pro", "Klimatizace Midea a příbuzné značky s Wi-Fi modulem SMLIGHT SLWF-01pro a firmwarem Housecontrol.": "Кондиционеры Midea и родственных марок с модулем Wi-Fi SMLIGHT SLWF-01pro и прошивкой Housecontrol.", "Modul s firmwarem Housecontrol připoj k domácí Wi-Fi. Pak ho najdeš v Administraci pod Klimatizace tlačítkem Hledat moduly.": "Подключи модуль с прошивкой Housecontrol к домашнему Wi-Fi. Затем найди его в Администрировании в разделе Модули кнопкой Искать модули."},
    "sk": {"Klimatizace SLWF-01pro": "Klimatizácia SLWF-01pro", "Klimatizace Midea a příbuzné značky s Wi-Fi modulem SMLIGHT SLWF-01pro a firmwarem Housecontrol.": "Klimatizácie Midea a príbuzné značky s Wi-Fi modulom SMLIGHT SLWF-01pro a firmvérom Housecontrol.", "Modul s firmwarem Housecontrol připoj k domácí Wi-Fi. Pak ho najdeš v Administraci pod Klimatizace tlačítkem Hledat moduly.": "Modul s firmvérom Housecontrol pripoj k domácej Wi-Fi. Potom ho nájdeš v Administrácii pod Moduly tlačidlom Hľadať moduly."},
    "tr": {"Klimatizace SLWF-01pro": "Klima SLWF-01pro", "Klimatizace Midea a příbuzné značky s Wi-Fi modulem SMLIGHT SLWF-01pro a firmwarem Housecontrol.": "SMLIGHT SLWF-01pro Wi-Fi modülü ve Housecontrol bellenimi olan Midea ve akraba marka klimalar.", "Modul s firmwarem Housecontrol připoj k domácí Wi-Fi. Pak ho najdeš v Administraci pod Klimatizace tlačítkem Hledat moduly.": "Housecontrol bellenimli modülü evdeki Wi-Fi’a bağla. Sonra Yönetim’de Modüller altında Modülleri ara düğmesiyle bul."},
    "uk": {"Klimatizace SLWF-01pro": "Кондиціонер SLWF-01pro", "Klimatizace Midea a příbuzné značky s Wi-Fi modulem SMLIGHT SLWF-01pro a firmwarem Housecontrol.": "Кондиціонери Midea та споріднених марок з модулем Wi-Fi SMLIGHT SLWF-01pro і прошивкою Housecontrol.", "Modul s firmwarem Housecontrol připoj k domácí Wi-Fi. Pak ho najdeš v Administraci pod Klimatizace tlačítkem Hledat moduly.": "Підключи модуль з прошивкою Housecontrol до домашнього Wi-Fi. Потім знайди його в Адмініструванні в розділі Модулі кнопкою Шукати модулі."},
    "vi": {"Klimatizace SLWF-01pro": "Điều hòa SLWF-01pro", "Klimatizace Midea a příbuzné značky s Wi-Fi modulem SMLIGHT SLWF-01pro a firmwarem Housecontrol.": "Điều hòa Midea và các hãng liên quan với mô-đun Wi-Fi SMLIGHT SLWF-01pro và firmware Housecontrol.", "Modul s firmwarem Housecontrol připoj k domácí Wi-Fi. Pak ho najdeš v Administraci pod Klimatizace tlačítkem Hledat moduly.": "Kết nối mô-đun có firmware Housecontrol với Wi-Fi ở nhà. Sau đó tìm nó trong Quản trị, mục Mô-đun, bằng nút Tìm mô-đun."},
    "zh": {"Klimatizace SLWF-01pro": "空调 SLWF-01pro", "Klimatizace Midea a příbuzné značky s Wi-Fi modulem SMLIGHT SLWF-01pro a firmwarem Housecontrol.": "配有 SMLIGHT SLWF-01pro Wi-Fi 模块和 Housecontrol 固件的美的（Midea）及相关品牌空调。", "Modul s firmwarem Housecontrol připoj k domácí Wi-Fi. Pak ho najdeš v Administraci pod Klimatizace tlačítkem Hledat moduly.": "把装有 Housecontrol 固件的模块连接到家中的 Wi-Fi。然后在“管理”的“模块”中用“搜索模块”按钮找到它。"}
  }
}
*/
"use strict";

const BASE = /^[A-Za-z0-9_.-]{1,64}(\/[A-Za-z0-9_.-]{1,64})?$/;
const known = new Set();      // modules that already sent a state
const early = new Map();      // availability may come before it

definePlugin({
  mqtt: {
    message(ctx, topic, payload) {
      const cut = topic.lastIndexOf("/"), id = topic.slice(0, cut);
      if (!BASE.test(id) || id === "housecontrol") return;
      if (topic.slice(cut + 1) === "availability") {
        const online = payload.trim().toLowerCase();
        if (online !== "online" && online !== "offline") return;
        if (known.has(id)) hc.acs.online(id, online === "online");
        else if (early.size < 200) early.set(id, online === "online");
        return;
      }
      let state;
      try { state = JSON.parse(payload); } catch (e) { return; }
      // other devices use <name>/state, too: these fields are in every state of the firmware
      if (!state || typeof state !== "object" || !["power", "mode", "target", "hostname"].every(k => k in state)) return;
      hc.acs.update(id, state);
      if (!known.has(id)) {
        known.add(id);
        if (early.has(id)) hc.acs.online(id, early.get(id));
        early.delete(id);
        hc.status(true, "");
      }
    },
  },
  ac: {
    set: (ctx, id, command) => hc.mqtt.publish(id + "/set", command),
    // temperature of the room for the unit's own regulation (Follow Me)
    followme: (ctx, id, temperature) => hc.mqtt.publish(id + "/followme", temperature.toFixed(1)),
  },
});
