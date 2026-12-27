import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import {
  DEFAULT_FILTERS, parseQuery, toQuery, isPromoNow, shelfPer75, dealPer75, discountPct,
  filterRows, sortRows, toCsv, freshness, formatFreshLine, safeUrl, cleanFilters,
} from "../src/explore-core.js";

const TODAY = "2026-12-27";
const ROWS = [
  { title: "Beronia Rioja Crianza", store: "delhaize", wine_type: "red", volume_ml: 750, price_eur: 6.74,
    regular_price_eur: 8.99, is_offer: true, bonus_end_date: "2027-01-06", rating: 4.0, ratings_count: 900,
    country: "Spain", main_grape: "Tempranillo", in_stock: true, vivino_wine_id: 1 },
  { title: "Undurraga Merlot", store: "ah", wine_type: "red", volume_ml: 750, price_eur: 5.59, is_multibuy: true,
    multibuy_effective_unit_eur: 2.8, min_qualifying_qty: 2, bonus_start_date: "2026-12-21", bonus_end_date: "2026-12-27",
    rating: 3.6, ratings_count: 4000, country: "Chile", in_stock: true },
  { title: "Côtes du Rhône Villages", store: "colruyt", wine_type: "red", volume_ml: 750, price_eur: 7.49,
    rating: 3.9, ratings_count: 300, country: "France", in_stock: false },
  { title: "Unknown red", store: "aldi", wine_type: "red", volume_ml: 750, price_eur: 3.99, in_stock: true },
  { title: "Fantini Primitivo", store: "ah", wine_type: "red", volume_ml: 750, price_eur: 3.99, regular_price_eur: 6.49,
    is_offer: true, bonus_start_date: "2026-12-28", rating: 3.7, ratings_count: 2000, in_stock: true },
  { title: "Bons Ventos box", store: "delhaize", wine_type: "red", volume_ml: 3000, price_eur: 11.24,
    regular_price_eur: 14.99, is_offer: true, rating: 3.8, ratings_count: 69000, in_stock: true },
];

test("parseQuery drops unknown and invalid values, toQuery round-trips", () => {
  const f = parseQuery("?store=delhaize,jumbo&promo=1&minRating=abc&sort=-rating");
  assert.deepEqual(f.stores, ["delhaize"]);
  assert.equal(f.promo, true);
  assert.equal(f.minRating, null);
  const q = "store=delhaize,ah&type=red&promo=1&minRating=3.8&minCount=100&maxPrice=15&all=1&q=rioja&sort=price_eur";
  assert.equal(toQuery(parseQuery("?" + q)), q);
  assert.equal(toQuery(DEFAULT_FILTERS), "");
  assert.equal(parseQuery("?sort=bogus").sort, DEFAULT_FILTERS.sort);
});

test("isPromoNow respects start and end dates", () => {
  assert.equal(isPromoNow(ROWS[0], TODAY), true);
  assert.equal(isPromoNow(ROWS[1], TODAY), true);
  assert.equal(isPromoNow(ROWS[1], "2026-12-28"), false);
  assert.equal(isPromoNow(ROWS[4], TODAY), false);
  assert.equal(isPromoNow(ROWS[2], TODAY), false);
});

test("per-75cl and discount figures", () => {
  assert.equal(discountPct(ROWS[0], TODAY), 25);
  assert.equal(discountPct(ROWS[1], TODAY), 50);
  assert.equal(discountPct(ROWS[2], TODAY), null);
  assert.equal(dealPer75(ROWS[5], TODAY), 2.81);
  assert.equal(shelfPer75(ROWS[5]), 2.81);
  assert.equal(dealPer75(ROWS[1], TODAY), 2.8);
  assert.equal(dealPer75(ROWS[2], TODAY), null);
  assert.equal(shelfPer75({ price_eur: 5 }), null);
});

test("filterRows", () => {
  const f = (o) => filterRows(ROWS, { ...DEFAULT_FILTERS, ...o }, TODAY).map((w) => w.title);
  assert.ok(!f({}).includes("Unknown red"));
  assert.ok(f({ ratedOnly: false }).includes("Unknown red"));
  assert.deepEqual(f({ minRating: 4 }), ["Beronia Rioja Crianza"]);
  assert.deepEqual(f({ promo: true }).sort(), ["Beronia Rioja Crianza", "Bons Ventos box", "Undurraga Merlot"]);
  assert.deepEqual(f({ q: "cotes du rhone" }), ["Côtes du Rhône Villages"]);
  assert.deepEqual(f({ stores: ["ah"], inStock: true }).sort(), ["Fantini Primitivo", "Undurraga Merlot"]);
  assert.deepEqual(f({ maxPrice: 4, ratedOnly: false }).sort(), ["Fantini Primitivo", "Unknown red"]);
  assert.deepEqual(f({ minCount: 5000 }), ["Bons Ventos box"]);
});

test("sortRows puts missing values last in both directions", () => {
  const titles = (s) => sortRows(ROWS, s, TODAY).map((w) => w.title);
  assert.equal(titles("-rating")[0], "Beronia Rioja Crianza");
  assert.equal(titles("-rating").at(-1), "Unknown red");
  assert.equal(titles("rating")[0], "Undurraga Merlot");
  assert.equal(titles("rating").at(-1), "Unknown red");
  assert.equal(titles("-discount")[0], "Undurraga Merlot");
});

test("toCsv is Excel-ready for Belgium", () => {
  const csv = toCsv([{ ...ROWS[0], title: 'Bourgogne; "Vieilles" vignes' }], TODAY);
  assert.ok(csv.startsWith("\uFEFF"));
  const [head, line] = csv.slice(1).split("\r\n");
  assert.ok(head.startsWith("Wine;Store;"));
  assert.ok(line.startsWith('"Bourgogne; ""Vieilles"" vignes";Delhaize;'));
  assert.ok(line.includes(";6,74;"));
  assert.equal(toCsv([], TODAY).slice(1).split("\r\n").filter(Boolean).length, 1);
});

test("freshness marks stores older than 2 days", () => {
  const f = freshness({ delhaize: { last_updated: "2026-12-25" }, colruyt: { last_updated: "2026-12-24" } }, TODAY);
  assert.deepEqual(f.map((x) => [x.id, x.stale]), [["delhaize", false], ["colruyt", true]]);
  assert.deepEqual(freshness(undefined, TODAY), []);
});

test("explore page wiring", () => {
  const html = readFileSync(new URL("../explore.html", import.meta.url), "utf8");
  assert.match(html, /<script type="module" src="\.\/src\/explore\.js"><\/script>/);
  for (const id of ["explore-filters", "explore-count", "explore-table", "explore-more", "explore-csv", "explore-fresh", "explore-empty"]) {
    assert.ok(html.includes(`id="${id}"`), id);
  }
  assert.ok(html.includes("A Belgian fork of"));
  assert.ok(!html.includes("\u00b7"));
  const index = readFileSync(new URL("../index.html", import.meta.url), "utf8");
  assert.ok(index.includes('href="./explore.html"'));
  assert.ok(index.includes('id="data-fresh"'), "main page date line");
  for (const page of [html, index]) assert.ok(page.includes("site-switch site-switch-mobile"), "phone-size switch");
});

test("formatFreshLine", () => {
  const line = formatFreshLine([
    { id: "delhaize", name: "Delhaize", date: "2026-12-26", stale: false },
    { id: "colruyt", name: "Colruyt", date: "2026-12-23", stale: true },
  ]);
  assert.equal(line, 'Prices from: Delhaize 26/12 / <span class="fresh-stale">Colruyt 23/12</span>');
  assert.equal(formatFreshLine([]), "");
});

test("CSV cells that Excel would read as formulas stay text", () => {
  const rows = [{ ...ROWS[0], title: "=1+1", discount_desc: "-25% vanaf 6 st" }];
  const line = toCsv(rows, TODAY).slice(1).split("\r\n")[1];
  assert.ok(line.startsWith("'=1+1;"), line);
  assert.ok(line.includes(";'-25% vanaf 6 st;"), line);
  assert.ok(line.includes(";6,74;"), "numbers untouched");
});

test("safeUrl only allows http(s)", () => {
  assert.equal(safeUrl("https://www.delhaize.be/x"), "https://www.delhaize.be/x");
  assert.equal(safeUrl("javascript:alert(1)"), null);
  assert.equal(safeUrl(" JavaScript:alert(1)"), null);
  assert.equal(safeUrl(undefined), null);
  const csv = toCsv([{ ...ROWS[0], product_url: "javascript:alert(1)" }], TODAY);
  assert.ok(!csv.includes("javascript:"));
});

test("cleanFilters drops countries and grapes that aren't in the data", () => {
  const f = cleanFilters({ ...DEFAULT_FILTERS, countries: ["Narnia"], grapes: ["Tempranillo", "Nope"] }, ROWS);
  assert.deepEqual(f.countries, []);
  assert.deepEqual(f.grapes, ["Tempranillo"]);
  assert.deepEqual(cleanFilters({ ...DEFAULT_FILTERS, countries: ["Spain", "Chile"] }, ROWS).countries, ["Spain"]);
});
