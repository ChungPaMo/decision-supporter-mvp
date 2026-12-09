# 충파모 실행 가이드 · Windows CMD

Windows x64 개발 PC에서 설치부터 자료 등록, 수요예측, 생산계획, What-if까지 실행하는 순서다. 현재 실행 기준은 `main`과 DB `0013_external_scenarios`다. 구버전 main(`6f0fe966`)은 0012 전용 복원 DB에서 검증한다. 일반 로그인으로 연 **명령 프롬프트(CMD)** 에서 실행한다. 예제 저장소 경로는 `C:\chungpamo\decision-supporter-mvp`다. 다른 경로에 설치했다면 각 창의 `cd /d` 경로와 `.env`의 절대 경로를 실제 위치로 바꾼다.

## 1. 필요한 프로그램

| 프로그램 | 권장 환경 | 확인 |
| --- | --- | --- |
| Git for Windows | 최신 지원 버전 | `git --version` |
| Python | 3.11.x x64. 설치할 때 PATH 추가를 선택한다. | `python --version` |
| Node.js와 npm | Node.js 22.x LTS. npm은 Node.js와 함께 설치된다. | `node --version`, `npm.cmd --version` |
| Docker Desktop | Windows용 Docker Desktop, WSL 2 기반 Linux 컨테이너와 Compose v2 | `docker version`, `docker compose version` |
| Microsoft Edge | 일반 웹 시연과 Edge 자동 검증에 사용 | Edge 주소창의 `edge://version` |

Python 3.11과 Node.js 22는 저장소 CI 버전이다. Windows x64 설치 파일을 선택한다. Docker Desktop을 켜고 엔진이 시작될 때까지 기다린다. PostgreSQL은 Compose가 `postgres:16.6`으로 실행한다. [Git 설치](https://git-scm.com/install/windows) · [Python Windows 설치](https://www.python.org/downloads/release/python-3119/) · [Node.js 릴리스 목록](https://nodejs.org/en/download/archive) · [Docker Desktop Windows 설치](https://docs.docker.com/desktop/setup/install/windows-install/)

**CMD 1 · 설정 및 점검용**에서 확인한다.

```bat
git --version
python --version
python -c "import struct; print(struct.calcsize('P') * 8)"
node --version
npm.cmd --version
docker version
docker compose version
docker info --format "{{.OSType}}"
```

Python 검사에서 `3.11.x`와 `64`를 확인한다. `docker version`의 `Server` 항목과 `docker info`의 `linux`를 확인한다. 설치 전에 열어 둔 CMD에서 명령을 찾지 못하면 새 CMD를 연다.

## 2. 처음 설치와 기존 환경 업데이트

업데이트 후 5절에서 코드의 `alembic heads`와 실제 DB 리비전을 확인한다.

### 처음 설치하는 팀원

**CMD 1**에서 실행한다. 이미 저장소 폴더가 있으면 아래 업데이트 절차로 이동한다.

```bat
if not exist "C:\chungpamo" mkdir "C:\chungpamo"
cd /d "C:\chungpamo"
git clone --branch main https://github.com/ChungPaMo/decision-supporter-mvp.git
cd /d "C:\chungpamo\decision-supporter-mvp"
git status --short --branch
```

그다음 3절과 4절을 진행하고 5절의 **새 DB** 절차를 따른다. 이전 설치의 Docker 컨테이너나 볼륨이 확인되면 5절의 **기존 DB** 절차를 사용한다.

### 기존 환경을 업데이트하는 팀원

기존 백엔드·프론트엔드 CMD에서 각각 `Ctrl+C`로 앱만 종료한다. **CMD 1**에서 아래를 실행한다.

```bat
cd /d "C:\chungpamo\decision-supporter-mvp"
git status --short --branch
git fetch origin
```

미커밋 작업이 표시되면 먼저 본인 작업을 커밋하거나 별도로 보관한다. 작업을 보존한 다음 아래를 실행한다. `--ff-only`가 실패하면 로컬·원격 이력이 갈라진 상태이므로 해당 변경을 먼저 확인한다.

```bat
git switch main
git pull --ff-only origin main
git log -1 --oneline
```

3절에서 기존 가상환경의 패키지를 맞추고 4절에서 **현재 PC의 기존 `.env`와 모델 경로를 확인**한다. 이어 5절의 기존 DB 백업·마이그레이션 절차를 진행한다. 기존 DB의 사용자명과 비밀번호는 유지한다.

## 3. Python·AI 매핑·프론트엔드 의존성

**CMD 1 · 저장소 루트**에서 실행한다. `python --version`이 `3.11.x`인지 먼저 확인한다. 정상적인 기존 `.venv`는 재사용한다.

```bat
cd /d "C:\chungpamo\decision-supporter-mvp"
set "PYTHONUTF8=1"
if not exist ".venv\Scripts\python.exe" python -m venv .venv
.\.venv\Scripts\python.exe --version
.\.venv\Scripts\python.exe -m pip install -c infrastructure\python-constraints.txt -r backend\requirements-forecast.txt
.\.venv\Scripts\python.exe -m pip install -c infrastructure\python-constraints.txt -r backend\requirements-mapping-fusion.txt
.\.venv\Scripts\python.exe -m pip install --index-url https://download.pytorch.org/whl/cpu "torch==2.6.0+cpu"
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -c "import torch; print(torch.__version__, torch.version.cuda)"
npm.cmd --prefix frontend ci
```

첫 번째 requirements 파일이 백엔드와 예측·계획·분류 모듈 설치를 포함한다. 매핑 의존성과 PyTorch CPU는 로컬 AI 매핑을 위한 별도 설치다. 버전 확인에서 `2.6.0+cpu None`이 표시된다. 가상환경 활성화 없이 예제의 Python 경로를 직접 호출한다. [PyTorch CPU 배포 방식](https://docs.pytorch.org/get-started/previous-versions/#v260)

## 4. 팀 공유 드라이브의 파일과 개인 PC 설정

팀 공유 드라이브에서 **`robust.pt`, `exact-relations.joblib`, `.env`** 세 파일을 내려받아 아래 위치에 둔다. 공유 파일을 Git으로 가져오거나 커밋하지 않는다.

| 공유 파일 | 저장소 루트 기준 배치 경로 |
| --- | --- |
| `robust.pt` | `.artifacts\mapping-mvp-20261129\models\robust.pt` |
| `exact-relations.joblib` | `.artifacts\mapping-mvp-20261129\models\exact-relations.joblib` |
| `.env` | `.env` |

**CMD 1 · 저장소 루트**에서 폴더를 만들고 탐색기로 연다. 모델 두 파일을 모델 폴더에 복사한다. 새 설치는 공유 `.env`를 루트에 복사하고 기존 설치는 현재 파일을 열어 필요한 설정만 반영한다. 파일 확장명을 표시해 `.env.txt`로 저장되지 않았는지 확인한다.

```bat
cd /d "C:\chungpamo\decision-supporter-mvp"
if not exist ".artifacts\mapping-mvp-20261129\models\" mkdir ".artifacts\mapping-mvp-20261129\models"
explorer ".artifacts\mapping-mvp-20261129\models"
```

복사를 마친 다음 아래를 실행한다. 편집기에서 저장한 뒤 다음 절로 이동한다.

```bat
git check-ignore .env .artifacts/mapping-mvp-20261129/models/robust.pt .artifacts/mapping-mvp-20261129/models/exact-relations.joblib
certutil -hashfile ".artifacts\mapping-mvp-20261129\models\robust.pt" SHA256
certutil -hashfile ".artifacts\mapping-mvp-20261129\models\exact-relations.joblib" SHA256
notepad .env
```

- `robust.pt` SHA-256은 `722e4e62b8b02ba4b4dd5adb3a8e1c707b1097104623ccd818340c76e7c1f681`이다.
- `exact-relations.joblib` SHA-256은 `e82835cc2ed43b5ad18c4f71a3946aedf486deb5ab6df250658b03272445f4d0`이다.

### .env 값 맞추기

같은 이름의 키를 중복 추가하지 말고 기존 줄을 수정한다. 비밀번호가 포함된 파일이나 터미널 출력을 팀 채널에 올리지 않는다.

| 항목 | PC에서 맞출 값 |
| --- | --- |
| `POSTGRES_ADMIN_USER`, `APP_DB_USER` | 새 로컬 DB의 기본 이름은 `chungpamo_admin`, `chungpamo_app`이다. 기존 볼륨을 쓰면 현재 DB의 역할을 쓴다. |
| `POSTGRES_ADMIN_PASSWORD`, `APP_DB_PASSWORD` | 처음 빈 볼륨을 초기화할 때 서로 다른 개인 로컬 비밀번호를 넣는다. 기존 DB는 현재 인증 값을 유지한다. |
| `DATABASE_URL` | 형식은 `postgresql+psycopg://chungpamo_app:<URL-인코딩한-앱-비밀번호>@127.0.0.1:55433/chungpamo`다. 앱 역할과 호스트 포트는 실제 설정과 맞춘다. `APP_DB_PASSWORD`에는 원래 비밀번호, URL에는 특수문자를 URL 인코딩한 값을 넣는다. |
| `PERSISTENCE` | `postgres`로 설정해야 등록·승인을 저장할 수 있다. |
| `HELP_SOLAR_ENABLED` | 기본값 `false`로도 도움말·검색·실행 결과 안내를 쓸 수 있다. 기존 Solar 키·허용 설정·비용 원장이 준비된 환경에서는 `true`로 설정하고 백엔드를 재시작하면 공개 매뉴얼 질문에 Solar를 사용한다. [사용법과 검증](docs/HELP_ASSISTANT_20261208.md) |
| `HELP_SOLAR_MODEL` | 도우미 전용 기본값 `solar-mini-4-5`. 버전을 고정하려면 `solar-mini-4-5-261203`을 지정하고 백엔드를 재시작한다. 매핑 모델 설정은 별도다. |
| `CORS_ALLOW_ORIGINS` | 기본 웹 주소는 `http://127.0.0.1:5173`이다. 프론트엔드의 주소를 바꾸면 여기도 맞추고 백엔드를 재시작한다. |
| `AI_MAPPING_FUSION_ENABLED` | `true`로 설정한다. |
| `AI_MAPPING_FUSION_MODEL_DIR` | `C:/chungpamo/decision-supporter-mvp/.artifacts/mapping-mvp-20261129/models`. 모델 파일이 놓인 로컬 절대 경로를 사용한다. |
| `AI_MAPPING_FUSION_DATASETS` | 일반 지정 데이터셋 예시는 `["CHUNGPAMO-2027"]`이다. 웹에서 만든 `UPLOAD-…` 작업은 이 목록과 별도로 로컬 모델 대상이 된다. |

`infrastructure\compose.yaml`은 호스트 DB 포트를 `127.0.0.1:55433`으로 고정한다. `.env`의 `DB_HOST_PORT` 값을 바꿔도 현재 Compose 포트는 바뀌지 않는다. 백엔드는 작업 디렉터리와 관계없이 저장소 루트의 `.env`를 읽는다. CMD에 직접 설정한 환경 변수 값이 같은 이름의 `.env` 값보다 우선한다.

기본 시연은 Solar 없이 실행한다. 아래 설정으로 공유 파일의 외부 호출을 끌 수 있다.

```dotenv
UPSTAGE_API_ENABLED=false
AI_MAPPING_ENABLED=false
AI_EXTERNAL_DATA_ALLOWED=false
AI_MAPPING_FUSION_SOLAR_ENABLED=false
AI_EXTERNAL_SYNTHETIC_SOURCES={}
AI_UPLOAD_WORKSPACE_SYNTHETIC_HASHES=[]
UPSTAGE_API_KEY=
```

저장한 경로에서 가중치 두 개를 실제로 읽을 수 있는지 **CMD 1 · 저장소 루트**에서 점검한다.

```bat
.\.venv\Scripts\python.exe -c "import sys; sys.path.insert(0,'backend'); from app.config import get_settings; from app.ingest.mapping_fusion_service import get_model; s=get_settings(); assert s.ai_mapping_fusion_enabled and get_model(s.ai_mapping_fusion_model_dir) is not None, 'Local mapping model verification failed'; print('Local mapping models OK')"
```

### 선택 · Solar 검토 활성화

프로젝트의 합성 파일로 외부 검토를 시연할 때만 위의 네 활성화 플래그를 `true`로 바꾼다. 키는 루트 `.env`의 `UPSTAGE_API_KEY`에 개인 승인 키를 입력한다. 자동 업로드 작업에서는 `AI_UPLOAD_WORKSPACE_SYNTHETIC_HASHES`에 전송을 승인한 합성 파일의 SHA-256을 JSON 배열로 넣는다. 지정 데이터셋에서는 `AI_EXTERNAL_SYNTHETIC_SOURCES`에 `{"CHUNGPAMO-2027":["승인된 합성 파일의 SHA-256"]}` 형식으로 지정한다. 승인받지 않은 파일이나 실제 기업 자료는 허용 목록에 넣지 않는다.

`UPSTAGE_COST_LEDGER`는 승인된 로컬 SQLite 비용 원장의 절대 경로로 지정한다. 예를 들어 `C:/chungpamo/decision-supporter-mvp/.artifacts/solar-usage.sqlite3`를 쓴다. 상위 폴더를 준비하고 `UPSTAGE_COST_LIMIT_USD`에 해당 원장의 승인된 누적 한도를 지정한다. 기존 사용액이 있다면 원장과 경로를 유지한다. 설정을 저장한 다음 백엔드를 재시작한다. 비용·권한·허용 지문 검증을 통과할 때만 외부 호출이 발생하며, 일반 등록과 아래 E2E는 로컬에서 재현할 수 있다.

## 5. Docker PostgreSQL과 마이그레이션

**CMD 1 · 저장소 루트**에서 기존 컨테이너와 볼륨을 확인한다.

```bat
cd /d "C:\chungpamo\decision-supporter-mvp"
docker context show
docker ps -a --filter "name=chungpamo-monorepo-db"
docker volume ls --filter "name=chungpamo-monorepo-pgdata"
docker compose --env-file .env -f infrastructure\compose.yaml config --quiet
```

사용하는 컨테이너는 `chungpamo-monorepo-db`, DB는 `chungpamo`, 데이터 볼륨은 `chungpamo-monorepo-pgdata`다. 기존 볼륨을 삭제하는 `down -v`, `docker volume rm`, `docker system prune --volumes`는 사용하지 않는다. 초기화 스크립트는 **빈 볼륨에서 처음 기동할 때만** 역할과 DB를 만든다.

### 새 DB · 해당 컨테이너와 볼륨이 모두 없는 경우

```bat
docker compose --env-file .env -f infrastructure\compose.yaml up -d db
```

### 기존 DB · 컨테이너나 볼륨이 있는 경우

기존 컨테이너가 있으면 시작하거나 실행 상태를 유지한다.

```bat
docker compose --env-file .env -f infrastructure\compose.yaml start db
```

컨테이너가 없고 프로젝트의 기존 볼륨만 남아 있다면 기존 값이 들어 있는 `.env`를 확인하고 새 DB 절의 `up -d db`를 실행해 그 볼륨을 연결한다.

### 연결 대상과 상태 확인 · 두 경우 공통

아래 `docker inspect`에서 `healthy`가 나올 때까지 반복한다. `docker port`의 `127.0.0.1:55433`과 `Mounts`의 볼륨 이름을 확인한다. DB 로그 확인이 필요하면 `docker logs --tail 50 chungpamo-monorepo-db`를 실행한다.

```bat
docker compose --env-file .env -f infrastructure\compose.yaml ps db
docker inspect --format "{{.State.Health.Status}}" chungpamo-monorepo-db
docker inspect --format "{{range .Mounts}}{{println .Name .Destination}}{{end}}" chungpamo-monorepo-db
docker port chungpamo-monorepo-db 5432/tcp
.\.venv\Scripts\python.exe -c "import sys; sys.path.insert(0,'backend'); from app.config import get_settings; from sqlalchemy import create_engine; from sqlalchemy.engine import make_url; u=make_url(get_settings().database_url); assert (u.host,u.port,u.database)==('127.0.0.1',55433,'chungpamo'), 'Unexpected DB target'; c=create_engine(u).connect(); print(c.exec_driver_sql('SELECT current_database(), current_user').one()); c.close()"
```

마지막 명령은 `.env`로 접속해 DB 이름과 역할만 출력한다. 예상 대상과 다르거나 접속 오류가 나면 먼저 설정을 확인한다.

### 기존 DB 백업 · 업데이트할 때만

백엔드와 다른 DB 쓰기 작업을 멈춘 상태에서 **CMD 1 · 저장소 루트**에서 실행한다. 신규 폴더에 전체 DB의 커스텀 아카이브를 저장하고, 같은 아카이브의 목차·전체 디코딩·SHA-256을 검사한다. CMD의 파일 리디렉션을 사용하므로 PowerShell로 바꾸어 실행하지 않는다. 마지막 SHA-256 단계까지 성공한 후에 마이그레이션한다.

```bat
for /f %I in ('.venv\Scripts\python.exe -c "import uuid; print(uuid.uuid4().hex)"') do set "BACKUP_DIR=.artifacts\db-backups\%I"
mkdir "%BACKUP_DIR%" && docker exec -e "PGOPTIONS=-c default_transaction_read_only=on" chungpamo-monorepo-db sh -c "pg_dump -w -U $POSTGRES_USER -d chungpamo -Fc" > "%BACKUP_DIR%\chungpamo.dump" && docker exec -i chungpamo-monorepo-db pg_restore --list < "%BACKUP_DIR%\chungpamo.dump" > "%BACKUP_DIR%\contents.txt" && docker exec -i chungpamo-monorepo-db pg_restore --file=- < "%BACKUP_DIR%\chungpamo.dump" > NUL && certutil -hashfile "%BACKUP_DIR%\chungpamo.dump" SHA256
echo "%BACKUP_DIR%\chungpamo.dump"
```

아카이브 검사는 복구 연습과 별개다. 복구를 점검해야 할 때는 같은 CMD에서 **포트를 공개하지 않는 새 임시 컨테이너**를 준비한다. 다음 블록의 `pg_isready`가 준비 상태를 보여줄 때까지 기다린 뒤 복구 블록을 실행한다. 복구 대상은 `chungpamo_restore`다.

```bat
for /f %I in ('.venv\Scripts\python.exe -c "import uuid; print(uuid.uuid4().hex)"') do set "RESTORE_CONTAINER=chungpamo-restore-%I"
docker run -d --rm --name "%RESTORE_CONTAINER%" --network none --tmpfs /var/lib/postgresql/data -e POSTGRES_HOST_AUTH_METHOD=trust -e POSTGRES_DB=chungpamo_restore postgres:16.6
docker exec "%RESTORE_CONTAINER%" pg_isready -h 127.0.0.1 -U postgres -d chungpamo_restore
```

```bat
docker exec -i "%RESTORE_CONTAINER%" pg_restore --exit-on-error --single-transaction --no-owner --no-privileges -U postgres -d chungpamo_restore < "%BACKUP_DIR%\chungpamo.dump"
docker exec "%RESTORE_CONTAINER%" psql -w -U postgres -d chungpamo_restore -v ON_ERROR_STOP=1 -c "SELECT current_database(), to_regclass('public.alembic_version');"
docker stop "%RESTORE_CONTAINER%"
```

`docker stop`은 위에서 만든 임시 복구 컨테이너에만 실행한다. 일반 시작·업데이트 절차에 기존 DB로 `pg_restore`하는 단계는 없다. 백업과 복구 결과는 로컬에서 관리한다.

### Alembic 적용 · 새 DB 또는 백업을 완료한 기존 DB

**CMD 1 · 저장소 루트**에서 시작한다. 명령은 `backend`로 이동해서 실행한다. `current`에서 오류가 나면 원인을 해결한 뒤 블록을 다시 실행한다.

```bat
cd /d "C:\chungpamo\decision-supporter-mvp"
pushd backend
..\.venv\Scripts\python.exe -m alembic current && ..\.venv\Scripts\python.exe -m alembic heads && ..\.venv\Scripts\python.exe -m alembic upgrade head && ..\.venv\Scripts\python.exe -m alembic current
popd
```

새 DB의 첫 `current`는 리비전이 비어 있을 수 있다. 현재 main에서는 적용 뒤 `0013_external_scenarios (head)`가 표시된다. 이 리비전은 공개 지표와 작업별 비교 결과를 저장한다. [시나리오 사용 순서와 검증](docs/EXTERNAL_FACTOR_SCENARIOS.md) `0011`은 원천 업무 자료 저장, `0012_workbook_late_binding`은 선택한 원천 범위 기반 정식 초안과 신규 BOM 초안에 필요하다.

### 이미 구성한 로컬 PostgreSQL을 사용하는 PC

Docker 대신 사용할 프로젝트 전용 로컬 DB가 이미 있다면 루트 `.env`의 `DATABASE_URL`을 해당 호스트·포트·DB·앱 역할에 맞춘다. `CMD 1`에서 `psql -h 127.0.0.1 -p 실제포트 -U 앱역할 -d DB이름 -c "SELECT current_database(), current_user;"`의 세 값을 실제 값으로 바꿔 대상을 확인한다. 기존 데이터가 있으면 같은 대상의 `pg_dump -Fc` 백업을 `pg_restore --list`로 확인한 뒤 위 Alembic 블록부터 실행한다. Docker 전용 컨테이너 명령은 건너뛴다.

### 구버전 main을 별도로 검증할 때

0012 → 0013 적용 **전**에 만든 0012 백업을 사용한다. 별도 빈 복원 DB와 접속 포트를 준비하여 백업을 복원한 후 그 DB에서 `SELECT current_database(), current_user, version_num FROM public.alembic_version;`으로 대상과 `0012_workbook_late_binding`을 확인한다. 0013에서 만든 백업은 0012 검증에 쓸 수 없다. 위 임시 컨테이너는 아카이브 복구 연습용이며 서버 접속용 포트를 열지 않는다.

구버전 서버 전용 CMD에서만 `DATABASE_URL`을 복원 DB의 접속 문자열로 설정한다. 기존 기능 브랜치의 `.env`는 보존한다. 구버전 서버와 UI도 별도 포트에서 실행하고 UI의 `VITE_API_URL`을 그 서버로 맞춘다. 현재 55433의 0013 DB에는 구버전 서버를 연결하거나 downgrade·stamp를 실행하지 않는다.

오른쪽 아래 말풍선을 열어 사용법이나 선택한 결과를 질문할 수 있다. 생산계획에서 **외부 요인으로 비교**를 열면 저장한 비교의 금액 차이와 판정 근거도 질문할 수 있다. [채팅 화면·실제 검증](docs/HELP_ASSISTANT_20261208.md#채팅-패널과-solar-mini-45-통합-검증)

## 6. 백엔드·프론트엔드 기동

### CMD 2 · 백엔드 전용

새 CMD 창을 열고 실행한다. 창을 열린 상태로 둔다.

```bat
cd /d "C:\chungpamo\decision-supporter-mvp\backend"
set "PYTHONUTF8=1"
..\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir .. --host 127.0.0.1 --port 8000
```

### CMD 3 · 프론트엔드 전용

새 CMD 창을 열고 실행한다. 서버 주소를 바꾼 경우 `VITE_API_URL`을 맞춘다.

```bat
cd /d "C:\chungpamo\decision-supporter-mvp"
set "VITE_API_URL=http://127.0.0.1:8000"
npm.cmd --prefix frontend run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

### CMD 1 · 접속 점검

```bat
curl.exe -fsS http://127.0.0.1:8000/health
start "" "http://127.0.0.1:5173"
```

Health에서 `"status":"ok"`와 `database.status=ok`를 확인한다. [서비스](http://127.0.0.1:5173) · [API 문서](http://127.0.0.1:8000/docs) · [Health](http://127.0.0.1:8000/health)

종료하려면 CMD 2·3에서 각각 `Ctrl+C`를 누른다. DB도 정지할 때는 CMD 1의 루트에서 `docker compose --env-file .env -f infrastructure\compose.yaml stop db`를 실행한다. 다음 실행에는 같은 볼륨을 재사용한다.

## 7. 전체 E2E 시연 · 브라우저 조작 순서

### 시연 파일 준비

| 구분 | 저장소 루트 기준 위치 |
| --- | --- |
| 이훤 원본 XLSX 200개 | `modules\file_classifier\samples\inbox\`. Git에서 받은 `f874ddeb` 기준 원본을 사용한다. |
| 보완 기준정보 CSV | `.artifacts\ingestion-e2e-dataset\upload\` |
| 판매 원장 2022~2026 CSV 5개 | `.artifacts\ingestion-e2e-dataset\raw\transactions\` |
| 월수요 대조용 정답 | `.artifacts\ingestion-e2e-dataset\upload\05_monthly_demand.csv` |

**CMD 1 · 저장소 루트**에서 실행한다. 보완 폴더가 없는 PC에서는 저장소의 공식 합성 생성기를 고정 시드로 실행해 같은 보완 파일을 재현한다. 디렉터리가 이미 있으면 파일을 보존하고 검증만 한다. XLSX 원본 200개는 Git에 포함되어 있다.

```bat
cd /d "C:\chungpamo\decision-supporter-mvp"
if not exist ".artifacts\ingestion-e2e-dataset" .\.venv\Scripts\python.exe -X utf8 -c "import runpy,sys; from pathlib import Path; out=Path('.artifacts/ingestion-e2e-dataset').resolve(); out.exists() and sys.exit('Output already exists'); fn=runpy.run_path('modules/planning_engine/synthetic/generate.py')['main']; fn.__globals__['OUT']=out; fn()"
.\.venv\Scripts\python.exe -X utf8 scripts\verify_midterm_corpus.py --support-dir .artifacts\ingestion-e2e-dataset
```

`Verified 200 original XLSX files at f874ddeb`와 `Verified 14 existing planning support files`가 표시돼야 한다. 보완 파일이 다른 경우 기존 폴더를 보관하고 검증된 파일 사본을 준비한다. Git의 `f874ddeb`를 찾지 못하는 얕은 클론에서는 `git fetch --unshallow origin`으로 이력을 받는다.

### 1. 원본 분류·AI DB 매칭·승인

1. Edge에서 서비스에 접속하고 **자료 넣기 → 문서 분류**를 연다. 이전 브라우저 작업이 표시되면 **새 작업에서 시작**으로 빈 작업을 열고 이후 모든 자료를 그 작업에서 다룬다.
2. 원본 폴더의 XLSX 200개를 한 번에 선택하고 **200개 분류하기**를 누른다. BOM·MPS·MRP·RCCP·CRP·MES·ERP·미분류에 각각 25개가 나타난다.
3. **매핑 진행하기**를 누른 후 **DB 매칭** 탭에서 진행이 끝날 때까지 기다린다. 원본 기준 검증에서는 전체 완료 377건, 사용자 확인 119건, 등록 미지원 94건이었다.
4. **사용자 확인 필요만**을 켜고, 왼쪽에서 파일과 표를 선택한다. 오른쪽에서 시트·표 범위, 원본 열과 값, 추천 필드와 보류 사유를 비교한다. 예를 들어 `BOM_2027-01.xlsx`의 `Component number`에 **구성품 코드**를 지정해 서버 재검증을 확인한다. 승인 개정이나 효력 근거가 부족한 표는 보류로 남긴다.
5. **매칭 완료 자료 등록·승인**을 누르고 확인 창에서 승인한다. CRP 부분 처리 8표의 유효 행을 포함한 원천 385배치·7,444행이 등록됐다. 원본만 올린 시점에는 승인 월수요가 0행이다.

### 2. 같은 작업에 보완 기준정보 등록·승인

**문서 분류**로 돌아가 아래 세 묶음을 순서대로 처리한다. 각 묶음을 파일 선택에서 추가하고 **N개 분류하기 → 매핑 진행하기 → 등록·승인 내역과 추가 자료**를 연다. 해당 CSV 행에서 **등록 → 승인**을 각각 눌러 `승인됨`을 확인한 뒤 다음 묶음으로 넘어간다.

| 순서 | `upload\`에서 선택할 CSV |
| --- | --- |
| 1 | `01_products.csv`, `02_materials.csv` |
| 2 | `03_bom.csv`, `04_inventory.csv`, `06_capacity_resources.csv` |
| 3 | `07_capacity_quantity_limits.csv`, `08_capacity_hours_budgets.csv`, `09_routing_steps.csv` |

`05_monthly_demand.csv`는 아래 변환 결과를 확인하는 정답 파일이다. 이 시연에서는 판매 원장 변환으로 월수요를 만든다.

### 3. 판매 원장 변환·월수요 승인

1. 같은 작업에서 **DB 매칭 → 등록·승인 내역과 추가 자료 → 판매 원장으로 월별 수요 만들기 → 열기**를 누른다.
2. **판매 원장 파일 (CSV/XLSX)** 에 `판매현황_2022.csv`부터 `판매현황_2026.csv`까지 5개를 선택한다.
3. 제시된 열 지정과 정책을 확인한 뒤 **위 열 지정과 변환 정책을 확인**에 체크하고 **변환 미리보기**를 누른다. 공식 자료는 원장 86,214행에서 오류 0행, 월수요 498행이 나온다. 취소 거래와 반품은 정상 수요와 구분된다.
4. **출처 설명**에 `CHUNGPAMO-2027 공식 합성 판매 원장 2022~2026`을 입력한다. **변환 이력 저장 · 배치 생성 → 배치 검토 → 월별 수요의 승인** 순서로 진행한다. 승인 후 수요예측에서 데이터를 읽을 수 있다.

### 4. 수요예측·생산계획·What-if

1. **수요 예측**에서 **언제까지의 자료로 예측할까요 (월말)** 를 `2026-12-31`, **몇 달을 예측할까요**를 `3`으로 설정하고 **예측 실행**을 누른다. 제품 9종의 3개월 예측 27행이 표시된다.
2. **이 예측으로 계획 세우기**를 누른다. 첫 달 `2027년 1월`과 **계획 기간 3개월**을 확인한다. **미리보기**로 기준형·안정형·비용절감형 3안을 보고 **계획 계산하기**로 기준 계획을 저장한다.
3. **조건 바꿔 다시 계산**에서 수요 배수 `×1.20`을 선택한다. **이 조건으로 다시 계산 → 바꾼 결과 저장 → 기록에서 보기**로 변경한 결과와 원래 계획을 확인한다. 엔진이 표시하는 실행 가능 여부와 부족량은 함께 검토한다.

### 5. 선택 시연 · 신규 BOM 등록과 별도 시뮬레이션

보완 기준정보를 승인하고 수요예측을 실행한 같은 작업에서 진행한다.

1. **DB 매칭 → 저장된 원천의 업무 정보 확인**에서 유형을 BOM으로 두고 **우리 시스템의 신규 BOM으로 등록 → 이 정책으로 BOM 표 모두 선택**을 누른다.
2. 시연용 **대상 조직 코드 `CHUNGPAMO`**, **대상 사업장 코드 `P1`**, **신규 적용 기준일 `2027-01-01`**을 입력한다. 단위 일치 기본값을 사용하고 활성화는 체크하지 않는다. **신규 등록 미리보기**에서 초안 2표와 예외 89표를 확인한다.
3. **시뮬레이션에서만 사용**을 열고 원본 BOM과 이 작업의 저장 수요예측을 선택한다. 가정을 확인하고 **BOM 시뮬레이션 계산 → 시뮬레이션 What-if 계산**을 실행한다. 가정·출처·결과는 JSON으로 내려받을 수 있다.
4. **확인 후 신규 BOM 초안 만들기**를 누르고 공통 정책을 확인한다. **등록·승인 내역과 추가 자료**에서 초안을 각각 명시 승인한다. 같은 제품의 두 대안은 비활성 BOM으로 저장된다. 기존 활성 BOM과 운영 계획 이력은 보존된다.

## 원본 200개 브라우저 검증

자동 검증은 선택 사항이다. 5절까지 준비한 **검증용 로컬 DB**에 연결된 서버를 사용한다. 스크립트는 새 브라우저 작업을 만든 뒤 실제 등록·승인과 계획 저장을 수행한다. **CMD 1 · 저장소 루트**에서 실행한다. 로컬 Microsoft Edge와 `npm.cmd --prefix frontend ci`가 필요하다.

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

스크린샷과 `result.json`은 `UPLOAD_E2E_SCREENSHOTS`에 저장된다. 원본만 검증하려면 `UPLOAD_E2E_SUPPORT_DIR`, `UPLOAD_E2E_FINAL_RELEASE`, `UPLOAD_E2E_SCHEMA_FIRST`를 CMD의 `set "변수명="`으로 지운다. 원본만 실행할 때 예측·계획 입력 부족은 예상 결과다.

엄밀한 행 단위 SQL 대조는 서버와 CMD 1이 같은 전용 `mapping_gold_e2e` DB에 연결된 경우에 실행한다. 이 검사는 루프백의 `5432`, `55433` 이외 포트를 요구한다. 5절의 기본 `chungpamo` 개발 DB에는 적용하지 않는다. 검증용 DB를 별도로 준비할 때 해당 DB에 `alembic upgrade head`를 적용한 뒤 위 브라우저 검증을 실행한다.

```bat
.\.venv\Scripts\python.exe scripts\verify_frozen_browser_rows.py contracts\examples\workbook_db_gold_f874ddeb.json.gz .artifacts\upload-workspace-captures\result.json .artifacts\workbook-sql-score.json --with-late-binding --with-support --with-schema-first
```

## 8. 자주 발생하는 오류

| 증상 | 확인과 해결 |
| --- | --- |
| `python`, `npm.cmd`, `docker`를 찾을 수 없음 | 설치 후 새 CMD를 열고 `where python`, `where node`, `where docker`로 PATH를 확인한다. Python이 Microsoft Store로 열리면 Python 설치 경로가 우선하도록 설정한다. |
| PyTorch 설치 실패 또는 `No matching distribution` | `.venv\Scripts\python.exe --version`으로 Python 3.11 x64를 확인하고 3절의 CPU 전용 인덱스 명령을 사용한다. |
| Docker Server가 안 보이거나 Linux 컨테이너가 아님 | Docker Desktop의 엔진이 준비된 뒤 `docker version`과 `docker info --format "{{.OSType}}"`을 다시 확인한다. WSL 상태는 `wsl --status`로 확인할 수 있다. |
| `55433` 또는 `8000/5173` 포트 충돌 | CMD에서 `netstat -ano`를 열어 해당 포트를 사용하는 PID와 프로그램을 확인한다. 본인의 이전 프로세스인 경우에만 종료한다. 백엔드 포트 변경 시 프론트엔드의 `VITE_API_URL`을 함께 바꾼다. 프론트엔드 포트 변경 시 백엔드 `CORS_ALLOW_ORIGINS`도 바꾼다. `55433`은 현재 Compose 파일에 고정돼 있다. |
| Health `503 degraded` 또는 인증 실패 | `docker compose ... ps db`와 `docker port`, `DATABASE_URL`의 호스트·포트·DB 이름·앱 역할을 비교한다. 기존 볼륨의 인증은 최초 초기화 당시의 값이다. 비밀번호에 특수문자가 있으면 URL 인코딩도 확인한다. |
| 등록 `501 PERSISTENCE_DISABLED` | 루트 `.env`를 `PERSISTENCE=postgres`로 설정하고 백엔드를 다시 시작한다. |
| DB 또는 표가 없거나 정식 초안이 `409`로 차단됨 | 해당 DB에서 `alembic current`를 확인한다. 대상·백업·브랜치를 확인하고 5절에 따라 해당 브랜치의 head까지 적용한다. 현재 main의 head는 `0013_external_scenarios`다. |
| 화면 로딩 실패·CORS 오류 | `http://127.0.0.1:5173`과 `http://localhost:5173`은 서로 다른 출처다. 주소창의 실제 출처와 `CORS_ALLOW_ORIGINS`가 정확히 일치해야 한다. |
| 모델을 사용할 수 없다는 백엔드 로그 | 모델 폴더의 절대 경로와 두 SHA-256, `torch==2.6.0+cpu` 및 매핑 패키지를 확인한다. 파일이나 설정을 고친 뒤 서버를 재시작한다. 필요하면 `AI_MAPPING_FUSION_ENABLED=false`로 설정해 기본 추천으로 기동할 수 있다. |
| 200개 파일 또는 보완 자료 지문 오류 | 7절의 `verify_midterm_corpus.py`를 사용한다. 원본 XLSX와 검증된 보완 자료를 확보한 상태에서 진행한다. |
| 수요예측 또는 계획 실행 버튼 비활성 | 같은 업로드 작업에서 판매 원장이 변환·승인됐는지 확인한다. 계획 전에 예측을 실행하고 BOM·재고·능력·라우팅의 승인 여부와 계획 기간을 확인한다. |
| Solar 응답 없음 | 선택 사항이다. 해당 기능을 쓸 경우 합성 원본 지문, 승인 키, 비용 원장 경로·한도를 확인한다. `.env`를 수정한 뒤 백엔드를 다시 시작한다. |

## 저장한 결과를 Excel·PDF로 출력하기

3절의 백엔드 의존성을 설치하고 서버를 실행한다. 기존 DB 0013에서 바로 사용할 수 있다. Windows에서는 기본 맑은 고딕을 사용한다. PDF 글꼴 오류가 표시되면 서버의 루트 `.env`에 `REPORT_KOREAN_FONT=C:/Windows/Fonts/malgun.ttf`처럼 읽기 가능한 한글 TrueType 경로를 지정하고 백엔드를 재시작한다.

1. 수요예측 또는 생산계획에서 저장 실행을 열고 **보고서 다운로드**를 누르면 기본 형식인 **PDF 요약보고서**가 저장된다. 전체 상세표를 인쇄할 때는 **PDF 상세보고서**, 정렬·필터·계산에 사용할 때는 **Excel · 전체 데이터**를 먼저 선택한다.
2. What-if는 변경안을 저장한 뒤, 외부 비교는 **저장한 비교 다시 보기**로 대상 결과를 연 뒤 다운로드한다.
3. **기록 → 종합보고서 만들기**에서 예측과 연결된 기준 계획을 고른다. 필요하면 저장 What-if와 외부 비교도 선택하고 **종합보고서 다운로드**를 누른다.
4. 파일 첫머리에서 기준일과 결재·실행 판정을 확인한다. 재고·단가 등이 없어 산출하지 못한 값은 상세표에서 확인한다. [화면과 검증 예시](docs/REPORT_EXPORT.md)
