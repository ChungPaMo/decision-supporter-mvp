# 충파모 개발 환경 실행

## 기존 PostgreSQL

Docker Desktop을 켠 뒤 PowerShell에서 실행한다. 상태가 `healthy`이면 백엔드를 시작한다.

```powershell
docker start chungpamo-monorepo-db
docker inspect --format '{{.State.Health.Status}}' chungpamo-monorepo-db
```

## 루트 `.env`

아래는 기존 설정의 예시다. `DATABASE_URL`은 저장된 개발 DB 연결값을 사용한다.

```dotenv
PERSISTENCE=postgres
DATABASE_URL=postgresql+psycopg://chungpamo_app:<기존_앱_DB_비밀번호>@127.0.0.1:55433/chungpamo
CORS_ALLOW_ORIGINS=http://127.0.0.1:5173
```

## 백엔드 · AI 매핑 활성화

모델 폴더에 `robust.pt`와 `exact-relations.joblib`이 있어야 한다.

```powershell
Set-Location C:\chungpamo\decision-supporter-mvp
$env:AI_MAPPING_FUSION_ENABLED = 'true'
$env:AI_MAPPING_FUSION_DATASETS = '["CHUNGPAMO-2027"]'
$env:AI_MAPPING_FUSION_MODEL_DIR = (Resolve-Path '.artifacts/mapping-mvp-20261129/models' -ErrorAction Stop).Path
$env:AI_MAPPING_FUSION_SOLAR_ENABLED = 'false'
$env:UPSTAGE_API_ENABLED = 'false'
$env:AI_EXTERNAL_DATA_ALLOWED = 'false'
.\scripts\backend.ps1
```

AI 매핑을 끄려면 저장소 루트에서 `$env:AI_MAPPING_FUSION_ENABLED = 'false'; .\scripts\backend.ps1`로 재시작한다.

## 프론트엔드

별도 PowerShell에서 실행한다.

```powershell
Set-Location C:\chungpamo\decision-supporter-mvp
$env:VITE_API_URL = 'http://127.0.0.1:8000'
.\scripts\frontend.ps1
```

[서비스](http://127.0.0.1:5173) · [API 문서](http://127.0.0.1:8000/docs)

## 최초 설치 시 한 번만

```powershell
Set-Location C:\chungpamo\decision-supporter-mvp
.\scripts\bootstrap.ps1
.\.venv\Scripts\python.exe -m pip install -r backend/requirements-mapping-fusion.txt
.\.venv\Scripts\python.exe -m pip install --index-url https://download.pytorch.org/whl/cpu 'torch==2.6.0+cpu'
```

이번에 처음 구성하는 전용 개발 DB의 `.env` 연결 대상을 확인한 뒤 마이그레이션한다.

```powershell
Push-Location backend
try {
    ..\.venv\Scripts\python.exe -m alembic upgrade head
} finally {
    Pop-Location
}
```
