# 제조업 컬럼 매핑 모델 학습과 독립 XLSX 검증

2026-11-25 KST · 김대영 담당 연구 · 로컬 `main` `d62bd84`, fetch 후 `origin/main` `27f605d`. 원격과 로컬 작업에 공통 문서 변경이 있어 현재 작업 트리에서 병합은 보류했다.

## 결과 및 운영 판단

처음 보는 합성 XLSX 32양식에 동일 범위·후보 계약을 적용했을 때, 이전 정책은 Top-1 **118/143 (82.52%)**, Top-3 **133/143 (93.01%)**였다. 개발셋에서 선택한 기존 점수 + SGD + 코드·품목명 전문 모델은 Top-1 **120/143 (83.92%)**, Top-3 **133/143 (93.01%)**였다. 이전 정답 118개를 보존했고 품목명으로 잘못 추천한 제품 코드 2개를 복구했다. Top-1 90%, Top-3 99% 목표는 미달했다. XLSX 운영 정책은 유지한다.

| 새 합성 XLSX 32양식, 직접 143열 | Top-1 | Top-3 | Top-5 | 직접 후보 없음 | 비매핑 후보 표시 /33 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 기존 staged recovery, 동일 위치 해석 | 118 | 133 | 135 | 7 | 13 |
| 기존 + SGD + 코드/명 전문 모델 | **120** | **133** | **135** | **7** | **13** |
| 기존 + 코드/명 전문 모델 | 120 | 133 | 135 | 7 | 13 |
| SGD 65% + 다국어 교차 인코더 25% + E5 10%, 개발 비교 | 123 | 133 | 136 | 6 | 18 |
| E5 Top-5 → 다국어 교차 인코더 | 113 | 138 | 142 | 1 | 29 |
| BM25 + E5 Top-5 → 다국어 교차 인코더 | 113 | 138 | 142 | 1 | 29 |
| HGB Top-5 → SGD | 113 | 125 | 129 | 13 | 24 |
| LightGBM Top-5 → 다국어 교차 인코더 | 110 | 136 | 140 | 2 | 29 |
| 업무별 전문 HGB → SGD | 113 | 123 | 127 | 13 | 24 |
| 원본·대상 방향 검색 → SGD | 112 | 124 | 127 | 16 | 24 |
| 로지스틱 스태킹 | 114 | 121 | 122 | 21 | 4 |

Top-k는 정답 직접 매핑 열을 분모로 삼는다. 비매핑에는 사용자 확인용 후보도 표시 건으로 계산했다. 변환·판정 보류 열은 별도로 집계했다. 복합 방식의 가중치 및 데이터 선택은 최종 XLSX 점수를 보기 전에 고정했다. 개발 분할의 문서 해시로 조합 학습 91열과 선택 106열을 분리했다. 선정 정책 SHA-256은 `bdba367a20b0dd15c59d479a9207d0a6f76e920e5cc1be0a40a5ae1857226a6b`다. 코드·품목명 전문 모델의 단독 후처리도 같은 120/133/135를 기록했다. 최종 패널에서 SGD 추가의 이득은 입증되지 않았다.

선정 정책의 업무별 Top-1/Top-3은 BOM 27/36(45열), 재고 34/37(38열), 자재 16/16(16열), 월별 수요 24/25(25열), 제품 19/19(19열)이다. 2개 복구는 월별 수요 범주의 코드 열에서 발생했다. CAPA·Routing은 학습과 성능 비교에서 **NOT_RUN**이며 판매 원장은 자동 집계 모델 학습이 아닌 양식 경로·변환 필요 판정의 대상으로 사용했다.

출처가 섞인 기존 공개 회귀 15문서는 직접 20열 중 기존 13/17/17에서 16/17/17 (Top-1/3/5)로 변했다. 선정 정책의 직접 미표시 3열, 비매핑 후보 표시 21/54, 변환열 후보 표시 18/18이었다. 관측 UCI·CNC·WMS와 공개 ERP 예시·파생 구조를 포함한다. 이 결과는 과거 확인 자료에 대한 회귀다. 권리와 업무 정답을 함께 확인한 새 실제 기업 원장은 확보하지 못했다. 구매 로그 공개 페이지는 접근에 실패해 평가에 포함하지 않았다.

## 이전 37열 전수 분석

이전 27양식 결과 **84/121·109/121**와 컬럼별 순서를 재현했다. Top-1 실패 37열에서 원시 후보에 정답이 있었던 수는 Top-5 29, Top-10 35, 전체 37이었다. 25열은 표시 후보 순위 오류, 9열은 표시 차단, 3열은 표시 후 Top-3 밖의 순위 오류였다. 표시 차단 중 8열의 원본 진단은 `INVALID_OR_DATE_LIKE_IDENTIFIER`였다. 27양식 중 오류 학습에 쓴 8문서 전체를 개발 비교에서 제외했다.

- `inventory-reservations`와 `warehouse-asia`의 품목 식별자는 원시 후보에 있었지만 식별자 자료형 판정에서 표시가 막혔다. 입력 좌표와 원시 스코어를 보존해 직접 등록 및 검토 가능성을 구분했다.
- `warehouse-asia`의 가용 재고는 `allocated_qty`, `on_hand_qty`, `available_qty` 순이었다. 주변 수량 열과 형식이 비슷한 사례여서 업무 역할과 상대 위치를 비교했다.
- 신규 XLSX의 Top-3 실패 10열 중 9열은 BOM이었다. `recipe1`의 조립표 ID·상위 품목·구성 자재는 절대 수량/순번보다 아래에 놓였고, `recipe5`는 BOM 역할 6열이 직접 후보에서 빠졌다. 해당 6열의 정답은 사용자 검토용 Top-3에 남았다. 재고 식별자 `Mtl tag`도 동일하게 검토 후보에 남았다.
- 이 실패를 본 다음 BOM 역할 분류기를 추가 학습했다. 문자 특징과 원본 값 패턴을 사용해 학습 1,012열에서 조립표·상위 품목·구성 자재·기타를 구분했다. 개발셋 41열에서 역할 정답 9/14였다. 개발셋의 직접 32열에서 기존 Top-1/3 17/26이 역할 점수 가중 0.5에서 21/28로 올랐고, 미표시 3열과 비매핑 노출 4/4는 동일했다. 관측된 32양식은 이 추가 모델로 재평가하지 않았다. 새 양식에서 효과를 확인할 후속 실험으로 남긴다.
- 품목 코드/품목명 개선 2열은 `Stock item to plan`과 `End item catalog number`였다. 문자·숫자 구성, 앞자리 0 보존, 길이 편차, 유일성, 주변 열과 값 관계를 학습한 결과다. 코드·명 이항 분류는 학습 229열, 개발 19/19, 보정 14/14, 신규 합성 20/20, 공개 회귀 10/10이었다. 신규 패널의 학습 마스터와 일치하는 키는 없었다. 이 수치는 일반 다중 필드 매핑과 분리한다.

`previous-failure-audit.json`에 원본 시트·열·값·주변 열·후보·차단 사유·점수를 남겼다. `previous-failure-attribution.json`은 같은 37열의 특징 블록을 정답/오답 쌍에서 동일하게 바꿨을 때 마진이 얼마나 달라지는지 기록한다. 이 방식은 개별 모델의 결정 근거를 비교하는 진단이다.

## 데이터, 분리 및 누수

| 용도 | 문서 / 열 / 후보 쌍 | 선택 구분 |
| --- | --- | --- |
| 기존 학습 | 344 / 2,969 / 27,606 | 직접 1,999·비매핑 959·변환 11 |
| 기존 오류 학습 | 8 / 50 / 446 | 이전 XLSX 전체 문서 분리 |
| 증강 | 20 / 183 / 1,707 | 학습 문서에서 파생 |
| 기존 Solar 캐시 | 100 / 919 / 8,482 원시 쌍 | 검증 정답과 일치한 603열만 학습 사용 |
| 개발 | 35 / 208 / 1,682 | 직접 142, 모델·조합 비교 |
| 보정 | 30 / 200 / 1,726 | 직접 140, 모델 적합과 위험 기준 분리 |
| 최종 | 32 / 187 / 1,631 | 직접 143·비매핑 33·변환 7·판정 유보 4 |
| 기존 공개 회귀 | 15 / 96 / 665 | 직접 20·비매핑 54·변환 18·판정 유보 4 |

새 패널은 독립 작성한 XLSX 양식 정의를 사용한다. ERP 약어, 한국어·일본어·독일어·프랑스어·스페인어, 문서 제목, 병합된 구조, 중복 잎 헤더, 숨김 열, 수식, 뒤따르는 별도 표, 필수값 누락, 판매 원장과 월별 수요 혼용을 포함한다. 합성 값 생성 패턴 일부를 양식 간 공유한다. 문서 유형을 입력으로 제공하는 조건에서 컬럼 매핑을 평가했으며 문서 분류 정확도와 분리한다.

문서 ID와 원본 테이블 표준 직렬화 SHA로 분할 중복을 검사했다. 정답은 훈련 목표·평가 비교·사용자 확인을 대신한 양식 검증에만 사용했다. 원시 모델 입력은 헤더·값·업무 정의·구조다. Source 레이블 또는 양식 ID가 바뀌어도 쌍 입력이 동일함을 테스트했다. 기존 정책의 374문서 학습 경로에 보정 문서가 포함됐던 점을 확인해, 보정용 점수에 한해 30문서를 제외하고 기존 모델도 다시 적합했다. 옛 보정 양식의 일부 코드 값은 학습 양식에서 반복되어 독립 최종 패널과 구분했다. 패널 논리 SHA-256은 `52bab782bfd2d911ccdb861ddc326763c0bd27c24dcf8c10169baef44253d249`다. 나머지 split·특징 행렬 SHA와 각 원본 XLSX의 바이트 SHA는 `data-manifest.json`과 `independent-panel.json`에 기록했다.

보정 30문서가 유사 예시 기억에 없고, 이 문서를 제외해 기존 모델을 다시 적합한 뒤 재생성한 보정 후보 특징 행렬이 저장 행렬과 원소별로 동일함을 확인했다. `calibration-prior-refit.json`에 결과를 남겼다.

Solar Mini Concept 및 Pro Business는 각각 캐시 100건을 읽었다. 정답 일치 512열과 592열, 정답 불일치 60열과 71열, 응답 계약 영향 25건이었다. 합집합에서 중복을 제거한 일치 603열에만 감독 가중치 1.5를 적용했다. 응답 원문 추론이나 숨은 로짓은 학습에 사용하지 않았다. HGB의 일반·오류·증강·교사·결합 비교에서 개발 Top-1/3은 오류 65/74, 증강 66/75, 교사 74/85, 결합 78/85였다. 같은 시행의 세부 가중치와 목표 함수는 `classical/trials.json`에 있다.

## 실제 학습

Python 3.11.9, Ryzen 5 5600G 6코어·12스레드, RAM 약 15.4 GiB, 시작 가용 약 2.5 GiB, SSD 가용 약 313 GB. Radeon 내장 그래픽의 Windows 보고 전용 메모리는 512 MiB였고 PyTorch의 CUDA 사용 가능 값은 false였다. PyTorch 2.6.0+cpu, Transformers 4.51.3, XGBoost 2.1.4 및 기존 sklearn·LightGBM·CatBoost·ONNX CPU 환경을 사용했다. 모델별 실행 중 관측 지표는 프로세스 CPU 누적 초와 프로세스 WS이며, 아래 경과 시간에서 다운로드와 최종 전체 추론은 제외된다. 교차 인코더의 시간에 개발 점수 계산과 저장이 포함된다.

### 분류 및 랭킹

트리 깊이·개수, 학습률, 정규화, 표본 가중, 랭킹 손실을 유한 그리드에서 탐색했다. 10개 요청 모델군 및 증강/오류/교사 HGB, easy-to-hard SGD에서 **32회 적합**, 별도로 5개 업무별 HGB를 적합했다. Hard negative 2.4배, 코드/명 혼동 1.8배, 기존 오류 가중 2배를 비교했다. SGD는 표준화·log-loss·정규화 0.01·평균 가중치, 쉬운 후보 후 전체 후보 순서로 각 4회 학습했다. 표는 개발셋 기준 모델군별 대표 실험이다. 상세 하이퍼파라미터, 모델 파일, 크기, SHA, CPU 시간은 `classical/trials.json`에 있다.

| 모델군 | 신규 Top-1/3/5 /143 | 직접 미표시 | 비매핑 표시 /33 | 경과 초 / 피크 MiB |
| --- | ---: | ---: | ---: | ---: |
| LightGBM | 82/89/92 | 50 | 3 | 0.5 / 363 |
| LightGBM LambdaRank | 85/92/93 | 49 | 4 | 0.6 / 363 |
| CatBoost | 81/85/86 | 55 | 2 | 2.1 / 363 |
| CatBoost Ranker | 85/97/97 | 43 | 4 | 7.6 / 330 |
| XGBoost | 83/91/93 | 49 | 3 | 0.9 / 363 |
| XGBoost Ranker | 95/102/106 | 37 | 5 | 1.2 / 363 |
| HistGradientBoosting | 78/84/85 | 56 | 2 | 2.3 / 354 |
| Logistic Regression | 86/90/92 | 49 | 2 | 0.3 / 354 |
| MLP | 91/97/97 | 45 | 6 | 5.7 / 363 |
| Random Forest | 78/81/82 | 60 | 2 | 2.6 / 363 |
| HGB 오류·증강·교사 결합 | 86/92/94 | 48 | 4 | 4.0 / 374 |
| SGD easy-to-hard | 113/123/128 | 13 | 24 | 0.6 / 374 |
| 업무별 전문 HGB | 80/85/86 | 55 | 3 | 상세 JSON |
| 가중 순위 앙상블 | 109/117/122 | 19 | 9 | 상세 JSON |

### Cross-Encoder, E5 및 소형 LLM

TinyBERT는 398열에서 BCE, Pairwise, Listwise, Focal을 같은 후보군과 비교했다. 개발 Top-1/3은 각각 77/119, 79/122, 77/118, 80/124였다. 마지막 블록·분류기의 198,401개 파라미터를 학습했다. AdamW 학습률은 순서대로 0.00012, 0.00010, 0.00015, 0.00009, weight decay 0.02, 최대 토큰 112였다. 다국어 mMiniLMv2는 같은 hard negative 방식의 Listwise로 190열, 학습률 0.00005를 사용했다. 두 모델은 헤더·값·자료형·인접 열·시트를 입력하고 표준 필드의 업무 정의와 형식 증거를 평가했다.

E5 전체와 마지막 블록은 180열, AdamW 0.00004, 한 번의 그룹 통과, temperature 0.055의 다중 음성 대조 학습을 사용했다. LoRA는 마지막 블록 query/value의 rank 8, 학습률 0.002, hard triplet margin 2(temperature 적용 점수)를 사용했다. 투영층은 E5 본체를 동결하고 398열, 384×384, AdamW 0.002, 3 epochs에서만 학습했다. 첫 E5 실행의 갱신된 파라미터 목록을 확인해 전체 학습으로 분류했고 마지막 블록 모드를 수정해 실제로 다시 실행했다.

| 방식 | 신규 Top-1/3/5 이전 → 이후 /143 | 변경 파라미터 | 체크포인트 B | 경과·CPU 초 / 피크 MiB |
| --- | --- | ---: | ---: | ---: |
| TinyBERT Focal | 76/120/141 → 72/125/139 | 198,401 | 795,540 | 5.73·18.25 / 658 |
| 다국어 mMiniLMv2 Listwise | 109/136/142 → 110/136/142 | 1,922,689 | 7,692,988 | 123.35·332.33 / 1,875 |
| E5 전체 | 75/130/142 → 106/121/123 | 117,505,920 | 470,045,848 | 120.52·284.34 / 3,122 |
| E5 마지막 블록 | 75/130/142 → 79/124/132 | 1,774,464 | 7,099,592 | 16.74·47.50 / 898 |
| E5 LoRA | 75/130/142 → 70/99/104 | 12,288 | 49,608 | 18.91·49.95 / 872 |
| E5 출력 투영 | 75/130/142 → 70/109/114 | 147,456 | 589,904 | 0.39·1.17 / 825 |

E5 전체의 원시 Top-5 검색은 **128→142/143**으로 개선했고 Top-10은 143/143이었다. 직접 Top-3는 130→121로 하락했다. NO_DIRECT가 먼저 나온 직접 열 20개, 교차 인코더의 비매핑 후보 노출은 두 단계의 평가가 필요한 이유다. 검색기와 교차 인코더는 추가 검토용 실험 후보로 남긴다.

Qwen2.5-0.5B-Instruct는 본체를 동결하고 마지막 두 블록의 query/value에 rank 4 LoRA를 실제 학습했다. A/B 두 답변 토큰으로 매칭 여부를 감독한 후보 쌍 분류다. 첫 CPU FP16 실행에서 체크포인트를 저장했고, 최종 집계의 NumPy 정수 직렬화 문제를 찾아 평가를 멈춘 뒤 수정했다. 재실행한 CPU FP32는 후보 50쌍(25열), AdamW 0.0015, 25단계, 최대 토큰 112를 사용했다. 변경 파라미터는 22,528개, 90,976 B, 학습 30.69초·CPU 91.56초·피크 2,750 MiB이며 체크포인트 SHA-256은 `823456c141ec6a4d7446b168864c64937ae1e94b5a9da551862e0fab952cf772`다. 두 실행의 가중치 파일을 각각 보존했다.

Qwen 소규모 평가는 고정 5양식의 30열 중 직접 23열에서 수행했다. Qwen 단독 Top-1/3/5는 **5/17/22 → 7/18/22**였고 기존 정책은 같은 표본에서 **16/19/21**이었다. 기존 정책의 HOLD 6열만 Qwen으로 보완하면 **16/19/22**였다. 직접 미표시는 1→0이었지만 비매핑에 후보 표시가 1→5/5로 증가했다. 이 설정의 HOLD 보완은 후속 적용 후보에서 제외했다. 상세 결과는 `qwen-fp32/results.json`에 있다. 신규 Solar 호출은 별도 승인이 필요한 후속 항목이며, 이 신규 XLSX와 SHA가 일치하는 응답은 기존 캐시에서 확보하지 못했다. Solar 학습 사용은 위의 검증된 과거 응답에 한정했다.

이번 환경에서 **NOT_RUN**으로 남긴 항목은 LLM 전체 파라미터 SFT, QLoRA, 자유 형식 생성·Instruction Tuning, E5 외 임베딩 기반 모델의 가중치 학습, 교차 인코더의 별도 in-batch 다중 음성 실험이다. 사용한 교차 인코더 Listwise는 같은 컬럼의 혼동 후보를 함께 학습했다. 실제 임베딩 다중 음성 학습과 LLM 제한 라벨 실험은 위 설정/결과와 구분한다. 추가 모델이나 전체 코퍼스 학습에는 현재 PC의 CUDA 미지원과 비용·시간을 고려했다. CUDA 실행 경로는 `scripts/mapping_training_neural.py qwen --device cuda --full`에 마련했고 실행은 대기다. 입력 112토큰·최소 배치의 이 작업은 BF16 CUDA 8 GB VRAM과 시스템 RAM 16 GB 이상에서 시작하는 규모로 잡았다. 메모리 값은 미측정 환경에 대한 시작점이다. 더 큰 모델이나 QLoRA를 시작하려면 호환 라이브러리와 실제 피크를 먼저 확인한다.

### 공개 소스와 모델

실험은 두 단계 후보 검색/재순위화, hard negative, 이웃 문맥, 업무 역할 특징을 검토해 구현했다. 논문 벤치마크의 수치를 충파모 성능으로 전용하지 않았다. [Magneto](https://arxiv.org/abs/2412.08194) · [Matchmaker](https://proceedings.mlr.press/v267/seedat25a.html) · [SATO](https://arxiv.org/abs/1911.06311) · [RECA](https://www.vldb.org/pvldb/vol16/p1319-sun.pdf) · [REVEAL](https://arxiv.org/abs/2508.17203) · [Ditto](https://arxiv.org/abs/2004.00584) · [Sentence Transformers 교차 인코더 학습](https://sbert.net/docs/cross_encoder/training_overview.html) · [Hard negatives](https://sbert.net/docs/package_reference/util/hard_negatives.html)

비교용 공개 벤치마크의 평가 단위와 제공 데이터도 검토했다. 이번 XLSX는 프로젝트 직접 등록 적합성 기준의 별도 패널이다. [Valentine](https://delftdata.github.io/valentine/) · [MaDI-Bench](https://wbsg-uni-mannheim.github.io/MaDI-Bench/) · [WDC Schema Matching Benchmark](https://webdatacommons.org/structureddata/smb/)

공개 사전학습 체크포인트의 SHA와 파일 크기를 공개 리비전의 LFS 메타데이터로 검증했다. 원본 크기는 TinyBERT 17,552,980 B, mMiniLMv2 470,592,698 B, E5 470,641,600 B, Qwen 988,097,824 B다. E5는 MIT, 나머지 세 모델은 Apache-2.0이다. 갱신된 safetensors의 SHA-256은 각 모델 `results.json`에 있다. E5 전체의 학습 결과 SHA는 `ab0c68c0cdc138ba2ed15c9d3fff08c413ea5ad4ed9363258f1943717e57b45f`다. [TinyBERT](https://huggingface.co/cross-encoder/ms-marco-TinyBERT-L2-v2) · [mMiniLMv2](https://huggingface.co/cross-encoder/mmarco-mMiniLMv2-L12-H384-v1) · [multilingual-e5-small](https://huggingface.co/intfloat/multilingual-e5-small) · [Qwen2.5-0.5B-Instruct](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct)

| `weights/` 폴더 | Hugging Face 리비전 |
| --- | --- |
| `tinybert` | `81d1926f67cb8eee2c2be17ca9f793c7c3bd20cc` |
| `mmini` | `1427fd652930e4ba29e8149678df786c240d8825` |
| `e5` | `614241f622f53c4eeff9890bdc4f31cfecc418b3` |
| `qwen05` | `7ae557604adf67be50417f59c2c2f167def9a775` |

## 신뢰도와 양식 변환

별도 보정 문서에서 분류기 적합용 후보 63열과 위험 검증 56열을 사용했다. 채택 기준은 오류 0이고 정밀도 단측 95% 하한이 95% 이상일 때다. .55~.75에서 보정 45정답·11오류, 독립 최종 119정답·33오류·판정 유보 1열이었다. .85~.98에는 기준에 해당하는 관측이 없었다. 자동 기본 선택 적격 **0열**이다. 직접 143열 중 136열에 첫 검토 추천이 있었고, 7열은 NONE 판정으로 기본 검토 추천에서 빠졌다. 호환 후보를 유지한 별도 검토 Top-3는 **140/143 (97.90%)**였다. 실제 사용자가 선택·확정하는 데 걸리는 시간이나 오류율은 이번 비DB 평가에서 측정하지 않았다.

상태 계약은 `HIGH_CONFIDENCE`, `REVIEW_REQUIRED`, `TRANSFORM_REQUIRED`, `NO_MATCH`, `UNRESOLVED`, `MISSING_REQUIRED_FIELD`를 별도 표현한다. 이번 합성 패널에서 변환 7열을 모델이 안전하게 지목하지 못했다. 4열에 일반 검토 추천이 생겼고, 2열은 NO_MATCH, 1열은 UNRESOLVED였다. 원본 좌표를 확인한 양식 흐름에서 별도 변환 안내를 제공하고 매핑과 승인 상태를 구분한다. 누락 없는 승인 가능 상태는 운영의 통과 기준 및 사용자 승인에 따른다.

- 범위 선정 후 기존 엄격 파서 29/32, 연구 위치형 파서 32/32. `han-count`, `dup-stock`, `dup-bom`은 기존에서 `XLSX_HEADER_INVALID`였다. 연구 파서는 원본 SHA-256, 시트, 행·열·셀 좌표와 숨김 속성을 보존한다. 다중 행·병합 헤더에 위치 ID를 적용했고 수식 원문은 감사 메타데이터에 남겼다. 수식 평가나 재계산은 수행하지 않았다.
- 같은 패널에서 기존 양식 검색 **0/30**, 문서/유사양식/필수 형식 결합 검색 **14/30**, 오추천 0. 2문서는 지원 양식 대상이 아니었다.
- 확인한 매핑 좌표로 CSV·XLSX **28건**을 준비했다. 값 왕복 **973/973**씩 보존했고, `run_preview` **12/28**은 제출 검증을 통과했다. 실패 16건 중 14건은 필수 매핑 부족, 2건은 필수 매핑 존재에도 원본 데이터 검증 실패였다. 양식 추천 14건과 별도로 집계한 확인 좌표 기반 변환이다. 원본 데이터 보존과 미리보기 검증은 등록/승인 또는 승인된 마스터 대조와 분리된다.
- 단위 확인, 날짜·거래 단위 집계, 누락 필수 컬럼은 변환 안내에 기록한다. XLSX의 문자열은 수식으로 실행되지 않도록 문자열 셀로 저장한다. 사용자 확인을 추정해 채우거나 생산 등록·승인을 호출한 건은 0이다.

## 재현

Windows 프로젝트 루트에서 이전 연구 산출물과 모델 벡터 캐시, 이번 `.artifacts/mapping-research/model-training/weights/`의 safetensors/tokenizer/검증 메타데이터를 준비한다. 새 XLSX ZIP의 메타데이터는 바이트 해시를 바꿀 수 있으므로 `workbooks/`와 동결 패널을 함께 재사용한다. 전체 실행은 모델·원본 고정 이후 로컬 전용이다.

```powershell
$env:PYTHONPATH='backend;.;scripts;.artifacts/mapping-research/model-training/deps;.artifacts/mapping-research/deps;.artifacts/mapping-research/metrics-deps;.artifacts/mapping-research/onnx-deps'
$env:HF_HUB_OFFLINE='1'
$env:TRANSFORMERS_OFFLINE='1'
$env:PERSISTENCE='disabled'
$env:OMP_NUM_THREADS='2'
$env:OPENBLAS_NUM_THREADS='2'
$mappingTrainingPython='.\.venv\Scripts\python.exe'
& $mappingTrainingPython scripts/mapping_training_data.py
& $mappingTrainingPython scripts/mapping_training_common.py
& $mappingTrainingPython scripts/evaluate_mapping_training.py baseline
& $mappingTrainingPython scripts/mapping_training_classical.py
& $mappingTrainingPython scripts/mapping_training_identity.py
& $mappingTrainingPython scripts/mapping_training_identity.py --bom
foreach ($mappingTrainingMode in 'tiny','mmini','full','layer','lora','projection') {
    & $mappingTrainingPython scripts/mapping_training_neural.py $mappingTrainingMode
}
& $mappingTrainingPython scripts/mapping_training_neural.py qwen --fp32
& $mappingTrainingPython scripts/evaluate_mapping_training.py mix
& $mappingTrainingPython scripts/evaluate_mapping_training.py workflow
& $mappingTrainingPython -m pytest --no-db -q
```

- `combined/policy.json`과 `combined/results.json`은 선택 기준, 방법별 결과, 검색 창, 보정 구간, 정답 보존·복원 및 새 오류를 기록한다. `combined/*-columns.json`에 열별 추천, 점수, 원시 후보를 둔다.
- `workflows/results.json`은 원본 위치, 필수값·단위 진단, 재업로드용 파일과 검증 결과를 연결한다. `identity/results.json`과 `previous-failure-attribution.json`은 전문 모델 및 실패 근거를 보존한다.
- 비DB pytest **1,436 통과·69 건너뜀**, 변경 파일 10개 보안 검사 발견 사항 0건. 원본 XLSX 32개와 체크포인트 SHA를 재대조했다. Phase 9 공용 원장 SHA-256은 `447e500d6e5eb90b12e72d90dbde28fed477f0960b16288010d621a3dd975ad9`와 일치했다. 운영 API/계약·승인 경로·팀원 코드 변경과 신규 외부 AI 요청, Docker, PostgreSQL, migration 실행은 0건이다. Commit·Push는 승인 대기다.
