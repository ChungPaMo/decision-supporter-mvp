import {useEffect, useState} from 'react';
import type {Overview} from '../app/data';
import {failure, when} from '../app/core';
import {apiClient, type ReportSelection, type ReportComparison} from '../services/api';
import {useProductionStore} from '../store/productionStore';

export function ReportExport({selection, label}: {selection: ReportSelection; label: string}) {
  const [format,setFormat] = useState<'xlsx'|'pdf'|'summary-pdf'>('summary-pdf');
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState('');
  async function download() {
    setBusy(true); setError('');
    try { await apiClient.downloadReport(selection,format); }
    catch(e) { setError(e instanceof Error ? e.message : failure(e)); }
    finally { setBusy(false); }
  }
  return <div className="actions" data-report-id={selection.id} role="group" aria-label={label+' 출력'}>
    <select aria-label={label+' 파일 형식'} value={format} disabled={busy}
      onChange={e=>setFormat(e.target.value as typeof format)}>
      <option value="summary-pdf">PDF 요약보고서</option><option value="xlsx">Excel · 전체 데이터</option><option value="pdf">PDF 상세보고서</option>
    </select>
    <button type="button" className="btn sm" disabled={busy} onClick={()=>void download()}>
      {busy?'생성 중…':label+' 다운로드'}
    </button>
    {error && <span role="alert">{error}</span>}
  </div>;
}

export function ReportBuilder({overview}: {overview: Overview}) {
  const scope = useProductionStore(s=>s.datasetId);
  const [forecast,setForecast]=useState('');
  const [base,setBase]=useState('');
  const [child,setChild]=useState('');
  const [external,setExternal]=useState('');
  const [open,setOpen]=useState(false);
  const [catalog,setCatalog]=useState<Pick<Overview,'forecasts'|'plans'> | null>(null);
  const [catalogError,setCatalogError]=useState('');
  useEffect(()=>{
    if(!open) return;
    let active=true;
    async function pages<T>(load:(offset:number)=>Promise<{items:T[];total:number}>) {
      const rows:T[]=[];
      while(active){
        const page=await load(rows.length);
        rows.push(...page.items);
        if(!page.items.length || rows.length>=page.total) break;
      }
      return rows;
    }
    setCatalogError('');
    Promise.all([pages(o=>apiClient.forecastHistory(100,o)), pages(o=>apiClient.planExecutions(100,o))])
      .then(([forecasts,plans])=>{if(active)setCatalog({forecasts,plans});})
      .catch(e=>{if(active)setCatalogError(failure(e));});
    return ()=>{active=false;};
  },[open,scope]);
  const records=catalog ?? overview;
  const [items,setItems]=useState<ReportComparison[]>([]);
  const [error,setError]=useState('');
  useEffect(()=>{
    let active=true;
    setItems([]); setError('');
    if(base) apiClient.reportComparisons(base).then(list=>{if(active)setItems(list);})
      .catch(e=>{if(active)setError(failure(e));});
    return ()=>{active=false;};
  },[base,scope]);
  const bases=records.plans.filter(p=>p.forecast_execution_id===forecast && p.scenario_type==='BASE');
  const children=records.plans.filter(p=>p.base_plan_execution_id===base);
  const choices=items.filter(x=>!x.child || x.child===child);
  return <details className="panel reportBuilder" onToggle={e=>setOpen(e.currentTarget.open)}><summary><b>종합보고서 만들기</b></summary>
    <div className="reportChoices">
      {catalogError && <span role="alert">{catalogError}</span>}
      <label className="field">보고서 예측<select aria-label="보고서 예측" value={forecast} onChange={e=>{setForecast(e.target.value);setBase('');setChild('');setExternal('');}}>
        <option value="">예측 선택</option>{records.forecasts.map(f=><option key={f.execution_id} value={f.execution_id}>{f.parameters.trained_until} · {when(f.created_at)} · {f.execution_id}</option>)}
      </select></label>
      <label className="field">보고서 기준 계획<select aria-label="보고서 기준 계획" value={base} disabled={!forecast} onChange={e=>{setBase(e.target.value);setChild('');setExternal('');}}>
        <option value="">연결된 기준 계획 선택</option>{bases.map(p=><option key={p.execution_id} value={p.execution_id}>{p.target_month} · {p.execution_id}</option>)}
      </select></label>
      {base && <>
        <label className="field">보고서 What-if<select aria-label="보고서 What-if" value={child} onChange={e=>{setChild(e.target.value);setExternal('');}}>
          <option value="">포함하지 않음</option>{children.map(p=><option key={p.execution_id} value={p.execution_id}>{when(p.created_at)} · {p.execution_id}</option>)}
        </select></label>
        <label className="field">보고서 외부 비교<select aria-label="보고서 외부 비교" value={external} onChange={e=>setExternal(e.target.value)}>
          <option value="">포함하지 않음</option>{choices.map(s=><option key={s.id} value={s.id}>{s.candidate} · {when(s.created_at)} · {s.id}</option>)}
        </select></label>
        {error && <span role="alert">{error}</span>}
        <ReportExport label="종합보고서" selection={{kind:'combined',id:base,forecast_id:forecast,child_id:child||undefined,external_id:external||undefined}}/>
        {external && <ReportExport label="외부 비교 보고서" selection={{kind:'external',id:external}}/>}
      </>}
    </div></details>;
}
