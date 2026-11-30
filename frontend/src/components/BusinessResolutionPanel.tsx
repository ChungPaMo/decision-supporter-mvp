import { FormEvent, useState } from 'react';
import { failure, Notice } from '../app/core';
import { apiClient } from '../services/api';
import type { BatchDetail } from '../types/api';
import type { ResolutionCommand, ResolutionEntity, ResolutionPreview, ResolutionTarget, StoredBatch } from '../types/businessResolution';
import { describeSelection } from './XlsxRangePicker';

export interface ResolutionOption {
  id: string;
  name: string;
  entity: ResolutionEntity;
  target: ResolutionTarget;
}

const STATUS = {
  NEEDS_BUSINESS_EVIDENCE: '추가 업무 정보 확인 필요',
  READY_FOR_APPROVAL: '정식 승인 가능',
  PLANNING_APPROVED: '생산계획 활용 가능',
  APPROVED_INACTIVE: '정식 승인 완료 · 비활성 BOM',
};

const UNITS = ['EA', 'kg', 'g', 't', 'h', 'min'];

export default function BusinessResolutionPanel({ options, masters, actor, disabled, onChanged }: {
  options: ResolutionOption[];
  masters: Array<StoredBatch & { name: string }>;
  actor: string;
  disabled: boolean;
  onChanged: (results: BatchDetail[]) => void;
}) {
  const [entity, setEntity] = useState<ResolutionEntity | 'master'>(options.length ? options[0].entity : 'master');
  const [checked, setChecked] = useState<string[]>([]);
  const [attach, setAttach] = useState(false);
  const [plan, setPlan] = useState<{ command: ResolutionCommand; result: ResolutionPreview } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const available = options.filter(option => option.entity === entity);
  const selected = available.filter(option => checked.includes(option.id));
  const selectedMasters = masters.filter(master => checked.includes(master.batch_id));
  const count = entity === 'master' ? selectedMasters.length : selected.length;
  const canSubmit = count > 0 && count <= 20 && /^[A-Za-z0-9][A-Za-z0-9_.-]{1,59}$/.test(actor);

  async function run(work: () => Promise<void>) {
    setBusy(true); setError(''); setMessage('');
    try { await work(); }
    catch (e) { setError(failure(e)); setPlan(null); }
    finally { setBusy(false); }
  }

  function preview(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (entity === 'master') return;
    const values = new FormData(event.currentTarget);
    const value = (key: string) => String(values.get(key) ?? '').trim();
    const scopes = selected.map(option => ({ product_id: value('product-' + option.id), bom_id: value('bom-' + option.id) }));
    const command: ResolutionCommand = { entity, reviewed_by: actor, targets: selected.map((option, i) => ({
      ...option.target, ...(attach && entity === 'bom' ? { bom_scope: scopes[i] } : {}),
    })) };
    if (attach) {
      command.organization_scope = value('organization');
      command.evidence_ref = value('evidence');
      command.evidence = entity === 'bom'
        ? { kind: 'bom', ...scopes[0], bom_version: value('version'), base_qty: value('quantity'), base_unit: value('unit'),
            valid_from: value('from'), valid_to: value('to') || undefined, release_status: 'APPROVED', is_active: values.has('active') }
        : { kind: 'inventory', as_of_date: value('as-of'), warehouse_scope: 'COMPANY_TOTAL',
            allocation_column: value('allocation'), unit: value('unit') || undefined };
    }
    void run(async () => { setPlan({ command, result: await apiClient.previewBusinessResolution(command) }); });
  }

  const apply = () => {
    if (!plan || plan.command.reviewed_by !== actor || plan.command.targets.some(target =>
      !selected.some(option => option.target.source_batch_id === target.source_batch_id))) return;
    if (!window.confirm('표시된 원천과 검증 결과를 확인했나요? 정식 초안에 반영되며 승인 단계는 별도입니다.')) return;
    void run(async () => {
      const result = await apiClient.applyBusinessResolution(plan.command, plan.result.preview_digest);
      const drafts = await Promise.all(result.targets.flatMap(row => row.draft_id ? [apiClient.getBatch(row.draft_id)] : []));
      onChanged(drafts);
      setPlan(null);
      setMessage(`${drafts.length}개 정식 초안 재검증 완료 · 승인 가능 ${drafts.filter(d => d.status === 'READY_FOR_APPROVAL').length}개`);
    });
  };

  return <details className="panel intake-details">
    <summary>저장된 원천의 업무 정보 확인</summary>
    <div className="body stack">
      <p className="muted">원천 저장이 끝난 표를 선택해 업무 정보를 연결하거나 정식 초안만 재검증하세요.</p>
      <label className="field">공통 확인 유형<select value={entity} disabled={busy || disabled}
        onChange={event => { setEntity(event.target.value as typeof entity); setChecked([]); setPlan(null); setAttach(false); }}>
        <option value="bom">BOM 개정·효력</option><option value="inventory">재고 기준일·창고 범위</option>
        <option value="master">저장한 품목 마스터 충돌</option>
      </select></label>
      <div className="tablewrap scrollbox" style={{ maxHeight: 210 }}>
        {(entity === 'master' ? masters.map(item => ({ id: item.batch_id, title: item.name })) :
          available.map(item => ({ id: item.id, title: `${item.name} · ${describeSelection(item.target.selection)}` })))
          .map(item => <div key={item.id}><label className="mapping-check">
            <input type="checkbox" disabled={busy || disabled || (count >= 20 && !checked.includes(item.id))}
              checked={checked.includes(item.id)} onChange={e => {
                setChecked(e.target.checked ? [...checked, item.id] : checked.filter(key => key !== item.id)); setPlan(null);
              }} /> {item.title}
          </label></div>)}
        {!(entity === 'master' ? masters.length : available.length) && <p className="muted">이 유형에서 저장된 검토 대상이 없습니다.</p>}
      </div>
      {entity === 'master' ? <button className="btn" type="button" disabled={disabled || busy || !canSubmit}
        onClick={() => {
          if (!window.confirm(`선택한 품목 마스터 ${count}개를 기존 설정대로 재검증할까요?`)) return;
          void run(async () => {
            const results = await apiClient.bulkRecheckBatches(selectedMasters.map(({ name: _name, ...target }) => target));
            onChanged(results); setMessage(`${results.length}개 품목 마스터 재검증 완료`);
          });
        }}>선택 마스터 재검증</button> : <form className="stack" onSubmit={preview} onChange={() => setPlan(null)}>
        <fieldset className="stack" disabled={disabled || busy}>
          <label className="mapping-check"><input type="checkbox" checked={attach} onChange={e => setAttach(e.target.checked)} /> 확인한 업무 근거 연결</label>
          {attach && <>
            <label className="field">조직 범위<input name="organization" required maxLength={160} /></label>
            <label className="field">승인·검증 문서 번호<input name="evidence" required maxLength={160} /></label>
            {entity === 'bom' ? <>
              {selected.map(option => <fieldset key={option.id}><legend>{option.name} · {describeSelection(option.target.selection)}</legend>
                <label className="field">부모 품목<input name={`product-${option.id}`} required maxLength={160} /></label>
                <label className="field">BOM 식별자<input name={`bom-${option.id}`} required maxLength={160} /></label>
              </fieldset>)}
              <label className="field">승인된 판본<input name="version" required maxLength={160} /></label>
              <label className="field">효력 시작일<input name="from" required type="date" /></label>
              <label className="field">효력 종료일<input name="to" type="date" /></label>
              <label className="field">기준 생산량<input name="quantity" required type="number" min="0.000001" step="0.000001" /></label>
              <label className="mapping-check"><input type="checkbox" name="active" /> 승인 근거에서 활성으로 확인됨</label>
            </> : <>
              <label className="field">재고 기준일<input name="as-of" required type="date" /></label>
              <label className="field">확인한 할당재고 원본 열<input name="allocation" required maxLength={160} /></label>
              <label className="mapping-check"><input type="checkbox" required /> 이 자료가 해당 날짜의 전사 창고 합계임을 확인했습니다</label>
            </>}
            <label className="field">{entity === 'bom' ? '기준 생산 단위' : '자료에 적용할 확인 단위'}
              <select name="unit" required={entity === 'bom'}><option value="">선택</option>{UNITS.map(unit => <option key={unit}>{unit}</option>)}</select>
            </label>
          </>}
          <button className="btn" disabled={!canSubmit} type="submit">적용 범위 미리보기</button>
        </fieldset>
      </form>}
      {plan && <div className="stack">
        <table className="tbl"><thead><tr><th>원본 표</th><th>원천 상태</th><th>정식 상태</th><th>남은 확인</th></tr></thead>
          <tbody>{plan.result.targets.map(row => <tr key={row.source_batch_id}><td>{row.source_name} · {describeSelection(row.selection)}</td>
            <td>원천 데이터 저장 완료</td><td>{STATUS[row.formal_status]} · {row.projected_records}행</td><td>{row.blockers.join(', ') || '없음'}</td></tr>)}</tbody></table>
        <button type="button" className="btn primary" disabled={busy || disabled || plan.command.reviewed_by !== actor ||
          plan.result.targets.some(row => row.blockers.some(code => code.startsWith('EVIDENCE_')))} onClick={apply}>확인 후 초안 재검증</button>
      </div>}
      {error && <Notice tone="bad">{error}</Notice>}
      {message && <Notice tone="ok">{message}</Notice>}
    </div>
  </details>;
}
