# 충파모 개발 환경 실행 · Windows CMD

## Docker PostgreSQL

저장소 루트에서 Docker Desktop을 켜고 명령 프롬프트(`cmd.exe`)에서 실행한다. 새 전용 개발 DB를 만드는 경우에만 아래 마이그레이션을 실행한다.

```bat
docker compose --env-file .env -f infrastructure/compose.yaml up -d db
docker inspect --format "{{.State.Health.Status}}" chungpamo-monorepo-db
pushd backend
..\.venv\Scripts\python.exe -m alembic upgrade head
popd
```

기존 DB와 분리해 실행하려면 다음 명령을 사용한다. 포트 `8000`·`5173`을 사용하며, 종료 시 이 실행이 만든 임시 DB를 정리한다. 검증용 계획 자료는 기존 14파일 SHA manifest에 일치하는 자료를 `.artifacts/ingestion-e2e-dataset`에 두거나 `--support-dir`로 지정한다.

```bat
docker pull postgres:16.6
.\.venv\Scripts\python.exe -X utf8 tests/e2e/run_midterm_demo.py --serve-inbox --output .artifacts/inbox-local
```

Edge가 설치된 PC에서 실제 Solar와 격리 DB까지 자동 검증하려면 모델과 키 설정 후 다음 명령을 실행한다. 매 실행마다 새 출력 폴더를 지정한다.

```bat
.\.venv\Scripts\python.exe -X utf8 tests/e2e/run_midterm_demo.py --inbox-e2e --solar-original BOM_v2.xlsx --output .artifacts/inbox-solar-01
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
AI_MAPPING_FUSION_MODEL_DIR=C:/decision-supporter-mvp/.artifacts/mapping-mvp-20261129/models

AI_MAPPING_FUSION_SOLAR_ENABLED=false
UPSTAGE_API_ENABLED=false
AI_MAPPING_ENABLED=false
AI_EXTERNAL_DATA_ALLOWED=false
AI_EXTERNAL_SYNTHETIC_SOURCES={}
UPSTAGE_COST_LEDGER=C:/decision-supporter-mvp/.artifacts/solar-usage.sqlite3
UPSTAGE_COST_LIMIT_USD=1.00
UPSTAGE_API_KEY=
```

## 모델과 API 키

검증된 `robust.pt`와 `exact-relations.joblib`을 `.artifacts/mapping-mvp-20261129/models/`에 복사한다. `AI_MAPPING_FUSION_MODEL_DIR`과 `UPSTAGE_COST_LEDGER`는 실제 절대 경로로 설정한다. 원장 상위 폴더는 미리 생성한다.

검증된 합성 파일에 대해서만 외부 검토를 활성화한다. 네 외부 검토 플래그를 `true`로 바꾸고 `AI_EXTERNAL_SYNTHETIC_SOURCES`에 `{"<데이터셋 ID>":["<합성 파일 SHA-256>"]}`를 설정한다. `UPSTAGE_COST_LIMIT_USD`에는 해당 원장의 승인된 누적 USD 한도를 지정하고 키는 로컬 `.env`의 `UPSTAGE_API_KEY`에 입력한다. 키와 DB 비밀번호는 개인 로컬 환경에서 관리한다.

격리 실행기는 `--solar-original BOM_v2.xlsx`을 받으면 검증된 원본의 SHA만 허용 목록에 넣는다. 화면에서 해당 표를 선택하고 `동의하고 합성 파일 AI 검토`를 누른다.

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
