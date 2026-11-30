import { FormEvent, useState } from 'react';
import { failure, Notice } from '../app/core';
import { apiClient } from '../services/api';
import type { BatchDetail } from '../types/api';
import type { ResolutionCommand, ResolutionEntity, ResolutionPreview, ResolutionTarget, StoredBatch } from '../types/businessResolution';
import { describeSelection } from './XlsxRangePicker';
import BomSimulationPanel from './BomSimulationPanel';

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
const IMPORT_BLOCKERS: Record<string, string> = {
  NEW_BOM_PARENT_AMBIGUOUS: '원본에서 모품목 하나를 확인해야 합니다.',
  NEW_BOM_PARENT_NOT_APPROVED: '모품목의 승인 기준정보가 없습니다.',
  NEW_BOM_COMPONENT_NOT_APPROVED: '구성품의 승인 기준정보가 없습니다.',
  NEW_BOM_LEGACY_RELEASE_PRESENT: '원본에 있는 개정 정보의 복원 경로를 사용하세요.',
  NEW_BOM_EXISTING_RESOLUTION: '이미 적용한 근거 또는 정책이 있습니다.',
  NEW_BOM_MULTIPLE_ACTIVE_CHOICES: '같은 모품목의 활성 후보가 둘 이상입니다.',
  BOM_ACTIVE_OVERLAP: '기존 활성 BOM과 효력 기간이 겹칩니다.',
  BOM_MULTILEVEL_UNSUPPORTED: '정식 다단계 전개에 필요한 정보 또는 기능이 없습니다.',
  BOM_BASIS_UNKNOWN: '원본에 모품목 기준량 또는 단위가 없습니다.',
  BOM_SOURCE_INCOMPLETE: '원본의 구성품, 수량, 또는 단위를 확인해야 합니다.',
  BOM_UNIT_INCOMPATIBLE: '승인 품목 단위와 일치하지 않습니다.',
  LOSS_SCALE_UNKNOWN: '원본 손실률의 단위를 확인해야 합니다.',
};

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
  const [newBom, setNewBom] = useState(false);
  const [plan, setPlan] = useState<{ command: ResolutionCommand; result: ResolutionPreview } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const available = options.filter(option => option.entity === entity);
  const selected = available.filter(option => checked.includes(option.id));
  const selectedMasters = masters.filter(master => checked.includes(master.batch_id));
  const count = entity === 'master' ? selectedMasters.length : selected.length;
  const limit = newBom ? 100 : 20;
  const canSubmit = count > 0 && count <= limit && /^[A-Za-z0-9][A-Za-z0-9_.-]{1,59}$/.test(actor);
  const displayed = newBom ? [...(plan?.result.targets ?? [])].sort((a, b) =>
    Number(a.formal_status === 'NEEDS_BUSINESS_EVIDENCE') - Number(b.formal_status === 'NEEDS_BUSINESS_EVIDENCE')
    || a.source_name.localeCompare(b.source_name)) : plan?.result.targets ?? [];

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
    if (newBom) {
      command.new_bom_policy = {
        organization: value('destination-organization'), site: value('destination-site'), effective_from: value('destination-date'),
        activation: values.has('activate') ? 'ACTIVE_IF_NO_OVERLAP' : 'INACTIVE',
        unit_conversion: value('unit-conversion') === 'SI_MASS' ? 'SI_MASS' : 'EXACT',
      };
    } else if (attach) {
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
    if (!window.confirm(plan.command.new_bom_policy
      ? '이 조직·사업장의 신규 적용일과 단위 정책을 확인했나요? 검증된 표의 초안만 생성하며 승인은 별도입니다.'
      : '표시된 원천과 검증 결과를 확인했나요? 정식 초안에 반영되며 승인 단계는 별도입니다.')) return;
    void run(async () => {
      const result = await apiClient.applyBusinessResolution(plan.command, plan.result.preview_digest);
      const drafts = await Promise.all(result.targets.flatMap(row => row.draft_id &&
        (!plan.command.new_bom_policy || row.formal_status === 'READY_FOR_APPROVAL') ? [apiClient.getBatch(row.draft_id)] : []));
      onChanged(drafts);
      setPlan(null);
      setMessage(plan.command.new_bom_policy ? `신규 BOM 초안 ${drafts.length}개 준비 · 등록·승인 내역에서 확인하세요.`
        : `${drafts.length}개 정식 초안 재검증 완료 · 승인 가능 ${drafts.filter(d => d.status === 'READY_FOR_APPROVAL').length}개`);
    });
  };

  return <details className="panel intake-details">
    <summary>저장된 원천의 업무 정보 확인</summary>
    <div className="body stack">
      <p className="muted">원천 저장이 끝난 표를 선택해 업무 정보를 연결하거나 정식 초안만 재검증하세요.</p>
      <label className="field">공통 확인 유형<select value={entity} disabled={busy || disabled}
        onChange={event => { setEntity(event.target.value as typeof entity); setChecked([]); setPlan(null); setAttach(false); setNewBom(false); }}>
        <option value="bom">BOM 개정·효력</option><option value="inventory">재고 기준일·창고 범위</option>
        <option value="master">저장한 품목 마스터 충돌</option>
      </select></label>
      {entity === 'bom' && <label className="field">BOM 처리 방식
        <select value={newBom ? 'new' : 'restore'} disabled={busy || disabled} onChange={event => {
          setNewBom(event.target.value === 'new'); setAttach(false); setChecked([]); setPlan(null);
        }}>
          <option value="restore">기존 승인 근거 연결</option><option value="new">우리 시스템의 신규 BOM으로 등록</option>
        </select>
      </label>}
      {newBom && <button type="button" className="btn" disabled={disabled || busy || available.length === 0 || available.length > limit}
        onClick={() => { setChecked(available.map(item => item.id)); setPlan(null); }}>이 정책으로 BOM 표 모두 선택</button>}
      <div className="tablewrap scrollbox" style={{ maxHeight: 210 }}>
        {(entity === 'master' ? masters.map(item => ({ id: item.batch_id, title: item.name })) :
          available.map(item => ({ id: item.id, title: `${item.name} · ${describeSelection(item.target.selection)}` })))
          .map(item => <div key={item.id}><label className="mapping-check">
            <input type="checkbox" disabled={busy || disabled || (count >= limit && !checked.includes(item.id))}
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
          {newBom ? <>
            <label className="field">대상 조직 코드<input name="destination-organization" required pattern="[A-Z0-9_\-]{1,40}" /></label>
            <label className="field">대상 사업장 코드<input name="destination-site" required pattern="[A-Z0-9_\-]{1,40}" /></label>
            <label className="field">신규 적용 기준일<input name="destination-date" required type="date" /></label>
            <label className="field">단위 정책<select name="unit-conversion"><option value="EXACT">승인 마스터 단위와 일치</option>
              <option value="SI_MASS">g·kg·t 정확 환산 허용</option></select></label>
            <label className="mapping-check"><input type="checkbox" name="activate" /> 정식 승인 시 겹치는 활성 BOM이 없으면 활성화</label>
            <p className="muted">내부 번호와 최초 개정은 자동 발급됩니다. 기본은 비활성 등록이며 승인 전에는 업무 테이블에 반영되지 않습니다.</p>
          </> : <label className="mapping-check"><input type="checkbox" checked={attach} onChange={e => setAttach(e.target.checked)} /> 확인한 업무 근거 연결</label>}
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
          <button className="btn" disabled={!canSubmit} type="submit">{newBom ? '신규 등록 미리보기' : '적용 범위 미리보기'}</button>
        </fieldset>
      </form>}
      {plan && <div className="stack">
        {newBom && <p>{plan.result.targets.filter(row => row.formal_status === 'READY_FOR_APPROVAL').length}개 초안 준비 가능 · {plan.result.targets.filter(row => row.formal_status === 'NEEDS_BUSINESS_EVIDENCE').length}개 예외</p>}
        <div className={newBom ? 'tablewrap scrollbox' : undefined} style={newBom ? { maxHeight: 360 } : undefined}>
        <table className="tbl"><thead><tr><th>원본 표</th><th>원천 상태</th><th>정식 상태</th><th>남은 확인</th></tr></thead>
          <tbody>{displayed.map(row => <tr key={row.source_batch_id}><td>{row.source_name} · {describeSelection(row.selection)}</td>
            <td>원천 데이터 저장 완료</td><td>{STATUS[row.formal_status]} · {row.projected_records}행
              {newBom && row.formal_status !== 'NEEDS_BUSINESS_EVIDENCE' && row.planned_revision && <div>{row.product_id} · {row.planned_revision}</div>}
            </td><td>{row.blockers.map(code => newBom ? IMPORT_BLOCKERS[code] ?? code : code).join(' ') || '없음'}</td></tr>)}</tbody></table></div>
        <button type="button" className="btn primary" disabled={busy || disabled || plan.command.reviewed_by !== actor ||
          (newBom ? !plan.result.targets.some(row => row.formal_status === 'READY_FOR_APPROVAL')
            : plan.result.targets.some(row => row.blockers.some(code => code.startsWith('EVIDENCE_'))))}
          onClick={apply}>{newBom ? '확인 후 신규 BOM 초안 만들기' : '확인 후 초안 재검증'}</button>
        {plan.command.new_bom_policy && <BomSimulationPanel key={plan.result.preview_digest} policy={plan.command.new_bom_policy}
          targets={plan.command.targets} preview={plan.result} disabled={busy || disabled} />}
      </div>}
      {error && <Notice tone="bad">{error}</Notice>}
      {message && <Notice tone="ok">{message}</Notice>}
    </div>
  </details>;
}
