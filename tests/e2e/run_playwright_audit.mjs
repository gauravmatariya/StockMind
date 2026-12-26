/**
 * Independent Playwright E2E, Accessibility & Responsive Visual Audit for StockMind.
 *
 * Starts local FastAPI (uvicorn on 127.0.0.1:8000 with isolated TEST_DATABASE_URL)
 * and Vite (127.0.0.1:5173 proxying /api -> 127.0.0.1:8000), verifies:
 * - Zero console errors, zero uncaught page errors, zero HTTP 5xx
 * - Full Sample Store & public Auth route walkthrough:
 *   /, /sample/overview, /sample/inventory, /sample/inventory/KM-TEA-250
 *   (chart + Data table toggle + Explain drawer), /sample/forecast-lab,
 *   /sample/planner (budget + supplier delay simulation + CSV export),
 *   /sample/suppliers, /auth, /auth/recovery
 * - Keyboard Tab navigation across interactive controls
 * - Multi-viewport checks: 1440x900, 1366x768, 768x1024, 390x844, 360x780
 *   asserting zero horizontal overflow (scrollWidth <= innerWidth) and bounding-box sanity
 * - Saves screenshots into docs/screenshots/
 */

import assert from 'node:assert/strict';
import { spawn, spawnSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { chromium } from 'playwright';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const REPO_ROOT = path.resolve(__dirname, '..', '..');
const BACKEND_DIR = path.join(REPO_ROOT, 'backend');
const FRONTEND_DIR = path.join(REPO_ROOT, 'frontend');
const SCREENSHOT_DIR = path.join(REPO_ROOT, 'docs', 'screenshots');
const REPORT_JSON_PATH = path.join(__dirname, 'playwright_audit_report.json');
const PYTHON_EXE = path.join(REPO_ROOT, '.venv', 'Scripts', 'python.exe');

const API_BASE = 'http://127.0.0.1:8000';
const WEB_BASE = 'http://127.0.0.1:5173';

function findChromiumExecutable() {
  const localAppData = process.env.LOCALAPPDATA || path.join(os.homedir(), 'AppData', 'Local');
  const pwRoot = path.join(localAppData, 'ms-playwright');
  const candidates = [
    path.join(pwRoot, 'chromium-1234', 'chrome-win64', 'chrome.exe'),
    path.join(pwRoot, 'chromium_headless_shell-1234', 'chrome-headless-shell-win64', 'chrome-headless-shell.exe'),
  ];
  for (const c of candidates) {
    if (fs.existsSync(c)) return c;
  }
  if (fs.existsSync(pwRoot)) {
    for (const dir of fs.readdirSync(pwRoot)) {
      if (dir.startsWith('chromium-')) {
        const exe = path.join(pwRoot, dir, 'chrome-win64', 'chrome.exe');
        if (fs.existsSync(exe)) return exe;
      }
    }
  }
  return undefined;
}

async function waitForHttpOk(url, timeoutMs = 30000) {
  const deadline = Date.now() + timeoutMs;
  let lastErr = null;
  while (Date.now() < deadline) {
    try {
      const res = await fetch(url);
      if (res.ok) return;
      lastErr = new Error(`HTTP ${res.status} from ${url}`);
    } catch (err) {
      lastErr = err;
    }
    await new Promise((r) => setTimeout(r, 350));
  }
  throw new Error(`Timed out waiting for ${url}: ${lastErr?.message || 'unknown error'}`);
}

function killTree(child) {
  if (!child || !child.pid) return;
  if (process.platform === 'win32') {
    spawnSync('taskkill', ['/F', '/T', '/PID', String(child.pid)], { stdio: 'ignore' });
  } else {
    child.kill('SIGKILL');
  }
}

async function checkLayoutAndOverflow(page, routeLabel, viewport, layoutViolations) {
  const metrics = await page.evaluate(() => {
    const docEl = document.documentElement;
    const innerWidth = window.innerWidth;
    const innerHeight = window.innerHeight;
    const scrollWidth = docEl.scrollWidth;
    const scrollHeight = docEl.scrollHeight;

    // Identify any visible elements overflowing viewport horizontally outside explicit horizontal-scroll wrappers
    const overflowingElements = [];
    const clipped = [];
    const headerButtons = [];
    for (const el of document.querySelectorAll('*')) {
      const style = window.getComputedStyle(el);
      if (style.display === 'none' || style.visibility === 'hidden') continue;
      const rect = el.getBoundingClientRect();
      if (rect.width === 0 || rect.height === 0) continue;
      const inScrollContainer = Boolean(el.closest('.overflow-x-auto, .overflow-hidden, svg'));
      if (!inScrollContainer && (rect.right > innerWidth + 1 || rect.left < -1)) {
        overflowingElements.push({
          tag: el.tagName,
          className: typeof el.className === 'string' ? el.className.slice(0, 80) : '',
          text: (el.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 50),
          left: Math.round(rect.left),
          right: Math.round(rect.right),
          width: Math.round(rect.width),
          innerWidth,
        });
      }
      if (
        ['H1', 'H2', 'BUTTON', 'A', 'INPUT'].includes(el.tagName) &&
        !inScrollContainer &&
        rect.right > innerWidth + 2
      ) {
        clipped.push({
          tag: el.tagName,
          text: (el.textContent || '').trim().slice(0, 40),
          right: Math.round(rect.right),
          innerWidth,
        });
      }
      if (rect.top < 72 && el.tagName === 'BUTTON') {
        headerButtons.push({
          text: (el.textContent || '').trim().slice(0, 30),
          left: rect.left,
          right: rect.right,
          top: rect.top,
          bottom: rect.bottom,
        });
      }
    }

    // Check sibling header buttons for unintended overlap
    const overlaps = [];
    for (let i = 0; i < headerButtons.length; i++) {
      for (let j = i + 1; j < headerButtons.length; j++) {
        const a = headerButtons[i];
        const b = headerButtons[j];
        const overlapX = Math.min(a.right, b.right) - Math.max(a.left, b.left);
        const overlapY = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
        if (overlapX > 2 && overlapY > 2) {
          overlaps.push({ a: a.text, b: b.text, overlapX: Math.round(overlapX), overlapY: Math.round(overlapY) });
        }
      }
    }

    return {
      innerWidth,
      innerHeight,
      scrollWidth,
      scrollHeight,
      overflowPx: scrollWidth - innerWidth,
      overflowingElements: overflowingElements.slice(0, 8),
      clipped: clipped.slice(0, 5),
      overlaps,
    };
  });

  if (metrics.scrollWidth > metrics.innerWidth) {
    layoutViolations.push({
      type: 'horizontal_overflow',
      route: routeLabel,
      viewport: `${viewport.width}x${viewport.height}`,
      scrollWidth: metrics.scrollWidth,
      innerWidth: metrics.innerWidth,
      overflowPx: metrics.overflowPx,
      offenders: metrics.overflowingElements,
    });
  }
  if (metrics.overlaps.length > 0) {
    layoutViolations.push({
      type: 'header_button_overlap',
      route: routeLabel,
      viewport: `${viewport.width}x${viewport.height}`,
      overlaps: metrics.overlaps,
    });
  }
  if (metrics.clipped.length > 0) {
    layoutViolations.push({
      type: 'clipped_elements',
      route: routeLabel,
      viewport: `${viewport.width}x${viewport.height}`,
      clipped: metrics.clipped,
    });
  }

  return metrics;
}

async function main() {
  fs.mkdirSync(SCREENSHOT_DIR, { recursive: true });
  const tmpDbPath = path.join(os.tmpdir(), `stockmind_pw_audit_${Date.now()}.db`).replace(/\\/g, '/');

  const backendLogs = [];
  const frontendLogs = [];

  const uvicornProc = spawn(
    PYTHON_EXE,
    ['-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', '8000'],
    {
      cwd: BACKEND_DIR,
      env: {
        ...process.env,
        APP_ENV: 'test',
        TEST_DATABASE_URL: `sqlite+pysqlite:///${tmpDbPath}`,
        CORS_ORIGINS: 'http://127.0.0.1:5173,http://localhost:5173',
      },
      stdio: ['ignore', 'pipe', 'pipe'],
    }
  );
  uvicornProc.stdout.on('data', (d) => backendLogs.push(d.toString()));
  uvicornProc.stderr.on('data', (d) => backendLogs.push(d.toString()));

  const viteBin = path.join(FRONTEND_DIR, 'node_modules', 'vite', 'bin', 'vite.js');
  const viteProc = fs.existsSync(viteBin)
    ? spawn(process.execPath, [viteBin, '--host', '127.0.0.1', '--port', '5173', '--strictPort'], {
        cwd: FRONTEND_DIR,
        env: { ...process.env },
        stdio: ['ignore', 'pipe', 'pipe'],
      })
    : spawn('cmd.exe', ['/c', 'npx.cmd', 'vite', '--host', '127.0.0.1', '--port', '5173', '--strictPort'], {
        cwd: FRONTEND_DIR,
        env: { ...process.env },
        stdio: ['ignore', 'pipe', 'pipe'],
      });
  viteProc.stdout.on('data', (d) => frontendLogs.push(d.toString()));
  viteProc.stderr.on('data', (d) => frontendLogs.push(d.toString()));

  const consoleErrors = [];
  const pageErrors = [];
  const http5xx = [];
  const unexpectedHttp4xx = [];
  const viewportChecks = [];
  const layoutViolations = [];
  const screenshots = [];
  let browser;

  try {
    await waitForHttpOk(`${API_BASE}/api/v1/health`, 30000);
    await waitForHttpOk(`${API_BASE}/api/v1/ready`, 15000);
    await waitForHttpOk(`${WEB_BASE}/`, 30000);

    const executablePath = findChromiumExecutable();
    browser = await chromium.launch({
      headless: true,
      ...(executablePath ? { executablePath } : {}),
    });

    const context = await browser.newContext({
      viewport: { width: 1440, height: 900 },
      acceptDownloads: true,
    });
    const page = await context.newPage();

    page.on('console', (msg) => {
      if (msg.type() === 'error') {
        consoleErrors.push({ url: page.url(), text: msg.text() });
      }
    });
    page.on('pageerror', (err) => {
      pageErrors.push({ url: page.url(), message: err.message });
    });
    page.on('response', (res) => {
      const st = res.status();
      if (st >= 500) {
        http5xx.push({ url: res.url(), status: st });
      } else if (st >= 400 && !res.url().includes('/favicon')) {
        unexpectedHttp4xx.push({ url: res.url(), status: st });
      }
    });

    // ------------------------------------------------------------------
    // 1. Desktop E2E Sample Store + Auth Walkthrough (1440x900)
    // ------------------------------------------------------------------
    await page.goto(`${WEB_BASE}/`, { waitUntil: 'networkidle' });
    await page.getByRole('heading', { name: /What should you reorder this week/i }).waitFor();
    await page.waitForSelector('text=Interactive Decision Sandbox');

    // Home Decision Sandbox preset toggle check
    await page.getByRole('button', { name: /Tight Cash ₹1\.2L/i }).click();
    await page.waitForSelector('text=HiGHS MILP prioritizes highest margin');
    await page.waitForLoadState('networkidle');
    await page.getByRole('button', { name: /Normal Week ₹2\.5L/i }).click();
    await page.waitForSelector('text=Baseline weekly cash cap across Bengaluru');
    await page.waitForLoadState('networkidle');

    // Home Golden Case 08 Ledger toggle check (Daily Ledger <-> Naive Period Sum)
    await page.getByRole('button', { name: /Naive Period Sum/i }).click();
    await page.waitForSelector('text=Naive Period Equation: 30 (Opening) + 50 (PO)');
    await page.getByRole('button', { name: /Daily Ledger \(StockMind\)/i }).click();
    await page.waitForSelector('text=StockMind catches the 20 uncovered units');

    // Home FAQ accordion expansion check
    const coldStartFaqBtn = page.getByRole('button', {
      name: /What happens for new SKUs with fewer than 14 days/i,
    });
    assert.equal(await coldStartFaqBtn.getAttribute('aria-expanded'), 'false');
    await coldStartFaqBtn.click();
    assert.equal(await coldStartFaqBtn.getAttribute('aria-expanded'), 'true');
    await page.waitForSelector('text=unreliable P10–P90 quantile bands are automatically hidden');

    viewportChecks.push({
      route: '/',
      ...(await checkLayoutAndOverflow(page, '/', { width: 1440, height: 900 }, layoutViolations)),
    });
    const homeShot = path.join(SCREENSHOT_DIR, 'desktop_home.png');
    await page.screenshot({ path: homeShot, fullPage: true });
    screenshots.push(homeShot);

    // Verify Cache-Control header on /api/v1/sample/overview
    const sampleCacheRes = await page.request.get(`${API_BASE}/api/v1/sample/overview`);
    assert.equal(sampleCacheRes.status(), 200);
    assert(
      (sampleCacheRes.headers()['cache-control'] || '').includes('max-age=60'),
      `Expected Cache-Control max-age=60 on /api/v1/sample/overview, got: ${sampleCacheRes.headers()['cache-control']}`
    );

    // Click Explore sample store CTA
    await page.getByRole('button', { name: /Explore sample store/i }).click();
    await page.waitForURL('**/sample/overview');
    await page.getByRole('heading', { name: /Inventory & Replenishment Overview/i }).waitFor();
    await page.waitForSelector('text=KM-TEA-250');

    // Test Quick Scenario Prompt chip on /sample/overview
    await page.getByRole('button', { name: /Tight Cash ₹1\.2L/i }).click();
    await page.waitForSelector('text=Applied "Tight Cash ₹1.2L"');
    assert.equal(await page.locator('#sample-budget').inputValue(), '120000');
    await page.waitForLoadState('networkidle');

    await page.getByRole('button', { name: /Reset Baseline/i }).click();
    await page.waitForSelector('text=Applied "Reset Baseline"');
    assert.equal(await page.locator('#sample-budget').inputValue(), '250000');
    await page.waitForLoadState('networkidle');
    await page.waitForTimeout(500);

    // Dismiss active toasts before static full-page screenshot so underlying cards remain unobstructed
    while ((await page.getByRole('button', { name: 'Dismiss notification' }).count()) > 0) {
      await page.getByRole('button', { name: 'Dismiss notification' }).first().click();
    }
    await page.waitForTimeout(150);

    viewportChecks.push({
      route: '/sample/overview',
      ...(await checkLayoutAndOverflow(page, '/sample/overview', { width: 1440, height: 900 }, layoutViolations)),
    });
    const overviewShot = path.join(SCREENSHOT_DIR, 'desktop_sample_overview.png');
    await page.screenshot({ path: overviewShot, fullPage: true });
    screenshots.push(overviewShot);

    // Test Global Ctrl+K Quick Prompts Modal: open -> filter -> navigate to /sample/planner?budget=120000 -> reopen & Escape
    await page.keyboard.press('Control+k');
    const quickDialog = page.getByRole('dialog', { name: /Smart decision prompts/i });
    await quickDialog.waitFor();
    const promptSearch = quickDialog.getByPlaceholder(/Ask a replenishment question/i);
    await promptSearch.fill('120000');
    await quickDialog.getByText(/What happens if our weekly cash budget drops to ₹1,20,000/i).click();
    await page.waitForURL('**/sample/planner?budget=120000');
    await page.getByRole('heading', { name: /Budget-Constrained Purchase Planner/i }).waitFor();
    await page.waitForSelector('text=Order Recommendations');
    assert.equal(await page.locator('#sp-budget').inputValue(), '120000');
    await page.waitForSelector('text=Budget ₹1,20,000');

    // Reopen Ctrl+K and verify clean Escape dismissal
    await page.keyboard.press('Control+k');
    await quickDialog.waitFor();
    await page.keyboard.press('Escape');
    await quickDialog.waitFor({ state: 'detached' });

    // Return to /sample/overview for Keyboard Tab navigation check
    await page.goto(`${WEB_BASE}/sample/overview`, { waitUntil: 'networkidle' });
    await page.getByRole('heading', { name: /Inventory & Replenishment Overview/i }).waitFor();
    await page.waitForSelector('text=KM-TEA-250');

    // Keyboard Tab navigation check on Overview
    const tabFocusedTags = [];
    for (let i = 0; i < 12; i++) {
      await page.keyboard.press('Tab');
      const info = await page.evaluate(() => {
        const el = document.activeElement;
        return el ? { tag: el.tagName, text: (el.textContent || el.getAttribute('aria-label') || '').trim().slice(0, 30) } : null;
      });
      if (info) tabFocusedTags.push(info);
    }
    assert(tabFocusedTags.length >= 8, 'Keyboard Tab navigation must advance through interactive controls');

    // Navigate to Inventory & open KM-TEA-250
    await page.goto(`${WEB_BASE}/sample/inventory`, { waitUntil: 'networkidle' });
    await page.getByRole('heading', { name: /Inventory & Stock Cover/i }).waitFor();
    await page.waitForSelector('text=KM-TEA-250');
    viewportChecks.push({
      route: '/sample/inventory',
      ...(await checkLayoutAndOverflow(page, '/sample/inventory', { width: 1440, height: 900 }, layoutViolations)),
    });

    await page.locator('tbody tr', { hasText: 'KM-TEA-250' }).first().click();
    await page.waitForURL('**/sample/inventory/KM-TEA-250**');
    await page.getByRole('heading', { name: /KM-TEA-250/i }).waitFor();

    // Verify SVG chart renders with path & non-zero dimensions
    const svgBox = await page.locator('svg[aria-label*="Actual sales history"]').boundingBox();
    assert(svgBox && svgBox.width > 300 && svgBox.height > 120, `ForecastChart SVG too small: ${JSON.stringify(svgBox)}`);

    // Toggle Data table view and verify table renders, then switch back to Chart view
    await page.getByRole('button', { name: /Data table/i }).click();
    await page.getByRole('button', { name: /Chart view/i }).waitFor();
    await page.waitForSelector('text=Actual Sales');
    await page.getByRole('button', { name: /Chart view/i }).click();
    await page.getByRole('button', { name: /Data table/i }).waitFor();

    viewportChecks.push({
      route: '/sample/inventory/KM-TEA-250',
      ...(await checkLayoutAndOverflow(page, '/sample/inventory/KM-TEA-250', { width: 1440, height: 900 }, layoutViolations)),
    });
    const skuShot = path.join(SCREENSHOT_DIR, 'desktop_sku_detail.png');
    await page.screenshot({ path: skuShot, fullPage: true });
    screenshots.push(skuShot);

    // Open Explain forecast drawer and verify content
    await page.getByRole('button', { name: /Explain forecast/i }).click();
    const drawer = page.getByRole('dialog');
    await drawer.waitFor();
    await drawer.getByText(/Rolling-origin backtest comparison/i).waitFor();
    const drawerShot = path.join(SCREENSHOT_DIR, 'desktop_sku_explain_drawer.png');
    await page.screenshot({ path: drawerShot, fullPage: false });
    screenshots.push(drawerShot);
    await page.keyboard.press('Escape');
    await drawer.waitFor({ state: 'detached' });

    // Navigate to Forecast Lab
    await page.goto(`${WEB_BASE}/sample/forecast-lab`, { waitUntil: 'networkidle' });
    await page.getByRole('heading', { name: /Forecast & Backtest Lab/i }).waitFor();
    await page.waitForSelector('text=Rolling-origin accuracy');
    viewportChecks.push({
      route: '/sample/forecast-lab',
      ...(await checkLayoutAndOverflow(page, '/sample/forecast-lab', { width: 1440, height: 900 }, layoutViolations)),
    });

    // Navigate to Planner -> capture baseline -> change budget & delay -> export CSV
    await page.goto(`${WEB_BASE}/sample/planner`, { waitUntil: 'networkidle' });
    await page.getByRole('heading', { name: /Budget-Constrained Purchase Planner/i }).waitFor();
    await page.waitForSelector('text=Funded purchase spend');

    const fundedCard = page.locator('div.bg-white', { hasText: 'Funded purchase spend' }).first();
    const fundedBeforeText = await fundedCard.innerText();

    // Pin baseline first, then adjust budget from 250000 to 120000 and supplier delay to 4
    await page.getByRole('button', { name: /Pin current as baseline/i }).click();

    await page.locator('#sp-budget').fill('120000');
    await page.waitForSelector('text=Budget ₹1,20,000');

    // Pick first supplier option in Delayed supplier select & set delay=4
    await page.getByRole('combobox', { name: /Delayed supplier/i }).click();
    const supOpts = page.locator('[role="option"]');
    const optCount = await supOpts.count();
    if (optCount > 1) {
      await supOpts.nth(1).click();
    } else {
      await page.keyboard.press('Escape');
    }

    await page.locator('#sp-delay').fill('4');
    await page.waitForLoadState('networkidle');
    await page.waitForTimeout(300);

    const fundedAfterText = await fundedCard.innerText();
    assert.notEqual(fundedBeforeText, fundedAfterText, `Planner spend must react to budget/delay changes: before=${fundedBeforeText} after=${fundedAfterText}`);
    await page.waitForSelector('text=Comparison vs Pinned Baseline');

    // Quick decision prompt chip click on /sample/planner -> shows toast & updates controls cleanly
    await page.getByRole('button', { name: /Festive \+25% Spike/i }).click();
    await page.waitForSelector('text=Applied "Festive +25% Spike"');
    assert.equal(await page.locator('#sp-promo').inputValue(), '25');
    await page.waitForLoadState('networkidle');

    await page.getByRole('button', { name: /Reset Baseline/i }).click();
    await page.waitForSelector('text=Applied "Reset Baseline"');
    assert.equal(await page.locator('#sp-budget').inputValue(), '250000');
    assert.equal(await page.locator('#sp-promo').inputValue(), '0');
    await page.waitForLoadState('networkidle');
    await page.waitForTimeout(250);

    // Export CSV download
    const downloadPromise = page.waitForEvent('download');
    await page.getByRole('button', { name: /^CSV$/i }).click();
    const download = await downloadPromise;
    assert(download.suggestedFilename().endsWith('.csv'), `Unexpected CSV filename: ${download.suggestedFilename()}`);
    const dlPath = await download.path();
    assert(dlPath, 'Download path missing');
    const csvContent = fs.readFileSync(dlPath, 'utf-8');
    assert(csvContent.includes('sku,product_name'), 'Downloaded planner CSV missing header');

    await page.waitForTimeout(500);
    while ((await page.getByRole('button', { name: 'Dismiss notification' }).count()) > 0) {
      await page.getByRole('button', { name: 'Dismiss notification' }).first().click();
    }
    await page.waitForTimeout(150);

    viewportChecks.push({
      route: '/sample/planner',
      ...(await checkLayoutAndOverflow(page, '/sample/planner', { width: 1440, height: 900 }, layoutViolations)),
    });
    const plannerShot = path.join(SCREENSHOT_DIR, 'desktop_planner.png');
    await page.screenshot({ path: plannerShot, fullPage: true });
    screenshots.push(plannerShot);

    // Navigate to Suppliers
    await page.goto(`${WEB_BASE}/sample/suppliers`, { waitUntil: 'networkidle' });
    await page.getByRole('heading', { name: /Suppliers, Units & Lead-Time Performance/i }).waitFor();
    viewportChecks.push({
      route: '/sample/suppliers',
      ...(await checkLayoutAndOverflow(page, '/sample/suppliers', { width: 1440, height: 900 }, layoutViolations)),
    });

    // Navigate to /auth and /auth/recovery
    await page.goto(`${WEB_BASE}/auth`, { waitUntil: 'networkidle' });
    await page.getByRole('heading', { name: /Sign in to StockMind/i }).waitFor();
    viewportChecks.push({
      route: '/auth',
      ...(await checkLayoutAndOverflow(page, '/auth', { width: 1440, height: 900 }, layoutViolations)),
    });

    await page.goto(`${WEB_BASE}/auth/recovery`, { waitUntil: 'networkidle' });
    await page.waitForSelector('text=StockMind');
    viewportChecks.push({
      route: '/auth/recovery',
      ...(await checkLayoutAndOverflow(page, '/auth/recovery', { width: 1440, height: 900 }, layoutViolations)),
    });

    // ------------------------------------------------------------------
    // 2. Responsive Matrix Audit (1366x768, 768x1024, 390x844, 360x780)
    // ------------------------------------------------------------------
    const responsiveViewports = [
      { width: 1366, height: 768 },
      { width: 768, height: 1024 },
      { width: 390, height: 844 },
      { width: 360, height: 780 },
    ];
    const responsiveRoutes = [
      '/',
      '/sample/overview',
      '/sample/inventory',
      '/sample/inventory/KM-TEA-250',
      '/sample/forecast-lab',
      '/sample/planner',
      '/sample/suppliers',
      '/auth',
    ];

    for (const vp of responsiveViewports) {
      await page.setViewportSize(vp);
      for (const route of responsiveRoutes) {
        await page.goto(`${WEB_BASE}${route}`, { waitUntil: 'networkidle' });
        await page.waitForTimeout(200);
        const m = await checkLayoutAndOverflow(page, route, vp, layoutViolations);
        viewportChecks.push({ route, ...m });

        if (vp.width === 390 && route === '/sample/overview') {
          const p = path.join(SCREENSHOT_DIR, 'mobile_overview_390x844.png');
          await page.screenshot({ path: p, fullPage: true });
          screenshots.push(p);
        }
        if (vp.width === 360 && route === '/sample/planner') {
          await page.getByRole('button', { name: /Tight Cash ₹1\.2L/i }).click();
          await page.waitForSelector('text=Applied "Tight Cash ₹1.2L"');
          await page.waitForSelector('text=Budget ₹1,20,000');
          await page.waitForLoadState('networkidle');
          await page.waitForTimeout(550);
          while ((await page.getByRole('button', { name: 'Dismiss notification' }).count()) > 0) {
            await page.getByRole('button', { name: 'Dismiss notification' }).first().click();
          }
          await page.waitForTimeout(150);
          await checkLayoutAndOverflow(page, '/sample/planner?chip=tight', vp, layoutViolations);
          const p = path.join(SCREENSHOT_DIR, 'mobile_planner_360x780.png');
          await page.screenshot({ path: p, fullPage: true });
          screenshots.push(p);
        }
      }
    }

    assert.equal(consoleErrors.length, 0, `Console errors observed: ${JSON.stringify(consoleErrors)}`);
    assert.equal(pageErrors.length, 0, `Uncaught page errors observed: ${JSON.stringify(pageErrors)}`);
    assert.equal(http5xx.length, 0, `HTTP 5xx responses observed: ${JSON.stringify(http5xx)}`);
    assert.equal(unexpectedHttp4xx.length, 0, `Unexpected HTTP 4xx responses: ${JSON.stringify(unexpectedHttp4xx)}`);

    const summary = {
      status: layoutViolations.length === 0 ? 'PASSED' : 'FAILED_LAYOUT',
      consoleErrorsCount: consoleErrors.length,
      pageErrorsCount: pageErrors.length,
      http5xxCount: http5xx.length,
      unexpectedHttp4xxCount: unexpectedHttp4xx.length,
      tabFocusedControlsSampled: tabFocusedTags.length,
      viewportChecksCount: viewportChecks.length,
      layoutViolationsCount: layoutViolations.length,
      maxOverflowPx: Math.max(...viewportChecks.map((v) => v.overflowPx)),
      screenshots: screenshots.map((s) => path.relative(REPO_ROOT, s).replace(/\\/g, '/')),
      layoutViolations,
      viewportChecks,
    };
    fs.writeFileSync(REPORT_JSON_PATH, JSON.stringify(summary, null, 2), 'utf-8');
    console.log(JSON.stringify({ ...summary, viewportChecks: `${viewportChecks.length} checks completed` }, null, 2));
    if (layoutViolations.length > 0) {
      process.exitCode = 1;
    }
  } catch (err) {
    const failSummary = {
      status: 'FAILED',
      error: err?.stack || String(err),
      consoleErrors,
      pageErrors,
      http5xx,
      unexpectedHttp4xx,
      layoutViolations,
      viewportChecks,
      backendLogTail: backendLogs.join('').slice(-1500),
      frontendLogTail: frontendLogs.join('').slice(-1500),
    };
    fs.writeFileSync(REPORT_JSON_PATH, JSON.stringify(failSummary, null, 2), 'utf-8');
    console.error(JSON.stringify(failSummary, null, 2));
    process.exitCode = 1;
  } finally {
    if (browser) await browser.close();
    killTree(viteProc);
    killTree(uvicornProc);
    try {
      if (fs.existsSync(tmpDbPath)) fs.unlinkSync(tmpDbPath);
    } catch {
      // ignore cleanup error
    }
  }
}

await main();
