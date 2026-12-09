#!/usr/bin/env python3
"""배포용 zip(dist/school-hwpx-form.zip)을 만든다.

    python tools/build_zip.py

zip을 풀면 school-hwpx-form/ 폴더 하나가 나온다(폴더 이름 = 스킬 이름). claude.ai·Gemini 앱의 스킬 업로드,
~/.claude/skills/ 나 ~/.agents/skills/ 에 복사해 쓰는 용도다. 같은 내용이면 늘 같은 zip이 나오게 만든다.
"""
import os
import sys
import zipfile

for _stream in (sys.stdout, sys.stderr):  # 한글을 못 찍는 화면(영어 윈도우 등)에서도 안내가 깨지지 않게
    try:
        _stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    except (AttributeError, ValueError):
        pass

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NAME = "school-hwpx-form"
SRC = os.path.join(ROOT, "skills", NAME)
SKIP_DIRS = {"__pycache__"}
SKIP_FILES = {".DS_Store", "Thumbs.db"}


def main():
    out_dir = os.path.join(ROOT, "dist")
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, NAME + ".zip")
    files = []
    for base, dirs, names in os.walk(SRC):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.startswith("."))
        for n in sorted(names):
            if n in SKIP_FILES or n.startswith(".") or n.endswith((".pyc", ".pyo")):
                continue
            files.append(os.path.join(base, n))
    if not os.path.exists(os.path.join(SRC, "SKILL.md")):
        sys.exit("SKILL.md가 없습니다.")
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for path in files:
            arc = NAME + "/" + os.path.relpath(path, SRC).replace(os.sep, "/")
            info = zipfile.ZipInfo(arc, date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (0o755 if arc.endswith("hwpx_form.py") else 0o644) << 16
            with open(path, "rb") as f:
                z.writestr(info, f.read())
    print(f"{out}  ({len(files)}개 파일, {os.path.getsize(out) / 1024:.0f} KB)")


if __name__ == "__main__":
    main()
