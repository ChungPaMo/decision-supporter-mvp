import path from 'node:path';
import { existsSync, readFileSync } from 'node:fs';
import { expect, test } from '@playwright/test';

async function match(page: import('@playwright/test').Page, names: string[]) {
  await page.goto('/#ingest');
  await page.locator('input[type=file]').first().setInputFiles(names.map(name =>
    path.resolve('../modules/file_classifier/samples/inbox',name)));
  await page.getByRole('button',{name:/분류하기$/}).click();
  await page.getByRole('button',{name:'매핑 진행하기',exact:true}).click();
  const results = page.getByRole('region',{name:'DB 매칭 결과'});
  await expect(results).toBeVisible();
  return results;
}

test('updates a held BOM automatically after a manual assignment without writing', async ({page}) => {
  const writeCount: string[] = [];
  page.on('request',request => {
    if (request.method()==='POST' && new URL(request.url()).pathname.startsWith('/batches')) writeCount.push(request.url());
  });
  const results = await match(page,['BOM_v2.xlsx']);
  const file = results.locator('details.mapping-file').filter({hasText:'BOM_v2.xlsx'});
  await file.locator('summary').click();
  await file.getByRole('button',{name:/제품 구성표/}).first().click();
  const editor = results.locator('.mapping-editor');
  const column = editor.getByLabel('Component number 열의 표준 필드',{exact:true});
  await expect(column).toBeVisible();
  const replay = page.waitForResponse(response=>new URL(response.url()).pathname==='/ingest/db-match');
  await column.selectOption('component_id');
  const response = await replay;
  expect(response.status()).toBe(200);
  expect((await response.json()).results[0]).toMatchObject({status:'REVIEW',preview:{status:'MAPPING_HOLD'}});
  await expect(column).toHaveValue('component_id');
  await expect(editor.getByRole('button',{name:'변환·검증 미리보기',exact:true})).toHaveCount(0);
  expect(writeCount).toEqual([]);
});

test('the stock date can be supplied but does not hide other missing business information', async ({page}) => {
  const results = await match(page,['download (25).xlsx']);
  const file = results.locator('details.mapping-file').filter({hasText:'download (25).xlsx'});
  await file.locator('summary').click();
  await file.getByRole('button',{name:/재고 현황/}).first().click();
  const editor = results.locator('.mapping-editor');
  const field = editor.getByLabel('재고 기준일',{exact:true});
  await expect(field).toBeVisible();
  await field.fill('2027-01-31');
  const replay = page.waitForResponse(response=>new URL(response.url()).pathname==='/ingest/db-match');
  await field.blur();
  expect((await (await replay).json()).results[0].status).toBe('REVIEW');
  await expect(field).toHaveValue('2027-01-31');
});

test('existing project sales ledger reaches a validated monthly demand preview', async ({ page }) => {
  const relative = 'raw/transactions/판매현황_2026.csv';
  const ledger = path.resolve('../.artifacts/ingestion-e2e-dataset', relative);
  test.skip(!existsSync(ledger), 'Existing project source archive is required.');
  await page.goto('/#ingest');
  await page.getByRole('tab', {name:'DB 매칭', exact:true}).click();
  await page.locator('.intake-details > summary').click();
  const section = page.locator('section').filter({ has: page.getByRole('heading', { name: '판매 원장으로 월별 수요 만들기' }) });
  await section.getByRole('button', { name: '열기', exact: true }).click();
  const panel = page.getByRole('region', { name: '판매 원장 변환' });
  await panel.getByLabel('판매 원장 파일 (CSV/XLSX)', { exact: true }).setInputFiles(ledger);
  await panel.getByLabel('위 열 지정과 변환 정책을 확인했습니다.').check();
  const preview = page.waitForResponse(response => new URL(response.url()).pathname === '/ingest/transform-preview'
    && response.request().method() === 'POST');
  await panel.getByRole('button', { name: '변환 미리보기', exact: true }).click();
  const response = await preview;
  expect(response.status()).toBe(200);
  const result = await response.json();
  expect(result).toMatchObject({ status: 'TRANSFORMED_PREVIEW', issues_total: 0, persisted: false });
  const manifest = JSON.parse(readFileSync('../contracts/examples/ingestion_e2e_source_manifest.json', 'utf8'));
  expect(result.sources[0].sha256).toBe(manifest.files[relative]);
  expect(result.total).toBeGreaterThan(0);
  console.log(`Existing sales ledger: ${result.counts.source_rows} source rows, ${result.total} monthly demand rows`);
  await panel.getByRole('table', { name: /변환된 월별 수요/ }).screenshot({ path: '../.artifacts/midterm-inbox-07-sales-preview.png' });
});
