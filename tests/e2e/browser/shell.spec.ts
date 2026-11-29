import { test, expect } from '@playwright/test';

test('unavailable persistence shows no saved forecast', async ({ page }) => {
  await page.goto('/#forecast');
  await expect(page.getByText('저장된 예측이 없습니다.')).toBeVisible();
  await expect(page.getByRole('button', { name: '이 예측으로 계획 세우기' })).toBeDisabled();
  await expect(page.getByText(/PERSISTENCE_DISABLED/).first()).toBeVisible();
});

test('plan entry requires a stored forecast', async ({ page, request }) => {
  const response = await request.post('http://127.0.0.1:8001/plans', { data: {
    forecast_execution_id: '00000000-0000-4000-8000-000000000001', product_ids: ['TP-10R'],
    target_month: '2027-01', as_of_date: '2026-12-31',
  } });
  expect((await response.json()).detail.code).toBe('PERSISTENCE_DISABLED');
  await page.goto('/#plan');
  await expect(page.getByRole('button', { name: '수요 예측하러 가기' })).toBeVisible();
  await expect(page.getByRole('group', { name: '세 안' })).toHaveCount(0);
});

test('mobile navigation opens manual upload', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/');
  await page.getByRole('navigation', { name: '주 메뉴' }).getByRole('button', { name: '자료 넣기' }).click();
  await expect(page.getByRole('heading', { name: '자료 넣기', exact: true })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});
