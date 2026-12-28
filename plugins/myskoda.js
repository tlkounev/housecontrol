/* housecontrol-plugin
{
  "api": 1,
  "id": "myskoda",
  "name": "MyŠkoda",
  "version": "1.0.1",
  "author": "tlkounev",
  "description": "Údaje o autě z oficiálního rozhraní Škody: zámek, dveře a okna, palivo, dojezd, stav tachometru a místo parkování. Rozhraní je jen pro osobní použití.",
  "kinds": ["car"],
  "internet_hosts": ["public.api.connect.skoda-auto.cz"],
  "device": [
    {"key": "vin", "label": "VIN", "hint": "17 znaků, najdeš ho v aplikaci MyŠkoda nebo v technickém průkazu."}
  ],
  "signin": [
    {"key": "key", "label": "Klíč k rozhraní (API key)", "type": "secret", "hint": "Vytvoříš ho v aplikaci MyŠkoda 8.16 nebo novější, odkaz: go.skoda.eu/api-keys. Vyber u něj tohle auto."}
  ],
  "i18n": {
    "en": {
      "Údaje o autě z oficiálního rozhraní Škody: zámek, dveře a okna, palivo, dojezd, stav tachometru a místo parkování. Rozhraní je jen pro osobní použití.": "Data about the car from the official Škoda interface: lock, doors and windows, fuel, range, mileage and the parking place. The interface is for personal use only.",
      "VIN": "VIN",
      "17 znaků, najdeš ho v aplikaci MyŠkoda nebo v technickém průkazu.": "17 characters, you find it in the MyŠkoda app or in the registration certificate.",
      "Klíč k rozhraní (API key)": "Key to the interface (API key)",
      "Vytvoříš ho v aplikaci MyŠkoda 8.16 nebo novější, odkaz: go.skoda.eu/api-keys. Vyber u něj tohle auto.": "Create it in the MyŠkoda app 8.16 or newer, link: go.skoda.eu/api-keys. Choose this car for it.",
      "Platnost klíče skončila. Vytvoř v aplikaci MyŠkoda nový a přidej auto znovu.": "The key has expired. Create a new one in the MyŠkoda app and add the car again.",
      "Klíč neplatí pro tohle auto.": "The key is not valid for this car.",
      "Škoda dovoluje jen omezený počet dotazů za hodinu, zkusím to později.": "Škoda allows only a limited number of requests an hour, trying again later.",
      "Server Škody neodpovídá": "The Škoda server does not answer",
      "Klíč neplatí": "The key is not valid",
      "Auto s tímhle VIN Škoda nezná": "Škoda does not know a car with this VIN",
      "Server Škody odpověděl {0}": "The Škoda server answered {0}",
      "dveře": "doors",
      "okna": "windows",
      "kufr": "boot",
      "kapota": "bonnet",
      "střešní okno": "sunroof",
      "VIN má 17 znaků, číslic a písmen bez I, O a Q": "A VIN has 17 characters, digits and letters without I, O and Q",
      "Auto": "Car"
    },
    "sk": {
      "Údaje o autě z oficiálního rozhraní Škody: zámek, dveře a okna, palivo, dojezd, stav tachometru a místo parkování. Rozhraní je jen pro osobní použití.": "Údaje o aute z oficiálneho rozhrania Škody: zámok, dvere a okná, palivo, dojazd, stav tachometra a miesto parkovania. Rozhranie je len na osobné použitie.",
      "VIN": "VIN",
      "17 znaků, najdeš ho v aplikaci MyŠkoda nebo v technickém průkazu.": "17 znakov, nájdeš ho v aplikácii MyŠkoda alebo v technickom preukaze.",
      "Klíč k rozhraní (API key)": "Kľúč k rozhraniu (API key)",
      "Vytvoříš ho v aplikaci MyŠkoda 8.16 nebo novější, odkaz: go.skoda.eu/api-keys. Vyber u něj tohle auto.": "Vytvoríš ho v aplikácii MyŠkoda 8.16 alebo novšej, odkaz: go.skoda.eu/api-keys. Vyber pri ňom toto auto.",
      "Platnost klíče skončila. Vytvoř v aplikaci MyŠkoda nový a přidej auto znovu.": "Platnosť kľúča sa skončila. Vytvor v aplikácii MyŠkoda nový a pridaj auto znova.",
      "Klíč neplatí pro tohle auto.": "Kľúč neplatí pre toto auto.",
      "Škoda dovoluje jen omezený počet dotazů za hodinu, zkusím to později.": "Škoda dovoľuje len obmedzený počet dopytov za hodinu, skúsim to neskôr.",
      "Server Škody neodpovídá": "Server Škody neodpovedá",
      "Klíč neplatí": "Kľúč neplatí",
      "Auto s tímhle VIN Škoda nezná": "Auto s týmto VIN Škoda nepozná",
      "Server Škody odpověděl {0}": "Server Škody odpovedal {0}",
      "dveře": "dvere",
      "okna": "okná",
      "kufr": "kufor",
      "kapota": "kapota",
      "střešní okno": "strešné okno",
      "VIN má 17 znaků, číslic a písmen bez I, O a Q": "VIN má 17 znakov, číslic a písmen bez I, O a Q",
      "Auto": "Auto"
    }
  }
}
*/
// MyŠkoda Public API, https://public.api.connect.skoda-auto.cz/docs – 20 requests an hour for one car, so everything is read at once.
const BASE = "https://public.api.connect.skoda-auto.cz/api/v1/vehicles/";
const PROBLEMS = {
  "api-key-expired": "Platnost klíče skončila. Vytvoř v aplikaci MyŠkoda nový a přidej auto znovu.",
  "api-key-not-authorized": "Klíč neplatí pro tohle auto.",
  "rate-limit-exceeded": "Škoda dovoluje jen omezený počet dotazů za hodinu, zkusím to později.",
};

async function read(vin, key) {
  let r;
  try {
    r = await hc.http({url: BASE + encodeURIComponent(vin), headers: {"X-API-Key": key, Accept: "application/json"}, timeout: 30000});
  } catch (e) {
    throw new Error("Server Škody neodpovídá");
  }
  let j = null;
  try { j = r.json(); } catch (e) { /* handled below */ }
  if (r.status !== 200 || !j || !j.vehicle) {
    const known = Object.keys(PROBLEMS).find(k => String(j && j.type).endsWith(k));
    throw new Error(PROBLEMS[known] || (r.status === 401 ? "Klíč neplatí" : r.status === 429 ? PROBLEMS["rate-limit-exceeded"]
      : r.status === 404 ? "Auto s tímhle VIN Škoda nezná" : `Server Škody odpověděl ${r.status}`));
  }
  return {car: j.vehicle, expires: Date.parse(r.headers["x-api-key-expires-at"] || "") || null};
}

const yes = (v, a, b) => v === a ? true : v === b ? false : null;

function state({car, expires}) {
  const s = car.status || {}, all = s.overall || {}, part = s.detail || {}, fuel = car.fuelStatus || {}, engine = fuel.primaryEngineRange || {};
  const second = fuel.secondaryEngineRange || {}, park = car.parkingPosition || {}, gps = park.gpsCoordinates;
  const battery = ((((car.charging || {}).status || {}).battery) || {}).stateOfChargeInPercent;
  const parts = [["dveře", all.doors], ["okna", all.windows], ["kufr", part.trunk], ["kapota", part.bonnet], ["střešní okno", part.sunroof]];
  const seen = parts.some(([, v]) => v === "OPEN" || v === "CLOSED");
  return {
    locked: yes(all.locked, "YES", "NO"),
    open: seen ? parts.filter(([, v]) => v === "OPEN").map(([n]) => n) : null,
    lights: yes(all.lights, "ON", "OFF"),
    fuel: engine.currentFuelLevelInPercent ?? null,
    battery: battery ?? engine.currentSoCInPercent ?? second.currentSoCInPercent ?? null,
    range: fuel.totalRangeInKm ?? engine.remainingRangeInKm ?? null,
    mileage: (car.odometer || {}).mileageInKm ?? null,
    moving: yes(park.state, "IN_MOTION", "PARKED"),
    position: gps ? {lat: gps.latitude, lon: gps.longitude, address: park.formattedAddress || ""} : null,
    time: Date.parse(s.carCapturedTimestamp || fuel.carCapturedTimestamp || (car.odometer || {}).carCapturedTimestamp || "") || null,
    expires,
  };
}

definePlugin({
  server: {
    async signin(ctx, {vin, key}) {
      vin = String(vin).replace(/\s/g, "").toUpperCase();
      if (!/^[A-HJ-NPR-Z0-9]{17}$/.test(vin)) throw new Error("VIN má 17 znaků, číslic a písmen bez I, O a Q");
      const {car} = await read(vin, String(key).trim());
      return [{uid: vin, kind: "car", name: car.name || "Auto", model: car.licensePlate || "", secret: {vin, key: String(key).trim()}}];
    },
  },
  car: {
    state: async ctx => state(await read(ctx.device.vin, ctx.device.key)),
  },
});
