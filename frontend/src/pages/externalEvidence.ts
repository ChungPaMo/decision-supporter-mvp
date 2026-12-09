import { FEAS, ISSUE_TEXT } from '../app/core';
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
const reasonText: Record<string,string> = {
  ...ISSUE_TEXT,
  INVENTORY_COVERAGE: '계획 기준일에 사용할 품목·자재 재고를 확인하세요.',
  RECEIPT_OVERDUE: '납기가 지난 미입고 발주의 입고 예정일과 수량을 확인하세요.',
  PROCUREMENT_REQUIRED: '추가 구매가 필요한 자재와 수량을 확인하세요.',
  BELOW_SAFETY_STOCK: '안전재고에 미달하는 품목을 확인하세요.',
  CAPACITY_EXCEEDED: '설비 부하와 가용 시간을 확인하세요.',
  STOCKOUT: '재고가 부족한 품목과 기간을 확인하세요.',
  BOM_COVERAGE: '계획 기간에 유효한 제품 구성표를 확인하세요.',
  ROUTING_COVERAGE: '계획 기간에 유효한 공정 순서를 확인하세요.',
  CAPACITY_NOT_REGISTERED: '승인된 생산능력 자료를 확인하세요.',
  ROUTING_NOT_REGISTERED: '승인된 공정 순서 자료를 확인하세요.',
  POLICY_NOT_CONFIRMED: '계획에 적용할 업무 정책을 확인하세요.',
  BOM_VERSION_POLICY_REQUIRED: '사용할 제품 구성표 버전 기준을 확인하세요.',
  ROUTING_VERSION_POLICY_REQUIRED: '사용할 공정 순서 버전 기준을 확인하세요.',
  INVENTORY_SNAPSHOT_POLICY_REQUIRED: '재고 기준 시점의 선택 정책을 확인하세요.',
};

function reasonLines(plans: Comparison['plans']) {
  const [base, changed] = plans.map(plan => new Set(plan.reasons.map(r => reasonText[r] ?? r)));
  const groups: [string, string[]][] = [
    ['두 안 공통', [...base].filter(r => changed.has(r))],
    ['기준안', [...base].filter(r => !changed.has(r))],
    ['변경안', [...changed].filter(r => !base.has(r))],
  ];
  return groups.filter(([, reasons]) => reasons.length)
    .map(([label, reasons]) => `판정 근거 (${label}) · ${reasons.join(' / ')}`);
}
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
    `비교 기간 생산량 ${production[0]===production[1]?'동일':'변경'}. 전체 계획 판정 ${s.plans.map(p=>FEAS[p.feasibility].label).join(' → ')}.`,
    ...reasonLines(s.plans),
    ...(c.child_id?['조건 변경 실행 '+c.child_id+' · '+Object.entries(s.plans[1].overrides).map(([k,v])=>k+' '+v).join(', ')]:[]),
  ];
  let subjects:RegExp|undefined;
  if (/판정|사유|확인 필요|실행 불가/.test(question)) subjects=/^비교 기간|^판정 근거|^조건 변경/;
  else if (/정보|가정|조건/.test(question)) subjects=/^공개 관측|^사용자 가정|^적용 환율|^조건 변경/;
  else if (/지표/.test(question)) subjects=/^공개 관측/;
  else if (/생산량/.test(question)) subjects=/^비교 기간|^판정 근거|^조건 변경/;
  else if (/차이가 가장|가장 큰/.test(question)) subjects=/^금액 차이|^선택 자재/;
  else if (/비용|금액/.test(question)) subjects=/^사용자 가정|^적용 환율|^선택 자재|^금액 차이|^조건 변경/;
  return lines.filter((line,index)=>index===0||!subjects||subjects.test(line)).join('\n');
}
export async function readScenario(id:string,workspace:string,base:string) {
  const s=await apiClient.external<Comparison>('GET','/'+encodeURIComponent(id));
  if(s.id!==id || s.dataset_id!==workspace || s.conditions.base_id!==base) throw Error('저장 시나리오 범위가 다릅니다.');
  return s;
}
