import { useMemo } from 'react';
import { Empty, Kpi, St } from '../app/core';

export type MappingReviewStatus = 'matched' | 'review' | 'unsupported';
export const MAPPING_STATUS = {
  matched: { label: '매칭 완료', tone: 'ok' },
  review: { label: '사용자 확인 필요', tone: 'warn' },
  unsupported: { label: '등록 미지원', tone: 'muted' },
} as const;

export interface MappingReviewEntry {
  id: string;
  file: File;
  category: string;
  label: string;
  span: string;
  status: MappingReviewStatus;
  editable: boolean;
  reason?: string;
}

const countStatus = (entries: MappingReviewEntry[], status: MappingReviewStatus) =>
  entries.filter(entry => entry.status === status).length;

export function MappingReviewCounts({ entries }: { entries: MappingReviewEntry[] }) {
  const count = (status: MappingReviewStatus) => countStatus(entries, status);
  return <div className="kpis mapping-counts" aria-label="DB 매칭 집계">
    {(Object.keys(MAPPING_STATUS) as MappingReviewStatus[]).map(status =>
      <Kpi key={status} label={MAPPING_STATUS[status].label} value={count(status)} unit="건" />)}
  </div>;
}

export default function MappingReviewList({ entries, selected, onlyIssues, category, onCategory, onOnlyIssues, onSelect }: {
  entries: MappingReviewEntry[];
  selected: string;
  onlyIssues: boolean;
  category: string;
  onCategory: (value: string) => void;
  onOnlyIssues: (value: boolean) => void;
  onSelect: (id: string) => void;
}) {
  const groups = useMemo(() => {
    const types = new Map<string, Map<File, MappingReviewEntry[]>>();
    for (const entry of entries) {
      if ((category && entry.category !== category) ||
          (onlyIssues && entry.status !== 'review')) continue;
      if (!types.has(entry.category)) types.set(entry.category, new Map());
      const files = types.get(entry.category)!;
      if (!files.has(entry.file)) files.set(entry.file, []);
      files.get(entry.file)!.push(entry);
    }
    return types;
  }, [entries, category, onlyIssues]);
  const categories = [...new Set(entries.map(entry => entry.category))];

  return <>
    <div className="mapping-list-tools">
      <label className="field">문서 유형<select aria-label="문서 유형" value={category} onChange={event => onCategory(event.target.value)}>
        <option value="">전체 유형</option>
        {categories.map(type => <option key={type}>{type}</option>)}
      </select></label>
      <label className="mapping-check"><input type="checkbox" checked={onlyIssues} onChange={event => onOnlyIssues(event.target.checked)} /> 사용자 확인 필요만</label>
    </div>
    <div className="mapping-files" role="region" aria-label="문서 유형별 매핑 파일">
      {!groups.size && <Empty>선택한 조건에 해당하는 파일이 없습니다.</Empty>}
      {[...groups].map(([type, files]) => <div className="mapping-type" key={type}>
        <h3>{type} <span className="muted">{files.size}개 파일</span></h3>
        {[...files].map(([file, values]) => <details className="mapping-file" key={values[0].id} open={values.some(entry => entry.id === selected) || undefined}>
          <summary>
            <strong>{file.name}</strong><span className="small muted">{values.length}건</span>
            <small className="mapping-file-flags">{[...new Set(values.map(entry => entry.status))].map(status =>
              `${MAPPING_STATUS[status].label} ${countStatus(values, status)}`).join(' · ')}</small>
          </summary>
          <ul>{values.map(entry => <li key={entry.id}>
            <button type="button" className="mapping-file-entry" aria-current={selected === entry.id ? 'true' : undefined}
              onClick={() => onSelect(entry.id)}>
              <span><b>{entry.label}</b><small>{entry.span}</small></span>
              <St tone={MAPPING_STATUS[entry.status].tone}>{MAPPING_STATUS[entry.status].label}</St>
            </button>
            {!entry.editable && entry.reason && <p className="small muted">{entry.reason}</p>}
          </li>)}</ul>
        </details>)}
      </div>)}
    </div>
  </>;
}
