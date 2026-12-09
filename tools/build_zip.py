#!/usr/bin/env python3
"""배포용 zip 두 가지를 dist/에 만든다.

    python tools/build_zip.py

- school-hwpx-form.zip       기본판. 스킬 폴더를 그대로 담는다.
- school-hwpx-form-lite.zip  경량판. 내용과 기능은 같고, 파일이 200개가 넘는 engine/(python-hwpx)을
                             engine/python-hwpx.zip 하나로 묶어 전체 파일 수를 10개쯤으로 줄인 것이다.
                             스킬 업로드에 파일 수 제한(예: 50개)이 있는 곳에서 쓴다.

어느 쪽이든 풀면 school-hwpx-form/ 폴더 하나가 나온다(폴더 이름 = 스킬 이름). claude.ai·Gemini 앱의 스킬 업로드,
~/.claude/skills/ 나 ~/.agents/skills/ 에 복사해 쓰는 용도다. 같은 내용이면 늘 같은 zip이 나오게 만든다.
"""
import io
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
ENGINE_BUNDLE = "engine/python-hwpx.zip"  # scripts/hwpx_form.py의 ENGINE_BUNDLE과 같은 이름이어야 한다


def skill_files() -> list:
    """스킬 폴더의 파일들: [(zip 안 경로(폴더 이름 뺀 것), 실제 경로)], 이름순."""
    found = []
    for base, dirs, names in os.walk(SRC):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.startswith("."))
        for n in sorted(names):
            if n in SKIP_FILES or n.startswith(".") or n.endswith((".pyc", ".pyo")):
                continue
            path = os.path.join(base, n)
            found.append((os.path.relpath(path, SRC).replace(os.sep, "/"), path))
    return found


def add(z: zipfile.ZipFile, arc: str, data: bytes):
    info = zipfile.ZipInfo(arc, date_time=(2026, 1, 1, 0, 0, 0))
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = (0o755 if arc.endswith("hwpx_form.py") else 0o644) << 16
    z.writestr(info, data)


def read(path: str) -> bytes:
    with open(path, "rb") as f:
        return f.read()


def engine_bundle(files: list) -> bytes:
    """engine/ 안의 python-hwpx 파일들(hwpx/, *.dist-info/)을 묶은 zip. 풀면 engine/ 폴더와 같은 모양이 된다."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for rel, path in files:
            add(z, rel[len("engine/"):], read(path))
    return buf.getvalue()


def in_bundle(rel: str) -> bool:
    return rel.startswith("engine/") and rel != "engine/VENDOR.md"


def keep_beside_bundle(rel: str) -> bool:
    """경량판에서도 풀린 채로 두는 engine/ 파일: 출처 설명과 라이선스 전문(묶음 안에도 들어 있다)."""
    return rel == "engine/VENDOR.md" or (rel.startswith("engine/") and "/licenses/" in rel)


def build(out_dir: str) -> dict:
    """zip 두 개를 만들고 {"full": (경로, 파일 수), "lite": (경로, 파일 수)}를 돌려준다."""
    files = skill_files()
    if not any(rel == "SKILL.md" for rel, _ in files):
        sys.exit("SKILL.md가 없습니다.")
    os.makedirs(out_dir, exist_ok=True)
    made = {}

    full = os.path.join(out_dir, NAME + ".zip")
    with zipfile.ZipFile(full, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for rel, path in files:
            add(z, NAME + "/" + rel, read(path))
    made["full"] = (full, len(files))

    lite = os.path.join(out_dir, NAME + "-lite.zip")
    entries = [(rel, read(path)) for rel, path in files if not rel.startswith("engine/") or keep_beside_bundle(rel)]
    entries.append((ENGINE_BUNDLE, engine_bundle([f for f in files if in_bundle(f[0])])))
    with zipfile.ZipFile(lite, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for rel, data in sorted(entries):
            add(z, NAME + "/" + rel, data)
    made["lite"] = (lite, len(entries))
    return made


def main():
    for kind, (path, count) in build(os.path.join(ROOT, "dist")).items():
        print(f"{path}  ({count}개 파일, {os.path.getsize(path) / 1024:.0f} KB)")


if __name__ == "__main__":
    main()
