// Read-only browser downloads from an existing synthetic workspace.
import assert from 'node:assert/strict';
import {askResult} from './help-result-check.mjs';
import fs from 'node:fs/promises';
import path from 'node:path';
import {chromium} from '../../frontend/node_modules/playwright/index.mjs';
const {SCENARIO_WORKSPACE:workspace,SCENARIO_BASE:base,SCENARIO_CHILD:child,REPORT_SCENARIO:external}=process.env;
assert.ok(workspace && base && child && external,'Set workspace, base, child and external scenario IDs');
const api=process.env.SCENARIO_API || 'http://127.0.0.1:18125';
const web=process.env.SCENARIO_WEB || 'http://127.0.0.1:15175';
const out=process.env.REPORT_ARTIFACTS || '.artifacts/report-export';
const read=async route=>{
  const r=await fetch(api+route+'?dataset_id='+workspace); assert.ok(r.ok);return r.json();
};
const parent=await read('/plan-executions/'+base);
const forecast=parent.forecast_execution_id;
const browser=await chromium.launch({channel:'msedge'});
try{
  const p=await browser.newPage({viewport:{width:1500,height:960},acceptDownloads:true});
  await p.addInitScript(w=>sessionStorage.setItem('chungpamo.upload-workspace.v1',w),workspace);
  const download=async(group,label,kind)=>{
    assert.equal(await group.getByRole('combobox').inputValue(),'summary-pdf');
    for(const format of ['xlsx','pdf','summary-pdf']){
      await group.getByRole('combobox').selectOption(format);
      const received=p.waitForEvent('download');
      await group.getByRole('button',{name:label+' 다운로드',exact:true}).click();
      const file=await received;
      assert.equal(await file.failure(),null);
      await file.saveAs(path.join(out,kind+(format==='summary-pdf'?'-summary.pdf':'.'+format)));
    }
  };
  await fs.mkdir(out,{recursive:true});
  await p.goto(web+'/#forecast?f='+forecast);
  await download(p.getByRole('group',{name:'예측 보고서 출력'}),'예측 보고서','forecast');
  await p.goto(web+'/#plan?'+new URLSearchParams({x:base,f:forecast,t:parent.target_month,p:'BASELINE'}));
  await download(p.getByRole('group',{name:'생산계획 보고서 출력'}),'생산계획 보고서','base');
  await p.getByRole('button',{name:'외부 요인으로 비교',exact:true}).click();
  await p.getByLabel('저장한 비교 다시 보기').selectOption(external);
  await download(p.getByRole('group',{name:'외부 비교 보고서 출력'}),'외부 비교 보고서','external');
  const other=process.env.REPORT_OTHER_SCENARIO;
  if(other){
    await p.getByLabel('저장한 비교 다시 보기').selectOption(other);
    await download(p.getByRole('group',{name:'외부 비교 보고서 출력'}),'외부 비교 보고서','external-other');
  }
  await p.goto(web+'/#forecast?f='+forecast);
  await p.getByRole('group',{name:'예측 보고서 출력'}).waitFor();
  await p.locator('.helpLauncher').click();
  const answer=await askResult(p,'현재 결과를 설명해 주세요');
  assert.ok(answer.includes(forecast));
  await p.getByRole('button',{name:'최소화',exact:true}).click();
  await p.goto(web+'/#history');
  const row=p.getByRole('row').filter({has:p.getByRole('button',{name:'What-if 보고서 다운로드'})}).filter({has:p.locator('[data-report-id="'+child+'"]')});
  // Select the precise execution through the builder for the combined case.
  await download(row.getByRole('group',{name:'What-if 보고서 출력'}),'What-if 보고서','whatif');
  await p.getByText('종합보고서 만들기',{exact:true}).click();
  await p.getByLabel('보고서 예측',{exact:true}).selectOption(forecast);
  await p.getByLabel('보고서 기준 계획',{exact:true}).selectOption(base);
  await p.getByLabel('보고서 What-if',{exact:true}).selectOption(child);
  await p.getByLabel('보고서 외부 비교',{exact:true}).selectOption(external);
  await download(p.getByRole('group',{name:'종합보고서 출력'}),'종합보고서','combined');
  await p.screenshot({path:path.join(out,'report-selection.png')});
  await p.goto(web+'/#help?s=history');
  await p.locator('article li').filter({hasText:'종합보고서 만들기'}).waitFor();
  for(const [kind,id] of Object.entries({forecast,base,whatif:child,external})){
    const r=await fetch(api+'/reports/summary-pdf?dataset_id=TISSUE-LEGACY',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({kind,id})});
    assert.equal(r.status,404);
  }
  const scenario=await read('/external-scenarios/'+external);
  if(scenario.conditions.child_id){
    const result=await fetch(api+'/reports/xlsx?dataset_id='+workspace,{method:'POST',
      headers:{'Content-Type':'application/json'},body:JSON.stringify({kind:'combined',id:base,forecast_id:forecast,external_id:external})});
    assert.equal(result.status,422);
  }
  console.log('Edge downloaded 5 report types in all three formats; cross-workspace access denied (4/4).');
} finally {await browser.close();}
