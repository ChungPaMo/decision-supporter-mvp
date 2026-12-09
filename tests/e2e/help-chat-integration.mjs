// Read-only in an existing synthetic workspace. Live manual calls require explicit opt-in.
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import {chromium} from '../../frontend/node_modules/playwright/index.mjs';
import {askResult} from './help-result-check.mjs';

const dataset = process.env.SCENARIO_WORKSPACE;
const baseId = process.env.SCENARIO_BASE;
assert.ok(dataset && baseId, 'Set SCENARIO_WORKSPACE and SCENARIO_BASE');
const api = process.env.SCENARIO_API || 'http://127.0.0.1:8000';
const web = process.env.SCENARIO_WEB || 'http://127.0.0.1:5173';
const output = '.artifacts/help-main-final';
await fs.mkdir(output, {recursive:true});
async function get(path) {
  const r = await fetch(api + path + '?dataset_id=' + encodeURIComponent(dataset));
  assert.ok(r.ok, path);
  return r.json();
}
const base = await get('/plan-executions/' + baseId);
const forecast = await get('/forecasts/' + base.forecast_execution_id);
const rows = forecast.result.forecasts;
const month = rows.map(r => r.target_month).sort()[0];
const amount = rows.filter(r => r.target_month === month).reduce((sum,r) => sum + Number(r.p50), 0);
const browser = await chromium.launch({channel:'msedge'});
try {
  const page = await browser.newPage({viewport:{width:1440,height:900}});
  const posts = [];
  page.on('request', r => { if (new URL(r.url()).pathname === '/help/answer') posts.push(r.postDataJSON()); });
  await page.addInitScript(id => sessionStorage.setItem('chungpamo.upload-workspace.v1', id), dataset);
  await page.goto(web + '/#forecast?f=' + forecast.execution_id);
  await page.getByRole('heading',{name:'전체 제품 수요'}).waitFor();
  const launcher = page.locator('.helpLauncher');
  await launcher.click();
  const dialog = page.getByRole('dialog',{name:'AI 도우미'});
  const reply = await askResult(page, '현재 결과를 설명해 주세요');
  for (const fact of [forecast.execution_id, month, forecast.parameters.trained_until,
    rows.length + '행', amount.toLocaleString('ko-KR',{maximumFractionDigits:3}) + ' EA']) {
    assert.ok(reply.includes(fact), fact);
  }
  assert.equal(posts.length, 0);
  if (process.env.HELP_TEST_LIVE === '1') {
    for (const q of ['그래프 예측값의 의미를 설명해 주세요', '그럼 그래프를 어떻게 읽어요?']) {
      const completion = page.waitForResponse(r => new URL(r.url()).pathname === '/help/answer');
      await dialog.getByRole('textbox').fill(q);
      await dialog.getByRole('button',{name:'전송',exact:true}).click();
      const answer = await (await completion).json();
      assert.equal(answer.section,'forecast');
      assert.equal(answer.mode,'solar');
      assert.match(answer.answer,/근거 · /);
      const turn = dialog.locator('.helpReply').last();
      await turn.getByText(answer.answer,{exact:true}).waitFor();
      assert.equal(await turn.evaluate(el => el.previousElementSibling.textContent),q);
      assert.deepEqual(Object.keys(posts.at(-1)).sort(),['evidence','intent','section']);
      assert.ok(posts.at(-1).evidence.every(Number.isInteger));
      console.log(q, answer.answer);
    }
  }
  await dialog.getByRole('textbox').fill('질문 초안');
  const nav = page.getByRole('navigation',{name:'주 메뉴'});
  await nav.getByRole('button',{name:'기록',exact:true}).click();
  const filter = page.getByRole('textbox',{name:'찾기',exact:true});
  await filter.fill('확인');
  await nav.getByRole('button',{name:'수요 예측',exact:true}).click();
  await nav.getByRole('button',{name:'기록',exact:true}).click();
  assert.equal(await filter.inputValue(),'확인');
  const count = await dialog.locator('.helpReply').count();
  for (const action of ['최소화','닫기']) {
    await dialog.getByRole('button',{name:action,exact:true}).click();
    await launcher.click();
    assert.equal(await dialog.getByRole('textbox').inputValue(),'질문 초안');
    assert.equal(await dialog.locator('.helpReply').count(),count);
  }
  for (const [name,width,height] of [['desktop',1440,900],['mobile',390,844]]) {
    await page.setViewportSize({width,height});
    const box = await dialog.boundingBox(), button = await launcher.boundingBox();
    assert.ok(box.x >= 0 && box.x+box.width <= width && box.y >= 0 && box.y+box.height <= button.y);
    const composer = await dialog.getByRole('textbox').boundingBox();
    await dialog.locator('.helpContent').evaluate(el => {el.scrollTop = 0;});
    assert.deepEqual(await dialog.getByRole('textbox').boundingBox(),composer);
    await page.screenshot({path:output + '/' + name + '.png'});
  }
  await page.reload();
  assert.equal(await filter.inputValue(),'확인');
  await launcher.click();
  assert.equal(await dialog.getByRole('textbox').inputValue(),'');
  assert.equal(await dialog.locator('.helpReply').count(),0);
  await page.setViewportSize({width:1440,height:900});
  await page.evaluate(hash => {location.hash=hash;},
    'plan?' + new URLSearchParams({x:baseId,f:forecast.execution_id,t:base.target_month,p:'BASELINE'}));
  const choices=page.getByRole('group',{name:'세 안'});
  await choices.getByRole('button').first().waitFor();
  const candidates=base.result_snapshot.plans;
  for(const [index,q] of [[0,'현재 결과를 설명해 주세요'],[1,'그럼 변경 원인은 뭐야?']]) {
    await choices.getByRole('button').nth(index).click();
    const result=await askResult(page,q);
    const candidate=candidates[index];
    const status={FEASIBLE:'실행 가능',UNVERIFIED:'확인 필요',INFEASIBLE:'실행 불가'}[candidate.feasibility];
    assert.ok(result.includes(baseId) && result.includes(candidate.label) && result.includes(status),result);
  }
  console.log('Saved forecast and chat controls verified', forecast.execution_id, month, amount, 'EA');
} finally { await browser.close(); }
