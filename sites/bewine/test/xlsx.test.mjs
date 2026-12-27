import test from "node:test";
import assert from "node:assert/strict";
import { crc32 } from "node:zlib";
import { buildXlsx } from "../src/xlsx.js";
import { wineWorkbook } from "../src/explore-core.js";

// Minimal reader for the stored (uncompressed) zip that buildXlsx writes.
function unzip(bytes) {
  const dv = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const files = {};
  let p = 0;
  while (dv.getUint32(p, true) === 0x04034b50) {
    const crc = dv.getUint32(p + 14, true), size = dv.getUint32(p + 18, true);
    const nameLen = dv.getUint16(p + 26, true), extra = dv.getUint16(p + 28, true);
    const name = new TextDecoder().decode(bytes.subarray(p + 30, p + 30 + nameLen));
    const data = bytes.subarray(p + 30 + nameLen + extra, p + 30 + nameLen + extra + size);
    assert.equal(crc32(data) >>> 0, crc, `crc of ${name}`);
    files[name] = new TextDecoder().decode(data);
    p += 30 + nameLen + extra + size;
  }
  assert.equal(dv.getUint32(bytes.length - 22, true), 0x06054b50, "end of central directory");
  return files;
}

test("buildXlsx writes a valid package with typed cells", () => {
  const f = unzip(buildXlsx([{
    name: "Wines",
    columns: [{ label: "Wine", width: 30 }, { label: "Price", style: "eur" }, { label: "Shop", style: "link" }],
    rows: [["Rioja & <Co> \u0001", 6.5, { url: "https://x.be/?a=1&b=2", text: "Shop" }], ["=1+1", null, null]],
    freeze: true, filter: true, colorScales: [1],
  }]));
  for (const n of ["[Content_Types].xml", "_rels/.rels", "xl/workbook.xml", "xl/_rels/workbook.xml.rels", "xl/styles.xml", "xl/worksheets/sheet1.xml", "xl/worksheets/_rels/sheet1.xml.rels"]) assert.ok(f[n], n);
  const s = f["xl/worksheets/sheet1.xml"];
  assert.ok(s.includes('<t xml:space="preserve">Rioja &amp; &lt;Co&gt; </t>'), "escaped, control char dropped");
  assert.match(s, /<c r="B2" s="\d+"><v>6.5<\/v><\/c>/);
  assert.ok(s.includes('<c r="A3" t="inlineStr"') && s.includes(">=1+1</t>"), "text, never a formula");
  assert.ok(!s.includes("<f>"));
  assert.ok(s.includes('state="frozen"') && s.includes('<autoFilter ref="A1:C3"/>') && s.includes('sqref="B2:B3"'));
  assert.ok(s.includes('<hyperlink ref="C2" r:id="rId1"/>'));
  assert.ok(f["xl/worksheets/_rels/sheet1.xml.rels"].includes('Target="https://x.be/?a=1&amp;b=2" TargetMode="External"'));
  assert.ok(f["xl/workbook.xml"].includes("'Wines'!$A$1:$C$3</definedName>"));
});

test("wineWorkbook: real numbers, safe links, an About sheet", () => {
  const rows = [
    { title: "Viña Real", store: "delhaize", wine_type: "red", volume_ml: 750, price_eur: 6.74, regular_price_eur: 8.99,
      is_offer: true, discount_desc: "-25%", bonus_start_date: "2026-12-20", bonus_end_date: "2026-12-31",
      rating: 3.9, ratings_count: 1200, product_url: "javascript:alert(1)", vivino_wine_id: 42 },
  ];
  const [wines, about] = wineWorkbook(rows, "2026-12-27", { delhaize: "2026-12-26" }, "https://koeneelen.github.io/bewine/explore.html?promo=1");
  assert.equal(wines.name, "Wines");
  const col = (label) => wines.columns.findIndex((c) => c.label === label);
  const r = wines.rows[0];
  assert.equal(r[col("Price")], 6.74);
  assert.equal(r[col("Vivino rating")], 3.9);
  assert.equal(r[col("Discount %")], 25);
  assert.equal(r[col("Shop")], null, "javascript: link dropped");
  assert.deepEqual(r[col("Vivino")], { url: "https://www.vivino.com/w/42", text: "Vivino" });
  assert.ok(wines.colorScales.includes(col("Vivino rating")));
  assert.equal(about.name, "About");
  const text = about.rows.flat().map((c) => (c && c.url) || c).join("\n");
  assert.ok(text.includes("explore.html?promo=1") && text.includes("Delhaize") && text.includes("26/12"));
});
