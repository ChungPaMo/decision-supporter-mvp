import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';

const require = createRequire(path.resolve('frontend/package.json'));
const { chromium, expect } = require('@playwright/test');
const [output, official, xlsx, receipt, salesXlsx] = process.argv.slice(2);
const WEB = 'http://127.0.0.1:5178';
const API = 'http://127.0.0.1:8028';
const DATASET = 'CHUNGPAMO-2027';
const PO = 'PO-2701-001';
const uploads = [
  ['01_products.csv', 'product'], ['02_materials.csv', 'material'], ['03_bom.csv', 'bom'],
  ['04_inventory.csv', 'inventory'], ['05_monthly_demand.csv', 'monthly_demand'],
  ['06_capacity_resources.csv', 'capacity.resources'], ['07_capacity_quantity_limits.csv', 'capacity.quantity_limits'],
  ['08_capacity_hours_budgets.csv', 'capacity.hours_budgets'], ['09_routing_steps.csv', 'routing'],
].map(([name, slot]) => ({ name, slot, file: path.join(official, 'upload', name) }));
uploads.push({ name: path.basename(receipt), slot: 'scheduled_receipt', file: receipt });
const steps = [];
const traffic = [];
const browser = await chromium.launch({ channel: 'msedge', headless: true });
const context = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
const page = await context.newPage();
page.setDefaultTimeout(15000);
const pageErrors = [];
page.on('pageerror', (error) => pageErrors.push(error.message));
page.on('response', (r) => {
  const url = new URL(r.url());
  if (url.origin === API) traffic.push({ path: url.pathname, dataset: url.searchParams.get('dataset_id'),
    method: r.request().method(), status: r.status() });
});

const button = (name, base = page) => base.getByRole('button', { name, exact: typeof name === 'string' });
const stepButton = (label) => button(label, page.getByRole('group', { name: '등록 진행' }));
const panel = (name) => page.locator('section.panel').filter({ has: page.getByRole('heading', { name, exact: true }) });
const assist = page.getByRole('region', { name: '컬럼 분석과 매핑 후보' });
const row = (label) => page.getByRole('row').filter({ has: page.getByText(label, { exact: true }) });
const waitPost = (route) => page.waitForResponse((r) => new URL(r.url()).pathname === route && r.request().method() === 'POST');
const click = async (locator, route, status) => {
  const pending = waitPost(route);
  await locator.click();
  const response = await pending;
  expect(response.status()).toBe(status);
  return { body: await response.json(), request: response.request() };
};
async function read(route, dataset = DATASET, status = 200) {
  const url = new URL(route, API);
  url.searchParams.set('dataset_id', dataset);
  const r = await page.request.get(url.href);
  expect(r.status()).toBe(status);
  return r.json();
}
async function picture(name) {
  await page.screenshot({ path: path.join(output, name + '.png'), fullPage: true, animations: 'disabled' });
}
async function record(name, action) {
  try {
    const result = await action();
    steps.push({ name, passed: true, result });
    console.log(name + ' passed');
    return result;
  } catch (error) {
    steps.push({ name, passed: false, error: String(error).slice(0, 1500) });
    throw error;
  } finally {
    fs.writeFileSync(path.join(output, 'browser-steps.json'), JSON.stringify(steps, null, 2));
    fs.writeFileSync(path.join(output, 'browser-http.json'), JSON.stringify(traffic, null, 2));
  }
}
async function placeMissing(name, slot) {
  const select = page.getByLabel(name + '의 자료 종류', { exact: true });
  if (await select.count()) await select.selectOption(slot);
}
async function chooseRange(picker, sheet, lastRow, lastCol) {
  const open = button('시트·표 범위 선택', picker);
  await click(open, '/ingest/xlsx-layout', 200);
  const request = waitPost('/ingest/xlsx-layout');
  await picker.getByLabel('시트', { exact: true }).selectOption(sheet);
  expect((await request).status()).toBe(200);
  for (const [label, value] of Object.entries({ '헤더 행': '1', '데이터 시작 행': '2', '데이터 끝 행': String(lastRow),
                                             '첫 열 번호': '1', '끝 열 번호': String(lastCol) })) {
    await picker.getByLabel(label, { exact: true }).fill(value);
  }
  await button('이 범위 적용', picker).click();
}
function mrAvailable(result) {
  const rows = result.material_requirements.filter((r) => r.material_id === 'MR-N3' && r.period === '2027-01');
  expect(rows).toHaveLength(3);
  return rows.map((r) => Number(r.available_qty));
}
const hash = (filename) => createHash('sha256').update(fs.readFileSync(filename)).digest('hex');

try {
  await page.goto(WEB + '/#ingest');
  await page.getByLabel('데이터셋', { exact: true }).selectOption(DATASET);
  expect((await read('/batches')).total).toBe(0);
  await record('01 XLSX multi-sheet classification and bounded range', async () => {
    await page.locator('input[type=file]').first().setInputFiles(xlsx);
    await click(button(/^\d+개 분류하기$/), '/classifications/file', 200);
    await page.getByText('파일 1개를 분류해 아래 등록 순서에 넣었습니다.', { exact: true }).waitFor();
    await placeMissing(path.basename(xlsx), 'inventory');
    await stepButton('재고 현황').click();
    await chooseRange(page, 'Stock', 5, 7);
    await expect(page.getByText(/적용한 범위:.*Stock/)).toBeVisible();
    await expect(button('등록', row('재고 현황'))).toBeDisabled();
    await picture('02-xlsx-range');
    return { original_sha256: hash(xlsx), sheet: 'Stock', header: 'A1:G1', data: 'A2:G5' };
  });
  await record('02 frozen AI candidate, HOLD, operator confirms a column, no write', async () => {
    const pending = waitPost('/ingest/classified-mapping');
    await button('컬럼 후보 보기', assist).click();
    await expect(assist.getByText('서버에 요청 중…')).toBeVisible();
    const response = await pending;
    expect(response.status()).toBe(200);
    const result = (await response.json()).mapping;
    expect(result.table_selection.source_sha256).toBe(hash(xlsx));
    expect(result.table_selection.data_end_row).toBe(5);
    expect(result.persisted).toBe(false);
    expect(result.sheets[0].status).toBe('HOLD');
    expect(result.sheets[0].existing_mapping.as_of_date).toBeUndefined();
    await expect(assist.getByText(/as_of_date · EVIDENCE_FUSION_V1/)).toBeVisible();
    await picture('03-ai-mapping');
    await assist.getByLabel('Stock date 열의 표준 필드', { exact: true }).selectOption('as_of_date');
    const { body } = await click(button('선택한 열로 다시 확인', assist), '/ingest/mapping-suggestions', 200);
    expect(body.sheets[0].existing_mapping.as_of_date).toBe(3);
    expect((await read('/batches')).total).toBe(0);
    await button('범위 해제 (파일 전체 사용)').click();
    await expect(assist.getByText(/내가 선택한 열:/)).toHaveCount(0);
    await button('결과 비우기').click();
    return { status: result.sheets[0].status, column: 3, method: 'EVIDENCE_FUSION_V1' };
  });
  const approved = await record('03 classify and approve ten pinned uploads in Edge', async () => {
    const start = traffic.length;
    await page.locator('input[type=file]').first().setInputFiles(uploads.map((item) => item.file));
    await button(/^\d+개 분류하기$/).click();
    await page.getByText('파일 10개를 분류해 아래 등록 순서에 넣었습니다.', { exact: true }).waitFor();
    const classifications = traffic.slice(start).filter((x) => x.path === '/classifications/file');
    expect(classifications.map((x) => x.status)).toEqual(Array(10).fill(200));
    for (const file of uploads) await placeMissing(file.name, file.slot);
    await picture('01-classification');
    await button(/문제없는 .*개 모두 승인/).click();
    await page.getByText('자료가 모두 준비됐습니다.', { exact: true }).waitFor({ timeout: 80000 });
    const results = (await read('/batches')).items;
    expect(results).toHaveLength(10);
    for (const file of uploads) {
      const batch = results.find((x) => x.file.name === file.name);
      expect(batch?.file.sha256).toBe(hash(file.file));
      expect(batch.status).toBe('APPROVED');
    }
    const events = traffic.slice(start);
    expect(events.filter((x) => x.method === 'POST' && x.path === '/batches').map((x) => x.status)).toEqual(Array(10).fill(201));
    expect(events.filter((x) => x.method === 'POST' && x.path.endsWith('/approve')).map((x) => x.status)).toEqual(Array(10).fill(200));
    await stepButton('예정 입고').click();
    await page.getByLabel('언제 기준으로 볼까요').fill('2026-12-31');
    const receiptRow = page.getByRole('row').filter({ has: page.getByRole('cell', { name: 'MR-N3', exact: true }) });
    await expect(receiptRow).toContainText('10,000');
    await picture('04-approved-inputs');
    return results.map((b) => ({ batch_id: b.batch_id, name: b.file.name, sha: b.file.sha256 }));
  });
  await record('04 validation HOLD, manual revalidate, read no unapproved data', async () => {
    await button('결과 비우기').click();
    const filename = 'e2e-ui-revalidate.csv';
    await page.locator('input[type=file]').first().setInputFiles({ name: filename, mimeType: 'text/csv',
      buffer: Buffer.from('product_id,unexpected_name,base_unit\nE2E-UI-MAPPING,Synthetic mapped product,EA\n') });
    await click(button(/^\d+개 분류하기$/), '/classifications/file', 200);
    await page.getByText('파일 1개를 분류해 아래 등록 순서에 넣었습니다.', { exact: true }).waitFor();
    await placeMissing(filename, 'product');
    await stepButton('제품 목록').click();
    const product = panel('제품 목록');
    const { body: saved } = await click(button('등록', product), '/batches', 201);
    expect(saved.status).toBe('MAPPING_HOLD');
    await expect(button('승인', product)).toHaveCount(0);
    await product.getByPlaceholder('원본의 열 이름 또는 열 문자 (예: B)').first().fill('unexpected_name');
    const { body: checked } = await click(button('다시 검증', product), '/batches/' + saved.batch_id + '/revalidate', 200);
    expect(checked.version).toBe(saved.version + 1);
    expect(checked.settings.column_overrides.product_name).toBe('unexpected_name');
    expect(checked.status).toBe('READY_FOR_APPROVAL');
    expect((await read('/products?product_id=E2E-UI-MAPPING')).total).toBe(0);
    await picture('04b-validation');
    await product.getByLabel('반려 사유').fill('Separate rehearsal of manual mapping');
    await click(button('반려', product), '/batches/' + checked.batch_id + '/reject', 200);
    return { before: saved.version, after: checked.version, status: checked.status };
  });
  await record('04b official sales cleaning and selected XLSX transformation history', async () => {
    await button('열기', panel('판매 원장으로 월별 수요 만들기')).click();
    const sales = page.getByRole('region', { name: '판매 원장 변환' });
    const files = sales.getByLabel('판매 원장 파일 (CSV/XLSX)', { exact: true });
    const raw = Array.from({ length: 5 }, (_, i) => path.join(official, 'raw', 'transactions', `판매현황_${2022 + i}.csv`));
    await files.setInputFiles(raw);
    await sales.getByLabel(/위 열 지정과 변환 정책을 확인/).check();
    const { body: cleaned } = await click(button('변환 미리보기', sales), '/ingest/transform-preview', 200);
    expect(cleaned.status).toBe('TRANSFORMED_PREVIEW');
    expect(cleaned.counts).toMatchObject({ source_rows: 86214, monthly_demand_rows: 498,
      cancelled_excluded: 887, returns_separate: 1343, error_rows: 0 });
    expect(cleaned.persisted).toBe(false);
    await picture('04c-sales-cleaning');

    await files.setInputFiles(salesXlsx);
    await sales.locator('summary', { hasText: '표 범위 선택 (선택 사항)' }).click();
    const picker = sales.getByRole('group', { name: '1번 파일 표 범위 선택' });
    await chooseRange(picker, 'Orders', 4, 15);
    await sales.getByLabel(/위 열 지정과 변환 정책을 확인/).check();
    const { body: preview } = await click(button('변환 미리보기', sales), '/ingest/transform-preview', 200);
    expect(preview.status).toBe('TRANSFORMED_PREVIEW');
    expect(preview.counts.source_rows).toBe(3);
    const selection = preview.sources[0].table_selection;
    expect(selection).toMatchObject({ source_sha256: hash(salesXlsx), sheet: 'Orders', data_start_row: 2, data_end_row: 4, last_col: 15 });
    await sales.getByLabel('출처 설명', { exact: true }).fill('Official synthetic sales range rehearsal');
    const { body: saved } = await click(button('변환 이력 저장 · 배치 생성', sales), '/ingest/transformations', 201);
    expect(saved.batch_status).toBe('READY_FOR_APPROVAL');
    expect(saved.input_digest).toBe(preview.input_digest);
    expect(saved.preview.sources[0].table_selection).toEqual(selection);
    const detail = await read('/ingest/transformations/' + saved.transformation_id);
    expect(detail.preview.sources[0].table_selection).toEqual(selection);
    expect((await read('/demand/monthly')).total).toBe(498);
    await picture('04d-sales-range-history');
    return { original_rows: cleaned.counts.source_rows, monthly_rows: cleaned.counts.monthly_demand_rows,
      selected_rows: preview.counts.source_rows, transformation_id: saved.transformation_id, batch_status: saved.batch_status };
  });
  const forecast = await record('05 three-month forecast from approved demand and navigation', async () => {
    await page.goto(WEB + '/#forecast');
    await expect(button('이 예측으로 계획 세우기')).toBeDisabled();
    await page.getByLabel('언제까지의 자료로 예측할까요 (월말)').fill('2026-12-31');
    await page.getByLabel('몇 달을 예측할까요').selectOption('3');
    const { body } = await click(button('예측 실행'), '/forecasts', 201);
    const e = body.execution;
    expect(e.status).toBe('OK');
    expect(e.result.forecasts).toHaveLength(27);
    expect(e.result.forecasts.every((r) => Number(r.p50) <= Number(r.p80) && Number(r.p80) <= Number(r.p90))).toBe(true);
    expect((await read('/demand/monthly')).total).toBe(498);
    expect(e.input_row_count).toBe(498);
    const demand = approved.find((b) => b.name === '05_monthly_demand.csv');
    expect(e.input_batches).toEqual([expect.objectContaining({ batch_id: demand.batch_id, source_sha256: demand.sha })]);
    await expect(button('이 예측으로 계획 세우기')).toBeEnabled();
    await picture('05-forecast');
    await button('이 예측으로 계획 세우기').click();
    await expect(page).toHaveURL(new RegExp(e.execution_id));
    return { id: e.execution_id, input_digest: e.input_digest, rows: e.forecast_count };
  });
  const base = await record('06 plan input provenance, three alternatives, preview and BASE store/reuse', async () => {
    await page.getByLabel('계획 기간').selectOption('3');
    const { body: preview, request } = await click(button('미리보기'), '/plans', 200);
    expect(request.postDataJSON().forecast_execution_id).toBe(forecast.id);
    expect(preview.persisted).toBe(false);
    expect(preview.result.plans).toHaveLength(3);
    expect((await read('/plan-executions')).total).toBe(0);
    const { body } = await click(button('계획 계산하기'), '/plan-executions', 201);
    const e = body.execution;
    expect(e.input_snapshot.scheduled_receipts).toHaveLength(1);
    expect(mrAvailable(e.result_snapshot)).toEqual([92100, 92100, 92100]);
    expect(e.result_snapshot.plans).toEqual(preview.result.plans);
    expect(e.input_snapshot.command.forecast_execution_id).toBe(forecast.id);
    expect(e.input_snapshot.forecast_input_digest).toBe(forecast.input_digest);
    expect(e.input_snapshot.forecast_rows).toHaveLength(27);
    const sources = e.input_snapshot.approved_inputs.sources;
    expect(sources.some((s) => s.entity === 'inventory')).toBe(true);
    expect(sources.some((s) => s.entity === 'scheduled_receipt')).toBe(true);
    for (const source of sources) {
      expect(approved).toContainEqual(expect.objectContaining({ batch_id: source.batch_id, sha: source.source_sha256 }));
    }
    await expect(page.getByRole('group', { name: '세 안' }).getByRole('button')).toHaveCount(3);
    await picture('06-plan-comparison');
    const { body: reused } = await click(button('저장된 계획 다시 계산'), '/plan-executions', 200);
    expect(reused.reused).toBe(true);
    expect(reused.execution.execution_id).toBe(e.execution_id);
    return { id: e.execution_id, input_digest: e.input_digest, plans: e.result_snapshot.plans.map((p) =>
      ({ id: p.plan_id, feasibility: p.feasibility, production: p.production.reduce((sum, line) => sum + Number(line.production_qty), 0) })) };
  });
  await record('06b saved plan receipt survives an approved newer cancellation in current ledger', async () => {
    await page.goto(WEB + '/#ingest');
    const name = 'scheduled_receipt_PO-2701-001_cancelled.csv';
    const raw = fs.readFileSync(receipt, 'utf8').replace('PO-2701-001,1,', 'PO-2701-001,2,').replace(',OPEN', ',CANCELLED');
    await page.locator('input[type=file]').first().setInputFiles({ name, mimeType: 'text/csv', buffer: Buffer.from(raw) });
    await click(button(/^\d+개 분류하기$/), '/classifications/file', 200);
    await page.getByText('파일 1개를 분류해 아래 등록 순서에 넣었습니다.', { exact: true }).waitFor();
    await placeMissing(name, 'scheduled_receipt');
    const { body: batch } = await click(button('등록', row('예정 입고')), '/batches', 201);
    expect(batch.status).toBe('READY_FOR_APPROVAL');
    await click(button('승인', row('예정 입고')), '/batches/' + batch.batch_id + '/approve', 200);
    const ledger = await read('/scheduled-receipts?as_of_date=2026-12-31');
    expect(ledger.items[0].state).toBe('CANCELLED');
    await page.goto(WEB + '/#plan?f=' + forecast.id);
    const input = page.getByLabel(PO + ' 바꿀 입고 수량');
    await expect(input).toHaveAttribute('placeholder', '10000');
    await expect(button('이 조건으로 다시 계산')).toBeDisabled();
    const original = await read('/plan-executions/' + base.id);
    expect(Number(original.input_snapshot.scheduled_receipts[0].open_qty)).toBe(10000);
    return { current_revision: ledger.items[0].revision, current_state: ledger.items[0].state, parent_open_qty: '10000' };
  });
  const children = await record('07 receipt What-if 5,000 and 0, preview, compare, store', async () => {
    const values = [];
    for (const [value, expected] of [['5000', 87100], ['0', 82100]]) {
      const input = page.getByLabel(PO + ' 바꿀 입고 수량');
      await input.fill(value);
      const { body } = await click(button('이 조건으로 다시 계산'), '/plans/what-if', 200);
      expect(body.persisted).toBe(false);
      expect(mrAvailable(body.result)).toEqual(Array(3).fill(expected));
      const { body: saved } = await click(button('바꾼 결과 저장'), '/plan-executions', 201);
      const child = saved.execution;
      expect(child.base_plan_execution_id).toBe(base.id);
      expect(child.input_snapshot.command.overrides['receipt_qty.' + PO]).toBe(value);
      expect(mrAvailable(child.result_snapshot)).toEqual(Array(3).fill(expected));
      values.push({ id: child.execution_id, quantity: value, available: expected });
      await picture('07-whatif-' + value);
    }
    const parent = await read('/plan-executions/' + base.id);
    expect(parent.input_digest).toBe(base.input_digest);
    expect(mrAvailable(parent.result_snapshot)).toEqual(Array(3).fill(92100));
    expect((await read('/scheduled-receipts?as_of_date=2026-12-31')).items[0].state).toBe('CANCELLED');
    return values;
  });
  await record('08 saved history, both children, parent, reload and dataset boundary', async () => {
    await page.goto(WEB + '/#history');
    await page.getByRole('row').filter({ hasText: '조건 변경' }).first().getByRole('button', { name: '자세히', exact: true }).click();
    await expect(page.getByRole('heading', { name: '계획 실행 상세', exact: true })).toBeVisible();
    await button('원래 계획 보기').click();
    await expect(page.getByRole('heading', { name: '계획 실행 상세', exact: true })).toBeVisible();
    await page.reload();
    await expect(page.getByText('이 계획이 쓴 승인 자료', { exact: true })).toBeVisible();
    await picture('08-history');
    expect((await read('/plan-executions')).total).toBe(3);
    await read('/plan-executions/' + base.id, 'TISSUE-LEGACY', 404);
    return { parent: base.id, children };
  });
  await record('09 real browser offline warning', async () => {
    await context.setOffline(true);
    try {
      await button('서버 상태와 데이터셋 목록 다시 읽기').click();
      await expect(page.getByText('서버가 꺼져 있음', { exact: true })).toBeVisible();
      await picture('09-offline');
    } finally {
      await context.setOffline(false);
    }
  });
  assert.deepEqual(pageErrors, []);
} finally {
  if (steps.some((step) => !step.passed)) {
    await picture('failure').catch(() => undefined);
  }
  await browser.close();
}
