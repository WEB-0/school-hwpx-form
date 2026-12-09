# school-hwpx-form — 학교 한글 양식, 모양은 그대로 두고 내용만 바꾸기

[![test](https://github.com/WEB-0/school-hwpx-form/actions/workflows/test.yml/badge.svg)](https://github.com/WEB-0/school-hwpx-form/actions/workflows/test.yml)

학교에서 쓰는 한글 양식(가정통신문, 공문, 평가계획서, 신청서, 계획서, 상장 등)을 AI에게 주면
**표·칸 크기·글꼴·글자색·누름틀·머리말·그림은 그대로 두고 글자만** 바꿔서 새 `.hwpx` 파일로 돌려주는 에이전트 스킬입니다.

![원본 양식과 결과 비교](examples/images/notice_before_after.png)

<sub>위 파일은 [examples/](examples/)에 들어 있습니다. 그림은 한글 프로그램 화면이 아니라 미리보기용으로 그린 것입니다.</sub>

- **양식을 새로 만들지 않습니다.** 받은 파일에서 글자만 골라 바꾸므로 표와 서식이 그대로 남습니다.
- **바꾼 뒤 스스로 점검합니다.** 표·그림·누름틀 수가 원본과 같은지, 어디가 바뀌었는지, 채우지 않은 자리(`○○○`, 빈 누름틀)나
  작년 날짜·시간·금액이 그대로 남지 않았는지, 칸이 넘치지 않는지 확인하고 결과를 알려 줍니다.
- **모르는 값은 지어내지 않습니다.** 날짜·장소·금액·이름처럼 알려 주지 않은 값은 비워 두고 되묻습니다.
- `.hwpx`는 바로, `.hwp`는 `.hwpx`로 바꿔서 작업합니다. 원본 파일은 건드리지 않습니다.
- 인터넷 없이 Python과 `lxml`만으로 동작합니다. Claude, ChatGPT, Codex, Gemini 등 스킬을 읽는 AI 도구에서 쓸 수 있습니다.

## 받기

| 내려받기 | 파일 수 | 이런 때 |
|---|---|---|
| **[school-hwpx-form.zip](https://github.com/WEB-0/school-hwpx-form/releases/latest/download/school-hwpx-form.zip)** (기본판) | 217개 | 대부분의 경우 |
| **[school-hwpx-form-lite.zip](https://github.com/WEB-0/school-hwpx-form/releases/latest/download/school-hwpx-form-lite.zip)** (경량판) | 10개 | 스킬을 올릴 때 "ZIP 파일 수 50개 초과"처럼 **파일 수 제한**에 걸리는 곳 |

- 어느 쪽이든 압축을 풀면 `school-hwpx-form/` 폴더 하나가 나옵니다. 스킬 업로드에는 zip 파일을 그대로 씁니다.
- 두 파일의 기능과 내용은 같습니다. 경량판은 파일 200여 개인 엔진(python-hwpx)을 `engine/python-hwpx.zip` 하나로 묶은 것이고,
  도구가 필요할 때 임시 폴더에 풀어 쓰고 끝나면 지웁니다.

## 설치

아래는 2026년 12월에 각 서비스의 공식 안내를 보고 정리한 것입니다. 메뉴 이름과 요금제 조건은 자주 바뀌니,
다르면 그 서비스의 "스킬(Skills)" 메뉴를 찾으세요. 올릴 때 파일 수 제한 오류가 나오면 **경량판** zip을 올리세요.

| 쓰는 곳 | 설치 방법 |
|---|---|
| **Claude 앱·웹**(claude.ai) | ① 설정 → 기능(Capabilities)에서 **코드 실행 및 파일 생성**을 켭니다. ② 사용자 지정(Customize) → 스킬(Skills) → **+** → 스킬 업로드에서 zip을 그대로 올립니다. 팀·기업 요금제는 관리자가 스킬을 허용해야 할 수 있습니다. |
| **Claude Code** | 플러그인으로 설치: `/plugin marketplace add WEB-0/school-hwpx-form` 다음에 `/plugin install school-hwpx-form@school-skills`. 또는 zip을 풀어 `~/.claude/skills/school-hwpx-form/`에 둡니다(한 프로젝트에서만 쓰려면 그 프로젝트의 `.claude/skills/`). |
| **ChatGPT** | 스킬 메뉴(Plugins → Skills → Add → Upload from your computer)에 zip을 올립니다. 공식 안내로는 Business·Enterprise·Edu 계정에서 쓸 수 있고, 스킬에 든 스크립트는 일반 채팅이 아니라 **Work**(또는 Codex)에서 실행됩니다. 학교(Edu) 계정은 관리자가 켜야 할 수 있습니다. |
| **Codex** | zip을 풀어 `~/.agents/skills/school-hwpx-form/`에 둡니다(한 저장소에서만 쓰려면 `.agents/skills/`). |
| **Gemini 앱** | 사용자 지정(Customize) → Skills → Create → Upload에 zip을 올립니다. |
| **Gemini CLI·Antigravity** | `gemini skills install https://github.com/WEB-0/school-hwpx-form.git --path skills/school-hwpx-form`, 또는 zip을 풀어 `~/.agents/skills/school-hwpx-form/`에 둡니다. |
| **GitHub Copilot, Cursor 등** | Agent Skills를 읽는 도구는 대부분 `.agents/skills/school-hwpx-form/`(프로젝트) 폴더를 읽습니다. zip을 풀어 그곳에 둡니다. |
| 스킬 기능이 없는 AI | 코드를 실행할 수 있는 AI라면 `SKILL.md` 내용을 지침으로 붙여 넣고, `scripts/hwpx_form.py`와 양식 파일을 함께 올립니다. |

**필요한 것**: Python 3.8 이상과 `lxml`. `.hwp` 변환과 결과 열기 시험은 Python 3.10 이상에서 됩니다.
AI 서비스의 코드 실행 환경에는 대개 들어 있습니다. 내 컴퓨터에서 쓰는데 없다고 나오면 `pip install lxml`을 한 번 실행하세요.

설치 확인(내 컴퓨터에서 쓸 때):

```bash
python3 school-hwpx-form/scripts/hwpx_form.py -h
```

## 선생님 사용법

1. **양식 파일을 올립니다.** `.hwpx`가 가장 좋습니다(한글에서 *다른 이름으로 저장 → 파일 형식: HWPX*). `.hwp`도 됩니다.
2. **바꿀 내용을 알려 줍니다.** 날짜·장소·금액·인원처럼 정확해야 하는 값은 직접 적어 주세요.
3. **결과 파일을 받아 한글에서 열어 확인합니다.** 줄바꿈과 쪽 나눔은 한글 프로그램이 최종 결정하므로, 제출 전에 꼭 한 번 열어 보세요.

### 이렇게 말해 보세요

- "작년 현장체험학습 가정통신문이야. 2026학년도 2학년, 5월 20일(수), 서대문자연사박물관, 참가비 12,000원으로 바꿔 줘. 작년 장소 이름은 남지 않게 해 줘."
- "평가계획서 양식이야. 파란 글씨는 우리 과목(2학년 음악)에 맞게 고치고, 빨간 글씨는 지워 줘. 담당교사는 김하늘, 이바다."
- "이 공문 양식으로 '학생 안전교육 실적 제출 안내' 공문을 써 줘. 수신은 각 초등학교장, 제출 기한은 7월 10일 18시."
- "연수 계획서 일정표에 아래 8개 일정을 넣어 줘. 칸이 모자라면 행을 늘리고, 남는 빈 행은 지워 줘."
- "신청서 맨 아래 '작성 요령' 상자는 지워 줘."
- "이 상장 양식으로 아래 명단 12명 것을 만들어 줘. 한 번에 인쇄할 수 있게 한 파일로도 묶어 줘." (명단은 붙여 넣거나 CSV로)

### 잘 되는 일 / 안 되는 일

| 잘 되는 일 | 안 되는 일(한글에서 직접 하세요) |
|---|---|
| 글자 바꾸기·채우기, 문단 추가·삭제 | 글꼴·글자 크기·칸 크기 바꾸기 |
| 표 칸 채우기, 명단 행 늘리기·지우기 | 새 표·그림·도형 넣기, 칸 합치기·나누기 |
| 필요 없는 표(작성 요령 상자 등) 통째로 지우기 | 그림·각주가 든 행이나 표 지우기 |
| 빨강·파랑 안내 글씨 지우기, 채운 글자만 검정으로 바꾸기 | 암호가 걸린 문서, 배포용 문서, HWP 3.0 같은 아주 옛 파일 |
| 머리말·꼬리말·누름틀 안 글자 바꾸기(누름틀은 그대로 남음) | `.hwp`로 저장(결과는 `.hwpx`이며, 한글에서 열어 `.hwp`로 저장하면 됩니다) |
| 명단대로 상장·통지문 여러 장 만들기, 인쇄용 합본 | 자동 문단 번호·각주가 있는 양식의 합본(개인별 파일로 나옵니다) |

### AI가 보여 주는 점검 결과

```
✓ 구조: 표·그림·머리말·누름틀 등 서식 요소 그대로
✓ 짜임새: 표 격자·모양 번호·누름틀 짝 이상 없음
✓ 열기 시험: python-hwpx로 정상 열림 · 규격 검사에서 새 오류 없음
• 바뀐 곳 11군데:
  p5: '1. 일시: 2025. 5. 14.(수) 09:00 ~ 15:00' → '1. 일시: 2026. 5. 20.(수) 09:00 ~ 15:30'
  p11: …표시하여 【2025. → 2026.】 5. 【7.(수)까지 → 12.(화)까지】 담임교사에게 …  (전체 61자)
  …
• 원본 값 그대로인 날짜·시간·금액 1곳(이번 내용과 맞는지 확인): p5 '09:00'
✓ 남은 자리표시({{ }}, ○○, OO, XX, 몇, 빈 누름틀 등) 없음
✓ 금지어 3개 모두 없음 · 필수어 1개 모두 있음
△ 쪽수: 구역1 내용이 약 16pt(본문 약 1줄) 늘었습니다. … 쪽수를 지켜야 하면 한글에서 확인하세요.
결론: 문제없음 (△ 1건은 오류가 아니라, 사용자에게 알리고 확인받을 것입니다)
```

`✓`는 통과, `△`는 AI가 선생님께 알리고 확인받을 점, `✗`는 고쳐야 할 점입니다. `✗ 구조`나 `✗ 짜임새`가 나온 파일은 AI가 건네지 않고 다시 만듭니다.
전체 예는 [examples/가정통신문_점검결과.txt](examples/가정통신문_점검결과.txt)에 있습니다.
이 점검은 파일 구조를 기계적으로 확인하는 것이고, **화면에 보이는 모양의 최종 확인은 한글 프로그램에서** 해야 합니다.

### 개인정보 주의

학생 이름·연락처·건강 정보 등이 든 문서를 외부 AI 서비스에 올리기 전에 **학교·교육청의 개인정보 지침**을 확인하세요.
권장 방법: 양식과 개인정보가 없는 내용만 AI로 만들고, 학생 정보는 한글에서 직접 넣습니다.
이 스킬의 도구 자체는 인터넷에 접속하지 않으며, 파일을 다른 곳으로 보내지 않습니다.

## 연수 강사용 메모

- **시연(10분)**: [examples/](examples/)의 작년 가정통신문을 올해 것으로 바꿉니다. 결과를 한글에서 열어 원본과 나란히 보여 주고,
  AI가 보여 주는 점검 결과(바뀐 곳 목록, 남은 작년 날짜)를 함께 읽어 봅니다.
- **실습**: 각자 학교 양식을 하나씩 가져와 바꿔 봅니다. 개인정보가 든 파일은 쓰지 않도록 미리 안내합니다.
- **상장 실습**: `examples/상장_양식.hwpx`와 `상장_명단.csv`로 여러 장을 한 번에 만들어 봅니다.
- 학교 표기 방식에 맞추려면 `references/school-writing.md`(날짜·항목 기호 등 표기 요령)를 학교 지침대로 고쳐 쓰면 됩니다.

## 명령줄에서 직접 쓰기

AI 없이도 도구만 쓸 수 있습니다. `S`는 `scripts/hwpx_form.py`의 경로입니다.

```bash
python3 S slots 양식.hwpx
```

```bash
python3 S slots 양식.hwpx --color 빨강
```

```bash
python3 S fill 양식.hwpx values.json -o 결과.hwpx --forbid 2025 --require 2026
```

```bash
python3 S check 양식.hwpx 결과.hwpx
```

```bash
python3 S many 상장양식.hwpx values.json 명단.csv -o 결과폴더 --merge 합본.hwpx
```

`.hwp`는 `python3 S convert 양식.hwp -o 양식.hwpx`로 먼저 바꿉니다.
값 파일(JSON) 쓰는 법은 [SKILL.md](skills/school-hwpx-form/SKILL.md)와 [작업 예시](skills/school-hwpx-form/references/examples.md)에 있습니다.

## 저장소 구성(고쳐 쓰려는 분께)

```
skills/school-hwpx-form/      배포되는 스킬(zip에 들어가는 것은 이 폴더뿐. 경량판은 engine/만 파일 하나로 묶는다)
├── SKILL.md                  AI가 읽는 작업 지침
├── scripts/hwpx_form.py      양식 분석·채우기·점검 도구(파일 하나)
├── references/               표기 요령, 작업 예시
├── engine/                   python-hwpx(Apache-2.0)를 고치지 않고 넣은 것
└── LICENSE, NOTICE
examples/                     직접 만든 연습용 양식과 결과
tests/                        자동 시험과 시험용 양식(직접 만든 것)
tools/                        zip 만들기, 엔진 갱신, 저장소 주소 바꾸기
.claude-plugin/               Claude Code 플러그인·마켓플레이스 설정
.github/workflows/            시험(test)과 릴리스(release)
```

```bash
python -m unittest discover -s tests -v
```

```bash
python tools/build_zip.py
```

- 시험 129개가 명령 다섯 가지, 까다로운 양식(누름틀, 칸 안의 표, 쪽 나누기, 링크), 잘못된 입력, 일부러 망가뜨린 파일을
  점검이 잡아내는지를 확인합니다. Python 3.10 미만에서는 엔진이 필요한 시험 4개를 건너뜁니다.
- `python tools/build_zip.py`는 `dist/`에 기본판과 경량판 zip을 함께 만듭니다.
- 릴리스는 GitHub의 Actions 탭 → release → **Run workflow**에서 태그 이름(`v1.1.0`)을 적어 실행하면 만들어집니다.
  `v1.1.0` 같은 태그를 직접 올려도 됩니다. 어느 쪽이든 시험을 돌린 뒤 zip 두 개를 붙인 릴리스가 생깁니다.
- python-hwpx를 새 버전으로 바꾸려면 `python tools/update_engine.py 7.4.0`처럼 실행한 뒤 시험을 다시 돌립니다.
- 저장소를 복사(fork)해 쓰려면 `python tools/set_repo.py 내깃허브아이디`로 문서와 설정의 주소를 한 번에 바꿉니다.

## 확인한 범위와 한계

- 자동 시험은 직접 만든 양식으로 합니다. 개발 중에는 공개된 학교·기관 양식 여러 종으로도 확인했지만, 재배포할 수 없어 저장소에는 넣지 않았습니다.
- 결과 파일은 python-hwpx의 열기·규격 검사로 확인합니다. **한글 프로그램을 자동으로 실행해 보는 시험은 없습니다.**
  실제 업무에 쓰기 전에 학교 양식 몇 개로 결과를 한글에서 열어 확인해 보세요.
- 스킬의 동작은 Claude(Claude Code)에서 확인했습니다. Claude 앱·ChatGPT·Gemini 등은 각 서비스의 공식 안내에 맞춰 형식을 갖췄지만,
  서비스마다 코드 실행 환경이 달라 처음 쓸 때 한 번 확인이 필요합니다.
- 한글 프로그램은 파일을 열 때 줄바꿈과 쪽 나눔을 다시 계산합니다. 글이 늘어나면 쪽이 넘어갈 수 있고, 도구는 이를 어림해 경고만 합니다.
- 구역(쪽 설정이 다른 부분)이 여러 개인 양식, 다단, 글상자 안의 글도 바꿀 수 있지만, 합본(`--merge`)은 구역이 하나인 양식만 됩니다.
- 문제가 생기면 원본 양식(개인정보를 지운 것)과 점검 결과를 붙여 [이슈](https://github.com/WEB-0/school-hwpx-form/issues)로 알려 주세요.

## 출처와 라이선스

- `.hwp` 변환과 결과 파일의 열기·규격 검사에는 **[airmang/python-hwpx](https://github.com/airmang/python-hwpx)**(Apache-2.0)를
  고치지 않고 `engine/`에 넣어 씁니다. 한글 파일 형식과 프로그램 동작에 관한 이 프로젝트의 문서도 참고했습니다.
- "양식을 분석하고, 내용만 바꾸고, 원본과 비교해 점검한다"는 작업 흐름은 **[Canine89/hwpxskill](https://github.com/Canine89/hwpxskill)**에서
  아이디어를 얻었습니다. 그 프로젝트의 코드는 들어 있지 않습니다.
- 라이선스: 이 저장소의 코드와 문서는 [MIT](LICENSE), `engine/`은 Apache-2.0입니다. 자세한 고지는 [NOTICE](NOTICE)에 있습니다.
- "한글", "HWP", "HWPX"는 (주)한글과컴퓨터의 상표이거나 그 회사가 정한 문서 형식의 이름입니다. 이 프로젝트는 한글과컴퓨터와 관계없는 비공식 도구입니다.
