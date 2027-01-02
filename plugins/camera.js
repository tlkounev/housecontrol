/* housecontrol-plugin
{
  "api": 1,
  "id": "camera",
  "name": "Kamery",
  "version": "1.1.0",
  "author": "tlkounev",
  "description": "Kamery a videozvonky v domácí síti, které umí RTSP nebo ONVIF – to je většina značek. Obraz jde z kamery rovnou do Housecontrolu a nikam jinam.",
  "kinds": [
    "camera"
  ],
  "events": true,
  "device_ports": [
    80,
    443,
    554,
    2020,
    5000,
    8000,
    8080,
    8443,
    8554,
    8899
  ],
  "internet_hosts": [],
  "device": [
    {
      "key": "host",
      "label": "Adresa kamery",
      "type": "host",
      "hint": "IP adresa v domácí síti. V routeru jí nastav pevnou."
    },
    {
      "key": "user",
      "label": "Jméno",
      "type": "text",
      "required": false,
      "hint": "Účet pro RTSP nebo ONVIF. U některých kamer se zakládá v jejich aplikaci a je jiný než účet k aplikaci."
    },
    {
      "key": "password",
      "label": "Heslo",
      "type": "secret",
      "required": false
    },
    {
      "key": "quality",
      "label": "Kvalita",
      "type": "choice",
      "options": {
        "middle": "Střední (doporučená)",
        "best": "Nejlepší",
        "small": "Nejmenší, pro pomalé připojení"
      },
      "default": "middle"
    },
    {
      "key": "stream",
      "label": "Adresa živého obrazu",
      "type": "text",
      "required": false,
      "hint": "Nemusíš vyplňovat, kamera s ONVIF ji řekne sama. Jinak třeba rtsp://192.168.1.60:554/stream1, najdeš ji v návodu kamery."
    },
    {
      "key": "snapshot",
      "label": "Adresa jednoho obrázku",
      "type": "text",
      "required": false,
      "hint": "Nemusíš vyplňovat. Adresa http, na které kamera vrací obrázek JPEG."
    },
    {
      "key": "input",
      "label": "Zvoní přes vstup kamery",
      "type": "bool",
      "hint": "Zapni, když je tlačítko zvonku zapojené do vstupu kamery. Zvonky s ONVIF jinak zvoní samy."
    }
  ],
  "i18n": {
    "ar": {"Kamery": "الكاميرات", "Kamery a videozvonky v domácí síti, které umí RTSP nebo ONVIF – to je většina značek. Obraz jde z kamery rovnou do Housecontrolu a nikam jinam.": "كاميرات وأجراس مرئية في الشبكة المنزلية تدعم RTSP أو ONVIF، أي معظم العلامات. تنتقل الصورة من الكاميرا مباشرة إلى Housecontrol ولا تذهب إلى أي مكان آخر.", "Adresa kamery": "عنوان الكاميرا", "IP adresa v domácí síti. V routeru jí nastav pevnou.": "عنوان IP في الشبكة المنزلية. خصص لها عنوانًا ثابتًا في الراوتر.", "Jméno": "الاسم", "Účet pro RTSP nebo ONVIF. U některých kamer se zakládá v jejich aplikaci a je jiný než účet k aplikaci.": "حساب RTSP أو ONVIF. في بعض الكاميرات يُنشأ في تطبيقها ويختلف عن حساب التطبيق.", "Heslo": "كلمة المرور", "Adresa živého obrazu": "عنوان الصورة المباشرة", "Nemusíš vyplňovat, kamera s ONVIF ji řekne sama. Jinak třeba rtsp://192.168.1.60:554/stream1, najdeš ji v návodu kamery.": "لا يلزم ملؤه، فالكاميرا التي تدعم ONVIF تخبر به بنفسها. وإلا فمثلًا rtsp://192.168.1.60:554/stream1، وتجده في دليل الكاميرا.", "Adresa jednoho obrázku": "عنوان صورة واحدة", "Nemusíš vyplňovat. Adresa http, na které kamera vrací obrázek JPEG.": "لا يلزم ملؤه. عنوان http تعيد الكاميرا عنده صورة JPEG.", "Kvalita": "الجودة", "Střední (doporučená)": "متوسطة (موصى بها)", "Nejlepší": "الأفضل", "Nejmenší, pro pomalé připojení": "الأصغر، لاتصال بطيء", "Kamera na ONVIF neodpovídá. Zapni ho v jejím nastavení nebo vyplň adresu živého obrazu.": "الكاميرا لا تستجيب عبر ONVIF. فعّله في إعداداتها أو املأ عنوان الصورة المباشرة.", "Kamera odmítla jméno nebo heslo": "رفضت الكاميرا الاسم أو كلمة المرور", "Kamera nenabídla žádný obraz": "لم تعرض الكاميرا أي صورة", "Adresa živého obrazu musí začínat rtsp://": "يجب أن يبدأ عنوان الصورة المباشرة بـ rtsp://", "Adresa jednoho obrázku musí začínat http://": "يجب أن يبدأ عنوان الصورة الواحدة بـ http://", "Zvoní přes vstup kamery": "يرن عبر مدخل الكاميرا", "Zapni, když je tlačítko zvonku zapojené do vstupu kamery. Zvonky s ONVIF jinak zvoní samy.": "فعّله إذا كان زر الجرس موصولًا بمدخل الكاميرا. أجراس ONVIF ترن من تلقاء نفسها.", "Kamera události nedala": "لم تقدم الكاميرا أي أحداث"},
    "bn": {"Kamery": "ক্যামেরা", "Kamery a videozvonky v domácí síti, které umí RTSP nebo ONVIF – to je většina značek. Obraz jde z kamery rovnou do Housecontrolu a nikam jinam.": "বাড়ির নেটওয়ার্কের ক্যামেরা ও ভিডিও ডোরবেল যেগুলো RTSP বা ONVIF জানে – বেশিরভাগ ব্র্যান্ডই এমন। ছবি ক্যামেরা থেকে সরাসরি Housecontrol-এ যায়, আর কোথাও নয়।", "Adresa kamery": "ক্যামেরার ঠিকানা", "IP adresa v domácí síti. V routeru jí nastav pevnou.": "বাড়ির নেটওয়ার্কের IP ঠিকানা। রাউটারে এটিকে স্থায়ী ঠিকানা দিন।", "Jméno": "নাম", "Účet pro RTSP nebo ONVIF. U některých kamer se zakládá v jejich aplikaci a je jiný než účet k aplikaci.": "RTSP বা ONVIF-এর অ্যাকাউন্ট। কিছু ক্যামেরায় এটি তাদের অ্যাপে তৈরি হয় এবং অ্যাপের অ্যাকাউন্ট থেকে আলাদা।", "Heslo": "পাসওয়ার্ড", "Adresa živého obrazu": "লাইভ ছবির ঠিকানা", "Nemusíš vyplňovat, kamera s ONVIF ji řekne sama. Jinak třeba rtsp://192.168.1.60:554/stream1, najdeš ji v návodu kamery.": "পূরণ করা জরুরি নয়, ONVIF-সহ ক্যামেরা নিজেই জানায়। নইলে যেমন rtsp://192.168.1.60:554/stream1, ক্যামেরার নির্দেশিকায় পাবেন।", "Adresa jednoho obrázku": "একটি ছবির ঠিকানা", "Nemusíš vyplňovat. Adresa http, na které kamera vrací obrázek JPEG.": "পূরণ করা জরুরি নয়। http ঠিকানা যেখানে ক্যামেরা JPEG ছবি ফেরত দেয়।", "Kvalita": "মান", "Střední (doporučená)": "মাঝারি (প্রস্তাবিত)", "Nejlepší": "সেরা", "Nejmenší, pro pomalé připojení": "সবচেয়ে ছোট, ধীর সংযোগের জন্য", "Kamera na ONVIF neodpovídá. Zapni ho v jejím nastavení nebo vyplň adresu živého obrazu.": "ক্যামেরা ONVIF-এ সাড়া দিচ্ছে না। এর সেটিংসে চালু করুন বা লাইভ ছবির ঠিকানা পূরণ করুন।", "Kamera odmítla jméno nebo heslo": "ক্যামেরা নাম বা পাসওয়ার্ড প্রত্যাখ্যান করেছে", "Kamera nenabídla žádný obraz": "ক্যামেরা কোনো ছবি দেয়নি", "Adresa živého obrazu musí začínat rtsp://": "লাইভ ছবির ঠিকানা rtsp:// দিয়ে শুরু হতে হবে", "Adresa jednoho obrázku musí začínat http://": "একটি ছবির ঠিকানা http:// দিয়ে শুরু হতে হবে", "Zvoní přes vstup kamery": "ক্যামেরার ইনপুট দিয়ে বাজে", "Zapni, když je tlačítko zvonku zapojené do vstupu kamery. Zvonky s ONVIF jinak zvoní samy.": "দরজার ঘণ্টার বোতাম ক্যামেরার ইনপুটে যুক্ত থাকলে চালু করুন। ONVIF ঘণ্টা নিজে থেকেই বাজে।", "Kamera události nedala": "ক্যামেরা কোনো ঘটনা দেয়নি"},
    "de": {"Kamery": "Kameras", "Kamery a videozvonky v domácí síti, které umí RTSP nebo ONVIF – to je většina značek. Obraz jde z kamery rovnou do Housecontrolu a nikam jinam.": "Kameras und Video-Türklingeln im Heimnetz, die RTSP oder ONVIF können – das sind die meisten Marken. Das Bild geht von der Kamera direkt zu Housecontrol und nirgendwohin sonst.", "Adresa kamery": "Adresse der Kamera", "IP adresa v domácí síti. V routeru jí nastav pevnou.": "IP-Adresse im Heimnetz. Gib ihr im Router eine feste.", "Jméno": "Name", "Účet pro RTSP nebo ONVIF. U některých kamer se zakládá v jejich aplikaci a je jiný než účet k aplikaci.": "Konto für RTSP oder ONVIF. Bei manchen Kameras wird es in ihrer App angelegt und ist ein anderes als das Konto der App.", "Heslo": "Passwort", "Adresa živého obrazu": "Adresse des Livebilds", "Nemusíš vyplňovat, kamera s ONVIF ji řekne sama. Jinak třeba rtsp://192.168.1.60:554/stream1, najdeš ji v návodu kamery.": "Musst du nicht ausfüllen, eine Kamera mit ONVIF nennt sie selbst. Sonst zum Beispiel rtsp://192.168.1.60:554/stream1, du findest sie in der Anleitung der Kamera.", "Adresa jednoho obrázku": "Adresse eines Einzelbilds", "Nemusíš vyplňovat. Adresa http, na které kamera vrací obrázek JPEG.": "Musst du nicht ausfüllen. Eine http-Adresse, unter der die Kamera ein JPEG-Bild liefert.", "Kvalita": "Qualität", "Střední (doporučená)": "Mittel (empfohlen)", "Nejlepší": "Beste", "Nejmenší, pro pomalé připojení": "Kleinste, für eine langsame Verbindung", "Kamera na ONVIF neodpovídá. Zapni ho v jejím nastavení nebo vyplň adresu živého obrazu.": "Die Kamera antwortet nicht auf ONVIF. Schalte es in ihren Einstellungen ein oder gib die Adresse des Livebilds an.", "Kamera odmítla jméno nebo heslo": "Die Kamera hat Name oder Passwort abgelehnt", "Kamera nenabídla žádný obraz": "Die Kamera hat kein Bild angeboten", "Adresa živého obrazu musí začínat rtsp://": "Die Adresse des Livebilds muss mit rtsp:// beginnen", "Adresa jednoho obrázku musí začínat http://": "Die Adresse des Einzelbilds muss mit http:// beginnen", "Zvoní přes vstup kamery": "Klingelt über den Eingang der Kamera", "Zapni, když je tlačítko zvonku zapojené do vstupu kamery. Zvonky s ONVIF jinak zvoní samy.": "Einschalten, wenn der Klingeltaster am Eingang der Kamera angeschlossen ist. Klingeln mit ONVIF klingeln sonst von selbst.", "Kamera události nedala": "Die Kamera hat keine Ereignisse geliefert"},
    "en": {"Kamery": "Cameras", "Kamery a videozvonky v domácí síti, které umí RTSP nebo ONVIF – to je většina značek. Obraz jde z kamery rovnou do Housecontrolu a nikam jinam.": "Cameras and video doorbells in the home network that know RTSP or ONVIF – most brands do. The picture goes from the camera straight to Housecontrol and nowhere else.", "Adresa kamery": "Address of the camera", "IP adresa v domácí síti. V routeru jí nastav pevnou.": "IP address in the home network. Give it a fixed one in the router.", "Jméno": "Name", "Účet pro RTSP nebo ONVIF. U některých kamer se zakládá v jejich aplikaci a je jiný než účet k aplikaci.": "The account for RTSP or ONVIF. Some cameras have it created in their app, and it differs from the account of the app.", "Heslo": "Password", "Adresa živého obrazu": "Address of the live picture", "Nemusíš vyplňovat, kamera s ONVIF ji řekne sama. Jinak třeba rtsp://192.168.1.60:554/stream1, najdeš ji v návodu kamery.": "You do not have to fill it in, a camera with ONVIF tells it itself. Otherwise for example rtsp://192.168.1.60:554/stream1, you will find it in the manual of the camera.", "Adresa jednoho obrázku": "Address of a single picture", "Nemusíš vyplňovat. Adresa http, na které kamera vrací obrázek JPEG.": "You do not have to fill it in. An http address where the camera returns a JPEG picture.", "Kvalita": "Quality", "Střední (doporučená)": "Medium (recommended)", "Nejlepší": "Best", "Nejmenší, pro pomalé připojení": "Smallest, for a slow connection", "Kamera na ONVIF neodpovídá. Zapni ho v jejím nastavení nebo vyplň adresu živého obrazu.": "The camera does not answer to ONVIF. Turn it on in its settings or fill in the address of the live picture.", "Kamera odmítla jméno nebo heslo": "The camera refused the name or the password", "Kamera nenabídla žádný obraz": "The camera offered no picture", "Adresa živého obrazu musí začínat rtsp://": "The address of the live picture must start with rtsp://", "Adresa jednoho obrázku musí začínat http://": "The address of a single picture must start with http://", "Zvoní přes vstup kamery": "Rings through the input of the camera", "Zapni, když je tlačítko zvonku zapojené do vstupu kamery. Zvonky s ONVIF jinak zvoní samy.": "Turn on when the button of the doorbell is wired to an input of the camera. Doorbells with ONVIF ring by themselves.", "Kamera události nedala": "The camera gave no events"},
    "es": {"Kamery": "Cámaras", "Kamery a videozvonky v domácí síti, které umí RTSP nebo ONVIF – to je většina značek. Obraz jde z kamery rovnou do Housecontrolu a nikam jinam.": "Cámaras y videoporteros de la red doméstica que admiten RTSP u ONVIF, es decir, la mayoría de las marcas. La imagen va de la cámara directamente a Housecontrol y a ningún otro sitio.", "Adresa kamery": "Dirección de la cámara", "IP adresa v domácí síti. V routeru jí nastav pevnou.": "Dirección IP en la red doméstica. Ponle una fija en el router.", "Jméno": "Nombre", "Účet pro RTSP nebo ONVIF. U některých kamer se zakládá v jejich aplikaci a je jiný než účet k aplikaci.": "La cuenta para RTSP u ONVIF. En algunas cámaras se crea en su aplicación y es distinta de la cuenta de la aplicación.", "Heslo": "Contraseña", "Adresa živého obrazu": "Dirección de la imagen en directo", "Nemusíš vyplňovat, kamera s ONVIF ji řekne sama. Jinak třeba rtsp://192.168.1.60:554/stream1, najdeš ji v návodu kamery.": "No hace falta rellenarla, una cámara con ONVIF la dice ella misma. Si no, por ejemplo rtsp://192.168.1.60:554/stream1, la encontrarás en el manual de la cámara.", "Adresa jednoho obrázku": "Dirección de una sola imagen", "Nemusíš vyplňovat. Adresa http, na které kamera vrací obrázek JPEG.": "No hace falta rellenarla. Una dirección http en la que la cámara devuelve una imagen JPEG.", "Kvalita": "Calidad", "Střední (doporučená)": "Media (recomendada)", "Nejlepší": "La mejor", "Nejmenší, pro pomalé připojení": "La más pequeña, para una conexión lenta", "Kamera na ONVIF neodpovídá. Zapni ho v jejím nastavení nebo vyplň adresu živého obrazu.": "La cámara no responde a ONVIF. Actívalo en sus ajustes o rellena la dirección de la imagen en directo.", "Kamera odmítla jméno nebo heslo": "La cámara rechazó el nombre o la contraseña", "Kamera nenabídla žádný obraz": "La cámara no ofreció ninguna imagen", "Adresa živého obrazu musí začínat rtsp://": "La dirección de la imagen en directo debe empezar por rtsp://", "Adresa jednoho obrázku musí začínat http://": "La dirección de una sola imagen debe empezar por http://", "Zvoní přes vstup kamery": "Suena por la entrada de la cámara", "Zapni, když je tlačítko zvonku zapojené do vstupu kamery. Zvonky s ONVIF jinak zvoní samy.": "Actívalo si el botón del timbre está conectado a una entrada de la cámara. Los timbres con ONVIF suenan solos.", "Kamera události nedala": "La cámara no ha dado eventos"},
    "fr": {"Kamery": "Caméras", "Kamery a videozvonky v domácí síti, které umí RTSP nebo ONVIF – to je většina značek. Obraz jde z kamery rovnou do Housecontrolu a nikam jinam.": "Caméras et sonnettes vidéo du réseau domestique qui connaissent RTSP ou ONVIF, soit la plupart des marques. L’image va de la caméra directement à Housecontrol et nulle part ailleurs.", "Adresa kamery": "Adresse de la caméra", "IP adresa v domácí síti. V routeru jí nastav pevnou.": "Adresse IP dans le réseau domestique. Attribue-lui une adresse fixe dans le routeur.", "Jméno": "Nom", "Účet pro RTSP nebo ONVIF. U některých kamer se zakládá v jejich aplikaci a je jiný než účet k aplikaci.": "Le compte pour RTSP ou ONVIF. Sur certaines caméras, il se crée dans leur application et diffère du compte de l’application.", "Heslo": "Mot de passe", "Adresa živého obrazu": "Adresse de l’image en direct", "Nemusíš vyplňovat, kamera s ONVIF ji řekne sama. Jinak třeba rtsp://192.168.1.60:554/stream1, najdeš ji v návodu kamery.": "Facultatif, une caméra avec ONVIF l’indique elle-même. Sinon par exemple rtsp://192.168.1.60:554/stream1, tu la trouveras dans la notice de la caméra.", "Adresa jednoho obrázku": "Adresse d’une image seule", "Nemusíš vyplňovat. Adresa http, na které kamera vrací obrázek JPEG.": "Facultatif. Une adresse http où la caméra renvoie une image JPEG.", "Kvalita": "Qualité", "Střední (doporučená)": "Moyenne (recommandée)", "Nejlepší": "Meilleure", "Nejmenší, pro pomalé připojení": "La plus petite, pour une connexion lente", "Kamera na ONVIF neodpovídá. Zapni ho v jejím nastavení nebo vyplň adresu živého obrazu.": "La caméra ne répond pas à ONVIF. Active-le dans ses réglages ou indique l’adresse de l’image en direct.", "Kamera odmítla jméno nebo heslo": "La caméra a refusé le nom ou le mot de passe", "Kamera nenabídla žádný obraz": "La caméra n’a proposé aucune image", "Adresa živého obrazu musí začínat rtsp://": "L’adresse de l’image en direct doit commencer par rtsp://", "Adresa jednoho obrázku musí začínat http://": "L’adresse d’une image seule doit commencer par http://", "Zvoní přes vstup kamery": "Sonne par l’entrée de la caméra", "Zapni, když je tlačítko zvonku zapojené do vstupu kamery. Zvonky s ONVIF jinak zvoní samy.": "Active si le bouton de la sonnette est relié à une entrée de la caméra. Sinon, les sonnettes ONVIF sonnent d’elles-mêmes.", "Kamera události nedala": "La caméra n’a donné aucun événement"},
    "hi": {"Kamery": "कैमरे", "Kamery a videozvonky v domácí síti, které umí RTSP nebo ONVIF – to je většina značek. Obraz jde z kamery rovnou do Housecontrolu a nikam jinam.": "घर के नेटवर्क के कैमरे और वीडियो डोरबेल जो RTSP या ONVIF जानते हैं – ज़्यादातर ब्रांड ऐसे ही हैं। तस्वीर कैमरे से सीधे Housecontrol में जाती है, और कहीं नहीं।", "Adresa kamery": "कैमरे का पता", "IP adresa v domácí síti. V routeru jí nastav pevnou.": "घर के नेटवर्क में IP पता। राउटर में इसे स्थिर पता दें।", "Jméno": "नाम", "Účet pro RTSP nebo ONVIF. U některých kamer se zakládá v jejich aplikaci a je jiný než účet k aplikaci.": "RTSP या ONVIF का खाता। कुछ कैमरों में यह उनके ऐप में बनता है और ऐप के खाते से अलग होता है।", "Heslo": "पासवर्ड", "Adresa živého obrazu": "लाइव तस्वीर का पता", "Nemusíš vyplňovat, kamera s ONVIF ji řekne sama. Jinak třeba rtsp://192.168.1.60:554/stream1, najdeš ji v návodu kamery.": "भरना ज़रूरी नहीं, ONVIF वाला कैमरा खुद बता देता है। नहीं तो जैसे rtsp://192.168.1.60:554/stream1, यह कैमरे की पुस्तिका में मिलेगा।", "Adresa jednoho obrázku": "एक तस्वीर का पता", "Nemusíš vyplňovat. Adresa http, na které kamera vrací obrázek JPEG.": "भरना ज़रूरी नहीं। http पता जिस पर कैमरा JPEG तस्वीर लौटाता है।", "Kvalita": "गुणवत्ता", "Střední (doporučená)": "मध्यम (अनुशंसित)", "Nejlepší": "सबसे अच्छी", "Nejmenší, pro pomalé připojení": "सबसे छोटी, धीमे कनेक्शन के लिए", "Kamera na ONVIF neodpovídá. Zapni ho v jejím nastavení nebo vyplň adresu živého obrazu.": "कैमरा ONVIF पर जवाब नहीं दे रहा। उसकी सेटिंग में इसे चालू करें या लाइव तस्वीर का पता भरें।", "Kamera odmítla jméno nebo heslo": "कैमरे ने नाम या पासवर्ड अस्वीकार किया", "Kamera nenabídla žádný obraz": "कैमरे ने कोई तस्वीर नहीं दी", "Adresa živého obrazu musí začínat rtsp://": "लाइव तस्वीर का पता rtsp:// से शुरू होना चाहिए", "Adresa jednoho obrázku musí začínat http://": "एक तस्वीर का पता http:// से शुरू होना चाहिए", "Zvoní přes vstup kamery": "कैमरे के इनपुट से बजती है", "Zapni, když je tlačítko zvonku zapojené do vstupu kamery. Zvonky s ONVIF jinak zvoní samy.": "तब चालू करें जब घंटी का बटन कैमरे के इनपुट से जुड़ा हो। ONVIF वाली घंटियाँ अपने आप बजती हैं।", "Kamera události nedala": "कैमरे ने कोई घटना नहीं दी"},
    "id": {"Kamery": "Kamera", "Kamery a videozvonky v domácí síti, které umí RTSP nebo ONVIF – to je většina značek. Obraz jde z kamery rovnou do Housecontrolu a nikam jinam.": "Kamera dan bel video di jaringan rumah yang mendukung RTSP atau ONVIF – kebanyakan merek begitu. Gambar langsung dari kamera ke Housecontrol dan tidak ke tempat lain.", "Adresa kamery": "Alamat kamera", "IP adresa v domácí síti. V routeru jí nastav pevnou.": "Alamat IP di jaringan rumah. Beri alamat tetap di router.", "Jméno": "Nama", "Účet pro RTSP nebo ONVIF. U některých kamer se zakládá v jejich aplikaci a je jiný než účet k aplikaci.": "Akun untuk RTSP atau ONVIF. Pada beberapa kamera akun ini dibuat di aplikasinya dan berbeda dari akun aplikasi.", "Heslo": "Kata sandi", "Adresa živého obrazu": "Alamat gambar langsung", "Nemusíš vyplňovat, kamera s ONVIF ji řekne sama. Jinak třeba rtsp://192.168.1.60:554/stream1, najdeš ji v návodu kamery.": "Tidak wajib diisi, kamera dengan ONVIF memberitahukannya sendiri. Jika tidak, misalnya rtsp://192.168.1.60:554/stream1, kamu akan menemukannya di buku panduan kamera.", "Adresa jednoho obrázku": "Alamat satu gambar", "Nemusíš vyplňovat. Adresa http, na které kamera vrací obrázek JPEG.": "Tidak wajib diisi. Alamat http tempat kamera mengembalikan gambar JPEG.", "Kvalita": "Kualitas", "Střední (doporučená)": "Sedang (disarankan)", "Nejlepší": "Terbaik", "Nejmenší, pro pomalé připojení": "Terkecil, untuk koneksi lambat", "Kamera na ONVIF neodpovídá. Zapni ho v jejím nastavení nebo vyplň adresu živého obrazu.": "Kamera tidak merespons ONVIF. Aktifkan di pengaturannya atau isi alamat gambar langsung.", "Kamera odmítla jméno nebo heslo": "Kamera menolak nama atau kata sandi", "Kamera nenabídla žádný obraz": "Kamera tidak menawarkan gambar apa pun", "Adresa živého obrazu musí začínat rtsp://": "Alamat gambar langsung harus diawali rtsp://", "Adresa jednoho obrázku musí začínat http://": "Alamat satu gambar harus diawali http://", "Zvoní přes vstup kamery": "Berbunyi lewat input kamera", "Zapni, když je tlačítko zvonku zapojené do vstupu kamery. Zvonky s ONVIF jinak zvoní samy.": "Aktifkan jika tombol bel terhubung ke input kamera. Bel dengan ONVIF berbunyi sendiri.", "Kamera události nedala": "Kamera tidak memberikan peristiwa"},
    "it": {"Kamery": "Telecamere", "Kamery a videozvonky v domácí síti, které umí RTSP nebo ONVIF – to je většina značek. Obraz jde z kamery rovnou do Housecontrolu a nikam jinam.": "Telecamere e videocitofoni nella rete di casa che conoscono RTSP o ONVIF, cioè la maggior parte delle marche. L’immagine va dalla telecamera direttamente a Housecontrol e da nessun’altra parte.", "Adresa kamery": "Indirizzo della telecamera", "IP adresa v domácí síti. V routeru jí nastav pevnou.": "Indirizzo IP nella rete di casa. Assegnagliene uno fisso nel router.", "Jméno": "Nome", "Účet pro RTSP nebo ONVIF. U některých kamer se zakládá v jejich aplikaci a je jiný než účet k aplikaci.": "L’account per RTSP o ONVIF. In alcune telecamere si crea nella loro app ed è diverso dall’account dell’app.", "Heslo": "Password", "Adresa živého obrazu": "Indirizzo dell’immagine dal vivo", "Nemusíš vyplňovat, kamera s ONVIF ji řekne sama. Jinak třeba rtsp://192.168.1.60:554/stream1, najdeš ji v návodu kamery.": "Non serve compilarlo, una telecamera con ONVIF lo comunica da sola. Altrimenti per esempio rtsp://192.168.1.60:554/stream1, lo trovi nel manuale della telecamera.", "Adresa jednoho obrázku": "Indirizzo di una singola immagine", "Nemusíš vyplňovat. Adresa http, na které kamera vrací obrázek JPEG.": "Non serve compilarlo. Un indirizzo http a cui la telecamera restituisce un’immagine JPEG.", "Kvalita": "Qualità", "Střední (doporučená)": "Media (consigliata)", "Nejlepší": "Migliore", "Nejmenší, pro pomalé připojení": "La più piccola, per una connessione lenta", "Kamera na ONVIF neodpovídá. Zapni ho v jejím nastavení nebo vyplň adresu živého obrazu.": "La telecamera non risponde a ONVIF. Attivalo nelle sue impostazioni o compila l’indirizzo dell’immagine dal vivo.", "Kamera odmítla jméno nebo heslo": "La telecamera ha rifiutato il nome o la password", "Kamera nenabídla žádný obraz": "La telecamera non ha offerto alcuna immagine", "Adresa živého obrazu musí začínat rtsp://": "L’indirizzo dell’immagine dal vivo deve iniziare con rtsp://", "Adresa jednoho obrázku musí začínat http://": "L’indirizzo di una singola immagine deve iniziare con http://", "Zvoní přes vstup kamery": "Suona tramite l’ingresso della telecamera", "Zapni, když je tlačítko zvonku zapojené do vstupu kamery. Zvonky s ONVIF jinak zvoní samy.": "Attiva se il pulsante del campanello è collegato a un ingresso della telecamera. I campanelli con ONVIF suonano da soli.", "Kamera události nedala": "La telecamera non ha fornito eventi"},
    "ja": {"Kamery": "カメラ", "Kamery a videozvonky v domácí síti, které umí RTSP nebo ONVIF – to je většina značek. Obraz jde z kamery rovnou do Housecontrolu a nikam jinam.": "RTSP または ONVIF に対応した家庭内ネットワークのカメラとビデオドアベル（ほとんどのメーカーが対応）。映像はカメラから直接 Housecontrol に届き、ほかには送られません。", "Adresa kamery": "カメラのアドレス", "IP adresa v domácí síti. V routeru jí nastav pevnou.": "家庭内ネットワークの IP アドレス。ルーターで固定アドレスを設定してください。", "Jméno": "ユーザー名", "Účet pro RTSP nebo ONVIF. U některých kamer se zakládá v jejich aplikaci a je jiný než účet k aplikaci.": "RTSP または ONVIF のアカウント。カメラによってはそのアプリで作成し、アプリのアカウントとは別のものです。", "Heslo": "パスワード", "Adresa živého obrazu": "ライブ映像のアドレス", "Nemusíš vyplňovat, kamera s ONVIF ji řekne sama. Jinak třeba rtsp://192.168.1.60:554/stream1, najdeš ji v návodu kamery.": "入力は任意です。ONVIF 対応カメラは自分で知らせます。それ以外は rtsp://192.168.1.60:554/stream1 などで、カメラの説明書に載っています。", "Adresa jednoho obrázku": "静止画のアドレス", "Nemusíš vyplňovat. Adresa http, na které kamera vrací obrázek JPEG.": "入力は任意です。カメラが JPEG 画像を返す http アドレス。", "Kvalita": "画質", "Střední (doporučená)": "標準（推奨）", "Nejlepší": "最高", "Nejmenší, pro pomalé připojení": "最小（遅い接続向け）", "Kamera na ONVIF neodpovídá. Zapni ho v jejím nastavení nebo vyplň adresu živého obrazu.": "カメラが ONVIF に応答しません。カメラの設定で有効にするか、ライブ映像のアドレスを入力してください。", "Kamera odmítla jméno nebo heslo": "カメラがユーザー名またはパスワードを拒否しました", "Kamera nenabídla žádný obraz": "カメラが映像を提供しませんでした", "Adresa živého obrazu musí začínat rtsp://": "ライブ映像のアドレスは rtsp:// で始まる必要があります", "Adresa jednoho obrázku musí začínat http://": "静止画のアドレスは http:// で始まる必要があります", "Zvoní přes vstup kamery": "カメラの入力で鳴らす", "Zapni, když je tlačítko zvonku zapojené do vstupu kamery. Zvonky s ONVIF jinak zvoní samy.": "ドアベルのボタンがカメラの入力に接続されている場合にオンにします。ONVIF対応のドアベルは自動で鳴ります。", "Kamera události nedala": "カメラからイベントを取得できませんでした"},
    "ko": {"Kamery": "카메라", "Kamery a videozvonky v domácí síti, které umí RTSP nebo ONVIF – to je většina značek. Obraz jde z kamery rovnou do Housecontrolu a nikam jinam.": "RTSP 또는 ONVIF를 지원하는 홈 네트워크의 카메라와 비디오 초인종으로, 대부분의 브랜드가 지원합니다. 영상은 카메라에서 바로 Housecontrol로 전달되며 다른 곳으로는 가지 않습니다.", "Adresa kamery": "카메라 주소", "IP adresa v domácí síti. V routeru jí nastav pevnou.": "홈 네트워크의 IP 주소입니다. 공유기에서 고정 주소를 지정하세요.", "Jméno": "이름", "Účet pro RTSP nebo ONVIF. U některých kamer se zakládá v jejich aplikaci a je jiný než účet k aplikaci.": "RTSP 또는 ONVIF 계정입니다. 일부 카메라는 전용 앱에서 만들며 앱 계정과 다릅니다.", "Heslo": "비밀번호", "Adresa živého obrazu": "실시간 영상 주소", "Nemusíš vyplňovat, kamera s ONVIF ji řekne sama. Jinak třeba rtsp://192.168.1.60:554/stream1, najdeš ji v návodu kamery.": "입력하지 않아도 됩니다. ONVIF 카메라는 스스로 알려 줍니다. 그렇지 않으면 rtsp://192.168.1.60:554/stream1 같은 주소이며 카메라 설명서에 있습니다.", "Adresa jednoho obrázku": "사진 한 장의 주소", "Nemusíš vyplňovat. Adresa http, na které kamera vrací obrázek JPEG.": "입력하지 않아도 됩니다. 카메라가 JPEG 사진을 반환하는 http 주소입니다.", "Kvalita": "화질", "Střední (doporučená)": "보통(권장)", "Nejlepší": "최고", "Nejmenší, pro pomalé připojení": "가장 작음, 느린 연결용", "Kamera na ONVIF neodpovídá. Zapni ho v jejím nastavení nebo vyplň adresu živého obrazu.": "카메라가 ONVIF에 응답하지 않습니다. 카메라 설정에서 켜거나 실시간 영상 주소를 입력하세요.", "Kamera odmítla jméno nebo heslo": "카메라가 이름 또는 비밀번호를 거부했습니다", "Kamera nenabídla žádný obraz": "카메라가 영상을 제공하지 않았습니다", "Adresa živého obrazu musí začínat rtsp://": "실시간 영상 주소는 rtsp://로 시작해야 합니다", "Adresa jednoho obrázku musí začínat http://": "사진 한 장의 주소는 http://로 시작해야 합니다", "Zvoní přes vstup kamery": "카메라 입력으로 울림", "Zapni, když je tlačítko zvonku zapojené do vstupu kamery. Zvonky s ONVIF jinak zvoní samy.": "초인종 버튼이 카메라 입력에 연결되어 있을 때 켜세요. ONVIF 초인종은 자동으로 울립니다.", "Kamera události nedala": "카메라가 이벤트를 제공하지 않았습니다"},
    "pl": {"Kamery": "Kamery", "Kamery a videozvonky v domácí síti, které umí RTSP nebo ONVIF – to je většina značek. Obraz jde z kamery rovnou do Housecontrolu a nikam jinam.": "Kamery i wideodzwonki w sieci domowej, które obsługują RTSP lub ONVIF – to większość marek. Obraz idzie z kamery prosto do Housecontrol i nigdzie indziej.", "Adresa kamery": "Adres kamery", "IP adresa v domácí síti. V routeru jí nastav pevnou.": "Adres IP w sieci domowej. Ustaw jej stały w routerze.", "Jméno": "Nazwa", "Účet pro RTSP nebo ONVIF. U některých kamer se zakládá v jejich aplikaci a je jiný než účet k aplikaci.": "Konto dla RTSP lub ONVIF. W niektórych kamerach zakłada się je w ich aplikacji i jest inne niż konto aplikacji.", "Heslo": "Hasło", "Adresa živého obrazu": "Adres obrazu na żywo", "Nemusíš vyplňovat, kamera s ONVIF ji řekne sama. Jinak třeba rtsp://192.168.1.60:554/stream1, najdeš ji v návodu kamery.": "Nie musisz wypełniać, kamera z ONVIF poda go sama. W innym razie na przykład rtsp://192.168.1.60:554/stream1, znajdziesz go w instrukcji kamery.", "Adresa jednoho obrázku": "Adres pojedynczego zdjęcia", "Nemusíš vyplňovat. Adresa http, na které kamera vrací obrázek JPEG.": "Nie musisz wypełniać. Adres http, pod którym kamera zwraca zdjęcie JPEG.", "Kvalita": "Jakość", "Střední (doporučená)": "Średnia (zalecana)", "Nejlepší": "Najlepsza", "Nejmenší, pro pomalé připojení": "Najmniejsza, dla wolnego połączenia", "Kamera na ONVIF neodpovídá. Zapni ho v jejím nastavení nebo vyplň adresu živého obrazu.": "Kamera nie odpowiada na ONVIF. Włącz go w jej ustawieniach lub wypełnij adres obrazu na żywo.", "Kamera odmítla jméno nebo heslo": "Kamera odrzuciła nazwę lub hasło", "Kamera nenabídla žádný obraz": "Kamera nie zaoferowała żadnego obrazu", "Adresa živého obrazu musí začínat rtsp://": "Adres obrazu na żywo musi zaczynać się od rtsp://", "Adresa jednoho obrázku musí začínat http://": "Adres pojedynczego zdjęcia musi zaczynać się od http://", "Zvoní přes vstup kamery": "Dzwoni przez wejście kamery", "Zapni, když je tlačítko zvonku zapojené do vstupu kamery. Zvonky s ONVIF jinak zvoní samy.": "Włącz, gdy przycisk dzwonka jest podłączony do wejścia kamery. Dzwonki z ONVIF dzwonią same.", "Kamera události nedala": "Kamera nie przekazała zdarzeń"},
    "pt": {"Kamery": "Câmaras", "Kamery a videozvonky v domácí síti, které umí RTSP nebo ONVIF – to je většina značek. Obraz jde z kamery rovnou do Housecontrolu a nikam jinam.": "Câmaras e campainhas com vídeo na rede doméstica que suportam RTSP ou ONVIF, ou seja, a maioria das marcas. A imagem vai da câmara diretamente para o Housecontrol e para mais lado nenhum.", "Adresa kamery": "Endereço da câmara", "IP adresa v domácí síti. V routeru jí nastav pevnou.": "Endereço IP na rede doméstica. Define-lhe um fixo no router.", "Jméno": "Nome", "Účet pro RTSP nebo ONVIF. U některých kamer se zakládá v jejich aplikaci a je jiný než účet k aplikaci.": "A conta para RTSP ou ONVIF. Em algumas câmaras é criada na aplicação delas e é diferente da conta da aplicação.", "Heslo": "Palavra-passe", "Adresa živého obrazu": "Endereço da imagem em direto", "Nemusíš vyplňovat, kamera s ONVIF ji řekne sama. Jinak třeba rtsp://192.168.1.60:554/stream1, najdeš ji v návodu kamery.": "Não precisas de preencher, uma câmara com ONVIF indica-o ela própria. Caso contrário, por exemplo rtsp://192.168.1.60:554/stream1, encontra-lo no manual da câmara.", "Adresa jednoho obrázku": "Endereço de uma só imagem", "Nemusíš vyplňovat. Adresa http, na které kamera vrací obrázek JPEG.": "Não precisas de preencher. Um endereço http onde a câmara devolve uma imagem JPEG.", "Kvalita": "Qualidade", "Střední (doporučená)": "Média (recomendada)", "Nejlepší": "Melhor", "Nejmenší, pro pomalé připojení": "A mais pequena, para uma ligação lenta", "Kamera na ONVIF neodpovídá. Zapni ho v jejím nastavení nebo vyplň adresu živého obrazu.": "A câmara não responde a ONVIF. Liga-o nas definições dela ou preenche o endereço da imagem em direto.", "Kamera odmítla jméno nebo heslo": "A câmara recusou o nome ou a palavra-passe", "Kamera nenabídla žádný obraz": "A câmara não ofereceu nenhuma imagem", "Adresa živého obrazu musí začínat rtsp://": "O endereço da imagem em direto tem de começar por rtsp://", "Adresa jednoho obrázku musí začínat http://": "O endereço de uma só imagem tem de começar por http://", "Zvoní přes vstup kamery": "Toca pela entrada da câmara", "Zapni, když je tlačítko zvonku zapojené do vstupu kamery. Zvonky s ONVIF jinak zvoní samy.": "Liga se o botão da campainha estiver ligado a uma entrada da câmara. As campainhas com ONVIF tocam sozinhas.", "Kamera události nedala": "A câmara não deu eventos"},
    "ru": {"Kamery": "Камеры", "Kamery a videozvonky v domácí síti, které umí RTSP nebo ONVIF – to je většina značek. Obraz jde z kamery rovnou do Housecontrolu a nikam jinam.": "Камеры и видеозвонки в домашней сети, которые умеют RTSP или ONVIF, – это большинство марок. Изображение идёт с камеры прямо в Housecontrol и больше никуда.", "Adresa kamery": "Адрес камеры", "IP adresa v domácí síti. V routeru jí nastav pevnou.": "IP-адрес в домашней сети. Задай ей постоянный в роутере.", "Jméno": "Имя", "Účet pro RTSP nebo ONVIF. U některých kamer se zakládá v jejich aplikaci a je jiný než účet k aplikaci.": "Учётная запись для RTSP или ONVIF. У некоторых камер она создаётся в их приложении и отличается от учётной записи приложения.", "Heslo": "Пароль", "Adresa živého obrazu": "Адрес живого изображения", "Nemusíš vyplňovat, kamera s ONVIF ji řekne sama. Jinak třeba rtsp://192.168.1.60:554/stream1, najdeš ji v návodu kamery.": "Можно не заполнять, камера с ONVIF сообщит его сама. Иначе, например, rtsp://192.168.1.60:554/stream1, найдёшь его в инструкции к камере.", "Adresa jednoho obrázku": "Адрес одного снимка", "Nemusíš vyplňovat. Adresa http, na které kamera vrací obrázek JPEG.": "Можно не заполнять. Адрес http, по которому камера возвращает снимок JPEG.", "Kvalita": "Качество", "Střední (doporučená)": "Среднее (рекомендуется)", "Nejlepší": "Лучшее", "Nejmenší, pro pomalé připojení": "Наименьшее, для медленного соединения", "Kamera na ONVIF neodpovídá. Zapni ho v jejím nastavení nebo vyplň adresu živého obrazu.": "Камера не отвечает по ONVIF. Включи его в её настройках или заполни адрес живого изображения.", "Kamera odmítla jméno nebo heslo": "Камера отклонила имя или пароль", "Kamera nenabídla žádný obraz": "Камера не предложила никакого изображения", "Adresa živého obrazu musí začínat rtsp://": "Адрес живого изображения должен начинаться с rtsp://", "Adresa jednoho obrázku musí začínat http://": "Адрес одного снимка должен начинаться с http://", "Zvoní přes vstup kamery": "Звонит через вход камеры", "Zapni, když je tlačítko zvonku zapojené do vstupu kamery. Zvonky s ONVIF jinak zvoní samy.": "Включи, если кнопка звонка подключена к входу камеры. Звонки с ONVIF иначе звонят сами.", "Kamera události nedala": "Камера не передала события"},
    "sk": {"Kamery": "Kamery", "Kamery a videozvonky v domácí síti, které umí RTSP nebo ONVIF – to je většina značek. Obraz jde z kamery rovnou do Housecontrolu a nikam jinam.": "Kamery a videozvončeky v domácej sieti, ktoré vedia RTSP alebo ONVIF – to je väčšina značiek. Obraz ide z kamery rovno do Housecontrolu a nikam inam.", "Adresa kamery": "Adresa kamery", "IP adresa v domácí síti. V routeru jí nastav pevnou.": "IP adresa v domácej sieti. V routeri jej nastav pevnú.", "Jméno": "Meno", "Účet pro RTSP nebo ONVIF. U některých kamer se zakládá v jejich aplikaci a je jiný než účet k aplikaci.": "Účet pre RTSP alebo ONVIF. Pri niektorých kamerách sa zakladá v ich aplikácii a je iný ako účet k aplikácii.", "Heslo": "Heslo", "Adresa živého obrazu": "Adresa živého obrazu", "Nemusíš vyplňovat, kamera s ONVIF ji řekne sama. Jinak třeba rtsp://192.168.1.60:554/stream1, najdeš ji v návodu kamery.": "Nemusíš vyplňovať, kamera s ONVIF ju povie sama. Inak napríklad rtsp://192.168.1.60:554/stream1, nájdeš ju v návode kamery.", "Adresa jednoho obrázku": "Adresa jedného obrázka", "Nemusíš vyplňovat. Adresa http, na které kamera vrací obrázek JPEG.": "Nemusíš vyplňovať. Adresa http, na ktorej kamera vracia obrázok JPEG.", "Kvalita": "Kvalita", "Střední (doporučená)": "Stredná (odporúčaná)", "Nejlepší": "Najlepšia", "Nejmenší, pro pomalé připojení": "Najmenšia, pre pomalé pripojenie", "Kamera na ONVIF neodpovídá. Zapni ho v jejím nastavení nebo vyplň adresu živého obrazu.": "Kamera na ONVIF neodpovedá. Zapni ho v jej nastavení alebo vyplň adresu živého obrazu.", "Kamera odmítla jméno nebo heslo": "Kamera odmietla meno alebo heslo", "Kamera nenabídla žádný obraz": "Kamera neponúkla žiadny obraz", "Adresa živého obrazu musí začínat rtsp://": "Adresa živého obrazu sa musí začínať rtsp://", "Adresa jednoho obrázku musí začínat http://": "Adresa jedného obrázka sa musí začínať http://", "Zvoní přes vstup kamery": "Zvoní cez vstup kamery", "Zapni, když je tlačítko zvonku zapojené do vstupu kamery. Zvonky s ONVIF jinak zvoní samy.": "Zapni, keď je tlačidlo zvončeka zapojené do vstupu kamery. Zvončeky s ONVIF inak zvonia samy.", "Kamera události nedala": "Kamera udalosti nedala"},
    "tr": {"Kamery": "Kameralar", "Kamery a videozvonky v domácí síti, které umí RTSP nebo ONVIF – to je většina značek. Obraz jde z kamery rovnou do Housecontrolu a nikam jinam.": "Ev ağındaki, RTSP veya ONVIF bilen kameralar ve görüntülü kapı zilleri – çoğu marka böyledir. Görüntü kameradan doğrudan Housecontrol’e gider, başka hiçbir yere gitmez.", "Adresa kamery": "Kameranın adresi", "IP adresa v domácí síti. V routeru jí nastav pevnou.": "Ev ağındaki IP adresi. Yönlendiricide ona sabit bir adres ver.", "Jméno": "Ad", "Účet pro RTSP nebo ONVIF. U některých kamer se zakládá v jejich aplikaci a je jiný než účet k aplikaci.": "RTSP veya ONVIF hesabı. Bazı kameralarda kendi uygulamalarında oluşturulur ve uygulama hesabından farklıdır.", "Heslo": "Şifre", "Adresa živého obrazu": "Canlı görüntünün adresi", "Nemusíš vyplňovat, kamera s ONVIF ji řekne sama. Jinak třeba rtsp://192.168.1.60:554/stream1, najdeš ji v návodu kamery.": "Doldurman gerekmez, ONVIF’li kamera kendisi söyler. Yoksa örneğin rtsp://192.168.1.60:554/stream1, kameranın kılavuzunda bulursun.", "Adresa jednoho obrázku": "Tek resmin adresi", "Nemusíš vyplňovat. Adresa http, na které kamera vrací obrázek JPEG.": "Doldurman gerekmez. Kameranın JPEG resim döndürdüğü http adresi.", "Kvalita": "Kalite", "Střední (doporučená)": "Orta (önerilen)", "Nejlepší": "En iyi", "Nejmenší, pro pomalé připojení": "En küçük, yavaş bağlantı için", "Kamera na ONVIF neodpovídá. Zapni ho v jejím nastavení nebo vyplň adresu živého obrazu.": "Kamera ONVIF’e yanıt vermiyor. Ayarlarından aç veya canlı görüntünün adresini doldur.", "Kamera odmítla jméno nebo heslo": "Kamera adı veya şifreyi reddetti", "Kamera nenabídla žádný obraz": "Kamera hiç görüntü sunmadı", "Adresa živého obrazu musí začínat rtsp://": "Canlı görüntünün adresi rtsp:// ile başlamalı", "Adresa jednoho obrázku musí začínat http://": "Tek resmin adresi http:// ile başlamalı", "Zvoní přes vstup kamery": "Kameranın girişinden çalar", "Zapni, když je tlačítko zvonku zapojené do vstupu kamery. Zvonky s ONVIF jinak zvoní samy.": "Zil düğmesi kameranın girişine bağlıysa aç. ONVIF zilleri yoksa kendiliğinden çalar.", "Kamera události nedala": "Kamera olay bildirmedi"},
    "uk": {"Kamery": "Камери", "Kamery a videozvonky v domácí síti, které umí RTSP nebo ONVIF – to je většina značek. Obraz jde z kamery rovnou do Housecontrolu a nikam jinam.": "Камери та відеодзвінки в домашній мережі, які вміють RTSP або ONVIF, – це більшість марок. Зображення йде з камери просто в Housecontrol і більше нікуди.", "Adresa kamery": "Адреса камери", "IP adresa v domácí síti. V routeru jí nastav pevnou.": "IP-адреса в домашній мережі. Задай їй постійну в роутері.", "Jméno": "Ім’я", "Účet pro RTSP nebo ONVIF. U některých kamer se zakládá v jejich aplikaci a je jiný než účet k aplikaci.": "Обліковий запис для RTSP або ONVIF. У деяких камер його створюють у їхньому застосунку, і він інший, ніж обліковий запис застосунку.", "Heslo": "Пароль", "Adresa živého obrazu": "Адреса живого зображення", "Nemusíš vyplňovat, kamera s ONVIF ji řekne sama. Jinak třeba rtsp://192.168.1.60:554/stream1, najdeš ji v návodu kamery.": "Можна не заповнювати, камера з ONVIF скаже її сама. Інакше, наприклад, rtsp://192.168.1.60:554/stream1, знайдеш її в інструкції до камери.", "Adresa jednoho obrázku": "Адреса одного знімка", "Nemusíš vyplňovat. Adresa http, na které kamera vrací obrázek JPEG.": "Можна не заповнювати. Адреса http, за якою камера повертає знімок JPEG.", "Kvalita": "Якість", "Střední (doporučená)": "Середня (рекомендовано)", "Nejlepší": "Найкраща", "Nejmenší, pro pomalé připojení": "Найменша, для повільного з’єднання", "Kamera na ONVIF neodpovídá. Zapni ho v jejím nastavení nebo vyplň adresu živého obrazu.": "Камера не відповідає на ONVIF. Увімкни його в її налаштуваннях або заповни адресу живого зображення.", "Kamera odmítla jméno nebo heslo": "Камера відхилила ім’я або пароль", "Kamera nenabídla žádný obraz": "Камера не запропонувала жодного зображення", "Adresa živého obrazu musí začínat rtsp://": "Адреса живого зображення має починатися з rtsp://", "Adresa jednoho obrázku musí začínat http://": "Адреса одного знімка має починатися з http://", "Zvoní přes vstup kamery": "Дзвонить через вхід камери", "Zapni, když je tlačítko zvonku zapojené do vstupu kamery. Zvonky s ONVIF jinak zvoní samy.": "Увімкни, якщо кнопка дзвінка під’єднана до входу камери. Дзвінки з ONVIF інакше дзвонять самі.", "Kamera události nedala": "Камера не дала подій"},
    "vi": {"Kamery": "Camera", "Kamery a videozvonky v domácí síti, které umí RTSP nebo ONVIF – to je většina značek. Obraz jde z kamery rovnou do Housecontrolu a nikam jinam.": "Camera và chuông cửa có hình trong mạng gia đình hỗ trợ RTSP hoặc ONVIF – hầu hết các hãng đều có. Hình ảnh đi thẳng từ camera tới Housecontrol và không đi đâu khác.", "Adresa kamery": "Địa chỉ camera", "IP adresa v domácí síti. V routeru jí nastav pevnou.": "Địa chỉ IP trong mạng gia đình. Hãy đặt địa chỉ cố định cho nó trong bộ định tuyến.", "Jméno": "Tên", "Účet pro RTSP nebo ONVIF. U některých kamer se zakládá v jejich aplikaci a je jiný než účet k aplikaci.": "Tài khoản cho RTSP hoặc ONVIF. Ở một số camera, nó được tạo trong ứng dụng của camera và khác với tài khoản ứng dụng.", "Heslo": "Mật khẩu", "Adresa živého obrazu": "Địa chỉ hình ảnh trực tiếp", "Nemusíš vyplňovat, kamera s ONVIF ji řekne sama. Jinak třeba rtsp://192.168.1.60:554/stream1, najdeš ji v návodu kamery.": "Không bắt buộc, camera có ONVIF sẽ tự cho biết. Nếu không, ví dụ rtsp://192.168.1.60:554/stream1, bạn sẽ tìm thấy trong hướng dẫn của camera.", "Adresa jednoho obrázku": "Địa chỉ một ảnh", "Nemusíš vyplňovat. Adresa http, na které kamera vrací obrázek JPEG.": "Không bắt buộc. Địa chỉ http nơi camera trả về ảnh JPEG.", "Kvalita": "Chất lượng", "Střední (doporučená)": "Trung bình (khuyên dùng)", "Nejlepší": "Tốt nhất", "Nejmenší, pro pomalé připojení": "Nhỏ nhất, cho kết nối chậm", "Kamera na ONVIF neodpovídá. Zapni ho v jejím nastavení nebo vyplň adresu živého obrazu.": "Camera không trả lời qua ONVIF. Hãy bật trong cài đặt của camera hoặc điền địa chỉ hình ảnh trực tiếp.", "Kamera odmítla jméno nebo heslo": "Camera từ chối tên hoặc mật khẩu", "Kamera nenabídla žádný obraz": "Camera không cung cấp hình ảnh nào", "Adresa živého obrazu musí začínat rtsp://": "Địa chỉ hình ảnh trực tiếp phải bắt đầu bằng rtsp://", "Adresa jednoho obrázku musí začínat http://": "Địa chỉ một ảnh phải bắt đầu bằng http://", "Zvoní přes vstup kamery": "Đổ chuông qua đầu vào của camera", "Zapni, když je tlačítko zvonku zapojené do vstupu kamery. Zvonky s ONVIF jinak zvoní samy.": "Bật khi nút chuông được nối với đầu vào của camera. Chuông có ONVIF tự đổ chuông.", "Kamera události nedala": "Camera không cung cấp sự kiện"},
    "zh": {"Kamery": "摄像头", "Kamery a videozvonky v domácí síti, které umí RTSP nebo ONVIF – to je většina značek. Obraz jde z kamery rovnou do Housecontrolu a nikam jinam.": "家庭网络中支持 RTSP 或 ONVIF 的摄像头和可视门铃，大多数品牌都支持。画面从摄像头直接传到 Housecontrol，不会传到别处。", "Adresa kamery": "摄像头地址", "IP adresa v domácí síti. V routeru jí nastav pevnou.": "家庭网络中的 IP 地址。请在路由器中为它设置固定地址。", "Jméno": "用户名", "Účet pro RTSP nebo ONVIF. U některých kamer se zakládá v jejich aplikaci a je jiný než účet k aplikaci.": "RTSP 或 ONVIF 的账户。有些摄像头需在其应用中创建，与应用账户不同。", "Heslo": "密码", "Adresa živého obrazu": "实时画面地址", "Nemusíš vyplňovat, kamera s ONVIF ji řekne sama. Jinak třeba rtsp://192.168.1.60:554/stream1, najdeš ji v návodu kamery.": "不必填写，支持 ONVIF 的摄像头会自行提供。否则例如 rtsp://192.168.1.60:554/stream1，可在摄像头说明书中找到。", "Adresa jednoho obrázku": "单张图片地址", "Nemusíš vyplňovat. Adresa http, na které kamera vrací obrázek JPEG.": "不必填写。摄像头返回 JPEG 图片的 http 地址。", "Kvalita": "画质", "Střední (doporučená)": "中等（推荐）", "Nejlepší": "最佳", "Nejmenší, pro pomalé připojení": "最小，适合慢速连接", "Kamera na ONVIF neodpovídá. Zapni ho v jejím nastavení nebo vyplň adresu živého obrazu.": "摄像头没有响应 ONVIF。请在其设置中开启，或填写实时画面地址。", "Kamera odmítla jméno nebo heslo": "摄像头拒绝了用户名或密码", "Kamera nenabídla žádný obraz": "摄像头没有提供任何画面", "Adresa živého obrazu musí začínat rtsp://": "实时画面地址必须以 rtsp:// 开头", "Adresa jednoho obrázku musí začínat http://": "单张图片地址必须以 http:// 开头", "Zvoní přes vstup kamery": "通过摄像头输入响铃", "Zapni, když je tlačítko zvonku zapojené do vstupu kamery. Zvonky s ONVIF jinak zvoní samy.": "门铃按钮接在摄像头输入端时开启。支持 ONVIF 的门铃会自动响铃。", "Kamera události nedala": "摄像头未提供事件"}
  }
}
*/
const MEDIA = "http://www.onvif.org/ver10/media/wsdl", DEVICE = "http://www.onvif.org/ver10/device/wsdl";
const PORTS = [80, 2020, 8000, 8080, 8899, 5000];  // where cameras have ONVIF; most have it on the first one
const EVENTS = "http://www.onvif.org/ver10/events/wsdl", ADDRESSING = "http://www.w3.org/2005/08/addressing", NOTIFY = "http://docs.oasis-open.org/wsn/b-2";
const subs = {};    // camera -> {url of what the camera keeps for us, renew: when it has to be asked to go on}
const found = {};   // camera -> {address of its media service, the clock of the camera}

const all = (xml, name) => [...xml.matchAll(new RegExp(`<(?:[\\w-]+:)?${name}(\\s[^>]*)?>([\\s\\S]*?)</(?:[\\w-]+:)?${name}>`, "g"))]
  .map(m => ({attrs: m[1] || "", text: m[2]}));
const one = (xml, name) => (all(xml, name)[0] || {text: ""}).text.trim();
const plain = s => s.replace(/<!\[CDATA\[([\s\S]*?)\]\]>/g, "$1").replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&quot;/g, '"')
  .replace(/&apos;/g, "'").replace(/&amp;/g, "&").trim();
const safe = s => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");

/** One question by the ONVIF standard; the password goes only as a digest with the time of the camera. */
async function ask(d, url, body, shift, timeout = 8000, action = "") {
  let head = action ? `<Action xmlns="${ADDRESSING}" s:mustUnderstand="1">${action}</Action><To xmlns="${ADDRESSING}" s:mustUnderstand="1">${safe(url)}</To>` : "";
  if (d.user) {
    const nonce = hc.random(16), at = new Date(Date.now() + shift).toISOString().replace(/\.\d+Z$/, "Z");
    const digest = hc.base64(hc.sha1(hc.concat(nonce, hc.bytes(at), hc.bytes(d.password || ""))));
    const wss = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-";
    head += `<Security s:mustUnderstand="1" xmlns="${wss}wssecurity-secext-1.0.xsd"><UsernameToken><Username>${safe(d.user)}</Username>` +
      `<Password Type="${wss}username-token-profile-1.0#PasswordDigest">${digest}</Password><Nonce EncodingType="${wss}soap-message-security-1.0#Base64Binary">` +
      `${hc.base64(nonce)}</Nonce><Created xmlns="${wss}wssecurity-utility-1.0.xsd">${at}</Created></UsernameToken></Security>`;
  }
  const r = await hc.http({method: "POST", url, timeout, headers: {"Content-Type": `application/soap+xml; charset=utf-8${action && `; action="${action}"`}`},
    body: `<?xml version="1.0" encoding="UTF-8"?><s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope">${head && `<s:Header>${head}</s:Header>`}<s:Body>${body}</s:Body></s:Envelope>`});
  return {status: r.status, xml: r.text()};
}

const refused = r => r.status === 401 || r.status === 403 || /NotAuthorized|InvalidSecurity|FailedAuthentication/i.test(r.xml);

/** The address the camera gives can be from another network or without the port it is reached at: only its path counts. */
const here = (d, address) => address.replace(/^([a-z]+:\/\/)(?:[^/@]*@)?[^/:?]*/i, (_, scheme) => scheme + d.host);

/** The same with the port ONVIF was found at, when the camera does not say any. */
const at = (d, address, port) => here(d, address).replace(d.host, `${d.host}${/^http:\/\/[^/]*:\d/.test(address) ? "" : ":" + port}`);

/** Finds ONVIF on the camera: a question about the time needs no password. */
async function service(d) {
  if (found[d.host]) return found[d.host];
  for (const port of PORTS) {
    const url = `http://${d.host}:${port}/onvif/device_service`;
    let r;
    try {
      r = await ask({}, url, `<GetSystemDateAndTime xmlns="${DEVICE}"/>`, 0, 4000);
    } catch (e) {
      continue;
    }
    const utc = one(r.xml, "UTCDateTime");
    if (!/Envelope/.test(r.xml)) continue;
    const n = k => Number(one(utc, k));
    const time = utc ? Date.UTC(n("Year"), n("Month") - 1, n("Day"), n("Hour"), n("Minute"), n("Second")) : NaN;
    const shift = Number.isFinite(time) ? time - Date.now() : 0;
    const c = await ask(d, url, `<GetCapabilities xmlns="${DEVICE}"><Category>Media</Category></GetCapabilities>`, shift);
    if (refused(c)) throw new Error("Kamera odmítla jméno nebo heslo");
    const media = plain(one(one(c.xml, "Media"), "XAddr"));
    return found[d.host] = {shift, port, url, media: media ? at(d, media, port) : url};
  }
  throw new Error("Kamera na ONVIF neodpovídá. Zapni ho v jejím nastavení nebo vyplň adresu živého obrazu.");
}

/** Pictures the camera offers, from the largest. */
async function profiles(d) {
  const s = await service(d), r = await ask(d, s.media, `<GetProfiles xmlns="${MEDIA}"/>`, s.shift);
  if (refused(r)) throw new Error("Kamera odmítla jméno nebo heslo");
  const out = all(r.xml, "Profiles").map(p => {
    const v = one(p.text, "VideoEncoderConfiguration"), size = one(v, "Resolution");
    return {token: (p.attrs.match(/token="([^"]*)"/) || [])[1], codec: one(v, "Encoding"), width: Number(one(size, "Width")) || 0};
  }).filter(p => p.token && /H264|H265|HEVC/i.test(p.codec || "H264"));
  if (!out.length) throw new Error("Kamera nenabídla žádný obraz");
  return out.sort((a, b) => b.width - a.width);
}

/** What every browser can play and is not needlessly large, unless the administrator wants something else. */
function choose(list, quality) {
  const plays = list.filter(p => /H264/i.test(p.codec)), known = plays.length ? plays : list;
  if (quality === "best") return list[0];
  if (quality === "small") return known[known.length - 1];
  return known.find(p => p.width <= 1920) || known[known.length - 1];
}

async function uri(d, name, token) {
  const s = await service(d), setup = name === "GetStreamUri" ? `<StreamSetup><Stream xmlns="http://www.onvif.org/ver10/schema">RTP-Unicast</Stream>` +
    `<Transport xmlns="http://www.onvif.org/ver10/schema"><Protocol>RTSP</Protocol></Transport></StreamSetup>` : "";
  const r = await ask(d, s.media, `<${name} xmlns="${MEDIA}">${setup}<ProfileToken>${safe(token)}</ProfileToken></${name}>`, s.shift);
  return here(d, plain(one(r.xml, "Uri")));
}

/** What the camera says by itself. It keeps it for us and we come for it; the question waits until something happens. */
async function subscribe(d) {
  const s = await service(d);
  const c = await ask(d, s.url, `<GetCapabilities xmlns="${DEVICE}"><Category>Events</Category></GetCapabilities>`, s.shift);
  const events = plain(one(one(c.xml, "Events"), "XAddr"));
  if (!events) return null;
  const r = await ask(d, at(d, events, s.port), `<CreatePullPointSubscription xmlns="${EVENTS}"><InitialTerminationTime>PT10M</InitialTerminationTime></CreatePullPointSubscription>`,
    s.shift, 8000, EVENTS + "/EventPortType/CreatePullPointSubscriptionRequest");
  if (refused(r)) throw new Error("Kamera odmítla jméno nebo heslo");
  const url = plain(one(one(r.xml, "SubscriptionReference"), "Address"));
  return url ? subs[d.host] = {url: at(d, url, s.port), renew: Date.now() + 240000, motion: null, quiet: 0} : null;
}

const MOTION = /CellMotionDetector\/Motion|MotionAlarm|MotionDetect|VideoMotion|MyRuleDetector\/(People|Human|Person|Vehicle)|HumanShapeDetect|PeopleDetect/i;
const RING = /Visitor|door_?bell|ButtonPressed|CallButton|ButtonCall|RingButton/i;

/** {motion, ring} of the messages; the first ones only say how it is, nobody rings with them. */
function heard(xml, input) {
  const out = {};
  for (const m of all(xml, "NotificationMessage")) {
    const topic = plain(one(m.text, "Topic")), message = all(m.text, "Message").pop() || {attrs: "", text: ""};
    const whole = m.text, first = /PropertyOperation="(Initialized|Deleted)"/.test(whole);
    const values = [...one(message.text || whole, "Data").matchAll(/Name="([^"]*)"\s+Value="([^"]*)"|Value="([^"]*)"\s+Name="([^"]*)"/g)].map(x => [x[1] || x[4], x[2] ?? x[3]]);
    const on = values.some(([, v]) => /^(true|1|active|on)$/i.test(v)), off = values.length && values.every(([, v]) => /^(false|0|inactive|off)$/i.test(v));
    if (RING.test(topic) || input && /DigitalInput/i.test(topic)) { if (!first && (on || !values.length)) out.ring = true; }
    else if (MOTION.test(topic) && (on || off)) out.motion = on;
  }
  return out;
}

/** An address the administrator has written; a name and a password can be in it. */
function written(d, address, scheme, why) {
  const m = address.trim().match(/^([a-z]+):\/\/(?:([^/@:]*)(?::([^/@]*))?@)?(.*)$/i);
  if (!m || !scheme.test(m[1])) throw new Error(why);
  return {url: here(d, `${m[1]}://${m[4]}`), user: m[2] && decodeURIComponent(m[2]), password: m[3] && decodeURIComponent(m[3])};
}

definePlugin({
  camera: {
    /** Waits up to 10 s for something to happen; null = this camera never says anything */
    async events(ctx) {
      const d = ctx.device, s = await service(d), sub = subs[d.host] || await subscribe(d);
      if (!sub) return null;
      const r = await ask(d, sub.url, `<PullMessages xmlns="${EVENTS}"><Timeout>PT10S</Timeout><MessageLimit>50</MessageLimit></PullMessages>`, s.shift, 19000,
        EVENTS + "/PullPointSubscription/PullMessagesRequest").catch(e => ({status: 0, xml: "", e}));
      if (r.status !== 200 || /<(?:[\w-]+:)?Fault/.test(r.xml)) {
        delete subs[d.host];  // it has ended, or the camera was restarted
        delete found[d.host];
        throw r.e || new Error(refused(r) ? "Kamera odmítla jméno nebo heslo" : "Kamera události nedala");
      }
      if (Date.now() > sub.renew) {
        sub.renew = Date.now() + 240000;
        await ask(d, sub.url, `<Renew xmlns="${NOTIFY}"><TerminationTime>PT10M</TerminationTime></Renew>`, s.shift, 8000, "http://docs.oasis-open.org/wsn/bw-2/SubscriptionManager/RenewRequest").catch(() => null);
      }
      const out = heard(r.xml, d.input === "yes" || d.input === true);
      if (out.motion) sub.quiet = Date.now() + 60000;  // some never say that it has ended
      else if (out.motion === undefined && sub.quiet && Date.now() > sub.quiet) out.motion = false;
      if (out.motion === false) sub.quiet = 0;
      return out;
    },
    async state(ctx) {
      if (!ctx.device.stream && !ctx.device.snapshot) await profiles(ctx.device);
      return {online: true};
    },
    async source(ctx) {
      const d = ctx.device, out = {user: d.user || "", password: d.password || ""};
      const take = w => {
        if (w.user) Object.assign(out, {user: w.user, password: w.password || ""});
        return w.url;
      };
      if (d.snapshot) out.snapshot = take(written(d, d.snapshot, /^https?$/i, "Adresa jednoho obrázku musí začínat http://"));
      if (d.stream) {
        out.stream = take(written(d, d.stream, /^rtsps?$/i, "Adresa živého obrazu musí začínat rtsp://"));
        return out;
      }
      try {
        const p = choose(await profiles(d), d.quality);
        out.stream = await uri(d, "GetStreamUri", p.token);
        if (!out.snapshot) {
          const s = await uri(d, "GetSnapshotUri", p.token).catch(() => "");
          if (/^https?:/i.test(s)) out.snapshot = s;
        }
      } catch (e) {
        delete found[d.host];  // it may have got another port
        if (!out.snapshot) throw e;
      }
      if (!/^rtsps?:/i.test(out.stream || "")) delete out.stream;
      if (!out.stream && !out.snapshot) throw new Error("Kamera nenabídla žádný obraz");
      return out;
    },
  },
});
