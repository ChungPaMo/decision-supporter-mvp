import { FEAS } from '../app/core';
import { apiClient } from '../services/api';

export type Observation = {
  version:string; series:string; title:string; url:string; unit:string; frequency:string;
  observed:string; previous_date:string; previous:string; value:string; change_pct:string; collected:string; released:string|null;
};
export type Indicator = {series:string; status:string; stale:boolean; snapshot:Observation|null};
export type Material = {material_id:string; price:string|null; currency:'USD'|'KRW'; unit:string|null; percent:string};
export type Conditions = {base_id:string; child_id:string|null; plan_id:string; start:string; end:string;
  materials:Material[]; observations:string[]; base_fx:string|null; changed_fx:string|null};
type Plan = {execution_id:string; feasibility:keyof typeof FEAS; reasons:string[]; overrides:Record<string,string>;
  production:{product_id:string;period:string;production_qty:string;unit:string}[]};
export type Comparison = {id?:string;created_at?:string;dataset_id:string;conditions:Conditions;indicators:Observation[];
  plans:[Plan,Plan];rows:{material:string;unit:string|null;quantity_units?:string[][];quantities:(string|null)[];amounts:(string|null)[];delta:string|null;reason:string|null}[];
  calculated:number; totals:(string|null)[]; delta:string|null};
const reasonText:Record<string,string>={PROCUREMENT_REQUIRED:'추가 구매 필요',BELOW_SAFETY_STOCK:'안전재고 미달',CAPACITY_EXCEEDED:'가용 설비 시간 초과',STOCKOUT:'재고 부족'};
export function explain(s:Comparison, question='') {
  const c=s.conditions;
  const magnitude=(v:string|null)=>BigInt((v??'0').replace('-',''));
  const largest=s.rows.filter(r=>r.delta!==null).reduce<Comparison['rows'][number]|undefined>((best,r)=>!best||magnitude(r.delta)>magnitude(best.delta)?r:best,undefined);
  const production=s.plans.map(p=>p.production.map(r=>[r.product_id,r.period,r.production_qty,r.unit].join('/')).sort().join(';'));
  const lines = [
    `시나리오 ${s.id??'미저장 비교'} · ${c.start} ~ ${c.end} · ${c.plan_id}`,
    '공개 관측 · '+(s.indicators.map(i=>`${i.title} ${i.observed} ${i.value} ${i.unit} (${i.frequency}, 이전 관측 대비 ${i.change_pct}%). ${i.series==='WPU0911'?'미국 생산자 가격 수준의 변화입니다.':'1달러당 원화 금액입니다.'}`).join(', ')||'선택한 지표 없음'),
    '사용자 가정 · '+c.materials.map(m=>`${m.material_id} ${m.price??'단가 미입력'} ${m.currency}/${m.unit??'?'} · ${m.percent}%`).join(', '),
    ...(c.materials.some(m=>m.currency==='USD')?[`적용 환율 ${c.base_fx??'미입력'} → ${c.changed_fx??'미입력'} 원/USD`]:[]),
    `선택 자재 총소요량 × 단가 × 해당 환율. 계산 ${s.calculated}/${s.rows.length}개, 기준 ${s.totals[0]??'미계산'}원 → 변경 ${s.totals[1]??'미계산'}원, 차이 ${s.delta??'미계산'}원.`,
    ...(largest?[`금액 차이가 가장 큰 자재는 ${largest.material}입니다. 차이 ${largest.delta}원, 총소요량 ${largest.quantities.join(' → ')} ${largest.unit}.`]:[]),
    `비교 기간 생산량 ${production[0]===production[1]?'동일':'변경'}. 전체 계획 판정 ${s.plans.map(p=>FEAS[p.feasibility].label).join(' → ')}. ${s.plans[1].reasons.map(reason=>reasonText[reason]??reason).join(', ')}`,
    ...(c.child_id?['조건 변경 실행 '+c.child_id+' · '+Object.entries(s.plans[1].overrides).map(([k,v])=>k+' '+v).join(', ')]:[]),
  ];
  let subjects:RegExp|undefined;
  if (/정보|가정|조건/.test(question)) subjects=/^공개 관측|^사용자 가정|^적용 환율|^조건 변경/;
  else if (/지표/.test(question)) subjects=/^공개 관측/;
  else if (/생산량|판정/.test(question)) subjects=/^비교 기간|^조건 변경/;
  else if (/차이가 가장|가장 큰/.test(question)) subjects=/^금액 차이|^선택 자재/;
  else if (/비용|금액/.test(question)) subjects=/^사용자 가정|^적용 환율|^선택 자재|^금액 차이|^조건 변경/;
  return lines.filter((line,index)=>index===0||!subjects||subjects.test(line)).join('\n');
}
export async function readScenario(id:string,workspace:string,base:string) {
  const s=await apiClient.external<Comparison>('GET','/'+encodeURIComponent(id));
  if(s.id!==id || s.dataset_id!==workspace || s.conditions.base_id!==base) throw Error('저장 시나리오 범위가 다릅니다.');
  return s;
}
