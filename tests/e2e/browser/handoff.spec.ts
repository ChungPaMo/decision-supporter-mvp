import { test, expect, Page } from '@playwright/test';
import inputFixture from '../../../contracts/examples/integration/planning_input.json';
import outputFixture from '../../../contracts/examples/integration/planning_output.json';

const ID = inputFixture.payload.command.forecast_execution_id;
const forecast = { execution_id: ID, status: 'OK', input_digest: 'sha256:' + 'c'.repeat(64), dedup_key: 'd'.repeat(64),
  parameters: { trained_until: '2026-12-31', horizon_months: 1, p50_method: 'MA12', min_history_months: 12, random_seed: 42 },
  runtime_identity: {}, quantile_model_version: 'TEST-DOUBLE-ONLY', input_row_count: 24, forecast_count: 1,
  created_at: '2026-12-31T00:00:00Z', finished_at: '2026-12-31T00:00:01Z', input_batches: [], failure: null,
  result: { contract_version: 'forecast-output-0.1-draft', request_id: ID, status: 'OK',
    run: { run_id: 'FRUN-TEST', engine: 'forecast', p50_method: 'MA12', quantile_model_version: 'TEST-DOUBLE-ONLY', trained_until: '2026-12-31', horizon_months: 1, random_seed: 42, input_digest: 'sha256:' + 'c'.repeat(64), generated_at: '2026-12-31T00:00:01Z', data_classification: 'SYNTHETIC' },
    forecasts: [{ product_id: 'TP-10R', target_month: '2027-01', p50: '10000', p80: '12000', p90: '13500', horizon: 1, p50_method: 'MA12', quantile_model_version: 'TEST-DOUBLE-ONLY', trained_until: '2026-12-31' }], skipped: [], warnings: [], errors: [], adjustments: [] } };

async function savedForecastDouble(page: Page) {
  await page.route(/\/forecasts(?:\?.*)?$/, route => route.fulfill({ json: { items: [forecast], total: 1 } }));
  await page.route(new RegExp('/forecasts/' + ID), route => route.fulfill({ json: forecast }));
  await page.route(/\/plan-executions(?:\?.*)?$/, route => route.fulfill({ json: { items: [], total: 0 } }));
  await page.goto('/#plan');
  const choice = page.getByLabel('어떤 예측으로 계획을 세울까요');
  await expect(choice).toHaveValue('');
  await choice.selectOption(ID);
  await expect(page.getByText(/2026년 12월 말까지의 자료로 만든 예측입니다/)).toBeVisible();
  await expect(page.getByRole('button', { name: '미리보기', exact: true })).toBeEnabled();
}

for (const [filename, slot] of [['BOM_v2.xlsx', 'bom'], ['ERP_2027-01.xlsx', 'product']]) {
  test('classifier routes the selected table without writing ' + filename, async ({ page }) => {
    const writes: string[] = [];
    page.on('request', r => { if (r.method() === 'POST' && new URL(r.url()).pathname.startsWith('/batches')) writes.push(r.url()); });
    await page.goto('/#ingest');
    await page.locator('input[type=file]').first().setInputFiles('../modules/file_classifier/samples/inbox/' + filename);
    await page.getByRole('button', { name: /분류하기$/ }).click();
    const result = page.getByRole('region', { name: '문서 종류 분류 결과' });
    await expect(result.getByRole('row').filter({ hasText: filename })).toContainText(slot === 'bom' ? 'BOM' : 'ERP');
    const reply = page.waitForResponse(r => new URL(r.url()).pathname === '/ingest/db-match');
    await page.getByRole('button', { name: '매핑 진행하기', exact: true }).click();
    expect((await reply).status()).toBe(200);
    const body = await (await reply).json();
    expect(body.source_sha256).toHaveLength(64);
    expect(body.persisted).toBe(false);
    expect(body.results.some((row: {entity: string}) => row.entity === slot)).toBe(true);
    if (slot === 'product') expect(body.results.some((row: {entity: string}) => row.entity === 'material')).toBe(true);
    await expect(page.getByRole('region', { name: 'DB 매칭 결과' })).toBeVisible();
    expect(writes).toEqual([]);
  });
}

test('disabled approved sources do not produce a preview', async ({ page }) => {
  await savedForecastDouble(page);
  const response = page.waitForResponse(r => new URL(r.url()).pathname === '/plans');
  await page.getByRole('button', { name: '미리보기', exact: true }).click();
  expect((await (await response).json()).detail.code).toBe('PERSISTENCE_DISABLED');
  await expect(page.getByRole('group', { name: '세 안' })).toHaveCount(0);
});

async function showPreview(page: Page) {
  await savedForecastDouble(page);
  await page.route(/\/plans(?:\?.*)?$/, route => route.fulfill({ json: { result: outputFixture.payload, persisted: false } }));
  await page.getByRole('button', { name: '미리보기', exact: true }).click();
  await expect(page.getByRole('group', { name: '세 안' })).toBeVisible();
}

test('preview does not enable What-if or approval', async ({ page }) => {
  await showPreview(page);
  await expect(page.getByRole('button', { name: '이 조건으로 다시 계산' })).toBeDisabled();
  await expect(page.getByRole('button', { name: /승인/ })).toHaveCount(0);
});

test('preview remains unsaved across production and material views', async ({ page }) => {
  const writes: string[] = [];
  page.on('request', r => { if (r.method() === 'POST' && new URL(r.url()).pathname === '/plan-executions') writes.push(r.url()); });
  await showPreview(page);
  await page.getByRole('button', { name: '제품별 생산량', exact: true }).click();
  await expect(page.getByRole('table').first()).toContainText('TP-10R');
  await page.getByRole('group', { name: '자세히 볼 것' }).getByRole('button', { name: /자재 부족/ }).click();
  await expect(page.getByRole('heading', { name: /자재 부족 지도/ })).toBeVisible();
  expect(writes).toEqual([]);
});
