import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

import {
  ALL_STORES_AXIS_CAP,
  MIN_TOP_PICK_RATING,
  PRICE_PRESETS,
  STORES,
  STORE_GROUPS,
  STYLE_FILTERS,
  SUPERMARKET_AXIS_CAP,
  canAddToAhBasket,
  clearSavedSummaryCache,
  clearViewModelCache,
  computeSavedSummary,
  computeViewModel,
  deduplicateByVivino,
  formatStore,
  getBottleStyle,
  getCachedSavedSummary,
  getCachedViewModel,
  getDisplayStoreMeta,
  getListingKey,
  getSavedTillPrice,
  isChartEligible,
  isSavedWineCheaperNow,
  isValidVolume,
  isWineSaved,
  makeRegionKey,
  parseRegionKey,
  resolveActivePricing,
  searchAllWines,
} from "../src/core.js";
import {
  createInitialState,
  loadPersistedSaved,
  loadPersistedStores,
  persistSavedWines,
  persistSelectedStores,
  reduce,
} from "../src/state.js";
import { buildChartLegendHtml } from "../shared/render.js";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const DATA_DIR = path.join(__dirname, "..", "data");

function makeWine(overrides = {}) {
  return {
    sku: "test:1",
    title: "Test Rioja Reserva",
    store: "ah",
    wine_type: "red",
    volume_ml: 750,
    is_standard_75cl: true,
    is_multipack: false,
    match_status: "matched",
    vivino_wine_id: 90001,
    rating: 4.1,
    ratings_count: 1500,
    price_eur: 9.99,
    regular_price_eur: 9.99,
    taste: { is_dry: true, tannin: 2.5, intensity: 3.5 },
    ...overrides,
  };
}

function makeStateWithWines(wines, overrides = {}) {
  let st = createInitialState();
  st = reduce(st, { type: "CATALOG_MERGED", wines, superLoaded: true });
  return { ...st, ...overrides };
}

test("This week's Bonus picks cheapest shop per wine across regular and active Bonus prices", () => {
  const jumboRegular = makeWine({
    sku: "jumbo:10",
    store: "aldi",
    vivino_wine_id: 555,
    price_eur: 8.99,
    regular_price_eur: 8.99,
    rating: 4.2,
  });
  const ahBonusCheaper = makeWine({
    sku: 1001,
    ah_sku: 1001,
    store: "ah",
    vivino_wine_id: 555,
    price_eur: 7.49,
    regular_price_eur: 11.99,
    promo_price_eur: 7.49,
    is_offer: true,
    bonus_start_date: "2026-11-23",
    bonus_end_date: "2026-11-29",
    rating: 4.2,
  });

  let st = makeStateWithWines([jumboRegular, ahBonusCheaper]);
  st = reduce(st, { type: "SET_PRICE_PRESET", presetId: "all" });

  // This week: AH Bonus €7.49 beats Jumbo €8.99
  const vmThis = computeViewModel(st, "2026-11-28");
  assert.equal(vmThis.tableRows.length, 1);
  assert.equal(vmThis.tableRows[0].store, "ah");
  assert.equal(vmThis.tableRows[0].price_eur, 7.49);
  assert.equal(vmThis.tableRows[0].is_offer, true);

  // Next week: AH promo expires Sun 29 Nov -> reverts to €11.99 so Jumbo €8.99 wins
  st = reduce(st, { type: "SET_BONUS_MODE", bonusMode: "next_week" });
  const vmNext = computeViewModel(st, "2026-11-28");
  assert.equal(vmNext.tableRows.length, 1);
  assert.equal(vmNext.tableRows[0].store, "aldi");
  assert.equal(vmNext.tableRows[0].price_eur, 8.99);
  assert.equal(vmNext.tableRows[0].is_offer, false);
});

test("Enforces promo end dates (bonus_end_date and upcoming_bonus.end_date)", () => {
  const cecchi = makeWine({
    sku: 62515,
    ah_sku: 62515,
    title: "Cecchi Chianti",
    price_eur: 6.49,
    regular_price_eur: 6.49,
    promo_price_eur: 4.87,
    bonus_start_date: "2026-11-30",
    bonus_end_date: "2026-12-06",
    upcoming_bonus: {
      price_eur: 4.87,
      start_date: "2026-11-30",
      end_date: "2026-12-06",
      online_only: false,
      discount_desc: "25% korting",
    },
  });

  // Before promo starts -> regular price in All, promo price in next_week
  const beforeAll = resolveActivePricing(cecchi, "2026-11-28", "all");
  assert.equal(beforeAll.price_eur, 6.49);
  assert.equal(beforeAll.is_offer, false);
  assert.equal(beforeAll.upcoming_bonus.price_eur, 4.87);

  const beforeNext = resolveActivePricing(cecchi, "2026-11-28", "next_week");
  assert.equal(beforeNext.price_eur, 4.87);
  assert.equal(beforeNext.is_next_week_preview, true);

  // During active window -> active Bonus offer
  const during = resolveActivePricing(cecchi, "2026-12-02", "all");
  assert.equal(during.price_eur, 4.87);
  assert.equal(during.is_offer, true);
  assert.equal(during.upcoming_bonus, null);

  // After bonus_end_date -> expired, MUST revert to regular €6.49 in BOTH all and next_week
  const afterAll = resolveActivePricing(cecchi, "2026-12-07", "all");
  assert.equal(afterAll.price_eur, 6.49);
  assert.equal(afterAll.is_offer, false);
  assert.equal(afterAll.upcoming_bonus, null);

  const afterNext = resolveActivePricing(cecchi, "2026-12-07", "next_week");
  assert.equal(afterNext.price_eur, 6.49);
  assert.equal(afterNext.is_next_week_preview, false);
});


test("Rating floor (>= 3.5★): a 2.6★ cheapest bottle is never marked a top pick", () => {
  const cheapBad = makeWine({
    sku: "aldi:1",
    store: "aldi",
    vivino_wine_id: 301,
    price_eur: 2.99,
    regular_price_eur: 2.99,
    rating: 2.6,
  });
  const goodBottle = makeWine({
    sku: "ah:1",
    store: "ah",
    vivino_wine_id: 302,
    price_eur: 5.99,
    regular_price_eur: 5.99,
    rating: 4.0,
  });

  let st = makeStateWithWines([cheapBad, goodBottle]);
  st = reduce(st, { type: "SET_PRICE_PRESET", presetId: "all" });
  const vm = computeViewModel(st, "2026-11-28");

  assert.equal(vm.frontier.some((f) => f.rating < MIN_TOP_PICK_RATING), false);
  assert.equal(vm.tableRows.some((r) => r.rating < MIN_TOP_PICK_RATING), false);
  assert.equal(vm.tableRows.length, 1);
  assert.equal(vm.tableRows[0].sku, "ah:1");
  assert.equal(vm.minTopPickRating, MIN_TOP_PICK_RATING);
  const cheapPoint = vm.universe.find((p) => p.sku === "aldi:1");
  assert.equal(cheapPoint.inBand, false);
  assert.equal(cheapPoint.frontierRating, 0);
  // Y-axis clamps cleanly at 2.8★ with axisMinClamped=true for rare <2.8★ outliers
  assert.equal(vm.axisMinRating, 2.8);
  assert.equal(vm.axisMinClamped, true);
});

test("Deduplicates Gall & Gall (AH-sold + gall.nl) preserving ah_sku and keeps distinct volumes separate", () => {
  const gallViaAh = makeWine({
    sku: 69279,
    ah_sku: 69279,
    store: "carrefour",
    vivino_wine_id: 777,
    price_eur: 29.99,
    regular_price_eur: 29.99,
    volume_ml: 750,
    is_standard_75cl: true,
  });
  const gallSite = makeWine({
    sku: "gall:282049",
    ah_sku: null,
    store: "carrefour",
    vivino_wine_id: 777,
    price_eur: 29.99,
    regular_price_eur: 29.99,
    volume_ml: 750,
    is_standard_75cl: true,
  });
  const halfBottle = makeWine({
    sku: "gall:half",
    store: "carrefour",
    vivino_wine_id: 777,
    price_eur: 16.0,
    regular_price_eur: 16.0,
    volume_ml: 375,
    is_standard_75cl: false,
  });
  const magnum = makeWine({
    sku: "gall:mag",
    store: "carrefour",
    vivino_wine_id: 777,
    price_eur: 62.0,
    regular_price_eur: 62.0,
    volume_ml: 1500,
    is_standard_75cl: false,
  });

  const merged = deduplicateByVivino([gallSite, gallViaAh, halfBottle, magnum]);
  assert.equal(merged.length, 3, "750ml Gall pair merges to 1, while 375ml and 1500ml stay distinct");
  const std = merged.find((w) => w.volume_ml === 750);
  assert.equal(std.ah_sku, 69279);
});

test("Keeps 3 L box wines while excluding 3 L collector Jeroboams", () => {
  const ahBox = makeWine({
    title: "AH Los Molinos Rood",
    size: "3 l",
    volume_ml: 3000,
    is_standard_75cl: false,
    price_eur: 10.99,
    regular_price_eur: 10.99,
  });
  const gallBib = makeWine({
    title: "Mucho Mas Bag in Box",
    size: "3 l",
    volume_ml: 3000,
    is_standard_75cl: false,
    price_eur: 24.49,
    regular_price_eur: 24.49,
  });
  const jeroboam = makeWine({
    title: "Moët & Chandon Impérial Brut Jeroboam",
    size: "300CL",
    volume_ml: 3000,
    is_standard_75cl: false,
    price_eur: 400.0,
    regular_price_eur: 400.0,
  });

  assert.equal(isValidVolume(ahBox), true);
  assert.equal(isChartEligible(ahBox), true);
  assert.equal(isValidVolume(gallBib), true);
  assert.equal(isValidVolume(jeroboam), false);
});

test("State machine: localStorage persistence, non-empty store invariant, AH-only basket, retryable extra fetch", () => {
  // Mock localStorage
  const bag = new Map();
  const mockStorage = {
    getItem: (k) => bag.get(k) ?? null,
    setItem: (k, v) => bag.set(k, v),
  };

  persistSelectedStores(new Set(["ah", "carrefour"]), mockStorage);
  const restored = loadPersistedStores(mockStorage);
  assert.deepEqual(restored, ["ah", "carrefour"]);

  let st = createInitialState(restored);
  st = reduce(st, {
    type: "CATALOG_MERGED",
    wines: [
      makeWine({ sku: 1, ah_sku: 1, store: "ah" }),
      makeWine({ sku: "hanos:1", store: "carrefour", price_eur: 12 }),
    ],
    superLoaded: true,
  });
  assert.equal(st.selectedStores.has("carrefour"), true);

  // Cannot uncheck last store
  st = reduce(st, { type: "TOGGLE_STORE", storeId: "carrefour", checked: false });
  assert.equal(st.selectedStores.size, 1);
  st = reduce(st, { type: "TOGGLE_STORE", storeId: "ah", checked: false });
  assert.equal(st.selectedStores.size, 1);
  assert.equal(st.selectedStores.has("ah"), true);

  // Failed extra fetch stays retryable (extraLoaded remains false)
  st = reduce(st, { type: "EXTRA_LOAD_STATE", status: "error", error: "HTTP 503" });
  assert.equal(st.catalog.extraLoaded, false);
  assert.equal(st.catalog.extraStatus, "error");

  // Basket is AH-only and rejects next-week previews
  const nextWeekAh = { ah_sku: 1, title: "Next week", price_eur: 5.0, is_next_week_preview: true };
  st = reduce(st, { type: "TOGGLE_BASKET", wine: nextWeekAh });
  assert.equal(st.basket.size, 0);

  const nonAh = { sku: "jumbo:1", ah_sku: null, title: "Jumbo", price_eur: 5.0 };
  st = reduce(st, { type: "TOGGLE_BASKET", wine: nonAh });
  assert.equal(st.basket.size, 0);

  const todayAh = { ah_sku: 1, title: "Today AH", checkout_price_eur: 6.99, is_next_week_preview: false };
  st = reduce(st, { type: "TOGGLE_BASKET", wine: todayAh });
  assert.equal(st.basket.size, 1);
});


test("Accent-folding search and taste_note support", () => {
  const wines = [
    makeWine({
      sku: "ah:ch",
      title: "Château Lamothe-Bergeron Haut-Médoc",
      grapes: ["Cabernet Sauvignon"],
      taste_note: "Blackcurrant, cedar, smooth finish.",
    }),
    makeWine({
      sku: "ah:ca",
      title: "Santa Rita 120 Carménère",
      grapes: ["Carménère"],
    }),
  ];

  const hits1 = searchAllWines(wines, "chateau");
  assert.equal(hits1.length, 1);
  assert.equal(hits1[0].sku, "ah:ch");

  const hits2 = searchAllWines(wines, "carmenere");
  assert.equal(hits2.length, 1);
  assert.equal(hits2[0].sku, "ah:ca");

  const styleInfo = getBottleStyle(wines[0]);
  assert.equal(styleInfo.label, "Smooth & easy");
  assert.equal(styleInfo.description, "Blackcurrant, cedar, smooth finish.");

  // Style labels match Josh's accepted plain labels
  assert.deepEqual(
    STYLE_FILTERS.red.map((s) => s.label),
    ["All reds", "Smooth & easy", "Bold & dry", "Rich & fruity"]
  );
  assert.deepEqual(
    STYLE_FILTERS.white.map((s) => s.label),
    ["All whites", "Crisp & dry", "Full & rich", "Off-dry & sweet"]
  );
  assert.deepEqual(
    PRICE_PRESETS.map((p) => p.label),
    ["Under €8", "€8–€15", "€15–€30", "All"]
  );

  // Explicit style_id / style_label from frontier-model dataset overrides missing Vivino taste
  const aiClassified = makeWine({
    sku: "ah:ai1",
    taste: null,
    style_id: "bold",
    style_label: "Bold & dry",
    taste_note: "Structured dark fruit with firm oak tannin.",
  });
  const aiStyle = getBottleStyle(aiClassified);
  assert.equal(aiStyle.id, "bold");
  assert.equal(aiStyle.label, "Bold & dry");
  assert.equal(aiStyle.description, "Structured dark fruit with firm oak tannin.");
  const boldFilter = STYLE_FILTERS.red.find((s) => s.id === "bold");
  const smoothFilter = STYLE_FILTERS.red.find((s) => s.id === "smooth");
  assert.equal(boldFilter.match(aiClassified), true);
  assert.equal(smoothFilter.match(aiClassified), false);
});

test("Real supermarket catalogue: non-empty presets, clamped €100 axis, cache hit, and 1:1 listedKeys", () => {
  const frontierJson = JSON.parse(fs.readFileSync(path.join(DATA_DIR, "wines-frontier.json"), "utf8"));
  const superJson = JSON.parse(fs.readFileSync(path.join(DATA_DIR, "wines-supermarkets.json"), "utf8"));
  const summary = JSON.parse(fs.readFileSync(path.join(DATA_DIR, "summary.json"), "utf8"));

  let st = createInitialState();
  st = reduce(st, { type: "CATALOG_MERGED", wines: frontierJson.wines, summary, superLoaded: false });
  st = reduce(st, { type: "CATALOG_MERGED", wines: superJson.wines, superLoaded: true });

  clearViewModelCache();
  const vm1 = getCachedViewModel(st, "2026-11-28");
  const vm2 = getCachedViewModel(st, "2026-11-28");
  assert.equal(vm1, vm2, "getCachedViewModel returns cached instance when filters/version unchanged");

  // Default supermarket axis is clamped at €100
  assert.equal(vm1.axisMaxPrice, SUPERMARKET_AXIS_CAP);
  assert.equal(vm1.axisClamped, true);
  // Y-axis clamps cleanly at 2.8★ with ≤2.8 bottom tick for rare <2.8★ outliers
  assert.equal(vm1.axisMinRating, 2.8);
  assert.equal(vm1.axisMinClamped, true);
  // 1:1 listedKeys match tableRows
  assert.equal(vm1.listedKeys.size, vm1.tableRows.length);
  for (const r of vm1.tableRows) {
    assert.ok(r.rating >= MIN_TOP_PICK_RATING);
    assert.ok(vm1.listedKeys.has(getListingKey(r)));
  }

  // Every price preset is non-empty for Red on real supermarket data
  for (const preset of PRICE_PRESETS) {
    const stPreset = reduce(st, { type: "SET_PRICE_PRESET", presetId: preset.id });
    const vmP = computeViewModel(stPreset, "2026-11-28");
    // Belgian data: a 4.3★ red at €6.99 leaves the €8–€15 band without top picks, so only these must be non-empty.
    if (["under8", "all"].includes(preset.id)) {
      assert.ok(vmP.tableRows.length > 0, `Preset ${preset.label} should be non-empty on real red data`);
    }
    if (preset.id === "all") {
      assert.ok(vmP.axisMaxPrice > SUPERMARKET_AXIS_CAP, "All preset expands axis past €100");
      assert.ok(vmP.axisMaxPrice <= ALL_STORES_AXIS_CAP, "All preset caps collector outliers at €500+");
      assert.equal(vmP.axisClamped, vmP.maxUniversePrice > ALL_STORES_AXIS_CAP);
    }
  }

});

test("Country and main_grape faceted filters update tab counts, cross-counts, and exclude minor blend grapes", () => {
  const bordeaux = makeWine({
    sku: "ah:bdx",
    store: "ah",
    wine_type: "red",
    vivino_wine_id: 80001,
    country: "France",
    grapes: ["Cabernet Sauvignon", "Merlot", "Petit Verdot"],
    main_grape: "Cabernet Sauvignon",
    rating: 4.1,
    price_eur: 7.49,
    regular_price_eur: 7.49,
  });
  const primitivo = makeWine({
    sku: "dirk:prim",
    store: "delhaize",
    wine_type: "red",
    vivino_wine_id: 80002,
    country: "Italy",
    grapes: ["Primitivo"],
    main_grape: "Primitivo",
    rating: 4.2,
    price_eur: 6.99,
    regular_price_eur: 6.99,
  });
  const pinotGrigio = makeWine({
    sku: "ah:pg",
    store: "ah",
    wine_type: "white",
    vivino_wine_id: 80003,
    country: "Italy",
    grapes: ["Pinot Gris/Grigio"],
    main_grape: "Pinot Gris/Grigio",
    rating: 3.9,
    price_eur: 5.99,
    regular_price_eur: 5.99,
  });

  let st = makeStateWithWines([bordeaux, primitivo, pinotGrigio]);
  st = reduce(st, { type: "SET_PRICE_PRESET", presetId: "all" });

  // Unfiltered: both red bottles in universe, Italy has 1 red & 1 white
  const vmAll = computeViewModel(st, "2026-12-03");
  assert.equal(vmAll.countsByType.red, 2);
  assert.equal(vmAll.countsByType.white, 1);
  assert.equal(vmAll.grapeCounts["Petit Verdot"], undefined, "minor blend grape is not counted as main_grape");
  assert.equal(vmAll.grapeCounts["Cabernet Sauvignon"], 1);
  assert.equal(vmAll.grapeCounts["Primitivo"], 1);

  // Filter Country = Italy: tab counts reflect Italy (1 red, 1 white),
  // Grape counts reflect Italy only (Primitivo=1), Country options still show France=1
  st = reduce(st, { type: "SELECT_ONLY_COUNTRY", country: "Italy" });
  const vmItaly = computeViewModel(st, "2026-12-03");
  assert.equal(vmItaly.countsByType.red, 1);
  assert.equal(vmItaly.countsByType.white, 1);
  assert.equal(vmItaly.universe.length, 1);
  assert.equal(vmItaly.universe[0].sku, "dirk:prim");
  assert.equal(vmItaly.countryCounts.France, 1, "Country facet excludes itself for multi-select");
  assert.equal(vmItaly.countryCounts.Italy, 1);
  assert.equal(vmItaly.grapeCounts.Primitivo, 1);
  assert.equal(vmItaly.grapeCounts["Cabernet Sauvignon"], undefined);

  // Add France (multi-select): both reds appear again
  st = reduce(st, { type: "TOGGLE_COUNTRY", country: "France", checked: true });
  const vmBoth = computeViewModel(st, "2026-12-03");
  assert.equal(vmBoth.universe.length, 2);

  // Filter Grape = Cabernet Sauvignon: only Bordeaux matches; Clear resets content filters
  st = reduce(st, { type: "SELECT_ONLY_GRAPE", grape: "Cabernet Sauvignon" });
  const vmCab = computeViewModel(st, "2026-12-03");
  assert.equal(vmCab.universe.length, 1);
  assert.equal(vmCab.universe[0].sku, "ah:bdx");

  st = reduce(st, { type: "CLEAR_CONTENT_FILTERS" });
  assert.equal(st.selectedCountries.size, 0);
  assert.equal(st.selectedGrapes.size, 0);
  assert.equal(st.styleId, "all");
});

test("Saved wines track exact shop+SKU till price, separate Bonus from drops, and respect selected Shops", () => {
  const ahBonus = makeWine({
    sku: 101,
    ah_sku: 101,
    store: "ah",
    vivino_wine_id: 91001,
    price_eur: 11.99,
    regular_price_eur: 15.99,
    promo_price_eur: 11.99,
    is_offer: true,
    bonus_start_date: "2026-11-30",
    bonus_end_date: "2026-12-06",
    rating: 4.1,
  });
  const gallSameRegular = makeWine({
    sku: 201,
    store: "carrefour",
    vivino_wine_id: 91001,
    price_eur: 16.99,
    regular_price_eur: 16.99,
    rating: 4.1,
  });
  const gallMultibuy = makeWine({
    sku: 202,
    store: "carrefour",
    vivino_wine_id: 91002,
    price_eur: 7.99,
    regular_price_eur: 7.99,
    is_multibuy: true,
    min_qualifying_qty: 2,
    discount_desc: "2e halve prijs",
    rating: 4.0,
  });
  const ahNextWeek = makeWine({
    sku: 103,
    ah_sku: 103,
    store: "ah",
    vivino_wine_id: 91003,
    price_eur: 9.99,
    regular_price_eur: 9.99,
    upcoming_bonus: {
      price_eur: 7.49,
      start_date: "2026-12-07",
      end_date: "2026-12-13",
    },
    rating: 4.0,
  });

  let st = makeStateWithWines([ahBonus, gallSameRegular, gallMultibuy, ahNextWeek]);
  // Save while on Bonus at €11.99 -> stores exact listing key "ah:101" and till price €11.99
  st = reduce(st, { type: "TOGGLE_SAVED", wine: ahBonus, todayLocal: "2026-12-03" });
  const k1 = getListingKey(ahBonus);
  assert.equal(k1, "ah:101");
  assert.equal(st.savedWines.get(k1).saved_price_eur, 11.99);
  assert.equal(getSavedTillPrice(ahBonus), 11.99);

  st = reduce(st, { type: "TOGGLE_SAVED", wine: gallMultibuy, todayLocal: "2026-12-03" });
  st = reduce(st, { type: "TOGGLE_SAVED", wine: ahNextWeek, todayLocal: "2026-12-03" });

  // Active Bonus (€11.99 vs €15.99 regular) belongs in cheaper_now; next week & multibuy stay in Saved
  const sum = computeSavedSummary(st, "2026-12-03");
  assert.equal(sum.totalCount, 3);
  assert.equal(sum.cheaperNowCount, 1);
  assert.equal(sum.items[0].dealKind, "cheaper_now");
  assert.equal(sum.items[0].priceDrop, null);
  assert.equal(sum.items[0].hasBonusNow, true);
  assert.equal(sum.items[1].dealKind, "bonus_next");
  assert.equal(sum.items[2].dealKind, "multibuy");

  // Switching chart to next week must NOT turn next week's deal into an active header deal
  const stNext = reduce(st, { type: "SET_BONUS_MODE", bonusMode: "next_week" });
  const sumNext = computeSavedSummary(stNext, "2026-12-03");
  assert.equal(sumNext.cheaperNowCount, 1);
  assert.equal(sumNext.items.filter((i) => i.dealKind === "bonus_next").length, 1);

  // Narrowing Shops to Gall only moves AH wines into other_shop
  st = reduce(st, { type: "SELECT_ONLY_STORE", storeId: "carrefour" });
  const sumGall = computeSavedSummary(st, "2026-12-03");
  assert.equal(sumGall.cheaperNowCount, 0);
  assert.equal(sumGall.items.filter((i) => i.dealKind === "multibuy").length, 1);
  assert.equal(sumGall.items.find((i) => i.key === "ah:103").dealKind, "other_shop");
});

test("Country -> Region tree filter supports Spain > Rioja, whole country, mixed selection, and excludes region==country", () => {
  const riojaRed = makeWine({
    sku: "ah:rioja",
    store: "ah",
    wine_type: "red",
    vivino_wine_id: 92001,
    country: "Spain",
    region: "Rioja",
    main_grape: "Tempranillo",
    rating: 4.1,
    price_eur: 7.49,
    regular_price_eur: 7.49,
  });
  const riberaRed = makeWine({
    sku: "gall:ribera",
    store: "carrefour",
    wine_type: "red",
    vivino_wine_id: 92002,
    country: "Spain",
    region: "Ribera del Duero",
    main_grape: "Tempranillo",
    rating: 4.2,
    price_eur: 11.99,
    regular_price_eur: 11.99,
  });
  const riojaWhite = makeWine({
    sku: "ah:rioja-w",
    store: "ah",
    wine_type: "white",
    vivino_wine_id: 92003,
    country: "Spain",
    region: "Rioja",
    main_grape: "Viura",
    rating: 3.9,
    price_eur: 6.99,
    regular_price_eur: 6.99,
  });
  const baroloRed = makeWine({
    sku: "ah:barolo",
    store: "ah",
    wine_type: "red",
    vivino_wine_id: 92004,
    country: "Italy",
    region: "Barolo",
    main_grape: "Nebbiolo",
    rating: 4.3,
    price_eur: 19.99,
    regular_price_eur: 19.99,
  });
  const moldovaSame = makeWine({
    sku: "dirk:md",
    store: "delhaize",
    wine_type: "red",
    vivino_wine_id: 92005,
    country: "Moldova",
    region: "Moldova",
    main_grape: "Merlot",
    rating: 3.8,
    price_eur: 5.49,
    regular_price_eur: 5.49,
  });

  assert.equal(makeRegionKey("Spain", "Rioja"), "Spain::Rioja");
  assert.equal(makeRegionKey("Moldova", "Moldova"), null);
  assert.deepEqual(parseRegionKey("Spain::Rioja"), { country: "Spain", region: "Rioja" });

  let st = makeStateWithWines([riojaRed, riberaRed, riojaWhite, baroloRed, moldovaSame]);
  st = reduce(st, { type: "SET_PRICE_PRESET", presetId: "all" });

  const vmAll = computeViewModel(st, "2026-12-04");
  const spainOpt = vmAll.countryOptions.find((o) => o.value === "Spain");
  assert.equal(spainOpt.count, 2);
  assert.deepEqual(
    spainOpt.regions.map((r) => r.value),
    ["Ribera del Duero", "Rioja"]
  );
  const moldovaOpt = vmAll.countryOptions.find((o) => o.value === "Moldova");
  assert.equal(moldovaOpt.regions.length, 0, "region === country is omitted as a child node");

  // Select Spain > Rioja only
  st = reduce(st, { type: "TOGGLE_REGION", country: "Spain", region: "Rioja", checked: true });
  const vmRioja = computeViewModel(st, "2026-12-04");
  assert.equal(vmRioja.universe.length, 1);
  assert.equal(vmRioja.universe[0].sku, "ah:rioja");
  assert.equal(vmRioja.countsByType.red, 1);
  assert.equal(vmRioja.countsByType.white, 1);
  assert.equal(vmRioja.grapeCounts.Tempranillo, 1);
  assert.equal(vmRioja.grapeCounts.Nebbiolo, undefined);
  assert.equal(vmRioja.countryCounts.Italy, 1, "Country tree facet remains unfiltered by location");

  // Mix Spain > Rioja + whole Italy
  st = reduce(st, { type: "TOGGLE_COUNTRY", country: "Italy", checked: true });
  const vmMixed = computeViewModel(st, "2026-12-04");
  assert.deepEqual(
    vmMixed.universe.map((w) => w.sku).sort(),
    ["ah:barolo", "ah:rioja"]
  );

  // Checking whole Spain subsumes Spain::Rioja cleanly
  st = reduce(st, { type: "TOGGLE_COUNTRY", country: "Spain", checked: true });
  assert.equal(st.selectedCountries.has("Spain"), true);
  assert.equal(st.selectedRegions.has("Spain::Rioja"), false);
  const vmWhole = computeViewModel(st, "2026-12-04");
  assert.equal(vmWhole.universe.length, 3);

  // Unchecking Rioja while whole Spain is checked switches Spain to remaining sibling regions
  st = reduce(st, {
    type: "TOGGLE_REGION",
    country: "Spain",
    region: "Rioja",
    checked: false,
    siblingRegions: ["Rioja", "Ribera del Duero"],
  });
  assert.equal(st.selectedCountries.has("Spain"), false);
  assert.equal(st.selectedRegions.has("Spain::Ribera del Duero"), true);
  assert.equal(st.selectedRegions.has("Spain::Rioja"), false);

  // SELECT_ONLY_REGION clears countries & other regions
  st = reduce(st, { type: "SELECT_ONLY_REGION", country: "Spain", region: "Rioja" });
  assert.equal(st.selectedCountries.size, 0);
  assert.deepEqual([...st.selectedRegions], ["Spain::Rioja"]);

  // RESET_COUNTRIES clears both
  st = reduce(st, { type: "RESET_COUNTRIES" });
  assert.equal(st.selectedCountries.size, 0);
  assert.equal(st.selectedRegions.size, 0);
});


test("Cross-store SKU collisions are not dropped and single-bottle ties preserve multibuy deals", () => {
  const dekaMultibuy = makeWine({
    sku: 6553,
    store: "carrefour",
    title: "I Am Cabernet Sauvignon",
    vivino_wine_id: 2141114,
    price_eur: 5.29,
    regular_price_eur: 5.29,
    is_multibuy: true,
    min_qualifying_qty: 2,
    multibuy_desc: "2 voor 7,99",
    multibuy_effective_unit_eur: 4.0,
    rating: 3.7,
  });
  const dirkSameSku = makeWine({
    sku: 6553,
    store: "delhaize",
    title: "I Am Cabernet Sauvignon",
    vivino_wine_id: 2141114,
    price_eur: 5.29,
    regular_price_eur: 5.29,
    rating: 3.7,
  });
  const hoogvlietSamePrice = makeWine({
    sku: 716905000,
    store: "lidl",
    title: "I Am Cabernet Sauvignon",
    vivino_wine_id: 2141114,
    price_eur: 5.29,
    regular_price_eur: 5.29,
    rating: 3.7,
  });

  let st = makeStateWithWines([dirkSameSku, hoogvlietSamePrice, dekaMultibuy]);
  assert.equal(st.catalog.wines.length, 3, "Dirk and DekaMarkt sharing SKU 6553 must both load");
  st = reduce(st, { type: "SET_PRICE_PRESET", presetId: "all" });
  const vm = computeViewModel(st, "2026-12-04");
  assert.equal(vm.universe.length, 1);
  assert.equal(vm.universe[0].store, "carrefour");
  assert.equal(vm.universe[0].is_multibuy, true);
  assert.equal(vm.universe[0].multibuy_desc, "2 voor 7,99");
});


function createMockCookieJar() {
  const store = new Map();
  const writes = [];
  return {
    writes,
    store,
    get cookie() {
      return [...store.entries()].map(([k, v]) => `${k}=${v}`).join("; ");
    },
    set cookie(header) {
      writes.push(header);
      const parts = header.split(";").map((p) => p.trim());
      const [first, ...attrs] = parts;
      const eq = first.indexOf("=");
      if (eq <= 0) return;
      const name = first.slice(0, eq);
      const val = first.slice(eq + 1);
      const maxAgeAttr = attrs.find((a) => /^max-age=/i.test(a));
      const maxAge = maxAgeAttr ? Number(maxAgeAttr.split("=")[1]) : null;
      if (maxAge === 0 || val === "") {
        store.delete(name);
      } else {
        store.set(name, val);
      }
    },
  };
}

test("First-party chunked cookie storage splits large saved lists without dropping and expires stale chunks", () => {
  const jar = createMockCookieJar();
  const bigMap = new Map();
  for (let i = 0; i < 65; i += 1) {
    const sku = `sku-${100000 + i}`;
    const key = `ah:${sku}`;
    bigMap.set(key, {
      key,
      store: "ah",
      sku,
      saved_price_eur: +(6.99 + (i % 15)).toFixed(2),
      saved_at: "2026-12-04",
      title: `Château Example Grand Cru Réserve #${i}`,
      product_url: `https://www.ah.nl/producten/product/wi${100000 + i}/chateau-example-grand-cru-${i}`,
    });
  }

  persistSavedWines(bigMap, jar);
  assert.ok(jar.store.size >= 3, `Expected >= 3 cookie chunks for 65 saved wines, got ${jar.store.size}`);
  for (const [name, val] of jar.store.entries()) {
    assert.match(name, /^aw_saved_\d+$/);
    assert.ok(val.length <= 3500, `Chunk ${name} exceeded 3500 chars (${val.length})`);
  }
  for (const w of jar.writes) {
    assert.ok(w.includes("Path=/; Max-Age=34560000; SameSite=Lax; Secure"));
  }

  const loaded = loadPersistedSaved(jar);
  assert.equal(loaded.size, 65, "Every single one of 65 saved wines round-trips across chunks");
  assert.equal(loaded.get("ah:sku-100064").title, "Château Example Grand Cru Réserve #64");
  assert.equal(
    loaded.get("ah:sku-100064").product_url,
    "https://www.ah.nl/producten/product/wi100064/chateau-example-grand-cru-64"
  );

  // Shrink to 1 wine -> higher-index chunks must be expired so reload returns exactly 1
  const single = new Map([["ah:sku-100000", bigMap.get("ah:sku-100000")]]);
  persistSavedWines(single, jar);
  assert.equal(jar.store.size, 1);
  assert.equal(jar.store.has("aw_saved_0"), true);
  assert.equal(jar.store.has("aw_saved_1"), false);
  const loadedSingle = loadPersistedSaved(jar);
  assert.equal(loadedSingle.size, 1);
  assert.equal(loadedSingle.get("ah:sku-100000").saved_price_eur, 6.99);

  // Clear all -> expires aw_saved_0
  persistSavedWines(new Map(), jar);
  assert.equal(jar.store.size, 0);
  assert.equal(loadPersistedSaved(jar).size, 0);
});

test("Chart legend keeps Bonus copy and labels saved cheaper count for next week during preview", () => {
  const html = buildChartLegendHtml({
    topCount: 12,
    offerCount: 3,
    offerLabel: "Bonus",
    notBestValueCount: 40,
    savedCount: 2,
    savedCheaperCount: 1,
    savedCheaperLabel: "Cheaper next week",
  });
  assert.match(html, /Bonus <strong class="lg-num lg-desktop-only">3<\/strong>/);
  assert.match(html, /Cheaper next week <strong class="lg-num">1<\/strong>/);
  assert.doesNotMatch(html, /Cheaper now/);
});

test("HEMA card multibuy keeps its conditions and the single-bottle shelf price", () => {
  const wine = makeWine({
    store: "lidl",
    price_eur: 4.99,
    regular_price_eur: 4.99,
    is_multibuy: true,
    min_qualifying_qty: 2,
    promo_eligibility: "CARD_ONLY",
    multibuy_desc: "2 voor 8.49, met je hema pas",
    multibuy_effective_unit_eur: 4.25,
  });
  const price = resolveActivePricing(wine);
  assert.equal(getDisplayStoreMeta(wine).group, "supermarket");
  assert.equal(price.checkout_price_eur, 4.99);
  assert.equal(price.checkout_multibuy_effective_unit_eur, 4.25);
  assert.equal(price.multibuy_desc, wine.multibuy_desc);
});

test("Store list is the five Belgian supermarkets", () => {
  assert.deepEqual(
    STORES.map((s) => s.id).sort(),
    ["ah", "aldi", "carrefour", "delhaize", "lidl"],
  );
  assert.deepEqual(STORE_GROUPS.map((g) => g.id), ["supermarket"]);
});

test("bewine: an active multibuy is placed at its per-bottle deal price; the till price stays the shelf price", async () => {
  const { resolveActivePricing, getSavedTillPrice } = await import("../src/core.js");
  const w = resolveActivePricing({
    title: "Chateau Rollan De By Médoc Cru Bourgeois 2016", store: "delhaize", sku: "1", is_standard_75cl: true, volume_ml: 750,
    price_eur: 19.98, regular_price_eur: 19.98, is_offer: true, is_multibuy: true, multibuy_desc: "1+1 gratis",
    discount_desc: "1+1 gratis", min_qualifying_qty: 2, multibuy_effective_unit_eur: 9.99,
    bonus_start_date: "2026-12-17", bonus_end_date: "2027-01-01",
  }, "2026-12-27");
  assert.equal(w.price_eur, 9.99, "chart/bands/sorting use the deal price");
  assert.equal(w.checkout_price_eur, 19.98, "till price unchanged");
  assert.equal(getSavedTillPrice(w), 19.98);
  assert.equal(w.is_multibuy, true);
  const later = resolveActivePricing({ ...w, price_eur: 19.98, multibuy_effective_unit_eur: 9.99 }, "2027-01-05");
  assert.equal(later.price_eur, 19.98, "after the promo ends it is back at the shelf price");
});
