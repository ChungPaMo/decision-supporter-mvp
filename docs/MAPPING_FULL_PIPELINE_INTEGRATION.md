# AI 컬럼 매핑 서비스 통합 · 2026-11-29

기준은 보조 Windows PC의 `main`과 `origin/main`이 일치한 `fac750a294de4f48db83738027cac83acd3c72c3`이다. 지원 범위는 운영자가 허용한 데이터셋에서 사용자가 선택한 BOM·재고 XLSX 표 한 개다. 등록에 필요한 사용자 확정, 별도 검증, 명시 승인은 기존 계약을 따른다.

## 실행 구조

1. 기존 파서는 업로드 바이트의 SHA-256과 선택 범위를 대조한다. 기존 추천 서비스가 정확·별칭·RapidFuzz·형식·선택적 승인 마스터 후보를 만들고 사용자 override를 보존한다.
2. Relational SketchMatcher와 HGB가 CPU에서 동일 표의 헤더, 값과 관계를 분석한다. 형식 검사, BOM 반복, 재고 수량 관계, 업무 역할 충돌, 정확·구조 앵커를 적용한다. 기존 추천과 로컬 결합 경로가 모두 사용 가능하며 외부 검토가 불필요한 경우에는 여기서 끝난다.
3. 두 일반 추천 API에 `external_review=true`가 한 번 들어오면 데이터셋별 운영자 허용 목록, 업로드의 실제 SHA-256, 외부 전송 플래그, 키와 비용 원장을 검사한다. Preview 직접 검토를 먼저 수행한다. v2 미해결 시 Mini를 호출하고 v2 또는 단계형에 이견이 남으면 Pro 직접 검토로 이어진다. 역할이 경쟁하거나 충분한 후보 근거가 남은 열은 역방향·업무 전문 검토를 거친다. 후보별 Pro 검토는 `DIRECT`, `CONTRADICTED`, `DERIVED`, `UNCERTAIN`의 제한된 응답을 사용한다.
4. v2 후보 재판정과 단계형 표 전체 배정을 별도로 계산한 뒤 같은 모델의 반복 응답을 최종 결합에서는 한 모델의 근거로 집계한다. 로컬 형식과 역할 보호를 다시 적용하고 선택 범위 안에서 표준 역할을 중복 배정하지 않는다. 공급사 장애나 예산 거부 시 당초 로컬 결과로 복귀한다.
5. 최종 후보는 기존 Top-3에 `EVIDENCE_FUSION_V1`로 표시한다. 응답의 `ai_review`에는 상태, 사유, 검토 모델과 실제 후보 변화 수가 들어간다. 공급사의 역할 지지와 경쟁 근거가 후보 `evidence`에 들어간다. `existing_mapping`과 쓰기 경로는 그대로이며 후보에는 `requires_review=true`가 유지된다.

기존 `/ingest/ai-mapping-review`는 로컬 `baseline`과 별도 `columns`를 반환하는 계약을 유지한다. 일반 추천 두 곳은 동의를 생략할 경우 이전 응답 형태를 유지한다. 자세한 응답 형식은 [OpenAPI](../contracts/openapi.json)와 [DTO](../contracts/interfaces/ingestion.py)에 있다.

## 연구와의 동등성

| 항목 | 연구 | 현재 서비스 |
| --- | --- | --- |
| 범위 전처리 | H·I 지정 XLSX 범위 및 Phase 9 다층 CSV 헤더 | 사용자가 지정한 XLSX 표의 물리 열 번호·헤더·집계 형식. 로컬 추론은 최초 14행 값과 구조를 사용하고 등록 가드는 전체 선택 열을 관측 |
| 동결 모델 | Relational SketchMatcher, HGB | 같은 파일명과 SHA에 고정. 현재 PC에서 SHA 및 CPU 로딩 확인 |
| 공급사 입력 | 일부 직접·역방향·전문·후보별 프롬프트에 실제 합성 셀 예시와 표 제목 포함 | 외부 요청은 승인된 합성 파일의 헤더, 타입·형식·빈값 비율, 반복 그룹 및 수량 관계를 사용. 원본 셀, 파일명, 표 제목, 데이터셋과 지문은 제외 |
| 호출 | 정책별로 이미 보관된 서로 다른 범위·모형·방식의 판단을 재생 | 현재 업로드의 위험 열을 대상으로 실제 호출하는 순서를 연결. 해당 요청에서 성공한 응답만 사용 |
| 판단 | v2와 단계형 결과, 후보별 지지·반증, 표 단위 고유 역할 배정 | 동일 계열의 판단 단계와 동결 로컬 특징을 연결. 운영 형식·정확/사용자 선택 보호가 추가됨 |
| 성능 | H·I·Phase 9 개발·회귀 결과는 연구 보고서에 보존 | 동일 입력·프롬프트·모형별 응답을 재현하지 못했고 신규 정확도·정밀도·Recall도 미측정 |

연구에서 우수한 결과가 나온 전체 근거 결합을 기준으로 삼았다. 운영 요청 경로는 연구 캐시·정답을 참조하지 않는다. CSV, PDF, 제품·자재·수요 등은 기존 추천만 사용한다. Phase 9 CSV 성능을 평가하려면 원본의 다층 헤더를 운영 API에서 보존하는 별도 검증이 필요하다. [판단 구조](MAPPING_DOMAIN_GENERALIZATION_20261129.md) · [모델 비교](MAPPING_RETRIEVAL_AND_LOCAL_MODEL_OPTIMIZATION_20261129.md) · [이전 통합 검증](MAPPING_MVP_INTEGRATION_20261129.md)

## 실행 자료

팀 내부 인계본 `staging/repo/.artifacts/mapping-research/solar-mapping-study-20261126/`에서 아래 두 파일을 가져와, 각 파일명 그대로 이 저장소 `.artifacts/mapping-mvp-20261129/models/`에 둔다. 아래 SHA는 기존 보고서의 기준값이다. 서버는 가중치 로드 전에 크기와 SHA를 확인한다.

| 인계본 상대 경로 | SHA-256 |
| --- | --- |
| `single-document-20261127/local/robust.pt` | `722e4e62b8b02ba4b4dd5adb3a8e1c707b1097104623ccd818340c76e7c1f681` |
| `single-document-optimization-20261127/local-verifier/exact-relations.joblib` | `e82835cc2ed43b5ad18c4f71a3946aedf486deb5ab6df250658b03272445f4d0` |

재평가에는 다음 원본을 같은 상대 경로로 복원해야 한다. 정답은 API 응답 수집이 끝난 뒤 별도의 채점에서만 사용한다.

- H 120개 XLSX와 봉인 정답. `.artifacts/mapping-research/solar-mapping-study-20261126/{h-workbooks/,independent-h.json}`
- I 100개 XLSX와 봉인 정답. `.artifacts/mapping-research/solar-mapping-study-20261126/low-cost-hybrid/sealed-final/{workbooks/,independent-i.json}`
- Phase 9의 `risk.json`, `holdout.json`, `data-manifest.json` 및 매니페스트에 열거된 원본 CSV. `.artifacts/mapping-research/phase9/`

환경변수와 기존 백엔드·프론트엔드 실행 명령은 [RUN_GUIDE](../RUN_GUIDE.md)에 있다. 누적 비용 원장은 단일 호스트의 절대 경로에 보관한다. 같은 키를 여러 호스트에서 공유하는 배포에는 중앙 비용 추적기가 필요하다. 원장은 HTTP 전송 전에 최대량을 예약하고 미계측·실패 호출의 예약을 유지한다. 원장 수치는 보수적 내부 예약·계측이며 공급사 청구서와 별개다.

## 검증 범위와 화면 인계

이 보고서 이후의 화면 동의 및 선택 범위 등록 연결은 [중간평가 서비스 검증](MIDTERM_DEMO_READINESS_20261129.md#제출-준비--보조-windows-pc의-기존-inbox-경로)에 기록했다. 이 보고서의 검증 결과는 백엔드 결합 작업 시점 기준이다.

2026-11-29 KST, Windows Python 3.11에서 검증했다.

- 전체 비DB pytest 1,435 통과, 72 건너뜀, 실패 0. OpenAPI 스냅샷과 생성 Schema 검사를 포함한다. 별도 집중 테스트 15개, TypeScript 타입 검사, Vite 빌드, `pip check` 통과. `torch 2.6.0+cpu`와 `scikit-learn 1.9.1` import를 확인했다.
- 모델 대역과 공급사 HTTP 대역에서 일반 매핑 두 경로의 응답을 검사했다. 세 모델 근거로 재고 `on_hand_qty`가 새 최종 후보가 되고 `SOLAR_ROLE_SUPPORT:pro`, `changed_columns=1`, `requires_review=true`가 남았다. 역할 이견 시 직접 세 번, 역방향 두 번, 전문 두 번, 후보별 한 번을 거쳐 HOLD·변환 사유가 반환됐다. 동의 누락, 다른 데이터셋, 시간 초과, HTTP 실패, 응답 오류, 예산 거부에서 전송 차단 또는 로컬 복귀를 확인했다. 비용 원장은 다중 스레드 예산 예약, 미계측 예약 유지, 계측 정산·한도 초과 차단을 시험했다.
- 실제 Chromium에서 기존 `BOM_v2.xlsx`를 자료 넣기 화면으로 분류하고 표 범위를 선택했다. 기존 `classified-mapping`과 `mapping-suggestions`가 각각 HTTP 200을 반환했다. `component_id`를 4번 열로 직접 선택한 뒤 재확인 화면 표시와 배치 쓰기 요청 0건을 확인했다. 캡처는 Git 제외 `.artifacts/bom-mapping-review.png`에 있다. 기존 `handoff.spec.ts`·`shell.spec.ts`의 8개는 모두 이전 화면의 메뉴·패널·안내문을 기대해 실패했다. 실제 수요예측·계획 브라우저 회귀 통과로 집계하지 않았다.
- 변경 파일의 보안 스캔 결과는 0건이다. 저장소 전체에서는 기존 XLSX와 전화번호 형식 후보를 합해 212건이 보고됐다.

초기 백엔드 검증 당시 공급사 호출은 0회였다. 이후 화면 동의, 최종 추천·근거 표시, 선택 범위 등록을 연결해 재검증했다.

주요 변경은 `backend/app/api/ingest_assistance.py`, `backend/app/api/ingest_ai.py`, `backend/app/api/upstage_dependency.py`, `backend/app/ingest/mapping_fusion*.py`, `backend/app/integrations/upstage_budget.py`, `backend/app/config.py`, 계약 DTO·생성 명세와 대역 테스트다.
## 실제 Solar E2E

2026-11-29 현재 Windows PC에서 Edge가 동의한 `BOM_v2.xlsx`의 선택 범위를 실제 FastAPI에 전달했다. 운영 응답은 `REVIEW`, `changed_columns=2`였고 BOM 등록 검증은 `MAPPING_HOLD`를 유지했다. SQLite 비용 원장에 Preview 3회·Mini 1회·Pro 4회 모두 `RECEIVED`로 기록됐다. 내부 요율 합계 USD 0.002269960. 원본 ERP 제품 행과 별도 기존 프로젝트 자료를 승인한 후 월수요 498행, 예측 27행, 계획 실행 2건을 독립 SQL 조회로 확인했다. [브라우저 기록](../.artifacts/midterm-solar-live-01/browser-steps.json) · [매핑 화면](../.artifacts/midterm-solar-live-01/03-mapping.png) · [SQL 결과](../.artifacts/midterm-solar-live-01/committed-sql-counts.json)

최종 재실행에서 Solar 3종을 사용해 추천 1열이 변경됐다. 결합 후보·근거 표시, 사용자 수정, 같은 원본 SHA·선택 범위·수정값의 배치 등록을 대조했다. BOM은 필수 정보 부족으로 보류됐고 ERP 제품 행은 승인됐다. [화면](../.artifacts/final-policy-verified/03-mapping.png) · [단계별 결과](../.artifacts/final-policy-verified/browser-steps.json) · [SQL](../.artifacts/final-policy-verified/committed-sql-counts.json)
