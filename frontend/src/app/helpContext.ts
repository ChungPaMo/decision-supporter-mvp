import { createContext, useContext, useLayoutEffect } from 'react';
import manual from '../../../contracts/help_manual.json';
import type { PageId } from './core';

export { manual };
export const sections = manual.sections;
export type Section = (typeof sections)[number];
export function section(id?: string) {
  return sections.find((s) => s.sectionId === id) ?? sections[0];
}
export interface ViewInfo {
  section: string;
  summary: string;
  refresh?: (question?: string) => Promise<string>;
}
export const HelpContext = createContext<{
  register(page: PageId, read: () => ViewInfo): () => void;
  open(mode: 'guide' | 'chat', section?: string): void;
}>({ register: () => () => {}, open: () => {} });
export function useHelpView(page: PageId, read: () => ViewInfo) {
  const { register } = useContext(HelpContext);
  useLayoutEffect(() => register(page, read), [page, read, register]);
}
function searchWords(query: string) {
  return (query.toLowerCase().replace(/what[- ]?if/g,'조건 변경').replace(/hold/g,'보류').match(/[가-힣a-z0-9]+/g) ?? [])
    .map(w=>w.length>2 ? w.replace(/(?:에서|으로|이에요|인가요|은|는|을|를|이|가)$/,'') : w)
    .filter(w=>w.length>1 && !['왜','어떻게','되나요','하나요','해결해','그럼'].includes(w));
}
export function evidenceFor(entry: Section, query: string) {
  const words=searchWords(query);
  return entry.steps.map((line,id)=>({id,score:words.filter(w=>line.toLowerCase().includes(w)).length}))
    .filter(r=>r.score>0).sort((a,b)=>b.score-a.score).map(r=>r.id);
}
export function searchManual(query: string, context?: string) {
  const words = searchWords(query);
  return sections
    .map((s) => {
      const title = s.title.toLowerCase();
      const body = [s.summary, ...s.steps].join(' ').toLowerCase();
      const score = words.reduce((n, w) => n + (title.includes(w) ? 4 : body.includes(w) ? 1 : 0), 0);
      return { s, score: score && s.sectionId === context ? score + 3 : score };
    })
    .filter((r) => !words.length || r.score > 0)
    .sort((a, b) => b.score - a.score)
    .map((r) => r.s);
}
