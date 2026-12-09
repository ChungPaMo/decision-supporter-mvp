import { ReactNode, useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { go, PageId, useRoute } from './core';
import { HelpContext, evidenceFor, manual, searchManual, section, sections, ViewInfo } from './helpContext';
import { Article } from '../pages/HelpPage';
import { apiClient } from '../services/api';
import { useProductionStore } from '../store/productionStore';
import { readWorkspaceSession, writeWorkspaceSession } from './workspaceDrafts';
import '../styles/help.css';

type Message = {
  id: string;
  question: string;
  text: string;
  source: string;
  stamp: string;
  label: string;
  retry?: boolean;
  publicOnly: boolean;
  contextSection?: string;
};
function Bubble() {
  return manual.assistant.image ? (
    <img alt="" width="24" src={manual.assistant.image} />
  ) : (
    <svg
      width="22"
      height="22"
      viewBox="0 0 24 24"
      aria-hidden="true"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.7"
    >
      <path d="M20 11a8 8 0 0 1-8 8H8l-5 3 1-6a8 8 0 1 1 16-5Z" />
      <path d="M8 10h8m-8 4h5" />
    </svg>
  );
}
export default function HelpAssistant({ children }: { children: ReactNode }) {
  const route = useRoute();
  const workspace = useProductionStore((s) => s.datasetId);
  const readers = useRef(new Map<PageId, () => ViewInfo>());
  const activeSections = useRef(new Map<PageId,string>());
  const [,updateSection] = useState(0);
  const register = useCallback((page: PageId, read: () => ViewInfo) => {
    readers.current.set(page, read);
    const next=read().section;
    if (activeSections.current.get(page)!==next) { activeSections.current.set(page,next); updateSection(n=>n+1); }
    return () => {
      if (readers.current.get(page) === read) readers.current.delete(page);
    };
  }, []);
  const read = (): ViewInfo =>
    readers.current.get(route.page)?.() ?? {
      section:
        route.page === 'help'
          ? section(route.params.s).sectionId
          : sections.find((s) => s.pageId === route.page)!.sectionId,
      summary: '이 화면에서는 실행을 특정할 수 없습니다. 조회할 예측이나 계획을 먼저 선택하세요.',
    };
  const [mode, setMode] = useState<'guide' | 'chat' | null>(null);
  const [pinned, setPinned] = useState('');
  const [draft, setDraft] = useState('');
  const historyKey = 'help-public-' + manual.version;
  const [messages, setMessages] = useState<Message[]>(() => {
    const stored = readWorkspaceSession<{ until: number; messages: Message[] }>(workspace, historyKey);
    return stored && stored.until > Date.now() && Array.isArray(stored.messages)
      ? stored.messages
          .filter(
            (m) =>
              m?.publicOnly &&
              typeof m.text === 'string' &&
              m.text &&
              sections.some((s) => s.sectionId === m.source),
          )
          .slice(-12)
      : [];
  });
  const [busy, setBusy] = useState(false);
  const turn = useRef(0);
  const origin = useRef<HTMLElement | null>(null);
  const dialog = useRef<HTMLDialogElement>(null);
  const bottom = useRef<HTMLDivElement>(null);
  const current = section(pinned || read().section);
  const open = (next: 'guide' | 'chat', id?: string) => {
    if (!mode) origin.current = document.activeElement as HTMLElement;
    setPinned(id ?? '');
    setMode(next);
  };
  const close = () => {
    dialog.current?.close();
    setMode(null);
    origin.current?.focus();
  };
  useEffect(() => {
    if (mode !== 'chat') return;
    const onEscape = (event: KeyboardEvent) => {
      if (event.key !== 'Escape' || event.defaultPrevented || event.isComposing) return;
      event.preventDefault();
      dialog.current?.close();
      setMode(null);
      if (dialog.current?.contains(event.target as Node)) origin.current?.focus();
    };
    window.addEventListener('keydown', onEscape);
    return () => window.removeEventListener('keydown', onEscape);
  }, [mode]);
  useLayoutEffect(() => {
    const el = dialog.current;
    if (!mode || !el) return;
    if (el.open) el.close();
    if (mode === 'guide') el.showModal(); else el.show();
  }, [mode]);
  useEffect(() => {
    setPinned('');
  }, [route.page, route.params.s, activeSections.current.get(route.page)]);
  useEffect(() => {
    bottom.current?.scrollIntoView({ block: 'nearest' });
  }, [messages, busy, mode]);
  useEffect(() => {
    writeWorkspaceSession(workspace, historyKey, {
      until: Date.now() + 86400000,
      messages: messages.filter((m) => m.publicOnly && m.text && !m.retry).slice(-12),
    });
  }, [messages, workspace, historyKey]);
  const suggestions = [
    current.title + ' 사용 순서',
    '현재 결과를 설명해 주세요',
    '막히면 무엇을 확인하나요?',
  ];
  const ask = async (q: string, retry?: Message) => {
    if (!q.trim() || busy) return;
    const snap = read();
    const previous = messages[messages.length - 1];
    const follow = !!previous && /^(그럼|그러면|그건|그걸|그래서|어떻게 해결)/.test(q);
    const previousResult = follow && previous.label === '현재 화면';
    const sameTopic = previous?.contextSection === snap.section;
    const contextual = /왜.*안|안\s*(돼|되)|왜.*보류|왜.*부족|왜.*실행\s*불가|어떤 자재|얼마나 부족/.test(q);
    const asksAboutSelection = contextual ||
      /현재 결과|현재 (작업|예측|계획|수요|배치)|이번 (결과|예측|계획)|이 결과|실행 결과|내 결과|이 계획|이 예측|부족량|몇 (건|행)/.test(q) ||
      (snap.section === 'external' && /지표|조건|비용|자재|차이|가정|생산량|판정|사유|확인 필요|확인된 정보/.test(q)) ||
      (['whatif', 'plan', 'history', 'external'].includes(snap.section) && /변경 원인|왜.*바뀌|왜.*달라/.test(q));
    const result = !retry && (asksAboutSelection || previousResult || (follow && !sameTopic && !!snap.refresh));
    const topic=section(pinned || snap.section);
    const found = searchManual(q, topic.sectionId);
    if (!result && !retry && !follow && !found.length && !suggestions.includes(q)) {
      setDraft('');
      setMessages((m) =>
        [
          ...m,
          {
            id: crypto.randomUUID(),
            question: q,
            text: '관련 매뉴얼을 찾지 못했습니다. 화면 이름이나 버튼 이름을 함께 입력해 주세요.',
            label: '매뉴얼 검색',
            stamp: new Date().toLocaleTimeString('ko-KR'),
            source: current.sectionId,
            publicOnly: false,
          },
        ].slice(-32),
      );
      return;
    }
    const ref = retry
      ? section(retry.source)
      : follow && !result && sameTopic ? section(previous.source) : result || follow
        ? section(snap.section)
        : suggestions.includes(q)
          ? current
          : (found[0] ?? current);
    const id = ++turn.current;
    const message: Message = {
      id: crypto.randomUUID(),
      contextSection: snap.section,
      question: q,
      source: ref.sectionId,
      text: '',
      stamp: new Date().toLocaleTimeString('ko-KR'),
      label: result ? '현재 화면' : '매뉴얼',
      publicOnly: suggestions.includes(q) && !result,
    };
    setDraft('');
    if (result) {
      setMessages((m) => [...m, message].slice(-32));
      setBusy(true);
      try {
        const facts = snap.refresh ? await snap.refresh(q) : snap.summary;
        message.text = facts + '\n다음 확인 · ' + ref.title + '\n' + ref.explanation.trouble;
      } catch {
        message.text =
          '질문 당시 선택한 실행을 다시 조회하지 못했습니다. 연결 상태와 실행 기록을 확인해 주세요.';
      }
      if (turn.current === id) {
        setMessages((m) => m.map((x) => (x.id === message.id ? { ...message } : x)));
        setBusy(false);
      }
      return;
    }
    setBusy(true);
    setMessages((m) => [...m.filter((x) => x.id !== retry?.id), message].slice(-32));
    try {
      const ans = await apiClient.helpAnswer(
        ref.sectionId,
        /막히|해결|오류|안 되|보류/.test(q) ? 'trouble' : /의미|뜻|왜/.test(q) ? 'meaning' : 'steps',
        evidenceFor(ref, follow && sameTopic && !previousResult
          ? [q, previous.question, previous.text].join(' ')
          : q),
      );
      if (ans.section !== ref.sectionId || ans.version !== manual.version) throw Error();
      message.text = ans.answer;
      message.label = ans.mode === 'solar' ? 'Solar · 매뉴얼' : '로컬 매뉴얼';
      message.retry =
        ans.mode === 'manual' &&
        !['SOURCE_NOT_APPROVED', 'AI_DISABLED', 'EXTERNAL_TRANSFER_NOT_APPROVED'].includes(ans.reason ?? '');
    } catch {
      const relevant=evidenceFor(ref,q);
      message.text = ref.summary + '\n' + (relevant.length ? relevant.map(i=>ref.steps[i]) : ref.steps).join('\n');
      message.label = '서버 연결 실패 · 로컬 매뉴얼';
      message.retry = true;
    }
    if (turn.current === id) {
      setMessages((m) => m.map((x) => (x.id === message.id ? { ...message } : x)));
      setBusy(false);
    }
  };
  const manualLink = (id: string) => {
    close();
    go('help', { s: id });
  };
  return (
    <HelpContext.Provider value={{ register, open }}>
      {children}
      <button type="button" className="helpLauncher" aria-label={mode === 'chat' ? '대화창 접기' : manual.assistant.name}
        title={mode === 'chat' ? '대화창 접기' : manual.assistant.name} aria-expanded={mode === 'chat'}
        aria-controls="help-assistant-panel" onClick={() => mode === 'chat' ? close() : open('chat')}>
        {mode === 'chat' ? <span aria-hidden="true">×</span> : <Bubble />}
      </button>
      <dialog
        aria-label={mode === 'guide' ? '현재 페이지 도움말' : manual.assistant.name}
        id="help-assistant-panel"
        className={mode === 'chat' ? 'helpDialog helpChat' : 'helpDialog'}
        ref={dialog}
        onKeyDown={e => { if (e.key === 'Escape' && mode === 'chat') { e.preventDefault(); close(); } }}
        onCancel={(e) => {
          e.preventDefault();
          close();
        }}
      >
        <header>
          <strong>
            {mode === 'guide' ? (
              '현재 페이지 도움말'
            ) : (
              <>
                <span className="helpAvatar"><Bubble /></span>
                <span>{manual.assistant.name}</span>
              </>
            )}
          </strong>
          {mode === 'chat' && (
            <button className="helpSectionLink" onClick={() => manualLink(current.sectionId)}>
              {current.title} 도움말
            </button>
          )}
           {mode === 'chat' && <button aria-label="최소화" title="최소화" onClick={close}>−</button>}
          <button aria-label="닫기" title="닫기" onClick={close}>
            ×
          </button>
        </header>
        {mode === 'guide' ? (
          <div className="helpContent">
            <Article entry={current} />
            <button className="btn" onClick={() => manualLink(current.sectionId)}>
              전체 매뉴얼 보기
            </button>{' '}
            <button className="btn" onClick={() => open('chat', current.sectionId)}>
              이 내용 질문하기
            </button>
          </div>
        ) : (
          <>
            <div className="helpContent" aria-live="polite">
              {!messages.length && <div className="helpWelcome">
                <span className="helpAvatar"><Bubble /></span>
                <strong>무엇을 도와드릴까요?</strong>
                <p>현재 화면의 사용법이나 선택한 결과에 대해 물어보세요.</p>
              </div>}
              {messages.map((m) => (
                <div key={m.id}>
                  <p className="myQuestion">{m.question}</p>
                  <div className="helpReply">
                    <span className="helpAvatar"><Bubble /></span>
                    <small>
                      {m.label} · {m.stamp}
                    </small>
                    <p>{m.text || '답변 작성 중…'}</p>
                    <button className="helpLink" onClick={() => manualLink(m.source)}>
                      {section(m.source).title}
                    </button>
                    {section(m.source).pageId !== 'help' && (
                      <button
                        className="helpLink"
                        onClick={() => {
                          close();
                          go(section(m.source).pageId as PageId, { guide: m.source });
                        }}
                      >
                        관련 화면으로
                      </button>
                    )}
                    {m.retry && (
                      <button className="helpLink" disabled={busy} onClick={() => void ask(m.question, m)}>
                        다시 시도
                      </button>
                    )}
                  </div>
                </div>
              ))}
              <div ref={bottom} />
            </div>
            <div className="helpPrompts" aria-label="추천 질문">
              {suggestions.map((q) => (
                <button disabled={busy} key={q} onClick={() => void ask(q)}>
                  {q}
                </button>
              ))}
            </div>
            <form
              onSubmit={(e) => {
                e.preventDefault();
                void ask(draft.trim());
              }}
            >
              <div className="helpComposer">
                <textarea rows={1}
                  aria-label="도우미에게 질문"
                  maxLength={500}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
                      e.preventDefault();
                      void ask(draft.trim());
                    }
                  }}
                  value={draft}
                  onChange={(e) => setDraft(e.target.value)}
                  placeholder={manual.assistant.name + '에게 질문하세요'}
                />
                <button className="helpSend" aria-label="전송" title="전송" disabled={busy || !draft.trim()}>↑</button>
              </div>
              <div className="helpFootnote">
                <small>질문과 업무 수치는 외부로 전송하지 않습니다.</small>
                <button
                  type="button"
                  className="helpLink"
                  onClick={() => {
                    turn.current++;
                    setBusy(false);
                    setMessages([]);
                    setDraft('');
                  }}
                >
                  대화 지우기
                </button>
              </div>
            </form>
          </>
        )}
      </dialog>
    </HelpContext.Provider>
  );
}
