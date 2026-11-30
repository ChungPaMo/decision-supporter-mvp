# 원본 200개 DB 매칭 기술 비교와 처리시간 개선

2026-11-30 · `feature/e2e-mapping-optimization` · 시작 커밋 `4c07085`

## 실제 서비스 검증

이훤의 `f874ddeb` 원본 XLSX 200개와 8개 문서 유형, 41개 템플릿, 422표, 3,605열, 고정 후보 590건을 사용했다. 정답 gzip SHA-256은 `e972bb4260d30a839e238f43ba3ba94afa4449a7ccd653848518a4ff7348bbdf`다. DB 저장 정답 7,444행과 후보별 상태·좌표·값은 동결 파일에서 읽었다. 연구 모델 학습·임곗값 선택·비교에 동일 원본을 사용한 결과는 **개발 데이터 적합 성능**이다. [동결 정답 정의](WORKBOOK_DB_GOLD_20261130.md)

| 지표 | 변경 전 | 변경 후 |
| --- | ---: | ---: |
| 기존 직접 매핑 정밀도·Recall | 283/283 · 100% | 283/283 · 100% |
| 확장 업무 매핑 정밀도·Recall | 2,903/2,903 · 100% | 2,903/2,903 · 100% |
| 기존 직접 추천의 과다 HOLD | 0/283 | 0/283 |
| 등록 가능한 후보의 과다 HOLD | 0/385 | 0/385 |
| 정상 보류·부분 처리 | 109/590 (18.47%) | 109/590 (18.47%) |
| 전체 사용자 확인 | 119/590 (20.17%) | 119/590 (20.17%) |
| 자동 변환·검증 전체 완료 | 377/590 (63.90%) | 377/590 (63.90%) |
| 등록 가능 및 실제 승인 | 385배치 | 385배치 |
| PostgreSQL 원천 값 정밀도·Recall | 7,444/7,444 · 100% | 7,444/7,444 · 100% |
| FastAPI 매칭 P50/P95, 파일당 | 71.8 / 670.3 ms | 60.5 / 388.4 ms |

승인 385배치에는 검증된 행만 보존한 CRP 8건이 포함된다. 변경 전 승인·저장 수치는 [기준 커밋 실DB 검증](WORKBOOK_SUPERVISED_MAPPING_20261130.md)에서 가져왔다. 이번에는 기준 커밋과 변경 코드를 별도 프로세스에서 같은 격리 PostgreSQL로 실행해 200개 파일의 매칭 시간을 측정했다. 새 작업의 데이터셋 ID·마스터 범위·마스터 지문을 제외한 590건의 응답 전체가 일치했다. P50 15.7%, P95 42.1% 감소는 매칭 API의 관측치이며 업로드부터 승인까지의 브라우저 총 소요시간은 따로 계측하지 않았다.

파일마다 preflight 구조 검사와 원본 SHA 검사를 거친다. 이후 표 탐지와 확장 메타데이터 추출은 요청 내 같은 워크북 구조를 읽고, 선택 범위는 수식 결과 읽기용 워크북을 한 번 열어 사용한다. 표마다 파일을 재개봉하던 I/O를 줄였다. 시트·행·열 범위 검증, OpenAPI, DB 스키마, 사용자 확인과 승인 기준을 유지했다. 원천 등록 작업 간 워크북 객체는 공유되지 않는다.

실제 Edge에서 기존 두 탭으로 200개 분류, 매핑, 수동 열 수정 1회와 재검증, 탭 이동·새로고침, 사용자 확정 취소 및 명시 승인, 이력 조회, 작업 범위 격리를 확인했다. 별도 PostgreSQL 16.6에서 385개 승인 원천 배치의 7,444행 전체를 SQL로 조회했다. 파일 SHA, 시트·범위·원본 행, 업무 유형, 값, 기간이 모두 일치했다. 변환 미리보기 3,074행의 값·기간과 필수 원본 좌표 1,311개는 별도로 대조했다. 원본 전용 새 작업의 승인 수요는 0행이었다. UI에서 예측과 계획 실행을 차단했고 What-if 계산은 실행되지 않았다. 브라우저 증거는 로컬 `.artifacts/workbook-fixed-edge-20261130/`에 남겼다.

## 200개 원본의 모델 비교

35개 방법에 업무별 대상 필드만 후보로 제공했다. 3,605열 중 확장 매핑 정답은 2,903열, 직접 등록 추천을 보호해야 하는 열은 702개다. 후보 쌍 43,261개를 헤더와 형식·통계·인접 열·표 내 관계로 표현했다. 파일명, 정답 ID 및 추론 시 정답 조회를 사용하지 않았다. 공통 게이트는 정밀도 95% 조건에서 재현율을 선택했다. 확장 열 연구의 HOLD와 서비스의 590건 단위 보류는 별도 지표다. 표의 정밀도는 정확 추천을 전체 추천으로, Recall은 정확 추천을 2,903으로 나눴다. [방법별 수치와 119건 원본 좌표](WORKBOOK_FIXED_OPTIMIZATION_SCORES_20261130.json)

| 방법 | 정확 | 오추천 | 과다 HOLD | 정상 HOLD | 정밀도 | Recall |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Exact | 169 | 0 | 2,734 | 702 | 100% | 5.82% |
| Alias · RapidFuzz · Levenshtein · Jaro-Winkler | 2,895 | 6 | 8 | 696 | 99.79% | 99.72% |
| TF-IDF 문자 N-gram | 1,980 | 63 | 923 | 639 | 96.92% | 68.21% |
| TF-IDF 단어 | 2,634 | 29 | 251 | 691 | 98.91% | 90.73% |
| BM25 문자 N-gram | 2,001 | 91 | 902 | 611 | 95.65% | 68.93% |
| 문자열 RRF | 2,732 | 131 | 171 | 571 | 95.42% | 94.11% |
| Logistic Regression · Solar 교사 확률 부여 | 2,895 | 6 | 8 | 696 | 99.79% | 99.72% |
| LightGBM · CatBoost · HGB · XGBoost · Random Forest · Extra Trees · 표 관계 HGB | 2,895 | 0 | 8 | 702 | 100% | 99.72% |
| LambdaRank 공통 게이트 | 0 | 0 | 2,903 | 702 | — | 0% |
| Pairwise Hard Negative | 2,895 | 20 | 8 | 682 | 99.31% | 99.72% |
| Listwise Softmax | 2,895 | 6 | 8 | 696 | 99.79% | 99.72% |
| 투표 · 가중 앙상블 · Stacking · Hungarian 공동 배정 | 2,895 | 0 | 8 | 702 | 100% | 99.72% |
| E5 · BGE-M3 Q4 · Sentence-BERT MiniLM | 122 / 510 / 0 | 0 / 25 / 0 | 2,781 / 2,393 / 2,903 | 702 / 677 / 702 | 100% / 95.33% / — | 4.20% / 17.57% / 0% |
| BGE-M3 + Cross-Encoder · TinyBERT | 8 / 52 | 0 / 0 | 2,895 / 2,851 | 702 / 702 | 100% / 100% | 0.28% / 1.79% |
| Sparse + Dense 가중 · RRF | 1,764 / 1,059 | 54 / 31 | 1,139 / 1,844 | 648 / 671 | 97.03% / 97.16% | 60.76% / 36.48% |
| BGE 투영 Contrastive · Triplet · Supervised Contrastive | 1,819 / 402 / 502 | 89 / 19 / 17 | 1,036 / 2,487 / 2,401 | 661 / 697 / 685 | 95.34% / 95.49% / 96.72% | 62.66% / 13.85% / 17.29% |
| 현재 서비스 확장 매핑 | 2,903 | 0 | 0 | 702 | 100% | 100% |

LambdaRank는 Top-3에서 2,895건을 찾았으나 공통 게이트로 안전한 추천을 확정할 수 없었다. BGE+Cross-Encoder의 Top-3는 2,612건, 학습된 Contrastive 투영은 2,780건이었다. 독립 후보 모델이 보류한 8건은 SAP MRP의 선택 열 `Rescheduling date → reschedule_date`다. 빈 날짜 값에 후보 자료형 호환 조건이 거절됐고, 서비스의 업무 프로파일은 입증된 열 역할을 유지하면서 빈 행 값은 그대로 보존한다.

공동 배정은 Bipartite Matching을 Hungarian Algorithm으로 풀었다. 단일 업무 필드에는 최대 한 열, 반복 기간에는 복수 열을 허용했고 미배정 상태도 열마다 선택할 수 있다. Stacking은 표 단위 내부 교차 산출 점수를 결합기에 공급했으며 최종 평가는 전체 원본 적합이다. Listwise는 열마다 전체 후보와 미배정 선택지를 하나의 Softmax에서 비교하도록 32개 은닉 유닛을 80회 학습했다. 학습·예측 3.80초, 최종 교차 엔트로피 0.00725였다.

직접 매핑 정답 283열의 별도 회귀에서 기존 SketchMatcher는 283건을 맞혔으나 보호 열 93건에 오추천했다. HGB는 202정답·81 HOLD·43오추천, 로컬 증거 결합은 271정답·12 HOLD·1오추천, 최종 서비스 관계 검증은 283정답·0오추천이었다. 보호 열은 533개다.

E5, BGE와 TinyBERT 가중치는 재사용했다. BGE의 1,024차원 임베딩에서 32차원 투영만 손실 함수별로 신규 학습했다. E5, BGE-M3 Q4, MiniLM, BGE+Cross-Encoder, TinyBERT의 로드 포함 일괄 평가 시간은 각각 3.21, 18.27, 3.58, 43.22, 16.38초다. 캐시 크기는 각각 487, 1,265, 136, 571, 18 MB이며 Cross-Encoder는 재순위 모델만의 크기다. 별도 프로세스에서 추론 직후 RSS는 같은 순서로 962, 1,780, 626, 1,164, 608 MB였다. 모델을 차례로 읽은 프로세스의 관측치라 최대 메모리와 모델별 독립 점유량은 측정하지 않았다. [실측 및 학습 지문](WORKBOOK_FIXED_OPTIMIZATION_SCORES_20261130.json)

기존 논문의 값·주변 열 특징은 표 관계 HGB와 Hard Negative의 양성·음성 후보 학습에 적용했다. Magneto의 소형 모델 검색과 재순위 분리는 Dense Top-3와 실제 추천의 차이를 해석하는 데 썼다. Valentine의 매칭 비교 원칙과 TURL의 관계 표현을 참고해 업무 스키마별 후보 검색, 전체 표 공동 배정, 값·관계 점수를 확인했다. 기존 Matchmaker·ReMatch의 후보 확장, IBM Learning to Rerank의 순위 학습 및 Microsoft Learned Schema Mapper의 고객 검토 흐름은 선택적 검토와 역할 후보 분리의 참고 자료다. JevNexus의 증거 일치 판정은 Solar 합의 실험에 참고했으며 프리프린트 성능은 가져오지 않았다. [기존 논문 조사](MAPPING_TECHNICAL_RESEARCH_20261127.md) · [Valentine](https://www.vldb.org/pvldb/vol14/p2871-koutras.pdf) · [TURL](https://www.vldb.org/pvldb/vol14/p307-deng.pdf)

OneSchema의 필드 검증·복수 필드 매핑, Flatfile의 매핑 검토, Dromo의 업로드 검토 문서를 비교했다. 정해진 계정·범위와 변환 규칙의 확정, 반복 열 명시, 입력 오류의 사용자 확인 방식을 참고했다. 상용 서비스는 이 고정 원본에 실행하지 않았다. [OneSchema 검증](https://docs.oneschema.co/docs/validate-files) · [OneSchema 복수 매핑](https://docs.oneschema.co/docs/using-multi-mappable-columns) · [Flatfile](https://support.flatfile.com/articles/8569925090-mapping-data) · [Dromo](https://developer.dromo.io/faqs)

## Solar 실호출과 교사 학습

원본 BOM·RCCP·ERP·MRP 표 한 개씩을 고정해 [공식 모델 및 요율](https://www.upstage.ai/pricing/api), [모델 비교](https://console.upstage.ai/ko/docs/models/compare/generative-intelligence), [구조화 호출](https://console.upstage.ai/api/responses)을 확인했다. 기존 허용 목록의 원본 SHA·데이터셋 검사, 사용 중인 SQLite 원장과 USD 1.00 상한을 거쳐 실제 24회 호출했다. 각 요청은 합성 원본의 헤더·프로파일, 업무 유형과 표준 필드 계약만 전송했다. 37개 열 중 직접 비교 대상은 31개다. 590건 전체 브라우저·API 회귀의 신규 Solar 호출은 0회다.

| 방법 | 정확 | 오추천 | 과다 HOLD | 정상 HOLD |
| --- | ---: | ---: | ---: | ---: |
| Preview 정방향 / 역방향 | 26 / 24 | 2 / 2 | 5 / 5 | 4 / 6 |
| Mini 정방향 / 역방향 | 18 / 20 | 6 / 2 | 8 / 9 | 5 / 6 |
| Pro 정방향 / 역방향 | 22 / 26 | 1 / 2 | 8 / 4 | 6 / 5 |
| 여섯 응답 중 네 개 합의 | 23 | 1 | 7 | 6 |
| 기존 로컬 · 증거 확인 후 결합 | 각각 31 | 각각 0 | 각각 0 | 각각 6 |

세 모델 각 8회가 구조화 응답으로 완료됐다. P50/P95는 Preview 0.609/0.692초, Mini 1.572/3.276초, Pro 3.866/5.679초였다. VAT 포함 원장 토큰 추정 비용은 Preview USD 0.000188342, Mini USD 0.001941940, Pro USD 0.003622080, 합계 **USD 0.005752362**다. 공식 청구액과 별도로 관리한다. 기존 로컬 정답에 반대하는 잘못된 주장은 11건이었고, 최종 추천·변환 개선은 0건이었다. 정답과 일치하고 4회 이상 지지받은 23개 헤더·필드 조합을 교사 확률로 사용해 231개 학습 쌍에 가중치를 적용했다. 지도 로지스틱 회귀와 성능이 같았다. 재현용 집계에는 요청과 응답 ID, 키 및 원본 전송 본문을 포함하지 않았다.

## 남은 사용자 확인과 운영 선택

| 집계 | 건수 | 필요한 근거 |
| --- | ---: | --- |
| 정식 BOM | 91 | 승인 판본과 효력일, 부모·자식 연결, 기준 생산량 또는 단위 |
| 재고 | 7 | 재고 기준일, 가용·할당 범위와 정식 재고 정의 |
| 수주·판매 | 3 | 실제 확정 거래 및 수요 전환 기준 |
| CRP 부분 처리 | 8 | 시작·종료일이 뒤집힌 행의 원천 일정 확인 |
| 마스터 충돌 | 10 | 동일 코드의 유효 버전과 조직별 마스터 선택 |

원본 내부 364시트·텍스트 셀 45,908개를 다시 조사했다. 28개 식별자가 파일 간 반복되지만 동일 업무 건의 승인·유효 정보를 일의적으로 제공하지 못했다. 승인 관련 일반 표현 159개와 할당 관련 표현 111개는 유효 판본이나 가용재고 산정의 단독 증거로 부족했다. 날짜가 뒤집힌 CRP 209행 중 동일 제조 업무 키로 검증할 수 있는 외부 표 대응은 0행이었다. 두 날짜를 뒤집거나 임의로 채우면 동결 정답·업무 승인 계약이 달라진다. 마스터 충돌 10건을 모두 해소해도 사용자 확인은 109/590이다. 엄격한 10% 미만에는 최대 58건까지 내려가야 하므로 지금보다 61건 이상을 해소할 새 업무 근거가 필요하다.

별도 적응형 브랜치에 있는 조직별 매핑 기억·수정 기록·스키마 지문을 검토했다. 해당 브랜치의 같은 원본 200개 재실행은 기존 직접 추천 283/283을 유지했다. 평가 정답을 승인 이력으로 미리 넣지 않았고, 이 변경에는 적응형 코드와 가중치를 병합하지 않았다. 조직별 권한과 검증된 과거 이력이 생기면 반복 매핑 경로에 적용할 수 있다. [적응형 매핑 검증](https://github.com/ChungPaMo/decision-supporter-mvp/blob/92de6a9/docs/ADAPTIVE_MAPPING.md)

서비스는 정확 업무 프로파일 → 서명된 로컬 필수 열 보완 → 유형·업무 관계 검증 → 허용된 경우 선택적 외부 증거 → 변환·검증·명시 승인 순서를 유지한다. 이번 적용은 요청 내 워크북 재사용이다. 새 모델의 속도·근거 대비 추가 승인이나 오추천 감소 효과가 관측되지 않았다. 기존 운영 가중치 `backend/app/ingest/reference_anchor_v1.json`의 SHA-256은 `310fc3ad64f6e468d3db2edfb44eb64d84a571718d6a7da5b29a1451d28e2f7c`다. 세 투영 가중치는 각 131,200바이트이며 로컬 경로와 SHA-256을 결과 JSON의 `projections`에 기록했다. 새 운영 가중치와 DB 마이그레이션은 없다.

## 재현

저장소 루트와 기존 가상환경을 사용한다. `PYTHONPATH`에 `backend;scripts`를 포함하고 로컬 ONNX가 별도 경로에 있으면 추가한다. 기존 모델 캐시, SQLite 비용 원장과 응답 기록을 보존한다.

```powershell
$gold = 'contracts/examples/workbook_db_gold_f874ddeb.json.gz'
$py = '.\.venv\Scripts\python.exe'
$env:HF_HUB_OFFLINE = '1'
$env:OMP_NUM_THREADS = '2'
& $py scripts/compare_frozen_workbook_methods.py $gold .artifacts/reproduce-methods.json --model-dir .artifacts/mapping-research/models --solar-journal .artifacts/workbook-fixed-solar-journal-20261130.jsonl
& $py scripts/audit_workbook_link_evidence.py .artifacts/reproduce-source-audit.json
```

매칭 시간 비교는 `4c07085`와 이 변경을 별도 프로세스에서 실행하고, 자격증명이 로컬에만 있는 별도 루프백 검사 DB `mapping_gold_e2e`에 0011을 적용한 뒤 Solar를 비활성화한다. 각 버전에서 `scripts/capture_workbook_db_results.py <gold> <output> --match-only`를 실행한다. 기준 커밋에서는 비교용 스크립트의 계측 부분을 동일하게 사용한다. 두 출력으로 `scripts/audit_frozen_workbook_comparison.py <gold> <before> <after> <output>`을 실행한다.

실제 브라우저는 [실행 가이드](../RUN_GUIDE.md#원본-200개-브라우저-검증)의 백엔드·Vite 설정과 Edge를 사용한다. 검증용 DB와 서버 플래그를 지정하고 `UPLOAD_E2E_FROZEN_ONLY=1`, `UPLOAD_E2E_SUPPORT_DIR` 미설정으로 `node tests/e2e/upload-workspace-browser.mjs`를 실행한다. 같은 격리 DB가 살아 있는 동안 `scripts/verify_frozen_browser_rows.py <gold> <screenshots>/result.json <sql-output>`으로 저장값을 확인한다. 비용 발생 없이 Solar 비교를 재확인할 때는 저장된 집계와 저널을 사용한다. 신규 호출 명령은 `scripts/compare_frozen_workbook_solar.py <gold> <새 저널> <새 집계>`다. 동일 요청 재사용 시 기본 원장의 보호 정책을 유지한다.

비DB pytest **1,615 passed / 69 skipped**, OpenAPI 및 프론트엔드 TypeScript·Vite 빌드가 통과했다. 브라우저 검증과 SQL 대조는 실제 격리 PostgreSQL에서 별도 실행했다.
