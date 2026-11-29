# 이훤 기업형 XLSX 전수 컬럼 매핑 연구

2026-11-25 KST · 김대영 담당 · 보조 PC. 기준 로컬 `main`은 `d62bd84`, fetch 후 원격은 `27f605d`다. 기존 로컬·원격 공통 문서 변경이 겹쳐 병합을 보류했다. 원본은 이훤의 [기업형 XLSX 추가](https://github.com/ChungPaMo/decision-supporter-mvp/commit/f874ddeb)와 [표 위치 탐지](https://github.com/ChungPaMo/decision-supporter-mvp/commit/1a7a424)를 사용했다. [분류기 인계](../modules/file_classifier/CONTRACT_REQUESTS.md) · [이전 27열 검증](CLASSIFIER_XLSX_MAPPING_VERIFICATION_20261123.md)

## 정답 구축과 데이터 분리

원본 200개, 세부 템플릿 41종, 출처 10종의 기준 시트를 모두 읽어 **422표·3,605열**을 판정했다. 생성기를 메모리에서 같은 seed로 실행해 라벨과 대조한 뒤, 원본 시트에서 생성기 머리글과 연속해서 일치하는 셀을 찾아 행·열 범위를 검증했다. 라벨 파일에 있던 것은 문서 종류, 템플릿·출처 정보다. 열 업무 역할과 표준 필드 판정은 별도 비교표를 작성했다.

| 자료 | 파일 | 표 | 직접 | 변환 필요 | 비매핑 | 업무 검토 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 저장소 원본 | 200 | 422 | 283 | 239 | 3,040 | 43 |
| 별도 seed 20261131 | 200 | 456 | 353 | 267 | 3,276 | 46 |

- 원본과 추가 seed 모두 8개 문서 유형별 25개다. fixture에서 확인한 업무 의미를 이 연구의 정답으로 기록했다. SAP의 비어 있는 `Asm` 43열은 업무 검토 상태다. 계획 출력·실적·설비 부하에서 기존 등록 스키마 이름과 닮은 열은 의미와 값을 보존하면서 등록 매핑에서는 보류했다.
- 평면 BOM은 세 열을 직접 옮길 수 있다. SAP 다단계 BOM은 구성품 코드와 구성품 단위가 직접 후보가 될 수 있다. 상세 위치 번호는 레벨·부모 범위에 따라 재구성하고, 구성량은 하위 조립 단위의 기준 생산량 및 부모 관계가 확인될 때까지 변환으로 남겼다. 국내 BOM의 손실률 정수는 생성기에서 백분율로 만든 데이터라 소수형 저장 계약과 구분했다. 파일 전체 등록 조건과 열별 매핑 정답은 별개의 기준이다.
- JSON에는 파일·시트와 SHA, 표 위치, 그룹 머리글, 숨긴 열, 각 셀 주소·자료형·표시 형식, 수치 XML 원문, 열 의미·표준 필드·판정 근거, 필수 열 누락 및 BOM 헤더 밖 메타데이터 좌표를 남겼다. 수식은 재계산하지 않았다. 파싱 비교의 모델 입력은 각 파서가 정한 머리글과 처음 24개 데이터 행에서 뽑았다.
- 원본 200개는 선행 파싱·탐지 연구에 쓰였다. 평면 BOM 9개·27열은 선행 모델 비교에 쓰여 이번에는 개발 분할에 넣었다. `1a7a424`의 다른 seed 600개·1,269표는 이훤의 선행 기록이다. 이번 연구는 별도 seed 200개·456표를 생성했고, 추가 200개 중 학습 출처의 110개만 모델 학습에 사용했다. 원본 200개와 라벨 SHA를 전후 대조했다.

| 분할 | 원본 파일 / 표 | 출처 |
| --- | ---: | --- |
| Train | 110 / 141 | kr-form, generic, oracle-capacity |
| Development | 25 / 58 | kurbel, cpim-mps |
| Calibration | 14 / 80 | oee, textbook |
| Final | 51 / 143 | sap, oracle-mps, wikiversity-mps |

Calibration에는 직접 매핑 정답 열이 없다. 비대상 제어 성능만 확인할 수 있는 분할이므로 기본 선택 신뢰도의 양성 보정에는 사용하지 않는다. Final의 직접 정답은 SAP BOM에만 있다. 파일 바이트, 출처, 템플릿, 공백·대소문자 정규화 머리글과 값이 일치하는 모델 입력은 분할 사이 겹침 0건이었다. 정규화 머리글 배열만 놓고 보면 1종이 겹쳐 별도로 기록했다. 합성 fixture 공통 품목 및 기간 표기를 사용하므로 완전 독립 실제 기업 평가로 해석할 수 없다.

모델 추론에는 원본 머리글·값·시트·바로 위 셀에서 얻은 관측 문맥만 전달했다. 값과 별도로 저장한 생성기 ID·파일 라벨·정답 역할은 정답 제작, 분할 및 학습 목적에만 사용했다. 직접 매핑 비교는 전체 표에 BOM과 재고 후보 스키마를 각각 제시하는 사용자 선택 범위 실험이다. 파일에서 유형을 자동 확정하는 정확도는 이 수치에 포함하지 않는다.

## 파서와 변환

- 자동 탐지는 기준 시트의 422개 범위를 모두 정확히 찾았다. 추가 후보 51개는 모두 기준 시트 밖의 다른 시트에 있었다. 이 후보들은 기준 정답 분모에 넣지 않았고 승인 범위로 추정하지 않았다. 다른 seed에서는 기준 표 456/456을 탐지했다.
- 운영 기본 파서는 파일마다 기준 시트에 1개의 분석 뷰를 반환했다. 422표 중 222표에 독립 분석 뷰가 없었고, 기준 머리글 행이 포함된 표는 18개였다. 자동 탐지 범위 및 기준 직접 지정 범위는 두 경로 모두 422/422가 현행 범위 선택 파서를 통과했다. 기준 표의 그룹 머리글 11개와 숨긴 열 29개의 별도 좌표도 보존했다.
- 양식 안내를 회귀 포함 전체 422표에서 비교했다. 지원 가능한 연구 안내 272표 중 학습 분류기 59표, 실제 레벨·기간 열 모양을 보강한 경로 259표가 정답이었다. 잘못된 적극 안내는 양쪽 모두 0이었다. 기존 학습 분할 밖에서는 구조 인식의 규칙 의존성이 존재한다. 원본 구조를 보면서 만든 규칙이므로 새로운 실제 기업형 양식의 독립 성능으로 해석할 수 없다.
- 평면 BOM 9표와 국내 반복 BOM 39표에서 직접 필드를 떼어 실제 비DB 입력 미리보기에 전달했고 48표 모두 필수 수정이 남아 `MAPPING_HOLD`였다. 국내 반복 블록의 264행과 SAP 43표 397행에 원본 상위 정보 또는 계층별 출처를 붙였다. SAP 부모 경로 누락 0행을 확인했고 버전·효력·구성 유형·중간 기준량 확인이 남았다.
- 수주 3표 247행은 주문량의 월별 합계를 대조해 3/3에서 수량이 보존됐다. 확정 매출·취소·반품·단위 자료가 없어 월별 수요 등록을 보류한다. 재고수불 207행은 기초+입고−출고=기말을 확인했다. 날짜·창고 스냅샷의 정책 확인이 남았다. 혼합 품목 3표는 제품 177행/자재 175행을 계정구분으로 나눴고 양쪽의 3개 미리보기가 각각 `HAS_ERRORS`였다. 원본에 충돌하는 중복·결손은 그대로 검토 대상으로 남겼다. 기간 가로표 168표·9,546개 수치 셀은 좌표가 있는 긴 형식 초안으로 펼쳤다. MPS/MRP 등 계획값은 기존 수요 등록 값과 분리했다.

## 모델과 실패 분석

표의 Top-1/3은 실제 1~3개 추천에 정답이 있는 열 수다. 전수 분모에는 학습·개발·보정·최종을 포함했다. 최종 분할의 86개 직접 정답은 SAP BOM의 구성품 코드·단위다. 마지막 열은 942개 비매핑 열 중 후보를 표시한 열 수다.

| 기준 범위의 BOM 방법 | 전수 Top-1/3 /269 | 최종 Top-1/3 /86 | 최종 비매핑 노출 /942 |
| --- | ---: | ---: | ---: |
| 정확·강한 별칭 | 53/53 | 0/0 | 48 |
| RapidFuzz 포함 운영 추천 | 173/181 | 86/86 | 100 |
| 기존 LightGBM | 134/180 | 0/0 | 153 |
| 기존 HistGradientBoosting | 149/180 | 0/0 | 136 |
| 기존 E5 임베딩 | 0/91 | 0/43 | 457 |
| 기존 HOLD 복구 | 227/269 | 86/86 | 379 |
| 기존 최신 모델 | 227/269 | 86/86 | 379 |
| 기존 BOM 전문 | 227/265 | 86/86 | 379 |
| 이전 BOM 랭킹 / 결합 | 137/182 · 223/269 | 0/0 · 86/86 | 239 · 379 |
| 신규 LambdaRank | 156/156 | 0/0 | 0 |
| 신규 CatBoost YetiRankPairwise | 154/154 | 0/0 | 0 |
| 신규 XGBoost Pairwise | 156/156 | 0/0 | 0 |
| 신규 LambdaRank + 기존 점수 | 199/199 | 43/43 | 43 |
| 계층 안전 게이트 보강 실험 | 202/230 | 86/86 | 0 |

같은 BOM 전수 269개 직접 정답으로 파서 효과를 비교했다. 기본 원본 파서는 RapidFuzz **0/0**, 기존 최신 모델 **8/9**였다. 자동 탐지와 정답 범위는 모두 RapidFuzz **173/181**, 기존 최신 **227/269**로 일치했다. 재고 14열의 최신 모델은 기본 **8/8**, 자동·기준 **14/14**였다. 신규 결합은 재고 기본 0/0, 자동·기준 6/6이다. 최종 분할에는 재고 직접 정답이 없어 독립 재고 성능은 미검증이다.

평면 BOM 재검증은 기준 범위에서 RapidFuzz **9/27·9/27**, HGB **18/27·27/27**, 기존 최신 **16/27·27/27**이다. 신규 결합은 일반 추천 0개, 검토 Top-3에 27개를 유지했다. 국내 반복 BOM 39표의 직접 156열은 새 Ranker가 학습에서 본 템플릿이다. 이 패널에서 신규 결합 156/156은 in-sample이다. SAP 43표에서는 새 결합이 43/86이었다. 기존 최신 모델은 86/86이었다.

신규 결합의 전수 70개 BOM 직접 실패는 자동·기준 경로에서 모두 NO_DIRECT에 눌린 HOLD였다. 해당 70개는 사용 가능한 검토용 Top-3에 남았다. 기본 원본 경로 269개는 분석 범위 없음 194개, 다른 헤더 해석 75개였다. 일부 단위·수치·상하위 식별자가 과거 모델에서 뒤로 밀리거나 다른 업무에서 노출된 사례와 각 열의 후보·형식 반증을 `failure-audit.json` 및 `column-audit.json`에 남겼다. 239개 변환열 중 최종 SAP·기타 최종 출처의 변환 172열에서는 기존 최신이 43열, RapidFuzz가 86열을 노출했고 신규 결합은 0열이었다.

### 추가 학습과 결합

- 학습 2,551열·298표, 그중 새 seed 1,354열을 활용했다. 범위별 직접 정답은 BOM 376열, 재고 12열이다. LightGBM LambdaRank 세 설정, XGBoost Pairwise, CatBoost Pairwise를 각각 실행했다. BOM 후보 쌍 38,265, 재고 20,408쌍이다. Hard negative 가중, 깊이 3~4, 78~130 trees, 학습률 0.03~0.05를 비교했다. BOM LambdaRank는 실제 0.35초, CatBoost 5.19초. 재고는 0.17초, 2.91초. 25개의 개발 파일에서 여러 신규 단독 학습기가 직접 추천을 모두 보류해 모델 선택 근거가 제한됐다. 6:4 결합은 기존 추천과의 비교를 위해 고정했다.
- 두 번째 실험은 직접 후보 순위와 후보 표시 여부를 분리했다. 직접 양성만 학습한 Ranker와 별도 적용 가능성 Logistic 모델을 사용했고, 과거 개발 파일의 해시 절반에서 스태킹을 적합했다. 스태킹의 직접 열은 BOM 18개, 재고 2개다. 다단계 표에서는 레벨 모양을 관측한 뒤 기존 모델과 RapidFuzz가 함께 제시한 구성품 ID·단위만 사용자 검토용으로 표시했다. 그 결과 최종 SAP 직접 86열 Top-1·Top-3 모두 86개, 최종 비매핑 후보 **379→0**, 변환 후보 **43→0**이었다. 이 보강은 최초 비교를 본 뒤 설계한 진단이며 새로운 독립 템플릿 검증은 남았다. 평면 BOM 27개가 다시 HOLD되고 재고는 6/14여서 혼합 정책의 전체 목표는 미달했다.
- 업무 의미 모델은 원본 열·표 문맥 2,551열, 역할 146종으로 학습했다. 최종 의미 정답 1,200열에서 Top-1 **236**, Top-3 **317**이었다. 284열의 역할은 학습 어휘 밖이다. 학습 출처의 Top-1 1,191/1,197과 출처 보정 분할의 0/720을 함께 기록했다. 합성 템플릿의 값과 헤더가 반복되어 출처 밖 일반화가 약함을 확인했다.

### Cross-Encoder, E5 및 Qwen

원본 422표 모두 입력 범위와 문서 신호를 대조해 모델 호출 여부를 결정했다. Cross-Encoder와 E5는 관측 자료의 문서 게이트로 BOM 82표와 재고 3표, 고정 후보 창 676열을 호출했다. 게이트 밖은 동일한 신규 결합으로 처리했다. Qwen은 책당 최대 한 개의 모호한 열을 조사했고 실제 호출은 12열·후보 24쌍이었다. 아래 수치는 이 조건의 최종 BOM 86개 직접 열 기준이다. Qwen은 전체 열에서 모델 단독으로 순위를 정하는 실험을 실행하지 않았다.

| 고정 후보 창 비교 | Top-1/Top-3 /86 | 비매핑 노출 /942 |
| --- | ---: | ---: |
| TinyBERT 사전학습 | 63/70 | 43 |
| 이전 TinyBERT Focal | 86/86 | 43 |
| 이번 자료 TinyBERT Listwise | 86/86 | 43 |
| E5 사전학습 | 43/86 | 43 |
| 이전 E5 마지막 층 학습 | 46/86 | 43 |
| 이번 자료 E5 도메인 학습 | 83/86 | 43 |
| 기존 Qwen LoRA 선택적 적용 | 43/43 | 43 |

TinyBERT는 112열·560쌍, AdamW 0.00013에서 마지막 블록·분류기 198,401개를 갱신했다. 첫/마지막 배치 손실 2.7472/0.0028, 학습 약 1.18초. E5는 112열, hard negatives와 temperature 0.06, AdamW 0.00004에서 마지막 층 1,774,464개를 갱신했다. 첫/마지막 배치 손실 2.0956/1.2655, 학습 약 6.94초. 서로 다른 배치의 손실이며 검증 손실과 분리한다. Qwen CPU FP32는 이전 22,528개 실학습 파라미터를 로딩했고 24쌍 약 11.13초였다. 최종 8개 직접 열을 방문했으나 해당 분할의 결합 Top-3를 높이지 못했다. 첫 신경망 집계에서 다른 스키마의 직접 열까지 분모에 더하는 오류를 수정해 3개 실험을 다시 실행했다.

## 재현 경로

기존 학습 모델과 연구 캐시는 이전 `.artifacts/mapping-research/model-training/`, `.artifacts/mapping-research/bom-ranking/`에서 읽는다. 결과 경로는 별도 `.artifacts/mapping-research/classifier-corpus/`다. 필요한 Python·ONNX·Torch 환경은 [이전 모델 학습 보고서](MAPPING_MODEL_TRAINING_20261125.md)의 환경과 같다.

```powershell
$env:PYTHONPATH='backend;.;scripts;.artifacts/mapping-research/model-training/deps;.artifacts/mapping-research/deps;.artifacts/mapping-research/metrics-deps;.artifacts/mapping-research/onnx-deps'
$env:HF_HUB_OFFLINE='1'
$env:TRANSFORMERS_OFFLINE='1'
$env:PERSISTENCE='disabled'
$env:OMP_NUM_THREADS='2'
$env:OPENBLAS_NUM_THREADS='2'
$corpusPython='.\.venv\Scripts\python.exe'
& $corpusPython -X utf8 scripts/mapping_classifier_corpus.py
& $corpusPython -X utf8 scripts/evaluate_mapping_classifier_corpus.py features
& $corpusPython -X utf8 scripts/evaluate_mapping_classifier_corpus.py train
& $corpusPython -X utf8 scripts/evaluate_mapping_classifier_corpus.py audit
& $corpusPython -X utf8 scripts/mapping_classifier_neural.py cross
& $corpusPython -X utf8 scripts/mapping_classifier_neural.py e5
& $corpusPython -X utf8 scripts/mapping_classifier_neural.py qwen
& $corpusPython -X utf8 scripts/mapping_classifier_refinement.py
& $corpusPython -X utf8 scripts/mapping_classifier_workflow.py
& $corpusPython -X utf8 -m pytest --no-db -q
```

- `original-catalog.json` 논리 SHA-256 `715eb363b3ed9877effe551e5bb7172c702185eeec36dfa929b80cf8ab11d087`.
- `new-seed-catalog.json` 논리 SHA-256 `84e1a7169308e0e0bb056cbcaa60e2b29025ef98c66afd6a1c788718877c4808`. ZIP 메타데이터가 재생성 때 파일 바이트를 바꿀 수 있어 동결 원본과 JSON을 함께 보존한다.
- `isolation.json`에 41개 세부 템플릿과 출처별 학습·개발·보정·최종 분포를 기록했다. `workflow-results.json`에 자동 양식 안내 결과 및 원본 좌표를 포함한 파일별 변환 판정을 기록했다. `registration-audit.json`은 422표 전체의 등록 범위를 기록하며, 대상 스키마가 있는 104표에 직접 표에서 빠진 필수 열과 미확인 변환을 표시한다.
- 초기 정책 SHA-256 `7d11d8936599b4fe29c3452aea64c1fee6ff4e0adfd1b27f0f1fcbf780e7521e`, 이후 계층 진단 `345684fd8e8746b7af05a6e320f8287a374e9b8d8252c534575c04adebcb2915`. 모든 모델별 SHA, 학습 설정, 분할·템플릿별 결과는 `mapping-results.json`, `refinement-results.json`, `neural/*-results.json`에 있다.
- 신규 TinyBERT 갱신 파일 SHA-256 `23354dc87885dd1cf83d89eb0b9c64d530c579f2990fc29215fbde74e918d8c5`, 신규 E5 갱신 파일 `6ed5529eda1a013704c5609d070aa6c44ebab5f9de6865ebfb4439a92b5f762b`. Qwen 이전 어댑터 `823456c141ec6a4d7446b168864c64937ae1e94b5a9da551862e0fab952cf772`.

## 작업 검증

최종 비DB pytest **1,455 통과·69 건너뜀**, 36.12초. 변경 파일 9개의 보안 검사에서 발견 0건이다. 두 코호트 400개 XLSX의 바이트 SHA와 신경망 체크포인트 SHA를 다시 대조했다. Phase 9 공용 원장 SHA-256은 `447e500d6e5eb90b12e72d90dbde28fed477f0960b16288010d621a3dd975ad9`였다. Docker·PostgreSQL·외부 AI API 요청은 0건이다. 연구 폴더와 문서의 Commit·Push는 별도 승인 대기다.
