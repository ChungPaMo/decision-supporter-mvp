import {ReportExport} from './ReportExport';
import {useContext,useEffect,useState} from 'react';
import {failure} from '../app/core';
import {HelpContext,ViewInfo} from '../app/helpContext';
import {readWorkspaceSession,writeWorkspaceSession} from '../app/workspaceDrafts';
import {apiClient} from '../services/api';
import {PlanExecutionDetail} from '../types/modules';
import {Comparison,Conditions,Indicator,Observation,Material,explain,readScenario} from './externalEvidence';

type Entry={id:string;created_at:string};
type Props={base:PlanExecutionDetail;plan:string;newChild:string;onHelp:(v:ViewInfo|null)=>void};
export default function ExternalComparison({base,plan,newChild,onHelp}:Props) {
  const key='external.'+base.execution_id+'.'+plan;
  const ws=base.dataset_id;
  const [saved]=useState(()=>readWorkspaceSession<{open:boolean;c:Conditions;selected:string;refs?:Observation[]}>(ws,key));
  const months=[...new Set(base.result_snapshot.plans.find(p=>p.plan_id===plan)?.production.map(r=>r.period))].sort();
  const available=[...new Map(base.result_snapshot.material_requirements.filter(r=>r.plan_id===plan).map(r=>[r.material_id,r.unit])).entries()];
  const [open,setOpen]=useState(saved?.open??false);
  const [c,setC]=useState<Conditions>(saved?.c??{base_id:base.execution_id,child_id:null,plan_id:plan,start:months[0],end:months[months.length-1],
    materials:[],base_fx:null,changed_fx:null,observations:[]});
  const [refs,setRefs]=useState<Observation[]>(saved?.refs??[]);
  const [selected,setSelected]=useState(saved?.selected??'');
  const [result,setResult]=useState<Comparison|null>(null);
  const [prices,setPrices]=useState<Indicator[]>([]);
  const [children,setChildren]=useState<Entry[]>([]);
  const [history,setHistory]=useState<Entry[]>([]);
  const [error,setError]=useState('');
  const [busy,setBusy]=useState(false);
  const help=useContext(HelpContext);
  useEffect(()=>{writeWorkspaceSession(ws,key,{open,c,selected,refs});},[open,c,selected,refs,key,ws]);
  useEffect(()=>{
    if(!open)return;
    let active=true;
    Promise.all([apiClient.external<Indicator[]>('GET','/indicators'),apiClient.external<Entry[]>('GET','?base_id='+base.execution_id+'&plan_id='+encodeURIComponent(plan)),
      apiClient.external<Entry[]>('GET','/children?base_id='+base.execution_id)]).then(([p,h,k])=>{
      if(active){setPrices(p);setHistory(h);setChildren(k);}
    }).catch(e=>{if(active)setError(failure(e));});
    return ()=>{active=false;};
  },[open,base.execution_id,newChild]);
  useEffect(()=>{
    if(!selected)return;
    let active=true;
    readScenario(selected,ws,base.execution_id).then(s=>{if(active){setResult(s);setC(s.conditions);setRefs(s.indicators);}}).catch(e=>{if(active)setError(failure(e));});
    return ()=>{active=false;};
  },[selected,ws,base.execution_id]);
  useEffect(()=>{
    const observed=prices.flatMap(i=>i.snapshot?[`${i.snapshot.title} · ${i.snapshot.observed} ${i.snapshot.value} ${i.snapshot.unit} · ${i.status}`]:[]);
    const pending='목재 펄프 지수는 미국 생산자 가격 수준이고 원/달러 환율은 1달러당 원화 금액입니다. '+observed.join(' / ')+' 회사에 적용할 조건은 자재·단가·변화율을 입력하고 비교를 실행해야 확인됩니다.';
    if(open)onHelp({section:'external',summary:result?explain(result):pending,
      refresh: result?.id ? async(q)=>explain(await readScenario(result.id!,ws,base.execution_id),q) : undefined});
    return ()=>onHelp(null);
  },[open,result,ws,base.execution_id,onHelp,prices]);
  function edit(next:Partial<Conditions>){setSelected('');setResult(null);setC({...c,...next});setError('');}
  function material(m:Material,next:Partial<Material>){edit({materials:c.materials.map(x=>x.material_id===m.material_id?{...x,...next}:x)});}
  async function run(task:()=>Promise<void>){setBusy(true);setError('');try{await task();}catch(e){setError(failure(e));}finally{setBusy(false);}}
  async function compare(save:boolean){
    const s=await apiClient.external<Comparison>('POST',save?'':'/preview',c);
    setResult(s);
    if(s.id){setSelected(s.id);setHistory(await apiClient.external<Entry[]>('GET','?base_id='+base.execution_id+'&plan_id='+encodeURIComponent(plan)));}
  }
  return <section className="panel"><div className="body">
    <button className="btn" aria-expanded={open} onClick={()=>setOpen(!open)}>외부 요인으로 비교</button>
    {open&&<fieldset disabled={busy} style={{border:0,padding:0}}>
      <h3>선택 자재의 총소요량 기준 금액</h3>
      <p>공개 지표를 확인한 뒤 적용할 단가와 변화율을 직접 입력하세요. 단가만 바꾸면 생산량은 유지됩니다.</p>
      <button className="btn" onClick={()=>void run(async()=>{const p=await apiClient.external<Indicator[]>('POST','/indicators/refresh');setPrices(p);})}>최신 자료 확인</button>
      <button className="btn" aria-label="외부 요인 비교 도움말" onClick={()=>help.open('guide','external')}>?</button>
      {prices.map(i=>{const s=i.snapshot;return <p key={i.series}>{s?<label><input type="checkbox" checked={c.observations.includes(s.version)} onChange={e=>{
        const rest=refs.filter(o=>o.series!==i.series);
        const next=e.target.checked?[...rest,s]:rest;setRefs(next);edit({observations:next.map(o=>o.version)});}}/> 근거로 선택 · <a href={s.url} target="_blank" rel="noreferrer">{s.title}</a> · {s.previous_date} {s.previous} → {s.observed} {s.value} {s.unit} ({s.frequency}, {s.change_pct}%)</label>:i.series} · {i.status}{i.stale?' · 오래된 관측':''}{s&&<small> · 수집 {new Date(s.collected).toLocaleString()}{s.released?' · 발표 '+s.released:''}</small>}</p>;})}
      {refs.filter(s=>!prices.some(i=>i.snapshot?.version===s.version)).map(s=><p key={s.version}>선택한 보관 근거 · {s.title} · {s.observed} · {s.value} {s.unit} <button className="btn" onClick={()=>{const next=refs.filter(i=>i.version!==s.version);setRefs(next);edit({observations:next.map(i=>i.version)});}}>근거 해제</button></p>)}
      <div className="formrow">{(['start','end'] as const).map((k,i)=><label key={k} className="field">비교 {i?'종료':'시작'} 월<select value={c[k]} onChange={e=>edit({[k]:e.target.value})}>{months.map(m=><option key={m}>{m}</option>)}</select></label>)}
      <label className="field">수량 계획<select value={c.child_id??''} onChange={e=>edit({child_id:e.target.value||null})}><option value="">기준 계획 유지</option>{children.map(h=><option key={h.id} value={h.id}>조건 변경 · {h.created_at.slice(0,10)} · {h.id}</option>)}</select></label></div>
      <p>수요 배수·잔업 한도·예정 입고 수량은 기존 조건 변경 화면에서 계산·저장한 뒤 선택하세요.</p>
      {available.map(([id,unit])=>{const m=c.materials.find(x=>x.material_id===id);return <div className="formrow" key={id}><label><input type="checkbox" checked={!!m} onChange={()=>edit({materials:m?c.materials.filter(x=>x!==m):[...c.materials,{material_id:id,unit,price:null,currency:'KRW',percent:'0'}]})}/> {id} ({unit})</label>
        {m&&<><label className="field">기준 단가<input type="number" min="0" value={m.price??''} onChange={e=>material(m,{price:e.target.value||null})}/></label>
        <label className="field">통화<select aria-label="통화" value={m.currency} onChange={e=>material(m,{currency:e.target.value as Material['currency']})}><option>KRW</option><option>USD</option></select></label>
        <label className="field">단가 단위<input value={m.unit??''} onChange={e=>material(m,{unit:e.target.value||null})}/></label>
        <label className="field">단가 변화율 (%)<input type="number" min="-100" value={m.percent} onChange={e=>material(m,{percent:e.target.value})}/></label></>}</div>;})}
      {c.materials.some(m=>m.currency==='USD')&&<div className="formrow">{(['base_fx','changed_fx'] as const).map((k,i)=><label key={k} className="field">{i?'변경':'기준'} 환율 (원/USD)<input type="number" value={c[k]??''} onChange={e=>edit({[k]:e.target.value||null})}/></label>)}</div>}
      <button className="btn primary" disabled={!c.materials.length} onClick={()=>void run(()=>compare(false))}>입력 조건으로 비교</button>
      {result&&!result.id&&<button className="btn" onClick={()=>void run(()=>compare(true))}>시나리오 저장</button>}
      <label className="field">저장한 비교 다시 보기<select value={selected} onChange={e=>{setResult(null);setSelected(e.target.value);}}><option value="">저장 시나리오 선택</option>{history.map(h=><option key={h.id} value={h.id}>{new Date(h.created_at).toLocaleString()} · {h.id}</option>)}</select></label>
      {result?.id && selected===result.id && <ReportExport label="외부 비교 보고서" selection={{kind:'external',id:result.id}}/>}
      {result&&<><p style={{whiteSpace:'pre-line'}}>{explain(result)}</p><table><caption>자재별 금액 비교 (원)</caption><thead><tr>{['자재','총소요량 (기준 → 변경)','기준 금액','변경 금액','차이 / 미계산 사유'].map(h=><th key={h}>{h}</th>)}</tr></thead><tbody>{result.rows.map(r=><tr key={r.material}><td>{r.material}</td><td>{r.quantities.map((x,i)=>(x??'미확인')+' '+(r.quantity_units?.[i]?.join('/')??r.unit??'')).join(' → ')}</td><td>{r.amounts[0]??'미계산'}</td><td>{r.amounts[1]??'미계산'}</td><td>{r.reason??r.delta}</td></tr>)}</tbody></table>{c.child_id&&<details><summary>기간별 기준·변경 생산량과 조건</summary>{result.plans.map((p,i)=><div key={p.execution_id}><b>{i?'변경':'기준'} · {p.execution_id}</b><p>{p.production.map(r=>`${r.period} ${r.product_id} ${r.production_qty} ${r.unit}`).join(' · ')}</p></div>)}</details>}</>}
      {busy&&<p role="status">조회 중…</p>}{error&&<p role="alert">{error}</p>}
    </fieldset>}</div></section>;
}
