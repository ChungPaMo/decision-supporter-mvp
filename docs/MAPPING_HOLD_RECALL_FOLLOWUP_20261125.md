# 제조업 AI 컬럼 매핑 후속 실험

2026-11-25 KST, 보조 PC. 로컬 `main` `d62bd84`, fetch 당시 `origin/main` `27f605d`. 원격과 로컬의 진행 문서 변경이 겹쳐 기존 브라우저·연구 작업을 보존했다. 모든 수치는 합성 자료의 오프라인 결과다. [선행 연구](MAPPING_HOLD_RECALL_RESEARCH_20261125.md)

## 기존 오류 전수 분석

기존 60문서·632열을 그대로 읽고 저장된 검토 DTO의 상태와 후보 순서를 재현했다. 이 집합을 개발·회귀용으로 전환했다. 열별 CSV와 JSON에 문서 ID·제목·SHA, 원본 열 번호와 전체 샘플 값, 주변 헤더, 후보별 점수·차단 사유, 실험별 순위와 검토 상태를 저장했다.

| 범위 | 원인 | 개발·회귀 결과 |
| --- | --- | --- |
| A · 29열 | 정답이 모두 2위였다. BOM 구성품→완제품 ID 9, 자재 ID→자재명 7, 제품 ID→제품명 13. 기존 1위와 정답의 점수 차이는 0.014~0.589였다. | 29/29 Top-1 복원 |
| B · 30열 | 원시 2단계 점수의 Top-5·Top-10·전체에서 각각 30/30을 찾았다. HGB 단독에서는 24/30이 Top-5, 30/30이 Top-10에 있었다. 표시 기준(.06)이 19열의 정답을 가렸다. 형식 검사가 11열의 BOM 소요량(예 `3.125`)을 소수점 표기 확인 대상으로 분류했다. | 30/30 Top-1 복원. 표기 확인이 필요한 원본은 값 그대로 사용자 검토에 보낸다. |
| C · 52열 | 반품 25, 거래 입력일 17, 발주 10. 양수·날짜·코드 형식 증거가 업무 역할 불일치를 억제하지 못했다. 대표 오추천은 반품량→가용·안전재고, 거래 입력일→재고 기준일, 발주량→BOM 기준 수량이다. | 52/52 후보 노출 차단 |

개발·회귀에서 Top-1 317→376, Top-3 346→376이었다. 이전 Top-1 정답 317열, Phase 6 정답 165열, 고신뢰 정답 137열(오추천 0)을 모두 보존했다. Phase 6에서 HOLD였던 직접 매핑 211열의 정답을 Top-3으로 복원했다.

## 실험과 독립성

- RapidFuzz·BM25·동결 HGB·Logistic 및 E5의 로컬 후보를 비교했다. 업무 역할, 표준 필드별 역방향 검색, 이전 합성 양식에서 학습한 별칭 유사도를 후보에 합쳤다. E5는 보조 PC에 있던 모델을 사용했다.
- 두 후보의 특성 차이로 Logistic Pairwise를 학습했다. 한 원본 열에서의 후보쌍과 한 대상 필드를 두고 경쟁하는 원본 열을 함께 학습했다. 문서 유형별 Logistic 판별기도 실행했다. 추론에는 원본 헤더·형식·열 간 관계만 사용했다.
- 필수 필드 가점과 HOLD 선택지를 둔 문서 단위 Listwise 일대일 할당을 대조했다. 합집합, E5, 학습 사례 유사도, 역방향 가점, Listwise를 분리해 추가 이득을 관찰했다. 실제 등록의 일대일 조건은 기존 검증에 따른다.
- 1차 신규 60문서에서 Top-1 359/366, Top-3 362/366과 고신뢰 오추천 3건을 발견했다. 월간 예측량과 일별 출고 구분에 유효한 월 열의 존재를 사용하고, 제품 코드·명칭의 업무 역할 충돌을 고신뢰 판정에서 제외했다.
- 2차 신규 60문서에서 Top-1 357/366, Top-3 360/366, 고신뢰 133정답·0오추천이었다. BOM 소비량 4열이 금액으로 잡혀 후보가 없었고, BOM 마스터 번호 2열이 Top-3에 들지 못했다. BOM 소비량은 생산 단위당 투입 헤더, 유효한 단위 열, 원본 숫자 형식이 모두 있을 때만 후보로 복원했다. 가격·원가·통화 표현은 차단했다. 배치 산출량과 제품 한 개당 소요량을 구분하고 BOM 마스터와 코드·품목명에 대한 역할 근거의 가중치를 비교했다.
- 1·2차 집합을 진단용으로 전환했다. 두 집합을 수정 정책으로 다시 돌린 결과는 각각 Top-1·Top-3 366/366, 고신뢰 106·133정답 및 오추천 0이었다. 세 개발·진단 집합마다 Top-3 99% 조건을 먼저 확인한 뒤 Top-1·Top-3 회수량과 비매핑 후보 노출로 정책을 선택했다.
- 최종 60문서는 한·영·ERP 약어의 신규 양식군 15개에 네 가지 구조 변형을 적용했다. 선행 HOLD 연구 분할 및 앞선 두 평가와 정규화 헤더가 겹치지 않는지 검사하고, 평가 전에 패널과 정책을 동결했다. 최종 결과를 정책 선택에 사용하지 않았다. 개별 문서는 양식군 내 변형이며, 실기업의 별도 ERP·공급사 자료는 이번 실험에 포함되지 않는다.

## 최종 독립 평가

| 방식 | Top-1 / 366 | Top-3 / 366 | 비직접 315열 중 후보 표시 |
| --- | ---: | ---: | ---: |
| 기존 표시 정책 | 306 (83.61%) | 330 (90.16%) | 80 |
| 표시 점수 제한 제거와 업무 역할 차단 | 320 (87.43%) | 364 (99.45%) | 0 |
| 후보 합집합, E5 추가 전·후 동일 | 320 | 364 | 0 |
| Pairwise | 356 | 366 | 0 |
| 문서 유형별 판별기 | 353 | 366 | 0 |
| 역할 근거 단독 가점 | 356 | 366 | 0 |
| 형식·문맥·역할·Pairwise·전문 판별 조합 | 366 | 366 | 0 |
| 같은 조합에 사례 가점·역방향 가점·Listwise를 순차 추가 | 366 | 366 | 0 |
| 동결 선택 정책 `typed_role_first` | **366 (100%)** | **366 (100%)** | **0** |

최종 정책은 검색 점수, 입력 형식, 역할, 주변 열의 월·단위·잔량 관계, Pairwise와 유형별 모델을 조합한다. 후보 검색에는 표준 필드에서 원본 열을 보는 역방향 항목을 사용한다. 추가 E5, 사례·역방향 점수 가점과 Listwise 재배치는 이 최종 집합에서 회수를 더 높이지 못했다. 후보군 전체 비교·E5 실행을 포함한 최종 배치는 약 1.50초였고, 열 재순위 계산의 문서당 P95는 약 3.76ms였다.

최종 681열에서 고신뢰는 116정답·0오추천, 검토 필요는 250열, 변환 필요는 3열, 비대상은 300열, 중복 헤더로 미해결은 12열이었다. 기존 Top-1 306열과 Phase 6의 173열을 모두 보존했고, Phase 6의 직접 HOLD 181열을 Top-3으로 복원했다. 필수 필드는 279/300개를 1순위에서 찾았고, 모든 직접 필드의 1순위와 필수 필드가 갖춰진 문서는 39/60이었다. 나머지는 필수 컬럼을 뺀 변형 15건과 필수 컬럼의 중복으로 출처를 고를 수 없는 6건이었다. 추천 실험에서 사용자 확인 완료·등록·승인 실행은 각각 0건이다. 자동 분류나 실운영 사용자 작업 시간은 측정하지 않았다.

## 사용자 확인과 표준 양식

| 상태 | 의미와 후속 행동 |
| --- | --- |
| `HIGH_CONFIDENCE` | 동결 신뢰도 기준을 통과하고 현재 근거와 충돌하지 않는 1순위다. 사용자가 확인해야 한다. |
| `REVIEW_REQUIRED` | 원본 값, 단위, 문맥을 대조해 고를 수 있다. 새 추천 점수는 순위 점수로 사용한다. |
| `TRANSFORM_REQUIRED` | 예를 들어 BOM 손실률이 % 문자열인 경우다. 명시적으로 변환을 선택하고 미리보기에서 원본을 대조한다. |
| `NO_MATCH` | 발주·가격·반품·거래 일자 등 대상 스키마 밖의 업무 열이다. |
| `UNRESOLVED` | 후보 근거 부족, 중복 헤더 또는 필수 필드 후보 미발견이다. 사용자가 출처를 확인한다. |
| `MISSING_REQUIRED_FIELD` | 확인된 범위와 매핑에 필수 필드가 없는 경우다. 빈 값을 유지하고 기존 등록 검증에서 차단한다. |

표준 양식 추천은 기존 별칭, 필수 필드 지지, 차순위와의 차이를 사용한다. 다중 시트 XLSX는 선택한 표의 헤더와 셀을 읽는다. 표준 미리보기에는 사용자가 확인한 원본 좌표의 값만 채우고 원본 SHA·시트·셀 위치를 남긴다. 이 실험의 확인 좌표는 합성 원본의 기준 매핑에서 제공했다.

| 문서 유형 | 적합 양식 제시 | 확인 좌표로 미리보기 | 비DB 등록 검증 통과 | 확인 원본 값 일치 |
| --- | ---: | ---: | ---: | ---: |
| 제품 | 3/5 | 5/5 | 4/5 | 48/48 |
| 자재 | 3/5 | 5/5 | 4/5 | 38/38 |
| BOM | 3/5 | 5/5 | 4/5 | 138/138 |
| 재고 | 3/5 | 5/5 | 4/5 | 68/68 |
| 월별 수요 | 3/5 | 5/5 | 4/5 | 456/456 |
| 합계 | 15/25 | 25/25 | 20/25 | 748/748 |

필수 컬럼이 빠진 5건과 헤더만으로 분류할 수 없는 5건은 양식 추천을 보류했다. 후자의 5건에는 명시적으로 확인된 좌표를 제공해 미리보기 검증을 통과시켰다. 필수 값이 없는 5건은 등록 검증에서 차단됐다. 160행의 값 복사 실험에 더해 BOM 날짜·단위·비율 값 4개를 명시적으로 정규화해 검증을 통과했다. CAPA, Routing, C02, 판매 원장의 신규 양식 변환은 미실행이다.

## 산출물과 재현

로컬 루트는 `.artifacts/mapping-research/hold-recall-followup/`이다. 이전 실행은 루트와 `transfer/`에 기록되어 있다. 최신 벤치마크는 `confirmation/`에 있다.

- `column-error-audit.csv`, `column-error-audit.json`, `error-outcomes.json`. JSON에 모든 후보 점수·형식 제약과 비교군의 열별 결과가 있다.
- `development-results.json`, `prior-independent-now-diagnostic.json`, `independent-results.json`, `independent-failures.json`, `independent-review.json`.
- `independent-panel.json` SHA-256 `8e9381f5ac10066123cc0e412dc7e2269882686d79317f15f17866c53eef40eb`.
- `frozen-policy.json` SHA-256 `7a922944858dd3b15795432b2d2dee495e62f6ce26648325b1ac2855b34f6c47`.
- `templates/results.json`과 미리보기 CSV는 `confirmation/`의 상위 경로에 있다.

```powershell
$env:PYTHONDONTWRITEBYTECODE='1'
$env:PERSISTENCE='disabled'
$env:PYTHONPATH='backend;.;scripts;.artifacts/mapping-research/deps;.artifacts/mapping-research/metrics-deps;.artifacts/mapping-research/onnx-deps'
$env:OMP_NUM_THREADS='2'
$env:OPENBLAS_NUM_THREADS='2'
.\.venv\Scripts\python.exe scripts/evaluate_mapping_hold_followup.py freeze-panel --round first
.\.venv\Scripts\python.exe scripts/evaluate_mapping_hold_followup.py freeze-panel --round transfer
.\.venv\Scripts\python.exe scripts/evaluate_mapping_hold_followup.py freeze-panel
.\.venv\Scripts\python.exe scripts/evaluate_mapping_hold_followup.py development
.\.venv\Scripts\python.exe scripts/evaluate_mapping_hold_followup.py independent
.\.venv\Scripts\python.exe scripts/mapping_hold_followup_audit.py
.\.venv\Scripts\python.exe scripts/mapping_hold_followup_templates.py
.\.venv\Scripts\python.exe -m pytest --no-db -q
```

선행 연구의 로컬 동결 입력·정책과 E5 모델이 필요하다. 전체 비DB pytest 1,421 통과·69 건너뜀. 신규 외부 AI 호출, Docker, PostgreSQL, migration은 미실행이다. 공용 Phase 9 원장의 SHA-256은 작업 전후 `447e500d6e5eb90b12e72d90dbde28fed477f0960b16288010d621a3dd975ad9`로 일치했다.
