import { useEffect, useMemo, useRef, useState } from 'react';
import HelpAssistant from './app/HelpAssistant';
import HelpPage from './pages/HelpPage';
import Shell from './app/Shell';
import { Empty, failure, failureCode, Notice, PageId, Route, useRoute } from './app/core';
import { alerts, EMPTY_OVERVIEW, loadOverview, stages, useLoad } from './app/data';
import ForecastPage from './pages/ForecastPage';
import HistoryPage from './pages/HistoryPage';
import HomePage from './pages/HomePage';
import IngestPage from './pages/IngestPage';
import PlanPage from './pages/PlanPage';
import { useProductionStore } from './store/productionStore';
import { apiClient } from './services/api';
import './styles/theme.css';

// Keep visited pages mounted so navigation does not cancel a running job or discard its draft.
function Workspace() {
  const route = useRoute();
  const [visited, setVisited] = useState<Partial<Record<PageId, Route['params']>>>({ [route.page]: route.params });
  useEffect(() => {
    setVisited(previous => previous[route.page] && !Object.keys(route.params).length
      ? previous : { ...previous, [route.page]: route.params });
  }, [route]);
  const params = (page: PageId) => route.page === page && Object.keys(route.params).length ? route.params : visited[page] ?? {};
  const planRoute = params('plan');
  const show = (page: PageId) => ({ display: route.page === page ? 'contents' : 'none' });
  const overview = useLoad(loadOverview, []);
  const data = overview.data ?? EMPTY_OVERVIEW;
  const flow = useMemo(() => stages(data), [data]);
  const attention = useMemo(() => alerts(data).some((a) => a.tone !== 'info'), [data]);
  const required = { product: '제품 목록', material: '자재 목록', bom: '제품 구성표', inventory: '재고 현황',
    capacity: '생산능력', routing: '공정 순서', monthly_demand: '월별 수요' };
  const approved = new Set(data.batches.filter(batch => batch.status === 'APPROVED').map(batch => String(batch.entity)));
  const missingApproved = overview.data && !data.problems.length
    ? Object.entries(required).filter(([entity]) => !approved.has(entity)).map(([, label]) => label) : [];
  const reload = () => void overview.reload();
  return <Shell page={route.page} flow={flow} attention={attention}>
    {route.page === 'help' && <HelpPage id={route.params.s}/>}
    {overview.error && <Notice tone="bad">{overview.error}</Notice>}
    {(visited.home || route.page === 'home') && <div style={show('home')}>{(overview.data ? <HomePage overview={data} onReload={reload} /> : <section className="panel"><Empty>{overview.loading ? '현황을 읽는 중…' : '현황을 읽지 못했습니다.'}</Empty></section>)}</div>}
    {(visited.ingest || route.page === 'ingest') && <div style={show('ingest')}><IngestPage guide={route.page === 'ingest' ? route.params.guide : undefined} onChanged={reload} /></div>}
    {(visited.forecast || route.page === 'forecast') && <div style={show('forecast')}><ForecastPage active={route.page === 'forecast'}
      batches={data.batches} focus={params('forecast').f} names={data.names} onChanged={reload} /></div>}
    {(visited.plan || route.page === 'plan') && <div style={show('plan')}><PlanPage active={route.page === 'plan'}
      missingApproved={missingApproved} focus={params('plan').f} startMonth={params('plan').t} startExecution={params('plan').x}
      startPlan={planRoute.p} pick={planRoute.r && planRoute.k && planRoute.m ? { id: planRoute.r, kind: planRoute.k, month: planRoute.m } : undefined} names={data.names} onChanged={reload} /></div>}
    {(visited.history || route.page === 'history') && <div style={show('history')}><HistoryPage overview={data}
      kind={params('history').kind} focus={params('history').x} onReload={reload} /></div>}
  </Shell>;
}

export default function App() {
  const [ready, setReady] = useState(false);
  const [error, setError] = useState('');
  const [attempt, setAttempt] = useState(0);
  const opening = useRef<ReturnType<typeof apiClient.openWorkspace> | null>(null);
  useEffect(() => {
    let active = true;
    async function start() {
      const key = 'chungpamo.upload-workspace.v1';
      let id = sessionStorage.getItem(key);
      if (!id || !/^UPLOAD-[0-9A-F]{32}$/.test(id)) {
        id = 'UPLOAD-' + crypto.randomUUID().replace(/-/g, '').toUpperCase();
        sessionStorage.setItem(key, id);
      }
      opening.current ??= apiClient.openWorkspace(id);
      try {
        const workspace = await opening.current;
        if (workspace.dataset_id !== id || workspace.status !== 'ACTIVE') throw new Error('작업 공간을 사용할 수 없습니다.');
      } catch (problem) {
        if (failureCode(problem) !== 'PERSISTENCE_DISABLED') throw problem;
      }
      if (!active) return;
      useProductionStore.getState().setDataset(id);
      setReady(true);
    }
    setError('');
    void start().catch(e => { if (active) setError(failure(e)); });
    return () => { active = false; };
  }, [attempt]);
  const workspaceId = useProductionStore(state => state.datasetId);
  const startupRoute=useRoute();
  if (!ready) return <main className="page"><Notice tone={error ? 'bad' : 'info'}>{error || '작업 공간을 여는 중…'}
    {error && <button className="btn" onClick={() => { opening.current = null; setAttempt(n => n + 1); }}>다시 연결</button>}</Notice>{error && <HelpAssistant key={workspaceId}><HelpPage id={startupRoute.params.s}/></HelpAssistant>}</main>;
  return <HelpAssistant key={workspaceId}><Workspace /></HelpAssistant>;
}
