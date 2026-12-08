import {checkHelp} from './help-result-check.mjs';
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import fs from 'node:fs/promises';
import path from 'node:path';

function registrationDetails(page) {
  return page.locator('details.intake-details').filter({
    has: page.getByText('등록·승인 내역과 추가 자료', { exact: true }),
  });
}

export async function uploadSupport({ page, expect, support, read, shot, scope, originalCount = 200 }) {
  const button = (name, base = page) => base.getByRole('button', { name, exact: true });
  const uploads = ['01_products.csv', '02_materials.csv', '03_bom.csv', '04_inventory.csv',
    '06_capacity_resources.csv', '07_capacity_quantity_limits.csv', '08_capacity_hours_budgets.csv', '09_routing_steps.csv'];
  const manifest = JSON.parse(await fs.readFile('contracts/examples/ingestion_e2e_source_manifest.json', 'utf8'));
  const docs = page.getByRole('region', { name: '문서 종류 분류 결과' });
  const results = page.getByRole('region', { name: 'DB 매칭 결과' });
  const details = registrationDetails(page);
  const approved = [];
  await page.getByRole('tab', { name: '문서 분류', exact: true }).click();
  await expect(docs.locator('tbody tr')).toHaveCount(originalCount);
  for (const [files, total] of [[uploads.slice(0, 2), originalCount+2], [uploads.slice(2, 5), originalCount+5], [uploads.slice(5), originalCount+8]]) {
    await page.getByRole('tab', { name: '문서 분류', exact: true }).click();
    assert.equal(await page.evaluate(() => sessionStorage.getItem('chungpamo.upload-workspace.v1')), scope);
    await page.locator('input[type=file]').first().setInputFiles(files.map(file => path.join(support, 'upload', file)));
    await button(`${files.length}개 분류하기`).click();
    await expect(docs.locator('tbody tr')).toHaveCount(total);
    await button('매핑 진행하기').click();
    await expect(results.getByText(new RegExp(`${total}개 파일 · 탐지`))).toBeVisible({ timeout: 120000 });
    if (!(await details.evaluate(element => element.open))) await details.locator(':scope > summary').click();
    for (const file of files) {
      const digest = createHash('sha256').update(await fs.readFile(path.join(support, 'upload', file))).digest('hex');
      assert.equal(digest, manifest.files[`upload/${file}`], file);
      const row = details.getByRole('row').filter({ has: page.getByText(file, { exact: true }) });
      await button('등록', row).click();
      await button('승인', row).click();
      await expect.poll(async () => (await read('/batches?limit=50')).items.find(batch => batch.file.sha256 === digest)?.status,
        { message: file }).toBe('APPROVED');
      approved.push((await read('/batches?limit=50')).items.find(batch => batch.file.sha256 === digest));
    }
  }
  await shot('09-support-approved', details);
  return approved;
}

export async function runSupport({ page, expect, web, support, read, shot, approved }) {
  const button = (name, base = page) => base.getByRole('button', { name, exact: typeof name === 'string' });
  const panel = name => page.locator('section.panel').filter({ has: page.getByRole('heading', { name, exact: true }) });
  const post = async (trigger, route, status) => {
    const pending = page.waitForResponse(r => new URL(r.url()).pathname === route && r.request().method() === 'POST',
      { timeout: 120000 });
    await trigger.click();
    const response = await pending;
    const value = await response.json();
    assert.equal(response.status(), status, JSON.stringify(value).slice(0, 600));
    return value;
  };
  const sha = async file => createHash('sha256').update(await fs.readFile(file)).digest('hex');
  const ledger = Array.from({ length: 5 }, (_, i) => path.join(support, 'raw', 'transactions', `판매현황_${2022 + i}.csv`));
  const manifest = JSON.parse(await fs.readFile('contracts/examples/ingestion_e2e_source_manifest.json', 'utf8'));
  for (const file of ledger) {
    assert.equal(await sha(file), manifest.files[`raw/transactions/${path.basename(file)}`]);
  }
  const gold = path.join(support, 'upload', '05_monthly_demand.csv');
  assert.equal(await sha(gold), manifest.files['upload/05_monthly_demand.csv']);

  await page.goto(web + '/#ingest');
  await page.getByRole('tab', { name: 'DB 매칭', exact: true }).click();
  const details = registrationDetails(page);
  if (!(await details.evaluate(element => element.open))) await details.locator(':scope > summary').click();
  const openSales = button('열기', panel('판매 원장으로 월별 수요 만들기'));
  if (await openSales.isVisible()) await openSales.click();
  const sales = page.getByRole('region', { name: '판매 원장 변환' });
  await sales.getByLabel('판매 원장 파일 (CSV/XLSX)', { exact: true }).setInputFiles(ledger);
  await sales.getByLabel(/위 열 지정과 변환 정책을 확인/).check();
  const transformed = await post(button('변환 미리보기', sales), '/ingest/transform-preview', 200);
  assert.deepEqual([transformed.counts.source_rows, transformed.counts.monthly_demand_rows, transformed.counts.error_rows],
    [86214, 498, 0]);
  await shot('10-sales-transform', sales);
  await sales.getByLabel('출처 설명', { exact: true }).fill('CHUNGPAMO-2027 manifest sales ledgers 2022–2026');
  const saved = await post(button('변환 이력 저장 · 배치 생성', sales), '/ingest/transformations', 201);
  assert.equal(saved.input_digest, transformed.input_digest);
  assert.equal((await read('/demand/monthly')).total, 0);
  await button('배치 검토', sales).click();
  await expect(button('승인', panel('월별 수요'))).toBeEnabled();
  const demand = await post(button('승인', panel('월별 수요')), `/batches/${saved.batch_id}/approve`, 200);
  assert.equal(demand.status, 'APPROVED');
  const demandRows = [];
  for (let offset = 0; offset < 498; offset += 200) {
    const reported = await read(`/demand/monthly?limit=200&offset=${offset}`);
    assert.equal(reported.total, 498);
    demandRows.push(...reported.items.map(row => [row.product_id, row.period, Number(row.demand_qty), row.unit]));
  }
  const goldRows = (await fs.readFile(gold, 'utf8')).trim().split(/\r?\n/).slice(1).map(line => {
    const [product, period, quantity, unit] = line.split(',');
    return [product, period, Number(quantity), unit];
  });
  assert.deepEqual(demandRows.sort(), goldRows.sort());
  await checkHelp(page,'approval',[demand.batch_id,'승인',demand.approved_record_count+'행']);
  await shot('11-demand-approved', panel('월별 수요'));

  await page.goto(web + '/#forecast');
  await page.getByLabel('언제까지의 자료로 예측할까요 (월말)').fill('2026-12-31');
  await page.getByLabel('몇 달을 예측할까요').selectOption('3');
  const forecast = (await post(button('예측 실행'), '/forecasts', 201)).execution;
  assert.equal(forecast.input_row_count, 498);
  assert.equal(forecast.result.forecasts.length, 27);
  expect(forecast.input_batches).toEqual([expect.objectContaining({ batch_id: demand.batch_id, source_sha256: demand.file.sha256 })]);
  const firstMonth=forecast.result.forecasts.map(r=>r.target_month).sort()[0];
  const median=forecast.result.forecasts.filter(r=>r.target_month===firstMonth).reduce((v,r)=>v+Number(r.p50),0);
  await checkHelp(page,'forecast',[forecast.execution_id,forecast.parameters.trained_until,firstMonth,median.toLocaleString('ko-KR',{maximumFractionDigits:3})+' EA','27행']);
  await shot('12-forecast');
  await button('이 예측으로 계획 세우기').click();
  await page.getByLabel('계획 기간').selectOption('3');
  const receipts = await read('/scheduled-receipts?as_of_date=2026-12-31');
  assert.equal(receipts.source_state, 'AVAILABLE');
  assert.equal(receipts.total, 0);
  const preview = await post(button('미리보기'), '/plans', 200);
  assert.equal(preview.result.plans.length, 3);
  const base = (await post(button('계획 계산하기'), '/plan-executions', 201)).execution;
  assert.equal(base.data_origin, 'REAL_ENGINE');
  assert.deepEqual(base.input_snapshot.scheduled_receipts, []);
  assert.equal(base.input_snapshot.command.forecast_execution_id, forecast.execution_id);
  const expectedInputs = new Map(approved.map(batch => [batch.batch_id, batch.file.sha256]));
  const linked = base.input_snapshot.approved_inputs.sources.filter(source => expectedInputs.has(source.batch_id));
  assert.ok(linked.some(source => source.entity === 'bom'));
  assert.ok(linked.some(source => source.entity === 'inventory'));
  assert.ok(linked.every(source => source.source_sha256 === expectedInputs.get(source.batch_id)));
  if (process.env.UPLOAD_E2E_HELP) {
    const pick=base.result_snapshot.plans[0];
    const shortage=base.result_snapshot.material_requirements.find(r=>r.plan_id===pick.plan_id && Number(r.shortage_qty)>0);
    await checkHelp(page,'base',[base.execution_id,base.target_month,({UNVERIFIED:'확인 필요',INFEASIBLE:'실행 불가',FEASIBLE:'실행 가능'})[pick.feasibility],...(shortage?[shortage.period,shortage.material_id,shortage.shortage_qty+' '+shortage.unit]:[])]);
  }
  await shot('13-plan-comparison');

  await page.getByRole('slider').fill('1.2');
  const alternative = await post(button('이 조건으로 다시 계산'), '/plans/what-if', 200);
  assert.equal(alternative.persisted, false);
  const child = (await post(button('바꾼 결과 저장'), '/plan-executions', 201)).execution;
  assert.equal(child.base_plan_execution_id, base.execution_id);
  if (process.env.UPLOAD_E2E_HELP) {
    const pick=child.result_snapshot.plans[0];
    const shortage=child.result_snapshot.material_requirements.find(r=>r.plan_id===pick.plan_id && Number(r.shortage_qty)>0);
    await checkHelp(page,'child',[child.execution_id,child.target_month,({UNVERIFIED:'확인 필요',INFEASIBLE:'실행 불가',FEASIBLE:'실행 가능'})[pick.feasibility],...(shortage?[shortage.period,shortage.material_id,shortage.shortage_qty+' '+shortage.unit]:[])]);
  }
  await shot('14-what-if');
  await button('기록에서 보기').click();
  await expect(page).toHaveURL(new RegExp(child.execution_id));
  const sourceBase = await read(`/plan-executions/${base.execution_id}`);
  assert.deepEqual(sourceBase.result_snapshot, base.result_snapshot);
  assert.equal((await read(`/plan-executions/${child.execution_id}`)).base_plan_execution_id, base.execution_id);
  await shot('15-plan-history');
  const summary = { approved: approved.length, sales_source_rows: transformed.counts.source_rows,
    demand: demandRows.length, forecast: forecast.result.forecasts.length,
    plans: preview.result.plans.length, saved: 2, engine: base.data_origin };
  console.log('Same-workspace support:', summary);
  return summary;
}
