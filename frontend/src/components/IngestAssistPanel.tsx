import { useEffect, useRef, useState } from 'react';
import { apiClient } from '../services/api';
import { Entity, ValidationResult } from '../types/api';
import { ClassifiedMappingReply, MappingSheetReply, MappingReply, ProfileReply, XlsxTableSelection } from '../types/ingestion';
import { columnLetter, describeSelection, rangeFailure } from './XlsxRangePicker';
import { ENTITY_LABEL, Notice, errorMessage } from './ui';

const SHEET_STATUS: Record<string, string> = { MAPPED: '매핑됨', HOLD: 'HOLD — 열 확인 필요', IGNORED: '사용 안 함' };
const SELECTION: Record<string, string> = { USER_SELECTION: '사용자가 유형 선택', CLASSIFIER_RECOMMENDATION: '분류 추천 유형', REQUIRED: '유형 선택 필요' };
const REVIEW_STATUS = {
  DISABLED: '외부 AI 검토가 꺼져 있습니다. 로컬 후보를 표시합니다.',
  BLOCKED: '외부 AI 전송 조건을 충족하지 않았습니다. 로컬 후보를 표시합니다.',
  NOT_NEEDED: '로컬 검토로 충분해 외부 호출을 생략했습니다.',
  UNAVAILABLE: '외부 AI 검토를 마치지 못했습니다. 로컬 후보를 표시합니다.',
  REVIEW: '외부 AI 근거를 후보에 반영했습니다.',
  HOLD: '외부 AI 검토 후에도 확정할 수 없는 열이 있습니다.',
};
const OMIT = '@unmapped';
const EXCLUDE = '@exclude';
const COLUMN = '@col:';
const pct = (value: number) => `${(value * 100).toFixed(1)}%`;
const failure = (error: unknown) => {
  const detail = (error as { detail?: { code?: string; message?: string } })?.detail;
  return detail?.code ? `${detail.message ?? '요청이 거부되었습니다.'} (${detail.code})` : errorMessage(error);
};

export function NormalizedRows({ validation }: { validation: ValidationResult }) {
  const rows: Record<string, unknown>[] = validation.sheets.flatMap((sheet) => sheet.records).slice(0, 5).map(row =>
    validation.entity === 'workbook_reference' ? {
      '원본 행': row.location?.row, ...row.values,
      ...(Object.fromEntries((row.periods ?? []).map((entry: { period_label: string; value: string }) =>
        [entry.period_label, entry.value]))),
    } : row);
  const fields = Object.keys(rows[0] ?? {}).filter((field) => field !== 'location' && field !== 'review_required');
  const conversion = validation.file?.meta?.conversion;
  const exampleFields = [...new Set(conversion?.examples.flatMap(row => Object.keys(row)) ?? [])];
  const titles: Record<string, string> = { row: '원본 행', parent: '부모 품목', component: '구성품', level: '단계',
    qty_per: '원본 소요량', unit: '단위', base_qty: '기준 수량', base_unit: '기준 단위', qty_per_parent_unit: '부모 단위당 소요량',
    standard_qty: '환산 수량', standard_unit: '마스터 단위', scrap_rate: '손실률 (소수)', item: '품번', account: '계정구분',
    on_hand_qty: '기말 재고', warehouse: '창고', reserved_source: '원본 예약량' };
  return <>
  {conversion && <div>
    <p>원본 {conversion.source_rows}행 · 이 유형의 검토 행 {conversion.selected_rows}개
      {conversion.workflow === 'mixed' && ` · 제품 ${conversion.groups.product}행 / 자재 ${conversion.groups.material}행`}</p>
    {conversion.examples.length > 0 && <div className="table-scroll"><table><caption>원본 행별 변환 내역 (최대 5행)</caption>
      <thead><tr>{exampleFields.map(key => <th key={key}>{titles[key] ?? key}</th>)}</tr></thead>
      <tbody>{conversion.examples.map((row, i) => <tr key={i}>{exampleFields.map(key =>
        <td key={key}>{String(row[key] ?? '확인 필요')}</td>)}</tr>)}</tbody></table></div>}
  </div>}
  {rows.length > 0 && <details><summary>변환된 표준 데이터 (최대 5행)</summary>
    <div className="table-scroll"><table><thead><tr>{fields.map((field) => <th key={field}>{field}</th>)}</tr></thead>
      <tbody>{rows.map((row, index) => <tr key={index}>{fields.map((field) => <td key={field}>{String(row[field] ?? '—')}</td>)}</tr>)}</tbody>
    </table></div>
  </details>}</>;
}

const METHOD_LABEL: Record<string, string> = {
  STANDARD_EXACT: '표준 이름 일치', ALIAS_STRONG: '별칭 일치', ALIAS_WEAK: '유사 별칭', LEXICAL_SIMILARITY: '열 이름 유사',
  HEADER_AND_VALUE_PROFILE: '값 형식과 마스터', TABLE_RELATION: '표의 열 관계', EVIDENCE_FUSION_V1: 'AI 근거 결합', USER_OVERRIDE: '사용자 지정',
};
const REASON_LABEL: Record<string, string> = {
  COLUMN_EXCLUDED: '사용자가 제외한 열', EMPTY_COLUMN: '판단할 값이 없습니다', MONEY_IS_NOT_QUANTITY: '금액 열은 수량으로 연결할 수 없습니다',
  NON_DECIMAL_VALUES: '숫자 형식을 확인하세요', SOURCE_ROLE_CONTRADICTION_REQUIRES_REVIEW: '열의 의미와 값이 일치하는지 확인하세요',
  USER_SELECTION_REQUIRED: '사용자가 열을 지정해야 합니다', REQUIRED_FIELD_MISSING: '필수 필드를 연결할 열이 없습니다',
  FORMAT_COUNTS_MEASURED: '원본 값 형식과 분포를 확인했습니다', PARENT_CHILD_IDENTIFIER_PAIR: '상위·구성품 식별자의 쌍을 확인했습니다',
};
function displayReason(reason: string) {
  const [first, ...rest] = reason.split(':');
  const detail = rest.join(':').trim();
  if (/[가-힣]/.test(detail)) return detail;
  if (REASON_LABEL[first]) return detail ? `${REASON_LABEL[first]} (${detail})` : REASON_LABEL[first];
  if (REASON_LABEL[detail]) return `${first} · ${REASON_LABEL[detail]}`;
  return reason;
}

interface Props {
  reviewWorkspace?: boolean;
  automatic?: boolean;
  initialProfile?: ProfileReply;
  onProfile?: (profile: ProfileReply) => void;

  initialMapping?: MappingReply;
  initialMappingOverrideKey?: string;
  onMapping?: (mapping: MappingReply | null) => void;
  initialPreview?: ValidationResult;
  confirmed?: boolean;
  onConfirm?: () => void;
  onPreview?: (result: ValidationResult | undefined) => void;
  file: File; entity: Entity; overrides: Record<string, string>;
  onOverrides: (next: Record<string, string>) => void; useApprovedMaster: boolean; disabled: boolean;
  // 사용자가 고른 XLSX 표 범위. 없으면 파일 전체를 읽는다.
  selection: XlsxTableSelection | null;
  onSalesTransform?: () => void;
}

// 등록 전 확인 단계: 컬럼 구조 분석과 매핑 후보(Top-3). 저장하지 않으며, 후보를 자동 적용하지 않는다.
// 부모가 key 에 파일·유형·데이터셋을 넣어, 그중 하나가 바뀌면 이전 결과를 버린다.
export default function IngestAssistPanel({ automatic, reviewWorkspace, initialProfile, onProfile, initialMapping, initialMappingOverrideKey, initialPreview, onMapping, onPreview, confirmed, onConfirm, file, entity, overrides, onOverrides, useApprovedMaster, disabled, selection: range, onSalesTransform }: Props) {
  const [profile, setProfile] = useState<ProfileReply | null>(initialProfile ?? null);
  const [localMapping, setMapping] = useState<MappingReply | null>(initialMapping ?? null);
  const [localValidation, setValidation] = useState<{ result: ValidationResult; overrides: string } | null>(initialPreview ? { result: initialPreview, overrides: JSON.stringify(overrides) } : null);
  const [selection, setSelection] = useState<Pick<ClassifiedMappingReply, 'selection_method' | 'source_sha256'> | null>(null);
  const [checkedWith, setCheckedWith] = useState(initialMapping ? initialMappingOverrideKey ?? '{}' : '');
  const [busy, setBusy] = useState<'local' | 'external' | null>(null);
  const [error, setError] = useState('');
  const [sampleError, setSampleError] = useState('');
  const profileCallback = useRef(onProfile);
  profileCallback.current = onProfile;
  const [reviewOnly, setReviewOnly] = useState(false);
  const seq = useRef(0);
  const overrideKey = JSON.stringify(overrides);
  const hasOverrides = Object.keys(overrides).length > 0;
  const mapping = automatic ? initialMapping ?? null : localMapping;
  const validation = automatic || onPreview ? initialPreview && { result: initialPreview, overrides: overrideKey } : localValidation;
  const loadSamples = !!reviewWorkspace && !profile && !disabled && !sampleError;
  useEffect(() => {
    if (!loadSamples) return;
    let active = true;
    void apiClient.profileFile(file, useApprovedMaster, range, true).then(reply => {
      if (active) {
        setProfile(reply);
        profileCallback.current?.(reply);
      }
    }).catch(problem => { if (active) setSampleError(failure(problem)); });
    return () => { active = false; };
  }, [file, loadSamples, range, useApprovedMaster]);

  async function run(job: () => Promise<void>, mode: 'local' | 'external' = 'local') {
    const ticket = ++seq.current;
    setBusy(mode); setError('');
    try { await job(); }
    catch (problem) { if (ticket === seq.current && (problem as { detail?: { code?: string } })?.detail?.code !== 'DATASET_CHANGED') setError((range ? /^XLSX_|ANALYSIS_LIMIT|FILE_TOO_LARGE|UNSUPPORTED_TYPE/ : /^XLSX_|ANALYSIS_LIMIT|FILE_TOO_LARGE/).test((problem as { detail?: { code?: string } })?.detail?.code ?? '') ? rangeFailure(problem) : failure(problem)); }
    finally { if (ticket === seq.current) setBusy(null); }
  }
  const analyze = () => run(async () => {
    const ticket = seq.current;
    const reply = await apiClient.profileFile(file, useApprovedMaster, range, true);
    if (ticket === seq.current) { setProfile(reply); onProfile?.(reply); }
  });
  const validate = () => run(async () => {
    const ticket = seq.current;
    setValidation(null);
    onPreview?.(undefined);
    const result = await apiClient.previewBatch(file, entity, range, overrides);
    if (ticket === seq.current) {
      setValidation({ result, overrides: overrideKey });
      onPreview?.(result);
    }
  });
  const suggest = (external = false) => run(async () => {
    const ticket = seq.current;
    if (mapping) {
      const reply = await apiClient.mappingSuggestions(file, entity, overrides, useApprovedMaster, range, external);
      if (ticket === seq.current) { setMapping(reply); setCheckedWith(overrideKey); onMapping?.(reply); }
    } else {
      const reply = await apiClient.classifiedMapping(file, entity, overrides, useApprovedMaster, range, external);
      if (ticket === seq.current) { setMapping(reply.mapping); setSelection(reply); setCheckedWith(overrideKey); onMapping?.(reply.mapping); }
    }
  }, external ? 'external' : 'local');
  const exclusions = new Set(overrides[EXCLUDE]?.split(',') ?? []);
  const reference = (col: number, name: string) => range || mapping?.sheets.length === 1 ? COLUMN + columnLetter(col) : name;
  const chosenFor = (sheet: MappingSheetReply, col: number, name: string) => {
    if (exclusions.has(columnLetter(col))) return EXCLUDE;
    const assigned = Object.entries(overrides).find(([field, value]) =>
      field !== EXCLUDE && (value === reference(col, name) || value === name || value === columnLetter(col)));
    if (assigned) return assigned[0];
    const applied = validation?.overrides === overrideKey
      ? validation.result.sheets.find(parsed => parsed.name === sheet.sheet)?.mapping?.find(field => field.col === col)?.field
      : undefined;
    if (applied && !overrides[applied]) return applied;
    return Object.entries(sheet.existing_mapping).find(([field, column]) => column === col && !overrides[field])?.[0] ?? '';
  };
  const choose = (target: string, sheet: MappingSheetReply, col: number, name: string) => {
    const next = { ...overrides };
    const active = chosenFor(sheet, col, name);
    if (active && active !== EXCLUDE && active !== target) next[active] = OMIT;
    const excluded = new Set(exclusions);
    if (target === EXCLUDE) excluded.add(columnLetter(col));
    else excluded.delete(columnLetter(col));
    if (excluded.size) next[EXCLUDE] = [...excluded].join(',');
    else delete next[EXCLUDE];
    if (target && target !== EXCLUDE) next[target] = reference(col, name);
    onOverrides(next);
  };
  const stale = !automatic && mapping !== null && checkedWith !== overrideKey;
  const hasCurrentValidation = validation?.overrides === overrideKey;
  const canRequestExternal = !!range && (entity === 'bom' || entity === 'inventory');

  return <section className={reviewWorkspace ? "panel stack mapping-assist" : "panel stack"} aria-label="컬럼 분석과 매핑 후보">
    <div className="panel-heading"><div><h3>{reviewWorkspace ? '원본 열과 DB 필드 비교' : '등록 전 확인 · 컬럼 분석과 매핑 후보'}</h3>
      {!reviewWorkspace && <p className="muted">{file.name} · {ENTITY_LABEL[entity]}. 후보는 검토용입니다.</p>}</div>
      {!reviewWorkspace && <span className="badge badge-info">저장 전</span>}</div>
    <div className="actions start">
      {!reviewWorkspace && <button type="button" className="button" disabled={disabled || !!busy} onClick={() => void analyze()}>원본 값 미리보기</button>}
      {!automatic && <button type="button" className="button" disabled={disabled || !!busy} onClick={() => void suggest()}>{mapping ? '선택한 열로 다시 확인' : '컬럼 후보 보기'}</button>}
      {!automatic && canRequestExternal && <button type="button" className="button" disabled={disabled || !!busy} onClick={() => void suggest(true)}>동의하고 합성 파일 AI 검토</button>}
      {!automatic && <button type="button" className="button" disabled={disabled || !!busy} onClick={() => void validate()}>변환·검증 미리보기</button>}
      {onConfirm && (hasOverrides || reviewWorkspace) && validation?.overrides === overrideKey && validation.result.status === 'READY_FOR_APPROVAL' &&
        <button type="button" className="button primary" disabled={disabled || !!busy || confirmed} onClick={onConfirm}>{confirmed ? '매핑 확정됨' : '매핑 확정'}</button>}
      {mapping && <label><input type="checkbox" checked={reviewOnly} onChange={event => setReviewOnly(event.target.checked)} /> 보류·확인 필요만</label>}
      {busy && <span className="muted" role="status">{busy === 'external' ? 'AI 근거 검토 중…' : '서버에 요청 중…'}</span>}
    </div>
    {onSalesTransform && mapping?.sheets.some(sheet => sheet.suggestions.some(column =>
      column.unresolved_reasons.some(reason => reason.startsWith('TRANSFORM_SALES_LEDGER:')))) &&
      <button type="button" className="button" disabled={disabled || !!busy} onClick={onSalesTransform}>판매 원장 정보 확인</button>}
    {!automatic && canRequestExternal && <p className="muted">합성 파일 검토를 누르면 서버가 승인한 원본에 한해 열 이름과 형식·표 관계를 Solar로 보냅니다.</p>}
    {range && <Notice tone="info">선택한 범위만 분석합니다: {describeSelection(range)}. 열 번호는 원본 기준입니다.</Notice>}
    {!useApprovedMaster && <Notice tone="muted">제품·자재가 아직 승인되지 않아 참조 검증 없이 분석합니다 (참조 검증 미완료).</Notice>}
    {sampleError && reviewWorkspace && <Notice tone="warn">값 예시를 읽지 못했습니다. {sampleError} <button type="button" className="button" onClick={() => setSampleError('')}>다시 읽기</button></Notice>}
    {error && <Notice tone="bad">{error} 이전 결과나 예시로 대체하지 않습니다.</Notice>}
    {mapping?.ai_review && <Notice tone={mapping.ai_review.status === 'REVIEW' ? 'ok' : 'info'}>
      {REVIEW_STATUS[mapping.ai_review.status]} {mapping.ai_review.issue && `(${mapping.ai_review.issue})`}
      {mapping.ai_review.models.length > 0 && ` ${mapping.ai_review.models.join(', ')} · 변경 ${mapping.ai_review.changed_columns}열`}
    </Notice>}
    {validation?.overrides === overrideKey && <div role="region" aria-label="변환·검증 결과" className="stack">
      <Notice tone={validation.result.status === 'READY_FOR_APPROVAL' ? 'info' : 'warn'}>
        {validation.result.status === 'READY_FOR_APPROVAL' ? '선택 범위의 형식 검증 완료' : '선택 범위 보류 또는 오류'} ({validation.result.status}). {validation.result.master_data_checked ? '승인된 기준정보로 검증했습니다.' : '승인된 기준정보와의 대조는 등록 시 진행합니다.'}
      </Notice>
      {validation.result.sheets.flatMap((sheet) => [...sheet.holds, ...sheet.issues]).slice(0, 8)
        .map((issue, index) => <p key={index} className="muted">{issue.field ? `${issue.field} · ` : ''}{issue.message}</p>)}
      <NormalizedRows validation={validation.result} />
    </div>}

    {!reviewWorkspace && profile && profile.sheets.map((sheet) => <div key={`p-${sheet.sheet}`} className="table-scroll"><table>
      <caption>컬럼 구조{sheet.sheet ? ` · ${sheet.sheet}` : ''} · {sheet.row_count.toLocaleString()}행</caption>
      <thead><tr><th>열</th><th>열 이름</th><th>형식 후보</th><th>빈값 비율</th><th>확인 필요</th></tr></thead>
      <tbody>{sheet.columns.map((column) => <tr key={column.col}>
        <td>{range ? `${columnLetter(column.col)} (${column.col})` : column.col}</td><td>{column.column}</td><td>{column.type_candidates.join(', ') || '-'}</td><td>{pct(column.empty_ratio)}</td>
        <td>{[...column.uncertainty_reasons, ...column.anomalies].join(' · ') || '-'}</td></tr>)}</tbody>
    </table></div>)}

    {!reviewWorkspace && selection && <p className="muted">유형 결정: {SELECTION[selection.selection_method]} · 원본 SHA-256 <span className="code">{selection.source_sha256.slice(0, 16)}…</span></p>}
    {mapping && mapping.sheets.map((sheet) => <div key={`m-${sheet.sheet}`} className="stack">
      <p>{sheet.sheet && <><strong>{sheet.sheet}</strong> · </>}{!hasCurrentValidation && !stale && <span className={`badge badge-${sheet.status === 'MAPPED' ? 'ok' : sheet.status === 'HOLD' ? 'warn' : 'muted'}`}>{SHEET_STATUS[sheet.status]}</span>}</p>
      {!hasCurrentValidation && !stale && sheet.holds.length > 0 && <Notice tone="warn">필수 열이 확정되지 않았습니다. {sheet.holds.map(displayReason).join(' · ')}. 아래에서 원본 열을 직접 선택한 뒤 다시 확인하세요.</Notice>}
      {!reviewWorkspace && Object.keys(sheet.existing_mapping).length > 0 && <p className="muted">기존 규칙의 열 연결 (추천·승인 전): {Object.entries(sheet.existing_mapping).map(([field, col]) => `${field} ← ${col}번 열`).join(' · ')}</p>}
      {sheet.suggestions.length > 0 && <div className="table-scroll"><table>
        <caption>{reviewWorkspace ? '원본 열과 연결할 DB 필드를 확인하세요.' : '매핑 후보 (최대 3순위) — 순서는 확률이 아니며 검토가 필요합니다'}</caption>
        <thead><tr><th>원본 열 · 값 예시</th><th>AI 추천</th><th>등록할 DB 필드</th><th>근거 · 보류 사유</th></tr></thead>
        <tbody>{sheet.suggestions.map(item => {
          const assigned = chosenFor(sheet, item.col, item.source_column);
          const top = item.suggestions[0];
          const currentSheet = hasCurrentValidation ? validation?.result.sheets.find(value => value.name === sheet.sheet) : undefined;
          const unresolvedRole = item.unresolved_reasons.some(reason =>
            /^TRANSFORM_|CONTRADICTION|REQUIRES_REVIEW/.test(reason));
          const validationIssue = currentSheet ? currentSheet.holds.some(hold => hold.field === assigned) ||
            currentSheet.issues.some(issue => issue.severity === 'ERROR' && issue.field === assigned) :
            sheet.holds.some(reason => reason.endsWith(':' + assigned));
          const hasUnresolvedSuggestion = !overrides[assigned] && (unresolvedRole || (!!top && top.target_field !== assigned));
          const needsReview = assigned !== EXCLUDE && (validationIssue || hasUnresolvedSuggestion);
          if (reviewOnly && !needsReview) return null;
          const values = profile?.sheets.find(source => source.sheet === sheet.sheet)?.columns.find(column => column.col === item.col)?.example_values;
          const reasons = assigned === EXCLUDE ? ['COLUMN_EXCLUDED'] : item.unresolved_reasons.filter(reason =>
            reason !== 'COLUMN_EXCLUDED' || assigned === EXCLUDE);
          return <tr key={item.col}>
            <td><strong>{columnLetter(item.col)}열 · {item.source_column}</strong>
              {values?.length ? <div className="mapping-values muted">{values.map(example => example.value).join(' · ')}</div>
                : reviewWorkspace && <div className="small muted">{!profile && !sampleError ? '값 예시 읽는 중…' : '표시할 값 없음'}</div>}
            </td>
            <td>{top ? <><strong>{top.target_field}</strong><small className="mapping-method">{METHOD_LABEL[top.method] ?? top.method}</small></>
              : <span className="muted">후보 없음</span>}</td>
            <td><select aria-label={`${item.source_column} 열의 표준 필드`} disabled={disabled || !!busy} value={assigned}
              onChange={event => choose(event.target.value, sheet, item.col, item.source_column)}>
              <option value="">연결 해제</option>{(range || mapping.sheets.length === 1) && <option value={EXCLUDE}>이 원본 열 제외</option>}
              {Object.entries(mapping.target_fields ?? Object.fromEntries(item.suggestions.map(candidate => [candidate.target_field, false]))).map(([field, required]) =>
                <option key={field} value={field}>{field}{required ? ' (필수)' : ''}</option>)}
            </select>
              {reviewWorkspace && <div className="mapping-method">{assigned === EXCLUDE ? '제외' : assigned && overrides[assigned] ? '직접 지정'
                : needsReview ? '확인 필요' : !assigned ? '연결 없음' : top ? '추천 일치' : '규칙 연결'}</div>}
            </td>
            <td>
              {reasons.slice(0, 2).map(reason => <div key={reason} className="small">{displayReason(reason)}</div>)}
              {(item.suggestions.length > 0 || reasons.length > 2) && <details>
                <summary>추천 근거{item.suggestions.length > 1 && ' · 다른 후보'}</summary>
                {item.suggestions.map(candidate => <div key={candidate.target_field}><b>{candidate.target_field}</b>
                  <p className="muted">{candidate.evidence.map(displayReason).join(' · ')}</p></div>)}
                {reasons.slice(2).map(reason => <div key={reason} className="small">{displayReason(reason)}</div>)}
              </details>}
            </td>
          </tr>;
        })}</tbody>
      </table></div>}
    </div>)}
    {hasOverrides && <p>내가 선택한 열: {Object.entries(overrides).map(([field, column]) => field === EXCLUDE ? `제외 열 ${column}` : `${field} ← ${column === OMIT ? '연결 해제' : column.replace(COLUMN, '')}`).join(' · ')}
      {' '}<button type="button" className="button" disabled={disabled} onClick={() => { if (window.confirm('이 표의 수동 열 지정을 비울까요?')) onOverrides({}); }}>선택 모두 지우기</button></p>}
    {stale && !hasCurrentValidation && <Notice tone="warn">열 선택이 바뀌었습니다. 변환·검증을 다시 확인하세요.</Notice>}

  </section>;
}
