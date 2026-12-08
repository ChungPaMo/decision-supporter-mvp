import {useHelpView} from '../app/helpContext';
import { DragEvent, useEffect, useMemo, useRef, useState } from 'react';
import { BATCH_TONE, BatchSt, Empty, ENTITY_NAME, failure, failureCode, go, Icon, Kpi, Notice, num, St, Tag, when } from '../app/core';
import { readIngestDraft, writeIngestDraft } from '../app/workspaceDrafts';
import IngestAssistPanel, { NormalizedRows } from '../components/IngestAssistPanel';
import MappingReviewList, { MAPPING_STATUS, MappingReviewCounts, MappingReviewEntry, MappingReviewStatus } from '../components/MappingReviewList';
import '../styles/mapping-review.css';
import SalesTransformPanel from '../components/SalesTransformPanel';
import BusinessResolutionPanel, { ResolutionOption } from '../components/BusinessResolutionPanel';
import XlsxRangePicker, { describeSelection, isXlsx } from '../components/XlsxRangePicker';
import { apiClient, DocumentVerdict, sha256Hex } from '../services/api';
import { useProductionStore } from '../store/productionStore';
import { BatchDetail, BatchStatus, BatchSummary, Entity, ValidationResult } from '../types/api';
import { DBMatchResult, MappingReply, ProfileReply, XlsxTableSelection } from '../types/ingestion';
import { ReceiptPage } from '../types/modules';
import type { ResolutionTarget } from '../types/businessResolution';

const ACCEPT = /\.(xlsx|xlsm|csv)$/i;
const DOCUMENT_BATCH_SIZE = 25;
const ROLE = /^[A-Za-z0-9][A-Za-z0-9_.-]{1,59}$/;
const DOC_ORDER = ['BOM', 'MPS', 'MRP', 'RCCP', 'CRP', 'MES', 'ERP', '미분류', '확인 필요'];
const DOC_COLOR: Record<string, string> = { BOM: '#00a896', MPS: '#2f6ea5', MRP: '#6b5bb5', RCCP: '#a8650e', CRP: '#c0392f', MES: '#17835f', ERP: '#52625f', 미분류: '#b9c2c0', '확인 필요': '#e0a93b' };

// 등록 순서. 파일 하나가 한 줄을 채운다. 제품·자재가 먼저 승인돼야 뒤의 것을 검증할 수 있다.
interface Slot { key: string; entity: Entity; section: string | null; label: string; tech: string; hint: RegExp | null; optional?: boolean }
const SLOTS: Slot[] = [
  { key: 'product', entity: 'product', section: null, label: '제품 목록', tech: '제품', hint: null },
  { key: 'material', entity: 'material', section: null, label: '자재 목록', tech: '자재', hint: null },
  { key: 'bom', entity: 'bom', section: null, label: '제품 구성표', tech: 'BOM', hint: null },
  { key: 'inventory', entity: 'inventory', section: null, label: '재고 현황', tech: '재고', hint: null },
  { key: 'capacity.resources', entity: 'capacity', section: 'resources', label: '설비·인력 목록', tech: 'CAPA · 자원', hint: /resource|자원|설비목록/i },
  { key: 'capacity.quantity_limits', entity: 'capacity', section: 'quantity_limits', label: '생산 수량 한도', tech: 'CAPA · 수량 한도', hint: /quantity|limit|한도/i },
  { key: 'capacity.hours_budgets', entity: 'capacity', section: 'hours_budgets', label: '설비 가동 시간', tech: 'CAPA · 시간 예산', hint: /hour|budget|시간/i },
  { key: 'routing', entity: 'routing', section: 'routing_steps', label: '공정 순서', tech: 'Routing', hint: null },
  { key: 'monthly_demand', entity: 'monthly_demand', section: null, label: '월별 수요', tech: '월별 수요', hint: null },
  // 선택 자료. 없어도 예측·계획은 되지만, 넣으면 앞으로 들어올 자재를 계획에 반영한다.
  { key: 'workbook_reference', entity: 'workbook_reference', section: null, label: '원천 업무 자료', tech: '외부 원천 자료 (선택)', hint: null, optional: true },
  { key: 'scheduled_receipt', entity: 'scheduled_receipt', section: null, label: '예정 입고', tech: '발주·입고 예정 (선택)', hint: /receipt|입고|발주/i, optional: true },
];
const REQUIRED = SLOTS.filter((s) => !s.optional);
// 컬럼 후보 추천을 지원하는 유형. 나머지는 표준 열 이름 그대로 등록한다.
const ASSISTED: Entity[] = ['product', 'material', 'bom', 'inventory', 'monthly_demand'];
const acceptsRange = (entity: Entity) => ASSISTED.includes(entity) || entity === 'workbook_reference';
const slotFor = (entity: Entity | null, section: string | null, name: string): string | null => {
  if (!entity) return null;
  const same = SLOTS.filter((s) => s.entity === entity);
  return (same.find((s) => s.section === section) ?? same.find((s) => s.hint?.test(name)) ?? same[0])?.key ?? null;
};

interface UploadDocument {
  id: string; file: File; verdict?: DocumentVerdict; error?: string;
  tables?: XlsxTableSelection[]; matched?: boolean; tablesDetected?: number;
}
interface Item {
  id: string; file: File; sha: string; slot: string | null; note: string; manual: boolean;
  batch: BatchDetail | BatchSummary | null; busy: boolean; error: string;
  range: XlsxTableSelection | null; rangeRequired?: boolean; picks: Record<string, string>;
  mapping?: MappingReply; mappingOverrideKey?: string; previewStatus?: BatchStatus; preview?: ValidationResult; confirmed?: boolean;
  routeState?: 'unsupported' | 'transform';
  profile?: ProfileReply; defaultUnit?: string; refreshing?: boolean; editId?: string;
}
type SalesPreset = { files: File[]; key: number; range?: XlsxTableSelection; storedTarget?: ResolutionTarget };
interface IngestDraft {
  items: Item[]; staged: File[]; documents: UploadDocument[];
  selected: string; reviewBatchId: string | null; overrides: Record<string, string>;
  documentFilter: string | null; salesOpen: boolean; preset: SalesPreset | null;
  salesDraftId?: string; intakeTab?: 'classify' | 'match'; matchRequested?: boolean;
  mappingCategory?: string; mappingIssuesOnly?: boolean;
}
type FsEntry = { isFile: boolean; isDirectory: boolean; file?: (ok: (f: File) => void, fail: () => void) => void; createReader?: () => { readEntries: (ok: (e: FsEntry[]) => void, fail: () => void) => void } };
async function filesFromEntry(entry: FsEntry): Promise<File[]> {
  if (entry.isFile && entry.file) return new Promise((resolve) => entry.file!((f) => resolve([f]), () => resolve([])));
  if (!entry.isDirectory || !entry.createReader) return [];
  const reader = entry.createReader();
  const all: File[] = [];
  for (;;) {
    const batch = await new Promise<FsEntry[]>((resolve) => reader.readEntries(resolve, () => resolve([])));
    if (!batch.length) break;
    for (const child of batch) all.push(...await filesFromEntry(child));
  }
  return all;
}
function processingStatus(item: Item) {
  if (item.busy) return <St tone="info">등록 중</St>;
  if (item.batch) return <BatchSt status={item.batch.status} />;
  const status = MAPPING_STATUS[mappingStatus(item)];
  return <St tone={status.tone}>{status.label}</St>;
}

function mappingStatus(item: Item): MappingReviewStatus {
  if (item.routeState === 'unsupported') return 'unsupported';
  const validation = isDetail(item.batch) ? item.batch.validation : undefined;
  const partial = validation?.file?.meta?.reference_partial ?? item.preview?.file?.meta?.reference_partial;
  if (partial?.excluded_rows.length) return 'review';
  if (!item.error && (item.batch?.status === 'APPROVED' || item.batch?.status === 'READY_FOR_APPROVAL' ||
      (!item.batch && item.previewStatus === 'READY_FOR_APPROVAL'))) return 'matched';
  return 'review';
}

const isDetail = (batch: Item['batch']): batch is BatchDetail => !!batch && 'validation' in batch;
function sameRange(selected: XlsxTableSelection | null, saved?: XlsxTableSelection) {
  if (!selected || !saved) return !selected && !saved;
  return (Object.keys(selected) as Array<keyof XlsxTableSelection>).every((key) => selected[key] === saved[key]);
}

export default function IngestPage({ onChanged, guide }: { onChanged: () => void; guide?: string }) {
  const [items, setItems] = useState<Item[]>([]);
  const [staged, setStaged] = useState<File[]>([]);   // 올렸지만 아직 분류하지 않은 파일
  const [sorting, setSorting] = useState(false);
  const [processing, setProcessing] = useState(false);
  const [intakeTab, setIntakeTab] = useState<'classify' | 'match'>('classify');
  const [matchRequested, setMatchRequested] = useState(false);
  const matchRunning = useRef(false);
  const [server, setServer] = useState<BatchSummary[]>([]);
  const [selected, setSelected] = useState<string>('product');
  const [reviewBatchId, setReviewBatchId] = useState<string | null>(null);
  const [over, setOver] = useState(false);
  const [message, setMessage] = useState<{ tone: 'ok' | 'warn' | 'bad'; text: string } | null>(null);
  const [running, setRunning] = useState(false);
  const [source, setSource] = useState('SYNTHETIC');
  const [note, setNote] = useState('충파모 공식 합성 자료');
  const [actor, setActor] = useState('planner01');
  const [reason, setReason] = useState('');
  const [overrides, setOverrides] = useState<Record<string, string>>({});
  const datasetId = useProductionStore((state) => state.datasetId);
  const [salesOpen, setSalesOpen] = useState(false);
  const [salesMounted, setSalesMounted] = useState(false);
  const [salesDraftId, setSalesDraftId] = useState('initial');
  const [ledger, setLedger] = useState<ReceiptPage | null>(null);
  const [ledgerError, setLedgerError] = useState('');
  const [asOf, setAsOf] = useState(() => new Date().toISOString().slice(0, 10));
  const [documents, setDocuments] = useState<UploadDocument[]>([]);
  const [mappingCategory, setMappingCategory] = useState('');
  const [mappingIssuesOnly, setMappingIssuesOnly] = useState(true);
  const [showRegistration, setShowRegistration] = useState(false);
  const mappingPanel = useRef<HTMLElement>(null);
  const [documentFilter, setDocumentFilter] = useState<string | null>(null);
  const [preset, setPreset] = useState<SalesPreset | null>(null);
  const salesPanel = useRef<HTMLElement>(null);
  const reviewPanel = useRef<HTMLElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const alive = useRef(true);
  const itemsRef = useRef<Item[]>([]);
  itemsRef.current = items;

  const [draftLoaded, setDraftLoaded] = useState(false);
  const interruptedEdits = useRef<Item[]>([]);
  useEffect(() => {
    let active = true;
    void readIngestDraft<IngestDraft>(datasetId).then(saved => {
      if (!active || !saved) return;
      const incomplete = new Set(saved.items.filter(item => item.busy && !item.batch).map(item => item.file));
      const restored = saved.items.filter(item => !incomplete.has(item.file));
      interruptedEdits.current = restored.filter(item => item.refreshing);
      setItems(restored.map(item => ({ ...item, busy: false, refreshing: false })));
      setIntakeTab(saved.intakeTab ?? 'classify');
      setMatchRequested(saved.matchRequested ?? false);
      // An interrupted browser request never resumes by itself after a reload.
      const classified = new Set(saved.documents.filter(doc => doc.verdict || doc.error).map(doc => doc.file));
      setDocuments(saved.documents.filter(doc => doc.verdict || doc.error));
      setStaged(saved.staged.filter(file => !classified.has(file)));
      setSelected(saved.selected);
      setReviewBatchId(saved.reviewBatchId);
      setOverrides(saved.overrides);
      setDocumentFilter(saved.documentFilter);
      setMappingCategory(saved.mappingCategory ?? '');
      setMappingIssuesOnly(saved.mappingIssuesOnly ?? true);
      setSalesOpen(saved.salesOpen);
      setSalesMounted(saved.salesOpen);
      setSalesDraftId(saved.salesDraftId ?? 'initial');
      setPreset(saved.preset);
    }).catch(() => undefined).finally(() => { if (active) setDraftLoaded(true); });
    return () => { active = false; };
  }, [datasetId]);
  useEffect(() => {
    if (!draftLoaded) return;
    const saved: IngestDraft = { items, staged, documents, selected, reviewBatchId, overrides, documentFilter,
      salesOpen, preset, salesDraftId, mappingCategory, mappingIssuesOnly, intakeTab, matchRequested };
    const timer = window.setTimeout(() => { void writeIngestDraft(datasetId, saved).catch(() => undefined); }, 200);
    return () => window.clearTimeout(timer);
  }, [datasetId, draftLoaded, items, staged, documents, selected, reviewBatchId, overrides, documentFilter, salesOpen, preset, salesDraftId, mappingCategory, mappingIssuesOnly, intakeTab, matchRequested]);

  const loadServer = async () => {
    const list = await apiClient.allBatches();
    if (alive.current) setServer(list);
    return list;
  };
  useEffect(() => { alive.current = true; void loadServer().catch((e) => setMessage({ tone: 'bad', text: failure(e) })); return () => { alive.current = false; }; }, []);
  const patch = (id: string, change: Partial<Item>) => setItems((list) => list.map((item) => (item.id === id ? { ...item, ...change } : item)));
  const slotOf = (key: string | null) => SLOTS.find((s) => s.key === key) ?? null;
  const updateAssessment = (reviewed: Item, change: Partial<Item>) => setItems(list => list.map(item =>
    item.id === reviewed.id && item.slot === reviewed.slot && item.range === reviewed.range && item.picks === reviewed.picks
      && item.defaultUnit === reviewed.defaultUnit && item.editId === reviewed.editId ? { ...item, ...change } : item));
  // 파일을 올리지 않았어도 서버에 이미 있는 자료를 줄에 붙여 보여 준다.
  const rows = useMemo(() => {
    return SLOTS.flatMap(slot => {
      const assigned = items.filter(i => i.slot === slot.key);
      const uploaded = assigned.map(item => {
        const latest = item.batch && server.find(batch => batch.batch_id === item.batch?.batch_id);
        return { key: item.id, slot, item: item as Item | null,
          batch: latest && latest.version > item.batch!.version ? latest : item.batch };
      });
      const saved = server.filter(b => b.status !== 'REJECTED' && slotFor(b.entity, null, b.file.name) === slot.key
        && !items.some(i => i.batch?.batch_id === b.batch_id));
      const entries = [...uploaded, ...saved.map(batch => ({ key: batch.batch_id, slot, item: null, batch }))];
      return entries.length ? entries : [{ key: slot.key, slot, item: null, batch: null }];
    });
  }, [items, server]);
  const needsReview = items.filter(i => !i.slot && !i.busy && !i.routeState);
  const reviewEntries = useMemo(() => {
    const entries: MappingReviewEntry[] = [];
    const categories = new Map(documents.map(document => [document.file, document.verdict?.category]));
    for (const item of items) {
      const slot = SLOTS.find(candidate => candidate.key === item.slot);
      const editable = !!slot && acceptsRange(slot.entity);
      entries.push({ id: item.id, file: item.file, category: categories.get(item.file) ?? '확인 필요',
        label: slot?.label ?? '등록 유형 확인', span: item.range ? describeSelection(item.range) : '파일 전체',
        status: mappingStatus(item), editable, reason: item.error || item.note });
    }
    return entries;
  }, [documents, items]);
  const selectedEntry = reviewEntries.find(entry => entry.id === selected);
  const reviewItem = selectedEntry ? items.find(item => item.id === selectedEntry.id) : undefined;
  const selectedRow = rows.find(row => row.key === selected) ?? rows.find(row => row.slot.key === selected) ?? rows[0];
  const reviewingTransformation = selected === 'monthly_demand' && reviewBatchId !== null;
  const reviewedBatch = reviewingTransformation
    ? server.find((batch) => batch.batch_id === reviewBatchId && batch.entity === 'monthly_demand')
    : undefined;
  const current = reviewingTransformation
    ? { slot: selectedRow.slot, batch: reviewedBatch ?? null,
        item: reviewedBatch && selectedRow.item?.batch?.batch_id === reviewedBatch.batch_id ? selectedRow.item : null }
    : selectedRow;

  useEffect(()=>{if(draftLoaded && guide) setIntakeTab(guide==='match'?'match':'classify')},[guide,draftLoaded]);
  const helpBatch = selectedEntry ? reviewItem?.batch : current.batch;
  useHelpView('ingest',()=>({section:intakeTab==='match'?'match':'classify',
    refresh:intakeTab==='match' && helpBatch ? async()=>{
      const stored=helpBatch!;
      const fresh=await apiClient.getBatch(stored.batch_id);
      if(fresh.batch_id!==stored.batch_id||fresh.file.sha256!==stored.file.sha256)throw Error('배치 불일치');
      return `배치 ${fresh.batch_id} · ${selectedEntry?.label ?? current.slot.label} · ${BATCH_TONE[fresh.status].label}. 승인 ${fresh.approved_record_count}행. ${selectedEntry?.reason??''}`;
    }:undefined,summary:intakeTab==='classify'
    ? `추가한 파일 ${staged.length}개, 작업 문서 ${documents.length}개입니다. 문서 종류와 미분류 사유를 확인하세요.`
    : selectedEntry ? `${selectedEntry.label} · ${selectedEntry.span} · ${MAPPING_STATUS[selectedEntry.status].label}. ${selectedEntry.reason||''}${reviewItem?.batch?' 배치 '+reviewItem.batch.batch_id:''}`
      : `처리 후보 ${reviewEntries.length}건 중 사용자 확인 필요 ${reviewEntries.filter(e=>e.status==='review').length}건입니다. 상세 근거를 보려면 표를 선택하세요.`}));
  async function accept(raw: File[]) {
    const files = raw.filter((f) => ACCEPT.test(f.name) && !f.name.startsWith('~$'));
    setMessage(null);
    if (!draftLoaded) return;
    if (!files.length) { setMessage({ tone: 'warn', text: '엑셀(.xlsx, .xlsm)이나 CSV 파일을 넣어 주세요.' }); return; }
    // 올리기만 한다. 분류는 "분류하기"를 눌러야 시작한다.
    setStaged(list => [...new Set([...list, ...files])]);
  }
  async function classify() {
    const files = staged;
    if (!draftLoaded || !files.length || sorting || processing) return;
    const added = files.map(file => ({ id: crypto.randomUUID(), file }));
    setSorting(true);
    setMessage(null);
    setDocumentFilter(null);
    setDocuments(list => [...list, ...added]);

    try {
      for (let offset = 0; offset < added.length && alive.current; offset += DOCUMENT_BATCH_SIZE) {
        const group = added.slice(offset, offset + DOCUMENT_BATCH_SIZE);
        let classified: UploadDocument[];
        try {
          const { results } = await apiClient.classifyDocuments(group.map(document => document.file));
          // 서버는 요청 순서대로 파일당 1건을 반환한다. 같은 이름의 원본도 별도로 관리한다.
          if (results.length !== group.length) throw new Error('문서 분류 결과 수가 원본 파일 수와 다릅니다.');
          classified = group.map((document, index) => ({ ...document, verdict: results[index] }));
        } catch (error) {
          classified = group.map(document => ({ ...document, error: failure(error) }));
        }
        const byId = new Map(classified.map(document => [document.id, document]));
        if (alive.current) setDocuments(list => list.map(document => byId.get(document.id) ?? document));
      }
    } finally {
      if (alive.current) { setStaged(remaining => remaining.filter(file => !files.includes(file))); setSorting(false); }
    }
  }
  const unmatched = documents.filter(document => document.verdict && !document.matched);
  const completedMatches = documents.filter(document => document.matched).length;

  function itemFromMatch(document: UploadDocument, result: DBMatchResult, hash: string, index: number): Item {
    return {
      id: `${document.id}-${index}`, file: document.file, sha: hash, slot: slotFor(result.entity, result.section, document.file.name),
      note: result.reason, manual: false, batch: null, busy: false, error: '',
      range: result.table_selection, rangeRequired: isXlsx(document.file) && result.entity !== 'capacity' && result.entity !== 'routing',
      picks: result.overrides, mapping: result.mapping ?? undefined, mappingOverrideKey: JSON.stringify(result.overrides),
      preview: result.preview ?? undefined, previewStatus: result.preview?.status, confirmed: result.status === 'MATCHED',
      routeState: result.status === 'UNSUPPORTED' ? 'unsupported' : undefined,
    };
  }

  useEffect(() => {
    if (!draftLoaded || !matchRequested || matchRunning.current || sorting) return;
    const queue = documents.filter(document => document.verdict && !document.matched);
    matchRunning.current = true;
    setProcessing(true);
    void (async () => {
      try {
        for (const document of queue) {
          if (!alive.current) break;
          let entries: Item[];
          let tablesDetected = 0;
          try {
            const reply = document.verdict?.readable
              ? await apiClient.matchDocument(document.file, document.verdict.category, { id: document.id }) : null;
            tablesDetected = reply?.tables_detected ?? 0;
            entries = (reply?.results ?? [{
              status: 'REVIEW', entity: null, section: null, table_selection: null, preview: null,
              mapping: null, overrides: {}, reason: document.verdict?.reason || '문서 범위를 확인하세요.',
            } satisfies DBMatchResult]).map((result, index) => itemFromMatch(document, result, reply?.source_sha256 ?? '', index));
          } catch (problem) {
            entries = [itemFromMatch(document, { status: 'REVIEW', entity: null, section: null, table_selection: null,
              preview: null, mapping: null, overrides: {}, reason: failure(problem) }, '', 0)];
          }
          if (!alive.current) break;
          setItems(list => {
            const keep = list.filter(item => item.file !== document.file || item.batch || item.manual ||
              Object.keys(item.picks).length > 0);
            return [...keep, ...entries.filter(entry => !keep.some(item =>
              item.file === entry.file && item.slot === entry.slot && sameRange(item.range, entry.range ?? undefined)))];
          });
          setDocuments(list => list.map(entry => entry.id === document.id ? { ...entry, matched: true, tablesDetected } : entry));
        }
      } finally {
        matchRunning.current = false;
        if (alive.current) { setProcessing(false); setMatchRequested(false); }
      }
    })();
  }, [draftLoaded, matchRequested, documents, sorting]);

  const editRequests = useRef(new Map<string, ReturnType<typeof window.setTimeout>>());
  useEffect(() => () => { for (const timer of editRequests.current.values()) window.clearTimeout(timer); }, []);
  useEffect(() => {
    if (!draftLoaded) return;
    const pendingEdits = interruptedEdits.current;
    interruptedEdits.current = [];
    for (const item of pendingEdits) recheckMatch(item, {}, false, item.editId);
  }, [draftLoaded]);

  function recheckMatch(item: Item, change: Partial<Item>, refreshMapping = false, editId: string = crypto.randomUUID()) {
    const revised = { ...item, ...change, editId, manual: true, confirmed: false, refreshing: true,
      preview: undefined, previewStatus: undefined, error: '' };
    patch(item.id, revised);
    const previous = editRequests.current.get(item.id);
    if (previous !== undefined) window.clearTimeout(previous);
    editRequests.current.set(item.id, window.setTimeout(async () => {
      const entity = slotOf(revised.slot)?.entity;
      if (!entity || (revised.rangeRequired && !revised.range)) {
        updateAssessment(revised, { refreshing: false });
        return;
      }
      try {
        const reply = await apiClient.matchDocument(revised.file, '', { id: editId, entity, selection: revised.range,
          overrides: revised.picks, defaultUnit: revised.defaultUnit, includeMapping: refreshMapping || !revised.mapping });
        const result = reply.results[0];
        if (alive.current) updateAssessment(revised, { preview: result.preview ??
          (entity === 'workbook_reference' && item.range === revised.range ? item.preview : undefined),
          previewStatus: result.preview?.status, mapping: result.mapping ?? revised.mapping, sha: reply.source_sha256,
          confirmed: result.status === 'MATCHED', note: result.reason, refreshing: false });
      } catch (problem) {
        if (alive.current) updateAssessment(revised, { error: failure(problem), refreshing: false });
      }
    }, 220));
  }

  function openSales(file: File, range?: XlsxTableSelection | null, stored?: ResolutionTarget) {
    setShowRegistration(true);
    setPreset({ files: [file], key: Date.now(), range: range ?? undefined, storedTarget: stored });
    setSalesMounted(true);
    setSalesOpen(true);
    salesPanel.current?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }
  async function drop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault(); setOver(false);
    const entries = Array.from(event.dataTransfer.items ?? []).map((it) => (it as unknown as { webkitGetAsEntry?: () => FsEntry | null }).webkitGetAsEntry?.()).filter(Boolean) as FsEntry[];
    void accept(entries.length ? (await Promise.all(entries.map(filesFromEntry))).flat() : Array.from(event.dataTransfer.files));
  }

  const actorOk = ROLE.test(actor);
  const noteOk = source === 'CLIENT_UPLOAD' || note.trim().length > 0;
  const finish = async () => { await loadServer().catch(() => undefined); onChanged(); };

  const needsConfirmation = (item: Item) => item.previewStatus !== 'READY_FOR_APPROVAL';

  async function register(item: Item): Promise<BatchDetail | null> {
    const slot = slotOf(item.slot);
    if (!slot || item.refreshing || needsConfirmation(item) || (item.rangeRequired && !item.range)) return null;
    if (item.range && !acceptsRange(slot.entity)) return null;
    patch(item.id, { busy: true, error: '' });
    try {
      const sha = item.sha || await sha256Hex(item.file);
      const created = await apiClient.uploadBatch(item.file, slot.entity, {
        source_type: source, source_note: note, created_by: actorOk ? actor : undefined,
        ...(item.defaultUnit ? { default_unit: item.defaultUnit } : {}),
        ...(Object.keys(item.picks).length ? { column_overrides: item.picks } : {}),
        ...(item.range ? { table_selection: item.range } : {}),
      });
      patch(item.id, { busy: false, batch: created, sha });
      return created;
    } catch (error) {
      if (failureCode(error) === 'DUPLICATE_UPLOAD') {
        // 서버가 알려 준 배치를 다시 읽어 원본 SHA 와 유형이 같은지 확인한다. 파일 이름으로 찾지 않는다.
        const id = (error as { detail?: { details?: { batch_id?: string } } })?.detail?.details?.batch_id;
        const detail = id ? await apiClient.getBatch(id).catch(() => null) : null;
        const same = !!detail && !!item.sha && detail.file.sha256 === item.sha && detail.entity === slot.entity && detail.status !== 'REJECTED'
          && sameRange(item.range, detail.validation?.table_selection)
          && (item.defaultUnit || null) === (detail.settings.default_unit || null)
          && Object.keys(item.picks).length === Object.keys(detail.settings.column_overrides).length
          && Object.entries(item.picks).every(([field, value]) => detail.settings.column_overrides[field] === value);
        patch(item.id, { busy: false, batch: same ? detail : null, error: same ? '' : '같은 파일이 이미 올라가 있다고 하지만 그 자료를 확인하지 못했습니다. 승인하지 않았습니다. "기록"에서 확인한 뒤 다시 올리세요.' });
        await loadServer().catch(() => undefined);
        return same ? detail : null;
      }
      patch(item.id, { busy: false, error: failure(error) });
      return null;
    }
  }
  async function approve(item: Item | null, batch: BatchDetail | BatchSummary): Promise<boolean> {
    if (!batch.result_digest) { setMessage({ tone: 'bad', text: '승인할 검증 결과가 없습니다.' }); return false; }
    if (item) patch(item.id, { busy: true, error: '' });
    // 파일을 골라서 시작한 승인은 그 파일의 SHA 를 함께 보낸다. 다른 원본의 배치라면 서버가 409 로 막는다.
    try { const done = await apiClient.approveBatch(batch.batch_id, actor, batch.result_digest, item?.sha || undefined); if (item) patch(item.id, { busy: false, batch: done }); return true; }
    catch (error) { if (item) patch(item.id, { busy: false, error: failure(error) }); else setMessage({ tone: 'bad', text: failure(error) }); return false; }
  }
  async function reject(item: Item | null, batch: BatchDetail | BatchSummary) {
    if (!reason.trim()) { setMessage({ tone: 'warn', text: '반려 사유를 적어 주세요.' }); return; }
    try { const done = await apiClient.rejectBatch(batch.batch_id, actor, reason); if (item) patch(item.id, { batch: done }); setReason(''); setMessage({ tone: 'ok', text: `${batch.file.name}을 반려했습니다.` }); await finish(); }
    catch (error) { setMessage({ tone: 'bad', text: failure(error) }); }
  }
  async function revalidate(item: Item | null, batch: BatchDetail | BatchSummary) {
    const chosen = Object.fromEntries(Object.entries(overrides).filter(([, v]) => v.trim()));
    // 열 지정만 바꾼다. sheet·default_unit 은 보내지 않아 서버가 기존 값을 유지한다 (null 을 보내면 지워진다).
    try { const done = await apiClient.revalidateBatch(batch.batch_id, { expected_version: batch.version, column_overrides: { ...batch.settings.column_overrides, ...chosen } }); if (item) patch(item.id, { batch: done }); setOverrides({}); await finish(); }
    catch (error) { setMessage({ tone: 'bad', text: failure(error) }); }
  }

  // 선택 범위와 수동 매핑은 파일별로 확인한다. 표준 파일은 순서대로 검증한다.
  async function runAll() {
    if (!actorOk || !noteOk) { setMessage({ tone: 'warn', text: '등록할 때 남기는 정보를 확인하세요.' }); return; }
    setRunning(true); setMessage(null);
    let approved = 0, held = 0;
    try {
      for (const { slot, item, batch: saved } of pending) {
        if (!item) continue;
        let candidate = item;
        if (approved && !saved && slot.entity !== 'workbook_reference') {
          try {
            const reply = await apiClient.matchDocument(item.file, '', { entity: slot.entity, selection: item.range,
              overrides: item.picks, defaultUnit: item.defaultUnit, includeMapping: false });
            const result = reply.results[0];
            candidate = { ...item, preview: result.preview ?? undefined, previewStatus: result.preview?.status,
              confirmed: result.status === 'MATCHED', note: result.reason };
            patch(item.id, candidate);
          } catch (problem) {
            patch(item.id, { error: failure(problem) }); held += 1; continue;
          }
        }
        if (!saved && candidate.previewStatus !== 'READY_FOR_APPROVAL') { held += 1; continue; }
        const batch = saved ?? await register(candidate);
        if (batch?.status === 'APPROVED' || (batch?.status === 'READY_FOR_APPROVAL' && await approve(candidate, batch))) {
          approved += 1;
        } else held += 1;
      }
      await finish();
    } finally {
      setRunning(false);
      setMessage({ tone: held ? 'warn' : 'ok', text: `등록·승인 ${approved}건 완료${held ? ` · 사용자 확인 ${held}건` : ''}` });
    }
  }

  async function open(key: string) {
    setSelected(key); setReviewBatchId(null); setOverrides({});
    const row = rows.find(r => r.key === key);
    if (row?.item && row.batch && !isDetail(row.batch)) { try { patch(row.item.id, { batch: await apiClient.getBatch(row.batch.batch_id) }); } catch { /* 요약만 보여 준다 */ } }
  }
  const [peek, setPeek] = useState<BatchDetail | null>(null);
  useEffect(() => {
    let active = true;
    setPeek(null);
    if (current && !current.item && current.batch) void apiClient.getBatch(current.batch.batch_id).then((d) => { if (active) setPeek(d); }).catch(() => undefined);
    return () => { active = false; };
  }, [current?.batch?.batch_id, current?.batch?.version, current?.item]);

  const done = new Set(rows.filter(r => !r.slot.optional && r.batch?.status === 'APPROVED').map(r => r.slot.key)).size;
  const masterReady = ['product', 'material'].every(key => rows.some(r => r.slot.key === key && r.batch?.status === 'APPROVED'));
  const dependencyOnly = (item: Item) => {
    const preview = item.preview;
    const issues = preview?.sheets.flatMap(sheet => sheet.issues.filter(issue => issue.severity === 'ERROR')) ?? [];
    return !!preview && issues.length > 0 && issues.length === preview.blocking_error_count &&
      issues.every(issue => ['PRODUCT_NOT_REGISTERED', 'MATERIAL_NOT_REGISTERED', 'CAPACITY_REFERENCE_INVALID'].includes(issue.code));
  };
  const pending = rows.filter(({ item, batch }) => item && !item.refreshing &&
    (batch?.status === 'READY_FOR_APPROVAL' || (!batch &&
      (item.previewStatus === 'READY_FOR_APPROVAL' || dependencyOnly(item)))));
  const registerable = pending.filter(({ item, batch }) => batch || item?.previewStatus === 'READY_FOR_APPROVAL').length;
  const stuck = rows.filter((r) => r.item?.error || r.batch?.status === 'MAPPING_HOLD' || r.batch?.status === 'HAS_ERRORS');
  const nextRow = rows.find((r) => !r.slot.optional && r.batch?.status !== 'APPROVED');
  const orphans = server.filter((b) => (b.status === 'MAPPING_HOLD' || b.status === 'HAS_ERRORS') && !rows.some((r) => r.batch?.batch_id === b.batch_id));
  const docCounts = useMemo(() => {
    const totals = new Map<string, number>();
    for (const { verdict } of documents) {
      if (verdict) totals.set(verdict.category, (totals.get(verdict.category) ?? 0) + 1);
    }
    return [...DOC_ORDER, ...[...totals.keys()].filter(category => !DOC_ORDER.includes(category))]
      .flatMap(category => totals.has(category) ? [[category, totals.get(category)!] as const] : []);
  }, [documents]);
  const classifiedCount = documents.filter(document => document.verdict).length;
  const failedCount = documents.filter(document => document.error).length;
  const batch = current?.batch ?? null;
  const detail = isDetail(batch) ? batch : peek && peek.batch_id === batch?.batch_id ? peek : null;
  const formalResolution = detail?.validation?.file?.meta?.formal_resolution;
  const holds = detail?.validation?.sheets.flatMap((sheet) => sheet.holds) ?? [];
  const issues = detail?.validation?.sheets.flatMap((sheet) => sheet.issues) ?? [];
  const reviewedRange = detail?.validation?.table_selection;
  const busyAny = running || sorting || processing || items.some(i => i.busy || i.refreshing);
  function storedTarget(item: Item): ResolutionTarget | undefined {
    if (!item.range) return;
    const saved = items.find(source => source.slot === 'workbook_reference' && source.sha === item.sha &&
      source.batch?.status === 'APPROVED' && sameRange(source.range, item.range ?? undefined))?.batch;
    if (saved) return { source_batch_id: saved.batch_id, expected_version: saved.version,
      expected_source_sha256: saved.file.sha256, selection: item.range };
  }
  const businessOptions = items.flatMap((item): ResolutionOption[] => {
    if ((item.slot !== 'bom' && item.slot !== 'inventory') || mappingStatus(item) !== 'review') return [];
    const target = storedTarget(item);
    return target ? [{ id: item.id, name: item.file.name, entity: item.slot, target }] : [];
  });
  const sourceBatches = server.filter(batch => batch.workbook_scope);
  for (const source of sourceBatches) {
    const scope = source.workbook_scope!;
    const entity = scope.kind === 'BOM_COMPONENT' ? 'bom' : scope.kind === 'STOCK_BALANCE' ? 'inventory' : null;
    if (entity && !businessOptions.some(option => option.target.source_batch_id === source.batch_id) &&
      !server.some(batch => batch.formal_source_batch_id === source.batch_id && batch.status === 'APPROVED')) {
      businessOptions.push({ id: source.batch_id, name: source.file.name, entity,
        target: { source_batch_id: source.batch_id, expected_version: source.version,
          expected_source_sha256: source.file.sha256, selection: scope.selection } });
    }
  }
  const pendingMasters = server.filter(batch => (batch.entity === 'product' || batch.entity === 'material') &&
    batch.status !== 'APPROVED' && batch.status !== 'REJECTED').map(batch => ({
      batch_id: batch.batch_id, expected_version: batch.version, expected_source_sha256: batch.file.sha256, name: batch.file.name,
    }));
  const groups = new Map<string, number>();
  for (const item of items.filter(item => mappingStatus(item) === 'review')) {
    const group = item.slot === 'bom' ? 'BOM 개정·효력과 기준 정보'
      : item.slot === 'inventory' ? '재고 기준일·창고 범위'
      : item.slot === 'monthly_demand' ? '수주·판매 확정 정보'
      : item.slot === 'product' || item.slot === 'material' ? '품목 마스터'
      : item.preview?.file?.meta?.reference_partial ? 'CRP 원본 일정 수정' : '기타 확인';
    groups.set(group, (groups.get(group) ?? 0) + 1);
  }
  const anyAction = rows.some((r) => (r.item && r.batch?.status !== 'APPROVED') || (r.batch && r.batch.status !== 'APPROVED'));
  // 예정 입고 줄을 보고 있을 때만 승인된 입고 원장을 읽는다.
  const receiptStatus = rows.find((r) => r.slot.key === 'scheduled_receipt')?.batch?.status;
  useEffect(() => {
    if (current?.slot.key !== 'scheduled_receipt' || !/^\d{4}-\d{2}-\d{2}$/.test(asOf)) return;
    let live = true; setLedgerError('');
    void apiClient.scheduledReceipts(asOf, 100, 0).then((page) => { if (live) setLedger(page); }).catch((e) => { if (live) { setLedger(null); setLedgerError(failure(e)); } });
    return () => { live = false; };
  }, [current?.slot.key, asOf, receiptStatus]);
  const draftItem = current?.item && (!current.batch || current.batch.status === 'REJECTED') ? current.item : null;

  return <>
    <div className="tabs" role="tablist" aria-label="자료 넣기 작업">
      <button type="button" id="classify-tab" role="tab" aria-controls="classify-panel" aria-selected={intakeTab === 'classify'}
        className={intakeTab === 'classify' ? 'on' : ''} onClick={() => setIntakeTab('classify')}>문서 분류</button>
      <button type="button" id="match-tab" role="tab" aria-controls="match-panel" aria-selected={intakeTab === 'match'}
        className={intakeTab === 'match' ? 'on' : ''} onClick={() => setIntakeTab('match')}>DB 매칭</button>
    </div>
    <div className="stack intake-pane" id="classify-panel" role="tabpanel" aria-labelledby="classify-tab" hidden={intakeTab !== 'classify'}>
    <div className={`drop${over ? ' over' : ''}`} role="button" tabIndex={0} aria-label="엑셀이나 CSV 파일을 끌어다 놓거나 눌러서 선택"
      onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)} onDrop={(e) => void drop(e)}
      onClick={() => input.current?.click()} onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') input.current?.click(); }}>
      <Icon name="upload" /><div><b>엑셀·CSV 파일이나 폴더를 여기에 놓으세요</b><span>올린 뒤 "분류하기"를 누르면 무슨 자료가 몇 개인지 나눠 보여 줍니다.</span></div>
      <span className="btn">파일 고르기</span>
      <input ref={input} type="file" accept=".xlsx,.xlsm,.csv" multiple hidden disabled={!draftLoaded} onChange={(e) => { void accept(Array.from(e.target.files ?? [])); e.target.value = ''; }} />
    </div>
    {server.length > 0 && <p className="small">추가 파일은 이번 작업에 포함됩니다. <a href="#ingest" target="_blank" rel="noopener noreferrer">새 작업에서 시작</a></p>}
    {staged.length > 0 && <section className="panel"><header><div><h2>올린 파일 {staged.length}개</h2><p>{sorting ? '분류하는 중입니다…' : '분류하면 파일의 업무 유형을 확인할 수 있습니다.'}</p></div>
      <div className="actions"><button type="button" className="btn" disabled={sorting || !!processing} onClick={() => { if (window.confirm('선택한 파일 목록을 비울까요?')) setStaged([]); }}>비우기</button>
        <button type="button" className="btn primary lg" disabled={sorting || !!processing} onClick={() => void classify()}>{sorting ? '분류 중…' : `${staged.length}개 분류하기`}<Icon name="play" /></button></div></header>
      <div className="body"><div className="chips">{staged.slice(0, 14).map((f) => <span key={f.name} className="chip static">{f.name}</span>)}{staged.length > 14 && <span className="chip static">외 {staged.length - 14}개</span>}</div></div></section>}
    {documents.length > 0 && <section className="panel" aria-label="문서 종류 분류 결과"><header>
      <div><h2>문서 종류 분류 결과</h2><p>원본 파일 {documents.length}개</p></div>
      <div className="actions">
        <button type="button" className="btn sm" disabled={busyAny} onClick={() => {
          if (!window.confirm('이 작업의 업로드와 매칭 결과를 비울까요? 등록·승인된 자료는 유지됩니다.')) return;
          setStaged([]); setDocuments([]); setItems([]); setMessage(null); setSelected('product');
          setMatchRequested(false); setDocumentFilter(null); setMappingCategory(''); setMappingIssuesOnly(true);
          setPreset(null); setSalesOpen(false); setSalesMounted(false); setReviewBatchId(null);
          setSalesDraftId(crypto.randomUUID());
        }}>결과 비우기</button>
        <button type="button" className="btn primary" disabled={busyAny || (!unmatched.length && !completedMatches)}
          onClick={() => { setIntakeTab('match'); if (unmatched.length) setMatchRequested(true); }}>매핑 진행하기</button>
      </div></header>
      <div className="body">
        {sorting ? <St tone="info">{classifiedCount} / {documents.length}개 분류</St>
          : <St tone={failedCount ? 'warn' : 'ok'}>{classifiedCount}개 분류 완료{failedCount ? ` · 실패 ${failedCount}개` : ''}</St>}
        <div className="distbar" role="img" aria-label={docCounts.map(([category, count]) => `${category} ${count}개`).join(', ')}>
          {docCounts.map(([category, count]) => <i key={category} style={{ width: `${count / classifiedCount * 100}%`, background: DOC_COLOR[category] }} title={`${category} ${count}개`} />)}
        </div>
        <div className="tally">{docCounts.map(([category, count]) => <button key={category} type="button"
          className={`count${category === '미분류' || category === '확인 필요' ? ' warn' : ''}`}
          aria-pressed={documentFilter === category} title="누르면 이 종류만 봅니다"
          onClick={() => setDocumentFilter(current => current === category ? null : category)}>
          <strong className="num">{count}<small>개</small></strong><span><i style={{ background: DOC_COLOR[category] }} />{category}</span>
        </button>)}</div>
        <div className="tablewrap scrollbox" style={{ maxHeight: 360 }}><table className="tbl">
          <thead><tr><th>원본 파일</th><th>문서 유형</th><th>분류 근거</th></tr></thead>
          <tbody>{documents.filter(({ verdict }) => !documentFilter || verdict?.category === documentFilter)
            .map(({ id, file, verdict, error }) => <tr key={id}><td>{file.name}</td>
              <td><b>{verdict?.category ?? (error ? '분류 실패' : '분류 중')}</b></td><td>{verdict?.reason || error || '—'}</td></tr>)}</tbody>
        </table></div>
        <p className="small muted">허용된 합성 원본은 필요한 경우에만 외부 보조 검토를 사용합니다.</p>
      </div></section>}
    </div>

    <div className="stack intake-pane" id="match-panel" role="tabpanel" aria-labelledby="match-tab" hidden={intakeTab !== 'match'}>
    {message && <Notice tone={message.tone}>{message.text}</Notice>}
    {(processing || matchRequested) && <section className="panel" aria-label="DB 매칭 진행 상황"><header>
      <div><h2>DB 매칭 중</h2><p>{completedMatches} / {completedMatches + unmatched.length}개 파일 처리</p></div>
    </header><div className="body"><progress aria-label="DB 매칭 진행률" value={completedMatches}
      max={Math.max(1, completedMatches + unmatched.length)} /></div></section>}
    {!processing && !reviewEntries.length && <Empty>문서 분류 탭에서 파일을 분류한 뒤 매핑을 진행하세요.</Empty>}

    {done === REQUIRED.length && <Notice tone="ok"><Icon name="check" /><span><b>자료가 모두 준비됐습니다.</b> 이제 수요를 예측할 수 있습니다. <button type="button" className="btn sm" onClick={() => go('forecast')}>수요 예측으로<Icon name="arrow" /></button></span></Notice>}

    {!processing && reviewEntries.length > 0 && <section className="panel mapping-workspace" ref={mappingPanel} aria-label="DB 매칭 결과">
      <header>
        <div><h2>DB 매칭 결과</h2><p>{completedMatches}개 파일 · 탐지 {documents.reduce((n, doc) => n + (doc.tablesDetected ?? 0), 0)}표</p></div>
        <button type="button" className="btn primary" disabled={busyAny || !registerable}
          onClick={() => {
            if (window.confirm('매칭 완료 자료를 등록·승인할까요? 승인 전 원본과 최신 기준정보를 다시 검증합니다.')) void runAll();
          }}>{running ? '등록·승인 중…' : `매칭 완료 자료 등록·승인${registerable ? ` · ${registerable}건` : ''}`}</button>
      </header>
      <div className="body mapping-body">
        <MappingReviewCounts entries={reviewEntries} />
        {groups.size > 0 && <details>
          <summary>남은 업무 확인 유형</summary>
          <ul>{[...groups].map(([group, count]) => <li key={group}>{group} · {count}건</li>)}</ul>
        </details>}
        {(businessOptions.length > 0 || pendingMasters.length > 0) && <BusinessResolutionPanel key={datasetId}
          options={businessOptions} masters={pendingMasters} actor={actor.trim()} disabled={busyAny}
          onChanged={changed => {
            setItems(list => list.map(item => {
              const updated = changed.find(batch => item.slot === batch.entity && item.sha === batch.file.sha256 &&
                sameRange(item.range, batch.validation?.table_selection) &&
                (!item.batch || item.batch.batch_id === batch.batch_id || item.batch.status === 'REJECTED'));
              return updated ? { ...item, batch: updated, preview: updated.validation ?? item.preview, error: '' } : item;
            }));
            void finish();
          }} />}
        <div className="mapping-layout">
          <div className="mapping-list">
            <MappingReviewList entries={reviewEntries} selected={selected} category={mappingCategory} onlyIssues={mappingIssuesOnly}
              onCategory={setMappingCategory} onOnlyIssues={setMappingIssuesOnly} onSelect={id => void open(id)} />
          </div>
          <div className="mapping-editor legacy">
            {reviewItem && selectedEntry ? <>
              <div className="mapping-editor-title"><div><h3>{reviewItem.file.name}</h3><p className="muted">{selectedEntry.category} · {selectedEntry.label} · {selectedEntry.span}</p></div>
                <St tone={MAPPING_STATUS[selectedEntry.status].tone}>{MAPPING_STATUS[selectedEntry.status].label}</St></div>
              {reviewItem.error && <Notice tone="bad">{reviewItem.error}</Notice>}
              {reviewItem.slot === 'workbook_reference' && reviewItem.batch?.status === 'APPROVED' &&
                <Notice tone="ok">원천 데이터 저장 완료 · 생산계획 활용에는 정식 업무 배치 승인이 필요합니다.</Notice>}
              {storedTarget(reviewItem) && selectedEntry.status === 'review' && reviewItem.slot !== 'workbook_reference' &&
                <Notice tone="warn">원천 데이터 저장 완료 · 추가 업무 정보 확인 필요</Notice>}
              {reviewItem.slot === 'monthly_demand' && storedTarget(reviewItem) &&
                <button className="btn" type="button" disabled={busyAny}
                  onClick={() => openSales(reviewItem.file, reviewItem.range, storedTarget(reviewItem))}>저장된 수주로 판매 검증 열기</button>}
              {selectedEntry.status === 'review' && draftItem?.id === reviewItem.id && selectedEntry.editable ? <>
                {reviewItem.refreshing && <p role="status">변경한 내용을 확인하고 있습니다.</p>}
                {isXlsx(draftItem.file) && <XlsxRangePicker key={draftItem.id} file={draftItem.file} value={draftItem.range}
                  onChange={range => recheckMatch(draftItem, { range, mapping: undefined, profile: undefined, picks: {} }, true)}
                  disabled={processing || running} />}
                {current.slot.entity === 'workbook_reference' && reviewItem.note && <Notice tone="warn">{reviewItem.note}</Notice>}
                {current.slot.entity === 'workbook_reference' && draftItem.preview?.sheets.flatMap(sheet =>
                  (sheet.mapping ?? []).map(field => <label key={field.field} className="field">{field.header}
                    <select aria-label={field.header + '의 원본 열'} disabled={draftItem.refreshing}
                      value={draftItem.picks[field.field] ?? field.header}
                      onChange={event => recheckMatch(draftItem, { picks: { ...draftItem.picks, [field.field]: event.target.value } })}>
                      {draftItem.preview?.file?.meta?.reference_columns?.map(column =>
                        <option key={column.col} value={column.label}>{column.label}</option>)}
                      <option value="@exclude">제외</option>
                    </select></label>))}
                {current.slot.entity === 'workbook_reference' && draftItem.preview && <NormalizedRows validation={draftItem.preview} />}
                {draftItem.rangeRequired && !draftItem.range ? <Notice tone="warn">원본 표 범위를 지정하세요.</Notice> :
                  ASSISTED.includes(current.slot.entity) && <IngestAssistPanel key={`${datasetId}-${current.slot.key}-${draftItem.id}-${JSON.stringify(draftItem.range)}`} file={draftItem.file} entity={current.slot.entity} selection={draftItem.range}
                    automatic reviewWorkspace initialProfile={draftItem.profile} onProfile={profile => setItems(list => list.map(item =>
                      item.id === draftItem.id && item.range === draftItem.range ? { ...item, profile } : item))}
                    onSalesTransform={() => openSales(draftItem.file, draftItem.range)}
                    initialMapping={draftItem.mapping} initialMappingOverrideKey={draftItem.mappingOverrideKey} overrides={draftItem.picks}
                    onOverrides={picks => recheckMatch(draftItem, { picks })}
                    initialPreview={draftItem.preview} useApprovedMaster={masterReady} disabled={processing || running} />}
                {([
                  ['inventory', 'as_of_date', '재고 기준일', 'date'],
                  ['bom', 'valid_from', 'BOM 적용 시작일', 'date'],
                  ['bom', 'valid_to', 'BOM 적용 종료일', 'date'],
                  ['bom', 'bom_id', 'BOM 식별자', 'text'],
                  ['bom', 'bom_version', 'BOM 버전', 'text'],
                ] as const).filter(([entity, field]) => entity === current.slot.entity &&
                  (('@value:' + field in reviewItem.picks) || reviewItem.preview?.sheets.some(sheet =>
                    sheet.holds.some(hold => hold.field === field && hold.code === 'REQUIRED_FIELD_MISSING'))))
                  .map(([, field, label, type]) => <label className="field" key={field}>{label}
                    <input aria-label={label} type={type} maxLength={40} defaultValue={reviewItem.picks['@value:' + field] ?? ''}
                      onBlur={event => {
                        const value = event.target.value.trim();
                        const key = '@value:' + field;
                        if (value === (reviewItem.picks[key] ?? '')) return;
                        const picks = { ...reviewItem.picks };
                        picks[key] = value;
                        recheckMatch(reviewItem, { picks });
                      }} />
                  </label>)}
                {current.slot.entity === 'monthly_demand' && <label className="field">원본 전체에 적용할 단위
                  <select aria-label="원본 전체에 적용할 단위" value={reviewItem.defaultUnit ?? ''} disabled={processing || running}
                    onChange={event => recheckMatch(reviewItem, { defaultUnit: event.target.value })}>
                    <option value="">원본 단위 사용</option>{['EA','kg','g','t','h','min'].map(unit => <option key={unit}>{unit}</option>)}
                  </select></label>}
              </> : <>
                {selectedEntry.status === 'matched' && <details><summary>매칭 결과 상세</summary>
                  {reviewItem.note && <p>{reviewItem.note}</p>}
                  {reviewItem.preview && <NormalizedRows validation={reviewItem.preview} />}
                  <p className="small muted">등록·승인 전에 원본과 적용할 기준정보를 다시 확인합니다.</p>
                </details>}
                {selectedEntry.status !== 'matched' && <p>{selectedEntry.reason || reviewItem.note}</p>}
              </>}
              {selectedEntry.status === 'review' && !reviewItem.slot && <label className="field">등록 유형
                <select aria-label="등록 유형" value="" disabled={busyAny} onChange={event => recheckMatch(reviewItem, { slot: event.target.value }, true)}>
                  <option value="">등록할 유형 선택</option>
                  {SLOTS.map(slot => <option key={slot.key} value={slot.key}>{slot.label}</option>)}
                </select></label>}
            </> : <Empty>왼쪽에서 파일과 표를 선택하면 원본 값과 매핑을 함께 확인할 수 있습니다.</Empty>}
          </div>
        </div>
      </div>
    </section>}
    {!processing && !reviewEntries.length && (businessOptions.length > 0 || pendingMasters.length > 0) &&
      <BusinessResolutionPanel key={datasetId} options={businessOptions} masters={pendingMasters} actor={actor.trim()} disabled={busyAny}
        onChanged={() => { void finish(); }} />}

    <details className="panel intake-details" open={showRegistration} onToggle={event => setShowRegistration(event.currentTarget.open)}>
      <summary>등록·승인 내역과 추가 자료</summary>
    {done < REQUIRED.length && <section className="kpis" aria-label="자료 현황">
      <Kpi label="승인된 자료 유형" value={`${done} / ${REQUIRED.length}`} unit="종" note={`${REQUIRED.length - done}종 남음`} tone="warn" />
      <Kpi label="다음에 넣을 자료" value={nextRow ? nextRow.slot.label : '없음'} note={nextRow ? (nextRow.item ? `${nextRow.item.file.name} 대기 중` : '파일을 놓으세요') : '모두 승인됨'} />
      <Kpi label="지금 올린 파일" value={`${new Set([...documents.map(document => document.file), ...staged]).size}`} unit="개"
        note={sorting ? '문서 분류 중' : staged.length ? `${staged.length}개 분류 전` : undefined} />
      <Kpi label="손봐야 하는 것" value={`${stuck.length + needsReview.length + orphans.length}`} unit="건"
        note={stuck[0] ? stuck[0].slot.label : needsReview[0] ? `${needsReview[0].file.name} 등록 유형 확인` : orphans[0] ? `${orphans[0].file.name} 정리 필요` : '없음'}
        tone={stuck.length + needsReview.length + orphans.length ? 'warn' : 'ok'} />
    </section>}

    <div className="cols c21">
      <section className="panel"><header><div><h2>등록 순서</h2><p>위에서부터 차례로 승인합니다. 제품과 자재가 먼저입니다.</p></div>
      </header>
        <div className="body bare" style={{ paddingBottom: 12 }}><div className="steps" role="group" aria-label="등록 진행">{rows.filter((row, i) => rows.findIndex(r => r.slot.key === row.slot.key) === i).map(({ key, slot, item, batch: b }) => <button type="button" key={slot.key} title={slot.label} className={`${b?.status === 'APPROVED' ? 'done' : item?.error || b?.status === 'MAPPING_HOLD' || b?.status === 'HAS_ERRORS' ? 'stuck' : item || b ? 'wait' : ''}${slot.key === current?.slot.key ? ' on' : ''}`} onClick={() => void open(key)}><i /><span>{slot.label}</span></button>)}</div></div>
        <div className="body flush"><div className="tablewrap"><table className="tbl"><thead><tr><th className="c">순서</th><th>자료</th><th>파일</th><th>상태</th>{anyAction && <th>할 수 있는 일</th>}</tr></thead>
          <tbody>{rows.map(({ key, slot, item, batch: b }, i) => <tr key={key} className={`clickable${key === selectedRow.key ? ' selected' : ''}`} onClick={() => void open(key)}>
            <td className="c num muted">{i + 1}</td>
            <td><span className="name"><b>{slot.label}</b><span className="code">{slot.tech}</span></span></td>
            <td>{item ? <span className="name"><b>{item.file.name}</b><span className="code">{num(item.file.size / 1024, 0)} KB · {item.manual ? '직접 고름' : '자동 인식'}</span></span> : b ? <span className="name"><b>{b.file.name}</b><span className="code">{b.status === 'APPROVED' ? `${when(b.approved_at)} 승인` : '이전에 등록함'}</span></span> : <span className="faint">파일을 놓으세요</span>}</td>
            <td className="nw">{item ? processingStatus(item) : b ? <BatchSt status={b.status} /> : <St>없음</St>}</td>
            {anyAction && <td onClick={(e) => e.stopPropagation()}><div className="actions">
              {item && (!b || b.status === 'REJECTED') && <button type="button" className="btn sm" disabled={item.busy || running || needsConfirmation(item) || !noteOk || (item.rangeRequired && !item.range) || (!!item.range && !acceptsRange(slot.entity))} onClick={() => void register(item).then(finish)}>{item.range ? '선택 범위 등록' : '등록'}</button>}
              {b?.status === 'READY_FOR_APPROVAL' && <button type="button" className="btn primary sm" disabled={busyAny || !actorOk} onClick={() => void approve(item, b).then(finish)}>승인</button>}
              {(b?.status === 'MAPPING_HOLD' || b?.status === 'HAS_ERRORS') && <button type="button" className="btn sm" onClick={() => void open(key)}>확인하기</button>}
            </div></td>}</tr>)}</tbody></table></div>
          {orphans.length > 0 && <div className="alerts">{orphans.map((b) => <div className="alert warn" key={b.batch_id}><i /><div><b>{b.file.name}</b> <span>· {ENTITY_NAME[b.entity]}로 올라가 있지만 양식이 맞지 않습니다</span></div>
            <button type="button" className="btn danger sm" disabled={!actorOk} onClick={() => { if (!reason.trim()) setReason('잘못 올린 파일'); void apiClient.rejectBatch(b.batch_id, actor, reason.trim() || '잘못 올린 파일').then(() => { setMessage({ tone: 'ok', text: `${b.file.name}을 반려했습니다.` }); return finish(); }).catch((e) => setMessage({ tone: 'bad', text: failure(e) })); }}>반려</button></div>)}</div>}
        </div>
      </section>

      <div className="stack">
        <section className="panel" ref={reviewPanel}><header><div><h2>{current.slot.label}</h2><p>{current.item?.file.name ?? batch?.file.name ?? '아직 파일이 없습니다'}</p></div>{batch && <BatchSt status={batch.status} />}</header>
          <div className="body">
            {!current.item && !batch && <Empty>{current.slot.label} 파일을 위 영역에 놓으세요. 다른 파일과 함께 넣어도 알아서 이 줄에 넣습니다.</Empty>}
            {current.item?.note && <p className="small"><b style={{ color: 'var(--ink-2)' }}>{current.item.manual ? '직접 고른 등록 유형. ' : '등록 경로 근거. '}</b>{current.item.note}</p>}
            {current.item?.error && <Notice tone="bad">{current.item.error}</Notice>}
            {detail?.validation && <dl className="kv">
              <dt>읽은 행</dt><dd className="num">{num(detail.validation.sheets.reduce((a, s) => a + s.records_total, 0))}</dd>
              <dt>문제없는 행</dt><dd className="num">{num(detail.validation.sheets.reduce((a, s) => a + s.valid_records, 0))}</dd>
              <dt>오류 · 경고</dt><dd className="num" style={detail.validation.blocking_error_count ? { color: 'var(--bad)' } : undefined}>{detail.validation.blocking_error_count} · {detail.validation.warning_count}</dd>
              {detail.approved_at && <><dt>승인</dt><dd>{when(detail.approved_at)} · {detail.approved_by}</dd></>}</dl>}
            {reviewedRange && <p className="small muted">등록 범위 {reviewedRange.sheet} · 헤더 {reviewedRange.header_row}행 · 데이터 {reviewedRange.data_start_row}~{reviewedRange.data_end_row}행</p>}
            {reviewedRange && detail?.validation && <NormalizedRows validation={detail.validation} />}
            {holds.length > 0 && <><h3>열을 지정해야 합니다</h3>
              {holds.slice(0, 8).map((hold, i) => <label className="field" key={`${hold.field}-${i}`}>{hold.message}
                {hold.field ? <input list={`cand-${i}`} value={overrides[hold.field] ?? ''} onChange={(e) => setOverrides({ ...overrides, [hold.field]: e.target.value })} placeholder="원본의 열 이름 또는 열 문자 (예: B)" /> : null}
                <datalist id={`cand-${i}`}>{hold.candidates.map((c) => <option key={c} value={c} />)}</datalist></label>)}
              {formalResolution ? <Notice tone="warn">저장된 원천의 업무 정보 확인에서 근거를 편집하고 재검증하세요.</Notice>
                : holds.some((h) => h.field) ? <div className="actions"><button type="button" className="btn sm" onClick={() => void revalidate(current.item, batch!)}>다시 검증</button></div>
                : <Notice tone="warn">이 자료의 양식과 열 이름이 맞지 않습니다. 다른 종류의 파일을 올렸다면 반려하고 맞는 줄에 다시 넣으세요.</Notice>}</>}
            {issues.length > 0 && <div className="tablewrap scrollbox" style={{ maxHeight: 200 }}><table className="tbl"><thead><tr><th>위치</th><th>문제</th></tr></thead>
              <tbody>{issues.slice(0, 30).map((issue, i) => <tr key={i}><td className="small num nw">{issue.location?.cell_ref ?? (issue.location?.row ? `${issue.location.row}행` : '-')}</td><td className="small"><Tag tone={issue.severity === 'ERROR' ? 'bad' : 'warn'}>{issue.severity === 'ERROR' ? '오류' : '경고'}</Tag> {issue.message}</td></tr>)}</tbody></table></div>}
            {draftItem && !ASSISTED.includes(current.slot.entity) && <div className="legacy">
              {isXlsx(draftItem.file) && <div className="range-slot"><XlsxRangePicker key={draftItem.id} file={draftItem.file} value={draftItem.range} onChange={(range) => patch(draftItem.id, { range, mapping: undefined, mappingOverrideKey: undefined, preview: undefined, previewStatus: undefined, confirmed: false, picks: {}, error: '' })} disabled={draftItem.busy || running} /></div>}
              <p className="small muted">{current.slot.label}은 열 추천을 지원하지 않습니다. 표준 열 이름으로 등록할 수 있습니다.</p>
            </div>}
            {draftItem?.range && (ASSISTED.includes(current.slot.entity)
              ? <Notice tone="info">선택한 범위만 등록하고 검증합니다. 승인 전에 확인할 수 있습니다.</Notice>
              : <Notice tone="warn">이 자료 유형은 선택 범위 등록을 지원하지 않습니다.</Notice>)}
            {current.slot.key === 'scheduled_receipt' && <>
              <h3>승인된 예정 입고</h3>
              <label className="field">언제 기준으로 볼까요<input type="date" value={asOf} onChange={(e) => setAsOf(e.target.value)} /></label>
              {ledgerError ? <Notice tone="bad">{ledgerError}</Notice> : !ledger ? <p className="small muted">읽는 중…</p>
                : ledger.source_state === 'UNAVAILABLE' ? <Notice tone="warn">예정 입고 원장이 아직 연결되지 않았습니다 ({ledger.reason_code}). 서버 DB 버전을 확인해야 합니다.</Notice>
                : ledger.total === 0 ? <p className="small muted">이 날짜까지 효력이 있는 승인된 예정 입고가 없습니다.</p>
                : <><div className="tablewrap scrollbox" style={{ maxHeight: 260 }}><table className="tbl tight"><thead><tr><th>발주</th><th>자재</th><th>입고 예정</th><th className="r">주문</th><th className="r">입고됨</th><th className="r">남음</th><th>상태</th></tr></thead>
                    <tbody>{ledger.items.map((r) => <tr key={r.receipt_key}><td className="small nw">{r.receipt_key}<span className="code"> v{r.revision}</span></td><td className="small">{r.material_id}</td><td className="small nw">{r.expected_date}</td><td className="r num small">{num(r.ordered_qty, 3)}</td><td className="r num small">{num(r.received_qty, 3)}</td><td className="r num small">{num(r.open_qty, 3)} {r.unit}</td>
                      <td className="small nw">{{ OPEN: '입고 전', PARTIALLY_RECEIVED: '일부 입고', COMPLETED: '입고 완료', CANCELLED: '취소' }[r.state]}</td></tr>)}</tbody></table></div>
                  <p className="small muted">전체 {ledger.total}건 중 {ledger.items.length}건. 발주별로 가장 최근 개정만 보여 줍니다.</p></>}
            </>}
            <div className="actions">
              {formalResolution && batch?.status === 'APPROVED' && <St tone="ok">{current.slot.entity === 'bom' &&
                !(detail?.validation?.sheets.some(sheet => sheet.records.some(row => row.is_active)))
                ? '정식 승인 완료 · 비활성 BOM' : '생산계획 활용 가능'}</St>}
              {current.item && (!batch || batch.status === 'REJECTED') && <button type="button" className="btn" disabled={current.item.busy || running || needsConfirmation(current.item) || (current.item.rangeRequired && !current.item.range) || !noteOk || (!!current.item.range && !acceptsRange(current.slot.entity))} onClick={() => void register(current.item!).then(finish)}>{current.item.range ? '선택 범위 등록' : Object.keys(current.item.picks).length ? '고른 열로 등록' : '등록'}</button>}
              {batch?.status === 'READY_FOR_APPROVAL' && <button type="button" className="btn primary" disabled={busyAny || !actorOk} onClick={() => void approve(current.item, batch).then(finish)}><Icon name="check" />승인</button>}
              {current.item && batch?.status !== 'APPROVED' && <button type="button" className="btn" onClick={() => patch(current.item!.id, { slot: null, mapping: undefined, mappingOverrideKey: undefined, preview: undefined, previewStatus: undefined, confirmed: false, picks: {}, manual: true, batch: null })}>다른 종류로 옮기기</button>}
            </div>
            {batch && batch.status !== 'APPROVED' && batch.status !== 'REJECTED' && <div className="formrow">
              <label className="field">반려 사유<input value={reason} onChange={(e) => setReason(e.target.value)} placeholder="예: 잘못된 파일" /></label>
              <button type="button" className="btn danger" disabled={!actorOk} onClick={() => void reject(current.item, batch)}>반려</button></div>}
          </div>
        </section>
        <section className="panel"><header><div><h2>등록할 때 남기는 정보</h2><p>승인 기록에 함께 저장됩니다</p></div></header>
          <div className="body"><div className="formrow">
            <label className="field">자료 출처<select value={source} onChange={(e) => setSource(e.target.value)}><option value="SYNTHETIC">합성 데이터</option><option value="CLIENT_UPLOAD">기업 업로드</option><option value="PUBLIC_DEMAND">공개 수요 데이터</option></select></label>
            <label className="field">담당자 코드<input value={actor} onChange={(e) => setActor(e.target.value)} aria-invalid={!actorOk} placeholder="planner01" /></label></div>
            <label className="field">출처 설명<input value={note} onChange={(e) => setNote(e.target.value)} aria-invalid={!noteOk} placeholder="예: 2026년 12월 말 ERP 내려받기" /></label>
            {!actorOk && <p className="small" style={{ color: 'var(--bad)' }}>담당자 코드는 영문·숫자로 2자 이상이어야 승인할 수 있습니다.</p>}</div>
        </section>
      </div>
    </div>

    <section className="panel" ref={salesPanel}><header><div><h2>판매 원장으로 월별 수요 만들기</h2><p>월별 수요 파일이 없고 주문 단위 판매 원장만 있을 때 씁니다. 변환 결과를 저장하면 승인 전 월별 수요 자료가 만들어집니다.</p></div>
      <button type="button" className="btn" aria-expanded={salesOpen} onClick={() => { setSalesMounted(true); setSalesOpen(!salesOpen); }}>{salesOpen ? '접기' : '열기'}</button></header>
      {salesMounted && <div className="body legacy" hidden={!salesOpen}><SalesTransformPanel
        key={`${datasetId}-${salesDraftId}-${preset?.key ?? 0}`}
        draftKey={`${datasetId}:sales:${salesDraftId}:${preset?.key ?? 0}`} preset={preset?.files} initialRange={preset?.range} storedTarget={preset?.storedTarget} canUseMaster={masterReady} disabled={busyAny}
        onBatch={(batchId) => { setShowRegistration(true); setSelected('monthly_demand'); setReviewBatchId(batchId); setOverrides({}); void finish(); }} /></div>}
    </section>
    </details>
    </div>
  </>;
}
