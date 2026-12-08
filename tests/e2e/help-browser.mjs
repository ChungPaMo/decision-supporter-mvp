// Start Vite with VITE_API_URL pointing at a backend with PERSISTENCE=disabled and HELP_SOLAR_ENABLED=false.
import { chromium } from '../../frontend/node_modules/playwright/index.mjs';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
const ui = process.env.HELP_TEST_UI || 'http://127.0.0.1:15173';
const live = process.env.HELP_TEST_LIVE === '1';
const answerLabel = live ? 'Solar · 매뉴얼' : '로컬 매뉴얼';
const api = process.env.HELP_TEST_API || 'http://127.0.0.1:18121';
const out = '.artifacts/help-browser';
await fs.mkdir(out, { recursive: true });
const browser = await chromium.launch({ channel: 'msedge', headless: true });
try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  const errors = [];
  page.on('pageerror', (e) => errors.push(e.message));
  const nav = page.getByRole('navigation', { name: '주 메뉴' });
  const question = page.getByRole('button', { name: '현재 페이지 도움말', exact: true });
  const dialog = page.getByRole('dialog');
  // Empty scoped business lists stand in for PostgreSQL. /help/answer is served by real FastAPI.
  await page.route(api + '/**', async (r) => {
    const path = new URL(r.request().url()).pathname;
    if (path === '/help/answer') return r.continue();
    const empty = { items: [], total: 0, limit: 50, offset: 0 };
    const json = path.startsWith('/datasets/')
      ? { dataset_id: path.split('/').pop(), status: 'ACTIVE' }
      : path === '/health'
        ? { status: 'ok', database: { status: 'ok' } }
        : empty;
    await r.fulfill({ json });
  });
  await page.goto(ui);
  for (const [label, article] of [
    ['홈', '처음 사용하기'],
    ['자료 넣기', '문서 분류'],
    ['수요 예측', '수요 예측 실행과 그래프 읽기'],
    ['생산계획', '세 계획안과 실행 가능성'],
    ['기록', '기록에서 원본과 변경안 찾기'],
  ]) {
    await nav.getByRole('button', { name: label, exact: true }).click();
    await question.click();
    await dialog.getByRole('heading', { name: article, exact: true }).waitFor();
    await page.keyboard.press('Escape');
    assert(await question.evaluate((e) => e === document.activeElement));
  }
  await page.getByRole('textbox', { name: '찾기', exact: true }).fill('승인 자료');
  await nav.getByRole('button', { name: '자료 넣기' }).click();
  const upload = page.locator('#classify-panel input[type=file]:enabled');
  await upload.waitFor({ state: 'attached' });
  await upload.setInputFiles({name:'도움말-검증.csv',mimeType:'text/csv',buffer:Buffer.from('item,quantity\nA,1')});
  await page.getByText('도움말-검증.csv', {exact:true}).waitFor();
  await page.getByRole('tab', { name: 'DB 매칭' }).click();
  await question.click();
  await dialog.getByRole('heading', { name: 'DB 매칭과 사용자 확인' }).waitFor();
  await dialog.getByRole('button', { name: '전체 매뉴얼 보기' }).click();
  await page.getByRole('searchbox').fill('그래프');
  await page
    .getByRole('navigation', { name: '도움말 목차' })
    .getByRole('button', { name: /그래프/ })
    .click();
  await page.screenshot({ path: out + '/manual.png' });
  await page.getByRole('button', { name: 'AI 도우미에게 질문하기' }).click();
  const reply = page.waitForResponse((r) => r.url().endsWith('/help/answer'));
  await dialog.getByRole('button', { name: '수요 예측 실행과 그래프 읽기 사용 순서' }).click();
  assert.equal((await (await reply).json()).mode, live ? 'solar' : 'manual');
  await dialog.getByText(answerLabel, { exact: false }).first().waitFor();
  await page.screenshot({ path: out + '/chat.png' });
  await page.keyboard.press('Escape');
  await nav.getByRole('button', { name: '기록', exact: true }).click();
  assert.equal(await page.getByRole('textbox', { name: '찾기', exact: true }).inputValue(), '승인 자료');
  await page.reload();
  assert.equal(await page.getByRole('textbox', { name: '찾기', exact: true }).inputValue(), '승인 자료');
  await page.getByRole('button', { name: 'AI 도우미', exact: true }).click();
  await dialog.getByText(answerLabel, { exact: false }).first().waitFor();
  await dialog.getByRole('button', { name: '현재 결과를 설명해 주세요' }).click();
  await dialog.getByText(/현재 필터의 기록은 0건/).waitFor();
  const search = page.getByRole('textbox',{name:'찾기',exact:true});
  await search.fill('채팅 중 입력');
  assert(await dialog.isVisible());
  await nav.getByRole('button',{name:'수요 예측',exact:true}).click();
  const ask=async q=>{
    await dialog.getByRole('textbox').fill(q);
    await dialog.getByRole('button',{name:'전송',exact:true}).click();
    await dialog.locator('.helpReply').last().getByText(/다음 확인/).waitFor();
    return dialog.locator('.helpReply').last().innerText();
  };
  assert.match(await ask('왜 안 되나요?'),/승인 월수요가 없습니다/);
  await nav.getByRole('button',{name:'기록',exact:true}).click();
  assert.equal(await search.inputValue(),'채팅 중 입력');
  assert.match(await ask('그럼 어떻게 해결해?'),/월수요/);
  await page.keyboard.press('Escape');
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole('button', { name: 'AI 도우미', exact: true }).click();
  const b = await dialog.boundingBox();
  assert(b.x >= 0 && b.x + b.width <= 390);
  await page.screenshot({ path: out + '/mobile.png' });
  await dialog.getByRole('button', { name: '대화 지우기' }).click();
  assert.equal(await dialog.locator('.helpReply').count(), 0);
  await page.keyboard.press('Escape');
  await nav.getByRole('button', {name:'자료 넣기'}).click();
  await page.getByRole('tab', {name:'문서 분류'}).click();
  await page.getByText('도움말-검증.csv', {exact:true}).waitFor();
  await page.setViewportSize({width:1440,height:900});
  await nav.getByRole('button',{name:'수요 예측',exact:true}).click();
  await page.getByRole('button',{name:'AI 도우미',exact:true}).click();
  await dialog.getByRole('button',{name:'현재 결과를 설명해 주세요'}).click();
  await dialog.getByText(/승인 월수요가 없습니다/).waitFor();
  await page.keyboard.press('Escape');
  const fid = '00000000-0000-4000-8000-000000000101';
  let amount = '123',
    reads = 0;
  await page.route(api + '/forecasts/' + fid + '?*', async (r) => {
    reads++;
    await r.fulfill({
      json: {
        execution_id: fid,
        created_at: '2026-12-01T00:00:00Z',
        status: 'OK',
        parameters: { trained_until: '2026-11-30', horizon_months: 1 },
        input_batches: [],
        result: {
          forecasts: [
            { product_id: 'P1', target_month: '2026-12', p50: amount, p80: '165', p90: '185', horizon: 1 },
          ],
          skipped: [],
          warnings: [],
        },
      },
    });
  });
  await page.goto(ui + '/#forecast?f=' + fid);
  await page.getByRole('heading', { name: '전체 제품 수요' }).waitFor();
  amount = '145';
  await page.getByRole('button', { name: 'AI 도우미', exact: true }).click();
  await dialog.getByRole('button', { name: '현재 결과를 설명해 주세요' }).click();
  await dialog.getByText(/2026-12 가운데 값 145 EA/).waitFor();
  assert(reads >= 2);
  await page.screenshot({ path: out + '/forecast-context.png' });
  await page.keyboard.press('Escape');
  const pid = '00000000-0000-4000-8000-000000000201';
  const fixture = JSON.parse(
    await fs.readFile('contracts/examples/responses/41_plan_preview.json', 'utf8'),
  ).response;
  const dataset = await page.evaluate(() => sessionStorage.getItem('chungpamo.upload-workspace.v1'));
  const parameters = { trained_until: '2026-11-30', horizon_months: 1 };
  await page.route(api + '/forecasts?*', (r) =>
    r.fulfill({ json: { items: [{ execution_id: fid, status: 'OK', parameters }], total: 1 } }),
  );
  await page.route(api + '/planning-inputs/preview?*', (r) => r.fulfill({ json: { inputs: {} } }));
  await page.route(api + '/plan-executions/' + pid + '?*', (r) =>
    r.fulfill({
      json: {
        execution_id: pid,
        dataset_id: dataset,
        forecast_execution_id: fid,
        target_month: '2026-12',
        as_of_date: '2026-11-30',
        horizon_months: 1,
        result_snapshot: fixture.result,
        created_at: '2026-12-01T00:00:00Z',
      },
    }),
  );
  await page.goto(ui + '/#plan?x=' + pid + '&f=' + fid + '&t=2026-12');
  await page.getByRole('button', { name: /이 조건으로 다시 계산/ }).waitFor();
  await page.getByRole('button', { name: 'AI 도우미', exact: true }).click();
  await dialog.getByRole('button', { name: '현재 결과를 설명해 주세요' }).click();
  await dialog.getByText(new RegExp(pid + '.*확인 필요')).waitFor();
  await page.keyboard.press('Escape');
  await page.route(api + '/plans/what-if?*', (r) =>
    r.fulfill({
      json: {
        ...fixture,
        result: {
          ...fixture.result,
          plans: fixture.result.plans.map((p) => ({ ...p, feasibility: 'INFEASIBLE' })),
        },
      },
    }),
  );
  await page.getByRole('slider').press('ArrowRight');
  await page.getByRole('button', { name: /이 조건으로 다시 계산/ }).click();
  await page.getByRole('button', { name: 'AI 도우미', exact: true }).click();
  await dialog.getByRole('button', { name: '현재 결과를 설명해 주세요' }).click();
  await dialog.getByText(/조건 변경.*미리보기.*실행 불가/s).waitFor();
  await page.evaluate(() => sessionStorage.removeItem('chungpamo.upload-workspace.v1'));
  await page.goto(ui + '/#home');
  await page.reload();
  await page.getByRole('button', { name: 'AI 도우미', exact: true }).click();
  assert.equal(await dialog.locator('.helpReply').count(), 0);
  await page.route(api + '/help/answer', r=>r.abort());
  await dialog.getByRole('button',{name:'막히면 무엇을 확인하나요?'}).click();
  await dialog.getByText(/서버 연결 실패 · 로컬 매뉴얼/).waitFor();
  await dialog.getByRole('button',{name:'다시 시도'}).waitFor();
  assert.deepEqual(errors, []);
  console.log(
    'Edge passed: page/tab help, focus, manual search, FastAPI fallback, history input, refresh, scoped chat and narrow viewport',
  );
} finally {
  await browser.close();
}
