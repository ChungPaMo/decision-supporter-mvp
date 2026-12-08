// Check an already completed help-live-workspace run without creating business data.
import assert from 'node:assert/strict';
import {chromium} from '../../frontend/node_modules/playwright/index.mjs';
const dataset=process.argv[2];
assert.match(dataset,/^UPLOAD-[0-9A-F]{32}$/);
const browser=await chromium.launch({channel:'msedge'});
try {
 const p=await browser.newPage({viewport:{width:1560,height:1000}});
 await p.addInitScript(id=>sessionStorage.setItem('chungpamo.upload-workspace.v1',id),dataset);
 const plans=(await (await p.request.get('http://127.0.0.1:8000/plan-executions?dataset_id='+dataset)).json()).items;
 const base=plans.find(x=>x.scenario_type==='BASE'),child=plans.find(x=>x.base_plan_execution_id===base.execution_id);
 const root='http://127.0.0.1:5173/#';
 for(const [route,title] of [['forecast','수요 예측 실행과 그래프 읽기'],['plan','세 계획안과 실행 가능성'],['history','기록에서 원본과 변경안 찾기']]){
   await p.goto(root+route);await p.getByRole('button',{name:'현재 페이지 도움말'}).click();
   await p.getByRole('dialog').getByRole('heading',{name:title,exact:true}).waitFor();await p.keyboard.press('Escape');
 }
 await p.goto(root+'history?x='+child.execution_id);
 await p.getByRole('button',{name:'자세히',exact:true}).first().waitFor();
 await p.getByRole('button',{name:'AI 도우미',exact:true}).click();
 const panel=p.getByRole('dialog');
 await panel.getByRole('button',{name:'현재 결과를 설명해 주세요'}).click();
 await panel.locator('.helpReply').last().getByText(new RegExp(child.execution_id)).waitFor();
 const row=p.getByRole('row').filter({hasText:'생산계획'}).filter({hasNotText:'조건 변경'}).last();
 await row.getByRole('button',{name:'자세히',exact:true}).click();
 await panel.getByRole('textbox').fill('그럼 어떻게 해결해?');await panel.getByRole('button',{name:'전송',exact:true}).click();
 const last=panel.locator('.helpReply').last();await last.getByText(/저장한 기준 계획/).waitFor();
 assert((await last.innerText()).includes(base.execution_id));assert(!(await last.innerText()).includes(child.execution_id));
 console.log('Verified page manuals and selected execution switch with open chat');
}finally{await browser.close()}
