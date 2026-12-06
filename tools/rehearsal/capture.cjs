'use strict';
const { chromium } = require('playwright');
const fs = require('node:fs');
const path = require('node:path');
(async () => {
  const [phase, destination, argoUrl, workloadUrl] = process.argv.slice(2);
  if (!['v1', 'self-healed', 'v2', 'reverted'].includes(phase)) throw Error('Invalid capture phase');
  const urls = [new URL(argoUrl), new URL(workloadUrl)];
  if (urls.some(u => !['127.0.0.1', 'localhost'].includes(u.hostname))) throw Error('Only loopback capture permitted');
  const browser = await chromium.launch({headless: true});
  try {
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
  } finally { await browser.close(); }
})().catch((error) => {
  const kind = /ERR_CERT/.test(error.message) ? 'certificate-trust' : error.name;
  console.error('Browser evidence assertion failed: '+kind+'; no private page content printed.'); process.exitCode = 1;
});
