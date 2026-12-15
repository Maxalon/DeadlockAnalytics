// The player page's score charts (app/static/chart.js) in a real browser: a phone-sized touch
// screen, where a match's details open under the chart, and a desktop with a mouse.
// Run from this directory: npm test
const { after, before, test } = require("node:test");
const assert = require("node:assert/strict");
const { start } = require("./site");

const PLAYER = "/players/113956776";
const DESKTOP = { viewport: { width: 1280, height: 800 } };

let site;
before(async () => { site = await start(); });
after(() => site?.stop());

/** The player page, and the helpers the tests share. `kind`: "score" or "adjusted". */
async function open(t, options) {
  const context = await site.browser.newContext(options);
  t.after(() => context.close());
  const page = await context.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto(site.base + PLAYER);
  const h = {
    page,
    errors,
    tip: (kind) => page.locator(`.chart-wrap[data-kind="${kind}"] .chart-tip`),
    /** The middle of the chart's `i`-th match column, in the viewport as it is scrolled now. */
    async column(kind, i) {
      const hit = page.locator(`.chart-wrap[data-kind="${kind}"] .hit`).nth(i);
      await hit.scrollIntoViewIfNeeded();
      const box = await hit.boundingBox();
      return [box.x + box.width / 2, box.y + box.height / 2];
    },
    /** A finger on the chart's `i`-th match; resolves once its details show. */
    async tapMatch(kind, i) {
      await page.touchscreen.tap(...(await h.column(kind, i)));
      await h.tip(kind).waitFor({ state: "visible", timeout: 3000 });
    },
    /** A finger on the middle of an element, as far as it is on screen. */
    async tapOn(locator) {
      await locator.scrollIntoViewIfNeeded();
      const box = await locator.boundingBox();
      await page.touchscreen.tap(box.x + box.width / 2, box.y + box.height / 2);
    },
  };
  return h;
}

for (const width of [360, 390]) {
  const phone = { viewport: { width, height: 780 }, hasTouch: true, isMobile: true };

  test(`${width}px: a tap shows a match's details under the chart, a second tap opens the match`, async (t) => {
    const h = await open(t, phone);
    await h.tapMatch("adjusted", 2);
    assert.equal(new URL(h.page.url()).pathname, PLAYER);
    const chart = await h.page.locator('.chart-wrap[data-kind="adjusted"] svg').boundingBox();
    const tip = await h.tip("adjusted").boundingBox();
    assert.ok(tip.y >= chart.y + chart.height - 1, "the details sit under the chart, not over it");
    assert.ok(tip.x >= 0 && tip.x + tip.width <= width, "and inside the screen");
    const link = await h.tip("adjusted").locator(".tip-open").boundingBox();
    assert.ok(link.height >= 40, `the link to the match is ${link.height}px high`);
    assert.equal(await h.page.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth), false);
    // Another match: its details replace the first's.
    const first = await h.tip("adjusted").innerText();
    await h.page.touchscreen.tap(...(await h.column("adjusted", 5)));
    await h.page.waitForFunction((was) => document.querySelector('.chart-wrap[data-kind="adjusted"] .chart-tip').innerText !== was, first);
    assert.equal(new URL(h.page.url()).pathname, PLAYER);
    // The same match again opens it.
    await h.page.touchscreen.tap(...(await h.column("adjusted", 5)));
    await h.page.waitForURL("**/matches/*");
    assert.deepEqual(h.errors, []);
  });

  test(`${width}px: the link in the details opens the match`, async (t) => {
    const h = await open(t, phone);
    await h.tapMatch("score", 1);
    const link = h.tip("score").locator(".tip-open");
    const href = await link.getAttribute("href");
    await h.tapOn(link);
    await h.page.waitForURL(`**${href}`);
  });

  test(`${width}px: a tap outside the chart closes the details`, async (t) => {
    const h = await open(t, phone);
    await h.tapMatch("score", 3);
    await h.tapOn(h.page.locator("h1"));
    await h.tip("score").waitFor({ state: "hidden", timeout: 3000 });
    assert.equal(new URL(h.page.url()).pathname, PLAYER);
  });

  // The details take room in the page, so closing them moves everything below up. A tap below
  // them has to land on what the finger was on, before the page moves.
  test(`${width}px: with details open, a tap on a link below them follows that link`, async (t) => {
    const h = await open(t, phone);
    await h.tapMatch("adjusted", 2);
    await h.tapOn(h.page.locator(".explain a"));
    await h.page.waitForURL("**/model#length", { timeout: 3000 });
  });

  test(`${width}px: with details open under one chart, a tap on a match in the other shows that match`, async (t) => {
    const h = await open(t, phone);
    await h.tapMatch("score", 2);
    await h.page.touchscreen.tap(...(await h.column("adjusted", 4)));
    await h.tip("adjusted").waitFor({ state: "visible", timeout: 3000 });
    await h.tip("score").waitFor({ state: "hidden", timeout: 3000 });
    assert.equal(new URL(h.page.url()).pathname, PLAYER);
    assert.deepEqual(h.errors, []);
  });
}

test("the two charts name the scores apart", async (t) => {
  const h = await open(t, { viewport: { width: 390, height: 780 }, hasTouch: true, isMobile: true });
  await h.tapMatch("score", 2);
  const score = await h.tip("score").innerText();
  assert.match(score, /your score/);
  assert.match(score, /MVP score \(/, "the match MVP's score, with the gap to it");
  await h.tapMatch("adjusted", 2);
  const adjusted = await h.tip("adjusted").innerText();
  assert.match(adjusted, /for its length/);
  assert.match(adjusted, /your average \(/);
  assert.match(adjusted, /your MVP score/, "the player's own score is not called the MVP's");
});

test("mouse: hover shows the details inside the chart, a click opens the match", async (t) => {
  const h = await open(t, DESKTOP);
  for (const kind of ["score", "adjusted"]) {
    const chart = await h.page.locator(`.chart-wrap[data-kind="${kind}"] svg`).boundingBox();
    for (const i of [0, 4, 7]) {
      await h.page.mouse.move(...(await h.column(kind, i)));
      await h.tip(kind).waitFor({ state: "visible", timeout: 3000 });
      const tip = await h.tip(kind).boundingBox();
      assert.ok(tip.x >= chart.x - 1 && tip.x + tip.width <= chart.x + chart.width + 1, `${kind} ${i}: inside the chart's edges`);
    }
    assert.equal(await h.tip(kind).locator(".tip-open").count(), 0);
    assert.equal(await h.tip(kind).locator(".tip-note").isVisible(), true, '"click for the match" shows');
    await h.page.mouse.move(5, 5);
    await h.tip(kind).waitFor({ state: "hidden", timeout: 3000 });
  }
  await h.page.mouse.click(...(await h.column("adjusted", 4)));
  await h.page.waitForURL("**/matches/*");
  assert.deepEqual(h.errors, []);
});
