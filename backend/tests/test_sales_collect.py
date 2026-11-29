"""POST /classifications/sales-ledger: 여러 엑셀에서 판매 자료를 골라 표준 원장 CSV로 돌려준다 (저장 없음, DB 없음, 합산 없음)."""
import io

from fastapi.testclient import TestClient
from openpyxl import Workbook

from app.ingest.transformation import transform_complete
from app.main import app
from contracts.interfaces.ingestion import SalesTransformPolicy


def xlsx(rows):
    wb = Workbook()
    for row in rows:
        wb.active.append(row)
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


SALES = [['판매현황'], [], ['전표일자', '전표번호', '상품코드', '주문수량', '단위', '거래구분'],
         ['2026-01-03', 'SO-1', 'CP-A', 10, '팩', '정상'], ['2026-01-03', 'SO-1', 'CP-B', 4, '팩', '취소'], ['2026-02-09', 'RT-1', 'CP-A', -2, '팩', '반품']]
PRODUCTS = [['품목코드', '품목명', '기준단위', '제품유형', '안전재고'], ['CP-A', '화장지 A', 'EA', '완제품', 100], ['CP-B', '화장지 B', 'EA', '완제품', 50]]


def test_sales_files_come_back_as_ledgers_the_existing_transform_accepts():
    original = xlsx(SALES)
    files = [('files', ('1월.xlsx', original)), ('files', ('1월 - 복사본.xlsx', original)), ('files', ('제품.xlsx', xlsx(PRODUCTS))),
             ('files', ('broken.xlsx', b'not an excel file')), ('files', ('memo.txt', b'hello'))]
    with TestClient(app) as client:
        response = client.post('/classifications/sales-ledger', files=files)
    assert response.status_code == 200
    body = response.json()
    assert body['module_version'].startswith('collect-')
    assert {item['file']: item['kind'] for item in body['files']} == {'1월.xlsx': '판매 자료', '1월 - 복사본.xlsx': '판매 자료 사본', '제품.xlsx': '제품 목록',
                                                                    'broken.xlsx': '읽지 못함', 'memo.txt': '읽지 못함'}
    assert body['summary']['sales_rows'] == 3 and body['summary']['products'] == 2 and len(body['ledgers']) == 1
    assert body['products']['content'].splitlines()[0] == '제품코드,제품명,단위,제품유형,안전재고'
    # 돌려준 원장은 기존 판매 변환이 기본 정책 그대로 받아야 한다.
    ledger = body['ledgers'][0]
    reply = transform_complete([(ledger['filename'], ledger['content'].encode('utf-8'))], SalesTransformPolicy(dataset_id='TEST-COLLECT', user_confirmed=True))
    assert reply.status == 'TRANSFORMED_PREVIEW' and reply.issues_total == 0
    assert [(r.product_id, r.period, r.demand_qty) for r in reply.records] == [('CP-A', '2026-01', '10')]
    assert reply.counts['cancelled_excluded'] == 1 and reply.counts['returns_separate'] == 1


def test_too_many_files_are_rejected():
    with TestClient(app) as client:
        response = client.post('/classifications/sales-ledger', files=[('files', (f'{i}.txt', b'x')) for i in range(301)])
    assert response.status_code == 422 and response.json()['detail']['code'] == 'REQUEST_INVALID'
