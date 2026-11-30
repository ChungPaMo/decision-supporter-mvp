import assert from 'node:assert/strict';
import { storedReviewTargets } from './upload-workspace-resolution.mjs';

const policy = { organization: 'CHUNGPAMO', site: 'P1', effective_from: '2027-01-01',
  activation: 'INACTIVE', unit_conversion: 'EXACT' };

function counts(reply) {
  return {
    examined: reply.targets.length,
    ready: reply.targets.filter(row => row.formal_status === 'READY_FOR_APPROVAL').length,
    blocked: reply.targets.filter(row => row.formal_status === 'NEEDS_BUSINESS_EVIDENCE').length,
    codes: reply.targets.flatMap(row => row.blockers).reduce((acc, code) => ({ ...acc, [code]: (acc[code] ?? 0) + 1 }), {}),
  };
}

export async function previewBeforeMasters(page, api, scope, approved, matches) {
  const response = await page.request.post(api + '/batches/late-binding/preview?dataset_id=' + scope, {
    data: { entity: 'bom', reviewed_by: 'TEST-REVIEWER', targets: storedReviewTargets(approved, matches).bom,
      new_bom_policy: policy },
  });
  assert.equal(response.status(), 200, await response.text());
  const result = counts(await response.json());
  assert.deepEqual([result.examined, result.ready, result.blocked], [91, 0, 91]);
  return result;
}

export async function verifySchemaFirst({ page, expect, web, api, scope, read, shot }) {
  await page.goto(web + '/#ingest');
  await page.getByRole('tab', { name: 'DB 매칭', exact: true }).click();
  const panel = page.locator('details.intake-details').filter({ has: page.getByText('저장된 원천의 업무 정보 확인', { exact: true }) });
  if (!(await panel.evaluate(element => element.open))) await panel.locator(':scope > summary').click();
  await panel.getByLabel('공통 확인 유형').selectOption('bom');
  const activeBefore = await read('/boms?active_only=true');
  const originalPlans = await read('/plan-executions');
  await panel.getByLabel('BOM 처리 방식').selectOption('new');
  await panel.getByRole('button', { name: '이 정책으로 BOM 표 모두 선택' }).click();
  await panel.getByLabel('대상 조직 코드').fill(policy.organization);
  await panel.getByLabel('대상 사업장 코드').fill(policy.site);
  await panel.getByLabel('신규 적용 기준일').fill(policy.effective_from);
  const response = page.waitForResponse(r => r.url().includes('/batches/late-binding/preview') && r.request().method() === 'POST');
  await panel.getByRole('button', { name: '신규 등록 미리보기' }).click();
  const previewResponse = await response;
  assert.equal(previewResponse.status(), 200, await previewResponse.text());
  const preview = await previewResponse.json();
  const summary = counts(preview);
  assert.deepEqual([summary.examined, summary.ready, summary.blocked], [91, 2, 89]);
  const eligible = preview.targets.filter(row => row.formal_status === 'READY_FOR_APPROVAL');
  assert.equal(new Set(eligible.map(row => row.planned_bom_id)).size, 2);
  assert.ok(eligible.every(row => row.product_id === 'CP-N2-3030' && row.projected_records === 5));
  const summaryText = panel.getByText('2개 초안 준비 가능 · 89개 예외');
  await expect(summaryText).toBeVisible();
  await shot('18-schema-first-preview', panel);
  await shot('22-schema-first-results', summaryText);
  assert.deepEqual(await read('/boms'), activeBefore);

  const request = previewResponse.request().postDataJSON();
  const scoped = '/batches/late-binding/preview?dataset_id=' + scope;
  const active = await page.request.post(api + scoped, {
    data: { ...request, new_bom_policy: { ...policy, activation: 'ACTIVE_IF_NO_OVERLAP' } },
  });
  assert.equal(active.status(), 200, await active.text());
  assert.equal(counts(await active.json()).ready, 0);
  const incomplete = await page.request.post(api + '/batches/late-binding/apply?dataset_id=' + scope, {
    data: { ...request, preview_digest: preview.preview_digest },
  });
  assert.equal(incomplete.status(), 422);

  const simulation = panel.locator('details').filter({ has: page.getByText('시뮬레이션에서만 사용', { exact: true }) });
  await simulation.locator(':scope > summary').click();
  await simulation.getByLabel('시뮬레이션 BOM').selectOption(eligible[0].source_batch_id);
  await simulation.getByLabel('선택 BOM과 신규 적용일을 시뮬레이션 가정으로 확인했습니다').check();
  async function simulate(label) {
    const pending = page.waitForResponse(r => r.url().includes('/batches/bom-simulation') && r.request().method() === 'POST');
    await simulation.getByRole('button', { name: label }).click();
    const res = await pending;
    assert.equal(res.status(), 200, await res.text());
    return { reply: await res.json(), command: res.request().postDataJSON() };
  }
  const { reply: scenario, command: firstScenario } = await simulate('BOM 시뮬레이션 계산');
  assert.equal(scenario.mode, 'SIMULATION_ONLY');
  assert.equal(scenario.persisted, false);
  assert.equal(scenario.baseline.result.plans.length, 3);
  assert.equal(scenario.sources[0].target.source_batch_id, eligible[0].source_batch_id);
  assert.equal(scenario.sources[0].records.length, 5);
  const { reply: changed } = await simulate('시뮬레이션 What-if 계산');
  assert.equal(changed.scenario_id, scenario.scenario_id);
  assert.equal(changed.baseline_digest, scenario.baseline_digest);
  assert.equal(changed.what_if.result.plans.length, 3);
  await expect(simulation.getByText('What-if · ' + changed.what_if.result.status, { exact: true })).toBeVisible();
  await shot('19-schema-first-simulation', simulation);
  const simulationUrl = api + '/batches/bom-simulation?dataset_id=' + scope;
  const alternative = { ...firstScenario, targets: request.targets.filter(row => row.source_batch_id === eligible[1].source_batch_id) };
  const replay = await page.request.post(simulationUrl, { data: alternative });
  assert.equal(replay.status(), 200, await replay.text());
  const secondScenario = await replay.json();
  assert.notEqual(secondScenario.scenario_id, scenario.scenario_id);
  assert.equal(secondScenario.baseline.result.plans.length, 3);
  const wrongBaseline = await page.request.post(simulationUrl, { data: { ...alternative,
    expected_baseline_digest: scenario.baseline_digest, overrides: { demand_multiplier: '1.2' } } });
  assert.equal(wrongBaseline.status(), 409);
  assert.deepEqual(await read('/boms?active_only=true'), activeBefore);
  assert.deepEqual(await read('/plan-executions'), originalPlans);
  assert.equal((await page.request.get(api + '/plan-executions/' + scenario.scenario_id + '?dataset_id=' + scope)).status(), 404);

  const applyResponse = page.waitForResponse(r => r.url().includes('/batches/late-binding/apply') && r.request().method() === 'POST');
  page.once('dialog', dialog => dialog.accept());
  await panel.getByRole('button', { name: '확인 후 신규 BOM 초안 만들기' }).click();
  const applied = await applyResponse;
  assert.equal(applied.status(), 200, await applied.text());
  const drafts = (await applied.json()).targets.filter(row => row.formal_status === 'READY_FOR_APPROVAL');
  assert.equal(drafts.length, 2);
  assert.equal((await read('/boms')).total, activeBefore.total);
  const draftNotice = panel.getByText(/신규 BOM 초안 2개 준비/);
  await expect(draftNotice).toBeVisible();
  await shot('20-schema-first-drafts', draftNotice);
  const details = page.locator('details.intake-details').filter({ has: page.getByText('등록·승인 내역과 추가 자료', { exact: true }) });
  if (!(await details.evaluate(element => element.open))) await details.locator(':scope > summary').click();
  for (const draft of drafts) {
    const pending = page.waitForResponse(r => r.url().includes('/batches/' + draft.draft_id + '/approve'));
    const row = details.getByRole('row').filter({ has: page.getByText(draft.source_name, { exact: true }) })
      .filter({ has: page.getByRole('button', { name: '승인', exact: true }) });
    await row.getByRole('button', { name: '승인', exact: true }).click();
    const approval = await pending;
    assert.equal(approval.status(), 200, await approval.text());
    assert.equal(approval.request().postDataJSON().expected_source_sha256, draft.selection.source_sha256);
    const approved = await approval.json();
    assert.equal(approved.status, 'APPROVED');
    assert.equal(approved.approved_record_count, 5);
    assert.equal(approved.validation.file.meta.formal_resolution.evidence_origin, 'TARGET_SYSTEM_POLICY');
    assert.equal(approved.validation.file.meta.new_bom_import.mode, 'NEW_MASTER');
  }
  const wrongScope = await page.request.post(api + scoped,
    { data: { ...request, new_bom_policy: { ...policy, site: 'OTHER' } } });
  assert.equal(wrongScope.status(), 409);
  const headers = (await read('/boms')).items.filter(bom => bom.bom_id.startsWith('NEW-'));
  assert.equal(headers.length, 2);
  assert.ok(headers.every(bom => !bom.is_active));
  assert.deepEqual(await read('/boms?active_only=true'), activeBefore);
  const approvedRow = details.getByRole('row').filter({ has: page.getByText(drafts.at(-1).source_name, { exact: true }) })
    .filter({ has: page.getByText('승인됨', { exact: true }) }).first();
  await expect(approvedRow).toBeVisible();
  await shot('21-schema-first-approved', approvedRow);
  return { after_master: summary, active_variant_ready: 0, approved: 2, approved_lines: 10,
    business_policy_actions: { mode_selections: 1, select_all: 1, policy_field_entries: 3, preview: 1,
      apply: 1, shared_policy_confirmation: 1, batch_approvals: 2, total_after_opening_panels: 10 },
    simulation: { studied_product: eligible[0].product_id, candidates_in_preview: 2, scenario_runs: 2,
      base: scenario.baseline.result.plans.length, what_if: changed.what_if.result.plans.length,
      base_status: scenario.baseline.result.status, alt_status: secondScenario.baseline.result.status,
      what_if_status: changed.what_if.result.status, persisted: false } };
}
