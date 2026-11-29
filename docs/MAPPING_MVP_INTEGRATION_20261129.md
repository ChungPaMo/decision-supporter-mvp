# AI 컬럼 매핑 연구 종료 및 MVP 통합 · 2026-11-29

동결한 전체 근거 결합의 판단 로직을 기존 읽기 전용 추천 API에 통합했다. 기본 추천은 기존 `recommend()` 흐름을 사용한다. 새 경로는 서버가 지정한 데이터셋에서 표 범위를 명시한 BOM·재고 XLSX에만 적용한다. 후보를 보여준 뒤 사용자가 열을 확정하고, 배치 등록·검증·승인은 기존 API에서 각각 실행한다.

## 1. 기술 선정과 연구 종료

| 개발·회귀 재생 기준 | 정확 추천 | 오추천 | 과다 HOLD |
| --- | ---: | ---: | ---: |
| H | 736 | 1 | 31 |
| I | 682 | 0 | 8 |
| Phase 9 | 1,028 | 1 | 11 |

기준 연구는 정상 HOLD 584열과 변환 대상 98열도 보호했다. 신규 Dense·HGB 연구 모델과 Phase 9 동결 자료는 보존했다. 이번 MVP에는 선택한 정책의 **기존 Relational SketchMatcher와 기존 HGB 검증기**를 연결했다. 표 문맥 Dense나 이후 후보 검색 실험 모델의 가중치는 불러오지 않는다. 합성 평가셋 추가, 모델 학습 및 지표 최적화는 종료했다. [근거 결합 보고서](MAPPING_DOMAIN_GENERALIZATION_20261129.md) · [후보 검색 최종 보고서](MAPPING_RETRIEVAL_AND_LOCAL_MODEL_OPTIMIZATION_20261129.md) · [운영 통합 설계](MAPPING_PRODUCTION_INTEGRATION_PLAN_20261127.md)

위 수치는 보관된 여러 Solar 판단을 함께 사용한 개발·회귀 결과다. MVP는 실제 요청의 선택 범위에서 읽을 수 있는 관측만 쓰며, 과거 역방향·전문·후보별 응답을 불러오지 않는다. 따라서 표의 수치를 MVP의 정확도나 기업 양식 일반화 성능으로 사용하지 않는다.

## 2. 변경 구조와 API 호환성

| 경로 | 역할 |
| --- | --- |
| [config.py](../backend/app/config.py) | 기본 비활성 플래그, 데이터셋 허용 목록, 로컬 모델 위치, 별도 Solar 플래그 |
| [recommendation.py](../backend/app/ingest/recommendation.py), [ingest_assistance.py](../backend/app/api/ingest_assistance.py) | 기존 RapidFuzz·승인 마스터·사용자 선택 처리 후 선택적으로 읽기 전용 후보 추가 |
| [mapping_fusion_service.py](../backend/app/ingest/mapping_fusion_service.py) | 요청 단위 관측과 범위 가드, 모델 수명 및 장애 복귀, existing_mapping과 후보의 분리 |
| [mapping_fusion.py](../backend/app/ingest/mapping_fusion.py), [mapping_fusion_rules.py](../backend/app/ingest/mapping_fusion_rules.py) | 업무 역할·원본 형식·표 관계 검증, 서로 다른 공급사 모델의 지지와 반증, 표 안의 고유 역할 배정 |
| [mapping_fusion_models.py](../backend/app/ingest/mapping_fusion_models.py), [mapping_model_features.py](../backend/app/ingest/mapping_model_features.py) | 동결 가중치 검증 및 CPU 추론 |
| [ingest_ai.py](../backend/app/api/ingest_ai.py), [upstage.py](../backend/app/integrations/upstage.py) | 기존 명시적 AI 검토의 단계형 선택 검토와 공용 비용·전송 가드 |
| [단위·계약 테스트](../backend/tests/test_mapping_mvp_fusion.py) · [격리 SQL 실행기](../tests/e2e/verify_mapping_fusion_postgres.py) · [Edge 시나리오](../tests/e2e/verify-mapping-fusion-browser.mjs) | 기존 계약, 모델 후보, 장애, DB와 실제 사용자 조작 검증 |

`POST /ingest/mapping-suggestions`와 `POST /ingest/classified-mapping`의 입력·응답 DTO, 라우트와 최대 3후보 구조는 그대로다. 추가 후보는 기존 문자열 필드에 `method=EVIDENCE_FUSION_V1`을 넣고 `requires_review=true`를 유지한다. 기존 매핑, 확정에 필요한 HOLD, 수동 override, 승인 마스터의 데이터셋·지문, 원본과 선택 범위는 기존 계약을 따른다. 등록 적합성이 없는 열은 신규 후보에서 제외하며, 역할을 이미 점유한 기존 매핑은 그대로 둔다. `approval_required=true`, `persisted=false`, `auto_approve=false`이고 등록·승인 쓰기는 `/batches` 흐름으로만 일어난다.

정확·규칙과 로컬 모델을 먼저 적용한다. 승인된 마스터는 요청 데이터셋의 기존 SQL 저장소에서 조회한다. 추천 모듈은 파일 간 기억, 업로드 내용 캐시, 외부 공유 이력, 평가 정답과 패널 식별자를 사용하지 않는다. 프로세스 공용 상태는 입력과 무관한 모델 가중치뿐이다. 현재 조직 로그인·권한 모델은 서비스 공통 계층 과제로 남아 있으므로, 운영자 설정의 데이터셋 허용 목록을 조직 권한으로 간주하지 않는다.

## 3. 격리 환경 설정과 복귀

기존 환경 파일은 수정하지 않았다. 격리 프로세스에서만 다음 값을 설정한다. 서버의 일반 추천에는 Solar를 호출하는 코드 경로가 없다.

```powershell
$env:AI_MAPPING_FUSION_ENABLED = 'true'
$env:AI_MAPPING_FUSION_DATASETS = '["CHUNGPAMO-2027"]'
$env:AI_MAPPING_FUSION_MODEL_DIR = (Resolve-Path .artifacts/mapping-mvp-20261129/models).Path
$env:AI_MAPPING_FUSION_SOLAR_ENABLED = 'false'
```

모델 디렉터리는 로컬 절대 경로다. 검증한 `robust.pt` 797,147바이트의 SHA-256은 `722e4e62b8b02ba4b4dd5adb3a8e1c707b1097104623ccd818340c76e7c1f681`, `exact-relations.joblib` 157,735바이트의 SHA-256은 `e82835cc2ed43b5ad18c4f71a3946aedf486deb5ab6df250658b03272445f4d0`이다. 서버는 파일 크기와 SHA를 확인한 바이트만 CPU에 로드한다. PyTorch는 `weights_only=True`를 사용한다. joblib은 체크섬에 고정한 보관본만 가져온다. 가중치는 Git 제외 디렉터리에 별도로 배치한다.

검증 환경은 Python 3.11.9, PyTorch 2.6.0+cpu, scikit-learn 1.9.1, NumPy 2.4.6, SciPy 1.17.1, joblib 1.6.0이다. 기존 인계 환경에 설치된 패키지를 격리 실행의 `PYTHONPATH`로만 제공했다. 일반 서비스 기동 의존성은 그대로다. 첫 적격 요청에서 프로세스당 한 세트를 로드한다. 테이블 한 개·32열·2,500행을 상한으로 두고 Torch는 최대 2스레드, 프로세스당 동시 추론은 하나로 제한한다. 한도 초과, 모델 누락·손상, 추론 실패, 또는 동시 사용 중에는 기존 후보를 반환한다. 플래그를 끄고 프로세스를 재기동하면 신규 후보가 사라지고 메모리가 회수된다.

### 새 PC에서 모델 복원

1. 팀의 내부 인계 저장소에 보관된 파일에서 두 모델만 가져온다. 전체 인계 ZIP, API 캐시, 비용 원장 및 `.env`는 실행에 필요하지 않다. 인계본의 상대 위치는 `staging/repo/.artifacts/mapping-research/solar-mapping-study-20261126/` 아래의 `single-document-20261127/local/robust.pt`와 `single-document-optimization-20261127/local-verifier/exact-relations.joblib`이다.
2. 파일 크기와 `Get-FileHash -Algorithm SHA256` 결과를 위 기록과 대조한 뒤 동일한 파일명으로 `.artifacts/mapping-mvp-20261129/models/`에 둔다. 이미 파일이 있으면 두 해시를 비교한다. 불일치 시 기존 사본을 보존하고 검증된 사본을 별도 로컬 디렉터리에 둔다.
3. Python 3.11 API 실행 환경에 [선택 CPU 의존성](../backend/requirements-mapping-fusion.txt)을 설치한다. 검증된 인계 환경을 재사용해도 된다. PyTorch CPU 휠은 검증된 인계본 또는 PyTorch의 CPU 배포 채널에서 확보한다. 일반 백엔드 설치에는 선택 의존성이 필요하지 않다.

```powershell
.\.venv\Scripts\python.exe -m pip install -r backend/requirements-mapping-fusion.txt
.\.venv\Scripts\python.exe -m pip install --index-url https://download.pytorch.org/whl/cpu 'torch==2.6.0+cpu'
.\.venv\Scripts\python.exe -m pip check
```

기동 전에 로컬 전용 실행 셸에서 위 플래그를 설정한다. `AI_MAPPING_FUSION_DATASETS`에는 검증할 데이터셋 ID만 넣고 Solar는 `false`로 유지한다. `scripts/backend.ps1`로 백엔드를 기동한 뒤 BOM·재고 XLSX의 표 범위를 선택하고 컬럼 후보를 조회하면 기존 Top-3 계약에서 `EVIDENCE_FUSION_V1` 방식을 확인할 수 있다.

### 선택적 Solar

`POST /ingest/ai-mapping-review`의 기존 `external_review=true`에서만 새 Solar 검토를 요청할 수 있다. 기본값을 켜려면 별도 승인과 운영자 설정이 필요하다. 다음 모든 조건을 충족해야 한다.

- 일반 융합 플래그와 Solar 전용 플래그, 기존 Upstage·AI 매핑·외부 전송 허용 플래그
- 운영자가 합성 출처로 검증한 **정확한 원본 SHA-256과 현재 데이터셋의 쌍**, 유효한 기존 키
- 요청 단위 명시적 동의와 `app.state.upstage_cost_tracker`의 원자적 비용 예약
- 로컬이 해결하지 못한 검토 대상, 허용 열 수와 공급사 입력 크기·타임아웃 가드

Preview에서 시작해 판단이 남은 경우 Mini와 Pro로 후보를 검토한다. 각 요청을 공용 예산 가드에서 예약하며 모델별 지지는 한 번만 센다. 요청에는 선택 위치 식별자, 헤더, 집계 형식과 스키마만 넣는다. 원본 파일, 셀 값, 파일명, 데이터셋 ID, 원본 지문은 보내지 않는다. 승인된 SHA 목록은 서버 설정이며 사용자 제출값으로 추가할 수 없다.

타임아웃, HTTP 오류, 구조화 응답 오류, 비용 예약 거부 시 이미 확인된 로컬 후보를 반환한다. 비용 추적기가 없으면 전송 전에 차단한다. 기존 DTO의 `run`은 가장 최근 성공한 공급사 요청이고, 모든 시도의 정산은 공용 비용 가드의 책임이다. 실제 공급사 응답·요율·청구 및 운영 비용 가드의 인프라 연결은 이번에 검증하지 않았다. AI 검토용 UI의 신규 버튼도 추가하지 않았다.

## 4. 검증 결과와 실측

- 실제 고정 모델을 H·I 220문서 1,810열의 동일한 관측으로 실행했다. 기존 추론과 HGB 점수는 일치했다. 신경망 최대 절대 차이는 H `4.77e-7`, I `3.58e-7`이다. 데이터셋은 인계된 회귀 입력이고 모델 추론 동등성을 확인한 측정이다.
- PostgreSQL 16.6의 `127.0.0.1:55433/chungpamo_regression`에서 전용 컨테이너·볼륨·역할·sentinel·revision `0010`·기존 업무 행 0건·개발 DB 접속 권한 부재를 확인했다. 데이터베이스 스키마 재생성, 초기화, 마이그레이션은 필요하지 않았다.
- 실제 SQL API에서는 승인 마스터 조회, BOM과 재고의 신규 후보, 기능 플래그 비활성 복귀, 다른 데이터셋 후보 제외, `MAPPING_HOLD` 등록 HTTP 201, 수동 재검증 200, 승인 200을 검증했다. 승인 전 재고 0행, 승인 후 2행, LEGACY 0행이었다.
- 실제 Edge가 React에서 파일 세 개를 분류하고, 재고 XLSX 표 범위를 선택한 뒤 `as_of_date`의 신규 후보를 표시했다. 사용자가 선택한 열은 읽기 전용 다시 확인에 반영됐다. 기존 화면의 일반 파일 등록에는 선택 범위가 적용되지 않아, 범위를 해제하고 파일 전체를 등록한 뒤 C열을 재검증했다. 승인 전 0행, 명시 승인 뒤 2행, 새로고침 후 승인 복원까지 확인했다. BOM은 실제 읽기 전용 API에서 검증했으며 브라우저 승인 대상은 재고다.
- SQL과 브라우저에서 각각 승인 제약을 실행하는 요청별 savepoint를 사용했다. 전체 트랜잭션은 검증 종료 시 롤백했다. 이 방식에서 호출된 PostgreSQL 승인 제약과 행은 실제이며 영구 COMMIT 후 재시작 검증은 별도 범위다.
- 모델 누락 복귀, 올바르지 않은 데이터셋·형식·레이아웃 범위, 수동 선택 보존과 Solar 타임아웃·HTTP 장애·응답 오류·예산 거부·승인 없는 전송 차단을 API 회귀 테스트로 확인했다. 공급사 테스트는 HTTP 대역이다. 신규 유료 API 호출과 비용은 0이다.
- 전체 비DB pytest **1,432 통과·0 실패·69 건너뜀**이다. 신규 API 테스트 9개를 포함한다. 건너뛴 항목은 기존 실DB 테스트·전용 승인 테스트다. OpenAPI·Schema 동기화, TypeScript 타입 검사와 Vite 빌드를 통과했다. 생산용 추천 모듈의 import에는 평가 코드가 없다.
- 이번 변경 16개 파일의 보안 검사와 `git diff --check`가 통과했다. 저장소 전체 스캔에서는 기존 분류기 XLSX 산출물 200개와 전화번호 형식 후보 12개를 보고했다. 이번 변경에서는 해당 기존 항목을 수정하지 않았다. Phase 9 봉인 원본 296개, 동결 결합·검색 재생 결과 및 비용 원장의 SHA가 모두 일치했다.
- 중간 실행에서 브라우저 종료 직후 회귀 DB 연결이 정리되는 시점과 지문 검사가 겹쳤다. 읽기 전용 재조회에서는 두 데이터셋의 배치·재고 0행과 세션 0개를 확인했다. 실행기가 시작 시 공유 SQL 엔진을 한 번 구성하고, 종료 시 **해당 프로세스의 유휴 연결만** 닫힐 때까지 최대 1초 확인하도록 수정했다. 최종 재검증에서는 SQL·Edge 통과, 회귀 DB 63개 테이블의 전후 지문 일치, 업무 행 0건을 확인했다. 개발 DB에는 연결하지 않았다.

Windows CPU에서 재고 선택 범위(7열·2행)와 PostgreSQL 승인 마스터를 사용해 측정했다. 첫 `/ingest/classified-mapping` 호출은 모델·선택 의존성 로드와 분류를 포함해 **6.46초**였다. 이어서 `/ingest/mapping-suggestions` 요청 30개를 순차 측정했으며 **P50 42.45ms, P95 49.02ms, 최대 50.90ms**였다. Python 프로세스 최고 작업 집합은 **368.67 MiB**였다. TestClient의 HTTP 경로, XLSX 파싱과 실제 SQL 마스터 읽기를 포함한다. 외부 공급사 지연과 동시 처리 부하의 실측은 포함하지 않는다.

실행기의 시작·종료 안전장치와 검증 데이터는 Git 제외 `.artifacts/mapping-mvp-20261129/`에 둔다. 코드와 보관 가중치를 같은 입력으로 대조한 기록은 `frozen-model-parity.json`이다.

아래 명령은 위 모델과 기존 인계 CPU 의존성이 준비된 작업 사본에서 실행한다. Edge와 frontend의 기존 Vite·Playwright 의존성을 사용한다. SQL 실행기는 지정된 회귀 DB와 현재 상태를 매번 검사하며 개발 DB URL로 대체하지 않는다.

```powershell
$root = (Resolve-Path .).Path
$handoff = (Resolve-Path ../.mapping-handoff-20261127).Path
$env:PYTHONPATH = "$root/scripts;$handoff/replay-torch;$handoff/replay-neural;$root/.artifacts/mapping-research/deps;$root/.artifacts/mapping-research/metrics-deps"
.\.venv\Scripts\python.exe -B -m pytest -q --no-db
.\.venv\Scripts\python.exe -B tests/e2e/verify_mapping_fusion_postgres.py --models .artifacts/mapping-mvp-20261129/models --output .artifacts/mapping-mvp-20261129/verification --browser
```

동결된 연구의 원본 재생은 API 실행과 별개다. 먼저 검증 기준 `e6b540ec2b4c33b9349e9cc3259ccb91d765aa12`의 파일을 별도의 로컬 사본에 준비한다. Git에 반영한 연구 스크립트와 내부에서 확인한 동결 자료·런타임을 경로에 맞춰 복원하고, [이전 재생 절차](MAPPING_RETRIEVAL_AND_LOCAL_MODEL_OPTIMIZATION_20261129.md)를 따른다. 기존 사전 등록 검사에는 당시 `recommendation.py`의 지문이 포함되어 있어 현재 운영 소스를 덮어쓰면 재생이 중단된다. 기본 MVP 검증에는 연구 원본을 복원할 필요가 없다.

## 5. 운영 전 기업 양식 검증

기업 양식 확보 시 승인된 내부 환경에서만 원본과 정답을 보관한다. 조직·양식군 단위로 기존 개발 자료와 분리하고, 최초 비교의 정책과 지표를 고정한다. 기준과 새 경로를 동일한 BOM·재고 XLSX 범위에서 로컬로 비교한다. 정밀도·Recall·과다 HOLD와 정상 HOLD·변환 보호, 최저 양식군의 표본 수와 실패 건수, 변경된 추천의 사용자 수정 이력, 실제 행의 등록 적합성을 기록한다. 권한 있는 검토자가 한 건씩 확인하며 추천과 실제 승인 결과를 각각 기록한다.

`fixture-kit`의 문서 키·품목 역할 충돌과 `catalyst-charge`의 숫자 로케일 판별을 현업 검토 항목으로 유지한다. 표 선택이 들어간 BOM·재고 일반 등록을 연속 과정으로 연결하려면 별도의 등록 범위 계약과 팀원 협의가 필요하다. 조직 권한 검증과 기업 양식의 오프라인 검증이 완료되기 전 기본 운영 경로 전환은 보류한다.
