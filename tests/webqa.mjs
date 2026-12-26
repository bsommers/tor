// Drives the web interface in headless Chrome; run by test_web_browser.py.
// usage: node webqa.mjs <login url> <chrome> <profile dir>
import { spawn } from "node:child_process";
import { readFileSync } from "node:fs";

const [url, binary, profile] = process.argv.slice(2);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const chrome = spawn(binary, ["--headless=new", "--remote-debugging-port=0",
  `--user-data-dir=${profile}`, "about:blank"], { stdio: "ignore" });
try {
  let port;
  for (let i = 0; i < 100 && !port; i += 1) {
    await sleep(100);
    try { port = readFileSync(`${profile}/DevToolsActivePort`, "utf8").split("\n")[0]; } catch { /* not yet */ }
  }
  const tabs = await (await fetch(`http://127.0.0.1:${port}/json`)).json();
  const ws = new WebSocket(tabs.find((t) => t.type === "page").webSocketDebuggerUrl);
  await new Promise((r) => ws.addEventListener("open", r));
  let id = 0;
  const waiting = new Map();
  ws.addEventListener("message", (e) => {
    const m = JSON.parse(e.data);
    if (m.id) waiting.get(m.id)(m.result);
  });
  const send = (method, params) => new Promise((r) => {
    waiting.set(++id, r);
    ws.send(JSON.stringify({ id, method, params }));
  });
  const js = async (expression) => (await send("Runtime.evaluate", { expression, returnByValue: true })).result.value;
  const until = async (expression) => {
    for (let i = 0; i < 100; i += 1) {
      if (await js(expression)) return;
      await sleep(100);
    }
    throw new Error(`timed out: ${expression}`);
  };
  await send("Page.navigate", { url });
  await until("!!document.querySelector('tbody tr')");
  await js("window.heading = document.querySelector('h1'); document.querySelector('.skip').click()");
  await sleep(500);
  const skipKeepsView = await js("window.heading.isConnected && document.activeElement.id === 'main'");
  await js("document.querySelector('a[href=\"/repos\"]').click()");
  await until("!!document.querySelector('tbody a')");
  // Type in a filter and leave before its delay has passed.
  await js(`const box = document.getElementById('f-query'); box.value = 'a';
    box.dispatchEvent(new Event('input')); document.querySelector('tbody a').click()`);
  await sleep(1000);
  console.log(JSON.stringify({ skipKeepsView, repoQuery: await js("location.search") }));
  ws.close();
} finally {
  chrome.kill();
}
