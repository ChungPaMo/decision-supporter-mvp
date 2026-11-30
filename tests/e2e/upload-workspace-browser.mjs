import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import path from 'node:path';
import { createRequire } from 'node:module';
import { runSupport, uploadSupport } from './upload-workspace-support.mjs';
import { recheckOriginalReviews } from './upload-workspace-resolution.mjs';
import { previewBeforeMasters, verifySchemaFirst } from './upload-workspace-schema-first.mjs';

const {chromium, expect} = createRequire(path.resolve('frontend/package.json'))('@playwright/test');
const {UPLOAD_E2E_WEB: web, UPLOAD_E2E_API: api, UPLOAD_E2E_SCREENSHOTS: captures, UPLOAD_E2E_SUPPORT_DIR: support} = process.env;
const frozenOnly = process.env.UPLOAD_E2E_FROZEN_ONLY === '1';
const release = process.env.UPLOAD_E2E_FINAL_RELEASE === '1';
const verifyLateBinding = frozenOnly && process.env.UPLOAD_E2E_LATE_BINDING === '1';
const schemaFirst = process.env.UPLOAD_E2E_SCHEMA_FIRST === '1';
if (schemaFirst) assert.ok(release, 'Schema-first check expects the same-workspace release fixture.');
if (release) assert.ok(frozenOnly && support && verifyLateBinding, 'Release checks require the original corpus and separately uploaded support');
else if (frozenOnly) assert.ok(!support, 'The frozen regression uses exactly the original 200 uploads');
for (const address of [web, api]) assert.match(address ?? '', /^http:\/\/127\.0\.0\.1:\d+$/);
const inbox = 'modules/file_classifier/samples/inbox';
const browser = await chromium.launch({channel:'msedge'});
const page = await browser.newPage({viewport:{width:1560,height:1000}});
page.setDefaultTimeout(60000);
const button = name => page.getByRole('button', {name, exact:typeof name === 'string'});
const tab = name => page.getByRole('tab',{name,exact:true});
const events = [], pages = [], matchReplies = new Map(), rechecks = [];
page.on('pageerror', error => pages.push(error.message));
page.on('response', async response => {
  const url = new URL(response.url());
  if (url.origin !== api) return;
  events.push([response.request().method(),url.pathname,response.status()]);
  if (url.pathname.startsWith('/batches') && response.request().method()==='POST' && response.status()>=400
      && !events.slice(0,-1).some(event=>event[0]==='POST' && event[1]===url.pathname && event[2]===response.status())) {
    console.log('Batch error',url.pathname,response.status(),await response.json().catch(()=>null));
  }
  if (url.pathname === '/ingest/db-match' && response.status() === 200) {
    const parts = (response.request().postData() ?? '');
    const id = /name="match_id"\r?\n\r?\n([^\r\n]+)/.exec(parts)?.[1];
    try {
      const body = await response.json();
      // Every initial response carries the whole workbook's table list; manual revalidation is tracked separately.
      if (id && !/name="entity"/.test(parts)) matchReplies.set(body.source_sha256, body);
      else if (!matchReplies.has(body.source_sha256)) matchReplies.set(body.source_sha256, body);
      else rechecks.push(...body.results.map(result => [result.preview?.file?.name, result.entity, result.status, result.reason]));
    } catch { /* The browser can abandon the response body when reloading. */ }
  }
});
const posted = route => events.filter(event=>event[0]==='POST' && event[1]===route);
async function shot(name, locator) {
  if (!captures) return;
  if (locator && /^(04|05|09|10|11|17|18|19|20|21|22)-/.test(name)) await locator.evaluate((element, offset) => {
    element.scrollIntoView({block:'start'});
    if (offset) window.scrollBy(0, -offset);
  }, /^(20|21|22)-/.test(name) ? 115 : 0);
  else await page.evaluate(()=>window.scrollTo(0,0));
  await fs.mkdir(captures,{recursive:true});
  await page.screenshot({path:path.join(captures,name+'.png'),animations:'disabled'});
}
try {
  await page.goto(web+'/#ingest');
  const scope = await page.evaluate(()=>sessionStorage.getItem('chungpamo.upload-workspace.v1'));
  assert.match(scope,/^UPLOAD-[A-F0-9]{32}$/);
  const read = async (route, id=scope) => {
    const response = await page.request.get(api+route+(route.includes('?')?'&':'?')+'dataset_id='+id);
    assert.ok(response.ok(), route+' '+response.status());
    return response.json();
  };
  await expect.poll(async () => (await page.request.get(api+'/batches?dataset_id='+scope)).status()).toBe(200);
  assert.equal((await read('/batches')).total,0);
  const files = (await fs.readdir(inbox)).filter(name=>name.endsWith('.xlsx')).map(name=>path.resolve(inbox,name));
  assert.equal(files.length,200);
  await page.locator('input[type=file]').first().setInputFiles(files);
  await button('200개 분류하기').click();
  const docs = page.getByRole('region',{name:'문서 종류 분류 결과'});
  await expect(docs.locator('tbody tr')).toHaveCount(200);
  await expect(button('매핑 진행하기')).toBeEnabled();
  await expect(docs.getByRole('img')).toHaveAttribute('aria-label',
    ['BOM','MPS','MRP','RCCP','CRP','MES','ERP','미분류'].map(kind=>kind+' 25개').join(', '));
  assert.equal(posted('/classifications/documents').length,8);
  assert.equal(posted('/ingest/db-match').length,0);
  await expect(button(/^(표 탐지|AI 매핑 실행|변환·검증 미리보기)$/)).toHaveCount(0);
  await shot('01-document-classification',docs);

  await button('매핑 진행하기').click();
  await expect(tab('DB 매칭')).toHaveAttribute('aria-selected','true');
  const progress = page.getByRole('region',{name:'DB 매칭 진행 상황'});
  await expect(progress.getByRole('progressbar')).toBeVisible();
  await shot('02-matching-progress',progress);
  await tab('문서 분류').click();
  await expect(docs.locator('tbody tr')).toHaveCount(200);
  await tab('DB 매칭').click();
  await expect.poll(()=>posted('/ingest/db-match').length,{timeout:120000}).toBeGreaterThan(4);
  await page.waitForTimeout(650);
  await page.reload();
  await expect(tab('DB 매칭')).toHaveAttribute('aria-selected','true');
  const results = page.getByRole('region',{name:'DB 매칭 결과'});
  await expect(results).toBeVisible({timeout:900000});
  await expect(results.getByText(/200개 파일 · 탐지/)).toBeVisible();
  await expect(progress).toHaveCount(0);
  assert.equal(posted('/ingest/xlsx-layout').length,0);
  assert.equal(posted('/ingest/mapping-suggestions').length,0);
  assert.equal(posted('/ingest/preview').length,0);
  assert.equal((await read('/batches')).total,0);
  const cards = results.locator('.mapping-counts');
  const summary = (await cards.innerText()).replace(/\s+/g,' ');
  const visibleStatuses = results.locator('.mapping-file-entry .st');
  assert.ok((await visibleStatuses.allTextContents()).every(text=>text.trim()==='사용자 확인 필요'));
  await shot('03-default-review-results',results);
  const [complete, confirmation, unsupported] = frozenOnly ? [377,119,94] : [428,124,38];
  for (const [label, count] of [['매칭 완료',complete],['사용자 확인 필요',confirmation],['등록 미지원',unsupported]]) {
    assert.match(summary,new RegExp(`${label}\\s*${count}\\s*건`));
  }
  console.log('Initial UI results:', summary);
  const statusTotals = {};
  const matchedSamples = [];
  for (const match of matchReplies.values()) for (const item of match.results) {
    statusTotals[item.status] = (statusTotals[item.status] ?? 0)+1;
    if (item.status==='MATCHED') matchedSamples.push([item.preview?.file?.name,item.entity,item.preview?.file?.meta?.conversion?.identical_duplicates ?? 0]);
  }
  console.log('Workbook replies:',matchReplies.size, 'Statuses:',statusTotals, 'Matched sample:',matchedSamples.slice(0,5));
  assert.ok(statusTotals.MATCHED > 0 && statusTotals.REVIEW > 0 && statusTotals.UNSUPPORTED > 0);
  if (frozenOnly) {
    assert.equal(matchReplies.size,200);
    assert.deepEqual(statusTotals,{MATCHED:385,REVIEW:111,UNSUPPORTED:94});
  }

  const filter = results.getByLabel('사용자 확인 필요만',{exact:true});
  const filesToReview = results.locator('details.mapping-file');
  const reviewed = (frozenOnly ? filesToReview.filter({hasText:'BOM_2027-01.xlsx'}) : filesToReview).first();
  await reviewed.locator('summary').click();
  await reviewed.getByRole('button').first().click();
  const column = results.locator('.mapping-editor').getByLabel('Component number 열의 표준 필드', {exact:true});
  await expect(column).toBeVisible();
  const response = page.waitForResponse(reply => new URL(reply.url()).pathname === '/ingest/db-match'
    && reply.request().method() === 'POST');
  await column.selectOption('component_id');
  const revised = await response;
  assert.equal(revised.status(), 200);
  expect((await revised.json()).results[0]).toMatchObject({status:'REVIEW', overrides:{component_id:expect.any(String)}});
  await expect(column).toHaveValue('component_id');
  assert.equal((await read('/batches')).total,0);
  await shot('04-manual-review',results.locator('.mapping-editor'));
  await page.waitForTimeout(650);
  const requests = posted('/ingest/db-match').length;
  await tab('문서 분류').click();
  await tab('DB 매칭').click();
  await expect.poll(() => page.evaluate(datasetId => new Promise((resolve, reject) => {
    const request = indexedDB.open('chungpamo-workspace-drafts', 1);
    request.onerror = () => reject(request.error);
    request.onsuccess = () => {
      const db = request.result;
      const saved = db.transaction('ingestion').objectStore('ingestion').get(datasetId);
      saved.onerror = () => { db.close(); reject(saved.error); };
      saved.onsuccess = () => { db.close(); resolve(saved.result?.intakeTab); };
    };
  }), scope), { intervals: [350], timeout: 15000 }).toBe('match');
  await page.reload();
  await expect(results).toBeVisible();
  await expect(column).toHaveValue('component_id');
  assert.equal(posted('/ingest/db-match').length,requests);

  await filter.uncheck();
  await expect(results.getByText('등록 미지원',{exact:true}).first()).toBeVisible();
  await shot('05-all-results',results);
  await expect(button(/매칭 완료 자료 등록·승인/)).toBeEnabled();
  page.once('dialog', dialog=>dialog.dismiss());
  await button(/매칭 완료 자료 등록·승인/).click();
  assert.equal((await read('/batches')).total,0);
  let supportBatches = support && !release ? await uploadSupport({ page, expect, support, read, shot, scope }) : [];
  page.once('dialog', dialog=>dialog.accept());
  await button(/매칭 완료 자료 등록·승인/).click();
  await expect(page.getByText(/등록·승인 \d+건 완료/)).toBeVisible({timeout:360000});
  const batchPage = await read('/batches?limit=200');
  const batches = batchPage.items;
  for (let offset=200; offset<batchPage.total; offset+=200) {
    batches.push(...(await read('/batches?limit=200&offset='+offset)).items);
  }
  const approved = batches.filter(batch=>batch.status==='APPROVED');
  if (frozenOnly) {
    assert.equal(approved.length,385);
    assert.ok(approved.every(batch=>batch.entity==='workbook_reference'));
  } else {
    assert.ok(approved.length > 0 && approved.some(batch=>batch.entity==='product'));
  }
  const reference = approved.find(batch => batch.entity==='workbook_reference');
  assert.ok(reference);
  const sourceRows = await read('/batches/'+reference.batch_id+'/workbook-records');
  assert.equal(sourceRows.total,reference.approved_record_count);
  assert.ok(sourceRows.items.length > 0);
  assert.ok(approved.length >= 200);
  assert.equal((await page.request.get(api+'/batches/'+reference.batch_id+'/workbook-records?dataset_id='+scope)).status(),200);
  assert.ok(sourceRows.items.every(row => row.source_sha256===reference.file.sha256 && row.source_row>0));
  const products = await read('/products');
  if (frozenOnly) assert.equal(products.total,0);
  else assert.ok(products.total > 0);
  assert.equal((await read('/demand/monthly')).total,0);
  const readiness = await read('/planning-inputs/readiness');
  assert.equal(readiness.reference_storage_available,true);
  assert.equal(readiness.approved_demand_rows,0);
  assert.equal(readiness.usable_forecast_executions,0);
  assert.ok(readiness.gaps.some(gap=>gap.input==='monthly_demand'));
  if (supportBatches.length) {
    for (const batch of supportBatches) {
      const persisted = await read('/batches/'+batch.batch_id);
      assert.equal(persisted.status,'APPROVED');
      assert.equal(persisted.file.sha256,batch.file.sha256);
    }
  } else {
    assert.ok(readiness.gaps.some(gap=>gap.input==='capacity'));
  }
  assert.ok(readiness.source_coverage.some(group=>group.reference_kind==='CAPACITY_OPERATION' && group.source_rows>539));
  if (!frozenOnly) assert.ok(readiness.example_links.length > 0);
  const coverage = readiness.source_coverage.reduce((s,g)=>({
    sourceRows:s.sourceRows+g.source_rows, itemLinks:s.itemLinks+g.approved_item_links,
    unitMatches:s.unitMatches+g.approved_unit_matches, bomParents:s.bomParents+g.approved_bom_parent_links,
    resourceLinks:s.resourceLinks+g.approved_resource_links,
  }),{sourceRows:0,itemLinks:0,unitMatches:0,bomParents:0,resourceLinks:0});
  console.log('Input readiness coverage:', coverage, 'approved:', readiness.approved_planning_rows,
    'gaps:',readiness.gaps.map(g=>g.input));
  if (frozenOnly) assert.equal(coverage.sourceRows,7444);
  const partialBatch = approved.find(batch=>batch.entity==='workbook_reference' && batch.file.name==='수정본 (14).xlsx');
  assert.ok(partialBatch);
  const partialDetail = await read('/batches/'+partialBatch.batch_id);
  const partial = partialDetail.validation.file.meta.reference_partial;
  assert.ok(partial.excluded_rows.length>0);
  const saved = await read('/batches/'+partialBatch.batch_id+'/workbook-records');
  assert.equal(saved.total,partial.accepted_rows);
  assert.ok(saved.items.every(row=>!partial.excluded_rows.includes(row.source_row)
    && row.values_json.date<=row.values_json.end_date));
  console.log('Verified CRP subset:',partial.accepted_rows,partial.excluded_rows.length);
  let formalDrafts = [], crossScopePayload;
  if (verifyLateBinding) {
    const changes = [];
    page.on('request', request => {
      if (request.method() === 'POST') changes.push(new URL(request.url()).pathname);
    });
    await page.getByText('저장된 원천의 업무 정보 확인',{exact:true}).click();
    const resolution = page.locator('details.intake-details').filter({has:page.getByText('저장된 원천의 업무 정보 확인',{exact:true})});
    await resolution.getByLabel('공통 확인 유형').selectOption('bom');
    const options = resolution.locator('input[type=checkbox]').filter({visible:true});
    await options.nth(0).check();
    await options.nth(1).check();
    await resolution.getByRole('button',{name:'적용 범위 미리보기'}).click();
    await expect(resolution.getByText('원천 데이터 저장 완료',{exact:true})).toHaveCount(2);
    await expect(resolution.getByText(/추가 업무 정보 확인 필요 ·/)).toHaveCount(2);
    await shot('17-stored-source-bulk-preview',resolution);
    const appliedResponse = page.waitForResponse(response => response.url().includes('/batches/late-binding/apply'));
    page.once('dialog', dialog => dialog.accept());
    await resolution.getByRole('button',{name:'확인 후 초안 재검증'}).click();
    const applied = await appliedResponse;
    assert.equal(applied.status(),200, await applied.text());
    formalDrafts = (await applied.json()).targets;
    await expect(resolution.getByText('2개 정식 초안 재검증 완료 · 승인 가능 0개',{exact:true})).toBeVisible();
    assert.ok(formalDrafts.every(row=>row.draft_id && row.draft_version===1 && row.formal_status==='NEEDS_BUSINESS_EVIDENCE'));
    const evidence = await read('/batches/'+formalDrafts[0].draft_id);
    assert.equal(evidence.validation.file.meta.formal_resolution.source_batch_id,formalDrafts[0].source_batch_id);
    const originalBatch = await read('/batches/'+formalDrafts[0].source_batch_id);
    crossScopePayload = {entity:'bom', reviewed_by:'TEST-REVIEWER', targets:[{
      source_batch_id:originalBatch.batch_id, expected_version:originalBatch.version,
      expected_source_sha256:originalBatch.file.sha256, selection:originalBatch.workbook_scope.selection,
    }]};
    const approval = await page.request.post(api+'/batches/'+formalDrafts[0].draft_id+'/approve?dataset_id='+scope,{
      data:{approved_by:'TEST-REVIEWER',expected_result_digest:evidence.result_digest,expected_source_sha256:evidence.file.sha256},
    });
    assert.equal(approval.status(),409);
    const sales = approved.find(batch=>batch.workbook_scope?.kind==='SALES_ORDER');
    assert.ok(sales);
    const salesPreview = await page.request.post(api+'/ingest/transformations/stored-sales/preview?dataset_id='+scope,{
      data:{targets:[{source_batch_id:sales.batch_id,expected_version:sales.version,
        expected_source_sha256:sales.file.sha256,selection:sales.workbook_scope.selection}],
        policy:{dataset_id:scope,user_confirmed:true,
          columns:{order_date:'수주일자',product_id:'품번',quantity:'수량',unit:'단위',
            status:'거래상태',order_id:'수주번호',line_id:'행번호'}},use_approved_master:false},
    });
    assert.equal(salesPreview.status(),422, await salesPreview.text());
    assert.equal((await salesPreview.json()).detail.code,'TRANSFORM_MAPPING_HOLD');
    assert.equal((await read('/demand/monthly')).total,0);
    const calculation = await read('/batches/'+partialBatch.batch_id+'/workbook-calculations');
    assert.equal(calculation.total,saved.total);
    assert.ok(calculation.items.every(row=>Object.keys(row.calculated_values).every(key=>!(key in row.values_json))));
    assert.deepEqual(changes.filter(p=>p.startsWith('/ingest/db-match') || p==='/batches'),[]);
    assert.equal((await read('/boms')).total,0);
  }
  console.log('Rechecks:',rechecks);
  console.log('Approved batch sample:', approved.slice(0,8).map(batch=>[batch.file.name,batch.entity,batch.approved_record_count]),
    'Totals:', {batches:batches.length,products:products.total, referenceBatches:approved.filter(b=>b.entity==='workbook_reference').length});
  await shot('06-registered-approved');
  await tab('문서 분류').click();
  const [other] = await Promise.all([page.context().waitForEvent('page'),page.getByRole('link',{name:'새 작업에서 시작'}).click()]);
  await expect(other.locator('input[type=file]').first()).toBeAttached();
  const otherScope = await other.evaluate(()=>sessionStorage.getItem('chungpamo.upload-workspace.v1'));
  assert.notEqual(otherScope,scope);
  await expect.poll(async () => (await other.request.get(api+'/batches?dataset_id='+otherScope)).status()).toBe(200);
  assert.equal((await read('/batches',otherScope)).total,0);
  const emptyReadiness = await read('/planning-inputs/readiness',otherScope);
  assert.deepEqual(emptyReadiness.source_coverage,[]);
  assert.deepEqual(emptyReadiness.example_links,[]);
  assert.equal((await page.request.get(api+'/batches/'+approved[0].batch_id+'?dataset_id='+otherScope)).status(),404);
  assert.equal((await page.request.get(api+'/batches/'+reference.batch_id+'/workbook-records?dataset_id='+otherScope)).status(),404);
  if (crossScopePayload) assert.equal((await page.request.post(api+'/batches/late-binding/preview?dataset_id='+otherScope,
    { data: crossScopePayload })).status(),404);
  await other.close();

  await page.goto(web+'/#forecast');
  await expect(page.getByText(/승인된 월별 수요 0행입니다/)).toBeVisible();
  await expect(button('예측 실행')).toBeDisabled();
  await shot('07-forecast-input-missing');
  await page.goto(web+'/#plan');
  await expect(page.getByText('먼저 수요 예측을 실행해야 합니다.',{exact:true})).toBeVisible();
  await shot('08-plan-input-missing');
  let supportResult, resolution, schemaBefore, schemaResult;
  if (release) {
    const before = await recheckOriginalReviews({ request: page.request, api, scope, approved, matches: matchReplies });
    if (schemaFirst) schemaBefore = await previewBeforeMasters(page, api, scope, approved, matchReplies);
    await page.goto(web+'/#ingest');
    supportBatches = await uploadSupport({ page, expect, support, read, shot, scope });
    const after = await recheckOriginalReviews({ request: page.request, api, scope, approved, matches: matchReplies });
    resolution = { before, after };
    console.log('Read-only original review replay:', resolution);
    assert.equal((await read('/demand/monthly')).total,0);
  }
  if (support) supportResult = await runSupport({ page, expect, web, support, read, shot, approved: supportBatches });
  if (schemaFirst) schemaResult = { before_master: schemaBefore, ...await verifySchemaFirst({ page, expect, web, api, scope, read, shot }) };

  await page.goto(web+'/#ingest');
  await tab('문서 분류').click();
  await expect(docs.locator('tbody tr')).toHaveCount(support ? 208 : 200);
  page.once('dialog', dialog=>dialog.accept());
  await button('결과 비우기').click();
  await expect(docs).toHaveCount(0);
  assert.equal((await read('/batches/'+approved[0].batch_id)).status,'APPROVED');
  await shot('16-explicit-reset');
  assert.deepEqual(pages,[]);
  if (frozenOnly && captures) {
    await fs.writeFile(path.join(captures,'result.json'),JSON.stringify({dataset_id:scope,input_files:files.length,candidates:590,initial:statusTotals,
      manual_column_edits:1,automatic_approved:approved.length,source_rows:coverage.sourceRows,
      input_demand_rows:readiness.approved_demand_rows,forecast_can_run:false,plan_can_run:false,
      late_binding_drafts:formalDrafts.length, late_binding_resolved:formalDrafts.filter(row=>row.formal_status==='READY_FOR_APPROVAL').length,
      late_binding_user_actions:verifyLateBinding ? {target_selections:2,previews:1,positive_confirmations:1} : undefined,
      support_result:supportResult, resolution_replay:resolution, schema_first:schemaResult},null,2));
  }
} catch (error) {
  if (captures) {
    await fs.mkdir(captures,{recursive:true});
    await page.screenshot({path:path.join(captures,'failure.png')}).catch(() => {});
  }
  throw error;
} finally {
  console.log('Match HTTP:',posted('/ingest/db-match').map(event=>event[2]).reduce((counts,status)=>
    ({...counts,[status]:(counts[status]??0)+1}),{}));
  await browser.close();
}
