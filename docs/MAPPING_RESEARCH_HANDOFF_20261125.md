# 컬럼 매핑 연구 PC 인계

2026-11-25 (KST), 김대영. 연구는 과다 HOLD 재평가 결과에서 중단했다. 새 연구·학습 없이 연구 파일을 바탕화면 `chungpamo_handoff`에 폴더 구조로 복사했다. 파일별 경로·크기·SHA-256·복사 상태는 폴더의 `COPY_STATUS.csv`가 기준이다.

## 현재 Git 상태와 이관 범위

- 로컬 `main` `d62bd84e01728d2864028f1dfd0f41be2ceb249f`. 읽기 fetch 후 원격 `27f605d3676a4cf8de5f645dac30d7836a744938`, 로컬보다 1커밋 앞서 있다. 공통 진행 문서 두 개에 양쪽 변경이 있어 Git 병합과 스테이징은 보류했다. Commit·Push는 별도 승인 대기다.
- `git_candidates/`에는 미커밋 매핑 연구 스크립트·테스트·보고서와 본 인계서를 보관한다. `git_candidates.txt`는 경로 목록이다. `shared_docs_review/`에는 `PROJECT_PROGRESS.md`와 `DEVELOPMENT_CHANGELOG.md`의 작업본을 보관한다. 공통 문서는 최신 원격을 기준으로 **매핑 관련 항목을 선택 병합**한다. 독립 브라우저 작업과 브리핑 파일은 연구 이관 목록에서 제외했다.
- `research_files/` 경로에는 Git에서 제외된 연구 파일을 저장소 루트에 상대 경로로 보관한다. 다른 PC에 같은 경로의 파일이 있으면 SHA가 일치하는지 확인하고 차이가 있는 파일은 보존한다. 비용 원장은 특히 덮어쓰기·초기화·예약 해제를 금지한다.

## 오늘 연구 기록

| 연구 | 보고서 | `.artifacts/mapping-research/` 경로 |
|---|---|---|
| 과다 HOLD 후보 복구·후속 | [초기 실험](MAPPING_HOLD_RECALL_RESEARCH_20261125.md) · [후속](MAPPING_HOLD_RECALL_FOLLOWUP_20261125.md) | `hold-recall/`, `hold-recall-followup/` |
| 일반화·공개 자료·신뢰도 | [검증](MAPPING_GENERALIZATION_RELIABILITY_20261125.md) · [전이 개선](MAPPING_TRANSFER_IMPROVEMENT_20261125.md) | `generalization/`, `generalization-improvement/` |
| 분류·랭킹·Cross-Encoder·E5·Qwen 학습과 BOM 보강 | [학습](MAPPING_MODEL_TRAINING_20261125.md) | `model-training/`, `bom-ranking/` |
| 이훤 XLSX 200개와 컬럼 정답 | [원본 전수](MAPPING_CLASSIFIER_CORPUS_20261125.md) | `classifier-corpus/` |
| 직접 추천 및 과다 HOLD 재평가 | [최신 기준](MAPPING_HOLD_REDEFINITION_20261125.md) | `hold-redefinition/` |

## 필수 산출물과 복원

- 현재 결합 기준선과 연구 자료는 `classifier-corpus/{original-catalog.json,new-seed-catalog.json,manifest.json,scored.joblib}` 및 동일 경로의 학습 모델에 의존한다. 이훤 원본 XLSX 200개와 `labels.json`, `make_samples.py`는 Git의 `modules/file_classifier/samples/`에서 가져온다.
- `hold-redefinition/`의 `validation-panel.json`, `validation-workbooks/`, `validation-features.joblib`, `fixed-policy.json`, `transfer-policy.json`, `hgb-compact.joblib`, `transfer-results.json`, `holds-audit.json`이 최우선 복원 대상이다. A 패널과 원본·A 결과, 학습 모델·신경망 가중치도 같은 폴더에 있다. B 데이터 논리 SHA `6026300fbe5e4325467d6924ac19490ade9528637934e39f8d1be854be2e3b1a`, 합의 정책 논리 SHA `74930eb7c436df4d753018fe6c4a8d2ab431829405f19ce9371da1f8747a5dff`다.
- 로컬 공용 비용 원장 `upstage/billing.jsonl`의 SHA-256은 `447e500d6e5eb90b12e72d90dbde28fed477f0960b16288010d621a3dd975ad9`다. Phase 9의 로컬 `phase9/` 디렉터리는 없었다. `selection-plan.json`, `data-manifest.json`, `local-selection.json`, `selection.json`, `risk.json`, `holdout.json`은 기존 PC의 원본을 확보해야 한다. 과거 계획 승인 SHA `3d3b72941df49ce72e13e545143c92801004c78050d4ec934d2c041e9f2525f3`는 과거 원장에 묶여 있다. 현재 사본과 다른 PC의 원장을 대조하기 전 Phase 9 재개 근거로 쓰지 않는다. [Phase 9 원본 기록](MAPPING_SOLAR_ADVANCED_OPTIMIZATION_20261124.md)
- `environment/`의 Python 버전·패키지 목록과 `RESTORE.md`를 참조한다. 기존 환경은 Windows x64 CPython 3.11.9, CPU Torch 2.6.0+cpu, Transformers 4.51.3, ONNX Runtime 1.32.0, LightGBM 4.7.0, CatBoost 1.2.10, sklearn 1.9.1이다. venv, `node_modules`, 설치된 라이브러리 디렉터리와 재다운로드 가능한 공개 체크포인트·런타임은 복사 범위에서 제외했다. 저장소의 기존 패키지 잠금과 모델 출처를 따라 준비한다.

## 재개 우선순위

문서 종류·표 범위·스키마를 고정한다. 최종 후보 정책 `typed-agreement-top3`은 미사용 B 14양식의 직접 75열에서 과다 HOLD 74→54, 정확 추천 0→20, 신규 오추천 0, 기존 오추천 1, 정상 HOLD 13을 기록했다. 추천 정밀도는 20/21(95.24%)였다. 운영 적용과 자동 선택은 보류 상태다.

1. B의 남은 과다 HOLD 54열을 먼저 분석한다. 정답이 검토 목록에 있는 49열의 복구 점수·업무 근거를 추적하고, 나머지 5열은 원시 상위 후보에서 검토 목록으로 넘어갈 때 정답이 빠진 지점을 추적한다.
2. 완제품 코드 `완성품 물류코드`를 `component_id`로 추천한 기존 오류를 함께 확인한다. 기존 정답과 정상 HOLD 보존, 비매핑·변환 직접 추천 방지를 같은 비교표에서 검증한다.
3. B를 정책 개선에 사용하면 개발·회귀용으로 전환하고 새 양식군을 고정한다. 단일 직접 추천과 검토용 후보는 별도 집계한다. 문서 분류·표 탐지·운영 승인 경로는 이번 연구 범위 밖이다.

인계 단계에서는 신규 모델 학습, 외부 AI 호출, Docker, PostgreSQL, Phase 9 실행을 수행하지 않았다.
