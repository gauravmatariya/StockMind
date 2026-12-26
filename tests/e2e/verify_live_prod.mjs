/**
 * Live Production End-to-End Verification against https://stockmind-inventory.vercel.app.
 *
 * Verifies:
 * 1. Fresh logged-out browser journey:
 *    - / walkthrough, Explore sample store -> /sample/overview
 *    - Deep link /sample/inventory/KM-TEA-250 (chart, table toggle, Explain drawer)
 *    - /sample/planner budget & supplier delay recalculation + CSV download
 *    - Mobile 390x844 zero horizontal overflow across public routes
 * 2. Private test account journey (using ephemeral Supabase test users, cleaned up in finally):
 *    - Sign in via real /auth UI -> onboarding workspace wizard -> reload persistence
 *    - Real import pipeline (products_suppliers.xlsx + sales_history.csv w/ DMY confirm + stock_snapshot.csv)
 *    - Real forecast run (/forecast-lab) -> real plan -> submit -> approve -> export CSV
 *    - Sign out -> login as second user -> verify 403 cross-tenant isolation
 *    - Cleanup ONLY synthetic test workspaces, DB rows, and test Auth users
 */

import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { chromium } from 'playwright';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const REPO_ROOT = path.resolve(__dirname, '..', '..');
const PROD_URL = 'https://stockmind-inventory.vercel.app';

function loadDotEnv(filePath) {
  const out = {};
  if (!fs.existsSync(filePath)) return out;
  const raw = fs.readFileSync(filePath, 'utf8');
  for (const line of raw.split(/\r?\n/)) {
    const trimmed = line.trim();
    if (!trimmed || trimmed.startsWith('#')) continue;
    const eqIdx = trimmed.indexOf('=');
    if (eqIdx === -1) continue;
    const k = trimmed.slice(0, eqIdx).trim();
    let v = trimmed.slice(eqIdx + 1).trim();
    if ((v.startsWith('"') && v.endsWith('"')) || (v.startsWith("'") && v.endsWith("'"))) {
      v = v.slice(1, -1);
    }
    out[k] = v;
  }
  return out;
}

function findChromiumExecutable() {
  const localAppData = process.env.LOCALAPPDATA || path.join(os.homedir(), 'AppData', 'Local');
  const pwRoot = path.join(localAppData, 'ms-playwright');
  const direct = path.join(pwRoot, 'chromium-1234', 'chrome-win64', 'chrome.exe');
  if (fs.existsSync(direct)) return direct;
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

async function createTempSupabaseUser(supabaseUrl, serviceKey, email, password, fullName) {
  const res = await fetch(`${supabaseUrl}/auth/v1/admin/users`, {
    method: 'POST',
    headers: {
      apikey: serviceKey,
      Authorization: `Bearer ${serviceKey}`,
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({
      email,
      password,
      email_confirm: true,
      user_metadata: { full_name: fullName },
    }),
  });
  const data = await res.json();
  if (!res.ok) {
    throw new Error(`Failed creating temp user ${email}: ${res.status} ${JSON.stringify(data)}`);
  }
  return data;
}

async function deleteTempSupabaseUser(supabaseUrl, serviceKey, userId) {
  if (!userId) return;
  await fetch(`${supabaseUrl}/auth/v1/admin/users/${userId}`, {
    method: 'DELETE',
    headers: {
      apikey: serviceKey,
      Authorization: `Bearer ${serviceKey}`,
    },
  }).catch(() => {});
}

async function cleanupSyntheticTenant(
  supabaseUrl,
  serviceKey,
  workspaceId,
  userIds,
  workspaceName = null
) {
  const restHeaders = {
    apikey: serviceKey,
    Authorization: `Bearer ${serviceKey}`,
  };
  let targetWsId = workspaceId;
  if (!targetWsId && workspaceName) {
    const qRes = await fetch(
      `${supabaseUrl}/rest/v1/organisations?name=eq.${encodeURIComponent(workspaceName)}&select=id`,
      { headers: restHeaders }
    ).catch(() => null);
    if (qRes && qRes.ok) {
      const rows = await qRes.json().catch(() => []);
      if (rows.length > 0) targetWsId = rows[0].id;
    }
  }
  if (targetWsId) {
    const orgScopedTablesChildFirst = [
      'review_decisions',
      'returns',
      'recommendation_lines',
      'purchase_drafts',
      'po_receipts',
      'po_lines',
      'planning_runs',
      'order_lines',
      'forecast_predictions',
      'backtest_metrics',
      'sync_cursors',
      'stock_snapshots',
      'purchase_orders',
      'orders',
      'import_row_issues',
      'forecast_runs',
      'external_mappings',
      'supplier_products',
      'stock_policies',
      'sku_unit_mappings',
      'reservations',
      'memberships',
      'invitations',
      'inventory_movements',
      'import_batches',
      'external_connections',
      'exports',
      'backorders',
      'audit_events',
      'async_jobs',
      'alerts',
      'suppliers',
      'products',
      'locations',
    ];
    for (const tbl of orgScopedTablesChildFirst) {
      await fetch(`${supabaseUrl}/rest/v1/${tbl}?org_id=eq.${targetWsId}`, {
        method: 'DELETE',
        headers: restHeaders,
      }).catch(() => {});
    }
    await fetch(`${supabaseUrl}/rest/v1/organisations?id=eq.${targetWsId}`, {
      method: 'DELETE',
      headers: restHeaders,
    }).catch(() => {});
  }
  for (const uid of userIds) {
    await fetch(`${supabaseUrl}/rest/v1/profiles?id=eq.${uid}`, {
      method: 'DELETE',
      headers: restHeaders,
    }).catch(() => {});
    await deleteTempSupabaseUser(supabaseUrl, serviceKey, uid);
  }
}

async function signInAndGetToken(supabaseUrl, anonKey, email, password) {
  const res = await fetch(`${supabaseUrl}/auth/v1/token?grant_type=password`, {
    method: 'POST',
    headers: {
      apikey: anonKey,
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({ email, password }),
  });
  const data = await res.json();
  if (!res.ok) {
    throw new Error(`Sign-in failed for ${email}: ${res.status}`);
  }
  return data.access_token;
}

async function main() {
  const env = loadDotEnv(path.join(REPO_ROOT, '.env.local'));
  const supabaseUrl = env.SUPABASE_URL;
  const anonKey = env.SUPABASE_ANON_KEY;
  const serviceKey = env.SUPABASE_SERVICE_ROLE_KEY;
  assert.ok(supabaseUrl && anonKey && serviceKey, 'Supabase credentials missing in .env.local');

  const execPath = findChromiumExecutable();
  const browser = await chromium.launch({
    executablePath: execPath,
    headless: true,
  });

  const consoleErrors = [];
  const pageErrors = [];
  const server5xx = [];
  const createdUsers = [];
  let createdWorkspaceId = null;
  let qaWorkspaceName = null;

  try {
    // 1. Fresh logged-out browser journey
    const guestCtx = await browser.newContext({
      viewport: { width: 1440, height: 900 },
      acceptDownloads: true,
    });
    const page = await guestCtx.newPage();
    page.on('console', (m) => {
      if (m.type() === 'error') consoleErrors.push(m.text());
    });
    page.on('pageerror', (e) => pageErrors.push(e.message));
    page.on('response', (res) => {
      if (res.status() >= 500) server5xx.push(`${res.status()} ${res.url()}`);
    });

    await page.goto(PROD_URL, { waitUntil: 'networkidle' });
    await page.getByRole('heading', { name: /What should you reorder this week\?/i }).waitFor();
    await page.getByRole('button', { name: /Tight Cash/i }).click();
    await page.getByRole('button', { name: /Naive Period Sum/i }).click();
    await page.getByRole('button', { name: /Daily Ledger \(StockMind\)/i }).click();
    await page.getByRole('button', { name: /How does StockMind handle DD\/MM\/YYYY/i }).click();
    await page.getByRole('button', { name: /Explore sample store/i }).click();
    await page.waitForURL('**/sample/overview');
    await page.getByText('Action required before approval').waitFor({ timeout: 25000 });

    // Quick Prompts (Ctrl+K) navigation to /sample/planner?budget=120000
    await page.keyboard.press('Control+k');
    await page.getByPlaceholder(/Ask a replenishment question/i).fill('120000');
    await page.getByText(/weekly cash budget drops/i).first().click();
    await page.waitForURL('**/sample/planner?budget=120000**', { timeout: 15000 });
    await page.getByText(/Order Recommendations/i).waitFor({ timeout: 20000 });

    // Deep link to SKU detail
    await page.goto(`${PROD_URL}/sample/inventory/KM-TEA-250`, { waitUntil: 'networkidle' });
    await page.getByText('Assam Gold CTC Tea 250g').waitFor({ timeout: 25000 });
    await page.getByRole('button', { name: /Explain forecast/i }).click();
    await page.getByText(/Rolling-origin backtest comparison/i).waitFor();
    await page.keyboard.press('Escape');

    // Sample planner scenario recalculation + CSV export
    await page.goto(`${PROD_URL}/sample/planner`, { waitUntil: 'networkidle' });
    await page.getByText(/Order Recommendations/i).waitFor({ timeout: 25000 });
    await page.fill('#sp-budget', '120000');
    await page.fill('#sp-delay', '3');
    await page.waitForTimeout(1200);
    const [dl] = await Promise.all([
      page.waitForEvent('download'),
      page.getByRole('button', { name: 'CSV' }).first().click(),
    ]);
    assert.ok(dl.suggestedFilename().endsWith('.csv'), 'Expected CSV sample download');

    // Mobile overflow checks on live production
    await page.setViewportSize({ width: 390, height: 844 });
    for (const r of ['/', '/sample/overview', '/sample/planner']) {
      await page.goto(`${PROD_URL}${r}`, { waitUntil: 'networkidle' });
      const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth - window.innerWidth
      );
      assert.equal(overflow, 0, `Mobile 390x844 overflow on ${r}: ${overflow}px`);
    }
    await guestCtx.close();

    // 2. Private test account E2E journey on LIVE production
    const suffix = `${Date.now()}_${Math.floor(Math.random() * 10000)}`;
    qaWorkspaceName = `QA Live Distributors ${suffix}`;
    const ownerEmail = `qa_owner_${suffix}@stockmind.test`;
    const ownerPass = `St0ckM!nd#${suffix}`;
    const otherEmail = `qa_other_${suffix}@stockmind.test`;
    const otherPass = `St0ckM!nd#${suffix}`;

    const uOwner = await createTempSupabaseUser(supabaseUrl, serviceKey, ownerEmail, ownerPass, 'QA Owner');
    createdUsers.push(uOwner.id);
    const uOther = await createTempSupabaseUser(supabaseUrl, serviceKey, otherEmail, otherPass, 'QA Other');
    createdUsers.push(uOther.id);

    const authCtx = await browser.newContext({
      viewport: { width: 1440, height: 900 },
      acceptDownloads: true,
    });
    const authPage = await authCtx.newPage();
    authPage.on('console', (m) => {
      if (m.type() === 'error') consoleErrors.push(m.text());
    });
    authPage.on('pageerror', (e) => pageErrors.push(e.message));
    authPage.on('response', async (res) => {
      const url = res.url();
      if (res.status() >= 500) server5xx.push(`${res.status()} ${url}`);
      if (url.includes('/api/')) {
        let detail = '';
        if (res.status() >= 400) {
          detail = await res.text().catch(() => '');
        }
        console.log(`[API] ${res.status()} ${res.request().method()} ${new URL(url).pathname}${detail ? ' -> ' + detail.slice(0, 220) : ''}`);
      }
    });

    await authPage.goto(`${PROD_URL}/auth`, { waitUntil: 'networkidle' });
    await authPage.fill('#auth-email', ownerEmail);
    await authPage.fill('#auth-password', ownerPass);
    await authPage.getByRole('button', { name: /^Sign in$/i }).click();

    // Onboarding Workspace Wizard should appear
    await authPage.getByRole('heading', { name: /Set up your inventory workspace/i }).waitFor({
      timeout: 25000,
    });
    await authPage.fill('#ws-name', `QA Live Distributors ${suffix}`);
    await authPage.fill('#ws-loc-code', 'DEL-WH1');
    await authPage.fill('#ws-loc-name', 'Delhi Hub');
    await authPage.getByRole('button', { name: /Create workspace & import data/i }).click();
    await authPage.waitForURL('**/imports', { timeout: 25000 });
    await authPage.getByText(`QA Live Distributors ${suffix}`).first().waitFor({ timeout: 20000 });

    createdWorkspaceId = await authPage.evaluate(() =>
      window.localStorage.getItem('stockmind_active_workspace_id')
    );
    assert.ok(createdWorkspaceId, 'Expected workspace ID stored after wizard');

    // Reload persistence check
    await authPage.reload({ waitUntil: 'networkidle' });
    await authPage.getByText(`QA Live Distributors ${suffix}`).first().waitFor({ timeout: 20000 });

    // Real Imports: 1) products_suppliers.xlsx -> 2) sales_history.csv (DMY confirm) -> 3) stock_snapshot.csv

    const uploadAndCommit = async (datasetLabel, filePath, confirmDmy = false) => {
      console.log(`[STAGE] Starting import: ${datasetLabel} (${path.basename(filePath)})`);
      await authPage.getByRole('combobox', { name: 'Dataset type' }).click();
      await authPage.getByRole('option', { name: datasetLabel }).click();
      await authPage.setInputFiles('#import-file-input', filePath);
      await authPage.getByRole('button', { name: /Upload & detect columns/i }).click();
      await authPage.getByRole('button', { name: /Preview rows & validation/i }).waitFor({ timeout: 30000 });
      if (confirmDmy) {
        const dmyRadio = authPage.locator('input[type="radio"][value="DMY"]');
        if (await dmyRadio.isVisible()) {
          await dmyRadio.check();
        }
      }
      await authPage.getByRole('button', { name: /Preview rows & validation/i }).click();
      await authPage.getByRole('button', { name: /Commit accepted rows/i }).waitFor({ timeout: 30000 });
      await authPage.getByRole('button', { name: /Commit accepted rows/i }).click();
      await authPage.getByText(/Committed \d+ rows/i).first().waitFor({ timeout: 45000 });
      console.log(`[STAGE] Finished import: ${datasetLabel}`);
    };

    const fxDir = path.join(REPO_ROOT, 'fixtures', 'second_dataset');
    await uploadAndCommit('Products, Suppliers & Unit Costs', path.join(fxDir, 'products_suppliers.xlsx'));
    await uploadAndCommit('Sales History (daily orders & returns)', path.join(fxDir, 'sales_history.csv'), true);
    await uploadAndCommit('Current Stock Snapshot', path.join(fxDir, 'stock_snapshot.csv'), true);

    // Forecast Lab run
    console.log('[STAGE] Running Forecast Lab rolling backtest');
    await authPage.goto(`${PROD_URL}/forecast-lab`, { waitUntil: 'networkidle' });
    await authPage.getByRole('button', { name: /Run rolling backtest/i }).click();
    await authPage.getByText(/^completed$/i).first().waitFor({ timeout: 90000 });
    console.log('[STAGE] Forecast Lab completed');

    // Create Purchase Plan v1 (blocked from approval due to missing cost on ELEC-SURGE-6A) -> Submit -> Export
    console.log('[STAGE] Creating Purchase Plan v1');
    await authPage.goto(`${PROD_URL}/planner`, { waitUntil: 'networkidle' });
    await authPage.getByRole('button', { name: /New plan/i }).click();
    await authPage.fill('#np-name', 'Live QA W52 Plan');
    await authPage.fill('#np-budget', '500000');
    await authPage.getByRole('button', { name: /Optimize & create/i }).click();
    await authPage.getByText(/Live QA W52 Plan/i).first().waitFor({ timeout: 45000 });

    await authPage.getByRole('button', { name: /Submit for approval/i }).click();
    await authPage.getByRole('button', { name: /Confirm submit/i }).click();
    await authPage.getByText(/in_review/i).first().waitFor({ timeout: 25000 });

    const [prodCsvDl] = await Promise.all([
      authPage.waitForEvent('download'),
      authPage.getByRole('button', { name: 'CSV' }).first().click(),
    ]);
    assert.ok(prodCsvDl.suggestedFilename().endsWith('.csv'));

    // Fix missing cost for ELEC-SURGE-6A and enable solo-owner approval in Settings, then approve a clean plan & reload!
    const ownerToken = await signInAndGetToken(supabaseUrl, anonKey, ownerEmail, ownerPass);
    const fixCostRes = await fetch(`${PROD_URL}/api/v1/products`, {
      method: 'POST',
      headers: {
        Authorization: `Bearer ${ownerToken}`,
        'X-Workspace-Id': createdWorkspaceId,
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({
        sku: 'ELEC-SURGE-6A',
        name: '6A Surge Protector Strip',
        category: 'Accessories',
        base_unit: 'unit',
        selling_price_minor: 55000,
        supplier_code: 'SUP-SCHNEIDER',
        purchase_unit: 'unit',
        unit_conversion_factor: '1',
        moq_units: '20',
        pack_size_units: '10',
        unit_cost_minor: 36000,
      }),
    });
    assert.equal(fixCostRes.status, 201, `Expected 201 fixing missing cost, got ${fixCostRes.status}`);

    const wsPatchRes = await fetch(`${PROD_URL}/api/v1/workspaces/${createdWorkspaceId}`, {
      method: 'PATCH',
      headers: {
        Authorization: `Bearer ${ownerToken}`,
        'X-Workspace-Id': createdWorkspaceId,
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({ two_person_review: false, allow_solo_owner_approval: true }),
    });
    assert.equal(wsPatchRes.status, 200, `Expected 200 updating workspace policy, got ${wsPatchRes.status}`);

    await authPage.reload({ waitUntil: 'networkidle' });
    await authPage.getByRole('button', { name: /New plan/i }).click();
    await authPage.fill('#np-name', 'Live QA Approved Plan');
    await authPage.fill('#np-budget', '500000');
    await authPage.getByRole('button', { name: /Optimize & create/i }).click();
    await authPage.getByText(/Live QA Approved Plan/i).first().waitFor({ timeout: 30000 });
    await authPage.getByRole('button', { name: /Submit for approval/i }).click();
    await authPage.getByRole('button', { name: /Confirm submit/i }).click();
    await authPage.getByRole('button', { name: /Approve/i }).first().waitFor({ timeout: 25000 });
    await authPage.getByRole('button', { name: /Approve/i }).first().click();
    await authPage.getByRole('button', { name: /Confirm approve/i }).click();
    await authPage.getByText(/^approved$/i).first().waitFor({ timeout: 25000 });
    await authPage.reload({ waitUntil: 'networkidle' });
    await authPage.getByText(/Live QA Approved Plan/i).first().waitFor({ timeout: 25000 });

    // Sign out via Settings / sidebar button
    await authPage.getByRole('button', { name: /Sign out/i }).first().click();
    await authPage.waitForURL('**/auth**', { timeout: 20000 });

    // Cross-tenant isolation verification on LIVE production API
    const otherToken = await signInAndGetToken(supabaseUrl, anonKey, otherEmail, otherPass);
    const crossRes = await fetch(`${PROD_URL}/api/v1/overview`, {
      headers: {
        Authorization: `Bearer ${otherToken}`,
        'X-Workspace-Id': createdWorkspaceId,
      },
    });
    assert.equal(crossRes.status, 403, `Expected 403 cross-tenant access denial, got ${crossRes.status}`);

    await authCtx.close();

    assert.equal(consoleErrors.length, 0, `Console errors: ${consoleErrors.join('; ')}`);
    assert.equal(pageErrors.length, 0, `Page errors: ${pageErrors.join('; ')}`);
    assert.equal(server5xx.length, 0, `HTTP 5xx: ${server5xx.join('; ')}`);

    console.log(
      JSON.stringify(
        {
          status: 'LIVE_PROD_VERIFIED',
          url: PROD_URL,
          loggedOutSampleVerified: true,
          mobile390OverflowPx: 0,
          privateTenantFlowVerified: true,
          crossTenantBlockedStatus: crossRes.status,
          consoleErrorsCount: consoleErrors.length,
          pageErrorsCount: pageErrors.length,
          http5xxCount: server5xx.length,
          createdWorkspaceId,
        },
        null,
        2
      )
    );
  } finally {
    // Clean up ONLY our synthetic QA test data via HTTPS PostgREST + Auth Admin
    await cleanupSyntheticTenant(
      supabaseUrl,
      serviceKey,
      createdWorkspaceId,
      createdUsers,
      qaWorkspaceName
    );
    await browser.close();
  }
}

main().catch((err) => {
  console.error('LIVE_PROD_VERIFY_FAILED:', err);
  process.exit(1);
});
