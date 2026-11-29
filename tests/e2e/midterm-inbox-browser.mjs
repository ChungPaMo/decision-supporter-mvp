import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import fs from 'node:fs/promises';
import path from 'node:path';
import { createRequire } from 'node:module';

const require = createRequire(path.resolve('frontend/package.json'));
const { chromium, expect } = require('@playwright/test');
const [output, support = '.artifacts/ingestion-e2e-dataset'] = process.argv.slice(2);
const web = 'http://127.0.0.1:5173';
const api = 'http://127.0.0.1:8000';
const dataset = 'CHUNGPAMO-2027';
const inbox = 'modules/file_classifier/samples/inbox';
const browser = await chromium.launch({ channel: 'msedge', headless: true });
const page = await browser.newPage({ viewport: { width: 1440, height: 1000 }, reducedMotion: 'reduce' });
page.setDefaultTimeout(12000);
const events = [], steps = [], errors = [];
await fs.mkdir(output, { recursive: true });
page.on('pageerror', (error) => errors.push(error.message));
page.on('response', (response) => {
  const url = new URL(response.url());
  if (url.origin === api) events.push({ path: url.pathname, method: response.request().method(), status: response.status() });
});

const button = (name, base = page) => base.getByRole('button', { name, exact: typeof name === 'string' });
const panel = (name) => page.locator('section.panel').filter({ has: page.getByRole('heading', { name, exact: true }) });
const step = (name) => button(name, page.getByRole('group', { name: '등록 진행' }));
const waitPost = (route) => page.waitForResponse((r) => new URL(r.url()).pathname === route && r.request().method() === 'POST', { timeout: 70000 });
const post = async (locator, route, status) => {
  const pending = waitPost(route);
  await locator.click();
  const response = await pending;
  const body = await response.json();
  assert.equal(response.status(), status, JSON.stringify(body).slice(0, 1500));
  return body;
};
const sha = async (file) => createHash('sha256').update(await fs.readFile(file)).digest('hex');
const photo = (name) => page.screenshot({ path: path.join(output, name + '.png'), fullPage: true, animations: 'disabled' });
async function read(route) {
  const url = new URL(route, api);
  url.searchParams.set('dataset_id', dataset);
  const response = await page.request.get(url.href);
  assert.equal(response.status(), 200, route);
  return response.json();
}
async function record(name, action) {
  try {
    const result = await action();
    steps.push({ name, passed: true, result });
    console.log(name + ' passed');
    return result;
  } catch (error) {
    steps.push({ name, passed: false, error: String(error) });
    await photo('failure').catch(() => {});
    throw error;
  } finally {
    await fs.writeFile(path.join(output, 'browser-steps.json'), JSON.stringify(steps, null, 2));
    await fs.writeFile(path.join(output, 'browser-http.json'), JSON.stringify(events, null, 2));
  }
}
async function classify(files) {
  await page.locator('input[type=file]').first().setInputFiles(files);
  const first = waitPost('/classifications/file');
  await button(/^\d+개 분류하기$/).click();
  assert.equal((await first).status(), 200);
  await expect(page.getByText(`파일 ${files.length}개를 분류해 아래 등록 순서에 넣었습니다.`, { exact: true })).toBeVisible({ timeout: 60000 });
}
async function place(filename, slot) {
  const select = page.getByLabel(filename + '의 자료 종류', { exact: true });
  if (await select.count()) await select.selectOption(slot);
}
async function range(sheet, header, start, end, picker = page, lastCol) {
  await post(button('시트·표 범위 선택', picker), '/ingest/xlsx-layout', 200);
  const pending = waitPost('/ingest/xlsx-layout');
  await picker.getByLabel('시트', { exact: true }).selectOption(sheet);
  const layout = await (await pending).json();
  if (lastCol) {
    await picker.getByLabel('헤더 행', { exact: true }).fill(String(header));
    await picker.getByLabel('첫 열 번호', { exact: true }).fill('1');
    await picker.getByLabel('끝 열 번호', { exact: true }).fill(String(lastCol));
  } else {
    assert.ok(layout.table_candidates.some((entry) => entry.header_row === header));
    await button(new RegExp(`헤더 ${header}행`), picker.getByRole('group', { name: '탐지한 표 후보' })).click();
  }
  await picker.getByLabel('데이터 끝 행', { exact: true }).fill(String(end));
  await picker.getByLabel('데이터 시작 행', { exact: true }).fill(String(start));
  await button('이 범위 적용', picker).click();
  return layout.table_candidates.length;
}
const assist = page.getByRole('region', { name: '컬럼 분석과 매핑 후보' });
const column = (label) => assist.getByLabel(label + ' 열의 표준 필드', { exact: true });
async function available(field, sourceLabel) {
  return await column(sourceLabel).locator(`option[value="${field}"]`).count() > 0;
}
const approve = (locator, id) => post(button('승인', locator), '/batches/' + id + '/approve', 200);
const totals = (plans) => plans.map((plan) => ({ id: plan.plan_id, feasibility: plan.feasibility,
  production: plan.production.reduce((sum, line) => sum + Number(line.production_qty), 0) }));
const existing = async (file) => {
  const sourceSha = await sha(file);
  return (await read('/batches')).items.find((batch) => batch.file.sha256 === sourceSha);
};

try {
  await page.goto(web + '/#ingest');
  await page.getByLabel('데이터셋', { exact: true }).selectOption(dataset);
  await record('01 original BOM classification, table detection, mapping and HOLD', async () => {
    const file = path.join(inbox, 'BOM_v2.xlsx');
    const prior = await existing(file);
    if (prior) return { resumed: true, batch_id: prior.batch_id, status: prior.status };
    await classify([file]);
    assert.equal(await page.getByLabel(path.basename(file) + '의 자료 종류', { exact: true }).count(), 0);
    await step('제품 구성표').click();
    await photo('01-classification');
    const candidates = await range('Report', 4, 5, 9);
    await photo('02-detected-range');
    const mapping = (await post(button('동의하고 합성 파일 AI 검토', assist), '/ingest/classified-mapping', 200)).mapping;
    assert.equal(mapping.table_selection.source_sha256, await sha(file));
    assert.equal(mapping.sheets[0].status, 'HOLD');
    if (process.env.MIDTERM_EXPECT_SOLAR === '1') {
      assert.ok(['REVIEW', 'HOLD'].includes(mapping.ai_review?.status), JSON.stringify(mapping.ai_review));
      assert.ok(mapping.ai_review.models.length);
      const supported = mapping.sheets[0].suggestions.flatMap(column => column.suggestions
        .filter(candidate => candidate.method === 'EVIDENCE_FUSION_V1' && candidate.evidence.some(reason => reason.startsWith('SOLAR_')))
        .map(candidate => ({ column, candidate })));
      for (const column of mapping.sheets[0].suggestions) {
        if (/^(Level|Item|ICt|Comp\. Qty \(CUn\)|Object description|Asm)$/.test(column.source_column)) {
          assert.equal(column.suggestions.length, 0, column.source_column);
          assert.ok(column.unresolved_reasons.length);
        }
      }
      if (mapping.ai_review.status === 'REVIEW') assert.ok(supported.length, 'No fused recommendation carried Solar evidence');
      else await expect(assist.getByText(/외부 AI 검토 후에도/)).toBeVisible();
      for (const { column, candidate } of supported) {
        const row = assist.getByRole('row').filter({ has: page.getByLabel(column.source_column + ' 열의 표준 필드', { exact: true }) });
        await expect(row).toContainText('최종 추천');
        await expect(row).toContainText(candidate.target_field + ' · EVIDENCE_FUSION_V1');
        await expect(row).toContainText(candidate.evidence.find(reason => reason.startsWith('SOLAR_')));
      }
    }
    if (await available('component_id', 'Component number')) await column('Component number').selectOption('component_id');
    await photo('03-mapping');
    const preview = await post(button('변환·검증 미리보기', assist), '/ingest/preview', 200);
    assert.equal(preview.status, 'MAPPING_HOLD');
    const batch = await post(button('선택 범위 등록', panel('제품 구성표')), '/batches', 201);
    assert.equal(batch.status, 'MAPPING_HOLD');
    const stored = await read('/batches/' + batch.batch_id);
    assert.equal(stored.file.sha256, mapping.table_selection.source_sha256);
    assert.deepEqual(stored.validation.table_selection, mapping.table_selection);
    assert.equal(stored.settings.column_overrides.component_id, 'Component number');
    await expect(button('승인', panel('제품 구성표'))).toHaveCount(0);
    await photo('04-original-bom-hold');
    await button('결과 비우기').click();
    return { file: path.basename(file), original_sha256: await sha(file), candidates, batch_id: batch.batch_id,
      status: batch.status, ai_review: mapping.ai_review ?? null, holds: preview.sheets[0].holds };
  });
  const originalProduct = await record('02 original ERP row, correction, validation and PostgreSQL approval', async () => {
    const file = path.join(inbox, 'ERP_2027-01.xlsx');
    const product = panel('제품 목록');
    const prior = await existing(file);
    if (prior?.status === 'APPROVED') return { resumed: true, batch_id: prior.batch_id, status: prior.status };
    await classify([file]);
    assert.equal(await page.getByLabel(path.basename(file) + '의 자료 종류', { exact: true }).count(), 0);
    await step('제품 목록').click();
    let batch = prior;
    if (!batch) {
      const full = await post(button('변환·검증 미리보기', assist), '/ingest/preview', 200);
      assert.equal(full.file.meta.conversion.workflow, 'mixed');
      const groups = full.file.meta.conversion.groups;
      assert.ok(groups.product > 0 && groups.material > 0);
      assert.equal(groups.product + groups.material, full.file.meta.conversion.source_rows);
      await range('조회결과', 7, 16, 16);
      const mapping = (await post(button('컬럼 후보 보기', assist), '/ingest/classified-mapping', 200)).mapping;
      assert.equal(mapping.table_selection.source_sha256, await sha(file));
      if (await available('base_unit', '재고단위')) {
        await column('재고단위').selectOption('base_unit');
        await post(button('선택한 열로 다시 확인', assist), '/ingest/mapping-suggestions', 200);
      }
      const preview = await post(button('변환·검증 미리보기', assist), '/ingest/preview', 200);
      assert.ok(['MAPPING_HOLD', 'READY_FOR_APPROVAL'].includes(preview.status));
      await photo('05-original-erp-review');
      batch = await post(button('선택 범위 등록', product), '/batches', 201);
    }
    if (batch.status === 'MAPPING_HOLD') {
      await product.getByPlaceholder('원본의 열 이름 또는 열 문자 (예: B)').first().fill('F');
      batch = await post(button('다시 검증', product), '/batches/' + batch.batch_id + '/revalidate', 200);
      assert.equal(batch.settings.column_overrides.base_unit, 'F');
    }
    assert.equal(batch.status, 'READY_FOR_APPROVAL', JSON.stringify(batch.validation).slice(0, 2000));
    assert.equal((await read('/products?product_id=CP-R3-3012')).total, 0);
    await photo('06-original-erp-ready');
    const approved = await approve(product, batch.batch_id);
    assert.equal(approved.status, 'APPROVED');
    const approvedProducts = await read('/products?product_id=CP-R3-3012');
    assert.equal(approvedProducts.total, 1);
    await photo('07-original-erp-approved');
    await button('결과 비우기').click();
    return { file: path.basename(file), original_sha256: await sha(file), batch_id: batch.batch_id,
      status: approved.status, product_id: 'CP-R3-3012', source_row: 16 };
  });
  await record('02b original inventory and sales preserve business HOLD', async () => {
    const inventory = 'download (25).xlsx';
    await classify([path.join(inbox, inventory)]);
    await place(inventory, 'inventory');
    await step('재고 현황').click();
    await range('조회결과', 6, 7, 10, page, 9);
    const stock = await post(button('변환·검증 미리보기', assist), '/ingest/preview', 200);
    assert.equal(stock.status, 'MAPPING_HOLD');
    assert.ok(stock.sheets[0].holds.some((hold) => hold.field === 'as_of_date'));
    await photo('07b-original-inventory-hold');
    await button('결과 비우기').click();

    const salesFile = path.join(inbox, 'data.xlsx');
    await classify([salesFile]);
    await place(path.basename(salesFile), 'monthly_demand');
    await step('월별 수요').click();
    await range('Report', 5, 6, 9, undefined, 11);
    const mapped = (await post(button('컬럼 후보 보기', assist), '/ingest/classified-mapping', 200)).mapping;
    assert.ok(mapped.sheets[0].suggestions.some(column => column.unresolved_reasons.some(reason => reason.startsWith('TRANSFORM_SALES_LEDGER:'))));
    await button('선택 범위로 판매 원장 변환 검토', assist).click();
    const salesContainer = panel('판매 원장으로 월별 수요 만들기');
    const sales = page.getByRole('region', { name: '판매 원장 변환' });
    await expect(sales.getByText(/선택한 원본과 표 범위를 가져왔습니다/)).toBeVisible();
    for (const [label, value] of Object.entries({ '주문일 열': '수주일자', '제품 코드 열': '품번', '주문번호 열': '수주번호' })) {
      await sales.getByLabel(label, { exact: true }).fill(value);
    }
    const transformed = await post(button('변환 미리보기', sales), '/ingest/transform-preview', 422);
    assert.equal(transformed.detail.code, 'TRANSFORM_MAPPING_HOLD');
    await expect(sales.getByText(/필수 열 ‘단위’이 없거나/)).toBeVisible();
    await photo('07c-original-sales-hold');
    await button('접기', salesContainer).click();
    await button('결과 비우기').click();
    return { inventory, stock_holds: stock.sheets[0].holds, sales: path.basename(salesFile), sales_hold: transformed.detail };
  });
  const approved = await record('03 existing planning master and constraints approved in UI', async () => {
    const uploads = [
      ['01_products.csv', 'product'], ['02_materials.csv', 'material'], ['03_bom.csv', 'bom'],
      ['04_inventory.csv', 'inventory'], ['06_capacity_resources.csv', 'capacity.resources'],
      ['07_capacity_quantity_limits.csv', 'capacity.quantity_limits'], ['08_capacity_hours_budgets.csv', 'capacity.hours_budgets'],
      ['09_routing_steps.csv', 'routing'],
    ];
    const existingRows = await read('/batches');
    const pending = uploads.filter(([file]) => !existingRows.items.some((b) => b.file.name === file && b.status === 'APPROVED'));
    if (pending.length) {
      await classify(pending.map(([file]) => path.join(support, 'upload', file)));
      for (const [file, slot] of pending) await place(file, slot);
      await photo('08-support-classification');
      await button(/문제없는 .*개 모두 승인/).click();
      await expect(page.getByText(`${pending.length}개 파일을 승인했습니다.`, { exact: true })).toBeVisible({ timeout: 90000 });
    }
    const rows = (await read('/batches')).items;
    const relevant = [];
    for (const [file] of uploads) {
      const batch = rows.find((b) => b.file.name === file);
      assert.equal(batch?.status, 'APPROVED', file);
      assert.equal(batch.file.sha256, await sha(path.join(support, 'upload', file)));
      relevant.push({ name: file, id: batch.batch_id, sha: batch.file.sha256 });
    }
    await photo('09-support-approved');
    return relevant;
  });
  const demand = await record('04 existing sales converted, checked and approved in UI', async () => {
    const prior = (await read('/ingest/transformations')).items[0];
    if (prior?.batch_status === 'APPROVED') {
      const batch = await read('/batches/' + prior.batch_id);
      return { resumed: true, id: batch.batch_id, sha: batch.file.sha256 };
    }
    const clearClassification = button('결과 비우기');
    if (await clearClassification.count()) await clearClassification.click();
    const competingUpload = path.join(support, 'upload', '05_monthly_demand.csv');
    await classify([competingUpload]);
    await place(path.basename(competingUpload), 'monthly_demand');
    await button('열기', panel('판매 원장으로 월별 수요 만들기')).click();
    const sales = page.getByRole('region', { name: '판매 원장 변환' });
    const source = Array.from({ length: 5 }, (_, i) => path.join(support, 'raw', 'transactions', `판매현황_${2022 + i}.csv`));
    await sales.getByLabel('판매 원장 파일 (CSV/XLSX)', { exact: true }).setInputFiles(source);
    await sales.getByLabel(/위 열 지정과 변환 정책을 확인/).check();
    const preview = await post(button('변환 미리보기', sales), '/ingest/transform-preview', 200);
    assert.equal(preview.status, 'TRANSFORMED_PREVIEW');
    assert.equal(preview.counts.source_rows, 86214);
    assert.equal(preview.counts.monthly_demand_rows, 498);
    assert.equal(preview.counts.error_rows, 0);
    await photo('10-sales-transform');
    await sales.getByLabel('출처 설명', { exact: true }).fill('CHUNGPAMO-2027 SHA manifest sales ledger 2022–2026');
    const saved = await post(button('변환 이력 저장 · 배치 생성', sales), '/ingest/transformations', prior ? 200 : 201);
    assert.equal(saved.batch_status, 'READY_FOR_APPROVAL');
    assert.equal(saved.input_digest, preview.input_digest);
    await button('배치 검토', sales).click();
    await expect(button('승인', panel('월별 수요'))).toBeEnabled();
    const batch = await approve(panel('월별 수요'), saved.batch_id);
    assert.equal(batch.status, 'APPROVED');
    assert.equal(await existing(competingUpload), undefined);
    assert.equal((await read('/demand/monthly')).total, 498);
    await photo('11-demand-approved');
    return { id: batch.batch_id, sha: batch.file.sha256, transformation_id: saved.transformation_id, counts: preview.counts };
  });
  const forecast = await record('05 forecast from approved converted demand', async () => {
    await page.goto(web + '/#forecast');
    await page.getByLabel('언제까지의 자료로 예측할까요 (월말)').fill('2026-12-31');
    await page.getByLabel('몇 달을 예측할까요').selectOption('3');
    const history = await read('/forecasts');
    const { execution } = await post(button('예측 실행'), '/forecasts', history.total ? 200 : 201);
    assert.equal(execution.status, 'OK');
    assert.equal(execution.result.forecasts.length, 27);
    assert.equal(execution.input_row_count, 498);
    expect(execution.input_batches).toEqual([expect.objectContaining({ batch_id: demand.id, source_sha256: demand.sha })]);
    await photo('12-forecast');
    await button('이 예측으로 계획 세우기').click();
    await expect(page).toHaveURL(new RegExp(execution.execution_id));
    return { id: execution.execution_id, forecasts: execution.result.forecasts.length, input_rows: execution.input_row_count };
  });
  const base = await record('06 three plans compared and saved from approved data', async () => {
    await page.getByLabel('계획 기간').selectOption('3');
    const preview = await post(button('미리보기'), '/plans', 200);
    assert.equal(preview.result.plans.length, 3);
    const { execution } = await post(button('계획 계산하기'), '/plan-executions', 201);
    assert.equal(execution.input_snapshot.command.forecast_execution_id, forecast.id);
    assert.equal(execution.input_snapshot.forecast_rows.length, 27);
    const sources = execution.input_snapshot.approved_inputs.sources;
    assert.ok(sources.some((source) => source.entity === 'inventory'));
    assert.ok(sources.some(source => source.batch_id === originalProduct.batch_id && source.entity === 'product'),
      'Approved original product must reach the persisted planning input');
    const approvedIds = new Map(approved.map((batch) => [batch.id, batch.sha]));
    for (const source of sources) {
      if (approvedIds.has(source.batch_id)) assert.equal(source.source_sha256, approvedIds.get(source.batch_id));
    }
    await expect(page.getByRole('group', { name: '세 안' }).getByRole('button')).toHaveCount(3);
    await photo('13-plan-comparison');
    return { id: execution.execution_id, plans: totals(execution.result_snapshot.plans) };
  });
  await record('07 compare and save demand What-if, reopen persisted history', async () => {
    await page.getByRole('slider').fill('1.2');
    const preview = await post(button('이 조건으로 다시 계산'), '/plans/what-if', 200);
    assert.equal(preview.persisted, false);
    await expect(button('바꾼 결과', page.getByRole('group', { name: '볼 결과' }))).toBeVisible();
    const displayedMultiplier = page.getByText('왼쪽 화면이 바꾼 결과를 보여 줍니다: 수요 ×1.20', { exact: true });
    await page.getByRole('slider').fill('1.3');
    await expect(displayedMultiplier).toBeVisible();
    await expect(button('바꾼 결과 저장')).toBeDisabled();
    await page.getByRole('slider').fill('1.2');
    await expect(page.getByRole('group', { name: '세 안' }).locator('.total')).toHaveText(
      totals(preview.result.plans).map((p) => p.production.toLocaleString('en-US') + ' EA'),
    );
    await photo('14-what-if-comparison');
    const { execution } = await post(button('바꾼 결과 저장'), '/plan-executions', 201);
    assert.notEqual(execution.execution_id, base.id);
    const original = await read('/plan-executions/' + base.id);
    assert.deepEqual(totals(original.result_snapshot.plans), base.plans);
    await button('기록에서 보기').click();
    await expect(page).toHaveURL(new RegExp(execution.execution_id));
    await photo('15-what-if-history');
    assert.deepEqual(errors, []);
    return { parent: base.id, child: execution.execution_id, demand_multiplier: 1.2, plans: totals(execution.result_snapshot.plans) };
  });
} finally {
  await browser.close();
}
