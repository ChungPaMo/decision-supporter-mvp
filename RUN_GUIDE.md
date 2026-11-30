# 충파모 개발 환경 실행 · Windows CMD

## Docker PostgreSQL

Docker Desktop을 켜고 명령 프롬프트(`cmd.exe`)에서 실행한다. 보조 PC에서 기존 설치를 업데이트할 때 먼저 Git 상태를 확인한다.

사용자별 Docker Desktop 설치 직후에는 명령 프롬프트를 다시 열어 `docker version`으로 서버 연결을 확인한다. `docker ps -a`와 `docker volume ls`에서 프로젝트 전용 컨테이너·볼륨을 식별하고 기존 볼륨은 보존한다.

```bat
cd /d C:\chungpamo\decision-supporter-mvp
git status --short --branch
git pull --ff-only origin main
docker compose --env-file .env -f infrastructure/compose.yaml up -d db
docker inspect --format "{{.State.Health.Status}}" chungpamo-monorepo-db
pushd backend
..\.venv\Scripts\python.exe -m alembic current
popd
```

원천 자료 등록에는 `0011`, 저장 원천의 정식 초안 연결에는 `0012_workbook_late_binding`이 필요하다. 기존 개발 DB는 백업·복구 검증 후 적용한다. 최초 설치한 **빈 전용 DB**에서는 루트에서 다음을 실행한다.

```bat
pushd backend
..\.venv\Scripts\python.exe -m alembic upgrade head
popd
```

### Docker가 없는 Windows PC

로컬 PostgreSQL이 이미 있다면 별도의 클러스터와 포트에 검증 전용 DB를 구성할 수 있다. 이번 검증에서는 PostgreSQL 17의 별도 포트 `55434`에서 백업·복구와 `0010 → 0011`을 확인했다. 루트 `.env`의 `DATABASE_URL`을 해당 DB로 지정하고 `alembic current`와 `GET /health`를 확인한다. 기존에 실행 중인 PostgreSQL은 DB와 포트, 권한, 백업 대상이 확인된 뒤 접근한다. 각 PC에서 인증 정보는 기존 로컬 설정을 보관한다.

## 루트 `.env`

```dotenv
POSTGRES_ADMIN_USER=chungpamo_admin
POSTGRES_ADMIN_PASSWORD=<전용_DB_관리자_비밀번호>
APP_DB_USER=chungpamo_app
APP_DB_PASSWORD=<전용_앱_DB_비밀번호>
PERSISTENCE=postgres
DATABASE_URL=postgresql+psycopg://chungpamo_app:<전용_앱_DB_비밀번호_URL_인코딩>@127.0.0.1:55433/chungpamo
CORS_ALLOW_ORIGINS=http://127.0.0.1:5173
AI_MAPPING_FUSION_ENABLED=true
AI_MAPPING_FUSION_DATASETS=["CHUNGPAMO-2027"]
AI_MAPPING_FUSION_MODEL_DIR=C:/chungpamo/decision-supporter-mvp/.artifacts/mapping-mvp-20261129/models

AI_MAPPING_FUSION_SOLAR_ENABLED=false
UPSTAGE_API_ENABLED=false
AI_MAPPING_ENABLED=false
AI_EXTERNAL_DATA_ALLOWED=false
AI_EXTERNAL_SYNTHETIC_SOURCES={}
AI_UPLOAD_WORKSPACE_SYNTHETIC_HASHES=[]
UPSTAGE_COST_LEDGER=C:/chungpamo/decision-supporter-mvp/.artifacts/solar-usage.sqlite3
UPSTAGE_COST_LIMIT_USD=1.00
UPSTAGE_API_KEY=
```

## 모델과 API 키

검증된 `robust.pt`와 `exact-relations.joblib`을 `.artifacts/mapping-mvp-20261129/models/`에 복사한다. `AI_MAPPING_FUSION_MODEL_DIR`과 `UPSTAGE_COST_LEDGER`는 실제 절대 경로로 설정한다. 원장 상위 폴더는 미리 생성한다.

검증된 합성 파일에 대해서만 외부 검토를 활성화한다. 네 외부 검토 플래그를 `true`로 바꾸고 `AI_EXTERNAL_SYNTHETIC_SOURCES`에 `{"<데이터셋 ID>":["<합성 파일 SHA-256>"]}`를 설정한다. `UPSTAGE_COST_LIMIT_USD`에는 해당 원장의 승인된 누적 USD 한도를 지정하고 키는 로컬 `.env`의 `UPSTAGE_API_KEY`에 입력한다. 키와 DB 비밀번호는 개인 로컬 환경에서 관리한다.

자동 생성된 업로드 작업에서도 로컬 매핑을 사용할 수 있다. 합성 원본의 외부 검토에는 `AI_UPLOAD_WORKSPACE_SYNTHETIC_HASHES`에 허용된 파일의 SHA-256 목록도 설정할 수 있다. 로컬 모델 두 파일은 Git 외부에서 복사하고 다음 SHA-256과 대조한다.

```bat
certutil -hashfile .artifacts\mapping-mvp-20261129\models\robust.pt SHA256
certutil -hashfile .artifacts\mapping-mvp-20261129\models\exact-relations.joblib SHA256
```

- `robust.pt` — `722e4e62b8b02ba4b4dd5adb3a8e1c707b1097104623ccd818340c76e7c1f681`
- `exact-relations.joblib` — `e82835cc2ed43b5ad18c4f71a3946aedf486deb5ab6df250658b03272445f4d0`
- 기본 추천으로 복귀하려면 루트 `.env`에서 `AI_MAPPING_FUSION_ENABLED=false`로 설정하고 백엔드를 재시작한다.

## 백엔드

```bat
pushd backend
..\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir .. --host 127.0.0.1 --port 8000
popd
```

## 프론트엔드

별도 CMD 창에서 실행한다.

```bat
set "VITE_API_URL=http://127.0.0.1:8000"
npm.cmd --prefix frontend run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

[서비스](http://127.0.0.1:5173) · [API 문서](http://127.0.0.1:8000/docs)

## 원본 200개 브라우저 검증

루트에서 실행한다. Edge와 프론트엔드 의존성, 실행 중인 백엔드·프론트엔드, `0012_workbook_late_binding`이 적용된 검증 전용 DB가 필요하다. 새 브라우저 작업에서 원본 200개를 먼저 업로드·등록하고 성능을 고정한 뒤 보완 자료를 직접 추가한다. 보완 자료 경로는 [기존 원본 파일 manifest](contracts/examples/ingestion_e2e_source_manifest.json)를 만족하는 디렉터리다.

```bat
set "UPLOAD_E2E_WEB=http://127.0.0.1:5173"
set "UPLOAD_E2E_API=http://127.0.0.1:8000"
set "UPLOAD_E2E_SCREENSHOTS=.artifacts\upload-workspace-captures"
set "UPLOAD_E2E_SUPPORT_DIR=.artifacts\ingestion-e2e-dataset"
set "UPLOAD_E2E_FROZEN_ONLY=1"
set "UPLOAD_E2E_LATE_BINDING=1"
set "UPLOAD_E2E_FINAL_RELEASE=1"
set "UPLOAD_E2E_SCHEMA_FIRST=1"
node tests\e2e\upload-workspace-browser.mjs
```

`UPLOAD_E2E_SCHEMA_FIRST=1`은 보완 마스터 승인 전후에 신규 BOM 미리보기와 초안 승인, 별도 시뮬레이션·What-if를 추가 검증한다. `UPLOAD_E2E_SUPPORT_DIR`, `UPLOAD_E2E_FINAL_RELEASE`, `UPLOAD_E2E_SCHEMA_FIRST`를 비우면 원본 200개만 검증하고 예측·계획 입력 부족을 확인한다. 버튼 순서와 기존 승인 데이터의 충돌 조건은 [사용자 조작 및 화면 기록](docs/E2E_SERVICE_DEMO.md)을 참고한다.

고정 590건의 업무 근거 확인은 `UPLOAD_E2E_FROZEN_ONLY=1`과 `UPLOAD_E2E_LATE_BINDING=1`을 함께 설정한다. 이 검사는 받지 못한 업무 사실을 입력하지 않고, 저장된 원본 두 표를 함께 재검증해 초안 보류와 정식 승인 차단을 확인한다. 기존 `0011` 운영 DB에서 일반 매칭과 기존 배치 경로를 사용할 수 있다. 근거 미리보기는 실행되고 표 범위별 정식 초안 쓰기는 해당 인덱스가 없으면 409로 차단된다.

원천 승인 결과도 동결 정답과 대조하려면 위 브라우저 실행이 만든 `result.json`과 같은 검증 DB의 `DATABASE_URL`을 사용한다. 이 SQL 검사는 루프백 전용 `mapping_gold_e2e` DB에서만 실행할 수 있다. 결과 경로에는 새 파일명을 지정한다.

```bat
.\.venv\Scripts\python.exe scripts\verify_frozen_browser_rows.py contracts\examples\workbook_db_gold_f874ddeb.json.gz .artifacts\upload-workspace-captures\result.json .artifacts\workbook-sql-score.json --with-late-binding --with-support --with-schema-first
```

## 최초 설치 시 한 번만

```bat
set "PYTHONUTF8=1"
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -c infrastructure/python-constraints.txt -r backend/requirements-forecast.txt
npm.cmd --prefix frontend ci
.\.venv\Scripts\python.exe -m pip install -r backend/requirements-mapping-fusion.txt
.\.venv\Scripts\python.exe -m pip install --index-url https://download.pytorch.org/whl/cpu "torch==2.6.0+cpu"
```
