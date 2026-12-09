// Live Edge + API only. Reuse an approved synthetic workspace and saved BASE/WHAT_IF.
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import path from 'node:path';
import {chromium} from '../../frontend/node_modules/playwright/index.mjs';
import {askResult} from './help-result-check.mjs';

const ws=process.env.SCENARIO_WORKSPACE, base=process.env.SCENARIO_BASE, child=process.env.SCENARIO_CHILD;
if(!ws||!base||!child)throw Error('Set SCENARIO_WORKSPACE, SCENARIO_BASE, SCENARIO_CHILD');
const api=process.env.SCENARIO_API||'http://127.0.0.1:8000';
const web=process.env.SCENARIO_WEB||'http://127.0.0.1:5173';
const out=process.env.SCENARIO_SCREENSHOTS||'.artifacts/external-scenario-e2e';
await fs.mkdir(out,{recursive:true});
async function get(url,scope=ws) {
  const res=await fetch(api+url+'?dataset_id='+encodeURIComponent(scope));
  assert.equal(res.status,200);return res.json();
}
const parent=await get('/plan-executions/'+base);
const alternative=await get('/plan-executions/'+child);
assert.equal(alternative.base_plan_execution_id,base);
const inspect=process.argv.includes('--view');
const browser=await chromium.launch({channel:'msedge',headless:!inspect});
try{
  const page=await browser.newPage({viewport:{width:1440,height:960}});
  await page.addInitScript(ws=>sessionStorage.setItem('chungpamo.upload-workspace.v1',ws),ws);
  await page.goto(web+'/#plan?'+new URLSearchParams({f:parent.forecast_execution_id,t:parent.target_month,x:base,p:'BASELINE'}));
  const box=page.locator('section').filter({has:page.getByRole('button',{name:'외부 요인으로 비교',exact:true})});
  await box.getByRole('button',{name:'외부 요인으로 비교'}).click();
  if(inspect){
    console.log('기존 시연 작업을 열었습니다. 창을 닫으면 종료합니다.');
    await page.waitForEvent('close',{timeout:0});
  } else {
  await box.getByRole('button',{name:'최신 자료 확인'}).click();
  const reference=box.getByRole('checkbox',{name:/근거로 선택/});
  await reference.first().check({timeout:40000});
  await reference.nth(1).check();
  await box.scrollIntoViewIfNeeded();
  const shot=name=>box.screenshot({path:path.join(out,name+'.png')});
  await shot('01-indicators');
  await box.getByRole('checkbox',{name:'MR-N2 (kg)',exact:true}).check();
  await box.getByLabel('기준 단가',{exact:true}).fill('2');
  await box.getByLabel('통화',{exact:true}).selectOption('USD');
  await box.getByLabel('단가 변화율 (%)').fill('10');
  await box.getByLabel('기준 환율 (원/USD)').fill('1300');
  await box.getByLabel('변경 환율 (원/USD)').fill('1400');
  await box.getByRole('button',{name:'외부 요인 비교 도움말'}).click();
  await page.getByRole('dialog').getByRole('button',{name:/닫기|최소화/}).first().click();
  assert.equal(await box.getByLabel('기준 단가',{exact:true}).inputValue(),'2');
  await shot('02-assumptions');
  async function save(){
    await box.getByRole('button',{name:'입력 조건으로 비교'}).click();
    const response=page.waitForResponse(r=>r.url().includes('/external-scenarios?')&&r.request().method()==='POST');
    await box.getByRole('button',{name:'시나리오 저장'}).click();
    const r=await response;assert.equal(r.status(),201);const s=await r.json();
    assert.equal(s.calculated,1);assert.equal(s.indicators.length,2);
    const row=s.rows[0];
    const expected=[parent,s.conditions.child_id?alternative:parent].map(plan=>plan.result_snapshot.material_requirements.filter(
      m=>m.plan_id==='BASELINE'&&m.material_id==='MR-N2'&&m.period>=s.conditions.start&&m.period<=s.conditions.end
    ).reduce((a,m)=>a+Number(m.required_qty),0));
    assert.deepEqual(row.amounts.map(Number),[Math.round(expected[0]*2600),Math.round(expected[1]*3080)]);
    assert.deepEqual(await get('/external-scenarios/'+s.id),s);
    return s;
  }
  const original=await save();
  await box.getByLabel('수량 계획').selectOption(child);
  const changed=await save();
  assert.deepEqual(changed.plans[1].overrides,alternative.input_snapshot.command.overrides);
  await shot('03-comparison');
  await page.reload();
  await box.getByText(changed.id,{exact:false}).filter({visible:true}).last().waitFor();
  await shot('04-restored');
  await page.getByRole('button',{name:'AI 도우미',exact:true}).click();
  for(const [question,s] of [['기준 계획보다 비용이 왜 늘었어?',changed],['어떤 자재에서 차이가 가장 커?',original]]){
    if(s===original) await box.getByLabel('저장한 비교 다시 보기').selectOption(s.id);
    await box.locator('p').filter({hasText:s.id}).waitFor();
    const answer=await askResult(page,question);
    for(const v of [s.id,s.delta,'원','MR-N2','kg'])assert.ok(answer.includes(v),v);
  }
  const facts=await askResult(page,'실제 확인된 정보와 내가 가정한 조건은 뭐야?');
  for(const i of original.indicators)assert.ok(facts.includes(i.value));
  const verdict=await askResult(page,'이 변경으로 생산량이나 계획 판정도 바뀌었어?');
  assert.ok(verdict.includes('생산량 동일') && verdict.includes(original.id));
  await page.screenshot({path:path.join(out,'05-assistant.png')});
  await page.getByRole('dialog').getByRole('button',{name:'최소화'}).click();
  const nav=page.getByRole('navigation',{name:'주 메뉴'});
  await nav.getByRole('button',{name:'자료 넣기',exact:true}).click();
  await page.locator('#classify-panel input[type=file]:enabled').setInputFiles(path.resolve('modules/file_classifier/samples/inbox/BOM_2027-01.xlsx'));
  await page.getByText('BOM_2027-01.xlsx',{exact:true}).first().waitFor();
  await nav.getByRole('button',{name:'생산계획',exact:true}).click();
  assert.equal(await box.getByLabel('저장한 비교 다시 보기').inputValue(),original.id);
  await nav.getByRole('button',{name:'자료 넣기',exact:true}).click();
  await page.getByText('BOM_2027-01.xlsx',{exact:true}).first().waitFor();
  const denial=await fetch(api+'/external-scenarios/'+changed.id+'?dataset_id=TISSUE-LEGACY');
  assert.equal(denial.status,404);
  const invalid=await fetch(api+'/external-scenarios/preview?dataset_id=TISSUE-LEGACY',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify(changed.conditions)});
  assert.equal(invalid.status,404);
  await fs.writeFile(path.join(out,'verified.json'),JSON.stringify([original,changed],null,2));
  console.log('Edge verified',original.id,original.delta,changed.id,changed.delta);
  }
}finally{await browser.close();}
