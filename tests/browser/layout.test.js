// The layout of a build in the game's shop: the numbers against boxes the game itself sized, the
// automatic arrangement, and changing it by touch and mouse. Run from this directory: npm test
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { open, PHONE, DESKTOP } = require("./harness");
const Layout = require("../../app/static/build-layout.js");

// Real categories from public in-game builds, sized by the game's own "Compact" button:
// [name, description, optional, number of items, width, height].
const REAL = require("../fixtures/game_boxes.json");
const HERO = 13;

test("widths and rows: the game's own numbers", () => {
  assert.deepEqual([1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12].map(Layout.widthFor), [100, 176, 258, 340, 422, 504, 586, 668, 750, 832, 914, 996]);
  for (const [, , , n, width, height] of REAL) {
    const cols = Layout.columns(width);
    assert.equal(Layout.widthFor(cols), width);
    // What is left over the item rows is the header: 31 and whole lines more.
    assert.ok(height - 12 - 120 * Math.ceil(n / cols) >= 31);
  }
  assert.deepEqual(Layout.lines([504, 504, 100, 1030, 100]), [[0, 1], [2], [3], [4]]);
});

/** The editor with these categories ([name, description, optional, items]), on its layout tab. */
async function editor(t, cats, options = PHONE) {
  const h = await open(t, `/planner?hero=${HERO}`, options);
  const { page } = h;
  const url = await page.evaluate(async ([hero, list]) => {
    const ids = DL.data.items.map((it) => it.id);
    let at = 0;
    const mod_categories = list.map(([name, description, optional, n, width, height]) => ({
      name, description, optional, width, height, mods: Array.from({ length: n }, () => ({ ability_id: ids[at++ % ids.length] })),
    }));
    const r = await fetch("/api/builds", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ hero_id: hero, name: "Layout", details: { mod_categories } }) });
    return (await r.json()).url;
  }, [HERO, cats]);
  await page.goto(new URL(url, page.url()).href);
  await page.waitForFunction(() => document.querySelector("#ed-layout .lay-box"));
  if (options !== DESKTOP) await page.locator('.ed-tabs [data-tab="layout"]').tap();
  h.box = (i) => page.locator(".lay-box").nth(i);
  h.names = () => page.evaluate(() => DL.editor.state.cats.map((c) => c.name).join(" "));
  /** The lines the browser breaks the boxes into, and those the numbers say. */
  h.lines = () => page.evaluate(() => {
    const seen = [];
    document.querySelectorAll(".lay-box").forEach((el, i) => {
      const top = Math.round(el.getBoundingClientRect().top);
      if (seen.at(-1)?.top !== top) seen.push({ top, at: [] });
      seen.at(-1).at.push(i);
    });
    return seen.map((s) => s.at);
  });
  h.saved = async () => {
    if (options !== DESKTOP) await page.locator('.ed-tabs [data-tab="build"]').tap();
    await page.locator("#ed-save").click();
    await page.waitForFunction(() => document.querySelector("#ed-msg .pos"));
    return page.evaluate(async () => {
      const text = await (await fetch(location.href)).text();
      return JSON.parse(new DOMParser().parseFromString(text, "text/html").getElementById("editor-state").textContent);
    });
  };
  return h;
}

test("the preview draws real boxes as tall as the game does", async (t) => {
  // Without a height, as the site publishes them, in the site's own markup at full size.
  const h = await open(t, `/planner?hero=${HERO}`, { viewport: { width: 1600, height: 900 } });
  const got = await h.page.evaluate(async (real) => {
    await Promise.all(BuildLayout.FONTS.map((f) => document.fonts.load(f)));
    const root = document.createElement("div");
    document.querySelector("main").append(root);
    const items = DL.data.items.map((it) => it.id);
    const boxes = real.map(([name, description, optional, n, width]) => ({ name, description, optional, width, height: null, items: Array.from({ length: n }, (_, i) => items[i % items.length]) }));
    DL.layoutEditor(root, { boxes: () => boxes, auto: () => false }).render();
    const pen = document.createElement("canvas").getContext("2d");
    const measure = (text, font) => { pen.font = font; return pen.measureText(text).width; };
    return [...root.querySelectorAll(".lay-box")].map((el, i) => ({
      drawn: el.offsetHeight, counted: BuildLayout.boxHeight({ ...boxes[i], n: boxes[i].items.length }, boxes[i].width, measure),
    }));
  }, REAL);
  const near = (key, list) => list.filter(([g, r]) => Math.abs(g[key] - r[5]) <= 2).length / list.length;
  const pairs = REAL.map((r, i) => [got[i], r]);
  const single = pairs.filter(([, r]) => (r[5] - 43) % 120 === 0);
  const wrapped = pairs.filter(([, r]) => (r[5] - 43) % 120 !== 0);
  const share = { single: near("drawn", single), wrapped: near("drawn", wrapped), counted: near("counted", pairs) };
  t.diagnostic(JSON.stringify(share));
  assert.ok(share.single >= 0.95, `one-line headers: ${share.single}`);
  // The game's font isn't free: a word at the end of a line may break differently.
  assert.ok(share.wrapped >= 0.7, `headers of several lines: ${share.wrapped}`);
  assert.ok(share.counted >= 0.8, `the numbers behind the arrangement: ${share.counted}`);
});

const CATS = [["First", "", false, 1], ["Second", "", false, 2], ["Third", "", true, 7], ["Fourth", "a longer description of what to buy here and why", false, 4], ["Fifth", "", false, 6], ["Sixth", "and situational", true, 11]];

test("arranged automatically: no wide empty rows, and the lines hold in the game", async (t) => {
  const h = await editor(t, CATS);
  const { details } = await h.saved();
  assert.equal(details.auto_layout, true);
  const widths = details.mod_categories.map((c) => c.width);
  assert.ok(details.mod_categories.every((c) => c.height === undefined), "heights are left to the game");
  assert.ok(widths[0] < 300 && widths[1] < 400, `small boxes stay small: ${widths}`);
  await h.page.locator('.ed-tabs [data-tab="layout"]').tap();
  const lines = await h.lines();
  assert.deepEqual(lines, Layout.lines(widths));
  assert.ok(lines.length <= 3, JSON.stringify(lines));
  // Even if the game's panel had a little less or more room, each line would end where it does.
  for (const line of lines.slice(0, -1)) {
    const used = line.reduce((a, i) => a + widths[i] + 10, 0);
    assert.ok(used <= 1065 && used > 1050, `line filled to ${used}`);
  }
  assert.deepEqual(h.errors, []);
});

test("small on a phone, everything still breaks as at full size, and no label is cut off", async (t) => {
  const cats = [["Oppressed Early", "", false, 1], ["Rush if possible", "", true, 1], ["3200 cutoff", "", false, 1], ...CATS];
  for (const options of [PHONE, DESKTOP]) {
    const h = await editor(t, cats, options);
    const seen = await h.page.evaluate(() => [...document.querySelectorAll(".lay-box")].map((el) => {
      const items = [...el.querySelectorAll(".lay-item")];
      const right = (x) => x.getBoundingClientRect().right;
      return {
        width: parseFloat(el.style.width), n: items.length,
        side: items.filter((x) => x.offsetTop === items[0].offsetTop).length,
        cut: [...el.querySelectorAll(".lay-name, .lay-opt")].some((x) => right(x) > right(el) + 0.5),
      };
    }));
    for (const b of seen) {
      assert.equal(b.side, Math.min(b.n, Layout.columns(b.width)), JSON.stringify(b));
      assert.ok(!b.cut, JSON.stringify(b));
    }
  }
});

test("touch: the buttons resize and move a box, and automatic brings the layout back", async (t) => {
  const h = await editor(t, CATS);
  const act = (a) => h.page.locator(`#ed-layout [data-lay="${a}"]`);
  await h.box(1).tap();
  await act("wider").tap();
  let c = (await h.saved()).details;
  assert.equal(c.auto_layout, undefined);
  assert.ok([258, 340, 422].includes(c.mod_categories[1].width), String(c.mod_categories[1].width));
  await h.page.locator('.ed-tabs [data-tab="layout"]').tap();
  await act("1").tap();
  assert.equal(await h.names(), "First Third Second Fourth Fifth Sixth");
  assert.equal(await h.box(2).getAttribute("aria-pressed"), "true", "the box stays picked");
  await act("auto").tap();
  c = (await h.saved()).details;
  assert.equal(c.auto_layout, true);
});

test("touch: a held box moves to where it is let go; a swipe moves nothing", async (t) => {
  const h = await editor(t, CATS);
  await h.page.evaluate(() => document.querySelector(".lay-panel").scrollIntoView({ block: "center" }));
  const mid = async (i) => { const r = await h.box(i).boundingBox(); return [r.x + r.width / 2, r.y + r.height / 2]; };
  const [x, y] = await mid(5);
  await h.swipe(x, y, y - 60);
  assert.equal(await h.names(), "First Second Third Fourth Fifth Sixth");
  await h.page.evaluate(() => document.querySelector(".lay-panel").scrollIntoView({ block: "center" }));
  await h.page.waitForTimeout(400);
  const [x1, y1] = await mid(5);
  const [x2, y2] = await mid(2);
  await h.touch("touchStart", x1, y1);
  await h.page.waitForTimeout(600);
  for (let i = 1; i <= 6; i++) await h.touch("touchMove", x1 + ((x2 - x1) * i) / 6, y1 + ((y2 - y1) * i) / 6);
  assert.equal(await h.page.locator(".lay-box.drop-before").count(), 1);
  await h.lift();
  assert.equal(await h.names(), "First Second Sixth Third Fourth Fifth");
});

test("mouse: dragging the edge sets the width in whole items; Esc puts it back", async (t) => {
  const h = await editor(t, CATS, DESKTOP);
  const width = (i) => h.page.evaluate((k) => DL.editor.state.cats[k].width, i);
  const at = 3;
  await h.box(at).click();
  const drag = async (dx) => {
    const r = await h.page.locator(".lay-edge").boundingBox();
    await h.page.mouse.move(r.x + r.width - 6, r.y + r.height / 2);
    await h.page.mouse.down();
    await h.page.mouse.move(r.x + r.width - 6 + dx, r.y + r.height / 2, { steps: 5 });
  };
  await drag(-50);
  await h.page.keyboard.press("Escape");
  await h.page.mouse.up();
  assert.equal(await h.page.evaluate(() => DL.editor.state.auto), true, "nothing changed");
  await drag(-90);
  await h.page.mouse.up();
  assert.equal(await h.page.evaluate(() => DL.editor.state.auto), false);
  assert.ok([100, 176, 258, 340, 422].includes(await width(at)), String(await width(at)));
  assert.equal(await h.names(), "First Second Third Fourth Fifth Sixth");
});

test("a layout from the game is kept, a height only while its box is unchanged", async (t) => {
  const h = await editor(t, [["One", "", false, 2, 300.5, 200], ["Two", "", false, 3, 258, 163]]);
  await h.page.locator('.ed-tabs [data-tab="build"]').tap();
  await h.page.locator('#ed-cats [data-act="optional"]').first().tap();
  const { details } = await h.saved();
  assert.deepEqual(details.mod_categories.map((c) => [c.width, c.height]), [[300.5, undefined], [258, 163]]);
});

test("tags: picked in three places, removed, saved", async (t) => {
  const h = await editor(t, CATS);
  await h.page.locator('.ed-tabs [data-tab="build"]').tap();
  const tags = h.page.locator("#ed-tags .tag");
  const pick = async (i, name) => {
    await tags.nth(i).tap();
    await h.opened();
    await h.page.locator(".tag-sheet button", { hasText: name }).first().tap();
    await h.closed();
  };
  await pick(0, "Weapon");
  await pick(2, "Spirit");
  assert.deepEqual(await tags.allInnerTexts(), ["Weapon", "Spirit", "+ Tag"]);
  assert.deepEqual((await h.saved()).tags, [47026193, 36498494]);
  await pick(0, "Remove this tag");
  assert.deepEqual((await h.saved()).tags, [36498494]);
});

for (const width of [360, 390]) {
  test(`fits a ${width}px screen, zoomed in too`, async (t) => {
    const h = await editor(t, CATS, { ...PHONE, viewport: { width, height: 740 } });
    await h.box(2).tap();
    const check = () => h.page.evaluate(() => ({
      page: document.documentElement.scrollWidth,
      small: [...document.querySelectorAll("#ed-layout button, .ed-tabs button, #ed-tags button")].filter((b) => b.offsetParent && (b.offsetHeight < 40 || b.scrollWidth > b.clientWidth + 1)).map((b) => b.textContent),
      boxes: Math.min(...[...document.querySelectorAll(".lay-box")].map((b) => b.getBoundingClientRect().height)),
      tabs: [...document.querySelectorAll(".ed-tabs button")].every((b) => { const r = b.getBoundingClientRect(); return r.left >= 0 && r.right <= innerWidth; }),
    }));
    let m = await check();
    assert.ok(m.page <= width && m.boxes >= 40, JSON.stringify(m));
    assert.deepEqual(m.small, []);
    assert.ok(m.tabs, "all tabs are on screen");
    const before = await h.lines();
    await h.page.locator('[data-lay="zoom"]').tap();
    m = await check();
    assert.ok(m.page <= width, "only the panel scrolls sideways");
    const narrowest = await h.page.evaluate(() => Math.min(...[...document.querySelectorAll(".lay-box")].map((b) => b.getBoundingClientRect().width)));
    assert.ok(narrowest >= 40, `a thumb can hit every box: ${narrowest}`);
    assert.deepEqual(await h.lines(), before, "zooming changes no line");
  });
}
