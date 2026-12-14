# Pumsemdata — 건설공사 표준품셈 데이터

건설공사 표준품셈을 JSON으로 정리한 자료를 **이 저장소에서 직접 관리**하고,
**JS헬퍼 (JS Helper, 옛 이름 적산도우미)** 프로그램이 여기서 최신 자료를 받아 쓰도록 하는 저장소입니다.

## 자료 현황

| 항목 | 값 |
|---|---|
| 품셈 연도 | 2026 (국토교통부 공고, 2026년 적용분) |
| 항목 | 1,096개 (공통 321 · 토목 236 · 건축 162 · 기계설비 242 · 유지관리 135) |
| 표 | 2,329개 |
| 판 번호·검사값 | `manifest.json` |
| 판별 변경 내역 | `CHANGELOG.md` |

- 표준품셈 본문은 국토교통부가 공고하는 「건설공사 표준품셈」입니다(저작권법 제7조 제2호, 국가의 고시·공고).
- 최초 자료는 <https://gitlab.aigov.go.kr/archimin/pumsem> 의 `pyojunpumsem.json` 을 그대로 옮겨 왔습니다(2026-10-27).
- PDF에서 추출된 자료라 표 머리글(병합 셀)이 깨진 곳이 있습니다. 실제 적산에는 원본 공고와 대조해 사용하세요.

## 프로그램에서 쓰는 주소

JS헬퍼는 먼저 작은 `manifest.json` 을 읽고, 판 번호(`version`)·검사값(`sha256`)이 바뀌었을 때만 자료를 받습니다.
받은 자료는 검사값·항목 수가 manifest 와 같을 때만 사용합니다.

```
https://raw.githubusercontent.com/Ohgeez-hub/Pumsemdata/main/manifest.json
https://raw.githubusercontent.com/Ohgeez-hub/Pumsemdata/main/data/pyojunpumsem.json
```

## 자료 갱신 방법 (새 연도 품셈 반영, 오류 정정 모두 같음)

1. `data\pyojunpumsem.json` 을 새 파일로 덮어쓰거나 직접 고칩니다.
   (바꾸기 전에 `pyojunpumsem.json.bak` 처럼 사본을 남겨 두면 안전합니다. `.bak` 파일은 GitHub에 올라가지 않습니다.)
2. 폴더의 **`자료갱신.bat`** 을 두 번 클릭합니다. (Python 필요 — JS헬퍼 실행에 쓰는 것과 같음)
   - 형식 검사: 실패하면 아무것도 바꾸지 않고 이유를 보여 줍니다.
   - 판 번호: 오늘 날짜로 자동 부여 (같은 날 두 번째면 `2026.10.28.2`)
   - 변경 내역: GitHub에 올라가 있는 지난 판과 비교해 추가·삭제·변경 항목을 `CHANGELOG.md` 맨 위에 적습니다.
3. **GitHub Desktop** 에서 `CHANGELOG.md`·`manifest.json`·자료 변경을 확인하고
   Summary 에 내용(예: `2027년 품셈 반영`)을 적은 뒤 **Commit to main → Push origin**.

Push 하면 GitHub가 자동으로 형식·검사값을 다시 확인합니다(Actions 탭의 `품셈 자료 검사`).
`자료갱신.bat` 을 빼먹고 자료만 올리면 여기서 빨간 X 로 알려 주고, JS헬퍼도 검사값이 맞지 않는 자료는 받지 않습니다.

## 폴더 구성

```
data/pyojunpumsem.json           표준품셈 자료
data/noim/kosis_noim.json        노임단가 (KOSIS: 건설·엔지니어링·측량) — data/noim/README.md
data/g2b/*.csv                   조달청 공사원가 표준코드 (공공데이터포털) — data/g2b/README.md
data/npccs/*.csv                 조달청 표준공사코드 순수자원 노무·건설기계 (npccs 자료실, 매월) — data/npccs/README.md
data/notices/pumsem_notices.json 국토교통부 표준품셈 공고 목록 (이미 본 공고 — 새 공고 알림용)
manifest.json                    판 번호, 날짜, 출처, 파일 검사값(SHA-256)·항목 수, 배포 주소
CHANGELOG.md                     판별 변경 내역 (자료갱신.bat 이 작성)
자료갱신.bat                     검사 + 판 번호 + 변경 내역을 한 번에
tools/pumsem_check.py            검사 도구 (명령: --auto / --update / --diff)
tools/pdf_review.py              새 판 품셈 PDF ↔ JSON 검토 엑셀
tools/source_check.py            노임·조달청 코드 새 판 확인·내려받기
.github/workflows/validate.yml   Push 할 때마다 자동 형식 검사
.github/workflows/source_check.yml  매월 1일 09:00 노임·조달청 코드 확인 → 바뀌면 Pull Request
```

## 노임단가·조달청 코드·품셈 공고 자동 확인 (매월)

GitHub 가 매월 1일 오전 9시에 `tools/source_check.py` 를 돌립니다. PC 가 꺼져 있어도 됩니다.
- 노임단가(KOSIS)·노임코드(npccs·공공데이터포털)에 새 자료가 있으면 **Pull Request** 가 열리고 GitHub 앱·메일로 알림이 옵니다.
  내용을 보고 **Merge** 해야 반영됩니다.
- 국토교통부에 새 **표준품셈 공고**가 올라오면 **Issue** 로 알립니다(알림만). PDF 를 받아 PC 에서 검토 후 JSON 에 반영합니다.
- 새 자료·새 공고가 없으면 알림이 없습니다.
- 알림 받기: 저장소 위 **Watch → All Activity**, GitHub 앱 알림 켜기.
- 확인에 실패하면(인증키 없음, 사이트 변경 등) **Issue** 로 알립니다.
- 처음 한 번 설정: Settings → Secrets and variables → Actions 에 `KOSIS_API_KEY` 등록,
  Settings → Actions → General → 'Allow GitHub Actions to create and approve pull requests' 체크.
- 손으로 돌리기: Actions 탭 → `공개 자료 새 판 확인` → Run workflow.
- 노임·코드는 `manifest.json`(품셈 판 번호)과 따로 관리합니다. 자료갱신.bat 은 필요 없습니다.

## 주의

- 이 폴더는 Synology Drive 동기화 폴더 안에 있습니다. 같은 저장소를 **여러 PC에서 동시에** 고치면 `.git` 폴더가
  동기화 충돌로 꼬일 수 있으니, 다른 PC에서는 GitHub Desktop 으로 따로 Clone 해서 쓰세요.
