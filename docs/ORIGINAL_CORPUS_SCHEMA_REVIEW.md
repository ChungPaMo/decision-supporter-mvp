# 원본 200개로 검토한 제조 데이터 스키마 적합성

2026-11-29 · 서비스 기준 `02c208b` · 원본 `f874ddeb`. **현행 스키마는 승인된 월수요와 월 생산계획을 연결하는 데 적합하다. 원천 거래의 이력, 창고별 잔고, 현장 실적까지 손실 없이 보존하려면 기록 단위를 더 세분화해야 한다.** 우선 수주·출하와 재고의 기록 단위를 기업과 합의하고, 기존 승인 자료를 만드는 변환과 원천 자료의 보존을 분리하는 것이 타당하다.

## 원본 대조

`verify_midterm_corpus.py`로 원본 파일 200개의 이름과 Git blob을 확인했다. 원본 라벨의 8유형·41템플릿을 사용하고, 기존 표 탐지기로 각 원본의 기준 시트만 읽어 머리글 좌표·폭을 구했다. 각 표의 실제 열 순서에 기존 연구의 템플릿별 역할표를 적용해 아래 집계를 재현했다. 숫자는 **물리 열의 출현 횟수**다. 예컨대 서로 다른 주차의 같은 지표가 여러 번 집계된다. 최신 main에 추가된 별도 inbox는 제외했다. 신규 자료 생성, 모델 실행, DB 접속 없이 마이그레이션·승인 계약·엔진 소스를 대조했다. 실DB의 개별 설치 상태나 기업의 업무 정의를 인증하는 검사는 아니다. [원본 검증](../scripts/verify_midterm_corpus.py) · [역할 판정](../scripts/mapping_classifier_corpus.py) · [기존 판정 근거](MAPPING_CLASSIFIER_CORPUS_20261125.md)

| 유형 (각 25파일) | 표 | 열 | 직접 | 변환 | 비매핑 | 업무 확인 |
|---|---:|---:|---:|---:|---:|---:|
| BOM |91|761|269|211|238|43|
| ERP |25|211|14|28|169|0|
| MPS |94|969|0|0|969|0|
| MRP |91|827|0|0|827|0|
| RCCP |25|152|0|0|152|0|
| CRP |46|332|0|0|332|0|
| MES |25|210|0|0|210|0|
| 미분류 |25|143|0|0|143|0|
| 합계 |422|3,605|283|239|3,040|43|

- **직접 283**은 평면 BOM 9×3, 국내 BOM 39×4, SAP BOM 43×2, 재고 7×2다. 개별 값의 의미 일치만 판정했다. 같은 행의 버전·기준일·단위·마스터 참조가 없으면 승인할 수 없다.
- **변환 239**는 SAP 레벨·위치·품목범주·구성량 43×4, 국내 BOM 손실률 39, ERP 혼합 마스터 3×4, 수주 3×3, 국내 기말재고 3, 예약재고 4다. 분할·단위·집계가 주된 이유다. 특히 SAP 레벨은 부모를 찾는 단서이며 그 값 자체를 부품 코드로 저장하면 안 된다.
- **비매핑 3,040** 중 2,280열은 MPS·MRP·RCCP·CRP, 210열은 MES다. 기존 판정은 표준 등록 대상으로의 직접 대응을 물었다. 예컨대 RCCP 가용시간은 조건부로 기존 예산에 들어가고, MES 양품수량에는 별도 실적 저장소가 필요하며, 부하율은 재계산할 수 있다. 나머지는 BOM 238, ERP 169, 미분류 143열이다. 세 경우를 일괄 확장하면 계획값이 실적으로 섞이거나 같은 수량이 중복된다. 정확한 확장 대상 열 수는 기업의 보존 목적·지표 정의에 따라 달라진다.
- **업무 확인 43**은 SAP 43표에 반복되는 비어 있는 `Asm` 한 역할이다. 스키마에 불리언을 추가해도 원본이 빈 이유나 조립품 여부는 확정되지 않는다. 반대로 이 43개 외에도 수주 상태, 스냅샷 시점 등 **행 승인**에 필요한 기업 확인 사항이 있다.

## 업무별 결정표

P1은 현재 예측·계획 입력의 의미를 결정하는 항목, P2는 외부 계획과 실적 비교·추적이 도입될 때 필요한 항목, P3은 별도 업무 요구가 있을 때 검토할 항목이다. 확장 열은 원천 의미까지 보존하려는 경우의 제안이다.

| 원본 업무와 실제 열 | 현재 DB 대응 | 현재 수용 | 필요한 변환·기업 확인 | DB 확장과 이유 | 백엔드 / UI / 엔진 영향 | 순위 |
|---|---|---|---|---|---|---|
| 평면·국내 BOM. Upper-part-id, Lower-part-id, Quantity, 품목번호, 소요량, LOSS율(%) | bom_header.product_id, base_qty, bom_version, valid_from; bom_line.line_no, component_material_id 또는 component_product_id, qty_per, unit, scrap_rate | 구성관계·버전 조건부 가능 | 상위 표제 정보를 행에 연결하고 정수 %를 비율로 변환. 기준량·효력·승인 상태·구성품 종류 확인 | 기존 헤더/라인 재사용. 부품 설명·규격은 마스터와 대조. 비고·단가는 계획 필수 필드에서 제외 | 백엔드에서 버전/FK 검증, UI에서 헤더 일괄 확인, 엔진은 기준량·손실률 사용 | P1 |
| SAP 계층 BOM. Level, Item, ICt, Component number, Comp. Qty (CUn), Un, Asm | 부모 조립품별 bom_header와 자식별 bom_line, 제품 구성품 FK | 관계 저장 가능. 다단계 계획은 미지원 | 레벨로 부모 복원, 부모 내 위치 정규화. ICt 사전·중간 조립 기준량·빈 Asm·단위 확인 | 계층 깊이 열 추가 불필요. 기존 제품→제품 관계로 보존. 원본 경로·변환 근거는 배치에 연결 | UI에 부모별 검토. 엔진은 BOM_MULTILEVEL_UNSUPPORTED 반환. 도입 시 순환·버전·단위별 재귀 전개 검증 필요 | P1 |
| ERP 재고. Part, Physical inventory, Reserved stock, 창고, 기초·입고·출고·재고수량 | inventory.(item_type,item_id,as_of_date), on_hand_qty, allocated_qty, unit | 품목·기준일 합계만 가능 | 기초+입고−출고 대조, 기준일·창고 중복 범위·현장재고 포함 여부·예약 정의 확인 | 창고별 물량 보존 시 위치별 스냅샷 필요. 입출고가 기간합인 양식으로 개별 이동 거래를 복원할 수 없음 | 백엔드 위치별 중복 검사, UI 기준일·합산 범위, 엔진에는 승인된 품목 합계 한 번 전달 | P1 |
| ERP 혼합 마스터. 품번, 품명, 계정구분, 재고단위, 안전재고량 | product/product_id, material/material_id, 각 base_unit·safety_stock_qty | 마스터 분리 후 가능 | 계정구분→제품/자재, 단위 사전, 중복 코드·상이한 품명 확인. 조달방식과 품목 유형을 구분 | 핵심 마스터 확장 불필요. 규격·조달방식은 식별 또는 조달계획 요건 확정 시 별도 속성 | 백엔드 참조 검증, UI 충돌 검토, 엔진 기존 마스터 사용 | P1 |
| ERP 수주. 수주번호, 수주일자, 품번, 수량, 납기일, 거래처, 금액 | sales_order.order_id(단일 PK), product_id, order_qty, order_date, due_date, status, unit; monthly_demand.(product_id,period), demand_qty | 단일 주문 구조 일부 대응. sales_order는 배치 등록 대상 밖. 승인 월수요는 기존 변환 경로 | 주문/출하/반품 기준, 행 식별, 취소·상태, 단위와 기준일 확인. 원본 3표에 확정 판매를 입증할 정보 부족 | 주문 헤더·라인과 출하/반품 사건을 구분할 때 확장. 월합계만 보존하면 다품목 주문·부분 출하·이력 소실 | 백엔드 거래 중복·취소 추적, UI 집계 정책/원천행 확인, 예측에는 선택한 사실만 제품·월별로 1회 전달 | P1 |
| ERP 발주·MRP 입고. 발주번호, 수량, 진행, 납기일, Open order quantity | scheduled_receipt_revision.po_id, po_line_id, revision, material_id, ordered_qty, received_qty, expected_date, effective_date, status | 식별된 입고 예정 개정만 가능 | 발주일·유효일 구분, 부분입고·상태·행키 확인. 합산 기발주량을 신규 예정 입고로 넣으면 중복 | 현재 계획용 예정량에는 기존 계약 사용. 구매 단가·결제·거래 이력 보존은 별도 구매 업무 | UI 미수량·개정 확인, 백엔드 승인 원장, 엔진 확정된 잔여 입고만 사용 | P1 |
| MPS. Week/WK 0…, 지표명, Schedule Date, Daily Quantity, 요일별 수량 | plan_execution, plan_candidate는 자체 실행 결과. demand_forecast는 예측 결과 | 외부 일정 직접 등록 불가 | 지표×기간으로 펼치고 연도·주차 기준, 품목·단위·버전·동결 여부 확인 | 외부 계획을 비교해야 하면 외부 계획 버전과 품목·기간·지표별 수량 보존. 화면 합계는 계산 | 백엔드 출처 분리, UI 외부 기준안 비교, 엔진 고정계획으로 사용하려면 별도 제약 계약 | P2 |
| MRP. 총/순소요량, 현 보유재고, 기발주주문량, Receipt/Reqmt, Available qty, Exception | plan_material_requirement는 자체 계획 소요 결과. inventory 및 scheduled_receipt_revision은 승인 입력 | 계산 결과 직접 등록 불가. 원천 식별 가능한 재고·입고만 조건부 | 기초실재고와 예상잔고, 부호, 계획일·재조정일, 기간축 구분 | 기준 계획 비교가 필요하면 외부 계획 버전에 품목·기간·지표·참조 문서 저장. 재계산 가능한 순소요량은 운영 재고에 중복 보관할 필요 없음 | UI 출처·비교, 백엔드 재고/입고 중복 방지, 엔진 자기 결과의 입력 재사용 방지 | P2 |
| RCCP·CRP 능력. Week, Required Hours, Available Hours, CapLoad, RemAvailCap, 설비별 월 | production_resource.resource_id,time_basis; production_hours_budget.period,regular_hours,overtime_hours_limit | 승인할 가용 예산만 조건부 가능. 필요시간은 부하 | 주→월 경계, 설비 식별, 인시/기계시, 정상·잔업 구분 확인. 부하율 합산 금지 | 월 총량이면 현 구조. 교대·휴일·주별 상한까지 보존하려면 자원별 기간 캘린더 | 백엔드 기간 합산, UI 시간 기준 확인, 엔진은 월별 자원예산 적용. 세부 일정 제약은 별도 | P1 |
| RCCP 자원명세·CRP 오더. Op Seq, Res, Basis, Usage Qty, Setup reqmts, Proc. reqmts, 시작·종료 | production_routing_step.operation_id; production_routing_resource_requirement.reference_qty,run_time,setup_time,time_unit,time_basis | 표준 공정만 조건부. 특정 오더의 공수·일시는 별도 사실 | 제품/공정/버전 연결, 기준수량당 시간과 오더 총공수 구별. 셋업 적용 횟수 확인 | 표준은 재사용. 작업지시 단위 일정 보존은 오더·공정별 일정 필요 | UI 표준/오더 선택, 백엔드 검증, 엔진 임의의 실적·부하를 표준 소요시간으로 사용하지 않음 | P1 표준 / P2 오더 |
| MES 실적·품질. Order, Activity, Work center, Yield, Scrap, Posting date, 정품·불량수량, 정지시간, OEE | production_resource 및 product로 식별 가능. 실적 사건 테이블 없음 | 품목/설비 참조만 가능 | 작업지시·공정·일시·단위, 양품/투입/재작업, 정지 사유·교대 확인. 일보·주보 중복 제외 | 작업실적과 자원 가동/정지 구간을 독립 보존. 분모가 있는 경우 불량률·OEE는 재계산. 월 불량사유는 사건으로 역추정 불가 | 백엔드 실행 실적 승인, UI 계획 대비 실적, 엔진은 추후 검증한 실적만 다음 계획에 활용 | P2 |
| ERP 거래처·가격·BOM 부가정보. Address, Contact person, Credit line, 거래처별 단가·통화·효력, 원산지·비고 | 거래 식별 일부. 거래처별 가격·신용 조건을 표현하는 계획 테이블 없음 | 현재 계획 범위 밖 | 단가의 통화·거래처·유효기간 확인. 설명은 원본 참조 | 원가·구매 비교를 도입할 때만 거래처/가격 이력 검토. 연락처·신용한도는 현 계획에 불필요 | 현 예측·계획 영향 없음. 별도 권한·화면 필요 | P3 |
| 미분류. 인사·근태·연락망·차량·설문·교육·회의·안전·에너지·소모품 | 현 계획 승인 대상 없음 | 목적 외 | 근태의 개인 초과근무를 설비 잔업능력으로 전환할 근거 없음 | 현 목적상 개인·행정 정보를 구조화할 필요 없음. 에너지 제약을 도입할 때만 설비·기간·단위 확인 | 분류 결과와 제외 사유만 UI에서 유지 | P3 |

## 계약과 엔진의 경계

- 배치 생성 계약은 monthly_demand, product, material, bom, inventory, capacity, routing, scheduled_receipt를 받는다. 선택한 표와 사용자 수정값을 검증하고 승인해야 업무 테이블에 기록된다. DB에 테이블이 있어도 해당 계약에 포함되는지 별도로 봐야 한다. 최신 판매 모으기 API는 원장·제품 CSV를 반환한다. 이 API 자체는 저장하거나 월합산하지 않는다. [배치 계약](../backend/app/batches/schemas.py) · [판매 수집](../backend/app/api/sales_collect.py) · [판매 변환](../backend/app/ingest/transformation.py) · [공개 API](../contracts/openapi.json)
- 예측은 승인된 월수요 뷰에서 기준월까지 제품·기간·수량·단위·출처를 읽는다. 계획은 저장 예측과 같은 데이터셋의 승인 제품·자재·활성 BOM·재고·능력·라우팅 및 적용되는 예정입고를 모은다. What-if는 저장 스냅샷을 사용한다. 외부 MPS·MRP·MES를 이 스냅샷에 바로 더하면 예정량·실적·제약이 혼합된다. [예측 조회](../backend/app/forecast/runs.py) · [계획 입력](../backend/app/integrations/planning.py) · [엔진 어댑터](../modules/planning_engine/engine/adapter.py) · [다단계 처리 경계](../modules/planning_engine/engine/planning_core.py)
- 물리 구조는 ORM과 후속 마이그레이션을 함께 대조했다. 수량·시간·단위·기간, 배치 출처, 승인 및 데이터셋 격리를 향후 확장에도 적용한다. 신규 원천 사실에는 데이터셋 안에서 중복을 구별할 업무키, 개정 및 원본 행 참조를 두고, 기존 월별 계약에는 승인·집계된 결과만 제공하는 방안을 제안한다. 이렇게 하면 기존 예측·계획 E2E를 유지하면서 원천 이력으로 집계 결과를 설명할 수 있다. [핵심 테이블](../backend/app/models.py) · [능력·라우팅](../backend/migrations/versions/0006_capacity_routing.py) · [계획 이력](../backend/migrations/versions/0007_plan_execution.py) · [입고 계약](../contracts/interfaces/receipts.py)

## 템플릿별 원본 확인 위치

아래 머리글은 각 템플릿의 대표 원본 한 표에서 읽었다. 표·열 수는 해당 템플릿 전체 합계다. 동일 템플릿의 기간 폭과 표기는 원본마다 달라질 수 있다.

| 유형 / 템플릿 | 표 / 열 | 대표 파일 · 시트 · 헤더 행 | 원본 머리글 |
|---|---:|---|---|
| BOM / bom_kr_form | 39 / 390 | 수정본.xlsx · 1월 · 7 | No · 품목번호 · 자재명 · 규 격 · 단 위 · 소요량 · LOSS율(%) · 원산지 · 단 가 · 비 고 |
| BOM / bom_sap_multilevel | 43 / 344 | BOM_2027-01.xlsx · Report · 4 | Level · Item · ICt · Component number · Object description · Comp. Qty (CUn) · Un · Asm |
| BOM / bom_structure_table | 9 / 27 | 최종 (99).xlsx · 1월 · 3 | Upper-part-id · Lower-part-id · Quantity |
| CRP / crp_kr_form | 8 / 80 | 수정본 (14).xlsx · Sheet1 · 7 | 순번 · 공정 · 제조오더 · 품번 · 공정번호 · 셋업(h) · 작업(h) · 소요공수 · 시작일 · 종료일 |
| CRP / crp_sap_cm01 | 30 / 180 | CRP 최종.xlsx · Data · 5 | Week · Requirements · AvailCap. · CapLoad · RemAvailCap · Unit |
| CRP / crp_sap_details | 8 / 72 | 자료.xlsx · 조회결과 · 5 | Category · Order · Material · Operation · Setup reqmts · Proc. reqmts · Earl. start · Latest finish · Unit |
| ERP / erp_customer_kurbel | 3 / 18 | 검토.xlsx · 1월 · 1 | Customer number · Customer name · Address · Contact person · Customer rating · Credit line |
| ERP / erp_kr_item | 3 / 27 | 첨부 (87).xlsx · 1월 · 7 | No · 품번 · 품명 · 규격 · 계정구분 · 재고단위 · 조달구분 · 안전재고량 · 사용여부 |
| ERP / erp_kr_po | 3 / 36 | 첨부.xlsx · 1월 · 5 | No · 발주일자 · 발주번호 · 거래처 · 품번 · 품명 · 단위 · 수량 · 단가 · 금액 · 납기일 · 진행 |
| ERP / erp_kr_price | 3 / 21 | Book1 (50).xlsx · Report · 6 | No · 품번 · 거래처 · 단가 · 통화 · 적용시작일 · 적용종료일 |
| ERP / erp_kr_sales | 3 / 33 | data.xlsx · Report · 5 | No · 수주일자 · 수주번호 · 거래처 · 품번 · 품명 · 수량 · 단가 · 공급가액 · 부가세 · 납기일 |
| ERP / erp_kr_stock | 3 / 27 | download (25).xlsx · 조회결과 · 6 | No · 창고 · 품번 · 품명 · 단위 · 기초수량 · 입고수량 · 출고수량 · 재고수량 |
| ERP / erp_stock_kurbel | 4 / 28 | 검토 (69).xlsx · Report · 2 | Part · Physical inventory · Shop-floor stock · Reserved stock · Open order quantity · Reorder level · Safety stock |
| ERP / erp_supplier_kurbel | 3 / 21 | Sheet (42).xlsx · 1월 · 2 | Supplier number · Supplier name · Address · Contact person · Payment data · Supplier rating · Liability limit |
| 미분류 / etc_attendance | 3 / 18 | 자료 (32).xlsx · raw · 5 | 근무일 · 사번 · 성명 · 출근 · 퇴근 · 연장근로(h) |
| 미분류 / etc_contacts | 2 / 10 | Book1 (20).xlsx · 1월 · 2 | 부서 · 성명 · 휴대전화 · 내선 · 비상시 역할 |
| 미분류 / etc_energy | 2 / 10 | 자료(1월).xlsx · Data · 6 | 월 · 에너지원 · 사용량 · 단위 · 요금(원) |
| 미분류 / etc_hr | 3 / 18 | 보고 (26).xlsx · Data · 5 | 사번 · 성명 · 부서 · 직급 · 입사일 · 재직상태 |
| 미분류 / etc_minutes | 3 / 15 | 대장(1월).xlsx · raw · 7 | 번호 · 안건 · 결정사항 · 담당 · 기한 |
| 미분류 / etc_safety | 2 / 12 | export (82).xlsx · 1월 · 1 | 점검일 · 점검구역 · 점검항목 · 결과 · 점검자 · 조치사항 |
| 미분류 / etc_supplies | 2 / 12 | 대장.xlsx · 1월 · 6 | 신청일 · 신청자 · 물품명 · 개수 · 용도 · 승인 |
| 미분류 / etc_survey | 3 / 18 | 대장_v2.xlsx · raw · 7 | 응답번호 · 연령대 · 성별 · 만족도 · 재구매의향 · 의견 |
| 미분류 / etc_training | 3 / 18 | data (24).xlsx · Report · 2 | 과정명 · 교육일 · 강사 · 대상 · 시간(h) · 장소 |
| 미분류 / etc_vehicle | 2 / 12 | 자료(1월) (38).xlsx · Data · 1 | 운행일 · 차량번호 · 운전자 · 목적지 · 주행거리(km) · 주유량(L) |
| MES / mes_kr_daily_log | 5 / 45 | 최종.xlsx · raw · 6 | 작업시간 · 품명 · 규격 · 수량 · 공정명 · 작업자 · 품질공정검사 · 검사내용 · 결과 |
| MES / mes_kr_defects | 5 / 35 | 최종 (66).xlsx · Data · 6 | 월 · 생산량 · 불량수량 · 불량율 · 제품명 · 불량사유 · 개선대책 |
| MES / mes_kr_weekly_status | 5 / 40 | 자료 (95).xlsx · Data · 7 | 순번 · 주간 · 작업인원 · 정품수량 · 불량수량 · 불량률 · 불량원인 · 책임자 |
| MES / mes_oee | 5 / 45 | 가동현황 최종.xlsx · Sheet1 · 7 | 설비코드 · 설비명 · 부하시간 · 가동시간 · 정지시간 · 시간가동률 · 성능가동률 · 양품률 · 설비종합효율 |
| MES / mes_sap_confirmations | 5 / 45 | Book1 (9).xlsx · 조회결과 · 3 | Order · Activity · Material · Work center · Yield · Scrap · Unit · Posting date · Entered by |
| MPS / mps_cpim | 39 / 351 | 새 Microsoft Excel 워크시트 (93).xlsx · Report · 4 | Week · 1 · 2 · 3 · 4 · 5 · 6 · 7 · 8 |
| MPS / mps_kr_weekly | 6 / 72 | MPS_2027-01.xlsx · Report · 7 | No · 품번 · 품명 · 단위 · 01/04 · 01/05 · 01/06 · 01/07 · 01/08 · 01/09 · 계 · 비고 |
| MPS / mps_oracle_entries | 6 / 30 | Book1.xlsx · 1월 · 4 | Item · Schedule Date · Rate End Date · Quantity · Daily Quantity |
| MPS / mps_wikiversity | 43 / 516 | 검토 (6).xlsx · 조회결과 · 3 | Safety stock: 20 · WK 0 · WK 1 · WK 2 · WK 3 · WK 4 · WK 5 · WK 6 · WK 7 · WK 8 · WK 9 · WK 10 |
| MRP / mrp_kr_form | 8 / 96 | 검토 (32).xlsx · raw · 8 | No · 품목번호 · 품목명 · 단 위 · 총 소요량 · 현 보유재고 · 안전재고 · 재고 할당량 · 기발주주문량 · 순 소요량 · 리드타임 · 발주량 |
| MRP / mrp_sap_md04 | 8 / 56 | 자재소요_v2.xlsx · Report · 3 | Date · MRP element · MRP element data · Rescheduling date · Exception · Receipt/Reqmt · Available qty |
| MRP / mrp_textbook_records | 75 / 675 | 보고.xlsx · Report · 3 | Period · 1 · 2 · 3 · 4 · 5 · 6 · 7 · 8 |
| RCCP / rccp_kr_form | 5 / 37 | 설비부하검토(1월).xlsx · Data · 6 | 설비 · 구분 · 1월 · 2월 · 3월 |
| RCCP / rccp_oracle_bill_of_resources | 5 / 50 | Sheet.xlsx · Data · 2 | Item · Op Seq · Dept · Res · Set Back Days · Reqd Hrs · Usage Qty · Basis · Total Hrs · Source Item |
| RCCP / rccp_oracle_bucketed | 5 / 20 | RCCP 최종.xlsx · Data · 2 | Week Start Date · Department · Resource · Required Hours |
| RCCP / rccp_oracle_load_ratio | 5 / 20 | download.xlsx · Sheet1 · 3 | Week Start Date · Required Hours · Available Hours · Load Ratio |
| RCCP / rccp_oracle_required_hours | 5 / 25 | RCCP(1월).xlsx · Sheet1 · 4 | Item · Master Schedule Date · Master Schedule Qty · Required Hours · Required Date |
