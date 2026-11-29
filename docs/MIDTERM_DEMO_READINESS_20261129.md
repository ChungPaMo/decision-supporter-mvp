# 중간평가 전체 MVP 시연 · 2026-11-29

## 현재 Windows PC의 격리 PostgreSQL 및 Edge 검증

2026-11-29 KST, 사용자 승인으로 이 PC에서 Docker Desktop의 PostgreSQL 16.6에 새 임시 DB를 생성하고 Alembic `0010`을 적용했다. 기존 FastAPI·Vite 앱을 `8000`·`5173`에서 실행했다. 이훤의 `f874ddeb` XLSX 200개를 Git 바이트와 대조하고, 기존 계획 보조 자료 14개의 SHA-256을 검증했다.

| UI 단계 | 결과 |
| --- | --- |
| 분류·적용·표 탐지 | `BOM_v2.xlsx`에서 표 후보 3개를 탐지하고 Report 헤더 4행, 데이터 5~9행을 적용했다. |
| 컬럼 지정·변환·검증 | `ERP_2027-01.xlsx` 조회결과 헤더 7행·데이터 16행에서 단위 F열을 직접 지정해 재검증했다. 승인 전 제품이 조회되지 않음을 확인했다. |
| 원본 재고·판매의 누락 처리 | `download (25).xlsx`는 재고 기준일·품목 유형·보유량을 확정하지 못해 `MAPPING_HOLD`, `data.xlsx`는 단위 열을 찾지 못해 `TRANSFORM_MAPPING_HOLD`였다. |
| PostgreSQL 등록·승인 | 원본 제품 `CP-R3-3012` 1행 승인. `BOM_v2.xlsx`는 부족한 필수 역할을 안내하고 `MAPPING_HOLD`로 저장했으며 승인 버튼은 노출되지 않았다. 계획 입력에 필요한 기존 제품·자재·BOM·재고·설비·공정 자료 8개를 별도로 승인했다. |
| 판매 변환·월수요 승인 | 기존 `판매현황_2022.csv`~`판매현황_2026.csv`에서 86,214행을 월별 수요 498행으로 변환해 승인했다. 행 오류 0, 취소 887행 제외, 반품 1,343행 별도 집계. |
| 수요예측 | 승인한 변환 배치의 ID·SHA를 입력 계보에서 확인. 9개 제품의 3개월 예측 27행. 원본에서 승인한 제품 1행은 이 예측 기간에 승인된 판매 수요가 없었다. |
| 계획 비교·What-if | 기준형 93,481 EA (`UNVERIFIED`), 안정형 96,583 EA (`INFEASIBLE`), 비용절감형 88,225 EA (`INFEASIBLE`). 수요 1.2배에서 각각 95,628/96,580/88,225 EA였고 세 안 모두 `INFEASIBLE`이었다. What-if를 부모 계획과 별도 저장하고 이력에서 다시 열었다. |
| 동결 ML과 Solar | 화면에서 동의 요청을 보냈고 운영 API는 `BLOCKED / FUSION_SCOPE_UNAVAILABLE`로 규칙 기반 후보를 반환했다. 두 가중치와 키가 현재 PC에서 확인되지 않아 동결 ML 추론, Solar 실호출·결과 반영은 미검증이다. 신규 Solar 0회, USD 0. |

Edge 8단계가 통과했다. 읽기 전용 PostgreSQL 조회에서 승인 10배치, 수요 498행, 예측 실행 1건·27행, 계획 실행 2건, 판매 변환 이력 1건·원본 5건, 레거시 스키마 배치 0건을 확인했다. 새 원본 생성·가중치 학습·전수 매핑 성능 측정은 수행하지 않았다. [브라우저 검증 결과](../.artifacts/midterm-inbox-e2e/browser-steps.json) · [PostgreSQL 검증 결과](../.artifacts/midterm-inbox-e2e/committed-sql-counts.json)

[표 탐지](../.artifacts/midterm-inbox-e2e/02-detected-range.png) · [매핑](../.artifacts/midterm-inbox-e2e/03-mapping.png) · [원본 DB 승인](../.artifacts/midterm-inbox-e2e/07-original-erp-approved.png) · [판매 변환](../.artifacts/midterm-inbox-e2e/10-sales-transform.png) · [예측](../.artifacts/midterm-inbox-e2e/12-forecast.png) · [생산계획](../.artifacts/midterm-inbox-e2e/13-plan-comparison.png) · [What-if](../.artifacts/midterm-inbox-e2e/14-what-if-comparison.png)

가중치는 `.artifacts/mapping-mvp-20261129/models/`에 두고 로컬 `UPSTAGE_API_KEY`를 설정한다. 검증된 인계 파일의 SHA와 위치는 [모델 복원 절차](MAPPING_MVP_INTEGRATION_20261129.md)에 있다. [팀 실행 가이드](../RUN_GUIDE.md)를 사용한다.

## 원본 200개 기준 · 승인된 개발 PC 인계

아래는 현재 PC의 PostgreSQL 사용이 승인되기 전에 남긴 초기 검증 기록이다. 현재 실행 절차와 상태는 위 섹션을 따른다.

현재 매핑 검증 원본은 `f874ddeb`의 `modules/file_classifier/samples/inbox/`에 있는 XLSX 200개다. 보조 Windows PC에서 200개 전부의 파일명과 바이트를 Git 원본과 대조했고, `.artifacts/ingestion-e2e-dataset`의 기존 보조 자료 14개도 SHA-256이 일치했다. 8종·41개 템플릿·422표·3,605열은 [이전 원본 카탈로그 기록](MAPPING_CLASSIFIER_CORPUS_20261125.md)이다. 이번에는 전수 매핑 점수를 측정하지 않았다.

이번 Chromium 검증에서 `BOM_v2.xlsx`의 Report 시트에 헤더 4·20·35행의 표 후보 세 개가 나타났다. 첫 후보의 데이터 5~16행을 확인하고 끝 행을 9로 고쳐 적용했다. 이후 수동 열 지정과 변환·검증 미리보기, 필수 역할 HOLD, DB 비활성 환경의 등록 차단을 확인했다. Chromium 1개, 비DB API·계약 2개, TypeScript·Vite 통과. 표 탐지 캡처는 [탐지한 표 후보](../.artifacts/midterm-corpus-table-candidates.png)에 있다. 이 PC에는 동결 가중치와 Upstage 설정이 없고 실DB 접근이 금지되어 있다. 실모델·Solar·PostgreSQL 승인·예측·계획·What-if와 해당 단계 캡처는 미확보다.

### 실행 전 확인

1. 승인된 개발 PC에 **이번 워킹트리의 검토된 변경**을 먼저 전달한다. 원격 `fac750a` 단독에는 UI의 Solar 동의, 원본 범위 등록 및 이번 표 후보 선택 연결이 포함되지 않는다.
2. 원격 Git 원본과 이미 보관한 프로젝트 보조 자료를 확인한다. 실제 자료 경로가 다르면 `--support-dir`만 바꾼다. `--sha256`에는 외부 검토를 할 합성 원본 이름만 지정한다. 다음 명령은 파일을 만들거나 수정하지 않는다.

   ```bat
   .\.venv\Scripts\python.exe -X utf8 scripts\verify_midterm_corpus.py --support-dir .artifacts\ingestion-e2e-dataset --sha256 BOM_v2.xlsx
   ```

3. `.artifacts/mapping-mvp-20261129/models/`에 검증된 `robust.pt`와 `exact-relations.joblib`을 복원한다. [인계 경로와 고정 SHA-256](MAPPING_MVP_INTEGRATION_20261129.md#새-pc에서-모델-복원)을 대조하고 저장소 루트 CMD에서 로드한다.

   ```bat
   set "PYTHONPATH=%CD%\backend;%CD%"
   .\.venv\Scripts\python.exe -c "from pathlib import Path; from app.ingest.mapping_fusion_models import FrozenModels; FrozenModels(Path('.artifacts/mapping-mvp-20261129/models')); print('Both frozen models loaded')"
   ```

4. [개발 절차](DEVELOPMENT_WORKFLOW.md)에 따라 승인된 **격리 PostgreSQL**의 실제 호스트·포트·DB명·전용 사용자·기존 업무 행을 확인한다. 새 전용 DB에서만 승인을 받은 뒤 Alembic `0010`까지 준비한다. 사용 중인 DB를 초기화하지 않는다. `PERSISTENCE=postgres`와 해당 격리 `DATABASE_URL`을 사용해 [RUN_GUIDE](../RUN_GUIDE.md)의 일반 개발 명령으로 서비스를 시작한다. `/health` HTTP 200과 `/datasets/CHUNGPAMO-2027`의 `ACTIVE`를 확인한다. 기존 `run_midterm_demo.py`는 시연용 파일을 생성하므로 이번 원본 경로에서는 사용하지 않는다.
5. 서버 `.env`에 데이터셋과 모델 설정을 지정한다. Solar가 필요하면 UI 동의와 함께 지원되는 BOM·재고 원본의 SHA-256만 `AI_EXTERNAL_SYNTHETIC_SOURCES`의 `CHUNGPAMO-2027` 목록에 등록한다. [RUN_GUIDE](../RUN_GUIDE.md)에 있는 외부 검토 플래그, 승인된 누적 USD 한도, 로컬 비용 원장 절대 경로, 서버 전용 Upstage 키를 구성한다. 전송 범위는 컬럼 헤더와 집계 형식·관계다. 파일 원본·셀 값·기업 데이터를 외부로 보내지 않는다.

### 실제 화면에서 확인할 순서

1. **자료 넣기**에서 데이터셋을 확인하고 `f874ddeb`의 원본을 업무별로 올린다. 문서 종류와 등록 타입을 구분한다. 시트를 고르고 **탐지한 표 후보**를 누른 뒤 좌표를 검토하고 **이 범위 적용**을 누른다. 누락된 필드의 근거를 확인한 경우에만 매핑이나 등록 입력을 고친다. `BOM_v2.xlsx`는 적용일·BOM 식별자 등의 출처 확인이 필요하다. 기존 재고수불부는 기준일 및 재고 단위, 수주 원장은 정상·취소·반품·단위·거래행 식별 근거를 먼저 확인한다.
2. 일반 추천에서 로컬 동결 모델의 `EVIDENCE_FUSION_V1` 결과를 확인한다. 허용한 합성 XLSX에는 **동의하고 합성 파일 AI 검토**를 실행한다. 화면의 모델 목록과 후보 근거를 비용 원장의 검토 요청·사용량과 대조한다. 호출이 생략되거나 실패했다면 실 Solar 반영으로 집계하지 않는다.
3. **변환·검증 미리보기**와 수동 수정을 확인한 뒤 **선택 범위 등록**을 실행한다. 기존 `01_products.csv`, `02_materials.csv`, `06_capacity_resources.csv`~`09_routing_steps.csv`는 프로젝트의 승인 마스터·제약조건을 보완할 때 쓴다. HOLD는 승인하지 않는다. 준비 상태에서만 개별 승인하고, 원본 SHA·범위·배치 ID와 승인 행을 확인한다. 원본에서 등록 가능한 행이 없으면 해당 단계 미완료로 기록한다.
4. 승인 입력으로 **수요 예측 → 이 예측으로 계획 세우기 → 생산계획 비교 → What-if**를 실행한다. 예측 ID, 참조 배치 ID·SHA, 계획 ID와 What-if 전후 값을 기록하고 각 단계 화면을 캡처한다. 기존 표준 자료로만 계산한 이전 시연을 이번 원본 등록 성공과 합쳐 집계하지 않는다.

## 제출 준비 · 보조 Windows PC의 기존 inbox 경로

2026-11-29 KST, 기준 `fac750a`. 12월 4일 18시 제출을 위해 모델 연구를 멈추고 기존 원본에서 UI 흐름을 점검했다. 아래는 이 PC에서 새로 확인한 범위다. 그 아래의 실DB·Edge 성과는 이전 개발 PC 기록이다.

| 단계 | 기존 원본 | 보조 PC 검증 |
| --- | --- | --- |
| 파일 분류 및 적용 | 이훤 inbox `BOM_v2.xlsx`, `download (25).xlsx`, `data.xlsx` | 등록 양식 분류가 HOLD여도 문서 종류를 표시하고, 사용자가 등록 유형을 지정할 수 있다. 분류 중 수동 선택은 응답이 덮어쓰지 않도록 잠근다. |
| 표 검토·매핑 | `BOM_v2.xlsx`, Report 헤더 4행, 데이터 5~9행, A~H | 표 범위 선택, 후보 조회, `component_id` 수동 선택, 변환·검증 미리보기. BOM 필수 정보 부족으로 HOLD. |
| 외부 AI | 같은 BOM 범위 | 동의 버튼이 일반 추천 API에 실행 의사를 보낸다. 이 PC에서는 가중치와 `.env`·Upstage 키가 없어 로컬 후보 유지 화면을 검증했다. 실모델·Solar 호출과 비용은 각 0이다. |
| 재고·판매 변환 | `download (25).xlsx`, `data.xlsx` | 재고 기준일 및 판매 단위·상태·행 식별 정보가 없는 원본은 보류한다. 사용자에게 누락 항목을 표시하고 임의 보정은 하지 않는다. |
| 기존 데이터 재사용 | 기존 프로젝트 `판매현황_2026.csv` 및 CHUNGPAMO-2027 14파일 | 기존 파일의 SHA-256 14개 모두 일치. 브라우저에서 기존 판매 원장 18,346행을 월별 수요 108행으로 변환 미리보기했다. 변환 오류와 저장은 각 0건이다. |
| 등록·승인 | 같은 원본·선택 좌표 | 브라우저의 일반 등록 요청은 보조 PC의 비영구 모드에서 명시적으로 차단됐다. 메모리 계약 검사에서는 원본 SHA·데이터 5행을 보존하고, 재검증 후에도 필수 역할 HOLD와 승인 차단을 확인했다. |
| 예측·계획 비교·What-if | 승인된 원본과 기준 자료 필요 | 이번 변경으로 실DB 연결 이후를 재실행하지 못했다. 아래 기존 개발 PC의 기록은 이전 원본·코드 기준이다. |

선택 범위는 원본 SHA로 검증해 등록 요청에 포함하고, 승인 시 저장된 원본과 좌표를 다시 읽어 검증 결과 지문을 확인한다. 선택 범위 등록은 개별 승인으로 검토한다. 마이그레이션 없이 기존 배치 검증 JSON에 좌표를 보존했다. 가중치 복원과 정상 기동 명령은 [RUN_GUIDE](../RUN_GUIDE.md)에 있다. 로컬 실행 시 백엔드 OpenAPI와 Vite 페이지가 각각 HTTP 200을 반환했다.

이번 검증은 실제 Chromium 3개 시나리오와 비DB API·계약 테스트 39개를 통과했다. TypeScript·Vite 검사도 통과했다. 캡처는 Git 제외 `.artifacts/`의 `midterm-inbox-01-classified.png`, `midterm-inbox-02-range.png`, `midterm-inbox-03-review.png`, `midterm-inbox-04-db-disabled.png`, `midterm-inbox-05-stock-hold.png`, `midterm-inbox-06-sales-hold.png`, `midterm-inbox-07-sales-preview.png`에 있다. 이 PC에서는 기존 DB와 격리 DB에 모두 연결하지 않았다.

공식 합성 데이터로 자료 등록·승인부터 예측, 계획 세 안, 조건 변경, 저장 및 기록 조회까지 실제 Edge에서 검증했다. 11월 30일 팀 리허설용 실행기를 추가했다. 시작 Git은 `5d47dd9568682f98de79cc69be54c573f2a43b45`이고 원격 `main`과 일치했다. `origin/dev`에는 `main`에 없는 추가 커밋이 없었다.

## 팀원 실행

Windows에서 Python **3.11.9**, Node **24.11.1** 및 npm **11.12.1**, Docker Compose **5.1.2**, 로컬 이미지 `postgres:16.6`, Edge **158.0.4370.45**에서 확인했다. 저장소의 Python 최소 버전은 3.11, Node는 20 이상이다. Edge 자동화는 frontend에 설치된 Playwright를 사용한다. [저장소 개발 절차](DEVELOPMENT_WORKFLOW.md)

1. 루트에서 `./scripts/bootstrap.ps1`로 백엔드·예측 엔진 의존성과 frontend Node 의존성을 준비한다. Docker Desktop을 켜고 `docker image inspect postgres:16.6`으로 이미지 존재 여부를 확인한다. 새 PC에 이미지가 없으면 팀이 사용하는 PostgreSQL 16.6 이미지를 준비한다.
2. [AI 모델 복원 가이드](MAPPING_MVP_INTEGRATION_20261129.md#새-pc에서-모델-복원)에 따라 두 CPU 체크포인트를 내부에서 받아 각각 SHA-256을 검증하고 `.artifacts/mapping-mvp-20261129/models`에 둔다. 가이드의 선택 의존성 또는 검증된 CPU 인계 환경을 사용한다.
3. 아래 명령으로 팀원이 직접 조작할 리허설을 켠다. Edge에서 `http://127.0.0.1:5178/#ingest`를 열고 데이터셋 `CHUNGPAMO-2027`을 고른다. 종료 시 실행 콘솔에서 Ctrl+C를 누른다. 테스트와 같은 자동 흐름을 실행할 때는 `--serve`를 빼고 미사용 출력 폴더를 지정한다.

```powershell
.\.venv\Scripts\python.exe -B tests/e2e/run_midterm_demo.py `
  --models .artifacts/mapping-mvp-20261129/models `
  --output .artifacts/midterm-demo-20261129/team-rehearsal `
  --serve
```

실행기는 새 임시 PostgreSQL 인스턴스와 임의 자격 증명·제한 역할만 사용한다. Docker가 할당한 호스트 포트의 루프백 연결을 검증하고 빈 DB에 Alembic **0010**을 적용한다. 영구 볼륨 없이 tmpfs를 쓰며 인스턴스의 ID·이름·소유 라벨을 대조한 뒤 그 인스턴스만 종료한다. 기존 `chungpamo`와 `chungpamo_regression`에 연결하지 않는 시연 모드다. FastAPI는 8028, React는 5178이며 허용 CORS 출처는 해당 React 주소다.

기존 팀 전용 개발 환경을 따로 만드는 경우 개발 절차의 `scripts/init-env.ps1`, `scripts/start-db.ps1`, 새 DB 대상 확인, `backend`에서 `../.venv/Scripts/python.exe -m alembic upgrade head` 순서를 따른다. 실행은 루트의 `scripts/backend.ps1`와 `scripts/frontend.ps1`를 각각 사용한다. `PERSISTENCE=postgres`, 확인한 전용 `DATABASE_URL`, 실제 로컬 프론트 CORS 출처, `VITE_API_URL`을 맞춘다. DB URL과 비밀번호를 프론트 환경에 넣지 않는다. 시연을 위해 기존 개발 DB나 회귀 DB를 초기화할 필요는 없다.

### AI 추천 설정

시연 실행기는 자식 백엔드에만 `AI_MAPPING_FUSION_ENABLED=true`, `AI_MAPPING_FUSION_DATASETS=["CHUNGPAMO-2027"]`, 검증된 `AI_MAPPING_FUSION_MODEL_DIR`을 주입한다. 일반 실행의 기본값은 기존 `recommend()`다. 모델 파일 누락·해시 불일치 시 시연 실행기가 시작을 멈춘다. 일반 추천 API에는 기존 후보로 돌아가는 경로가 있다. 이번 지정 회귀에서 플래그를 끄고 기존 후보를 반환하는 것까지 확인했다. Solar는 시연 서버에서 비활성화했다. 별도 검토 API는 명시 동의·합성 파일 지문·비용 가드가 필요하며 기존 UI가 이 API를 직접 호출하지 않는다. HTTP 대역으로 장애 복귀를 검사했고 유료 요청과 기업 데이터 전송은 없었다.

## 권장 시연 순서와 연결 상태

기존 공식 자료가 저장소에 있으면 `modules/planning_engine/synthetic/data/`를 사용한다. 새 PC에 해당 폴더가 없으면 실행기가 출력 폴더의 `official/`에 같은 자료를 생성하고 명세의 14개 SHA-256을 검증한다. 공식 업로드와 판매 원장은 이 자료의 `upload/`, `raw/transactions/`에 있고, 별도 입고 CSV와 범위 예제 XLSX 두 개는 출력 폴더 바로 아래에 있다.

| 순서 | 화면 조작 | 실제 연결 확인 |
| --- | --- | --- |
| 1. 파일 분류 | 공식 자료 `upload/`의 01~09 파일과 실행기 출력의 `scheduled_receipt_PO-2701-001.csv`를 함께 선택하고 **10개 분류하기** | React → `/classifications/file` 10회 200 → 분류 모듈 `rules-0.4.0`. 미분류는 사용자 선택이며 예정 입고는 등록 유형 확인이 필요하다. |
| 2. 표 범위와 AI | 별도 재고 예제 `official-inventory-review.xlsx`에서 `Stock` 시트, 헤더 1행, 데이터 2~5행, A~G 열을 지정한다. **컬럼 후보 보기** 후 `Stock date`를 `as_of_date`로 선택한다. | 실제 XLSX의 `Guide`와 `Stock`을 구분했다. `/ingest/xlsx-layout`, `/ingest/classified-mapping`, `/ingest/mapping-suggestions` 200. `HOLD`에서 `EVIDENCE_FUSION_V1` 후보가 표시됐고, 사용자 확인 후 원본 C열이 기존 매핑에 들어갔다. 추천과 확인은 DB를 변경하지 않는다. |
| 3. 등록과 승인 | 재고 시연 파일을 결과에서 비우고 공식 10개를 분류한다. 제품 → 자재 → BOM·재고 → CAPA 자원·수량·시간 → Routing → 월수요·예정 입고 순서로 승인한다. | 화면의 **문제없는 …개 모두 승인**으로 등록 201 10회, 승인 200 10회. 모든 배치 SHA를 공식 원본과 대조했다. MR-N3 10,000kg 입고를 원장에서 확인했다. |
| 4. 정제와 재검증 | 변환 정책을 확인하고 공식 2022~2026 판매 원장 5개를 미리보기 한다. 검증 단계 오류 예제로 열을 수동 지정한다. | 승인 제품을 참조한 정책으로 판매 86,214행 → 월수요 498행. 취소 887 제외, 반품 1,343 별도, 오류 0. 오류 예제는 `MAPPING_HOLD`에서 수동 열 지정 후 버전 1→2, `READY_FOR_APPROVAL`이 됐고 업무행 조회는 0건이었다. 이 예제는 반려했다. |
| 5. 범위 저장 예 | 판매 변환에 `official-sales-range.xlsx`를 넣고 `Orders`에서 헤더 1행, 데이터 2~4행, A~O를 고른다. 미리보기 후 변환 이력을 저장한다. | `/ingest/transform-preview` 200, `/ingest/transformations` 201, 상세 조회 200. 원본 3행과 선택 좌표·SHA·입력 지문이 보존됐다. 공식 표준 월수요 배치와 중복 승인하지 않도록 변환 배치는 승인 대기 상태로 확인했다. 승인 월수요는 498행이다. |
| 6. 수요 예측 | 기준일 2026-12-31, 3개월로 **예측 실행** 후 **이 예측으로 계획 세우기** | 승인된 498행에서 HTTP 201, 예측 `OK`, 9제품 × 3개월 27행 저장. 모든 P50 ≤ P80 ≤ P90 및 승인 수요 배치의 ID·SHA를 확인했다. 버튼으로 같은 실행 ID를 계획에 전달했다. |
| 7. 계획을 비교하고 저장 | 2027년 1월 시작, 3개월. **미리보기** → **계획 계산하기** → 다시 계산 | 실제 MPS·RCCP·MRP 연계 결과 3개. Preview 200 및 이력 0, BASE 201, 같은 입력 200·동일 ID. 예측 입력 digest와 27개 예측행, 승인 참조의 ID·원본 SHA를 대조했다. |
| 8. 조건 변경과 이력 | 원래 계획의 PO-2701-001에서 5,000kg 및 0kg을 각각 계산·비교·저장한다. **기록**에서 자식의 상세와 원래 계획을 열고 새로고침한다. | What-if Preview 200 두 건, 저장 201 두 건. MR-N3 1월 가용량이 92,100→87,100 / 82,100kg으로 계산됐다. 저장된 부모 digest와 원래 수치, 이력 3건, 상세 화면 복원, 타 데이터셋 404를 확인했다. |

기준형 **93,481 EA / UNVERIFIED**, 안정형 **96,583 EA / INFEASIBLE**, 비용절감형 **88,225 EA / INFEASIBLE**이었다. 임시 DB에서 공식 BASE가 저장된 후 같은 PO의 **취소 개정 2**를 별도 승인하는 반례를 실행했다. 현재 원장은 `CANCELLED`가 됐으며 저장된 BASE의 입고 10,000kg을 화면에서 그대로 변경할 수 있었다. What-if는 저장된 스냅샷을 사용했고 현재 원장을 바꾸지 않았다. 이 반례는 정규 시연 순서에서 생략해도 된다.

### 선택 범위의 계약 경계

일반 BOM·재고 등록 `POST /batches`에는 선택 범위 계약이 없다. UI에서 범위를 적용하면 등록 버튼이 비활성화되고, 해제 시 범위 기반 열 선택도 비워진다. 브라우저에서 두 동작을 확인했다. 범위를 해제한 복합 시트 원본을 일반 등록하면 해당 범위 밖의 표나 행을 기존 전파일 파서가 읽을 수 있다. 시연의 실제 등록에는 표준 공식 CSV를 사용한다. 일반 XLSX에 선택 범위 지원을 추가하려면 저장 시트·열 좌표·원본 SHA·검증 버전·승인 이력을 함께 확장해야 하므로 이번 변경 범위를 벗어난다. 판매 원장 변환은 기존 범위 계약으로 3행 저장과 재조회를 검증했다.

## 발표에 사용할 실제 캡처

파일은 Git 제외 `.artifacts/midterm-demo-20261129/run-04/`에 있다. 아래 설명은 실제 화면에서 확인한 기능이다.

| PNG | 설명 |
| --- | --- |
| `01-classification.png` | 공식 파일 10개의 분류와 등록 순서 |
| `02-xlsx-range.png` | 여러 시트에서 Stock 선택 및 원본 좌표 |
| `03-ai-mapping.png` | HOLD, 신규 근거 결합 후보와 사용자 선택 |
| `04-approved-inputs.png`, `04b-validation.png` | 승인 완료·입고 원장, 수동 재검증 결과 |
| `04c-sales-cleaning.png`, `04d-sales-range-history.png` | 월수요 정제 실측과 선택 범위 변환 이력 |
| `05-forecast.png` | 승인 데이터 기반 수요 예측 |
| `06-plan-comparison.png` | 세 계획의 생산량과 제약 판정 |
| `07-whatif-5000.png`, `07-whatif-0.png` | 입고 조건 변경과 전후 비교 |
| `08-history.png`, `09-offline.png` | 계획 상세 복원 및 실제 네트워크 경고 |

## 검증과 변경 후보

- 실제 브라우저 **11단계 통과**. 업무 쓰기는 브라우저 버튼으로 수행했다. 읽기 API와 별도 DB 연결은 결과·출처 대조에 사용했다. 최종 COMMIT 확인은 승인 11배치(공식 10 + 취소 개정 1), 승인 수요 498행, 예측 1건·27행, 계획 3건, 입고 개정 2행, 변환 이력과 원본 각 1행이었다. LEGACY 배치 0건을 확인했다. 증거 파일은 `browser-steps.json`, `browser-http.json`, `committed-sql-counts.json`이다. 임시 컨테이너와 tmpfs의 종료를 확인했다.
- 별도 기존 전용 회귀 DB `chungpamo_regression`에서 0010·sentinel·전용 역할·업무 행 0건을 확인하고 BOM·재고 추천, 등록 및 승인을 실제 SQL로 실행한 후 롤백했다. 63개 테이블의 전후 지문이 일치했다. 기존 회귀 DB를 초기화하는 스위트는 이번 범위 밖이다.
- 전체 비DB pytest **1,432 통과 / 0 실패 / 69 건너뜀**이다. OpenAPI·Schema, TypeScript, Vite, Ruff, JavaScript 구문, `git diff --check`를 통과했다. 변경분 보안 검사 신규 경고는 0건이었다. 저장소 전체 검사에는 기존 분류기 XLSX 200개와 번호 형식 후보 12건이 남아 있다. 동결 모델을 로드했고 추가 학습·신규 Solar 호출은 0이다.
- 변경 후보는 [시연 실행기](../tests/e2e/run_midterm_demo.py), [브라우저 검증](../tests/e2e/midterm-demo-browser.mjs), [What-if 화면](../frontend/src/pages/PlanPage.tsx), [계획 상세 타입](../frontend/src/types/modules.ts), 이 문서와 [진행상황](PROJECT_PROGRESS.md)·[변경 이력](DEVELOPMENT_CHANGELOG.md)이다. What-if 화면에서 현재 원장 조회를 빼고 저장된 스냅샷의 `po_id`와 잔량을 사용한다. `null`과 빈 배열의 메시지를 구분했다. 일반 입고 조회 화면은 계속 현재 원장을 읽는다. 알고리즘과 API 계약은 기존 코드 그대로다.

## 문제 해결과 남은 범위

- DB 시작 실패는 Docker Desktop, 로컬 이미지, 8028·5178 사용 여부를 확인한다. 출력 폴더가 이미 있으면 증거를 보존하고 새 경로를 지정한다. 기존 개발 DB에 이식하여 재시도하지 않는다.
- AI 후보가 안 보이면 지정 데이터셋, BOM·재고 XLSX, SHA가 맞는 표 범위, 두 모델과 CPU 의존성을 확인한다. 출처는 기존 응답의 후보 방식으로 확인한다.
- 검증 HOLD이면 행·열과 참조 승인 순서를 확인한다. 원본 범위 또는 열을 수정하면 미리보기를 다시 실행한다. 계획 미리보기 중에는 What-if를 사용할 수 없으므로 부모를 먼저 저장한다.
- 팀원은 [Windows 실행 가이드](../RUN_GUIDE.md)의 Quick Start로 시작하고 실제 캡처를 사용해 11월 30일 리허설을 진행할 수 있다. 대형 데이터·사진·비밀값은 로컬 증거로 보존한다. 제품화 시에는 기업 양식, 조직 권한, 일반 선택 범위 등록, 정식 계획 결재 정책을 각각 검증해야 한다.
