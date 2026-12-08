import { useContext, useState } from 'react';
import { go, PageId, PAGES } from '../app/core';
import { HelpContext, manual, searchManual, section, Section } from '../app/helpContext';

export function Article({ entry }: { entry: Section }) {
  return (
    <article className="helpArticle">
      <h2>{entry.title}</h2>
      <p>{entry.summary}</p>
      <ol>
        {entry.steps.map((s) => (
          <li key={s}>{s}</li>
        ))}
      </ol>
      <small>
        매뉴얼 {manual.version} · 확인일 {manual.verified}
      </small>
    </article>
  );
}
export default function HelpPage({ id }: { id?: string }) {
  const [query, setQuery] = useState('');
  const { open } = useContext(HelpContext);
  const entry = section(id);
  return (
    <section className="panel helpLibrary">
      <label>
        도움말 검색
        <input
          type="search"
          placeholder="예: 월수요, 자재 부족"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
      </label>
      <div className="helpColumns">
        <nav aria-label="도움말 목차">
          {searchManual(query).map((s) => (
            <button
              key={s.sectionId}
              aria-current={entry === s ? 'page' : undefined}
              onClick={() => go('help', { s: s.sectionId })}
            >
              <small>{PAGES.find((p) => p.id === s.pageId)?.label}</small>
              <strong>{s.title}</strong>
              <span>{s.summary}</span>
            </button>
          ))}
          {!searchManual(query).length && <p>검색 결과가 없습니다.</p>}
        </nav>
        <div>
          <Article entry={entry} />
          <div className="actions">
            {entry.pageId !== 'help' && (
              <button className="btn" onClick={() => go(entry.pageId as PageId, { guide: entry.sectionId })}>
                관련 화면으로
              </button>
            )}
            <button className="btn primary" onClick={() => open('chat', entry.sectionId)}>
              AI 도우미에게 질문하기
            </button>
          </div>
        </div>
      </div>
    </section>
  );
}
