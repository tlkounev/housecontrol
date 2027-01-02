/* housecontrol-plugin
{
  "api": 1,
  "id": "zigbee2mqtt",
  "name": "Zigbee",
  "version": "1.11.0",
  "author": "tlkounev",
  "description": "Zigbee čidla, zásuvky, světla a ovladače všech výrobců přes Zigbee2MQTT. Potřebuje Zigbee adaptér a běžící Zigbee2MQTT.",
  "kinds": ["plug", "light", "sensor", "remote", "gate", "lock", "valve", "cover"],
  "pairing": true,
  "backup": true,
  "mqtt_topics": ["{topic}/#"],
  "mqtt_skip": ["{topic}/bridge/logging", "{topic}/bridge/definitions", "{topic}/bridge/extensions", "{topic}/bridge/converters"],
  "settings": [
    {"key": "topic", "label": "Základní téma Zigbee2MQTT", "type": "topic", "default": "zigbee2mqtt", "hint": "Měň jen tehdy, když ho máš jiné i v nastavení Zigbee2MQTT."}
  ],
  "i18n": {
    "ar": {"Zigbee": "Zigbee", "Zigbee čidla, zásuvky, světla a ovladače všech výrobců přes Zigbee2MQTT. Potřebuje Zigbee adaptér a běžící Zigbee2MQTT.": "مستشعرات ومقابس وأضواء وأجهزة تحكم Zigbee من كل الشركات عبر Zigbee2MQTT. يلزم محول Zigbee وتشغيل Zigbee2MQTT.", "Základní téma Zigbee2MQTT": "الموضوع الأساسي لـ Zigbee2MQTT", "Měň jen tehdy, když ho máš jiné i v nastavení Zigbee2MQTT.": "غيّره فقط إذا كان مختلفًا في إعدادات Zigbee2MQTT أيضًا.", "Resetuji světlo podle sériového čísla…": "جارٍ إعادة ضبط الضوء بالرقم التسلسلي…", "Jen Philips Hue: 6 znaků ze světla (0–9 a A–F), víc čísel odděl mezerou. Světlo musí mít proud a být blízko Zigbee adaptéru. Odpojí se od Hue Bridge. Ostatní Zigbee zařízení asi půl minuty neodpovídají.": "لأضواء Philips Hue فقط: 6 رموز من الضوء (0–9 وA–F)، وافصل بين عدة أرقام بمسافة. يجب أن تكون الكهرباء موصولة بالضوء وأن يكون قريبًا من محول Zigbee. سينفصل عن Hue Bridge. ولا تستجيب أجهزة Zigbee الأخرى نحو نصف دقيقة.", "Zigbee2MQTT neodpověděl": "لم يستجب Zigbee2MQTT", "chyba": "خطأ", "reset už probíhá, chvíli počkej": "تجري إعادة ضبط بالفعل، انتظر لحظة", "sériové číslo má 6 znaků, jen 0–9 a A–F": "يتكون الرقم التسلسلي من 6 رموز، 0–9 وA–F فقط", "světlo není v síti Zigbee": "الضوء ليس في شبكة Zigbee", "světlo neodpovědělo, možná je bez proudu": "لم يستجب الضوء، ربما لا كهرباء فيه", "zásuvka není v síti Zigbee": "المقبس ليس في شبكة Zigbee", "zásuvka neodpověděla": "لم يستجب المقبس", "zařízení není v síti Zigbee": "الجهاز ليس في شبكة Zigbee", "zámek neodpověděl": "لم يستجب القفل"},
    "bn": {"Zigbee": "Zigbee", "Zigbee čidla, zásuvky, světla a ovladače všech výrobců přes Zigbee2MQTT. Potřebuje Zigbee adaptér a běžící Zigbee2MQTT.": "Zigbee2MQTT-র মাধ্যমে সব নির্মাতার Zigbee সেন্সর, প্লাগ, আলো ও রিমোট। Zigbee অ্যাডাপ্টার ও চালু Zigbee2MQTT দরকার।", "Základní téma Zigbee2MQTT": "Zigbee2MQTT-র মূল বিষয়", "Měň jen tehdy, když ho máš jiné i v nastavení Zigbee2MQTT.": "Zigbee2MQTT-র সেটিংসেও আলাদা থাকলে তবেই বদলান।", "Resetuji světlo podle sériového čísla…": "সিরিয়াল নম্বর দিয়ে আলো রিসেট হচ্ছে…", "Jen Philips Hue: 6 znaků ze světla (0–9 a A–F), víc čísel odděl mezerou. Světlo musí mít proud a být blízko Zigbee adaptéru. Odpojí se od Hue Bridge. Ostatní Zigbee zařízení asi půl minuty neodpovídají.": "শুধু Philips Hue: আলোর গায়ের 6টি অক্ষর (0–9 ও A–F), একাধিক নম্বর ফাঁকা জায়গা দিয়ে আলাদা করুন। আলোতে বিদ্যুৎ থাকতে হবে এবং Zigbee অ্যাডাপ্টারের কাছে থাকতে হবে। এটি Hue Bridge থেকে বিচ্ছিন্ন হবে। অন্য Zigbee ডিভাইস প্রায় আধা মিনিট সাড়া দেবে না।", "Zigbee2MQTT neodpověděl": "Zigbee2MQTT সাড়া দেয়নি", "chyba": "ত্রুটি", "reset už probíhá, chvíli počkej": "রিসেট আগে থেকেই চলছে, একটু অপেক্ষা করুন", "sériové číslo má 6 znaků, jen 0–9 a A–F": "সিরিয়াল নম্বরে 6টি অক্ষর থাকে, শুধু 0–9 ও A–F", "světlo není v síti Zigbee": "আলোটি Zigbee নেটওয়ার্কে নেই", "světlo neodpovědělo, možná je bez proudu": "আলো সাড়া দেয়নি, হয়তো বিদ্যুৎ নেই", "zásuvka není v síti Zigbee": "প্লাগটি Zigbee নেটওয়ার্কে নেই", "zásuvka neodpověděla": "প্লাগ সাড়া দেয়নি", "zařízení není v síti Zigbee": "ডিভাইসটি Zigbee নেটওয়ার্কে নেই", "zámek neodpověděl": "তালা সাড়া দেয়নি"},
    "de": {"Zigbee": "Zigbee", "Zigbee čidla, zásuvky, světla a ovladače všech výrobců přes Zigbee2MQTT. Potřebuje Zigbee adaptér a běžící Zigbee2MQTT.": "Zigbee-Sensoren, -Steckdosen, -Lichter und -Fernbedienungen aller Hersteller über Zigbee2MQTT. Benötigt einen Zigbee-Adapter und ein laufendes Zigbee2MQTT.", "Základní téma Zigbee2MQTT": "Basisthema von Zigbee2MQTT", "Měň jen tehdy, když ho máš jiné i v nastavení Zigbee2MQTT.": "Ändere es nur, wenn es auch in den Einstellungen von Zigbee2MQTT anders ist.", "Resetuji světlo podle sériového čísla…": "Licht wird über die Seriennummer zurückgesetzt…", "Jen Philips Hue: 6 znaků ze světla (0–9 a A–F), víc čísel odděl mezerou. Světlo musí mít proud a být blízko Zigbee adaptéru. Odpojí se od Hue Bridge. Ostatní Zigbee zařízení asi půl minuty neodpovídají.": "Nur Philips Hue: 6 Zeichen vom Licht (0–9 und A–F), mehrere Nummern durch Leerzeichen trennen. Das Licht muss Strom haben und nahe am Zigbee-Adapter sein. Es wird von der Hue Bridge getrennt. Andere Zigbee-Geräte antworten etwa eine halbe Minute nicht.", "Zigbee2MQTT neodpověděl": "Zigbee2MQTT hat nicht geantwortet", "chyba": "Fehler", "reset už probíhá, chvíli počkej": "ein Zurücksetzen läuft bereits, warte einen Moment", "sériové číslo má 6 znaků, jen 0–9 a A–F": "eine Seriennummer hat 6 Zeichen, nur 0–9 und A–F", "světlo není v síti Zigbee": "das Licht ist nicht im Zigbee-Netz", "světlo neodpovědělo, možná je bez proudu": "das Licht hat nicht geantwortet, vielleicht hat es keinen Strom", "zásuvka není v síti Zigbee": "die Steckdose ist nicht im Zigbee-Netz", "zásuvka neodpověděla": "die Steckdose hat nicht geantwortet", "zařízení není v síti Zigbee": "das Gerät ist nicht im Zigbee-Netz", "zámek neodpověděl": "das Schloss hat nicht geantwortet"},
    "en": {"Zigbee": "Zigbee", "Zigbee čidla, zásuvky, světla a ovladače všech výrobců přes Zigbee2MQTT. Potřebuje Zigbee adaptér a běžící Zigbee2MQTT.": "Zigbee sensors, plugs, lights and remotes of all vendors through Zigbee2MQTT. Needs a Zigbee adapter and a running Zigbee2MQTT.", "Základní téma Zigbee2MQTT": "Base topic of Zigbee2MQTT", "Měň jen tehdy, když ho máš jiné i v nastavení Zigbee2MQTT.": "Change it only when you have another one in the settings of Zigbee2MQTT too.", "Resetuji světlo podle sériového čísla…": "Resetting the light by its serial number…", "Jen Philips Hue: 6 znaků ze světla (0–9 a A–F), víc čísel odděl mezerou. Světlo musí mít proud a být blízko Zigbee adaptéru. Odpojí se od Hue Bridge. Ostatní Zigbee zařízení asi půl minuty neodpovídají.": "Philips Hue only: 6 characters from the light (0–9 and A–F), separate more numbers with a space. The light has to have power and be close to the Zigbee adapter. It is disconnected from the Hue Bridge. Other Zigbee devices do not answer for about half a minute.", "Zigbee2MQTT neodpověděl": "Zigbee2MQTT did not answer", "chyba": "error", "reset už probíhá, chvíli počkej": "a reset is already running, wait a moment", "sériové číslo má 6 znaků, jen 0–9 a A–F": "a serial number has 6 characters, only 0–9 and A–F", "světlo není v síti Zigbee": "the light is not in the Zigbee network", "světlo neodpovědělo, možná je bez proudu": "the light did not answer, maybe it has no power", "zásuvka není v síti Zigbee": "the plug is not in the Zigbee network", "zásuvka neodpověděla": "the plug did not answer", "zařízení není v síti Zigbee": "the device is not in the Zigbee network", "zámek neodpověděl": "the lock did not answer"},
    "es": {"Zigbee": "Zigbee", "Zigbee čidla, zásuvky, světla a ovladače všech výrobců přes Zigbee2MQTT. Potřebuje Zigbee adaptér a běžící Zigbee2MQTT.": "Sensores, enchufes, luces y mandos Zigbee de todos los fabricantes a través de Zigbee2MQTT. Necesita un adaptador Zigbee y Zigbee2MQTT en marcha.", "Základní téma Zigbee2MQTT": "Tema base de Zigbee2MQTT", "Měň jen tehdy, když ho máš jiné i v nastavení Zigbee2MQTT.": "Cámbialo solo si en los ajustes de Zigbee2MQTT tienes otro.", "Resetuji světlo podle sériového čísla…": "Restableciendo la luz por el número de serie…", "Jen Philips Hue: 6 znaků ze světla (0–9 a A–F), víc čísel odděl mezerou. Světlo musí mít proud a být blízko Zigbee adaptéru. Odpojí se od Hue Bridge. Ostatní Zigbee zařízení asi půl minuty neodpovídají.": "Solo Philips Hue: 6 caracteres de la luz (0–9 y A–F), separa varios números con un espacio. La luz debe tener corriente y estar cerca del adaptador Zigbee. Se desconecta del Hue Bridge. Los demás dispositivos Zigbee no responden durante medio minuto aproximadamente.", "Zigbee2MQTT neodpověděl": "Zigbee2MQTT no respondió", "chyba": "error", "reset už probíhá, chvíli počkej": "ya hay un restablecimiento en marcha, espera un momento", "sériové číslo má 6 znaků, jen 0–9 a A–F": "un número de serie tiene 6 caracteres, solo 0–9 y A–F", "světlo není v síti Zigbee": "la luz no está en la red Zigbee", "světlo neodpovědělo, možná je bez proudu": "la luz no respondió, quizá no tiene corriente", "zásuvka není v síti Zigbee": "el enchufe no está en la red Zigbee", "zásuvka neodpověděla": "el enchufe no respondió", "zařízení není v síti Zigbee": "el dispositivo no está en la red Zigbee", "zámek neodpověděl": "la cerradura no respondió"},
    "fr": {"Zigbee": "Zigbee", "Zigbee čidla, zásuvky, světla a ovladače všech výrobců přes Zigbee2MQTT. Potřebuje Zigbee adaptér a běžící Zigbee2MQTT.": "Capteurs, prises, lumières et télécommandes Zigbee de toutes marques via Zigbee2MQTT. Nécessite un adaptateur Zigbee et Zigbee2MQTT en marche.", "Základní téma Zigbee2MQTT": "Sujet de base de Zigbee2MQTT", "Měň jen tehdy, když ho máš jiné i v nastavení Zigbee2MQTT.": "Ne le change que si tu en as un autre dans les réglages de Zigbee2MQTT.", "Resetuji světlo podle sériového čísla…": "Réinitialisation de la lumière par son numéro de série…", "Jen Philips Hue: 6 znaků ze světla (0–9 a A–F), víc čísel odděl mezerou. Světlo musí mít proud a být blízko Zigbee adaptéru. Odpojí se od Hue Bridge. Ostatní Zigbee zařízení asi půl minuty neodpovídají.": "Philips Hue seulement : 6 caractères de la lumière (0–9 et A–F), sépare plusieurs numéros par une espace. La lumière doit être alimentée et proche de l’adaptateur Zigbee. Elle se déconnecte du Hue Bridge. Les autres appareils Zigbee ne répondent pas pendant environ une demi-minute.", "Zigbee2MQTT neodpověděl": "Zigbee2MQTT n’a pas répondu", "chyba": "erreur", "reset už probíhá, chvíli počkej": "une réinitialisation est déjà en cours, attends un instant", "sériové číslo má 6 znaků, jen 0–9 a A–F": "un numéro de série a 6 caractères, seulement 0–9 et A–F", "světlo není v síti Zigbee": "la lumière n’est pas dans le réseau Zigbee", "světlo neodpovědělo, možná je bez proudu": "la lumière n’a pas répondu, elle n’est peut-être pas alimentée", "zásuvka není v síti Zigbee": "la prise n’est pas dans le réseau Zigbee", "zásuvka neodpověděla": "la prise n’a pas répondu", "zařízení není v síti Zigbee": "l’appareil n’est pas dans le réseau Zigbee", "zámek neodpověděl": "la serrure n’a pas répondu"},
    "hi": {"Zigbee": "Zigbee", "Zigbee čidla, zásuvky, světla a ovladače všech výrobců přes Zigbee2MQTT. Potřebuje Zigbee adaptér a běžící Zigbee2MQTT.": "Zigbee2MQTT के ज़रिए सभी निर्माताओं के Zigbee सेंसर, प्लग, लाइटें और रिमोट। Zigbee एडाप्टर और चलता हुआ Zigbee2MQTT चाहिए।", "Základní téma Zigbee2MQTT": "Zigbee2MQTT का मूल विषय", "Měň jen tehdy, když ho máš jiné i v nastavení Zigbee2MQTT.": "इसे तभी बदलें जब Zigbee2MQTT की सेटिंग में भी अलग हो।", "Resetuji světlo podle sériového čísla…": "सीरियल नंबर से लाइट रीसेट हो रही है…", "Jen Philips Hue: 6 znaků ze světla (0–9 a A–F), víc čísel odděl mezerou. Světlo musí mít proud a být blízko Zigbee adaptéru. Odpojí se od Hue Bridge. Ostatní Zigbee zařízení asi půl minuty neodpovídají.": "केवल Philips Hue: लाइट पर लिखे 6 अक्षर (0–9 और A–F), कई नंबरों को खाली जगह से अलग करें। लाइट में बिजली हो और वह Zigbee एडाप्टर के पास हो। वह Hue Bridge से अलग हो जाएगी। दूसरे Zigbee डिवाइस लगभग आधा मिनट जवाब नहीं देंगे।", "Zigbee2MQTT neodpověděl": "Zigbee2MQTT ने जवाब नहीं दिया", "chyba": "त्रुटि", "reset už probíhá, chvíli počkej": "रीसेट पहले से चल रहा है, थोड़ा रुकें", "sériové číslo má 6 znaků, jen 0–9 a A–F": "सीरियल नंबर में 6 अक्षर होते हैं, केवल 0–9 और A–F", "světlo není v síti Zigbee": "लाइट Zigbee नेटवर्क में नहीं है", "světlo neodpovědělo, možná je bez proudu": "लाइट ने जवाब नहीं दिया, शायद बिजली नहीं है", "zásuvka není v síti Zigbee": "प्लग Zigbee नेटवर्क में नहीं है", "zásuvka neodpověděla": "प्लग ने जवाब नहीं दिया", "zařízení není v síti Zigbee": "डिवाइस Zigbee नेटवर्क में नहीं है", "zámek neodpověděl": "ताले ने जवाब नहीं दिया"},
    "id": {"Zigbee": "Zigbee", "Zigbee čidla, zásuvky, světla a ovladače všech výrobců přes Zigbee2MQTT. Potřebuje Zigbee adaptér a běžící Zigbee2MQTT.": "Sensor, stopkontak, lampu, dan remote Zigbee dari semua produsen lewat Zigbee2MQTT. Perlu adaptor Zigbee dan Zigbee2MQTT yang berjalan.", "Základní téma Zigbee2MQTT": "Topik dasar Zigbee2MQTT", "Měň jen tehdy, když ho máš jiné i v nastavení Zigbee2MQTT.": "Ubah hanya jika di pengaturan Zigbee2MQTT juga berbeda.", "Resetuji světlo podle sériového čísla…": "Mereset lampu dengan nomor serinya…", "Jen Philips Hue: 6 znaků ze světla (0–9 a A–F), víc čísel odděl mezerou. Světlo musí mít proud a být blízko Zigbee adaptéru. Odpojí se od Hue Bridge. Ostatní Zigbee zařízení asi půl minuty neodpovídají.": "Hanya Philips Hue: 6 karakter dari lampu (0–9 dan A–F), pisahkan beberapa nomor dengan spasi. Lampu harus mendapat listrik dan dekat dengan adaptor Zigbee. Lampu terputus dari Hue Bridge. Perangkat Zigbee lain tidak menjawab sekitar setengah menit.", "Zigbee2MQTT neodpověděl": "Zigbee2MQTT tidak menjawab", "chyba": "kesalahan", "reset už probíhá, chvíli počkej": "reset sedang berjalan, tunggu sebentar", "sériové číslo má 6 znaků, jen 0–9 a A–F": "nomor seri punya 6 karakter, hanya 0–9 dan A–F", "světlo není v síti Zigbee": "lampu tidak ada di jaringan Zigbee", "světlo neodpovědělo, možná je bez proudu": "lampu tidak menjawab, mungkin tidak ada listrik", "zásuvka není v síti Zigbee": "stopkontak tidak ada di jaringan Zigbee", "zásuvka neodpověděla": "stopkontak tidak menjawab", "zařízení není v síti Zigbee": "perangkat tidak ada di jaringan Zigbee", "zámek neodpověděl": "kunci tidak merespons"},
    "it": {"Zigbee": "Zigbee", "Zigbee čidla, zásuvky, světla a ovladače všech výrobců přes Zigbee2MQTT. Potřebuje Zigbee adaptér a běžící Zigbee2MQTT.": "Sensori, prese, luci e telecomandi Zigbee di tutti i produttori tramite Zigbee2MQTT. Servono un adattatore Zigbee e Zigbee2MQTT in funzione.", "Základní téma Zigbee2MQTT": "Argomento di base di Zigbee2MQTT", "Měň jen tehdy, když ho máš jiné i v nastavení Zigbee2MQTT.": "Cambialo solo se nelle impostazioni di Zigbee2MQTT ne hai un altro.", "Resetuji světlo podle sériového čísla…": "Ripristino la luce con il numero di serie…", "Jen Philips Hue: 6 znaků ze světla (0–9 a A–F), víc čísel odděl mezerou. Světlo musí mít proud a být blízko Zigbee adaptéru. Odpojí se od Hue Bridge. Ostatní Zigbee zařízení asi půl minuty neodpovídají.": "Solo Philips Hue: 6 caratteri dalla luce (0–9 e A–F), separa più numeri con uno spazio. La luce deve essere alimentata e vicina all’adattatore Zigbee. Viene scollegata dal Hue Bridge. Gli altri dispositivi Zigbee non rispondono per circa mezzo minuto.", "Zigbee2MQTT neodpověděl": "Zigbee2MQTT non ha risposto", "chyba": "errore", "reset už probíhá, chvíli počkej": "un ripristino è già in corso, attendi un momento", "sériové číslo má 6 znaků, jen 0–9 a A–F": "un numero di serie ha 6 caratteri, solo 0–9 e A–F", "světlo není v síti Zigbee": "la luce non è nella rete Zigbee", "světlo neodpovědělo, možná je bez proudu": "la luce non ha risposto, forse non è alimentata", "zásuvka není v síti Zigbee": "la presa non è nella rete Zigbee", "zásuvka neodpověděla": "la presa non ha risposto", "zařízení není v síti Zigbee": "il dispositivo non è nella rete Zigbee", "zámek neodpověděl": "la serratura non ha risposto"},
    "ja": {"Zigbee": "Zigbee", "Zigbee čidla, zásuvky, světla a ovladače všech výrobců přes Zigbee2MQTT. Potřebuje Zigbee adaptér a běžící Zigbee2MQTT.": "Zigbee2MQTT 経由の全メーカーの Zigbee センサー、コンセント、照明、リモコン。Zigbee アダプターと動作中の Zigbee2MQTT が必要です。", "Základní téma Zigbee2MQTT": "Zigbee2MQTT のベーストピック", "Měň jen tehdy, když ho máš jiné i v nastavení Zigbee2MQTT.": "Zigbee2MQTT の設定でも変えている場合だけ変更してください。", "Resetuji světlo podle sériového čísla…": "シリアル番号で照明をリセット中…", "Jen Philips Hue: 6 znaků ze světla (0–9 a A–F), víc čísel odděl mezerou. Světlo musí mít proud a být blízko Zigbee adaptéru. Odpojí se od Hue Bridge. Ostatní Zigbee zařízení asi půl minuty neodpovídají.": "Philips Hue のみ：照明に書かれた 6 文字（0–9 と A–F）。複数の番号は空白で区切ります。照明に電源が入っていて、Zigbee アダプターの近くにある必要があります。照明は Hue Bridge から切り離されます。他の Zigbee 機器は約 30 秒間応答しません。", "Zigbee2MQTT neodpověděl": "Zigbee2MQTT が応答しませんでした", "chyba": "エラー", "reset už probíhá, chvíli počkej": "既にリセット中です。少しお待ちください", "sériové číslo má 6 znaků, jen 0–9 a A–F": "シリアル番号は 6 文字で、0–9 と A–F のみです", "světlo není v síti Zigbee": "照明が Zigbee ネットワークにありません", "světlo neodpovědělo, možná je bez proudu": "照明が応答しませんでした。電源が入っていない可能性があります", "zásuvka není v síti Zigbee": "コンセントが Zigbee ネットワークにありません", "zásuvka neodpověděla": "コンセントが応答しませんでした", "zařízení není v síti Zigbee": "デバイスがZigbeeネットワークにありません", "zámek neodpověděl": "錠が応答しませんでした"},
    "ko": {"Zigbee": "Zigbee", "Zigbee čidla, zásuvky, světla a ovladače všech výrobců přes Zigbee2MQTT. Potřebuje Zigbee adaptér a běžící Zigbee2MQTT.": "Zigbee2MQTT를 통한 모든 제조사의 Zigbee 센서, 플러그, 조명, 리모컨. Zigbee 어댑터와 실행 중인 Zigbee2MQTT가 필요합니다.", "Základní téma Zigbee2MQTT": "Zigbee2MQTT 기본 주제", "Měň jen tehdy, když ho máš jiné i v nastavení Zigbee2MQTT.": "Zigbee2MQTT 설정에서도 다르게 쓰는 경우에만 바꾸세요.", "Resetuji světlo podle sériového čísla…": "일련번호로 조명을 초기화하는 중…", "Jen Philips Hue: 6 znaků ze světla (0–9 a A–F), víc čísel odděl mezerou. Světlo musí mít proud a být blízko Zigbee adaptéru. Odpojí se od Hue Bridge. Ostatní Zigbee zařízení asi půl minuty neodpovídají.": "Philips Hue 전용: 조명에 적힌 6자(0–9와 A–F), 번호가 여러 개면 공백으로 구분하세요. 조명에 전원이 들어와 있고 Zigbee 어댑터 가까이에 있어야 합니다. 조명은 Hue Bridge에서 분리됩니다. 다른 Zigbee 기기는 약 30초 동안 응답하지 않습니다.", "Zigbee2MQTT neodpověděl": "Zigbee2MQTT가 응답하지 않음", "chyba": "오류", "reset už probíhá, chvíli počkej": "이미 초기화 중, 잠시 기다리세요", "sériové číslo má 6 znaků, jen 0–9 a A–F": "일련번호는 6자이며 0–9와 A–F만 쓸 수 있음", "světlo není v síti Zigbee": "조명이 Zigbee 네트워크에 없음", "světlo neodpovědělo, možná je bez proudu": "조명이 응답하지 않음, 전원이 없을 수 있음", "zásuvka není v síti Zigbee": "플러그가 Zigbee 네트워크에 없음", "zásuvka neodpověděla": "플러그가 응답하지 않음", "zařízení není v síti Zigbee": "기기가 Zigbee 네트워크에 없습니다", "zámek neodpověděl": "잠금장치가 응답하지 않았습니다"},
    "pl": {"Zigbee": "Zigbee", "Zigbee čidla, zásuvky, světla a ovladače všech výrobců přes Zigbee2MQTT. Potřebuje Zigbee adaptér a běžící Zigbee2MQTT.": "Czujniki, gniazdka, światła i piloty Zigbee wszystkich producentów przez Zigbee2MQTT. Wymaga adaptera Zigbee i działającego Zigbee2MQTT.", "Základní téma Zigbee2MQTT": "Temat bazowy Zigbee2MQTT", "Měň jen tehdy, když ho máš jiné i v nastavení Zigbee2MQTT.": "Zmień tylko wtedy, gdy w ustawieniach Zigbee2MQTT masz inny.", "Resetuji světlo podle sériového čísla…": "Resetuję światło po numerze seryjnym…", "Jen Philips Hue: 6 znaků ze světla (0–9 a A–F), víc čísel odděl mezerou. Světlo musí mít proud a být blízko Zigbee adaptéru. Odpojí se od Hue Bridge. Ostatní Zigbee zařízení asi půl minuty neodpovídají.": "Tylko Philips Hue: 6 znaków ze światła (0–9 i A–F), kilka numerów rozdziel spacją. Światło musi mieć zasilanie i być blisko adaptera Zigbee. Odłączy się od Hue Bridge. Inne urządzenia Zigbee przez około pół minuty nie odpowiadają.", "Zigbee2MQTT neodpověděl": "Zigbee2MQTT nie odpowiedziało", "chyba": "błąd", "reset už probíhá, chvíli počkej": "reset już trwa, poczekaj chwilę", "sériové číslo má 6 znaků, jen 0–9 a A–F": "numer seryjny ma 6 znaków, tylko 0–9 i A–F", "světlo není v síti Zigbee": "światła nie ma w sieci Zigbee", "světlo neodpovědělo, možná je bez proudu": "światło nie odpowiedziało, może nie ma zasilania", "zásuvka není v síti Zigbee": "gniazdka nie ma w sieci Zigbee", "zásuvka neodpověděla": "gniazdko nie odpowiedziało", "zařízení není v síti Zigbee": "urządzenia nie ma w sieci Zigbee", "zámek neodpověděl": "zamek nie odpowiedział"},
    "pt": {"Zigbee": "Zigbee", "Zigbee čidla, zásuvky, světla a ovladače všech výrobců přes Zigbee2MQTT. Potřebuje Zigbee adaptér a běžící Zigbee2MQTT.": "Sensores, tomadas, luzes e comandos Zigbee de todos os fabricantes através do Zigbee2MQTT. Precisa de um adaptador Zigbee e do Zigbee2MQTT a funcionar.", "Základní téma Zigbee2MQTT": "Tema base do Zigbee2MQTT", "Měň jen tehdy, když ho máš jiné i v nastavení Zigbee2MQTT.": "Muda-o só se tiveres outro nas definições do Zigbee2MQTT.", "Resetuji světlo podle sériového čísla…": "A repor a luz pelo número de série…", "Jen Philips Hue: 6 znaků ze světla (0–9 a A–F), víc čísel odděl mezerou. Světlo musí mít proud a být blízko Zigbee adaptéru. Odpojí se od Hue Bridge. Ostatní Zigbee zařízení asi půl minuty neodpovídají.": "Só Philips Hue: 6 caracteres da luz (0–9 e A–F), separa vários números com um espaço. A luz tem de ter corrente e estar perto do adaptador Zigbee. É desligada da Hue Bridge. Os outros dispositivos Zigbee não respondem durante cerca de meio minuto.", "Zigbee2MQTT neodpověděl": "O Zigbee2MQTT não respondeu", "chyba": "erro", "reset už probíhá, chvíli počkej": "já está a decorrer uma reposição, espera um momento", "sériové číslo má 6 znaků, jen 0–9 a A–F": "um número de série tem 6 caracteres, só 0–9 e A–F", "světlo není v síti Zigbee": "a luz não está na rede Zigbee", "světlo neodpovědělo, možná je bez proudu": "a luz não respondeu, talvez não tenha corrente", "zásuvka není v síti Zigbee": "a tomada não está na rede Zigbee", "zásuvka neodpověděla": "a tomada não respondeu", "zařízení není v síti Zigbee": "o dispositivo não está na rede Zigbee", "zámek neodpověděl": "a fechadura não respondeu"},
    "ru": {"Zigbee": "Zigbee", "Zigbee čidla, zásuvky, světla a ovladače všech výrobců přes Zigbee2MQTT. Potřebuje Zigbee adaptér a běžící Zigbee2MQTT.": "Датчики, розетки, светильники и пульты Zigbee всех производителей через Zigbee2MQTT. Нужен адаптер Zigbee и запущенный Zigbee2MQTT.", "Základní téma Zigbee2MQTT": "Базовая тема Zigbee2MQTT", "Měň jen tehdy, když ho máš jiné i v nastavení Zigbee2MQTT.": "Меняй только тогда, когда в настройках Zigbee2MQTT у тебя другая.", "Resetuji světlo podle sériového čísla…": "Сбрасываю свет по серийному номеру…", "Jen Philips Hue: 6 znaků ze světla (0–9 a A–F), víc čísel odděl mezerou. Světlo musí mít proud a být blízko Zigbee adaptéru. Odpojí se od Hue Bridge. Ostatní Zigbee zařízení asi půl minuty neodpovídají.": "Только Philips Hue: 6 символов со светильника (0–9 и A–F), несколько номеров разделяй пробелом. Светильник должен быть под питанием и рядом с адаптером Zigbee. Он отключится от Hue Bridge. Другие устройства Zigbee около полуминуты не будут отвечать.", "Zigbee2MQTT neodpověděl": "Zigbee2MQTT не ответил", "chyba": "ошибка", "reset už probíhá, chvíli počkej": "сброс уже идёт, подожди немного", "sériové číslo má 6 znaků, jen 0–9 a A–F": "серийный номер имеет 6 символов, только 0–9 и A–F", "světlo není v síti Zigbee": "света нет в сети Zigbee", "světlo neodpovědělo, možná je bez proudu": "свет не ответил, возможно, он без питания", "zásuvka není v síti Zigbee": "розетки нет в сети Zigbee", "zásuvka neodpověděla": "розетка не ответила", "zařízení není v síti Zigbee": "устройства нет в сети Zigbee", "zámek neodpověděl": "замок не ответил"},
    "sk": {"Zigbee": "Zigbee", "Zigbee čidla, zásuvky, světla a ovladače všech výrobců přes Zigbee2MQTT. Potřebuje Zigbee adaptér a běžící Zigbee2MQTT.": "Zigbee čidlá, zásuvky, svetlá a ovládače všetkých výrobcov cez Zigbee2MQTT. Potrebuje Zigbee adaptér a bežiaci Zigbee2MQTT.", "Základní téma Zigbee2MQTT": "Základná téma Zigbee2MQTT", "Měň jen tehdy, když ho máš jiné i v nastavení Zigbee2MQTT.": "Meň len vtedy, keď ju máš inú aj v nastaveniach Zigbee2MQTT.", "Resetuji světlo podle sériového čísla…": "Resetujem svetlo podľa sériového čísla…", "Jen Philips Hue: 6 znaků ze světla (0–9 a A–F), víc čísel odděl mezerou. Světlo musí mít proud a být blízko Zigbee adaptéru. Odpojí se od Hue Bridge. Ostatní Zigbee zařízení asi půl minuty neodpovídají.": "Len Philips Hue: 6 znakov zo svetla (0–9 a A–F), viac čísel oddeľ medzerou. Svetlo musí mať prúd a byť blízko Zigbee adaptéra. Odpojí sa od Hue Bridge. Ostatné Zigbee zariadenia asi pol minúty neodpovedajú.", "Zigbee2MQTT neodpověděl": "Zigbee2MQTT neodpovedal", "chyba": "chyba", "reset už probíhá, chvíli počkej": "reset už prebieha, chvíľu počkaj", "sériové číslo má 6 znaků, jen 0–9 a A–F": "sériové číslo má 6 znakov, len 0–9 a A–F", "světlo není v síti Zigbee": "svetlo nie je v sieti Zigbee", "světlo neodpovědělo, možná je bez proudu": "svetlo neodpovedalo, možno je bez prúdu", "zásuvka není v síti Zigbee": "zásuvka nie je v sieti Zigbee", "zásuvka neodpověděla": "zásuvka neodpovedala", "zařízení není v síti Zigbee": "zariadenie nie je v sieti Zigbee", "zámek neodpověděl": "zámok neodpovedal"},
    "tr": {"Zigbee": "Zigbee", "Zigbee čidla, zásuvky, světla a ovladače všech výrobců přes Zigbee2MQTT. Potřebuje Zigbee adaptér a běžící Zigbee2MQTT.": "Zigbee2MQTT üzerinden tüm üreticilerin Zigbee sensörleri, prizleri, ışıkları ve kumandaları. Zigbee adaptörü ve çalışan Zigbee2MQTT gerekir.", "Základní téma Zigbee2MQTT": "Zigbee2MQTT temel konusu", "Měň jen tehdy, když ho máš jiné i v nastavení Zigbee2MQTT.": "Yalnızca Zigbee2MQTT ayarlarında da farklıysa değiştir.", "Resetuji světlo podle sériového čísla…": "Işık seri numarasıyla sıfırlanıyor…", "Jen Philips Hue: 6 znaků ze světla (0–9 a A–F), víc čísel odděl mezerou. Světlo musí mít proud a být blízko Zigbee adaptéru. Odpojí se od Hue Bridge. Ostatní Zigbee zařízení asi půl minuty neodpovídají.": "Yalnızca Philips Hue: ışığın üzerindeki 6 karakter (0–9 ve A–F), birden fazla numarayı boşlukla ayır. Işıkta elektrik olmalı ve Zigbee adaptörünün yakınında bulunmalı. Hue Bridge bağlantısı kesilir. Diğer Zigbee cihazları yaklaşık yarım dakika yanıt vermez.", "Zigbee2MQTT neodpověděl": "Zigbee2MQTT yanıt vermedi", "chyba": "hata", "reset už probíhá, chvíli počkej": "bir sıfırlama zaten sürüyor, biraz bekle", "sériové číslo má 6 znaků, jen 0–9 a A–F": "seri numarası 6 karakterdir, yalnızca 0–9 ve A–F", "světlo není v síti Zigbee": "ışık Zigbee ağında değil", "světlo neodpovědělo, možná je bez proudu": "ışık yanıt vermedi, belki elektriği yok", "zásuvka není v síti Zigbee": "priz Zigbee ağında değil", "zásuvka neodpověděla": "priz yanıt vermedi", "zařízení není v síti Zigbee": "cihaz Zigbee ağında değil", "zámek neodpověděl": "kilit yanıt vermedi"},
    "uk": {"Zigbee": "Zigbee", "Zigbee čidla, zásuvky, světla a ovladače všech výrobců přes Zigbee2MQTT. Potřebuje Zigbee adaptér a běžící Zigbee2MQTT.": "Датчики, розетки, світильники й пульти Zigbee всіх виробників через Zigbee2MQTT. Потрібен адаптер Zigbee і запущений Zigbee2MQTT.", "Základní téma Zigbee2MQTT": "Базова тема Zigbee2MQTT", "Měň jen tehdy, když ho máš jiné i v nastavení Zigbee2MQTT.": "Змінюй лише тоді, коли в налаштуваннях Zigbee2MQTT маєш іншу.", "Resetuji světlo podle sériového čísla…": "Скидаю світло за серійним номером…", "Jen Philips Hue: 6 znaků ze světla (0–9 a A–F), víc čísel odděl mezerou. Světlo musí mít proud a být blízko Zigbee adaptéru. Odpojí se od Hue Bridge. Ostatní Zigbee zařízení asi půl minuty neodpovídají.": "Лише Philips Hue: 6 символів зі світильника (0–9 та A–F), кілька номерів розділяй пробілом. Світильник має бути під живленням і поблизу адаптера Zigbee. Він відключиться від Hue Bridge. Інші пристрої Zigbee близько пів хвилини не відповідатимуть.", "Zigbee2MQTT neodpověděl": "Zigbee2MQTT не відповів", "chyba": "помилка", "reset už probíhá, chvíli počkej": "скидання вже триває, зачекай хвильку", "sériové číslo má 6 znaků, jen 0–9 a A–F": "серійний номер має 6 символів, лише 0–9 та A–F", "světlo není v síti Zigbee": "світла немає в мережі Zigbee", "světlo neodpovědělo, možná je bez proudu": "світло не відповіло, можливо, воно без живлення", "zásuvka není v síti Zigbee": "розетки немає в мережі Zigbee", "zásuvka neodpověděla": "розетка не відповіла", "zařízení není v síti Zigbee": "пристрою немає в мережі Zigbee", "zámek neodpověděl": "замок не відповів"},
    "vi": {"Zigbee": "Zigbee", "Zigbee čidla, zásuvky, světla a ovladače všech výrobců přes Zigbee2MQTT. Potřebuje Zigbee adaptér a běžící Zigbee2MQTT.": "Cảm biến, ổ cắm, đèn và điều khiển Zigbee của mọi hãng qua Zigbee2MQTT. Cần bộ chuyển đổi Zigbee và Zigbee2MQTT đang chạy.", "Základní téma Zigbee2MQTT": "Chủ đề gốc của Zigbee2MQTT", "Měň jen tehdy, když ho máš jiné i v nastavení Zigbee2MQTT.": "Chỉ đổi khi trong cài đặt Zigbee2MQTT bạn cũng dùng chủ đề khác.", "Resetuji světlo podle sériového čísla…": "Đang đặt lại đèn theo số sê-ri…", "Jen Philips Hue: 6 znaků ze světla (0–9 a A–F), víc čísel odděl mezerou. Světlo musí mít proud a být blízko Zigbee adaptéru. Odpojí se od Hue Bridge. Ostatní Zigbee zařízení asi půl minuty neodpovídají.": "Chỉ Philips Hue: 6 ký tự trên đèn (0–9 và A–F), ngăn cách nhiều số bằng dấu cách. Đèn phải có điện và ở gần bộ chuyển đổi Zigbee. Đèn sẽ bị ngắt khỏi Hue Bridge. Các thiết bị Zigbee khác không trả lời trong khoảng nửa phút.", "Zigbee2MQTT neodpověděl": "Zigbee2MQTT không trả lời", "chyba": "lỗi", "reset už probíhá, chvíli počkej": "đang có một lần đặt lại chạy, hãy chờ một lát", "sériové číslo má 6 znaků, jen 0–9 a A–F": "số sê-ri có 6 ký tự, chỉ 0–9 và A–F", "světlo není v síti Zigbee": "đèn không có trong mạng Zigbee", "světlo neodpovědělo, možná je bez proudu": "đèn không trả lời, có thể không có điện", "zásuvka není v síti Zigbee": "ổ cắm không có trong mạng Zigbee", "zásuvka neodpověděla": "ổ cắm không trả lời", "zařízení není v síti Zigbee": "thiết bị không có trong mạng Zigbee", "zámek neodpověděl": "khóa không phản hồi"},
    "zh": {"Zigbee": "Zigbee", "Zigbee čidla, zásuvky, světla a ovladače všech výrobců přes Zigbee2MQTT. Potřebuje Zigbee adaptér a běžící Zigbee2MQTT.": "通过 Zigbee2MQTT 连接的各厂商 Zigbee 传感器、插座、灯和遥控器。需要 Zigbee 适配器和正在运行的 Zigbee2MQTT。", "Základní téma Zigbee2MQTT": "Zigbee2MQTT 的基础主题", "Měň jen tehdy, když ho máš jiné i v nastavení Zigbee2MQTT.": "仅当 Zigbee2MQTT 设置中也不同时才更改。", "Resetuji světlo podle sériového čísla…": "正在按序列号重置灯…", "Jen Philips Hue: 6 znaků ze světla (0–9 a A–F), víc čísel odděl mezerou. Světlo musí mít proud a být blízko Zigbee adaptéru. Odpojí se od Hue Bridge. Ostatní Zigbee zařízení asi půl minuty neodpovídají.": "仅限 Philips Hue：灯上的 6 个字符（0–9 和 A–F），多个号码用空格分隔。灯必须通电并靠近 Zigbee 适配器。它会与 Hue Bridge 断开。其他 Zigbee 设备约半分钟内不会响应。", "Zigbee2MQTT neodpověděl": "Zigbee2MQTT 没有响应", "chyba": "错误", "reset už probíhá, chvíli počkej": "重置已在进行，请稍候", "sériové číslo má 6 znaků, jen 0–9 a A–F": "序列号为 6 个字符，只能是 0–9 和 A–F", "světlo není v síti Zigbee": "灯不在 Zigbee 网络中", "světlo neodpovědělo, možná je bez proudu": "灯没有响应，可能没有通电", "zásuvka není v síti Zigbee": "插座不在 Zigbee 网络中", "zásuvka neodpověděla": "插座没有响应", "zařízení není v síti Zigbee": "设备不在 Zigbee 网络中", "zámek neodpověděl": "门锁没有响应"}
  }
}
*/
"use strict";

const FIELD = ["property", "name", "label", "type", "unit", "value_min", "value_max", "value_step", "values", "value_on", "value_off", "description"];
const SPEED = 130;           // brightness steps (of 254) per second while a button is held
const TIMER = "hc_timer";    // where Zigbee2MQTT puts the countdown of a plug
const pending = new Map();   // transaction -> resolve
const waiting = new Set();   // {name, on, resolve}: a plug is to report its new state
let saved = null;            // resolve of a running backup
let known = null;            // names from bridge/devices; null = the list has not come yet
let early = new Map();       // values that came before it
let devices = [], options = {}, plugs = new Map();  // plugs: ieee (and ":state_l1" of a relay with more channels) -> {name, topic, prop, on, off, model}
let base = "", lights = new Map();  // lights: ieee -> {name, on, off, max, mired: [min, max] | null}
const timers = new Map();    // name of a plug -> the last countdown it reported (tenths of a second)
const noTimer = new Set();   // plugs that cannot switch themselves off
const asked = new Set();     // lights and plugs asked for their state (Zigbee2MQTT does not repeat it after our restart)
let remotes = new Map();     // ieee -> {name, buttons: action -> button}
let gates = new Map();       // ieee -> {name, open, close, stop, moving: {state, until}}: everything Zigbee2MQTT calls a cover
// the same devices as blinds, without what says it is a garage door or a gate: the backend offers one of the two, the administrator decides
let covers = new Map();      // ieee (and ":state_left" of a module for more blinds) -> {name, topic, model, state, position, tilt, stop, moving}
let locks = new Map();       // ieee -> {name, lock, unlock}
let valves = new Map();      // ieee -> {name, model, prop, min, max, step, mode, manual, preset, now}: heads of radiators and thermostats
const MEASURES = {contact: "contact", smoke: "smoke", carbon_monoxide: "carbon_monoxide", co2: "co2", no2: "no2", co: "co", co_ppm: "co",
  carbon_monoxide_value: "co", pm25: "pm25", voc: "voc", water_leak: "leak", soil_moisture: "soil"};
const lit = new Set();       // {name, resolve}: a light is to report its new state
let join = {on: false, end: 0}, version = "";
let reset = {busy: false, error: ""};  // lights being reset by their serial numbers
let arrived = null;          // ieee -> state of its interview, for devices that come during a reset and just after it

// what the buttons of remotes do. Philips dimmers send "press" at once, then "hold" again and again while held.
const DIMMER = {up_press: "up", down_press: "down", up_hold: "up_hold", down_hold: "down_hold", up_hold_release: "release", down_hold_release: "release"};
const HOW = {click: "single|click|short_release|press_release|initial_press|press|tap|pressed|short", double: "double|double_press|double_click", triple: "triple|tripple|triple_press",
  hold: "single_long|long_press|hold|long|held", release: "hold_release|long_release|release|released|hold_stop"};
const WORDS = Object.entries(HOW).flatMap(([g, l]) => l.split("|").map(w => [w, g])).sort((a, b) => b[0].length - a[0].length);
const SAME = {brightness_step_up: ["up", "click"], brightness_step_down: ["down", "click"], brightness_up: ["up", "click"], brightness_down: ["down", "click"],
  brightness_move_up: ["up", "hold"], brightness_move_down: ["down", "hold"], brightness_stop: ["up", "release"], toggle: ["power", "click"]};

/** What any remote says, as [key, gesture]: "1_double", "button_2_hold", "double_left", "arrow_left_click", "on", "single" … */
function heardAs(a) {
  if (Object.hasOwn(SAME, a)) return SAME[a];
  if (/^(double|triple)_long$|quadruple|quintuple|many/.test(a)) return null;
  const turn = a.match(/rotate.*?(left|right|stop)/);
  if (turn || /rotat/.test(a)) return turn && turn[1] !== "stop" ? ["turn_" + turn[1], "click"] : null;
  const name = k => k.replace(/^button[_-]?|[_-]?button$|^arrow_|^dial_|^brightness_/g, "").replace(/^toggle$/, "power") || "main";
  for (const [w, g] of WORDS) {
    if (a === w) return ["main", g];
    if (a.endsWith("_" + w) || a.endsWith("-" + w)) return [name(a.slice(0, -w.length - 1)), g];
    if (a.startsWith(w + "_")) return [name(a.slice(w.length + 1)), g];
  }
  return /^[a-z0-9_-]{1,30}$/i.test(a) && !/rotate|slide|shake|flip|fall|wake|drop|vibrat|tilt|hue_|color|recall_\*|^\*/i.test(a) ? [name(a), "click"] : null;
}

/** action -> [key, gesture] of one remote. Some say "press" at once and "press_release" when it was not held: only the second one is a click. */
function gestures(def) {
  const e = (def.exposes || []).find(e => e && e.property === "action"), out = new Map(), by = {};
  for (const a of (e && e.values) || []) { const x = typeof a === "string" ? heardAs(a) : null; if (x) { out.set(a, x); (by[x.join()] = by[x.join()] || []).push(a); } }
  for (const l of Object.values(by)) if (l.length > 1) {
    const best = l.find(a => /press_release|short_release/.test(a)) || l.find(a => /hold_release|long_release/.test(a)) || l[0];
    if (/click$/.test(out.get(best).join()) && !/^turn_/.test(out.get(best)[0])) for (const a of l) if (a !== best) out.delete(a);
  }
  // one key for on and off in the second generation of Philips, its last one (Hue) says "off"
  if (/^929002398602$|^RWL022/.test(def.model || "")) for (const x of out.values()) x[0] = {on: "power", off: "white"}[x[0]] || x[0];
  return out.size ? out : null;
}
function keysOf(g) {
  const out = new Map(), stops = [...g.keys()].includes("brightness_stop");
  for (const [k, how] of g.values()) out.set(k, [...new Set([...(out.get(k) || []), how])]);
  for (const k of ["up", "down"]) if (stops && out.has(k) && !out.get(k).includes("release")) out.get(k).push("release");
  return [...out].filter(([, l]) => l.some(x => x !== "release")).map(([id, l]) => ({id, gestures: l}));
}
function buttons(def) {
  const e = (def.exposes || []).find(e => e && e.property === "action"), has = a => e && (e.values || []).includes(a);
  // a small one with a single button: one to three presses or a long one
  const few = {single: "one", double: "two", triple: "three", single_long: "long", long: "long", hold: "long", long_press: "long"};
  if (has("single") && !has("on_press")) return Object.fromEntries(Object.entries(few).filter(([a]) => has(a)));
  if (!has("on_press") || !has("up_press") || !has("down_press")) return null;
  // the second generation has one button for on and off, its last button (Hue) says "off"; holding these two does nothing
  return {...DIMMER, ...(/^929002398602$|^RWL022/.test(def.model || "") ? {on_press_release: "power", off_press_release: "white"} : {on_press: "on", off_press: "off"})};
}

// settable values of a device (Zigbee2MQTT "exposes") as a flat list
function settable(exposes, needAccess) {
  const out = [];
  for (const e of exposes || []) {
    if (!e || typeof e !== "object") continue;
    if (e.features && e.features.length) { out.push(...settable(e.features, needAccess)); continue; }
    if (!["numeric", "binary", "enum"].includes(e.type) || !e.property || (needAccess && !(e.access & 2))) continue;
    out.push(Object.fromEntries(FIELD.filter(k => k in e).map(k => [k, e[k]])));
  }
  return out;
}

// values under the names of the backend; NO2 in µg/m³ (1 ppb = 1.88 at 25 °C)
const no2 = new Map();       // name -> what its number is multiplied by
function measured(name, data) {
  const out = {...data};
  for (const [k, to] of Object.entries(MEASURES)) if (k !== to && ["number", "boolean"].includes(typeof data[k])) out[to] = data[k];
  if (typeof out.no2 === "number" && no2.has(name)) out.no2 = Math.round(out.no2 * no2.get(name) * 10) / 10;
  return out;
}

function announce() {
  no2.clear();
  for (const d of devices) {
    const e = ((d.definition || {}).exposes || []).find(e => e && e.property === "no2"), k = e && {ppb: 1.88, ppm: 1880, "mg/m³": 1000}[e.unit];
    if (k) no2.set(d.friendly_name, k);
  }
  hc.sensors.replace(devices.map(d => {
    const def = d.definition || {};
    return {name: d.friendly_name, uid: d.ieee_address, motion: (def.exposes || []).some(e => e && e.type === "binary" && e.property === "occupancy"),
      measures: (def.exposes || []).map(e => e && Object.hasOwn(MEASURES, e.property) ? MEASURES[e.property] : "").filter(Boolean), model: def.model || d.model_id, vendor: def.vendor || d.manufacturer, description: def.description,
      features: settable(def.exposes, true), options: settable(def.options, false), option_values: options[d.ieee_address] || {}};
  }));
  plugs = new Map();
  for (const d of devices) {
    const def = d.definition || {}, all = (def.exposes || []).filter(e => e && e.type === "switch");
    for (const sw of all) {
      const st = (sw.features || []).find(f => /^state(_\w+)?$/.test(f.property || ""));
      if (!st) continue;
      const one = st.property === "state";
      plugs.set(one ? d.ieee_address : `${d.ieee_address}:${st.property}`, {name: one ? d.friendly_name : `${d.friendly_name} ${st.property.slice(6)}`,
        topic: d.friendly_name, prop: st.property, on: st.value_on ?? "ON", off: st.value_off ?? "OFF", model: def.model || ""});
    }
  }
  lights = new Map();
  for (const d of devices) {
    const e = ((d.definition || {}).exposes || []).find(e => e && e.type === "light"), f = p => e && (e.features || []).find(x => x.property === p);
    const st = f("state"), br = f("brightness"), ct = f("color_temp");
    if (st) lights.set(d.ieee_address, {name: d.friendly_name, on: st.value_on ?? "ON", off: st.value_off ?? "OFF", model: d.definition.model || "",
      max: br ? br.value_max || 254 : 0, mired: ct && ct.value_min > 0 && ct.value_max > ct.value_min ? [ct.value_min, ct.value_max] : null});
  }
  hc.lights.replace([...lights].map(([uid, l]) => ({uid, name: l.name, model: l.model, brightness: l.max > 0,
    temp: l.mired && {min: Math.ceil(1e6 / l.mired[1]), max: Math.floor(1e6 / l.mired[0])}})));
  for (const [uid, l] of lights) if (!asked.has(uid)) {
    asked.add(uid);
    hc.mqtt.publish(`${base}/${l.name}/get`, {state: "", ...(l.max && {brightness: ""}), ...(l.mired && {color_temp: ""})}).catch(() => asked.delete(uid));
  }
  const was = gates;
  gates = new Map(); locks = new Map();
  for (const d of devices) {
    const ex = (d.definition || {}).exposes || [], find = type => ex.find(e => e && e.type === type);
    const c = find("cover"), cs = c && (c.features || []).find(f => f.property === "state");
    if (cs) gates.set(d.ieee_address, {name: d.friendly_name, model: d.definition.model || "", garage: /garage|gate/i.test(d.definition.description || ""),
      stop: (cs.values || []).includes("STOP"), moving: (was.get(d.ieee_address) || {}).moving || null});
    const l = find("lock"), ls = l && (l.features || []).find(f => f.property === "state");
    if (ls) locks.set(d.ieee_address, {name: d.friendly_name, model: d.definition.model || "", lock: ls.value_on ?? "LOCK", unlock: ls.value_off ?? "UNLOCK"});
  }
  const were = covers;
  covers = new Map();
  for (const d of devices) {
    const def = d.definition || {}, all = (def.exposes || []).filter(e => e && e.type === "cover");
    if (/garage|gate|barrier/i.test(def.description || "")) continue;
    for (const c of all) {
      const f = (name, set) => (c.features || []).find(x => (x.name === name || String(x.property || "").split("_")[0] === name) && (!set || x.access === undefined || x.access & 2));
      const st = f("state"), pos = f("position", true), tilt = f("tilt", true);
      if (!st || !st.property) continue;
      const one = st.property === "state", uid = one ? d.ieee_address : `${d.ieee_address}:${st.property}`;
      covers.set(uid, {name: one ? d.friendly_name : `${d.friendly_name} ${st.property.slice(6)}`, topic: d.friendly_name, model: def.model || "", state: st.property,
        position: pos ? pos.property : null, tilt: tilt ? tilt.property : null, shows: (f("position") || {}).property, stop: (st.values || []).includes("STOP"),
        moving: (were.get(uid) || {}).moving || null});
    }
  }
  hc.things.replace("cover", [...covers].map(([uid, c]) => ({uid, name: c.name, model: c.model,
    can: ["open", "close", ...(c.stop ? ["stop"] : []), ...(c.position ? ["position"] : []), ...(c.tilt ? ["tilt"] : [])]})));
  for (const [uid, c] of covers) if (c.state !== "state" && !asked.has(uid)) {  // the others are asked as gates below
    asked.add(uid);
    hc.mqtt.publish(`${base}/${c.topic}/get`, {[c.state]: ""}).catch(() => asked.delete(uid));
  }
  hc.gates.replace([...gates].map(([uid, g]) => ({uid, name: g.name, model: g.model, garage: g.garage, stop: g.stop})));
  hc.locks.replace([...locks].map(([uid, l]) => ({uid, name: l.name, model: l.model})));
  for (const [uid, x] of [...gates, ...locks]) if (!asked.has(uid)) {
    asked.add(uid);
    hc.mqtt.publish(`${base}/${x.name}/get`, {state: ""}).catch(() => asked.delete(uid));
  }
  const old = valves;
  valves = new Map(devices.map(d => [d.ieee_address, valve(d)]).filter(([, v]) => v));
  for (const [uid, v] of valves) if (old.has(uid)) v.now = old.get(uid).now;
  hc.things.replace("valve", [...valves].map(([uid, v]) => ({uid, name: v.name, model: v.model, can: ["target"], min: v.min, max: v.max, step: v.step})));
  for (const [uid, v] of valves) if (!asked.has(uid)) {  // one that sleeps answers when it wakes up
    asked.add(uid);
    hc.mqtt.publish(`${base}/${v.name}/get`, {[v.prop]: "", local_temperature: ""}).catch(() => asked.delete(uid));
  }
  remotes = new Map();
  for (const d of devices) {
    const g = hc.remotes.event && gestures(d.definition || {}), b = g ? {} : buttons(d.definition || {});
    if (g || b) remotes.set(d.ieee_address, {name: d.friendly_name, model: d.definition.model, buttons: b, gestures: g, held: ""});
  }
  hc.remotes.replace([...remotes].map(([uid, r]) => r.gestures ? {uid, name: r.name, model: r.model, keys: keysOf(r.gestures)} : ({uid, name: r.name, model: r.model, buttons: [...new Set(Object.values(r.buttons))].filter(b => !/_hold$|^release$/.test(b))})));
  hc.plugs.replace([...plugs].map(([uid, p]) => ({uid, name: p.name, model: p.model})));
  for (const [uid, p] of plugs) if (!asked.has(uid)) {
    asked.add(uid);
    hc.mqtt.publish(`${base}/${p.topic}/get`, {[p.prop]: ""}).catch(() => asked.delete(uid));
  }
}

// what a light reports: brightness in %, white in K
function lightValues(name, data) {
  for (const [uid, l] of lights) if (l.name === name) {
    const v = {};
    if (typeof data.state === "string") v.on = data.state === l.on;
    if (typeof data.brightness === "number") v.brightness = Math.max(1, Math.round(data.brightness / (l.max || 254) * 100));
    if (data.color_temp > 0) v.temp = Math.round(1e6 / data.color_temp);
    if (Object.keys(v).length) { hc.lights.update(uid, {...v, online: true}); for (const w of [...lit]) if (w.name === name) w.resolve(true); }
  }
}

function plugValues(name, data) {
  if (data[TIMER] && typeof data[TIMER].onTime === "number") timers.set(name, data[TIMER].onTime);
  for (const [uid, p] of plugs) if (p.topic === name && (data[p.prop] === p.on || data[p.prop] === p.off)) hc.plugs.update(uid, {on: data[p.prop] === p.on, online: true, ...(typeof data.battery === "number" && {battery: data.battery})});
}

// Switches a plug on so that it goes off by itself; true only when its countdown really runs (Zigbee2MQTT does not say
// whether the firmware can do it). Zigbee2MQTT repeats the last known values, so only a changed countdown counts.
async function timedOn(ctx, p, minutes) {
  const topic = `${ctx.settings.topic}/${p.name}`, before = timers.get(p.name);
  // not always the same time, so that the new countdown differs from the last one
  await hc.mqtt.publish(`${topic}/set`, {state: p.on, on_time: minutes * 60 - hc.random(1)[0] % 100, off_wait_time: 0});
  for (let i = 0; i < 2; i++) {
    await hc.mqtt.publish(`${topic}/set`, {read: {cluster: "genOnOff", attributes: ["onTime"], state_property: TIMER}});
    for (let n = 0; n < 16; n++) {
      await hc.sleep(250);
      const left = timers.get(p.name);
      if (left === 0) return null;
      if (left !== undefined && left !== before) {
        if (left > minutes * 600) return null;  // 0xffff = no countdown
        await hc.mqtt.publish(`${topic}/get`, {state: ""});
        return Math.floor(left / 10);
      }
    }
  }
  return null;
}

// A gate: position 0 = closed, 100 = open. Some say they are moving, the others are believed to be on their way after a command
// until they get there.
function gateValues(name, data) {
  for (const [uid, g] of gates) if (g.name === name) hc.gates.update(uid, moved(g, data, "state", "position"));
  for (const [uid, c] of covers) if (c.topic === name) {
    const v = moved(c, data, c.state, c.shows), side = c.state.slice(5);
    if (c.tilt && typeof data[c.tilt] === "number") v.tilt = data[c.tilt];
    if (side && !(c.state in data) && !(c.shows in data) && !(`moving${side}` in data)) continue;  // it was about the other blind
    hc.things.update("cover", uid, v);
  }
}
function moved(g, data, state, position) {
  const v = {online: true}, pos = typeof data[position] === "number" ? data[position] : null;
  if (pos != null) v.position = pos;
  if (typeof data.battery === "number") v.battery = data.battery;
  const says = {UP: "opening", OPENING: "opening", DOWN: "closing", CLOSING: "closing"}[String(data["moving" + state.slice(5)] || data.moving || data.motor_state || "").toUpperCase()];
  const rest = pos != null ? (pos > 0 ? "open" : "closed") : data[state] === "OPEN" ? "open" : data[state] === "CLOSE" ? "closed" : null;
  const goes = g.moving && g.moving.until > Date.now() ? g.moving.state : null;
  const there = goes === "opening" ? (pos != null ? pos >= 95 : rest === "open") : goes === "closing" ? rest === "closed" : true;
  if (says) v.state = says;
  else if (goes && !there) v.state = goes;
  else if (rest) { v.state = rest; g.moving = null; }
  return v;
}

function lockValues(name, data) {
  for (const [uid, l] of locks) if (l.name === name) {
    const v = {online: true};
    if (data.state === l.lock || data.state === l.unlock) v.locked = data.state === l.lock;
    if (data.lock_state === "not_fully_locked") v.locked = false;
    if (typeof data.battery === "number") v.battery = data.battery;
    if (typeof data.contact === "boolean") v.door = !data.contact;
    hc.locks.update(uid, v);
  }
}

// What heats only: an air conditioner is "climate", too, but it can cool.
function valve(d) {
  const ex = ((d.definition || {}).exposes || []).filter(Boolean), c = ex.find(e => e.type === "climate"), f = p => c && (c.features || []).find(x => x.property === p);
  const t = f("occupied_heating_setpoint") || f("current_heating_setpoint"), mode = f("system_mode"), preset = f("preset") || ex.find(e => e.property === "preset");
  if (!t || f("occupied_cooling_setpoint") || mode && (mode.values || []).some(v => /cool|dry|fan/.test(v))) return null;
  return {name: d.friendly_name, model: d.definition.model || "", prop: t.property, min: t.value_min, max: t.value_max, step: t.value_step,
    mode: !!mode && (mode.values || []).includes("heat"), manual: !!preset && (preset.values || []).includes("manual"), now: {}};
}

function valveValues(name, data) {
  for (const [uid, x] of valves) if (x.name === name) {
    const v = {}, num = k => typeof data[k] === "number";
    for (const k of ["system_mode", "preset"]) if (k in data) x.now[k] = data[k];
    if (num("local_temperature")) v.temp = data.local_temperature;
    if (num(x.prop)) v.target = data[x.prop];
    if (num("battery")) v.battery = data.battery;
    const open = ["pi_heating_demand", "valve_position", "position"].find(num);
    if (open) v.position = Math.max(0, Math.min(100, data[open]));
    if (typeof data.running_state === "string") v.heats = data.running_state === "heat";
    if (x.now.system_mode === "off") v.heats = false;
    if (Object.keys(v).length) hc.things.update("valve", uid, v);
  }
}

function pressed(name, action) {
  for (const [uid, r] of remotes) if (r.name === name) {
    if (r.gestures) {
      const x = r.gestures.get(action), held = x && x[1] === "hold" ? action : "";
      if (!x || held && r.held === held) return;  // a repeated "hold" says nothing new
      r.held = held;
      hc.remotes.event(uid, x[0], x[1]);
      return;
    }
    const b = Object.hasOwn(r.buttons, action) ? r.buttons[action] : null;
    if (!b || b.endsWith("_hold") && r.held === b) return;  // a repeated "hold" says nothing new
    r.held = b.endsWith("_hold") ? b : "";
    hc.remotes.press(uid, b);
  }
}

function heard(name, data) {
  hc.sensors.update(name, measured(name, data));
  for (const f of [lightValues, plugValues, gateValues, lockValues, valveValues]) f(name, data);
}

function pairing() {
  hc.pairing.status({version, until: join.on ? join.end : 0, busy: reset.busy ? "Resetuji světlo podle sériového čísla…" : "", error: reset.error,
    // Zigbee2MQTT can do it from 2.7
    serial: atLeast(version, 2, 7) ? "Jen Philips Hue: 6 znaků ze světla (0–9 a A–F), víc čísel odděl mezerou. Světlo musí mít proud a být blízko Zigbee adaptéru. Odpojí se od Hue Bridge. Ostatní Zigbee zařízení asi půl minuty neodpovídají." : ""});
}

// Zigbee2MQTT says the reset is done a moment before the adapter is back on its channel, until then it refuses everything
async function permitAfterReset(ctx) {
  for (let i = 0; ; i++) {
    await hc.sleep(2000);
    try { return await permit(ctx, 254); } catch (e) { if (i === 4) throw e; }
  }
}

// A light that came while the adapter was still going through the other channels could not be read, and Zigbee2MQTT does not
// try again by itself.
async function readArrived(ctx, mine) {
  const tries = new Map();
  for (let i = 0; i < 20 && arrived === mine; i++) {
    for (const [ieee, status] of [...mine]) {
      const n = tries.get(ieee) || 0;
      if (status !== "failed" || n >= 3) continue;
      tries.set(ieee, n + 1);
      try { await request(ctx, "device/interview", {id: ieee}, 60); } catch (e) { /* its event tells how it ended */ }
    }
    await hc.sleep(3000);
  }
  if (arrived === mine) arrived = null;
}

function atLeast(v, major, minor) {
  const [a, b] = String(v).split(".").map(Number);
  return a > major || a === major && b >= minor;
}

async function permit(ctx, seconds) {
  await request(ctx, "permit_join", {time: seconds, value: seconds > 0});
  join = {on: seconds > 0, end: Date.now() + seconds * 1000};
}

function bridge(sub, data) {
  if (sub === "state") hc.status(data && (data.state || data) === "online", "");
  else if (sub === "devices") {
    devices = (data || []).filter(d => d.type !== "Coordinator" && d.friendly_name);
    hc.status(true, "");
    known = new Set(devices.map(d => d.friendly_name));
    announce();
    for (const [name, v] of early) if (known.has(name)) heard(name, v);
    early.clear();
  } else if (sub === "info" && data) {
    hc.status(true, "");
    version = data.version || "";
    // 2.x says when pairing ends (ms), 1.x how many seconds are left
    join = {on: !!data.permit_join, end: data.permit_join_end || Date.now() + (data.permit_join_timeout || 1) * 1000};
    pairing();
    options = (data.config || {}).devices || {};
    if (known) announce();
  } else if (sub === "response/backup" && data && saved) {
    saved(data);
  } else if (sub.startsWith("response/") && data && pending.has(data.transaction)) {
    pending.get(data.transaction)(data);
  } else if (sub === "event" && data && data.data) {
    const d = data.data, def = d.definition || {};
    if (arrived && d.ieee_address && (data.type === "device_joined" || data.type === "device_interview")) arrived.set(d.ieee_address, d.status || "joined");
    hc.pairing.event({type: data.type, name: d.friendly_name, uid: d.ieee_address, status: d.status, model: def.model, vendor: def.vendor, description: def.description});
  }
}

async function request(ctx, path, payload, seconds = 15) {
  const transaction = hc.toHex(hc.random(6));
  const answer = new Promise(r => pending.set(transaction, r));
  try {
    await hc.mqtt.publish(`${ctx.settings.topic}/bridge/request/${path}`, {...payload, transaction});
    let r;
    for (let left = seconds; left > 0 && !r; left -= 30) r = await Promise.race([answer, hc.sleep(Math.min(left, 30) * 1000)]);  // one sleep is 30 s at most
    if (!r) throw new Error("Zigbee2MQTT neodpověděl");
    if (r.status !== "ok") throw new Error("Zigbee2MQTT: " + (r.error || "chyba"));
    return r.data || {};
  } finally { pending.delete(transaction); }
}

definePlugin({
  mqtt: {
    message(ctx, topic, payload, info) {
      const sub = topic.slice(ctx.settings.topic.length + 1);
      let data;
      base = ctx.settings.topic;
      try { data = JSON.parse(payload); } catch (e) { data = payload; }
      if (sub.startsWith("bridge/")) return bridge(sub.slice(7), data);
      if (sub.endsWith("/availability")) {  // reported only when it is switched on in Zigbee2MQTT
        const online = (data && data.state || data) === "online";
        for (const [uid, l] of lights) if (sub === l.name + "/availability") hc.lights.update(uid, {online});
        for (const [uid, p] of plugs) if (sub === p.topic + "/availability") hc.plugs.update(uid, {online});
        for (const [uid, g] of gates) if (sub === g.name + "/availability") hc.gates.update(uid, {online});
        for (const [uid, c] of covers) if (sub === c.topic + "/availability") hc.things.update("cover", uid, {online});
        for (const [uid, l] of locks) if (sub === l.name + "/availability") hc.locks.update(uid, {online});
        for (const [uid, v] of valves) if (sub === v.name + "/availability") hc.things.update("valve", uid, {online});
        return;
      }
      if (/\/(set|get)$/.test(sub) || !data || typeof data !== "object" || Array.isArray(data)) return;
      if (!known) { if (early.size < 500) early.set(sub, {...early.get(sub), ...data}); return; }
      if (known.has(sub)) heard(sub, data);
      if (typeof data.action === "string" && !(info && info.retained)) pressed(sub, data.action);  // an old press must not repeat after our restart
      for (const w of [...waiting]) if (w.name === sub && data[w.prop || "state"] === w.value) w.resolve(true);
    },
  },
  backup: {
    // the data directory of Zigbee2MQTT as a zip in Base64
    async create(ctx) {
      const answer = new Promise(r => { saved = r; });
      try {
        await hc.mqtt.publish(`${ctx.settings.topic}/bridge/request/backup`, "");
        const r = await Promise.race([answer, hc.sleep(25000)]);
        if (!r) throw new Error("Zigbee2MQTT neodpověděl");
        if (r.status !== "ok" || !r.data || !r.data.zip) throw new Error("Zigbee2MQTT: " + (r.error || "chyba"));
        return r.data.zip;
      } finally { saved = null; }
    },
  },
  pairing: {
    async start(ctx, seconds) {
      await permit(ctx, seconds);
      reset.error = "";
      pairing();
    },
    // resets Philips Hue lights that belong to another network, then lets them in; goes on after the function ends
    async serial(ctx, list) {
      if (reset.busy) throw new Error("reset už probíhá, chvíli počkej");
      if (!list.every(s => /^[0-9a-f]{6}$/i.test(s))) throw new Error("sériové číslo má 6 znaků, jen 0–9 a A–F");
      reset = {busy: true, error: ""};
      const mine = arrived = new Map();
      pairing();
      (async () => {
        try {  // Zigbee2MQTT tries all 16 channels, a second or more each; it does not learn whether a light heard it
          await request(ctx, "action", {action: "philips_hue_factory_reset", params: {serial_numbers: list.map(s => s.toUpperCase())}}, 90);
          await permitAfterReset(ctx);
          reset = {busy: false, error: ""};
        } catch (e) { reset = {busy: false, error: e.message}; }
        pairing();
        await readArrived(ctx, mine);
      })();
    },
  },
  sensor: {
    set: (ctx, name, property, value) => hc.mqtt.publish(`${ctx.settings.topic}/${name}/set`, {[property]: value}),
    option: async (ctx, name, property, value) => { await request(ctx, "device/options", {id: name, options: {[property]: value}}); },
    rename: async (ctx, from, to) => { await request(ctx, "device/rename", {from, to, homeassistant_rename: false}); },
    remove: async (ctx, name, force) => { await request(ctx, "device/remove", {id: name, force}, 30); },
  },
  light: {
    // 1 = brighter, -1 = darker, 0 = stop; the light does it by itself, at the end it is asked where it stopped
    async move(ctx, direction) {
      const l = lights.get(ctx.device.uid);
      if (!l) throw new Error("světlo není v síti Zigbee");
      await hc.mqtt.publish(`${ctx.settings.topic}/${l.name}/set`, {brightness_move: Math.sign(direction) * SPEED});
      if (!direction) await hc.mqtt.publish(`${ctx.settings.topic}/${l.name}/get`, {brightness: ""});
    },
    async set(ctx, cmd) {
      const l = lights.get(ctx.device.uid);
      if (!l) throw new Error("světlo není v síti Zigbee");
      const [lo, hi] = l.mired || [153, 500], msg = {};
      if (cmd.on != null) msg.state = cmd.on ? l.on : l.off;
      if (cmd.on !== false && cmd.brightness) msg.brightness = Math.max(1, Math.round(cmd.brightness / 100 * (l.max || 254)));
      if (cmd.on !== false && cmd.temp) msg.color_temp = Math.max(lo, Math.min(hi, Math.round(1e6 / cmd.temp)));
      const w = {name: l.name};
      const done = new Promise(r => { w.resolve = r; });
      lit.add(w);
      try {
        await hc.mqtt.publish(`${ctx.settings.topic}/${l.name}/set`, msg);
        if (!await Promise.race([done, hc.sleep(10000)])) {
          hc.lights.update(ctx.device.uid, {online: false});  // until it reports something again
          throw new Error("světlo neodpovědělo, možná je bez proudu");
        }
      } finally { lit.delete(w); }
    },
  },
  gate: {
    async set(ctx, action) {
      const g = gates.get(ctx.device.uid);
      if (!g) throw new Error("zařízení není v síti Zigbee");
      g.moving = action === "stop" ? null : {state: action === "open" ? "opening" : "closing", until: Date.now() + 90000};
      await hc.mqtt.publish(`${ctx.settings.topic}/${g.name}/set`, {state: action.toUpperCase()});
    },
  },
  cover: {
    // a battery one hears it when it wakes up, so no answer is waited for
    async set(ctx, action, value) {
      const c = covers.get(ctx.device.uid);
      if (!c) throw new Error("zařízení není v síti Zigbee");
      const way = {open: "opening", close: "closing"}[action];
      if (action !== "tilt") c.moving = way ? {state: way, until: Date.now() + 90000} : null;
      await hc.mqtt.publish(`${ctx.settings.topic}/${c.topic}/set`, action === "position" ? {[c.position]: value} : action === "tilt" ? {[c.tilt]: value} : {[c.state]: action.toUpperCase()});
    },
  },
  lock: {
    async set(ctx, action) {
      const l = locks.get(ctx.device.uid);
      if (!l) throw new Error("zařízení není v síti Zigbee");
      const w = {name: l.name, value: action === "lock" ? l.lock : l.unlock};
      const done = new Promise(r => { w.resolve = r; });
      waiting.add(w);
      try {
        await hc.mqtt.publish(`${ctx.settings.topic}/${l.name}/set`, {state: w.value});
        if (!await Promise.race([done, hc.sleep(20000)])) throw new Error("zámek neodpověděl");
      } finally { waiting.delete(w); }
    },
  },
  valve: {
    // no answer is waited for: a head of a radiator sleeps and hears it when it wakes up
    async set(ctx, action, value) {
      const v = valves.get(ctx.device.uid);
      if (!v) throw new Error("zařízení není v síti Zigbee");
      // its own timetable would change the temperature back
      const first = {...(v.mode && v.now.system_mode !== "heat" && {system_mode: "heat"}), ...(v.manual && v.now.preset !== "manual" && {preset: "manual"})};
      if (Object.keys(first).length) await hc.mqtt.publish(`${ctx.settings.topic}/${v.name}/set`, first);
      await hc.mqtt.publish(`${ctx.settings.topic}/${v.name}/set`, {[v.prop]: value});
    },
  },
  plug: {
    // auto_off: minutes after which the plug must switch itself off when it hears nothing more, null = never
    async set(ctx, on, o) {
      const p = plugs.get(ctx.device.uid), minutes = on && o && o.auto_off || 0;
      if (!p) throw new Error("zásuvka není v síti Zigbee");
      if (minutes && p.prop === "state" && !noTimer.has(ctx.device.uid)) {
        const remain = await timedOn(ctx, p, minutes);
        if (remain) return {on, auto_off: true, remain, model: p.model, name: p.name};
      }
      const w = {name: p.topic, prop: p.prop, value: on ? p.on : p.off};
      const done = new Promise(r => { w.resolve = r; });
      waiting.add(w);
      try {
        await hc.mqtt.publish(`${ctx.settings.topic}/${p.topic}/set`, {[p.prop]: w.value});
        if (!await Promise.race([done, hc.sleep(10000)])) throw new Error("zásuvka neodpověděla");
      } finally { waiting.delete(w); }
      if (minutes) noTimer.add(ctx.device.uid);  // it answers, so only the countdown is missing
      return {on, auto_off: false, model: p.model, name: p.name};
    },
  },
});
