// Pure logic for the Explore page: filters, sorting, URL state, CSV export and data freshness.
// No DOM access here, so everything is covered by test/explore.test.mjs.

import { STORES, STORE_MAP, WINE_TYPES, foldText } from "./core.js";

export const EXPLORE_TYPES = ["red", "white", "rose", "sparkling", "sweet", "fortified", "other"];
export const SORT_KEYS = ["rating", "ratings_count", "price_eur", "regular_price_eur", "shelf75", "deal75",
  "discount", "title", "store", "bonus_end_date"];
export const STALE_AFTER_DAYS = 2;

export const DEFAULT_FILTERS = Object.freeze({
  stores: [], types: [], promo: false, minRating: null, minCount: null, minPrice: null, maxPrice: null,
  countries: [], grapes: [], inStock: false, ratedOnly: true, q: "", sort: "-rating",
});

const num = (v) => {
  if (v === null || v === undefined || v === "") return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
};
const list = (v) => (v ? v.split(",").map((s) => s.trim()).filter(Boolean) : []);
const round2 = (n) => Math.round(n * 100) / 100;

export function parseQuery(search) {
  const p = new URLSearchParams(search || "");
  const sort = p.get("sort") || DEFAULT_FILTERS.sort;
  return {
    ...DEFAULT_FILTERS,
    stores: list(p.get("store")).filter((s) => STORE_MAP[s]),
    types: list(p.get("type")).filter((t) => EXPLORE_TYPES.includes(t)),
    promo: p.get("promo") === "1",
    minRating: num(p.get("minRating")),
    minCount: num(p.get("minCount")),
    minPrice: num(p.get("minPrice")),
    maxPrice: num(p.get("maxPrice")),
    countries: list(p.get("country")),
    grapes: list(p.get("grape")),
    inStock: p.get("inStock") === "1",
    ratedOnly: p.get("all") !== "1",
    q: (p.get("q") || "").trim(),
    sort: SORT_KEYS.includes(sort.replace(/^-/, "")) ? sort : DEFAULT_FILTERS.sort,
  };
}

export function toQuery(f) {
  const enc = encodeURIComponent;
  const parts = [];
  const add = (k, v) => parts.push(`${k}=${v}`);
  if (f.stores?.length) add("store", f.stores.map(enc).join(","));
  if (f.types?.length) add("type", f.types.map(enc).join(","));
  if (f.promo) add("promo", "1");
  for (const k of ["minRating", "minCount", "minPrice", "maxPrice"]) if (f[k] !== null && f[k] !== undefined) add(k, String(f[k]));
  if (f.countries?.length) add("country", f.countries.map(enc).join(","));
  if (f.grapes?.length) add("grape", f.grapes.map(enc).join(","));
  if (f.inStock) add("inStock", "1");
  if (f.ratedOnly === false) add("all", "1");
  if (f.q) add("q", enc(f.q));
  if (f.sort && f.sort !== DEFAULT_FILTERS.sort) add("sort", enc(f.sort));
  return parts.join("&");
}

export function isPromoNow(w, today) {
  if (!w.is_offer && !w.is_multibuy) return false;
  if (w.bonus_start_date && w.bonus_start_date > today) return false;
  if (w.bonus_end_date && w.bonus_end_date < today) return false;
  return true;
}

export function shelfPer75(w) {
  return w.volume_ml > 0 && w.price_eur > 0 ? round2((w.price_eur / w.volume_ml) * 750) : null;
}

export function dealPer75(w, today) {
  if (!isPromoNow(w, today) || !(w.volume_ml > 0)) return null;
  const unit = w.is_multibuy && w.multibuy_effective_unit_eur ? w.multibuy_effective_unit_eur : w.price_eur;
  return unit > 0 ? round2((unit / w.volume_ml) * 750) : null;
}

export function discountPct(w, today) {
  if (!isPromoNow(w, today)) return null;
  let pct = null;
  if (w.is_multibuy && w.multibuy_effective_unit_eur && w.price_eur) pct = 1 - w.multibuy_effective_unit_eur / w.price_eur;
  else if (w.regular_price_eur && w.price_eur) pct = 1 - w.price_eur / w.regular_price_eur;
  if (pct === null) return null;
  const whole = Math.round(pct * 100);
  return whole > 0 ? whole : null;
}

export function filterRows(rows, f, today) {
  const q = foldText(f.q || "");
  return rows.filter((w) => {
    if (f.ratedOnly && !(w.rating > 0)) return false;
    if (f.stores?.length && !f.stores.includes(w.store)) return false;
    if (f.types?.length && !f.types.includes(w.wine_type)) return false;
    if (f.promo && !isPromoNow(w, today)) return false;
    if (f.minRating !== null && f.minRating !== undefined && !((w.rating || 0) >= f.minRating)) return false;
    if (f.minCount !== null && f.minCount !== undefined && !((w.ratings_count || 0) >= f.minCount)) return false;
    if (f.minPrice !== null && f.minPrice !== undefined && !(w.price_eur >= f.minPrice)) return false;
    if (f.maxPrice !== null && f.maxPrice !== undefined && !(w.price_eur <= f.maxPrice)) return false;
    if (f.countries?.length && !f.countries.includes(w.country)) return false;
    if (f.grapes?.length && !f.grapes.includes(w.main_grape)) return false;
    if (f.inStock && w.in_stock === false) return false;
    if (q && !foldText(`${w.title} ${w.brand || ""} ${w.vivino_name || ""}`).includes(q)) return false;
    return true;
  });
}

function sortValue(w, key, today) {
  switch (key) {
    case "shelf75": return shelfPer75(w);
    case "deal75": return dealPer75(w, today);
    case "discount": return discountPct(w, today);
    case "rating": return w.rating > 0 ? w.rating : null;
    case "ratings_count": return w.ratings_count > 0 ? w.ratings_count : null;
    case "store": return STORE_MAP[w.store]?.label || w.store || null;
    default: return w[key] ?? null;
  }
}

export function sortRows(rows, sort, today) {
  const desc = sort.startsWith("-");
  const key = sort.replace(/^-/, "");
  const keyed = rows.map((w) => [sortValue(w, key, today), w]);
  keyed.sort(([a, wa], [b, wb]) => {
    if (a === null && b === null) return (wa.title || "").localeCompare(wb.title || "");
    if (a === null) return 1; // missing values last, whichever direction
    if (b === null) return -1;
    const c = typeof a === "string" ? a.localeCompare(b) : a - b;
    return (desc ? -c : c) || (wa.title || "").localeCompare(wb.title || "");
  });
  return keyed.map(([, w]) => w);
}

const typeLabel = (id) => WINE_TYPES.find((t) => t.id === id)?.label || id || "";
const dec = (n, digits = 2) => (n === null || n === undefined || n === "" ? "" : Number(n).toFixed(digits).replace(".", ","));

export const CSV_COLUMNS = [
  ["Wine", (w) => w.title],
  ["Store", (w) => STORE_MAP[w.store]?.label || w.store],
  ["Colour", (w) => typeLabel(w.wine_type)],
  ["Country", (w) => w.country],
  ["Region", (w) => w.region],
  ["Grape", (w) => w.main_grape],
  ["Size (ml)", (w) => w.volume_ml],
  ["Price", (w) => dec(w.price_eur)],
  ["Regular price", (w) => dec(w.regular_price_eur)],
  ["Promo", (w, t) => (isPromoNow(w, t) ? w.discount_desc || w.multibuy_desc || "yes" : "")],
  ["Promo ends", (w, t) => (isPromoNow(w, t) ? w.bonus_end_date : "")],
  ["Price per 75 cl", (w) => dec(shelfPer75(w))],
  ["Deal price per 75 cl", (w, t) => dec(dealPer75(w, t))],
  ["Discount %", (w, t) => discountPct(w, t)],
  ["Vivino rating", (w) => dec(w.rating > 0 ? w.rating : null, 1)],
  ["Ratings", (w) => (w.ratings_count > 0 ? w.ratings_count : "")],
  ["In stock", (w) => (w.in_stock === false ? "no" : "yes")],
  ["Shop link", (w) => safeUrl(w.product_url) || ""],
  ["Vivino link", (w) => (Number.isInteger(w.vivino_wine_id) ? `https://www.vivino.com/w/${w.vivino_wine_id}` : "")],
  ["Data from", (w, t, dates) => dates?.[w.store] || ""],
];

function csvField(v) {
  let s = v === null || v === undefined ? "" : String(v);
  if (/^[=+\-@\t\r]/.test(s)) s = `'${s}`; // Excel would read "-25% vanaf 6 st" or "=..." as a formula
  return /[;"\r\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
}

// Semicolon-separated, decimal comma, BOM: opens as columns in Belgian/Dutch Excel.
export function toCsv(rows, today, dates = {}) {
  const lines = [CSV_COLUMNS.map(([label]) => label).join(";")];
  for (const w of rows) lines.push(CSV_COLUMNS.map(([, get]) => csvField(get(w, today, dates))).join(";"));
  return "\uFEFF" + lines.join("\r\n") + "\r\n";
}

const dayDiff = (a, b) => Math.round((Date.parse(`${b}T00:00:00Z`) - Date.parse(`${a}T00:00:00Z`)) / 86400000);

export function freshness(stores, today) {
  if (!stores) return [];
  return STORES.filter((s) => stores[s.id]?.last_updated).map((s) => {
    const date = stores[s.id].last_updated;
    return { id: s.id, name: s.shortLabel, date, stale: dayDiff(date, today) > STALE_AFTER_DAYS };
  });
}

// "Prices from: Delhaize 26/12 / Carrefour 25/12" (HTML; stale stores in the warning style).
export function formatFreshLine(entries) {
  if (!entries?.length) return "";
  const esc = (s) => String(s).replace(/[&<>]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" })[c]);
  const parts = entries.map((e) => {
    const text = `${esc(e.name)} ${e.date.slice(8, 10)}/${e.date.slice(5, 7)}`;
    return e.stale ? `<span class="fresh-stale">${text}</span>` : text;
  });
  return `Prices from: ${parts.join(" / ")}`;
}

// Store-supplied links: only http(s), so a "javascript:" URL can never become a link.
export function safeUrl(u) {
  return typeof u === "string" && /^https?:\/\//i.test(u.trim()) ? u.trim() : null;
}

// A shared link may name countries/grapes that aren't in today's data; the page has one
// picker each, so keep at most one known value.
export function cleanFilters(f, rows) {
  const known = (key, vals) => vals.filter((v) => rows.some((w) => w[key] === v)).slice(0, 1);
  return { ...f, countries: known("country", f.countries || []), grapes: known("main_grape", f.grapes || []) };
}

// Excel download: same rows as the table, real numbers, plus an "About" sheet.
const XLSX_COLUMNS = [
  ["Wine", 44, null, (w) => w.title],
  ["Store", 11, null, (w) => STORE_MAP[w.store]?.label || w.store],
  ["Colour", 10, null, (w) => typeLabel(w.wine_type)],
  ["Country", 13, null, (w) => w.country],
  ["Region", 18, null, (w) => w.region],
  ["Grape", 20, null, (w) => w.main_grape],
  ["Size (ml)", 9, "int", (w) => w.volume_ml || null],
  ["Price", 10, "eur", (w) => w.price_eur || null],
  ["Regular price", 12, "eur", (w) => (w.regular_price_eur > w.price_eur ? w.regular_price_eur : null)],
  ["Promo", 22, null, (w, t) => (isPromoNow(w, t) ? w.discount_desc || w.multibuy_desc || "yes" : null)],
  ["Promo ends", 11, null, (w, t) => (isPromoNow(w, t) ? w.bonus_end_date : null)],
  ["Price per 75 cl", 13, "eur", (w) => shelfPer75(w)],
  ["Deal per 75 cl", 13, "eur", (w, t) => dealPer75(w, t)],
  ["Discount %", 11, "pct", (w, t) => discountPct(w, t) || null],
  ["Vivino rating", 12, "rating", (w) => (w.rating > 0 ? w.rating : null)],
  ["Ratings", 10, "int", (w) => (w.ratings_count > 0 ? w.ratings_count : null)],
  ["In stock", 9, null, (w) => (w.in_stock === false ? "no" : "yes")],
  ["Shop", 8, "link", (w) => (safeUrl(w.product_url) ? { url: safeUrl(w.product_url), text: "Shop" } : null)],
  ["Vivino", 8, "link", (w) => (Number.isInteger(w.vivino_wine_id) ? { url: `https://www.vivino.com/w/${w.vivino_wine_id}`, text: "Vivino" } : null)],
  ["Data from", 11, null, (w, t, dates) => dates?.[w.store] || null],
];

export function wineWorkbook(rows, today, dates = {}, pageUrl = "") {
  const at = (label) => XLSX_COLUMNS.findIndex(([l]) => l === label);
  const wines = {
    name: "Wines",
    columns: XLSX_COLUMNS.map(([label, width, style]) => ({ label, width, style })),
    rows: rows.map((w) => XLSX_COLUMNS.map(([, , , get]) => get(w, today, dates) ?? null)),
    freeze: true,
    filter: true,
    colorScales: [at("Discount %"), at("Vivino rating")],
  };
  const fresh = freshness(Object.fromEntries(Object.entries(dates).map(([k, v]) => [k, { last_updated: v }])), today);
  const lines = [
    ["bewine: Belgian supermarket wines rated on Vivino", "title"],
    [`Downloaded ${today}, ${rows.length} wines.`],
    [],
    ["These filters on the website:", "bold"],
    [pageUrl ? { url: pageUrl, text: pageUrl } : "(all wines)"],
    [],
    ["Prices from (store website, collected on):", "bold"],
    ...fresh.map((f) => [`${f.name}: ${f.date.slice(8, 10)}/${f.date.slice(5, 7)}${f.stale ? " (older than 2 days)" : ""}`]),
    [],
    ["Columns", "bold"],
    ["Price is the shelf price today; Regular price is shown when a promo lowers it."],
    ["Deal per 75 cl is what one 75 cl bottle costs with the promo applied (multibuys spread over the bottles you must buy)."],
    ["Discount % compares the deal price with the regular price. Vivino rating and Ratings come from vivino.com."],
    ["Your local shop may not stock every bottle. Ratings are matched by name and can occasionally be wrong."],
    [],
    [{ url: "https://github.com/koeneelen/bewine", text: "A Belgian fork of Albert Wine (MIT), github.com/koeneelen/bewine" }],
  ];
  const about = { name: "About", columns: [{ label: "", width: 110 }], rows: lines.map(([v]) => [v ?? null]), rowStyles: lines.map(([, s]) => s) };
  return [wines, about];
}
