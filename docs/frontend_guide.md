# 프론트엔드 연동 안내

`POST /help/answer`는 매뉴얼 항목 `section`과 질문 목적 `intent` (`steps`, `meaning`, `trouble`), 일치하는 매뉴얼 문단 번호 `evidence`를 받아 같은 문서 버전의 답변과 출처를 반환한다. `mode=solar`는 Solar가 원문에서 선택한 안내, `mode=manual`은 로컬 안내다. 화면 결과는 기존 작업 범위 조회를 사용한다.

2026-11-25 통합 후속은 원본 SHA로 중복과 승인 대상을 확인하는 흐름, 재검증 필드의 생략·`null`, 명시적 계획 기간·부모 범위, Health 503을 정리했다. C02 승인 입고 조회는 구현되어 TestClient와 SQL 대역을 통해 검증했다. [프론트엔드 후속 계약과 예시](FRONTEND_BACKEND_CONTRACT_FOLLOWUP_20261125.md)

`/ingest/ai-mapping-review`와 `/ingest/ai-document-analysis`는 합성 파일 전용 선택형 검토 API다. 화면 연동 시 기존 추천과 검토 후보를 각각 표시하고, 사용자가 확정한 매핑만 기존 변환·저장 흐름에 전달한다. 필드와 응답 상태는 [Upstage 검토 API 인계](UPSTAGE_BACKEND_INTEGRATION_20261124.md#프론트엔드-연동)를 따른다.

`/ingest/xlsx-layout`에서 시트 목록과 원본 좌표의 구조를 확인한 뒤 `table_selection`을 보내 선택 표를 다시 분석한다. 변환 미리보기 검토 후 동일한 범위와 지문으로 `/ingest/transformations`에 저장하고 반환 배치에서 기존 승인 절차를 진행한다. [범위 선택 UI 계약](XLSX_TABLE_SELECTION_HANDOFF.md) · [저장·승인 인계](XLSX_SELECTION_PERSISTENCE_HANDOFF.md)

선택 오류는 `XLSX_SOURCE_CHANGED`, `XLSX_SHEET_INVALID`, `XLSX_RANGE_INVALID`, `XLSX_MERGED_RANGE`, `XLSX_HEADER_INVALID`로 표시한다.

파일 분류의 `hold_kind`는 보류 사유를 구분한다. `registration_hint`가 있으면 사용자에게 `capacity` 또는 `routing`의 기존 등록 경로를 안내한다. 등록과 승인은 기존 절차에서 명시적으로 진행한다. [필드·화면 인계](CLASSIFIER_XLSX_MAPPING_VERIFICATION_20261123.md#분류-api-계약과-담당자-인계)

계획 입력 진단은 `POST /planning-inputs/preview`에 선택 dataset query와 `PlanCommand`를 전달한다. 시작 월과 `horizon_months` 1~12를 명시한다. 기본은 3이며 기존 `/plans`는 기간 생략 시 1개월이다. 진단은 입력 누락·경고·건수, 입고 공급 상태, 엔진 가용성, `persisted=false`를 반환한다. What-if의 월별 자원·발주 키, 영구 실행 기간, 오류 처리는 [v0.4 API 인계](PLANNING_CONTRACT_V04_HANDOFF.md)를 따른다.

데이터 입력의 실제 사용자 동작별 Method/URL·DTO·확인/오류·예시는 [입력 UI API 인계](INGESTION_UI_API_HANDOFF.md), 현재 화면에서 부족한 부분만 정리한 요청은 [UI 변경 요청](INGESTION_UI_CHANGE_REQUEST.md)을 따른다. 대표 검증은 공식 CHUNGPAMO-2027 생성 자료 86,214→498이며 현재 PC의 실DB 작업은 금지·보류다.

## 분류·변환 이력 연계 (2026-11-16)

`/ingest/classified-mapping`, `/ingest/transformations`, `/ingest/transformations/{transformation_id}`를 추가했다. [연계 계약](INGESTION_INTEGRATION_HISTORY.md)을 따른다. 유형 추천→기존 매핑 후보, HOLD→사용자 선택/명시적 판매 정책, 전체 이력→승인 전 배치를 연결한다. 기존 frontend 구현은 수정하지 않았다. 새 요청에는 선택 dataset_id query를 명시하고, persisted=true와 승인 성공을 구분하며 preview/batch digest를 구분한다. 현재 클라이언트의 `/ingest/` unscoped 분류를 영구 API에 그대로 사용하면 안 된다.

TRANSFORM_BLOCKED 409는 미확인 정책·오류·빈 정상 수요 또는 연결 배치의 열 재해석 거부다. TRANSFORM_NOT_FOUND 404는 선택 데이터셋 내 이력 없음이다. 저장 후 기존 배치 조회·명시적 승인을 사용한다. 0009 실DB 적용은 이번 PC에서 미실행이다.

## 입력 보조 API (2026-11-15)

`/ingest/profile`, `/ingest/mapping-suggestions`, `/ingest/transform-preview`는 프로파일/검토 후보/합성 판매 변환 **미리보기**다. 외부 AI 호출·DB 배치 생성·자동 승인은 없다. dataset_id query를 전달하며, 승인 마스터 대조는 use_approved_master=true일 때만 해당 dataset의 승인 자료를 읽는다. 생략 시 참조 미검증을 표시한다.

매핑은 HOLD/반증을 보여주고 fuzzy 후보를 자동 적용하지 않는다. 변환 정책의 user_confirmed=false이면 POLICY_REVIEW_REQUIRED, 오류면 HAS_ERRORS, 확인 후 오류가 없으면 TRANSFORMED_PREVIEW다. 모든 응답의 persisted=false/auto_approve=false/approval_required=true를 유지한다. 표준 CSV의 실제 등록·승인은 기존 /batches 흐름을 별도로 거친다. 새 backend 결과를 기존 Fixture로 바꾸지 않는다.

추가 top-level 오류: ANALYSIS_LIMIT(413), CSV_MALFORMED(422), TRANSFORM_POLICY_INVALID(422), TRANSFORM_POLICY_UNSUPPORTED(422), TRANSFORM_MAPPING_HOLD(422), TRANSFORM_DUPLICATE_SOURCE(422). 오류는 화면 성공으로 처리하지 않는다. 정책/데이터셋 불일치는 DATASET_MISMATCH(409). 전체 요청·응답 및 privacy/trace 한도는 [입력 보조 설계](AI_MAPPING_INTEGRATION_DESIGN.md)를 따른다. 이번 작업에서 frontend 코드는 수정하지 않았다.

데이터셋 격리 API: `/datasets`, `/datasets/{dataset_id}`. 모든 영구 DB API는 query `dataset_id`로 선택한다. 생략 시 TISSUE-LEGACY만 조회하며 전체 조회가 아니다. 신규 데이터는 CHUNGPAMO-2027을 명시한다. 새 오류 DATASET_INVALID(422), DATASET_NOT_FOUND(404), DATASET_INACTIVE(409), DATASET_EXISTS(409), DATASET_MISMATCH(409). [데이터셋 계약](DATASET_ISOLATION.md)을 따른다. dataset_id는 인증/권한 증명이 아니다.

계획 영구 실행 API(Preview와 별도): `/plan-executions`, `/plan-executions/{execution_id}`, `/plan-executions/{execution_id}/candidates`, `/plan-executions/{execution_id}/decisions`, `/plan-executions/{execution_id}/export.xlsx`. 실제 엔진 신규 저장은 201, 동일 실행 재사용은 200이다. 실DB 저장 회귀는 후속이다. APPROVE는 인증/정책 미연결로 501이다. [계약·요청 예시](PLAN_EXECUTION_PERSISTENCE.md). 오류: PLAN_NOT_FOUND(404), PLAN_APPROVAL_DISABLED(501), PLAN_DECISION_BLOCKED(409), PLAN_EXPORT_BLOCKED(409), PLAN_OVERRIDE_UNSUPPORTED(422). actor_id는 신원 증명이 아니며 auth_verified=false 검토와 공식 승인을 구별한다.

2026-11-15 CAPA/Routing: 기존 `/batches`의 entity에 capacity/routing을 추가했다. 승인된 조회는 `/capacity`, `/routings`이며 items/total/limit/offset을 반환한다. 새로운 entity UI·표시 타입은 정마나미 후속 작업이다. [데이터 사전](CAPACITY_ROUTING_DATA_DICTIONARY.md)과 [변경 요청](CAPACITY_ROUTING_CHANGE_REQUESTS.md)을 참고한다. 현재 모노레포의 frontend는 존재하며 아래 별도 프로젝트 설명은 초기 이관 전 안내다.

`/batches`의 C02 `scheduled_receipt` 등록·승인에는 0010이 필요하며, 0009는 501 `PERSISTENCE_DISABLED`를 반환한다. 읽기 전용 `GET /scheduled-receipts`는 저장이 활성화된 0009에서 200 `UNAVAILABLE`, 0010 정상 빈 원장에서 200 `AVAILABLE`과 빈 배열을 반환한다. 저장 자체가 비활성화된 서버는 조회에서도 501이다. [조회 계약과 화면 처리](FRONTEND_BACKEND_CONTRACT_FOLLOWUP_20261125.md#c02-승인-입고-원장-읽기-api-설계) · [열 명세·승인 예시](PLANNING_POSTGRESQL_INTEGRATION_VERIFICATION_20261124.md#작성한-코드와-입력-방식)

React 화면을 별도 프로젝트로 만드는 담당자를 위한 문서다. 이 저장소에는 프론트엔드 코드가 없다.

- 필드 규칙 상세: [api_contract_batches.md](api_contract_batches.md) (업로드·승인), [api_contract_exports.md](api_contract_exports.md) (Excel 출력, 초안)
- 기계 판독 계약: [contracts/openapi.json](../contracts/openapi.json) (타입 생성에 사용 가능), 서버 실행 시 `/docs`
- 응답 예시: [contracts/examples/responses/](../contracts/examples/responses/)

## 1. 지금 동작하는 것과 아닌 것

PostgreSQL 16.6에서 마이그레이션 0005 및 실제 등록·승인·예측 저장 경로를 검증했다. 기본값은 disabled이며 이 PC의 로컬 실행 설정은 postgres다.

| 기능 | 기본 설정에서 | 비고 |
|---|---|---|
| `/health` | 동작 | DB 가 없으면 503 `degraded` 가 정상 |
| `POST /ingest/preview` | **동작** | 저장 없는 검증. 기존 제품 대조 없음 (`master_data_checked: false`) |
| `POST /exports/plans/xlsx` | **동작** | DEMO/UNVERIFIED 출력. 공식 문서 아님 |
| `/batches*`, `/products`, `/materials`, `/boms`, `/inventory`, `/demand/monthly` | disabled면 **501**, postgres면 실제 DB 사용 | 업로드·재검증·승인·반려·조회 검증 완료 |
| `POST /dev/forecasts` | 합성 JSON → 실제 예측 엔진 | 개발용, 저장·승인 수요 조회 없음. [예측 API 계약](api_contract_forecasts.md) |
| `POST /forecasts`, `GET /forecasts*` | postgres 설정에서 실제 실행·저장·이력 조회 | [승인 수요 예측 계약](api_contract_forecast_runs.md) |
| 계획 생성·저장, 승인된 계획의 정식 출력, 로그인·권한 | **없음** | 구현 전 |

등록 화면은 실제 `/batches` API를 사용한다. 서버 실패 시 Fixture로 전환하지 않는다. 새로고침 시 페이지 단위로 전체 배치 목록을 읽고 GET 상세를 조회해 서버 상태를 복원한다. 재검증은 서버 version과 전체 settings를, 승인은 화면에서 확인한 result_digest를 보낸다. 409면 최신 결과를 다시 조회하고 사용자가 검토 후 재요청한다.

예측 화면은 정식 `/forecasts` API를 사용한다. `#forecast` 경로와 선택 실행 ID만 브라우저에 남기고 새로고침 시 서버에서 결과를 읽는다. 실행 응답은 HTTP보다 execution.status를 함께 확인하며 INPUT_INVALID/FAILED의 저장된 이력도 표시한다. 계획 화면은 실제 예측과 연결되지 않은 별도 예시다.

## 2. 서버 실행

```powershell
cd backend
..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

기본 주소 `http://127.0.0.1:8000`. 설치는 [README](../README.md) 참고.

## 3. 엔드포인트 전체

| 메서드 | 경로 | 요청 | 성공 | 예시 파일 |
|---|---|---|---|---|
| GET | `/health` | | 200 | |
| POST | `/dev/forecasts` | 합성 예측 요청 JSON | 200 또는 엔진 INPUT_INVALID 422 | `contracts/examples/engine/forecast_*.json` |
| POST | `/forecasts` | 기준일·기간·P50 방식·최소 이력·시드 | 새 실행 201 / 재사용 200 / 판정·실행 오류 422·500·503 | [정식 예측 계약](api_contract_forecast_runs.md) |
| GET | `/forecasts` | `limit`, `offset` | 200 실행 이력 페이지 | |
| GET | `/forecasts/{execution_id}` | UUID | 200 상세·출처·결과 | |
| POST | `/ingest/preview` | multipart: `file`, `entity`, `default_unit`, `column_overrides`, `sheet` | 200 | `29_preview_without_persistence` |
| POST | `/batches` | multipart: `file`, `entity`, `default_unit`, `column_overrides`, `sheet`, `source_type`, `source_note`, `created_by` | 201 | `01`, `03`, `05`, `07`, `09`, `13` |
| GET | `/batches` | `status`, `limit`, `offset` | 200 | `20_list_batches` |
| GET | `/batches/{batch_id}` | | 200 | |
| POST | `/batches/{batch_id}/revalidate` | JSON `expected_version`, `column_overrides`, `default_unit`, `sheet` | 200 | `10_revalidate_ready` |
| POST | `/batches/{batch_id}/approve` | JSON `approved_by`, `expected_result_digest` | 200 | `02`, `04`, `06`, `08`, `11` |
| POST | `/batches/{batch_id}/reject` | JSON `rejected_by`, `reason` | 200 | `15_reject` |
| GET | `/products` | `product_id`, `q`, `limit`, `offset` | 200 | `21_list_products` |
| GET | `/materials` | `material_id`, `q`, `limit`, `offset` | 200 | `22_list_materials` |
| GET | `/boms` | `product_id`, `bom_id`, `active_only`, `limit`, `offset` | 200 | `23_list_boms` |
| GET | `/inventory` | `item_type`, `item_id`, `as_of_date`, `limit`, `offset` | 200 | `24_list_inventory` |
| GET | `/scheduled-receipts` | `dataset_id`, 필수 `as_of_date`, `limit`, `offset`, 선택 `po_id`, `material_id`, `state` | 200 `AVAILABLE` 또는 `UNAVAILABLE` | `43`–`45` 승인 입고 원장 |
| GET | `/demand/monthly` | `product_id`, `period_from`, `period_to`, `limit`, `offset` | 200 | `25_list_demand` |
| GET | `/reports/comparisons` | 기준 실행 ID와 작업 | 연결 가능한 저장 비교 목록 | 결과보고서 |
| POST | `/reports/{file_format}` | 저장 실행 ID와 보고서 유형 | Excel 또는 PDF 파일 | 결과보고서 |
| POST | `/exports/plans/xlsx` | JSON 계획 결과 | 200 파일 | §6 |

`entity`: `monthly_demand`(기본), `product`, `material`, `bom`, `inventory`. **참조되는 쪽을 먼저 승인한다: 제품·자재 → BOM·재고·월별 수요.**

수량은 전부 문자열이다(`"2.5"`). 소수 정밀도를 지키기 위함이니 화면에서 숫자로 바꿔 계산하지 말고 표시만 한다.

## 4. 상태 전이

```
                 POST /batches
                      │
       ┌──────────────┼───────────────┐
       ▼              ▼               ▼
 MAPPING_HOLD ◄─► HAS_ERRORS ◄─► READY_FOR_APPROVAL
       │              │               │        │
       │   revalidate 로 셋 사이를 오간다   │ approve
       │              │               │        ▼
       └────── reject ┴───────────────┘    APPROVED (최종)
                      ▼
                  REJECTED (최종, 같은 파일 재업로드 가능)
```

| 상태 | 화면 | 다음 행동 |
|---|---|---|
| `MAPPING_HOLD` | `validation.sheets[].holds[]` 와 후보 열 `candidates` 표시 | 사용자가 열 선택 → `revalidate` |
| `HAS_ERRORS` | `issues[]` 를 시트·`location.cell_ref` 와 함께 표시, 승인 비활성 | 원본 수정 후 새 업로드, 또는 반려. `PRODUCT_NOT_REGISTERED`·`MATERIAL_NOT_REGISTERED` 면 마스터 승인 후 `revalidate` |
| `READY_FOR_APPROVAL` | 경고와 레코드 미리보기 표시 | 사용자 확인 후 `approve` |
| `APPROVED`, `REJECTED` | 읽기 전용 | 없음 |

승인 버튼은 `approval_blockers` 가 빈 배열일 때만 활성화한다.

**반드시 지킬 것**

- 승인 요청에는 화면에 보여 준 배치의 `result_digest` 를 그대로 보낸다. 결과가 바뀌면 `RESULT_CHANGED`: 다시 조회해 사용자에게 보여 주고 다시 승인받는다. 자동 재시도하지 않는다.
- `revalidate` 에는 조회한 `version` 을 `expected_version` 으로 보낸다. `VERSION_CONFLICT` 면 다시 조회한다.
- `column_overrides` 는 전체 교체다. 이전 지정을 유지하려면 함께 보낸다.
- 자동 승인이 없다. `approval_required: true`, `auto_approve: false` 는 항상 고정이다.
- 승인자는 역할 코드(`REVIEWER-01`)이며 로그인이 없어 현재는 입력값이다. 실명을 넣으면 `ACTOR_REQUIRED` 다.
- `issues`·`records` 는 앞부분만 올 수 있다. 전체 건수는 `issues_total`, `records_total` 이다.
- `validation.sheets[].records[]` 의 형태는 `entity` 에 따라 다르다.

## 5. 공통 오류

모든 오류는 같은 형식이다. `code` 로 분기하고 `message` 는 그대로 보여 줘도 된다.

```json
{"detail": {"code": "RESULT_CHANGED", "message": "화면에서 본 검증 결과와 현재 결과가 다릅니다. …", "details": {"current_result_digest": "…"}}}
```

| HTTP | code | 처리 |
|---|---|---|
| 422 | `REQUEST_INVALID` | `details[].loc` 로 입력 위치 표시 |
| 422 | `UNSUPPORTED_ENTITY`, `BAD_COLUMN_OVERRIDES`, `SOURCE_NOTE_REQUIRED`, `ACTOR_REQUIRED`, `REJECT_REASON_REQUIRED` | 입력 수정 |
| 422 | `FILE_EMPTY`, `XLSX_CORRUPT`, `ENCODING_UNKNOWN`, `DELIMITER_UNKNOWN`, `NO_VISIBLE_SHEET` | 파일 확인 |
| 415 | `UNSUPPORTED_TYPE` | CSV, XLSX 만 |
| 413 | `FILE_TOO_LARGE`, `TOO_MANY_ROWS`, `EXPORT_TOO_LARGE` | 크기 줄이기 |
| 404 | `BATCH_NOT_FOUND` | 목록으로 |
| 409 | `DUPLICATE_UPLOAD` | `details.batch_id` 로 이동 |
| 409 | `VERSION_CONFLICT`, `RESULT_CHANGED` | 다시 조회 |
| 409 | `BATCH_FINALIZED`, `ALREADY_APPROVED`, `BATCH_REJECTED` | 읽기 전용으로 전환 |
| 409 | `APPROVAL_BLOCKED_HOLD`, `APPROVAL_BLOCKED_ERRORS`, `EMPTY_BATCH` | `approval_blockers` 로 미리 막을 수 있음 |
| 409 | `KEYS_ALREADY_APPROVED` | `details.keys` 표시. 덮어쓰기 없음 |
| 501 | `PERSISTENCE_DISABLED` | "준비 안 됨" 표시 |
| 503 | `DB_UNAVAILABLE` | 재시도 안내 |
| 500 | `PERSISTENCE_ERROR` | 변경 없음. 재시도 가능 |

검증 이슈 코드(`issues[].code`)와 매핑 보류 코드(`holds[].code`)는 [api_contract_batches.md](api_contract_batches.md) §9.

## 6. 파일 다운로드

`POST /exports/plans/xlsx` 는 JSON 이 아니라 파일을 돌려준다. `Content-Disposition` 에서 파일명을 읽는다(한글은 `filename*`). 다른 출처에서 호출하면 §8 의 CORS 설정이 필요하다.

```js
// 예시 — 프로젝트 구조에 맞게 옮겨 쓴다
async function downloadPlanXlsx(planJson) {
  const res = await fetch(`${API_BASE}/exports/plans/xlsx`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(planJson),
  });
  if (!res.ok) {
    const { detail } = await res.json();          // 공통 오류 형식
    throw new Error(`${detail.code}: ${detail.message}`);
  }
  const header = res.headers.get("Content-Disposition") ?? "";
  const utf8 = header.match(/filename\*=UTF-8''([^;]+)/);
  const ascii = header.match(/filename="([^"]+)"/);
  const name = utf8 ? decodeURIComponent(utf8[1]) : ascii?.[1] ?? "DEMO_UNVERIFIED_plan_export.xlsx";

  const url = URL.createObjectURL(await res.blob());
  const a = Object.assign(document.createElement("a"), { href: url, download: name });
  a.click();
  URL.revokeObjectURL(url);
}
```

화면에 이 파일이 **DEMO/UNVERIFIED** 이며 공식 문서가 아님을 표시한다(`X-Export-Status: DEMO_UNVERIFIED`). 파일명의 `DEMO_UNVERIFIED_` 접두사를 화면에서 지우지 않는다. 요청 본문 한도는 5MB, 한도를 넘으면 `413 EXPORT_TOO_LARGE`, JSON 중첩은 16단계까지다.

## 7. 개발용 Fixture

모두 합성 데이터다. 실제 기업 데이터가 아니다.

| 파일 | 용도 |
|---|---|
| `contracts/examples/sample_products.csv` 등 `sample_*.csv` | 업로드 화면 시험. `sample_demand_hold.csv` 는 매핑 보류, `sample_demand_errors.csv` 는 검증 오류 |
| `contracts/examples/plan_export_sample.json` | Excel 출력 요청 본문 |
| `contracts/examples/responses/NN_*.json` | 요청·HTTP 상태·응답 쌍. 화면 mock 으로 사용 |

`responses/` 는 손으로 쓴 것이 아니라 합성 CSV 로 실제 API 코드를 호출해 생성했고 테스트가 최신 여부를 검사한다. 단 `/batches` 계열은 **테스트 전용 인메모리 저장소** 결과다: 응답 형식의 예시이지 영구 저장이 된다는 뜻이 아니다. `batch_id`, `created_at` 은 고정값으로 바꿔 두었다.

바로 해 볼 수 있는 호출:

```powershell
curl.exe -F "file=@contracts/examples/sample_demand_errors.csv" http://127.0.0.1:8000/ingest/preview
curl.exe -F "file=@contracts/examples/sample_products.csv" -F "entity=product" http://127.0.0.1:8000/ingest/preview
curl.exe -X POST http://127.0.0.1:8000/exports/plans/xlsx -H "Content-Type: application/json" --data-binary "@contracts/examples/plan_export_sample.json" -OJ
```

저장소에 임시 저장 모드를 두지 않은 이유: 재시작하면 사라지는 데이터가 저장된 것처럼 보이면 승인 흐름을 오해하게 된다. 화면 개발 중에는 `responses/` 를 MSW 같은 mock 도구로 돌려준다.

## 8. CORS

기본은 꺼져 있다. 개발 서버 주소를 서버의 `.env` 에 넣고 재시작한다.

```
CORS_ALLOW_ORIGINS=http://localhost:5173
```

- 쉼표로 여러 출처 지정. `*` 는 서버가 시작할 때 거부한다.
- 허용: GET, POST, `Content-Type` 헤더. credentials(쿠키) 없음.
- 다운로드 파일명을 읽을 수 있도록 `Content-Disposition`, `X-Export-Status` 를 노출한다.
- multipart 업로드는 `Content-Type` 을 직접 지정하지 말고 브라우저에 맡긴다.

## 9. 확정 전 사항

- 개발용 예측 의존성 누락은 `FORECAST_ENGINE_UNAVAILABLE`(503), 실행/출력 오류는 `FORECAST_ENGINE_ERROR`(500)다. 세부 예외는 응답에 노출하지 않는다.
- 정식 예측 동시 중복은 `FORECAST_IN_PROGRESS`(409), 없는 실행은 `FORECAST_NOT_FOUND`(404)다. 정식 POST는 오류 HTTP라도 execution을 담아 저장된 FAILED/INPUT_INVALID 이력을 반환할 수 있다. [상태별 처리](api_contract_forecast_runs.md)를 따른다.

- Excel 입력 JSON 은 초안이다: [api_contract_exports.md](api_contract_exports.md) §6.
- `GET /boms`, `/inventory`, `/demand/monthly` 는 계획 담당과 확정 전인 제안 계약이다.
- 승인자 입력은 로그인이 생기면 서버가 채우도록 바뀐다.


## Monorepo module handoff (draft)

`/integrations/modules` reports `planning: IMPLEMENTED`. `/plans` and `/plans/what-if` run the actual engine on approved inputs. If the approved input provider is disabled, both return 501 `PERSISTENCE_DISABLED`. MODULE_NOT_IMPLEMENTED (501) is reserved for a disabled module. MODULE_ERROR (500) indicates a calculation, loader or output contract failure. Manual entity selection and the existing batch/forecast APIs remain available. [Engine verification](PLANNING_ENGINE_ACTIVATION_VERIFICATION_20261124.md)


## Final handoff draft additions

`/classifications/file` builds the bounded classification DTO from an uploaded file without saving. sample_row_limit=0 by default; maximum 20. `/plans` and `/plans/what-if` set `persisted=false` and `approval_available=false`. Read `result.status` and each candidate's `feasibility` separately. `INPUT_INVALID` and `UNSUPPORTED` use HTTP 422 with engine error details, `PLAN_INPUT_UNAVAILABLE` uses 409, and a missing or out-of-scope saved parent uses 404 `PLAN_NOT_FOUND`. See the [activation report](PLANNING_ENGINE_ACTIVATION_VERIFICATION_20261124.md).

`PLAN_HISTORY_NOT_IMPLEMENTED` is the legacy error code for servers predating saved plan history.

`POST /classifications/documents`는 여러 엑셀(.xlsx, .xlsm, .csv)을 multipart `files`로 받아 파일별 문서 종류(BOM/MPS/MRP/RCCP/CRP/MES/ERP/미분류/확인 필요), 확신도, 근거를 돌려준다. 요청당 50개·파일당 10MB까지이며 화면은 25개씩 나눠 보낸다. 저장하지 않고 DB를 쓰지 않으며, 업로드용 유형 추천(`/classifications/file`)이나 등록·승인과 무관한 추천 전용이다. 읽지 못한 파일은 오류 대신 `확인 필요`와 이유로 돌아온다. 화면은 `DocumentSortPanel`(데이터 업로드).

`POST /classifications/sales-ledger`는 여러 엑셀을 multipart `files`로 한 번에 받아(300개·파일당 10MB·합계 60MB까지) 판매 자료와 제품 목록만 고르고, 사본을 뺀 뒤 연도별 표준 판매 원장 CSV(8개 이하)와 제품 목록 CSV의 내용을 돌려준다. 파일별 판정과 이유, 줄 수, 빠진 달도 함께 준다. 저장하지 않고 DB를 쓰지 않으며 월별로 더하지 않는다. 돌려받은 원장은 기존 `/ingest/transform-preview`·`/ingest/transformations`에, 제품 목록은 기존 `/batches` 등록에 사람이 넣는다.


## DB 매칭

분류 결과와 원본을 `POST /ingest/db-match`에 전송한다. 파일별 `match_id`는 같은 작업에서 재전송하더라도 계산을 공유한다. 응답에는 발견한 표 수와 `MATCHED`, `REVIEW`, `UNSUPPORTED` 항목이 있다. 읽기 전용이며 등록·승인은 명시적으로 기존 배치 API를 호출해야 한다. 사용자 입력을 수정할 때에는 같은 API에 실제 범위·유형·열 지정으로 다시 검증을 요청한다.

### 원천 업무 자료

`GET /batches/{batch_id}/workbook-records`는 같은 데이터셋의 승인된 원천 자료 행과 출처를 반환합니다. 등록과 재검증은 기존 배치 API에서 `entity=workbook_reference`로 진행합니다.

### 예측·계획 입력 준비 상태

GET /planning-inputs/readiness는 현재 작업의 승인 월수요, 실행 가능한 저장 예측과 승인 계획 입력 건수, 부족 항목을 읽는다. 원천 업무 자료는 승인 마스터의 정확한 품목·자원 코드에 연결하고, 같은 단위가 직접 확인된 경우를 따로 집계한다. 원천 행과 승인 마스터 배치를 잇는 예시 출처를 최대 20개 반환한다. 화면의 기존 예측·계획 요청과 What-if 저장 계약은 동일하다.

## 저장된 원천의 정식 검증

- `POST /batches/late-binding/preview`는 저장 원천의 배치 ID·버전·SHA·표 범위와 선택 업무 근거에 대해 영향 범위·정식 검증 상태·지문을 돌려준다.
- `POST /batches/late-binding/apply`는 같은 요청과 미리보기 지문을 받아 정식 초안을 트랜잭션으로 재검증한다. 결과가 승인 가능 상태면 기존 승인 요청에서 별도로 확정한다.
- `POST /batches/bulk-recheck`는 선택한 미확정 제품·자재 배치의 저장 매핑을 그대로 재검증한다. 각 배치의 버전과 SHA를 전달한다.
- `GET /batches/{batch_id}/workbook-calculations`는 원본 값과 계산 가능한 공수·잔여능력을 별도 필드로 읽는다.
- `POST /ingest/transformations/stored-sales/preview`는 저장된 합성 수주 표와 기존 판매 정책으로 수요 변환을 검증한다.
- `POST /ingest/transformations/stored-sales`는 확인한 결과 지문으로 기존 변환 이력과 승인 전 수요 배치를 생성한다.
- `GET /batches`의 `workbook_scope`가 저장 원천의 표 범위와 종류를, `formal_source_batch_id`가 정식 초안의 원천 배치 ID를 표시한다.

[업무 근거 연결 계약 및 실행 결과](WORKBOOK_LATE_BINDING_20261130.md)

### 신규 기준정보 등록과 시뮬레이션

- 저장된 원천 범위에서 신규 BOM을 만드는 경우 `/batches/late-binding/preview`에 `new_bom_policy`를 전달한다. 대상 조직·사업장, 적용일, 활성 정책과 단위 환산 방식으로 최대 100표를 한 번에 확인한다.
- `/batches/late-binding/apply`에 같은 요청, `preview_digest`, `policy_confirmed: true`를 전달한다. 생성된 초안은 기존 배치 승인과 재검증을 거친다.
- `/batches/bom-simulation`은 저장된 실제 예측 ID, 원천 범위와 확인한 정책을 요구한다. 응답의 `baseline_digest`로 시뮬레이션 내 What-if를 재현한다. 기존 계획 저장이나 승인 요청에서 시뮬레이션 ID를 사용할 수 없다.

[신규 BOM과 시뮬레이션 계약](WORKBOOK_SCHEMA_FIRST_IMPORT_20261130.md)

### 외부 요인으로 비교

저장된 BASE에서 기간·계획안·자재를 선택한다. `GET /external-scenarios/indicators`로 보관 자료를 읽고 사용자가 최신 자료 확인을 누르면 `POST /external-scenarios/indicators/refresh`를 호출한다. 선택한 관측 버전과 가정을 `POST /external-scenarios/preview`로 미리 보고 같은 요청을 `POST /external-scenarios`로 저장한다. 기준 계획에 연결된 저장 What-if 목록은 `GET /external-scenarios/children`에 `base_id`를 전달해 읽는다. 작업 ID는 기존 API 클라이언트가 공급한다. 저장 이력은 `base_id`와 `plan_id`로 좁히며 상세는 `GET /external-scenarios/{scenario_id}`로 읽는다. 금액은 원 단위 문자열, 미계산은 null이다. [화면·계산식·실제 저장 결과](EXTERNAL_FACTOR_SCENARIOS.md)
