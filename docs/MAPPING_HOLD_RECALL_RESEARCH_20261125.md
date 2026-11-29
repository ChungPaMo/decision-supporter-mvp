# 제조업 컬럼 매핑 · 과다 HOLD 회수 연구

2026-11-25 KST · 김대영 · 보조 Windows PC · 코드 기준 [`d62bd84`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/d62bd84e01728d2864028f1dfd0f41be2ceb249f). 원격 [`27f605d`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/27f605d)의 변경 목록을 확인했다. 원격과 로컬 미커밋 브라우저 변경이 같은 진행 문서를 수정해 기존 작업 트리에서 병합하지 않았다. 연구에 사용하는 `scripts/`, `backend/`, `contracts/`는 두 커밋에서 동일하다.

## 결과 요약

독립 합성 60문서·632열 중 직접 매핑 정답 376열에서, 기존 Phase 6의 표시 후보는 Top-1 165개였다. 두 단계 로컬 검토 정책은 **Top-1 317개(84.31%), Top-3 346개(92.02%)**를 제공했다. 기존 정답 165개를 모두 첫 후보로 유지했고, 기존 직접 HOLD에서 정답을 Top-1으로 152개, Top-3으로 181개 되찾았다. **추천 목표 Top-1 90%와 Top-3 99%는 미달**이다. LightGBM 이진 모델의 필터 전 Top-3은 376/376이었으나 형식·역할 게이트를 적용하면 365/376이었다. 필터 전 후보 검색률을 등록 가능한 추천율로 해석하지 않는다.

## 재현한 기준선과 열별 실패

동결한 Phase 5 HGB + BM25 예시 2개 정책과 Phase 6 `A15_no_alias` 정책을 기존 학습 입력에서 다시 만들었다. 기존 데이터·정책 provenance를 대조했고 실제 집계가 각각 557정답·6오추천, 510정답·27오추천으로 일치했다. 각 문서의 CSV SHA와 원본 열명, 샘플 값 전부, 원본 좌표에 해당하는 열 번호, 형식·단위 프로파일, 주변 열과 제목, 라벨, 원시 최대 Top-10 및 재순위 Top-5 점수, 적용된 제약, 최종 판정과 첫 실패를 전수 출력했다. 합성 CSV의 시트 표기는 `CSV`다. 평가 panel에 없는 시트·발생 시점은 추정하지 않았다.

| 고정 회귀 패널 | 전체 문서 / 열 | 직접 정답 / 추천 정답 | 직접 HOLD | 직접 HOLD에 이미 존재한 원시 정답 Top-1 / 3 / 5 |
| --- | ---: | ---: | ---: | --- |
| Phase 5 | 180 / 1,536 | 1,045 / 557 | 482 | 384(79.67%) / 470(97.51%) / 476(98.76%) |
| Phase 6 | 200 / 1,736 | 1,175 / 510 | 647 | 424(65.53%) / 527(81.45%) / 624(96.45%) |

Phase 5의 기존 귀속 순서에서 직접 HOLD 482건은 **신뢰도 450, 원시 Top-3 누락 12, 순위 10, 충돌·스코프 10**이다. Phase 5 동결 정책이 사용한 BM25 예시 가산 점수의 필터 전 Top-1/3/5 직접 HOLD 정답은 387/471/482였다. Phase 6의 비정답 665건에는 직접 HOLD 647건과 직접 열 오추천 18건이 포함된다. 첫 실패는 신뢰도 376, 후보 검색 138, 충돌 66, 순위 55, 역할 30이다. 역할 차단 30건은 `SOURCE_ROLE_CONFLICT` 25건과 `NEEDS_TRANSFORM` 5건이었다. BOM은 직접 HOLD 245건 중 후보 누락이 120건이고, 재고는 138건 중 신뢰도 102건과 역할 25건이 집중됐다. Phase 6의 필터 전 재순위 점수에서는 직접 HOLD 647건 중 633건이 Top-3에 들어 있었다.

| 기존 Phase 6 사례 | 관측 | 개선 검증 |
| --- | --- | --- |
| BOM-01 첫 열 `Ingredient row part reference`, `RM24.0` 등 | `component_id`가 원시 4위, 재순위 점수 0.806. Top-3 후보 제한이 먼저 탈락시켰다. | 독립 쌍 점수와 Top-5 확대 |
| BOM-01 다섯 번째 열 `Composition enabled for use`, `TRUE` | `is_active`가 원시 1위, 최종 점수 0.512로 기존 신뢰도 0.64 미달 | 형식 근거가 있는 저신뢰 후보 표시 |
| 재고-02 첫 열 `Reserved units excluded from free stock`, `48/64/52` | `allocated_qty`가 원시 3위, 재순위 1위였으나 역할 제약 탈락 | 선점분과 공제 후 잔량의 긍정·반대 증거를 검토 |
| BOM-02 열 15 `Finished article record number`, `SX25.0` 등 | `product_id`와 `component_id`의 재순위 0.149/0.148, 공동 배정 충돌 | 대상 필드에서 노출된 원본 열을 역검색하고 사람이 확인 |
| BOM 손실률 → 소요량 | `scrap_rate → qty_per` 18건을 재현 | 동일 소수 값에서 손실 비율과 단위당 소요량 표현만 바꾸는 대조를 별도 실행 |

열별 증빙은 `.artifacts/mapping-research/hold-recall/` 아래 `phase5-column-audit.jsonl` 1,536행과 `phase6-column-audit.jsonl` 1,736행, 원인·필드·업무별 집계는 `historical-audit.json`에 있다. 정상 HOLD·잘못된 문서 경로·변환 필요는 직접 HOLD 분모에서 제외했다.

### 원인별 소거

아래는 기존 패널을 사후 진단한 결과다. 모든 항목은 연구용 재생이며 대량 자동 선택에는 별도의 검증이 필요하다.

| 분할 | 조건 | 정답 | 오추천 | 정상 HOLD에 추천 |
| --- | --- | ---: | ---: | ---: |
| P5 | 동결 기준 | 557 | 6 | 0 |
| P5 | 신뢰도 조건 제거 | 901 | 70 | 37 |
| P5 | 중복 선택 제거 | 567 | 19 | 3 |
| P5 | 원시 Top-1 그대로 | 944 | 592 | 491 |
| P6 | 동결 기준 | 510 | 27 | 9 |
| P6 | 신뢰도 0.55 / 0.44 / 0.32 | 517 / 587 / 635 | 28 / 34 / 42 | 9 / 9 / 11 |
| P6 | 신뢰도 조건 제거 | 886 | 122 | 49 |
| P6 | 마진만 제거 | 510 | 27 | 9 |
| P6 | 역할 차단 제거, 형식 유지 | 510 | 27 | 9 |
| P6 | 형식 차단 완화, 의미 유지 | 510 | 43 | 25 |
| P6 | 중복 조정 제거 | 527 | 81 | 60 |
| P6 | 동결 정책에서 후보 3→5 | 530 | 27 | 9 |
| P6 | 원시 Top-1 그대로 | 880 | 856 | 561 |

P6 신뢰도 제거는 직접 정답률을 43.40%에서 75.40%로 높였고 오추천 95건을 추가했다. 후보 확대만으로 추가된 20정답에는 오추천 증가가 없었다. 이 차이 때문에 첫 개선 경로는 후보 노출과 정밀 기본값을 분리한다.

## 새로운 분할과 모델 비교

4개 분할을 비표준 헤더·양식군 단위로 분리했다. 각 분할의 문서 수는 Train 45, Development 35, Calibration 35, Independent 60이다. 직접·의미·변환 라벨을 구분하고 각 원본 CSV와 panel SHA를 기록했다. 선택과 보정에는 Independent를 사용하지 않았다. Independent 양식은 영어 중심이며 한국어·한영혼합·약어는 앞선 분할과 별도 대조 표본에 포함된다. 직접 매핑 모델은 기존 5개 유형을 비교했다. 복수 시트·헤더는 별도 재현용 변환 실험이다.

- Phase 6 순위 점수·HGB를 기준으로 Exact, RapidFuzz 쌍 점수, 문자 n-gram, BM25, Logistic, HGB, 어려운 양성/음성 가중 HGB, 대상 역순위, 필수 필드의 공동 배정, 두 단계 매핑 가능성 분류를 비교했다.
- LightGBM 이진·LambdaRank·focal loss, CatBoost PairLogit, HGB·LightGBM·focal의 Top-3 합집합, 로컬 캐시의 고정 E5 ONNX를 독립 panel에서 별도 측정했다. E5 원본 encoder를 CPU로 실행했고 학습은 재수행하지 않았다. 새로운 원격 요청은 0건이다.
- Development의 오프스키마 후보 노출률 20% 이내에서 Top-1·Top-3 수를 기준으로 두 단계 `two_stage`와 후보 경계 0.06을 선정했다. 신규 매핑 가능성 판별기와 필드 쌍 점수를 각각 학습해 곱한다. 음성 가중과 결합은 비교군과 함께 검증했다.

| 방법 | 층위 | Top-1 / 3 / 5 정답 수 (직접 376) |
| --- | --- | ---: |
| 기존 Exact/RapidFuzz | 표시 | 117 / 117 / 117 |
| 기존 Phase 6 | 표시 | 165 / 165 / 165 |
| RapidFuzz 쌍 점수 | 원시 | 157 / 258 / 326 |
| 문자 n-gram / BM25 | 원시 | 167 / 278 / 346 · 167 / 281 / 346 |
| Phase 5 HGB / Phase 6 전후보 점수 | 원시 | 289 / 358 / 370 · 323 / 361 / 373 |
| Logistic 전체 / 문맥·역순위 특징 제외 | 원시 | 331 / 367 / 376 · 297 / 354 / 373 |
| HGB / 어려운 쌍 가중 HGB | 원시 | 303 / 373 / 376 · 305 / 373 / 376 |
| LightGBM 이진 / LambdaRank / focal | 원시 | 317 / 376 / 376 · 308 / 367 / 370 · 320 / 373 / 376 |
| CatBoost PairLogit / Top-3 합집합 RRF | 원시 | 319 / 365 / 373 · 311 / 372 / 376 |
| E5 헤더 / 헤더+이웃 | 원시 | 197 / 292 / 334 · 81 / 203 / 291 |
| LightGBM 이진 / focal | 형식·역할을 통과한 후보 | 314 / 365 / 365 · 325 / 365 / 365 |
| 기존 결과 보존 + 보류 전용 / 양방향 공동 재배정 | 비교용 검토 후보 | 320 / 352 / 352 · 318 / 352 / 352 |
| 동결 두 단계 정책 | 검토+기본 후보 | **317 / 346 / 346** |

표의 원시 후보는 정답 위치 진단에 사용한다. 사용자가 볼 후보 상한은 선두 1개와 대안 최대 4개다. Top-10·전체 후보 및 필수 필드 성능, 학습·추론 시간, 가중치와 점수 지문은 JSON 결과에 보존했다. 로컬 두 단계 경로는 60문서의 프레임 구축과 여러 점수 비교에 약 1초를 사용했다. E5 미캐시 헤더·이웃 인코딩의 고유 문자열당 관측 P50은 각각 5.12/13.38ms였으며 원격 또는 화면 지연이 아니다.

같은 Train에서 LightGBM의 원시 저점수 양성 샘플을 3배 복제한 비교군은 Top-1 310, Top-3 376이었다. 이진 기본 317/376 대비 선두는 감소했다. 별도 Logistic의 업무별 전문 모델은 공통 모델의 305/362에서 305/349로 감소했다. 공통 모델에 추가되는 값·타입 특징 제거는 293/321, 주변 열·관계 제거는 306/349, 헤더 제거는 301/359, 별칭 특징 제거는 321/370이었다. 기존 HGB 점수를 유지한 상태의 증분 비교이므로 모든 헤더·값 정보를 완전히 제거한 결과는 아니다.

값과 주변 표를 고정하고 업무 표현만 바꾼 8쌍에서 직접 후보 Top-1은 11/12, Top-3는 12/12였다. 손실률/소요량 4개는 선두가 맞았다. `예약포함 전수 수량`은 `allocated_qty`가 먼저 표시됐고, 발주량과 개별 거래일에도 검토 후보가 남았다. 4개 정상 HOLD 중 2개에서 이 문제가 발생했다. 이 16문서는 훈련에 쓰지 않은 진단 표본이다. `contrast-results.json`에서 각 쌍의 제약과 후보를 확인할 수 있다.

## 기본 추천과 사용자 검토

Calibration 35문서에 공통 임곗값, 엔터티·필드별 임곗값, 점수+마진 Logistic과 Isotonic을 비교했다. Logistic 방식의 Calibration 목표 정밀도 90%에서 96정답·10오추천, 95/98/99%에서 각각 82정답·0오추천을 얻었다. 해당 동결 경계를 Independent에 옮기면 각각 212정답·22오추천과 137정답·0오추천이다. 업무별 기준은 194정답·13오추천, 필드별 기준은 137정답·0오추천이었다. 표본 수가 작아 공통 95/98/99%가 같은 커트라인 0.88로 묶였으며 데이터 분포가 바뀌면 동일한 위험을 보장할 근거가 없다. 0.5–0.6 구간 정답은 25/81, 0.8–0.9는 99/121, 0.9–1.0은 102/102였다. 후보 점수와 실측 정답률을 분리해 표시한다.

| 신호 | 독립 60문서 |
| --- | --- |
| Phase 6에서 아무 후보 없이 직접 입력할 열 | 211 |
| 선두 후보 틀림 또는 없음 / Top-3 정답 없음 / Top-5 정답 없음 | 59 / 30 / 30 |
| 기본 추천 검증 / 저신뢰 검토 | 137정답·0오추천 / 270검토 열 |
| 저신뢰 검토의 Top-1 / Top-3 정답 | 180 / 209 |
| 직접 대상이 아닌데 검토 후보 노출 | 52/256. 기본 추천으로 선택한 건 0 |
| 필수 필드 선두 후보 / 완전 매핑 후보 문서 | 230/300 · 14/60. Phase 6은 129/300 · 0/60 |
| 기존 결과와 새 선두가 일치할 때 기본 선택 유지 | 사후 탐색 173정답·0오추천. 165 기존 정답 보존 및 8건 추가 |

후보 선택으로 해결할 수 있는 양만 계산했다. 211→30은 정답이 보이는 후보를 사용자가 올바르게 골랐을 때의 직접 입력 대체 가능량이다. 화면 작업시간이나 실제 클릭 수는 측정하지 않았다. 정밀 기본값만 사용한 완전 문서는 0/60이므로 사용자 검토가 여전히 필요하다.

연구 DTO는 `HIGH_CONFIDENCE`, `REVIEW_REQUIRED`, `TRANSFORM_REQUIRED`, `NO_MATCH`, `UNRESOLVED`와 문서 수준 `MISSING_REQUIRED_FIELD`를 구분한다. 원본 이름·SHA·열·합성 값·신뢰도·긍정 근거·대조 근거를 담는다. 필수 필드에서 후보를 찾지 못한 18건 중 원본에 실제 정답 열이 있는 경우가 11건이었다. 이 상태는 후보 부재의 확인 요청이며 실제 값 부재 판정이나 값 생성을 허용하지 않는다. 최초 형식 기반 분기는 변환 정답 3개를 놓치고 정상 HOLD 5개를 변환으로 분류했다. 명확한 BOM 손실 의미와 리터럴 퍼센트가 모두 있는 사례로 제한한 사후 실험에서는 3개를 잡았고 다른 변환은 제안하지 않았다. 다른 양식으로 일반화하려면 별도 검증이 필요하다. `approval_available=false`다. [연구 DTO·미리보기](../scripts/mapping_hold_recall_workflow.py)

## 표준 양식과 재사용

- 제품·자재·BOM·재고·판매 원장·월별 수요·CAPA(3구성)·Routing·예정 입고의 11개 헤더 양식을 추출했다. 기존 등록 계약의 필수·선택 필드, 표준 헤더, 알려진 한글 별칭, 타입/제약과 예시를 연결했다. 표준 필드·필수 커버리지·값 타입으로 비교한 기존 공개 합성 9개 예시에서 Top-1 양식 9/9였다. 이는 표준 예시 검증이며 새로운 기업 양식 분류율을 뜻하지 않는다.
- 설명 시트, 병합 제목, 다중 행 머리글을 포함한 합성 XLSX에서 지정한 시트·행·열로 원본 6값을 그대로 복사했다. `000017`·`000018`과 소수 자릿수를 보존했다. 원본에 없는 `item_type`·`as_of_date`는 비워 검증 오류 4건이 남았다.
- 기존 합성 BOM 값 28개를 그대로 복사해 검증 0오류를 확인했다. 별도 합성 변형에서는 `5%→0.05`, `KG→kg`, 날짜 `YYYY/MM/DD→YYYY-MM-DD`를 명시 선택으로 수행했다. 24값 유지·4값 변환·0오류, 원본 SHA와 셀 출처를 남겼다. 공식 판매 원장 **86,214행→498행** 정답 일치·원본 보존 회귀도 기존 자료로 다시 통과했다. 등록과 승인은 별도 절차다.
- 기존 확인 매핑 재사용을 재검증했다. 동일·열 순서 변경은 4/4, 열 추가의 유사 재사용은 기존 4열만, 헤더 이름 변경은 0열이었다. 수량값이 통화 문자열로 변하면 해당 재사용은 차단됐다. 다른 회사/데이터셋, 스키마 변경, 만료, 잘못된 업무 경로는 0건이다. 반면 의미만 틀리고 타입이 맞는 확인값은 다시 후보에 나타났다. 기억값은 후보로 제한하고 충돌·정정 이력을 새 원본 검토에 포함한다.

## 이전 연구와 외부 근거

| 범위 | 이미 실행한 연구와 한계 |
| --- | --- |
| Phase 1–3 | 로컬 RapidFuzz, LightGBM, HGB, E5·일부 BGE/Qwen 임베딩, Solar·문서 AI 표본 및 고정 130/100 문서를 검토했다. 전체 문맥을 끝까지 실행하지 않은 임베딩 구성은 미실행으로 유지한다. [종합 연구](MAPPING_COMPREHENSIVE_RESEARCH_20261124.md) · [Phase 2](MAPPING_UPSTAGE_AND_FINAL_COMPARISON_20261124.md) · [Phase 3](MAPPING_FINAL_ARCHITECTURE_EVALUATION_20261124.md) |
| Phase 4–6 | Phase 4는 API 연결·재생·검증 경계, Phase 5는 HGB/업무 증거/보류 기준, Phase 6은 논문 아이디어의 경량 로컬 순위·분할 보정을 비교했다. 상세형 연구 코드와 실제 API 호출은 별개다. [API 기반](UPSTAGE_BACKEND_INTEGRATION_20261124.md) · [Phase 5](MAPPING_ACCURACY_OPTIMIZATION_20261124.md) · [Phase 6](MAPPING_RESEARCH_PAPER_BENCHMARK_20261124.md) |
| Phase 7–9 | Phase 7은 실제 로컬 Qwen 호출과 소형 DSPy 최적화를 비교했다. GEPA는 상한 도달로 일부 미확정이다. Phase 8은 Solar 3모델·5방식·2문서의 30응답까지 실행했다. Phase 9-A는 고정 계획과 승인 상태를 유지한다. 해당 동결 Holdout 파일을 열거나 학습·최적화하지 않았다. [Phase 7](MAPPING_LLM_PAPER_OPTIMIZATION_20261124.md) · [Phase 8](MAPPING_SOLAR_PHASE8_20261124.md) · [Phase 9](MAPPING_SOLAR_ADVANCED_OPTIMIZATION_20261124.md) |

| 문헌·공개 구현 | 발표·평가와 이번 적용 |
| --- | --- |
| Matchmaker / ReMatch | ICML 2025 Matchmaker는 MIMIC·Synthea→OMOP에서 ReMatch의 Top-1 42.5/50.5% 대비 62.2/70.2%를 보고했다. ReMatch는 2024 retrieval+LLM 연구다. 데이터에 직접 접근하지 않는 후보 수집을 참고해 양방향 후보를 로컬 모델로 실험했다. 원본 LLM 실행과 Matchmaker 전체 코드 라이선스 확인은 이번 범위에서 미실행이다. [Matchmaker](https://proceedings.mlr.press/v267/seedat25a.html) · [ReMatch](https://arxiv.org/abs/2403.01567) |
| JevNexus / Magneto | JevNexus 2026 preprint는 GDC-SM·Valentine에서 Hits@1 0.903→0.909, 평균 123.452→15.929초를 보고했다. Hits 차이는 통계적으로 유의하지 않았다. PVLDB 2025 Magneto는 학습 MPNet+LLaMA에서 GDC MRR 0.860을 보고했다. 공개 MIT·Apache-2.0 구현의 전체 GPU/LLM을 다시 훈련하는 대신 후보 제한·독립 판별·역순위와 필요한 경우의 공동 배정을 비교했다. [JevNexus 전문·코드](https://arxiv.org/html/2610.09487v1) · [Magneto 전문](https://arxiv.org/html/2412.08194v2) · [Magneto 코드](https://github.com/VIDA-NYU/magneto-matcher) |
| ConStruM / LLMatch | ConStruM 2026 preprint v3의 HRS-B·PSID-B에서 전체 문맥 84.3%→구조 대조 조합 95.4%. APWeb-WAIM 2025 LLMatch의 SchemaNet bank1–bank2 F1 0.74→0.85. 두 방식의 전체 공개 실행·라이선스는 기존 보고서에서 확인된 범위만 사용했다. 이번에는 인접 열·의미 역할 특징을 결합해 CPU에서 검증했다. [ConStruM](https://arxiv.org/html/2601.20482v3) · [LLMatch](https://arxiv.org/html/2507.10897v1) |
| SelectiveNet / Learning to Defer / CRC | SelectiveNet ICML 2019는 CIFAR-10 목표 커버리지 75%에서 실현 80.17%, 비교법 64.16%를 보고했다. ICML 2020 Learning to Defer의 사용자 오류 비용과 ICLR 2024 CRC의 교환가능 표본 위험 제어를 비교했다. 제조업 평가에는 실제 사용자 오류율과 교환가능성이 확인되지 않아 단일 지표 개선으로 보증하지 않는다. 원 논문 훈련 미실행. [SelectiveNet](https://proceedings.mlr.press/v97/geifman19a/geifman19a.pdf) · [Learning to Defer](https://proceedings.mlr.press/v119/mozannar20b.html) · [CRC MIT 구현](https://github.com/aangelopoulos/conformal-risk) |
| SATO / Sherlock / Focal Loss | VizNet 기반 SATO는 가중/macro F1 0.925/0.735를 보고했고, Sherlock의 공개 연구는 78유형의 가중 F1 0.89였다. 단위와 주변 열의 결합을 경량 특징으로 구현했다. ICCV 2017 RetinaNet은 COCO에서 AP 39.1을 보고했다. 이 수치를 컬럼 연구로 전용하지 않고 해당 focal 손실을 LightGBM 쌍 판별에 적용했다. [SATO 전문](https://arxiv.org/abs/1911.06311) · [Sherlock](https://arxiv.org/abs/1905.10688) · [Focal Loss](https://openaccess.thecvf.com/content_iccv_2017/html/Lin_Focal_Loss_for_ICCV_2017_paper.html) |
| Valentine / 순위 학습 / 사용자 확인 | Valentine ICDE 2021의 실제·합성 관계별 top-k 평가와 COMA 양방향 매칭, IBM의 후보 순위 학습을 검토했다. 로컬 LightGBM과 CatBoost를 실제 실행했다. Dromo·Flatfile의 검토/오류 정정, Power Query의 표준 샘플 변환을 확인해 화면에서 후보 확인과 변환 근거의 분리 방식에 반영했다. 서비스는 실제로 호출하지 않았다. [Valentine 구현](https://github.com/delftdata/valentine) · [IBM 연구](https://research.ibm.com/publications/learning-to-rerank-schema-matches) · [LightGBM](https://lightgbm.readthedocs.io/en/stable/pythonapi/lightgbm.LGBMRanker.html) · [CatBoost](https://catboost.ai/docs/en/concepts/loss-functions-ranking) · [Dromo](https://developer.dromo.io/faqs) · [Flatfile](https://support.flatfile.com/articles/7763163677-importing-data-with-flatfile-overview) · [Power Query](https://learn.microsoft.com/en-us/power-query/combine-files-overview) |

### 캐시 연구와 남은 외부 실행

Phase 3 Final 130·Confirmatory 100문서의 기존 요청·응답 캐시를 읽기 전용으로 다시 채점했다. Mini 업무 지식→Pro HOLD 복원은 Final 571→638정답 및 27→41오추천, Confirmatory 348→430정답 및 49→56오추천이었다. 기존 정답 손실은 양쪽 0이다. 검토 후보로 유용할 가능성을 보이지만 확정 추천의 정밀도가 떨어졌다. 다른 사전 캐시 일치·정제 비교는 `solar-cache-replay.json`에 남겼다.

**NOT_RUN** — 현재 입력에 대한 새 Solar Mini·Pro·Mini 4.5 요청, 새 Generator–Verifier·Pointwise/Pairwise/Listwise·DSPy 최적화 호출, BGE/Qwen 새 전체 인코딩·fine-tuning, 원 논문 전체 학습, 사용자 실험. 현재 PC의 허용 범위와 기존 캐시에 없는 새 입력을 근거로 제한했다. 기존 Phase 7/9 빌더와 공용 비용 경로를 재사용하며, 최신 원장·동결 요청과 새 전송 범위 확인 뒤 승인된 다음 실험에서 비교한다. 추가 로컬 연구로 제목·시트·단위·셀 형식을 완전히 분리한 요인 실험, 다른 생성기의 한영 혼합 독립 검증, 의미가 비슷한 정답 후보의 근거와 지시문을 분리하는 비교가 남았다.

## 권장 연구 구조와 재현

정확 일치와 확인된 기존 후보를 기준으로 두고, 빈 후보는 넓은 검색과 타입·역할을 반영한 순위로 보강한다. LightGBM은 후보 재검색 대안으로 유지한다. 데이터셋에 따라 BGE/E5의 문맥 추가가 도움이 되는지 별도 동결 평가가 필요하다. 신뢰가 낮은 정답까지 숨기기보다 Top-3를 검토 상태로 보여주고, 다대일 충돌에는 대상 필드 역검색과 근거 비교를 제공한다. 원본 값이 없거나 변환이 필요하면 표준 양식 미리보기로 연결한다. 등록·검증·승인은 현재 서버 계약을 따르며 운영 코드는 변경하지 않았다.

```powershell
$env:PYTHONPATH='backend;.;scripts;.artifacts/mapping-research/deps;.artifacts/mapping-research/metrics-deps;.artifacts/mapping-research/onnx-deps'
$env:OMP_NUM_THREADS='2'
$env:OPENBLAS_NUM_THREADS='2'
./.venv/Scripts/python.exe scripts/evaluate_mapping_hold_recall.py
./.venv/Scripts/python.exe scripts/mapping_hold_recall_comparators.py rank
./.venv/Scripts/python.exe scripts/mapping_hold_recall_comparators.py embedding
./.venv/Scripts/python.exe scripts/mapping_hold_recall_workflow.py
./.venv/Scripts/python.exe -m pytest --no-db -q --tb=short -p no:cacheprovider
```

신규 Independent SHA-256은 `db727e62838a63743550bd71e6047029de1d65f0b3ea4bd1c12cdaf5f3ef7e5a`이고 보고서의 정책 SHA-256은 `27698e6159f6a243b1afb7d74cd1e204fd7a4d0e5bcbc148bc868e4bb2474db5`다. `new-panel-manifest.json`에 각 분할 SHA, `review-policy.json`에 정책·코드·학습 모델 SHA, `comparators-*.json`에 모델·점수 근거가 있다. 모든 산출물은 `.artifacts/mapping-research/hold-recall/`에 기록했다. 전체 비DB pytest 1,409건 통과·69건 건너뜀. 공용 비용 원장의 기존 SHA는 일치했고 Phase 9 동결 산출물은 변경하지 않았다.
