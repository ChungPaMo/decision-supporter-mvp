# 동결 DB 정답을 사용한 지도학습과 서비스 검증

2026-11-30 KST · 기준 `06f0887` · `feature/e2e-mapping-optimization` · 원본 `f874ddeb`. [동결 정답과 평가 정의](WORKBOOK_DB_GOLD_20261130.md)

## 학습 및 평가 데이터

원본 XLSX 200개, 템플릿 41종, 기준 표 422개, 열 3,605개를 사용했다. 원천 스키마 직접 대상 2,903열과 보호 대상 702열을 채점했다. 기존 운영 직접 필드 283열은 별도 점수다. 저장 정답 7,444행은 변환·승인 이후 SQL 회귀에 사용했다. 원본의 보이는 표에서 특징을 새로 계산했으며 파일명·SHA·템플릿 ID·정답 ID·기대 저장값을 모델에 넣지 않았다. 업무 유형은 입력 전에 확인된다는 전제를 사용했다.

정규화한 헤더 순서에서 같거나 90% 이상 유사한 구조를 먼저 병합하여 템플릿 41종을 40개 그룹으로 분리했다. 5겹 GroupKFold 바깥 평가와 각 학습 폴드 안의 별도 GroupShuffleSplit 보정 그룹을 사용했다. 한 폴드의 학습은 1,367~2,414열, 보정은 561~1,623열이었다. 최종 배포 가중치의 임곗값은 바깥 폴드에서 얻은 예측으로 산정하고 모델 본체를 전체 학습했다. 외부 기업 양식에서의 배포 가중치 성능은 미측정이다.

열 이름·문자열·필드 의미 기술, 같은 필드에 대한 다른 열의 지지, 숫자·일자·단위·계층 값, 주변 열과 행에서 식별자가 공유되는 정도를 후보별 특징으로 사용했다. 비교에는 같은 표에서 자주 혼동한 의미 후보를 어려운 음성으로 더 높은 비중을 주는 학습, 다중 역할 분류, 후보 쌍 분류, LambdaRank, 별도 추천 게이트, 앙상블이 포함된다. 양식군 분리 학습으로 만든 별칭만 검색에 사용했다. 기존 서비스 별칭과 기존 Relational SketchMatcher/HGB에는 원본 노출 이력이 있으므로 전체 원본 회귀에서 따로 비교했다. E5·BGE·Cross-Encoder는 기존 공개 체크포인트로 추론했다.

처음에는 적합 단계의 별칭을 같은 학습 표에서 얻어 모델이 이미 본 표현에 과하게 의존했다. 학습 행의 특징도 해당 양식군을 제외한 별칭으로 다시 계산하자 로지스틱 정답 1,272→2,165, 오추천 237→150, 과다 보류 1,456→647로 개선됐다. 590개의 등록 정책 라벨을 물리 범위 473개에 묶어 대상 테이블 집합과 등록·변환·보류 상태도 로지스틱으로 학습했다. 각각 353/473과 317/473이 맞아 최종 등록 판단에는 기존 검증을 사용한다.

## 양식군 분리 결과

오추천은 직접 대상의 잘못된 필드와 보호 대상 추천을 합한다. 과다 보류의 분모는 직접 대상 2,903열이다. Top-3는 후보 검색 진단에 사용하며 정확 추천과 분리한다.

| 방법 | 정확 | 오추천 | 과다 HOLD | 정상 HOLD | 정밀도 | Top-3 정답 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 학습 폴드 별칭·문자열 기준 | 2,046 | 223 | 706 | 630 | 90.17% | 2,572 |
| 로지스틱 후보 쌍 | 2,165 | 150 | 647 | 643 | 93.52% | 2,705 |
| LightGBM 후보 쌍 | 2,033 | 274 | 654 | 644 | 88.12% | 2,710 |
| LightGBM과 별도 추천 게이트 | 581 | 146 | 2,196 | 682 | 79.92% | 2,710 |
| CatBoost | 1,692 | 231 | 1,045 | 637 | 87.99% | 2,668 |
| HistGradientBoosting | 1,675 | 186 | 1,084 | 660 | 90.01% | 2,626 |
| XGBoost | 1,932 | 90 | 897 | 686 | 95.55% | 2,712 |
| LightGBM LambdaRank | 1,290 | 168 | 1,462 | 685 | 88.48% | 2,619 |
| 표·행 관계와 HGB | 2,075 | 147 | 730 | 653 | 93.38% | 2,679 |
| 로지스틱 업무 역할 다중 분류 | 275 | 189 | 2,469 | 672 | 59.27% | 2,207 |
| 트리 앙상블 | 2,131 | 263 | 599 | 612 | 89.01% | 2,682 |
| E5 기존 체크포인트 | 531 | 97 | 2,347 | 630 | 84.55% | 2,504 |
| BGE Q4 기존 체크포인트 | 697 | 239 | 2,132 | 537 | 74.47% | 2,546 |
| E5·BGE·문자열 합집합 Cross-Encoder | 192 | 74 | 2,676 | 663 | 72.18% | 2,641 |

직접 대상 전체에서 정밀도 95%와 과다 보류율 10% 미만을 동시에 만족한 단독 학습 방법은 없었다. XGBoost는 정밀도를 충족했으나 과다 보류가 30.90%다. 로지스틱의 전체 Recall은 74.58%, 과다 보류는 22.29%였다. E5/BGE/교차 판별의 로컬 CPU 전체 성능 측정 시간은 각각 3.40/15.82/42.55초다. 기존 직접 매핑 회귀 283열에서 기존 SketchMatcher는 283정답·보호 대상 오추천 93, 기존 HGB는 202정답·보호 대상 오추천 43·과다 보류 81, 서비스 업무 검증 결합은 283정답·오추천 0을 기록했다.

## 실제 서비스에서 채택한 제한적인 모델

별칭과 명시 매핑이 완성된 기존 경로를 먼저 처리한다. 필수 열 셋 이상 중 하나만 불확실하고 표 스키마가 유일할 때 보완 모델을 평가한다. 원본 단위·점으로 표시된 BOM 레벨·날짜 형식 같은 근거가 남은 열 하나에서만 관측돼야 한다. 로지스틱 점수도 충족하면 `SUPERVISED_MODEL`, `review_required=true`와 모델 SHA를 기록한다. 원천 업무 자료의 확정·명시 승인·등록 검증은 이전과 같다. BOM 승인 개정이나 재고 기준일을 추천 또는 생성하는 기능은 이 모델의 입력과 출력 범위 밖이다.

기존 원본에서 하나의 필수 열에 대한 별칭 조회를 가린 경우와 해당 열을 후보에서 제외한 대조를 만들었다. 원본 바이트와 정답은 유지했다. 넓은 한 열 복구 실험은 정답 있는 850개와 대상 없는 대조 850개였다. 로지스틱은 498정답·160오추천·281과다 보류로 적용 기준에 미달했다. 교차 적합과 유일한 형식 근거를 적용한 좁은 범위에서는 로지스틱·LightGBM·문자열이 모두 198정답·0오추천·0과다 보류, 대조 198/198 정상 보류였다. 모델을 실제 경로에 연결하되 세 방법 사이의 추가 정확도 차이는 관측되지 않았다. 로지스틱은 4 KB의 가중치와 표준 Python 계산으로 독립 판단을 제공하므로 이 범위에 적용했다.

최종 로지스틱을 원본에서 파생한 1,700개 조건의 후보 쌍 2,316개로 학습했다. 적합 시간은 약 0.04초다. 가중치의 SHA-256은 `310fc3ad64f6e468d3db2edfb44eb64d84a571718d6a7da5b29a1451d28e2f7c`다. 검증된 가중치 바이트를 확인해 로딩하며 `WORKBOOK_REFERENCE_MODEL_ENABLED=false`로 기존 경로를 사용할 수 있다. [배포 가중치](../backend/app/ingest/reference_anchor_v1.json)

신규 Solar 호출·비용은 0회·USD 0이다. 이전 별도 합성 표 4개에서 Preview·Mini·Pro가 낸 결과는 보존했으며 이번 양식군 점수 또는 학습 정답으로 합치지 않았다. 같은 승인 값이 없는 업무 정보를 여러 모델 판단으로 확정하지 않는다. 기존 Solar 허용 목록·비용 가드와 운영 Evidence Fusion을 유지했다. 적응형 이력 기능은 별도 브랜치에 있다. [기존 Preview·Mini·Pro 실측](WORKBOOK_REFERENCE_SCHEMA_20261130.md#같은-원본에서-모델-비교)

## FastAPI·PostgreSQL 결과

| 원본 200개 실DB 회귀 | `06f0887` | 신규 모델 활성 |
| --- | ---: | ---: |
| 직접 / 확장 매핑 정답 | 283/283 · 2,903/2,903 | 283/283 · 2,903/2,903 |
| 변환 미리보기 값 일치 / 필수 위치 일치 | 3,074/3,074 · 1,311/1,311 | 3,074/3,074 · 1,311/1,311 |
| 원천 SQL 정밀도 / Recall | 100% / 100% (7,444행) | 100% / 100% (7,444행) |
| 정상 보류·부분 보류 | 109/109 | 109/109 |
| 과다 보류 / 전체 확인 필요 | 0/385 · 119/590 | 0/385 · 119/590 |
| 실제 승인 배치 | 385 | 385 |

FastAPI TestClient와 격리 PostgreSQL 16.6에서 검증했다. 보류 전체는 20.17%이며 원본의 업무 승인 근거가 필요한 항목을 유지했다. 전체 원본의 자연 입력에서 학습 보완 경로 실행은 0건이었다. 실제 경로 검증에서는 원본 `BOM_2027-01.xlsx`의 `Level` 별칭 조회만 일시적으로 가렸다. 모델이 C열을 추천하고, 승인 전 조회 0행과 잘못된 원본 SHA 승인 요청 409를 확인했다. 명시 승인 이후 PostgreSQL의 6행이 정답과 일치했다. 12회 API 응답의 P50/P95는 68.3/355.6ms다. OpenAPI, TypeScript 검사, Vite 빌드, 비DB pytest 1,614건을 통과했고 69건을 건너뛰었다.

## 선행연구 적용

- IBM의 후보 재순위화와 쿼리 그룹 기준 LambdaRank, Microsoft LSM의 증거 특징과 분리 게이트를 직접 비교했다. 현재 자료에서 별도 게이트의 전체 Recall 저하를 확인했다. [IBM](https://research.ibm.com/publications/heterogeneous-data-integration-by-learning-to-rerank-schema-matches) · [Microsoft](https://www.microsoft.com/en-us/research/wp-content/uploads/2022/12/icde_schema_matching.pdf)
- Sherlock의 열 값 프로파일, Sato의 표 문맥, Doduo의 열 간 관계를 숫자·날짜·단위 분포, 주변 열, 동시 행 코드의 지지로 구현했다. HGB에서 표 관계를 추가하면 1,675→2,075 정답이었다. [Sherlock](https://arxiv.org/abs/1905.10688) · [Sato](https://arxiv.org/abs/1911.06311) · [Doduo](https://arxiv.org/abs/2104.01785)
- Magneto와 ReMatch의 검색·재순위 분리, Matchmaker의 후보 합집합과 신뢰도 분리, JevNexus의 후보별 증거 및 충돌 확인을 비교했다. 후보 합집합은 실제 교차 판별에 사용했고, 후보 제공과 승인 가능성은 독립 평가했다. 논문 체크포인트와 서비스 구현의 절대 성능을 비교하지 않았다. [Magneto](https://www.vldb.org/pvldb/vol18/p2681-freire.pdf) · [ReMatch](https://arxiv.org/abs/2403.01567) · [Matchmaker](https://proceedings.mlr.press/v267/seedat25a.html) · [JevNexus 프리프린트](https://arxiv.org/abs/2610.09487)

## 재현

`backend`·`scripts`를 `PYTHONPATH`에 포함한다. 로컬 ONNX 캐시를 비교할 때 기존 `.artifacts/mapping-research/onnx-deps`도 포함한다. 알고리즘별로 저장한 결과와 실DB 원천 기록은 [측정 결과](WORKBOOK_SUPERVISED_MAPPING_SCORES_20261130.json)에 요약했다.

학습 환경은 Python 3.11.9, NumPy 2.4.6, scikit-learn 1.9.1, LightGBM 4.7.0, CatBoost 1.2.10, XGBoost 2.1.4, RapidFuzz 3.14.6이다. 저장·추론 경로에는 학습 라이브러리를 추가하지 않았다.

```powershell
python scripts/train_workbook_db_mapping.py contracts/examples/workbook_db_gold_f874ddeb.json.gz .artifacts/workbook-oof.json --cross-fit-features
python scripts/train_workbook_db_mapping.py contracts/examples/workbook_db_gold_f874ddeb.json.gz .artifacts/workbook-routes.json --gates-only
python scripts/train_workbook_anchor_mapping.py contracts/examples/workbook_db_gold_f874ddeb.json.gz .artifacts/workbook-anchor.json --witnessed --cross-fit-features --weights .artifacts/workbook-anchor-v1.json
python scripts/evaluate_workbook_db_neural.py contracts/examples/workbook_db_gold_f874ddeb.json.gz .artifacts/mapping-research/models .artifacts/workbook-neural.json
python scripts/capture_workbook_db_results.py contracts/examples/workbook_db_gold_f874ddeb.json.gz .artifacts/workbook-supervised-db.json --probe-learned
python scripts/score_workbook_db_gold.py contracts/examples/workbook_db_gold_f874ddeb.json.gz .artifacts/workbook-supervised-db.json .artifacts/workbook-supervised-score.json
```

DB 재현은 [이전 검증](WORKBOOK_DB_GOLD_20261130.md#재현)의 전용 PostgreSQL 16.6과 0011에서 실행한다. 신규 합성 XLSX는 생성하지 않았다. 학습용 조건은 같은 원본을 다른 근거 범위로 읽었다.
