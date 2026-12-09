# 개발 변경 이력

이 문서는 주요 작업을 시간순으로 누적한다. 최신 상태는 [PROJECT_PROGRESS](PROJECT_PROGRESS.md), 상세 방법·수치는 각 검증 보고서를 따른다. 작성 규칙과 새 항목 양식은 [AGENTS](../AGENTS.md)에 있다. 기존 항목을 삭제하거나 새 검증 결과로 덮어쓰지 않는다.

## 과거 이력 복원 기준

2026-11-17에 `main`의 Git 로그·각 Commit 변경 경로·관련 보고서와 실제 코드를 대조해 아래 주요 이력을 복원했다. 날짜는 이 저장소 Git의 작성일(KST), 시작/완료 Commit은 해당 변경 구간이다. 같은 날짜의 순서는 Git 계보를 따른다. 커밋에 포함된 보고서의 실행 결과는 **당시 기록이며 이번에 재실행한 결과가 아니다**. 확인되지 않은 독립 실행 수치·출처 저장소 개발 날짜는 추정하지 않는다.

브랜치는 현재 `main` 계보를 표시하고, 과거 작업 브랜치는 보고서에서 확인된 경우만 별도로 적는다. 초기 이관 이전 소스의 전체 개발 이력이 이 저장소에 합쳐진 것은 아니다. 아래는 주요 변경 요약이며, 모든 소규모 수정은 Git 로그에서 확인한다.

### 2026-11-14 — 초기 모노레포·데이터 입력·수요예측 API 이관

**Git**
- 시작 Commit: `baf829d` (최초 README).
- 완료 Commit: `e488282`.
- 브랜치: 현재 `main` 계보. 이관 보고서의 당시 작업 브랜치는 `feature/backend-integration`이며 이후 직접 main 절차로 전환했다.

**작업 목적**
- 기존 backend/frontend/예측 구현을 단일 저장소로 이관하고 파일→검증·승인→예측 흐름을 연결한다.

**구현 내용**
- `backend/app/` 입력·배치·승인·SQL·예측 API와 기존 0001~0005, `frontend/` 화면, 공통 계약/실행 경로를 이관했다.
- 예측 코드를 `modules/planning_engine/engine/forecast/` 한 벌로 이동하고 승인 수요/실행 이력·P50/P80/P90 연결을 유지했다. 새로 모든 알고리즘을 작성한 것으로 해석하지 않는다.

**검증 결과**
- 당시 이관 목록·제외 파일·출처 보존과 검증 절차는 이관 보고서에 기록돼 있다. 후속 실제 PostgreSQL/브라우저 실행은 아래 `af5e4fd` 항목과 구분한다. 이 항목에서 별도 테스트 수치를 추정하지 않는다.

**기술적 결정**
- allowlist 이관과 단일 예측 구현으로 중복/비밀 파일 복사를 방지했다. 원본 저장소 Git 이력을 강제로 합치지 않았고 계획 DEMO를 실제 계산으로 취급하지 않았다.

**남은 문제**
- 전용 PostgreSQL 실제 검증, 분류·계획 모듈의 계약/담당 확정이 필요했다.

**관련 자료**
- [Commit e488282](https://github.com/ChungPaMo/decision-supporter-mvp/commit/e488282), [이관 보고서](MIGRATION_REPORT.md), [예측 실행 API](api_contract_forecast_runs.md).

### 2026-11-14 — PostgreSQL 승인·예측 E2E 및 협업 경계 정립

**Git**
- 시작 Commit: `e488282`.
- 완료 Commit: DB 검증 `af5e4fd`, 계약/화면/인계·직접 main 절차를 거쳐 `2b09648`.
- 브랜치: `main` 계보; `2071ce4`부터 직접 main 개발 절차 명문화.

**작업 목적**
- 이관된 등록·검증·승인·예측이 독립 PostgreSQL 환경에서 동작하는지 확인하고 팀원별 확장 지점을 정한다.

**구현 내용**
- `af5e4fd`: 전용 DB·승인 guard·단일 제품 예측 API/브라우저 검증을 보강했다.
- `08f0592`, `7014c3e`, `4bf4ed3`: typed 모듈 어댑터, CAPA 초안, 검토 화면·DEMO 경계, 팀원 인계/독립 시험을 추가했다. `docs/OWNERSHIP.md`, `DEVELOPMENT_WORKFLOW.md`, `TEAM_WORK_ASSIGNMENTS.md`에 경로·Git 규칙을 명시했다.

**검증 결과**
- 당시 `af5e4fd` 보고: 실제 PostgreSQL 포함 pytest **490 passed / 0 failed / 0 skipped**, DB 브라우저 9 passed, 비DB UI 브라우저 3 passed.
- 후속 뼈대 보고의 **464 passed / 55 skipped**, 비DB 브라우저 8 passed는 별도 실행이다. 현재 신규 입력 API/전체 제조 E2E 검증으로 승격하지 않는다.

**기술적 결정**
- 새 전용 자원과 명시적 파괴적 테스트 승인 guard를 사용했다. 미구현 모듈은 501, DEMO는 별도 표시하며 실제 성공으로 대체하지 않았다.

**남은 문제**
- 분류·계획 계산 담당 구현, CAPA/Routing 영구 입력, 계획 정식 승인 정책이 남았다.

**관련 자료**
- [DB Commit af5e4fd](https://github.com/ChungPaMo/decision-supporter-mvp/commit/af5e4fd), [협업 Commit 2b09648](https://github.com/ChungPaMo/decision-supporter-mvp/commit/2b09648), [DB 검증](monorepo_postgresql_verification_20261114.md), [뼈대 검증](E2E_SCAFFOLD_VERIFICATION_20261114.md), [팀 인계](TEAM_HANDOFF.md).

### 2026-11-15 — CAPA·동시 자원 Routing 등록·승인

**Git**
- 시작 Commit: `2b09648`.
- 완료 Commit: `ef52bcc` (구현), `91bdaea` (합성 양식 추적 보정).
- 브랜치: `main` 계보.

**작업 목적**
- 수량 한도·설비시간·인시·동시 자원 Routing을 기존 배치 검증/승인과 계획 입력에 연결한다.

**구현 내용**
- `backend/app/batches/capacity.py`, 배치 등록/SQL 저장, `contracts/interfaces/`, Alembic 0006과 합성 업로드 양식을 추가했다. 승인 자료를 PlanningInput 스냅샷으로 연결했다.

**검증 결과**
- 당시 기존 개발 PC에서 0006 적용, 합성 7배치 명시적 승인·실제 행 조회·동일 파일 재사용을 확인했다. 별도 비DB pytest **479 passed / 55 skipped**; 이는 DB 테스트 전체 통과 수치가 아니다.

**기술적 결정**
- 수량/설비시간/총인시를 구분하고 API 승인 경로를 재사용했다. 기존 0001~0005와 다른 담당 폴더는 보존했다.

**남은 문제**
- CAPA/Routing 화면 확장과 실제 계획 알고리즘이 남았다.

**관련 자료**
- [Commit ef52bcc](https://github.com/ChungPaMo/decision-supporter-mvp/commit/ef52bcc), [Commit 91bdaea](https://github.com/ChungPaMo/decision-supporter-mvp/commit/91bdaea), [검증](CAPACITY_ROUTING_VERIFICATION.md), [데이터 사전](CAPACITY_ROUTING_DATA_DICTIONARY.md).

### 2026-11-15 — 불변 계획 이력·What-if 계보·검토/출력 게이트

**Git**
- 시작 Commit: `91bdaea`.
- 완료 Commit: `043b341`.
- 브랜치: `main` 계보.

**작업 목적**
- 실제 엔진 연결에 앞서 입력·결과·출처·검토 결정을 불변 이력으로 보존하는 기반을 만든다.

**구현 내용**
- `backend/app/plans/`, `/plan-executions`, 계약/예시, Alembic 0007에 스냅샷·후보·제약·자재·계보·검토·출력 게이트를 추가했다.

**검증 결과**
- 당시 비DB 서비스/계약 시험과 개발 DB의 0007 적용·롤백 전용 probe가 보고돼 있다. 실제 계획 계산 성공 검증은 아니다. 테스트 대역의 저장 성공과 REAL_ENGINE 결과를 구분한다.

**기술적 결정**
- 기존 무저장 Preview를 유지하고 정식 출력은 신뢰할 수 있는 승인 저장본으로 제한했다. 공개 APPROVE는 인증/정책 미연결로 차단했다.

**남은 문제**
- `engine.planning.AVAILABLE=False`/501 상태와 실제 엔진·인증·정식 승인 연결이 남았다.

**관련 자료**
- [Commit 043b341](https://github.com/ChungPaMo/decision-supporter-mvp/commit/043b341), [계획 저장 계약·검증](PLAN_EXECUTION_PERSISTENCE.md).

### 2026-11-15 — 이희원 공식 합성 자료와 입력 계약 확인

**Git**
- 시작 Commit: `043b341`.
- 완료 Commit: 생성기 `16c2aa1`·원장 확장 `e87b75d`, 1차 계약 검증 `fd0bc7f`.
- 브랜치: `main` 계보.

**작업 목적**
- 연결된 제품·자재·BOM·재고·CAPA·Routing·판매 기준을 갖춘 재현 가능한 합성 데이터로 입력 계약을 검증한다.

**구현 내용**
- 이희원 담당 `modules/planning_engine/synthetic/generate.py`와 원장/업로드/정답 생성 흐름을 추가했다. 통합 담당은 `scripts/verify_synthetic_contracts.py`, `backend/tests/test_synthetic_contracts.py`로 기존 생성기를 재사용했다.

**검증 결과**
- 당시 표준 9파일의 계약·오류 자료·참조/공유 자원 구조를 비DB로 검증했다. `fd0bc7f` 시점은 **실제 DB 등록/승인 0건**이며 메모리 저장소 시험이었다. 이후 실제 DB 등록은 다음 항목이다.

**기술적 결정**
- 담당자 생성기/독립 정답을 기준으로 삼고 임의 성공 시드로 대체하지 않았다. 비용·원시 거래 등 지원 외 데이터를 새 승인 entity에 섞지 않았다.

**남은 문제**
- 기존 개발 자료와 새 9제품 자료의 DB 격리, 실제 등록/예측 연결이 필요했다.

**관련 자료**
- [생성기 Commit 16c2aa1](https://github.com/ChungPaMo/decision-supporter-mvp/commit/16c2aa1), [검증 Commit fd0bc7f](https://github.com/ChungPaMo/decision-supporter-mvp/commit/fd0bc7f), [1차 합성 계약 검증](SYNTHETIC_DATA_INTEGRATION_VERIFICATION.md).

### 2026-11-15 — 데이터셋 격리 및 독립 PostgreSQL 회귀

**Git**
- 시작 Commit: `fd0bc7f`.
- 완료 Commit: 격리 `bbf70b5`, 회귀 `ff448ac`.
- 브랜치: `main` 계보.

**작업 목적**
- TISSUE-LEGACY와 CHUNGPAMO-2027의 승인 자료·예측·UUID가 섞이지 않게 하고 개발 데이터를 보존하는 회귀 경계를 만든다.

**구현 내용**
- `backend/app/datasets.py`, `dataset_schema_v1.py`, 저장소·API scope, Alembic 0008로 같은 DB의 스키마별 격리를 구현했다.
- 별도 회귀 DB/역할·대상/sentinel guard와 데이터셋 API E2E·개발 DB 읽기 전용 fingerprint 검사를 보강했다.

**검증 결과**
- 당시 `bbf70b5`에서 격리 적용·공식 자료 승인/예측 및 기존 자료 보존을 확인했다. `ff448ac`의 실제 PostgreSQL 전체 pytest는 **608 passed / 0 failed / 0 skipped**; 별도 비DB 실행은 **549 passed / 59 skipped**였다.
- 56개 개발 DB 테이블의 전후 행 수/SHA 보존을 보고했다. 데이터셋 선택 브라우저는 당시 미구현으로 미실행이었다. 현재 DB 상태는 이번에 재조회하지 않았다.

**기술적 결정**
- 단순 WHERE 필터/전 테이블 복합키 개편 대신 스키마와 root 소유권으로 격리했다. dataset_id를 인증 권한으로 취급하지 않고 파괴적 회귀를 개발 DB에서 분리했다.

**남은 문제**
- 당시 데이터셋 UI 연결이 필요했다. 이후 신규 0009 SQL 경로는 이 검증에 포함되지 않는다.

**관련 자료**
- [Commit bbf70b5](https://github.com/ChungPaMo/decision-supporter-mvp/commit/bbf70b5), [Commit ff448ac](https://github.com/ChungPaMo/decision-supporter-mvp/commit/ff448ac), [격리 보고서](DATASET_ISOLATION.md), [DB 회귀](DB_REGRESSION_E2E_VERIFICATION.md), [개별 감사](DB_REGRESSION_TEST_AUDIT.md).

### 2026-11-15 — 결정적 컬럼 분석·후보·판매 변환 Preview

**Git**
- 시작 Commit: `ff448ac`.
- 완료 Commit: `d21423e`.
- 브랜치: `main` 계보.

**작업 목적**
- 기존 정확 매핑/승인 경로를 보호하면서 파일 구조 분석·검토 후보·대량 원장 변환을 보조한다.

**구현 내용**
- `backend/app/ingest/profiling.py`, `recommendation.py`, `transformation.py`, `api/ingest_assistance.py`, 입력 DTO/Schema와 소규모 벤치마크를 추가했다.

**검증 결과**
- 당시 벤치마크·API·대량 합성 자료에서 **86,214→498 정답 일치**를 확인했다. 당시 전체 PostgreSQL 포함 638 passed/0 skipped, 별도 비DB 577 passed/61 skipped 기록은 보고서에 있다. 신규 변환 이력 저장(후속 0009)의 검증은 아니다.

**기술적 결정**
- 결정적 후보/형식 반증/사용자 확인, SYNTHETIC_ONLY 정책의 정상/취소/반품 분리를 선택했다. 외부 AI 호출·자동 승인·임의 정책 확장은 적용하지 않았다.

**남은 문제**
- 분류 entity 연계, 변환 결과와 배치/영구 이력 연결, 후보 속도/모호성 개선이 필요했다.

**관련 자료**
- [Commit d21423e](https://github.com/ChungPaMo/decision-supporter-mvp/commit/d21423e), [설계](AI_MAPPING_INTEGRATION_DESIGN.md), [벤치마크](DATA_INGESTION_BENCHMARK.md).

### 2026-11-16 — 이훤 규칙 분류기와 별도 문서 분류 연구

**Git**
- 시작 Commit: `03a9470`.
- 완료 Commit: 업로드 규칙 `ebf5f47`, 별도 문서 분류/의미어 연구·문서 `115ed4d`→`d8954c7`→`fefe103`.
- 브랜치: `main` 계보.

**작업 목적**
- 파일 유형 추천/HOLD를 구현하고, 다른 양식의 문서 분류 가능성을 별도 조사한다.

**구현 내용**
- 이훤 담당 `modules/file_classifier/src/file_classifier/` 규칙·경계·합성 시험과 폴더 분류 도구/연구를 추가했다. API용 `AVAILABLE=True`/규칙 분류와 별도 문서·임베딩 실험은 다른 경로다.

**검증 결과**
- 규칙·경계·fixture 시험 및 합성 문서 평가 결과가 모듈에 있다. 독립 당일 pytest 합계는 여기서 추정하지 않는다. 실제 API 연계의 초기 실패/최종 회귀는 아래 `0a60e92` 보고서를 따른다. 연구 결과는 실제 기업 데이터 성능 증거가 아니다.

**기술적 결정**
- CAPA/Routing/판매 원장 등 모호한 파일은 HOLD로 두고 별도 도구의 embedding을 업로드 API에 연결하지 않았다.

**남은 문제**
- 기존 API 테스트의 미구현(501) 가정 수정과 분류→매핑 연결이 필요했다.

**관련 자료**
- [Commit ebf5f47](https://github.com/ChungPaMo/decision-supporter-mvp/commit/ebf5f47), [연구 Commit d8954c7](https://github.com/ChungPaMo/decision-supporter-mvp/commit/d8954c7), [분류기 설명·연구 구분](../modules/file_classifier/README.md), [후속 API 검증](INGESTION_INTEGRATION_VERIFICATION_20261116.md).

### 2026-11-16 — 프론트엔드 데이터셋·업무 화면 보강

**Git**
- 시작 Commit: `fefe103`.
- 완료 Commit: `f6818fc`→`d6bf46c`→`0762ebf`.
- 브랜치: `main` 계보.

**작업 목적**
- 공통 셸·예시 시나리오·데이터셋 연계와 실제 업무 화면의 상호작용을 정리한다.

**구현 내용**
- `frontend/`의 데이터셋 선택/상태 초기화, 화면·공통 셸·업무 UX를 보강했다. 현재 배치 등록·재검증·승인, 분류 패널과 예측 조회가 있으며 DEMO와 실제 API 흐름을 구분한다.

**검증 결과**
- Commit 변경 파일과 현재 소스, 후속 `0a60e92`의 비DB 브라우저 8 passed 및 `86a1fdb`의 type-check/build 보고가 근거다. 이 프론트 변경 당시의 별도 테스트 합계와 신규 입력 UI E2E 완료는 추정하지 않는다.

**기술적 결정**
- 기존 화면·배치/승인 흐름을 유지하며 DEMO 성공을 실서비스 성공으로 대체하지 않는다.

**남은 문제**
- 이후 추가된 profile/Top-3/판매 정책·변환 이력 UI는 아직 연결되지 않았다. 담당자에게 API 인계/화면 변경 요청을 전달한다.

**관련 자료**
- [Commit f6818fc](https://github.com/ChungPaMo/decision-supporter-mvp/commit/f6818fc), [Commit 0762ebf](https://github.com/ChungPaMo/decision-supporter-mvp/commit/0762ebf), [확인된 기존 화면·변경 요청](INGESTION_UI_CHANGE_REQUEST.md).

### 2026-11-16 — 분류·매핑·변환 이력 연결

**Git**
- 시작 Commit: 최신 통합 기준 `0762ebf` (작업 시작 시 로컬 `115ed4d`에서 갱신).
- 완료 Commit: `0a60e92`.
- 브랜치: `main`.

**작업 목적**
- 기존 분류·매핑·판매 변환을 연결하고 원본/정책/결과를 승인 전 배치와 함께 보존한다.

**구현 내용**
- 분류 API 경계와 classified-mapping을 통합하고 `backend/app/ingest/history.py`, `history_repository.py`, `api/ingest_assistance.py`에 명시적 이력 생성·조회/재사용·배치 연결을 추가했다.
- Alembic 0009와 `dataset_schema_v2.py`에 불변 근거/원자 저장/스키마 갱신 코드를 작성했다. 기존 정확 매핑·수동 override·승인 digest/버전 게이트를 보존했다.

**검증 결과**
- 초기 비DB 회귀 **874 passed / 1 failed / 61 skipped**: 실제 분류기를 501로 가정한 실패를 현재 계약에 맞게 수정했다.
- 최종 **906 passed / 0 failed / 63 skipped**, 비DB Playwright 8 passed, type-check/build·계약·오프라인 migration 검사 통과. 이력/롤백/재사용은 **메모리 저장소 시험**이다. **0009 온라인 적용·실DB 잠금/트리거/원자성은 미실행**.

**기술적 결정**
- 기존 서비스/승인 전 배치를 재사용하고 전체 결과·원본 SHA·확인 정책을 불변 근거로 연결했다. 현재 PC에서는 DB 작업을 하지 않았다. 실패를 skip/가짜 성공으로 바꾸지 않았다.

**남은 문제**
- 기존 개발 PC에서 0009 적용·독립 DB 시험·이력의 실제 영구 보존을 확인해야 한다.

**관련 자료**
- [Commit 0a60e92](https://github.com/ChungPaMo/decision-supporter-mvp/commit/0a60e92), [연계/이력 계약](INGESTION_INTEGRATION_HISTORY.md), [검증 보고서](INGESTION_INTEGRATION_VERIFICATION_20261116.md).

### 2026-11-16 — RapidFuzz Top-3 컬럼 후보 개선

**Git**
- 시작 Commit: `0a60e92`.
- 완료 Commit: `25d94ae`.
- 브랜치: `main`.

**작업 목적**
- 기존 규칙을 유지하면서 기업 파일 매핑 검토에 사용할 후보의 속도·오류·HOLD를 소규모로 비교한다.

**구현 내용**
- `backend/app/ingest/recommendation.py`에서 RapidFuzz Top-3·형식/의미 반증을 재사용 가능한 추천 경로로 적용했다. 별칭을 정답으로 복사하지 않은 48건 평가 자료·저장 결과와 회귀 시험을 추가했다.

**검증 결과**
- 당시 비교에서 RapidFuzz와 기존 SequenceMatcher 후보 Top-3는 26/32(81.25%)로 같고, 오답 1순위 6/48·무후보 17/48이 남았다. RapidFuzz는 측정 환경에서 약 5.9배 빨랐다. 정확 규칙 자동 매핑의 성능 개선으로 해석하지 않는다.
- 당시 전체 비DB pytest **914 passed / 0 failed / 63 skipped**. BGE-M3는 기존 연구 결과만 검토했으며 새 48건 평가의 동등 실측 결과가 아니다. 모델/LLM/Upstage 호출 없음.

**기술적 결정**
- 정확 매핑·사용자 확인·승인을 유지하는 검토 전용 추천을 선택했다. 복잡한 모델 조합/대규모 탐색 대신 오류·문맥 한계를 기록하고 Upstage는 후속 계약 대안만 정리했다.

**남은 문제**
- 새 표현/유사 후보의 잘못된 추천과 의미 구별이 남는다. 점수만으로 자동 등록/승인하지 않고 UI 연결·실제 기업 적용 검토가 필요하다.

**관련 자료**
- [Commit 25d94ae](https://github.com/ChungPaMo/decision-supporter-mvp/commit/25d94ae), [방법·오류·MVP/후속 LLM 계약](MAPPING_RECOMMENDATION_MVP_20261116.md), [기존 벤치마크](DATA_INGESTION_BENCHMARK.md).

### 2026-11-16 — 공식 데이터 API E2E 및 프론트엔드 인계

**Git**
- 시작 Commit: `25d94ae`.
- 완료 Commit: `86a1fdb`.
- 브랜치: `main`.

**작업 목적**
- 공식 자료의 실제 데이터 계약과 입력 API 사용자 흐름을 확인하고 화면 담당자가 기존 기능을 재사용하도록 인계한다.

**구현 내용**
- `backend/tests/ingestion_e2e_support.py`, `test_ingestion_api_e2e.py`, `test_ingestion_sales_generated.py`, 인계 계약 검사와 `contracts/examples/ingestion_e2e_source_manifest.json`을 추가/보강했다.
- `docs/INGESTION_UI_API_HANDOFF.md`, `INGESTION_UI_CHANGE_REQUEST.md`에 실제 DTO·상태·버튼/정책·dataset 범위와 기존 UI 재사용 요청을 작성했다. 운영 코드/담당 모듈·frontend는 변경하지 않았다.

**검증 결과**
- 원본/정답 **14파일 SHA 보존**, 공식 8마스터 배치와 판매 변환 9번째 수요 배치, **86,214→498 독립 정답 일치**를 TestClient로 검증했다. 저장소와 CAPA SQL만 메모리 대역이며 PostgreSQL 검증이 아니다.
- 대표 흐름 1 passed, 오류/확인+기존 추천 집중 33 passed, 인계 계약 4 passed; 최종 비DB **943 passed / 0 failed / 63 skipped**, type-check/build·계약 동기화·보안 검사 통과. 신규 입력 브라우저·실DB E2E는 미실행이다.

**기술적 결정**
- 표준 05 월수요 파일은 독립 정답으로만 읽고 원장 변환과 이중 등록하지 않았다. 오류 fixture만 별도로 파생했다. 기존 추천 평가/모델을 불필요하게 다시 측정하지 않았다.

**남은 문제**
- 0009 실DB 적용/검증, 나미 담당 새 입력 UI 연결, 실제 계획 엔진 확인과 전체 브라우저 E2E가 남았다. 기존 npm 취약점 2건과 Starlette/httpx 경고는 보고서의 인계 상태를 유지한다.

**관련 자료**
- [Commit 86a1fdb](https://github.com/ChungPaMo/decision-supporter-mvp/commit/86a1fdb), [E2E 상세](INGESTION_API_E2E_VERIFICATION_20261116.md), [API 인계](INGESTION_UI_API_HANDOFF.md), [화면 요청](INGESTION_UI_CHANGE_REQUEST.md).

### 2026-11-17 — 영구 진행상황 기록 체계 구축

**Git**
- 시작 Commit: `86a1fdb7399741c80bc376dfa794d518bf327cac` (로컬/원격 main 일치, 작업 트리 clean).
- 완료 Commit: 이 항목을 포함하는 고유 제목 **`docs: establish project progress records and agent rules`**의 Commit. 자기 SHA를 사전에 적는 대신 `git log main -1 --format=%H --fixed-strings --grep='docs: establish project progress records and agent rules'`로 조회한다. 실제 SHA와 Push 결과는 완료 후 최종 응답에 보고한다.
- 브랜치: `main`. 새 브랜치/PR 없음.

**작업 목적**
- PC·세션·대화가 바뀌어도 실제 구현/검증/후속 작업을 이어갈 수 있는 저장소 기준 기록과 Codex 상시 절차를 만든다.

**구현 내용**
- 기존 루트 AGENTS가 없음을 확인하고 `AGENTS.md`에 시작/완료 기록 의무·검증 정직성·Git/소유권/데이터 보호·현재 PC DB 금지를 통합했다.
- `docs/PROJECT_PROGRESS.md`에 최신 상태/담당/검증 경계/남은 작업을, 이 파일에 Git/보고서 기반 누적 이력을 작성했다. `README.md`, `docs/DEVELOPMENT_WORKFLOW.md`에 진입 링크와 현재 환경 제한을 추가했다.
- 기능 코드·원본/정답·migration·담당 폴더를 변경하지 않았다. Notion은 조회/수정/동기화하지 않았다.

**검증 결과**
- `git fetch origin`, `git pull --ff-only origin main`: 시작 시 최신 `86a1fdb`, 로컬/원격 일치 확인.
- 문서 정적 검사 통과: 변경 Markdown 5개, 로컬 링크 70개, main 계보의 Git 참조 19개, 변경 이력 13항목/항목별 7개 필수 구획, 변경 범위·공백·문자 인코딩 확인. 실제 구현 상태는 분류/계획 capability·매핑/예측 소스와 기존 보고서를 대조했다.
- 기능 테스트/모델/브라우저/DB/API는 미실행. 문서 작업에 불필요한 재실행을 피했으며 **943 passed / 63 skipped는 11/16 과거 결과**다.

**기술적 결정**
- Git Markdown 두 문서를 기준으로 최신 현황/누적 이력을 구분하고 상세 시험은 기존 보고서로 연결한다. 계획 이력 저장 기반과 미구현 계산 엔진, 메모리 E2E와 실제 PostgreSQL 검증을 분리했다.
- Commit 자체의 SHA를 미리 만들 수 없으므로 이번 항목은 고유 제목으로 완료 Commit을 식별한다. 반복 amend/빈 Commit을 만들지 않고 최종 응답에서 확인된 SHA를 보고한다.

**남은 문제**
- 기존 개발 PC의 0009/독립 DB 검증, 나미의 신규 입력 API 화면 연결, 희원의 계획 엔진 통합 확인, 전체 브라우저 E2E·기업 데이터 검토는 [현재 현황](PROJECT_PROGRESS.md)의 담당/범위를 따른다.
- 향후 매 작업에서 이 규칙을 적용한다. Notion 팀 공유 페이지로의 동기화는 이번 범위에 포함하지 않았다.

**관련 자료**
- [AGENTS](../AGENTS.md), [현재 현황](PROJECT_PROGRESS.md), [개발 절차](DEVELOPMENT_WORKFLOW.md), [기준 코드 Commit 86a1fdb](https://github.com/ChungPaMo/decision-supporter-mvp/commit/86a1fdb), [공식 E2E 근거](INGESTION_API_E2E_VERIFICATION_20261116.md).

### 2026-11-17 — 기존 개발 PC PostgreSQL 입력 이력·공식 E2E 검증

**Git**
- 시작 Commit: `acd40a511a57b9c0d92d2391a2d028ed09914af7`, main clean, fetch/switch/pull --ff-only 후 원격 일치.
- 완료 Commit: 고유 제목 `test: verify PostgreSQL ingestion history and preserve development data`로 이 항목을 포함하는 Commit. `git log main -1 --format=%H --fixed-strings --grep='test: verify PostgreSQL ingestion history and preserve development data'`로 조회하며 실제 SHA/Push는 완료 응답에서 확인한다.
- 브랜치: `main`, 새 브랜치/PR/강제 Push 없음.

**작업 목적**
- 기존 승인 자료를 보존하면서 다른 PC에서 준비한 0009·SQL 변환 이력·공식 자료 입력→명시적 승인→예측을 실제 PostgreSQL로 검증한다.

**구현 내용**
- `backend/tests/test_db_ingestion_history.py`: IMMEDIATE로 staging을 확인한 뒤 DEFERRED 기본값을 복원하고 승인 후에도 제약을 검증했다. 운영 승인/트리거·migration은 변경하지 않았다.
- `backend/tests/test_db_ingestion_official.py`: 공식 14파일 SQL E2E, 201/200 동시 재전송, 실제 unique 위반에 의한 원자 rollback, commit 후 불변성/추가원본 거부, 승인된498행→예측OK27행을 추가했다.
- `scripts/verify_ingestion_migration_postgres.py`: 승인된 회귀 DB에서 새0008→실제0009 upgrade 본문을 실행해 보관dataset 포함81테이블 보존을 확인하고 probe를 rollback했다. downgrade는 없다.
- `scripts/postgresql_preservation.py`, `scripts/apply_ingestion_0009.py`, 안전성 테스트: 개발 DB 강제 읽기 전용 지문/백업 및 별도 승인 적용 guard를 마련했다. 상세 보고서와 PROJECT_PROGRESS를 갱신했다.

**검증 결과**
- Docker Desktop4.70.0/Engine29.4.0, 기존 chungpamo-monorepo-db·전용 볼륨/네트워크·55433을 확인했다. 개발 chungpamo/chungpamo_app은0008, 승인7+9배치·예측각1이었다. 다른 DB에는 접속하지 않았다.
- 초기 환경의 RapidFuzz 누락을 고정3.14.6 설치로 보완했다. 초기 실DB1003 passed/1 failed/2 deselected는 위 fixture 타이밍 문제였고 수정 후 집중5개가 통과했다.
- 최종 전체 **1015 passed / 0 failed / 0 skipped / 2 deselected**. 기존 DB63개 중61개+신규SQL3개가 통과했다. 사용자 지시에 따라 과거 downgrade2개는 미실행이다. 별도 보존/승인 가드8개도 통과했으며 최종 전체에 포함된다.
- 공식원장86,214→498/원본14SHA/정답/저장 bytea/승인 지문/미승인 제외/예측이력은 **실제 PostgreSQL** 증거다. 타입/빌드·OpenAPI/Schema·pip check·컴파일·보안도 통과했다. 기존 Starlette/httpx warning1건은 남는다. 전체 브라우저는 미실행이다.
- 개발56테이블/기존 DB객체/승인배치·예측·Docker identity는 회귀 전후 동일. 비공개 pg_dump custom 백업292,343 bytes와 전체SHA/pg_restore목차를 검증했으며 실제복구리허설은 하지 않았다.
- 이후 별도 사용자 승인으로 개발DB의 현재0008·동일사전지문·백업을 재검사하고 **0008→0009만 적용**했다. 기존55개 데이터 테이블과 승인7+9배치·예측2건·기존객체가 동일했고 버전만 변경됐다. 새이력4테이블은0행/총60테이블이며, 적용후 GET24건을 PostgreSQL 강제 READ ONLY로 확인했다.
- 최종 별도 비DB는 **951 passed / 0 failed / 66 skipped**. 새보존가드8개는 최종전체/비DB 모두 포함한다. 실제저장 E2E는 회귀DB에만 한정하고 개발DB에 공식자료를 중복등록하지 않았다.

**기술적 결정**
- 사용자가 기존 개발 PC의 Docker/DB 사용·회귀초기화와 개발0009를 각각 새로 승인했다. 개발DB에는 additive upgrade만 적용하고 초기화·downgrade·자동복구를 하지 않았다. 과거 보조 PC 금지·DB 초기화 승인을 포괄 재사용하지 않는다.
- 현재0009와 v2의 실제 SQL 동작을 검증했으며 새 migration을 만들거나 기존0001~0008/담당폴더/원본/정답을 수정하지 않았다. 파괴적 fixture는 회귀 DB에만 한정하고 회귀 DB 자체는 보존한다.

**남은 문제**
- 김대영: 적용된 개발/회귀0009의 환경 정합성을 유지하고 백업 실제복구리허설/보존기간 정책을 후속 검토한다. 이번에 복구는 필요하지 않았고 미승인 변경·자동복구·downgrade는 하지 않았다.
- 정마나미: 신규 입력 UI/클라이언트 dataset scope와 전체 브라우저 E2E. 이희원: 실제 계획 계산/정식승인 정책은 별도. 이훤: 분류기는 기존 구현을 호출했으며 별도 알고리즘 변경은 없다.
- Notion 동기화·기업 데이터 적합성·기존 npm 취약점 인계는 이번에 완료/해결했다고 주장하지 않는다.

**관련 자료**
- [기준 Commit acd40a5](https://github.com/ChungPaMo/decision-supporter-mvp/commit/acd40a511a57b9c0d92d2391a2d028ed09914af7), [이번 상세 검증](POSTGRESQL_INGESTION_E2E_VERIFICATION_20261117.md), [현재 현황](PROJECT_PROGRESS.md), [기존 이력 계약](INGESTION_INTEGRATION_HISTORY.md), [공식14파일 manifest](../contracts/examples/ingestion_e2e_source_manifest.json).

### 2026-11-17 — 생산계획 엔진 현황 및 백엔드 통합 준비 분석

**Git**
- 시작 Commit: `77067f128ea0531f24855584f9ccfa41f2b84d3b`. 작업 트리 clean, fetch→main switch→pull --ff-only 후 로컬/원격 일치.
- 완료 Commit: 이 항목을 포함하는 고유 제목 **`docs: assess planning engine integration readiness`**. `git log main -1 --format=%H --fixed-strings --grep='docs: assess planning engine integration readiness'`로 실제 SHA 조회, Push/원격 일치는 완료 후 최종 응답에 보고한다.
- 브랜치: `main`. 새 브랜치/PR/강제 Push 없음.

**작업 목적**
- 희원 담당 실제 계산 구현과 김대영의 기존 API/SQL 기반을 구분하고, 엔진 완성을 기다리지 않고 수행할 독립 통합 작업과 계약 의존 작업을 특정한다.

**구현 내용**
- [PLANNING_ENGINE_INTEGRATION_READINESS](PLANNING_ENGINE_INTEGRATION_READINESS.md) 추가: 구성요소별5단계 상태, 실제 코드/테스트 근거, 공식 자료 대조, 기존 API/저장7테이블/What-if·승인 gate, 계약 차이 C01~C11, 담당·파일·선행 조건·완료 기준 B01~B09, 희원/나미 인계와 단계별 순서 정리.
- [PROJECT_PROGRESS](PROJECT_PROGRESS.md)를 최신 분석 범위로 갱신했다. 기존 완료 기능·직전 전체1015/2제외 기록은 보존하고 이번 집중71개와 분리했다.
- 서비스/계획·분류 엔진/frontend/공식 생성기·정답/migration/테스트 코드는 수정하지 않았다. 기존 INTEGRATION_CONTRACT 등의 과거 설명과 현재 코드 차이는 새 보고서에 정정 관계로 기록했다.

**검증 결과**
- 2026-11-17 집중 비DB pytest **71 passed / 0 failed / 0 skipped**: 모듈 경계10개와 계획 어댑터/source/저장·capability/Schema 검사. Starlette/httpx deprecation warning1건. 기존 테스트 대역은 계산 완료 근거가 아니다.
- 실제 개발 DB `127.0.0.1:55433/chungpamo`, 역할 `chungpamo_app`, 전용 Docker identity와 revision0009/강제 READ ONLY 확인. 공식3개 월의 단일 월 PlanningInput을 기존 SQL provider로 조립했다. 월마다9제품·9자재·BOM27줄·재고18·자원6·시간6·수량한도1·라우팅27/추가인력9·승인출처9 확인. 정책 미확인 상태는 유지했다.
- 공식 수요498행의 제품/기간/Decimal 수량/단위 정답 일치, 원본manifest14파일 SHA 전후 일치. 타dataset forecast404·provider 소속409·모르는 제품409 확인. 실제 planning.run은 NotImplementedError, 계획3API501·GET목록200/0건·APPROVE501 확인.
- DB60테이블 전체 행 지문·스키마객체735개 정의·registry·승인7+9배치·예측각1건·revision·Docker identity 전후 불변. 테스트/회귀DB에 접속하거나 개발DB를 변경/초기화하지 않았고 migration도 실행하지 않았다. 접속 설정 외에 실제 SQL provider/엔진을 성공 대역으로 바꾸지 않았다.
- 일회성 검증 스크립트의 datetime/JSON 비교와 잘못된 조회 컬럼명 오류를 바로잡아 최종 조회/보존 대조를 통과했다. 서비스 결함으로 오인하거나 최초 검사 실패를 통과로 기록하지 않는다. 상세 증거는 ignored `.artifacts/planning-readiness-20261117/`에만 둔다.
- 전체 pytest·파괴적 PostgreSQL 회귀·migration 왕복·브라우저·TypeScript/build는 분석 범위에 필요하지 않아 미실행. 변경 문서 로컬 Markdown 링크107개·diff --check·보안 검사(텍스트435파일/findings0)를 통과했다. 휴리스틱 보안 검사이며 백업·비밀값·공식 원본은 Git에 포함하지 않는다.

**기술적 결정**
- MPS/RCCP/MRP/What-if는 여전히 미구현이다. v0.3·12개 HC 손계산을 구현 완료로 바꾸지 않는다. 실제 SQL로 검증한 것은 승인 입력 조립이며 계산/REAL_ENGINE 저장 성공이 아니다.
- 새 provider/계획 저장 테이블을 중복 생성하지 않는다. 기존 연결점을 재사용하는 입력 진단·참조 검증·계약/fixture 인계는 독립 작업으로 분리했다.
- 단일 월↔3개월, 예정 입고/What-if 범위, 음수 부족량 증감, 정책 판정/승인 차이는 변경 요청으로 유지한다. PlanningOutput의 HARD VIOLATED+FEASIBLE 검증 공백도 기록했으며 이번에 코드나 업무 규칙을 임의 수정하지 않았다. APPROVE501 유지.

**남은 문제**
- 김대영: B01/B02/B03/B09부터 독립 진행 가능. 입력 진단 API 경로는 제안이며 아직 구현하지 않았다. C01~C06 합의 후 기간/입고/정책/What-if 확장·실엔진 SQL 검증 준비.
- 이희원: v0.3 변경 확인, 자재 수량 의미·부족 입력/공유 자원 정책·What-if 범위 확정 요청에 답하고 owner 폴더에서 실제 run 및 HC 정답 자동 비교 구현.
- 정마나미: 기존 API client의 영구 계획 메서드 재사용, Preview/저장/승인·DEMO 분리, 기간/기준일/계보·오류·복원 화면 연계. 이번에 frontend는 변경하지 않았다.
- 정식 승인·비용/KPI·서버 인증·최종 브라우저 제조E2E는 의존 작업이다. 미구현501을 임의로 해제하지 않는다.

**관련 자료**
- [기준 Commit 77067f1](https://github.com/ChungPaMo/decision-supporter-mvp/commit/77067f128ea0531f24855584f9ccfa41f2b84d3b), [이번 통합 준비 보고서](PLANNING_ENGINE_INTEGRATION_READINESS.md), [최신 상태](PROJECT_PROGRESS.md), [희원 규칙 초안](../modules/planning_engine/PLANNING_RULES.md), [기존 계획 저장 계약](PLAN_EXECUTION_PERSISTENCE.md), [직전 실제 SQL 검증](POSTGRESQL_INGESTION_E2E_VERIFICATION_20261117.md).

### 2026-11-18 — 계획 입력 진단 API·공통 검증·계약 협의 명세

**Git**
- 시작 Commit `231bcb262c98e764349fc54e5c3c6706e083f46f`, fetch 및 fast-forward 후 확인.
- 완료 Commit은 고유 제목 `feat: diagnose approved planning inputs without running the engine`으로 조회한다. `git log main -1 --format=%H --fixed-strings --grep='feat: diagnose approved planning inputs without running the engine'`
- 브랜치 `main`.

**작업 목적**
- 계획 계산 구현 전에도 저장 예측과 승인 자료의 단일 월 입력을 확인하고 B01~B03을 보조 PC에서 검증한다.

**구현 내용**
- `backend/app/api/integrations.py`에 `POST /planning-inputs/preview`를 추가했다. `backend/app/integrations/planning.py`와 `planning_validation.py`에서 기존 provider·참조·출처·단위·기간 검증, 요약·지문을 연결했다.
- `contracts/interfaces/planning.py`와 OpenAPI/Schema/합성 예시를 갱신했다. 신규 TestClient·provider 대역 회귀, C01~C11 차이·8개 인수 사례·화면 인계를 추가했다.

**검증 결과**
- 최종 루트 비DB pytest **978 passed / 0 failed / 66 skipped / 6 deselected**. 실DB 테스트 66개는 접속 차단, 오프라인 Alembic 호출 검사 6개는 선택 제외했다. 초기 회귀의 OpenAPI enum 순서와 가이드 누락 2건을 수정해 재검증했다.
- `persisted=false`, 실행 생성 금지, 기존 계산 API의 501, OpenAPI/JSON Schema/예시 동기화 통과. Docker·실DB·Alembic·브라우저는 미실행이다.

**기술적 결정**
- 기존 BASE 명령과 단일 월 범위로 진단한다. 200 응답에서 누락과 모호성을 표시하고 필수 예측 범위·변조·참조 충돌은 기존 오류 계약으로 처리한다. LEGACY에서도 수요 출처를 검증하며 기존 계획 스냅샷 형식을 보존한다.
- 입력 존재와 엔진 가용성을 별도 필드로 제공한다. 업무 정책 합의 항목은 테스트 명세에서 보류하고 `POLICY_NOT_CONFIRMED`를 유지한다.

**남은 문제**
- 기존 개발 PC에서 공식 저장 예측으로 새 경로의 실제 PostgreSQL 읽기·격리·출처·지문 및 이력 보존을 확인한다.
- 이희원과 기간·입고·What-if·정책·부호·판정을 확정한다. 정마나미에게 단일 월 진단 응답·오류·상태별 화면 계약을 인계한다.

**관련 자료**
- [시작 Commit 231bcb2](https://github.com/ChungPaMo/decision-supporter-mvp/commit/231bcb262c98e764349fc54e5c3c6706e083f46f), [진단 검증·인수 명세](PLANNING_INPUT_DIAGNOSTICS_VERIFICATION.md), [현황](PROJECT_PROGRESS.md), [통합 계약](INTEGRATION_CONTRACT.md).

### 2026-11-22 — 계획 엔진 계산 규칙 v0.4·통합 준비 보고서 답변 (이희원)

**Git**
- 시작 Commit `91f9cc9953f5bb6a2ceb9472cfa275ccd484fe18` (fetch 후 fast-forward).
- 완료 Commit은 고유 제목 `docs: planning rules v0.4 and contract answers for planning engine`으로 조회한다. `git log main -1 --format=%H --fixed-strings --grep='docs: planning rules v0.4 and contract answers for planning engine'`
- 브랜치 `main`.

**작업 목적**
- [통합 준비 보고서](PLANNING_ENGINE_INTEGRATION_READINESS.md) §4 C01~C11과 §6 희원 확인 9가지에 답하고, 계산 규칙의 구멍(C05 자재 음수 등)을 계산 구현 전에 막는다.

**구현 내용**
- `modules/planning_engine/PLANNING_RULES.md` v0.4: 자재 결과를 교과서식 월별 MRP(required = 그달 총소요, available = 월초 재고 + 그달 입고, shortage = 그달 발주 필요량, 음수 없음)로 변경. 입고 예정은 미입고 수량·입고 달 전체 사용·납기 지남은 1월 + `RECEIPT_OVERDUE`. 예측 누락 `INPUT_INVALID`, 재고 누락 0 + `INVENTORY_MISSING`·UNVERIFIED, 다단계 BOM·ELAPSED·GROSS `UNSUPPORTED`, 셋업·대체 설비는 무시 + UNVERIFIED. What-if는 수요 배수·잔업 한도(자원·월)·입고 변경 3종이며 세 안 모두 재계산. feasibility는 계산 판정이고 승인 여부는 백엔드 정책.
- `modules/planning_engine/CONTRACT_REQUESTS.md`: §6 답변과 C01~C11 입장·요청(기간 필드, 입고 예정 필드, 월별 What-if 키, FEASIBLE+HARD VIOLATED 거부 검사).
- `tests/hand_calc/small_cases.json`·`SMALL_CASES.md`: HC-09를 v0.4 MRP 의미로 갱신(가용량 150/120, 발주 필요량 80/110 유지).

**검증 결과**
- 2026-11-22 이희원 PC, 루트 `.venv`: `pytest modules/planning_engine` **34 passed / 0 failed**. 규칙서만 보고 별도 작성한 임시 계산 스크립트로 HC-01~12 재계산 **12/12 일치**. JSON 파싱·`git diff --check` 통과.
- 계획 엔진 계산 코드는 없으므로 엔진 결과와 정답 비교는 미실행. Docker·DB·브라우저 미실행.

**기술적 결정**
- 각 결정은 희원이 추천안 중 선택(자재 MRP, 입고 단순+경고, 예측 누락 거절, 재고 누락 0+경고, 미지원은 틀리면 거절·조금이면 경고, What-if 3종·세 안 재계산, 엔진 판정/승인 분리). 누적 부족 방식, 엄격한 입고 처리, 예측 누락 PARTIAL, 생산량 직접 지정은 채택하지 않음.

**남은 문제**
- 김대영: C01 기간·C02 입고 예정·C03 What-if 키·C04 정책 버전·C06 모순 출력 검사 검토.
- 이희원: HC 보강(입고·재고 누락·미지원 케이스), 계산 코어 구현과 HC 자동 비교 테스트, 충파모 9제품×3개월×3안 정답 비교, What-if. 계약 확정 전 `AVAILABLE=False` 유지.

**관련 자료**
- [계산 규칙 v0.4](../modules/planning_engine/PLANNING_RULES.md), [계약 답변](../modules/planning_engine/CONTRACT_REQUESTS.md), [작은 손계산](../modules/planning_engine/tests/hand_calc/SMALL_CASES.md), [통합 준비 보고서](PLANNING_ENGINE_INTEGRATION_READINESS.md).

### 2026-11-22 — 계획 엔진 손계산 케이스 보강 HC-13~17 (이희원)

**Git**
- 시작 Commit `766d48ce4cb004e271408cfb67dc2d378dad2036`.
- 완료 Commit은 고유 제목 `test: add planning hand-calc cases for receipts, missing inventory and unsupported inputs`으로 조회한다. `git log main -1 --format=%H --fixed-strings --grep='test: add planning hand-calc cases for receipts, missing inventory and unsupported inputs'`
- 브랜치 `main`.

**작업 목적**
- 계산 코어 구현 전에, v0.4에서 정했지만 정답이 없던 입고 예정·재고 누락·미지원 기능 처리를 손계산 정답으로 고정하고, 그 과정에서 드러난 규칙 빈틈을 막는다.

**구현 내용**
- `modules/planning_engine/tests/hand_calc/small_cases.json`·`SMALL_CASES.md`: HC-13 입고 예정(미입고 수량만, 납기 지남 1월·경고·UNVERIFIED, 기간 뒤·BOM 밖 무시), HC-14 재고 누락(0으로 계산·UNVERIFIED), HC-15 다단계 BOM(UNSUPPORTED), HC-16 입고 단위 오류+다단계 BOM(INPUT_INVALID, 오류 모두 나열), HC-17 셋업 시간 무시(UNVERIFIED). 입고 예정 입력을 C02 요청 필드 모양(`po_id, material, open_qty, unit, expected_date`)으로 바꾸고 HC-09도 같은 모양으로 갱신(정답 변화 없음).
- `modules/planning_engine/PLANNING_RULES.md` v0.4 보강: 납기 지난 입고가 있는 자재의 1월 MAT는 `UNVERIFIED`(`RECEIPT_OVERDUE`), BOM에 없는 자재 입고는 무시, 입고 단위 오류는 `INPUT_INVALID`/`UNIT_MISMATCH`, 문제가 겹치면 `INPUT_INVALID` > `UNSUPPORTED` 순서이고 error_codes에 모두 나열.
- `CONTRACT_REQUESTS.md`: HC-13 참조 문구 정리.

**검증 결과**
- 2026-11-22 이희원 PC, 루트 `.venv`: `pytest modules/planning_engine` **34 passed / 0 failed**(계산 코드 없음, 기존 구조 검사).
- 규칙서만 보고 별도 작성한 임시 검산 스크립트(판정·feasibility·경고·오류 코드까지 비교)로 HC-01~17 **17/17 일치**. 정답을 일부러 틀리게 바꾼 5건은 모두 불일치로 검출. JSON 파싱 통과.
- 엔진 결과와 정답 비교는 계산 코드가 없어 미실행. Docker·DB·브라우저 미실행.

**기술적 결정**
- 희원이 추천안 중 선택: 납기 지난 입고는 계산에 넣되 판정은 UNVERIFIED(경고만 / 계산 제외 안은 채택 안 함), 입고 단위 오류는 INPUT_INVALID·BOM 밖 입고는 무시(행만 빼고 경고 / 모두 거절 안은 채택 안 함), 상태 우선순위 INPUT_INVALID > UNSUPPORTED이고 오류 모두 나열(첫 오류에서 멈춤 안은 채택 안 함).
- 입고 예정 필드 모양은 C02 요청안을 따랐다. 대영 검토로 필드가 바뀌면 케이스 입력 모양만 고친다.

**남은 문제**
- 김대영: C01 기간·C02 입고 예정·C03 What-if 키·C06 모순 출력 검사 검토(변경 없음).
- 이희원: 계산 코어 구현과 HC-01~17 자동 비교 pytest, 충파모 9제품×3개월×3안 정답 비교, What-if. 계약 확정 전 `AVAILABLE=False` 유지.

**관련 자료**
- [계산 규칙 v0.4](../modules/planning_engine/PLANNING_RULES.md), [작은 손계산](../modules/planning_engine/tests/hand_calc/SMALL_CASES.md), [계약 답변](../modules/planning_engine/CONTRACT_REQUESTS.md), [시작 Commit](https://github.com/ChungPaMo/decision-supporter-mvp/commit/766d48ce4cb004e271408cfb67dc2d378dad2036).

### 2026-11-22 — 계획 엔진 계산 코어와 손계산 자동 비교 (이희원)

**Git**
- 시작 Commit `c306d7d7daad7a76326faad988a0b3848701fc8f`.
- 완료 Commit은 고유 제목 `feat: planning calculation core with hand-calc comparison tests`으로 조회한다. `git log main -1 --format=%H --fixed-strings --grep='feat: planning calculation core with hand-calc comparison tests'`
- 브랜치 `main`.

**작업 목적**
- 비어 있던 계획 계산(MPS/RCCP/MRP·판정)을 PLANNING_RULES v0.4대로 구현하고, 손계산 정답과 자동 비교해 규칙대로 계산함을 보인다.

**구현 내용**
- `modules/planning_engine/rccp/core.py`: 한 달 안 같은 비율 축소(정수 내림), 사용시간. `mps/core.py`: 계획 수요·목표량, 뒤에서부터 선행생산, 앞에서부터 보충, 재고 추적. `mrp/core.py`: BOM 단위 소요, 입고 예정 배치, 월별 MRP 표.
- `engine/planning_core.py`: 내부 형식(손계산 JSON과 같은 모양) 입력 검사(§7, 오류 모두 수집, INPUT_INVALID > UNSUPPORTED), 판정 CAP/QTY/DEM/SS/MAT, 계획안 feasibility, 세 안(BASELINE P50+잔업 / STABLE P80+잔업 / COST_SAVING P50 정규만) 계산. 필드 이름은 계약 ConstraintEvaluation과 같게 맞춤.
- `tests/test_hand_calc.py`: HC-01~18 자동 비교(적힌 항목만 비교, 모르는 항목·중복 판정 ID는 실패). `tests/test_planning_core_edges.py`: 입력 경계 16개. 손계산 HC-18(정수 내림 7.5→7) 추가.
- `PLANNING_RULES.md` v0.4 보강: 라우팅 없는 제품도 수량 한도 적용, BOM 없는 제품 → 모든 MAT UNVERIFIED, BOM 자재가 목록에 없으면 `MATERIAL_MISSING`, 안 쓰는 자재 제외, 기준일 당일 미입고는 납기 지남, 가용시간·잔업 한도·수량 한도 누락 처리, `INVALID_QUANTITY`, QTY 표시는 수량 한도가 가장 빠듯한 원인일 때만.
- `mps/`·`rccp/`·`mrp/` README를 구현 상태로 갱신. `engine/planning.py`의 `run()`·`AVAILABLE=False`는 바꾸지 않음.

**검증 결과**
- 2026-11-22 이희원 PC, 루트 `.venv`: `pytest modules/planning_engine` **76 passed / 0 failed**(HC 18 + 세 안 1 + 소수 형식 6 + 경계 16 + 기존 포함).
- 엔진 규칙을 일부러 틀리게 바꾼 10가지(내림→반올림, 배수 순서, 보충 생략, 기준일 당일, QTY 과다표시, 0시간 자원, BOM 누락, 안 쓰는 자재, unverified 무시, 자재 안전재고)는 모두 테스트 실패로 검출. 첫 시도에서 반올림 변형이 통과해 HC-18을 추가했다.
- 규칙서만 보고 별도 작성한 임시 검산 스크립트로 HC-01~18 **18/18 일치**.
- 독립 코드 리뷰(별도 에이전트) 지적 중 HIGH 5건·MEDIUM 7건·LOW 일부를 수정하고 경계 테스트로 고정.
- 루트 전체 pytest: **515 passed / 80 errors**. 오류 80건은 모두 이 PC `.venv`에 백엔드 의존성 `rapidfuzz`가 없어 생긴 수집 오류(이번 변경과 무관, 미해결). Docker·DB·브라우저 미실행.

**기술적 결정**
- 희원 선택: 기존 폴더에 단계별 구조, 코어 입출력은 내부 형식(팀 계약과는 변환부로 연결), 이번 범위는 코어 + HC 자동 비교(변환부는 C01·C02 확정 후). 리뷰 후속 4건도 추천안 선택(BOM 없음 → 모든 MAT UNVERIFIED, 라우팅 없어도 수량 한도 적용, 없는 자재 INPUT_INVALID·안 쓰는 자재 제외, 기준일 당일 미입고 = 납기 지남).
- 잔업 한도 값이 없으면 잔업 0 + 경고(보수적이라 판정은 믿을 수 있어 unverified로 두지 않음).

**남은 문제**
- 이희원: 충파모 9제품×3개월×3안 독립 정답과 엔진 비교, What-if 구현, C01·C02 확정 후 PlanningInput→내부 형식 변환부(BOM 버전 선택 `BOM_VERSION_AMBIGUOUS` 포함)와 PlanningOutput 변환, 그 뒤 `AVAILABLE` 전환.
- 김대영: C01 기간·C02 입고 예정·C03 What-if 키·C06 모순 출력 검사 검토(변경 없음). 이 PC `.venv`의 `rapidfuzz` 누락은 환경 정리 필요(대영 확인).

**관련 자료**
- [계산 규칙 v0.4](../modules/planning_engine/PLANNING_RULES.md), [작은 손계산](../modules/planning_engine/tests/hand_calc/SMALL_CASES.md), [계약 답변](../modules/planning_engine/CONTRACT_REQUESTS.md), [시작 Commit](https://github.com/ChungPaMo/decision-supporter-mvp/commit/c306d7d7daad7a76326faad988a0b3848701fc8f).

### 2026-11-22 — 충파모 9제품×3개월×3안 계산 결과와 독립 정답 비교 (이희원)

**Git**
- 시작 Commit `fbd641967500762c42b1d9193cca13bfafecffc8`.
- 완료 Commit은 고유 제목 `test: compare planning core with independent CHUNGPAMO-2027 answers`으로 조회한다. `git log main -1 --format=%H --fixed-strings --grep='test: compare planning core with independent CHUNGPAMO-2027 answers'`
- 브랜치 `main`.

**작업 목적**
- 손계산 18개를 넘어, 시연에 쓸 공식 합성 데이터 전체에서 계산 코어가 규칙대로 계산하는지 엔진과 독립된 정답으로 확인하고 결과를 고정한다.

**구현 내용**
- `synthetic/plan_input.py`: upload 01~09·입고 예정·예측 결과 → 계산 코어 내부 형식 입력 `tests/chungpamo/plan_input.json`(원본 SHA digest·예측 input digest 기록). 2027-01-01 유효 BOM 1개, 라우팅 resource_requirements(LB1)를 자원 행으로 펼침.
- `tests/chungpamo/expected.json`: 엔진·테스트 코드를 보지 않은 별도 에이전트가 PLANNING_RULES v0.4만 보고 만든 계산기의 정답(그 계산기도 HC-01~18 18/18 일치 후 산출). 세 안 × 판정 102개 전체 포함.
- `tests/test_chungpamo_plan.py`: 엔진 결과와 정답 전 항목 비교(판정 ID 집합도 일치 요구). `synthetic/plan_report.py` → `tests/chungpamo/RESULT.md` 시연용 요약. `synthetic/README.md` 실행 순서 추가.
- `small_cases.json` conventions의 납기 지남 문구를 규칙서(기준일 당일 포함)와 일치시킴(독립 계산기가 불일치 지적).

**검증 결과**
- 2026-11-22 이희원 PC, 루트 `.venv`: `pytest modules/planning_engine` **80 passed / 0 failed**. 정답을 일부러 바꾼 2건(생산량 1개, 판정 1개 누락)은 실패로 검출.
- generate.py 재생성 후 upload 9개·입고 예정 파일 SHA가 이전과 같고, 예측을 다시 돌린 결과도 11/15와 input digest·27행 값 모두 동일함을 확인한 뒤 고정.
- 결과: 기준형 결품 0·**UNVERIFIED**(9개 자재 모두 2·3월 발주 필요), 안정형 결품 3,612·INFEASIBLE, 비용절감형 결품 2,005·INFEASIBLE. 1월 MAT은 1/20 입고 예정 포함 모두 충분.
- backend 테스트(대영 합성 데이터 계약 포함)는 이 PC `.venv`에 `rapidfuzz`가 없어 수집 오류로 미실행. 생성기 코드는 바꾸지 않았다. Docker·DB·브라우저 미실행.

**기술적 결정**
- 희원 선택: 정답은 별도 에이전트가 규칙서만 보고 계산, 입력·정답을 고정 파일로 커밋하고 pytest로 비교(LightGBM·생성 없이 결정적), 예측은 다시 돌려 확인 후 고정.

**남은 문제**
- 시연 관점: 미래 발주가 1/20 한 건뿐이라 기준형도 UNVERIFIED(발주 필요)로 나온다. **희원 결정: 데이터는 그대로 두고 "결품은 없지만 2·3월 발주 권고" 장면으로 쓴다**(공식 데이터·SHA manifest 유지). 화면은 UNVERIFIED 사유(PROCUREMENT_REQUIRED)와 발주 필요량을 보여 주도록 정마나미·김대영과 조율 필요.
- 이희원: What-if, C01·C02 확정 후 PlanningInput 변환부·PlanningOutput 변환, AVAILABLE 전환. 김대영: C01~C06 검토, 이 PC `.venv` rapidfuzz 확인.

**관련 자료**
- [결과 요약](../modules/planning_engine/tests/chungpamo/RESULT.md), [계산 규칙 v0.4](../modules/planning_engine/PLANNING_RULES.md), [합성 데이터 README](../modules/planning_engine/synthetic/README.md), [시작 Commit](https://github.com/ChungPaMo/decision-supporter-mvp/commit/fbd641967500762c42b1d9193cca13bfafecffc8).

### 2026-11-22 — 계획 What-if 재계산 (이희원)

**Git**
- 시작 Commit `d49818f2d9038e31e52f6a95027005a91d97eb2a`.
- 완료 Commit은 고유 제목 `feat: planning what-if recalculation for three plans`으로 조회한다. `git log main -1 --format=%H --fixed-strings --grep='feat: planning what-if recalculation for three plans'`
- 브랜치 `main`.

**작업 목적**
- 과제 7의 What-if(조건을 바꾸면 계획안이 어떻게 달라지는가)를 계산 코어 위에 구현하고 시연 장면을 준비한다.

**구현 내용**
- `modules/planning_engine/what_if/core.py`: C03 요청 키(`demand_multiplier`, `demand_multiplier.<제품>`, `overtime_hours_limit.<자원>.<YYYY-MM>`, `receipt_qty.<발주번호>`)를 적용한 새 입력으로 세 안 재계산, 기준 결과와 함께 반환, 안별 판정·결품·잔업 변화(`deltas`). 원본 입력은 바꾸지 않음.
- `engine/planning_core.py`: 제품별 수요 배수(`demand_multipliers`) 지원.
- `tests/test_what_if.py`: 손계산 기대값 6개 + 충파모 2월 절단기 특근 장면. `synthetic/plan_report.py`·`RESULT.md`: What-if 시연 장면 3개(2월 SAW1 특근, 수요 10% 증가, 1/20 원단 입고 취소)와 1월 발주 필요 자재 열.
- `PLANNING_RULES.md` §8 세부 규칙, `what_if/README.md` 갱신.

**검증 결과**
- 2026-11-22 이희원 PC, 루트 `.venv`: `pytest modules/planning_engine` **86 passed / 0 failed**. What-if 규칙을 일부러 바꾼 4가지(배수 곱하기, 취소 시 행 유지, 원본 수정, 월 검사 생략)는 모두 실패로 검출.
- 시연 결과: 2월 SAW1 특근 80h → 안정형 결품 3,612→1,437(비용절감형 변화 없음), 수요 10% 증가 → 기준형 UNVERIFIED→INFEASIBLE(결품 0→6,063), 1/20 원단 취소 → 결품 변화 없고 1월 MR-N3 발주 필요(기준형 약 4,028kg).
- What-if 결과는 계산 코어(독립 정답으로 검증됨)에 입력 변경만 더한 것이며 What-if 자체의 충파모 독립 정답은 만들지 않았다. backend 테스트는 이 PC `rapidfuzz` 누락으로 미실행. Docker·DB·브라우저 미실행.

**기술적 결정**
- 희원 선택: C03 키 그대로 입력, 제품 배수가 전체 배수보다 우선(곱하지 않음), 잔업 변경은 비용절감형에 적용 안 함(잔업 0 정의 유지), 잘못된 변경은 계산 없이 `INPUT_INVALID`/`WHATIF_INVALID`로 모두 나열.

**남은 문제**
- 김대영: C01 기간·C02 입고 예정·C03 What-if 키 확정 → 이희원이 PlanningInput/PlanCommand overrides → 내부 형식 변환부와 PlanningOutput 변환, `AVAILABLE` 전환. C06 모순 출력 검사.
- 화면: What-if 비교(기준→변경 후 판정·결품·잔업·발주 필요량) 표시 방식 정마나미와 조율.

**관련 자료**
- [결과 요약](../modules/planning_engine/tests/chungpamo/RESULT.md), [계산 규칙 v0.4 §8](../modules/planning_engine/PLANNING_RULES.md), [계약 답변 C03](../modules/planning_engine/CONTRACT_REQUESTS.md), [시작 Commit](https://github.com/ChungPaMo/decision-supporter-mvp/commit/d49818f2d9038e31e52f6a95027005a91d97eb2a).

### 2026-11-22 — 생산계획 v0.4 백엔드 계약 준비 (김대영)

**Git**
- 시작 Commit `5c65cf38986fb1a5804f357bdb52efed33e2d650`. Clean `main`과 최신 `origin/main`을 확인했다.
- 완료 Commit 조회는 `git log main -1 --format=%H --fixed-strings --grep='feat: prepare backend for planning v0.4 integration'`을 사용한다.
- 브랜치 `main`.

**작업 목적**
- 현재 엔진 코어와 기존 승인 조회·진단·저장 경계를 대조하고 C01·C02·C03·C06을 후속 엔진 연동에 필요한 수준으로 반영한다.

**구현 내용**
- `PlanCommand`에 연속 1~12개월을 추가했다. 기존 provider와 CAPA 조회를 확장하고, 진단·Preview·저장의 기간과 출력 범위를 검증한다. 실행 목록·상세·XLSX에 기간을 전달한다.
- 예정 입고 DTO와 승인 공급 검증 경계를 추가했다. 같은 데이터셋의 승인 출처, 부분 입고 잔량, 취소·중복·날짜·단위를 검사한다. 운영 스키마에 승인 원장이 없어 `RECEIPT_SOURCE_UNAVAILABLE`을 표시한다.
- What-if 허용 키와 부모 scope를 갱신했다. 새 계산 응답에는 기준형·안정형·비용절감형 세 후보가 필요하다. C06은 HARD 위반·미확인과 FEASIBLE의 모순을 거절한다. C05 MRP 값의 월별 의미와 비음수 제약을 기록했다.
- OpenAPI·생성 Schema·진단 예시·화면 안내와 함께 상세 인계 및 현재 현황을 갱신했다.

**검증 결과**
- 기존 개발 PC의 전체 비DB pytest 1,102 passed / 0 failed / 66 skipped / 0 deselected. 최초 집중 검사의 진단 예시 불일치 1건은 응답 갱신 후 통과했다. TypeScript·Vite 빌드 통과. 브라우저·실DB 쓰기·파괴적 회귀·migration 미실행.
- 전용 Docker와 `chungpamo` 0009의 강제 읽기 전용 트랜잭션 확인. CP 3개월에 예측 27행·시간예산 18행·수량 한도 3행·승인 출처 9개 조립. CP 6·12개월 및 LEGACY 3개월은 예측 범위 409, 교차 dataset 예측은 404. 데이터/객체 지문 60테이블·735객체와 원본 SHA 전후 일치.
- 변경 후보 보안 발견 0건. 전체 트리에 표시된 기존 분류기 Excel 200건과 합성 전화번호 생성 코드 1건은 시작 커밋의 파일과 대조했다.

**기술적 결정**
- 일반 요청 기본 기간은 3개월이며 기존 `/plans`의 생략 호출은 1개월로 유지한다. 이전 행은 1개월을 복원하고 원본 JSON의 지문을 비교한다. 기간은 기존 JSONB를 사용한다.
- 승인 입고 공급 미연결 `null`과 검증된 빈 목록을 구분한다. 공식 합성 입고 CSV는 실제 승인 공급으로 사용하지 않는다. 정책 참조와 서버 승인 권한은 별도이며 공개 승인 501을 유지한다.

**남은 문제**
- 이희원은 팀 `run` 변환과 월별 버전/기간 검증, 정마나미는 기간·오류·What-if·저장 이력 화면 연계를 맡는다.
- 승인 입고 원장과 실제 저장·재조회 시험에는 별도 데이터 계약과 DB 적용 또는 격리 DB 검증 승인이 필요하다.

**관련 자료**
- [v0.4 인계·실DB 검증](PLANNING_CONTRACT_V04_HANDOFF.md), [공통 계약](INTEGRATION_CONTRACT.md), [계획 저장 계약](PLAN_EXECUTION_PERSISTENCE.md), [현재 현황](PROJECT_PROGRESS.md), [희원 요청](../modules/planning_engine/CONTRACT_REQUESTS.md).

### 2026-11-22 — 생산계획 저장·조회 통합 사전검증 (김대영)

**Git**
- 시작 Commit `5552b56dfce38a63f1fff1a45d6e76a0735772b7`. 시작 `main`과 원격이 일치했고 작업 트리가 깨끗했다.
- 완료 Commit은 `git log main -1 --format=%H --fixed-strings --grep='fix: harden planning execution preflight and validation'`으로 확인한다.
- 브랜치 `main`.

**작업 목적**
- 실계산 모듈 연결에 앞서 계획 저장·조회·What-if의 입력 지문, 중복 실행, 실패·롤백 경계를 보강한다.

**구현 내용**
- 공통 계획 HTTP 입구에서 제품 ID 순서를 정규화해 제품 선택 순서가 달라도 동일한 입력 지문을 사용한다.
- Preview와 신규 저장은 누락된 승인 입력을 FEASIBLE로 표시하는 결과를 거절한다. 적용하지 못한 HARD 검사와 모순되는 결과 및 수정된 typed 결과도 거절한다. 손상된 부모·재사용 이력은 `PERSISTENCE_ERROR`로 반환한다.
- 같은 트랜잭션의 advisory lock과 재사용 조회를 저장소 메서드로 묶었다. `verify_plan_storage.py`는 전용 회귀 DB 식별·sentinel·빈 테스트 데이터 검사를 통과할 때만 외부 롤백 트랜잭션을 실행한다.
- 화면 담당자용 API 경로, 요청·응답 JSON, 422/500 결과 봉투와 상태 코드 처리 사례를 인계 문서에 추가했다.

**검증 결과**
- 2026-11-22 기존 개발 PC에서 전체 비DB pytest 1,109 passed / 0 failed / 66 skipped / 0 deselected. Schema/OpenAPI·예시 회귀, TypeScript·Vite 빌드 통과. 변경 파일의 보안 발견 0건이며 전체 트리의 분류기 샘플 관련 기존 발견 201건은 유지된다.
- 개발 DB 0009 강제 READ ONLY에서 3개월 27행 진단, 동일 입력 지문, 501 계산 게이트·422 잘못된 override·404 격리를 확인했다. 테이블 60개와 객체 735개가 사전 지문과 일치했다.
- `chungpamo_regression` 0009에서 TEST_DOUBLE 12개월 저장·재조회, 계보/FK, 중복 재사용·고유 제약, 두 연결 잠금 경합·해제, 저장 실패 롤백을 확인했다. 비교 테이블 30개가 전후 동일했다. 초기 조회/대역 오류의 수정과 최종 결과는 인계 문서에 기록했다.

**기술적 결정**
- 기존 이력의 원본 지문과 계산 상태를 보존한다. 적용하지 못한 HARD 검사나 모순된 계산 상태는 거절하되 새 승인 입력 커버리지 검사는 새 계산과 새 저장에 적용한다.
- 격리 시험에서는 계획 결과를 TEST_DOUBLE로 구분했고 개발 DB는 읽기 전용으로 연결했다. 기존 스키마·DB 초기화 없이 외부 트랜잭션을 롤백했다.

**남은 문제**
- 희원 `run` 변환 및 실계산 결과 검증, 나미 UI 연결, 실제 성공 요청 두 건의 PostgreSQL 201/200 경쟁 시험, 정식 승인과 승인 입고 공급은 후속이다. 초기화가 필요한 전체 PostgreSQL pytest는 미실행이다.

**관련 자료**
- [사전검증과 화면 API 인계](PLANNING_CONTRACT_V04_HANDOFF.md#2026-11-22-백엔드-통합-사전검증과-화면-연동), [격리 SQL 검사](../scripts/verify_plan_storage.py), [현재 현황](PROJECT_PROGRESS.md).

### 2026-11-22 — 로컬 BGE-M3 후보 비교와 컬럼 추천 보강 (김대영)

**Git**
- 시작 Commit `6e7056aeb09166b2bc82d994faaae47f5af15db9`. `main`과 원격이 일치했고 작업 트리가 깨끗했다.
- 완료 Commit은 `git log main -1 --format=%H --fixed-strings --grep='eval: compare local BGE-M3 and harden mapping suggestions'`으로 확인한다.
- 브랜치 `main`.

**작업 목적**
- 동일 합성 평가셋에서 의미 후보의 정확도·오추천·응답 비용을 측정하고 운영 추천에 적용할지 결정한다.

**구현 내용**
- `scripts/evaluate_mapping_bge.py`로 고정 합성 48건에서 RapidFuzz/BGE-M3 dense/순서를 보존한 BGE 보완을 비교했다. 공식 로컬 모델과 동일 별칭·검증 경계를 사용했다.
- 업무 의미 반증을 보강했다. 한자 금액, 재고 평가액, 출고 수량과 기준/가용 혼용 열에 부적절한 수량 후보를 억제한다. API 필드와 운영 의존성은 기존 계약을 유지한다.
- 이름을 바꾼 합성 수량 열을 사용자가 직접 확인한 뒤 변환 미리보기와 승인 전 저장을 거치는 회귀 테스트를 추가했다.

**검증 결과**
- 새 48건에서 RapidFuzz Top-1 25/32, Top-3 26/32, 오추천 3/48, 후보 HOLD 20/48. BGE 보완 31/32, 32/32, 7/48, 10/48. 지연 중앙값은 0.15ms와 45.63ms, RSS는 55.6MiB와 1,512.1MiB였다. 시작 커밋 RapidFuzz의 오추천도 같은 실행 환경에서 다시 측정해 6/48을 확인했다.
- 전체 비DB pytest 1,114 passed / 0 failed / 66 skipped / 0 deselected. TypeScript·Vite 빌드 및 계약 동기화 통과. 변경 파일 보안 발견 0건. 전체 트리의 기존 분류기 샘플 관련 발견 201건은 별도로 기록했다.
- 개발 DB는 읽기 전용 추천과 자료 보존을 검증했다. 격리 DB에서 실제 SQL `READY_FOR_APPROVAL` 및 공개 수요 0행을 확인하고 전체 롤백했다. 개발 60테이블·735객체와 격리 비교 34테이블은 전후 일치했다. 파괴적 DB pytest는 미실행이다.

**기술적 결정**
- BGE는 후보 정답 6건을 더 찾았지만 정답이 없는 열의 후보와 잘못된 첫 후보가 증가했다. 모델을 운영 API에 연결하지 않고 RapidFuzz와 사용자 확인을 유지한다.
- 평가 모델 파일·라이브러리·상세 산출물은 로컬 Git 제외 경로에만 두었다. 기존 승인과 변환 계약을 재사용했다.

**남은 문제**
- 외부 검토로 고정한 별도 평가셋에서 업무 의미 반증·정답 없는 열 처리와 지연을 다시 확인해야 의미 후보를 운영에 연결할 수 있다. 모호한 이름은 현재 사용자 확인을 요구한다.

**관련 자료**
- [2026-11-22 새 평가와 검증](MAPPING_BGE_EVALUATION_20261122.md), [이전 RapidFuzz 평가](MAPPING_RECOMMENDATION_MVP_20261116.md), [통합 설계](AI_MAPPING_INTEGRATION_DESIGN.md).

### 2026-11-23 — 현실형 XLSX 검증과 분류 등록 경로 계약

**Git**
- 시작 Commit `b2b3ecd7941b2e6b3cc706d95614d09a584f0115`.
- 완료 Commit은 `git log main -1 --format=%H --fixed-strings --grep='feat: expose structured file classification routes and audit xlsx mapping'`으로 확인한다.
- 브랜치 `main`.

**작업 목적**
- 실제 합성 XLSX 레이아웃의 업로드 제약과 추천 오류를 확인하고, CAPA·Routing 등록 경로와 HOLD 사유를 API 계약에 반영한다.

**구현 내용**
- `backend/app/integrations/modules.py`와 `contracts/interfaces/modules.py`에 `hold_kind`와 `registration_hint`를 연결했다. 정확한 양식 확인에 기존 CAPA/Routing 등록 DTO를 재사용했다.
- `backend/app/ingest/recommendation.py`에서 숫자만 있는 열에 단위 후보를 차단했다. API 회귀, Schema·OpenAPI 및 화면 가이드를 갱신했다.
- `scripts/evaluate_classifier_xlsx.py`와 검증 보고서로 200개 시트 구조 및 원본과 표 추출본의 매핑 차이를 재현할 수 있게 했다.

**검증 결과**
- 문서 분류 200/200과 업로드 분류 HOLD/UNKNOWN 200개를 별도로 기록했다. 실제 첫 표 헤더 포착 18/200. 평면 BOM 9개의 원본 Top-1/Top-3 0/27, 표만 복사한 입력 9/27. 모두 파일 HOLD. 잘못된 단위 하위 후보 9건 제거.
- 최종 비DB **1,115 passed / 0 failed / 66 skipped / 6 deselected**. OpenAPI·Schema 동기화 통과. 보안 검사 변경 파일 0건, 기존 합성 샘플 관련 201건. 실DB·Alembic·외부 모델 실행은 없었다.

**기술적 결정**
- 다섯 `recommended_entity`는 유지한다. CAPA·Routing은 사용자가 별도 검증 경로로 이동하도록 안내한다. 추천·등록·승인 단계는 각각 유지한다.
- 파서 레이아웃 문제와 랭킹 문제를 각각 측정한다. 기존 BGE-M3 결과를 참고하고 RapidFuzz 운영 경로를 유지한다.

**남은 문제**
- 이훤의 모듈에서 구조화 HOLD를 직접 제공하고 나미님 화면에서 상태·등록 경로를 연결한다. 사용자 확인 기반 헤더 영역·반복 블록 처리와 누락 필수 필드의 데이터 계약은 후속이다.

**관련 자료**
- [시작 Commit b2b3ecd](https://github.com/ChungPaMo/decision-supporter-mvp/commit/b2b3ecd7941b2e6b3cc706d95614d09a584f0115), [XLSX 검증·계약 인계](CLASSIFIER_XLSX_MAPPING_VERIFICATION_20261123.md), [11/22 BGE-M3 비교](MAPPING_BGE_EVALUATION_20261122.md).

### 2026-11-23 — 사용자 지정 엑셀 헤더·표 범위

**Git**
- 시작 Commit `50028536a4af176306704be574409b142f10eaaf`.
- 완료 Commit은 `git log main -1 --format=%H --fixed-strings --grep='feat: analyze user-selected xlsx table ranges'`로 확인한다.
- 브랜치 `main`.

**작업 목적**
- 원본 Excel의 제목·결재란·주석 대신 사용자가 확인한 표를 분석하고 시트·셀 좌표와 SHA를 유지한다.

**구현 내용**
- `backend/app/ingest/xlsx_layout.py`, `contracts/interfaces/xlsx.py`에 시트·구조 창과 범위 검증을 구현했다. `POST /ingest/xlsx-layout`과 분류·프로파일·추천·변환 미리보기의 선택 필드를 추가했다.
- 변환 입력 지문과 원본 열 번호에 선택을 반영했다. OpenAPI·Schema, API 회귀, 200개 원본 재현 스크립트와 화면 인계를 갱신했다.

**검증 결과**
- 실제 첫 헤더 확인은 기본 18/200, 정답 좌표를 공급한 선택형 API 200/200이다. 평면 BOM Top-1/Top-3는 각각 0/27에서 9/27이며 9개 파일이 계속 HOLD다. 원본 SHA와 절대 좌표를 확인했다.
- 비DB **1,128 passed / 0 failed / 66 skipped / 6 deselected**. 기존 48건 회귀·OpenAPI·Schema 통과. 변경 파일 보안 발견 0건, 기존 합성 샘플 관련 201건. Docker·실DB·Alembic·모델 재실행은 미실행이다.

**기술적 결정**
- 사용자 좌표를 원본 SHA에 묶고 파일당 한 개 표를 분석한다. 병합이 걸친 범위, 중복 헤더, 숨긴 시트는 오류로 돌려주고 수식은 캐시 값만 읽는다. 기존 기본 파싱과 배치 승인 경로를 유지한다.

**남은 문제**
- 나미님의 시트·좌표 선택 UI 연동이 필요하다. 선택 범위의 영구 저장, 반복 블록 결합 및 누락된 BOM 필드 보완은 후속이다.

**관련 자료**
- [기준 Commit 5002853](https://github.com/ChungPaMo/decision-supporter-mvp/commit/50028536a4af176306704be574409b142f10eaaf), [선택 검증](XLSX_TABLE_SELECTION_VERIFICATION_20261123.md), [화면 계약](XLSX_TABLE_SELECTION_HANDOFF.md).

### 2026-11-23 — XLSX 선택 범위의 변환 이력 저장과 승인 연동

**Git**
- 시작 Commit `423c456cf11d090866293c0812c78d6cd7bb81e2`.
- 완료 Commit은 `git log main -1 --format=%H --fixed-strings --grep='feat: persist selected xlsx transformation evidence'`로 확인한다.
- 브랜치 `main`.

**작업 목적**
- 검토한 범위를 기존 변환 이력과 승인 배치에 연결하고 원본·정책·좌표를 재현한다.

**구현 내용**
- `ingest_assistance.py`/`ingest_history.py`에 단일 `table_selection`과 인덱스별 `table_selections` 공통 검증을 연결했다. `transformation.py`/`history.py`에서 역할별 절대 열과 선택, 원본 바이트·정규 CSV를 기존 manifest와 재생 경로에 연결했다.
- XLSX TestClient·메모리 회귀, 미래 SQL 회귀 1개, OpenAPI/Schema와 화면·Docker PC 체크리스트를 추가했다.

**검증 결과**
- 전체 비DB **1,164 passed / 0 failed / 67 skipped**. 저장→재조회→재검증→승인, 200 재시도, 다른 시트/범위, 불량 입력, 격리, 변조 감지, 롤백과 기존 이력 보존을 대역에서 검증했다. 200개 헤더/평면 BOM 비교, RapidFuzz 48건 회귀, OpenAPI/Schema 통과.
- 보조 PC의 실제 PostgreSQL과 마이그레이션 적용은 미실행이다. 기존 0009를 위한 새 SQL 시험은 `--no-db`에서 제외됐다.

**기술적 결정**
- 선택 정보는 기존 불변 JSONB manifest에 저장한다. 별도 시스템이나 migration을 추가하지 않는다. 같은 정규 CSV의 중복과 업무 수요 키의 승인 충돌은 기존 정책을 적용한다.

**남은 문제**
- 기존 개발 PC의 실제 SQL 제약·동시성 검증 및 나미님 화면 연계가 남았다. 이 연동은 기존 합성 판매 정책의 월수요 변환에 적용된다.

**관련 자료**
- [검증 및 PostgreSQL 체크리스트](XLSX_SELECTION_PERSISTENCE_VERIFICATION.md), [프론트엔드 인계](XLSX_SELECTION_PERSISTENCE_HANDOFF.md), [기존 이력 계약](INGESTION_INTEGRATION_HISTORY.md).

### 2026-11-23 — 데이터 입력 화면의 분류·매핑·변환·이력 API 연결 (frontend)

**Git**
- 시작 Commit `1a7a424`.
- 완료 Commit은 `git log main -1 --format=%H --fixed-strings --grep='feat(frontend): connect ingestion assistance, sales transformation and history'`로 확인한다.
- 브랜치 `main`.

**작업 목적**
- [화면 변경 요청](INGESTION_UI_CHANGE_REQUEST.md) P0·P1을 기존 화면을 재사용해 연결한다.

**구현 내용**
- `services/api.ts`: `/ingest/*`를 dataset 범위로 전환(무저장 `/classifications/file`만 범위 밖), profile/classified-mapping/mapping-suggestions/transform-preview/transformations 메서드 추가. `types/ingestion.ts` 신규.
- `DataUploadScreen.tsx`·`ClassificationPanel.tsx`: 분류·분석·등록이 원본 파일 하나를 공유. 파일 선택만으로는 업로드하지 않고 **"이 파일 등록"** 클릭에서 기존 uploadBatch 호출. 선택한 열은 column_overrides로 전달.
- `IngestAssistPanel.tsx` 신규: 컬럼 구조, Top-3 후보(target_field/method/evidence), HOLD, 사용자 열 선택과 재확인. 점수·확률을 만들지 않는다.
- `SalesTransformPanel.tsx` 신규: 7개 열 policy.columns, 고정 정책 확인, 미리보기(건수·수량 대조·반품 별도·오류 code·지문), 명시적 이력 저장 후 반환 배치를 기존 승인 화면에 연결, 변환 이력 목록·상세.
- 변환 연결 배치는 열 설정 변경을 막고 배치 지문을 표시. Entity 7종(capacity, routing)과 승인 자료 조회 확장.

**검증 결과**
- 2026-11-23 보조 PC. type-check, Vite build 통과.
- 사용자(정마나미) 결정으로 이 PC의 로컬 PostgreSQL 16(127.0.0.1:55433, `.pgdata`, 0009 적용)에서 실제 백엔드로 Playwright(Edge) 확인. 김대영 개발 PC의 DB가 아니며 AGENTS.md의 보조 PC DB 금지 규칙과 다르게 진행한 점을 기록한다.
- 확인 내용: 파일 선택 후 POST /batches 0건, 제품 9·자재 9·CAPA 자원 6 승인, 비표준 헤더 수요 파일 HOLD→열 선택→재확인 MAPPED, 판매 원장 5파일 86,214행→정상 83,984/취소 887/반품 1,343→498행(정상 수량 1,812,610), 확인 전 POLICY_REVIEW_REQUIRED와 저장 버튼 비활성, 이력 저장 201→배치 READY_FOR_APPROVAL→승인 498건, 이력 상세의 배치 상태 APPROVED, `/ingest/` 요청 22건 모두 dataset_id 포함.
- 미실행: `tests/e2e/browser` 전체, 200 재사용·RESULT_CHANGED·HAS_ERRORS 변환 경로, BOM·재고·Routing·수량한도·시간예산 등록, 좁은 화면.

**기술적 결정**
- 월별 수요 단계에 "표준 파일 등록 / 판매 원장 변환" 전환을 두고 둘 중 하나만 승인하도록 안내한다.
- 변환 연결 배치 여부는 `/ingest/transformations` 목록의 batch_id로 판단한다.

**남은 문제**
- **김대영:** `tests/e2e/browser`가 파일 선택 즉시 업로드와 5단계 목록을 가정한다면 갱신이 필요하다(프런트 담당이 수정하지 않음).
- XLSX 표 범위 선택(`/ingest/xlsx-layout`, `table_selection`)과 계획 v0.4 화면은 미연결.
- 변환 연결 배치 판단은 최근 200건 이력만 조회한다.

**관련 자료**
- [API 인계](INGESTION_UI_API_HANDOFF.md), [화면 변경 요청](INGESTION_UI_CHANGE_REQUEST.md)

### 2026-11-23 — XLSX 시트·표 범위 선택과 HOLD 안내 화면 연결 (frontend)

**Git**
- 시작 Commit `a009951`.
- 완료 Commit은 `git log main -1 --format=%H --fixed-strings --grep='feat(frontend): xlsx sheet and table range selection with hold guidance'`로 확인한다.
- 브랜치 `main`.

**작업 목적**
- [표 범위 선택 인계](XLSX_TABLE_SELECTION_HANDOFF.md)와 [저장·승인 인계](XLSX_SELECTION_PERSISTENCE_HANDOFF.md)를 화면에 연결한다.

**구현 내용**
- `XlsxRangePicker.tsx` 신규: 시트 목록(숨김 시트는 선택 불가), 20행×16열 셀 미리보기와 이동, 헤더 행·데이터 시작/끝 행·첫/끝 열 입력, 선택 범위 강조, 범위 오류 코드별 안내.
- `services/api.ts`: `xlsxLayout`, 분류·profile·mapping·classified-mapping의 `table_selection`, 변환 미리보기·저장의 `table_selections`. 범위가 없으면 필드를 보내지 않는다.
- `DataUploadScreen.tsx`: 범위 변경 시 열 선택·분류·분석·후보 결과 폐기. 표준 `/batches` 등록은 범위를 보내지 않으므로 범위 적용 중에는 "이 파일 등록"을 막고 이유를 표시.
- `ClassificationPanel.tsx`: `hold_kind` 4종 안내, `registration_hint`의 CAPA·Routing 등록 이동, NEEDS_TRANSFORM의 판매 원장 변환 이동.
- `SalesTransformPanel.tsx`: 파일별 범위 선택, 사용한 범위 표시, 오류 위치를 원본 셀 좌표로 표시, 저장 조건에 issues_total=0·total>0 추가.

**검증 결과**
- 2026-11-23 보조 PC. type-check, Vite build 통과.
- 이 PC의 로컬 PostgreSQL 16(127.0.0.1:55433, 0009)에서 실제 백엔드로 Playwright(Edge) 확인. 김대영 개발 PC의 DB가 아니다.
- 확인 내용: CAPA 파일 HOLD(OTHER_ROUTE)와 등록 이동, 판매 원장 HOLD(NEEDS_TRANSFORM), 제목 행이 있는 XLSX가 범위 없이는 HOLD(UNKNOWN)이고 3행 C~F 범위 적용 후 월 수요 추천·MAPPED, 숨김 시트 선택 불가, 범위 값 변경 시 적용 해제와 결과 초기화, 범위 없는 변환의 TRANSFORM_MAPPING_HOLD 안내, B~P 범위 변환 400행→9행, 저장 201→배치 READY_FOR_APPROVAL. 그 배치의 승인(9건)은 화면이 아니라 API로 확인했다.
- 미실행: `tests/e2e/browser`, 병합 셀·수식 헤더·XLSX_SOURCE_CHANGED 오류 경로, 여러 파일에 서로 다른 범위, 큰 시트의 창 이동, 좁은 화면.

**기술적 결정**
- 요청 메시지는 선택형 변환의 저장 버튼 비활성화를 요구했으나, main의 더 최신 저장·승인 인계 문서와 구현(45c2351)에 따라 문서의 조건에서 저장을 활성화했다(정마나미 결정). 김대영 확인이 필요하다.
- 열 범위는 번호로 입력하고 열 문자를 함께 표시한다.

**남은 문제**
- **김대영:** 선택형 변환 저장을 화면에서 막아야 한다면 알려주면 비활성화한다. `tests/e2e/browser` 갱신 필요.
- 셀을 눌러 범위를 고르는 조작은 없다(숫자 입력).

**관련 자료**
- [표 범위 선택 인계](XLSX_TABLE_SELECTION_HANDOFF.md), [저장·승인 인계](XLSX_SELECTION_PERSISTENCE_HANDOFF.md)

### 2026-11-23 — 선택 범위 변환의 저장·재검증·승인 화면 보완 (frontend)

**Git**
- 시작 Commit `d4cac67`.
- 완료 Commit은 `git log main -1 --format=%H --fixed-strings --grep='fix(frontend): revalidate transformation-linked batches and clarify save errors'`로 확인한다.
- 브랜치 `main`.

**작업 목적**
- 김대영의 저장·승인 연동 완료 안내에 따라 [저장·승인 인계](XLSX_SELECTION_PERSISTENCE_HANDOFF.md)와 화면을 다시 대조한다. 저장 버튼은 `d4cac67`에서 이미 문서 조건으로 활성화되어 있었다.

**구현 내용**
- `DataUploadScreen.tsx`: 변환 연결 배치에 `column_overrides={}`, `default_unit=null`, `sheet=null` 고정 설정의 "서버 재검증" 추가(열 입력은 계속 막음).
- `SalesTransformPanel.tsx`: RESULT_CHANGED·TRANSFORM_BLOCKED·DUPLICATE_UPLOAD 안내, RESULT_CHANGED·XLSX_SOURCE_CHANGED 시 검토한 미리보기 폐기, 재사용 이력의 배치가 이미 승인·반려 상태일 때의 문구 수정.

**검증 결과**
- 2026-11-23 보조 PC. type-check, Vite build 통과.
- 이 PC의 로컬 PostgreSQL에서 실제 백엔드로 Playwright(Edge) 확인: 범위 변환 저장 201 → 연결 배치 재검증 200(버전 2) → 화면 승인 9건 → 같은 입력 재저장 200 재사용. 문구 수정 후에는 type-check·build만 다시 실행했다.
- 미실행: `tests/e2e/browser`, RESULT_CHANGED·DUPLICATE_UPLOAD·TRANSFORM_BLOCKED 실제 발생 경로, HAS_ERRORS 배치의 재검증.

**남은 문제**
- 실제 PostgreSQL 검증은 김대영이 별도 진행. `tests/e2e/browser` 갱신 필요.

**관련 자료**
- [저장·승인 인계](XLSX_SELECTION_PERSISTENCE_HANDOFF.md)

### 2026-11-23 — 담당자 관점의 대시보드·예측·등록·계획 화면 정리 (frontend)

**Git**
- 시작 Commit `1587fae`.
- 완료 Commit은 `git log main -1 --format=%H --fixed-strings --grep='feat(frontend): task-first dashboard and planner-oriented screen cleanup'`로 확인한다.
- 브랜치 `main`.

**작업 목적**
- 계획 담당자가 지금 처리할 일과 자료의 기준 시점을 먼저 보도록 화면을 정리한다. API 계약과 저장 동작은 바꾸지 않는다.

**구현 내용**
- `DashboardScreen.tsx`: 서버 상태에서 만든 "지금 처리할 일" 목록(오류·확인 필요·승인 대기·미등록, 선행 조건이 있는 일은 접음), 진행 단계 3칸, 자료 기준 표(승인 파일·반영 건수·승인 시각·승인자), 월별 수요가 예측 이후 새로 승인되면 재예측 안내, 기준 시각과 새로고침.
- `ForecastScreen.tsx`·`ForecastChart.tsx`: 결과를 조건 입력 바로 아래로 이동, 요약을 기간·제품 수·수요 기록 수·실행 시각으로 변경, 실행 ID·지문·모델 정보와 고급 조건을 접음, 수량을 정수로 표시(정확한 값은 title), 수요가 큰 제품을 차트 기본값으로, 읽기 쉬운 눈금, 예측 완료 시 생산계획 이동 강조.
- `DataUploadScreen.tsx`: 표 머리글과 배치 상태를 한글로 표시(원래 필드명은 title), 승인 배치의 중복 표를 접음.
- `PlanningWorkspace.tsx`: 예시 수치가 선택한 데이터셋의 자료가 아니라는 안내 추가.

**검증 결과**
- 2026-11-23 보조 PC. type-check, Vite build 통과.
- 이 PC의 로컬 PostgreSQL에서 실제 백엔드로 Playwright(Edge) 확인: 상태가 다른 데이터셋 3개의 대시보드 할 일 목록과 "검토·승인" 이동, 예측 화면 요약·표 28행·고급 설정 접힘·같은 조건 재실행 재사용, 등록 화면 한글 머리글.
- 미실행·미확인: `tests/e2e/browser`, 낡은 예측 안내와 오류·열 지정 필요 할 일의 실제 데이터, 차트 눈금 최종 조정 후 화면, 부분 성공·실패 예측 화면.

**기술적 결정**
- 대시보드는 지표 나열 대신 처리할 일 한 줄과 이동 버튼으로 구성했다. 근거 자료는 ERP 업체 문서와 블로그 위주라 검증된 연구는 아니다.

**남은 문제**
- **김대영:** 화면 문구·순서가 바뀌어 `tests/e2e/browser` 갱신이 필요하다(예: 예측 요약 항목, "별도 계획 예시 보기" 버튼 이름 변경).
- CAPA는 3개 구분 중 일부만 승인돼도 대시보드에 승인됨으로 표시된다. 390px 폭에서 가로 30px 넘침.

**관련 자료**
- 이전 항목: 같은 날짜의 frontend 3개 항목.

### 2026-11-23 — XLSX 선택 이력 PostgreSQL 회귀 검증 (backend)

**Git**
- 시작 Commit [`5507c0a`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/5507c0ab98d95db0a6780b56fff7c8a1f327283f).
- 완료 Commit은 `git log main -1 --format=%H --fixed-strings --grep='test: verify selected xlsx history on PostgreSQL'`로 확인한다.
- 브랜치 `main`.

**작업 목적**
- XLSX 시트·헤더·표 범위 선택을 포함한 변환 이력의 저장, 재검증·승인, 실패 롤백을 기존 개발 PC의 PostgreSQL에서 검증한다.

**구현 내용**
- 기존 `backend/tests/test_db_ingestion_history.py`의 선택형 XLSX SQL 테스트에 실제 FastAPI 신규 저장 `201`, 동일 요청 `200`, 상세 조회 `200`, 전체 응답·지문·좌표 대조를 추가했다.

**검증 결과**
- PostgreSQL 16.6, 전용 회귀 DB, Alembic `0009`. 승인된 SQL 테스트만 한 번 실행해 **3 passed / 0 failed / 0 skipped / 0 deselected**였다. 명시적 승인 전후 수요 0→1행과 오류 주입 롤백을 확인했다.
- 개발 DB를 읽기 전용으로 대조했다. 테이블 60개, 스키마 객체 735개, 열·인덱스 정의 660개 및 데이터셋별 승인·월수요·예측·변환 건수가 사전검사와 같았다. 회귀 DB 종료 후 업무 데이터 0건을 확인했다.
- `git diff --check`와 관련 문서 링크를 확인했다. 보안 검사에서 변경 파일 발견 0건, 기존 파일 분류 모듈 발견 203건이었다(XLSX 200개, 전화번호 형식 3건).

**기술적 결정**
- TestClient에 롤백 전용 연결의 실제 SQL 저장소를 연결해 API 응답과 DB 제약을 같은 테스트에서 검증했다. 기존 fixture가 허용된 스키마만 재생성하는지 실행 전에 대상·역할·sentinel·현재 스키마·세션을 대조했다.

**남은 문제**
- 동시 저장의 별도 연결 경쟁, 정규 CSV 중복 및 원본·선택 변조의 추가 실DB 반례, 브라우저 E2E는 미실행이다.

**관련 자료**
- [실DB 검증 결과](XLSX_SELECTION_PERSISTENCE_VERIFICATION.md#2026-11-23-기존-개발-pc의-postgresql-검증-결과), [화면 인계](XLSX_SELECTION_PERSISTENCE_HANDOFF.md).

### 2026-11-23 — XLSX 범위 저장 PostgreSQL 동시성·무결성 검증 (backend)

**Git**
- 시작 Commit [`c136793`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/c136793c8b974f8b9cd321bbbd9df98b99ba3597).
- 완료 Commit은 `git log main -1 --format=%H --fixed-strings --grep='docs: record PostgreSQL xlsx concurrency verification'`로 확인한다.
- 브랜치 `main`.

**작업 목적**
- 동일 XLSX 선택의 실제 두 연결 재사용, 서로 다른 범위의 동일 출력 충돌, 잘못된 요청·SQL 오류의 롤백을 검증한다.

**구현 내용**
- 별도 실행 승인으로 범위 선택 FastAPI·PostgreSQL 검증을 한 번 수행했다. `pg_locks`와 `pg_blocking_pids()`로 두 요청의 잠금 대기를 실제로 관측했다. 검증·재현 자료는 로컬 `.artifacts`에 보관했다.

**검증 결과**
- PostgreSQL 16.6, Alembic `0009`. **0 passed / 1 failed / 0 skipped / 0 deselected**. 동일 입력은 `201`/`200`, 변조는 `409` 또는 `422`, 이미 커밋된 동일 CSV의 중복은 `409`였다. 고유 제약 경합의 SQLSTATE `23505`는 중복을 막았으나 API가 기대 `409` 대신 `500`을 반환했다.
- SQL 오류 뒤 고아 데이터가 없었으며 회귀 DB의 승인된 21개 테이블 정리 후 업무 데이터 0행이었다. 개발 DB 60개 테이블·735개 객체·660개 정의 지문과 주요 데이터 건수가 일치했다.

**기술적 결정**
- 동시 충돌과 순차 중복을 구분했다. `public`과 데이터셋의 고유 인덱스 이름 차이가 API 상태 불일치의 원인이다. 실패를 재시도하지 않고 관측 결과와 결함을 문서화했다.

**남은 문제**
- 김대영이 SQL 저장소의 중복 오류 매핑을 수정하고 별도 승인으로 두 연결 회귀를 다시 검증해야 한다. 브라우저 E2E는 미실행이다.

**관련 자료**
- [동시성·무결성 검증 결과](XLSX_SELECTION_PERSISTENCE_VERIFICATION.md#2026-11-23-postgresql-동시성무결성-검증).

### 2026-11-23 — 활성 배치 중복 경합 오류 매핑 수정 (backend)

**Git**
- 시작 Commit [`b9bf235`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/b9bf2357fd9f6c273ca0088b2307a4fa5709925c).
- 완료 Commit은 `git log main -1 --format=%H --fixed-strings --grep='fix: map concurrent batch hash collisions to duplicate upload'`로 확인한다.
- 브랜치 `main`.

**작업 목적**
- 서로 다른 변환 입력이 같은 정규 CSV로 경합할 때 고유 제약이 차단한 후발 요청을 기존 `409 DUPLICATE_UPLOAD`로 처리한다.

**구현 내용**
- `SqlBatchRepository`가 SQLSTATE `23505`와 진단의 스키마·테이블·인덱스 이름을 함께 검사한다. `public`과 복제 데이터셋의 활성 배치 인덱스 두 종류를 지원한다. 동일 입력 지문, 재사용, 기존 트랜잭션 경계, 오류 응답 스키마는 유지한다.

**검증 결과**
- 새 오류 분류 사례 12개를 포함한 집중 비DB **109 passed / 0 failed / 0 skipped**. 전체 `pytest --no-db` **1,194 passed / 0 failed / 67 skipped / 0 deselected**. 기존 Starlette/httpx 경고 1건. OpenAPI 스냅샷·생성 Schema·XLSX 미리보기/저장 `201`/재사용 `200`·재검증·승인 회귀 통과.
- 읽기 전용 사전검사에서 두 인덱스의 정의, 회귀 DB·역할·sentinel·`0009`·업무 데이터 및 다른 접속 0건을 확인했다. 개발 DB의 60개 테이블·735개 객체·660개 정의 지문이 직전 기록과 일치했다. 수정 후 실제 PostgreSQL 경합·쓰기 검증은 미실행이다.

**기술적 결정**
- PostgreSQL 구조화 진단 필드를 사용한다. 다른 고유 제약·FK·CHECK·트리거 오류는 기존 저장 오류 처리, 연결 장애는 `503` 처리를 유지한다. 마이그레이션과 OpenAPI 갱신은 필요하지 않았다.

**남은 문제**
- 별도 1회 승인 후 전용 회귀 DB에서 실제 동시 요청 `201`/`409`, 동일 입력 `201`/`200`, 롤백과 무고아를 재검증한다. 브라우저 E2E는 이번 범위 밖이다.

**관련 자료**
- [오류 매핑과 재검증 범위](XLSX_SELECTION_PERSISTENCE_VERIFICATION.md#2026-11-23-중복-오류-매핑-수정과-재검증-범위).

### 2026-11-23 — 활성 배치 중복 경합 수정 후 PostgreSQL 재검증 (backend)

**Git**
- 시작 Commit [`872492b`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/872492bdd6fdb4f1005e4f1533716f58444be68a).
- 완료 Commit은 `git log main -1 --format=%H --fixed-strings --grep='docs: record fixed PostgreSQL batch concurrency verification'`로 확인한다.
- 브랜치 `main`.

**작업 목적**
- 실DB에서 동일 정규 CSV 경합이 `409 DUPLICATE_UPLOAD`를 반환하고 전후 데이터 무결성을 유지하는지 확인한다.

**구현 내용**
- 기존 재현 테스트를 사용해 두 요청의 잠금과 드라이버 진단을 확인했다. 별개 고유 제약 위반과 일반 SQL 오류를 실제 INSERT 후 발생시키고 SQL로 고아 데이터 0행을 확인했다. 실행 코드와 근거를 로컬에 보관했다.

**검증 결과**
- 별도 승인 범위에서 PostgreSQL 16.6·Alembic `0009`, 동시성 pytest **1 passed / 0 failed / 0 skipped / 0 deselected**. 동일 입력 `201`/`200`, 동일 CSV 경합 `201`/`409`, 저장 후 재등록 `409`, 무관한 고유 제약과 일반 SQL 오류 `500`을 확인했다.
- 회귀 DB `CHUNGPAMO-2027`의 21개 테이블 정리 후 업무 데이터 0행. 개발 DB 읽기 전용 전후 비교에서 60개 테이블·735개 객체·660개 열 및 인덱스 정의 지문과 주요 건수 일치.

**기술적 결정**
- 실제 PG advisory lock과 트랜잭션 대기를 확인한 후 결과를 판정했다. 회귀 DB 정리는 명시된 테이블만 `TRUNCATE … RESTRICT`로 수행했다.

**남은 문제**
- 승인 범위에서 추가 결함은 발견되지 않았다. 브라우저 E2E는 미실행이다.

**관련 자료**
- [수정 후 실DB 재검증](XLSX_SELECTION_PERSISTENCE_VERIFICATION.md#2026-11-23-수정-후-postgresql-동시성-재검증).

### 2026-11-23 — 계획 엔진 팀 계약 변환부 (planning_engine)

**Git**
- 시작 Commit [`c136793`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/c136793c8b974f8b9cd321bbbd9df98b99ba3597). Push 전 김대영 backend 커밋 3개(`741b6dc`까지) 위로 rebase, CHANGELOG 끝 추가 충돌만 양쪽 보존으로 해결.
- 완료 Commit은 `git log main -1 --format=%H --fixed-strings --grep='feat: connect planning engine to PlanningInput/PlanningOutput contract'`로 확인한다.
- 브랜치 `main`.

**작업 목적**
- 김대영의 C01~C06 백엔드 계약(`5552b56`, `6e7056a`, [인계](PLANNING_CONTRACT_V04_HANDOFF.md))에 맞춰 기존 계산 코어를 `engine.planning.run(PlanningInput) -> PlanningOutput`으로 연결한다.

**구현 내용**
- `modules/planning_engine/engine/adapter.py`: PlanningInput → 내부 형식(기간 1~12개월, 예측 P50/P80, 재고 최신 1행, 시간 예산 h 환산, 수량 한도 최솟값, 라우팅 단계·동시 소요 자원별 합산, 월별 BOM·라우팅 버전 선택, 입고 예정, missing_inputs) → `calculate_plans` / WHAT_IF는 `apply_overrides` 후 재계산 → PlanningOutput(세 안, 판정, 자재 MRP, evidence·warnings·unverified).
- 계산 코어: `routing_by_month`·`bom_by_month`(월별 버전) 지원, `mps.balance`가 월별 시간표를 받음. 기존 결과는 변하지 않음(RESULT.md 재생성 동일).
- `engine/planning.py`: `run`이 변환부를 호출. `AVAILABLE=False` 유지.
- 시험 입력 `synthetic/planning_input_dto.py` → `tests/chungpamo/planning_input.json`(공식 CSV로 조립한 계약 DTO, 고정 가짜 UUID), `tests/test_adapter.py` 26개.
- 규칙서 `PLANNING_RULES.md` §11 변환 규칙, README 3곳 갱신.

**검증 결과**
- 2026-11-23 보조 PC, 비DB. `pytest modules/planning_engine` **112 passed**. 전체 `pytest --no-db` **1,208 passed / 0 failed / 67 skipped**(기존 경고 1건). 이 PC `.venv`에 없던 팀 requirements의 `RapidFuzz==3.14.6`을 설치한 뒤 실행.
- 공식 합성 3개월 계약 입력 → PlanningOutput이 독립 정답 `expected.json`과 판정 306개(상태·사유·한도·사용값), 생산량, 자재 required/available/shortage까지 일치. 백엔드 `validate_pair`와 `run_snapshot`(입고 있음·null+missing_inputs·What-if) 통과.
- 1·3·6·12개월(2027-07~2028-06 연도 경계) 손계산 시험, 월별 BOM·라우팅 버전 변경·달 중간 변경·중복 버전, min 단위, 동시 소요 합산, 수량 한도 최솟값, 재고 기준일 선택, 잘못된 What-if.
- `AVAILABLE=True`로 바꿔 전체 실행 시 3건 실패: 엔진 자체 테스트 1건(꺼짐 확인)과 김대영 생성 예시 2건(`41_plan_engine_unavailable.json` 501→500, 진단 예시 `engine_available`). 500은 예시가 DB 없는 `PlanService(None)`로 입력 조회까지 가기 때문이며 엔진 출력 문제가 아니다.
- 별도 검토 에이전트 지적 반영: 할당>현재고 음수 가용 → INPUT_INVALID, 긴 ID로 판정 ID 40자 초과 → ID_TOO_LONG, 안 쓰는 자원 제외, 단계별 유효기간이 섞인 라우팅 버전 → UNSUPPORTED.
- 미실행: PostgreSQL 실제 계획 계산·저장, 브라우저.

**기술적 결정**
- 월별 버전은 그달 1일~말일 전체에 유효한 버전 1개를 쓴다. 달 중간 변경은 UNSUPPORTED, 전체 유효 2개 이상은 INPUT_INVALID. 앞 달로 미리 만든 양은 만든 달의 버전으로 계산한다.
- 입고 예정 null은 입고 0으로 계산하고 unverified `RECEIPT_SOURCE_UNAVAILABLE`(입고는 재고를 늘리기만 하므로 충분한 자재는 SATISFIED 유지). missing_inputs는 모두 unverified로 전달해 FEASIBLE을 막는다.
- 안전재고 판정 used(월말 재고)가 음수면 0으로 낸다(계약 수량 비음수). 결품은 DEM `STOCKOUT`이 보여 준다.
- 공식 데이터 검증은 DB 대신 같은 원본 CSV로 계약 DTO를 조립한 고정 입력을 쓴다. 실제 SQL 조립 경로는 기존 개발 PC 확인이 필요하다.
- `AVAILABLE` 전환은 김대영 예시 갱신과 같은 커밋에서 하기로 했다(main 테스트가 깨진 상태로 남지 않게).

**남은 문제**
- 김대영: `AVAILABLE=True` + 예시 2개 재생성을 한 커밋으로, 실DB에서 공식 3개월 Preview·저장 확인. 입고 예정 원장·reader 연결 전에는 실DB가 항상 `RECEIPT_SOURCE_UNAVAILABLE`이라 FEASIBLE이 나오지 않는다. 백엔드 `input_coverage`가 찾는 누락이 `missing_inputs`에 빠지면 엔진이 FEASIBLE을 내도 `validate_pair`가 거절(500)하므로 두 목록을 맞춰 둘 필요가 있다. 엔진이 월별 버전을 지원하므로 `*_VERSION_POLICY_REQUIRED` 처리 재검토 가능.
- 정마나미: 결과 화면에 unverified 사유·발주 필요량·What-if 비교 표시.
- 6·12개월 실제 예측은 공식 데이터에 없어 작은 시험 입력으로만 확인.

**관련 자료**
- [변환 규칙 §11](../modules/planning_engine/PLANNING_RULES.md#11-팀-계약-변환-희원-결정-2026-11-23), [변환부](../modules/planning_engine/engine/adapter.py), [시험](../modules/planning_engine/tests/test_adapter.py), [대영 계약 인계](PLANNING_CONTRACT_V04_HANDOFF.md).

### 2026-11-23 — 선택형 XLSX 실제 브라우저 읽기 전용 검증 (integration)

**Git**
- 시작 Commit [`741b6dc`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/741b6dc4a7f80acd633b70ca01e2a0c0f3b3adff). 팀 변경 [`2adab58`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/2adab58debdce885f34cc0e93010f0f82b0359a2)을 fast-forward한 뒤 브라우저 검증을 재확인했다.
- 완료 Commit은 `git log main -1 --format=%H --fixed-strings --grep='docs: record read-only XLSX browser integration verification'`로 확인한다.
- 브랜치 `main`.

**작업 목적**
- 나미님의 XLSX 화면을 실제 FastAPI 및 PostgreSQL의 읽기 경로로 대조하고 신규 저장·승인 E2E의 실행 범위를 확정한다.

**구현 내용**
- 로컬 Edge 검증으로 추천/HOLD, 범위 선택, 컬럼 후보·사용자 수정, 미리보기 오류·정상 집계, 저장 요청 구성과 기존 승인 수요를 관찰했다.

**검증 결과**
- 읽기 전용 실제 브라우저 시나리오 **5개 통과**, TypeScript 통과. 오류 범위는 `E10`을 표시하고 저장을 막았다. 정상 범위는 월수요 1행·수량 14였다. 기존 수요 498행, 예시 시나리오의 서버 요청 0건을 확인했다.
- 개발 DB 60개 테이블·735개 객체·660개 정의 지문과 회귀 DB 상태가 전후 일치했다. 새 배치 저장·재검증·승인은 미실행이다.

**기술적 결정**
- PostgreSQL 읽기 전용과 임시 FastAPI 변경 요청 가드를 함께 사용했다. 실제 요청은 관찰하면서 저장 가드 응답과 제품 API 응답을 구분했다.

**남은 문제**
- 정마나미는 HOLD에서 변환 화면으로 이동할 때 파일·범위 이관을 연결한다. 김대영은 별도 승인 후 전용 회귀 DB에서 신규 저장·조회·재검증·승인과 월수요 반영을 검증한다.

**관련 자료**
- [읽기 전용 브라우저 결과](XLSX_SELECTION_PERSISTENCE_VERIFICATION.md#2026-11-23-실제-브라우저-읽기-전용-검증).

### 2026-11-23 — 선택형 XLSX 실제 브라우저 쓰기 E2E (integration)

**Git**
- 시작 Commit [`1fee108`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/1fee1084385ebcbaccc2ce13f416649dd8279004).
- 완료 Commit은 `git log main -1 --format=%H --fixed-strings --grep='docs: record XLSX browser write E2E verification'`로 확인한다.
- 브랜치 `main`.

**작업 목적**
- 선택형 XLSX의 변환·이력 보관·명시적 승인·월수요 반영을 실제 브라우저와 전용 PostgreSQL에서 검증한다.

**구현 내용**
- 초기화 기능이 없는 로컬 전용 실행기로 쓰기 시나리오를 1회 실행했다. Edge 사용자 조작, 실제 API 상태, 정리 전 SQL 저장 행과 지문을 기록했다.

**검증 결과**
- 쓰기 E2E **1회 통과**, 브라우저 오류 0건. 제품·자재 등록 `201` 및 승인 `200`, XLSX 신규 저장 `201` 및 같은 입력 `200`, 검토·재검증·승인 `200`. 배치 버전 `1→2→3`, 승인 전후 수요 `0→1`, 새로고침 후 같은 승인 배치·이력·14 EA 수요 확인.
- 회귀 DB의 21개 테이블을 정리해 업무 데이터 0행, Alembic `0009` 및 sentinel 일치를 확인했다. 개발 DB의 60개 테이블·735개 객체·660개 열 및 인덱스 정의 지문이 전후 일치했다.

**기술적 결정**
- 기존 `0009`를 그대로 사용하고, 정리는 명시된 테이블만 `TRUNCATE … RESTRICT`로 수행했다. 승인 전 월수요는 실제 API, 최종 저장 행과 지문은 독립 SQL로 대조했다.

**남은 문제**
- 정마나미의 HOLD→변환 파일·범위 이관이 남아 있다. 이번 백엔드 범위에서 새 결함은 발견되지 않았다.

**관련 자료**
- [쓰기 E2E와 저장 근거](XLSX_SELECTION_PERSISTENCE_VERIFICATION.md#2026-11-23-실제-브라우저-쓰기-e2e).

### 2026-11-23 — 제조업 컬럼 의미 검색 모델 CPU 비교 (research)

**Git**
- 시작 Commit [`82fa99f`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/82fa99fd2018dee5e73072924e9c7280f7353cda).
- 완료 Commit은 `git log main -1 --format=%H --fixed-strings --grep='eval: benchmark local manufacturing column embeddings'`로 확인한다.
- 브랜치 `main`.

**작업 목적**
- 한국어 제조업 컬럼 추천에서 임베딩과 주변 문맥이 수요·반품·생산·발주 오추천에 주는 영향을 측정한다.

**구현 내용**
- 신규 합성 홀드아웃 70건을 고정하고 로컬 CPU 평가기와 기존 48건 재현을 실행했다. 합성 질의·후보 내보내기 및 입력 SHA에 결합한 외부 점수 재채점 형식을 추가했다.

**검증 결과**
- 기존 48건 RapidFuzz Top-3 `26/32`·오추천 `3/48`, 기존 BGE dense `32/32`·`7/48` 재현. 신규 70건 Qwen 전체 문맥 `29/37`·`8/70`, BGE 전체 문맥 `29/37`·`10/70`, E5 자료형·값 `7/37`·`1/70`, RapidFuzz `6/37`·`7/70`.
- 비DB **1,220 passed / 0 failed / 67 skipped / 0 deselected**. 외부용 내보내기의 정답 제외, 동점 파일의 HOLD 계산, 입력 SHA 불일치 거부를 별도 확인했다.

**기술적 결정**
- 운영 RapidFuzz를 유지한다. Qwen에 주변 열·문서 종류를 더하면 반품·생산 혼동이 줄었지만 발주·금액 오추천이 남았다. 검토 단계의 Reranker는 HOLD 후보까지 비교할 수 있는 방식으로 후속 평가한다.

**남은 문제**
- 별도 Upstage 비교와 독립 검증이 필요하다. 정해진 70건의 점수로 임계값을 조정하지 않았다. 실제 Reranker 실행은 미검증이다.

**관련 자료**
- [모델 근거·측정·재현](MAPPING_LOCAL_EMBEDDING_EVALUATION_20261123.md), [합성 평가셋](../contracts/examples/mapping_semantic_holdout_v1.json), [평가기](../scripts/evaluate_mapping_embeddings.py).

### 2026-11-24 — 실제 생산계획 엔진 활성화와 승인 입력 검증

**Git**
- 시작 Commit [`ec3a0d3`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/ec3a0d3), 엔진 어댑터 [`2adab58`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/2adab58).
- 완료 Commit은 `git log main -1 --format=%H --fixed-strings --grep='feat: activate real production planning engine'`로 확인한다.
- 브랜치 `main`.

**작업 목적**
- 이희원 어댑터를 실제 Preview/저장 API에서 활성화하고 승인 입력의 준비 판정과 계산 판정을 일치시킨다.

**구현 내용**
- `engine/planning.py`에서 `AVAILABLE=True`. `backend/app/integrations/planning*.py`에서 필수 입력 코드를 전달하고 중복·누락 및 모순 출력 검사를 적용했다. SQL 입력 조립은 월 경계를 넘는 버전과 라우팅 단계 전체를 보존한다.
- 진단 `engine_available`, 실제 엔진 BASE Preview 예시, OpenAPI/Schema, 비DB·실DB 회귀 단언과 읽기 전용 실행기를 갱신했다.

**검증 결과**
- Windows 보조 PC 비DB **1,239 passed / 0 failed / 68 skipped**, Playwright **8 passed**, 계약 생성 동기화·의존성·TypeScript·Vite 빌드 통과.
- 공식 3개월 실제 계산의 제약 306개와 생산·자재 각 81행이 독립 정답과 일치했다. BASE·WHAT_IF 메모리 `201`·`200`, 부모 지문, 월별 BOM·라우팅 및 입고 세 상태를 확인했다.

**기술적 결정**
- 월 전체에 유효한 승인 버전을 기준으로 진단한다. 입력 충돌은 409, 엔진이 반환한 잘못되거나 미지원인 입력은 422, 엔진 계약 위반은 500이다. 계산 코어는 기존 어댑터·규칙을 사용하며 승인 공급 미연결을 `null`로 보존한다.

**남은 문제**
- 개발 PC에서 읽기 전용 Preview와 DB 전후 지문 비교를 실행한다. 영구 저장 회귀는 별도 승인 후 `chungpamo_regression`에서 실행한다. 승인 입고 원장·reader 및 정식 승인 정책·인증은 별개 후속이다.

**관련 자료**
- [활성화 검증과 Docker PC 체크리스트](PLANNING_ENGINE_ACTIVATION_VERIFICATION_20261124.md), [v0.4 인계](PLANNING_CONTRACT_V04_HANDOFF.md).

### 2026-11-24 — 제조업 컬럼 매핑 종합 벤치마크

**Git**
- 시작 Commit [`560de30`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/560de30b20fb365e5e9e12aa229eac53c0dc912b). 브랜치 `main`.
- 완료 Commit은 `git log main -1 --format=%H --fixed-strings --grep='research: benchmark manufacturing column matching'`으로 확인한다.

**작업 목적**
- 임베딩 유무, 후보 판별, 표 전체 제약과 HOLD가 CPU 환경에서 추천 정밀도·회수·수동 작업량에 미치는 효과를 분리한다.

**구현 내용**
- `scripts/mapping_research_*.py`와 `evaluate_mapping_research.py`에 문서/분할·값 프로파일·업무 신호·지도학습·보정·Valentine·재고 관계·전역 배정·이력·임베딩/LLM의 독립 평가를 추가했다. Upstage용 정답 제거 입력, 캐시/비용 및 응답 검증을 마련했다.
- 기존 48·70건과 운영 매핑·검증·승인 경로를 보존했다. 모델과 원시 결과는 Git 제외 폴더에 보관했다.

**검증 결과**
- 표준 입력 타입 5종의 연구용 합성 Train 8,539열·Calibration 703열·Final 1,132열을 고정했다. 130문서 최종에서 LightGBM 474 정답·18 오추천·정밀도 96.34%, 타 방법과 비교는 보고서에 기록했다.
- 기존 RapidFuzz 회귀 48·70건 지표 재현. 전체 비DB **1,252 passed / 0 failed / 68 skipped**. 변경 15개 파일 보안 검사 탐지 0건. 공급사 API 호출·결제·DB 작업은 미실행이다.

**기술적 결정**
- 보정셋의 정밀도와 회수 기준으로 로컬 LightGBM 전체 후보 평가를 유력한 shadow 후보로 선정했다. 신규 최종셋에서 Top-1/3 목표에는 미달했고 전역 할당이나 Reranker를 기본값으로 제안할 개선 근거는 없었다.

**남은 문제**
- 독립 회사 양식과 복합 변환 표에서 재검증한다. BGE/Qwen 전체 문맥과 원본 encoder 재학습을 이어갈 경우 캐시와 고정 split을 사용한다. Upstage는 사용 및 예산 승인 후 같은 채점기를 실행한다.

**관련 자료**
- [종합 벤치마크·재현 명령](MAPPING_COMPREHENSIVE_RESEARCH_20261124.md) · [선행 연구](MAPPING_RESEARCH_LITERATURE_20261124.md).

### 2026-11-24 — 제조업 매핑 Phase 2와 Upstage 문서 분석

**Git**
- 시작 Commit [`61cf597`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/61cf597608839b1f8754f7ccbf9266f43b9a4c44), 브랜치 `main`.
- 완료 Commit은 `git log main -1 --format=%H --fixed-strings --grep='research: measure Upstage mapping and document intelligence'`로 확인한다.

**작업 목적**
- 유료 텍스트·문서 모델이 추천·파싱·반복 행 검증에 미치는 효과를 소규모 실제 요청으로 확인하고 별도 합성 양식에서 로컬 매퍼를 재검증한다.

**구현 내용**
- `scripts/mapping_research_*.py`에 텍스트·문서 공용 사용량 원장, 외부 합성 패널 고정, 최초·재사용 응답 검증, 원본 좌표 연결, 독립 로컬 품질 검증과 E5 가중치 학습을 추가했다.
- 확인된 합성 문서만 공급사에 전송했다. 실제 기업 문서, 키 파일, 운영 앱·DB·승인 게이트, 팀원 모듈에 변경은 없었다.

**검증 결과**
- Upstage HTTP 94회, 응답 수신 92회, HTTP 400 2회. 정가·VAT 적용과 실패 예약을 합쳐 USD 1.12965941. Pro 20정답·1오추천/47열, Classify 10/12, Extract Enhanced 209/210값을 기록했다.
- 독립 합성 100문서의 정확 일치 280정답·0오추천. BGE/Qwen 전체 문맥·전용 Reranker와 E5 768개 원본 가중치 학습을 검증했다. 기존 48·70건 RapidFuzz 회귀 결과를 재현했다. 전체 비DB 1,259 통과·68 건너뜀, OpenAPI·JSON Schema 동기화 통과.

**기술적 결정**
- Excel은 원본 범위와 셀 값을 검증하고 문서 모델은 표 위치 후보와 PDF 추출에 제한한다. API 응답과 원본 Excel의 값이 다르면 Excel을 우선한다. 모델 응답만으로 저장이나 승인을 진행하지 않는다.

**남은 문제**
- 130문서 전체 유료 평가의 외부 전송 범위가 자동 검토에서 보류됐다. 고객 양식, 숨김 행, 날짜·단위 보존, 복합 문서 분할과 누락 필드를 추가 검증한다.

**관련 자료**
- [Phase 2 모델·비용 비교](MAPPING_UPSTAGE_AND_FINAL_COMPARISON_20261124.md) · [Document Intelligence 검증](MAPPING_UPSTAGE_DOCUMENT_INTELLIGENCE_20261124.md).

### 2026-11-24 — Phase 3 전체 규모 Upstage 실측과 매핑 아키텍처 선정

**Git**
- 시작 Commit [`24cf70a`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/24cf70a802613ec3be7c7d3fcfbdd484ea582eb8), 브랜치 `main`.
- 완료 Commit은 `git log main -1 --format=%H --fixed-strings --grep='research: evaluate full Upstage mapping architecture'`로 확인한다.

**작업 목적**
- 명시 승인된 두 합성 평가셋에서 원격 모델·HOLD 혼합 방식의 성능을 확인하고 문서 파싱과 원본 값 검증의 경계를 정한다.

**구현 내용**
- `scripts/mapping_research_phase3.py`에 고정 분리와 보정 정책, 응답 종료·ID·필드 충돌 진단, 안전한 열 단위 결과 채택과 공용 원장 집계를 추가했다.
- `scripts/mapping_research_phase3_documents.py`에 Git 검증 합성 문서 패널, 원본 XLSX 범위·셀 연결, Parse·Classify·OCR·Extract 비교를 추가했다. 운영 앱·팀원 모듈·DB·승인 경로는 그대로다.

**검증 결과**
- Final 130문서와 Confirmatory 100문서의 핵심 Solar 방식 모두 평가. 누적 HTTP 2,089회, 정산·예약 USD 9.90682308/10. 실제 원본 Extract Enhanced는 시간 초과로 결과가 미검증이다.
- 전체 비DB 1,264 통과·68 건너뜀, 기존 OpenAPI·JSON Schema 동기화 및 변경 보안 검사 통과.

**기술적 결정**
- 원본 파서·Exact/RapidFuzz를 기본으로 유지한다. Solar는 기존 후보를 보전하는 HOLD 검토에 제한하고 Parse는 XLSX 영역 후보에 쓴다. 순수 모델 점수로 저장·승인하지 않는다.

**남은 문제**
- 독립 기업 문서에서의 검토 정확도, 장문·반복 행 Extract 응답, 페이지 계량과 원본 날짜·코드·값 보존을 확인한다. 신규 기업 자료를 전송하기 전에 별도 승인과 처리 계약을 확인한다.

**관련 자료**
- [Phase 3 원격·로컬·문서 구조 비교와 공용 비용](MAPPING_FINAL_ARCHITECTURE_EVALUATION_20261124.md).

### 2026-11-24 — Phase 4 Upstage 백엔드 연동 기반

**Git**
- 시작 Commit [`84de5b0`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/84de5b06293e468b109a4f6f241d3142f86175a5), 브랜치 `main`.
- 완료 Commit은 `git log main -1 --format=%H --fixed-strings --grep='feat: add opt-in Upstage ingestion review foundation'`으로 확인한다.

**작업 목적**
- 기존 추천과 승인 절차를 유지하면서 모델·프롬프트·검토 전략을 독립적으로 바꿀 수 있는 Upstage 연동 기반을 마련한다.

**구현 내용**
- `backend/app/integrations/upstage.py`에 Solar Chat·Embedding·Parse·Extract·Classify·OCR과 통합 오류·비용 예약 인터페이스를 추가했다.
- `backend/app/ingest/ai_mapping.py`, `ai_documents.py`에 검토 5개 전략, XLSX 위치 후보와 원본 대조, 반복 행 검증을 추가했다.
- 독립 API와 OpenAPI·JSON Schema·화면 인계, 연구 스크립트와 서버의 공통 검증, 캐시 오프라인 재생 도구를 추가했다.

**검증 결과**
- Windows 보조 PC 전체 비DB **1,313 passed / 68 skipped**. 계약 동기화와 RapidFuzz 48·70건 회귀 통과.
- 기존 합성 캐시 230개 재생. Phase 3 정답·오추천·HOLD 일치. 백엔드 보호 정책 적용 결과는 상세 보고서에 기록했다. Upstage 실요청 0건, 연구 원장 SHA와 누적 USD 9.90682308 유지. DB·Docker 미실행.

**기술적 결정**
- 기본 전략은 로컬 후보가 없는 열만 검토한다. 키 외에도 서버·기능·요청 동의, 데이터셋별 합성 SHA, 비용 예약이 필요하다. Parse가 반환한 위치는 사용자 범위 확인에 사용하고 셀 값은 원본에서 읽는다.

**남은 문제**
- 배포 인증·요청 한도·비용 계량을 연결하고 실제 전송은 별도 합성 자료·비용 승인 후 검증한다. 기본 HOLD 전략과 버전별 프롬프트 성능, 웹 UI 연결은 후속이다.

**관련 자료**
- [Upstage 백엔드 연동·검증 및 화면 인계](UPSTAGE_BACKEND_INTEGRATION_20261124.md) · [Phase 3 평가](MAPPING_FINAL_ARCHITECTURE_EVALUATION_20261124.md).

### 2026-11-24 — Phase 5 제조업 매핑 오류 분석과 오프라인 판별

**Git**
- 시작 Commit [`24d3993`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/24d3993c18ee91bd256417fd9a638a29b3189786), 브랜치 `main`.
- 완료 Commit은 `git log main -1 --format=%H --fixed-strings --grep='research: optimize selective manufacturing column matching offline'`으로 확인한다.

**작업 목적**
- 기존 정답과 오추천이 어떤 조건에서 보류되는지 확인하고 원본을 보전하는 고정밀 연구 정책을 개발한다.

**구현 내용**
- `scripts/evaluate_mapping_phase5.py`와 `scripts/mapping_phase5_*.py`에서 기존 응답 재생·비용 대조, 버전별 셀 근거·업무 개념과 예시 검색, 캐시 합의·로컬 충돌 비교, 신규 데이터 및 정책 SHA 고정, XLSX 범위·확인 이력 실험을 수행했다.
- 운영 추천·계약이나 타 팀 담당 모듈에는 연구 정책을 적용하지 않았다.

**검증 결과**
- 신규 홀드아웃 180문서에서 기존 364정답·113오추천 대비 557정답·6오추천. 정확 추천율 53.30%, 정밀도 98.93%, 전체 오추천 0.39%, HOLD 정답 거절 100%였다.
- 비DB 1,333건 통과·68건 건너뜀. RapidFuzz 48·70건, Phase 3 캐시, OpenAPI·JSON Schema 일치. 추가 Upstage 비용 0, DB·Docker 미실행.

**기술적 결정**
- 보정 데이터의 정밀도·오추천·HOLD 요건을 충족하는 로컬 BM25 2개 예시 조합을 고정했다. 현 등록 형식에서 변환이 필요한 값은 후보 정확도 개선을 위해 강제 허용하지 않았다.

**남은 문제**
- 정확 추천율 목표 미달과 재고 역할 혼동을 개선할 독립 반례가 필요하다. 공급사 CSV 근거에 따른 예약 정산과 별도 신규 합성 전송 승인 후 DSPy·신규 LM 검증을 진행한다.

**관련 자료**
- [고정밀 판별 연구 보고서](MAPPING_ACCURACY_OPTIMIZATION_20261124.md).

### 2026-11-24 — Phase 6 최신 스키마 매칭 연구의 오프라인 비교

**Git**
- 시작 Commit [`cf4603d`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/cf4603d6b7ebb707f8d32d13d7e2798c9468e5f4), 브랜치 `main`.
- 완료 Commit은 `git log main -1 --format=%H --fixed-strings --grep='research: benchmark paper-inspired schema matching offline'`으로 확인한다.

**작업 목적**
- 논문의 판별·문맥·후보 순위·위험 보정 기법을 같은 제조업 평가에서 비교하고 정밀도와 추천 범위를 동시에 개선하는 조건을 찾는다.

**구현 내용**
- `scripts/mapping_phase6_*.py`에 독립 합성 분리, 형식·업무 증거 기반 판별과 후보 순위, 위험 보정, 요청·응답 구조를 추가했다.
- `scripts/evaluate_mapping_phase6.py`에 SHA 동결 평가와 기존 Solar 재생, `scripts/audit_mapping_phase6.py`에 공통 임곗값 소거 실험을 구현했다. 운영 앱·팀원 모듈 및 승인 경로 변경은 없다.

**검증 결과**
- 같은 신규 200문서에서 Phase 5 대비 341→510정답, 68→27오추천. 정확 추천율 43.40%, 정밀도 94.97%, HOLD 정답 거절 98.40%. 기존 180문서 회귀에서는 557→603정답, 6→0오추천을 확인했다.
- 비DB 1,342 통과·68 건너뜀. RapidFuzz 48·70건, Phase 3 캐시 회귀, OpenAPI·JSON Schema 및 변경 파일 보안 검사 통과. 신규 API·DB·Docker 미실행.

**기술적 결정**
- Selection에서 동결한 정책을 별도 Holdout에 적용했다. 초기 후보는 형식·업무 증거와 절대 신뢰도, 제한적 후보 확장이다. 공동 비교와 역할군 단계의 독립 이득은 작았고 자동 별칭은 정답과 오류를 함께 늘렸다. 운영 교체는 보류했다.

**남은 문제**
- 신뢰도 보류 376열, 검색 누락 138열, BOM 손실 비율/자재 소요량 오추천 18건을 개선한다. 비용 예약의 증빙과 새 합성 전송 승인을 얻은 뒤 실제 Solar·GEPA·MIPROv2와 신규 계약 영향률을 검증한다.

**관련 자료**
- [논문 기반 알고리즘 비교와 재현](MAPPING_RESEARCH_PAPER_BENCHMARK_20261124.md) · [Phase 5 오프라인 기준](MAPPING_ACCURACY_OPTIMIZATION_20261124.md) · [Phase 3 캐시의 원 실측](MAPPING_FINAL_ARCHITECTURE_EVALUATION_20261124.md).

### 2026-11-24 — Phase 7 논문 기반 실제 LLM 비교

**Git**
- 시작 Commit [`df06bf0`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/df06bf01c94738196abc11c649af663fbdeb8871), 브랜치 `main`.
- 완료 Commit은 `git log main -1 --format=%H --fixed-strings --grep='research: compare local LLM schema matching and prepare metered Solar runs'`으로 확인한다.

**작업 목적**
- 후보 검색, 개별 판정, 문맥과 순서 정제의 기여도를 실제 LLM에서 비교하고 Solar 실측을 위한 전송과 비용 경계를 정한다.

**구현 내용**
- `scripts/mapping_phase7_*.py`에 새 양식군 생성, 독립 후보 생성·Typed 판정·증거 패킹·정제·순열 합의, 공식 옵티마이저와 공용 비용 경로용 어댑터를 추가했다.
- `scripts/evaluate_mapping_phase7.py`에서 로컬 LLM·동결 평가, 승인 계획과 고정 요청 해시·공용 비용 원장 검사를 지원한다.

**검증 결과**
- Qwen Pointwise 새 양식 6문서에서 3정답·3오추천, Phase 6은 5정답·2오추천이었다. 60문서 기준선과 기존 Phase 6의 200문서 회귀를 검증했다.
- 비DB 1,350 통과·68 건너뜀. RapidFuzz 48·70건, 기존 Solar 230문서 캐시, OpenAPI와 JSON Schema, 변경 파일 보안 검사를 확인했다. DB·Docker 미실행.

**기술적 결정**
- 현 운영 추천과 승인 경로를 유지한다. Solar 초기 요청은 BOM·재고 각 1개 합성 문서만 대상으로 본문과 비용 상한을 동결한다.

**남은 문제**
- 최대 USD 0.059609 스모크를 위한 합성 전송 및 실행비 승인. 최소 20문서 확대 및 공식 유료 옵티마이저 비교에는 공급사 예약 대조나 추가 비용 승인이 필요하다.

**관련 자료**
- [Phase 7 연구, 비교 결과 및 재현](MAPPING_LLM_PAPER_OPTIMIZATION_20261124.md).

### 2026-11-24 — Phase 8 고정 합성 입력 Solar 실측

**Git**
- 시작 Commit [`45de512`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/45de512b4a25395f605947c18c9c950ef9f085a8), 브랜치 `main`.
- 완료 Commit은 `git log main -1 --format=%H --fixed-strings --grep='research: record Phase 8 Solar mapping smoke results'`로 확인한다.

**작업 목적**
- 같은 합성 BOM·재고에서 Mini 4, Pro 4, Mini 4.5 Preview와 로컬 기준선의 정확도·계약·비용·지연을 비교한다.

**구현 내용**
- 기존 SHA 고정 연구 실행기를 사용하고 공용 원장·응답 캐시에 결과를 추가했다. 운영 코드, DB와 Docker에는 변경을 가하지 않았다.
- [실측 보고서](MAPPING_SOLAR_PHASE8_20261124.md)에 15개 조건 결과, 원장 대조, Matchmaker·JevNexus·ConStruM·Magneto·GEPA·MIPROv2 확대 계획을 기록했다.

**검증 결과**
- 신규 요청 30/30 응답, 재사용·공급사 실패 0건. Mini 4·Pro 4 직접 방식과 Phase 5·6 동결 정책 모두 21정답·0오추천·4HOLD. Solar의 다른 조합은 정답 17~20개였으며 일부 중복 대상이 계약 검증에서 보류됐다.
- 같은 두 문서에서 Qwen은 루프백 CPU로 12회 응답을 받았다. JevNexus Typed·Magneto Pointwise가 각각 18정답·0오추천·7HOLD였다.
- 최대 예약 USD 0.05960900, 이번 사용량 기준 계산 USD 0.01385329, 누적 계산·예약 USD 9.92067637, 잔액 USD 0.07932363. 새 캐시 30건의 본문 SHA와 원장 이력을 확인했다.
- 메인 Windows PC Python 3.11에서 비DB 1,350 통과·68 건너뜀. DB·Docker 검증은 이번 연구에서 실행하지 않았다.

**기술적 결정**
- Mini 4 직접 방식을 다음 온라인 대조군으로 삼는다. Phase 6 확정 제안을 잠근 경로에서 HOLD 복원과 새 오추천의 순변화를 측정한다.

**남은 문제**
- 독립 양식에서 확대 계획의 요청 SHA·비용·예시 범위를 다시 승인받는다. GEPA·MIPROv2는 로컬 컴파일부터 진행하고 공급사 정산으로 미확정 예약과 할인을 대조한다.

**관련 자료**
- [Phase 8 실측 및 확대 계획](MAPPING_SOLAR_PHASE8_20261124.md) · [Phase 7 승인 계획](MAPPING_LLM_PAPER_OPTIMIZATION_20261124.md).

### 2026-11-24 — Phase 9 합성 평가셋과 Solar 기준선 승인 계획

**Git**
- 시작 Commit [`5dec94b`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/5dec94b2232550dfcb1346bb2f5ece225d643e9f), 브랜치 `main`.
- 완료 Commit은 `git log main -1 --format=%H --fixed-strings --grep='research: freeze Phase 9 Solar evaluation and approval plan'`으로 확인한다.

**작업 목적**
- Phase 8의 쉬운 두 문서에 이어 후보 누락, 역할 혼동과 과다 HOLD를 신규 합성 양식에서 측정한다.

**구현 내용**
- 합성 Selection 50·Risk 50·Holdout 200을 양식군별 분리했다. Selection의 직접 매핑·로컬 검증·HOLD 복원·독립 검증을 공통 러너에 배치했다.
- Phase 9의 확대 한도 USD 20을 기존 공용 원장에만 허용한다. 신규 전송은 별도의 정확한 요청 SHA와 최대 예약액을 요구한다. 양방향·전역 유일성·독립 검증·선택적 모델 경로의 오프라인 비교 코드를 추가했다.

**검증 결과**
- 같은 신규 Selection에서 Exact/RapidFuzz 66정답·0오추천, Phase 5 135·2, Phase 6 147·0. Phase 6 직접 매핑 정확 추천율 45.09%였다. 150개 요청의 해시와 필드를 오프라인 검증했다.
- 비DB 1,359 통과·68 건너뜀. 기존 Solar 캐시 230문서 재생과 공식 옵티마이저 대역 8개 비교를 통과했다. 신규 Solar 유료 호출 0건. 이전 계산·예약 USD 9.92067637과 공용 원장 지문을 확인했다.

**기술적 결정 및 남은 문제**
- 월초 전체 날짜는 기존 등록기가 허용하므로 변환 필요 사례를 월중 대표일로 수정해 요청과 데이터 SHA를 다시 고정했다.
- Phase 9-A는 신규 합성 Selection 50문서 전송·USD 0.27052850 상한 승인이 필요하다. B~E의 실제 비교, 공식 옵티마이저와 최종 홀드아웃 평가는 별도 범위로 남아 있다.

**관련 자료**
- [Phase 9 계획·기준선·연구 출처](MAPPING_SOLAR_ADVANCED_OPTIMIZATION_20261124.md).

### 2026-11-24 — 생산계획 개발 PostgreSQL 읽기 전용 검증과 C02 설계

**Git**
- 시작 Commit [`91927a0`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/91927a0d568962526c896de518e4d3a01cd7b0ec), 브랜치 `main`.
- 완료 Commit은 `git log main -1 --format=%H --fixed-strings --grep='verify: validate production planning on read-only PostgreSQL'`로 확인한다.

**작업 목적**
- 공식 3개월 실DB Preview를 검증하고 실제 계획 저장·부모 What-if와 승인 입고 reader의 후속 범위를 구체화한다.

**구현 내용**
- 읽기 전용 검증 실행기의 함수 이름 충돌을 해결했다. 연결 대상과 계획 이력 불변을 검사하고, 증거에 입력·계산 지문과 전체 결과를 보존한다.
- 전용 회귀 DB 단일 테스트에 SAW1 80시간, BASE/WHAT_IF 지문·재사용·재조회, 타 데이터셋 부모와 승인 차단, SQL 오류 후 원자적 롤백 검증을 추가했다.

**검증 결과**
- PostgreSQL 16.6, `chungpamo` revision `0009`에서 진단과 Preview 200, 계산 `OK`, `persisted=false`. 읽기 전용 검사 7개를 통과했다. 개발 DB 60개 테이블·735개 객체·660개 정의 지문 및 계획 이력 0건 일치.
- 생산 합계는 기준형 93,481, 안정형 96,583, 비용절감형 88,225 EA로 공식 기준과 일치했다. 승인 입고 미연결로 각 후보의 신규 발주 필요 건수는 18→19였다. SQL 입력의 분리 What-if 계산으로 안정형 결품 3,612→1,437 EA를 확인했다.
- 비DB pytest 1,359 통과·68 건너뜀. 회귀 DB는 sentinel·revision·격리와 비어 있는 업무 테이블을 읽기 전용으로 확인했다. 실제 쓰기, 회귀 초기화, C02 migration 생성·적용과 Upstage 호출은 미실행이다.

**기술적 결정 및 남은 문제**
- P1은 신규 실행 승인을 받은 뒤 지정 테스트 한 건으로 검증한다. C02는 기존 승인 게이트와 데이터셋 격리를 재사용하고 `null` 공급 미연결과 확인된 빈 공급을 구분한다. migration 작성·적용 및 합성 입고 쓰기의 승인 범위를 별도로 관리한다.

**관련 자료**
- [실제 개발 DB 결과, 회귀 정리 범위와 C02 설계](PLANNING_POSTGRESQL_INTEGRATION_VERIFICATION_20261124.md).

### 2026-11-24 — 실제 계획 저장·부모 What-if 검증 및 C02 승인 입고 구현

**Git**
- 시작 Commit [`c4cb3c5`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/c4cb3c519e4dc205f2e74f1f2196b0fbd91a75f4), 브랜치 `main`.
- 완료 Commit은 `git log main -1 --format=%H --fixed-strings --grep='feat: integrate approved scheduled receipt revisions'`으로 확인한다.

**작업 목적**
- 실DB에서 공식 3개월 계산의 저장·조회·부모 What-if를 검증하고 C02 승인 공급을 기존 배치 체계에 연결한다.

**구현 내용**
- `scheduled_receipt` 배치에서 발주·행·개정, 수량·자재·단위·효력일, 원본 위치·지문을 검증하고 기존 승인 거래에서 이력을 추가한다. `0010`은 데이터셋별 원장, 승인 행 수 및 불변 트리거를 추가한다.
- SQL reader가 같은 읽기 트랜잭션으로 최신 유효 승인 개정만 조회한다. `null`과 `[]`를 구분하고 부모 What-if에서 승인 스냅샷을 유지한다.
- OpenAPI/Schema와 화면 인계를 동기화했다. 공통 ingest entity enum의 선언을 하나로 맞춰 import 순서에 따라 스냅샷 순서가 바뀌던 문제를 수정했다.

**검증 결과**
- P1 실DB 1통과·0실패·0건너뜀. 안정형 결품 3,612→1,437 EA, 생산량 96,583→97,791 EA. 28개씩 정리 후 업무 행 0, 개발 DB 지문 일치.
- P2 비DB 실제 엔진에서 MR-N3 가용량 82,100→92,100 kg과 세 후보의 1월 신규 발주 필요량 0, 승인 입고 변동·취소와 부모 보존을 확인했다. 전체 비DB 1,371 통과·69 건너뜀, 현 개발 0009 읽기 전용 7개 통과. 개발·회귀 DB의 0010 적용과 실제 합성 입고 등록은 미실행이다.

**기술적 결정 및 남은 문제**
- 취소·완료 후 재개나 사후 정정은 기존 개정으로 처리하지 않는다. 실제 0010 적용은 별도 승인하고 회귀 DB의 CHUNGPAMO-2027 29개 테이블에 한정해 정리한다. Upstage 호출은 없었다.

**관련 자료**
- [실제 P1 시험과 다음 C02 승인 범위](PLANNING_POSTGRESQL_INTEGRATION_VERIFICATION_20261124.md).

### 2026-11-24 — 승인 입고 회귀 0010 검증과 CSV 승인 오류 수정

**Git**
- 시작 Commit [`8ccff79`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/8ccff7928e4b03466c254c6bf4ba548c62dc6b05), 브랜치 `main`.
- 완료 Commit은 `git log main -1 --format=%H --fixed-strings --grep='fix: preserve CSV receipt source provenance on approval'`로 확인한다.

**작업 목적과 구현**
- 승인된 1회 범위에서 회귀 PostgreSQL의 C02 migration과 기존 배치 승인 경로를 검증했다.
- CSV 파서의 빈 시트명이 원장 INSERT로 전달되는 오류를 확인했다. 원장에는 `CSV` 출처 표시를 쓰고 원본 위치·행 지문과 XLSX 시트명은 유지한다. 비DB 회귀와 지정 실DB 노드에 출처, 기간, What-if 및 무결성 검사를 보강했다.

**검증 결과**
- `0009→0010` 성공. 두 스키마의 허용 DDL 변경과 기존 행·정의 보존을 확인했다. 지정 실DB 1회는 공식 입고 등록 201, 재검증 200, 승인 전 빈 공급까지 통과한 뒤 승인 500에서 실패했다. 테스트 0통과·1실패·0건너뜀.
- 승인된 CHUNGPAMO-2027 29개 테이블 정리 후 회귀 업무 행 0·시드 보존. 개발 `0009`의 60개 테이블·735개 객체·660개 추가 정의와 주요 이력이 일치했다. AI 매핑 Phase 9-A는 보류 상태이며 비용 원장은 일치했다.
- 수정 후 전체 비DB 1,373통과·0실패·69건너뜀. 입고와 OpenAPI/Schema 집중 검사 33통과·0실패·1건너뜀.
- 변경 파일 보안 검사 신규 탐지 0건. 저장소 전체 검사에는 기존 XLSX 200건과 전화번호 형식 3건의 휴리스틱 탐지가 남아 있다.

**남은 문제**
- 김대영이 동일 회귀 DB `0010`에서 지정 테스트 1회를 다시 승인받아 실제 입고 승인·92,100 kg 반영·부모 What-if·무결성 후반부를 검증한다. 개발 DB 적용·합성 PO 등록은 이후 별도 승인이다.

**관련 자료**
- [P3 실제 결과와 P4 준비](PLANNING_POSTGRESQL_INTEGRATION_VERIFICATION_20261124.md#p3--회귀-postgresql-0010-적용과-c02-승인-결함-확인).

### 2026-11-25 — 프론트엔드 통합 검증 후 백엔드 계약 후속

**Git**
- 시작 Commit [`a4e2396`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/a4e2396c0250c537902bc89a25aa760ae2b2642d), 브랜치 `main`.
- 완료 Commit 조회: `git log main -1 --format=%H --fixed-strings --grep='fix: bind batch approval to source and document degraded health'`.

**작업 목적**
- 중복 업로드와 승인 대상을 원본으로 식별하고, 재검증 설정 보존·Health 상태·계획 요청 및 C02 화면 인계를 명확히 한다.

**구현 내용**
- `backend/app/batches/service.py`와 배치 API에 같은 데이터셋·유형·SHA의 중복 상세 및 선택형 승인 SHA 검증을 추가했다. 경합 조회는 쓰기 롤백 후 수행한다.
- 재검증에서 `sheet`·`default_unit`의 생략과 `null`을 구분했다. `/health` 200·503 스키마, OpenAPI와 중복 예시를 갱신했다.

**검증 결과**
- 메모리 저장소에서 동일 이름·다른 원본의 승인 차단, 경합 후 같은 데이터셋 조회, 기존 digest·버전 검사, 누락·명시적 `null`을 확인했다.
- DB 장애 응답 503, 단일 월 Preview·저장 기본값 차이와 부모 기간·기준일 충돌을 비DB 테스트로 검증했다. PostgreSQL·Docker·외부 API는 미실행.
- 보조 PC 전체 비DB 1,384 통과·69 건너뜀. OpenAPI·응답 예시·JSON Schema 계약 검사 12건 통과.
- 커밋 전 전체 비DB 재실행에서 1,384 통과·69 건너뜀. 변경 대상 17개 파일의 보안 검사에서 발견 0건.

**기술적 결정**
- 기존 클라이언트의 승인 본문은 호환된다. 새 화면의 선택 파일 기반 승인에는 SHA를 보내도록 인계한다. 계획 검증 규칙은 유지하고 명시적 기간과 저장된 부모 범위 사용을 문서화했다.

**남은 문제**
- 나미님 담당 화면에서 원본 SHA, 계획 기간, 상태 오류를 연결한다. 김대영은 C02 읽기 전용 조회 설계의 구현과 별도 승인 후 0010 실DB 재검증을 진행한다.

**관련 자료**
- [프론트엔드 후속 계약·C02 조회 설계](FRONTEND_BACKEND_CONTRACT_FOLLOWUP_20261125.md).

### 2026-11-25 — C02 승인 예정 입고 읽기 전용 API

**Git**
- 시작 Commit [`7ed160f`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/7ed160fe19b11774fffe76f666e529798a44d2a6), 브랜치 `main`.
- 완료 Commit 조회: `git log main -1 --format=%H --fixed-strings --grep='feat: expose approved scheduled receipt ledger'`.

**작업 목적**
- 데이터셋별 승인 입고의 기준일 스냅샷·상태·잔량·원본 근거를 화면에서 조회할 수 있게 한다.

**구현 내용**
- `backend/app/api/scheduled_receipts.py`, `backend/app/batches/receipt_reader.py`와 공개 DTO를 추가했다. 계획 reader와 승인·효력일 SQL을 공유하고, 최신 개정 선택 뒤 발주·자재·상태 필터를 적용한다.
- 저장 상태와 표시 상태를 구분하고 정밀한 수량 문자열, 배치·시트·행 SHA 출처와 안정적인 페이지를 제공한다. OpenAPI·JSON Schema·합성 응답 예시 3개를 갱신했다.

**검증 결과**
- 2026-11-25 보조 PC에서 집중 검사 43건 통과·1건 건너뜀, 전체 비DB 1,404건 통과·69건 건너뜀. 기준일·개정·출처·데이터셋·빈 원장/미연결·오류 응답과 생성 계약을 검증했다.
- 이번 변경 22개 파일 보안 검사에서 발견 0건. 기존 로컬 구현 계획의 SHA를 작업 전후 대조했다.
- 0010 PostgreSQL 테스트에 실제 GET 검증을 추가했다. Docker·실DB·migration·외부 AI 호출은 미실행.
- 커밋 전 최종 재검증에서 전체 비DB 1,404건 통과·69건 건너뜀, 배치 승인·계획·C02 및 계약 집중 검사 192건 통과·1건 건너뜀. 구현 계획을 포함한 커밋 대상 23개 파일 보안 검사에서 발견 0건.

**기술적 결정**
- 스코프가 고정된 읽기 전용 `REPEATABLE READ`에서 건수와 목록을 조회한다. 0009 원장 미연결과 0010 정상 빈 원장을 구분한다. 계획 실행과 What-if에는 기존 공급·부모 스냅샷 규칙을 적용한다.

**남은 문제**
- 메인 PC에서 0009 조회의 읽기 전용 검증과, 별도 승인 후 0010 지정 회귀 테스트를 수행한다. 나미님에게 `source_state` 분기와 조건 변경 시 첫 페이지 조회를 인계한다.

**관련 자료**
- [조회 계약·예시](FRONTEND_BACKEND_CONTRACT_FOLLOWUP_20261125.md#c02-승인-입고-원장-읽기-api-설계) · [메인 PC 실DB 절차](PLANNING_POSTGRESQL_INTEGRATION_VERIFICATION_20261124.md#c02-읽기-api--메인-pc-실db-검증).

### 2026-11-25 — 새 프런트 통합 검증 후속: 원본 SHA 승인·계획 기간·입력 보조·예정 입고 연결

**Git**
- 시작 Commit: `d62bd84`
- 완료 Commit: `git log main -1 --format=%H --fixed-strings --grep='프런트: 통합 검증 후속(원본 SHA 승인·계획 기간·입력 보조·예정 입고)'`
- 브랜치: `main`

**작업 목적**
- 김대영의 새 프런트 통합 검증에서 나온 우선 수정 2건, 기존 기능 복구 7건, 추가 연동 중 예정 입고 2건을 `frontend/`에 반영한다.

**구현 내용**
- 우선 수정: `pages/IngestPage.tsx`가 기존 배치를 파일 이름으로 찾던 것을 원본 SHA-256(`services/api.ts`의 `sha256Hex`) 비교로 바꿨다. 409 `DUPLICATE_UPLOAD`는 `details.batch_id`를 다시 읽어 SHA·유형이 같을 때만 연결하고, 승인에는 고른 파일의 `expected_source_sha256`을 보낸다. `pages/PlanPage.tsx`는 계획 기간 선택(예측이 덮는 달까지)을 추가하고 모든 계획 요청에 `horizon_months`를 넣는다.
- 복구: 등록 전 `XlsxRangePicker`·`IngestAssistPanel`, 판매 원장 변환 `SalesTransformPanel`을 새 화면에 연결(`styles/theme.css`의 `.legacy` 범위 스타일). 재검증은 열 지정만 보내 서버가 시트·단위를 유지한다. 계획 미리보기(`POST /plans`), What-if 저장(`POST /plan-executions`, 부모 `input_snapshot.command` 복사), 기록의 계획 실행 상세 `pages/PlanRecord.tsx`(기간·부모·바꾼 조건·승인 자료·적용 입고·검토 이력, REVIEW/REJECT 기록, APPROVE 501 안내). `/health` 503 본문을 읽어 DB 불가와 서버 연결 실패를 구분하고 `DB_UNAVAILABLE`·`PERSISTENCE_DISABLED`·`BATCH_SOURCE_MISMATCH` 문구를 추가했다.
- 추가 연동: `Entity`에 `scheduled_receipt`를 추가하고 자료 넣기에 선택 줄 "예정 입고"(등록·승인·`GET /scheduled-receipts` 조회)를, 계획 화면에 발주별 입고 수량 What-if(`receipt_qty.<receipt_key>`)를 넣었다.

**검증 결과**
- 2026-11-25, 정마나미 PC. `tsc --noEmit` 통과, `vite build` 통과.
- 사용자 결정으로 이 PC의 로컬 테스트 PostgreSQL(127.0.0.1:55433, 0010)과 실제 백엔드에 Edge(Playwright)로 확인. `CHUNGPAMO-INGEST-T1`: 이름만 같고 내용이 다른 `01_products.csv`는 "등록 전"으로 남고 별도 배치로 등록됨(확인 뒤 반려), 내용까지 같은 파일은 기존 승인 배치에 연결됨. `CHUNGPAMO-RANGE-T3`: 시트 목록·범위 격자, 열 후보 HOLD 표시, 판매 원장 변환 패널·이력 표시. `CHUNGPAMO-2027-LIVE`: 예정 입고 1건 등록→승인(요청 본문에 `expected_source_sha256` 확인)→조회, BASE Preview·저장과 What-if Preview·저장 요청 본문의 `horizon_months: 3` 확인, `receipt_qty.PO-2701-001=0` What-if 저장 201, 기록 상세에서 승인 자료 10건·검토 기록·APPROVE 501 안내 확인. `CHUNGPAMO-2027-RUN`에는 API로 BASE 계획 1건을 저장했다.
- 미실행: DB를 끈 상태의 503 화면, 판매 원장 변환의 저장까지의 재실행, 백엔드 pytest, 메인 PC 실DB.

**기술적 결정**
- 이전 입력 보조 컴포넌트를 다시 쓰지 않고 그대로 연결하고 스타일만 `.legacy` 범위로 맞췄다. 일반 등록(`/batches`)은 표 범위를 받지 않으므로 범위를 적용한 상태에서는 등록을 막는다(이전 화면과 같은 동작).
- 예정 입고는 예측·계획의 필수 자료가 아니므로 "자료 모두 준비됨" 계산에서 제외했다. 분류기가 이 유형을 모르므로 파일 이름에 입고·발주가 있을 때만 그 줄을 권하고 사람이 확인한다.

**남은 문제**
- AI 컬럼 매핑 추천(`/ingest/ai-mapping-review`, `/ingest/ai-document-analysis`) 화면 연동은 하지 않았다.
- 김대영 인계: `scripts`의 `backend.ps1`처럼 `backend/`에서 uvicorn을 띄우면 `contracts.mapping_review`를 찾지 못해 기동에 실패한다(editable 설치가 `contracts.interfaces*`만 포함). 이 PC에서는 저장소 루트를 `sys.path`에 넣어 띄웠다.
- 자료 넣기 오른쪽 칸이 좁아 열 후보 표가 빽빽하다. 로컬 테스트 DB에 확인용 배치·계획이 남아 있다.

**관련 자료**
- [프론트엔드 통합 후속 계약](FRONTEND_BACKEND_CONTRACT_FOLLOWUP_20261125.md) · [계획 v0.4 인계](PLANNING_CONTRACT_V04_HANDOFF.md)

### 2026-11-25 — 메인 PC 백엔드 재개와 승인 입고 읽기 전용 사전검증

**Git**
- 기준 [`27f605d`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/27f605d3676a4cf8de5f645dac30d7836a744938). 시작 시점 로컬 `main`과 fetch한 `origin/main` 일치, Git 미커밋 파일 0개. 사전검증 기록은 로컬 문서로 남긴다.

**검증 결과**
- `127.0.0.1:55433`의 전용 Docker 컨테이너 `chungpamo-monorepo-db`, 볼륨 `chungpamo-monorepo-pgdata`, 네트워크와 PostgreSQL 16.6 확인. 개발 DB `chungpamo`는 `0009`, 회귀 `chungpamo_regression`은 `0010`이다. 회귀 역할·sentinel·개발 DB CONNECT 권한 부재, 다른 세션 0개, 두 스키마의 P3 종료 행 지문/시드 및 FK 폐쇄 집합 각각 29개를 확인했다.
- 실제 FastAPI TestClient와 PostgreSQL 읽기 전용 연결로 양 데이터셋의 GET 4건 통과. 개발 DB는 200 `UNAVAILABLE`, `items=null`·`total=null`. 회귀 DB는 200 `AVAILABLE`, `items=[]`·`total=0`. 전후 개발 DB 60개 테이블·735개 객체·660개 정의 지문 및 회귀 DB의 업무 행 0건과 기존 시드 일치.
- 비DB 입고·배치 승인·OpenAPI/Schema 집중 pytest 45통과·1건너뜀, TypeScript 검사·Vite 빌드 통과. 별도 PC 브라우저 이력은 기존 기록에 있으며 메인 PC 브라우저와 SQL 쓰기 테스트는 미실행이다.
- Solar 원장의 로컬 계산·미확정 예약 합계 USD 9.92067637과 기존 P3·Phase 9 동결 원장 SHA, 응답 캐시 2,111건의 파일 키·본문 SHA, 동결 계획 150회·USD 0.27052850을 대조했다. 신규 API 호출은 0건이고 보조 PC 연구는 별도 보류다.

**계약 비교와 남은 문제**
- 자료 등록, 배치 재검증·승인(원본 SHA·결과 digest), 수요예측, BASE/What-if Preview·저장, 실행 상세·원장 GET은 새 React 경로에서 실제 API를 호출한다. 일반 XLSX 등록은 선택 범위를 받지 않으며 범위 지정 판매 원장은 변환 이력 저장 API를 사용한다. 정식 계획 APPROVE는 501이다.
- 정마나미 인계. What-if 입력 행은 현재 `GET /scheduled-receipts` 첫 페이지가 아닌 저장 부모 `input_snapshot.scheduled_receipts`의 `po_id`와 `open_qty`를 사용해야 한다. 부모에 새 승인 입고가 추가되거나 취소돼도 기존 입력이 기준이며 `null`과 `[]`를 구분한다. 자료 넣기의 원장 조회도 `total`에 맞춘 페이지 이동과 기준일 변경 시 이전 결과 표시를 확인한다.
- 김대영 인계. `scripts/backend.ps1`과 동일하게 `backend/`에서 기본 import를 실행하면 `contracts.mapping_review` 오류가 재현된다. 저장소 루트를 import 경로에 포함하면 정상이다. CSV `source_sheet` 수정은 최신 코드에서 확인했지만, 실제 승인·승인 후 조회·계획 반영·저장 부모 What-if·동시성·롤백은 회귀 `0010`의 지정 테스트 재승인 후 확인한다.
- 재실행 승인 범위는 CHUNGPAMO-2027 합성 9배치와 입고 개정의 등록·승인, 합성 예측·BASE/WHAT_IF·무결성 검증, 같은 스키마 29개 테이블의 `TRUNCATE … RESTRICT` 정리다. LEGACY는 교차 조회용이며 migration, 스키마 재생성, 개발 DB 쓰기는 현재 재검증에 필요하지 않다.

**관련 자료**
- [승인 입고 조회 계약](FRONTEND_BACKEND_CONTRACT_FOLLOWUP_20261125.md#c02-승인-입고-원장-읽기-api-설계) · [P3 및 승인 후 실행 명령](PLANNING_POSTGRESQL_INTEGRATION_VERIFICATION_20261124.md#c02-읽기-api--메인-pc-실db-검증)

### 2026-11-25 — C02 실제 승인·계획 재검증과 Windows 기동 수정

**Git**
- 기준 `main` [`27f605d`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/27f605d3676a4cf8de5f645dac30d7836a744938). 이전 사전검사 문서 편집 보존. Commit·Push는 별도 승인 대기.

**구현 및 검증**
- 승인된 `chungpamo_regression` `0010`에서 지정 회귀 테스트를 1회 실행했다. 1통과·0실패·0건너뜀. CSV 원장 표기, 승인과 GET 0→1, 10,000 kg 계획 반영, What-if 수량·취소 및 부모 지문, 충돌 200·409, SQL 오류 롤백, 데이터셋 격리와 원본 추적을 검증했다.
- 회귀 DB의 CHUNGPAMO-2027 29개 테이블을 `TRUNCATE … RESTRICT`로 정리했다. 업무 행 0건 및 `0010`·필수 시드 보존. 개발 `0009`의 테이블·객체·정의 지문 60/735/660과 비용 원장·Phase 9 동결 계획 SHA가 전후 일치했다.
- `scripts/backend.ps1` 수정 전 기존 스크립트에서 `ModuleNotFoundError: contracts.mapping_review`를 재현했다. 백엔드 실행 디렉터리를 유지하고 Uvicorn `--app-dir`에 저장소 루트를 지정했다. 수정 후 상위 폴더에서 외부 `PYTHONPATH` 없이 스크립트를 실행해 비영구 설정으로 실제 HTTP `/health`·`/openapi.json` 응답 200을 확인했다. 시작한 검사 서버는 종료했다.
- 비DB 입고·배치 승인·계약·모듈·Upstage 공개 계약 집중 pytest 104통과·0실패·1건너뜀. 실제 외부 API 호출은 0건이었다.

**남은 문제**
- 정마나미 담당 What-if 발주 선택을 저장된 부모의 입고 스냅샷으로 맞추고 `null`과 빈 배열의 안내를 구분한다. 프론트 코드는 이번에 변경하지 않았다.
- 개발 DB `0010` 적용 및 공식 PO 등록은 P4 별도 승인 대상이다.

**관련 자료**
- [지정 실DB 테스트 실제 결과](PLANNING_POSTGRESQL_INTEGRATION_VERIFICATION_20261124.md#2026-11-25--csv-승인-수정-재검증-결과) · [프론트엔드 인계](FRONTEND_BACKEND_CONTRACT_FOLLOWUP_20261125.md#정마나미-인계--저장된-부모의-what-if-입고-선택)

### 2026-11-25 — C02 최종 비DB 회귀와 개발 DB 0010 적용 준비

**Git**
- 기준 `main` [`27f605d`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/27f605d3676a4cf8de5f645dac30d7836a744938). 로컬과 fetch한 `origin/main`이 동일했고 기존 변경을 보존했다. Commit·Push는 별도 승인 대기.

**검증 결과**
- 전체 비DB pytest 1,404통과·0실패·69건너뜀. 이미 통과한 지정 SQL 쓰기 테스트는 재실행하지 않았다. `backend.ps1`로 다른 폴더에서 기동했을 때 실제 `/health`와 `/openapi.json`이 모두 200이며, 라이브 OpenAPI JSON이 스냅샷과 동일했다. Health DB 연결은 시작부터 READ ONLY였다.
- 개발 `0009`는 직전 전후 지문과 일치했다. 60개 테이블·735개 객체·660개 컬럼/인덱스 정의, 승인 7+9배치·예측 2건 보존. 다른 세션과 관련 잠금은 0건이었다. 적용 전 재확인이 필요하다.
- PostgreSQL 16.6의 `pg_dump`·`pg_restore`와 개발 역할의 읽기 전용 로컬 접속을 확인했다. 과거 `0008` 백업은 목차·해시·전체 디코딩을 통과했다. 현재 `0009`의 새 백업·복구 리허설 및 실제 적용은 계획 단계다. 변경 파일 보안 검사 신규 탐지 0건, `git diff --check` 통과.

**기술적 결정 및 다음 단계**
- 스키마별 새 원장과 승인 제약 변경을 카탈로그에서 대조했다. P4는 기존 행을 보존하며 두 스키마에 한정한다. 읽기 전용 백업 단계와 승인 가드가 있는 적용 단계를 분리하고 실패 후 지문 확인 절차를 문서화했다.
- 개발 적용 후 읽기 전용 확인과 격리 DB의 실제 브라우저 쓰기 시나리오를 구분했다. What-if 발주 선택은 정마나미 팀 인계에 남겼다.

**관련 자료**
- [P4 범위·백업·명령·브라우저 계획](PLANNING_POSTGRESQL_INTEGRATION_VERIFICATION_20261124.md#p4--개발-db-적용-준비와-브라우저-검증-계획)

### 2026-11-25 — 개발 DB 0009 백업과 격리 복구 준비

**Git**
- 시작 `main` [`27f605d`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/27f605d3676a4cf8de5f645dac30d7836a744938). 완료 커밋은 `git log main -1 --format=%H --fixed-strings --grep='fix: resolve backend startup imports and document C02 PostgreSQL verification'`로 확인한다.

**검증 결과**
- 사용자 승인에 따라 PostgreSQL 16.6의 개발 `0009`를 처음부터 읽기 전용인 연결로 `pg_dump -Fc` 백업했다. 320,589 bytes, TOC 473개·테이블 데이터 60개, SHA-256 및 전체 디코딩 통과.
- 백업 전후 데이터와 스키마 지문 60/735/660, 승인 배치 16건·예측 2건 일치. 이전 `0008` 백업과 Solar 원장·Phase 9 동결 계획 SHA 일치.

**남은 작업**
- 전용 네트워크 없음, 전용 볼륨, 호스트 포트 미공개 방식으로 신규 PostgreSQL 16.6 리허설을 준비했다. 신규 DB 생성·복구·정리 및 개발 DB `0010` 적용은 별도 승인 대상이다.

**관련 자료**
- [백업 결과와 복구 명령](PLANNING_POSTGRESQL_INTEGRATION_VERIFICATION_20261124.md#격리-복구-리허설-계획--별도-승인-후)

### 2026-11-25 — 개발 백업 격리 복구 리허설과 CHECK 지문 비교

**Git**
- 시작 `main` [`9e61ef8`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/9e61ef8f9f6864a40bef6ed3fc3b7e62f49bf09e). 결과 문서는 로컬 변경으로 유지한다.

**검증 결과**
- 네트워크 및 호스트 포트가 없는 전용 PostgreSQL 16.6에서 SHA를 재검증하고 `pg_restore`를 1회 성공했다. 복구 `0009`, 데이터셋 2개, 테이블 지문 60/60, 컬럼·인덱스 지문 660/660, 승인 16배치·예측 2건 일치.
- 객체 정의는 725/735 일치했다. 남은 공개 스키마의 CHECK 10개는 배열 전체의 캐스팅과 배열 원소별 캐스팅으로 표현이 달랐다. 같은 열·허용 값·순서·유효성 표시를 비교했다. 원문 지문이 모두 일치해야 하는 승인 조건에 따라 격리 `0010`은 미실행이다.
- 새 리허설 컨테이너·볼륨만 제거했다. 개발 `0009` 지문, 두 백업 및 비용 원장·Phase 9 계획 SHA 보존. 운영 코드 수정과 외부 연구 호출은 없었다.

**다음 단계**
- 해당 CHECK 10개의 배열 캐스트 정규화 허용 기준을 확정하고 별도 승인으로 복구 및 격리 `0010`을 재검증한다. 개발 DB 적용은 이 검증 이후 별도 승인한다.

**관련 자료**
- [복구 결과와 정의 비교](PLANNING_POSTGRESQL_INTEGRATION_VERIFICATION_20261124.md#격리-복구-리허설-실측--2026-11-25-kst)

### 2026-11-25 — CHECK 의미 확인과 공식 입고 실제 통합

**Git**
- 시작 `main` [`9e61ef8`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/9e61ef8f9f6864a40bef6ed3fc3b7e62f49bf09e). 기존 리허설 문서 변경을 보존했다. Commit·Push는 별도 승인 대상이다.

**구현 및 검증**
- CHECK 10개에 한정한 표현 비교와 부정 회귀 18개를 추가했다. PostgreSQL READ ONLY 113개 평가, 복구 데이터 60/60 및 정규화 객체 735/735 확인 뒤 격리 `0010` 적용과 재호출 무변경을 검증했다.
- 개발 Migration은 사용자가 이전 보류를 직접 해제한 이후 승인 가드로 1회 적용했다. 기존 업무 데이터, 승인 16배치·예측 2건·계획 및 변환 이력을 보존했다. 개발 읽기 전용 API 35건과 3개월 Preview를 통과했다.
- 개발 DB의 공식 합성 PO 한 건을 기존 API로 등록·재검증·승인했다. 개발 계획은 Preview만 수행했으며 입고 10,000 kg, MR-N3 82,100→92,100 kg, 세 후보 신규발주 0을 확인했다.
- 회귀 Edge에서 실제 입고 조회·예측·BASE·두 What-if·이력 및 새로고침 복원. 첫 등록·승인은 검증기 라벨 때문에 API 보조로 수행했다. 별도 읽기 전용 Edge에서 합성 XLSX 선택·분류·시트와 범위·매핑 후보·오프라인 배너를 확인했다. 회귀 CP 29개 테이블과 신규 격리 자원만 정리했다.
- 전체 비DB 1,422통과·0실패·69건너뜀. TypeScript·Vite와 Windows 실행 스크립트, 실제 OpenAPI 응답·스냅샷 일치. 외부 Solar 사용 및 비용 원장·Phase 9 변경은 0건이다.

**남은 문제**
- 정마나미 담당의 부모 입고 스냅샷 UI와 목록·이력 개선은 인계 문서에 기록했다. 실제 UI에서 공식 배치 쓰기·수동 재검증, 격리 별도 복제본에서 잠금·트랜잭션 실패 주입은 미실행이다.

**관련 자료**
- [정규화·실DB·공식 합성 입고](PLANNING_POSTGRESQL_INTEGRATION_VERIFICATION_20261124.md#2026-11-25--check-의미-검증-기존-데이터의-0010-적용-및-공식-합성-입고) · [실제 브라우저 및 담당자 인계](FRONTEND_BACKEND_CONTRACT_FOLLOWUP_20261125.md#2026-11-25--메인-pc-edge와-실제-회귀-api-점검)

### 2026-11-25 — 백엔드 최종 안정화와 전체 브라우저 통합

**Git**
- 앞선 복구 비교와 C02 문서 6개를 [`a22ea37`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/a22ea37eda8e26ee84f65404abc1d68d2760635a)로 main에 반영했다. 메인 PC 최종 안정화의 승인된 7개 파일은 `git log main -1 --format=%H --fixed-strings --grep='fix: complete backend stabilization and end-to-end verification'`로 확인한다.

**구현 및 검증**
- 변환 저장 재사용의 실제 200이 OpenAPI에 빠진 문제를 수정했다. 신규 201 및 동일 입력 200 응답 모델, 생성 스냅샷과 회귀 테스트를 맞췄다. OpenAPI 업무 operation 48개를 조사했다.
- 실제 Edge에서 공식 합성 10개를 분류·순서대로 등록 및 승인했다. 예측, BASE Preview·저장·재사용, 입고 What-if 두 건, 부모·자식 이력 새로고침을 확인했다. 두 선택자 오류는 상세 패널과 실제 원장 행을 지정해 보완했다. 별도 HOLD 화면 재검증 1→2, READ ONLY XLSX 범위·컬럼 수정도 통과했다.
- 회귀 PostgreSQL에서 source SHA/검증 digest 충돌, 잘못된 요청, 동일 승인·계획 경합, SQL 원자 롤백 및 불변성 검사를 수행했다. 지정 C02 SQL pytest 1통과. CP 29개만 정리하여 0행과 기준정보 보존, 개발 업무 지문 동일을 확인했다.
- 격리 복제본에서 잘못된 대상·레지스트리·잠금 55P03·중간 실패 22012 후 `0009` 데이터/스키마 지문 동일. 새 리허설 자원만 정리했다. 개발 0010의 새 아카이브는 TOC 62개 테이블과 전체 디코딩 성공이다.
- 전체 비DB 1,423통과·0실패·69건너뜀, 집중 43통과, TypeScript·Vite·기동·OpenAPI 통과. 15회 읽기·Preview 성능 및 회귀 쓰기 시간은 보고서에 남겼다. 비용 원장과 Phase 9는 보존한다.

**남은 작업**
- 부모 스냅샷 UI와 예정 입고 자동 분류는 팀원 인계에 남겼다. 승인자 인증·역할·예외 기준이 합의될 때까지 정식 계획 APPROVE는 501이다.

**관련 자료**
- [48개 API, E2E, 실DB 무결성, 성능 및 시연](BACKEND_STABILIZATION_VERIFICATION_20261125.md)

### 2026-11-26 — 충파모 합성 데이터 수요예측 백테스트 (planning_engine)

**Git**
- 시작 Commit [`3a45033`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/3a450335a2cf2010190a2687e7e0b02776d48c84). 브랜치 `main`.
- 완료 Commit은 `git log main -1 --format=%H --fixed-strings --grep='docs: backtest forecast methods on CHUNGPAMO synthetic data'`로 확인한다.

**작업 목적**
- P50=MA12, P80·P90=LightGBM 분위수 결정은 Kaggle 공개 데이터로 내렸다. 같은 절차를 팀 데모 데이터(CHUNGPAMO-2027)에도 적용해 결과가 같은지 확인한다.

**구현 내용**
- `modules/planning_engine/synthetic/forecast_backtest.py`: 기준 월마다 그 달까지의 승인 수요로 실제 `engine.forecast.run`(MA12, LGBM_L1)을 실행하는 rolling-origin 백테스트. 기준선 ma6·ma3·snaive·naive, WAPE·Bias·P80/P90 커버리지·pinball. 출력 JSON은 git 제외 `synthetic/data/forecast/`.
- 결과 기록 `synthetic/FORECAST_BACKTEST_20261126.md`, `synthetic/README.md`에 요약·링크. 엔진 코드 변경 없음.

**검증 결과**
- 2026-11-26 보조 PC, 비DB. h=2 검증 WAPE MA12 0.0723 / LightGBM 0.0644(+10.9%, Bias −1.0%) → 사전 규칙 형식상 통과. 테스트 0.0770 / 0.0768(+0.3%).
- CP-GIFT-12 제외 시 검증 0.0568 / 0.0569, 테스트 0.0629 / 0.0678(MA12 7.8% 우위). LightGBM 우위는 선물세트 비수기(MA12 약 2.5배 과대) 때문이며 명절 달은 두 방식 모두 놓친다.
- P80 커버리지 검증 0.77~0.81 / 테스트 0.71, P90 0.89~0.92 / 0.80~0.83.
- `pytest modules/planning_engine` **112 passed**, `ruff check` 통과.

**결정**
- 합성 데이터는 생성 규칙을 넣어 만든 자료라 모델 선택 근거로 쓰지 않는다. P50 기본값 MA12 유지. 명절 제품·분위수 폭은 개선 후보로만 기록(멘토·팀 논의).

**관련 자료**
- [백테스트 기록](../modules/planning_engine/synthetic/FORECAST_BACKTEST_20261126.md)

### 2026-11-25 — AI 컬럼 매핑 과다 HOLD 회수

**Git**
- 시작 Commit [`d62bd84`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/d62bd84e01728d2864028f1dfd0f41be2ceb249f), 브랜치 `main`. 원격 `27f605d` 확인. 기존 미커밋 진행 문서와 원격 변경이 겹친다.
- 완료 Commit·Push는 사용자 승인 대기.

**작업 목적**
- 직접 매핑 가능한 열을 과다 보류하는 원인을 찾고, 사람이 검토할 수 있는 후보와 정밀 기본값을 분리해 비교한다.

**구현 내용**
- `scripts/evaluate_mapping_hold_recall.py`와 독립 양식 생성·비교·연구 DTO·양식 미리보기 도구를 추가했다. 원본 SHA와 열별 샘플, 원시 순위, 첫 실패 원인을 보존하는 재현 경로를 작성했다.
- 후보 확대·양방향 역검색·공동 배정·두 단계 판별, HGB·Logistic·LightGBM·CatBoost·E5, 어려운 샘플 학습, 보정·오류 비교를 연구 환경에서 실행했다.

**검증 결과**
- Phase 5·6 3,272열의 기존 기준선·원인 집계를 재현했다. 신규 60문서에서 검토 Top-1 317/376·Top-3 346/376, 기존 표시 Top-1 165/376이다. 운영에서 추천 목표를 달성한 상태가 아니다.
- 전체 비DB 1,409 통과·69 건너뜀. 표준 양식·미리보기와 공식 판매 집계 회귀를 실행했다. 신규 외부 AI 호출·실DB·마이그레이션은 미실행.

**기술적 결정**
- 저신뢰 후보는 검토로 제시하고 기본 선택 및 승인 경계를 분리한다. 정답이 검색되더라도 원본 자료 또는 변환 근거가 없으면 임의 값을 만들지 않는다.

**남은 문제**
- 실제 유사한 의미의 재고·발주·BOM과 필수 필드 후보 부재를 구분하는 정확도를 높인다. 한영 혼합 독립 양식과 새 외부 API 평가 범위는 별도로 검증한다. Phase 9 동결 Holdout·원장은 보존한다.

**관련 자료**
- [열별 전수 분석·후보·보정·변환 연구](MAPPING_HOLD_RECALL_RESEARCH_20261125.md).

### 2026-11-25 — HOLD 후속 재순위화와 표준 양식 검증

**Git**

- 시작 Commit [`d62bd84`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/d62bd84e01728d2864028f1dfd0f41be2ceb249f), 브랜치 `main`. fetch한 원격은 `27f605d`이며 공통 문서의 미커밋 변경을 보존했다.
- 완료 Commit 및 Push는 사용자 승인 대기다.

**작업 목적**

- 기존 Top-1 오류 29열, Top-3 누락 30열, 비직접 후보 노출 52열의 원인을 규명하고 독립 신규 양식에서 회수율과 고신뢰 정확도를 검증한다.

**구현 내용**

- `scripts/evaluate_mapping_hold_followup.py`와 관련 연구 모듈에서 원시 순위·차단 비교, 역할과 값 형식 기반 검토, Pairwise·유형별 모델·역방향 검색·Listwise 실험을 구현했다. 열별 CSV·JSON 분석과 동결 평가셋·정책·실험 결과를 남겼다.
- `scripts/mapping_hold_followup_templates.py`로 제품·자재·BOM·재고·월별 수요의 표준 양식 추천과 확인 좌표 기반 CSV 미리보기를 검증했다. 추천, 후보 확인, 필수 필드 누락과 실제 승인의 적용 조건을 구분했다.

**검증 결과**

- 개발·회귀에서 59열을 모두 Top-1으로 복원했고, 기존 고신뢰 137정답·0오추천을 보존했다. 동결 후 신규 합성 60문서·15양식군에서 Top-1·Top-3 366/366, 고신뢰 116정답·0오추천, 비매핑 후보 표시 0/315였다.
- 표준 미리보기 25건에서 확인 원본 값 748/748 일치, 등록 검증 20/25 통과였다. 필수 컬럼을 뺀 5건은 차단했다. 전체 비DB pytest 1,421 통과·69 건너뜀. Phase 9 원장 SHA 일치. 실DB, Docker, migration, 외부 AI 호출 미실행이다.

**기술적 결정**

- 보정된 기존 고신뢰 후보와 충돌하는 역할 근거를 차단했다. 복원한 후보는 사용자 확인을 거친다. 물량·통화와 배치 산출량·단위당 소요량은 단위와 문서 문맥까지 확인한다.
- 최종 조합에서 E5·학습 사례 추가 가점·역방향 추가 가점·Listwise가 추가 회수를 제공하지 않았다. 운영 적용 전 합성 양식군 밖의 검증이 필요하다.

**남은 문제**

- 실기업의 신규 ERP·공급사 양식, 사용자 확인 시간과 수정률, 미실행 양식 유형의 변환을 후속 검증한다. 운영 저장·승인 정책 적용은 별도 검토한다.

**관련 자료**

- [후속 독립 평가·열별 분석·재현 절차](MAPPING_HOLD_RECALL_FOLLOWUP_20261125.md).

### 2026-11-25 — 컬럼 매핑 일반화·기본 선택 검증

**Git**

- 시작 Commit [`d62bd84`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/d62bd84e01728d2864028f1dfd0f41be2ceb249f), 브랜치 `main`. fetch한 원격 `27f605d`와 겹치는 진행 문서를 보존했다.
- 완료 Commit·Push는 사용자 승인 대기다.

**작업 목적**

- 기존 독립 합성 결과의 라벨 누수와 생성기 의존성을 확인하고, 새 XLSX와 이용 조건을 확인한 공개 원본에서 일반화를 평가한다.

**구현 내용**

- `scripts/evaluate_mapping_generalization.py` 및 연구 모듈에서 동결 재현, 라벨 변조 대조, Phase 1~8 로컬 회귀, 구성 요소 소거, Fit/Risk 점수 보정, 출처 매니페스트와 열별 오류를 추가했다.
- 양식 비교를 기존 파서·공식 예제 헤더·기존 분류기로 교차 검증했다. 유형에 근거가 있는 경우 필수 열 보완을 안내하고, 실제 변환에는 확인된 좌표만 사용했다.

**검증 결과**

- 기존 366열의 후보 순서와 고신뢰를 재현했다. 새 XLSX 16표 Top-1 34/54·Top-3 43/54, 고신뢰 7정답·0오추천. 공개 UCI·설계 BOM은 직접 4/4, 비대상 후보 노출 8/22였다. ERPNext 예제·헤더만의 결과는 별도 기록했다.
- 이전 양식 추천 15→20/25, 확인 좌표의 값 748/748 보존, 비DB 등록 검증 20/25 유지였다. 새 XLSX 양식 추천 0/16과 확인 좌표 변환 13건 중 검증 통과 3건을 확인했다. 전체 비DB pytest 1,426 통과·69 건너뜀.

**기술적 결정**

- 100% 결과의 역할 규칙 의존도를 명시했다. 독립 보정에서 근거를 충족한 기본 선택 확대 조건이 없었고 후보 표시와 승인 경로를 유지했다. 애매한 열은 미판정으로 두었다. 외부 AI, PostgreSQL, Docker를 실행하지 않았고 Phase 9 원장 SHA가 일치했다.

**남은 문제**

- 공장·ERP 제공처가 겹치지 않는 추가 기업 양식과, 현장 담당자가 확인한 업무 정의가 필요하다. 같은 컬럼명의 거래·계획·실적 의미 구분, 복합 헤더의 범위 선택과 참조 코드 확인이 남았다.

**관련 자료**

- [일반화·신뢰도 보고서와 재현 경로](MAPPING_GENERALIZATION_RELIABILITY_20261125.md).

### 2026-11-25 — 의미 기반 매핑 전이 성능과 Solar 복구 검증

**Git**

- 시작 Commit [`d62bd84`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/d62bd84e01728d2864028f1dfd0f41be2ceb249f), 브랜치 `main`, fetch한 원격 `27f605d`.
- 기존 작업물을 보존했다. 완료 Commit·Push는 사용자 승인 대기다.

**작업 목적**

- 이전 XLSX·ERPNext에서 순위·표시·파싱·형식 차단 원인을 분리하고 수동 표현 추가 없이 처음 보는 양식의 후보 회수를 개선한다.

**구현 내용**

- `scripts/evaluate_mapping_transfer.py`와 연구 모듈에 열별 점수·차단 감사, E5 정의/문맥, 학습 판별, 사례 검색, 역방향 및 두 단계 후보 시험을 추가했다.
- 공개 원본·파생 입력과 독립 합성 양식군을 출처·라이선스와 함께 고정했다. 정규화된 표 바이트의 누수를 검사했다.
- 양식 유형 후보와 확인 좌표의 변환 검증, Solar SHA 일치 캐시 재생, 로컬 Qwen 및 메인 PC용 신규 Solar 승인 계획을 작성했다.

**검증 결과**

- 퇴역 XLSX 직접 실패 20열(순위 9, Top-3 밖 4, 무후보 7)을 재현했다. 신규 합성 Top-1 76→84/121, Top-3 81→109/121, 무후보 18→9, 비대상 후보 노출 15→24/33이었다. 공개 파생은 11/16·13/16을 유지했고 WMS의 비대상 노출이 늘었다.
- 양식 추천은 퇴역 XLSX 0→8/16, 새 합성 0→10/27이다. 새 합성의 확인 좌표 값 870/870을 보존하고 24개 미리보기 중 1개가 검증을 통과했다. Solar 캐시 230건, 조사 대상과 일치하는 캐시 0건, 로컬 Qwen의 직접 복구 0건. 비DB pytest 1,431 통과·69 건너뜀.

**기술적 결정**

- 저신뢰 후보는 검토 경로에 둔다. 두 모델이 일치한 고신뢰 조건에서도 오추천 5건이 발생해 기본 선택 확대 및 운영 적용을 보류했다. 기존 승인·등록·형식 검증을 유지했다.

**남은 문제**

- 신규 업체 양식에서 90%·99% 목표와 비대상 노출을 함께 검증해야 한다. 실제 업체 원본의 표·출처와 업무 정의 확인, 변환/비대상 판별의 추가 학습, 메인 PC 최신 원장 및 새 Solar 요청 범위 승인이 남았다.

**관련 자료**

- [전이 성능 비교·열별 감사·재현 절차](MAPPING_TRANSFER_IMPROVEMENT_20261125.md).

### 2026-11-25 — 제조업 컬럼 매핑 모델 학습과 독립 XLSX 검증

**Git**

- 시작 Commit `d62bd84`, 브랜치 `main`, fetch 후 `origin/main` `27f605d`. 공통 문서에 변경이 겹쳐 현재 작업 트리에서 원격 병합은 보류했다.
- 완료 Commit과 Push는 사용자 승인 대기다.

**작업 목적**

- 기존 37열 실패에서 검색·표시·순위 원인을 분리하고, 직접 모델을 학습해 처음 보는 기업형 합성 XLSX의 정확 추천과 사용자 검토 후보를 개선한다.

**구현 내용**

- `scripts/mapping_training_*.py`와 `scripts/evaluate_mapping_training.py`에 동결한 신규 XLSX, 분류·랭킹·교차 인코더·E5·Qwen LoRA·코드/명 적합, Solar 캐시 교사 정답 검증, 양식 변환과 셀 출처 추적을 추가했다.
- `backend/tests/test_mapping_training.py`에 후보 보존, 라벨 격리, 중복 헤더와 수식·숨김 열 추적, 코드 값 패턴 회귀 5건을 추가했다.

**검증 결과**

- 기존 27양식 84/121·109/121을 재현했다. 새 32양식에서 기존 Top-1 118개를 유지해 120/143, Top-3 133/143, 사용자 검토 후보 Top-3 140/143이었다. 별도 보정의 자동 기본 선택 적격은 0열이다.
- Qwen 0.5B CPU LoRA는 22,528개 파라미터를 갱신했다. HOLD 보완은 고정 5양식의 Top-3 19/23을 유지했으나 비매핑 후보 표시가 1→5/5였다. 추가 BOM 역할 학습은 개발셋에서 Top-1/3 17/26→21/28(직접 32열), 신규 독립 확인 대기다.
- 새 패널에서 양식 추천 0→14/30, 확인 좌표 기반 미리보기 12/28, 내보낸 CSV·XLSX 각각 973/973 값 보존을 확인했다. 전체 비DB pytest 1,436 통과·69 건너뜀. Docker·실제 DB·새 외부 AI 호출은 미실행이다.

**기술적 결정**

- 학습한 제품 코드·명 전문 모델은 기존 두 오추천을 복구했다. E5·교차 인코더는 Top-3 후보 검색을 개선했지만 비매핑 후보 노출이 늘었다. 운영 변경은 보류하고 학습 설정·체크포인트 SHA·열별 근거를 로컬에 기록했다.

**남은 문제**

- BOM의 조립표·상위 품목·구성품 구분, 직접 매핑과 변환의 분리, 비매핑 노출 통제와 새로운 실제 기업형 독립 검증이 남았다. 신규 합성 패널은 관측 이후 개발·회귀로 관리한다.

**관련 자료**

- [모델 학습·실패 감사·재현 명령](MAPPING_MODEL_TRAINING_20261125.md) · [이전 전이 성능 보고서](MAPPING_TRANSFER_IMPROVEMENT_20261125.md).

### 2026-11-25 — 이훤 기업형 XLSX 전수 정답과 매핑 학습

**Git**

- 시작 `main` `d62bd84`, fetch 후 `origin/main` `27f605d`. 기존 공통 문서 변경이 겹쳐 로컬 병합은 보류했다. Commit·Push는 사용자 승인 대기다.

**작업 목적**

- 이훤의 원본 200개 전체에서 표 탐지와 매핑 부족을 구분하고, 회사형 데이터로 기존 모델과 신규 BOM·재고 학습을 비교한다.

**구현 내용**

- `scripts/mapping_classifier_corpus.py`로 파일·표·열·셀 정답과 별도 seed 200개를 동결했다. `scripts/evaluate_mapping_classifier_corpus.py`로 파서 3종, 순위 모델 및 열별 실패를 평가했다. `mapping_classifier_neural.py`, `mapping_classifier_refinement.py`, `mapping_classifier_workflow.py`로 추가 모델·계층 보류·변환을 검증했다.
- `backend/tests/test_mapping_classifier_corpus.py`에 출처·정답 분리, 비대상 업무 의미, 원본 좌표, 소수 보존, 계층 오류, 대상 스키마별 신경망 분모 회귀를 추가했다.

**검증 결과**

- 원본 422표·3,605열, 직접 283·변환 239·비매핑 3,040·검토 43. 자동 탐지 기준 422/422, 기준 밖 다른 시트 후보 51표 별도. 출처·템플릿·정확 입력 분할 교차 0.
- 전수 BOM에서 기존 최신 Top-1/3 227/269, 신규 결합 199/199, 검토 Top-3 269/269. 사후 계층 보강은 SAP 86/86과 최종 비매핑 노출 379→0으로 측정됐고 평면 27열의 일반 추천은 모두 HOLD였다. 실제 TinyBERT·E5 가중치 갱신과 기존 Qwen 선택적 호출을 수행했다.
- 비DB pytest 1,455 통과·69 건너뜀, 변경 파일 보안 검사 발견 0건. 원본 200개·추가 seed 200개·신경망 체크포인트·Phase 9 원장 SHA를 대조했다. 실DB, Docker, 외부 AI 호출은 미실행이다.

**기술적 결정**

- 정답의 직접·변환·비매핑·검토를 분리했다. 모델 추천과 변환 초안은 사용자 검토 산출물이다. 수주·계획 합계에서 승인된 거래 사실을 추정하지 않고 다단계 데이터는 원본 좌표와 함께 보존했다.

**남은 문제**

- 평면 BOM 과다 HOLD와 출처 밖 의미 판별, 보정 분할의 직접 양성 부족이 남았다. 운영 적용 전 새 출처에서 계층 정책의 재검증이 필요하다.

**관련 자료**

- [전수 XLSX 연구 및 재현 명령](MAPPING_CLASSIFIER_CORPUS_20261125.md) · [이전 평면 BOM 27열 검증](CLASSIFIER_XLSX_MAPPING_VERIFICATION_20261123.md).

### 2026-11-25 — 컬럼 매핑 과다 HOLD 재평가 및 복구

**Git**

- 시작 Commit `d62bd84`, 원격 확인 `27f605d`. 브랜치 `main`. 완료 Commit은 사용자 승인 대기다.

**작업 목적**

- 표 범위와 스키마를 고정하고 직접 추천의 정밀도와 과다 HOLD를 동일 기준으로 비교한다.

**구현 내용**

- `scripts/evaluate_mapping_hold_reset.py`에 직접 추천·검토 후보 지표, 기준선 비교, HOLD 감사 및 로컬 복구 학습을 추가했다. `scripts/mapping_hold_reset_data.py`에 신규 XLSX A·B 자료와 SHA 검증, `scripts/mapping_hold_reset_neural.py`에 Cross-Encoder 가중치 학습, `scripts/mapping_hold_reset_transfer.py`에 업무 근거와 학습 모델 합의 평가를 추가했다. `backend/tests/test_mapping_hold_reset.py`에서 집계와 사용자 확인 조건을 고정했다.

**검증 결과**

- 원본 200개에서 정확 205→283, 과다 HOLD 78→0, 오추천 0이었다. 첫 독립 A에서 HGB 단독의 오추천 23건을 확인했다. 미사용 B 14양식에서 동결 합의 정책의 정확 0→20, 과다 HOLD 74→54, 오추천 1건 유지, 정상 HOLD 13건 유지였다. 전체 비DB 1,461 통과·69 건너뜀. Docker·PostgreSQL·외부 AI 호출은 미실행이다.

**기술적 결정**

- 후보 Top-k와 직접 추천 성공을 분리했다. 기존 추천과 검토 후보는 보존하고, 조건을 충족한 HOLD에 사용자 확인용 단일 필드를 제시했다. 원본에서 오추천이 생긴 전역 완화와 업무 근거만의 복구는 최종 정책에 채택하지 않았다.

**남은 문제**

- B의 남은 HOLD 54건과 완제품 코드 오추천 1건을 후속 검증 대상으로 남겼다. 실제 기업 자료의 독립 검증과 운영 정책 적용은 대기다.

**관련 자료**

- [비교표, 실패 원인, 데이터·모델 SHA 및 재현 명령](MAPPING_HOLD_REDEFINITION_20261125.md) · [이훤 원본 XLSX 전수 구축](MAPPING_CLASSIFIER_CORPUS_20261125.md).

### 2026-11-25 — 매핑 연구 PC 인계

**Git**

- 로컬 `main` `d62bd84`, 원격 `27f605d`. 완료 Commit은 사용자 승인 대기다.

**작업 목적 및 내용**

- 보조 PC의 매핑 연구를 중단하고 다른 PC에서 재개할 수 있도록 비용 원장·학습 가중치·데이터·검증 이력·미커밋 연구 코드와 환경 정보를 폴더로 복사했다. 경로, 비용 원장 SHA, 남아 있는 HOLD, Git 이관 범위를 인계서에 기록했다.

**검증 및 남은 문제**

- 파일별 복사 상태와 SHA는 로컬 인계 폴더의 `COPY_STATUS.csv`에 있다. Phase 9 동결 파일 6개는 보조 PC에서 찾지 못해 원본 PC에서 확보해야 한다. 신규 학습·실험, 외부 AI, Docker, PostgreSQL은 미실행이다. 미사용 14양식의 HOLD 54/75가 재개 시 우선 과제다.

**관련 자료**

- [PC 인계와 재개 절차](MAPPING_RESEARCH_HANDOFF_20261125.md) · [최신 성능 기준](MAPPING_HOLD_REDEFINITION_20261125.md).

### 2026-11-26 — 컬럼 매핑 과다 HOLD 연구 재개

**Git**

- `main`을 `d62bd84`에서 원격 `3a45033`으로 fast-forward했다. 공통 문서 두 개의 로컬 사본을 먼저 보관한 뒤 양쪽 기록을 병합했고 기타 작업 파일 74개는 SHA가 일치했다. 완료 Commit은 승인 대기다.

**작업 목적 및 구현 내용**

- `scripts/evaluate_mapping_hold_resume.py`와 `scripts/mapping_hold_resume_*.py`에서 고정 입력과 이전 모델을 재사용해 54열을 감사하고 시트 내 역할, 행 값, 단위 형식에 따른 복구를 비교했다. `scripts/evaluate_mapping_hold_reset.py`의 특징·열 분석을 독립 패널에서도 재사용했다. `backend/tests/test_mapping_hold_resume.py`에 회귀 6건을 추가했다.

**검증 결과와 기술적 결정**

- 원본 정확 283·오추천 0 보존. B는 정확 20→70, 과다 HOLD 54→5, 기존 오추천 1→0이었다. 남은 `m` 단위 다섯 열에는 의미 후보를 제공하고 직접 추천은 보류했다. 첫 독립 C의 오류를 분석해 개발로 편입한 뒤 최종 정책을 동결했다. 미사용 D는 정확 24→65, 과다 HOLD 58→17, 오추천 3→5, 정밀도 88.89%→92.86%였다. 전체 비DB 테스트 1,486 통과·69 건너뜀. Phase 9·외부 API·Docker·PostgreSQL 미실행이다.

**남은 문제 및 자료**

- 미사용 D의 신규 비매핑 오추천 2건과 남은 HOLD 17건을 기록했다. 기본 선택과 운영 적용은 보류했다. [검증 보고서와 재현 절차](MAPPING_HOLD_RESUME_20261126.md)

### 2026-11-26 — 컬럼 매핑 추가 최적화 및 독립 검증

**Git**

- 로컬 `main`과 `origin/main` `3a45033`. 완료 Commit은 사용자 승인 대기다.

**작업 목적 및 구현 내용**

- `scripts/evaluate_mapping_hold_optimize.py`, `scripts/mapping_hold_optimize_policy.py`, `scripts/mapping_hold_optimize_data.py`에 기준선 예측 동결, 실패 22건 감사, 임곗값·분류기·문맥 정책 비교와 독립 평가를 추가했다. `backend/tests/test_mapping_hold_optimize.py`에 비DB 회귀 5건을 추가했다.

**검증 결과 및 기술적 결정**

- 이훤 원본의 정답 283건을 보존했다. D는 정확 65→82, 과다 HOLD 17→0, 오추천 5→0이었다. 신규 미사용 E 26양식에서 정답 80→99, HOLD 35→16, 오추천 7→1 및 신규 오류 0이었다. 역할·값·행 근거를 결합한 정책을 동결했고, 미지원 단위는 의미 후보로만 집계했다. 전체 비DB 1,491 통과·69 건너뜀이다.

**남은 문제 및 자료**

- 독립 E의 HOLD 16건과 기존 식별자 오추천 1건을 기록했다. 실기업 일반화와 운영 적용은 미검증·승인 대기다. [최종 비교 및 재현 명령](MAPPING_HOLD_OPTIMIZATION_20261126.md)

### 2026-11-26 — 컬럼 매핑 최종 최적화 및 일반화 검증

**Git**

- `main`과 `origin/main` `3a45033`. 완료 Commit은 사용자 승인 대기다.

**작업 목적 및 구현 내용**

- 현재 모델·특징·정책·예측을 동결하고 E 17건을 열별 분석했다. `scripts/evaluate_mapping_hold_final.py`, `scripts/mapping_hold_final_policy.py`, `scripts/mapping_hold_final_panel.py`로 역할·행 문맥, 상대점수, 인적 식별자 어려운 음성 로지스틱·HGB, 앙상블을 비교했다. 108양식·12양식군을 독립 F로 동결했다.

**검증 결과 및 기술적 결정**

- 원본 283건을 보존했다. 개발 E는 정확 99→115/115, 과다 HOLD 16→0, 오추천 1→0이었다. 미사용 F의 정확 462→474/579, 과다 HOLD 89→77, 정밀도 87.50%→90.11%, Recall 81.87%였다. 신규 오류 0, 기존 오류 14건 제거였다. Wilson 및 양식군 부트스트랩을 기록했다. 비DB 1,498 통과·69 건너뜀이다.

**남은 문제 및 자료**

- F에서 독립 목표 미달로 운영 적용을 보류했다. BOM 키·판본·가용량의 잔여 HOLD와 기존 오추천을 분리했다. [최종 평가와 기존 정책 복원](MAPPING_HOLD_FINAL_GENERALIZATION_20261126.md).

### 2026-11-26 — 컬럼 매핑 실제 학습 및 양식군 일반화

**Git**

- `main`과 `origin/main` `3a45033`. 완료 Commit은 별도 승인 대기다.

**작업 목적 및 구현 내용**

- F의 HOLD 77건·오추천 52건을 감사했다. `scripts/mapping_generalization_model_*.py`, `scripts/evaluate_mapping_generalization_model.py` 및 신경망 양식군 반복 실행기에서 어려운 음성, 분류·순위 모델, 별도 추천 게이트와 Fine-tuning을 구현했다. 기존 정책과 1,204파일을 동결하고 신규 G 108양식·직접 612열을 정책 선정 전에 동결했다.

**검증 결과 및 결정**

- F 교차검증 정답 474→522, HOLD 77→43, 오류 52→39. 미사용 G 정답 394→423, HOLD 199→177, 오류 52→48, 신규 오류 3, 정답 손실 0이었다. 원본 283정답은 유지했으나 변환 열 오추천 3건이 발생했다. E5·Cross-Encoder 가중치를 갱신했지만 단일 추천 개선은 확인되지 않았다. 비DB 1,501 통과·69 건너뜀. Docker·PostgreSQL·외부 AI는 미실행이다.

**남은 문제 및 자료**

- 독립 목표에 미달해 운영 적용을 보류했다. 변환 대상 차단과 미사용 양식의 추천 점수 이동을 후속 과제로 남겼다. [학습·신뢰구간·재현 절차](MAPPING_MODEL_GENERALIZATION_TRAINING_20261126.md).

### 2026-11-26 — Upstage 공식 Usage CSV 정산

**Git**

- `main`과 `origin/main` `3a45033`. 완료 Commit은 별도 승인 대기다.

**작업 및 검증**

- 공식 CSV 16행의 합계와 날짜별 적용 단가를 재계산했다. 세전 USD 1.66043516 전액 크레딧, 크레딧 적용 후 소계 USD 0이다. 보조 PC의 수신 2,081건과 캐시를 조인하고 캐시 적중의 무호출·무예약 분기를 검증했다. 메인 PC 기록의 USD 9.92067637은 VAT 포함 로컬 계산액 USD 2.03807637와 예약 USD 7.88260000의 합계였다.
- USD 20 공식 사용액 기준 연구 잔액은 VAT 포함 USD 18.173521324다. 기존 원장·Phase 9 승인 지문을 유지했다. 공급사 요청별 배분 및 메인 PC 원장 직접 대조는 보류이며, 신규 유료 호출 0건이다.

**후속 검토 및 자료**

- Mini 4의 선택 검증, Pro 4의 짝지은 비교, Embedding 2의 후보 검색 소거 실험과 재현·승인 조건을 기록했다. API 실행기나 운영 코드는 변경하지 않았다. [별도 정산 보고서](MAPPING_UPSTAGE_USAGE_RECONCILIATION_20261126.md).

### 2026-11-26 — Solar 캐시 기반 HOLD 복구 연구와 신규 실행 경계

**Git**

- 시작 Commit `3a45033`, `main`과 `origin/main` 일치. 완료 Commit은 별도 승인 대기다.

**작업 및 검증**

- G 동결 모델의 423정답·48오추천·177 HOLD를 재현했다. 과거 동일 문서에서 Solar 캐시 1,380개를 재생했다. Final의 로컬+2/3 모델 합의는 646/779 정답·19오추천·132 HOLD·정밀도 97.14%로, 로컬+Pro와 같은 정답 수에 오추천 6개를 줄였다. Confirmatory에서는 정확 추천이 12개 줄어 단일 정책 채택을 보류했다.
- 새 H 120 XLSX·12양식군·직접 768열을 독립 채점용으로 동결했다. H 로컬 기준은 319정답·47오추천·433 HOLD였고, H Solar 평가는 미실행이다. G는 개발용으로 전환했다.
- `scripts/evaluate_mapping_solar_study.py`, `scripts/mapping_solar_study_budget.py`, `scripts/mapping_solar_study_panel.py`와 비DB 회귀를 추가했다. G 개발 계획 132개 요청 상한 USD 0.14854312, H 예산 USD 2.00이다. 가드는 공용 USD 10 한도와 최신 원장 SHA를 먼저 검사한다. 전체 비DB 1,508 통과·69 건너뜀이다.

**남은 문제 및 자료**

- 보조 PC 원장이 메인 PC 최신 기록과 불일치하고 메인 PC 한도 잔액 USD 0.07932363도 개발 계획에 미달한다. 실행 가드에서 중단했으며 신규 유료 호출과 원장·Phase 9 변경은 0건이다. [비교 결과와 재개 조건](MAPPING_SOLAR_HOLD_STUDY_20261126.md).

### 2026-11-26 — Solar 공용 연구 한도 조정 및 원장 대조

**Git**

- 시작 Commit `3a45033`, `main`과 `origin/main` 일치. 완료 Commit은 별도 승인 대기다.

**작업 및 검증**

- 승인된 공용 연구 상한 USD 20을 적용하고 별도 연구 USD 3의 계산액·예약을 공용 한도에서 합산했다. 연구 상한은 개발 USD 1·H USD 2로 운영한다. 공용 원장의 원본 편집 없이 Phase 8 원장 접두부·추가 요청 30개·정산 및 응답 캐시·중복을 대조하는 경로를 만들었다.
- 기존 계획 132건의 요청 지문과 USD 0.14854312를 재현했다. G의 로컬 임곗값 0.76→0.20은 정확 추천 423→520건, 과다 HOLD 177→38건, 오추천 48→143건이었다. H는 개발 튜닝에 사용하지 않았다.
- 대역 원장·캐시와 실제 보조 PC의 동기화 거부를 검증했다. 전체 비DB 1,510 통과·69 건너뜀이다.

**남은 문제 및 자료**

- 메인 PC 사본이 최신 SHA와 일치하는지 확인할 수 없어 신규 유료 호출 0건이다. 원본 원장과 Phase 9 승인 SHA를 유지했고 Phase 9 코드 지문은 동결 당시 Git 소스에서 재현했다. 필요한 파일과 재개 명령을 기록했다. [Solar 재개 보고서](MAPPING_SOLAR_PAID_RESUME_20261126.md).

### 2026-11-26 — 업스테이지 공식 정산 가드 및 실제 Solar 독립 검증

**Git**

- 시작 Commit `3a45033`, 원격 main과 일치. 완료 Commit은 별도 승인 대기다.

**작업 및 검증**

- 메인 PC ZIP의 원장 SHA, 기존 캐시 2,081개, Phase 8 추가 30개를 검증하고 보조 PC 기존 원장을 백업했다. 원본 원장과 Phase 9는 보존했다.
- 공식 CSV 조정 기록에서 VAT 환산 USD 1.826478676과 공용 잔액 USD 18.173521324를 고정했다. 과거 미확정 USD 7.8826은 귀속이 명확해질 때까지 공용 노출액으로만 유지했다. 체크포인트 이후 계산과 신규 예약을 분리하고 USD 20/3 및 개발·평가 예산 회귀를 검증했다.
- 합성 G 132건과 H 360건의 신규 요청을 실시했다. 검증 응답 473건, Preview 타임아웃 18건, 미종결 1건, 요청 SHA 중복 0건이다. 미확정 요청을 재전송하지 않았다. 계산액과 미확정 예약 합계 USD 0.0960719122다.
- 개발에서 선정한 Mini→Pro는 독립 H에서 551정답·24오추천·204 HOLD였다. Pro 단독은 552정답·9오추천·214 HOLD로 정밀도 98.40%를 기록했다. 전체 비DB 1,515 통과·69 건너뜀이다.

**남은 문제 및 자료**

- 독립 HOLD·Recall 목표 미달, 운영 반영 보류. 신규 사용량의 공급사 CSV 청구 검증은 후속 정산에 남겼다. [Solar 실제 결과와 비용 근거](MAPPING_SOLAR_LIVE_AND_SETTLEMENT_20261126.md).

### 2026-11-26 — 로컬 우선 컬럼 매핑과 표적 Solar 비교

**Git**

- 시작 Commit `3a45033`, 원격 main과 일치. 완료 Commit은 별도 승인 대기다.

**작업 및 검증**

- 고정 H에서 로컬 모델·Solar 캐시를 전수 비교하고 Pro의 HOLD 214개와 오추천 9개를 대조했다. 이훤 자료·개발 특징 2,312열로 문서 그룹 검증을 포함한 라우터를 학습했다.
- H 실측 159요청에서 묶음·개별·업무 문맥·Mini를 비교했다. 명시 열 ID와 보류 보존을 적용한 업무 관계 정책은 기존 319정답을 모두 유지하고 총 338정답·46오추천·415 HOLD였다.
- 봉인 I에서 하이브리드 406정답·52오추천·255 HOLD, Pro 비교 513정답·10오추천·171 HOLD였다. 하이브리드는 222/850열, 93/100문서를 호출해 비용 6.38%를 줄였다. 총 신규 요청 352건 모두 수신, 과금 계산 USD 0.10981388, 비DB 1,518 통과·69 건너뜀.

**남은 문제 및 자료**

- 독립 목표 미달로 운영 적용 보류. 등록 계약·기존 원장·Phase 9 자료를 유지했다. [H와 독립 I의 비교·비용·지문](MAPPING_LOW_COST_HYBRID_20261126.md).

### 2026-11-27 — 고정 H 추천 병목과 Pro 중복 HOLD 개선

**Git**

- 로컬 시작 `main` `3a45033`. fetch 결과 `origin/main` `e6b540e`. 공통 진행 문서에 미커밋 변경이 있어 로컬 fast-forward를 보류했다. 완료 Commit은 승인 대기다.

**작업 목적·구현**

- 후보 쌍대 순위와 추천 여부를 분리했다. 이훤·A~F 2,311열의 OOF 기반 학습, G 양식군 보정, HGB Hard Negative, 업무·필드 검증기를 비교했다.
- 61개 추천 기준·25개 후보 순위·4개 공동 배정·1개 포맷 제한을 전수 대조했다. 열별·Hungarian·BOM 관계 MILP 및 과거 Pro 5가지 표적 프롬프트 응답을 재계산했다.
- Pro HOLD 214개를 원응답과 대조해 모델 보류 180·정답 후보 차단 22·오답 후보 제거 12로 나눴다. 검증을 통과한 중복 주장 8개를 복구했다.

**검증과 결정**

- 고정 H 무료 HGB는 473정답·41오추천·258 HOLD이며 이전 정상 추천 462개를 보존했다. 보정한 Pro 캐시 90문서 550/16/208, 전체 120문서 560/9/206이다.
- 신규 API 요청 0, 원장 지문 동일, 집중 회귀 31개 통과, 비DB pytest 1,532개 통과·69개 건너뜀. 팀원 담당 코드와 기존 실험 결과를 보존했다.

**남은 문제·관련 자료**

- 목표를 함께 만족하는 정책이 없어 운영 적용을 보류했다. 기존 표적 프롬프트의 공통 범위는 18문서, 54열이며 전체 214건으로 확대 해석하지 않는다. [감사·실험·비용 보고서](MAPPING_FIXED_H_BOTTLENECKS_20261127.md).

### 2026-11-27 — 기업형 컬럼 매핑 선행연구와 상용 서비스 기술 조사

**Git**

- 로컬 시작 `main` `3a45033`. fetch 결과 `origin/main` `e6b540e`. 로컬 미커밋 진행 문서와 원격의 변경 파일이 겹쳐 fetch까지만 수행했다.

**작업과 확인**

- Magneto·JevNexus·Microsoft LSM·Matchmaker·Sato·Doduo의 원문과 공개 재현 자료를 확인했다. 공개 코드에서 논문·README 대비 실험 경로 차이를 기록했다.
- Flatfile·OneSchema·Dromo·SAP Migration Cockpit·Power Query의 확정 매핑 이력, 사용자 확인, 변환·검증 계약을 공식 문서 및 공개 코드와 대조했다.
- 반복 양식의 승인 이력 재사용, 산업 필드별 반대 근거, 의미 판정 후 적합성 검사, 잔여 열의 문서당 외부 호출을 후속 우선순위로 정리했다.

**검증과 남은 문제**

- 연구 보고서와 진행 문서만 갱신했다. 새 학습, 모델 실행, 제품 API 호출, 평가셋 변경은 없으며 성능 개선은 미검증이다. Commit·Push는 별도 승인 대기다. [공개 근거 및 적용 설계](MAPPING_TECHNICAL_RESEARCH_20261127.md).

### 2026-11-27 — 선행연구 기반 고정 H 컬럼 매핑 실증

**Git**

- 시작 `main` `3a45033`. fetch 결과 `origin/main` `e6b540e`. 공통 문서에 로컬 변경이 있어 fetch까지만 수행했다. 이번 변경은 로컬에 있다.

**작업 목적과 구현**

- 무료 추천의 과다 HOLD를 줄이는 데 집중했다. `scripts/*mapping_literature*.py`에 Hard Negative 학습, 표 단위 attention·관계 점수·CRF, 후보별 근거 검증, 범위가 일치하는 사용자 확정 이력과 앵커 검토 로직을 추가했다.
- 기존 H·등록 계약을 유지했다. 이훤 자료와 A~F 2,311열로 학습하고 G에서 무료 정책을 먼저 확정했다. 동일한 H 평가 함수로 비교하고 Pro 원응답을 캐시로 재평가했다.

**검증과 기술적 결정**

- G 선택 무료 정책의 H 결과는 476정답·41오추천·255 과다 HOLD다. H 개발 비교에서는 표 문맥 보강 508/41/223, Pro 캐시의 이중 근거 보강 589/9/177을 기록했다. 사용자 확정 이력과 앵커 결과는 시뮬레이션으로 기록했다.
- 집중 회귀 18개, 전체 비DB pytest 1,539개 통과·69개 건너뜀. 가격 검증일 만료로 신규 호출은 0건이다. 기존 연구 원장과 Phase 9 자료를 유지했다.

**남은 문제와 관련 자료**

- 자동 추천 목표 미달로 운영 적용을 보류했다. 비교한 24건의 신규 Pro 프롬프트는 가격 검증일 갱신 이후 재검증해야 한다. [구현·실패 열별 분석·비용 보고서](MAPPING_LITERATURE_IMPLEMENTATION_20261127.md).

### 2026-11-27 — 행 관계 학습과 Solar 실호출 후속 검증

**Git**

- 시작 `main` `3a45033`. fetch 결과 `origin/main` `e6b540e`. 공통 문서에 미커밋 변경이 있어 fetch까지만 했다. 이번 변경은 로컬에 있다.

**작업 목적과 구현**

- 기존 H·등록 계약·채점기를 유지했다. `scripts/mapping_literature_relational.py`에 실제 행의 증거를 이용한 attention과 검증된 교사 후보의 가중 재학습을 추가했다. 기존 무료 오추천 41건과 HOLD 223건을 열별로 감사했다.
- 기존 연구 호출기의 검증일을 갱신하고 승인된 가드로 Pro·Mini·Preview의 전문, 필드 역방향, 전체 표, 관계 증거를 일곱 단계에서 실제 비교했다. 후보 범위를 바로잡은 동일 스키마 대조를 별도로 실행했다.

**검증과 기술적 결정**

- 무료 보존형 관계 모델 547/41/184, G 선택 교차검토의 H 결과 564/35/182, 고정 H 고정밀 유료 조합 695/14/70이다. 목표 동시 충족은 없고 H는 개발 비교다.
- 신규 실호출 1,032건 수신, 검증 실패 0건, 게시 단가 VAT 포함 환산 USD 0.1476368586이다. 원장에 보수 정산 USD 0.2871256586을 추가했고 과거 원장 접두부를 확인했다. 전체 비DB pytest 1,544개 통과·69개 건너뜀.

**남은 문제와 관련 자료**

- BOM의 중복 필드 및 변환 대상 구분, 유료 호출 의존도, 신규 양식에서의 검증이 남았다. 운영 적용과 Commit·Push는 보류했다. [실험·비용·열별 감사 보고서](MAPPING_LITERATURE_FOLLOWUP_20261127.md).

### 2026-11-27 — 유사 문서 근거 범위와 단계별 Solar 라우팅 검증

**Git**

- 시작 `main` `3a45033`, fetch 결과 `origin/main` `e6b540e`. 기존 공통 문서와 미커밋 작업을 보존했다.

**작업 목적과 구현**

- 기존 H·I와 성공 정책 1,751개 입력의 지문을 기록했다. 같은 조직·스키마·업로드의 고유 문서만 근거로 쓰는 오프라인 정책과 H 단건·묶음·이력·충돌 시험을 구현했다.
- 다른 학습 양식의 역할 예시를 쓰는 로컬 모델을 추가 학습했다. 합성 H 24문서의 대표 열을 Mini·Preview 실호출로 비교했고 대표 문서 Preview 이후 충돌 문서만 Pro로 올리는 비용 경로를 재생했다.

**검증과 기술적 결정**

- H 무료 613/31/132, 최소비용 목표 경로 71문서·135회에서 735/14/26, 기존 정답 보존 우선 79문서·173회에서 742/11/22다. 단건과 조직·스키마 변화, 두 문서의 오류가 겹친 시험을 따로 비교했다.
- 신규 API 48응답의 게시 요율 VAT 포함 추정 USD .002272006. 공용 원장과 기존 연구 원장 접두부를 대조했다. 전체 비DB pytest 1,551개 통과·69개 건너뜀.

**남은 문제와 관련 자료**

- 이전 I는 재사용 평가다. Phase 9 원본은 현재 보조 PC에서 확인되지 않았다. 신규 양식 단건, 보수적인 오류 전파 차단 조건에서의 목표, 실제 운영 검증이 남았다. Commit·Push와 운영 적용은 보류했다. [검증 보고서](MAPPING_GENERALIZATION_AND_ROUTING_20261127.md).

### 2026-11-27 — H·I 단건 일반화와 Solar 방향 비교

**Git**

- 시작 `main` `3a45033`, fetch 결과 `origin/main` `e6b540e`. 겹치는 공통 문서의 미커밋 변경을 보존했다.

**작업 목적과 구현**

- H/I 원본과 기존 묶음·가중치·응답을 동결하고 단일 판별기 및 기존 로컬 전체 체인을 같은 조건으로 재현했다.
- 관측된 값의 스케치, 표 관계, 학습 표현 교란과 양식군 분리를 추가하고 G에서 무료 정책을 정했다. 동일 합성 표에서 Solar 직접·역방향·같은 파일 내의 역할 충돌 재판정을 비교했다.

**검증과 기술적 결정**

- G 선정 무료 단일 판별은 H 464/12/292, I 447/11/235다. 새로운 단건 고정밀 조합은 H 712/14/53, I 662/10/25다. I에서 기존 고정밀 정답 650개를 모두 보존하고 12개를 복구했다. H와 독립 일반화는 목표 달성이 확인되지 않았다.
- 신규 합성 API 1,159회 모두 응답했고 VAT 포함 토큰 비용 추정 USD .1115214408이다. 공용 원장·기존 연구 원장·H/I 원본 및 새 모델 지문을 확인했다. 전체 비DB pytest 1,556개 통과·69개 건너뜀, 변경 파일 보안 검사 검출 0개다.

**남은 문제와 관련 자료**

- H 단건 Recall·HOLD, 실제 기업 양식 검증과 목표를 유지하는 단건 저비용 경로가 남았다. Phase 9, 운영 적용과 Commit·Push는 보류했다. [단건 일반화 실증 보고서](MAPPING_SINGLE_DOCUMENT_GENERALIZATION_20261127.md).

### 2026-11-27 — H·I 단건 매핑 목표 달성 및 동결

**Git**

- 시작 `main` `3a45033`, fetch 후 `origin/main` `e6b540e`. 공통 문서 변경이 겹쳐 기존 미커밋 작업을 보존했다. 완료 커밋과 Push는 별도 승인 대기다.

**작업 목적과 구현**

- 고정 H의 HOLD 53건·오추천 14건과 I의 35건을 원응답·등록 계약·후보 점수·행 관계까지 대조했다. 재고 합산의 유일성을 정확 소수로 검증하고, 동일 파일에서 의심되는 표준 역할을 Solar Pro로 후보별 확인했다.
- `scripts/optimize_mapping_single_document.py`, `scripts/train_mapping_single_verifier.py`, `scripts/evaluate_mapping_single_optimization.py`에서 단건 증거, 양식군 OOF Hard Negative 및 재생·동결을 구현했다. `backend/tests/test_mapping_single_optimization.py`에서 단건 격리·응답 오류·등록 계약을 검사했다.

**검증과 기술적 결정**

- 최종 H 734/14/31, I 672/10/15로 정밀도·Recall·과다 HOLD 목표를 충족했다. 기존 H 712, I 662 정답을 모두 보존했다. 신규 무료 판별기는 공통 무료 단계 교체 성능에 도달하지 못했다.
- Solar Pro 합성 요청 162건 성공. VAT 포함 게시 요율 추정 USD 0.025690005, 보수 원장 계산 USD 0.05138001. 원장 접두부와 기존 캐시, 정책 동결 지문을 검증했다. 전체 비DB pytest 1,562개 통과·69개 건너뜀.

**남은 문제와 관련 자료**

- H에 작업 지시표를 BOM 문서 키로 판단한 신규 오추천 1건이 있다. 반복 사용한 H/I는 개발·회귀이며 신규 기업 양식과 실운영 비용은 미검증이다. Phase 9, 운영 코드, Commit·Push는 별도 승인 대기다. [단건 최적화 보고서](MAPPING_SINGLE_DOCUMENT_OPTIMIZATION_20261127.md).

### 2026-11-27 — AI 컬럼 매핑 연구 종료 및 운영 적용 계획

**Git**

- 로컬 `main` `3a45033`, fetch 확인 `origin/main` `e6b540e`. 공통 문서의 기존 미커밋 변경을 보존했다. 완료 Commit과 Push는 별도 승인 대기다.

**작업 목적과 구현**

- 동일 평가셋의 개선 수치, 무료·유료 기술 선택, 실패와 비용 근거를 종합했다. 운영 백엔드, 계약과 프론트엔드를 읽기 전용으로 대조해 단건·묶음·향후 이력의 처리 흐름을 설계했다.
- 기존 183개·1,751개 참조 목록을 검증하고 별도 인계 manifest에 정적 의존 소스 203개와 의존성 버전을 기록했다. 기존 평가, 가중치, 응답 캐시와 원장은 보존했다.

**검증과 기술적 결정**

- 저장된 수치 H 단건 734/14/31, I 단건 672/10/15, H 묶음 742/11/22가 동결 기준과 일치한다. 이번에는 모델 학습·신규 API 호출 및 제품 회귀 실행 없이 문서와 파일 지문을 검증했다.
- 운영 전 단계의 우선순위는 기존 API·등록 계약 보존, BOM·재고 로컬 검토, 조직 인증과 운영 한도, 기업 블라인드 검증이다. 유료 응답에 의존했던 합성 수치는 운영 단가·일반화로 집계하지 않는다.

**남은 문제와 관련 자료**

- 공통 단건 앵커와 합성 표본을 제외한 입력 계약의 효과를 검증해야 한다. 실제 기업 파일 외부 전송과 운영 적용은 승인 대기며, Phase 9는 현 PC에 원본이 없어 미실행이다. [연구 최종 보고서](MAPPING_RESEARCH_FINAL_REPORT_20261127.md) · [운영 통합 계획](MAPPING_PRODUCTION_INTEGRATION_PLAN_20261127.md).

### 2026-11-27 — 기존 개발 PC용 컬럼 매핑 연구 인계

**Git**

- 로컬 기준 `3a450335a2cf2010190a2687e7e0b02776d48c84`, 알려진 원격 `e6b540ec2b4c33b9349e9cc3259ccb91d765aa12`. Commit·Push는 별도 승인 대기다.

**작업 목적과 구현**

- 연구 자산과 코드 작업본을 별도 경로의 인계 ZIP에 묶고, 파일별 원래 경로와 SHA-256, 로컬 재현 명령을 기록한다. 연구와 무관한 변경, 비밀 설정, 실제 기업 관측 자료는 제외한다.

**검증과 기술적 결정**

- 인계 검증은 ZIP CRC, 압축 해제 파일과 원본의 SHA-256, 필수 자료, 비밀정보 검사, 캐시 전용 재현으로 구성한다. 원장과 캐시는 기록된 각 버전으로 비교하며 기존 개발 PC의 원장에 자동 합산하지 않는다. 결과의 근거는 인계 링크로 별도 전달한다.

**남은 문제와 관련 자료**

- 메인 PC의 Phase 9 원본과 현재 로컬·원격 변경 차이를 확인한다. 공통 단건 앵커, 기업 데이터 로컬 검증과 운영 권한·비용 연결은 별도 후속 작업이다. [연구 최종 보고서](MAPPING_RESEARCH_FINAL_REPORT_20261127.md) · [운영 통합 계획](MAPPING_PRODUCTION_INTEGRATION_PLAN_20261127.md).

### 2026-11-28 — 메인 PC 컬럼 매핑 연구 복원 및 재현

**Git**
- 시작 기준 `e6b540ec2b4c33b9349e9cc3259ccb91d765aa12`, `main` 및 `origin/main` 일치. 인계 재현 사본의 기준은 `3a450335a2cf2010190a2687e7e0b02776d48c84`다. 로컬 작업 기록이며 Commit·Push는 수행하지 않았다.

**작업 목적과 구현**
- 인계 ZIP 7,194,041,204바이트와 23,295파일을 CRC·SHA-256·manifest로 검증했다. 신규 연구 파일 13,963개를 복원했고 같은 경로의 바이트 차이 38건은 양쪽 버전을 보존했다. 중복 캐시 4,192개는 기존 응답을 참조한다. 비공개 근거는 저장소 바깥 `.mapping-handoff-20261127`의 대조·복원 로그 및 메인 캐시 백업에 남겼다.

**검증과 기술적 결정**
- Python 3.11.9, PyTorch 2.6.0 CPU에서 동결 목록 1,751개·183개와 체크포인트 3개를 검증했다. 정확 추천/오추천/과다 HOLD는 H 단건 734/14/31, I 단건 672/10/15, H 묶음 742/11/22다. 컬럼 예측 결과 960/850/960열과 원본 출력 파일의 바이트가 일치했다.
- 기존 메인 원장 2,119건과 별도 연구 3,552건의 요청 지문이 겹치지 않는다. 공용 내부 계산·예약 USD 9.9206763700, 별도 연구 내부 계산·예약 USD 0.8147412482를 원래 근거별로 보존한다. 공식 정산 증빙의 세전 USD 1.66043516은 내부 추정 및 미확정 예약과 별개다. 캐시 11,917개 파일에서 고유 응답 5,644건을 확인했고 응답 본문 및 공급사 ID 충돌은 0건이다.
- Phase 9 Selection/Risk/Holdout 50/50/200문서와 승인용 지문, 기준 코드·원장·150건 요청 계획을 대조했다. 실제 Phase 9 평가 및 신규 API 호출은 미실행이다. PostgreSQL 16.6의 개발 및 회귀 DB `0010`을 읽기 전용으로 확인했다. 운영 코드와 DB 데이터 변경은 없다.
- 인계 테스트를 기본 환경에서 수집할 때 연구 패키지 누락 오류 17개를 확인했다. 연구 환경에서 공용 원장 호환성 테스트 1개는 인계 사본에서 통과했고 메인 코드에서는 `study_ledger` 부재로 실패했다. 새 연구 테스트를 격리한 뒤 기존 테스트 1,492개를 수집했고, Python 연구 소스 구문 검사 129개, 문서 경로 검사 315개, `git diff --check`가 통과했다. 전체 pytest 실행은 미실시다.

**남은 문제와 관련 자료**
- 인계본 공용 원장 코드에 의존하거나 선택 연구 환경이 필요한 테스트 23개는 활성 테스트 경로와 격리했다. 기존 코드와 해당 테스트의 바이트는 보존했다.
- H·I의 초기 앵커가 달라 운영용 공통 단건 정책과 기업 신규 양식 검증이 필요하다. 최초 검토 범위는 BOM·재고 XLSX의 읽기 전용 추천이다. [연구 결과](MAPPING_RESEARCH_FINAL_REPORT_20261127.md) · [운영 계획](MAPPING_PRODUCTION_INTEGRATION_PLAN_20261127.md)

### 2026-11-28 — AI 컬럼 매핑 공통 단건 정책 및 운영 준비

**Git**
- 시작 기준 `e6b540ec2b4c33b9349e9cc3259ccb91d765aa12`. `main`과 `origin/main` 일치. 연구·공통 문서의 기존 미커밋 변경을 보존했다. Commit·Push는 미실행이다.

**작업 목적과 구현**
- `scripts/evaluate_mapping_common_policy.py`에 기존 H·I 원본 XLSX의 공통 파싱·표본 추출·CPU 체크포인트·등록 적합성 검사·요청 SHA 캐시 검토를 추가했다. 이전 예측 앵커와 정답을 판정에 사용하지 않는다. 인계 차이 21건과 줄바꿈 17건은 양쪽 버전을 유지했다.

**검증과 기술적 결정**
- H·I 220문서에서 공통 v1의 정확/오추천/과다 HOLD는 H 653/18/102, I 626/20/56이다. 기존 동결 비교는 보존했다. Solar 검토 대상 H 107/120, I 82/100, 정확 SHA 캐시 499/567, 신규 호출 0건이다. 공통 정책은 품질 목표에 미달하여 기존 `recommend()`를 유지한다.
- 기존 비DB 전체 1,423개 통과·0개 실패·69개 SQL 건너뜀. 격리 연구 23개 파일의 테스트 139개 모두 통과. 일반 환경에서 선택 연구 패키지 누락으로 건너뛴 4개도 분리 의존성으로 실행했다.
- Phase 9의 7개 파일 SHA·요청 계획을 보존했다. 기존 분할의 독립성은 전체 학습·교사 출처 비교 뒤 판정한다. 이번 범위에서 Phase 9 추론, DB 쓰기, 운영 API 및 팀원 코드 변경은 없다.

**남은 문제와 관련 자료**
- 연구 v1의 잠긴 오추천을 반증할 수 있는 공통 판정과 낮은 호출률을 개발 자료에서 검증한다. 별도 승인 뒤 Phase 9 및 새 기업 양식의 로컬 평가가 필요하다. [공통 실측·모델 자원·통합·롤백](MAPPING_PRODUCTION_READINESS_20261128.md)

### 2026-11-28 — 공통 단건 컬럼 매핑 v2 구조 검증과 비용 절감

**Git**
- `main` 기준 `e6b540ec2b4c33b9349e9cc3259ccb91d765aa12`. 기존 작업 보존, Commit·Push 미실행.

**작업 목적과 구현**
- 기존 H/I 초기 판정과 v1을 재생해 전체 1,810열의 손실·복구·오추천을 대조했다. 기존 정답에서 H 89열·I 51열을 잃고 H 8열·I 5열을 복구해 순손실 81/46이었다.
- `mapping_common_v2.py`와 `evaluate_mapping_common_v2.py`에서 동일 파싱, 기존 `robust.pt`·정확 관계 HGB, 재고 방향·BOM 반복과 수량 검증을 결합했다. 표 안에서 실제 충돌과 근거 부족만 Preview → Mini → Pro로 올리고, 지문이 동일한 추가 판정을 활용했다. 신규 모델·평가셋은 없다.

**검증과 기술적 결정**
- v2 H 735/0/33, I 681/0/9로 정밀도·Recall·과다 HOLD 목표를 충족했다. 동결 정답 보존 H 723/734, I 671/672. 무료 정확 H 620, I 606. Solar 검토 H 72/120, I 40/100, 359건 보관 응답, 신규 요청 0건. 사례·요청 재현 해시를 별도 연구 결과에 기록했다.
- 집중 역할·제약 테스트 3개와 기존 비DB 1,423개가 통과했다. 69개 SQL은 건너뛰었다. `ruff` 및 `git diff --check`가 통과했다. Phase 9 동결·비용 원장·운영 코드·DB는 보존했다.

**남은 문제와 관련 자료**
- 중복 사용한 합성 H·I 회귀 결과다. 다른 회사 양식·캐시가 없는 조건의 성능은 추가 검증이 필요하다. Phase 9 및 운영 적용은 별도 승인 대기다. [전수 감사·공통 정책·실측 비용](MAPPING_COMMON_POLICY_V2_20261128.md)

### 2026-11-28 — v2 독립 평가 사전 등록과 MVP 통합 준비

**Git**
- `main`과 `origin/main`은 `e6b540ec2b4c33b9349e9cc3259ccb91d765aa12`로 일치했다. 기존 로컬 연구 변경을 보존하고 Commit·Push는 수행하지 않았다.

**작업 목적과 구현**
- v2를 운영 후보로 고정하고 기준 `recommend()`·전처리·프롬프트 SHA, 대상 목록과 평가 규칙을 별도 사전 등록했다. Risk 20·Holdout 80 BOM·재고 문서는 동일한 동결 CSV 관측으로 비교한다. Selection은 기존 9-A 개발 확인에만 사용한다.

**검증과 기술적 결정**
- v2 가중치 두 개와 보관 응답·결과 359건, 기존 9-A 요청 계획과 Phase 9 파일 7개, 두 원장 지문을 확인했다. Lee·A~F·G 418문서와 BOM·재고 대상의 정확한 관측 중복은 0건이다. 로컬 학습·노출 이력 감사이며 Phase 9 추론·채점·Solar 호출은 0건이다.
- 공식 요율과 모델 안내에 따라 무료 비교 USD 0, 합성 유료 검증은 최대 300회·예약 USD 1.49116000으로 계산했다. 12월 3일 Preview 별칭 전환과 실행 직전 요율·가용성 확인이 필요하다.

**남은 문제와 관련 자료**
- 별도 실행 승인이 필요하다. Phase 9 의미 평가와 독립 XLSX 원본 검증, 권한·폴백·비용 관리를 단계로 분리했다. 운영 코드나 DB는 변경하지 않았다. [독립 검증·예산·운영 연결 계획](MAPPING_INDEPENDENT_VALIDATION_PLAN_20261128.md)

### 2026-11-28 — 공통 단건 매핑 v2 Phase 9 독립 검증 실행

**Git**
- 시작 Commit `e6b540ec2b4c33b9349e9cc3259ccb91d765aa12`, `main`. 기존 미커밋 변경을 보존했다. Commit·Push는 미실행이다.

**작업 목적과 구현**
- 사전 등록된 합성 CSV Risk 20·Holdout 80에서 `recommend()`, 무료 v2, Solar 결합을 비교했다. Selection은 제외했다. 연구 실행기 3개로 정답 없는 입력과 실행을 분리하고 동결 모델·정책·기존 원장 SHA를 검증했다. 예측과 요청·원장 증거 296개를 봉인한 뒤 별도 프로세스에서 1회 채점했다.

**검증과 기술적 결정**
- Holdout 정확/오추천/과다 HOLD는 기존 168/0/664, 무료 v2 396/12/424, Solar 결합 460/12/360이다. Solar 결합의 정밀도 97.46%·Recall 55.29%·과다 HOLD율 43.27%로 세 기준에 미달했다. 전체 오추천 14열은 BOM 문서 키를 구성 자재로 판단한 사례다. 정상 HOLD 320열과 변환 필요 10열의 부적절한 직접 추천은 0건이다.
- 실제 송신 88회·40문서, 보수 예약 합계 USD 0.11989439, 공개 실적 요율 추정 USD 0.0090420902, 보수 원장 USD 0.0168517602이며 이번 미확정 예약은 0이다. 기존 비용 원장과 Phase 9의 동결 원본·9-A 계획을 보존했다.
- 기존 추천·Phase 9 계획·v2 집중 테스트 20개 통과, 실패·건너뜀 0. 기존 Starlette deprecation 경고 1개, 전체 및 DB 회귀는 미실행이다.

**남은 문제와 관련 자료**
- 운영 적용을 보류하고 `recommend()`를 유지한다. BOM 문서 키 혼동과 검토 대상에서 빠진 매핑 가능 열은 별도 승인된 개발 연구에서 다룬다. CSV 검증은 독립 XLSX 범위·셀 표현·실기업 일반화 결과를 포함하지 않는다. [실측 결과·지문·비용·운영 판단](MAPPING_INDEPENDENT_VALIDATION_RESULT_20261128.md)

### 2026-11-29 — Phase 9 실패 전수 감사와 태스크별 Solar 상한

**Git**
- 시작 Commit `e6b540ec2b4c33b9349e9cc3259ccb91d765aa12`, `main`. 기존 로컬 연구 변경을 보존했다. Commit·Push는 미실행이다.

**작업 목적과 구현**
- 기존 독립 점수·296개 봉인 증거·동결 정책과 가중치·원본 및 비용 원장을 확인했다. 연구 실행기와 분석 코드로 기존 100문서와 동일 본문 300건의 모델별 응답을 수집·대조했다. 기존 캐시 88건을 재사용하고 212건을 신규 호출했다. Phase 9 채점 이후의 데이터는 병목 진단에만 사용했다.

**검증 결과와 기술적 결정**
- 기존 오류 480열 중 검토 제외 457, 등록 가드 20, 모델 합의 차단 2, 로컬 순위 열세 및 Solar 근거 없음 1이다. BOM 키 14개는 동일 역할 혼동이고, 전수 모델이 정답을 제시한 13건도 기존 고신뢰 오답 보존에서 멈췄다.
- 모델별 가드 적용 정확/오추천/HOLD는 Preview 915/20/121, Mini 816/22/217, Pro 923/21/111이다. 후보별 교차검증 943/31/83과 등록 가드 적용 Oracle 1,020/1,040을 구분했다. 교차검증도 목표 미달로 v2 운영 적용을 보류한다.
- 새 요청의 VAT 포함 공개 요율 추정 USD 0.0331643378, 보수 원장 USD 0.0646939458, 미확정 0이다. 집중 비DB 20통과·0실패·0건너뜀, 기존 Starlette 경고 1개다.

**남은 문제와 관련 자료**
- 비교 가능한 기존 개발 자료에서 검토 누락, 높은 확신의 BOM 역할 혼동, 문서 접두사로 인한 가드 차단을 각각 검증하고 정상 HOLD를 보호한다. 기존 CSV는 독립 XLSX 형식 검증 근거로 사용하지 않는다. [실패 전수·선행연구·모델 성능 상한](MAPPING_PHASE9_FAILURE_ANALYSIS_20261129.md)

### 2026-11-29 — 후보별 업무 역할 검증과 Preview·Pro 단계형 추론

**Git**
- 시작 Commit `e6b540ec2b4c33b9349e9cc3259ccb91d765aa12`, `main`과 최신 `origin/main` 일치. Commit·Push는 미실행이다.

**작업 목적과 구현**
- 기존 Lee/A~F 99양식군·2,311열의 보관 OOF로 무료 후보 선택 기준을 검증했다. 가중치 변경 없이 후보별 긍정·반대 근거, 적합성 가드, 표 단위 공동 배정, 무료 → Preview → 선택적 Pro 연구 경로를 구현했다. 동일 동결 H·I·Phase 9의 320문서와 정확 지문 보관 응답으로 재생했다.
- 검토 누락 457열은 로컬 점수 333, 점유 역할 제외 111, 고신뢰 모델 동의 13이었다. 기존 77열 Oracle 격차 및 정상 HOLD 오추천 17열을 전수 대조했다.

**검증 결과와 기술적 결정**
- 단계형 Phase 9 개발 재생 1,029/0/11, 기존 정답 560/560, 정상 HOLD 320/320과 변환 10/10 보호다. 동일 경로 H 686/6/78, I 623/4/64의 회귀가 남아 운영 적용을 보류한다.
- Phase 9는 전수 200회와 동등한 개발 비교 성능을 147회 경로로 재생했다. 요청 추정 비용 USD 0.0203392464, 신규 외부 호출·지출 0이다. 연구 예측·정책 지문과 원본 원장을 분리해 보존했다.
- 집중 비DB 테스트 25통과·0실패·0건너뜀. 기존 Starlette 경고 1개, 운영 코드·DB·API 계약 및 기존 동결 자료는 유지했다.

**남은 문제와 관련 자료**
- H·I의 보관 근거 차이와 후보 선택 영향을 분리하고, 기존 정답 및 정상 HOLD를 보존하는 범위를 평가한다. Phase 9 재생은 신규 독립 성능이 아니다. [후보 판별·실험·성능·비용](MAPPING_CANDIDATE_SELECTION_OPTIMIZATION_20261129.md)

### 2026-11-29 — 양식군별 근거 결합과 무료 우선 위임 검증

**Git**
- 시작 Commit `e6b540ec2b4c33b9349e9cc3259ccb91d765aa12`, `main`과 최신 `origin/main` 일치. Commit·Push는 미실행이다.

**작업 목적과 구현**
- 동결된 두 정책의 판단을 열별로 대조했다. 최종 선택 합집합 Oracle은 H 737, I 682, Phase 9 1,029다. 새 코드는 파일 및 평가 자료 이름 없이 역할 근거·표 공동 배정·동일 모델 중복 지지 제거를 적용한다. 일치만 수용, 동일 가중 합집합, 근거 결합, OOF 보정 및 무료 우선 위임을 비교했다.
- Lee/A~F의 2,311열·99양식군 기존 OOF에서 역할 후보 8,590개로 일반·그룹 가중 보정기를 검증했다. 기본 모델과 평가 자료는 동결했다. 일반 가중이 최악 그룹 Brier에서 낮았으며 보정기는 H·I·Phase 9 재생 결과를 바꾸지 않았다.

**검증 결과와 기술적 결정**
- 근거 결합은 H 736/1/31, I 682/0/8, Phase 9 1,028/1/11으로 세 전체 기준을 충족했다. 정상 HOLD 584열과 변환 98열을 모두 보호했다. 최저 양식군 Recall은 79.41%·94.87%·91.07%였고 무료 우선의 H·I Recall은 90.89%·92.75%였다. 운영 적용을 보류한다.
- 보관 응답만 사용했으며 신규 API 요청·비용 0이다. 실제 파서의 동등 CSV/XLSX 관측 단위 검증을 포함한 비DB 집중 테스트 28개 통과, 0 실패, 0 건너뜀이다. 기존 Starlette 경고 1개가 있었다.

**남은 문제와 관련 자료**
- 최저 H·I 양식의 후보 누락 및 근거가 강한 두 역할 간 충돌을 검증한다. 무료 처리 비용을 줄이며 최저 그룹 성능을 보존하는 근거는 아직 없다. 세 패널의 점수는 개발·회귀 결과다. [상호 보완성·양식군 성능·연구 근거](MAPPING_DOMAIN_GENERALIZATION_20261129.md)

### 2026-11-29 — 후보 검색과 무료 모델의 양식군 검증

**Git**
- 시작 Commit `e6b540ec2b4c33b9349e9cc3259ccb91d765aa12`, 브랜치 `main`, `origin/main`과 일치. Commit·Push는 미실행이다.

**작업 목적과 구현**
- H 최저 양식군을 후보 누락·순위·업무 가드·최종 선택으로 분해했다. `scripts/mapping_retrieval_local.py`와 두 재생 및 학습 스크립트에서 스키마 Sparse, 문맥 Dense, hard negative, Hybrid, 후보별 HGB, 그룹 가중, 기존 G 자료·교사 가중을 비교했다. 기존 99양식군을 5폴드로 검증하고 H·I·Phase 9 학습 격리를 유지했다.

**검증 결과와 기술적 결정**
- H `fixture-kit`의 과다 HOLD 14열은 기존 모델 Top-3에 모두 있었고 역할 충돌 가드로 차단됐다. 개발 검색 Top-3 1,296→1,460/1,461, 기존 무료 경로의 정답 보충 H +0·I +1·Phase 9 +2열이다. 새 단계형의 Phase 9 비용 감소는 보관 응답 기준이며 동일 경로의 H·I 품질 미달로 전체 결합 교체를 보류한다.
- Windows CPU 집중 비DB 테스트 31통과·0실패·0건너뜀. 기존 Starlette 경고 1개. 전체 서비스·DB 회귀는 미실행이다. 동결된 전체 결합 H 736/1/31·I 682/0/8·Phase 9 1,028/1/11과 정상 HOLD 584열·변환 98열 보호를 재현했다. 기존 원장과 봉인 자료가 일치했고 신규 API 호출·비용 0이다.

**남은 문제와 관련 자료**
- 전체 근거 결합과 운영 추천을 유지하고 추가 모델 학습을 종료한다. H 역할 판별과 I 숫자 로케일 확인은 그대로 남는다. Phase 9·H·I 점수는 재사용한 개발·회귀 결과다. [검색 병목·실험·CPU 및 비용](MAPPING_RETRIEVAL_AND_LOCAL_MODEL_OPTIMIZATION_20261129.md)

### 2026-11-29 — 읽기 전용 컬럼 매핑 MVP 통합

**Git**
- 기준 Commit `e6b540ec2b4c33b9349e9cc3259ccb91d765aa12`, `main`과 최신 `origin/main` 일치. Commit·Push는 미실행이다.

**작업 목적과 구현**
- 김대영 담당 백엔드에 동결 SketchMatcher·HGB 추론, 등록 가드와 표 안의 근거 결합을 이식했다. 기존 추천의 Top-3 계약 안에서 사용자 확인이 필요한 후보만 추가한다. BOM·재고 XLSX 선택 범위와 서버의 데이터셋 플래그를 적용한다. 명시적 AI 검토는 기존 합성 SHA·전송·비용 가드를 재사용한다.

**검증 결과**
- 비DB pytest 1,432통과·0실패·69건너뜀. 신규 API 회귀 9개를 포함한다. OpenAPI·Schema, TypeScript, Vite 빌드 통과. H·I 기존 220문서에서 같은 관측의 동결 HGB 점수가 일치하고 신경망 최대 차이는 `4.77e-7`이었다.
- PostgreSQL 0010에서 BOM·재고 추천, 기존 추천 복귀와 데이터셋 경계를 확인했다. 실제 Edge 분류·범위 선택·후보·수동 재검증·명시 승인·새로고침을 검증했다. 회귀 DB 바깥 트랜잭션은 롤백했고 개발 DB에 연결하지 않았다. 공급사 오류는 HTTP 대역으로 검증했다. 실제 Solar 신규 호출·비용 0이다.

**기술적 결정과 남은 문제**
- 기본 추천을 유지한다. 기존 React의 일반 등록은 표 전체여서 선택 범위는 추천에만 사용된다. 기업 양식 오프라인 검증, 인증 조직 권한, 실제 정산 및 선택 범위 일반 등록은 후속 과제다. `fixture-kit`의 역할 충돌과 숫자 로케일 보류 기준을 보존하고 신규 학습을 종료한다. [기능 플래그·실제 SQL과 Edge·롤백](MAPPING_MVP_INTEGRATION_20261129.md)

### 2026-11-29 — 매핑 연구와 MVP Git 인계

**Git**
- 시작 Commit `e6b540ec2b4c33b9349e9cc3259ccb91d765aa12`, 브랜치 `main`. 분리한 커밋 제목은 `research: preserve frozen column mapping experiments and replay tools`, `feat: integrate opt-in column mapping evidence fusion`, `docs: publish mapping research and MVP handoff`다.

**작업 목적과 구현**
- 동결 연구 코드와 운영 코드·테스트, 보고서를 분리했다. 새 환경의 pytest가 보존된 연구 모듈을 찾도록 경로를 설정했다. 선택 CPU 의존성 목록과 로컬 가중치 복원·SHA 검증 절차를 추가했다. 가중치·API 캐시·원장·인계 ZIP·환경 파일과 팀원이 관리하는 파일은 공유 변경에서 제외한다.
- 아카이브 지문이 확인된 소스 7개는 파일 끝 공백까지 보존하는 Git 속성을 적용하고, 나머지 7개의 파일 끝 빈 줄만 정리했다.

**검증 결과**
- 전체 비DB 1,432통과·0실패·69건너뜀. OpenAPI·Schema·TypeScript·Vite 통과. 신규 운영·테스트 파일의 기본 Ruff와 동결 연구 소스의 구문·미정의 이름 규칙을 통과했다. 연구 파일의 기존 스타일 진단은 동결 지문 보존을 위해 유지했다.
- 변경 후보에서 인증 정보·기업 자료·대용량 바이너리를 확인하지 않았다. 전체 보안 스캔의 기존 분류기 XLSX 200개와 연락처 형식 후보는 분리 점검했다. 새 변경 후보에 표시된 전화번호 형식은 기존 연구 비용의 소수 표기였다.
- 초기 `Settings`의 두 기능 플래그는 꺼져 있고 기존 5개 유형에서 `recommend()` 응답은 직전 `main`과 일치한다. 전 단계 실제 회귀 PostgreSQL·Edge 경로의 동작 변경이 없다. 이번에는 DB 접근, 모델 학습·외부 AI 호출을 수행하지 않았다.

**남은 문제와 관련 자료**
- BOM·재고 XLSX의 선택 범위 추천을 검증 환경에서만 활성화한다. 운영 전 기업 양식과 조직 권한 검증이 필요하다. [검증·복원·롤백 절차](MAPPING_MVP_INTEGRATION_20261129.md)

### 2026-11-29 — 중간평가 전체 MVP 시연 검증

- Git 시작점은 `5d47dd9568682f98de79cc69be54c573f2a43b45`이며 `main`과 `origin/main`이 일치했다. 이 검증에 따른 변경은 같은 날짜의 전체 서비스 실행 가이드 작업과 함께 반영한다.
- 새 시연 실행기에 루프백 전용 임시 PostgreSQL 16.6, Alembic 0010, React·FastAPI, 동결 로컬 AI 가중치 검증 및 Edge 캡처를 연결했다. 자동 검증과 팀원 수동 실행을 지원한다.
- What-if 화면의 발주 선택을 현재 원장에서 저장된 부모의 `input_snapshot.scheduled_receipts`로 옮겼다. 실제 취소 개정 승인 후에도 부모 잔량을 기준으로 5,000kg과 0kg 조건 변경·저장을 각각 검증했다. 연결되지 않은 공급과 입고가 없는 경우의 안내를 구분했다.
- Edge 11단계와 캡처 13장, 비DB 1,432통과·0실패·69건너뜀, OpenAPI·Schema·TypeScript·Vite 통과다. 별도 전용 회귀 SQL은 롤백 후 63개 테이블 지문이 일치했다. 개발 DB는 사용하지 않았다.
- 시연은 합성 데이터에서 AI 플래그를 활성화하고 실제 Solar 호출을 껐다. 일반 BOM·재고 XLSX 선택 범위는 추천용으로 유지하고, 판매 변환의 선택 범위 저장을 확인했다. [시연 설치·흐름·캡처](MIDTERM_DEMO_READINESS_20261129.md)

### 2026-11-29 — 중간평가 전체 서비스 실행 가이드

**Git**
- 시작 Commit `5d47dd9568682f98de79cc69be54c573f2a43b45`, 브랜치 `main`. 검증한 변경 8개를 `fix: finalize midterm MVP demo and run guide`로 반영한다.

**작업 목적과 구현**
- 팀원이 Windows PowerShell에서 설치부터 실제 시연까지 순서대로 실행할 수 있도록 루트에 Quick Start와 최초 설치·일상 기동을 정리했다. 기존 스크립트를 재사용하고 임시 시연 DB와 데이터를 보존하는 개발 실행의 종료 방법을 명시했다.

**검증 결과**
- 새 로컬 체크아웃에서 Git clone/fetch/ff-only, `bootstrap.ps1`, 기본·AI CPU 의존성의 `pip check`, Git 제외 `.env` 생성, 모델 두 종의 SHA-256 및 로드를 확인했다. 같은 체크아웃에서 DB 비활성 상태로 `backend.ps1`와 `frontend.ps1`를 켜 각각 HTTP 200을 확인했다.
- 기존 프론트 의존성의 npm 감사 결과는 Vite 높음 1건, esbuild 보통 1건이다. 설치는 성공했고 이번 시연 변경에는 의존성 업데이트가 없다.
- 별도의 PostgreSQL 16.6·Alembic 0010에서 `--serve`로 React 200, FastAPI `ok`, 데이터셋 `ACTIVE`를 확인했다. Ctrl+C 종료 로그로 임시 컨테이너와 tmpfs 정리를 확인했다. 기존 개발·회귀 DB에는 연결하지 않았다.

**관련 자료**
- [루트 실행 가이드](../RUN_GUIDE.md) · [전체 Edge 검증과 캡처](MIDTERM_DEMO_READINESS_20261129.md)

### 2026-11-29 — 일반 컬럼 추천의 Solar 근거 결합 연결

**Git**
- 시작 Commit: `fac750a294de4f48db83738027cac83acd3c72c3`
- 완료 Commit: 검토 및 별도 승인 대기. 예정 제목 `feat: integrate live evidence into general column mapping`.
- 브랜치: `main`

**작업 목적**
- 일반 BOM·재고 XLSX 범위 매핑에서 합성 데이터 사용 동의가 있는 경우 전체 근거를 서버가 결합하도록 한다.

**구현 내용**
- `ingest_assistance.py`의 두 기존 라우트에 요청별 동의와 최종 추천 상태를 추가했다. `mapping_fusion_service.py`와 `mapping_fusion_solar.py`에서 직접·역방향·전문·후보별 검토를 결합하고 장애 시 로컬 결과로 복귀한다.
- `upstage_budget.py`와 공용 의존성에 단일 호스트 원자적 비용 원장을 연결했다. 외부 전송은 운영자 합성 확인과 업로드 SHA-256의 쌍을 확인한 뒤 실행한다.

**검증 결과**
- 2026-11-29 보조 Windows PC, 비DB pytest 1,435 통과·0 실패·72 건너뜀. 집중 15개, OpenAPI·Schema, TypeScript·Vite 및 Python 의존성 점검 통과.
- 실제 Chromium의 기존 BOM 파일 분류→표 범위→수동 매핑 검토 1개 통과. 기존 브라우저 모음 8개는 이전 화면 선택자·텍스트가 맞지 않아 실패했다. 모델 대역·HTTP 대역 사용을 실모델·공급사 응답과 구분한다. 신규 Solar 호출 0과 비용 USD 0.

**기술적 결정**
- 운영 요청은 헤더, 집계 형식, 표 관계로 검토 정보를 전달한다. 기존 동결 연구에서 보관된 응답과 셀 예시를 쓴 프롬프트와 차이가 있다. 추천에서 사용자 확정 및 등록·승인 상태를 바꾸지 않는다.

**남은 문제**
- 검증된 가중치 두 개, H·I·Phase 9 원본, 승인된 로컬 키와 합성 출처가 필요하다. 정마나미 담당 화면 연결과 선택 범위 일반 등록 계약, 실공급사 및 별도 개발 PC의 실DB 회귀가 남았다. Git Commit·Push는 별도 승인 대기다.

**관련 자료**
- [통합 보고서](MAPPING_FULL_PIPELINE_INTEGRATION.md) · [실행 가이드](../RUN_GUIDE.md)

### 2026-11-29 — 중간평가 준비용 기존 원본 등록 흐름 연결

**Git**
- 시작 Commit: `fac750a294de4f48db83738027cac83acd3c72c3`
- 완료 Commit: 별도 검토 승인 대기. 예정 제목 `feat: carry reviewed workbook ranges through ingestion`.
- 브랜치: `main`

**작업 목적**
- 기존 inbox 원본에서 문서 분류·적용, 표 범위와 AI 검토, 변환·검증 및 등록 사이의 중단을 제거한다.

**구현 내용**
- `IngestPage`, `IngestAssistPanel`, `SalesTransformPanel`에서 문서 유형과 등록 HOLD를 구분하고, 외부 AI 요청 동의와 표준 데이터 미리보기, 필수 열 보류 사유를 표시한다.
- `ingest.py`, `batches.py`, `batches/service.py`에서 선택 범위와 원본 SHA를 미리보기·등록·재검증·승인에 연결했다. 기존 검증 JSON과 결과 지문을 사용한다.
- Windows CMD 실행 가이드에 기존 의존성과 Uvicorn·Vite 직접 실행 명령을 명시했다.

**검증 결과**
- 보조 Windows PC, 2026-11-29. 실제 Chromium 3개, 비DB API·계약 39개, OpenAPI 스냅샷, TypeScript·Vite 통과. 기존 프로젝트 14개 원본 지문 일치. 기존 판매 원장 18,346행→108개 월수요 미리보기, 오류 0.
- 실모델 가중치 로드 및 Solar 호출, PostgreSQL 승인부터 예측·계획·What-if까지는 미실행이다.

**기술적 결정**
- 원본 XLSX 데이터와 SHA를 보존하고 좌표를 추가한다. 검증 결과가 HOLD면 승인하지 않는다. 신규 합성 원본을 생성하거나 주문 단위·재고 기준일·BOM 식별자를 임의로 채우지 않는다.

**남은 문제**
- 승인된 기존 개발 PC에서 실DB와 검증된 로컬 모델로 단계별 확인이 필요하다. 활성 합성 파일·키·비용 예산을 갖춘 환경에서 실제 Solar 반영을 검증한다. 전체 UI 기존 테스트 이름·구조 수정은 추가 과제다.

**관련 자료**
- [중간평가 검증 및 단계별 결과](MIDTERM_DEMO_READINESS_20261129.md#제출-준비--보조-windows-pc의-기존-inbox-경로) · [실행 가이드](../RUN_GUIDE.md)

### 2026-11-29 — 동결 inbox 원본 확인과 표 탐지 화면 연결

**Git**
- 시작 Commit: `fac750a294de4f48db83738027cac83acd3c72c3`
- 완료 Commit: 검토 및 별도 승인 대기. 예정 제목 `feat: expose detected ranges for midterm ingestion`.
- 브랜치: `main`

**작업 목적**
- `f874ddeb`의 원본 사용을 보장하고 표 탐지와 실제 자료 넣기 화면 사이를 연결한다.

**구현 내용**
- `verify_midterm_corpus.py`에 원본과 기존 계획 보조 자료의 읽기 전용 지문 확인을 추가했다.
- 기존 이훤 탐지 모듈의 좌표를 `xlsx-layout` 응답과 `XlsxRangePicker` 범위 초안에 연결했다. 사용자가 기존 버튼으로 검토 후 적용한다.

**검증 결과**
- 2026-11-29 보조 Windows PC. 원본 XLSX 200개와 기존 보조 자료 14개 지문 일치. Chromium 1개, 비DB API·계약 2개, OpenAPI 스냅샷, TypeScript·Vite 통과. 실제 브라우저에서 사용한 원본은 `BOM_v2.xlsx`다.

**기술적 결정**
- 탐지 후보는 원본 SHA에 묶고 기존 범위 검증·등록·승인 게이트를 유지한다. 새 데이터와 모델을 만들거나 전수 매핑을 측정하지 않는다.

**남은 문제**
- 승인된 개발 PC에서 검증된 모델·서버 키와 격리 PostgreSQL을 준비한 뒤 실제 등록부터 예측·계획·What-if까지 확인해야 한다. 등록에 필요한 근거가 부족한 원본은 HOLD로 유지한다.

**관련 자료**
- [원본 200개 기준 개발 PC 인계](MIDTERM_DEMO_READINESS_20261129.md#원본-200개-기준--승인된-개발-pc-인계)

### 2026-11-29 — 동결 inbox 원본과 격리 PostgreSQL의 실제 브라우저 E2E

**Git**
- 시작 Commit: `fac750a294de4f48db83738027cac83acd3c72c3`
- 완료 Commit: 변경 검토 및 별도 승인 대기. 예정 제목 `fix: verify frozen inbox through the live midterm workflow`.
- 브랜치: `main`

**작업 목적**
- 현재 Windows PC에서 이훤의 `f874ddeb` 원본을 실제 서비스에 올리고, 승인부터 예측과 생산계획·What-if까지 연결한다.

**구현 내용**
- `tests/e2e/run_midterm_demo.py`에 기존 원본과 보조 자료를 쓰는 실행·검증 모드를 추가했다. 전용 임시 PostgreSQL을 확인한 뒤 마이그레이션하고 Uvicorn·Vite의 일반 포트를 사용한다. `tests/e2e/midterm-inbox-browser.mjs`는 Edge의 버튼으로 승인·예측·계획 저장을 실행한다.
- `IngestPage.tsx`에서 판매 변환 이력이 지정한 배치를 ID로 표시하고 변경된 배치 버전의 검증을 다시 읽도록 했다. 별도 월수요 파일이 대기 중인 경우도 확인했다.
- `PlanPage.tsx`에서 What-if 결과에 해당 계산의 조건을 표시한다. 대기 중인 입력을 바꾸면 다시 계산할 때까지 새 조건 저장이 비활성화된다.

**검증 결과**
- 2026-11-29, 현재 Windows PC. Edge + FastAPI + PostgreSQL 16.6(마이그레이션 `0010`) 8단계 통과. Git 원본 XLSX 200개 및 기존 보조 자료 14개 지문 일치. PostgreSQL 읽기 전용 조회에서 승인 10배치, 월수요 498행, 예측 1건·27행, 계획 2건, 변환 원본 5건 확인.
- 비DB pytest 1,436 통과·72 건너뜀. OpenAPI·Schema 11개, TypeScript·Vite, Python 의존성과 `git diff --check` 통과.
- 비DB 브라우저는 현재 화면의 매핑 검사 3개 통과, 이전 진입 화면의 선택자를 참조하는 `shell.spec.ts`·`handoff.spec.ts` 8개 실패. [실행 로그](../.artifacts/midterm-inbox-e2e/non-db-browser.log)

**기술적 결정**
- `ERP_2027-01.xlsx`에서 확인 가능한 제품 한 행만 승인했다. BOM·재고·판매 원본의 필수 근거가 부족한 경우에는 보류를 표시했다. 승인된 기존 프로젝트 판매 원장과 계획 자료로 후속 단계의 출처를 검증했다.
- 새 DB는 별도 임시 컨테이너·loopback 임의 포트·tmpfs에 두고 검증 후 정리했다.

**남은 문제**
- `robust.pt`, `exact-relations.joblib` 및 로컬 `UPSTAGE_API_KEY` 확보 후 같은 PC에서 실가중치 로드, Solar 호출, 근거 결합 반영을 확인해야 한다. 이번 신규 호출은 0회다. Commit·Push는 변경 검토 후 별도 승인 대기다.

**관련 자료**
- [현재 PC의 단계별 증거](MIDTERM_DEMO_READINESS_20261129.md#현재-windows-pc의-격리-postgresql-및-edge-검증) · [실행 가이드](../RUN_GUIDE.md)

### 2026-11-29 — 동결 가중치 복원 확인 및 로컬 E2E 환경 설정

**Git** · `main`, 시작 `fac750a`, Commit·Push 승인 대기.

**작업 목적 및 구현 내용** · Git 제외 루트 `.env`에 모델·PostgreSQL·Solar·예산 설정을 적용했다.

**검증 결과** · 현재 Windows PC에서 운영 로더로 두 모델의 SHA 및 CPU 로드를 확인했다. 원본 200개와 보조 자료 14개 지문 일치, Settings 파싱 통과.

**기술적 결정** · 외부 검토는 E2E에 쓰는 합성 BOM 원본 지문과 해당 데이터셋에 한정했다.

**남은 문제** · 로컬 키 입력 후 실제 Solar 결합 E2E를 검증한다. 신규 API 호출 0회.

**관련 자료** · [실행 가이드](../RUN_GUIDE.md)

### 2026-11-29 — 실제 Solar 및 PostgreSQL 브라우저 검증

**Git** · 시작 `fac750a`, main, Commit·Push 승인 대기.

**작업 목적 및 구현 내용** · 기존 통합 경로를 키 설정 후 현재 PC에서 검증했다.

**검증 결과** · 실제 Edge 8단계 통과. 동결 모델과 Solar 8응답을 결합해 추천 2열 변경. 승인 배치 10건, 예측 27행, 계획 2건을 SQL로 확인하고 격리 DB를 정리했다.

**기술적 결정 및 남은 문제** · 기존 합성 BOM만 전송했다. 내부 원장 USD 0.002269960. 기존 비DB 레거시 UI 회귀 8개는 별도 과제다.

**관련 자료** · [실제 Solar E2E](MAPPING_FULL_PIPELINE_INTEGRATION.md#실제-solar-e2e)

### 2026-11-29 — 실제 서비스 최종 매핑과 화면 회귀 마무리

**Git**
- 시작 Commit: fac750a
- 완료 Commit 조회: `git log main -1 --format=%H --fixed-strings --grep='feat: complete evidence fusion in the live ingestion workflow'`
- 브랜치: main

**작업 목적**
- 실제 추천 화면부터 배치 등록 및 계획 저장까지 검증.

**구현 내용**
- 최종 추천 표시와 동일 원본·범위·수정값 등록 검증. 이전 PPT 화면을 가정한 회귀 8개를 현재 UI 동작에 맞춰 수정. RUN_GUIDE 실행 환경 갱신.

**검증 결과**
- Windows Edge·Solar 3종·CPU 모델·격리 PostgreSQL 8단계 통과. 최종 실행에서 BOM 추천 1열 변경. 승인 10배치, 월수요 498행, 예측 27행, 저장 계획 2건. 브라우저 회귀 11개 및 비DB pytest 1,436개 통과, 72개 건너뜀. TypeScript·Vite 통과.

**기술적 결정**
- 결합 후보와 사용자 입력을 구분해 등록하고 필수 업무 정보가 부족하면 보류한다.

**남은 문제**
- 원본 BOM의 필수 업무 정보 보완 후 승인은 미검증. 200개 전수 평가는 후속 범위.

**관련 자료**
- [최종 통합](MAPPING_FULL_PIPELINE_INTEGRATION.md) · [실행 안내](../RUN_GUIDE.md)

### 2026-11-29 — 원본 XLSX와 DB 스키마 적합성 검토

**Git**
- 시작 Commit: 02c208b
- 완료 Commit 조회: `git log main -1 --format=%H --fixed-strings --grep='docs: assess schema fit against original manufacturing workbooks'`
- 브랜치: main

**작업 목적**
- 기존 비매핑 사유와 업무 원천 정보 보존 요건 구분.

**구현 내용**
- 원본 유형·템플릿별 수치, 필드·테이블 대조, API·엔진 영향과 확장 우선순위를 분석 문서에 기록.

**검증 결과**
- Windows, 2026-11-29. Git blob 200개 일치. 기준 시트 422표·3,605열에서 직접 283·변환 239·비매핑 3,040·확인 43 재집계. 마이그레이션·등록 계약·예측 조회·계획 엔진 정적 대조.

**기술적 결정**
- 원천 사실과 월별 승인 집계를 구분하고 기존 스키마와 계약 유지.

**남은 문제**
- 수주/출하, 창고 범위, BOM 기준량, 능력 시간 기준과 실적 단위를 기업에 확인해야 한다. 실DB·서비스 재실행은 이번 분석 범위 밖.

**관련 자료**
- [업무별 결정표와 템플릿 근거](ORIGINAL_CORPUS_SCHEMA_REVIEW.md)

### 2026-11-29 — 원본 전체의 서비스 추천 전후 비교와 변환 연결

**Git**
- 시작 Commit: 70f5c7e
- 완료 Commit 조회: `git log main -1 --format=%H --fixed-strings --grep='feat: guard direct mapping with source table semantics'`
- 브랜치: main

**작업 목적**
- 동결 원본의 직접 역할, 변환 필요, 비대상 및 빈 업무 열을 운영 추천에서 구분.

**구현 내용**
- 선택 범위 문맥을 적용하고 로컬·Solar 후보의 업무 충돌을 차단. 명시적 사용자 선택을 보호. 수주 자료의 동일 파일·표를 기존 판매 변환 화면에 전달.
- 문자열·로컬·Solar 비교 실행기와 원본 사용자 지정 회귀, 실제 브라우저 변환 연결 검증 추가.

**검증 결과**
- Windows, 2026-11-29. 원본 200개 지문 및 422표·3,605열씩 대조. 업무 유형 선택 조건에서 로컬 직접 271→283/283, 비매핑 오노출 22→0, 변환 명시 0→239/239. Solar 비용·상세 전후 수치는 아래 보고서에 기록.
- 실제 Edge·격리 DB E2E 8단계, Chromium 11개, 비DB 1,444개 통과·72개 건너뜀, 추가 원본 회귀 1개 및 TypeScript·Vite 통과.

**기술적 결정**
- 학습·신규 파일 생성 없이 원본의 관측값과 표 구조로 후보를 검토. 기존 승인 구조, DB 스키마, 계획 엔진 유지.

**남은 문제**
- 업무 유형 자동 분류, 신규 양식의 일반화, BOM·재고·혼합 마스터 변환 및 기업 업무 정의 확인.

**관련 자료**
- [원본 전수 결과 및 측정 조건](ORIGINAL_SERVICE_MAPPING_VALIDATION.md)


### 2026-11-29 — 원본 표의 자동 등록 경로와 근거 기반 변환

**Git**
- 시작 Commit: 5141561
- 완료 Commit: `git log main -1 --format=%H --fixed-strings --grep='feat: route original business tables through verified registration conversions'`
- 브랜치: main

**작업 목적**
- 수동 유형 선택 없이 원본 표에서 등록 경로를 찾고, 근거가 충분한 행을 기존 승인·계획 입력까지 연결한다.

**구현 내용**
- 파일/선택 표 분류와 화면에 동일한 SHA·표 범위를 전달한다. 업무 구조로 BOM·재고·혼합 품목·수주를 구분한다.
- 선택 범위의 미리보기·등록·승인 재검증에서 같은 변환을 실행한다. BOM 기준량·계층·손실률, 재고 수불, 제품/자재 계정을 확인하고 UI에 변환 값과 보류 이유를 표시한다.
- 유형 자동 선택 평가 옵션, 원본 변환 회귀, 실제 승인 배치의 계획 입력 확인을 추가했다.

**검증 결과**
- Windows, 2026-11-29. 원본 200파일·422표에서 직접 첫 후보 283/283, 변환 안내 239/239, 비매핑 노출 0, 검토 보류 43/43. 지원 표 104개에 실제 변환 미리보기를 실행했다.
- Edge·격리 PostgreSQL E2E 8단계 통과. 제품 원본 한 행 승인, 승인 10배치·월수요 498행·예측 27행·저장 계획 2건. 실제 Solar 3종 응답, 대표 BOM 첫 후보 변경 0열.
- 비DB pytest 1,447개 통과·72개 건너뜀, Chromium 회귀 11개, TypeScript, Vite 통과. 비DB 전체와 별도로 실행한 기본 pytest에서는 전용 DB 초기화 승인 게이트 등 DB 관련 68개 설정 오류가 발생했다. 기존 DB를 초기화하지 않았다.

**기술적 결정**
- 원본 구조와 승인 마스터만으로 환산한다. 미상 단위·버전·날짜·할당량을 생성하지 않는다. 원본·분류 모델·DB 스키마·계획 엔진을 보존했다.

**남은 문제**
- 다단계 전개, 창고별 범위, 수주의 판매 인정 기준은 추가 업무 근거가 필요하다. 미검증 외부 양식에 대한 일반화는 확인하지 않았다.

**관련 자료**
- [전수 경로·변환표·브라우저 및 DB 검증](ORIGINAL_SERVICE_MAPPING_VALIDATION.md#자동-분류에서-등록까지-2026-11-29-기준-5141561)


### 2026-11-29 — 사용자 업로드 작업 격리 및 원본 XLSX 브라우저 검증

- 시작 기준 main 7e86038. 데이터셋 선택 없이 빈 작업을 열고 같은 탭의 새로고침에서는 승인 자료를 복원한다. 여러 파일이 같은 등록 유형이면 파일별 범위·추천·검증·승인 상태를 표시한다.
- 예측과 계획은 현재 작업의 승인 입력을 사용한다. 예측 결과는 사용한 승인 배치 ID로 원본 이름을 대조하고, 계획 화면은 선택 기간의 승인 입력 부족과 행 수를 표시한다.
- 실제 Edge와 격리 PostgreSQL에서 원본 200개, 매핑 41회, 제품 1배치 승인, 다른 작업의 해당 배치 조회 404를 확인했다. 승인 월수요는 0행으로 이 자료만 사용한 예측·계획·What-if는 미실행이다.
- 전체 비DB pytest 1,451 통과·72 건너뜀. 별도 기존 브라우저 회귀 11개 통과. Solar 유료 요청 0회. 업무 의미 보완 및 사용량 원장 설정이 남아 있다.
- [원본 전용 검증 절차 및 한계](ORIGINAL_SERVICE_MAPPING_VALIDATION.md#빈-작업에서-원본-200개-직접-업로드)


### 2026-11-29 — 사용자 흐름 시연 화면 및 검증 문서

- 기준 main `7e86038`와 기존 로컬 변경으로 Vite 프로덕션 빌드를 실행했다. 실제 Edge·FastAPI와 신규 격리 PostgreSQL 16.6에서 두 작업을 확인했다.
- 이훤의 `f874ddeb` 원본 200개를 업로드했다. 파일 분류 200건, 자동 매핑 41건, 수동 열 수정, 제품 1행 승인과 재조회, 수주·BOM·재고 보류 및 후속 단계의 입력 부족 화면을 확인했다.
- 별도 빈 작업에서 지문이 검증된 기존 합성 CSV 13개를 수동 등록 경로로 올렸다. 월수요 498행, 예측 27행, 기준 계획 및 수요 1.2배 What-if 저장·재조회를 확인했다. PostgreSQL에서 예측 1건과 계획 2건을 확인했다.
- 실제 화면 32장을 포함한 [시연 문서](E2E_SERVICE_DEMO.md)를 작성했다. 서비스·UI·모델 변경 없이 검증했고, 문서 작업은 로컬에 보존했다.


### 2026-11-29 — 문서 유형과 DB 등록 처리 상태 표시

- 기준 main `7e86038`과 기존 로컬 변경. 자료 넣기에서 공식 문서 유형은 `/classifications/documents` 응답으로 집계한다. `/classifications/file`의 추천은 파일별 등록 검토에만 사용한다.
- 실제 Edge·격리 PostgreSQL에서 원본 200개 및 공식 문서 범주별 25개를 확인했다. 원본 200개와 등록 검토 41건이 각각 표시됐고 혼합 ERP는 한 파일 행에서 제품과 자재를 함께 확인할 수 있었다.
- MPS·MRP·RCCP·CRP·MES의 등록 미지원 상태, BOM의 매핑 후보, 수주의 변환 필요 상태, 검증된 원본 제품 행의 등록 가능 상태를 확인했다. 제품 1행을 실제 승인했다.
- TypeScript 타입 검사, Vite 프로덕션 빌드, 기존 브라우저 회귀 11건이 통과했다. 변경은 로컬 작업 트리에 보존했다.


### 2026-11-29 — 문서·표·매핑 분리와 탭 이동 상태 복원

- 시작 기준 main `7e86038`과 로컬 변경. 공식 문서 분류, 공개 시트 표 탐지, 표별 매핑을 각각 사용자 조작으로 실행한다. 등록 계약을 확인할 수 없는 문서의 분류 및 좌표를 보존한다.
- 원본 200개에서 문서 분류 범주별 25개, 전체 공개 시트 범위 473개, 등록 검토 116건. 기존 기준 표 평가의 직접 매핑 283/283, 직접 과다 HOLD 0. 형식 검증 단계에서 보류 110건과 오류 6건을 확인했고, 사용자가 범위를 좁힌 제품 1행을 실제 승인했다.
- 실제 Edge에서 분류·탐지·매핑 실행 중 탭 이동, 수동 매핑의 새로고침 복원 및 분류·매핑 요청 수 불변을 확인했다. 별도 기존 합성 CSV 작업에서 예측 27행과 기준 계획·What-if를 생성했고, 계획 미리보기와 수요 배율을 복원했다.
- 비DB pytest 1,451 통과, 72 건너뜀. 기존 브라우저 회귀 11건, 계약·레이아웃 확인 24건, TypeScript와 프로덕션 빌드 통과. Solar 비용 원장 경로 미설정으로 유료 호출 0건.
- [단계별 검증과 화면](STAGED_INTAKE_VERIFICATION.md). 기존 중복 승인 보호에 따라 같은 원본·등록 유형의 활성 배치는 한 건이며 이번 작업은 DB 마이그레이션 없이 검증했다.


### 2026-11-29 — 사용자 매핑 확정과 동일 작업의 실제 계획 연결

- Git 기준 `7e86038`, 작업 트리 변경으로 검증.
- 서버의 등록 필드를 UI에 연결하고 선택 범위의 값 예시·근거·보류 사유를 함께 표시했다. 원본 열 좌표, 연결 해제·제외를 공통 매퍼로 미리보기와 등록 경계에서 함께 처리한다. 의도적인 연결 수정은 재검증 후 확정한다.
- 보류된 XLSX를 남긴 채 표준 파일을 일괄 승인할 수 있게 했다. 브라우저 검증에서 원장을 바꿔도 이전 XLSX 열 지정이 남아 변환이 HTTP 422로 거절됐다. 파일을 직접 선택할 때 새 열 지정과 정책 확인을 시작하도록 수정하고 기존 작업의 탭·새로고침 복원은 유지했다.
- 동결 모델의 같은 원본 직접 추천 283/283, 과다 HOLD 0/283을 재현했다. 실제 Edge에서 사용자 교정 결과를 PostgreSQL에서 대조했다. 동일 작업에 기존 보완 CSV를 업로드한 뒤 수요 498행, 예측 27행, 생산계획 세 안, What-if 저장·복원까지 검증했다.
- 기존 비용 상한·합성 파일 허용 목록을 사용하는 SQLite 원장을 구성해 대표 합성 BOM의 단계형 Solar 검토를 실행했다. 실제 업체 자료를 전송하지 않았다.
- 원본 BOM·재고·수주의 필수 업무 정보 보완과 원본 내 동일 유형 다중 범위의 등록 정책 논의가 남았다. [화면 및 상세 검증](STAGED_INTAKE_VERIFICATION.md#사용자-매핑-수정과-재검증)


### 2026-11-29 — AI 매핑 검토 UI와 일괄 확정

**Git**

- 시작 기준 `7e86038`, 브랜치 `main`. 기존 미커밋 변경을 보존하며 이번 수정은 로컬에 유지했다.

**구현 내용**

- 문서 유형·파일별 매핑 목록, 표 상태 집계, 보류·오류 필터를 추가했다. 선택한 표의 원본 값, 추천과 근거, 실제 등록에 쓸 열을 같은 행에서 비교한다.
- 기존 읽기 전용 변환·검증 API로 정상 항목을 일괄 확정하며 등록·승인은 기존 별도 단계로 유지한다. 파일 선택, 매핑과 검토 필터는 브라우저에서 현재 작업을 복원할 때 유지한다.
- 문서 유형 필터의 접근성 이름이 옵션 목록과 섞이던 문제를 수정했다. 브라우저 검증은 표시 문자열과 정확히 대응하는 컨트롤을 선택한다.

**검증 결과**

- 원본 200개와 기존 보완 자료 Edge·격리 PostgreSQL E2E, 3건 일괄 확정과 승인·계획까지 통과. 직접 추천 283/283, 과다 HOLD 0/283을 기존 평가기로 재현했다.
- 관련 비DB pytest 61건, 비DB 브라우저 회귀 11건, TypeScript와 Vite 프로덕션 빌드 통과. 신규 Solar 호출과 개발 DB 변경 없음.

**남은 문제**

- 원본만 사용한 단계에서 표 단위로 즉시 확정할 자료는 0건이며 보류 자료의 업무 정보 보완이 필요하다. 세부 수치와 최신 이미지 순서는 [E2E 서비스 검증](E2E_SERVICE_DEMO.md)에 기록했다.


### 2026-11-29 — 문서 분류에서 자동 DB 매칭 및 선택 등록 연결

**Git**

- 시작 `7e86038`, 브랜치 `main`. 기존 작업 트리 변경을 보존하고 작업 결과는 로컬에 유지했다.

**구현 내용**

- `POST /ingest/db-match`의 파일 단위 원본·범위 검증을 두 탭에 연결했다. 작업 ID의 완료·진행 응답을 재사용한다. 기존 모델·Solar 가드와 승인 배치 API를 사용한다.
- 혼합 제품·자재 원본은 동일 행을 근거와 함께 정리하고, 충돌 없는 품목 행만 별도 등록 후보로 제시한다. 원본 전체 검증을 거친 행만 같은 등록 설정으로 승인한다.
- 사용자 열 수정·제외와 기준 정보 입력 시 자동 재검증하며, 결과에는 매칭 완료·사용자 확인 필요·등록 미지원만 표시한다.

**검증 결과**

- Edge, 전용 PostgreSQL 16.6, 원본 200개 및 473표. 등록 가능 후보 0→4, 실제 승인 2배치와 제품 12행·자재 2행. 직접 추천 283/283, 과다 HOLD 0/283을 재현했다.
- 비DB pytest 1,456 통과·72 건너뜀, 브라우저 회귀 11 통과, TypeScript·Vite 빌드, OpenAPI와 변경 공백 검사 통과. 기존 개발 DB와 운영 원장에 새 쓰기 없음.

**남은 문제**

- 원본의 BOM·재고·수주에 업무 정보가 부족해 승인 월수요는 0행이다. 참조 근거가 불명확한 서로 다른 표의 결합이나 같은 코드의 상충값은 사용자 확인이 필요하다. [실제 E2E와 캡처](E2E_SERVICE_DEMO.md)


### 2026-11-29 — 원본 DB 매칭 보류 분석과 승인 마스터 재검증 확대

**Git**

- 시작 `7e86038`, `main`. 이전 변경을 보존하며 결과는 로컬에 유지했다.

**구현 내용**

- 등록 범위 밖의 13개 업무 유형을 복합 헤더로 식별하고, 단순 발주 보고서는 실제 C02 필요 항목을 알려 주도록 했다.
- 원본의 인접 제목·명시적으로 연결된 다른 시트 값에 셀 출처를 남긴다. BOM 계층의 라인·소요와 기준수량을 읽고, 재고 범위·할당 의미·품목 유일성·단위를 검증한다.
- 최신 마스터 재검증에서 충돌 행을 제외하고 현재도 독립적으로 유효한 원본 행만 유지한다. 중복 진단 표시 한도를 넘어가는 행도 검증에서 제외하도록 보강했다.

**검증 결과**

- 원본 200개·473표에서 초기 사용자 확인 158→120건, 등록 가능 후보 4→4건. 격리 PostgreSQL에서 사람이 등록·승인을 확인한 뒤 2→3배치, 제품 12→14행·자재 2행 반영.
- 1순위 추천 283/283, 과다 HOLD 0/283. 실제 Solar Pro 업무 검토 2건은 결론과 근거 불일치로 등록 판단에 적용하지 않았다. 비DB pytest 1,458 통과·72 건너뜀. [전수 감사와 실제 비용](DB_MATCH_AUTOMATION_AUDIT_20261129.md)

**남은 문제**

- BOM 릴리스 근거, 재고 날짜·범위·할당 정의, 거래 실적/입고 개정, 상충 마스터 행은 원본 자료의 확인이 더 필요하다. 승인 월수요는 0행이다.

### 2026-11-30 · 원본 XLSX 업무 자료 스키마 확장

**Git**
- 시작 Commit 7e86038, main. 범위가 섞인 기존 작업과 분리해 로컬에 유지.

**구현**
- 0011에서 데이터셋별 승인 원천 기록, 원본·범위 중복 금지, 불변 및 승인 건수 제약 추가.
- 기존 두 탭에서 표 단위로 외부 계획·능력·실적·구매·재고·수주 등을 매칭하고 기존 승인 게이트에 연결.
- PostgreSQL 일괄 INSERT는 반환된 행 수로 확인하고 실패 시 전체 승인을 되돌림.

**검증**
- 원본 200개 Edge와 격리 PostgreSQL 16.6에서 427배치 승인, 원천 8,030행 저장. 스코프 격리, 중복과 불변 트리거 확인.
- 기존 계약 직접 정답 283/283, 원천 계약 직접 정답 2,903/2,903. 비DB 1,461 통과·72 건너뜀, 비DB 브라우저 11 통과, TypeScript·Vite·OpenAPI 및 Schema 검사 통과.
- 원본 4개에 승인된 Solar 검토 12호출, 비용 가드 집계 USD 0.000387321.

**기술 결정 및 남은 작업**
- 기존 엔진에 직접 연결할 자료는 이미 승인된 입력 계약을 사용한다. 원천 수주에서 실제 판매를 입증하지 못해 월수요는 0행이다.
- 운영 DB 적용은 보류했다. 승인 원천의 개정·취소·중복 키와 월수요 집계 정책은 업무 확인 이후 확정한다.
- [스키마 설계·모델 비교·실제 승인 결과](WORKBOOK_REFERENCE_SCHEMA_20261130.md)

### 2026-11-30 — 원천 자료 보류 개선과 승인 입력의 근거 연결

**Git**
- 시작 Commit 7e86038, main. 기존 로컬 작업을 보존했다.

**구현 내용**
- 날짜 순서 오류만 있는 CRP 오더 부하 표에서 검증된 행을 기존 승인 경로에 연결하고 제외 좌표·경고를 보존했다.
- 입력 준비 상태 API에서 승인 원천 행과 같은 데이터셋의 승인 마스터를 연결하고, 계획 입력 부족을 확인할 수 있게 했다.

**검증 결과**
- 원본 200개 Edge·격리 PostgreSQL에서 435배치 승인·8,253 원천 행 저장. 동일 분모에서 전체 보류 124→116, 등록 미지원 38 유지. 기존 283/283, 확장 2,903/2,903 재현.
- 비DB pytest 1,462 통과·72 건너뜀, 실제 Edge·PostgreSQL E2E 및 OpenAPI·Vite 통과.
- 개발 0010의 신규 백업 유효성, 격리 복구, 3개 등록 스키마의 0011 적용 및 기존 91개 업무 테이블 보존을 확인했다. 개발 DB 전후 지문·revision 동일.

**기술적 결정과 남은 문제**
- 원천 행은 계획 입력을 보완하는 코드·단위 근거로 연결했다. 원본에 실제 판매, 승인 재고 범위, BOM 개정·효력 등 필수 증거가 없어 10% 목표와 원본 전용 예측·계획 실행은 보류 상태다.
- [후속 검증](WORKBOOK_REFERENCE_FOLLOWUP_20261130.md)

### 2026-11-30 — 원본 590건 최종 집계와 교차 파일 검증

main 7e86038에서 시작했다. 부분 처리 표를 검토 목록에 유지하고 재고 할당 열의 명시적 수동 지정과 수치 검증을 연결했다. 전체 원본 재매칭·모델 비교·실제 Edge/격리 PostgreSQL·복구 리허설 결과를 기록했다. 전체 검토율 21.02%로 목표 미달이며 승인된 BOM 개정과 재고 기준 등 업무 자료가 필요하다. 완료 커밋 제목은 `feat: integrate workbook matching and verify the frozen 200-file corpus`이다. [최종 검증](DB_MATCH_FINAL_VALIDATION_20261130.md)

### 2026-11-30 — 보조 PC Docker 동기화와 같은 작업의 입력 경로 검증

**Git**

- 시작 `775a23e473be67e350d5ecbddf5d1abecd9c8069`, `main`. 기존 미커밋 작업을 보존하기 위해 별도 체크아웃에서 수행했다.
- 완료 커밋 제목 `fix: verify Docker upload-to-planning flow and preserve source evidence`.

**구현 내용**

- 일시적인 매칭 요청 실패 후 같은 작업 요청의 재실행을 허용했다. 평면 BOM에서 원본에 명시적으로 연결된 개정 자료를 전체 범위와 모품목 기준으로 검증하고 셀 출처를 보존했다.
- C02 원장이 `0011`에서 조회 불가능해 계획 미리보기가 HTTP 500을 내던 문제를 수정했다. 원장 테이블과 revision의 일치 검사는 유지한다.
- 실제 브라우저의 원본 200개 경로에 동일 작업의 기존 보완 마스터·판매 원장 업로드와 예측·계획·What-if 검증을 추가했다.

**검증 결과**

- Docker PostgreSQL 16.6 전용 볼륨에서 `0010` 백업을 검증하고 `0011`을 적용했다. 원본 후보 590건의 상태와 검토율 124/590(21.02%), 기존 직접 추천 283/283과 확장 2,903/2,903을 재현했다.
- 같은 작업의 실제 Edge 검증에서 444배치 승인, 원천 8,253행, 월수요 정답 498행, 3개월 예측 27행, BASE·What-if 저장과 재열람을 확인했다.
- 비DB pytest 1,470 통과·69 건너뜀. 예정 입고·계약 재검증 25건, 비DB 브라우저 11건, TypeScript와 Vite 빌드 통과.

**기술적 결정 및 남은 문제**

- 이미 승인된 마스터와 값이 다른 보완 마스터는 검증에서 차단한다. 같은 작업의 시연에서는 보완 기준정보를 먼저 확인·승인하고 그 뒤 검증된 원본 범위를 승인한다.
- 검토율 10% 목표에는 승인 BOM 개정, 재고 범위 및 원장 정정 자료가 필요하다. 신규 Solar 호출 0회. 기존 Windows PostgreSQL은 앱 연결 인증이 확인될 때까지 보존한다.
- [보조 PC 검증과 보류 근거](AUXILIARY_WORKSPACE_VALIDATION_20261130.md) · [화면과 조작 순서](E2E_SERVICE_DEMO.md)

### 2026-11-30 — 중간평가용 서비스 매핑 기준 동결

- 시작 `3c14d19`의 `main`. 완료 커밋 제목 `test: freeze live mapping baseline for interim evaluation`.
- 동일 200개 원본과 590개 후보를 루프백 API의 규칙, 로컬, Solar 활성 모드로 비교했다. 새 합성 작업 각각에서 436개를 등록하고 승인했다. 직접 추천 규칙 197/283, 로컬·Solar 활성 283/283이다. 확장 업무 2,903/2,903과 사용자 확인 124건을 유지했다.
- 자동 검토의 신규 Solar 호출 0건이다. 이전 동일 커밋의 사용자 요청 검토 8회로 실제 Evidence Fusion 근거를 확인했으며 1순위 변경은 없었다. 비용 원장과 기존 승인 작업을 보존했다.
- 비DB 전체 1,609건 통과·69건 건너뜀. 적응형 이력 개발은 분리 브랜치에서 진행한다. [지표·검증 범위·재현](FINAL_LIVE_MAPPING_BASELINE_20261130.md)

### 2026-11-30 — 원본 XLSX 최종 DB 정답과 중복 등록 개선

- 시작 `58e5b62`, 브랜치 `feature/e2e-mapping-optimization`. 완료 커밋 제목 `fix: verify workbook database gold and exclude duplicate archives`.
- 원본 Git blob·문서 유형·기존 업무 역할 주석을 대조해 590후보의 대상, 업무 값, 좌표, 승인 가능성과 정답 원천 7,444행을 동결했다. 서비스 표시와 별도로 PostgreSQL 행을 비교하는 수집·채점 스크립트를 추가했다.
- 동일 통합문서의 내용이 같은 사본을 제외하고, 중복 값이 충돌한 마스터는 일부 유효 행도 명시 검토를 요구한다. 기존 행 선택과 승인 검증은 유지한다.
- 고정 원본 개선 전후 FastAPI·격리 PostgreSQL에서 직접 283/283·확장 2,903/2,903을 유지했다. 중복 원천 809행, 담당자 결정이 남은 마스터 16행의 자동 경로 저장을 제거했다. 원천 저장 정확도 90.20→100%, 사용자 확인 124→119건, 과다 보류 0/385다.
- 비DB 1,612건 통과·69건 건너뜀. OpenAPI 일치. 유료 API 0회. 판본·효력, 운영 재고 범위, 실제 판매와 마스터 유효 버전에는 원본을 보완할 업무 근거가 필요하다. [정답과 평가](WORKBOOK_DB_GOLD_20261130.md)

### 2026-11-30 — 동결 DB 정답 지도학습과 필수 열 보완

- 시작 `06f0887`, 브랜치 `feature/e2e-mapping-optimization`. 완료 커밋 제목 `feat: train and integrate guarded workbook reference mapping`.
- 원본 422표·3,605열에서 후보 점수, 자료형, 표·행 관계 특징을 계산했다. 40개 양식군으로 분리해 후보 쌍, 분류, 순위, 별도 게이트와 공개 모델을 비교했다. 학습 행도 다른 양식군의 별칭으로 특징을 계산해 로지스틱 양식군 정답을 1,272→2,165로 높였다.
- 모든 열을 대체하는 방식은 목표 미달이었다. 유일한 값 종류 근거와 하나의 미확정 필수 열을 요구하는 범위에서 정답 198/198과 비대상 198/198을 확인했다. SHA 검증하는 4 KB 로지스틱 가중치를 원천 업무 매핑 API에 연결했다.
- 실제 PostgreSQL에서 원본 7,444행과 승인 385배치, 사용자 확인 119건을 유지했다. 기존 `Level` 별칭을 가린 원본 BOM의 6행이 명시 승인 뒤 정답과 일치했다. 신규 유료 호출은 0회다.
- 비DB 1,614건 통과·69건 건너뜀. OpenAPI, TypeScript, Vite 통과. 미등록 업무 정보와 새 회사 양식의 성능은 별도 검증이 필요하다. [학습 결과와 재현](WORKBOOK_SUPERVISED_MAPPING_20261130.md)

### 2026-11-30 — 원본 200개 매칭 전수 비교와 요청 내 XLSX 재사용

**Git**

- 시작 커밋 `4c07085`
- 완료 커밋 제목 `perf: reuse workbook readers and validate fixed mapping methods`
- 브랜치 `feature/e2e-mapping-optimization`

**작업 목적 및 구현**

- 이훤의 `f874ddeb` 원본 200개와 동결 후보 590건에서 확장 매핑 35개 방법, 기존 직접 매핑 모델 및 Solar 3종을 비교했다.
- 백엔드의 표 탐지·선택 범위 읽기·BOM 메타데이터에서 같은 요청의 검증된 워크북을 재사용한다. 매칭 계측과 실제 Edge 승인 데이터의 SQL 정답 검증을 추가했다.

**검증 결과**

- FastAPI 매칭 응답 590건 동일. 파일별 P50/P95 71.8/670.3ms → 60.5/388.4ms.
- 직접 283/283, 확장 2,903/2,903. 실제 Edge·PostgreSQL 16.6으로 385배치 승인, 원천 정답 7,444/7,444행. 사용자 확인 119/590. 승인 수요가 없어 원본 전용 예측·계획 실행 차단을 확인했다.
- 별도 Solar 실호출 24회, VAT 포함 원장 토큰 추정 USD 0.005752362, 로컬 대비 추가 정답 0건. 비DB pytest 1,615 통과·69 건너뜀, OpenAPI·TypeScript·Vite 통과.

**기술적 결정과 남은 문제**

- 서명된 로컬 보완 모델·업무 검증·명시 승인 경로를 유지했다. 사용자 확인 119건에는 정상 보류·부분 처리 109건과 마스터 충돌 10건이 포함된다. 정식 BOM·재고·판매·CRP에 필요한 업무 근거를 원본 추정으로 보완하지 않는다.

**관련 자료**

- [검증 및 재현](WORKBOOK_FIXED_OPTIMIZATION_20261130.md) · [방법별 수치와 사용자 확인 사례](WORKBOOK_FIXED_OPTIMIZATION_SCORES_20261130.json)

### 2026-11-30 — 원본 데이터 연결·복구 및 정식 검증 워크북 재사용

**Git**
- 시작 커밋 `e9603cc`
- 완료 커밋 제목 `perf: reuse verified workbook layout for business validation`
- 브랜치 `feature/e2e-mapping-optimization`

**작업 목적 및 구현**
- 고정 원본 200개와 590건에서 확률적 레코드 링크, 출처 중복을 반영한 상충 해결, 제약 기반 정정, 구조 메타데이터 탐색, 예시 기반 변환을 구현해 비교했다.
- 정식 BOM·재고 미리보기와 원천 참조가 동일 요청의 검증된 워크북 구조를 재사용하도록 변경했다.

**검증 결과**
- 참조 간선 1,734개의 정확 코드 일치와 날짜 역전 209행을 점검했다. 승인 버전·조직 범위·정확한 날짜 복구에 사용할 새 근거는 0건이었다. 확인 119/590 유지.
- 실제 Edge·격리 PostgreSQL에서 일괄 명시 승인 385배치 및 7,444행 일치. 파일당 API P50/P95 60.5/388.4ms → 55.0/289.9ms.
- Solar 12회, 원장 추정 VAT 포함 USD 0.00084304. 비DB pytest 1,616 통과·69 건너뜀, OpenAPI·TypeScript·Vite 통과.

**기술적 결정과 남은 문제**
- 산술 후보와 관측 원천값의 출처를 분리하고 승인·DB 적재 계약을 유지했다. 오류 유형별 일괄 확인 그룹을 계산했고 실제 추가 확인 해결은 0건이다. 승인 수요가 없어 원본 전용 예측·생산계획 실행은 차단됐다.

**관련 자료**
- [복구 및 재현](WORKBOOK_DATA_RECOVERY_20261130.md) · [비교 집계](WORKBOOK_DATA_RECOVERY_RESULTS_20261130.json)

### 2026-11-30 — 원천 저장과 정식 업무 근거 연결

**Git**
- 시작 커밋 `0f92dbf`
- 완료 커밋 제목 `feat: link stored workbooks to formal validation in bulk`
- 브랜치 `feature/e2e-mapping-optimization`

**작업 목적 및 구현**
- 기존 원천 작업에서 BOM·재고의 추가 확인 필드와 출처를 정식 초안에 연결한다. 정확한 소스 범위와 미리보기 지문을 대조해 초안을 일괄 재검증한다.
- 저장된 수주를 기존 판매 변환의 입력으로 연결하고 미확정 품목 마스터를 일괄 재검증한다. 선택 공수·잔여능력은 원천 데이터에서 계산한 별도 읽기 값으로 제공한다.
- 기존 두 탭에 저장 상태, 남은 보류 유형, 일괄 적용 미리보기를 추가했다. `0012_workbook_late_binding`으로 정식 초안 격리를 적용했다.

**검증 결과**
- 직접 283/283·확장 2,903/2,903, 사용자 확인 119/590. 실제 Edge와 별도 PostgreSQL에서 385배치 및 저장 7,444행 일치.
- 저장 BOM 원천 2개를 한 번에 재검증해 초안 2건을 보류했다. 추가 승인 0건, 수주 변환에 필요한 열 누락 차단, 취급 가능 산술 후보 556개.
- 비DB pytest 1,620건 통과·69건 건너뜀. OpenAPI, TypeScript, Vite 통과. 신규 외부 API 호출 0회.

**기술적 결정과 남은 문제**
- 정식 추가 사실 없이 정식 승인 및 계획 가능 건수를 증가시키지 않았다. CRP는 제외 행과 검토 유형이 유지되며 승인 일정 보완이 필요하다. 활성 BOM·재고·판매의 실제 성공 승격은 근거 확보 후 검증한다.
- 필요한 근거 없이 사용자 확인율은 20.17%를 유지한다. 기존 승인·데이터셋 격리 및 원천 불변성을 유지했다.

**관련 자료**
- [업무 근거 연결 검증](WORKBOOK_LATE_BINDING_20261130.md) · [프론트엔드 인계](frontend_guide.md#저장된-원천의-정식-검증)

### 2026-11-30 — 고정 원본 DB 매칭과 사용자 흐름 main 검증

**Git**

- 시작 `58e5b62`의 `main`, 기능 브랜치 기준 `ddc9d9b`.
- 완료 커밋 제목 `release: verify fixed workbook mapping and planning on main`.
- 원격 커밋 조회는 `git log main -1 --format=%H --fixed-strings --grep='release: verify fixed workbook mapping and planning on main'`.

**작업 목적과 구현**

- 기능 브랜치를 fast-forward로 반영해 정확한 원천 중복 809행의 재등록 방지, 마스터 충돌 차단, 근거가 유일한 로컬 보완 모델과 워크북 재사용을 유지했다.
- 원천 승인 직후와 기존 보완 자료를 승인한 뒤 동일 시트·범위를 다시 검증하는 브라우저 회귀와 실DB 정답 비교를 추가했다. 선택 범위 인덱스가 없는 `0011`의 정식 초안 쓰기를 차단하고 `0012`의 예정 입고 조회와 계획 입력 호환성을 수정했다.

**검증 결과**

- 200개 원본과 고정 후보 590건 기준 자동 완료 377건, 확인 119건, 등록 제외 94건. 추가 자동 완료 0건, 신규 Solar 0회. 실제 Edge와 격리 PostgreSQL 16.6에서 원천 385배치, DB 정답 7,444/7,444행.
- 같은 작업의 보완 기준정보 8파일과 판매 원장 5파일에서 월수요 498행 및 수요예측 27행을 확인했다. 실제 엔진 BASE 3안과 What-if 저장, 계획 이력과 부모 관계를 검증했다.
- 비DB pytest 1,623건 통과·69건 건너뜀. 계약·OpenAPI·TypeScript·Vite 검사와 반영 파일 보안 검사 통과.

**기술적 결정 및 남은 문제**

- 보류율 20.17%로 10% 미만 목표에 미달했다. 원본과 승인 자료에서 필요한 사실을 찾지 못한 보류의 근거를 보고서에 남겼다. 다단계 BOM 엔진 제약은 승인 근거 부족 40건과 겹친다.
- 기존 개발 DB는 보존했다. `0011→0012`는 격리 DB에서 기승인 원천 행과 지문 보존으로 검증했다.

**관련 자료**

- [최종 실측과 재검증](WORKBOOK_MAIN_RELEASE_20261130.md) · [브라우저 조작 순서와 실제 캡처](E2E_SERVICE_DEMO.md)

### 2026-11-30 — 신규 BOM 등록과 격리 시뮬레이션

**Git**

- 시작 `40f815e`, 기능 브랜치 `feature/schema-first-import` 구현 `132f40c`를 `main`에 fast-forward로 반영했다.
- 완료 커밋 제목 `docs: record schema-first import and planning verification`.
- 완료 커밋 확인은 `git log main -1 --format=%H --fixed-strings --grep='docs: record schema-first import and planning verification'`.

**작업 목적과 구현**

- 기존 승인 판본 복원과 대상 시스템의 신규 BOM 등록을 분리했다. 공통 정책, 결정적 내부 번호·최초 개정, 비활성 기본값, 정확한 원본·승인 마스터 검증과 기존 승인 게이트를 연결했다.
- 저장된 실제 예측을 사용해 선택한 원본 구성만 바꾼 읽기 전용 시뮬레이션 및 동일 기준 지문을 재확인하는 What-if를 연결했다. 운영 승인 테이블과 계획 이력 보호를 확인했다.

**검증 결과**

- 실제 Edge·FastAPI·격리 PostgreSQL에서 확정한 590건 중 377건 자동 완료, 2건 신규 비활성 승인, 117건 추가 확인, 94건 등록 제외. 기존 승인 복원으로 승인 가능한 원본 BOM은 0건이었다.
- 동결 원천 7,444/7,444행, 신규 BOM 값 10/10행, 신규 활성 BOM 0건을 SQL로 확인했다. 같은 작업의 보완 자료로 수요예측 27행, 기존 BASE와 What-if 저장, 새로운 두 시나리오와 별도 What-if를 검증했다.
- 비DB pytest 1,628 통과·69 건너뜀. OpenAPI, TypeScript, Vite, 변경 파일 보안 검사 통과. 신규 Solar 호출과 새 마이그레이션 0건.

**기술적 결정과 남은 문제**

- 10% 미만 목표는 미달이다. 남은 BOM 89표의 주요 사유는 승인 품목 참조 누락과 다단계 전개 제약이다. 재고·마스터·CRP·판매의 실제 업무 확인 요구를 유지했다.

**관련 자료**

- [등록 정책·결과](WORKBOOK_SCHEMA_FIRST_IMPORT_20261130.md) · [원본·신규 SQL 집계](WORKBOOK_SCHEMA_FIRST_IMPORT_RESULTS_20261130.json) · [사용자 흐름과 실제 화면](E2E_SERVICE_DEMO.md)

### 2026-12-08 — 페이지별 도움말과 AI 도우미

**Git**

- 시작 `b1ee051` · 브랜치 `feature/help-ai-assistant` · 완료 커밋 제목 `feat: add contextual help and grounded Solar assistant`

**작업 목적과 구현**

- 같은 매뉴얼에서 화면별 안내를 찾고 질문 당시 선택한 배치·예측·계획을 설명하도록 했다. 우측 하단 도우미와 매뉴얼 검색은 업무 입력 상태를 공유하거나 수정할 필요 없이 사용할 수 있다.

**검증 결과**

- Windows Edge에서 화면과 탭별 안내, 파일·검색어 복원, 선택한 예측의 재조회, 기준 계획·변경안 판정, 작업 전환, 장애 시 로컬 안내를 확인했다. FastAPI와 실제 Solar를 연결했고 업무 조회는 고정 응답을 사용했다.
- 비DB pytest 1,633 통과·69 건너뜀. TypeScript와 Vite 빌드 통과.

**기술적 결정과 남은 문제**

- 공개 매뉴얼 질문만 Solar에 연결하고 수치 해석은 기존 작업 화면의 범위에서 처리한다. 인증 계층을 도입하면 조직·계정 전환과 접근 거부를 추가로 검증해야 한다.

**관련 자료**

- [사용 순서·화면 캡처·재현](HELP_ASSISTANT_20261208.md)

### 2026-12-08 — 비모달 대화와 PostgreSQL 실행 근거 검증

`feature/help-ai-assistant`의 `3cf70db` 이후 대화 중 화면 조작, 현재 화면 우선 검색, 후속 질문 및 부족량 설명을 보강했다. 실제 Edge·FastAPI·PostgreSQL 대표 검증에서 원본 두 파일과 보완 자료를 같은 새 작업에 등록했다. 신규 예측·기준·조건 변경안의 API와 저장값을 대조하고 다른 작업 조회 거부를 확인했다. 조직 인가 검증은 남아 있다. [검증 수치·화면·재현](HELP_ASSISTANT_20261208.md)

### 2026-12-09 — 후속 질문 응답 대기 회귀

`feature/help-ai-assistant`의 `05d6c0b`에서 시작했다. 세 질문 모두 새 DOM과 질문 원문, 완성된 본문을 함께 확인한다. Edge 보관 한도 회귀에서 무응답·작성 중·질문 불일치를 거부하고 지연 응답을 수용했다. 실제 저장 실행 간 전환과 API·SQL 대조를 확인했다. 회사·로그인 사용자별 권한 검증은 남아 있다. [검증 범위](HELP_ASSISTANT_20261208.md)

### 2026-12-09 — 도움말·AI 도우미 main 통합

시작 main `b1ee051`, 통합 기능 코드 `461f6df`. 서버 재시작 후 전체 비DB 회귀·타입·빌드·OpenAPI·Edge 대기 회귀 4종과 실제 저장 예측·계획 대조를 통과했다. 조직 인가 검증은 후속 과제다. [main 실행 검증](HELP_ASSISTANT_20261208.md)

### 2026-12-09 — 외부 지표를 참고한 자재 금액 시나리오

- 기준 main `6f0fe966`. 완료 커밋 제목 `Compare external price and FX scenarios against saved plans`, 브랜치 `feature/external-factor-scenarios`.
- BLS와 연준 관측을 보관하고 선택 자재의 단가·환율 가정 및 실제 저장 What-if의 총소요량을 결합했다. 기존 계획과 별개로 저장하고 도우미가 선택한 결과를 다시 읽는다.
- 백업 아카이브 검증 후 추가형 0013 적용. 관련 비DB 회귀 122개 및 Edge 답변 대기 4종 통과. 실제 Edge·FastAPI·PostgreSQL에서 두 시나리오를 계산·저장·새로고침하고 SQL과 대조했다. DB 초기화가 필요한 기존 검사 14개는 제외했다.
- 회사·사용자 권한 및 실제 구매 원가 검증은 후속 과제다. 기존 main의 예정 입고 리비전 허용 목록은 0012까지이므로 통합 전 같은 DB에서 구버전 서버로 전환할 때 주의한다. [출처·화면·검증·재현](EXTERNAL_FACTOR_SCENARIOS.md)

### 2026-12-09 — 외부 비교의 확인 필요 사유 보존

- 기준 커밋 `d8095ec`에서 전역 미확인 목록을 비교 결과에 포함했다. 각 실행의 선택한 계획안과 미충족 제약만 합치며 동일 사유는 한 번만 보인다. 화면과 도우미가 선택한 비교의 공통·기준안·변경안 근거를 함께 읽는다.
- 기존 스냅샷을 보존하고 가격 단독 및 What-if 조합 두 건을 새로 저장해 API와 PostgreSQL에서 대조했다. 저장 계획에 없던 전역 사유만의 경우는 단위 검사와 별도 Edge 고정 응답 검사로 확인했다.
- 전체 비DB 검사 1,647개, Edge 도우미 응답 대기 4종, TypeScript, Vite, OpenAPI 동기화 통과. 전체 회귀에서 발견한 변경안 조회 API 문서 누락 및 마이그레이션 소유 경계 검사의 0013 누락을 수정했다. [서비스 검증과 제외 범위](EXTERNAL_FACTOR_SCENARIOS.md#판정-사유-보존-검증)

### 2026-12-09 — AI 도우미 채팅 패널

- 기준 `feature/external-factor-scenarios`의 `8cf49d1`. 말풍선 버튼으로 대화창을 열고 접을 수 있다. 화면별 추천 질문과 입력창을 대화 스크롤 밖에 두고, 답변 옆에 현재 도우미 아이콘을 표시한다.
- 실제 Edge에서 기록 화면의 결과 질문, 채팅을 연 상태의 검색·메뉴 이동, 대화·초안 보존 및 대화 지우기를 확인했다. PC 1440×900 및 모바일 뷰포트 390×844에서 검사했고 TypeScript와 Vite 빌드가 통과했다.
- 이후 `contracts/help_manual.json`의 `assistant.name`, `image`, `persona`로 캐릭터를 설정한다. 매뉴얼 변경 시 기존 도우미의 외부 전송 승인 지문도 재확인한다.

### 2026-12-09 — 외부 요인 비교와 Solar Mini 4.5 채팅 패널 통합

- 기능 기준 `8cf49d1`, 통합 전 main `6f0fe966`. 커밋 제목 `Integrate grounded Solar Mini manual chat with external scenarios`. DB는 기존 0013을 사용한다.
- 공개 문단과 질문 목적만 전송해 짧은 설명을 생성하고 실제 인용 문단을 표시한다. 일반 매핑 및 Evidence Fusion의 모델 설정은 기존 경로를 쓴다. 후속 결과 질문은 선택한 화면과 실행을 다시 읽는다.
- 전체 비DB 1,650개 통과, 69개 제외. TypeScript·Vite·OpenAPI 일치, Edge 응답 대기 4종, 실제 저장 예측·계획·What-if·외부 시나리오와 공개 매뉴얼 질의 검증을 수행했다. [근거와 화면](HELP_ASSISTANT_20261208.md#채팅-패널과-solar-mini-45-통합-검증)

### 2026-12-09 — 저장 실행 결과보고서

- 브랜치 `feature/report-export`, 기준 main `3882c93`, 완료 커밋 제목 `Export saved decision reports as Excel and PDF`.
- 업무 화면에 개별 다운로드, 기록에 실행 관계를 확인하는 종합보고서 선택기를 연결했다. 승인 월수요 입력과 계획 스냅샷, 외부 비교에 저장된 관측·가정을 서버에서 읽는다.
- 실제 Windows Edge·FastAPI·PostgreSQL 0013에서 12개 파일을 내려받고 모든 PDF 페이지와 Excel의 주요 수치를 검증했다. 비DB 1,657개 통과, 69개 건너뜀. TypeScript·Vite·OpenAPI 및 Edge 도움말 대기 검사 4종 통과.
- ReportLab과 한글 글꼴을 사용하는 로컬 PDF 렌더러를 채택했다. Linux 글꼴과 실물 프린터는 배포 환경에서 추가 검증한다. [사용 순서·화면·검증 범위](REPORT_EXPORT.md)

### 2026-12-09 — 관리자용 요약 PDF와 세 가지 보고서 출력

- 기능 브랜치 기준 `fffbc47`, 통합 전 main `3882c93`. 완료 커밋 제목 `Add decision summaries to saved report exports`.
- 저장 스냅샷에서 기간·단위별 지표, 대안과 변경안의 판정, 구매 필요량 및 자재 금액을 요약한다. 기간 전체의 Excel·상세 PDF와 같은 원본 조회·관계 검사를 이용한다.
- 실행 안내, 업무 화면, 매뉴얼·도우미에 출력 목적을 연결했다. 새 요약 파일은 `.summary.pdf`로 구분한다.
- 실제 Edge 18개 다운로드, PDF 162쪽 렌더링, SQL·API·Excel·요약 수치 대조 및 기존 데이터 지문 확인. 전체 비DB 1,661개 통과·69개 건너뜀, OpenAPI·TypeScript·Vite 통과. [검증 결과와 인쇄 범위](REPORT_EXPORT.md)
