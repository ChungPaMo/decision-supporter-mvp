import { FormEvent, useState } from 'react';
import { failure, FeasSt, Notice } from '../app/core';
import { apiClient } from '../services/api';
import type { BomSimulationCommand, BomSimulationReply, NewBomPolicy, ResolutionPreview, ResolutionTarget } from '../types/businessResolution';
import type { ForecastExecutionSummary } from '../types/engine';
import { describeSelection } from './XlsxRangePicker';
import { PLAN_LABEL } from './ui';

export default function BomSimulationPanel({ policy, targets, preview, disabled }: {
  policy: NewBomPolicy;
  targets: ResolutionTarget[];
  preview: ResolutionPreview;
  disabled: boolean;
}) {
  const candidates = preview.targets.filter(row => row.product_id && row.formal_status !== 'NEEDS_BUSINESS_EVIDENCE');
  const [forecasts, setForecasts] = useState<ForecastExecutionSummary[] | null>(null);
  const [run, setRun] = useState<{ command: BomSimulationCommand; reply: BomSimulationReply } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  if (candidates.length === 0) return null;

  async function execute(work: () => Promise<void>) {
    setBusy(true); setError('');
    try { await work(); }
    catch (e) { setError(failure(e)); }
    finally { setBusy(false); }
  }

  function simulate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const candidate = candidates.find(row => row.source_batch_id === data.get('source'));
    const target = targets.find(row => row.source_batch_id === candidate?.source_batch_id);
    const forecast = forecasts?.find(row => row.execution_id === data.get('forecast'));
    if (!candidate?.product_id || !target || !forecast || !data.has('confirm')) return;
    const trained = forecast.parameters.trained_until;
    const date = new Date(trained.slice(0, 7) + '-01T00:00:00Z');
    date.setUTCMonth(date.getUTCMonth() + 1);
    const command: BomSimulationCommand = {
      policy: { ...policy, activation: 'INACTIVE' }, targets: [target], confirmed: true,
      command: { scenario: 'BASE', forecast_execution_id: forecast.execution_id, product_ids: [candidate.product_id],
        as_of_date: trained, target_month: date.toISOString().slice(0, 7), horizon_months: forecast.parameters.horizon_months },
    };
    void execute(async () => { setRun({ command, reply: await apiClient.simulateBom(command) }); });
  }

  function compare(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!run) return;
    const multiplier = String(new FormData(event.currentTarget).get('multiplier') ?? '');
    void execute(async () => {
      const reply = await apiClient.simulateBom({ ...run.command,
        expected_baseline_digest: run.reply.baseline_digest, overrides: { demand_multiplier: multiplier } });
      setRun({ command: run.command, reply });
    });
  }

  function download() {
    if (!run) return;
    const link = document.createElement('a');
    link.href = URL.createObjectURL(new Blob([JSON.stringify(run.reply, null, 2)], { type: 'application/json' }));
    link.download = 'bom-simulation-' + run.reply.scenario_id + '.json';
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 0);
  }

  return <details className="intake-details" onToggle={event => {
    if (event.currentTarget.open && forecasts === null && !busy) void execute(async () => {
      setForecasts((await apiClient.forecastHistory(50)).items.filter(row => row.status === 'OK' || row.status === 'PARTIAL'));
    });
  }}>
    <summary>시뮬레이션에서만 사용</summary>
    <div className="body stack">
      <p className="muted">선택 BOM이 같은 작업의 저장된 수요예측과 승인 입력을 사용하는 가정입니다. 운영 기준정보와 계획 기록은 그대로 유지됩니다.</p>
      {forecasts !== null && forecasts.length === 0 && <Notice tone="warn">이 작업의 승인 월수요에서 수요예측을 먼저 실행하세요.</Notice>}
      {!!forecasts?.length && <form className="stack" onSubmit={simulate} onChange={() => setRun(null)}>
        <label className="field">시뮬레이션 BOM<select name="source" required>
          {candidates.map(row => <option key={row.source_batch_id} value={row.source_batch_id}>
            {row.product_id} · {row.source_name} · {describeSelection(row.selection)}
          </option>)}</select></label>
        <label className="field">사용할 저장 수요예측<select name="forecast" required>
          {forecasts.map(row => <option key={row.execution_id} value={row.execution_id}>
            {row.parameters.trained_until} 기준 · {row.parameters.horizon_months}개월 · {row.forecast_count}행
          </option>)}</select></label>
        <label className="mapping-check"><input type="checkbox" name="confirm" required /> 선택 BOM과 신규 적용일을 시뮬레이션 가정으로 확인했습니다</label>
        <button type="submit" className="btn" disabled={busy || disabled}>BOM 시뮬레이션 계산</button>
      </form>}
      {run && <div className="stack">
        <p>시뮬레이션 전용 · 기준 시뮬레이션 {run.reply.baseline.result.plans.length}안</p>
        {([['기준', run.reply.baseline], ['What-if', run.reply.what_if]] as const)
          .filter(([, value]) => value !== null).map(([label, value]) => <div key={label}>
            <strong>{label} · {value?.result.status}</strong>
            <ul>{value?.result.plans.map(plan => <li key={plan.plan_id}>
              {plan.plan_type === 'CUSTOM' ? plan.label : PLAN_LABEL[plan.plan_type]} <FeasSt value={plan.feasibility} />
            </li>)}</ul>
            {value?.result.errors.map((error, i) => <p key={i}>{error.code}</p>)}
          </div>)}
        {run.reply.baseline.result.plans.length === 3 && <form onSubmit={compare} className="stack">
          <label className="field">시뮬레이션 수요 배수<input name="multiplier" type="number" defaultValue="1.2" min="0" step="0.01" required /></label>
          <button type="submit" className="btn" disabled={busy || disabled}>시뮬레이션 What-if 계산</button>
        </form>}
        <button type="button" className="btn" onClick={download}>가정·출처·결과 다운로드</button>
      </div>}
      {error && <Notice tone="bad">{error}</Notice>}
    </div>
  </details>;
}
