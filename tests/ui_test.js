const { chromium } = require('playwright-core');
const path = require('path');
const fs = require('fs');

const BASE = 'http://127.0.0.1:8799';
const OUT = path.join(__dirname, '..', 'docs', 'screenshots');
fs.mkdirSync(OUT, { recursive: true });

(async () => {
  const browser = await chromium.launch({ channel: 'msedge', headless: true });
  const page = await browser.newPage({ viewport: { width: 1280, height: 860 }, deviceScaleFactor: 1 });
  const errors = [];
  page.on('console', (m) => { if (m.type() === 'error') errors.push('console: ' + m.text()); });
  page.on('pageerror', (e) => errors.push('pageerror: ' + e.message));

  await page.goto(BASE + '/', { waitUntil: 'domcontentloaded' });
  await page.waitForSelector('#view-junk .cat-card', { timeout: 30000 });
  await page.waitForTimeout(600);
  await page.screenshot({ path: path.join(OUT, '01-junk.png') });
  console.log('junk ok, title:', await page.title());

  // 打开确认弹窗但不确认
  await page.click('#btn-junk-clean');
  await page.waitForSelector('.modal', { timeout: 5000 });
  await page.waitForTimeout(300);
  await page.screenshot({ path: path.join(OUT, '02-junk-confirm.png') });
  await page.click('#m-cancel');
  console.log('confirm modal ok');

  // 大文件
  await page.click('a[data-view="big"]');
  await page.waitForSelector('#big-drives');
  await page.click('#big-drives button[data-drive="F"]');
  await page.click('#big-scan-btn');
  await page.waitForSelector('#view-big .list-row', { timeout: 30000 });
  await page.waitForTimeout(400);
  await page.screenshot({ path: path.join(OUT, '03-big.png') });
  console.log('big ok, rows:', await page.locator('#view-big .list-row').count());

  // 重复文件（F 盘）
  await page.click('a[data-view="dup"]');
  await page.waitForSelector('#dup-drives');
  await page.click('#dup-drives button[data-drive="C"]');
  await page.click('#dup-drives button[data-drive="F"]');
  await page.click('#dup-scan-btn');
  await page.waitForSelector('#view-dup .summary-row', { timeout: 120000 });
  await page.waitForTimeout(400);
  await page.screenshot({ path: path.join(OUT, '04-dup.png') });
  console.log('dup ok, groups:', await page.locator('#view-dup .dup-group').count());

  // 磁盘分析 F 盘
  await page.click('a[data-view="disk"]');
  await page.waitForSelector('#disk-path');
  await page.fill('#disk-path', 'F:\\e文件');
  await page.click('#disk-go');
  await page.waitForSelector('#view-disk .tm-cell', { timeout: 30000 });
  await page.waitForTimeout(500);
  await page.screenshot({ path: path.join(OUT, '05-disk.png') });
  console.log('disk ok, cells:', await page.locator('#view-disk .tm-cell').count());

  // 启动项
  await page.click('a[data-view="startup"]');
  await page.waitForSelector('#view-startup .su-row', { timeout: 10000 });
  await page.waitForTimeout(300);
  await page.screenshot({ path: path.join(OUT, '06-startup.png') });
  console.log('startup ok, rows:', await page.locator('#view-startup .su-row').count());

  // 应用卸载
  await page.click('a[data-view="apps"]');
  await page.waitForSelector('#view-apps .app-row', { timeout: 15000 });
  await page.waitForTimeout(300);
  await page.screenshot({ path: path.join(OUT, '07-apps.png') });
  console.log('apps ok, rows:', await page.locator('#view-apps .app-row').count());

  // 内存释放
  await page.click('a[data-view="memory"]');
  await page.waitForSelector('#view-memory #mem-clean-btn');
  await page.waitForTimeout(400);
  await page.screenshot({ path: path.join(OUT, '08-memory.png') });
  console.log('memory ok');

  // 关于与规则
  await page.click('a[data-view="about"]');
  await page.waitForSelector('#view-about .rule-item', { timeout: 10000 });
  await page.waitForTimeout(400);
  await page.screenshot({ path: path.join(OUT, '09-about.png') });
  console.log('about ok');

  // 历史
  await page.click('a[data-view="history"]');
  await page.waitForTimeout(800);
  await page.screenshot({ path: path.join(OUT, '10-history.png') });

  console.log('ERRORS:', errors.length ? errors : 'none');
  await browser.close();
})().catch((e) => { console.error('TEST FAILED:', e); process.exit(1); });
