from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Response
from sqlalchemy import text

from app.api.datasets import call
from app.api.plan_executions import Service
from app.exports.brief import summary_pdf
from app.exports.report import Selection, load_report
from app.exports.report_files import excel, pdf
from app.exports.xlsx import MEDIA_TYPE, MAX_ROWS

router = APIRouter(prefix='/reports', tags=['stored-reports'])


@router.get('/comparisons')
def comparisons(base_id: UUID, svc: Service) -> list[dict[str,str | None]]:
    def fetch():
        with svc.database.connect() as conn:
            rows = conn.execute(text("""SELECT id,created_at,snapshot->'conditions'->>'child_id' AS child,
                snapshot->'conditions'->>'plan_id' AS candidate FROM public.external_scenario
                WHERE dataset_id=:d AND base_id=:b ORDER BY created_at DESC,id"""),
                {'d':svc.database.dataset_id,'b':base_id}).mappings()
            return [dict(id=str(x['id']), created_at=x['created_at'].isoformat(), child=x['child'], candidate=x['candidate']) for x in rows]
    return call(fetch)


@router.post('/{file_format}', response_class=Response, summary='저장 실행 결과보고서 다운로드',
             responses={200:{'content':{t:{'schema':{'type':'string','format':'binary'}} for t in (MEDIA_TYPE,'application/pdf')}}})
def download(file_format: Literal['xlsx','pdf','summary-pdf'], selection: Selection, svc: Service):
    report = call(lambda:load_report(selection,svc))
    if sum(len(s.rows) for s in report.sections)>MAX_ROWS:
        raise HTTPException(413,'출력 범위가 큽니다. 개별 보고서를 선택하세요.')
    try:
        if file_format == 'summary-pdf':
            data = summary_pdf(report, selection.kind)
        else:
            data = excel(report) if file_format == 'xlsx' else pdf(report)
    except FileNotFoundError as exc:
        raise HTTPException(503,'한글 PDF 글꼴 설정을 확인하세요.') from exc
    suffix = 'summary.pdf' if file_format == 'summary-pdf' else file_format
    return Response(content=data, media_type=MEDIA_TYPE if file_format=='xlsx' else 'application/pdf',
                    headers={'Content-Disposition':f'attachment; filename="chungpamo-{selection.kind}-{selection.id}.{suffix}"',
                             'Cache-Control':'no-store','X-Content-Type-Options':'nosniff'})
