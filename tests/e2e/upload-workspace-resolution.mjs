import assert from 'node:assert/strict';

const canonicalRange = range => JSON.stringify(Object.entries(range).sort(([a],[b])=>a.localeCompare(b)));
const key = (sha, range) => sha + ':' + canonicalRange(range);

export function storedReviewTargets(approved, matches) {
  // This panel derives scopes from live match and stored-source responses, without loading gold as evidence.
  const sources = new Map(approved.filter(batch => batch.workbook_scope).map(batch =>
    [key(batch.file.sha256, batch.workbook_scope.selection), batch]));
  const groups = { bom: [], inventory: [] };
  for (const match of matches.values()) {
    for (const row of match.results) {
      if (row.status !== 'REVIEW' || !Object.hasOwn(groups, row.entity)) continue;
      const stored = sources.get(key(match.source_sha256, row.table_selection));
      assert.ok(stored, 'Held candidate must have an exact saved source range.');
      groups[row.entity].push({ source_batch_id: stored.batch_id, expected_version: stored.version,
        expected_source_sha256: stored.file.sha256, selection: stored.workbook_scope.selection });
    }
  }
  assert.deepEqual([groups.bom.length, groups.inventory.length], [91, 7]);
  return groups;
}

export async function recheckOriginalReviews({ request, api, scope, approved, matches }) {
  const groups = storedReviewTargets(approved, matches);
  const out = {};
  for (const [entity, targets] of Object.entries(groups)) {
    const counts = { checked: 0, ready: 0, blocker_codes: {} };
    for (let i = 0; i < targets.length; i += 20) {
      const res = await request.post(api + '/batches/late-binding/preview?dataset_id=' + scope, {
        data: { entity, reviewed_by: 'TEST-REVIEWER', targets: targets.slice(i, i + 20) },
      });
      assert.equal(res.status(), 200, await res.text());
      const { targets: checked } = await res.json();
      assert.equal(checked.length, targets.slice(i, i + 20).length);
      counts.checked += checked.length;
      for (const row of checked) {
        assert.equal(row.source_status, 'SOURCE_STORED');
        counts.ready += Number(row.formal_status === 'READY_FOR_APPROVAL');
        for (const code of row.blockers) counts.blocker_codes[code] = 1 + (counts.blocker_codes[code] ?? 0);
      }
    }
    out[entity] = counts;
  }
  const sales = approved.filter(batch => batch.workbook_scope?.kind === 'SALES_ORDER');
  assert.equal(sales.length, 3);
  out.sales = { checked: sales.length, ready: 0, mapping_hold: 0 };
  for (const batch of sales) {
    const result = await request.post(api+'/ingest/transformations/stored-sales/preview?dataset_id='+scope,{
      data: { targets: [{ source_batch_id: batch.batch_id, expected_version: batch.version,
        expected_source_sha256: batch.file.sha256, selection: batch.workbook_scope.selection }],
      policy: { dataset_id: scope, user_confirmed: true, columns: { order_date: '수주일자', product_id: '품번',
        quantity: '수량', unit: '단위', status: '거래상태', order_id: '수주번호', line_id: '행번호' } },
      use_approved_master: true },
    });
    assert.equal(result.status(), 422, await result.text());
    assert.equal((await result.json()).detail.code, 'TRANSFORM_MAPPING_HOLD');
    out.sales.mapping_hold++;
  }
  return out;
}
