const { chromium } = require(require.resolve("playwright", { paths: [__dirname, process.cwd()] }));
const assert = require("node:assert");

(async () => {
  const browser = await chromium.launch({ args: ["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream"] });
  const page = await browser.newPage({ viewport: { width: 1360, height: 850 } });
  globalThis.failPage = page;
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  // Headless Chromium has no voices; record what would be spoken.
  await page.addInitScript(() => {
    window.spoken = [];
    Object.defineProperty(window, "speechSynthesis", { value: {
      getVoices: () => [], cancel() {}, pause() {}, resume() {}, addEventListener() {}, removeEventListener() {},
      speak(u) { window.spoken.push(u.text); setTimeout(() => u.onend && u.onend(), 120); } } });
  });
  await page.addInitScript(() => {
    window.SpeechRecognition = class {
      start() { this.t = setTimeout(() => { this.onresult && this.onresult({ results: [[{ transcript: "hello voice" }]] }); setTimeout(() => this.onend && this.onend(), 60); }, 900); }
      stop() { clearTimeout(this.t); this.onend && this.onend(); }
    };
  });
  const shot = (n) => page.screenshot({ path: `${process.env.SHOTS || "docs"}/${n}.png` });
  const step = (s) => console.log("ok -", s);
  const send = async (t) => { await page.getByLabel("Message").fill(t); await page.getByLabel("Message").press("Enter"); };
  const idle = () => page.locator("article.live").waitFor({ state: "detached", timeout: 20000 });

  await page.goto("http://127.0.0.1:3000");
  await page.getByText("New here?").click();
  await page.getByLabel("Email").fill(`e2e${Date.now()}@example.com`);
  await page.getByLabel("Password").fill("correct horse 1");
  await page.getByRole("button", { name: "Create account" }).click();
  await page.getByText("Hi, what's on your mind?").waitFor();
  await shot("chitti-1"); step("register");

  await page.getByRole("button", { name: "Memory", exact: true }).click();
  await page.getByPlaceholder("Something Chitti should remember").fill("I like Python");
  await page.getByRole("button", { name: "Save" }).click();
  await page.locator(".panel li", { hasText: "I like Python" }).waitFor();
  await page.getByRole("button", { name: "Close" }).click(); step("memory saved");

  await send("hello from one");
  await page.getByText("[test double 1.0] Reply. I know you like Python.").waitFor();
  await idle();
  assert.strictEqual(await page.locator(".who").count(), 0, "no name labels on messages");
  const visible = await page.locator("body").innerText();
  assert(!/Chitti 1\.0|Chitti 2\.0|\bYou\b/.test(visible), "UI must not show version names or 'You'");
  step("streamed reply with memory; no 1.0/2.0/You labels");

  await page.getByRole("button", { name: "Emperor", exact: true }).click();
  await page.locator(".overlay.up").waitFor();
  await page.waitForTimeout(2300); await shot("activation");
  await page.getByText("Well, well... Did you miss me?", { exact: true }).waitFor({ timeout: 15000 });
  await page.locator(".overlay").waitFor({ state: "detached", timeout: 15000 });
  const spoken = await page.evaluate(() => window.spoken.join(" "));
  await page.evaluate(() => { window.spoken.length = 0; });
  for (const line of ["CHITTI 2.0.", "RED CHIP ACTIVATED.", "ALL SYSTEMS OPERATIONAL."]) assert(spoken.includes(line), `not spoken: ${line}`);
  assert.strictEqual(spoken.split("RED CHIP").length, 2, "activation spoken more than once");
  await page.getByText("At your service. Try to keep up.").waitFor();
  assert.strictEqual(await page.getByText("hello from one").count(), 0);
  const theme = await page.evaluate(() => { const c = getComputedStyle(document.querySelector(".app")); return [c.getPropertyValue("--accent").trim(), c.getPropertyValue("--gold").trim()]; });
  assert.deepStrictEqual(theme, ["#e11d2e", "#d4a72c"], "2.0 must be crimson and gold");
  await page.getByRole("button", { name: "Decrees" }).waitFor();
  await shot("chitti-2"); step("activation, red emperor theme, separate history");

  await send("hello from two");
  await page.getByText("[test double 2.0] Reply. I know you like Python.").waitFor();
  await idle(); await page.waitForTimeout(700); await shot("chitti-2-chat"); step("2.0 personality and shared memory");

  await send("slow");
  await page.getByText("word5").waitFor();
  await page.getByRole("button", { name: "Stop", exact: true }).click();
  await idle();
  await page.getByText("Stopped early.").waitFor(); step("stop keeps the partial reply");

  await send("slow");
  await page.getByText("word3").last().waitFor();
  await page.getByRole("button", { name: "Classic", exact: true }).click();
  await page.locator(".overlay.down").waitFor();
  await page.getByRole("button", { name: "Skip" }).click();
  await page.locator(".overlay").waitFor({ state: "detached" });
  await page.getByText("hello from one").first().waitFor();
  await page.getByRole("button", { name: "Emperor", exact: true }).click();
  await page.getByRole("button", { name: "Skip" }).click();
  await page.locator(".overlay").waitFor({ state: "detached" });
  await page.locator("article.live").waitFor(); step("switching does not cancel a running reply");
  await page.getByRole("button", { name: "Stop", exact: true }).click(); await idle();

  await page.getByRole("button", { name: "Classic", exact: true }).click();
  await page.getByText("Oh! You're back. Ready to continue?").waitFor();
  await page.locator(".overlay").waitFor({ state: "detached", timeout: 10000 }); step("reverse transformation");

  await page.getByRole("button", { name: "Files", exact: true }).click();
  await page.getByLabel("Upload a file").setInputFiles({ name: "notes.txt", mimeType: "text/plain", buffer: Buffer.from("The launch is on Friday.") });
  await page.locator(".panel li", { hasText: "notes.txt" }).getByText(/ready/).waitFor();
  await page.getByRole("button", { name: "Close" }).click();
  await send("summarize the file");
  await page.getByText("From your files: notes.txt").waitFor(); await idle(); step("file upload and reference");

  await send("note:buy milk");
  await idle();
  await page.getByRole("button", { name: "Tasks", exact: true }).click();
  await page.getByText("create_note").first().waitFor();
  await page.locator(".panel p", { hasText: "buy milk" }).waitFor(); step("tool execution recorded");
  await page.getByRole("button", { name: "Close" }).click();

  const manifest = await page.evaluate(async () => (await fetch("/manifest.webmanifest")).json());
  assert.strictEqual(manifest.display, "standalone");
  for (const icon of manifest.icons) assert.strictEqual(await page.evaluate(async (u) => (await fetch(u)).status, icon.src), 200, icon.src);
  assert(manifest.icons.some((i) => i.purpose === "maskable") && manifest.icons.some((i) => i.sizes === "512x512"));
  assert(await page.evaluate(async () => !!(await navigator.serviceWorker.ready).active), "service worker active");
  step("installable: manifest, icons and service worker");

  await page.getByRole("button", { name: "Start voice input" }).click();
  await page.getByRole("button", { name: "Stop recording" }).waitFor();
  await page.waitForFunction(() => document.querySelector("textarea").value === "hello voice");
  await page.getByRole("button", { name: "Start voice input" }).waitFor(); // recognition has fully ended
  await page.getByLabel("Message").fill(""); step("dictation fills the message box");

  await page.evaluate(() => { window.spoken.length = 0; });
  await page.getByRole("button", { name: "Start voice conversation" }).click();
  await page.locator(".voicemode").waitFor();
  await page.waitForFunction(() => window.spoken.some((t) => t.includes("Reply")), null, { timeout: 20000 });
  await page.waitForFunction(() => [...document.querySelectorAll(".bubble")].filter((b) => b.textContent === "hello voice").length >= 2, null, { timeout: 30000 });
  await page.getByRole("button", { name: "End voice conversation" }).click();
  await page.locator(".voicemode").waitFor({ state: "detached" });
  await page.waitForTimeout(1500);
  const bubbles = await page.locator(".bubble", { hasText: "hello voice" }).count();
  await page.waitForTimeout(1500);
  assert.strictEqual(await page.locator(".bubble", { hasText: "hello voice" }).count(), bubbles, "voice mode must stop after End");
  step("hands-free voice conversation: heard, answered aloud, listened again, ended cleanly");

  const big = await page.evaluate(async () => {
    const form = new FormData();
    form.append("file", new Blob(["a ".repeat(6_000_000)]), "big.txt");
    const r = await fetch("/api/documents", { method: "POST", headers: { "X-Chitti": "1" }, body: form });
    return r.status;
  });
  assert.strictEqual(big, 200);
  await page.waitForFunction(async () => (await (await fetch("/api/documents")).json()).some((d) => d.status === "failed" && /too large to index/.test(d.error)), null, { timeout: 30000 });
  step("12 MB upload passes the proxy; background indexing reports the limit honestly");

  await page.getByRole("button", { name: "Calendar", exact: true }).click();
  await page.getByLabel("Event title").fill("Viva exam");
  await page.locator('input[type="datetime-local"]').first().fill("2031-03-01T10:00");
  await page.getByRole("button", { name: "Add event" }).click();
  await page.locator(".panel li", { hasText: "Viva exam" }).waitFor();
  const ics = await page.evaluate(async () => (await fetch("/api/calendar.ics")).text());
  assert(ics.includes("SUMMARY:Viva exam") && ics.includes("DTSTART:20310301"), "ics export");
  await page.getByRole("button", { name: "Close" }).click(); step("calendar event added and exported");

  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await page.getByText("Google Calendar: not configured").waitFor();
  await page.getByRole("button", { name: "Enable on this device" }).click();
  await page.getByText(/Push is not configured|not support/).waitFor();
  await page.getByRole("button", { name: "Close" }).click(); step("connect panel reports unconfigured services honestly");

  await page.getByRole("button", { name: "Settings", exact: true }).click();
  const one = page.locator("fieldset", { hasText: "Classic" });
  await one.getByLabel("Model").first().focus();
  await page.locator("#models-1\\.0 option").first().waitFor({ state: "attached" });
  await page.getByLabel("Reduce motion").check();
  await page.getByText("Saved.").waitFor();
  await page.reload();
  await page.getByRole("button", { name: "Settings", exact: true }).click();
  assert(await page.getByLabel("Reduce motion").isChecked());
  await shot("settings");
  await page.getByRole("button", { name: "Close" }).click(); step("settings persist; model list comes from the provider");

  await page.getByRole("button", { name: "Close" }).click().catch(() => {});

  await page.setViewportSize({ width: 390, height: 780 });
  await page.waitForTimeout(400); await shot("mobile");
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= 391), "horizontal scroll on phone");
  step("phone layout");

  await page.setViewportSize({ width: 1200, height: 800 });
  await page.context().setOffline(true);
  await page.goto("http://127.0.0.1:3000/").catch(() => {});
  await page.getByText("Chitti can't reach the server").waitFor({ timeout: 10000 });
  await page.context().setOffline(false);
  step("offline page shown when the server is unreachable");

  assert.deepStrictEqual(errors.filter((e) => !/Failed to fetch|NetworkError|Load failed/.test(e)), []);
  await browser.close();
})().catch(async (e) => {
  console.error(e);
  if (globalThis.failPage) {
    await globalThis.failPage.screenshot({ path: `${process.env.SHOTS || "/tmp"}/failure.png` }).catch(() => {});
    console.error("PAGE TEXT:", (await globalThis.failPage.locator("body").innerText().catch(() => "")).slice(0, 600));
  }
  process.exit(1);
});
