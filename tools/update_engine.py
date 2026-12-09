#!/usr/bin/env python3
"""스킬에 함께 넣는 python-hwpx(engine/)를 PyPI의 공식 wheel로 바꾼다.

    python tools/update_engine.py 7.3.0

하는 일: pip로 wheel을 받아 해시를 적고, 안의 hwpx/와 라이선스 파일을 engine/에 풀고, VENDOR.md·NOTICE의
버전을 고친다. 인터넷이 필요하다(개발자용 도구이며 스킬 자체는 인터넷을 쓰지 않는다).
바꾼 뒤에는 반드시 `python -m unittest discover -s tests`를 돌린다.
"""
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

for _stream in (sys.stdout, sys.stderr):  # 한글을 못 찍는 화면(영어 윈도우 등)에서도 안내가 깨지지 않게
    try:
        _stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    except (AttributeError, ValueError):
        pass

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILL = os.path.join(ROOT, "skills", "school-hwpx-form")
ENGINE = os.path.join(SKILL, "engine")
KEEP_INFO = ("METADATA", "licenses/")


def main():
    if len(sys.argv) != 2 or not re.fullmatch(r"\d+\.\d+\.\d+", sys.argv[1]):
        sys.exit("사용법: python tools/update_engine.py <버전>   예: 7.3.0")
    version = sys.argv[1]
    tmp = tempfile.mkdtemp(prefix="hwpx_wheel_")
    try:
        subprocess.check_call([sys.executable, "-m", "pip", "download", f"python-hwpx=={version}", "--no-deps",
                               "--only-binary=:all:", "-d", tmp])
        wheels = [f for f in os.listdir(tmp) if f.endswith(".whl")]
        if len(wheels) != 1:
            sys.exit(f"wheel을 하나만 받아야 하는데 {wheels} 입니다.")
        wheel = os.path.join(tmp, wheels[0])
        with open(wheel, "rb") as f:
            digest = hashlib.sha256(f.read()).hexdigest()
        info = f"python_hwpx-{version}.dist-info"
        old_versions = [d[len("python_hwpx-"):-len(".dist-info")] for d in os.listdir(ENGINE)
                        if d.startswith("python_hwpx-") and d.endswith(".dist-info")]
        for name in os.listdir(ENGINE):
            if name == "hwpx" or name.endswith(".dist-info"):
                shutil.rmtree(os.path.join(ENGINE, name))
        with zipfile.ZipFile(wheel) as z:
            for member in z.namelist():
                top = member.split("/", 1)[0]
                rest = member.split("/", 1)[1] if "/" in member else ""
                if top == "hwpx" or (top == info and rest.startswith(KEEP_INFO)):
                    target = os.path.normpath(os.path.join(ENGINE, member))
                    if not target.startswith(ENGINE + os.sep):
                        sys.exit(f"수상한 경로: {member}")
                    if member.endswith("/"):
                        continue
                    os.makedirs(os.path.dirname(target), exist_ok=True)
                    with open(target, "wb") as out:
                        out.write(z.read(member))
        for path in (os.path.join(ENGINE, "VENDOR.md"), os.path.join(SKILL, "NOTICE"), os.path.join(ROOT, "NOTICE")):
            with open(path, encoding="utf-8") as f:
                text = f.read()
            for old in old_versions:
                text = text.replace(old, version)
            text = re.sub(r"(wheel sha256 \| `)[0-9a-f]{64}(`)", lambda m: m.group(1) + digest + m.group(2), text)
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
        print(f"python-hwpx {version} 을(를) 넣었습니다. sha256={digest}")
        print("이제 시험을 돌리세요:  python -m unittest discover -s tests")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
