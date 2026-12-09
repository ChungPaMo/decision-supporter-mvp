"""Manager-facing view of the same saved, scope-checked report as Excel and detailed PDF."""
from collections import defaultdict
from decimal import Decimal
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.graphics.shapes import Drawing, Rect, String
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import LongTable, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.exports.report import REASON_HINTS
from app.exports.report_files import report_font, trend

INK = '#183752'
BLUE = '#234E84'
PALE = '#EDF4FA'
MUTED = '#526578'
STATUS_COLORS = {'확인 필요': '#885700', '실행 불가': '#A63236', '실행 가능': '#176948', '위반': '#A63236'}
PLAN_NAMES = {'BASELINE': '기준형', 'STABLE': '안정형', 'COST_SAVING': '비용절감형'}
WIDTH = A4[0] - 84


def display(value):
    if value is None:
        return '미산출'
    if isinstance(value, Decimal):
        return format(value, ',f')
    return str(value)


def leading_per_unit(rows, unit_index, amount_index, maximum):
    """Select the largest magnitudes within each unit. Never rank kg against EA."""
    groups = defaultdict(list)
    for row in rows:
        if row[amount_index] is not None:
            groups[row[unit_index]].append(row)
    return [row for unit in sorted(groups, key=str)
            for row in sorted(groups[unit], key=lambda x: abs(x[amount_index]), reverse=True)[:maximum]]


class Brief:
    def __init__(self, report):
        self.report = report
        self.summary = dict(report.summary)
        self.sections = {s.name: s for s in report.sections}
        self.font = report_font()
        self.story = []

    def rows(self, name):
        section = self.sections.get(name)
        return section.rows if section else []

    def text(self, value, size=10, color=INK, keep=False):
        value = display(value)
        style = ParagraphStyle('brief', fontName=self.font, fontSize=size, leading=size*1.45,
                               textColor=colors.HexColor(STATUS_COLORS.get(value, color)),
                               wordWrap='CJK', keepWithNext=keep)
        return Paragraph(escape(value), style)

    def page(self, title, subtitle):
        if self.story:
            self.story.append(PageBreak())
        self.story.extend([self.text(title, 24, INK, True), self.text(subtitle, 11, MUTED), Spacer(1, 17)])

    def heading(self, title):
        self.story.extend([Spacer(1, 9), self.text(title, 14, BLUE, True), Spacer(1, 5)])

    def note(self, text):
        self.story.extend([self.text(text, 10, MUTED), Spacer(1, 5)])

    def cards(self, pairs):
        rows = [[self.text(k, 9, MUTED) for k, _ in pairs], [self.text(v, 16, BLUE) for _, v in pairs]]
        table = Table(rows, colWidths=[WIDTH/len(pairs)]*len(pairs), hAlign='LEFT')
        table.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,-1),colors.HexColor(PALE)),
                                   ('VALIGN',(0,0),(-1,-1),'TOP'), ('LEFTPADDING',(0,0),(-1,-1),9),
                                   ('TOPPADDING',(0,0),(-1,0),8), ('BOTTOMPADDING',(0,1),(-1,1),8)]))
        self.story.extend([table, Spacer(1, 7)])

    def table(self, headings, rows, widths=None, limit=None):
        rows = list(rows)
        if not rows:
            self.note('저장된 해당 항목이 없습니다.')
            return
        shown = rows[:limit]
        data = [[self.text(h, 9, '#FFFFFF') for h in headings]]
        data.extend([self.text(v, 9.5) for v in row] for row in shown)
        weights = widths or [1]*len(headings)
        table = LongTable(data, colWidths=[WIDTH*w/sum(weights) for w in weights], repeatRows=1,
                          hAlign='LEFT', splitInRow=1)
        table.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),colors.HexColor(BLUE)),
                                   ('ROWBACKGROUNDS',(0,1),(-1,-1),[colors.white,colors.HexColor('#F2F6FA')]),
                                   ('VALIGN',(0,0),(-1,-1),'TOP'), ('LEFTPADDING',(0,0),(-1,-1),5),
                                   ('RIGHTPADDING',(0,0),(-1,-1),5)]))
        self.story.append(table)
        if len(shown) < len(rows):
            self.note(f'전체 {len(rows)}건 중 {len(shown)}건 표시. 전체 목록은 상세보고서에서 확인하세요.')

    def production_chart(self, compare=False):
        """Draw one scale per unit. Missing observations get no bar."""
        base = {(r[0],r[3]): r[2] for r in self.rows('대안 비교')}
        changed = {(r[0],r[3]): r[2] for r in self.rows('변경 대안 비교')} if compare else {}
        for unit in sorted({u for _,u in base.keys() | changed.keys()}):
            labels = sorted({k for k,u in base.keys() | changed.keys() if u==unit})
            sets = [('기준',base,BLUE)]
            if compare:
                sets.append(('변경',changed,'#138471'))
            values = [data.get((k,unit)) for _,data,_ in sets for k in labels]
            peak = max([1,*(v for v in values if v is not None)])
            self.heading(f'대안별 총생산량 ({unit})')
            for label in labels:
                self.story.append(self.text(label))
                for name,data,color in sets:
                    value = data.get((label,unit))
                    d = Drawing(WIDTH,18)
                    d.add(String(0,4,name,fontName=self.font,fontSize=9))
                    d.add(Rect(36,4,WIDTH-175,9,fillColor=colors.HexColor(PALE),strokeColor=None))
                    if value is not None and value > 0:
                        d.add(Rect(36,4,float(value/peak)*(WIDTH-175),9,fillColor=colors.HexColor(color),strokeColor=None))
                    d.add(String(WIDTH-130,3,display(value),fontName=self.font,fontSize=10))
                    self.story.append(d)

    def forecast(self, compact):
        s = self.summary
        rows = self.rows('월별 예측')
        self.page('수요 전망', f"예측 대상 {s.get('예측 대상 월', '산출 결과 없음')}  ·  학습 기준일 {s['예측 기준일']}")
        self.cards([('예측 기간', s['예측 기간']), ('제품 수', len({r[0] for r in rows})), ('중앙값 모델', s['중앙값 모델'])])
        self.note(f"저장 실행 상태 {s['예측 실행 상태']}  ·  예측 {s['예측 행']}행")
        self.heading('실적과 예측 추이')
        series = self.sections.get('실적과 예측 추이')
        if series and series.rows:
            self.story.append(trend(self.report, series, self.font))
        self.note(f"분위수 모델 {display(s['분위수 모델'])}. P50은 중앙 전망이며, P80과 P90은 높은 수요에 대비해 확인하는 제품별 분위수입니다.")
        if not compact:
            totals = defaultdict(Decimal)
            for _,month,p50,_,_,unit,_ in rows:
                if p50 is not None and unit != '단위 확인 필요':
                    totals[month,unit] += p50
            self.heading('월별 중앙 전망 합계')
            self.table(['대상 월','단위','제품별 P50 합계'], ((m,u,q) for (m,u),q in sorted(totals.items())), limit=12)
            self.page('제품별 수요 전망', '제품과 월이 같은 행에서 중앙 전망과 상위 수요를 비교하세요.')
        self.heading('제품별 · 월별 중앙 전망 (P50)')
        months = sorted({r[1] for r in rows})
        products = defaultdict(dict)
        for product, month, p50, _, _, unit, _ in rows:
            products[product, unit][month] = p50
        for start in range(0, len(months), 4):
            group = months[start:start+4]
            self.table(['제품', '단위', *group], ((p, u, *(values.get(m) for m in group))
                       for (p,u), values in sorted(products.items())), limit=12)
        self.heading('상위 수요와 중앙 전망 차이')
        bands = [(r[0],r[1],r[2],r[3],r[4],r[5],r[4]-r[2]) for r in rows if r[4] is not None and r[2] is not None]
        self.note('단위별로 P90과 P50 간격이 가장 큰 제품·월을 표시합니다.')
        self.table(['제품','월','P50','P80','P90','단위'], (x[:6] for x in leading_per_unit(bands,5,6,2)))
        warnings = [(k,v) for k,v in self.report.checks if k in ('예측 오류','예측 경고','제외 제품','예측 실패')]
        if warnings:
            self.heading('예측 제외 및 경고')
            self.table(['구분','확인 사항'], warnings, [1,4], limit=4)

    def alternatives(self):
        self.table(['계획안','판정','총생산량','단위','확인 항목'],
                   ((*row,self.summary.get(row[0]+' · 확인 항목')) for row in self.rows('대안 비교')), [2,1.1,1.2,.65,2.3])

    def plan(self, compact):
        s = self.summary
        self.page('생산계획 대안 비교', s['계획 기간'])
        self.cards([('결재 상태',s['결재 상태']), ('계획안',len({r[0] for r in self.rows('대안 비교')}))])
        self.alternatives()
        if not compact:
            self.production_chart()
            self.page('구매가 필요한 자재', '각 행은 한 계획안의 한 자재·월입니다. 대안 사이의 부족량은 합산하지 않습니다.')
        self.heading('구매 필요량이 큰 자재')
        shortages = [r for r in self.rows('자재') if r[5] is not None and r[5] > 0]
        self.note(f'구매 필요량이 양수인 {len(shortages)}건 중 단위별 상위 항목입니다.')
        self.table(['대안','자재','월','총소요량','가용량','구매 필요량','단위'],
                   ((PLAN_NAMES.get(r[0],r[0]),*r[1:]) for r in leading_per_unit(shortages,6,5,2 if compact else 4)))
        missing = sum(r[5] is None for r in self.rows('자재'))
        if missing:
            self.note(f'구매 필요량 미산출 {missing}건. 상세보고서에서 자재와 가용량을 확인하세요.')
        if not compact:
            self.page('부하와 제약 검토', '설비·인력 사용량을 같은 자원의 가용 한도와 비교합니다.')
        self.heading('설비·인력 부하')
        loads = [r for r in self.rows('부하와 제약') if r[4] in ('EQUIPMENT_HOURS','WORK_HOURS')]
        ranked = sorted(loads, key=lambda r:(r[8]=='위반',r[8]=='확인 필요',
                        r[5]/r[6] if r[5] is not None and r[6] else Decimal(-1)),reverse=True)
        self.table(['대안','자원','월','사용량','한도','단위','판정'],
                   ((PLAN_NAMES.get(r[0],r[0]),r[3],r[1],r[5],r[6],r[7],r[8]) for r in ranked), limit=3 if compact else 8)
        if not compact:
            self.actions('계획 판정 근거', plan_only=True)

    def changes(self, compact):
        s = self.summary
        self.page('조건 변경 전후 비교', s['변경 계획 기간'])
        verdicts = self.rows('판정 변화')
        self.cards([('판정 변화',f'{sum(a != b for _,a,b,_ in verdicts)} / {len(verdicts)}개 안'),
                    ('변경안 결재',s['변경 결재 상태'])])
        self.table(['변경한 조건','적용값'], ((k.removeprefix('변경 조건 · '),v) for k,v in self.report.summary if k.startswith('변경 조건')))
        self.heading('판정 변화와 변경안 근거')
        self.table(['대안','기준 판정','변경 판정'],
                   ((PLAN_NAMES.get(k,k),a,b) for k,a,b,_ in verdicts))
        by_reason = defaultdict(list)
        for key, _, _, reasons in verdicts:
            for reason in (reasons or '').split(' / '):
                if reason:
                    by_reason[reason].append(PLAN_NAMES.get(key,key))
        if by_reason:
            self.table(['변경안에서 확인할 근거','해당 대안'],
                       ((REASON_HINTS.get(reason,reason),', '.join(plans)) for reason,plans in by_reason.items()),[2,1])
        if not compact:
            self.production_chart(compare=True)
            self.page('생산량과 자원 변화', '각 지표에서 단위별 절대 변화량이 큰 항목을 먼저 표시합니다.')
        resources = {r[2]:r[3] for section in ('부하와 제약','변경 부하와 제약')
                     for r in self.rows(section) if r[3]}
        for title in ('생산량','구매 필요량','설비·인력 부하'):
            self.heading(title+' 변화')
            rows = self.rows(title+' 차이')
            self.table(['대안','대상','월','기준','변경','차이','단위'],
                       ((PLAN_NAMES.get(k,k),resources.get(target,target) if title=='설비·인력 부하' else target,month,a,b,format(d,'+,f'),unit)
                        for k,target,month,unit,a,b,d in leading_per_unit(rows,3,6,1 if compact else 3)),
                       [1,1.9,1.1,1.3,1.3,1.3,.7])
            unknown = sum(r[6] is None for r in rows)
            if unknown:
                self.note(f'양쪽 수치 비교 불가 {unknown}건. 상세보고서의 미산출 항목을 확인하세요.')

    def external(self):
        s = self.summary
        self.page('선택 자재의 금액 영향', f"{s['비교 기간']}  ·  {s['금액 범위']}")
        self.cards([(k,s[k]) for k in ('기준 금액 (원)','변경 금액 (원)','금액 차이 (원)')])
        self.note(f"계산 자재 {s['계산 자재']}  ·  적용 환율(원/USD) {display(s['기준 환율 (원/USD)'])} → {display(s['변경 환율 (원/USD)'])}")
        self.heading('자재별 변화와 산출 범위')
        self.table(['자재','기준 (원)','변경 (원)','차이 (원)','계산 상태'], ((r[0],*r[5:]) for r in self.rows('외부 금액 비교')))
        self.heading('사용자 단가 가정')
        self.table(['자재','단위','기준 단가','통화','변화율 (%)'], self.rows('사용자 가정'))
        self.heading('공식 지표와 관측 시점')
        self.table(['지표','관측일','값','단위','출처'], self.rows('공식 지표'), [2,1.2,1,1,2.8])
        self.heading('수량의 기준이 된 계획')
        self.table(['대안','기준 판정','비교 판정'], [(PLAN_NAMES.get(s['대상 계획안'],s['대상 계획안']),s['비교 기준 판정'],s['비교 변경 판정'])])
        self.note('판정은 선택한 저장 계획의 결과입니다. 단가·환율 가정은 자재 금액 비교에만 사용됩니다.')

    def actions(self, title, plan_only=False):
        self.heading(title)
        # Quantity rows already appear in the shortage summary. Group repeated explanations.
        checks = defaultdict(list)
        for group, message in self.report.checks:
            if plan_only and ' · ' not in group and group!='계획 진단':
                continue
            if ' 구매 필요 ' in message:
                continue
            if group not in checks[message]:
                checks[message].append(group)
        self.table(['저장된 근거 / 확인 사항','해당 항목'], ((msg,', '.join(groups)) for msg,groups in checks.items()),[2.4,2],limit=8)


def summary_pdf(report, kind):
    brief = Brief(report)
    combined = kind == 'combined'
    if combined:
        brief.page('종합 의사결정 요약', f'예측 {brief.summary["예측 기간"]}  ·  계획 {brief.summary["계획 기간"]}')
        cards = [('예측 제품·월', brief.summary['예측 행']), ('기준 계획 결재',brief.summary['결재 상태'])]
        if '금액 차이 (원)' in brief.summary:
            cards.append(('선택 자재 금액 차이 (원)',brief.summary['금액 차이 (원)']))
        brief.cards(cards)
        brief.heading('기준 계획의 실행 가능성')
        brief.alternatives()
        if brief.rows('판정 변화'):
            brief.heading('조건 변경 후')
            brief.table(['대안','기준 판정','변경 판정'], [(PLAN_NAMES.get(k,k),a,b) for k,a,b,_ in brief.rows('판정 변화')])
        brief.production_chart(compare='판정 변화' in brief.sections)
    if kind == 'forecast' or combined:
        brief.forecast(compact=combined)
    if kind == 'base' or combined:
        brief.plan(compact=combined)
    if kind == 'whatif' or (combined and '판정 변화' in brief.sections):
        brief.changes(compact=combined)
    if kind == 'external' or (combined and '외부 금액 비교' in brief.sections):
        brief.external()
    if combined:
        brief.page('확인사항과 후속 업무', '다음 검토에 사용할 근거와 저장 결과의 위치를 확인하세요.')
        brief.actions('확인할 사항')
    brief.note('전체 행, 실행 식별자 및 입력 출처는 같은 선택의 Excel 또는 PDF 상세보고서에서 확인할 수 있습니다.')
    output = BytesIO()
    doc = SimpleDocTemplate(output,pagesize=A4,leftMargin=36,rightMargin=36,topMargin=54,bottomMargin=46,
                            title=report.title+' · 요약')
    def frame(canvas, document):
        canvas.setFont(brief.font,9)
        canvas.setFillColor(colors.HexColor(BLUE))
        canvas.drawString(42,A4[1]-34,'충파모   /   '+report.title+'   ·   요약')
        canvas.setStrokeColor(colors.HexColor('#B8CADD'))
        canvas.line(42,36,A4[0]-42,36)
        canvas.setFillColor(colors.HexColor(MUTED))
        canvas.drawString(42,21,f'기준 {report.as_of}    ·    생성 {report.generated:%Y-%m-%d} UTC')
        canvas.drawRightString(A4[0]-42,21,f'{document.page} 페이지')
    doc.build(brief.story,onFirstPage=frame,onLaterPages=frame)
    return output.getvalue()
