// The build editor's ability order: steps are dragged (held first on a touch screen) or moved with
// buttons, and never past the unlock or upgrades of their own ability. Run from this directory: npm test
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { open, PHONE, DESKTOP } = require("./harness");

const HERO = 13;
// Abilities by position, U: unlock, then the upgrades in order.
const START = "0U 1U 2U 3U 0T1 1T1 2T1 2T2 2T3 3T1";

/** The editor on its ability tab, with the steps of START set by tapping the abilities. */
async function editor(t, options = PHONE) {
  const h = await open(t, `/planner?hero=${HERO}`, options);
  const { page } = h;
  await page.waitForFunction(() => document.querySelectorAll("#ed-abilities [data-ab]").length === 4);
  if (options !== DESKTOP) await page.locator('.ed-tabs [data-tab="abilities"]').tap();
  for (const s of START.split(" ")) await page.locator("#ed-abilities [data-ab]").nth(Number(s[0])).click();
  h.order = () => page.evaluate(() => {
    const ids = DL.editor.hero().abilities.map((a) => a.id);
    const tiers = {};
    return DL.editor.state.order.map((s) => {
      if (s.type === 2) return `${ids.indexOf(s.id)}U`;
      tiers[s.id] = (tiers[s.id] || 0) + 1;
      if (s.delta !== -[1, 2, 5][tiers[s.id] - 1]) return "wrong cost";
      return `${ids.indexOf(s.id)}T${tiers[s.id]}`;
    }).join(" ");
  });
  /** What the board shows, read from its columns. */
  h.shown = () => page.evaluate(() => [...document.querySelectorAll("#ed-order .sk-step:enabled")].map((el) => {
    const row = [...el.querySelectorAll(".cell")].findIndex((c) => c.firstChild);
    return `${row}${el.querySelector(".unlock") ? "U" : `T${{ 1: 1, 2: 2, 5: 3 }[el.querySelector("i").textContent]}`}`;
  }).join(" "));
  h.same = async (want) => {
    assert.equal(await h.order(), want);
    assert.equal(await h.shown(), want);
    assert.equal(await page.locator("#ed-order.dragging").count(), 0);
  };
  h.step = (i) => page.locator("#ed-order .sk-step").nth(i);
  h.at = async (i) => {
    const r = await h.step(i).boundingBox();
    return [r.x + r.width / 2, r.y + r.height / 2];
  };
  /** A finger that rests on step `from`, then slides to step `to`; it stays down. */
  h.hold = async (from, to) => {
    await h.step(from).scrollIntoViewIfNeeded();
    await page.evaluate(() => document.querySelector("#ed-order").scrollIntoView({ block: "center" }));
    const [x1, y1] = await h.at(from);
    const [x2, y2] = await h.at(to);
    await h.touch("touchStart", x1, y1);
    await page.waitForTimeout(600);
    for (let i = 1; i <= 8; i++) await h.touch("touchMove", x1 + ((x2 - x1) * i) / 8, y1 + ((y2 - y1) * i) / 8);
  };
  await h.same(START);
  return h;
}

test("touch: a held step slides to another place, across the bands, and the page stays put", async (t) => {
  const h = await editor(t);
  // Ability 4's T1 in front of ability 3's upgrades.
  await h.hold(9, 6);
  const y = await h.page.evaluate(() => scrollY);
  assert.equal(await h.shown(), "0U 1U 2U 3U 0T1 1T1 3T1 2T1 2T2 2T3", "shown while dragging");
  assert.equal(await h.order(), START, "but not set yet");
  await h.lift();
  await h.same("0U 1U 2U 3U 0T1 1T1 3T1 2T1 2T2 2T3");
  assert.equal(await h.page.evaluate(() => scrollY), y);
  assert.match(await h.page.locator("#ed-step").innerText(), /^7\. T1/);
  assert.deepEqual(h.errors, []);
});

test("a step stops at its own ability's unlock and upgrades", async (t) => {
  const h = await editor(t);
  await h.hold(7, 0); // 2T2 to the front: only up to its T1
  await h.lift();
  await h.same(START);
  await h.hold(2, 9); // 2U to the end: only up to its T1
  await h.lift();
  await h.same("0U 1U 3U 0T1 1T1 2U 2T1 2T2 2T3 3T1");
  await h.hold(8, 9); // the last upgrade is free to go later
  await h.lift();
  await h.same("0U 1U 3U 0T1 1T1 2U 2T1 2T2 3T1 2T3");
});

test("touch: a swipe over the board scrolls the page and moves nothing", async (t) => {
  const h = await editor(t);
  await h.page.evaluate(() => { document.querySelector("main").style.minHeight = "3000px"; document.querySelector("#ed-order").scrollIntoView({ block: "center" }); });
  const y = await h.page.evaluate(() => scrollY);
  const [x, y1] = await h.at(4);
  await h.swipe(x, y1, y1 - 150);
  await h.page.waitForFunction((from) => scrollY > from + 50, y);
  await h.same(START);
});

test("an interrupted drag puts the step back, and the next one works", async (t) => {
  const h = await editor(t);
  await h.hold(9, 6);
  await h.touch("touchCancel");
  await h.same(START);
  await h.hold(9, 6);
  await h.page.keyboard.press("Escape");
  await h.same(START);
  await h.lift();
  await h.same(START);
  await h.page.waitForTimeout(400);
  await h.hold(9, 8);
  await h.lift();
  await h.same("0U 1U 2U 3U 0T1 1T1 2T1 2T2 3T1 2T3");
});

test("a tap opens the buttons: earlier, later, remove", async (t) => {
  const h = await editor(t);
  const act = (a) => h.page.locator(`#ed-step [data-step-act="${a}"]`);
  await h.step(9).tap();
  for (let i = 0; i < 3; i++) await act("-1").tap();
  await h.same("0U 1U 2U 3U 0T1 1T1 3T1 2T1 2T2 2T3");
  await act("1").tap();
  await h.same("0U 1U 2U 3U 0T1 1T1 2T1 3T1 2T2 2T3");
  await h.step(9).tap();
  assert.equal(await act("1").isDisabled(), true, "nothing after the last step");
  await h.step(8).tap();
  assert.equal(await act("1").isDisabled(), true, "T2 can't go behind its T3");
  await h.step(7).tap();
  await act("rm").tap();
  await h.same("0U 1U 2U 3U 0T1 1T1 2T1 2T2 2T3");
  await h.step(0).tap();
  await act("info").tap();
  await h.opened();
});

test("mouse: a drag moves, a click only selects, and the order is saved as moved", async (t) => {
  const h = await editor(t, DESKTOP);
  const [x1, y1] = await h.at(9);
  const [x2, y2] = await h.at(6);
  await h.page.mouse.move(x1, y1);
  await h.page.mouse.down();
  await h.page.mouse.move(x2, y2, { steps: 6 });
  await h.page.mouse.up();
  const want = "0U 1U 2U 3U 0T1 1T1 3T1 2T1 2T2 2T3";
  await h.same(want);
  await h.step(4).click();
  assert.match(await h.page.locator("#ed-step").innerText(), /^5\. T1/);
  await h.same(want);
  await h.page.locator("#ed-save").click();
  await h.page.waitForFunction(() => /\/planner\/\d+$/.test(location.pathname));
  await h.page.reload();
  await h.page.waitForFunction(() => document.querySelectorAll("#ed-order .sk-step:enabled").length === 10);
  await h.same(want);
});

for (const width of [360, 390]) {
  test(`fits a ${width}px screen, with targets a thumb can hit`, async (t) => {
    const h = await editor(t, { ...PHONE, viewport: { width, height: 740 } });
    await h.step(9).tap();
    const m = await h.page.evaluate(() => {
      const size = (el) => { const r = el.getBoundingClientRect(); return { w: r.width, h: r.height, right: r.right, over: el.scrollWidth > el.clientWidth + 1 }; };
      return {
        page: document.documentElement.scrollWidth,
        steps: [...document.querySelectorAll(".sk-step")].map(size),
        // Each icon sits in its ability's row, in every band that shows icons.
        rows: [...document.querySelectorAll(".sk-band")].every((b) => [...b.querySelectorAll(".sk-icons img")].every((img, i) =>
          Math.abs(img.getBoundingClientRect().top - b.querySelectorAll(".sk-step .cell")[i].getBoundingClientRect().top) < 1)),
        buttons: [...document.querySelectorAll("#ed-step button")].map(size),
      };
    });
    assert.equal(m.rows, true, "icons line up with the rows");
    assert.ok(m.page <= width, "no sideways scroll");
    assert.ok(m.steps.every((s) => s.h >= 40 && s.w >= 30 && s.right <= width), JSON.stringify(m.steps[0]));
    assert.ok(m.buttons.every((b) => b.h >= 40 && !b.over && b.right <= width), JSON.stringify(m.buttons));
  });
}
