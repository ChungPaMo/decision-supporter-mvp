import { readIngestDraft, writeIngestDraft } from '../app/workspaceDrafts';
import { useEffect, useRef, useState } from 'react';
import { apiClient } from '../services/api';
import { useProductionStore } from '../store/productionStore';
import { SalesColumnKey, SalesColumns, SalesTransformPolicy, TransformationDetail, TransformationSummary, TransformReply, XlsxTableSelection } from '../types/ingestion';
import XlsxRangePicker, { columnLetter, describeSelection, isXlsx, rangeFailure } from './XlsxRangePicker';
import { Notice, ROLE_CODE, errorMessage, qty } from './ui';
import type { ResolutionTarget } from '../types/businessResolution';

const COLUMN_FIELDS: Array<{ key: SalesColumnKey; label: string; hint: string }> = [
  { key: 'order_date', label: '주문일', hint: '출고일과 구분' },
  { key: 'product_id', label: '제품 코드', hint: '' },
  { key: 'quantity', label: '수량', hint: '단가·금액과 구분' },
  { key: 'unit', label: '단위', hint: '' },
  { key: 'status', label: '상태', hint: '정상·취소·반품' },
  { key: 'order_id', label: '주문번호', hint: '' },
  { key: 'line_id', label: '행번호', hint: '' },
];
const DEFAULT_COLUMNS: SalesColumns = { order_date: '주문일자', product_id: '제품코드', quantity: '수량', unit: '단위', status: '구분', order_id: '주문번호', line_id: '행번호' };
const STATUS: Record<TransformReply['status'], { label: string; tone: 'warn' | 'bad' | 'ok' }> = {
  POLICY_REVIEW_REQUIRED: { label: '정책 확인 필요 — 저장할 수 없습니다', tone: 'warn' },
  HAS_ERRORS: { label: '오류 있음 — 저장할 수 없습니다', tone: 'bad' },
  TRANSFORMED_PREVIEW: { label: '변환 미리보기 완료 — 아직 저장되지 않았습니다', tone: 'ok' },
};
const COUNT_LABEL: Record<string, string> = {
  source_rows: '원본 행', normal_included: '정상 (포함)', cancelled_excluded: '취소 (제외)', returns_separate: '반품 (별도)',
  error_rows: '오류 행', aggregation_errors: '집계 오류', monthly_demand_rows: '월별 수요 행',
};
const short = (digest: string) => `${digest.slice(0, 16)}…`;
const failure = (error: unknown) => {
  const detail = (error as { detail?: { code?: string; message?: string } })?.detail;
  if (detail?.code === 'PERSISTENCE_DISABLED') return `서버 저장 기능이 꺼져 있어 저장·이력 조회를 할 수 없습니다. 저장된 것으로 표시하지 않습니다. (${detail.code})`;
  if (detail?.code === 'RESULT_CHANGED') return `원본·범위·정책·승인 마스터 중 하나가 검토한 미리보기와 다릅니다. 변환 미리보기를 다시 실행하고 확인한 뒤 저장하세요. (${detail.code})`;
  if (detail?.code === 'TRANSFORM_BLOCKED') return `정책을 확인하지 않았거나, 오류가 있거나, 정상 월별 수요가 없어 저장할 수 없습니다. (${detail.code})`;
  if (detail?.code === 'DUPLICATE_UPLOAD') return `같은 월별 수요 결과가 이미 등록되어 있습니다. 변환 이력에서 기존 배치를 확인하세요. (${detail.code})`;
  if (detail?.code === 'TRANSFORM_MAPPING_HOLD') {
    const role = detail.message?.match(/^Required source column is missing or ambiguous: ([a-z_]+)$/)?.[1];
    const field = COLUMN_FIELDS.find((column) => column.key === role);
    return `${field ? `필수 열 ‘${field.label}’이 없거나 구분되지 않습니다.` : '필수 열의 지정을 확인하세요.'} 원본에 값이 없으면 변환을 보류하세요. (${detail.code})`;
  }
  if (/^XLSX_|ANALYSIS_LIMIT|FILE_TOO_LARGE|UNSUPPORTED_TYPE/.test(detail?.code ?? '')) return rangeFailure(error);
  return detail?.code ? `${detail.message ?? '요청이 거부되었습니다.'} (${detail.code})` : errorMessage(error);
};
// 원본 셀 좌표 (예: E6). 열 번호가 없으면 행만 표시한다.
const cellRef = (row: number, col?: number | null) => (col ? `${columnLetter(col)}${row}` : `${row}행`);

function Review({ preview }: { preview: TransformReply }) {
  const status = STATUS[preview.status];
  return <div className="stack">
    <Notice tone={status.tone}>{status.label}</Notice>
    <dl className="meta-grid">{Object.entries(preview.counts).map(([key, value]) => <div key={key}><dt>{COUNT_LABEL[key] ?? key}</dt><dd>{qty(value)}</dd></div>)}</dl>
    <div className="table-scroll"><table><caption>수량 대조</caption><thead><tr><th>항목</th><th>값</th></tr></thead>
      <tbody>{Object.entries(preview.quantity_reconciliation).map(([key, value]) => <tr key={key}><td>{key}</td><td>{typeof value === 'boolean' ? (value ? '일치' : '불일치') : qty(value)}</td></tr>)}</tbody></table></div>
    {preview.issues_total > 0 && <div className="table-scroll"><table><caption>오류 {preview.issues.length} / 전체 {qty(preview.issues_total)}건 — 유효한 일부만으로 저장하지 않습니다</caption>
      <thead><tr><th>코드</th><th>파일</th><th>시트</th><th>원본 셀</th><th>항목</th></tr></thead>
      <tbody>{preview.issues.map((issue, i) => { const source = preview.sources.find((item) => item.source_index === issue.location.source_index);
        const col = issue.location.col ?? (issue.field ? source?.resolved_columns?.[issue.field] : undefined);
        return <tr key={i}><td>{issue.code}</td><td>{source?.filename ?? issue.location.source_index + 1}</td><td>{issue.location.sheet || '-'}</td><td>{cellRef(issue.location.row, col)}</td><td>{issue.field ?? '-'}</td></tr>; })}</tbody></table></div>}
    {preview.warnings.length > 0 && <div><h4>경고</h4><ul>{preview.warnings.map((warning) => <li key={warning}>{warning}</li>)}</ul></div>}
    <div className="table-scroll"><table><caption>변환된 월별 수요 {preview.records.length} / 전체 {qty(preview.total)}행 (일부 표시)</caption>
      <thead><tr><th>제품</th><th>월</th><th>수요 수량</th><th>단위</th><th>원본 행 수</th></tr></thead>
      <tbody>{preview.records.slice(0, 12).map((row) => <tr key={`${row.product_id}-${row.period}`}><td>{row.product_id}</td><td>{row.period}</td><td>{qty(row.demand_qty)}</td><td>{row.unit}</td><td>{qty(row.source_row_count)}</td></tr>)}</tbody></table></div>
    {preview.returns_total > 0 && <div className="table-scroll"><table><caption>별도 집계한 반품 {Math.min(12, preview.returns.length)} / 전체 {qty(preview.returns_total)}행 — 수요에서 차감하지 않습니다</caption>
      <thead><tr><th>제품</th><th>월</th><th>반품 수량</th><th>단위</th></tr></thead>
      <tbody>{preview.returns.slice(0, 12).map((row) => <tr key={`${row.product_id}-${row.period}`}><td>{row.product_id}</td><td>{row.period}</td><td>{qty(row.return_qty)}</td><td>{row.unit}</td></tr>)}</tbody></table></div>}
    <details><summary>원본 파일·연산·지문</summary>
      <div className="table-scroll"><table><caption>원본 파일</caption><thead><tr><th>순번</th><th>파일</th><th>행 수</th><th>사용한 범위</th><th>SHA-256</th></tr></thead>
        <tbody>{preview.sources.map((source) => <tr key={source.source_index}><td>{source.source_index + 1}</td><td>{source.filename}</td><td>{qty(source.row_count)}</td><td>{source.table_selection ? describeSelection(source.table_selection) : '파일 전체'}</td><td className="code">{short(source.sha256)}</td></tr>)}</tbody></table></div>
      <ul>{preview.operations.map((operation, i) => <li key={i}>{operation.operation} <span className="code">{JSON.stringify(operation.parameters)}</span></li>)}</ul>
      <p className="muted">정책 지문 <span className="code">{short(preview.policy_digest)}</span> · 입력 지문 <span className="code">{short(preview.input_digest)}</span> · 변환 결과 지문 <span className="code">{short(preview.result_digest)}</span></p>
      <p className="muted">변환 결과 지문은 배치 승인에 쓰는 배치 지문과 다릅니다.</p>
    </details>
  </div>;
}

interface SalesDraft {
  files: File[]; ranges: Record<string, XlsxTableSelection>; columns: SalesColumns; headerOptions: string[];
  confirmed: boolean; useMaster: boolean; preview: TransformReply | null; createdBy: string; sourceNote: string;
  saved: { detail: TransformationDetail; reused: boolean } | null;
}

// 합성 판매 원장 → 월별 수요 변환. CHUNGPAMO_SYNTHETIC_SALES v1.0 (SYNTHETIC_ONLY) 정책만 지원한다.
// preset: 화면이 미리 채워 주는 원장 파일(판매 자료 모으기 결과). 사람이 정책을 확인하고 미리보기를 눌러야 계산한다.
export default function SalesTransformPanel({ canUseMaster, disabled, onBatch, preset, initialRange, draftKey, storedTarget }: {
  canUseMaster: boolean; disabled: boolean; onBatch: (batchId: string) => void;
  preset?: File[]; initialRange?: XlsxTableSelection; draftKey?: string; storedTarget?: ResolutionTarget;
}) {
  const datasetId = useProductionStore((state) => state.datasetId);
  const alive = useRef(true);
  const seq = useRef(0);
  const [files, setFiles] = useState<File[]>(preset ?? []);
  // 파일 순번(0부터) → 사용자가 고른 XLSX 표 범위
  const [ranges, setRanges] = useState<Record<string, XlsxTableSelection>>(initialRange ? { 0: initialRange } : {});
  const [columns, setColumns] = useState<SalesColumns>(DEFAULT_COLUMNS);
  const [headerOptions, setHeaderOptions] = useState<string[]>([]);
  const [confirmed, setConfirmed] = useState(false);
  const [useMaster, setUseMaster] = useState(canUseMaster);
  const [preview, setPreview] = useState<TransformReply | null>(null);
  const [createdBy, setCreatedBy] = useState('INGEST-REVIEWER');
  const [sourceNote, setSourceNote] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [saved, setSaved] = useState<{ detail: TransformationDetail; reused: boolean } | null>(null);
  const [history, setHistory] = useState<TransformationSummary[] | null>(null);
  const [historyError, setHistoryError] = useState('');
  const [detail, setDetail] = useState<TransformationDetail | null>(null);

  useEffect(() => { alive.current = true; void loadHistory(); return () => { alive.current = false; }; }, []);

  const [restored, setRestored] = useState(!draftKey);
  useEffect(() => {
    if (!draftKey) return;
    let active = true;
    void readIngestDraft<SalesDraft>(draftKey).then(draft => {
      if (!active || !draft) return;
      setFiles(draft.files); setRanges(draft.ranges); setColumns(draft.columns); setHeaderOptions(draft.headerOptions);
      setConfirmed(draft.confirmed); setUseMaster(draft.useMaster); setPreview(draft.preview);
      setCreatedBy(draft.createdBy); setSourceNote(draft.sourceNote); setSaved(draft.saved);
    }).catch(() => undefined).finally(() => { if (active) setRestored(true); });
    return () => { active = false; };
  }, [draftKey]);
  useEffect(() => {
    if (!restored || !draftKey) return;
    const draft: SalesDraft = { files, ranges, columns, headerOptions, confirmed, useMaster, preview, createdBy, sourceNote, saved };
    const timer = window.setTimeout(() => { void writeIngestDraft(draftKey, draft).catch(() => undefined); }, 200);
    return () => window.clearTimeout(timer);
  }, [draftKey, restored, files, ranges, columns, headerOptions, confirmed, useMaster, preview, createdBy, sourceNote, saved]);

  // 파일·열·확인·마스터 옵션 중 하나라도 바뀌면 이전 미리보기와 지문을 버린다.
  const invalidate = () => { seq.current += 1; setPreview(null); setSaved(null); setError(''); };
  const policy = (): SalesTransformPolicy => ({ dataset_id: datasetId, policy_id: 'CHUNGPAMO_SYNTHETIC_SALES', version: '1.0', columns, user_confirmed: confirmed });
  const distinct = new Set(Object.values(columns).map((value) => value.trim())).size === COLUMN_FIELDS.length && Object.values(columns).every((value) => value.trim());

  async function guarded(job: (ticket: number) => Promise<void>) {
    const ticket = ++seq.current;
    setBusy(true); setError('');
    try { await job(ticket); }
    catch (problem) { if (alive.current && ticket === seq.current && (problem as { detail?: { code?: string } })?.detail?.code !== 'DATASET_CHANGED') { setError(failure(problem)); if (['RESULT_CHANGED', 'XLSX_SOURCE_CHANGED'].includes((problem as { detail?: { code?: string } })?.detail?.code ?? '')) setPreview(null); } }
    finally { if (alive.current && ticket === seq.current) setBusy(false); }
  }
  async function loadHistory() {
    setHistoryError('');
    try { const page = await apiClient.transformations(50, 0); if (alive.current) setHistory(page.items); }
    catch (problem) { if (alive.current && (problem as { detail?: { code?: string } })?.detail?.code !== 'DATASET_CHANGED') { setHistory(null); setHistoryError(failure(problem)); } }
  }
  const readHeaders = () => guarded(async (ticket) => {
    const reply = await apiClient.profileFile(files[0], false, ranges['0']);
    if (alive.current && ticket === seq.current) setHeaderOptions(reply.sheets.flatMap((sheet) => sheet.columns.map((column) => column.column)));
  });
  const runPreview = () => guarded(async (ticket) => {
    setPreview(null); setSaved(null);
    const reply = storedTarget ? await apiClient.previewStoredSales([storedTarget], policy(), useMaster)
      : await apiClient.transformPreview(files, policy(), useMaster, ranges);
    if (alive.current && ticket === seq.current) setPreview(reply);
  });
  const save = () => guarded(async (ticket) => {
    if (!preview) return;
    const result = storedTarget ? await apiClient.saveStoredSales([storedTarget], policy(), useMaster, preview.result_digest, createdBy, sourceNote)
      : await apiClient.createTransformation(files, policy(), useMaster, preview.result_digest, createdBy, sourceNote, ranges);
    if (!alive.current || ticket !== seq.current) return;
    setSaved(result);
    await loadHistory();
    onBatch(result.detail.batch_id);
  });
  const openDetail = (id: string) => guarded(async (ticket) => { setDetail(null); const reply = await apiClient.getTransformation(id); if (alive.current && ticket === seq.current) setDetail(reply); });

  const canSave = !!preview && preview.status === 'TRANSFORMED_PREVIEW' && preview.issues_total === 0 && preview.total > 0 && preview.policy.user_confirmed && ROLE_CODE.test(createdBy) && !!sourceNote.trim() && !saved;
  return <section className="panel stack" aria-label="판매 원장 변환">
    <div className="panel-heading"><div><h3>판매 원장 → 월별 수요 변환</h3>
      <p className="muted">합성 판매 원장 전용 정책(CHUNGPAMO_SYNTHETIC_SALES v1.0, SYNTHETIC_ONLY)입니다. 다른 기업의 원장에 자동으로 적용하지 않습니다.</p></div>
      <span className="badge badge-muted">합성 전용</span></div>
    <Notice tone="warn">표준 월별 수요 파일 등록과 판매 원장 변환 중 한 가지만 승인하세요. 둘 다 승인하면 같은 제품·월 중복으로 거부됩니다.</Notice>

    <fieldset className="stack" disabled={!restored || disabled || busy}><legend>1. 원본 파일 (1~8개, 선택한 순서대로 전송)</legend>
      {storedTarget && <Notice tone="ok">저장된 원천을 사용합니다. 승인된 원본 표의 범위가 고정됩니다.</Notice>}
      {!storedTarget && <label className="field file-field"><span>판매 원장 파일 (CSV/XLSX)</span><input type="file" accept=".csv,.xlsx" multiple
        onChange={(event) => {
          const selected = Array.from(event.target.files ?? []).sort((a, b) => a.name.localeCompare(b.name));
          setFiles(selected);
          setRanges({});
          setHeaderOptions([]);
          setColumns(DEFAULT_COLUMNS);
          setConfirmed(false);
          setSourceNote('');
          invalidate();
        }} /></label>}
      {!!preset?.length && files === preset && <Notice tone="ok">{initialRange ? '선택한 원본과 표 범위를 가져왔습니다.' : `판매 자료 모으기에서 만든 원장 ${preset.length}개를 넣어 두었습니다.`} 아래에서 정책을 확인하고 변환 미리보기를 누르세요.</Notice>}
      {files.length > 0 && <p className="muted">선택한 파일 {files.length}개: {files.map((file) => file.name).join(', ')}</p>}
      {files.length > 8 && <Notice tone="bad">파일은 최대 8개입니다.</Notice>}
      {!storedTarget && files.slice(0, 8).map((file, index) => isXlsx(file) && <details key={`${file.name}-${file.size}-${file.lastModified}`} className="range-slot" open={!!ranges[String(index)]}>
        <summary>{index + 1}번 파일 {file.name} — {ranges[String(index)] ? '범위 적용됨' : '표 범위 선택 (선택 사항)'}</summary>
        <XlsxRangePicker file={file} value={ranges[String(index)] ?? null} disabled={!restored || disabled || busy} label={`${index + 1}번 파일 표 범위 선택`}
          onChange={(next) => { const copy = { ...ranges }; if (next) copy[String(index)] = next; else delete copy[String(index)]; setRanges(copy); setHeaderOptions([]); invalidate(); }} />
      </details>)}
    </fieldset>

    <fieldset className="stack" disabled={!restored || disabled || busy || !files.length}><legend>2. 원장의 열 지정 (policy.columns)</legend>
      <p className="muted">월별 수요의 열 매핑(period, demand_qty)과 다른 설정입니다. 7개 의미에 원장의 열 이름을 각각 지정합니다.</p>
      <div className="actions start">{!storedTarget && <button type="button" className="button" onClick={() => void readHeaders()}>첫 파일에서 열 이름 불러오기</button>}
        {headerOptions.length > 0 && <span className="muted">열 {headerOptions.length}개: {headerOptions.join(', ')}</span>}</div>
      <div className="sales-columns">{COLUMN_FIELDS.map((field) => <label className="field" key={field.key}><span>{field.label}{field.hint && <small> ({field.hint})</small>}</span>
        <input aria-label={`${field.label} 열`} list="sales-headers" value={columns[field.key]} onChange={(event) => { setColumns({ ...columns, [field.key]: event.target.value }); invalidate(); }} /></label>)}</div>
      <datalist id="sales-headers">{headerOptions.map((header) => <option key={header} value={header} />)}</datalist>
      {!distinct && <Notice tone="bad">7개 항목에 서로 다른 열을 지정해야 합니다.</Notice>}
    </fieldset>

    <fieldset className="stack" disabled={!restored || disabled || busy || !files.length}><legend>3. 변환 정책 확인</legend>
      <ul className="policy-list"><li>날짜 기준: 주문일 (YYYY-MM-DD, YYYY/MM/DD, YYYYMMDD)</li><li>"정상"만 수요에 포함</li><li>"취소"는 제외</li>
        <li>"반품"은 절댓값으로 별도 집계 (수요에서 차감하지 않음)</li><li>단위: 팩·EA → EA (환산 계수 1)</li><li>제품·월 단위로 합산</li><li>거래 키(주문번호·행번호) 중복은 오류</li></ul>
      <label><input type="checkbox" checked={useMaster} disabled={!canUseMaster} onChange={(event) => { setUseMaster(event.target.checked); invalidate(); }} /> 승인된 제품 마스터로 제품 코드를 검증합니다.{!canUseMaster && ' (제품·자재 승인 후 사용할 수 있습니다. 지금은 참조 검증 미완료로 표시됩니다.)'}</label>
      <label><input type="checkbox" checked={confirmed} onChange={(event) => { setConfirmed(event.target.checked); invalidate(); }} /> 위 열 지정과 변환 정책을 확인했습니다.</label>
      <div className="actions start"><button type="button" className="button primary" disabled={!files.length || files.length > 8 || !distinct} onClick={() => void runPreview()}>{busy ? '요청 중…' : '변환 미리보기'}</button>
        <span className="muted">{confirmed ? '확인한 정책으로 계산합니다.' : '확인 전에는 "정책 확인 필요"로 응답하며 저장할 수 없습니다.'}</span></div>
    </fieldset>
    {error && <Notice tone="bad">{error} 예시 결과로 대체하지 않습니다.</Notice>}

    {preview && <div className="stack"><h4>4. 변환 결과 검토</h4><Review preview={preview} /></div>}

    {preview && <fieldset className="stack" disabled={!restored || disabled || busy}><legend>5. 변환 이력 저장 · 승인 전 배치 생성</legend>
      <p className="muted">저장하면 원본·정책·결과가 이력으로 남고 승인 전 월별 수요 배치가 만들어집니다. 저장은 승인이 아닙니다. 별도로 다시 등록할 필요가 없습니다.</p>
      <div className="sales-columns"><label className="field"><span>작성자 역할 코드</span><input value={createdBy} onChange={(event) => setCreatedBy(event.target.value)} aria-invalid={!ROLE_CODE.test(createdBy)} /></label>
        <label className="field"><span>출처 설명</span><input value={sourceNote} maxLength={1000} onChange={(event) => setSourceNote(event.target.value)} /></label></div>
      <button type="button" className="button primary" disabled={!canSave} onClick={() => void save()}>변환 이력 저장 · 배치 생성</button>
      {(preview.status !== 'TRANSFORMED_PREVIEW' || preview.issues_total > 0 || preview.total === 0) && <p className="muted">상태가 "변환 미리보기 완료"이고 오류가 0건이며 월별 수요가 1행 이상일 때만 저장할 수 있습니다.</p>}
    </fieldset>}
    {saved && <Notice tone="ok">변환 이력 저장 완료 ({saved.reused ? '같은 이력 재사용 · 200' : '신규 · 201'}). 배치 {saved.detail.batch_id} · 상태 {saved.detail.batch_status}. {saved.detail.batch_status === 'APPROVED' ? '이 배치는 이미 승인되어 있습니다.' : saved.detail.batch_status === 'REJECTED' ? '이 배치는 반려된 상태입니다.' : '아직 승인되지 않았습니다. 아래 배치에서 검증 결과를 확인하고 승인하세요.'}</Notice>}

    <div className="stack"><div className="panel-heading"><h4>변환 이력</h4><button type="button" className="button" disabled={!restored || disabled || busy} onClick={() => void loadHistory()}>변환 이력 새로고침</button></div>
      {historyError && <Notice tone="warn">{historyError}</Notice>}
      {history && history.length === 0 && <p className="muted">이 데이터셋에 저장된 변환 이력이 없습니다.</p>}
      {history && history.length > 0 && <div className="table-scroll"><table><caption>이번 작업의 변환 이력</caption>
        <thead><tr><th>저장 시각</th><th>작성자</th><th>배치 상태</th><th>변환 ID</th><th>동작</th></tr></thead>
        <tbody>{history.map((item) => <tr key={item.transformation_id}><td>{item.created_at}</td><td>{item.created_by}</td><td>{item.batch_status}</td><td className="code">{item.transformation_id.slice(0, 8)}</td>
          <td><button type="button" disabled={!restored || disabled || busy} onClick={() => void openDetail(item.transformation_id)}>상세</button>{' '}
            <button type="button" disabled={!restored || disabled || busy} onClick={() => onBatch(item.batch_id)}>배치 검토</button></td></tr>)}</tbody></table></div>}
      {detail && <div className="stack"><p><strong>변환 {detail.transformation_id.slice(0, 8)}</strong> · 배치 {detail.batch_id} · 현재 배치 상태 {detail.batch_status} · 정책 확인 {detail.preview.policy.user_confirmed ? '됨' : '안 됨'}</p>
        <p className="muted">승인 여부는 배치 상태로 확인합니다. 아래는 저장 당시의 계산 내용입니다.</p><Review preview={detail.preview} /></div>}
    </div>
  </section>;
}
