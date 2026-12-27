// Explore page: wires explore-core.js (pure, tested) to explore.html.

import { STORES, STORE_MAP, WINE_TYPES, getAmsterdamToday, formatReviews } from "./core.js";
import {
  DEFAULT_FILTERS, EXPLORE_TYPES, parseQuery, toQuery, isPromoNow, shelfPer75, dealPer75, discountPct,
  filterRows, sortRows, toCsv, freshness, formatFreshLine, safeUrl, cleanFilters, wineWorkbook,
} from "./explore-core.js";
import { buildXlsx } from "./xlsx.js";

const PAGE = 100;
const today = getAmsterdamToday();
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const money = (n) => (n > 0 ? `€${n.toFixed(2)}` : "");
const shortDate = (iso) => (iso ? `${iso.slice(8, 10)}/${iso.slice(5, 7)}` : "");
const typeLabel = (id) => WINE_TYPES.find((t) => t.id === id)?.label || (id ? id[0].toUpperCase() + id.slice(1) : "");

const COLUMNS = [
  { key: "title", label: "Wine" },
  { key: "store", label: "Store" },
  { label: "Colour" },
  { label: "Origin" },
  { label: "Size" },
  { key: "price_eur", label: "Price", num: true },
  { key: "regular_price_eur", label: "Regular", num: true },
  { key: "bonus_end_date", label: "Promo" },
  { key: "shelf75", label: "Per 75 cl", num: true },
  { key: "deal75", label: "Deal per 75 cl", num: true },
  { key: "discount", label: "Discount", num: true },
  { key: "rating", label: "Vivino", num: true },
  { key: "ratings_count", label: "Ratings", num: true },
  { label: "Stock" },
  { label: "Links" },
];

let all = [];
let summaryStores = {};
let filters = parseQuery(location.search);
let shown = PAGE;
let current = [];

function cell(w, i) {
  switch (i) {
    case 0: return `<td class="ex-wine"><span class="ex-title">${esc(w.title)}</span>${w.vivino_name ? `<span class="ex-sub">Vivino: ${esc(w.vivino_name)}</span>` : ""}</td>`;
    case 1: return `<td>${esc(STORE_MAP[w.store]?.label || w.store)}</td>`;
    case 2: return `<td>${esc(typeLabel(w.wine_type))}</td>`;
    case 3: return `<td>${esc([w.country, w.main_grape].filter(Boolean).join(", "))}</td>`;
    case 4: return `<td class="ex-num">${w.volume_ml ? (w.volume_ml >= 1000 ? `${w.volume_ml / 1000} L` : `${w.volume_ml / 10} cl`) : ""}</td>`;
    case 5: return `<td class="ex-num">${money(w.price_eur)}</td>`;
    case 6: return `<td class="ex-num">${w.regular_price_eur > w.price_eur ? money(w.regular_price_eur) : ""}</td>`;
    case 7: return isPromoNow(w, today)
      ? `<td><span class="ex-promo">${esc(w.discount_desc || w.multibuy_desc || "Promo")}</span>${w.bonus_end_date ? `<span class="ex-sub">until ${shortDate(w.bonus_end_date)}</span>` : ""}</td>`
      : "<td></td>";
    case 8: return `<td class="ex-num">${money(shelfPer75(w))}</td>`;
    case 9: return `<td class="ex-num">${money(dealPer75(w, today))}</td>`;
    case 10: { const d = discountPct(w, today); return `<td class="ex-num">${d ? `-${d}%` : ""}</td>`; }
    case 11: return `<td class="ex-num">${w.rating > 0 ? `${w.rating.toFixed(1)}★` : ""}</td>`;
    case 12: return `<td class="ex-num">${w.ratings_count > 0 ? formatReviews(w.ratings_count) : ""}</td>`;
    case 13: return `<td>${w.in_stock === false ? "Out" : "In"}</td>`;
    case 14: return `<td class="ex-links">${safeUrl(w.product_url) ? `<a href="${esc(safeUrl(w.product_url))}" rel="noopener" target="_blank">Shop</a>` : ""}${Number.isInteger(w.vivino_wine_id) ? `<a href="https://www.vivino.com/w/${w.vivino_wine_id}" rel="noopener" target="_blank">Vivino</a>` : ""}</td>`;
    default: return "<td></td>";
  }
}

function renderTable() {
  const [desc, key] = [filters.sort.startsWith("-"), filters.sort.replace(/^-/, "")];
  const head = COLUMNS.map((c) => {
    if (!c.key) return `<th scope="col">${c.label}</th>`;
    const active = c.key === key;
    const aria = active ? (desc ? "descending" : "ascending") : "none";
    return `<th scope="col" aria-sort="${aria}" class="${c.num ? "ex-num" : ""}"><button type="button" class="ex-sort${active ? " is-active" : ""}" data-sort="${c.key}">${c.label}${active ? (desc ? " ↓" : " ↑") : ""}</button></th>`;
  }).join("");
  const body = current.slice(0, shown).map((w) => `<tr>${COLUMNS.map((_, i) => cell(w, i)).join("")}</tr>`).join("");
  $("explore-table").innerHTML = `<thead><tr>${head}</tr></thead><tbody>${body}</tbody>`;
  $("explore-count").textContent = `${current.length.toLocaleString("en")} wine${current.length === 1 ? "" : "s"}`;
  $("explore-empty").hidden = current.length > 0;
  $("explore-more").hidden = current.length <= shown;
}

function chip(group, value, label, on) {
  return `<button type="button" class="ex-chip${on ? " is-on" : ""}" data-group="${group}" data-value="${esc(value)}" aria-pressed="${on}">${label}</button>`;
}

function options(values, selected) {
  return `<option value="">Any</option>` + values.map((v) => `<option value="${esc(v)}"${selected === v ? " selected" : ""}>${esc(v)}</option>`).join("");
}

function renderFilters() {
  const dates = Object.fromEntries(freshness(summaryStores, today).map((f) => [f.id, f]));
  const storeChips = STORES.map((s) => {
    const f = dates[s.id];
    const date = f ? ` <span class="${f.stale ? "fresh-stale" : "ex-date"}">${shortDate(f.date)}</span>` : "";
    return chip("stores", s.id, `${esc(s.shortLabel)}${date}`, filters.stores.includes(s.id));
  }).join("");
  const present = new Set(all.map((w) => w.wine_type));
  const typeChips = EXPLORE_TYPES.filter((t) => present.has(t)).map((t) => chip("types", t, esc(typeLabel(t)), filters.types.includes(t))).join("");
  const uniq = (k) => [...new Set(all.map((w) => w[k]).filter(Boolean))].sort((a, b) => a.localeCompare(b));
  const numInput = (k, label, step) => `<label class="ex-field">${label}<input type="number" min="0" step="${step}" inputmode="decimal" data-num="${k}" value="${filters[k] ?? ""}" /></label>`;
  const check = (k, label, invert = false) => `<label class="ex-check"><input type="checkbox" data-check="${k}"${(invert ? !filters[k] : filters[k]) ? " checked" : ""} />${label}</label>`;
  $("explore-filters").innerHTML = `
    <div class="ex-row"><span class="ex-label">Store</span>${storeChips}</div>
    <div class="ex-row"><span class="ex-label">Colour</span>${typeChips}</div>
    <div class="ex-row">
      ${check("promo", "On promo now")}
      ${check("inStock", "In stock only")}
      ${check("ratedOnly", "Rated on Vivino only")}
    </div>
    <div class="ex-row">
      ${numInput("minRating", "Min rating", "0.1")}
      ${numInput("minCount", "Min ratings", "50")}
      ${numInput("minPrice", "Min €", "1")}
      ${numInput("maxPrice", "Max €", "1")}
      <label class="ex-field">Country<select data-select="countries">${options(uniq("country"), filters.countries[0])}</select></label>
      <label class="ex-field">Grape<select data-select="grapes">${options(uniq("main_grape"), filters.grapes[0])}</select></label>
      <label class="ex-field ex-search">Search<input type="search" data-text="q" value="${esc(filters.q)}" placeholder="Name, producer" /></label>
      <button type="button" class="explore-btn ex-reset" data-reset>Reset</button>
    </div>`;
}

function apply({ keepPage = false } = {}) {
  current = sortRows(filterRows(all, filters, today), filters.sort, today);
  if (!keepPage) shown = PAGE;
  const q = toQuery(filters);
  history.replaceState(null, "", q ? `?${q}` : location.pathname);
  renderTable();
}

function wire() {
  const box = $("explore-filters");
  box.addEventListener("click", (e) => {
    const c = e.target.closest(".ex-chip");
    if (c) {
      const { group, value } = c.dataset;
      const set = new Set(filters[group]);
      set.has(value) ? set.delete(value) : set.add(value);
      filters = { ...filters, [group]: [...set] };
      renderFilters();
      apply();
    } else if (e.target.closest("[data-reset]")) {
      filters = { ...DEFAULT_FILTERS };
      renderFilters();
      apply();
    }
  });
  box.addEventListener("change", (e) => {
    const t = e.target;
    if (t.dataset.check) filters = { ...filters, [t.dataset.check]: t.checked };
    else if (t.dataset.select) filters = { ...filters, [t.dataset.select]: t.value ? [t.value] : [] };
    else return;
    apply();
  });
  box.addEventListener("input", (e) => {
    const t = e.target;
    if (t.dataset.num) {
      const n = t.value === "" ? null : Number(t.value);
      filters = { ...filters, [t.dataset.num]: Number.isFinite(n) ? n : null };
    } else if (t.dataset.text) filters = { ...filters, q: t.value.trim() };
    else return;
    apply();
  });
  $("explore-table").addEventListener("click", (e) => {
    const b = e.target.closest("[data-sort]");
    if (!b) return;
    const key = b.dataset.sort;
    const cur = filters.sort.replace(/^-/, "");
    const textKey = key === "title" || key === "store";
    filters = { ...filters, sort: cur === key ? (filters.sort.startsWith("-") ? key : `-${key}`) : (textKey ? key : `-${key}`) };
    apply();
  });
  $("explore-more").addEventListener("click", () => { shown += PAGE; renderTable(); });
  const dates = () => Object.fromEntries(Object.entries(summaryStores).filter(([, v]) => v?.last_updated).map(([k, v]) => [k, v.last_updated]));
  const save = (blob, name) => {
    const a = Object.assign(document.createElement("a"), { href: URL.createObjectURL(blob), download: name });
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  };
  $("explore-csv").addEventListener("click", () => {
    save(new Blob([toCsv(current, today, dates())], { type: "text/csv;charset=utf-8" }), `bewine-${today}.csv`);
  });
  $("explore-xlsx").addEventListener("click", () => {
    const bytes = buildXlsx(wineWorkbook(current, today, dates(), location.href));
    save(new Blob([bytes], { type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" }), `bewine-${today}.xlsx`);
  });
}

async function main() {
  $("explore-count").textContent = "Loading…";
  const [winesRes, summaryRes] = await Promise.all([fetch("./data/wines-all.json"), fetch("./data/summary.json").catch(() => null)]);
  all = (await winesRes.json()).wines || [];
  filters = cleanFilters(filters, all);
  summaryStores = summaryRes && summaryRes.ok ? (await summaryRes.json()).stores || {} : {};
  $("explore-fresh").innerHTML = formatFreshLine(freshness(summaryStores, today));
  renderFilters();
  wire();
  apply();
}

main().catch((err) => {
  $("explore-count").textContent = "Could not load the data.";
  console.error(err);
});
