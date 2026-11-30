# 충파모 E2E · 자료 등록부터 What-if까지

## 신규 BOM 등록과 별도 시뮬레이션 · 2026-11-30

기존 두 탭에서 원본 200개를 분류·매칭하고 검증된 원천 표를 승인한다. 원본 정답 비교를 마친 뒤 기존 보완 마스터와 판매 원장을 같은 작업에 추가해 승인과 예측을 마친다. 아래 단계는 원본 보류 BOM에 신규 등록 정책을 적용하는 흐름이다. [신규 등록 정책과 성능 지표](WORKBOOK_SCHEMA_FIRST_IMPORT_20261130.md)

1. **DB 매칭 → 저장된 원천의 업무 정보 확인 → 우리 시스템의 신규 BOM으로 등록**을 선택한다. **이 정책으로 BOM 표 모두 선택**을 누르고 대상 조직, 사업장, 적용일을 한 번 입력한다. **신규 등록 미리보기**에서 91표 중 2표의 내부 개정과 각 5행, 나머지 예외 89표의 사유를 확인한다.

   ![공통 정책 입력](assets/schema-first-bom-20261130/18-schema-first-preview.png)
   ![신규 BOM 두 표와 예외 목록](assets/schema-first-bom-20261130/22-schema-first-results.png)

2. 같은 미리보기의 **시뮬레이션에서만 사용**을 열고 두 후보 중 한 표와 해당 작업의 저장 수요예측을 선택한다. 적용 가정을 확인한 뒤 **BOM 시뮬레이션 계산 → 시뮬레이션 What-if 계산**을 실행한다. 가정, 원본 좌표, 기준 및 변경 결과는 JSON으로 저장할 수 있다.

   ![같은 예측을 사용한 별도 BOM 시뮬레이션과 What-if](assets/schema-first-bom-20261130/19-schema-first-simulation.png)

3. **확인 후 신규 BOM 초안 만들기**를 누르고 정책을 확인한다. 등록·승인 내역에 초안 두 배치가 표시된다. 유효한 원본 수량을 반영한 초안이며 이 시점에는 승인 업무 테이블의 BOM 수가 그대로다.

   ![공통 정책으로 신규 BOM 두 초안 생성](assets/schema-first-bom-20261130/20-schema-first-drafts.png)

4. **등록·승인 내역과 추가 자료**에서 두 배치를 각각 승인한다. 두 BOM은 서로 다른 신규 내부 번호·개정으로 보존되며 기본 비활성이다. 기존 활성 BOM과 운영 계획 이력은 그대로 유지된다.

   ![신규 배치를 명시적으로 승인한 화면](assets/schema-first-bom-20261130/21-schema-first-approved.png)


## 신규 등록 이전 main 실행 · 2026-11-30

실제 Edge·FastAPI·Vite·격리 PostgreSQL 16.6에서 `f874ddeb` 원본 XLSX 200개를 먼저 검증했다. 전체 변환·검증 완료 377건, 사용자 확인 119건, 등록 제외 94건이다. 부분 처리 CRP 8건의 정상 행을 포함해 원천 385배치를 명시 승인했다. PostgreSQL에서 원본 좌표와 값 7,444행이 동결 정답과 일치했다. [지표와 보류 근거](WORKBOOK_MAIN_RELEASE_20261130.md)

1. **자료 넣기 → 문서 분류**에 원본 200개를 올리고 **200개 분류하기**를 누른다. BOM·MPS·MRP·RCCP·CRP·MES·ERP·미분류가 각각 25개 표시된다.

   ![원본 200개 문서 분류](assets/main-workbook-e2e-20261130/01-document-classification.png)

2. **매핑 진행하기**를 누른다. **DB 매칭** 탭은 파일별 표 탐지·매핑·변환·검증 진행 상태를 표시한다. 새로고침 이후 동일 작업이 이어지는지 확인한다.

   ![매칭 작업 진행률](assets/main-workbook-e2e-20261130/02-matching-progress.png)
   ![원본 판정과 확인 대상](assets/main-workbook-e2e-20261130/03-default-review-results.png)

3. **사용자 확인 필요**에서 BOM을 열고 구성품 열을 수동 지정해 다시 검증한다. 원본과 연결한 열, 남은 승인 근거를 확인한다.

   ![BOM 수동 매핑과 검증](assets/main-workbook-e2e-20261130/04-manual-review.png)

4. **매칭 완료 자료 등록·승인**을 누르고 명시적으로 확인한다. 원천 배치 385건이 저장된다. 저장된 BOM 2표는 **적용 범위 미리보기 → 확인 후 초안 재검증**으로 한 번에 다시 검증한다. 정식 승인 근거가 부족한 두 초안은 보류된다. 원본 전용 작업의 승인 월수요는 0행으로, 이때 예측·계획은 실행할 수 없다.

   ![원천 배치 등록과 승인](assets/main-workbook-e2e-20261130/06-registered-approved.png)
   ![저장 BOM 범위 일괄 재검증과 보류 상세](assets/main-workbook-e2e-20261130/17-stored-source-bulk-preview.png)
   ![원본 전용 승인 월수요 부족](assets/main-workbook-e2e-20261130/07-forecast-input-missing.png)

5. 같은 작업의 **문서 분류**에서 [기존 보완 자료](../contracts/examples/ingestion_e2e_source_manifest.json) 중 제품·자재, BOM·재고·능력·라우팅 CSV 8개를 순서대로 업로드한다. **등록·승인 내역과 추가 자료**에서 각 파일을 등록해 승인한다. 원본 성능의 590건과 별도로 집계한다.

   ![같은 작업에서 별도 보완 기준정보 8개 승인](assets/main-workbook-e2e-20261130/09-support-approved.png)

6. **판매 원장으로 월별 수요 만들기**에서 기존 `판매현황_2022.csv`부터 `판매현황_2026.csv`까지 업로드한다. **정책 확인 → 변환 미리보기 → 변환 이력 저장 · 배치 생성 → 배치 검토 → 승인**으로 원장 86,214행에서 월수요 498행을 생성한다. `05_monthly_demand.csv`는 498행의 비교 정답으로 사용했다.

   ![판매 원장 변환 미리보기](assets/main-workbook-e2e-20261130/10-sales-transform.png)
   ![변환한 월수요 498행 승인](assets/main-workbook-e2e-20261130/11-demand-approved.png)

7. **수요 예측**에서 기준일 `2026-12-31`과 3개월을 선택하고 실행한다. 결과 27행을 확인하고 **이 예측으로 계획 세우기 → 미리보기 → 계획 계산하기** 순서로 실제 BASE 3안을 확인해 저장한다.

   ![실제 수요예측 결과 27행](assets/main-workbook-e2e-20261130/12-forecast.png)
   ![실제 계획 엔진 BASE 3안](assets/main-workbook-e2e-20261130/13-plan-comparison.png)

8. 수요를 **×1.20**으로 조정해 **이 조건으로 다시 계산 → 바꾼 결과 저장 → 기록에서 보기**를 실행한다. 기준 계획과 What-if 사이의 부모 관계를 확인한다. BASE는 기준형 확인 필요와 두 안 실행 불가, 수요 증가 What-if는 세 안 모두 실행 불가였다. 엔진은 해당 판정과 부족량을 표시하고 실행 이력에 보존했다. **결과 비우기** 후에도 승인 배치는 조회된다.

   ![What-if 결과](assets/main-workbook-e2e-20261130/14-what-if.png)
   ![저장 계획 이력과 승인 입력](assets/main-workbook-e2e-20261130/15-plan-history.png)
   ![명시적 작업 화면 초기화](assets/main-workbook-e2e-20261130/16-explicit-reset.png)

[재현 실행](../RUN_GUIDE.md#원본-200개-브라우저-검증) · [실행 집계](WORKBOOK_MAIN_RELEASE_RESULTS_20261130.json)


## 이전 보조 PC의 원본·보완 자료 실행

1. **자료 넣기 → 문서 분류**에서 원본 XLSX 200개를 업로드한 뒤 분류한다. **매핑 진행하기**를 누르면 **DB 매칭** 탭에서 표 탐지·열 추천·변환·검증이 실행된다. 진행 중 다른 탭으로 이동하거나 새로고침하면 결과가 이어진다.
2. **사용자 확인 필요**에서 시트·표 범위, 원본 열, 추천 필드와 보류 사유를 확인한다. BOM 구성품 코드를 수동 지정하면 서버가 다시 검증한다. 승인 개정과 효력일이 없는 범위는 확인 대상으로 유지한다.
3. 같은 작업의 **문서 분류**에서 [기존 보완 자료](../contracts/examples/ingestion_e2e_source_manifest.json)를 추가한다. **등록·승인 내역과 추가 자료**에서 `01_products.csv`, `02_materials.csv`를 먼저 각각 등록·승인한다. 이어 `03_bom.csv`, `04_inventory.csv`, `06_capacity_resources.csv`, `07_capacity_quantity_limits.csv`, `08_capacity_hours_budgets.csv`, `09_routing_steps.csv`를 의존 순서대로 등록·승인한다. 원본과 보완 마스터의 동일 코드에 값 차이가 있을 때는 승인 순서가 중요하다. 서비스를 통해 이미 승인한 값을 덮어쓰지 않는다.
4. **매칭 완료 자료 등록·승인**에서 원본의 검증된 범위를 승인한다. 완료 원천 자료는 등록 이력에 남고, 판매 확정이나 유효 BOM·재고 근거가 부족한 원본 범위는 확인 대상으로 남는다.
5. **판매 원장으로 월별 수요 만들기**에서 기존 `판매현황_2022.csv`부터 `판매현황_2026.csv`까지 선택한다. 변환 정책을 확인하고 **변환 미리보기 → 변환 이력 저장 · 배치 생성 → 배치 검토 → 승인**을 진행한다. `05_monthly_demand.csv`는 독립 대조용 정답이다.
6. **수요 예측**에서 `2026-12-31`, 3개월을 선택해 실행한다. **이 예측으로 계획 세우기 → 미리보기 → 계획 계산하기**를 진행한다. 수요를 `×1.20`으로 조정하고 **이 조건으로 다시 계산 → 바꾼 결과 저장 → 기록에서 보기**로 저장 결과를 확인한다.

![원본 200개 분류](assets/auxiliary-e2e-20261130/01-document-classification.png)
![DB 매칭 진행](assets/auxiliary-e2e-20261130/02-matching-progress.png)
![전체 검증 건수와 사용자 확인 필요](assets/auxiliary-e2e-20261130/03-default-review-results.png)
![원본 범위와 BOM 수동 확인](assets/auxiliary-e2e-20261130/04-manual-review.png)
![같은 작업에서 보완 기준정보 8종 승인](assets/auxiliary-e2e-20261130/09-support-approved.png)
![원본 범위의 일괄 등록 및 승인](assets/auxiliary-e2e-20261130/06-registered-approved.png)
![판매 원장 86,214행 변환 미리보기](assets/auxiliary-e2e-20261130/10-sales-transform.png)
![월수요 498행 승인](assets/auxiliary-e2e-20261130/11-demand-approved.png)
![3개월 수요예측](assets/auxiliary-e2e-20261130/12-forecast.png)
![실제 엔진의 BASE 세 안 비교](assets/auxiliary-e2e-20261130/13-plan-comparison.png)
![수요 20% 증가 What-if](assets/auxiliary-e2e-20261130/14-what-if.png)
![저장된 What-if와 사용한 승인 자료](assets/auxiliary-e2e-20261130/15-plan-history.png)
![명시적인 작업 결과 비우기](assets/auxiliary-e2e-20261130/16-explicit-reset.png)

전체 브라우저 실행은 [실행 가이드](../RUN_GUIDE.md#원본-200개-브라우저-검증)를 따른다. 원본과 보완 자료의 성과는 [보조 PC 검증 보고서](AUXILIARY_WORKSPACE_VALIDATION_20261130.md)에 기록했다.

## 원본 전용 기준 실행 · 2026-11-30

원본 XLSX 200개를 업로드해 분류하고 DB 매칭을 실행했다. 총 590건 중 428건은 전체 범위가 검증됐고 124건은 사용자 확인이 필요했다. 38건은 등록 미지원이다. 확인 필요 124건 중 CRP 8건에서는 유효한 223행을 등록할 수 있다. 날짜가 맞지 않는 209행은 확인 대상으로 남는다. 사용자가 승인을 누른 뒤 원천 업무 자료 8,253행이 DB에서 조회됐다. [모델 비교와 업무 증거 검증](DB_MATCH_FINAL_VALIDATION_20261130.md)

![원본 업로드 및 분류](assets/db-match-final/01-document-classification.png)
![자동 매칭 처리](assets/db-match-final/02-matching-progress.png)
![부분 처리 표를 포함한 사용자 확인 목록](assets/db-match-final/03-default-review-results.png)
![수동 확인 화면](assets/db-match-final/04-manual-review.png)
![전체 매칭 결과](assets/db-match-final/05-all-results.png)
![명시적 등록 및 승인 결과](assets/db-match-final/06-registered-approved.png)
![승인 월수요 부족](assets/db-match-final/07-forecast-input-missing.png)
![계획 입력 부족](assets/db-match-final/08-plan-input-missing.png)

## 이전 실행 기록

아래는 두 탭을 도입했을 때의 실행 기록이다. 동일 화면에서 백엔드 자동 처리율을 개선한 최신 수치와 유형별 분석은 [DB 매칭 자동화 검증](DB_MATCH_AUTOMATION_AUDIT_20261129.md)에 있다.

2026-11-29 KST. 실제 Edge, FastAPI, Vite 빌드, 격리 PostgreSQL 16.6으로 검증했다. 이훤의 `f874ddeb` 원본 XLSX 200개의 SHA를 Git 원본과 대조했다.

## 1. 문서 분류

**문서 분류** 탭에서 원본을 올리고 **200개 분류하기**를 눌렀다. BOM·MPS·MRP·RCCP·CRP·MES·ERP·미분류 8개 범주에 각각 25개가 표시됐다. 이 탭에는 업로드와 문서 분류 결과가 표시된다.

![원본 200개 분류와 매핑 진행 버튼](assets/e2e-service/db-match/01-document-classification.png)

## 2. DB 매칭 시작

**매핑 진행하기** 한 번으로 **DB 매칭** 탭에 들어간다. 백엔드는 파일마다 공개 시트 탐지, 등록 유형 선택, 기존 Exact·Alias·RapidFuzz와 로컬 근거 결합, 변환·검증을 이어서 수행한다. 승인된 기준정보는 해당 작업 범위에서 읽는다. 외부 검토는 원본 SHA 허용 목록, 선택적인 판단 필요 조건, 기존 비용 상한을 모두 통과할 때만 기존 Solar 경로를 이용한다.

처리 화면에는 파일 건수와 진행률을 표시했다. 탭을 옮기고 중간에 새로고침한 뒤에도 결과가 이어졌다. 새로고침에서 응답을 받지 못한 파일은 같은 작업 ID로 재요청하며 서버는 실행 중인 결과 또는 완료된 결과를 공유한다. 서버 프로세스의 캐시 보존 범위에서 동작한다.

![DB 매칭의 전체 진행률](assets/e2e-service/db-match/02-matching-progress.png)

## 3. 최종 매칭 결과 확인

원본 200개에서 473표를 탐지했다. 한 표가 제품·자재로 나뉘거나 독립적으로 검증된 행과 보류 행으로 나뉘면 결과는 별도로 센다. 기본 목록에는 **사용자 확인 필요**만 표시된다. 필터를 해제하면 매칭 완료와 등록 미지원도 확인할 수 있다.

| 같은 원본 XLSX 200개 | 기존 단계별 흐름의 초기 상태 | 새 자동 매칭 결과 |
| --- | ---: | ---: |
| 변환·검증을 마친 등록 가능 후보 | 0 | 4 |
| 최종 사용자 확인 대상 | 158 (보류·오류 51, 변환 필요 107) | 158 |
| 등록 미지원 | 문서 분류에서 별도 표시 | 318 |

혼합 ERP 품목표에서는 등록할 필드 값이 모두 같은 행을 중복 제거한다. 동일 품목코드에 값이 다른 행이 남으면 원본 전체의 검증을 거쳐 독립적으로 유효한 행만 분리한다. 충돌 행은 보류 목록에 남고, 원본과 선택한 원본 행 번호는 배치 출처에서 확인할 수 있다. 제목·표 바깥에 명시된 BOM·재고 기준 메타데이터를 읽지만 값이 모호하거나 원본에 없으면 보류한다.

![사용자 확인 대상만 표시한 기본 결과](assets/e2e-service/db-match/03-default-review-results.png)

![매칭 완료와 등록 미지원까지 표시한 결과](assets/e2e-service/db-match/05-all-results.png)

## 4. 필요한 항목만 직접 확인

`download (25).xlsx` 재고 표를 선택해 원본과 DB 필드를 나란히 확인했다. 시험 입력으로 재고 기준일을 명시한 뒤 화면을 벗어나자 변환과 검증이 자동으로 실행됐다. 새로고침 후에도 입력이 복원됐다. 창고 포함 범위, 할당 수량, 품목 유형이 여전히 확인되지 않아 보류를 유지했다. 다른 표에서도 열을 연결·변경·해제·제외하면 같은 검증 경로를 사용한다.

![원본 열과 재고 표의 보류 사유](assets/e2e-service/db-match/04-manual-review.png)

## 5. 정상이 확인된 자료 등록·승인

**매칭 완료 자료 등록·승인**을 누르고 확인했다. 첫 확인에서 취소했을 때 DB 배치는 0건으로 유지됐다. 다시 실행하자 기존 등록·승인 API가 최신 기준정보를 사용해 원본을 재검증했다.

- `Book1 (16).xlsx`의 제품 12행과 자재 2행을 각각 PostgreSQL에 등록·승인했다.
- `ERP_2027-01.xlsx`와 `첨부 (87).xlsx`의 나머지 등록 후보 2건은 재검증 후 사용자 확인으로 이동했다.
- 승인 후 최종 상태는 매칭 완료 2건, 사용자 확인 필요 160건, 등록 미지원 318건이다.
- 새 작업에서 기존 배치에 접근하면 HTTP 404가 반환됐다. **결과 비우기**로 화면을 정리한 뒤에도 승인 배치는 조회됐다.

![실제 배치 2건을 승인하고 보류를 유지한 화면](assets/e2e-service/db-match/06-registered-approved.png)

## 6. 수요예측·생산계획 연결

원본 200개로 승인된 월수요는 0행이었다. 따라서 이번 원본 E2E에서는 예측과 계획을 실행하지 않았다. 예측·계획의 승인 데이터 경로와 보완용 합성 자료를 사용한 이전 실제 실행 결과는 [기존 검증 기록](STAGED_INTAKE_VERIFICATION.md#같은-작업에서-예측생산계획까지)에 있다.

## 검증 범위

- 원본 200개: 화면의 1순위 직접 추천 **283/283 (100%)**, 직접 대상 과다 HOLD **0/283 (0%)**. 추천 정확도와 변환·검증 후 등록 가능 상태는 별도로 집계했다.
- Solar를 켠 격리 실행에서 사용 조건을 충족하는 추가 검토가 없어 신규 유료 호출은 0회였다.
- 실제 Edge·격리 PostgreSQL E2E 통과. 비DB pytest 1,456 통과·72 건너뜀, 비DB 브라우저 회귀 11 통과. TypeScript, Vite 빌드와 OpenAPI 스냅샷 검증 통과.
