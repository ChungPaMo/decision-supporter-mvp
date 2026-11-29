# 충파모 MVP 실행 가이드

## Quick Start

### AI 매핑을 포함한 시연

설치와 모델 복원이 끝났고 Docker Desktop이 실행 중이면 PowerShell에서 다음을 실행한다.

```powershell
Set-Location C:\chungpamo\decision-supporter-mvp
$runOutput = ".artifacts/midterm-demo-20261129/manual-$(Get-Date -Format 'yyyyMMdd-HHmmssfff')"
.\.venv\Scripts\python.exe -B tests/e2e/run_midterm_demo.py `
  --models .artifacts/mapping-mvp-20261129/models `
  --output $runOutput `
  --serve
```

Edge에서 [시연 화면](http://127.0.0.1:5178/#ingest)을 열고 `CHUNGPAMO-2027`을 선택한다. [API 문서](http://127.0.0.1:8028/docs)와 [상태 확인](http://127.0.0.1:8028/health)도 열린다. 이 명령은 새 임시 DB와 FastAPI·React를 함께 띄운다. 종료는 같은 창에서 `Ctrl+C`다.

### 기존 DB와 기존 추천으로 일반 실행

Docker Desktop에서 이 프로젝트의 기존 `chungpamo-monorepo-db`가 기동돼 있고 `127.0.0.1:55433`에 연결되는지 확인한다. 준비된 루트 `.env`를 사용해 아래 두 명령 블록을 별도 PowerShell 창에서 실행한다.

```powershell
# 창 1 — 백엔드
Set-Location C:\chungpamo\decision-supporter-mvp
$env:AI_MAPPING_FUSION_ENABLED = 'false'
.\scripts\backend.ps1
```

```powershell
# 창 2 — 프론트엔드
Set-Location C:\chungpamo\decision-supporter-mvp
$env:VITE_API_URL = 'http://127.0.0.1:8000'
.\scripts\frontend.ps1
```

[일반 화면](http://127.0.0.1:5173/#ingest)을 연다. 아래 최초 설치 부분에서 새 DB와 모델 준비 방법을 확인할 수 있다.

## 1. 최초 설치

### Git 저장소 받기

GitHub에서 `ChungPaMo/decision-supporter-mvp`에 접근할 수 있는 계정으로 로그인한다. 새로 받는 PC에서 실행한다.

```powershell
New-Item -ItemType Directory -Force -Path C:\chungpamo | Out-Null
Set-Location C:\chungpamo
git clone --branch main https://github.com/ChungPaMo/decision-supporter-mvp.git
if ($LASTEXITCODE -ne 0) { throw 'Git clone failed.' }
Set-Location .\decision-supporter-mvp
git status --short --branch
```

### 프로그램 및 의존성

| 프로그램 | 요구 사항 및 검증 기준 |
| --- | --- |
| Git, Windows PowerShell, Microsoft Edge | Windows PowerShell에서 기동, Edge `158.0.4370.45`에서 브라우저 E2E 확인 |
| Python | 3.11 이상, 검증 버전 `3.11.9` |
| Node.js 및 npm | Node 20 이상, 검증 버전 Node `24.11.1` 및 npm `11.12.1` |
| Docker Desktop과 Compose | Linux 컨테이너 실행, 검증 버전 Engine `29.4.0` 및 Compose `5.1.2` |
| PostgreSQL | Docker 이미지 `postgres:16.6`으로 실행 |

프로그램 설치 후 새 PowerShell을 열고 저장소 루트에서 실행한다. `bootstrap.ps1`은 `.venv`를 준비하고 백엔드·예측 엔진의 고정 의존성을 설치한 뒤 `frontend`에서 `npm ci`를 실행한다.

```powershell
python --version
node --version
npm.cmd --version
docker --version
docker compose version
.\scripts\bootstrap.ps1
.\.venv\Scripts\python.exe -m pip check
```

Docker Desktop을 열고 엔진이 준비되면 프로젝트 이미지를 확인한다. 이미지가 없으면 아래 블록이 공개 PostgreSQL 이미지를 내려받는다.

```powershell
docker info --format '{{.ServerVersion}}'
docker image inspect postgres:16.6 --format '{{.Id}}'
if ($LASTEXITCODE -ne 0) {
    docker pull postgres:16.6
}
```

### 로컬 AI 모델 복원

일반 추천은 모델 설치 없이 사용할 수 있다. Quick Start에서 신규 매핑까지 시연하려면 다음 CPU 의존성과 모델 두 개가 필요하다.

```powershell
.\.venv\Scripts\python.exe -m pip install -r backend/requirements-mapping-fusion.txt
.\.venv\Scripts\python.exe -m pip install --index-url https://download.pytorch.org/whl/cpu 'torch==2.6.0+cpu'
.\.venv\Scripts\python.exe -m pip check
New-Item -ItemType Directory -Force -Path .artifacts/mapping-mvp-20261129/models | Out-Null
```

팀 내부 인계본에서 아래 두 파일을 복원해 `.artifacts/mapping-mvp-20261129/models/`에 넣는다. 인계본에서 공통 상위 경로는 `staging/repo/.artifacts/mapping-research/solar-mapping-study-20261126/`이다. 다른 인계 자료나 API 키는 필요하지 않다.

| 파일 | 인계본 내 위치 | 기대 SHA-256 |
| --- | --- | --- |
| `robust.pt` | `single-document-20261127/local/robust.pt` | `722e4e62b8b02ba4b4dd5adb3a8e1c707b1097104623ccd818340c76e7c1f681` |
| `exact-relations.joblib` | `single-document-optimization-20261127/local-verifier/exact-relations.joblib` | `e82835cc2ed43b5ad18c4f71a3946aedf486deb5ab6df250658b03272445f4d0` |

```powershell
Get-FileHash -Algorithm SHA256 .artifacts/mapping-mvp-20261129/models/robust.pt,
  .artifacts/mapping-mvp-20261129/models/exact-relations.joblib
```

두 값이 일치하면 Quick Start를 실행한다. 실행기가 PostgreSQL 16.6 임시 인스턴스에 Alembic `0010`을 적용하고 `CHUNGPAMO-2027`을 준비한다. 공식 데이터 14개 파일의 해시를 확인한다. 원본 디렉터리가 없는 새 PC에서는 같은 생성기로 공식 파일을 출력 폴더의 `official/` 아래에 복원한다. 업무 데이터는 시연 중 UI에서 등록하고 승인한다.

## 2. 일상 실행과 종료

### Git 최신화

새 작업을 시작하기 전에 루트에서 `git status --short --branch`와 `git fetch origin`을 실행한다. 작업이 `main`에 있고 작업 트리가 깨끗할 때 fast-forward로 업데이트한다. 미커밋 변경이나 브랜치 분기가 발견되면 변경을 보존하고 먼저 원인을 확인한다.

```powershell
git status --short --branch
git fetch origin
if ($LASTEXITCODE -ne 0) { throw 'Git fetch failed.' }
git pull --ff-only origin main
```

의존성 명세 또는 `frontend/package-lock.json`이 바뀌면 `.\scripts\bootstrap.ps1`을 다시 실행한다. 시연은 Quick Start로 시작하고 종료는 `Ctrl+C`를 누른다. 실행기가 이번 임시 DB만 정리한다. 재실행하면 새 빈 DB와 새 출력 폴더가 만들어진다. 브라우저 새로고침으로 복원 여부를 확인할 때는 같은 실행을 유지한다.

### 등록 데이터를 유지하는 개발 실행

아래 절차는 DB를 사용할 수 있는 개발 PC 기준이다. 이미 사용 중인 개발 DB가 있으면 기존 연결과 자원을 먼저 확인한다. 새 전용 DB를 만드는 절차는 기존 데이터 보존 여부와 분리해 취급한다.

1. **새 개발 환경에서만** 다음 두 스크립트를 순서대로 실행한다. `init-env.ps1`은 비밀번호를 로컬에서 생성하고 `.env`에 저장한다. `start-db.ps1`은 기존 컨테이너·볼륨·네트워크가 있거나 55433이 사용 중이면 중단한다. 기존 환경에서는 Docker Desktop에서 `chungpamo-monorepo-db`, 프로젝트 `chungpamo-monorepo`, 볼륨 `chungpamo-monorepo-pgdata`, 포트 `127.0.0.1:55433`을 확인한다. 해당 컨테이너가 중지돼 있으면 같은 컨테이너를 시작한다.

   ```powershell
   .\scripts\init-env.ps1
   .\scripts\start-db.ps1
   ```

2. **새 DB의 초기 스키마**를 준비한다. 로컬 `.env`의 대상이 이번에 만든 `127.0.0.1:55433/chungpamo`인지 확인한다. 셸에 이전 `DATABASE_URL`이나 `PGOPTIONS`가 설정돼 있다면 새 PowerShell에서 다시 확인한다. 새 빈 DB에 한해 아래 명령을 실행한다. 기존 DB는 `current`로 적용 상태를 확인하고 이미 `0010`이면 바로 다음 단계로 간다. 기존 DB의 다른 버전은 담당자와 대상·보존 범위를 확인해 처리한다.

   ```powershell
   Push-Location backend
   try {
       ..\.venv\Scripts\python.exe -m alembic upgrade head
       if ($LASTEXITCODE -ne 0) { throw 'Alembic upgrade failed.' }
       ..\.venv\Scripts\python.exe -m alembic current
   } finally {
       Pop-Location
   }
   ```

   기준정보와 데이터셋은 마이그레이션으로 준비된다. 시연 업무 데이터는 섹션 3의 파일을 UI에서 등록·검증·승인한다.

3. **환경변수**를 확인한다. FastAPI는 루트 `.env`를 읽고, 셸에서 같은 이름을 설정하면 그 값이 우선한다. 실제 비밀번호와 `DATABASE_URL` 전체를 터미널이나 문서에 출력하지 않는다. 프론트는 `frontend/.env.local` 또는 시작 셸의 `VITE_API_URL`만 사용한다.

   | 항목 | 값 또는 설정 위치 |
   | --- | --- |
   | `DATABASE_URL` | 루트 `.env`, `init-env.ps1`이 만든 전용 PostgreSQL 연결 |
   | `PERSISTENCE` | 루트 `.env`에 `postgres` |
   | `CORS_ALLOW_ORIGINS` | 루트 `.env`에 `http://127.0.0.1:5173` |
   | `VITE_API_URL` | 기본 `http://127.0.0.1:8000`. 필요하면 프론트 시작 셸에 같은 주소를 지정 |
   | `AI_MAPPING_FUSION_ENABLED` | 기본 `false`. 시연 실행기가 자식 백엔드에만 `true` 지정 |
   | `AI_MAPPING_FUSION_DATASETS` | 합성 데이터셋만 지정하는 JSON 배열 `["CHUNGPAMO-2027"]` |
   | `AI_MAPPING_FUSION_MODEL_DIR` | 복원한 모델 두 개가 있는 로컬 경로 |
   | `AI_MAPPING_FUSION_SOLAR_ENABLED`, `UPSTAGE_API_ENABLED`, `AI_EXTERNAL_DATA_ALLOWED` | 시연은 모두 `false` |

4. **PowerShell 창 두 개**를 각각 저장소 루트에서 연다. 백엔드 창과 프론트 창은 독립적으로 실행한다.

   ```powershell
   Set-Location C:\chungpamo\decision-supporter-mvp
   .\scripts\backend.ps1
   ```

   ```powershell
   Set-Location C:\chungpamo\decision-supporter-mvp
   $env:VITE_API_URL = 'http://127.0.0.1:8000'
   .\scripts\frontend.ps1
   ```

   Edge에서 [개발 화면](http://127.0.0.1:5173/#ingest), [API 문서](http://127.0.0.1:8000/docs), [상태 확인](http://127.0.0.1:8000/health)을 연다. 종료 시 두 앱 창에서 `Ctrl+C`를 누른다. DB를 계속 켜 두면 다음 실행에서 승인과 계획 이력이 복원된다. DB까지 중지해야 할 때는 Docker Desktop에서 확인한 프로젝트의 컨테이너만 정지한다. 다시 실행할 때는 같은 DB를 시작한 뒤 위 두 앱 명령을 사용한다.

### 개발 실행에서 AI 매핑 켜기 및 끄기

Quick Start는 아래 설정을 자동으로 적용한다. 개발 실행에서 같은 기능을 확인할 때는 합성 데이터셋 전용으로 백엔드 창에서 아래 블록을 실행한다. 범위를 선택한 BOM·재고 XLSX에서 `EVIDENCE_FUSION_V1` 후보를 확인한다. 추천은 사용자가 확인·수정해야 하며 승인과는 별도다.

```powershell
$env:AI_MAPPING_FUSION_ENABLED = 'true'
$env:AI_MAPPING_FUSION_DATASETS = '["CHUNGPAMO-2027"]'
$env:AI_MAPPING_FUSION_MODEL_DIR = (Resolve-Path '.artifacts/mapping-mvp-20261129/models').Path
$env:AI_MAPPING_FUSION_SOLAR_ENABLED = 'false'
$env:UPSTAGE_API_ENABLED = 'false'
$env:AI_EXTERNAL_DATA_ALLOWED = 'false'
.\scripts\backend.ps1
```

기존 추천으로 돌아갈 때는 백엔드를 종료한 뒤 실행 창에서 `$env:AI_MAPPING_FUSION_ENABLED = 'false'`를 지정하고 `.\scripts\backend.ps1`로 다시 시작한다. 일반 서버는 모델 미로딩·추론 실패 시 기존 후보를 반환한다. 임시 시연 실행기는 체크포인트 불일치 시 시작 단계에서 중단한다.

## 3. 시연 데이터와 화면 순서

공식 파일은 `modules/planning_engine/synthetic/data/`에 있다. Quick Start가 자료를 복원한 경우 PowerShell에서 지정한 `$runOutput` 아래의 `official/`을 사용한다. `upload/`에 승인용 공식 CSV 9개가 있고 `raw/transactions/`에 2022~2026 판매 원장 5개가 있다. Quick Start가 출력 폴더 바로 아래에 `scheduled_receipt_PO-2701-001.csv`, `official-inventory-review.xlsx`, `official-sales-range.xlsx`를 준비한다.

| 단계 | 화면과 확인 사항 |
| --- | --- |
| 1. 분류 | **자료 넣기**에서 공식 `upload/`의 01~09와 생성한 입고 CSV를 선택하고 분류한다. 입고 예정 문서가 미분류면 문서 종류를 확인한다. |
| 2. 표 선택과 AI 추천 | `official-inventory-review.xlsx`의 `Stock` 시트에서 헤더 1행, 데이터 2~5행, A~G 열을 선택한다. **컬럼 후보 보기**에서 HOLD 및 후보를 보고 `Stock date`를 `as_of_date`로 선택한다. 이 파일은 추천 시연용이다. |
| 3. 등록·검증·승인 | 공식 CSV를 **제품 → 자재 → BOM·재고 → CAPA 자원·수량·시간 → Routing → 월수요·예정 입고** 순으로 검증하고 승인한다. HOLD는 열 또는 참조를 수정하고 재검증한다. 예정 입고 조회에서 `PO-2701-001`, `MR-N3`, `10,000 kg`을 확인한다. |
| 4. 판매 변환 | 공식 판매 원장 5개로 정제 미리보기를 하면 86,214행에서 월수요 498행이 나온다. 범위 저장은 `official-sales-range.xlsx`의 `Orders` 시트, 헤더 1행, 데이터 2~4행, A~O 열을 선택해 별도로 시연한다. 3행 변환 이력을 조회하고 공식 월수요 승인과 중복되지 않도록 이 범위 예제 배치는 승인 대기로 둔다. |
| 5. 수요 예측 | **수요 예측**에서 기준일 `2026-12-31`, 기간 3개월을 지정해 **예측 실행**. 승인 월수요 498행으로 9제품 × 3개월의 P50/P80/P90 예측 27행을 확인한다. **이 예측으로 계획 세우기**를 누른다. |
| 6. 계획 비교와 저장 | 시작 월 `2027-01`, 기간 3개월로 **미리보기**를 실행해 기준형·안정형·비용절감형을 비교한다. **계획 계산하기**로 BASE를 저장한다. 같은 조건으로 다시 저장하면 기존 실행이 재사용된다. |
| 7. What-if | 저장된 BASE에서 **조건 바꿔 다시 계산**을 열고 `PO-2701-001`의 입고를 `5,000`과 `0`으로 각각 계산·저장한다. MR-N3의 1월 가용량 `92,100 → 87,100 / 82,100 kg`과 생산계획 차이를 확인한다. |
| 8. 이력 | **기록**에서 BASE 1건과 What-if 2건, 조건과 부모 연결을 확인한다. 같은 실행에서 새로고침해 이력이 복원되는지 확인한다. |

일반 BOM·재고 XLSX는 선택 범위를 추천에 사용한다. 범위를 선택한 일반 XLSX는 등록 버튼이 비활성화되므로 실제 승인에는 표준 CSV를 사용한다. 판매 변환은 선택 범위를 저장한다. 최종 생산계획 결재는 현재 비활성이다.

### 자동으로 같은 흐름 확인

Quick Start의 명령에서 `--serve`를 빼고 새 출력 경로를 선택하면 실제 Edge 자동 검증이 실행된다. 연결된 포트가 겹치지 않도록 수동 시연을 먼저 종료한다. 결과 JSON과 화면 PNG는 Git 제외 `.artifacts/`에 저장된다. 기존 실측과 캡처 목록은 [시연 검증 보고서](docs/MIDTERM_DEMO_READINESS_20261129.md)에 기록돼 있다.

## 4. 자주 발생하는 오류

| 증상 | 확인 및 해결 |
| --- | --- |
| GitHub 접근 거부 또는 fast-forward 실패 | 팀 저장소 권한과 로그인, `git status`의 기존 변경, 브랜치 차이를 확인한다. |
| `python`, `npm`을 찾지 못함 | 설치 후 새 PowerShell을 열어 버전을 확인한다. 저장소 루트의 `bootstrap.ps1`로 `.venv`와 프론트 의존성을 다시 준비한다. |
| Docker 엔진 또는 이미지 확인 실패 | Docker Desktop의 엔진이 준비된 뒤 `docker info --format '{{.ServerVersion}}'`와 `docker image inspect postgres:16.6`을 실행한다. |
| 포트 사용 중 또는 출력 폴더가 이미 존재 | 앱에 해당하는 이전 실행을 종료하고 Quick Start를 다시 실행한다. 시연은 5178·8028, 일반 개발은 5173·8000이다. 출력 폴더는 매 실행 새 이름을 사용한다. |
| `tests/e2e/run_midterm_demo.py`가 없음 | 시연 변경사항이 들어 있는 체크아웃인지 확인한다. 새 PC에는 시연 실행기가 포함된 팀 공유본이 필요하다. |
| 개발 DB 생성 스크립트가 기존 자원을 감지 | 컨테이너·볼륨·네트워크·55433의 소유를 확인한다. 확인된 개발 컨테이너를 사용하거나 Quick Start의 별도 임시 환경을 이용한다. |
| 브라우저 `Failed to fetch`, CORS | `/health`를 확인한다. Vite에 지정한 API 주소와 FastAPI가 허용한 정확한 로컬 브라우저 출처를 확인해 앱을 재시작한다. |
| 등록에서 `501` 또는 `503` | `501`이면 `PERSISTENCE=postgres` 설정을 확인한다. `503`이면 Docker 상태, 대상 DB와 포트, Alembic revision을 확인한다. |
| AI 후보가 안 보이거나 모델 오류 | 두 모델의 SHA-256, CPU 의존성, 기능 플래그, 데이터셋, BOM·재고의 XLSX 범위를 확인한다. |
| 승인 불가, 예측할 이력 부족 | 업로드 참조 순서와 HOLD·검증 오류를 확인하고 재검증한 뒤 명시적으로 승인한다. 예측 기준일과 3개월 기간을 다시 확인한다. |
| What-if 실행이 비활성 | 먼저 부모 계획을 저장하고 조건을 한 가지 이상 바꾼다. 입고 조건은 부모 실행에 포함된 발주에서 선택한다. |
