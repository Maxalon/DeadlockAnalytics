// The Clips page: every version plays and downloads by touch, and nothing overflows a phone.
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { openPlain, PHONE, DESKTOP } = require("./harness");

for (const [name, options] of [["360px phone", { ...PHONE, viewport: { width: 360, height: 740 } }], ["phone", PHONE], ["desktop", DESKTOP]]) {
  test(`everything fits and can be hit: ${name}`, async (t) => {
    const page = await openPlain(t, "/clips", options);
    const sizes = await page.evaluate(() => ({
      sideways: document.documentElement.scrollWidth - document.documentElement.clientWidth,
      targets: [...document.querySelectorAll(".clip-versions button, .clip-versions a")].map((e) => e.getBoundingClientRect().height),
      spill: [...document.querySelectorAll(".clip *")].filter((e) => e.scrollWidth > e.clientWidth + 1 && e.clientWidth > 0).length,
    }));
    assert.equal(sizes.sideways, 0);
    assert.equal(sizes.spill, 0);
    assert.equal(sizes.targets.length, 8);
    assert.ok(sizes.targets.every((h) => h >= 40), sizes.targets.join());
  });
}

test("a tap picks the version, in its own clip only", async (t) => {
  const page = await openPlain(t, "/clips", PHONE);
  const state = () => page.evaluate(() => [...document.querySelectorAll(".clip")].map((c) => [
    c.querySelector("video").getAttribute("src").split("/").pop(),
    c.querySelector('[aria-pressed="true"]').textContent,
  ]));
  assert.deepEqual(await state(), [["1440p.mp4", "1440p"], ["1440p.mp4", "1440p"]]);
  await page.locator(".clip").nth(1).getByRole("button", { name: "4K" }).tap();
  assert.deepEqual(await state(), [["1440p.mp4", "1440p"], ["4k.mp4", "4K"]]);
});
