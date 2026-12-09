# 충파모 프로젝트 진행상황

2026-12-09 · 저장 실행 출력의 기본값을 관리자용 PDF 요약보고서로 설정했다. 실제 Edge·FastAPI·PostgreSQL에서 Excel·상세·요약 18개 다운로드와 PDF 162쪽 렌더링을 검증했다. [사용법과 형식별 검증](REPORT_EXPORT.md)

2026-12-09 · `feature/report-export`에서 저장 예측·기준 계획·What-if·외부 비교와 종합보고서의 Excel·PDF 출력을 검증했다. 실제 Edge 다운로드 12개, PDF 147쪽, 기존 DB 0013의 원본 지문과 수치를 확인했다. 기준 main은 `3882c93`이며 기능 브랜치에서 검토할 수 있다. [사용법과 검증 결과](REPORT_EXPORT.md)

2026-12-09 · main 통합 대상으로 외부 요인 비교와 우측 하단 채팅 패널을 검증했다. 실제 Edge·FastAPI·PostgreSQL에서 저장 예측·계획·변경안과 금액·판정 설명이 일치했다. 공개 매뉴얼은 도우미 전용 Solar Mini 4.5, 업무 수치는 로컬 조회를 사용한다. [실행·비용·캡처](HELP_ASSISTANT_20261208.md#채팅-패널과-solar-mini-45-통합-검증)

2026-12-09 · AI 도우미를 업무 화면 위에 띄우는 우측 하단 채팅 패널로 정리했다. Edge에서 기록 검색과 페이지 이동 중 대화·질문 초안 보존, 모바일 배치와 접기·다시 열기를 확인했다. 캐릭터 이름·이미지·말투는 [기존 도우미 설정](../contracts/help_manual.json)에서 교체한다.

2026-12-09 · 외부 비교가 전체 계획 공통 사유와 선택한 계획안의 사유를 함께 보존한다. 0013 DB의 저장 계획으로 비교 두 건을 새로 만들어 Edge·API·SQL·도우미를 대조했고, 전역 사유만 있는 경우는 별도 회귀로 확인했다. 전체 비DB 검사 1,647개 통과, 69개 건너뜀. [검증 범위와 재현 방법](EXTERNAL_FACTOR_SCENARIOS.md#판정-사유-보존-검증)

2026-12-09 · 기능 브랜치에서 외부 관측과 사용자 가정에 따른 자재 총소요 금액 비교를 구현했다. 실제 Edge·FastAPI·PostgreSQL에서 가격 단독 및 저장 What-if 조합의 저장·재조회, 작업 격리, 도우미 설명을 검증했다. main 통합은 검토 대기 중이다. [출처·산식·실행 방법](EXTERNAL_FACTOR_SCENARIOS.md)

2026-12-09 · 도움말·AI 도우미를 main에 fast-forward 통합했다. 기존 DB를 연결한 main에서 Edge 실행 전환·입력 보존과 저장값을 검증했다. [통합 검증](HELP_ASSISTANT_20261208.md)

2026-12-09 · 도우미 후속 질문 검사가 이전 말풍선을 재사용하지 않도록 보강했다. 답변 32개 보관 상태의 Edge 회귀 4종과 실제 저장 예측·기준안·변경안의 API·SQL 대조를 통과했다. [검증 조건과 결과](HELP_ASSISTANT_20261208.md)

2026-12-08 · `feature/help-ai-assistant`에서 공통 사용자 매뉴얼, 페이지별 도움말, 매뉴얼 기반 Solar 응답 및 현재 실행 결과 안내를 연결했다. Edge에서 파일·필터 보존과 예측·계획·What-if 해석을 검증했다. 후속 Edge·PostgreSQL 대표 검증에서 원본 2개 승인, 보완 자료 기반 신규 예측·계획·What-if 및 후속 질문을 대조했다. 조직 인가 검증은 남아 있다. [화면과 검증 기록](HELP_ASSISTANT_20261208.md)

2026-11-30 · `main` 검증 코드 `132f40c`에서 외부 승인 이력 복원과 신규 BOM 등록을 분리했다. 공통 조직·사업장·적용일 정책으로 91표를 확인하고, 기존 승인 품목과 맞는 신규 비활성 BOM 2표·10행을 실제 승인했다. 원본 590건의 자동 완료는 377건 그대로이며, 정책 확인·승인을 포함해 379건이 완료되고 117건이 남았다. 동결 DB 원천 정답 7,444/7,444행을 유지했다. 보완 자료의 저장 예측을 사용해 원본 두 BOM을 독립적으로 시뮬레이션했으며 정식 계획과 What-if 저장 경로도 회귀 검증했다. [신규 등록 정책과 검증](WORKBOOK_SCHEMA_FIRST_IMPORT_20261130.md) · [실제 화면](E2E_SERVICE_DEMO.md)

2026-11-30 · `main`에 동결 DB 정답, 검증된 로컬 보완 모델, 중복·마스터 충돌 방지, 워크북 재사용, 저장 원천 재검증을 반영했다. 원본 후보 590건의 자동 완료 377건(63.90%), 사용자 확인 119건(20.17%), 등록 제외 94건(15.93%)을 재현했다. Edge·FastAPI·격리 PostgreSQL에서 원천 385배치와 정답 7,444행을 대조했다. 같은 작업의 보완 자료로 월수요 498행, 예측 27행, BASE 3안과 What-if 저장까지 검증했다. `0012_workbook_late_binding`의 예정 입고 조회 호환성을 수정했다. 저장 BOM·재고·수주를 원본 근거와 승인된 기준정보로 재검증했으며 추가 자동 완료는 0건이다. [최종 검증과 보류 사유](WORKBOOK_MAIN_RELEASE_20261130.md) · [실제 화면과 조작 순서](E2E_SERVICE_DEMO.md)

2026-11-30 · `feature/e2e-mapping-optimization`에서 원본 배치와 정식 초안의 저장 상태를 분리했다. 저장한 BOM·재고의 업무 근거 연결과 미리보기·확인 일괄 재검증, 저장 수주의 변환, 품목 마스터 재검증을 연결했다. 원본 200개 실제 검증에서 보류 119/590, 원천 385배치·7,444행을 유지했다. 저장 BOM 2개를 재업로드 없이 한 번에 재검증했고 정식 승인 가능은 0건이었다. [저장 상태·계약·검증](WORKBOOK_LATE_BINDING_20261130.md)

2026-11-30 · `feature/e2e-mapping-optimization`에서 원본 200개의 숨김 영역·수식·주석과 파일 간 업무 그래프를 전수 검사했다. 동일 코드 참조 1,734개와 날짜 교정 후보 209행에서 정식 효력·조직 범위 또는 정확한 대체일을 확인한 사례는 0건이다. 사용자 확인 119/590을 유지했다. 정식 BOM·재고 검증도 워크북을 재사용해 매칭 API P95 388.4→289.9ms. 실제 Edge·격리 PostgreSQL의 385배치·7,444행이 동일했고 Solar 12회에서 추가로 확인한 사실은 없었다. [복구 검증과 재현](WORKBOOK_DATA_RECOVERY_20261130.md)

2026-11-30 · `feature/e2e-mapping-optimization`에서 원본 XLSX 200개를 기준으로 매핑 35개 방법과 Solar 3종을 비교했다. 검증된 로컬 경로를 유지하고 요청 내 XLSX 재사용으로 매칭 API P95를 670.3ms에서 388.4ms로 줄였다. 기존 283/283·확장 2,903/2,903, 사용자 확인 119/590(20.17%)을 유지했다. 실제 Edge·격리 PostgreSQL에서 385배치를 승인해 7,444행 값을 대조했다. 원본 전용 작업에 승인 수요가 없어 예측·계획은 차단됐다. Solar 실호출 24회의 내부 추정 비용은 USD 0.005752362이고 추가 정답은 0건이었다. [검증·미해결 근거·재현](WORKBOOK_FIXED_OPTIMIZATION_20261130.md)

2026-11-30 · `feature/e2e-mapping-optimization`에서 동결 DB 정답을 지도학습하고 40개 양식군으로 교차검증했다. 한 필수 열과 원본 값 근거가 유일한 범위에서 학습 모델 198/198·오추천 0건을 검증해 보완 경로에 적용했다. 원본 200개 실DB의 7,444행과 승인 385배치, 확인 119건을 유지했다. 실제 모델 경로에서는 제어 조건의 BOM 6행 승인과 좌표를 확인했다. [학습·적용·재현](WORKBOOK_SUPERVISED_MAPPING_20261130.md)

2026-11-30 · `feature/e2e-mapping-optimization`에서 원본 200개·590후보의 분류·변환·최종 DB 정답을 동결했다. 실제 격리 PostgreSQL에 정확한 원천 7,444행을 모두 저장하고 사본 중복 809행과 유효 버전이 불명확한 마스터 16행을 자동 경로에서 제외했다. 사용자 확인 124→119건, 기존·확장 매핑 283/283·2,903/2,903, 과다 보류 0/385다. [정답과 실측](WORKBOOK_DB_GOLD_20261130.md)

2026-11-30 · 중간평가용 세 모드를 고정 원본 200개·590후보의 실제 FastAPI·PostgreSQL에서 비교했다. 직접 추천 규칙 197/283, 로컬·Solar 활성 283/283. 사용자 확인 124건(21.02%), 세 모드의 자동 검토 신규 Solar 호출 0건이다. 별도 실호출에서 근거는 추가됐고 추천 1순위 변경은 0열이었다. [중간평가 고정 기준](FINAL_LIVE_MAPPING_BASELINE_20261130.md)

2026-11-30 · 보조 PC Docker PostgreSQL 16.6에서 0010 백업을 검증하고 0011을 적용했다. C02의 0011 스키마 조회 오류를 수정했다. 실제 Edge에서 원본 200개와 기존 보완 파일을 같은 작업에 업로드해 444배치 승인, 월수요 498행, 예측 27행, BASE·What-if 저장을 검증했다. 원본 후보는 전체 완료 428, 사용자 확인 124/590(21.02%), 미지원 38이다. 평면 BOM의 명시 개정 근거 연결과 DB 매칭 재시도를 보강했다. [검증 보고서](AUXILIARY_WORKSPACE_VALIDATION_20261130.md) · [실제 화면](E2E_SERVICE_DEMO.md)

2026-11-30 · 원본 590건 최종 집계는 전체 완료 428, 부분 처리 포함 확인 124(21.02%), 미지원 38이다. 직접 매핑 두 기준은 283/283·2,903/2,903. 개발 DB는 0010이다. [최종 검증과 한계](DB_MATCH_FINAL_VALIDATION_20261130.md)

2026-11-30 · 기준 7e86038와 로컬 변경 · 원본 200개·후보 590건에서 CRP 유효 223행을 구제했다. 전체 보류 124→116건, 정보 부족 110건·값 충돌 6건, CRP 제외 209행 별도 추적. 실제 Edge·격리 SQL 435배치 승인·원천 8,253행. 원천과 승인 마스터의 정확 코드 연결 1,411행, 단위 일치 670행을 API로 확인했다. 승인 월수요 0행으로 원본 전용 예측·계획 실행 경계는 유지됐다. 개발 0010의 백업을 복제본에 복구해 0011을 검증했다. 개발 데이터 및 스키마 지문 동일. [보류·입력 근거·복구 검증](WORKBOOK_REFERENCE_FOLLOWUP_20261130.md)

2026-11-30 · 기준 7e86038와 로컬 변경 · 업무 원천 자료 등록 migration 0011과 조회 API를 추가했다. 원본 200개 Edge·격리 PostgreSQL에서 428건 등록 가능, 427배치 승인(원천 자료 424배치·8,030행 및 기존 마스터 3배치). 기존 직접 매핑 283/283과 확장 원천 계약 2,903/2,903을 별도로 확인했다. CRP 8표에서 날짜 역전을 차단했으며 승인 월수요 0행으로 예측·계획 입력 부족이 화면에 표시된다. 개발 DB 적용은 보류했다. [DB 계약과 검증](WORKBOOK_REFERENCE_SCHEMA_20261130.md)

2026-11-29 · 기준 7e86038와 로컬 변경 · 원본 200개 DB 매칭 보류 158건을 전수 분석했다. 등록 미지원 38건을 분리해 초기 사용자 확인 120건이며 등록 후보 4건을 유지했다. BOM에서 원본의 제목·기준수량과 구성 소요·라인 정보를 더 복원했다. 승인 마스터와 충돌하지 않은 ERP 제품 2행을 추가로 등록·승인해 격리 SQL 기준 3배치, 제품 14행·자재 2행이다. 직접 추천 283/283, 과다 HOLD 0/283. [분석 및 검증](DB_MATCH_AUTOMATION_AUDIT_20261129.md)

2026-11-29 · 기준 7e86038와 로컬 변경 · 자료 넣기를 문서 분류와 DB 매칭으로 나눴다. 백엔드에서 표를 탐지하고 기존 매핑·변환·검증을 이어 실행하며, 승인된 기준정보와 충돌을 확인한다. 원본 200개에서 등록 가능 후보가 0→4건으로 늘었고 Edge·격리 PostgreSQL에서 실제 제품 12행·자재 2행을 승인했다. 최초 사용자 확인 158건, 등록 미지원 318건이다. 수요는 0행이며 직접 추천 283/283, 직접 과다 HOLD 0/283을 유지했다. [최신 E2E와 화면](E2E_SERVICE_DEMO.md)

2026-11-29 · 기준 7e86038와 로컬 변경 · 자료 넣기의 AI 매핑 검토를 유형·파일별 목록과 원본 열 비교 표로 정리했다. 보류 필터, 작업별 열 선택 복원, 정상 매핑 일괄 확정과 변환·검증을 기존 등록·승인 단계에 연결했다. 원본 200개에서 직접 추천 283/283, 과다 HOLD 0/283 유지. 실제 Edge·격리 PostgreSQL에서 보완 파일 3건 일괄 확정과 승인·예측·What-if까지 확인했다. [실제 화면과 검증](E2E_SERVICE_DEMO.md)

2026-11-29 · 기준 7e86038와 로컬 변경 · 자료 넣기의 수동 매핑에 실제 값 예시, 서버 기준 전체 필드, 연결 해제·제외, 보류 필터와 확정을 연결했다. 같은 작업에서 원본 200개를 검토하고 수동 수정한 제품 1행과 기존 보완 자료의 9배치를 승인했다. 원본에 부족한 월수요는 기존 합성 판매 원장에서 변환해 498행을 승인했다. Edge·격리 PostgreSQL에서 예측 27행, 기준·What-if 저장 및 복원을 확인했다. 원본 직접 추천 283/283, 과다 HOLD 0/283 유지. Solar 합성 BOM 1표 실검토. [단계별 화면과 검증](STAGED_INTAKE_VERIFICATION.md#사용자-매핑-수정과-재검증)

2026-11-29 · 기준 7e86038와 로컬 변경 · 자료 넣기에서 문서 분류, 표 탐지와 AI 매핑을 별도 실행으로 분리했다. 원본 200개에서 공개 시트의 표 473개, 등록 검토 116건과 로컬 직접 매핑 283/283을 검증했다. 업로드 작업은 페이지 이동에서 유지하고 브라우저 저장소에서 복원한다. 실제 PostgreSQL에서 제품 1행 승인과 별도 기존 합성 CSV 기반 예측·계획·What-if 검증을 완료했다. [단계별 화면 및 검증 기록](STAGED_INTAKE_VERIFICATION.md)

2026-11-29 · 기준 7e86038와 로컬 변경 · 자료 넣기의 공식 문서 분류 화면을 하나로 통합했다. 실제 Edge에서 원본 200개를 분류해 8개 범주에 각각 25개, 등록 검토 41건을 확인했다. 등록 처리의 AI 매핑·변환·형식 검증·미지원·사용자 확인 상태를 파일별로 표시한다. 표준 등록 양식이 확인된 파일은 해당 등록 경로를 유지한다.

2026-11-29 · 기준 7e86038와 로컬 변경 · 원본 XLSX 200개와 기존 CHUNGPAMO-2027 합성 CSV를 별도의 빈 작업에서 실제 Edge·PostgreSQL로 재검증했다. 원본 작업에서는 제품 1행 승인 및 입력 부족을 확인했다. 별도 합성 CSV 작업에서는 월수요 498행 승인, 예측 27행, 기준·What-if 계획 저장과 재조회를 확인했다. [시연 문서 및 실제 화면 32장](E2E_SERVICE_DEMO.md)

2026-11-29 · 기준 7e86038 · 자료 넣기에서 데이터셋 선택을 제거하고 빈 작업의 전용 SQL 스키마를 자동 연결했다. Edge에서 f874ddeb 원본 200개 분류, 지원 표 매핑, 제품 1행 승인과 새로고침을 검증했다. 이 작업의 승인 월별 수요는 0행이어서 예측·계획·What-if에 도달하지 않았다. [원본 전용 E2E 결과](ORIGINAL_SERVICE_MAPPING_VALIDATION.md#빈-작업에서-원본-200개-직접-업로드)

2026-11-29 · 기준 5141561 · 김대영 통합. 이훤 원본 200개에서 자동 등록 유형·표 범위 연결 후 104표가 추천 경로에 진입했고 직접 열 283/283이 첫 후보 정답이었다. 선택 범위의 BOM·재고 변환, 혼합 품목 분리, 판매 변환과 승인 게이트를 확인했다. 원본 ERP 제품 1행의 승인 배치를 생산계획 입력까지 추적했다. 원본 BOM·재고·수주는 업무 정보 보완이 필요하다. [표별 결과와 격리 E2E](ORIGINAL_SERVICE_MAPPING_VALIDATION.md#자동-분류에서-등록까지-2026-11-29-기준-5141561)

2026-11-29 · 기준 70f5c7e · 김대영 통합. 원본 200개의 업무 유형 선택 후 열 후보를 전후 대조했다. 동결 로컬 직접 추천 271→283/283, 변환 사유 0→239/239. 동일 표를 기존 판매 변환기로 넘기는 화면과 격리 DB·Edge 8단계를 검증했다. 유형 미선택 시 3표만 자동 진입하며 새 양식 일반화는 미검증이다. [전수 비교 및 서비스 검증](ORIGINAL_SERVICE_MAPPING_VALIDATION.md)

2026-11-29 · 기준 02c208b · 김대영 통합. 원본 200개 지문·422표·3,605열의 분류를 재현하고 현행 등록 계약과 엔진 입력을 대조했다. 수주 거래·창고 재고·실적 이력의 기록 단위 및 기업 확인 사항을 검토안으로 남겼다. [DB 적합성 검토](ORIGINAL_CORPUS_SCHEMA_REVIEW.md)

2026-11-29 최종 확인 (Windows, 기준 fac750a, 통합 담당). 실제 Edge 8단계 및 브라우저 회귀 11개 통과. BOM 추천 1열 변경과 동일 원본·표 범위·수정값의 DB 보류를 확인했다. ERP 제품 승인 및 기존 판매 자료 기반 예측·계획·What-if 저장 확인. 비DB 1,436 통과·72 건너뜀. [검증 기록](MAPPING_FULL_PIPELINE_INTEGRATION.md#실제-solar-e2e)

### 이전 단계별 기록

2026-11-29 현재 PC, 기준 `fac750a`. 실제 Edge·동결 CPU 모델·Solar·격리 PostgreSQL E2E 8단계 통과. 합성 BOM에서 Solar 8응답으로 추천 2열 변경, 필수 정보 HOLD 유지. 승인 10배치·예측 27행·저장 계획 2건 확인. [실행 기록](MAPPING_FULL_PIPELINE_INTEGRATION.md#실제-solar-e2e)

2026-11-29 (KST), 현재 Windows PC, 기준 `fac750a`. 동결 가중치 2종의 SHA-256 일치와 운영 CPU 로더의 정상 로드를 확인했다. 원본 200개·보조 자료 14개를 재확인하고 Git 제외 루트 `.env`에 `BOM_v2.xlsx`의 합성 원본 지문과 USD 1.00 한도를 설정했다. 실제 Solar 결합 E2E는 `UPSTAGE_API_KEY` 입력 대기다.

2026-11-29 (KST), 현재 Windows PC. 김대영 통합 작업, 기준 `fac750a`. 이 작업에 대한 사용자 승인으로 전용 Docker PostgreSQL 16.6과 Alembic `0010`을 사용했다. Edge 8단계에서 이훤 원본 품목 한 행의 수동 매핑·DB 승인, 원본 BOM·재고·판매의 필수 필드 보류, 기존 판매 원장의 승인 수요 498행→3개월 예측 27행→계획 3안과 What-if 저장까지 확인했다. 변환 이력에서 배치 ID로 검토 대상을 열고, What-if는 실행한 조건으로 결과를 표시하도록 수정했다. 비DB pytest 1,436 통과·72 건너뜀, OpenAPI·Schema·TypeScript·Vite 통과. 비DB 브라우저에서 현재 화면의 매핑 3개 통과, 기존 PPT 화면을 가정한 회귀 8개 실패. 두 가중치와 Upstage 키가 없어 동결 ML과 Solar 실검증이 남았다. Commit·Push는 별도 승인 대기다. [화면·DB 실행 근거](MIDTERM_DEMO_READINESS_20261129.md#현재-windows-pc의-격리-postgresql-및-edge-검증)

2026-11-29 (KST), 보조 Windows PC. 기준 `fac750a`에서 매핑 검증 원본을 `f874ddeb`의 이훤 XLSX 200개로 고정했다. 원본 200개 바이트와 기존 계획 보조 자료 14개의 지문을 확인했다. 이훤의 기존 표 탐지 모듈을 범위 선택 UI에 연결했다. `BOM_v2.xlsx`의 후보 3개, 좌표 수정, 수동 매핑, 필수 역할 HOLD를 Chromium에서 확인했다. 비DB 브라우저 1개·API/계약 2개 및 TypeScript·Vite 통과. 실모델·Solar와 PostgreSQL 승인부터 예측·계획·What-if는 미실행이며 Commit·Push는 별도 승인 대기다. [승인된 개발 PC 인계](MIDTERM_DEMO_READINESS_20261129.md#원본-200개-기준--승인된-개발-pc-인계)

2026-11-29 (KST), 보조 Windows PC. 기준 `fac750a`에서 중간평가 최우선 순위를 기존 원본을 사용하는 서비스 E2E로 변경했다. 김대영 범위의 선택 표 등록·재검증·승인 계약과 정마나미 담당 자료 넣기 화면의 최소 연결을 적용했다. 실제 Chromium 3개와 비DB API·계약 39개 통과. 이훤 inbox `BOM_v2.xlsx`, `download (25).xlsx`, `data.xlsx`는 분류 후 직접 범위를 선택하고 필수 정보 누락에 HOLD하는 흐름을 확인했다. 기존 프로젝트 `판매현황_2026.csv`는 저장 없이 18,346행을 108개 월수요로 변환했다. 실가중치·Solar·PostgreSQL 승인 이후 예측·계획·What-if 실검증과 Commit·Push는 남았다. [단계별 검증](MIDTERM_DEMO_READINESS_20261129.md#제출-준비--보조-windows-pc의-기존-inbox-경로)

2026-11-29 (KST), 보조 Windows PC. 김대영 담당 범위의 기준 `fac750a`에서 합성 출처·데이터셋·동의·비용 조건부 Solar 검토를 두 일반 추천 API에 연결했다. Preview·Mini·Pro, 역방향·전문·후보별 검토 및 로컬 복귀를 HTTP 대역으로 확인했다. 비DB 1,435 통과·72 건너뜀, OpenAPI·Schema·TypeScript·Vite 통과. 실제 Chromium의 BOM 분류·표 선택·수동 매핑 재확인 1개 통과, 기존 브라우저 모음 8개는 이전 화면의 선택자·텍스트가 맞지 않아 실패했다. 가중치·봉인 자료·키 부재로 실모델·Solar·성능 비교는 미실행이며 신규 유료 호출과 비용은 0이다. 정마나미 담당 화면 동의·결과 연결, 승인된 개발 PC의 실DB E2E, Commit·Push 검토가 남았다. [통합 및 검증 근거](MAPPING_FULL_PIPELINE_INTEGRATION.md)

2026-11-29 (KST), 메인 Windows PC. 김대영이 `5d47dd9` 기준의 중간평가 검증 변경과 함께 사용할 루트 실행 가이드를 작성했다. 새 체크아웃의 clone·fast-forward·기본 및 CPU AI 의존성 설치와 모델 2종 로드를 확인했고 기존 DB와 분리된 수동 시연 실행에서 React·FastAPI·데이터셋·Ctrl+C 정리를 확인했다. 실행 가이드와 시연 작업 8개를 같은 변경으로 반영한다. [Windows 실행 가이드](../RUN_GUIDE.md)

2026-11-29 (KST), 메인 Windows PC. 로컬과 원격 main `5d47dd9`에서 공식 합성 파일 10개 등록·승인, 판매 정제 86,214→498행, 선택 XLSX 변환 이력, 3개월 예측 27행, 계획 3종 비교·BASE 저장·재사용, What-if 2종 저장, 이력 복원까지 Edge 11단계를 확인했다. 현재 입고 원장에 취소 개정이 승인된 뒤에도 What-if가 저장된 부모의 입고 잔량을 사용하도록 화면을 수정했다. 비DB 1,432통과·69건너뜀, OpenAPI·Schema·TypeScript·Vite 통과. 전용 회귀 SQL은 롤백 후 63개 테이블 지문 일치, 시연 임시 DB는 종료했다. 기본 AI 추천 유지, 신규 Solar 호출 0. 일반 BOM·재고 XLSX 선택 범위는 추천용이며 판매 변환은 선택 범위 저장을 지원한다. [실행 방법과 시연 증거](MIDTERM_DEMO_READINESS_20261129.md)

2026-11-29 (KST), 메인 Windows PC. 김대영이 동결 매핑 연구 소스와 선택형 MVP를 Git 반영용으로 정리했다. 기본 비활성과 기존 5개 유형 추천 응답의 일치를 확인했다. 전체 비DB 1,432통과·0실패·69건너뜀, OpenAPI·Schema·TypeScript·Vite 통과다. 새 PC의 CPU 의존성 설치와 두 가중치 SHA 검증·복원 절차를 정리했다. 최신 소스와 전 단계 PostgreSQL·Edge 결과의 적용 범위를 대조했으며 이번에는 DB·Solar를 실행하지 않았다. 기업 양식 검증, 조직 권한 및 선택 범위 일반 등록은 후속 과제다. [MVP 설정과 복원](MAPPING_MVP_INTEGRATION_20261129.md)

2026-11-29 (KST), 메인 Windows PC. 김대영이 `e6b540e`에서 동결 전체 근거 결합과 기존 두 CPU 모델을 BOM·재고 XLSX 읽기 전용 추천에 연결했다. 기본값은 기존 `recommend()`이며 선택 범위와 서버 데이터셋 허용 목록에서만 켤 수 있다. 실제 SQL과 Edge에서 수동 열 확인·재검증·명시 승인 후 재고 0→2행을 확인했다. 전체 비DB 1,432통과·69건너뜀, OpenAPI·타입 검사·Vite 빌드 통과, 신규 Solar 호출과 비용 0이다. 선택 범위 일반 등록과 조직 권한은 기존 서비스의 후속 과제다. 기업 양식 확보 전 추가 모델 학습과 운영 전환을 보류한다. Commit·Push 미실행. [MVP 구조·실측·롤백](MAPPING_MVP_INTEGRATION_20261129.md)

2026-11-29 (KST), 메인 Windows PC. 김대영이 `e6b540e`에서 기존 99양식군을 5폴드로 검증하고 H·I·Phase 9의 320문서를 로컬 재생했다. 개발 Top-3는 헤더 Dense 1,296/1,461에서 표 문맥 Dense 1,460/1,461로 개선됐다. H 최저 `fixture-kit` 54/68의 누락 14열은 기존 Top-3에 모두 있었고 역할 충돌로 보류됐다. Hard-negative Dense가 기존 무료 경로에 H 0·I 1·Phase 9 2정답을 추가했다. 새 단계형은 Phase 9 요청을 188→148회로 줄였으나 H·I가 품질 목표에 미달했다. 전체 근거 결합과 기존 운영 정책을 유지하고 추가 모델 학습을 종료한다. 실제 신규 호출·비용 0, 집중 비DB 31통과, 운영·DB·동결물 보존, Commit·Push 미실행. [후보 검색·무료 모델 연구 결과](MAPPING_RETRIEVAL_AND_LOCAL_MODEL_OPTIMIZATION_20261129.md)

2026-11-29 (KST), 메인 Windows PC. 김대영이 `e6b540e`에서 동결 v2와 단계형 정책의 320문서를 재생하고 독립 근거·반증·표 공동 배정으로 결합했다. H 736/1/31, I 682/0/8, Phase 9 1,028/1/11로 전체 목표를 달성했으며 정상 HOLD 584/584·변환 98/98을 보호했다. 최저 양식군 Recall은 H 79.41%, I 94.87%, Phase 9 91.07%이고 무료 우선은 H·I 목표에 미달해 운영 적용을 보류한다. Lee/A~F 기존 OOF 2,311열과 99양식군으로 보정기를 비교했으며, 보정 추가의 재생 개선은 없었다. 신규 호출·비용 0, 집중 비DB 28통과, 원본·운영·DB 보존 및 Commit·Push 미실행. [양식군 최저 성능과 공통 판단 결과](MAPPING_DOMAIN_GENERALIZATION_20261129.md)

2026-11-29 (KST), 메인 Windows PC. 김대영이 `e6b540e`에서 Lee/A~F 양식군 OOF 2,311열로 무료 선택 경계를 검증하고 H·I·Phase 9 320문서에 후보별 근거·표 공동 배정·문서 단계형 추론을 오프라인 비교했다. 업무 역할을 검증한 단계형은 Phase 9 개발 재생 1,029/0/11, 정상 HOLD 320/320·변환 10/10 보호, 기존 정답 560/560 유지다. 같은 경로는 H 686/6/78, I 623/4/64여서 운영 적용 보류다. Phase 9 가상 호출 147회(80문서), 추정 USD 0.0203392464, 실제 신규 호출·비용 0. 기존 연구·운영·DB 보존, 집중 비DB 테스트 25통과, Commit·Push 미실행. [후보 판별 및 선택적 추론 결과](MAPPING_CANDIDATE_SELECTION_OPTIMIZATION_20261129.md)

2026-11-29 (KST), 메인 Windows PC. 김대영이 `e6b540e`에서 Phase 9 동결 결과를 보존하고 오추천 14·과다 HOLD 466열을 진단했다. 457열은 검토 대상에서 빠졌으나 Solar 전수 응답에 정답 후보가 있었고, 20열은 등록 가드, 2열은 모델 합의, 1열은 로컬 순위 및 Solar 후보 한계에 걸렸다. 후보별 교차검증은 943정답/31오추천/83 HOLD, 가드 적용 Oracle 상한은 1,020/1,040이다. 독립 성능은 기존 수치를 유지하며 공통 v2 운영 적용은 보류한다. 모델별 100응답, 캐시 88건 재사용·신규 212회, 공개 요율 추정 USD 0.0331643378·보수 원장 USD 0.0646939458, 미확정 0. 집중 비DB 테스트 20통과, 운영·DB·동결물 보존 및 Commit·Push 미실행. [Phase 9 실패 분석 및 전수 비교](MAPPING_PHASE9_FAILURE_ANALYSIS_20261129.md)

2026-11-28 (KST), 메인 Windows PC. 김대영이 `e6b540e`에서 Phase 9 BOM·재고 Risk 20·Holdout 80 합성 CSV를 기존 `recommend()`, 무료 v2, 실제 Solar 결합으로 한 번 검증했다. Holdout 정확/오추천/과다 HOLD는 168/0/664, 396/12/424, 460/12/360이다. Solar 결합 정밀도 97.46%·Recall 55.29%·과다 HOLD 43.27%로 세 목표 미달이며 운영 적용을 보류한다. 실제 88회·40문서의 검증 토큰 비용은 VAT 포함 공개 실적 요율 추정 USD 0.0090420902, 보수 원장 USD 0.0168517602, 추가 미확정 예약 0이다. 예측·요청 봉인 후 채점, 비DB 집중 테스트 20통과, 기존 정책·운영 API·DB·동결물 보존. 독립 XLSX 검증은 미실행이며 Commit·Push는 수행하지 않았다. [독립 검증 실측 및 운영 판단](MAPPING_INDEPENDENT_VALIDATION_RESULT_20261128.md)

2026-11-28 (KST), 메인 Windows PC. Phase 9 실행 전 `e6b540e`에서 공통 단건 v2를 운영 적용 후보로 선정하고 체크포인트·요청/응답 359건·동결 결과 지문을 보존했다. Lee·A~F·G 418문서와 Phase 9의 동일 표 구성·관측은 0건이다. Selection은 개발 확인 전용이며 BOM·재고 Risk 20·Holdout 80을 독립 의미 검증으로 사전 등록했다. 유료 예약 상한은 300회·USD 1.49116000이다. [독립 검증·운영 통합 계획](MAPPING_INDEPENDENT_VALIDATION_PLAN_20261128.md)

2026-11-28 (KST), 메인 Windows PC. `e6b540e`에서 공통 단건 v2를 동결했다. 같은 H·I 원본 220문서에서 H 735정답/0오추천/33 과다 HOLD, I 681/0/9로 세 품질 목표를 충족했다. 기존 동결 정답 723/734·671/672를 보존했고 Solar 대상은 H 107→72, I 82→40문서다. 359개 정확 지문의 보관 응답을 이용해 신규 호출·비용 0이다. 재고 방향, BOM 키·순번·정격 산출량과 후보별 반증을 같은 표의 실제 관계로 검증했다. H·I는 재사용한 연구 패널이며 Phase 9와 운영 적용은 별도 검증·승인 대기다. [v2 결과와 재현](MAPPING_COMMON_POLICY_V2_20261128.md)

2026-11-28 (KST), 메인 Windows PC. `e6b540e`에서 김대영이 컬럼 매핑의 공통 단건 v1을 고정하고 H·I 원본 XLSX 220개를 같은 전처리·CPU 체크포인트·판정 규칙으로 실행했다. 캐시 포함 H 653정답/18오추천/102 과다 HOLD, I 626/20/56으로 두 패널의 목표 미달이다. 캐시 적중 499/567, 신규 호출 0건이다. 68건 추가 호출만으로는 잠긴 오추천 때문에 정밀도 98%를 달성할 수 없다. 기존 `recommend()` 유지와 BOM·재고 읽기 전용 통합 절차를 기록했다. Phase 9 분할·승인 지문 보존, 실제 평가는 별도 승인 대기다. 비DB 1,423통과·69건너뜀, 격리 연구 139통과. [공통 정책 실측 및 운영 준비](MAPPING_PRODUCTION_READINESS_20261128.md)

2026-11-28 (KST), 메인 Windows PC. `e6b540e`에서 보조 PC 매핑 인계 ZIP 23,295개 및 압축 해제 SHA를 검증하고 신규 연구 파일 13,963개를 복원했다. 동일 경로의 바이트 차이 38건은 기존 파일과 격리 사본에 각각 보존했다. CPU·캐시 재생에서 H 단건 734/14/31, I 단건 672/10/15, H 묶음 742/11/22와 전체 컬럼 예측 파일 바이트가 원본과 일치했다. 캐시 고유 5,644건과 두 원장 범위를 대조했다. Phase 9를 읽기 전용으로 확인했다. 다음은 공통 단건 정책 선정과 신규 기업 양식 로컬 검증이다. [연구 결과](MAPPING_RESEARCH_FINAL_REPORT_20261127.md) · [운영 계획](MAPPING_PRODUCTION_INTEGRATION_PLAN_20261127.md)

2026-11-26 KST, 보조 PC. 고정 H에서 기존 XGBoost·신경망까지 같은 열로 대조하고 A~G·이훤 자료로 로컬·BOM 모델을 학습했다. 로컬 선택 게이트는 500정답·89오추천·202 HOLD, 열별 CatBoost 신모델은 452정답·44오추천·276 HOLD였다. 충돌 65문서의 Pro 캐시 교체는 531정답·36오추천·211 HOLD, 이전 85문서 방식 대비 과거 토큰 비용 약 24% 절감이었다. Pro 원응답의 정답 제외 22건을 검토 후보로 보존했다. 목표 미달로 운영 보류, 신규 데이터·유료 호출 0, 비DB 1,521 통과·69 건너뜀, Commit·Push 승인 대기. [고정 H 연구 결과](MAPPING_FIXED_H_OPTIMIZATION_20261126.md)

2026-11-26 KST, 보조 PC. H 120 XLSX·768 직접 열을 공통 벤치마크로 동결하고 규칙·ML·E5·BGE·Cross-Encoder·Solar 및 하이브리드를 비교했다. Pro HOLD 214와 오추천 9건을 원본 응답까지 대조했다. H 업무관계·보류 보존 정책은 319→338 정답이었다. 한 번 봉인한 I 100 XLSX·690 직접 열에서 하이브리드 406정답·52오추천·255 HOLD, Pro 513정답·10오추천·171 HOLD였다. 하이브리드는 93문서 호출·비용 6.38% 절감으로 독립 목표 미달, 운영 보류다. 신규 352응답·비용 계산 USD 0.10981388, 비DB 1,518 통과·69 건너뜀, Commit·Push 승인 대기. [비교·라우팅·실측 보고서](MAPPING_LOW_COST_HYBRID_20261126.md)

2026-11-26 (KST), 보조 PC. 메인 PC Phase 8 원장과 기존 캐시 2,081개·추가 30개를 일치 검증하고 기존 원본을 백업했다. 공식 사용액 VAT 환산 USD 1.826478676과 과거 미확정 예약을 분리했다. Solar 개발 132건·H 360건의 합계는 계산·예약 USD 0.0960719122, 타임아웃 18건과 응답 미확정 1건이다. H의 G 선정 Mini→Pro는 551/768·정밀도 95.83%·HOLD 26.56%, Pro는 552/768·정밀도 98.40%·HOLD 27.86%였다. 독립 목표는 미달, 운영 적용 보류. 비DB 1,515 통과·69 건너뜀, Commit·Push 승인 대기. [실제 Solar 결과와 정산](MAPPING_SOLAR_LIVE_AND_SETTLEMENT_20261126.md)

2026-11-26 (KST), 보조 PC. 승인된 공용 연구 한도를 USD 20으로 조정하고 별도 연구 USD 3 및 개발 USD 1·H USD 2를 적용했다. 요청 132개의 지문과 상한 USD 0.14854312를 재현했다. 기존 인계본에도 메인 PC 최신 원장·Phase 8 응답 30개가 없어 유료 호출 0건이다. G 임곗값 완화는 HOLD 177→38건, 오추천 48→143건으로 채택하지 않았다. 원장·Phase 9 동결 보존, 비DB 1,510 통과·69 건너뜀, Commit·Push 승인 대기. [원장 검증과 재개 절차](MAPPING_SOLAR_PAID_RESUME_20261126.md)

2026-11-26 (KST), 보조 PC. 김대영이 Solar 캐시 응답 1,380건을 재생하고 G의 동결 CatBoost 423정답·48오추천·177 HOLD를 재현했다. 새 H 120 XLSX·12양식군·직접 768열을 동결했으며 로컬은 319정답·47오추천·433 HOLD였다. USD 3 연구 전용 가드를 만들고 G 개발 132건·USD 0.14854312 상한을 고정했다. 공용 원장 최신 SHA 불일치 및 기존 USD 10 잔액 부족으로 신규 호출 0건이다. 비DB 1,508 통과·69 건너뜀. 운영 적용 및 Commit·Push 승인 대기. [Solar 비교·비용 가드·독립 평가](MAPPING_SOLAR_HOLD_STUDY_20261126.md)

2026-11-26 (KST), 보조 PC. 김대영이 Upstage 공식 Usage CSV 16행과 공용 원장을 읽기 전용 대조했다. 공급사 사용액은 세전 USD 1.66043516, 전액 크레딧 처리였다. 내부 예약 USD 7.88260000은 실패 8건·페이지 계측 누락 응답 5건이었다. USD 20에서 공식 사용액을 VAT 포함으로 차감한 연구 잔액은 USD 18.173521324이며, 기존 메인 PC 실행기 원장 기준은 USD 10.07932363이다. 원장과 Phase 9 동결을 보존했고 신규 유료 호출 0건, 실행 승인은 대기다. [공식 CSV 대조 및 Solar 실험 재검토](MAPPING_UPSTAGE_USAGE_RECONCILIATION_20261126.md)

2026-11-26 (KST), 보조 PC. 김대영이 컬럼 매핑 기준선을 동결하고 F 오류 129건을 전수 분석했다. HGB·LightGBM·XGBoost·CatBoost·로지스틱과 4종 순위 학습, E5 및 Cross-Encoder 실제 가중치 갱신을 양식군별로 비교했다. F 교차검증의 CatBoost·별도 게이트는 정답 474→522/579, HOLD 77→43, 정밀도 93.05%였다. 미사용 G 108양식에서 정답 394→423/612, HOLD 199→177, 정밀도 89.81%, Recall 69.12%, 신규 오추천 3건이었다. 원본 정답 283건 보존, 변환 필요 열 오추천 3건과 독립 목표 미달로 운영 적용은 보류했다. 비DB 1,501 통과·69 건너뜀, Commit·Push 승인 대기. [학습·양식군 검증·복원 기록](MAPPING_MODEL_GENERALIZATION_TRAINING_20261126.md)

2026-11-26 (KST), 보조 PC. 김대영이 이전 매핑 정책과 979개 관련 파일 및 기준 예측을 동결했다. 개발로 전환한 E 26양식에서 HOLD 16건 및 인적 식별자 오추천 1건을 분석해 정확 추천 99→115/115, 오추천 1→0을 확인했다. 신규 F 108양식·직접 대상 579열에서 동결 문맥 정책으로 정확 추천 462→474, 과다 HOLD 89→77(13.30%), 정밀도 87.50%→90.11%, Recall 81.87%였다. 기존 정답 손실·신규 오추천은 0건이나 독립 목표는 미달했다. 비DB 1,498 통과·69 건너뜀. 운영 적용·Commit·Push 승인 대기. [독립 결과·신뢰구간·복원 절차](MAPPING_HOLD_FINAL_GENERALIZATION_20261126.md)

2026-11-26 (KST), 보조 PC. 김대영이 이전 매핑 정책·학습 모델·평가 자료와 전체 예측을 동결하고, 개발 전환 D 18양식의 HOLD 17건과 오추천 5건을 전수 분석했다. 필드·업무별 임곗값, Hard Negative 로지스틱·HGB와 역할·값·행 문맥 결합을 비교했다. 최종 정책은 원본 283/283을 보존했고 D는 65→82/82, HOLD 17→0, 오추천 5→0이었다. 동결 후 미사용 E 26양식에서 정답 80→99/115, 과다 HOLD 35→16, 정밀도 91.95%→99.00%, 신규 오추천 0이었다. 미지원 `m`은 의미 후보와 직접 추천을 분리했다. 비DB 1,491 통과·69 건너뜀. 운영 적용·Commit·Push 승인 대기. [비교·오류 분석·재현](MAPPING_HOLD_OPTIMIZATION_20261126.md)

2026-11-26 (KST), 보조 PC. 로컬 `main`과 원격을 `3a45033`으로 맞추고 진행 문서를 병합했다. 김대영이 매핑 HOLD 54열을 전수 감사했다. 개발 전환 B는 과다 HOLD 54→5/75, 정답 20→70, 기존 오추천 1건 교정이다. 다섯 열의 `m` 단위는 의미 후보로 표시하고 직접 추천은 보류했다. 새 동결 D 18양식에서 HOLD 58→17/82, 정답 24→65, 추천 정밀도 88.89%→92.86%를 확인했다. 오추천 3→5 및 정상 HOLD 18→16으로 사용자 확인용 연구를 유지한다. 비DB 1,486 통과·69 건너뜀, Commit·Push 승인 대기. [전수 감사·비교·재현](MAPPING_HOLD_RESUME_20261126.md)

2026-11-25 (KST), 보조 PC. 김대영이 매핑 연구를 중단하고 PC 인계를 준비했다. 최신 연구 기준은 `typed-agreement-top3`이며 미사용 14양식의 과다 HOLD 54/75가 다음 우선 과제다. 바탕화면 `chungpamo_handoff`의 `COPY_STATUS.csv`에서 복사·누락 상태와 SHA를 확인한다. 공용 원장은 보조 PC 사본을 보존했으며 Phase 9 동결 파일 6개는 원본 PC에서 확보해야 한다. Commit·Push 승인 대기. [인계 및 재개 절차](MAPPING_RESEARCH_HANDOFF_20261125.md)

2026-11-25 (KST), 보조 PC. 김대영이 컬럼 매핑 연구의 기준을 단일 직접 추천과 과다 HOLD로 재정립했다. 올바른 표·스키마를 지정한 이훤 XLSX 200개(422표·3,605열)에서 무오류 기준선의 과다 HOLD 78건을 전수 분석했다. 원본 학습·개발에서 업무 근거와 HGB가 합의하는 복구로 205→283건 정확 추천, 오추천 0이었다. 1차 HGB 단독 복구는 독립 A에서 23건 오추천으로 탈락했다. 정책 재동결 후 미사용 B 14양식에서 과다 HOLD 74→54/75, 정확 추천 0→20, 기존 오추천 1건 유지·신규 오추천 0건, 정밀도 95.24%였다. 사용자 확인 유지, 운영 적용 보류. 비DB pytest 1,461 통과·69 건너뜀. 로컬 `d62bd84`, 원격 `27f605d`, Commit·Push 승인 대기. [고정 평가·열별 감사·재현 절차](MAPPING_HOLD_REDEFINITION_20261125.md)

2026-11-25 (KST), 보조 PC. 김대영이 이훤 개발 원본 200개·422표·3,605열의 셀·표준 매핑 정답을 고정했다. 기준 시트 탐지 422/422, 추가 seed 200개 456/456이다. BOM 269개 직접 정답에서 기존 최신 추천은 기본 파서 Top-1/3 8/9, 자동·정답 범위 227/269였다. 신규 Ranker 결합은 199/199, 검토 Top-3는 269개였다. 최종 SAP의 구성품 코드·단위 86/86과 비매핑 노출 379→0을 사후 계층 보강으로 확인했다. 평면·재고 일반 추천이 줄어 운영 적용은 보류한다. 기존·신규 Cross-Encoder/E5와 Qwen 단축 후보 비교, BOM/수주/재고/혼합 마스터 변환 초안을 완성했다. 비DB pytest 1,455 통과·69 건너뜀, 소스·원장 SHA 유지, Commit·Push 승인 대기다. [전수 정답, 학습 및 실패 감사](MAPPING_CLASSIFIER_CORPUS_20261125.md)

2026-11-25 (KST), 보조 PC. 김대영이 제조업 컬럼 매핑 연구에서 분류·랭킹 모델 10개군을 32회 학습하고, 다국어 교차 인코더·E5·Qwen 0.5B LoRA의 가중치를 갱신했다. 신규 합성 XLSX 32양식에서 기존 정답 118개를 모두 보존하고 제품 코드 2개를 복구해 Top-1 120/143(83.92%), Top-3 133/143(93.01%)를 기록했다. 검토용 Top-3는 140/143이며 자동 기본 선택의 보정 기준을 충족한 열은 없다. Qwen HOLD 보완은 비매핑 후보 노출이 늘어 보류했다. 양식 추천 0→14/30, 확인 좌표 기반 미리보기 통과 12/28, CSV·XLSX 원본 값 각각 973/973 보존. 운영 정책 적용은 보류 중이다. 비DB pytest 1,436 통과·69 건너뜀. [학습·독립 평가 및 재현 절차](MAPPING_MODEL_TRAINING_20261125.md)

2026-11-25 (KST), 보조 PC. 김대영이 퇴역 XLSX의 20개 직접 실패와 공개 자료의 비매핑 후보 노출을 전수 분석했다. 수동 헤더 규칙 추가 없이 E5·학습 판별·대상 중심 검색 등을 비교하고 신규 27양식에서 동결 단계적 복원의 Top-1 76→84/121(69.42%), Top-3 81→109/121(90.08%)을 확인했다. 후보 누락은 18→9, 비대상 후보 노출은 15→24/33이었다. 공개 관측·WMS에서 직접 후보 순위는 개선되지 않았고 공개 파생은 11/16·13/16을 유지했다. 기본 선택 일치의 정밀도 18/23으로 운영 적용은 보류한다. 양식 추천은 퇴역 XLSX 0→8/16, 신규 0→10/27이었고 확인 좌표의 신규 원본 값 870/870을 보존했다. Solar 캐시 230건 재생, 새 조사 자료와 일치 0, 신규 외부 AI 호출 0, Phase 9 원장 일치. 비DB 1,431 통과·69 건너뜀. 기존 로컬 연구·브라우저 작업을 보존했고 Commit·Push는 승인 대기다. [결과·실패 전수 분석·메인 PC 계획](MAPPING_TRANSFER_IMPROVEMENT_20261125.md)

2026-11-25 (KST), 보조 PC. 김대영이 동결 컬럼 매핑 정책의 일반화와 신뢰도를 검증했다. 기존 366열의 Top-1·Top-3 100%를 재현했으며 훈련·선택 파일과 동일 원본/헤더 및 추론 라벨 유입은 확인되지 않았다. 수동 역할 규칙은 기존 직접 열 329/366, 새 XLSX 9/54에 바로 맞았다. 별도 XLSX 16표에서 Top-1 34/54(62.96%), Top-3 43/54(79.63%)였다. 공개 UCI·설계 BOM은 직접 4/4에 그치고 비대상 후보 노출 8/22가 있었으며 ERPNext 예제·명세를 별도 집계했다. Phase 1~8 로컬 회귀와 소거를 완료했다. 기본 선택 확대는 독립 보정 근거 부족으로 보류했고 모든 검토 후보를 유지했다. 기존 예제 양식에 필수 열 보완 안내를 추가해 15→20/25 제시, 등록 검증 통과는 20/25였다. 새 XLSX의 양식 자동 추천은 0/16이었다. 비DB 1,426 통과·69 건너뜀. 원격 `27f605d`와 로컬 `d62bd84`의 공통 문서 변경, 기존 작업물 및 Phase 9 원장을 보존했다. 운영 적용·Commit·Push는 대기다. [일반화·신뢰도 보고서](MAPPING_GENERALIZATION_RELIABILITY_20261125.md)

2026-11-25 (KST), 보조 PC. 김대영의 최우선 과제는 AI 컬럼 매핑의 직접 HOLD 회수다. Phase 5·6의 380문서·3,272열을 재현한 선행 연구의 Top-1 오류 29열, Top-3 누락 30열, 비매핑 후보 노출 52열을 분석했다. 이번 정책은 개발·회귀에서 59열을 모두 Top-1으로 복원하고 기존 고신뢰 137정답·0오추천을 보존했다. 두 차례 진단 후 동결한 정책의 최종 신규 합성 60문서·15양식군은 직접 366열 Top-1·Top-3 100%, 고신뢰 116정답·0오추천, 비직접 315열 후보 노출 0이었다. 확인 좌표를 쓴 양식 미리보기 25건에서 원본 값 748/748 보존, 등록 검증 20/25 통과였다. 실기업 데이터와 사용자 부담 검증은 후속이다. 운영 매핑·등록·승인 미적용, 신규 외부 호출 0, Phase 9 원장 SHA 일치, 전체 비DB 1,421 통과·69 건너뜀. 로컬 `d62bd84`와 원격 `27f605d`의 공통 문서 변경 및 기존 브라우저 작업을 보존했다. Commit·Push는 사용자 승인 대기다. [후속 연구·오류 산출물](MAPPING_HOLD_RECALL_FOLLOWUP_20261125.md) · [선행 연구](MAPPING_HOLD_RECALL_RESEARCH_20261125.md)

2026-11-27 KST, 로컬 main `3a45033` 기준 보조 PC. 고정 H(120문서·768개 직접 매핑 대상)에서 후보 순위와 추천 검증을 분리했다. 보수 HGB 무료 검증은 **473정답·41오추천·258 과다 HOLD**로 이전 무료 정답 462개를 모두 보존하고 11개를 복구했다. 구 게이트의 91건과 Pro HOLD 214건은 열별로 감사했다.

2026-11-26 (KST), 보조 PC. 이희원이 기준 `3a45033`에서 충파모 합성 판매 실적으로 Kaggle 실험과 같은 절차(검증 2025 / 테스트 2026, rolling-origin, 실제 `engine.forecast.run`)의 수요예측 백테스트를 했다. h=2 검증 WAPE MA12 0.0723 / LightGBM 0.0644로 사전 채택 규칙(5% 이상 개선, |Bias| ≤ 5%)은 형식상 통과했으나, 차이는 명절 선물세트 한 제품에서 나오고 제외 시 검증 동급·테스트 MA12 7.8% 우위다. 합성 데이터를 모델 선택 근거로 쓰지 않는다는 원칙에 따라 **P50 기본값 MA12 유지(엔진 변경 없음)**. 2026 테스트 P80 커버리지 0.71·P90 0.80(목표 미달)과 명절 제품 예측 한계를 개선 후보로 기록했다. 엔진 테스트 112 passed. [백테스트 기록](../modules/planning_engine/synthetic/FORECAST_BACKTEST_20261126.md)

2026-11-25 (KST), 메인 Windows PC. CHECK 복구 비교와 앞선 C02 문서 6개를 `a22ea37`로 main에 반영했다. 승인된 회귀 `0010` Edge에서 공식 10개 파일 분류→등록·승인→예측→BASE·재사용→두 What-if→이력·새로고침을 화면으로 확인했다. 별도 HOLD 화면 재검증 1→2, XLSX 범위·매핑 및 네트워크 경고도 확인했다. 격리 복제본에서 Migration 잠금·중간 오류 전체 롤백, 개발 `0010`/공식 입고 지문 보존과 신규 백업을 검증했다. 변환 중복 HTTP 200을 OpenAPI에 추가했고 전체 비DB 1,423통과·69건너뜀, 실제 회귀 pytest 1통과, TypeScript·Vite·기동·OpenAPI 통과다. 메인 PC의 백엔드 안정화 작업을 마무리했다. 다음 PC의 시작점은 main의 `fix: complete backend stabilization and end-to-end verification` 커밋이다. 부모 입고 UI·예정 입고 자동 분류·정식 결재 정책은 담당자 후속이며 정식 계획 APPROVE는 501이다. [API 전수 검증·성능·시연](BACKEND_STABILIZATION_VERIFICATION_20261125.md)

2026-11-25 (KST), 메인 Windows PC. `9e61ef8` 기준 기존 CHECK 10개의 실제 SQL 평가 113개 일치, 원문 지문 725/735·제한 정규화 735/735로 격리 복구 및 `0010` 적용을 완료했다. 직접 승인 후 개발 `0010`을 1회 적용하고 기존 데이터·이력 지문과 읽기 전용 API 35개를 확인했다. 공식 합성 `PO-2701-001`은 등록 201·재검증 200·승인 200, MR-N3 82,100→92,100 kg, 세 후보의 1월 신규 발주량 0이다. 실제 Edge에서 입고 조회·예측·BASE 저장·두 입고 What-if·이력 새로고침 통과. 등록·승인은 첫 실행에서 API 보조, 화면은 보완 검증 대상이다. 전체 비DB 1,422통과·69건너뜀, TypeScript·빌드·기동/OpenAPI 통과. [실DB 적용과 공식 입고](PLANNING_POSTGRESQL_INTEGRATION_VERIFICATION_20261124.md#2026-11-25--check-의미-검증-기존-데이터의-0010-적용-및-공식-합성-입고) · [Edge와 팀 인계](FRONTEND_BACKEND_CONTRACT_FOLLOWUP_20261125.md#2026-11-25--메인-pc-edge와-실제-회귀-api-점검)

2026-11-25 (KST), 메인 Windows PC. 격리 PostgreSQL 16.6에서 개발 `0009` 백업 복구 성공. 데이터 지문 60/60, 제약·함수 등 객체 정의 725/735, 컬럼·인덱스 660/660, 승인 16배치·예측 2건 일치. `public`의 CHECK 10개 배열 캐스트 표현이 달라 원문 지문 조건에 따라 격리 `0010` 적용을 중단했다. 새 리허설 컨테이너·볼륨만 정리, 개발 `0009`와 두 백업 SHA 보존. 배열 캐스트만 정규화한 후속 격리 검증과 개발 적용은 별도 승인 대기다. [복구 리허설 결과](PLANNING_POSTGRESQL_INTEGRATION_VERIFICATION_20261124.md#격리-복구-리허설-실측--2026-11-25-kst)

2026-11-25 (KST), 메인 Windows PC. 개발 PostgreSQL `0009`의 비공개 커스텀 백업 **320,589 bytes**를 생성했고 목차 473항목(테이블 데이터 60개)·SHA·전체 디코딩을 확인했다. 승인 16배치·예측 2건과 백업 전후 개발 지문 60/735/660, 이전 `0008` 백업이 일치했다. 별도 네트워크 없는 새 컨테이너·볼륨을 복구 리허설 대상으로 설계했다. 신규 DB 생성·복구 리허설·개발 `0010` 적용은 각각 별도 승인 대기다. [백업 증거·격리 복구 계획](PLANNING_POSTGRESQL_INTEGRATION_VERIFICATION_20261124.md#0009-백업-실측--2026-11-25-kst)

2026-11-25 (KST), 메인 Windows PC. `main`과 `origin/main`이 `27f605d`로 일치하는 상태에서 전체 비DB pytest **1,404통과·0실패·69건너뜀**과 수정된 `backend.ps1`의 실제 HTTP 기동을 확인했다. 제공된 OpenAPI가 저장소 스냅샷과 일치한다. 개발 `0009` 지문 60/735/660과 DDL 권한·대상 스키마, 기존 `0008` 백업 아카이브의 해시·목차·디코딩을 읽기 전용으로 확인했다. P4의 현 `0009` 백업 절차, 별도 승인 적용 명령, 실패 대응, 브라우저 계획을 기록했다. 다음은 적용 승인과 최신 백업 준비, 정마나미 담당 부모 스냅샷 UI 보완이다. [P4 적용 준비 및 브라우저 E2E](PLANNING_POSTGRESQL_INTEGRATION_VERIFICATION_20261124.md#p4--개발-db-적용-준비와-브라우저-검증-계획)

2026-11-25 (KST), 메인 Windows PC. 기준 `27f605d`의 전용 회귀 PostgreSQL `0010`에서 C02 지정 쓰기 테스트를 1회 실행해 **1통과·0실패·0건너뜀**. CSV 등록·재검증·승인과 원본 추적, GET 0→1건, 1월 MR-N3 82,100→92,100 kg 및 신규 발주 0, 부모 기반 입고 5,000/0 kg What-if 저장·재사용, 동시 승인과 SQL 롤백을 검증했다. 회귀 29개 테이블 정리 후 업무 행 0개, 개발 `0009` 지문 60/735/660 일치. `scripts/backend.ps1`의 루트 경로 수정 후 HTTP 기동 확인, 비DB 집중 104통과·1건너뜀. 개발 DB 적용은 별도 승인 대기다. [실DB 재검증](PLANNING_POSTGRESQL_INTEGRATION_VERIFICATION_20261124.md#2026-11-25--csv-승인-수정-재검증-결과) · [정마나미 인계](FRONTEND_BACKEND_CONTRACT_FOLLOWUP_20261125.md#정마나미-인계--저장된-부모의-what-if-입고-선택)

2026-11-25 (KST), 메인 Windows PC. 김대영이 최신 `main` [`27f605d`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/27f605d3676a4cf8de5f645dac30d7836a744938)에서 승인 입고 조회를 최초 연결부터 읽기 전용으로 검증했다. 두 데이터셋 모두 개발 `0009`의 GET은 200 `UNAVAILABLE`, 전용 회귀 `0010`의 GET은 200 `AVAILABLE`·0건이다. 개발 지문 60/735/660과 회귀 시드·업무 행 0건, Solar 원장·동결 계획·캐시 2,111건 무결성을 확인했다. 비DB 집중 45통과·1건너뜀, TypeScript·Vite 통과. CSV 승인 수정은 최신 코드에 있으며 승인·계획·What-if·동시성·롤백의 메인 PC 실DB 재검증은 별도 승인 대기다. 프론트 What-if의 발주 선택 기준을 현재 원장에서 저장 부모 스냅샷으로 맞추는 작업은 정마나미 담당이다. [지정 회귀 노드와 실행 범위](PLANNING_POSTGRESQL_INTEGRATION_VERIFICATION_20261124.md#c02-읽기-api--메인-pc-실db-검증)

2026-11-25 (KST), 정마나미 PC. 정마나미가 기준 [`d62bd84`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/d62bd84)의 새 프런트(`frontend/src/pages`)에 김대영의 통합 검증 지적을 반영했다. ① 기존 자료 연결을 파일 이름이 아니라 원본 SHA-256으로 판별하고 승인 요청에 `expected_source_sha256`을 보낸다. ② BASE Preview·저장, What-if Preview·저장 모두 `horizon_months`를 명시하고 What-if는 부모의 `input_snapshot.command`를 복사한다. ③ 등록 전 XLSX 시트·범위 선택, 컬럼 매핑 후보·수정, 판매 원장 변환·저장을 자료 넣기 화면에 다시 연결했다. ④ 계획 미리보기(`/plans`), What-if 저장, 기록의 계획 실행 상세(승인 자료·검토 이력)를 추가했다. ⑤ `/health` 503(DB 불가)과 연결 실패를 구분한다. ⑥ 예정 입고(`scheduled_receipt`) 등록·승인·조회와 발주별 `receipt_qty` What-if를 연결했다. 검증은 TypeScript·Vite 빌드와, 사용자 결정에 따른 이 PC의 로컬 테스트 PostgreSQL(127.0.0.1:55433, Alembic 0010) + 실제 백엔드에서 Edge 브라우저로 수행했다. DB를 끈 상태의 503 화면, AI 컬럼 매핑 추천(`/ingest/ai-*`) 연동, 메인 PC 실DB 재확인은 미실행이다. 완료 Commit은 제목 「새 프런트 통합 검증 후속: 원본 SHA 승인·계획 기간·입력 보조·예정 입고 연결」로 조회한다.

2026-11-25 (KST), 보조 PC. 김대영이 기준 [`7ed160f`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/7ed160fe19b11774fffe76f666e529798a44d2a6)에서 C02 읽기 전용 `GET /scheduled-receipts`의 코드 구현과 비DB 검증을 완료했다. 최신 승인 개정·상태·수량·출처·격리·페이지와 빈 원장/미연결을 TestClient 및 SQL 대역으로 확인했다. 커밋 전 전체 비DB 재실행은 1,404 통과·69 건너뜀이다. 메인 PC의 0009 조회와 0010 조회·승인·부모 What-if 실DB 재검증, 나미님 담당 화면 연동이 남았다. [조회 계약 및 예시](FRONTEND_BACKEND_CONTRACT_FOLLOWUP_20261125.md#c02-승인-입고-원장-읽기-api-설계) · [실DB 절차](PLANNING_POSTGRESQL_INTEGRATION_VERIFICATION_20261124.md#c02-읽기-api--메인-pc-실db-검증)

2026-11-25 (KST), 보조 PC. 김대영이 [`7ed160f`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/7ed160fe19b11774fffe76f666e529798a44d2a6)에 중복 배치의 ID·원본 SHA 반환, 선택형 승인 원본 SHA 검증, 재검증의 시트·단위 생략 보존과 Health 503 OpenAPI를 반영했다. 계획 기간과 부모 범위를 문서화했다. 새 화면의 원본 SHA·기간 전송은 프론트엔드 인계 대상이다. [후속 계약 및 요청·응답 예시](FRONTEND_BACKEND_CONTRACT_FOLLOWUP_20261125.md)

2026-11-24 (KST), 메인 Windows PC. 김대영이 [`8ccff79`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/8ccff7928e4b03466c254c6bf4ba548c62dc6b05)에서 P3 회귀 DB `0010`을 적용했다. 공식 입고 등록 201·재검증 200과 승인 전 빈 공급을 확인했고, 지정 실DB 테스트는 CSV 원장 `source_sheet` 제약의 승인 500으로 1건 실패했다. CSV 저장 표기를 수정했고 전체 비DB 1,373 통과·69 건너뜀이다. 회귀 시드 보존 및 업무 행 0, 개발 `0009` 지문 60/735/660 일치. 승인 입고 반영 및 부모 What-if는 동일 회귀 DB의 지정 테스트 1회 재승인 대기이며 개발 DB 적용은 보류한다. [P3 실제 결과 및 P4 계획](PLANNING_POSTGRESQL_INTEGRATION_VERIFICATION_20261124.md#p3--회귀-postgresql-0010-적용과-c02-승인-결함-확인)

2026-11-24 (KST), 메인 Windows PC. 김대영이 [`c4cb3c5`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/c4cb3c519e4dc205f2e74f1f2196b0fbd91a75f4)에서 전용 회귀 DB 0009의 P1 단일 테스트를 완료했다. BASE/WHAT_IF가 각각 201·200·상세 조회를 통과했고, 저장 부모의 SAW1 80시간 What-if에서 안정형 결품 3,612→1,437, 생산량 96,583→97,791 EA였다. SQL 실패 롤백·다른 데이터셋 부모 404·정식 승인 501과 개발 DB 지문 보존을 확인했다. P2의 C02 승인 원장·SQL reader·`0010` 코드는 작성했고 공식 입고 수치는 비DB 실제 엔진에서 확인했다. `0009→0010` 회귀 적용 및 합성 PO 실제 승인·조회는 별도 실행 승인 대기다. [P1 결과·P2 검증 범위](PLANNING_POSTGRESQL_INTEGRATION_VERIFICATION_20261124.md)

2026-11-24 (KST), 메인 Windows PC. 김대영이 [`91927a0`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/91927a0d568962526c896de518e4d3a01cd7b0ec)에서 개발 PostgreSQL의 승인 예측으로 공식 3개월 입력 진단과 실제 계획 Preview를 읽기 전용 검증했다. 두 API 모두 200, 생산 81행·자재 81행·제약 306개, 계획 이력 0→0, 개발 DB 지문 일치다. `RECEIPT_SOURCE_UNAVAILABLE`로 1월 MR-N3 가용량은 공식 입고 포함 대비 10,000 kg 적었다. SQL 스냅샷 분리 계산에서 안정형 결품 3,612→1,437 EA를 확인했다. 실제 부모를 사용하는 저장 검증은 전용 회귀 DB의 P1 쓰기 승인 대기다. C02 신규 migration 및 승인 입고 reader 설계를 기록했다. AI 매핑 Phase 9 실측은 보류다. [실DB 검증과 승인 범위](PLANNING_POSTGRESQL_INTEGRATION_VERIFICATION_20261124.md)

2026-11-24 (KST), 메인 Windows PC. 김대영이 기준 `main` [`5dec94b`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/5dec94b2232550dfcb1346bb2f5ece225d643e9f)에서 Phase 9 Selection 50·Risk 50·Holdout 200문서를 분리하고 공용 누적 한도 USD 20의 연구 경로를 준비했다. Selection의 Phase 6은 147/326정답·0오추천·323HOLD였다. 신규 Solar 150회·USD 0.27052850 예약 상한의 정확한 전송 계획은 별도 승인 대기다. 비DB 1,359 통과·68 건너뜀, 기존 Solar 캐시 230문서 재생, 신규 유료 호출 0건. [Phase 9 계획·로컬 실측](MAPPING_SOLAR_ADVANCED_OPTIMIZATION_20261124.md)

2026-11-24 (KST), 메인 Windows PC. 김대영이 기준 `main` [`45de512`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/45de512b4a25395f605947c18c9c950ef9f085a8)에서 Phase 8 Solar 비교를 승인 범위 안에서 실행했다. 고정 Development 합성 BOM·재고에서 3모델×5방식의 신규 요청 30건이 모두 응답했다. Mini 4·Pro 4 직접 방식은 각각 21정답·0오추천·4HOLD로 같은 문서의 Phase 5·6에 필적했다. 신규 USD 0.01385329는 응답 토큰 기준 로컬 계산액이다. 누적 계산·예약 USD 9.92067637, 잔액 USD 0.07932363. 비DB 1,350 통과·68 건너뜀. 신규 양식의 중복 대상·과다 HOLD와 옵티마이저가 다음 연구 대상이다. [Phase 8 실측과 후속 계획](MAPPING_SOLAR_PHASE8_20261124.md)

2026-11-24 (KST), 보조 PC. 김대영이 기준 `main` [`df06bf0`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/df06bf01c94738196abc11c649af663fbdeb8871)에서 논문 기반 LLM 판별과 공식 DSPy·GEPA 연구 경로를 추가했다. 실제 Qwen Pointwise는 Selection 2문서에서 16/18정답·0오추천, 별도로 고정한 신규 6문서에서는 3/27정답·3오추천·계약 영향 2/6이었다. 같은 신규 6문서 Phase 6은 5정답·2오추천이었다. Solar 스모크 예약 추정 USD 0.059609, 합성 입력 전송 및 비용 승인 대기. [Phase 7 연구 보고서](MAPPING_LLM_PAPER_OPTIMIZATION_20261124.md)

2026-11-24 (KST), 보조 PC. 김대영이 기준 `main` [`cf4603d`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/cf4603d6b7ebb707f8d32d13d7e2798c9468e5f4)에서 Phase 6 논문 기반 오프라인 판별을 검증했다. 신규 합성 200문서에서 Phase 5 대비 341→510정답, 68→27오추천, 정밀도 94.97%, HOLD 정답 거절 98.40%였다. 정확 추천율 43.40%와 오추천율 1.56%는 적용 목표에 미달했다. 신규 신뢰도 보류 376열, 검색 누락 138열이 주요 병목이다. 비DB 1,342 통과·68 건너뜀, 신규 Upstage 호출 0건. 비용 계산·예약 합계 USD 9.90682308 유지. [논문·소거 실험·독립 평가](MAPPING_RESEARCH_PAPER_BENCHMARK_20261124.md)

2026-11-24 (KST), 보조 PC. 김대영이 [`24d3993`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/24d3993c18ee91bd256417fd9a638a29b3189786)에서 Phase 5 오프라인 컬럼 판별을 검증했다. 신규 합성 홀드아웃 180문서에서 정답 557/1,045(53.30%), 정밀도 98.93%, 오추천 6/1,536(0.39%), HOLD 정답 거절 491/491이었다. 새 오추천 6건은 가용재고를 할당재고로 분류한 사례다. 형식·업무·충돌 보호와 BM25 2개 예시 조합을 연구 후보로 유지한다. 비DB 1,333 통과·68 건너뜀, 신규 Upstage 호출 0건. 미확정 예약 USD 7.88260000이 포함된 계산·예약 합계 USD 9.90682308을 유지했다. [오류 분석·검증 보고서](MAPPING_ACCURACY_OPTIMIZATION_20261124.md)

2026-11-24 (KST), 보조 PC. 김대영이 [`84de5b0`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/84de5b06293e468b109a4f6f241d3142f86175a5)에서 Upstage Provider 6종과 선택형 Solar 컬럼 검토·문서 구조 API를 추가했다. 외부 기능은 기본 비활성화이며 합성 원본 SHA와 비용 예약을 요구한다. 기존 추천·저장·승인 경로를 유지한다. 비DB 1,313 통과·68 건너뜀, 캐시 230문서 재생 및 RapidFuzz 48·70건 회귀 통과. 추가 Upstage 요청 0건, 연구비 계산·예약 USD 9.90682308 유지. [연동·검증 보고서](UPSTAGE_BACKEND_INTEGRATION_20261124.md)

2026-11-24 (KST), 보조 PC. 매핑 Phase 3에서 승인된 Final 130문서와 Confirmatory 100문서를 실측했다. Final Mini 개념 형식 585정답·26오추천, Confirmatory Exact→RapidFuzz 286정답·0오추천, 같은 입력에 Solar HOLD 부분 채택 448정답·51오추천이었다. 기본 경로는 원본 파서와 별칭을 유지하고 Solar는 선택형 검토 후보로 판단했다. Parse Standard/Auto가 원본 범위 3/24를 연결했고 Extract Enhanced 원본 XLSX는 60초 응답 시간 초과였다. 누적 USD 10 중 계산·예약 USD 9.90682308. 비DB 1,264 통과·68 건너뜀. [최종 아키텍처 평가](MAPPING_FINAL_ARCHITECTURE_EVALUATION_20261124.md)

2026-11-24 (KST), 보조 PC. Phase 2에서 Upstage Solar·Embedding과 문서 분석을 공용 USD 5 원장으로 실측했다. 합성 텍스트 5표에서 Solar Pro 20정답·1오추천, 로컬 독립 100표에서는 정확 일치 280정답·0오추천이었다. 원본 XLSX 4개의 Parse 공통 비교에서 Standard/Auto 10/11표, 합성 PDF 12개의 Classify 10/12, 반복 행 Extract Enhanced 209/210값을 확인했다. BGE/Qwen 전체 문맥과 E5 최종 LayerNorm 학습을 검증했고 원본 셀·운영 매핑·승인 경로를 유지했다. 외부 130문서 전량 평가는 자동 승인 검토에서 보류됐다. [Phase 2](MAPPING_UPSTAGE_AND_FINAL_COMPARISON_20261124.md) · [문서 분석](MAPPING_UPSTAGE_DOCUMENT_INTELLIGENCE_20261124.md)

2026-11-24 (KST), 보조 PC. 시작 `main` [`560de30`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/560de30b20fb365e5e9e12aa229eac53c0dc912b)에서 김대영이 신규 합성 Train 8,539열·Calibration 703열·Final 1,132열(130문서)로 제조업 매핑을 비교했다. 문자열·통계·업무 지식 LightGBM은 474 정답·18 오추천·정밀도 96.34%·최종 Top-3 475/779. 전통 매칭, E5 소거/학습 투영층, BGE·Qwen 헤더, Reranker, 로컬 LLM, 전역 배정·이력을 분리 검증했다. 운영 교체·유료 API 호출·DB 작업은 후속 범위다. [종합 보고서](MAPPING_COMPREHENSIVE_RESEARCH_20261124.md)

최종 확인 **2026-11-24 (KST), 보조 PC**. 시작 `main` [`ec3a0d3`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/ec3a0d3)에서 김대영이 이희원 어댑터를 실제 BASE·WHAT_IF Preview/저장 서비스에 활성화했다. 공식 합성 2027-01~03의 독립 정답 **제약 306개·생산 81행·자재 81행** 일치. 입력 누락 전달, 월별 BOM·라우팅 선택, 입고 공급 상태, 메모리 저장 `201`·중복 `200`과 부모 지문을 검증했다. 전체 비DB **1,239 passed / 68 skipped**, Playwright 8개 통과. 실DB Preview·개발 DB 지문 비교·PostgreSQL 영구 저장은 이 PC에서 미실행이다. [판정·Docker PC 체크리스트](PLANNING_ENGINE_ACTIVATION_VERIFICATION_20261124.md)

최종 확인 **2026-11-23 (KST), 기존 개발 PC**. 김대영이 [`82fa99f`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/82fa99fd2018dee5e73072924e9c7280f7353cda)에서 로컬 CPU 컬럼 비교를 실행했다. 기존 48건 RapidFuzz·BGE를 재현하고 신규 합성 70건에 Qwen3-0.6B·BGE-M3·multilingual-E5-small의 문맥 효과를 측정했다. Qwen 전체 문맥은 Top-3 29/37·오추천 8/70, RapidFuzz는 6/37·7/70이다. 운영 추천은 RapidFuzz를 유지한다. Upstage 후속 비교용 입력 내보내기와 점수 채점 경로를 마련했다. 전체 비DB **1,220 passed / 0 failed / 67 skipped**. [CPU 비교 및 재현](MAPPING_LOCAL_EMBEDDING_EVALUATION_20261123.md)

직전 김대영이 [`1fee108`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/1fee1084385ebcbaccc2ce13f416649dd8279004)에서 별도 승인된 Edge→React→FastAPI→PostgreSQL 선택형 XLSX 쓰기 E2E **1회 실행 통과**를 확인했다. 제품·자재 승인 후 새 변환 `201`, 동일 입력 `200`, 이력·배치 재조회, 재검증·승인 버전 `1→2→3`, 신규 월수요 `0→1`과 화면 새로고침 후 유지까지 확인했다. 승인된 21개 테이블을 정리했고 개발 DB 지문은 모두 일치했다. HOLD→변환의 파일·범위 이관은 정마나미 후속이다. [쓰기 E2E 보고서](XLSX_SELECTION_PERSISTENCE_VERIFICATION.md#2026-11-23-실제-브라우저-쓰기-e2e)

직전 읽기 전용 브라우저 검증은 [`741b6dc`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/741b6dc4a7f80acd633b70ca01e2a0c0f3b3adff)와 계획 엔진 변경 반영 후 [`2adab58`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/2adab58debdce885f34cc0e93010f0f82b0359a2)에서 **시나리오 5개 통과**, TypeScript 통과였다. XLSX 유형 추천·HOLD, 범위·수동 열·미리보기 오류, 저장 요청 구성과 기존 승인 수요 498행을 확인했다. [읽기 전용 단계별 결과·담당 인계](XLSX_SELECTION_PERSISTENCE_VERIFICATION.md#2026-11-23-실제-브라우저-읽기-전용-검증)

직전 PostgreSQL 동시성 재검증은 수정 커밋 [`872492b`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/872492bdd6fdb4f1005e4f1533716f58444be68a)에서 **1 passed / 0 failed / 0 skipped / 0 deselected**였다. 동일 입력 `201`/`200`, 서로 다른 선택의 동일 CSV 경합 `201`/`409 DUPLICATE_UPLOAD`, 무관한 SQL 오류 `500`, 롤백 뒤 고아 데이터 0행을 확인했다. 회귀 DB 정리는 완료했고 개발 DB 60개 테이블·735개 객체·660개 정의 지문은 같았다. [수정 후 실DB 재검증](XLSX_SELECTION_PERSISTENCE_VERIFICATION.md#2026-11-23-수정-후-postgresql-동시성-재검증)

직전 오류 매핑 수정의 기준 `main`은 [`b9bf235`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/b9bf2357fd9f6c273ca0088b2307a4fa5709925c)이다. SQL 저장소가 `public`과 데이터셋 스키마의 활성 배치 중복을 드라이버 진단으로 구분하고, 다른 고유 제약·FK·CHECK·연결 오류의 처리를 유지하도록 수정했다. 집중 비DB **109 passed**, 전체 비DB **1,194 passed / 0 failed / 67 skipped**. 동일 입력 `201`/`200`, 저장·승인 및 OpenAPI 동기화 회귀를 포함한다. [오류 매핑과 재검증 범위](XLSX_SELECTION_PERSISTENCE_VERIFICATION.md#2026-11-23-중복-오류-매핑-수정과-재검증-범위)

직전 실DB 동시성 검증의 기준 `main`은 [`c136793`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/c136793c8b974f8b9cd321bbbd9df98b99ba3597)이다. 두 연결로 동일 선택 `201`/`200` 재사용, 범위별 입력 지문, 변조 거부, 고유 제약과 롤백을 확인했다. 당시 서로 다른 범위가 같은 정규 CSV로 경합하면 DB가 중복을 막았고 API는 `500 PERSISTENCE_ERROR`를 반환했다. pytest는 **0 passed / 1 failed / 0 skipped / 0 deselected**였고 정리 후 회귀 DB 업무 데이터 0행, 개발 DB 지문 일치를 확인했다. [동시성 검증](XLSX_SELECTION_PERSISTENCE_VERIFICATION.md#2026-11-23-postgresql-동시성무결성-검증)

직전 기존 개발 PC의 기준 `main`은 [`5507c0a`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/5507c0ab98d95db0a6780b56fff7c8a1f327283f)이다. 김대영이 별도 회귀 DB에서 Alembic `0009`와 XLSX 선택 이력 SQL 테스트 **3 passed / 0 failed / 0 skipped / 0 deselected**를 확인했다. 실제 FastAPI·SQL에서 신규 저장 `201`, 재시도 `200`, 재조회 `200`, 선택 좌표·원본 SHA·지문 보존, 명시적 승인 전후 월수요 0→1행과 오류 시 롤백을 검증했다. 개발 DB의 60개 테이블·735개 객체 지문 및 기존 승인·예측 건수는 일치했다. 완료 커밋 제목은 `test: verify selected xlsx history on PostgreSQL`이다. [실DB 검증 결과](XLSX_SELECTION_PERSISTENCE_VERIFICATION.md#2026-11-23-기존-개발-pc의-postgresql-검증-결과) · [나미님 인계](XLSX_SELECTION_PERSISTENCE_HANDOFF.md)

직전 보조 PC의 시작 `main`은 [`423c456`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/423c456cf11d090866293c0812c78d6cd7bb81e2)이다. 사용자 선택 XLSX를 기존 변환 이력과 승인 전 배치에 저장하고 같은 원본·정책·선택을 재현하도록 구현했다. TestClient·메모리에서 201 저장/200 재시도, 상세 조회, 재검증·명시적 승인, 데이터셋 격리와 중간 오류 롤백을 확인했다. 새 마이그레이션은 없다. 당시 전체 비DB **1,164 passed / 0 failed / 67 skipped**. [보조 PC 검증 결과](XLSX_SELECTION_PERSISTENCE_VERIFICATION.md#보조-pc에서-확인한-동작)

직전 11/23 범위 선택 작업에서 원본 SHA에 연결된 시트·헤더·데이터 범위를 구조 미리보기·분류·추천·프로파일·변환 미리보기에 적용했다. 기본 헤더 포착 18/200, 지정 헤더 200/200, 평면 BOM Top-3 0/27→9/27 및 전체 HOLD를 확인했다. 당시 비DB **1,128 passed / 0 failed / 66 skipped / 6 deselected**. 이번 저장 연동에서 200개 구조와 평면 BOM의 기존 결과를 재현했다. [범위 선택 검증](XLSX_TABLE_SELECTION_VERIFICATION_20261123.md)

직전 11/23 분류 계약 작업의 시작 `main`은 [`b2b3ecd`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/b2b3ecd7941b2e6b3cc706d95614d09a584f0115)이며 완료는 [`5002853`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/50028536a4af176306704be574409b142f10eaaf)이다.

현실형 합성 XLSX 200개를 읽어 실제 첫 표 헤더를 포착한 18개, 제목·병합·숨김·수식 동작을 확인했다. 문서 종류 분류 라벨은 200개 모두 일치했다. 평면 BOM 9개의 원본 매핑은 모두 HOLD였다. 표만 복사했을 때 27열 중 9열을 찾았고 숫자 열의 잘못된 단위 하위 후보 9건을 차단했다. 기존 승인 게이트 앞에 구조화 HOLD와 CAPA·Routing 등록 안내를 추가했다. [XLSX 검증과 인계](CLASSIFIER_XLSX_MAPPING_VERIFICATION_20261123.md)

11/23 전체 비DB pytest **1,115 passed / 0 failed / 66 skipped / 6 deselected**. OpenAPI/Schema 동기화와 승인 게이트 시험 통과. 보안 검사에서 이번 변경 파일 발견 0건, 기존 분류기 합성 샘플 관련 발견 201건이다.

11/22 기존 개발 PC의 컬럼 추천 비교 시작 `main`은 [`6e7056a`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/6e7056aeb09166b2bc82d994faaae47f5af15db9)이다. 완료 커밋은 `eval: compare local BGE-M3 and harden mapping suggestions`로 식별한다.

같은 합성 헤더 48건에서 로컬 BGE-M3를 새로 실행했다. RapidFuzz 보완 방식의 Top-3는 26/32→32/32, 오추천은 3/48→7/48이었다. 운영 API는 RapidFuzz를 유지하며 금액·출고·기준/가용 혼용의 수량 오추천을 차단한다. 전체 비DB pytest **1,114 passed / 0 failed / 66 skipped / 0 deselected**. 격리 PostgreSQL 승인 전 저장은 실제 SQL로 확인하고 롤백했다. 개발 DB는 강제 읽기 전용으로 보존했다. [새 비교와 검증](MAPPING_BGE_EVALUATION_20261122.md)

직전 통합 사전검증 시작 `main`은 [`5552b56`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/5552b56dfce38a63f1fff1a45d6e76a0735772b7)이며 완료 커밋은 [`6e7056a`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/6e7056aeb09166b2bc82d994faaae47f5af15db9)이다.

제품 선택 순서에 따른 중복 실행을 방지하고, Preview와 신규 저장에 승인 입력 커버리지와 HARD 적용 상태 검증을 공통 적용했다. 실제 격리 PostgreSQL에서 TEST_DOUBLE 12개월 저장·재조회·계보·고유 제약·잠금·실패 롤백을 확인했다. 개발 DB는 읽기 전용으로 조회해 3개월 진단과 게이트를 확인하고 60개 테이블·735개 객체 지문을 보존했다. 전체 비DB pytest **1,109 passed / 0 failed / 66 skipped / 0 deselected**. `AVAILABLE=False`이며 실제 계획 엔진 영구 실행과 화면 연동은 후속이다. [사전검증·화면 API 인계](PLANNING_CONTRACT_V04_HANDOFF.md#2026-11-22-백엔드-통합-사전검증과-화면-연동)

직전 v0.4 계약 작업의 시작 `main`은 [`5c65cf3`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/5c65cf38986fb1a5804f357bdb52efed33e2d650)이며 완료 커밋은 [`5552b56`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/5552b56dfce38a63f1fff1a45d6e76a0735772b7)이다.

김대영이 C01 기간 1~12개월, C03 What-if 검증, C06 모순 판정 차단을 공통 계약과 기존 백엔드에 반영했다. C02는 승인 입고 DTO와 공급 검증 경계까지 구현했다. 개발 DB 0009에는 승인 입고 원장이 없어 실제 진단은 `RECEIPT_SOURCE_UNAVAILABLE`을 표시한다. 공식 데이터 3개월 스냅샷의 예측 27행·시간예산 18행·수량한도 3행을 실제 SQL로 검증했다. 비DB 전체 **1,102 passed / 0 failed / 66 skipped / 0 deselected**, TypeScript·Vite 빌드 통과. 개발 DB 전후 지문과 원본 SHA 일치. 계획 엔진의 팀 계약 변환부와 정식 승인 게이트 후속은 [v0.4 인계](PLANNING_CONTRACT_V04_HANDOFF.md)에 정리했다.

직전 이희원 작업 기록 **2026-11-22 (KST)**. 작업 시작 `main`은 [`d49818f`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/d49818f2d9038e31e52f6a95027005a91d97eb2a)다. 해당 변경은 `feat: planning what-if recalculation for three plans` Commit과 [누적 이력](DEVELOPMENT_CHANGELOG.md)으로 식별한다.

이번에는 이희원이 **What-if 재계산**(`what_if/core.py`: 수요 배수 전체·제품별, 자원·월 잔업 한도, 입고 예정 수량·취소 → 세 안 모두 재계산, 기준 결과와 비교)을 구현하고 충파모 시연 장면 3개를 [결과 요약](../modules/planning_engine/tests/chungpamo/RESULT.md)에 추가했다(예: 2월 절단기 특근 80h → 안정형 결품 3,612→1,437). 계산 코어·충파모 독립 정답 일치는 같은 날 `fbd6419`·`d49818f`. **팀 계약 `engine.planning.run`은 여전히 `AVAILABLE=False`**(C01~C03 확정 후 변환부 연결). 아래 11/18 이전 기록은 해당 시점 결과다.

2026-11-18 기준 김대영 작업: 시작 `main` [`231bcb2`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/231bcb262c98e764349fc54e5c3c6706e083f46f), `feat: diagnose approved planning inputs without running the engine`.

최종 확인 **2026-11-18 (KST), 보조 개발 PC**. 작업 시작 `main`은 [`231bcb2`](https://github.com/ChungPaMo/decision-supporter-mvp/commit/231bcb262c98e764349fc54e5c3c6706e083f46f)다. 이번 변경은 `feat: diagnose approved planning inputs without running the engine` Commit과 [누적 이력의 마지막 항목](DEVELOPMENT_CHANGELOG.md)으로 식별한다.

이번 B01~B03에서 단일 월 `POST /planning-inputs/preview`, 공통 참조·출처·단위·기간 검증과 계약 협의 명세를 추가했다. **비DB pytest 978 passed / 0 failed / 66 skipped / 6 deselected**. 저장 경계는 대역이며 새 진단 경로의 실제 SQL 검증은 기존 개발 PC의 후속이다. [진단 검증·화면 인계](PLANNING_INPUT_DIAGNOSTICS_VERIFICATION.md)

11/17 기존 개발 PC에서 **집중 비DB pytest 71 passed**, 공식 3개 월 각각의 PlanningInput 실제 SQL 읽기 조립·미구현501을 확인했다. 개발 DB0009·60테이블/스키마 객체735개·승인7+9배치·예측각1건의 전후 보존도 확인했다. 이 기록은 신규 진단 API 구현 전의 결과다. [계획 통합 준비 보고서](PLANNING_ENGINE_INTEGRATION_READINESS.md)

11/17 실제 PostgreSQL 검증(`77067f1`)은 **전체 pytest 1015 passed / 0 failed / 0 skipped / 2 deselected**였다. 공식 원본→변환 이력·승인→예측의 실제 SQL 흐름을 확인했다. 별도 승인 후 개발 DB **0008→0009 적용 완료**. 기존55개 데이터 테이블·승인7+9배치·예측각1·기존객체/볼륨을 보존했고 새 이력4테이블은 빈 상태다. 이후 강제 읽기 전용 GET24건/60테이블 보존을 확인했다. [당시 상세](POSTGRESQL_INGESTION_E2E_VERIFICATION_20261117.md)

이 문서는 **최신 상태**, [DEVELOPMENT_CHANGELOG](DEVELOPMENT_CHANGELOG.md)는 **시간순 변경 이유·결과**, 개별 검증 보고서는 **상세 근거**, [AGENTS](../AGENTS.md)는 **매 작업의 읽기·갱신 규칙**이다. 이전 보고서의 “이번 작업”은 그 보고서 작성 당시를 뜻한다.

## 프로젝트 개요

가상 휴지 제조기업 충파모의 데이터 입력·검증·수요예측·생산계획 의사결정을 지원하는 MVP다. 추천과 사용자 최종 판단을 구분하며 자동 승인하지 않는다.

- 저장소: [ChungPaMo/decision-supporter-mvp](https://github.com/ChungPaMo/decision-supporter-mvp), `main` 직접 개발.
- 기술: Python 3.11+ / FastAPI / Pydantic / SQLAlchemy / Alembic / PostgreSQL 16, CSV·XLSX 파서(openpyxl), RapidFuzz. 예측은 단일 `engine/forecast` 구현(LightGBM), 화면은 React·TypeScript·Vite·Zustand. 검증은 pytest·TestClient·Playwright.
- 구조: `frontend/` → `backend/` API·검증·승인·저장 → `modules/` 분류/예측/계획 어댑터. `contracts/`가 공통 DTO·Schema·OpenAPI, `infrastructure/`가 DB 구성이다.
- 흐름: 파일 선택 → 분류/매핑 추천·사용자 확인 → 정제/변환 미리보기 → 승인 전 배치 → 명시적 검증·승인 → 승인 자료 기반 예측 → 계획 계산/검토(아직 엔진 연결 필요).

| 담당 | 책임·경로 |
| --- | --- |
| 김대영 | `backend/`, `contracts/`, `infrastructure/`, `tests/e2e/`, `scripts/`, `.github/`, 공통 문서·설정, API/DB/통합 |
| 이훤 | `modules/file_classifier/` — 업로드 규칙 분류 및 별도 문서 분류 연구 |
| 이희원 | `modules/planning_engine/` — 단일 예측 구현, 공식 합성 데이터, MPS/RCCP/MRP/What-if |
| 정마나미 | `frontend/` — 화면·상호작용·API 클라이언트·표시 타입 |

상세 경계는 [OWNERSHIP](OWNERSHIP.md), 입출력은 [INTEGRATION_CONTRACT](INTEGRATION_CONTRACT.md)를 따른다. 담당자 배정과 기능 완료는 별개다.

## 최신 개발 현황

| 기능 | 실제 구현·검증 수준 | 담당 | 남은 문제·근거 |
| --- | --- | --- | --- |
| 데이터 입력·파싱 | CSV/XLSX·C02 포함 8종 배치·수동 매핑·재검증·승인/반려 지원. 공식 8마스터+원장 변환 9번째 배치와 선택 XLSX 변환 이력을 실제 PostgreSQL로 검증 | 김대영 | 11/25 배치 원본 SHA 계약과 생략 보존은 비DB 검증. 새 화면 연동과 C02 승인 실DB 재검증은 후속. [후속 계약](FRONTEND_BACKEND_CONTRACT_FOLLOWUP_20261125.md) · [선택 XLSX 실DB 검증](XLSX_SELECTION_PERSISTENCE_VERIFICATION.md#2026-11-23-기존-개발-pc의-postgresql-검증-결과) |
| 파일 자동 분류 | 업로드용 `rules-0.4.0`이 구조화 HOLD를 제공하고 백엔드는 CAPA·Routing 등록 힌트를 반환한다. 사용자 선택 범위로 재분류 가능 | 이훤(알고리즘), 김대영(API) | 화면 안내와 범위 선택 연계는 후속. [모듈 갱신](https://github.com/ChungPaMo/decision-supporter-mvp/commit/66880a5) · [표 선택](XLSX_TABLE_SELECTION_HANDOFF.md) |
| 컬럼 매핑·AI 후보 추천 | 정확 일치·별칭·수동 override·RapidFuzz Top-3와 기본 비활성 상태의 선택형 AI 검토 API를 유지한다. 연구 경로에서 Qwen 후보 판정과 Solar 3모델·5방식의 고정 합성 스모크를 실행했다. | 김대영 | 새 양식의 역할 혼동·중복 제안·과다 HOLD를 검증한다. 확대 Solar 비교와 유료 DSPy에는 새 전송·비용 승인이 필요하다. [Phase 8 실측](MAPPING_SOLAR_PHASE8_20261124.md) · [Phase 7 검증](MAPPING_LLM_PAPER_OPTIMIZATION_20261124.md) · [Upstage 연동](UPSTAGE_BACKEND_INTEGRATION_20261124.md) |
| 정제·변환 | 원본5파일86,214→498, SQL 이력·원본bytes/SHA·승인 전 batch 연결·재조회·동시201/200·실제DB 실패 rollback 검증 완료 | 김대영 | 회귀/개발DB0009 적용 확인. 개발DB는 기존공식자료 중복등록 없이 새이력0건 유지. SYNTHETIC_ONLY를 일반 기업에 자동 적용하지 않음. [이력 계약](INGESTION_INTEGRATION_HISTORY.md), [실DB 근거](POSTGRESQL_INGESTION_E2E_VERIFICATION_20261117.md) |
| PostgreSQL·데이터셋 격리 | 신규v2의 로컬FK·UUID격리·불변/지연트리거 실제 검증. 보관dataset 포함3스키마·기존81테이블 보존 probe 후 rollback. 개발0009도 별도승인·백업확인 후 적용 | 김대영 | 개발/회귀 현재0009. 기존자료와 연결된 볼륨은 보존, downgrade2개 미실행. dataset_id는 인증권한 아님. [최신 근거](POSTGRESQL_INGESTION_E2E_VERIFICATION_20261117.md) |
| 수요예측 | 단일 엔진/계약 유지. 실제 승인된 변환 수요498행→예측OK/27행 저장·재조회·P50≤P80≤P90, 미승인 probe 제외 확인. 11/26 합성 데이터 백테스트로 P50=MA12 유지 재확인([기록](../modules/planning_engine/synthetic/FORECAST_BACKTEST_20261126.md)) | 이희원(엔진), 김대영(API), 정마나미(화면) | 합성 회귀 결과를 실제 기업 적합성으로 일반화하지 않음. [이번 실DB 검증](POSTGRESQL_INGESTION_E2E_VERIFICATION_20261117.md) |
| 계획 입력 진단 | 승인 input을 한 트랜잭션에서 1~12개월 조립. CP 1·3개월과 LEGACY 1개월 실제 SQL 읽기 확인, 예측 범위 부족 409. 예정 입고 공급 미연결 표시 | 김대영(API), 정마나미(화면 연계) | 6·12개월 실제 조립에는 그 기간을 포함한 저장 예측이 필요. 화면에서 기간·진단·오류 표시 연계. [v0.4 인계](PLANNING_CONTRACT_V04_HANDOFF.md) |
| 생산계획·제약 계산 | **11/24 `AVAILABLE=True`**. 이희원 어댑터·MPS/RCCP/MRP/What-if 코어를 김대영이 Preview와 저장 API에 연결했다. 공식 합성 3개월의 제약 306개·생산/자재 각 81행과 1·3·6·12개월을 검증했다. 저장된 부모 What-if의 실DB P1을 확인했다. C02 승인 원장과 읽기 전용 API를 구현하고 조회는 비DB 환경에서 검증했다. | 이희원(계산·변환), 김대영(계약·저장·예시) | C02 0009/0010 조회, 0010 승인 후 공급 반영·부모 What-if 실DB 및 화면 연계가 남아 있다. 정식 `APPROVE`는 501 유지. [실DB 범위](PLANNING_POSTGRESQL_INTEGRATION_VERIFICATION_20261124.md) · [조회 계약](FRONTEND_BACKEND_CONTRACT_FOLLOWUP_20261125.md#c02-승인-입고-원장-읽기-api-설계) |
| 프론트엔드 | 데이터셋 선택·배치 등록/검토/재검증/승인·분류 패널·예측 조회 및 별도 DEMO 화면 구현. **2026-11-23:** 화면 요청 P0·P1 연결 — 원본 파일 공유와 명시적 "이 파일 등록", 등록 전 컬럼 분석·Top-3 후보·열 선택, 판매 원장 변환 정책/미리보기/이력 저장·배치 연결, 변환 이력 목록·상세, CAPA·Routing 7종 등록. `/ingest/*` dataset scope 적용. type-check/build 통과, 보조 PC 로컬 PostgreSQL(0009)에서 공식 자료로 브라우저 확인 | 정마나미 | **2026-11-23 추가:** XLSX 시트·표 범위 선택 UI(`/ingest/xlsx-layout`, `table_selection`/`table_selections`)와 `hold_kind`·`registration_hint` 안내 연결. 대시보드를 "지금 처리할 일" 목록 중심으로 재구성하고 예측·등록·계획 화면의 표시를 정리(표시만 변경, API 계약 변경 없음). 미연결: 계획 v0.4 화면. **`tests/e2e/browser`는 미실행이며 갱신 필요**(등록이 파일 선택 즉시가 아니라 "이 파일 등록" 클릭으로 바뀜, 데이터 종류 7단계). 기존 npm 취약점 2건 미검토. [API 인계](INGESTION_UI_API_HANDOFF.md), [화면 변경 요청](INGESTION_UI_CHANGE_REQUEST.md) |
| 전체 E2E | 공식14파일 SHA와 입력·저장·승인·예측 **TestClient+실제PostgreSQL** 경로 검증 완료. 메모리/SQL 대역으로 저장 성공을 대체하지 않음 | 김대영(통합), 각 담당 | 신규입력 전체브라우저·실제계획계산을 포함한 제조전체E2E는 미완료. [이번 범위](POSTGRESQL_INGESTION_E2E_VERIFICATION_20261117.md) |

## 현재까지의 핵심 성과

- 대표 자료는 이희원 담당 **CHUNGPAMO-2027 공식 합성 생성기(SEED=20261115)**의 기존 원본·정답이다. [원본/정답 14파일 SHA manifest](../contracts/examples/ingestion_e2e_source_manifest.json)를 대조하고 검증 전후 보존했다. 임의 성공 fixture로 대체하지 않았다.
- 제품·자재·BOM·재고·자원·CAPA·Routing의 실제 DTO 연결과 공유 설비/동시 인시 요구를 확인했다. 판매 거래 **86,214행 → 월별 수요 498행**이 독립 정답의 제품/월/Decimal 수량/단위와 일치했다. 정상 수요만 집계하고 취소 제외·반품 별도를 유지했다.
- 파일 분류기→컬럼 매핑 API, RapidFuzz Top-3 추천→사용자 확인, 변환 이력→승인 전 배치→명시적 승인 게이트를 연결했다. 추천·미리보기·이력 저장·업무 승인 상태는 서로 구분한다.
- 11/16 공식 자료 FastAPI TestClient E2E와 프론트엔드 연계 문서를 완료했다. 당시 **저장소와 CAPA SQL 경계는 메모리/테스트 대역**이었으며, 이후 11/17의 별도 실제 PostgreSQL 검증으로 입력·승인·예측 저장 경로를 확인했다. 실제 계획 계산 저장은 여전히 미검증이다.
- 가장 최근 실제 PostgreSQL 포함 전체 Python은 **2026-11-17: 1015 passed / 0 failed / 0 skipped / 2 deselected**. 기존 DB63개 중61개와 추가실DB3개를 통과했고 downgrade2개는 사용자 지시로 미실행이다. 당시 별도 비DB는951 passed/66 skipped. TypeScript/build·계약 동기화·보안도 통과했다. [11/17 상세](POSTGRESQL_INGESTION_E2E_VERIFICATION_20261117.md). 이전943/63skipped는 [11/16 기록](INGESTION_API_E2E_VERIFICATION_20261116.md)이다.
- 과거 실제 PostgreSQL 회귀 결과는 2026-11-15 `ff448ac`의 608 passed/0 skipped 등 해당 시점 보고서의 기록이다. 신규 0009나 현재 DB의 검증으로 승격하지 않는다. [DB 근거](DB_REGRESSION_E2E_VERIFICATION.md)

## 남은 작업

1. **김대영:** 개발0009 적용/기존자료 보존과 회귀DB의 원자성·불변성·동시성·격리·공식자료→승인→예측을 검증했다. 기존공식자료를 개발DB에 중복등록하지 않는다. 백업 실제복구리허설과 보존기간 정책은 후속이며 다음 파괴적 fixture도 새 범위승인이 필요하다.
2. **정마나미:** [화면 요청 P0/P1](INGESTION_UI_CHANGE_REQUEST.md)에 따라 기존 화면을 재사용해 신규 API를 연결한다. 기존 승인 UI를 중복 구현하지 않는다. 기존 npm 취약점 2건(Vite/esbuild)도 담당 영역에서 검토한다.
3. **김대영, 기존 개발 PC:** 공식 3개월 승인 데이터를 READ ONLY로 진단하고 실제 Preview와 전후 지문을 확인한다. 별도 승인 후 `chungpamo_regression`에서 BASE·WHAT_IF 저장·재사용과 격리를 검증한다. 승인 입고 영구 원장과 변경 이력은 별도 설계 및 DB 적용 승인이 필요하다. [실DB 체크리스트](PLANNING_ENGINE_ACTIVATION_VERIFICATION_20261124.md#docker-pc-인계)
4. **통합/화면 담당:** 공식 자료로 전체 계획 브라우저 E2E를 수행한다. LIVE Preview와 이력·저장·승인 상태를 구분한다. 정식 승인은 서버 인증과 승인 정책 확정 후 연결한다.
5. **김대영·화면 담당:** 별도 합성 파일 승인·인증·서비스 한도·비용 계량을 연결한 뒤 선택형 AI 검토의 실호출과 사용자 확인 UI를 검증한다. 프롬프트 품질은 별도 평가한다. 기업 데이터 검토는 단위·거래 상태·모호성·변환 정책부터 확인한다. [Upstage 연동 및 UI 인계](UPSTAGE_BACKEND_INTEGRATION_20261124.md)

## 개발 환경 제한

**11/24 엔진 활성화는 Docker·PostgreSQL이 없는 보조 PC에서 수행했다.** DB 접속·마이그레이션·DB 테스트·실DB Preview는 미실행이다. 기존 개발 PC 검증과 별도 승인된 0009 적용은 각각의 보고서에 기록된 결과다.

- 기존 DB 데이터를 보존한다. 개발 DB/기존 `chungpamo_test` 초기화 금지, 독립 회귀 DB의 파괴적 작업도 [개발 절차](DEVELOPMENT_WORKFLOW.md)의 식별·보존 확인·별도 실행 승인이 필요하다.
- `frontend/`, `modules/file_classifier/`, `modules/planning_engine/` 담당 폴더 제한과 신규 migration 추가 금지를 유지한다. 추천 점수 기반 자동 등록·승인, 원본 기업 데이터 외부 API 전송을 하지 않는다.
- 분류·컬럼 추천 변경은 TestClient와 비DB 회귀로 검증했다. 66개 DB 테스트와 Alembic 명령 호출 검사 6개는 미실행이다.

## 작업 재개와 팀 공유

작업 시작/완료 절차는 [AGENTS](../AGENTS.md)에 따른다. 시작 시 이 문서와 최근 [CHANGELOG](DEVELOPMENT_CHANGELOG.md), 최신 Git·실제 코드를 함께 확인하고, 종료 시 두 문서를 갱신해 변경 파일만 Commit·Push한다. 검증/기록/Push 실패도 남긴다.

팀 공유용 [Notion 인계 페이지](https://app.notion.com/p/41b441f66d7881f4a060e999510b694b)는 이번에 조회·수정·동기화하지 않았다. GitHub의 두 Markdown 파일이 기준 기록이다. 후속 동기화는 날짜·Commit·상태·근거 링크를 사용한다.
