# 기업형 XLSX 컬럼 매핑 선행연구 및 상용 서비스 기술 조사

2026-11-27 KST · 로컬 기준 `3a45033`

**우선순위는 승인된 양식의 매핑을 재사용하는 경로와, 처음 보는 양식에서 업무 역할을 판별하는 경로다.** 반복 업로드는 조직·원본 양식·스키마 버전으로 범위를 좁힌 매핑 이력이 가장 직접적인 무료 근거다. 신규 양식은 표준 필드마다 지지·반대 근거를 정의하고, 열과 행의 관계를 이용해 역할이 겹치는 후보를 구분한다. 외부 모델은 필요한 근거가 부족하거나 충돌한 열을 문서당 한 요청으로 검토할 수 있다. 이 설계는 공개 근거와 기존 H 결과를 바탕으로 한 제안이다.

| 현재 고정 H 경로 | 정확 추천 | 오추천 | 과다 HOLD | 정밀도 | Recall |
|---|---:|---:|---:|---:|---:|
| 무료 쌍대 순위 + HGB | 473 | 41 | 258 | 92.02% | 61.59% |
| 무료 + 위험 상위 90문서 Pro | 550 | 16 | 208 | 97.17% | 71.61% |
| Pro 전체 + 중복 검증 | 560 | 9 | 206 | 98.42% | 72.92% |

H는 120개 XLSX, 총 960열, 직접 대상 768열의 재사용 개발 자료다. 표는 지난 실험 결과다. 문서 분류와 표 위치는 주어진다. 정확한 직접 추천, 검토 후보, 변환 필요, 승인 완료는 서로 다른 결과다. 기존 무료 경로는 120개 모두 무료로 처리했지만 모든 열을 올바르게 판정한 문서는 0개였다. 90문서 경로는 30문서에서 API가 필요 없었고 과거 전량 Pro 비용 대비 24.74% 낮았다. **무료 경로 비율과 정확하게 완료된 무료 문서 비율**을 함께 봐야 한다. [고정 H 결과와 감사](MAPPING_FIXED_H_BOTTLENECKS_20261127.md).

## 1. 논문과 공개 구현

### Magneto · PVLDB 2025

**표준 필드 자체를 학습 데이터의 기준으로 삼는다.** GDC 대상 736개 필드의 이름과 값 샘플을 사용해 축약어·동의어·표기 및 값의 변형을 만든다. 공개 생성 프롬프트는 한 기준 열에 대체 명칭 세 가지와 값 샘플을 요청하며 숫자·날짜는 그 역할에 맞게 생성한다. 구조 증강은 셀 순서·샘플링·헤더를 변형한다. 같은 대상 필드의 변형은 양성, 다른 필드의 변형은 음성이다. 정답이 없는 원본 회사 열을 임의로 음성에 넣지 않아 알려지지 않은 실제 정답을 밀어내는 문제를 피한다. [논문 §3.4](https://www.vldb.org/pvldb/vol18/p2681-freire.pdf) · [생성기](https://github.com/VIDA-NYU/magneto-matcher/blob/main/algorithms/magneto/finetune/data_generation/synthetic_data_gen.py) · [학습 데이터 로더](https://github.com/VIDA-NYU/magneto-matcher/blob/main/algorithms/magneto/finetune/dataset.py).

MPNet은 헤더·추정 자료형·선택한 값을 하나의 열 표현으로 인코딩한다. 헤더 반복, 명시 접두사, 빈도를 활용하는 값 선택을 비교했다. 코사인 Batch Hard triplet은 가장 먼 양성과 가까운 음성의 거리를 대조한다. 논문은 margin .5, GDC 30 epoch, Valentine 10 epoch를 보고한다. 공개 스크립트는 클래스당 두 샘플의 균형 배치, 기본 배치 64, AdamW 학습률 `1e-5`다. **재현 차이**가 있다. 현재 공개 진입점은 실제 Dataset에 `header_values_repeat`과 `exact_semantic`을 고정하고, `evaluate_metrics`에도 학습 dataloader를 넘긴다. CLI 옵션과 검증 로그만으로 논문 소거 실험이나 독립 검증의 재현을 판단할 수 없다. [열 인코더](https://github.com/VIDA-NYU/magneto-matcher/blob/main/algorithms/magneto/magneto/column_encoder.py) · [실제 학습 루프](https://github.com/VIDA-NYU/magneto-matcher/blob/main/algorithms/magneto/finetune/train.py) · [모델 카드](https://huggingface.co/vida-nyu/magneto-schema-retriever-gdc).

검색 후 이분 그래프 최대 가중치 배정 또는 LLM 재순위화를 사용한다. 공개 이분 그래프 구현은 SciPy 선형 배정의 선택에 우선순위를 주면서 미선택 후보의 순위도 남긴다. Figure 5의 LLM 프롬프트는 **원본 열 하나와 여러 대상의 이름·값**, 예시 하나, 후보별 0~1 점수를 입력과 출력으로 쓴다. 논문의 예시 출력은 순위 목록이며 현재 코드는 JSON 배열을 요구하고 유효한 제안이 없으면 검색 결과로 돌아간다. 생성 점수가 높아도 원본 직접 사용과 변환 필요를 가르는 계약 검사가 별도로 필요하다. [논문 §§4, 6](https://www.vldb.org/pvldb/vol18/p2681-freire.pdf) · [LLM 코드](https://github.com/VIDA-NYU/magneto-matcher/blob/main/algorithms/magneto/magneto/llm_reranker.py) · [이분 그래프 코드](https://github.com/VIDA-NYU/magneto-matcher/blob/main/algorithms/magneto/magneto/bp_reranker.py).

GDC의 `ft-bp` MRR은 LLM 증강 0.754, 혼합 0.761, 구조 증강 0.731이다. 다른 데이터에서는 혼합 증강이 항상 우세하지 않았다. MPNet이 RoBERTa·E5 대체 변형보다 대체로 우세했고, 비교 설정 중 fine-tuned MPNet + LLaMA 3.3 70B는 MRR 0.860이었다. GDC 런타임은 이분 그래프 **11~33초**, LLM 재순위 **545~589초**였다. 전체 스키마를 전송하면 실험에서 더 느렸다. 달러 청구 원장이나 H에 적용할 문서당 비용은 제공되지 않는다. [논문 §§6.3–6.4, Tables 4–6](https://www.vldb.org/pvldb/vol18/p2681-freire.pdf).

Apache-2.0 코드와 별도의 Apache-2.0 GDC MPNet 가중치, GDC/Valentine 데이터, 합성 훈련 JSON, 저장소가 연결한 가중치 폴더를 확인했다. 제조업에 우선 적용할 것은 의료 가중치보다 **표준 필드에서 출발해 동일 형식의 다른 역할을 hard negative로 만드는 방법**이다. [공개 자산과 실행 방법](https://github.com/VIDA-NYU/magneto-matcher#example-usage) · [실제 가중치 파일 목록](https://huggingface.co/vida-nyu/magneto-schema-retriever-gdc/tree/main).

### JevNexus · 2026-10 arXiv v1

**각 후보가 같은 업무 속성인지 독립적으로 판정한다.** MPNet Top-20으로 범위를 한정한 뒤 원본 열과 목표 후보별 프로파일을 이진 typed question으로 만든다. 한 원본 열의 질문을 한 배치에 묶고 개별 점수를 유지한다. 여러 후보가 동시에 높거나 모두 낮을 수 있다. 공개 코드는 로컬 `/v1/systemone`의 `noul` 이진 답을 받고 전 후보 ID와 유한 범위를 검증한다. 설정의 기본값은 `candidate_context: single`이다. Open-Jev-9B는 Qwen3.5-9B 기반에 LoRA와 scalar decision head를 더한다. 비교 Magneto는 Qwen3.5-9B OpenAI 호환 로컬 서버, 추가 정제는 로컬 Jina v3.5다. [전문 §3.2–3.3, §4.1](https://arxiv.org/html/2610.09487v1#S3) · [판별 호출 코드](https://github.com/RazeenLI/JevNexus/blob/main/src/dema/model/decision.py) · [모델·리비전 설정](https://github.com/RazeenLI/JevNexus/blob/main/configs/models.yaml).

보완 근거 COMA++는 헤더의 문자 trigram·토큰 유사도와 값 TF–IDF를 사용한다. 양방향 Top-n·최고점 대비·최소 조건을 통과한 보완 점수만 결합한다. `0.4 × typed + 0.6 × 보완`은 순위용 점수다. 두 근거의 1순위가 다르고 결합 점수 Top-2 차이가 .02 미만일 때만 Top-3을 다시 정렬한다. 보완 근거가 전부 0이면 선호 미관측으로 친다. 재정렬은 기존 점수 슬롯의 순서를 바꾸며 검색 밖 후보를 복구할 수 없다. [전문 §3.4–3.7](https://arxiv.org/html/2610.09487v1#S3) · [결합 코드](https://github.com/RazeenLI/JevNexus/blob/main/src/dema/model/fusion.py) · [조건부 재순위 코드](https://github.com/RazeenLI/JevNexus/blob/main/src/dema/model/experimental_rerank.py).

6개 데이터군, 561케이스, 13,522개 원본 열에서 **766/13,522(5.665%)는 추가 listwise 정제율**이다. 기본 typed 판정은 후보가 있는 열 전반에 실행된다. 논문 case-macro MRR은 보완과 정제 제거 0.900, 정제만 제거 0.942, 상시 정제 0.928, 선택 정제 0.944다. RTX PRO 6000에서 상시·선택 정제는 16.242·15.929초/케이스였다. 위 수치는 arXiv v1의 같은 집계에 따른다. 저장소 README의 다른 집계와 섞지 않았다. 동료 심사를 완료한 출판본과 제조업 직접 등록 검증은 확인되지 않았다. [전문 §4.1, §4.3–4.5, §6](https://arxiv.org/html/2610.09487v1#S4) · [README](https://github.com/RazeenLI/JevNexus#short-reproduction-path) · [모델 감사](https://github.com/RazeenLI/JevNexus/blob/main/docs/MODEL_AUDIT.md).

코드는 MIT, Jina v3.5 공개 가중치는 CC BY-NC 4.0이다. 충파모에서는 쌍대 순위·HGB를 무료 typed 판정기로, 값·업무 관계를 독립 보완 근거로 쓸 수 있다. 값 TF–IDF는 승인받은 동등 역할 예시가 있을 때 보조 근거가 된다. 등록 허용 여부는 절대 판정과 기존 가드로 검사한다. 논문의 .02를 H에 바로 이식할 근거는 없다. [코드 라이선스](https://github.com/RazeenLI/JevNexus/blob/main/LICENSE) · [Open-Jev 모델 카드](https://huggingface.co/ZefanCai/Open-Jev-9B) · [Jina 모델 조건](https://huggingface.co/jinaai/jina-reranker-v3.5#license).

### Microsoft Learned Schema Matcher · ICDE 2023

이 논문은 **정의가 있는 산업별 표준 스키마에 고객 스키마를 연결**한다는 점에서 가장 직접적으로 유사하다. 5개 실제 고객 스키마는 속성 29~530개였고, 설명은 2곳에만 있었다. 고객 레코드에 접근할 수 없어 이름·설명·자료형·PK/FK를 사용한다. BERT featurizer는 두 속성의 이름·설명을 시퀀스로 넣고 이진 분류기를 학습한다. 표준 필드 동일 이름의 반복, 이름과 설명, PK/FK 연결은 합성 양성으로 사용하고 교란을 음성으로 쓴다. 표준별로 한 번 사전 학습하고 이후 추가되는 사람 레이블에 더 큰 가중치를 준다. [Microsoft 원문 §§III–IV](https://www.microsoft.com/en-us/research/wp-content/uploads/2022/12/icde_schema_matching.pdf).

BERT, 단어 임베딩, 편집 유사도의 세 점수를 로지스틱 meta-learner에 넣어 자기 학습으로 미라벨 쌍의 pseudo-label을 사용한다. 타입 불일치와 스키마 연결 거리도 점수에 반영한다. **Least Confident Anchor**는 PK/FK 또는 사람이 정한 앵커 중 확신이 낮은 열을 먼저 묻는다. 앵커를 소진하면 나머지 열로 확장한다. 최선 사례에서 전체 매핑에 수동 라벨 19%가 필요했고 비교 기준은 75%였다. 저자들은 무작위 선택보다 필요 레이블이 최대 11% 줄었다고도 보고한다. 이는 연구에서 모의한 사용자 확인량이다. [원문 §IV.D–E, Figure 5](https://www.microsoft.com/en-us/research/wp-content/uploads/2022/12/icde_schema_matching.pdf).

공개 비교용 RDB-Star·IPFQR·MovieLens/IMDB 결과는 원문에 있다. Microsoft 저자 구현, 고객 원자료, 실행 가중치 및 재현 명령은 공식 출판 자료에서 확인하지 못했다. 충파모는 부모·구성품·BOM 문서키 또는 재고 품목·기준일처럼 다른 열의 의미도 좁히는 앵커를 정할 수 있다. 부모와 구성품의 방향은 구분한다. 모델 추천을 pseudo-label로 재학습하기에 앞서 확정·반려 결과를 보존하는 편이 현재 승인 계약에 맞다. [Microsoft Research 출판 페이지](https://www.microsoft.com/en-us/research/publication/schema-matching-using-pre-trained-language-models/) · [원문](https://www.microsoft.com/en-us/research/wp-content/uploads/2022/12/icde_schema_matching.pdf).

### Matchmaker · ICML 2025 및 arXiv 부록

MIMIC/Synthea의 구조를 표준 OMOP에 연결하는 메타데이터 중심 방식이다. 속성·소속 테이블·정의·타입을 문서화하고 ColBERTv2로 토큰별 벡터를 만든다. RAGatouille를 이용한 검색 후보 5개와, LLM이 전체 표준 계층에서 따로 찾은 후보 5개를 합친다. 정제 LLM이 합집합을 줄이고, 문자 선택지와 `NONE`을 포함한 점수로 순위와 보류 판단을 만든다. 별첨의 모델은 Azure OpenAI GPT-4-1106, 생성 상한 1,024토큰, temperature .5였다. [arXiv §§4.1–4.3, Appendix B](https://arxiv.org/html/2410.24105#S4) · [ICML 출판본](https://proceedings.mlr.press/v267/seedat25a.html).

부록 C의 실제 프롬프트는 후보 생성, 후보 축소, 문자 선택지 부여, 각 선택지와 `NONE`의 관련도 점수 생성을 분리한다. 마지막 예시는 후보별 독립 0~100 점수를 요구한다. 본문의 token-level calibration 논의만으로 API의 실제 토큰 log probability를 사용했다고 단정할 수 없다. 부트스트랩은 쉽고 어려운 질의를 선정해 여러 단계 모델을 실행하고, 별도 평가 LLM이 최종 트레이스를 0~5로 채점한다. 높은 트레이스의 중간 입출력을 최대 네 개의 few-shot 예시로 사용한다. 가중치 갱신 대신 추론 예시를 고른다. [공개 프롬프트](https://arxiv.org/pdf/2410.24105#page=23) · [Algorithm 1 및 §4.4](https://arxiv.org/html/2410.24105#S4.SS4).

최적화·무작위 예시·예시 없음의 Top-1은 MIMIC 62.20·55.36·57.90%, Synthea 70.20·67.76·65.40%였다. Synthea에서는 추론 후보만 썼을 때 73.00%로 결합보다 높았다. 높은 엔트로피를 사람 검토로 넘긴 실험은 정답을 아는 oracle의 모의 결과다. 기존 매핑 활용은 Appendix D.4에서 표준 속성 간 직접 대응을 활용한 후처리 모의 실험이다. 정답을 기준으로 교정 가능 여부를 확인했으므로 운영의 정확도를 추정하는 자료로 쓰기 어렵다. 전체 공개 Matcher 소스·가중치·종단간 실행 진입점은 확인하지 못했다. [Tables 2–3, Figure 4](https://arxiv.org/html/2410.24105#S5) · [부록 B–D](https://arxiv.org/html/2410.24105).

비용 근거는 부록 D.1의 호출 수다. Matchmaker는 두 자료에 1,340회와 890회, ReMatch는 268회와 178회였다. 모든 쌍을 비교하는 방식보다는 적지만 ReMatch보다 다섯 배다. 부록은 일부 비LLM 비교에서 로컬 forward도 호출로 센다. 이 값을 외부 API 청구액으로 환산하지 않는다. [부록 D.1, Table 5](https://arxiv.org/html/2410.24105).

### Sato · PVLDB 2020

VizNet의 값에 대해 Sherlock의 문자·단어·문단 임베딩·통계 1,587차원 특징을 추출한다. 별도 10,000개 테이블 전체 셀을 토큰화해 LDA 400개 주제를 학습하고, 같은 테이블의 열들은 표 주제 벡터를 공유한다. 열별 주제 인식 분류 점수는 선형 CRF의 unary, 학습된 인접 역할 쌍은 pairwise다. 78개 웹 의미 유형에서 다열 표 macro-F1은 Base 0.642, 주제만 0.713, 구조만 0.681, 둘을 쓴 Sato 0.735였다. 분류 F1은 직접 등록 정밀도와 다른 지표다. [원문 §§3–5, Table 1](https://arxiv.org/pdf/1911.06311).

공개 저장소에서 Sherlock 특징 추출, LDA 학습과 CRF 설정·훈련, pretrained CRF 경로를 확인했다. Apache-2.0 코드 조건은 외부 데이터와 모델 조건에 자동으로 적용되지 않는다. 충파모는 업무 유형을 이미 알기 때문에 범용 LDA보다 **열별 값 근거와 표 내부의 품목·수량·단위 관계를 함께 쓰는 구조**가 유용하다. 관계 후보를 물리적으로 인접한 열에만 제한하면 양식 순서 변화에 민감할 수 있다. [공개 재현 안내](https://github.com/megagonlabs/sato#replicating-results) · [CRF 학습](https://github.com/megagonlabs/sato/blob/master/model/train_CRF_LC.py) · [특징 추출](https://github.com/megagonlabs/sato/blob/master/extract/feature_extraction/sherlock_features.py) · [가중치](https://github.com/megagonlabs/sato/tree/master/model/pre_trained_CRF).

### Doduo · SIGMOD 2022

요청의 마지막 제목 일부는 *Annotating Columns with Pre-trained Language Models*로 해석했다. Doduo는 값만 직렬화한 표를 BERT Base에 함께 넣고, 열 시작의 `[CLS]` 임베딩을 각 열의 문맥 표현으로 사용한다. 두 열의 표현을 이어 붙여 관계를 예측하며, 공유 인코더와 별도 task head로 열 유형과 관계의 학습 배치를 처리한다. VizNet 및 WikiTable/TURL의 라벨을 사용한다. WikiTable 열 유형·관계 F1은 Doduo 92.50/91.90, 멀티태스크 제거 91.37/91.24, 단일 열·쌍 82.45/83.08이었다. VizNet 전체의 macro-F1은 Doduo 84.6, 단일 열 77.4다. 열당 토큰 소거에서는 짧은 열 표현의 문맥 이점도 관찰했다. [원문 §§4–6, Tables 6–7](https://arxiv.org/pdf/2104.01785).

Apache-2.0 코드, 학습 스크립트, 사전 학습 가중치 아카이브와 VizNet/TURL 준비 경로를 확인했다. README 예시에는 `turl_re-colpair`가 있지만 실제 CLI는 `turl-re`와 `--colpair`를 따로 노출한다. 웹 가중치를 바로 쓰기보다 **짧은 열 표현과 행 정렬을 보존한 관계 신호**를 H의 제조업 역할 구분에 적용할 수 있다. [README](https://github.com/megagonlabs/doduo) · [데이터·가중치 스크립트](https://github.com/megagonlabs/doduo/blob/main/download.sh) · [학습 코드](https://github.com/megagonlabs/doduo/blob/main/doduo/train_multi.py) · [모델](https://github.com/megagonlabs/doduo/blob/main/doduo/model.py).

### 확인한 공개 진입점

아래 명령은 소스로 확인한 재현 경로다. 이번 조사에서는 모델 다운로드·실행·학습을 하지 않았다. 실행할 때는 코드 리비전, 데이터·가중치 체크섬, 장비와 자산별 사용 조건을 따로 기록해야 한다.

| 연구 | 실행 경로와 필요한 자료 |
|---|---|
| Magneto | `python experiments/benchmarks/gdc_benchmark.py --mode header_values_verbose --embedding_model vida-nyu/magneto-schema-retriever-gdc --llm_model gpt-4o-mini`. GDC 자료와 모델, LLM 경로용 인증이 필요하다. 학습은 Dataset 옵션 차이를 확인하고 진행한다. [README](https://github.com/VIDA-NYU/magneto-matcher#example-usage) |
| JevNexus | `python -m dema run --config configs/experiment_dev.yaml` 후 `bash scripts/evaluate.sh`. 전체 비교는 `configs/experiment.yaml`. 매니페스트, 고정 체크포인트, 로컬 서버, 호환 GPU 환경이 필요하다. [README](https://github.com/RazeenLI/JevNexus#short-reproduction-path) · [설정](https://github.com/RazeenLI/JevNexus/blob/main/configs/models.yaml) |
| Sato | `./download_data.sh`와 공개 노트북으로 저장된 특징·가중치를 평가한다. 학습은 `model`에서 `python train_CRF_LC.py -c params/crf_configs/CRF+LDA.txt`. Sherlock 경로와 특징 파일이 필요하다. [README](https://github.com/megagonlabs/sato#replicating-results) |
| Doduo | `bash download.sh`와 TURL 자료 준비 후, README와 실제 CLI를 대조해 `python doduo/train_multi.py --tasks turl turl-re --colpair --max_length 32 --batch_size 16`을 구성할 수 있다. 이 명령은 공개 코드 표기에 맞춘 재현 후보로 실제 실행은 미검증이다. [README](https://github.com/megagonlabs/doduo#training) · [CLI 코드](https://github.com/megagonlabs/doduo/blob/main/doduo/train_multi.py) |
| LSM / Matchmaker | LSM은 공개 벤치마크 설명과 수식, Matchmaker는 부록 설정·프롬프트·MIMIC/Synthea 연결을 확인했다. 공식 종단간 공개 실행 진입점은 확인하지 못했다. [LSM 원문](https://www.microsoft.com/en-us/research/wp-content/uploads/2022/12/icde_schema_matching.pdf) · [Matchmaker 부록](https://arxiv.org/html/2410.24105) |

보충으로 ConStruM preprint는 구조 트리와 비슷한 필드군의 차이를 사용해 제한된 토큰으로 근거를 고른다. 충파모에서는 전체 업무 사전보다 `가용–실물–할당 재고`, `기준 생산량–단위 소요량–손실률`처럼 검증할 혼동군에 문맥을 집중하는 근거다. H에서의 효과는 후속 검증 대상이다. [ConStruM 원문](https://arxiv.org/html/2601.20482v3) · [프로젝트의 선행 논문 실험](MAPPING_RESEARCH_PAPER_BENCHMARK_20261124.md).

조사 시점 공개 코드 리비전이다. [Magneto `6620623`](https://github.com/VIDA-NYU/magneto-matcher/commit/6620623265fc7feac0f053996e62b68a13a72a57) · [JevNexus `7e11949`](https://github.com/RazeenLI/JevNexus/commit/7e119492abf51cf095e502baa768d26971b494a6) · [Sato `c19ace3`](https://github.com/megagonlabs/sato/commit/c19ace3bc7d216dbb3442e2d6c7794df097ba1f7) · [Doduo `f3ae5aa`](https://github.com/megagonlabs/doduo/commit/f3ae5aace5d8364065a3cc3b74ce6cde2c928679) · [Flatfile 플러그인 `8f07471`](https://github.com/FlatFilers/flatfile-plugins/commit/8f074715c053b9bc772301f5e99e870208fcb32a).

## 2. 상용 서비스에서 공개적으로 확인되는 기술

| 서비스 | 공식 문서·공개 코드의 동작 | 충파모에 적용할 수 있는 방식 |
|---|---|---|
| **Flatfile** | 사용자 결정 이력을 환경과 스키마로 분리하며, 목적 워크북 매핑을 끝낸 결과를 반영한다. 새 이력 반영과 삭제를 지원한다. 공개 Automap 플러그인은 서버 `getExecutionPlan`의 `fieldMapping`이 비어 있지 않고 각 항목의 `certainty`가 설정된 Strong/Absolute 또는 Absolute 조건을 만족할 때 작업을 실행한다. 서버 매핑 모형의 학습 방식은 공개 플러그인에서 확인할 수 없다. 공개된 90% 이상 주장과 H의 정밀도는 분모가 다르다. [이력 정책](https://support.flatfile.com/articles/8421984657-how-does-flatfile-ensure-mapping-is-as-accurate-as-possible) · [매핑 단계](https://support.flatfile.com/articles/8569925090-mapping-data) · [플러그인 코드](https://github.com/FlatFilers/flatfile-plugins/blob/main/plugins/automap/src/automap.service.ts) | 초기 업로드와 반복 양식을 분리하고 확정·무효화 이력을 관리한다. 문서 전체의 검토 필요 항목을 기록한다. |
| **OneSchema** | SDK에 exact·fuzzy·사용자/조직 이력이 있다. AI는 남은 업로드 열과 템플릿 열에 대한 후보를 제안하고 사용자가 검토한다. 컬럼 매핑과 picklist 값 매핑을 분리한다. 여러 원본 열을 합칠 필드는 명시적 multi-mappable 설정과 후처리 hook으로 정의한다. 외부 모델에는 매핑을 위한 헤더·열·템플릿 문맥을 제공한다고 설명한다. [AI와 데이터 처리](https://docs.oneschema.co/docs/ai-bundle) · [SDK 전략](https://docs.oneschema.co/docs/configuring-customizations-via-sdk) · [다중 원본 계약](https://docs.oneschema.co/docs/using-multi-mappable-columns) | 확정된 매핑을 잠근 뒤 잔여 열만 검토한다. 여러 원본 열의 연결은 계약에 정의된 변환의 일부로 다룬다. |
| **Dromo** | `label/key`, `alternateMatches`, `autoMatch`, `requireMapping`, `manyToOne`을 필드마다 둔다. `autoMapHeaders`는 같은 `importIdentifier`의 과거 매핑을 불러오며 사용자가 고칠 수 있다. 서버 이력은 브라우저 전용 `DISABLED`와 별도다. `MAPPINGS_ONLY`에서는 매핑 외 select형 고유값도 저장할 수 있다. FAQ는 일부 AI 매핑에 OpenAI를 사용한다고 밝힌다. [필드 계약](https://developer.dromo.io/reference/fields/fields) · [동기화·이력 설정](https://developer.dromo.io/reference/settings/settings) · [FAQ](https://developer.dromo.io/faqs) | XLSX의 샘플값은 로컬에서 검사한다. 자동 기본 선택 대상과 필수 사용자 확인 필드를 분리하고 파일명만으로 이력을 연결하는 경우를 막는다. |
| **SAP S/4HANA Migration Cockpit** | 객체별 템플릿·스테이징을 정의한다. 기존 값을 표준 값에 연결하는 task와 고정 기본값 task를 구분한다. 열린 매핑을 처리한 뒤 시뮬레이션에서 마이그레이션 메시지를 확인한다. 이 문서는 객체별 이전 절차의 근거다. [마이그레이션 단계](https://help.sap.com/docs/sap_s4hana_on-premise/29193bf0ebdd4583930b2176cb993268/c67e14ff693e423aae2b96d9f3b0fc91.html) · [시뮬레이션](https://help.sap.com/docs/SAP_S4HANA_ON-PREMISE/29193bf0ebdd4583930b2176cb993268/0ee46d72aa734da6ba5d9285da4d7148.html) | 의미 후보, 매핑 확인, 변환·계약 검증, 적재 승인을 분리한다. 검증 이슈를 원본 열과 행으로 연결한다. |
| **Microsoft Power Query** | Fuzzy merge는 텍스트 값 조인에 Jaccard 유사도, 임곗값, 최대 후보, 별칭 변환 테이블과 점수 표시를 제공한다. [공식 fuzzy merge](https://learn.microsoft.com/en-us/power-query/merge-queries-fuzzy-match) | 승인된 별칭과 값 표기 교정에 한정해 참고한다. 값 조인의 성공률로 XLSX 열 매핑을 평가하지 않는다. |

비교 범위는 공개 문서·소스에서 보이는 동작이다. 공급자의 비공개 학습 데이터·확률 보정·프롬프트·문서별 호출 절감률은 확인되지 않았다. 제품에 H와 회사 파일을 업로드하는 검증은 수행하지 않았다.

## 3. 우리 프로젝트에 적용할 설계

### P1. 승인 매핑을 양식 단위로 재사용하고 앵커를 먼저 확인

- 이력 키는 조직·데이터셋·업무 유형·표준 스키마 버전·업로드 흐름·헤더 구조 지문을 포함한다. 같은 양식의 새 데이터는 파일 SHA가 달라질 수 있다. 파일 SHA는 감사 연결에 쓰고 구조와 단위는 별도로 대조한다. 확정자·확정 시각·매핑 버전·폐기 여부와 적용한 변환 버전을 기록한다.
- 재등장 양식은 원본 열 ID/헤더·단위·필수 열·자료형·대상 유일성을 다시 검사한다. 이전 확정을 추천하며 열 추가·역할 교체·단위 변경은 재검토로 보낸다. 다른 조직과 스키마 버전의 이력을 격리하고 추천 결과를 확정 이력으로 기록하지 않는다.
- 신규 양식에서 먼저 물을 열은 낮은 점수뿐 아니라 다른 열의 판정도 바꾸는 앵커다. 예를 들어 형식이 같은 BOM 상위 품목과 구성품이 함께 애매하면, 반복되는 상위 키와 구성품의 다양성을 원본 좌표와 보여준다. 사용자 응답 한 번이 두 역할을 좁혔는지 측정한다. [LSM 앵커 §IV.E](https://www.microsoft.com/en-us/research/wp-content/uploads/2022/12/icde_schema_matching.pdf) · [Flatfile 이력 정책](https://support.flatfile.com/articles/8421984657-how-does-flatfile-ensure-mapping-is-as-accurate-as-possible) · [OneSchema SDK](https://docs.oneschema.co/docs/configuring-customizations-via-sdk).

이력의 효과는 재등장 양식에서 검증한다. 기존 파일 순서와 확인 이력이 있을 때 처음 등장과 재등장을 분리하고, 해당 파일보다 앞서 확정된 레코드만 쓴다. 이력이 부족하면 개선 수치는 미확정이다.

### P2. 업무 역할 대조를 별도 근거로 만들고 의미와 등록 적합성을 구별

현재 `make_candidates`는 등록 호환성이 있는 대상을 후보로 만들고, `assemble`은 보정 점수로 추천 여부를 거른다. 의미가 맞아도 원래 값 포맷으로 등록이 불가능한 경우에는 증거가 후보 선택 전에 제거될 수 있다. 기존 가드를 유지하면서 의미 판정과 등록 상태를 따로 보존한다. [현재 후보 구성](../scripts/mapping_fixed_h_models.py) · [검증기와 추천 조립](../scripts/mapping_fixed_h_verifier.py) · [현재 답변 가드](../contracts/mapping_review.py).

| 단계 | 결과와 근거 |
|---|---|
| 의미 판정 | 표준 필드 후보, 다른 업무 역할, 의미 미확정. 후보를 지지하거나 반박한 헤더·프로파일·같은 행의 값 관계와 원본 좌표 ID. 증거 없음도 별도 표시. |
| 등록 적합성 | 원본 직접 사용 가능, 명시 변환 필요, 검토 필요, 호환성 차단. 형식·단위·필수·중복은 기존 계약으로 평가. |
| 사용자 제안 | 확정 전 추천, 검토 후보, 변환 안내, 제외. 추천 점수와 승인 권한은 독립. |

**추가할 증거는 동일 형태의 서로 다른 역할을 대조하는 표준 필드 카드다.** 완제품 코드는 문서 그룹 내 반복과 구성품 관계의 방향을 보고, 구성품 코드는 같은 그룹에서의 변화와 단위당 수량 연관을 본다. BOM 문서 키와 판본은 동일한 품목에 여러 문서·판본이 있을 수 있다는 조건에서 조사한다. 수량은 기준 생산량·단위·표시 형식과의 관계를 보고, 작은 소수만으로 손실률을 판단하지 않는다. 가용/실사/할당은 동일 기준일·품목·집계 단위일 때만 행의 수량 관계를 증거로 인정한다. 승인자·거래처·위치 코드는 품목과 모양이 비슷하므로 반대 근거의 대상이다.

- 최근 HGB·MILP에 이미 있는 반복·이웃 특징은 재사용한다. 새 비교 변수는 필드별 반대 근거, 의미와 등록 적합성의 분리, 확인된 역할 예시다. Hungarian과 BOM 관계 MILP가 H에서 같은 최종 추천을 낸 상태에서 같은 점수 위의 배정기 교체는 우선순위가 낮다.
- 기존 61개 추천 기준 오류에서 이전 무료 기준이 22개를 해결했고 새 보수 검증이 2개를 추가 복구했다. 검색 누락, 낮은 순위, 절대 적합성 부족, 등록 형식 보류를 따로 집계한다. Pro가 직접 대상인데 변환·비매핑으로 판정한 176건에는 같은 방식으로 원응답의 근거와 정답을 대조한다.
- 표준 필드 기반 증강을 진행할 경우 미확정 열을 음성으로 해석하지 않는다. 관리자 ID와 실제 구성품 코드처럼 혼동 예시를 발견하면 설명과 관계를 포함한 확인 사례로 보존한다. raw H 정답으로 대조 예시를 만들면 해당 결과를 H 개발 수치로 표시한다. [고정 H 원인 감사](MAPPING_FIXED_H_BOTTLENECKS_20261127.md) · [Magneto 대상 기반 학습](https://www.vldb.org/pvldb/vol18/p2681-freire.pdf) · [JevNexus 근거 분리](https://arxiv.org/html/2610.09487v1#S3) · [Doduo 관계 표현](https://arxiv.org/abs/2104.01785).

### P3. 문서별 예상 개선을 기준으로 잔여 열만 외부에 요청

1. 로컬 추천을 잠근다. 독립 근거가 충돌하고 마진이 낮은 열, 독립 근거가 없어 검토가 필요한 필수 열, 유효 후보 간 배정 충돌을 서로 다른 라우팅 사유로 남긴다. 기존에 검증된 비매핑·변환·호환성 차단은 별도 상태로 유지한다.
2. 대상 열·후보 역할 정의·후보를 구별하는 최소 표 문맥을 문서당 한 요청에 묶는다. 후보 밖 표준 필드를 탐색하는 경로는 후보 검색 누락 징후에 한정한다. 반환 ID는 제공한 원본 ID와 연결하고, 의미와 원본 직접성을 별도로 요청한 뒤 기존 가드를 적용한다.
3. G 같은 개발 자료에서 문서별 `추가 정확 추천 - 오류 가중치 × 신규 오추천`의 기대 변화와 토큰 비용을 같이 추정한다. 기존 정답 손실·중요 필드 오류를 별도로 기록한다. 열 단위 정제율과 실제 문서 단위 호출·캐시 적중률은 별개다.
4. 과거 표적 프롬프트의 공통 18문서·54열에서 일반과 업무 전문 프롬프트는 기존 Pro HOLD를 복구하지 못했고, 명시 열 ID·전체 표 문맥은 2건을 복구했다. 이 표본으로 전체 프롬프트 우열을 확정하지 않는다. 기존 응답이 뒷받침하지 못하는 특정 가설만 승인된 합성 자료와 비용 가드 안에서 별도로 고정해 비교한다. [기존 프롬프트 비교](MAPPING_FIXED_H_BOTTLENECKS_20261127.md#프롬프트-실측-응답-재생) · [JevNexus 선택 정제](https://arxiv.org/html/2610.09487v1#S4) · [OneSchema 잔여 열](https://docs.oneschema.co/docs/ai-bundle).

## 4. 후속 검증의 통과 기준

| 검증 | 최소 비교 및 판단 기준 |
|---|---|
| 확정 이력 재사용 | 앞서 확정된 이력만 허용한다. 파일명 동일·스키마 다름, 역할 교체, 단위 변경, 반려 이력, 새 필수 열을 확인한다. 재등장 자료가 없으면 효과 미검증으로 남긴다. |
| 역할 근거 효과 | 현재 HGB 기준·필드 카드만·관계만·결합을 같은 열에서 비교한다. 기존 개발 양식군에서 먼저 정책을 고정하고 후보 포함·절대 적합·충돌·등록 차단으로 경로를 나눈다. |
| 사용자 확인 효과 | 앵커 우선과 낮은 점수 우선을 확인 열 수·수동 선택 수·확정 시간으로 비교한다. 정답을 자동으로 알려주는 oracle 재생은 따로 표시한다. |
| 유료 경로 | 같은 H 문서에서 무료·선택 Pro·Pro 전체의 문서별 정확도와 비용을 비교한다. 정밀도, Recall, 과다 HOLD, 기존 정답 손실, 직접·비매핑·변환 오추천, 완전 정답 무료 문서를 함께 보고한다. |

목표는 과다 HOLD ≤5%, 정밀도 ≥98%, Recall ≥95%다. 현재 H 분모 768·144·48은 유지한다. Recall 목표에는 정확 추천 730개가 필요해 현재 Pro 경로보다 최소 170개가 더 필요하다. 열·행은 한 파일 안에서 상관되므로 정책 간 차이의 불확실성은 가능하면 문서 또는 양식군 단위의 쌍체 재표본으로 보고한다. H는 재사용 개발 자료다. 회사 양식의 독립 자료나 실제 사용자 확인이 없으면 일반화 개선을 확정하지 않는다.

이번 작업은 원문·부록, 공급자 공식 문서, 공개 코드·설정의 열람과 기존 연구 결과의 대조다. 신규 실험, 모델 실행, 제품 API 호출, H 생성·교체 및 운영 반영은 수행하지 않았다. [기준선과 실패 분석](MAPPING_FIXED_H_BOTTLENECKS_20261127.md) · [선행 논문 비교](MAPPING_RESEARCH_PAPER_BENCHMARK_20261124.md).
