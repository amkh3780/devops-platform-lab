'use strict';
const { chromium } = require('playwright');
const fs = require('node:fs');
const path = require('node:path');

function starttime(pid) {
  const stat = fs.readFileSync(`/proc/${pid}/stat`, 'utf8');
  const fields = stat.slice(stat.lastIndexOf(')') + 2).trim().split(/\s+/);
  if (!/^\d+$/.test(fields[19])) throw Error('Invalid browser process identity');
  return fields[19];
}

async function bounded(operation, milliseconds) {
  let timer;
  try {
    return await Promise.race([
      operation(),
      new Promise((_, reject) => { timer = setTimeout(() => reject(Error('Browser cleanup deadline')), milliseconds); }),
    ]);
  } finally { clearTimeout(timer); }
}

(async () => {
  const [phase, destination, argoUrl, workloadUrl, identityPath, owner] = process.argv.slice(2);
  if (!['v1', 'self-healed', 'v2', 'reverted'].includes(phase)) throw Error('Invalid capture phase');
  if (!identityPath || !path.isAbsolute(identityPath) || !/^[a-z0-9][a-z0-9-]{0,79}$/.test(owner || '')) throw Error('Invalid private browser identity arguments');
  const urls = [new URL(argoUrl), new URL(workloadUrl)];
  if (urls.some(u => !['127.0.0.1', 'localhost'].includes(u.hostname) || u.username || u.password)
      || urls[0].protocol !== 'https:' || urls[1].protocol !== 'http:') throw Error('Only TLS UI and loopback workload capture permitted');
  let server, browser, identity, cleanupPromise, launchPromise;
  function originalBrowserAlive() {
    if (!identity) return false;
    try { return starttime(identity.pid) === identity.starttime; }
    catch (error) { if (error.code === 'ENOENT') return false; throw error; }
  }
  function closeBrowser() {
    if (cleanupPromise) return cleanupPromise;
    cleanupPromise = (async () => {
      if (launchPromise && !server) {
        try { await launchPromise; } catch (_) { /* launchServer cleans a failed launch */ }
      }
      if (browser) {
        try { await bounded(() => browser.close(), 1000); } catch (_) { /* close the actual server below */ }
      }
      if (server) {
        try { await bounded(() => server.close(), 3000); }
        catch (_) { try { await bounded(() => server.kill(), 3000); } catch (_) { /* independent owner cleanup must verify */ } }
      }
      const deadline = Date.now() + 1500;
      while (originalBrowserAlive() && Date.now() < deadline) await new Promise(resolve => setTimeout(resolve, 50));
      if (originalBrowserAlive() && server) {
        try { await bounded(() => server.kill(), 1000); } catch (_) { /* keep private identity for the harness */ }
      }
      // Never unlink identityPath, even on success: the harness separately proves
      // the browser process GROUP is absent before removing its private folder.
      return !originalBrowserAlive();
    })();
    return cleanupPromise;
  }
  const terminate = () => { closeBrowser().then(() => process.exit(143), () => process.exit(1)); };
  const interrupt = () => { closeBrowser().then(() => process.exit(130), () => process.exit(1)); };
  process.once('SIGTERM', terminate);
  process.once('SIGINT', interrupt);
  try {
    // Playwright creates a detached browser group. Record its REAL leader, never
    // assume that the capture Node process and Chromium share a process group.
    launchPromise = chromium.launchServer({headless: true, host: '127.0.0.1',
      handleSIGTERM: false, handleSIGINT: false, handleSIGHUP: false,
      args: [`--class=portfolio-${owner}`], timeout: 30000}).then(value => { server = value; return value; });
    await launchPromise;
    const child = server.process();
    if (!Number.isSafeInteger(child.pid) || child.pid <= 1) throw Error('Missing browser process identity');
    identity = {pid: child.pid, starttime: starttime(child.pid), owner};
    fs.writeFileSync(identityPath, JSON.stringify(identity) + '\n', {flag: 'wx', mode: 0o600});
    // The private websocket endpoint remains in memory; never log or persist it.
    browser = await chromium.connect(server.wsEndpoint());
    const context = await browser.newContext({viewport: {width: 1440, height: 1000}, deviceScaleFactor: 1});
    const page = await context.newPage();
    await page.goto(argoUrl + '/applications/argocd/version-demo?view=tree', {waitUntil:'domcontentloaded', timeout:60000});
    await page.getByText('version-demo', {exact:true}).first().waitFor();
    await page.getByText('Healthy', {exact:true}).first().waitFor();
    await page.getByText('Synced', {exact:true}).first().waitFor();
    await page.screenshot({path: path.join(destination, phase+'-argo.png'), fullPage:true});
    await page.goto(workloadUrl, {waitUntil:'domcontentloaded'});
    await page.getByText(phase === 'v2' ? 'v2' : 'v1', {exact:true}).waitFor();
    await page.screenshot({path: path.join(destination, phase+'-workload.png'), fullPage:true});
    // Browser context intentionally has neither login credentials nor stored admin sessions.
    await context.close();
  } finally {
    try { if (!await closeBrowser()) throw Error('Owned browser exit was not verified'); }
    finally { process.removeListener('SIGTERM', terminate); process.removeListener('SIGINT', interrupt); }
  }
})().catch((error) => {
  const kind = /ERR_CERT/.test(error.message) ? 'certificate-trust' : error.name;
  console.error('Browser evidence assertion failed: '+kind+'; no private page content printed.'); process.exitCode = 1;
});
