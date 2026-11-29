# Solar 연구 한도 조정과 메인 PC 원장 대조

2026-11-26 (KST), 보조 Windows PC, 김대영. `main`과 `origin/main`은 `3a45033`이다. 공용 실행기 한도를 승인된 USD 20으로 설정했다. 최신 메인 PC 원장 사본이 없어 신규 Solar 호출 0건, 신규 비용·예약 USD 0이다. [이전 Solar 연구](MAPPING_SOLAR_HOLD_STUDY_20261126.md) · [공식 Usage 정산](MAPPING_UPSTAGE_USAGE_RECONCILIATION_20261126.md)

## 공용 한도와 연구 한도

| 기준 | VAT 포함 상한 |
|---|---:|
| 공용 원장 + 이번 연구 원장의 계산액과 미확정 예약 | USD 20.00 |
| 이번 연구의 총 계산액과 미확정 예약 | USD 3.00 |
| 개발 단계 | USD 1.00 |
| H 독립 평가용으로 확보한 예산 및 단계 계획 상한 | USD 2.00 |

변경된 공용 실행기는 별도 연구 원장의 계산액과 예약을 공용 한도에 합산한다. 별도 원장에 이미 예약된 요청 SHA는 공용 실행기에서 다시 전송할 수 없다. 새 공동 상한을 사용하는 일반 실행에는 검증된 메인 PC Phase 8 원장 이력이 필요하다. 새로운 연구는 공용 잠금을 사용하고 별도 원장에만 기록한다. 두 PC에서 동시에 유료 실행하면 한 PC의 파일 잠금만으로 조정할 수 없으므로 유료 실행은 한 기기에서 순차 진행하고 다음 기기에 최신 원장·연구 원장·캐시를 인계한다.

개발 132건은 이전과 같은 자료와 요청 본문으로 재검토했다. 요청 지문 132개 전부 및 비용 상한 **USD 0.14854312**가 일치했다. 현 보조 PC의 예비 검토 계획 SHA는 `af73e9837ae4ce63ae9c45ef4c5c6b3d4dca750875ee9864545d05c8d926dec4`다. 이는 Phase 8 동기화 이후 생성하는 실행 계획과 구분된다. 메인 PC 계산·예약 USD 9.92067637을 기준으로 개발 계획을 전액 예약해도 예상 누적액은 USD 10.06921949다.

Upstage 공식 비교표의 단가는 백만 토큰당 일반 입력·캐시 입력·출력 순으로 Mini 4 **USD 0.05/0.005/0.20**, Pro 4 **0.15/0.03/0.60**, Preview **0.01/0.001/0.04**다. 연구 가드는 Mini·Pro의 할인 전 단가를, Preview의 예약에는 Mini 할인 전 단가를 적용했다. 공급사 공시 단가로 계산한 추정액은 별도로 기록하도록 준비했다. 한국어 Preview 모델 페이지와 영어 페이지의 전환 일정 표시가 달라, 실제 재개일에 다시 확인하고 다른 스냅샷으로 자동 전환하지 않는다. [모델별 적용 요율](https://console.upstage.ai/ko/docs/models/compare/generative-intelligence) · [공개 정가](https://www.upstage.ai/pricing/api) · [Preview 한국어 페이지](https://console.upstage.ai/ko/docs/models/solar-mini-4-5-preview) · [Preview 영어 페이지](https://console.upstage.ai/docs/models/solar-mini-4-5-preview)

## 메인 PC에서 가져올 원본

작업 공간과 인계 관련 로컬 경로에서 찾은 공용 원장과 기존 `04-solar-history.zip` 안의 원장은 모두 **Phase 8 이전 SHA `447e500d…`**였다. 공식 Usage CSV에는 요청별 원장 이벤트 또는 응답 본문이 없다. 메인 PC는 이 환경에서 연결된 파일 시스템에 없었다. 현재 원본을 재구성하거나 예약을 해제하지 않았다.

메인 PC의 `.artifacts/mapping-research/upstage/`에서 다음을 복사한다. 보조 PC에서는 기존 디렉터리에 덮어쓰지 않고 `.artifacts/mapping-research/solar-mapping-study-20261126/main-pc-phase8/`에 같은 구조로 둔다.

1. **`billing.jsonl` 원본 1개**. SHA-256 `868ab95fcb3f5f62d94110791b13a9641ec36d55db006d07451b751ed454e179`.
2. **Phase 8 추가 요청의 `<request_sha256>.json` 응답 캐시 30개**. 위 원장의 마지막 60개 이벤트에서 `RESERVED`의 요청 SHA 30개를 읽으면 파일을 지정할 수 있다. 선별이 어렵다면 원장과 응답 캐시로만 구성된 상위 폴더 사본으로도 대조할 수 있다.

`sync-check`는 고정 원장 SHA, 이벤트 4,178개로 구성된 기존 원장의 접두부, 추가 예약·완료 각 30개, 모델별 10개, 요청 ID 중복, 원장과 캐시의 응답 본문 SHA·모델·사용량·응답 ID를 검사한다. 원장 각 요청의 예약과 정산액 합계 및 순증 USD 0.01385329도 검증한다. 실제 메인 PC 파일이 없으므로 위 30건의 개별 정산은 미확인이다. 구조가 같은 대역 30건으로 검증 경로를 실행했고, 현재 원장에서는 `MAIN_PC_LEDGER_VERSION_MISMATCH`로 차단됨을 재현했다. [Phase 8 당시 기록](MAPPING_SOLAR_PHASE8_20261124.md)

원본을 받은 뒤 현행 코드에서 아래 순서로 대조·실행할 수 있다. 기존 연구 Python 환경과 당일 공식 단가를 확인한다. 상한 승인 외에 환경의 외부 전송 승인 절차는 그대로 적용된다.

```powershell
./.venv/Scripts/python.exe -X utf8 scripts/evaluate_mapping_solar_study.py sync-check
./.venv/Scripts/python.exe -X utf8 scripts/evaluate_mapping_solar_study.py freeze
./.venv/Scripts/python.exe -X utf8 scripts/evaluate_mapping_solar_study.py run --plan .artifacts/mapping-research/solar-mapping-study-20261126/development-request-plan-v2.json
./.venv/Scripts/python.exe -X utf8 scripts/evaluate_mapping_solar_study.py final-plan
./.venv/Scripts/python.exe -X utf8 scripts/evaluate_mapping_solar_study.py final-run --plan .artifacts/mapping-research/solar-mapping-study-20261126/independent-h-request-plan.json
```

H 계획은 완료된 개발 결과의 지문과 선정 정책을 기록한 뒤 생성한다. 세 모델 전체 표 응답과 개발에서 고른 정책을 비교하고, H 정답은 요청 생성 및 정책 선정에 사용하지 않는다. H의 CatBoost 319정답·47오추천·433 HOLD는 기존 결과이며 이번에 Solar 비교를 수행하지 않았다.

Phase 9 동결 자료와 승인 SHA는 그대로다. 기존 `code_digest()`가 공용 실행기 소스까지 포함하므로 변경된 작업본에서 기존 Phase 9 승인으로 실행을 시도하면 원래의 지문 검사가 거부한다. 동결 Phase 9는 승인 당시 Git `3a45033` 코드로 별도 검증하며, 해당 소스의 정규화 결합 지문 `d19f7a9965c47243b720feadb14d4ddd31e7f01cc7320a5a24aa9864d0930476`을 Git 객체에서 재현했다. Phase 9 가드와 승인 SHA를 다시 쓰지 않았다. [Phase 9 동결 기록](MAPPING_SOLAR_ADVANCED_OPTIMIZATION_20261124.md)

## 신규 호출 없이 실행한 G 추천 게이트 실험

동결 CatBoost의 후보와 가중치를 고정하고 개발 G의 추천 임곗값만 바꿨다. H는 이 실험에 사용하지 않았다. 기존 정확 추천 423건은 모든 실험에서 보존됐다.

| 임곗값 | 정확 추천 | 오추천 | 과다 HOLD | 정밀도 | Recall |
|---:|---:|---:|---:|---:|---:|
| 0.76 기준 | 423 | 48 | 177 (28.92%) | 89.81% | 69.12% |
| 0.65 | 438 | 53 | 159 (25.98%) | 89.21% | 71.57% |
| 0.45 | 469 | 73 | 119 (19.44%) | 86.53% | 76.63% |
| 0.20 | 520 | 143 | 38 (6.21%) | 78.43% | 84.97% |
| 0.00 | 548 | 220 | 0 | 71.35% | 89.54% |

0.76에서 0.65로 낮추면 정답 15건을 복구하고 신규 오추천 5건이 생겼다. 0.76에서 0으로 내리면 정답 125건을 복구하지만 신규 오추천이 172건 생긴다. 후보 순위를 그대로 둔 임곗값 완화는 연구 목표를 달성하지 못했다. G에서 확인된 BOM 문서 키·판본, 가용/현재/할당 재고, 담당자·위치 식별자, 직접/변환 구분의 업무 근거를 Solar 단독·HOLD 복구·기존 추천 재검증에서 우선 비교한다. [G 실패 및 캐시 비교](MAPPING_SOLAR_HOLD_STUDY_20261126.md)

임곗값 전 결과는 `g-gate-ablation.json`, 예비 개발 계획은 `development-request-plan-v2-review.json`에 있다. 원래 연구 자료·모델과 공용 원장 원본, Phase 9 자료를 보존했다. 운영 코드·프론트엔드·Docker·PostgreSQL 변경과 Commit·Push는 없었다.
