// Finds the texts of the web UI. The pages are written in Czech; a text in another language is put in its place when the page is
// served (backend/app/i18n.py), so the pages have no calls of a translating function and names typed by people are never translated.
//
//   npm install && node extract.mjs          writes ../backend/app/i18n/pages.json: where the texts are, and the texts of the plugins
//
// A string without Czech letters can be a part of the program, words.json says which are texts.
//
// Run it after every change of a page (a test compares the checksum). A new text then has to be added to backend/app/i18n/*.json.
import {createHash} from "node:crypto";
import {readFileSync, readdirSync, writeFileSync} from "node:fs";
import {parse} from "acorn";
import {ancestor} from "acorn-walk";
import {parse as parseHtml} from "parse5";

const STATIC = new URL("../backend/app/static/", import.meta.url), PLUGINS = new URL("../plugins/", import.meta.url), OUT = new URL("../backend/app/i18n/pages.json", import.meta.url);
const ATTRS = new Set(["title", "placeholder", "aria-label", "alt"]);
const CZ = /[ěščřžýáíéúůťďňóĚŠČŘŽÝÁÍÉÚŮŤĎŇÓ]/, LETTER = /\p{L}{2}/u;
const {texts, not, plugins: pluginTexts, plugins_not: pluginNot} = JSON.parse(readFileSync(new URL("words.json", import.meta.url), "utf8"));
const TEXTS = new Set(texts), NOT = new Set(not), maybe = new Map();
const isText = k => {
  const bare = k.replace(/\{\d+\}/g, "").trim();
  if (!LETTER.test(bare) || NOT.has(k)) return false;
  if (CZ.test(bare) || TEXTS.has(k)) return true;
  if (/^[A-Z]|\s/.test(bare)) maybe.set(k, (maybe.get(k) || 0) + 1);
  return false;
};

/** Runs of text in a piece of HTML. chars: [{c, s, e, hole}] = decoded characters with their place in the file; a hole is ${…}. */
function runs(chars) {
  const out = [];
  let run = [], tag = false, quote = "", name = "", attr = false;
  const flush = () => { if (run.length) out.push(run); run = []; };
  for (let i = 0; i < chars.length; i++) {
    const x = chars[i], c = x.hole ? "" : x.c;
    if (!tag) {
      if (c === "<" && i + 1 < chars.length && /[a-z/!]/i.test(chars[i + 1].c || "")) { flush(); tag = true; name = ""; }
      else run.push(x);
    } else if (quote) {
      if (c === quote) { if (attr) flush(); quote = ""; attr = false; name = ""; } else if (attr) run.push(x);
    } else if (c === ">") { tag = false; name = ""; }
    else if ((c === '"' || c === "'") && name.endsWith("=")) { quote = c; attr = ATTRS.has(name.slice(0, -1)); }
    else if (/[\w=-]/.test(c)) name += c; else name = "";
  }
  flush();
  return out;
}

function message(run, kind, src = "") {
  let a = 0, b = run.length;
  const blank = x => !x.hole && /\s/.test(x.c);
  while (a < b && blank(run[a])) a++;
  while (b > a && blank(run[b - 1])) b--;
  const r = run.slice(a, b), holes = [];
  if (!r.length) return null;
  const before = src.slice(Math.max(0, r[0].s - 40), r[0].s);
  const k = r.map(x => x.hole ? `{${holes.push([x.s, x.e]) - 1}}` : x.c).join("");
  // the same Czech word for one and for more: in the heading of a table it is one
  if (k === "Zařízení" && /<(th|h2 class="sp" id="s_title")>$/.test(before)) return {s: r[0].s, e: r.at(-1).e, k: "Zařízení (jedno)", kind};
  return isText(k) ? {s: r[0].s, e: r.at(-1).e, k, kind, ...(holes.length && {holes})} : null;
}

/** Characters of a string or a template as written in the source, with escapes decoded. */
function decoded(src, s, e) {
  const out = [];
  for (let i = s; i < e;) {
    let n = 1;
    if (src[i] === "\\") n = src[i + 1] === "u" ? (src[i + 2] === "{" ? src.indexOf("}", i) - i + 1 : 6) : src[i + 1] === "x" ? 4 : 2;
    const c = n === 1 ? src[i] : Function(`return \`${src.slice(i, i + n)}\``)();
    out.push({c, s: i, e: i + n});
    i += n;
  }
  return out;
}

function script(src, base) {
  const found = [], tree = parse(src, {ecmaVersion: "latest"});
  const at = m => m && found.push({...m, s: m.s + base, e: m.e + base, ...(m.holes && {holes: m.holes.map(([a, b]) => [a + base, b + base])})});
  ancestor(tree, {
    Literal(n, _, up) {
      if (typeof n.value !== "string") return;
      const p = up.at(-2);
      if (p && p.type === "Property" && p.key === n && p.value !== n) return;
      for (const r of runs(decoded(src, n.start + 1, n.end - 1))) at(message(r, src[n.start], src));
    },
    TemplateLiteral(n) {
      const chars = n.quasis.flatMap((q, i) => [...decoded(src, q.start, q.end), ...(i < n.expressions.length ? [{hole: 1, c: "", s: q.end, e: n.quasis[i + 1].start}] : [])]);
      for (const r of runs(chars)) at(message(r, "`", src));
    },
  });
  return found;
}

function page(file) {
  const src = readFileSync(new URL(file, STATIC), "utf8"), found = [];
  const plain = (s, e) => Array.from({length: e - s}, (_, i) => ({c: src[s + i], s: s + i, e: s + i + 1}));
  (function walk(n) {
    const loc = n.sourceCodeLocation;
    if (n.nodeName === "#text" && loc) { const m = message(plain(loc.startOffset, loc.endOffset), "html", src); if (m) found.push(m); }
    if (loc && n.attrs) for (const a of n.attrs) if (ATTRS.has(a.name)) {
      const l = loc.attrs[a.name], m = message(plain(l.startOffset + a.name.length + 2, l.endOffset - 1), "html");
      if (m) found.push(m);
    }
    if (n.nodeName === "style") return;
    if (n.nodeName === "script") { for (const t of n.childNodes) found.push(...script(src.slice(t.sourceCodeLocation.startOffset, t.sourceCodeLocation.endOffset), t.sourceCodeLocation.startOffset)); return; }
    for (const c of n.childNodes || []) walk(c);
  })(parseHtml(src, {sourceCodeLocationInfo: true}));
  // offsets in characters (code points), as Python counts them
  const cp = new Uint32Array(src.length + 1);
  for (let i = 0, n = 0; i < src.length; i++) { cp[i] = n; if (!(src.charCodeAt(i) >= 0xd800 && src.charCodeAt(i) < 0xdc00)) n++; cp[i + 1] = n; }
  const texts = found.sort((a, b) => a.s - b.s || b.e - a.e).map(m => [cp[m.s], cp[m.e], m.kind, m.k, ...(m.holes ? [m.holes.map(([a, b]) => [cp[a], cp[b]])] : [])]);
  return {sha256: createHash("sha256").update(src).digest("hex"), texts};
}

/** Texts of a plugin: its description (fields shown to the administrator) and what its program sends. */
function plugin(file) {
  const src = readFileSync(new URL(file, PLUGINS), "utf8"), end = src.indexOf("*/") + 2, found = new Set();
  const m = JSON.parse(src.slice(src.indexOf("{"), end - 2)), ok = new Set(pluginTexts), no = new Set(pluginNot);
  for (const k of ["name", "description", "setup", "login"]) if (m[k]) found.add(m[k]);
  for (const f of ["settings", "device", "signin"].flatMap(k => m[k] || [])) for (const k of ["label", "hint"]) if (f[k] && LETTER.test(f[k])) found.add(f[k]);
  const add = k => {
    k = k.trim();
    const bare = k.replace(/\{\d+\}/g, "");
    if (no.has(k)) return;
    if (LETTER.test(bare) && (CZ.test(bare) || ok.has(k))) found.add(k);
    else if (/^[A-Z][a-z]|[a-z]+ [a-z]/.test(bare)) maybe.set(k, 1);
  };
  ancestor(parse(src.slice(end), {ecmaVersion: "latest"}), {
    Literal(n) { if (typeof n.value === "string") add(n.value); },
    TemplateLiteral(n) { add(n.quasis.map((q, i) => q.value.cooked + (i < n.expressions.length ? `{${i}}` : "")).join("")); },
  });
  return {sha256: createHash("sha256").update(src.slice(end)).digest("hex"), texts: [...found]};
}

const pages = Object.fromEntries(["index.html", "invite.html"].map(f => [f, page(f)]));
const plugins = Object.fromEntries(readdirSync(PLUGINS).filter(f => f.endsWith(".js")).sort().map(f => [f.slice(0, -3), plugin(f)]));
writeFileSync(OUT, "{\n" + Object.entries(pages).map(([f, p]) => `${JSON.stringify(f)}: {"sha256": "${p.sha256}", "texts": [\n${p.texts.map(t => JSON.stringify(t)).join(",\n")}\n]}`).join(",\n") + ",\n\"plugins\": " + JSON.stringify(plugins, null, 1) + "\n}\n");
const keys = new Set(Object.values(pages).flatMap(p => p.texts.map(t => t[3])));
console.log(`${keys.size} texts`);
if (maybe.size) {
  console.error("Is it a text or a part of the program? Add these to words.json:\n" + [...maybe.keys()].map(k => "  " + JSON.stringify(k)).join("\n"));
  process.exit(1);
}
