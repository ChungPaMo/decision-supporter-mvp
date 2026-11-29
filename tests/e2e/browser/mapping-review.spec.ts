import path from 'node:path';
import { existsSync, readFileSync } from 'node:fs';
import { expect, test } from '@playwright/test';
import type { Locator } from '@playwright/test';

test('frozen inbox BOM shows detected ranges before a user confirms and maps a table', async ({ page }) => {
  const name = 'BOM_v2.xlsx';
  const source = path.resolve('../modules/file_classifier/samples/inbox', name);
  const writes: string[] = [];
  page.on('request', request => {
    if (request.method() === 'POST' && new URL(request.url()).pathname.startsWith('/batches')) writes.push(request.url());
  });
  const responseFor = (route: string) => page.waitForResponse(response =>
    new URL(response.url()).pathname === route && response.request().method() === 'POST');

  await page.goto('/#ingest');
  await page.locator('input[type=file]').first().setInputFiles(source);
  const classification = responseFor('/classifications/file');
  await page.getByRole('button', { name: /분류하기$/ }).click();
  expect((await classification).status()).toBe(200);
  const manual = page.getByLabel(`${name}의 자료 종류`, { exact: true });
  const placed = page.getByRole('row').filter({ hasText: '제품 구성표' }).getByText(name, { exact: true });
  await expect(placed.or(manual)).toBeVisible();
  if (await manual.isVisible()) await manual.selectOption('bom');
  await page.getByRole('group', { name: '등록 진행' }).getByRole('button', { name: '제품 구성표', exact: true }).click();
  await page.getByRole('group', { name: '등록 진행' }).screenshot({ path: '../.artifacts/midterm-inbox-01-classified.png' });

  await page.getByRole('button', { name: '시트·표 범위 선택' }).click();
  await page.getByLabel('시트', { exact: true }).selectOption('Report');
  const detected = page.getByRole('group', { name: '탐지한 표 후보' });
  await expect(detected.getByRole('button')).toHaveCount(3);
  await detected.screenshot({ path: '../.artifacts/midterm-corpus-table-candidates.png' });
  await detected.getByRole('button', { name: /헤더 4행.*5~16행/ }).click();
  await expect(page.getByLabel('헤더 행', { exact: true })).toHaveValue('4');
  await expect(page.getByLabel('데이터 끝 행', { exact: true })).toHaveValue('16');
  await expect(page.getByText(/적용한 범위:/)).toHaveCount(0);
  await page.getByLabel('데이터 끝 행', { exact: true }).fill('9');
  await page.getByRole('button', { name: '이 범위 적용' }).click();
  await expect(page.getByText(/적용한 범위:.*Report/)).toBeVisible();
  await page.getByRole('group', { name: `${name} 표 범위 선택` }).getByText(/적용한 범위/)
    .screenshot({ path: '../.artifacts/midterm-inbox-02-range.png' });
  const panel = page.getByRole('region', { name: '컬럼 분석과 매핑 후보' });
  const preview = responseFor('/ingest/classified-mapping');
  await panel.getByRole('button', { name: '컬럼 후보 보기' }).click();
  const initial = await preview;
  expect(initial.status()).toBe(200);
  const { mapping } = await initial.json();
  expect(mapping.table_selection.header_row).toBe(4);
  expect(mapping).toMatchObject({ persisted: false, auto_approve: false });
  const external = responseFor('/ingest/mapping-suggestions');
  await panel.getByRole('button', { name: '동의하고 합성 파일 AI 검토' }).click();
  const reviewed = await external;
  expect(reviewed.status()).toBe(200);
  expect((await reviewed.json()).ai_review).toMatchObject({ status: 'BLOCKED', issue: 'FUSION_SCOPE_UNAVAILABLE' });
  await expect(panel.getByText(/FUSION_SCOPE_UNAVAILABLE/)).toBeVisible();
  await panel.screenshot({ path: '../.artifacts/midterm-inbox-03-review.png' });
  await panel.getByLabel('Component number 열의 표준 필드', { exact: true }).selectOption('component_id');
  const update = responseFor('/ingest/mapping-suggestions');
  await panel.getByRole('button', { name: '선택한 열로 다시 확인' }).click();
  const revised = await update;
  expect(revised.status()).toBe(200);
  expect((await revised.json()).sheets[0].existing_mapping.component_id).toBe(4);
  await expect(panel.getByText(/component_id ← 4번 열/)).toBeVisible();
  const validation = responseFor('/ingest/preview');
  await panel.getByRole('button', { name: '변환·검증 미리보기' }).click();
  const previewResult = await validation;
  expect(previewResult.status()).toBe(200);
  expect(await previewResult.json()).toMatchObject({ status: 'MAPPING_HOLD', table_selection: { header_row: 4 } });
  await expect(panel.getByRole('region', { name: '변환·검증 결과' }).getByText(/MAPPING_HOLD/)).toBeVisible();
  await panel.screenshot({ path: '../.artifacts/bom-mapping-review.png' });
  expect(writes).toEqual([]);
  const register = responseFor('/batches');
  await page.getByRole('button', { name: '선택 범위 등록', exact: true }).last().click();
  const blocked = await register;
  expect(blocked.status()).toBe(501);
  expect((await blocked.json()).detail.code).toBe('PERSISTENCE_DISABLED');
  expect(blocked.request().headers()['content-type']).toContain('multipart/form-data');
  await expect(page.getByText(/PERSISTENCE_DISABLED/).last()).toBeVisible();
  await page.getByText(/PERSISTENCE_DISABLED/).last().screenshot({ path: '../.artifacts/midterm-inbox-04-db-disabled.png' });
  expect(writes).toHaveLength(1);
});

test('inbox inventory and order ledger stay on hold when required business values are absent', async ({ page }) => {
  const inbox = path.resolve('../modules/file_classifier/samples/inbox');
  const responseFor = (route: string) => page.waitForResponse(response =>
    new URL(response.url()).pathname === route && response.request().method() === 'POST');
  const range = async (picker: Locator, sheet: string, header: string, start: string, end: string, last: string) => {
    await picker.getByRole('button', { name: '시트·표 범위 선택' }).click();
    const sheets = picker.getByRole('combobox', { name: '시트', exact: true });
    await expect(sheets.getByRole('option', { name: new RegExp(`^${sheet} ·`) })).toHaveCount(1);
    await sheets.selectOption({ value: sheet }, { timeout: 5000 });
    for (const [label, value] of Object.entries({ '헤더 행': header, '데이터 시작 행': start, '데이터 끝 행': end,
                                               '첫 열 번호': '1', '끝 열 번호': last })) {
      await picker.getByLabel(label, { exact: true }).fill(value, { timeout: 5000 });
    }
    await picker.getByRole('button', { name: '이 범위 적용' }).click();
  };

  await page.goto('/#ingest');
  const inventory = 'download (25).xlsx';
  await page.locator('input[type=file]').first().setInputFiles(path.join(inbox, inventory));
  const document = responseFor('/classifications/documents');
  await page.getByRole('button', { name: /분류하기$/ }).click();
  expect((await document).status()).toBe(200);
  await page.getByLabel(`${inventory}의 자료 종류`, { exact: true }).selectOption('inventory');
  await page.getByRole('group', { name: '등록 진행' }).getByRole('button', { name: '재고 현황', exact: true }).click();
  await range(page.getByRole('group', { name: `${inventory} 표 범위 선택` }), '조회결과', '6', '7', '10', '9');
  const stock = responseFor('/ingest/preview');
  await page.getByRole('button', { name: '변환·검증 미리보기' }).click();
  const stockResponse = await stock;
  expect(stockResponse.status()).toBe(200);
  const stockPreview = await stockResponse.json();
  expect(stockPreview.status).toBe('MAPPING_HOLD');
  expect(stockPreview.sheets[0].holds.map((hold: { field: string }) => hold.field)).toContain('as_of_date');
  await page.getByRole('region', { name: '변환·검증 결과' }).screenshot({ path: '../.artifacts/midterm-inbox-05-stock-hold.png' });

  const sales = 'data.xlsx';
  await page.locator('input[type=file]').first().setInputFiles(path.join(inbox, sales));
  const salesDoc = responseFor('/classifications/documents');
  await page.getByRole('button', { name: /분류하기$/ }).click();
  expect((await salesDoc).status()).toBe(200);
  const salesSection = page.locator('section').filter({ has: page.getByRole('heading', { name: '판매 원장으로 월별 수요 만들기' }) });
  await salesSection.getByRole('button', { name: '열기', exact: true }).click();
  const salesPanel = page.getByRole('region', { name: '판매 원장 변환' });
  await salesPanel.getByLabel('판매 원장 파일 (CSV/XLSX)', { exact: true }).setInputFiles(path.join(inbox, sales));
  await salesPanel.getByText('1번 파일 data.xlsx — 표 범위 선택 (선택 사항)', { exact: true }).click();
  await range(salesPanel.getByRole('group', { name: '1번 파일 표 범위 선택' }), 'Report', '5', '6', '9', '11');
  for (const [label, value] of Object.entries({ '주문일 열': '수주일자', '제품 코드 열': '품번', '주문번호 열': '수주번호' })) {
    await salesPanel.getByLabel(label, { exact: true }).fill(value);
  }
  const transform = responseFor('/ingest/transform-preview');
  await salesPanel.getByRole('button', { name: '변환 미리보기', exact: true }).click();
  const salesResponse = await transform;
  expect(salesResponse.status()).toBe(422);
  expect((await salesResponse.json()).detail.code).toBe('TRANSFORM_MAPPING_HOLD');
  await expect(salesPanel.getByText(/필수 열 ‘단위’이 없거나/)).toBeVisible();
  await salesPanel.getByText(/TRANSFORM_MAPPING_HOLD/).screenshot({ path: '../.artifacts/midterm-inbox-06-sales-hold.png' });
});

test('existing project sales ledger reaches a validated monthly demand preview', async ({ page }) => {
  const relative = 'raw/transactions/판매현황_2026.csv';
  const ledger = path.resolve('../.artifacts/ingestion-e2e-dataset', relative);
  test.skip(!existsSync(ledger), 'Existing project source archive is required.');
  await page.goto('/#ingest');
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
