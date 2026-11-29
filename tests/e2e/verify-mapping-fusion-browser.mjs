import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import path from 'node:path';

const require = createRequire(path.resolve('frontend/package.json'));
const { chromium, expect } = require('@playwright/test');
const web = 'http://127.0.0.1:5177';
const api = 'http://127.0.0.1:8027';
const scope = 'CHUNGPAMO-2027';
const book = path.resolve(process.argv[2]);
const samples = path.resolve('contracts/examples');
const browser = await chromium.launch({ channel: 'msedge', headless: true });

try {
  const page = await browser.newPage();
  page.setDefaultTimeout(12000);
  const errors = [];
  page.on('pageerror', (error) => errors.push(error.message));
  const responseFor = (route) => page.waitForResponse((response) =>
    new URL(response.url()).pathname === route && response.request().method() === 'POST');
  const post = async (route, button, status) => {
    const pending = responseFor(route);
    await button.click();
    const response = await pending;
    expect(response.status()).toBe(status);
    return response.json();
  };
  const requestGet = async (route, dataset = scope) => {
    const response = await page.request.get(`${api}${route}`, { params: { dataset_id: dataset } });
    expect(response.status()).toBe(200);
    return response.json();
  };
  const row = (label) => page.getByRole('row').filter({ has: page.getByText(label, { exact: true }) });
  const step = (label) => page.getByRole('group', { name: '등록 진행' }).getByRole('button', { name: label, exact: true });
  const assist = () => page.getByRole('region', { name: '컬럼 분석과 매핑 후보' });

  await page.goto(`${web}/#ingest`);
  await page.getByLabel('데이터셋', { exact: true }).selectOption(scope);
  expect((await requestGet('/batches')).total).toBe(0);

  const classifications = [];
  page.on('response', (res) => {
    if (new URL(res.url()).pathname === '/classifications/file' && res.request().method() === 'POST') {
      classifications.push(res.status());
    }
  });
  await page.locator('input[type=file]').first().setInputFiles([
    path.join(samples, 'sample_products.csv'), path.join(samples, 'sample_materials.csv'), book,
  ]);
  await page.getByRole('button', { name: /분류하기$/ }).click();
  await expect.poll(() => classifications).toEqual([200, 200, 200]);
  // Await each real placement. If inference holds, allow explicit user selection.
  for (const [name, label, slot] of [['sample_products.csv', '제품 목록', 'product'],
                                    ['sample_materials.csv', '자재 목록', 'material'],
                                    [path.basename(book), '재고 현황', 'inventory']]) {
    const named = row(label).getByText(name, { exact: true });
    const manual = page.getByLabel(`${name}의 자료 종류`, { exact: true });
    await expect(named.or(manual)).toBeVisible();
    if (await manual.isVisible()) await manual.selectOption(slot);
    await expect(named).toBeVisible();
  }
  console.log('EDGE upload and three live classification requests 200');

  for (const label of ['제품 목록', '자재 목록']) {
    const batch = await post('/batches', row(label).getByRole('button', { name: '등록', exact: true }), 201);
    expect(batch.status).toBe('READY_FOR_APPROVAL');
    const approved = await post(`/batches/${batch.batch_id}/approve`,
      row(label).getByRole('button', { name: '승인', exact: true }), 200);
    expect(approved.status).toBe('APPROVED');
  }
  await step('재고 현황').click();
  await post('/ingest/xlsx-layout', page.getByRole('button', { name: '시트·표 범위 선택' }), 200);
  const sheetOpening = responseFor('/ingest/xlsx-layout');
  await page.getByLabel('시트', { exact: true }).selectOption('Stock');
  expect((await sheetOpening).status()).toBe(200);
  for (const [label, value] of Object.entries({ '헤더 행': '1', '데이터 시작 행': '2', '데이터 끝 행': '3',
                                             '첫 열 번호': '1', '끝 열 번호': '7' })) {
    await page.getByLabel(label, { exact: true }).fill(value);
  }
  await page.getByRole('button', { name: '이 범위 적용' }).click();
  const preview = await post('/ingest/classified-mapping', assist().getByRole('button', { name: '컬럼 후보 보기' }), 200);
  expect(preview.mapping.persisted).toBe(false);
  expect(preview.mapping.master_scope).toBe(scope);
  expect(preview.mapping.sheets[0].existing_mapping.as_of_date).toBeUndefined();
  await expect(assist().getByText(/as_of_date · EVIDENCE_FUSION_V1/)).toBeVisible();
  await assist().getByLabel('Stock date 열의 표준 필드', { exact: true }).selectOption('as_of_date');
  const chosen = await post('/ingest/mapping-suggestions', assist().getByRole('button', { name: '선택한 열로 다시 확인' }), 200);
  expect(chosen.sheets[0].existing_mapping.as_of_date).toBe(3);
  expect((await requestGet('/inventory')).total).toBe(0);
  await expect(row('재고 현황').getByRole('button', { name: '등록', exact: true })).toBeDisabled();
  console.log('EDGE range, actual frozen evidence candidate, explicit override, read-only inventory 0');

  await page.getByRole('button', { name: '범위 해제 (파일 전체 사용)', exact: true }).click();
  const batch = await post('/batches', row('재고 현황').getByRole('button', { name: '등록', exact: true }), 201);
  expect(batch.status).toBe('MAPPING_HOLD');
  expect((await requestGet('/inventory')).total).toBe(0);
  await step('재고 현황').click();
  await page.getByPlaceholder('원본의 열 이름 또는 열 문자 (예: B)').fill('C');
  const checked = await post(`/batches/${batch.batch_id}/revalidate`, page.getByRole('button', { name: '다시 검증' }), 200);
  expect(checked.version).toBeGreaterThan(batch.version);
  expect(checked.status).toBe('READY_FOR_APPROVAL');
  expect((await requestGet('/inventory')).total).toBe(0);
  const approved = await post(`/batches/${batch.batch_id}/approve`,
    row('재고 현황').getByRole('button', { name: '승인', exact: true }), 200);
  expect(approved.status).toBe('APPROVED');
  expect((await requestGet('/inventory')).total).toBe(2);
  expect((await requestGet('/inventory', 'TISSUE-LEGACY')).total).toBe(0);
  await page.reload();
  await expect(row('재고 현황').getByText(path.basename(book), { exact: true })).toBeVisible();
  expect((await requestGet(`/batches/${batch.batch_id}`)).status).toBe('APPROVED');
  console.log('EDGE registration 201, revalidation 200, explicit approval 200, reload, PostgreSQL rows 0→2; Legacy 0');
  assert.deepEqual(errors, []);
} finally {
  await browser.close();
}
