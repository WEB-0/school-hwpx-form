#!/usr/bin/env python3
"""문서와 플러그인 설정에 적힌 저장소 주소를 내 주소로 바꾼다(복사(fork)해 쓸 때 한 번).

    python tools/set_repo.py 내깃허브아이디                  # → 내깃허브아이디/school-hwpx-form
    python tools/set_repo.py 내깃허브아이디/저장소이름 "표시할 이름"

지금 적혀 있는 주소는 .claude-plugin/plugin.json에서 읽으므로, 여러 번 돌려도 된다.
"""
import os
import re
import sys

for _stream in (sys.stdout, sys.stderr):  # 한글을 못 찍는 화면(영어 윈도우 등)에서도 안내가 깨지지 않게
    try:
        _stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    except (AttributeError, ValueError):
        pass

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FILES = ("README.md", "CHANGELOG.md", ".claude-plugin/plugin.json", ".claude-plugin/marketplace.json")
NAME_RE = re.compile(r'("(?:author|owner)": \{"name": ")[^"]*(")')


def read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


def main():
    if len(sys.argv) not in (2, 3) or not re.fullmatch(r"[A-Za-z0-9-]+(/[A-Za-z0-9._-]+)?", sys.argv[1]):
        sys.exit(__doc__)
    owner, _, repo = sys.argv[1].partition("/")
    repo = repo or "school-hwpx-form"
    shown = sys.argv[2] if len(sys.argv) == 3 else owner
    if '"' in shown or "\\" in shown or "\n" in shown:
        sys.exit("표시할 이름에는 따옴표·역빗금·줄바꿈을 쓸 수 없습니다.")
    now = re.search(r'"repository": "https://github\.com/([^"/]+/[^"/]+)"', read(".claude-plugin/plugin.json"))
    if not now:
        sys.exit(".claude-plugin/plugin.json에서 지금의 저장소 주소를 찾지 못했습니다.")
    for rel in FILES:
        text = read(rel)
        new = text.replace(now.group(1), f"{owner}/{repo}")
        if rel.endswith(".json"):
            new = NAME_RE.sub(lambda m: m.group(1) + shown + m.group(2), new)
        if new != text:
            with open(os.path.join(ROOT, rel), "w", encoding="utf-8", newline="\n") as f:
                f.write(new)
            print("고침:", rel)
    print(f"저장소 주소를 {owner}/{repo} 로 맞췄습니다.")


if __name__ == "__main__":
    main()
