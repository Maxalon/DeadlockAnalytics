// What the browser tests share: the site on a free port, a browser, and a page with real touch
// input. Requiring it starts both before a file's tests and stops them after.
const { after, before } = require("node:test");
const { spawn } = require("node:child_process");
const net = require("node:net");
const path = require("node:path");
const { chromium } = require("playwright");

const ROOT = path.resolve(__dirname, "../..");
const PHONE = { viewport: { width: 390, height: 780 }, hasTouch: true, isMobile: true };
const DESKTOP = { viewport: { width: 1280, height: 800 } };

let server;
let browser;
let base;

function freePort() {
  return new Promise((resolve, reject) => {
    const s = net.createServer();
    s.once("error", reject);
    s.listen(0, "127.0.0.1", () => {
      const { port } = s.address();
      s.close(() => resolve(port));
    });
  });
}

before(async () => {
  const port = await freePort();
  base = `http://127.0.0.1:${port}`;
  server = spawn(process.env.PYTHON || "python3", ["-m", "tests.browser.serve", String(port)], { cwd: ROOT, stdio: ["ignore", "inherit", "inherit"] });
  for (let i = 0; ; i++) {
    if (server.exitCode !== null) throw new Error("the test server didn't start");
    if ((await fetch(`${base}/gamedata.json`).catch(() => null))?.ok) break;
    if (i > 150) throw new Error("the test server didn't answer");
    await new Promise((r) => setTimeout(r, 200));
  }
  browser = await chromium.launch();
});
after(async () => {
  await browser?.close();
  server?.kill();
});

/** A page without the game UI. */
async function openPlain(t, url, options = PHONE) {
  const context = await browser.newContext(options);
  t.after(() => context.close());
  const page = await context.newPage();
  await page.goto(base + url);
  return page;
}

/** A page with the game UI loaded, and the helpers the tests share. */
async function open(t, url = "/items", options = PHONE) {
  const context = await browser.newContext(options);
  t.after(() => context.close());
  const page = await context.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto(base + url);
  await page.waitForFunction(() => window.DL?.data && window.Sheet);
  const cdp = await context.newCDPSession(page);
  const h = {
    page,
    errors,
    /** One finger event: "touchStart" or "touchMove" at (x, y), or "touchCancel". */
    touch: (type, x, y) => cdp.send("Input.dispatchTouchEvent", { type, touchPoints: x === undefined ? [] : [{ x, y }] }),
    /** A finger from (x, y1) to (x, y2) over `ms`; `lift: false` leaves it down. */
    async swipe(x, y1, y2, { ms = 200, steps = 12, lift = true } = {}) {
      await cdp.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [{ x, y: y1 }] });
      for (let i = 1; i <= steps; i++) {
        await page.waitForTimeout(ms / steps);
        await cdp.send("Input.dispatchTouchEvent", { type: "touchMove", touchPoints: [{ x, y: y1 + ((y2 - y1) * i) / steps }] });
      }
      if (lift) await h.lift();
    },
    lift: () => cdp.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] }),
    state: () => page.evaluate(() => {
      const d = document.querySelector(".sheet-dialog");
      const s = d.querySelector(".sheet-scroller");
      const c = d.querySelector(".sheet-content");
      return {
        open: d.open,
        atOpenStop: d.open && s.scrollTop >= s.scrollHeight - s.clientHeight - 1,
        content: Math.round(c.scrollTop),
        contentMax: c.scrollHeight - c.clientHeight,
        top: Math.round(d.querySelector(".sheet").getBoundingClientRect().top),
        label: d.getAttribute("aria-label"),
        pageY: Math.round(scrollY),
      };
    }),
    /** Resolves once the sheet rests fully open; fails if it doesn't get there. */
    opened: () => page.waitForFunction(() => {
      const d = document.querySelector(".sheet-dialog");
      const s = d?.querySelector(".sheet-scroller");
      return d?.open && s.scrollTop > 0 && s.scrollTop >= s.scrollHeight - s.clientHeight - 1;
    }, null, { timeout: 5000 }),
    closed: () => page.waitForFunction(() => document.querySelector(".sheet-dialog")?.open === false, null, { timeout: 5000 }),
    /** After a gesture that must not close the sheet: let it settle, then it rests open. */
    async stillOpen() {
      await page.waitForTimeout(700);
      await h.opened();
    },
    async show(html) {
      await page.evaluate((x) => { window.sheetEl = Sheet.open(x); }, html);
      await h.opened();
      return h.state();
    },
  };
  return h;
}

module.exports = { open, openPlain, PHONE, DESKTOP };
