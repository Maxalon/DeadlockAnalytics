// The site and a browser for the browser tests: tests/browser/serve.py on a free port.
const { spawn } = require("node:child_process");
const net = require("node:net");
const path = require("node:path");
const { chromium } = require("playwright");

const ROOT = path.resolve(__dirname, "../..");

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

/** Starts the site and a browser; resolves to { base, browser, stop } once the site answers. */
async function start() {
  const port = await freePort();
  const base = `http://127.0.0.1:${port}`;
  const server = spawn(process.env.PYTHON || "python3", ["-m", "tests.browser.serve", String(port)], { cwd: ROOT, stdio: ["ignore", "inherit", "inherit"] });
  for (let i = 0; ; i++) {
    if (server.exitCode !== null) throw new Error("the test server didn't start");
    if ((await fetch(`${base}/gamedata.json`).catch(() => null))?.ok) break;
    if (i > 150) throw new Error("the test server didn't answer");
    await new Promise((r) => setTimeout(r, 200));
  }
  const browser = await chromium.launch();
  return {
    base,
    browser,
    async stop() {
      await browser.close();
      server.kill();
    },
  };
}

module.exports = { start };
