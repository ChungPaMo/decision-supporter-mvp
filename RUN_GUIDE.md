# 충파모 개발 환경 실행 · Windows CMD

## Docker PostgreSQL

Docker Desktop을 켜고 명령 프롬프트(`cmd.exe`)에서 실행한다. 보조 PC에서 기존 설치를 업데이트할 때 먼저 Git 상태를 확인한다.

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

원천 자료 등록에는 `0011`이 필요하다. `0010`인 기존 개발 DB는 백업·복구 검증 후 별도 적용한다. 최초 설치한 **빈 전용 DB**에서는 루트에서 다음을 실행한다.

```bat
pushd backend
..\.venv\Scripts\python.exe -m alembic upgrade 0011
popd
```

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

## 최초 설치 시 한 번만

```bat
set "PYTHONUTF8=1"
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -c infrastructure/python-constraints.txt -r backend/requirements-forecast.txt
npm.cmd --prefix frontend ci
.\.venv\Scripts\python.exe -m pip install -r backend/requirements-mapping-fusion.txt
.\.venv\Scripts\python.exe -m pip install --index-url https://download.pytorch.org/whl/cpu "torch==2.6.0+cpu"
```
