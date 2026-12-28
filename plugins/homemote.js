/* housecontrol-plugin
{
  "api": 1,
  "id": "homemote",
  "name": "Homemote",
  "version": "1.0.1",
  "author": "tlkounev",
  "description": "Televize a boxy s Google TV nebo Android TV přes server Homemote.",
  "kinds": ["tv"],
  "device_ports": [888],
  "device": [
    {"key": "host", "label": "Adresa serveru Homemote", "type": "host", "hint": "IP adresa v domácí síti, bez portu. Homemote musí běžet na portu 888."}
  ],
  "signin": [
    {"key": "password", "label": "Heslo do Homemote", "type": "secret", "hint": "Neuloží se. Homemote podle něj vydá klíč, který v něm můžeš kdykoli odhlásit."}
  ],
  "i18n": {
    "en": {
      "Televize a boxy s Google TV nebo Android TV přes server Homemote.": "Televisions and boxes with Google TV or Android TV through a Homemote server.",
      "Adresa serveru Homemote": "Address of the Homemote server",
      "IP adresa v domácí síti, bez portu. Homemote musí běžet na portu 888.": "IP address in the home network, without a port. Homemote has to run on port 888.",
      "Heslo do Homemote": "Homemote password",
      "Neuloží se. Homemote podle něj vydá klíč, který v něm můžeš kdykoli odhlásit.": "It is not stored. Homemote gives out a key for it, which you can sign out there any time.",
      "Homemote na adrese {0} neodpovídá": "Homemote at {0} does not answer",
      "Homemote Housecontrol odhlásil, přidej televizi znovu": "Homemote has signed Housecontrol out, add the television again",
      "Televize už v Homemote není": "The television is no longer in Homemote",
      "Homemote odpověděl {0}": "Homemote answered {0}",
      "V Homemote není žádná spárovaná televize": "There is no paired television in Homemote"
    },
    "sk": {
      "Televize a boxy s Google TV nebo Android TV přes server Homemote.": "Televízory a boxy s Google TV alebo Android TV cez server Homemote.",
      "Adresa serveru Homemote": "Adresa servera Homemote",
      "IP adresa v domácí síti, bez portu. Homemote musí běžet na portu 888.": "IP adresa v domácej sieti, bez portu. Homemote musí bežať na porte 888.",
      "Heslo do Homemote": "Heslo do Homemote",
      "Neuloží se. Homemote podle něj vydá klíč, který v něm můžeš kdykoli odhlásit.": "Neuloží sa. Homemote podľa neho vydá kľúč, ktorý v ňom môžeš kedykoľvek odhlásiť.",
      "Homemote na adrese {0} neodpovídá": "Homemote na adrese {0} neodpovedá",
      "Homemote Housecontrol odhlásil, přidej televizi znovu": "Homemote Housecontrol odhlásil, pridaj televízor znova",
      "Televize už v Homemote není": "Televízor už v Homemote nie je",
      "Homemote odpověděl {0}": "Homemote odpovedal {0}",
      "V Homemote není žádná spárovaná televize": "V Homemote nie je žiadny spárovaný televízor"
    }
  }
}
*/
// API of the server: https://github.com/tlkounev/homemote/blob/main/API.md
async function api(host, token, method, path, body) {
  let r;
  try {
    r = await hc.http({method, url: `http://${host}:888/api${path}`, body: body ? JSON.stringify(body) : undefined, timeout: 15000,
      headers: {...(body ? {"Content-Type": "application/json"} : {}), ...(token ? {Authorization: `Bearer ${token}`} : {})}});
  } catch (e) {
    throw new Error(`Homemote na adrese ${host} neodpovídá`);
  }
  let j = null;
  try { j = r.json(); } catch (e) { /* handled below */ }
  if (r.status === 401 && token) throw new Error("Homemote Housecontrol odhlásil, přidej televizi znovu");
  if (r.status === 404 && token) throw new Error("Televize už v Homemote není");
  if (r.status >= 400 || !j) throw new Error((j && j.error) || `Homemote odpověděl ${r.status}`);
  return j;
}

const NAMES = {enter: "KEYCODE_ENTER"};
const HOLD = {press: "SHORT", down: "START_LONG", up: "END_LONG"};
const tv = (ctx, method, path, body) =>
  api(ctx.device.host, ctx.device.token, method, `/tvs/${encodeURIComponent(ctx.device.tv)}${path}`, body);

definePlugin({
  server: {
    async signin(ctx, {host, password}) {
      const {token} = await api(host, null, "POST", "/auth/login", {password, device_name: "Housecontrol", kind: "browser"});
      const list = (await api(host, token, "GET", "/tvs")).filter(t => t.adopted && t.paired);
      if (!list.length) {
        await api(host, token, "POST", "/auth/logout");
        throw new Error("V Homemote není žádná spárovaná televize");
      }
      return list.map(t => {
        const i = t.device_info || {};
        return {uid: t.id, kind: "tv", name: t.name, model: [i.manufacturer, i.model].filter(Boolean).join(" "), secret: {token, tv: t.id}};
      });
    },
  },
  tv: {
    async state(ctx) {
      const t = await tv(ctx, "GET", "");
      return {on: !!t.online && t.is_on !== false, typed: (t.ime && t.ime.value) || ""};
    },
    key: (ctx, key, how) => tv(ctx, "POST", "/key", {key: NAMES[key] || key, direction: HOLD[how]}),
    text: (ctx, text) => tv(ctx, "POST", "/text", {text}),
    async inputs(ctx) { return (await tv(ctx, "GET", "/inputs")).map(i => ({value: i.id, name: i.label})); },
    input: (ctx, id) => tv(ctx, "POST", "/inputs/select", {id}),
  },
});
