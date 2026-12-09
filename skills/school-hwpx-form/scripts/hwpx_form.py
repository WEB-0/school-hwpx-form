#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""hwpx_form.py — 한글 양식(HWPX)의 모양은 그대로 두고 글자만 바꾸는 도구.

명령
  convert <입력.hwp|hwpx> [-o 결과.hwpx]   .hwp를 .hwpx로 바꾼다(원본은 그대로 둔다)
  slots   <양식.hwpx> [-o slots.json] [--find 단어] [--only t0.] [--color 빨강] [--full] [--all]
          고칠 수 있는 자리(문단·표 칸)를 번호와 함께 보여 준다
  fill    <양식.hwpx> <값.json> -o <결과.hwpx> [--forbid 단어 ...] [--require 단어 ...]
          값.json대로 글자만 바꿔 새 파일로 저장하고, 바로 점검 결과를 보여 준다
  check   <양식.hwpx> <결과.hwpx> [--forbid 단어 ...] [--require 단어 ...] [--values 값.json]
          원본과 결과를 비교해 바뀐 곳, 남은 자리표시, 짜임새 이상, 칸 넘침, 쪽수 위험을 알려 준다
  many    <양식.hwpx> <값.json> <명단.csv|json> -o <폴더> [--name "{반}_{이름}"] [--merge 합본.hwpx]
          명단의 한 줄마다 결과 파일을 하나씩 만든다(상장·통지문). 값 안의 {열이름}이 그 줄의 내용으로 바뀐다

값.json 모양
  {
    "add_rows": {"t2": {"after": 3, "count": 2}},       # 표 t2의 r3 행을 본뜬 빈 행을 그 아래에 2개
    "del_rows": {"t2": [7, 8]},                          # 표 t2의 r7, r8 행 삭제
    "replace":  {"{{학교명}}": "한빛초등학교", "2025. 4. 28.": "2026. 3. 3."},
    "set":      {"p5": "새 문단 내용", "t0.r1.c1": "김하늘", "p9": null},
    "black":    ["p5", "t1"],                             # 그 자리(표 번호면 표 전체)의 색 글씨를 검정·바른 글씨로
    "black_changed": ["t3.r0.c0"],                       # 그 자리에서 이번에 바뀐 글자만 검정으로(남긴 자리표시·안내 글은 색 그대로)
    "delete":   ["t5", "p30"]                             # 표를 통째로, 문단을 삭제
  }
  적용 순서: add_rows·del_rows → replace → set → black·black_changed → delete.
  add_rows·del_rows의 행 번호는 원본(slots에서 본) 번호다. set·black·black_changed·delete의 번호는 행을 늘리고 줄인 뒤의
  번호이고, 모두 같은 기준이다(set으로 문단을 지우거나 여러 줄로 늘려도 black·delete의 번호는 밀리지 않는다).
  replace는 한 번에 모두 바꾼다(바꾼 결과를 다시 바꾸지 않는다). 하이퍼링크 주소에 같은 글자가 있으면 함께 바꾼다.
  set 값의 줄바꿈(\\n)은 새 문단(칸 안에서는 새 줄)이 된다. null은 문단 삭제(칸은 비우기).
  누름틀이 있는 자리는 누름틀 밖의 글자를 그대로 두고 쓰면 누름틀 안의 값만 바뀐다(slots의 «누름틀|…» 표시).
  칸 안에 표·그림이 있으면 slots가 '(표 t3 자리)' 줄로 보여 준다. 그 줄을 그대로 두고 쓰면 개체가 그 자리에 남는다.

끝남 코드: 0 문제없음 · 3 점검에서 ✗ 발견 · 2 입력 오류 · 1 도구 안의 문제(버그).
필요한 것: Python 3.8+, lxml.  .hwp 변환과 열기·규격 검사는 같은 스킬의 engine/(python-hwpx, Apache-2.0,
Python 3.10+)를 쓴다. 네트워크는 쓰지 않는다.
라이선스: MIT (이 파일). 자세한 내용은 LICENSE, NOTICE.
"""
from __future__ import annotations

import argparse
import atexit
import contextlib
import copy
import csv
import difflib
import io
import json
import math
import os
import re
import shutil
import struct
import sys
import tempfile
import zipfile
import zlib

sys.dont_write_bytecode = True  # 스킬 폴더(engine/ 등)에 __pycache__를 남기지 않는다

try:
    from lxml import etree
except ImportError:  # pragma: no cover
    sys.stderr.write("lxml이 없습니다. 'pip install lxml' 후 다시 실행하세요.\n")
    sys.exit(2)

try:
    import signal
    signal.signal(signal.SIGPIPE, signal.SIG_DFL)
except (ImportError, AttributeError, ValueError):
    pass

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    except (AttributeError, ValueError):
        pass

NS_HP = "http://www.hancom.co.kr/hwpml/2011/paragraph"
NS_HH = "http://www.hancom.co.kr/hwpml/2011/head"
NS_HC = "http://www.hancom.co.kr/hwpml/2011/core"
HP = "{%s}" % NS_HP
HH = "{%s}" % NS_HH
HC = "{%s}" % NS_HC
NS_HS = "http://www.hancom.co.kr/hwpml/2011/section"
# 큰 문서용 한도 해제(huge_tree)는 쓰지 않는다: 켜면 옛 lxml에서 엔티티 폭탄을 막지 못한다
PARSER = etree.XMLParser(remove_blank_text=False, resolve_entities=False, no_network=True, load_dtd=False)
MAX_UNZIPPED = 600 * 1024 * 1024  # 압축을 푼 전체 크기 한도
# 글자 속의 \r(한글이 그림 설명 등에 쓴다)을 그대로 돌려놓기 위한 자리 문자 후보. 문서에 없는 것을 골라 쓴다
CR_MARKS = ("\ue00d", "\ue00e", "\uf8fd")

# hp:t 안의 글자형 개체: 화면에 보이는 글자
ATOM_CHARS = {"tab": "\t", "lineBreak": "\n", "nbSpace": " ", "fwSpace": "　", "hyphen": "-"}
# 문단을 지우면 안 되게 만드는 run 자식(표·그림·구역 설정 등). ctrl은 따로 본다.
SAFE_CTRL_CHILDREN = {"fieldBegin", "fieldEnd", "bookmark"}
CONTAINER_NAMES = {"drawText": "글상자", "header": "머리말", "footer": "꼬리말",
                   "footNote": "각주", "endNote": "미주", "memo": "메모", "caption": "캡션"}
PLACEHOLDER_RES = [
    (re.compile(r"\{\{[^{}\n]{1,40}\}\}"), "{{ }} 자리"),
    (re.compile(r"[○◯〇](?:[ 　]?[○◯〇])+"), "○○ 자리"),
    (re.compile(r"(?<![A-Za-z0-9])O{2,}(?![A-Za-z0-9])"), "OO 자리"),
    (re.compile(r"(?<![A-Za-z0-9])X{2,}(?![A-Za-z0-9])"), "XX 자리"),
    (re.compile(r"[△□◇]{2,}"), "△△/□□ 자리"),
    (re.compile(r"(여기에|이곳에|이곳을)[^\n]{0,12}(입력|누르|쓰세요|적으세요)[^\n]{0,10}"), "입력 안내 문구"),
    (re.compile(r"\(\s*몇\s*\)|(?<![가-힣])몇(?=\s*(?:학년|반|번|교시|묶음|매|명|쪽|문항|점|시간|차|학기)(?![가-힣]))"),
     "'몇' 자리"),
    (re.compile(r"(?<![0-9.:,])00(?=\s*(?:매|명|개|부|쪽|점|문항|시간|원)(?![가-힣]))"), "'00' 자리"),
    (re.compile(r"(?<![0-9,.])0{1,3}(?:,000)+(?![0-9])"), "'0,000' 자리"),
    (re.compile(r"샘플(?!링)[가-힣A-Za-z0-9]*?(?=(?:으로|에서|에|은|는|이|가|을|를|의|와|과|로)?(?![가-힣A-Za-z0-9]))|홍길동(?!전)"),
     "샘플 글자"),
    (re.compile(r"\(\*{2,}\)|(?<![*\w])\*{2,}(?=[가-힣])"), "** 자리"),
]


# 채울 자리일 수도, 받는 사람이 손으로 쓰는 칸일 수도 있는 것: ✗가 아니라 △로만 알린다
SOFT_BLANK_RES = [
    (re.compile(r"\d{2,4}\s*\.[ 　]{2,}\.[ 　]{2,}\.?"), "빈 날짜"),
    (re.compile(r"(?:\d{2,4})?[ 　]{2,}년[ 　]{2,}월[ 　]{2,}일"), "빈 날짜"),
    (re.compile(r"_{3,}"), "밑줄 빈칸"),
    (re.compile(r"(?<![가-힣A-Za-z0-9])\(\s*(?:이름|성명|학교명|기관명|부서명|과목명|교과명|날짜|연월일|금액|소속|직위|"
                r"연락처|전화번호|주소)\s*\)"), "괄호 자리"),
]


def soft_blanks(text: str) -> list:
    """[(종류, 글자)]"""
    return [(kind, m.group(0).strip()) for rx, kind in SOFT_BLANK_RES for m in rx.finditer(text)]


def own_elements(top):
    """자리 하나에 속한 요소만(안에 든 표·글상자·머리말 등 다른 자리의 것은 빼고) 문서 순서대로."""
    def walk(el):
        for ch in el:
            n = local(ch)
            if n == "tbl" or (n == "subList" and el is not top):
                continue
            yield ch
            yield from walk(ch)
    return walk(top)


def click_fields(el) -> list:
    """누름틀마다 [안의 글자, 안내 글자(Direction)]"""
    out, open_ = [], []
    for e in own_elements(el):
        name = local(e)
        if name not in ("fieldBegin", "fieldEnd", "t"):
            continue
        if name == "fieldBegin":
            if e.get("type") == "CLICK_HERE":
                d = next((x.text or "" for x in e.iter(HP + "stringParam") if x.get("name") == "Direction"), "")
                open_.append([e.get("id"), d, []])
            else:
                open_.append([e.get("id"), None, []])
        elif name == "fieldEnd":
            ref = e.get("beginIDRef")
            idx = next((i for i in range(len(open_) - 1, -1, -1) if open_[i][0] == ref), len(open_) - 1)
            if idx >= 0 and open_:
                fid, d, buf = open_.pop(idx)
                if d is not None:
                    out.append(["".join(buf).strip(), d.strip()])
        else:
            for f in open_:
                f[2].append("".join(e.itertext()))
    return out


def field_placeholders(el) -> list:
    """누름틀 가운데 비었거나 안내 글자(Direction) 그대로인 것: [표시용 글자]"""
    return [f"누름틀 '{txt or d or '빈칸'}'" for txt, d in click_fields(el) if not txt or (d and txt == d)]


def empty_fields(el) -> int:
    """글자가 하나도 없는 누름틀 수"""
    return sum(1 for txt, _ in click_fields(el) if not txt)


class UserError(Exception):
    pass


def josa(word: str, with_final: str, without: str) -> str:
    """받침에 맞는 조사를 붙인다: josa('표', '이', '가') → '표가'"""
    last = word[-1:] if word else ""
    if "가" <= last <= "힣":
        return word + (with_final if (ord(last) - 0xAC00) % 28 else without)
    return word + with_final + "(" + without + ")"


# ---------------------------------------------------------------- XML / 패키지

def local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def local(el) -> str:
    tag = el.tag
    if not isinstance(tag, str):
        return ""
    return tag.rsplit("}", 1)[-1]


def root_start(data: bytes) -> int:
    """뿌리 요소가 시작하는 자리(그 앞의 BOM·XML 선언·주석은 그대로 다시 쓴다)."""
    pos = 3 if data[:3] == b"\xef\xbb\xbf" else 0
    while True:
        while data[pos:pos + 1].isspace():
            pos += 1
        close = b"?>" if data.startswith(b"<?", pos) else (b"-->" if data.startswith(b"<!--", pos) else None)
        end = data.find(close, pos) if close else -1
        if end < 0:
            return pos
        pos = end + len(close)


def parse_xml(data: bytes):
    """XML 조각 → (뿌리 요소, 뿌리 앞에 있던 바이트).
    DTD가 든 XML과 UTF-8이 아닌 XML은 읽지 않는다. 한글은 그런 파일을 만들지 않고, 악용될 수 있다."""
    enc = re.match(rb"(?:\xef\xbb\xbf)?\s*<\?xml[^>]*?encoding\s*=\s*[\"']([^\"']+)", data[:400])
    if data[:2] in (b"\xff\xfe", b"\xfe\xff") or b"\x00" in data[:256] or \
            (enc and enc.group(1).lower().replace(b"-", b"") != b"utf8"):
        raise UserError("UTF-8이 아닌 XML이 들어 있어 읽지 않습니다. 한글에서 다시 저장한 파일을 쓰세요.")
    if b"<!DOCTYPE" in data or b"<!ENTITY" in data:
        raise UserError("문서 안에 DTD 선언(<!DOCTYPE>)이 있어 읽지 않습니다. 한글에서 다시 저장한 파일을 쓰세요.")
    start, end, mark, root = root_start(data), len(data.rstrip()), None, None
    if b"\r" in data[start:end]:
        # XML을 읽으면 \r이 사라지므로, 글자 속의 \r만 자리 문자로 바꿔 읽고 쓸 때 되돌린다(태그 안의 것은 그냥 둔다)
        mark = next((c.encode("utf-8") for c in CR_MARKS if c.encode("utf-8") not in data), None)
    if mark:
        body = re.sub(rb"<[^>]*>|[^<]+", lambda m: m.group(0) if m.group(0)[:1] == b"<"
                      else m.group(0).replace(b"\r", mark), data[start:end])
        try:
            root = etree.fromstring(data[:start] + body + data[end:], PARSER)
        except etree.XMLSyntaxError:
            mark = None
    if root is None:
        root = etree.fromstring(data, PARSER)
    return root, (data[:start], mark)


def dump_xml(root, prolog) -> bytes:
    head, mark = prolog
    out = head + etree.tostring(root, encoding="UTF-8")
    return out.replace(mark, b"\r") if mark else out


def to_int(value, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def same_file(a: str, b: str) -> bool:
    """두 경로가 같은 파일을 가리키는지(바로가기·대소문자만 다른 이름 포함)."""
    try:
        if os.path.exists(a) and os.path.exists(b):
            return os.path.samefile(a, b)
    except OSError:
        pass
    return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


def ensure_parent(path: str):
    """결과를 쓸 폴더가 없으면 만든다."""
    parent = os.path.dirname(os.path.abspath(path))
    if parent and not os.path.isdir(parent):
        os.makedirs(parent, exist_ok=True)


def section_sort_key(name: str):
    m = re.search(r"(\d+)\.xml$", name)
    return int(m.group(1)) if m else 0


class Package:
    def __init__(self, path: str):
        self.path = path
        if os.path.getsize(path) > MAX_UNZIPPED:
            raise UserError(f"{os.path.basename(path)} 파일이 너무 큽니다.")
        with open(path, "rb") as f:
            raw = f.read()
        if raw[:4] == b"\xd0\xcf\x11\xe0" or raw[:8] == b"HWP Docu":
            raise UserError(f"{os.path.basename(path)}은(는) .hwp(옛 형식) 파일입니다. 먼저 'convert'로 .hwpx를 만드세요.")
        if raw[:2] != b"PK":
            raise UserError(f"{os.path.basename(path)}은(는) HWPX(zip) 파일이 아닙니다.")
        try:
            z = zipfile.ZipFile(io.BytesIO(raw))
            self.infos = z.infolist()
            if sum(i.file_size for i in self.infos) > MAX_UNZIPPED:
                raise UserError(f"{os.path.basename(path)}은(는) 압축을 풀면 너무 큽니다(600MB 초과). 그림을 줄여 다시 저장해 주세요.")
            self.files = {i.filename: z.read(i.filename) for i in self.infos}
        except (zipfile.BadZipFile, RuntimeError, NotImplementedError, EOFError, zlib.error) as exc:
            raise UserError(f"파일을 열 수 없습니다(암호가 걸렸거나 손상됨): {exc}")
        for name, data in self.files.items():  # 우리가 읽지 않는 조각도 열기 시험(엔진)이 읽는다
            if name.lower().endswith((".xml", ".hpf", ".rdf", ".opf")) and (b"<!DOCTYPE" in data or b"<!ENTITY" in data):
                raise UserError("문서 안에 DTD 선언(<!DOCTYPE>)이 있어 읽지 않습니다. 한글에서 다시 저장한 파일을 쓰세요.")
        self.sections = sorted((n for n in self.files if re.match(r"Contents/section\d+\.xml$", n)),
                               key=section_sort_key)
        if not self.sections:
            raise UserError("본문(Contents/section0.xml)이 없습니다. 한글에서 저장한 .hwpx 파일인지 확인하세요.")
        self.roots, self.prologs = {}, {}
        for n in self.sections:
            try:
                self.roots[n], self.prologs[n] = parse_xml(self.files[n])
            except etree.XMLSyntaxError as exc:
                raise UserError(f"{n}을 읽지 못했습니다: {exc}")
            root = self.roots[n]
            if root.tag != "{%s}sec" % NS_HS and next(root.iter(HP + "p"), None) is None:
                raise UserError(f"{n}이 이 도구가 아는 문서 규격(이름공간)이 아닙니다. 한글에서 열어 HWPX로 다시 저장한 뒤 쓰세요.")
        # 읽자마자 다시 쓴 모습. 저장할 때 이것과 달라진 구역만 '바뀐 것'으로 본다
        self.base = {n: dump_xml(self.roots[n], self.prologs[n]) for n in self.sections}
        self.styles = Styles(self.files.get("Contents/header.xml"))
        self.header_root = self.header_prolog = None
        self.header_dirty = False

    def black_twin(self, cid: str) -> str:
        """같은 글자 모양인데 글자색은 검정, 기울임은 없앤 charPr id(없으면 header.xml에 하나 만든다).
        색·기울임 글씨는 학교 양식에서 '채울 자리' 표시로 쓰이므로, 채운 뒤에는 보통 글씨로 돌린다."""
        if self.header_root is None:
            self.header_root, self.header_prolog = parse_xml(self.files["Contents/header.xml"])
        cps = list(self.header_root.iter(HH + "charPr"))
        src_el = next((c for c in cps if c.get("id") == cid), None)
        if src_el is None:
            return cid

        def plain(c):
            old = (c.get("textColor") or "").upper()
            c.set("textColor", "#000000")
            for it in c.findall(HH + "italic"):
                c.remove(it)
            for line in c.findall(HH + "underline") + c.findall(HH + "strikeout"):
                if old and (line.get("color") or "").upper() == old:  # 글자색을 따라가던 밑줄·취소선
                    line.set("color", "#000000")
            return c

        def sig(el, make_plain=False):
            c = copy.deepcopy(el)
            c.attrib.pop("id", None)
            if make_plain:
                plain(c)
            return etree.tostring(c, encoding="UTF-8")

        if [c.get("id") for c in cps] != [str(i) for i in range(len(cps))]:
            return cid  # 한글은 id가 아니라 목록 자리로 찾는다: 자리와 id가 다르면 건드리지 않는다
        want = sig(src_el, True)
        for c in cps:
            if sig(c) == want:
                return c.get("id")
        twin = copy.deepcopy(src_el)
        new_id = str(len(cps))
        twin.set("id", new_id)
        plain(twin)
        parent = src_el.getparent()
        parent.append(twin)
        if parent.get("itemCnt", "").isdigit():
            parent.set("itemCnt", str(int(parent.get("itemCnt")) + 1))
        self.header_dirty = True
        st = dict(self.styles.charpr(cid))
        st["color"] = "#000000"
        st["italic"] = False
        self.styles.char[new_id] = st
        return new_id

    def save(self, out_path: str, keep_preview: bool = False):
        new = {}
        for n in self.sections:
            if dump_xml(self.roots[n], self.prologs[n]) != self.base[n]:
                # 바뀐 구역은 줄 배치 캐시를 모두 지운다. 한글은 어차피 다시 배치하고(쪽 모양 동일),
                # 일부만 지우면 다른 뷰어에서 쪽 나눔이 어긋날 수 있다.
                for la in list(self.roots[n].iter(HP + "linesegarray")):
                    la.getparent().remove(la)
                new[n] = dump_xml(self.roots[n], self.prologs[n])
        if self.header_dirty:
            new["Contents/header.xml"] = dump_xml(self.header_root, self.header_prolog)
        if new and "Preview/PrvText.txt" in self.files:
            new["Preview/PrvText.txt"] = preview_text(self).encode("utf-8")
        if new and not keep_preview and "Preview/PrvImage.png" in self.files:
            blank = blank_png_like(self.files["Preview/PrvImage.png"])
            if blank:
                new["Preview/PrvImage.png"] = blank
        ensure_parent(out_path)
        out_dir = os.path.dirname(os.path.abspath(out_path)) or "."
        fd, tmp = tempfile.mkstemp(suffix=".hwpx", dir=out_dir)
        os.close(fd)
        try:
            with zipfile.ZipFile(tmp, "w") as zo:
                for info in self.infos:
                    data = new.get(info.filename, self.files[info.filename])
                    zi = zipfile.ZipInfo(info.filename, date_time=info.date_time)
                    zi.compress_type = info.compress_type
                    zi.external_attr = info.external_attr
                    zi.create_system = info.create_system
                    zi.comment = info.comment
                    zo.writestr(zi, data)
            os.chmod(tmp, 0o644)
            os.replace(tmp, out_path)
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)
        return sorted(new)


def blank_png_like(png: bytes):
    """같은 크기의 흰 PNG. 미리보기 그림에 옛 내용(개인정보)이 남지 않게 한다."""
    if png[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    w, h = struct.unpack(">II", png[16:24])
    if not (0 < w <= 4000 and 0 < h <= 4000):
        return None
    row = b"\x00" + b"\xff" * (3 * w)
    raw = zlib.compress(row * h, 9)

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", raw) + chunk(b"IEND", b""))


def preview_text(pkg: "Package") -> str:
    """한글의 Preview/PrvText.txt를 새 내용으로 다시 만든다(첫 부분만)."""
    parts = []
    for n in pkg.sections:
        for p in pkg.roots[n].iter(HP + "p"):
            parent = p.getparent()
            if parent is None or local(parent) not in ("sec", "subList"):
                continue
            t = ParaText(p).text.replace("\n", " ")
            if local(parent) == "subList" and local(parent.getparent()) == "tc":
                parts.append("<" + t + ">")
            else:
                parts.append(t + "\r\n")
            if sum(len(x) for x in parts) > 1000:
                break
    return "".join(parts)[:1024]


# ---------------------------------------------------------------- 글자 모양(header.xml)

class Styles:
    def __init__(self, header: bytes | None):
        self.char, self.para = {}, {}
        if not header:
            return
        try:
            root, _ = parse_xml(header)
        except etree.XMLSyntaxError:
            return
        for cp in root.iter(HH + "charPr"):
            ratio = cp.find(HH + "ratio")
            spacing = cp.find(HH + "spacing")
            ul = cp.find(HH + "underline")
            self.char[cp.get("id")] = {
                "height": to_int(cp.get("height"), 1000) or 1000,
                "color": (cp.get("textColor") or "#000000").upper(),
                "bold": cp.find(HH + "bold") is not None,
                "italic": cp.find(HH + "italic") is not None,
                "underline": ul is not None and ul.get("type", "NONE") not in ("NONE", ""),
                "ratio": (to_int(ratio.get("hangul"), 100) or 100) if ratio is not None else 100,
                "spacing": to_int(spacing.get("hangul"), 0) if spacing is not None else 0,
            }
        for pp in root.iter(HH + "paraPr"):
            ls = pp.find(".//" + HH + "lineSpacing")
            self.para[pp.get("id")] = {
                "line_type": ls.get("type", "PERCENT") if ls is not None else "PERCENT",
                "line_value": to_int(ls.get("value"), 160) if ls is not None else 160,
            }

    def charpr(self, cid):
        return self.char.get(cid, {"height": 1000, "color": "#000000", "bold": False, "italic": False,
                                   "underline": False, "ratio": 100, "spacing": 0})

    def line_height(self, para_id, font_h: int) -> float:
        pp = self.para.get(para_id, {"line_type": "PERCENT", "line_value": 160})
        if pp["line_type"] == "PERCENT":
            return font_h * pp["line_value"] / 100.0
        return max(float(pp["line_value"]), float(font_h))


def color_name(hexcolor: str) -> str:
    m = re.match(r"#?([0-9A-Fa-f]{6})$", hexcolor or "")
    if not m:
        return ""
    r, g, b = (int(m.group(1)[i:i + 2], 16) for i in (0, 2, 4))
    mx, mn = max(r, g, b), min(r, g, b)
    if mx - mn < 40:
        if mx < 90:
            return ""
        return "흰색" if mx > 225 else "회색"
    if mx == r:
        h = (60 * ((g - b) / (mx - mn))) % 360
    elif mx == g:
        h = 60 * ((b - r) / (mx - mn)) + 120
    else:
        h = 60 * ((r - g) / (mx - mn)) + 240
    for limit, name in ((15, "빨강"), (45, "주황"), (70, "노랑"), (165, "초록"), (255, "파랑"), (335, "보라"), (361, "빨강")):
        if h < limit:
            return name
    return ""


def style_desc(st: dict, body_h: int) -> str:
    d = []
    c = color_name(st["color"])
    if c:
        d.append(c)
    if st["bold"]:
        d.append("굵게")
    if st["underline"]:
        d.append("밑줄")
    if st["italic"]:
        d.append("기울임")
    return ",".join(d)


# ---------------------------------------------------------------- 문단 글자 편집

def char_units(ch: str) -> float:
    o = ord(ch)
    if ch in "  ":
        return 0.5
    if ch == "　":
        return 1.0
    if o < 0x2000 or 0xFF61 <= o <= 0xFFDC:
        return 0.55
    return 1.0


def text_units(s: str) -> float:
    return sum(char_units(c) for c in s)


def clean_text(s: str) -> str:
    """XML에 쓸 수 없는 글자(제어 문자, 짝 없는 대리 문자)를 빼고, 줄바꿈은 \\n 하나로 맞춘다."""
    s = s.replace("\r\n", "\n").replace("\r", "\n")
    return "".join(c for c in s if c in "\n\t" or (c >= " " and not "\ud800" <= c <= "\udfff"
                                                    and c not in "\ufffe\uffff"))


class TBuf:
    """hp:t 하나: S[0], A[1], S[1], A[2], S[2] ... (글자열·개체가 번갈아 나온다)"""

    def __init__(self, t, field=None):
        self.t = t
        self.field = field  # 이 글자 조각을 감싼 가장 안쪽 필드(ParaText.fields의 번호). 필드 밖이면 None
        kids = list(t)
        self.A = [None] + kids
        self.S = [t.text or ""] + [k.tail or "" for k in kids]

    def text(self) -> str:
        return self.S[0] + "".join(ATOM_CHARS.get(local(a), "") + s for a, s in zip(self.A[1:], self.S[1:]))


def split_by_literals(lits: list, new: str):
    """new가 lits[0] + 값1 + lits[1] + 값2 + ... + lits[-1] 꼴이면 [값1, 값2, ...], 아니면 None.
    누름틀 둘이 사이 글자 없이 붙어 있으면 값은 앞쪽 누름틀에 몰아준다."""
    if len(lits) < 2 or not new.startswith(lits[0]):
        return None
    pos, limit = len(lits[0]), len(new) - len(lits[-1])
    if limit < pos or not new.endswith(lits[-1]):
        return None
    vals = []
    for lit in lits[1:-1]:
        if lit == "":
            vals.append(None)
            continue
        k = new.find(lit, pos, limit)
        if k < 0:
            return None
        vals.append(new[pos:k])
        pos = k + len(lit)
    vals.append(new[pos:limit])
    i = 0
    while i < len(vals):
        if vals[i] is None:
            j = next(k for k in range(i + 1, len(vals)) if vals[k] is not None)
            vals[i] = vals[j]
            for k in range(i + 1, j + 1):
                vals[k] = ""
            i = j
        i += 1
    return vals


class ParaText:
    """문단(hp:p) 한 개의 보이는 글자와, 서식을 유지하는 최소 수정."""

    def __init__(self, p):
        self.p = p
        self.bufs, self.fields = [], []
        self.chars = []  # ('s', bi, i, off) / ('a', bi, i)
        out, open_ = [], []
        for r in p:
            if local(r) != "run":
                continue
            for k in r:
                name = local(k)
                if name == "t":
                    bi = len(self.bufs)
                    b = TBuf(k, open_[-1] if open_ else None)
                    self.bufs.append(b)
                    for n in open_:
                        self.fields[n]["bufs"].append(bi)
                    for i, s in enumerate(b.S):
                        if i > 0:
                            disp = ATOM_CHARS.get(local(b.A[i]), "")
                            if disp:
                                self.chars.append(("a", bi, i))
                                out.append(disp)
                        for off, ch in enumerate(s):
                            self.chars.append(("s", bi, i, off))
                            out.append(ch)
                elif name == "ctrl":
                    for x in k:
                        xn = local(x)
                        if xn == "fieldBegin":
                            open_.append(len(self.fields))
                            self.fields.append({"id": x.get("id"), "click": x.get("type") == "CLICK_HERE", "ctrl": k, "begin": x,
                                                "end": None, "bufs": [], "a": len(self.chars), "b": None})
                        elif xn == "fieldEnd":
                            n = next((n for n in reversed(open_) if self.fields[n]["id"] == x.get("beginIDRef")), None)
                            if n is not None:
                                self.fields[n]["b"], self.fields[n]["end"] = len(self.chars), k
                                open_.remove(n)
        self.text = "".join(out)

    def click_fields(self) -> list:
        """이 문단 안에서 시작하고 끝나는 누름틀을 앞에서부터(서로 겹치는 것은 바깥 것만)."""
        out, last = [], 0
        for f in self.fields:
            if f["click"] and f["b"] is not None and f["end"] is not f["ctrl"] and f["a"] >= last:
                out.append(f)
                last = f["b"]
        return out

    def _set_by_fields(self, new: str) -> bool:
        """누름틀 밖의 글자(틀)가 그대로면, 달라진 글자를 누름틀 안에 넣는다. 그렇게 했으면 True."""
        fs = self.click_fields()
        if not fs:
            return False
        old = self.text
        lits = [old[:fs[0]["a"]]] + [old[f["b"]:(fs[i + 1]["a"] if i + 1 < len(fs) else len(old))]
                                     for i, f in enumerate(fs)]
        vals = split_by_literals(lits, new)
        if vals is None:
            return False
        for i in range(len(fs) - 1, -1, -1):
            pt = ParaText(self.p)
            f = pt.click_fields()[i]
            if pt.text[f["a"]:f["b"]] != vals[i]:
                pt._write_field(f, vals[i])
        return True

    def _write_field(self, f: dict, value: str):
        if not f["bufs"]:  # 글자 조각이 없는 빈 누름틀: 시작 표시 바로 뒤에 하나 만든다
            f["ctrl"].addnext(etree.Element(HP + "t"))
            pt = ParaText(self.p)
            f = next(x for x in pt.fields if x["ctrl"] is f["ctrl"])
            pt.replace(f["a"], f["b"], value, into=f["bufs"][0])
        else:
            self.replace(f["a"], f["b"], value, into=f["bufs"][0])

    def set_text(self, new: str):
        """바뀐 부분만 그 자리에서 고친다(여러 군데면 여러 번). 나머지 글자의 서식은 그대로."""
        new = clean_text(new)
        old = self.text
        if new == old:
            return False
        if self._set_by_fields(new):
            return True
        sm = difflib.SequenceMatcher(None, old, new, autojunk=False)
        hunks = [[i1, i2, j1, j2] for tag, i1, i2, j1, j2 in sm.get_opcodes() if tag != "equal"]
        if sm.ratio() < 0.5 or not hunks:
            L = 0
            while L < min(len(old), len(new)) and old[L] == new[L]:
                L += 1
            S = 0
            while S < min(len(old), len(new)) - L and old[-1 - S] == new[-1 - S]:
                S += 1
            hunks = [[L, len(old) - S, L, len(new) - S]]
        else:  # 같은 글자 조각(hp:t) 안에서 짧게(4글자 미만·공백뿐) 떨어진 수정은 하나로 합친다
            owner = [c[1] for c in self.chars]  # 글자마다 속한 hp:t 번호

            def same_t(i1, i2):
                ts = set(owner[max(i1 - 1, 0):min(i2 + 1, len(owner))])
                return len(ts) <= 1

            merged = [hunks[0]]
            for h in hunks[1:]:
                gap = old[merged[-1][1]:h[0]]
                if (len(gap) < 4 or not gap.strip()) and same_t(merged[-1][0], h[1]):
                    merged[-1][1], merged[-1][3] = h[1], h[3]
                else:
                    merged.append(h)
            hunks = merged
        for i1, i2, j1, j2 in reversed(hunks):
            ParaText(self.p).replace(i1, i2, new[j1:j2])
        return True

    def _insert_point(self, start: int):
        """글자를 끼워 넣을 자리. 그 자리에 빈 누름틀이 있거나 바로 뒤 글자가 누름틀 안이면 누름틀 안에 넣는다."""
        def before(c):
            return (c[1], c[2], c[3]) if c[0] == "s" else (c[1], c[2] - 1, len(self.bufs[c[1]].S[c[2] - 1]))

        left = self.chars[start - 1] if start > 0 else None
        right = self.chars[start] if start < len(self.chars) else None
        for f in self.click_fields():
            if f["a"] == f["b"] == start and f["bufs"]:
                return (f["bufs"][0], 0, 0)
        if right is not None:
            rf = self.bufs[right[1]].field
            lf = self.bufs[left[1]].field if left is not None else None
            if rf is not None and rf != lf and self.fields[rf]["click"]:
                return before(right)
        if left is not None:
            return (left[1], left[2], left[3] + 1) if left[0] == "s" else (left[1], left[2], 0)
        if right is not None:
            return before(right)
        last = len(self.bufs[0].S) - 1
        return (0, last, len(self.bufs[0].S[last]))

    def replace(self, start: int, end: int, new: str, into: int = None):
        """글자 start~end를 new로 바꾼다. into: 새 글자를 넣을 글자 조각(hp:t) 번호를 정해 줄 때."""
        if into is None and start == end and new:  # 끼워 넣을 자리에 빈 누름틀이 있으면 그 안에 넣는다
            f = next((f for f in self.click_fields() if f["a"] == f["b"] == start and not f["bufs"]), None)
            if f is not None:
                return self._write_field(f, new)
        if not self.bufs:
            self._create_t()
            self.__init__(self.p)
        span = self.chars[start:end]
        target = None
        s_chars = [c for c in span if c[0] == "s"]
        if into is not None:
            mine = next((c for c in s_chars if c[1] == into), None)
            target = (mine[1], mine[2], mine[3]) if mine else (into, 0, 0)
        elif s_chars:
            counts = {}
            for c in s_chars:
                counts[c[1]] = counts.get(c[1], 0) + 1
            best = max(counts.values())
            bi = next(c[1] for c in s_chars if counts[c[1]] == best)
            first = next(c for c in s_chars if c[1] == bi)
            target = (first[1], first[2], first[3])
        elif span:  # 지울 곳이 개체(탭 등)뿐
            c = span[0]
            target = (c[1], c[2] - 1, len(self.bufs[c[1]].S[c[2] - 1]))
        else:
            target = self._insert_point(start)
        dele = set(span)
        touched = {c[1] for c in span} | {target[0]}
        for bi in sorted(touched):
            self._rebuild(bi, dele, target, new)
        remove_lineseg(self.p)

    def _rebuild(self, bi, dele, target, new):
        b = self.bufs[bi]
        seq = []

        def emit_new():
            for ch in new:
                if ch == "\n":
                    seq.append(("lb", None))
                elif ch == "\t":
                    seq.append(("tab", None))
                else:
                    seq.append(("s", ch))

        for i, s in enumerate(b.S):
            if i > 0:
                atom = b.A[i]
                if not (("a", bi, i) in dele and local(atom) in ATOM_CHARS):
                    seq.append(("a", atom))
            for off, ch in enumerate(s):
                if target == (bi, i, off):
                    emit_new()
                if ("s", bi, i, off) not in dele:
                    seq.append(("s", ch))
            if target == (bi, i, len(s)):
                emit_new()
        t = b.t
        for k in list(t):
            t.remove(k)
        t.text = None
        buf, last = [], None

        def flush():
            txt = "".join(buf) or None
            if last is None:
                t.text = txt
            else:
                last.tail = txt
            buf.clear()

        for kind, val in seq:
            if kind == "s":
                buf.append(val)
                continue
            flush()
            if kind in ("lb", "tab"):
                last = etree.SubElement(t, HP + ("lineBreak" if kind == "lb" else "tab"))
            else:
                t.append(val)
                last = val
        flush()

    def _create_t(self):
        runs = [r for r in self.p if local(r) == "run"]
        if not runs:
            run = etree.SubElement(self.p, HP + "run")
            run.set("charPrIDRef", "0")
            self.p.remove(run)
            self.p.insert(0, run)
        else:
            plain = [r for r in runs if not any(local(k) != "t" for k in r)]
            run = plain[-1] if plain else runs[-1]
        etree.SubElement(run, HP + "t")


def remove_lineseg(p):
    for ls in p.findall(HP + "linesegarray"):
        p.remove(ls)


def para_has_object(p) -> bool:
    for r in p:
        if local(r) != "run":
            continue
        for k in r:
            name = local(k)
            if name == "t":
                continue
            if name == "ctrl":
                if any(local(x) not in SAFE_CTRL_CHILDREN for x in k):
                    return True
                continue
            return True
    return False


VISIBLE_OBJECTS = {"tbl", "pic", "container", "rect", "ellipse", "line", "arc", "polygon", "curve",
                   "connectLine", "textart", "equation", "ole", "video", "chart"}


def para_visible_object(p) -> bool:
    return any(local(k) in VISIBLE_OBJECTS for r in p if local(r) == "run" for k in r)


APPROVAL_LABELS = {"계", "담당", "담당자", "기안", "기안자", "부장", "교무부장", "교감", "교장", "실장", "행정실장",
                   "과장", "팀장", "결재", "협조", "협조자", "확인", "확인자", "서명", "직인", "인", "검토", "검토자"}


def para_object_names(p) -> list:
    names = {"tbl": "표", "pic": "그림", "equation": "수식", "chart": "차트", "ole": "개체"}
    out = [names.get(local(k), "도형") for r in p if local(r) == "run" for k in r if local(k) in VISIBLE_OBJECTS]
    nums = ["PAGE" if local(x) == "pageNum" else x.get("numType", "PAGE")
            for x in own_elements(p) if local(x) in ("autoNum", "pageNum")]
    if any(k in ("PAGE", "TOTAL_PAGE") for k in nums):
        out.append("쪽 번호")
    elif nums:
        out.append("자동 번호")
    return out


def para_fields(p):
    """이 문단에 든 누름틀(안에 든 표의 것은 그 표의 칸에서 따로 센다)."""
    return [fb.get("name") or "누름틀" for fb in own_elements(p)
            if local(fb) == "fieldBegin" and fb.get("type") == "CLICK_HERE"]


def dominant_run(p):
    best, best_len = None, -1
    for r in p:
        if local(r) != "run":
            continue
        n = sum(len("".join(t.itertext())) for t in r if local(t) == "t")
        if n > best_len:
            best, best_len = r, n
    return best


def clone_para(p):
    """서식(문단 모양·글자 모양)만 같은 빈 문단을 만든다. 표·그림 등은 복제하지 않는다."""
    q = copy.deepcopy(p)
    remove_lineseg(q)
    q.set("pageBreak", "0")
    q.set("columnBreak", "0")
    keep = dominant_run(q)
    for r in list(q):
        if local(r) == "run" and r is not keep:
            q.remove(r)
    if keep is None:
        keep = etree.SubElement(q, HP + "run")
        keep.set("charPrIDRef", "0")
    for k in list(keep):
        keep.remove(k)
    keep.text = None
    etree.SubElement(keep, HP + "t")
    return q


def can_delete_para(p) -> bool:
    parent = p.getparent()
    siblings = [x for x in parent if local(x) == "p"]
    pinned = next(p.iter(HP + "fieldBegin", HP + "fieldEnd", HP + "bookmark"), None) is not None
    return len(siblings) > 1 and not para_has_object(p) and not pinned


def remove_para(p):
    """문단을 문서에서 떼어 낸다. 그 문단에 걸려 있던 쪽 나누기·단 나누기는 다음 문단에 넘긴다."""
    nxt = p.getnext()
    while nxt is not None and local(nxt) != "p":
        nxt = nxt.getnext()
    if nxt is not None:
        for a in ("pageBreak", "columnBreak"):
            if p.get(a) == "1":
                nxt.set(a, "1")
    p.getparent().remove(p)


def drop_para(p):
    """문단을 지운다. 표·그림·누름틀 등이 있어 지울 수 없으면 글자만 비운다."""
    if can_delete_para(p):
        remove_para(p)
    else:
        ParaText(p).set_text("")


GANADA = "가나다라마바사아자차카타파하"
BULLET_RE = re.compile(r"(\d+[.)]|[%s][.)]|\(\d+\)|\([%s]\)|[①-⑳]|[㉠-㉭㉮-㉻]|" % (GANADA, GANADA) +
                       r"[□■○●◦◎◇◆▶▷►▸•·∙\-–—*※ㅇㅁ☐☑✓✔>])")


def line_key(text: str):
    """줄 머리 모양: (들여쓴 칸 수, 기호). 기호가 같은 문단의 모양(들여쓰기)을 본뜨는 데 쓴다."""
    if not text.strip():
        return (0, "빈줄")
    body = text.lstrip(" \t\u3000")
    m = BULLET_RE.match(body)
    sym = ""
    if m:
        sym = re.sub(r"\d+", "9", m.group(1))
        sym = re.sub(r"[%s](?=[.)])" % GANADA, "가", sym)
        sym = "①" if re.fullmatch(r"[①-⑳]", sym) else sym
        sym = "㉮" if re.fullmatch(r"[㉠-㉭㉮-㉻]", sym) else sym
    return (min(len(text) - len(body), 8), sym)


def para_color(q, styles) -> str:
    r = dominant_run(q)
    return styles.charpr(r.get("charPrIDRef") if r is not None else "0")["color"]


def pick_template(line: str, cands: list, near: int, styles=None, color=None):
    """cands: [(위치, 문단, 원래 글자)]. 같은 기호(되도록 같은 들여쓰기)이고 글자색이 같은 가장 가까운 문단.
    (빨간 안내문 같은 다른 색 문단을 본떠 새 줄이 빨갛게 되는 일을 막는다)"""
    ind, sym = line_key(line)
    best, best_score = None, None
    for pos, q, qt in cands:
        qi, qs = line_key(qt)
        if qs != sym or (sym == "" and qi != ind):
            continue
        if color is not None and para_color(q, styles) != color:
            continue
        score = (qi != ind, abs(pos - near))
        if best_score is None or score < best_score:
            best, best_score = q, score
    return best


def lcs_pairs(news: list, olds: list) -> dict:
    """줄 머리 기호가 같은 것끼리 순서를 지켜 짝짓기. {새 줄 번호: 옛 문단 번호}"""
    return lcs_match([line_key(x)[1] for x in news], [line_key(ParaText(q).text)[1] for q in olds])


def lcs_match(nk: list, ok: list) -> dict:
    """두 열쇠 목록에서 같은 것끼리 순서를 지켜 가장 많이 짝짓기. {nk의 번호: ok의 번호}"""
    n, m = len(nk), len(ok)
    dp = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n - 1, -1, -1):
        for j in range(m - 1, -1, -1):
            dp[i][j] = dp[i + 1][j + 1] + 1 if nk[i] == ok[j] else max(dp[i + 1][j], dp[i][j + 1])
    pairs, i, j = {}, 0, 0
    while i < n and j < m:
        if nk[i] == ok[j]:
            pairs[i] = j
            i, j = i + 1, j + 1
        elif dp[i + 1][j] >= dp[i][j + 1]:
            i += 1
        else:
            j += 1
    return pairs


MARK_RE = re.compile(r"\s*\((?:표|그림|수식|차트|개체|도형)[^()\n]{0,40}자리\)\s*")
MARK_KEY = "\x00개체 자리"


def anchor_mark(p, table_ids: dict = None) -> str:
    """글자 없이 표·그림만 든 문단을 slots에서 보여 주는 표시: '(표 t3 자리)'"""
    names = {"pic": "그림", "equation": "수식", "chart": "차트", "ole": "개체"}
    parts = []
    for r in p:
        if local(r) != "run":
            continue
        for k in r:
            n = local(k)
            if n == "tbl":
                tid = (table_ids or {}).get(id(k))
                parts.append("표" + (f" {tid}" if tid else ""))
            elif n in VISIBLE_OBJECTS:
                parts.append(names.get(n, "도형"))
    return "(" + ", ".join(parts or ["개체"]) + " 자리)"


def is_anchor(p, text: str = None) -> bool:
    """글자 없이 표나 '글자처럼 놓인' 그림·도형만 든 문단. 이런 문단에는 글을 섞어 쓰지 않고 자리를 지켜 준다
    (글은 그 앞뒤 문단으로 간다). 떠 있는 그림·도형만 걸린 문단은 보통 문단처럼 글자를 쓴다."""
    if (ParaText(p).text if text is None else text).strip():
        return False
    for r in p:
        if local(r) != "run":
            continue
        for k in r:
            name = local(k)
            if name == "tbl":
                return True
            if name in VISIBLE_OBJECTS:
                pos = k.find(HP + "pos")
                if pos is None or pos.get("treatAsChar") != "0":
                    return True
    return False


def regroup_breaks(texts: list, lines: list) -> list:
    """한 문단 안에서 강제로 줄을 바꾼 문단(Shift+Enter): 그 줄들이 새 글에서도 이어져 있으면 다시 한 문단으로 묶는다."""
    old_lines = [part for t in texts for part in t.split("\n")]
    sm = difflib.SequenceMatcher(None, old_lines, lines, autojunk=False)
    mp = {}
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal" or (tag == "replace" and i2 - i1 == j2 - j1):
            for d in range(i2 - i1):
                mp[i1 + d] = j1 + d
    glue, pos = set(), 0  # glue: 다음 줄과 한 문단으로 묶을 새 줄 번호
    for t in texts:
        n = t.count("\n") + 1
        if n > 1 and all(pos + d in mp and mp[pos + d] == mp[pos] + d for d in range(n)):
            glue.update(mp[pos] + d for d in range(n - 1))
        pos += n
    out, cur = [], None
    for j, line in enumerate(lines):
        cur = line if cur is None else cur + "\n" + line
        if j not in glue:
            out.append(cur)
            cur = None
    return out


def split_lines(news: list, segs: list) -> list:
    """개체 문단을 사이에 둔 문단 묶음들(segs)에 새 줄을 나눠 준다(새 글에 개체 자리 표시가 없을 때의 어림).
    ① 그대로이거나 조금 고친 줄은 원래 있던 묶음에 둔다. ② 그런 줄이 없으면 줄 머리 기호(□, ㅇ, 1. …)가 같은 줄끼리
    짝짓는다. ③ 짝 없는 줄들은 앞뒤 짝 사이에 원래 있던 줄 수만큼씩 위에서부터 채운다."""
    if len(segs) == 1 or not news:
        return [news] + [[] for _ in segs[1:]]
    flat = [(k, ParaText(q).text) for k, seg in enumerate(segs) for q in seg]
    seg_of, olds = [k for k, _ in flat], [t for _, t in flat]
    match = {}  # 새 줄 번호 → 짝이 된 옛 줄 번호(둘 다 차례대로 늘어난다)
    if len(olds) * len(news) <= 40000:
        for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, olds, news, autojunk=False).get_opcodes():
            if tag == "equal":
                match.update((j1 + d, i1 + d) for d in range(i2 - i1) if news[j1 + d].strip())
            elif tag == "replace":
                i = i1
                for j in range(j1, j2):
                    if not news[j].strip():
                        continue
                    for ii in range(i, i2):
                        if olds[ii].strip() and difflib.SequenceMatcher(None, olds[ii], news[j],
                                                                        autojunk=False).ratio() >= 0.6:
                            match[j], i = ii, ii + 1
                            break
    if not match:
        nk = [line_key(x)[1] or None for x in news]
        ok = [line_key(t)[1] or object() for t in olds]  # 기호 없는 줄끼리는 짝짓지 않는다
        match = lcs_match(nk, ok)
    owner = [None] * len(news)

    def spread(js, lo, hi, fallback):
        """짝 없는 새 줄 js를, 옛 줄 lo~hi-1이 있던 묶음들에 원래 줄 수만큼씩 차례로 넣는다(남으면 마지막 묶음에)."""
        cap = [0] * len(segs)
        for i in range(lo, hi):
            cap[seg_of[i]] += bool(olds[i].strip())
        ks = [k for k, c in enumerate(cap) if c]
        pos, room = 0, cap[ks[0]] if ks else 0
        for j in js:
            if ks and news[j].strip():
                if room == 0 and pos < len(ks) - 1:
                    pos += 1
                    room = cap[ks[pos]]
                room -= 1
            owner[j] = ks[pos] if ks else fallback
    marks = sorted(match)
    for j in marks:
        owner[j] = seg_of[match[j]]
    edges = [(-1, -1)] + [(j, match[j]) for j in marks] + [(len(news), len(olds))]
    for (ja, ia), (jb, ib) in zip(edges, edges[1:]):
        if jb - ja > 1:
            fallback = seg_of[ia] if ia >= 0 else (seg_of[ib] if ib < len(olds) else 0)
            spread(range(ja + 1, jb), ia + 1, ib, fallback)
    return [[x for x, o in zip(news, owner) if o == k] for k in range(len(segs))]


def fill_paras(paras: list, lines: list, parent, styles):
    """문단 여러 개(칸 안)를 새 줄 목록으로 바꾼다. 그대로인 줄은 손대지 않고, 바뀐 줄은
    기호(□, ㅇ, -, ※, 1., 가. …)가 같은 문단의 모양을 본떠 쓴다.
    글자 없이 표·그림만 든 문단은 자리를 지킨다. 새 글에 '(표 t3 자리)' 줄이 있으면 그 줄이 개체의 자리이고,
    없으면 줄 머리 기호를 보고 개체 앞뒤로 글을 나눈다(그렇게 어림했으면 True를 돌려준다)."""
    texts = [ParaText(q).text for q in paras]
    anchor = {id(q) for q, t in zip(paras, texts) if is_anchor(q, t)}
    if len(paras) > 1 and any("\n" in t for t in texts):
        lines = regroup_breaks(texts, lines)
    marks = [bool(MARK_RE.fullmatch(x)) for x in lines]
    use_marks = any(marks)
    tmpl_cands = [(i, q, texts[i]) for i, q in enumerate(paras) if not para_has_object(q)]
    weight = {}
    for i, q, t in tmpl_cands:
        c = para_color(q, styles)
        weight[c] = weight.get(c, 0) + len(t.strip())
    main_color = max(weight, key=weight.get) if weight else None

    def write(seg, news, prev, before, near):
        pairs = lcs_pairs(news, seg)  # 줄 머리 기호가 같은 것끼리 짝
        used = set(pairs.values())
        pinned = {k for k, q in enumerate(seg) if not can_delete_para(q)}
        floor = 0  # seg에서 여기부터만 쓸 수 있다(문단 순서를 지킨다)
        for j, line in enumerate(news):
            if j in pairs:
                q = seg[pairs[j]]
                floor = pairs[j] + 1
            else:
                q, tmpl = None, None
                nxt = min([pairs[k] for k in pairs if k > j], default=len(seg))
                spare = [k for k in range(floor, nxt) if k not in used]
                keep = [k for k in spare if k in pinned]
                if keep:  # 지울 수 없는 문단(누름틀·책갈피·개체가 든 것)은 빈 줄로 남기지 말고 먼저 쓴다
                    q = seg[keep[0]]
                    used.add(keep[0])
                    floor = keep[0] + 1
                else:
                    tmpl = pick_template(line, tmpl_cands, near + j, styles, main_color)
                    if tmpl is None and spare:  # 같은 기호의 본보기가 없으면 그 자리의 남는 문단을 그대로 쓴다
                        q = seg[spare[0]]
                        used.add(spare[0])
                        floor = spare[0] + 1
                    elif tmpl is None:
                        tmpl = prev if prev is not None and local(prev) == "p" and not para_has_object(prev) \
                            else (seg[0] if seg else paras[0])
                if q is None:
                    q = clone_para(tmpl)
                    if prev is not None:
                        prev.addnext(q)
                    elif before is not None:
                        before.addprevious(q)
                    else:
                        parent.append(q)
            if ParaText(q).text != line:
                ParaText(q).set_text(line)
            prev = q
        for k, q in enumerate(seg):
            if k not in used:
                drop_para(q)

    # 개체 문단은 '빈 줄'로 맞춰 본다. 새 글이 자리 표시를 썼으면 표시끼리만 맞춘다
    guessed = False
    # 공백뿐인 줄은 빈 줄과 같게 본다(개체 문단에 공백이 들어 있는 양식에서, 읽은 글을 그대로 되돌려 쓸 때를 위해)
    old_keys = [(MARK_KEY if use_marks else "") if id(q) in anchor else (t if t.strip() else "")
                for q, t in zip(paras, texts)]
    new_keys = [MARK_KEY if m else (x if x.strip() else "") for x, m in zip(lines, marks)]
    sm = difflib.SequenceMatcher(None, old_keys, new_keys, autojunk=False)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            for q, t, line, m in zip(paras[i1:i2], texts[i1:i2], lines[j1:j2], marks[j1:j2]):
                if id(q) not in anchor and not m and t != line:  # 공백 수만 다른 빈 줄
                    ParaText(q).set_text(line)
            continue
        olds = paras[i1:i2]
        news = [x for x, m in zip(lines[j1:j2], marks[j1:j2]) if not m]  # 짝 없는 자리 표시는 글자로 쓰지 않는다
        segs, gaps, cur = [], [], []
        for q in olds:
            if id(q) in anchor:
                segs.append(cur)
                gaps.append(q)
                cur = []
            else:
                cur.append(q)
        segs.append(cur)
        guessed = guessed or (bool(gaps) and bool(news) and not use_marks)
        for k, (seg, part) in enumerate(zip(segs, split_lines(news, segs))):
            if seg:
                prev, before = seg[0].getprevious(), seg[0]
            elif k > 0:
                prev, before = gaps[k - 1], None
            else:
                prev = paras[i1 - 1] if i1 > 0 else None
                before = paras[i1] if i1 < len(paras) else None
            write(seg, part, prev, before, i1)
    return guessed


# ---------------------------------------------------------------- 문서 색인(자리 번호)

class Slot:
    __slots__ = ("id", "kind", "where", "el", "table", "row", "col", "label", "sec")

    def __init__(self, **kw):
        for k in self.__slots__:
            setattr(self, k, kw.get(k))


def where_of(p):
    parent = p.getparent()
    name = local(parent)
    if name == "sec":
        return "본문", None
    if name == "subList":
        gp = parent.getparent()
        gname = local(gp)
        if gname == "tc":
            return "cell", gp
        return CONTAINER_NAMES.get(gname, gname or "기타"), None
    return name or "기타", None


def cell_info(tc, tbl):
    addr = tc.find(HP + "cellAddr")
    span = tc.find(HP + "cellSpan")
    sz = tc.find(HP + "cellSz")
    r = int(addr.get("rowAddr", "0")) if addr is not None else 0
    c = int(addr.get("colAddr", "0")) if addr is not None else 0
    rs = int(span.get("rowSpan", "1")) if span is not None else 1
    cs = int(span.get("colSpan", "1")) if span is not None else 1
    w = int(sz.get("width", "0")) if sz is not None else 0
    h = int(sz.get("height", "0")) if sz is not None else 0
    m = tc.find(HP + "cellMargin") if tc.get("hasMargin") == "1" else tbl.find(HP + "inMargin")
    if m is None:
        m = tc.find(HP + "cellMargin")
    mg = {k: int(m.get(k, "0")) for k in ("left", "right", "top", "bottom")} if m is not None else \
        {"left": 510, "right": 510, "top": 141, "bottom": 141}
    return {"row": r, "col": c, "rowSpan": rs, "colSpan": cs, "width": w, "height": h, "margin": mg}


def cell_paras(tc):
    sl = tc.find(HP + "subList")
    return [p for p in sl if local(p) == "p"] if sl is not None else []


def cell_text(tc) -> str:
    return "\n".join(ParaText(p).text for p in cell_paras(tc))


class Index:
    def __init__(self, pkg: Package):
        self.pkg = pkg
        self.slots: dict[str, Slot] = {}
        self.order: list[str] = []
        self.tables: dict[str, dict] = {}
        self.table_of: dict[int, str] = {}  # id(표 요소) → 표 번호
        self.cell_of: dict[int, str] = {}  # id(칸 요소) → 자리 번호
        pn = tn = 0
        for si, name in enumerate(pkg.sections):
            for el in pkg.roots[name].iter(HP + "p", HP + "tbl"):
                if local(el) == "tbl":
                    tid = f"t{tn}"
                    tn += 1
                    self._add_table(tid, el, si)
                else:
                    where, _ = where_of(el)
                    if where == "cell":
                        continue
                    sid = f"p{pn}"
                    pn += 1
                    self.slots[sid] = Slot(id=sid, kind="para", where=where, el=el, sec=si)
                    self.order.append(sid)

    def _add_table(self, tid, tbl, si):
        self.table_of[id(tbl)] = tid
        cells, grid = {}, {}
        for tr in tbl.findall(HP + "tr"):
            for tc in tr.findall(HP + "tc"):
                try:
                    ci = cell_info(tc, tbl)
                    if not (0 < ci["rowSpan"] * ci["colSpan"] <= 100000 and ci["row"] >= 0 and ci["col"] >= 0):
                        raise ValueError
                except ValueError:
                    raise UserError(f"표 {tid}의 칸 주소·크기 값이 올바른 숫자가 아니어서 읽을 수 없습니다. "
                                    "한글에서 열어 '다른 이름으로 저장'한 파일로 다시 해 보세요.") from None
                cells[(ci["row"], ci["col"])] = (tc, ci)
                for dr in range(ci["rowSpan"]):
                    for dc in range(ci["colSpan"]):
                        grid[(ci["row"] + dr, ci["col"] + dc)] = tc
        # 표가 놓인 곳
        anc = tbl.getparent()
        place = "본문"
        while anc is not None:
            n = local(anc)
            if n == "tc":
                owner = self.cell_of.get(id(anc))
                place = f"{owner} 칸 안" if owner else "다른 표 안"
                break
            if n in CONTAINER_NAMES:
                place = CONTAINER_NAMES[n]
                break
            anc = anc.getparent()
        self.tables[tid] = {"el": tbl, "rows": int(tbl.get("rowCnt", "0")), "cols": int(tbl.get("colCnt", "0")),
                            "cells": cells, "place": place, "sec": si}
        texts = {key: cell_text(tc).strip().replace("\n", " ") for key, (tc, _) in cells.items()}
        rows = int(tbl.get("rowCnt", "0"))
        cols = int(tbl.get("colCnt", "0"))
        head = [grid.get((0, c)) for c in range(cols)]
        # 첫 행이 모두 채워진 3행 이상 표는 '제목 행 + 자료 행' 모양으로 본다
        is_grid = rows >= 3 and cols >= 2 and all(h is not None and cell_text(h).strip() for h in head)

        key_of = {id(v[0]): k for k, v in cells.items()}

        def text_of(el):
            return texts[key_of[id(el)]]

        def fillable(el) -> bool:
            """채울 자리로 보이는 칸(자리표시·누름틀)은 다른 칸의 제목으로 쓰지 않는다."""
            return bool(find_placeholders(text_of(el))) or any(para_fields(p) for p in cell_paras(el))

        left_of = {}  # id(칸) → 그 칸에 붙인 왼쪽 제목(이 칸은 '값 칸')
        for (r, c) in sorted(cells):
            tc, ci = cells[(r, c)]
            label = []
            if is_grid:  # 자료 표: 그 행의 첫 칸(번호·이름 등)을 행 제목으로
                lead = grid.get((r, 0))
                if r > 0 and lead is not None and lead is not tc:
                    t = text_of(lead)
                    if t and len(t) <= 20 and not fillable(lead):
                        label.append("←" + t)
            else:  # 서식 표: '제목 칸 | 값 칸 | 제목 칸 | 값 칸'. 값 칸을 옆 칸의 제목으로 쓰지 않는다
                for cc in range(c - 1, -1, -1):
                    other = grid.get((r, cc))
                    if other is None or other is tc:
                        continue
                    if id(other) in left_of:
                        if not text_of(tc):  # 빈칸이 이어지면 같은 제목 아래의 칸으로 본다
                            label.append(left_of[id(other)])
                        break
                    t = text_of(other)
                    if t and len(t) <= 20 and not fillable(other):
                        label.append("←" + t)
                        break
                if label:
                    left_of[id(tc)] = label[0]
            # 위 칸 제목: 자료 표는 늘, 서식 표는 왼쪽 제목이 없는 '채울 칸'(빈칸·자리표시)에만 붙인다
            if r > 0 and ci["colSpan"] == 1 and (is_grid or (not label and (not text_of(tc) or fillable(tc)))):
                top = grid.get((0, c))
                if top is not None and top is not tc:
                    t = text_of(top)
                    if t and len(t) <= 20:
                        label.append("↑" + t)
            sid = f"{tid}.r{r}.c{c}"
            self.cell_of[id(tc)] = sid
            self.slots[sid] = Slot(id=sid, kind="cell", where=tid, el=tc, table=tid, row=r, col=c,
                                   label=" ".join(label), sec=si)
            self.order.append(sid)

    def slot_text(self, s: Slot) -> str:
        return cell_text(s.el) if s.kind == "cell" else ParaText(s.el).text


# ---------------------------------------------------------------- 정보 계산(서식 표시·예산)

def doc_body_height(pkg: Package) -> int:
    counts = {}
    for n in pkg.sections:
        for r in pkg.roots[n].iter(HP + "run"):
            k = len("".join("".join(t.itertext()) for t in r if local(t) == "t"))
            if k:
                h = pkg.styles.charpr(r.get("charPrIDRef"))["height"]
                counts[h] = counts.get(h, 0) + k
    return max(counts, key=counts.get) if counts else 1000


def t_text(t) -> str:
    return (t.text or "") + "".join(ATOM_CHARS.get(local(k), "") + (k.tail or "") for k in t)


def styled_text(p, styles: Styles, body_h: int) -> str | None:
    """글자 모양과 누름틀을 «빨강|글자», «누름틀|글자»로 표시한 글자. 표시할 것이 없으면 None."""
    segs, marked, open_ = [], False, []  # segs: [표시, 글자, 빈 누름틀인가] · open_: [필드 id, 누름틀인가, 글자가 있었나]
    for r in p:
        if local(r) != "run":
            continue
        base = style_desc(styles.charpr(r.get("charPrIDRef")), body_h)
        for k in r:
            name = local(k)
            if name == "ctrl":
                for x in k:
                    xn = local(x)
                    if xn == "fieldBegin":
                        open_.append([x.get("id"), x.get("type") == "CLICK_HERE", False])
                    elif xn == "fieldEnd":
                        i = next((i for i in range(len(open_) - 1, -1, -1) if open_[i][0] == x.get("beginIDRef")), None)
                        if i is not None:
                            _, click, had = open_.pop(i)
                            if click and not had:
                                segs.append(["누름틀", "", True])
                                marked = True
            elif name == "t":
                txt = t_text(k)
                if not txt:
                    continue
                for f in open_:
                    f[2] = True
                d = ",".join(x for x in ("누름틀" if any(f[1] for f in open_) else "", base) if x)
                marked = marked or bool(d)
                if segs and segs[-1][0] == d and not segs[-1][2]:
                    segs[-1][1] += txt
                else:
                    segs.append([d, txt, False])
    return "".join(f"«{d}|{t}»" if d else t for d, t, _ in segs) if marked else None


def ParaText_run_text(run):
    for t in run:
        if local(t) != "t":
            continue
        if t.text:
            yield t.text
        for k in t:
            yield ATOM_CHARS.get(local(k), "")
            if k.tail:
                yield k.tail


def run_font(p, styles: Styles):
    r = dominant_run(p)
    return styles.charpr(r.get("charPrIDRef") if r is not None else "0")


def char_width(st) -> float:
    return st["height"] * st["ratio"] / 100.0 * (1 + st["spacing"] / 100.0)


def cell_budget(tc, tbl, styles: Styles):
    ci = cell_info(tc, tbl)
    paras = cell_paras(tc)
    st = run_font(paras[0], styles) if paras else styles.charpr("0")
    cw = max(char_width(st), 1.0)
    inner_w = ci["width"] - ci["margin"]["left"] - ci["margin"]["right"]
    per_line = max(inner_w / cw, 1.0)
    lh = styles.line_height(paras[0].get("paraPrIDRef") if paras else None, st["height"])
    inner_h = ci["height"] - ci["margin"]["top"] - ci["margin"]["bottom"]
    lines = max(1, int((inner_h - st["height"]) / lh) + 1) if lh > 0 else 1
    return per_line, lines, lh


def lines_needed(text: str, per_line: float) -> int:
    return sum(max(1, math.ceil(text_units(line) / per_line - 0.05)) for line in text.split("\n"))


def para_layout(p):
    """한글이 저장해 둔 줄 배치(linesegarray). 없으면 None."""
    la = p.find(HP + "linesegarray")
    if la is None:
        return None
    segs = [ls for ls in la if local(ls) == "lineseg"]
    if not segs:
        return None
    first = segs[0]
    return {"lines": len(segs), "width": int(first.get("horzsize", "0")),
            "vert": [int(s.get("vertpos", "0")) for s in segs],
            "size": [int(s.get("vertsize", "0")) + int(s.get("spacing", "0")) for s in segs]}


def slot_placeholders(text: str, el) -> list:
    """글자 무늬(○○, 몇, 00 …)와 누름틀 상태로 찾은 채울 곳. 같은 곳을 두 번 세지 않는다."""
    fields = field_placeholders(el)
    cores = [re.sub(r"[()\s]", "", f.split("'")[1]) for f in fields if "'" in f]
    hits = []
    for _, m in find_placeholders(text):
        k = re.sub(r"[()\s]", "", m)
        if not any(c and (c in k or k in c) for c in cores):  # 누름틀 안내 글자는 누름틀로 한 번만 센다
            hits.append(m)
    return hits + fields


def lone_bullet(text: str) -> bool:
    """'가.' '2)'처럼 항목 기호만 있고 내용이 없는 줄인가"""
    t = text.strip()
    m = BULLET_RE.match(t)
    return bool(m and m.end() == len(t) and not re.match(r"[①-⑳㉠-㉻]", m.group(1)))


def find_placeholders(text: str):
    hits = []
    for rx, name in PLACEHOLDER_RES:
        for m in rx.finditer(text):
            hits.append((name, m.group(0)))
    return hits


def slot_record(idx: Index, s: Slot, body_h: int, full: bool = True) -> dict:
    styles = idx.pkg.styles
    text = idx.slot_text(s)
    rec = {"id": s.id, "kind": "칸" if s.kind == "cell" else "문단", "where": s.where, "text": text}
    if s.kind == "cell":
        tbl = idx.tables[s.table]["el"]
        rec["label"] = s.label or ""
        per_line, lines, _ = cell_budget(s.el, tbl, styles)
        now = lines_needed(text, per_line) if text.strip() else 0
        rec["fit"] = f"약 {per_line:.0f}자×{lines}줄" if now <= lines else f"한 줄 약 {per_line:.0f}자 · 지금 약 {now}줄"
        paras = cell_paras(s.el)
        st = [styled_text(p, styles, body_h) for p in paras]
        marks = [anchor_mark(p, idx.table_of) if is_anchor(p) else None for p in paras]
        if any(st) or (any(marks) and text.strip()):  # 표·그림만 든 문단은 '(표 t3 자리)'로 보여 준다
            rec["styled"] = "\n".join(m or x or ParaText(p).text for m, x, p in zip(marks, st, paras))
        if any(marks) and text.strip():
            rec["text"] = "\n".join(m or ParaText(p).text for m, p in zip(marks, paras))
        fields = [f for p in paras for f in para_fields(p)]
        objs = sorted({o for p in paras for o in para_object_names(p)})
        labs = [re.sub(r"[\s()]", "", x) for x in re.findall(r"[←↑]([^←↑]*)", s.label or "")]
        if objs:
            nested = [tid for tid, t in idx.tables.items() if t["place"].startswith(s.id + " ")]
            rec["note"] = "·".join(objs) + (f"({', '.join(nested)})" if nested else "") + " 들어 있음"
        elif paras and not text.strip():
            h = run_font(paras[0], styles)["height"]
            if h < 500:
                rec["note"] = f"장식용 칸으로 보임, {h / 100:g}pt 글씨"
            elif per_line < 1.6 and not s.label:
                rec["note"] = "장식용 칸으로 보임, 폭이 아주 좁음"
            elif any(x in APPROVAL_LABELS or "결재" in x or "서명" in x for x in labs):
                rec["note"] = "결재·서명 칸, 요청 없으면 비움"
    else:
        lay = para_layout(s.el)
        if lay and lay["width"]:
            st = run_font(s.el, styles)
            rec["fit"] = f"약 {lay['width'] / max(char_width(st), 1):.0f}자/줄, 지금 {lay['lines']}줄"
        sty = styled_text(s.el, styles, body_h)
        if sty:
            rec["styled"] = sty
        fields = para_fields(s.el)
        if para_visible_object(s.el):
            rec["note"] = anchor_mark(s.el, idx.table_of)[1:-1] + ": 글자만 바뀌고 개체는 그대로 남음"
    if fields:
        rec["fields"] = fields
    ph = slot_placeholders(text, s.el)
    if s.kind != "cell" and lone_bullet(text):
        ph.append("빈 항목")
    if ph:
        rec["placeholders"] = ph
    blanks = soft_blanks(text)
    if blanks:
        kinds = list(dict.fromkeys(k for k, _ in blanks))
        rec["hint"] = "·".join(kinds) + "로 보임: 문서에 들어갈 내용이면 채움(손으로 쓰는 칸이면 그대로)"
    return rec


# ---------------------------------------------------------------- 명령: slots

def short(t: str, n: int, total: int | None = None) -> str:
    t = t.replace("\n", "⏎")
    return t if len(t) <= n else t[:n] + f"…(총 {total if total is not None else len(t)}자)"


def short_styled(t: str, n: int) -> str:
    """«빨강|…» 표시가 든 글을 글자 n자까지만. 표시는 글자 수에 넣지 않고, 열린 표시는 닫아 준다."""
    t = t.replace("\n", "⏎")
    out, count, i, inside, cut, seen, later = [], 0, 0, False, None, set(), []
    while i < len(t):
        ch = t[i]
        bar = t.find("|", i, i + 40) if ch == "«" else -1
        if bar > 0 and "»" not in t[i:bar]:
            kinds = [k for k in t[i + 1:bar].split(",") if k in ("빨강", "파랑")]
            if cut is None:
                out.append(t[i:bar + 1])
                seen.update(kinds)
            else:
                later += [k for k in kinds if k not in seen and k not in later]
            i, inside = bar + 1, True
            continue
        if ch == "»" and inside:
            if cut is None:
                out.append(ch)
            i, inside = i + 1, False
            continue
        if count == n and cut is None:
            cut = "".join(out) + ("»" if inside else "")
        if cut is None:
            out.append(ch)
        count += 1
        i += 1
    if cut is None:
        return "".join(out)
    more = f" · 잘린 뒤쪽에 {'·'.join(later)} 글씨 있음" if later else ""
    return cut + f"…(총 {count}자{more})"


def cmd_slots(args):
    pkg = Package(args.file)
    if args.output and (args.output.lower().endswith((".hwpx", ".hwp")) or same_file(args.output, args.file)):
        raise UserError("-o에는 자리 정보를 담을 JSON 파일 이름을 주세요(예: -o slots.json). 양식 파일은 그대로 둡니다.")
    idx = Index(pkg)
    body_h = doc_body_height(pkg)
    recs = [slot_record(idx, idx.slots[sid], body_h) for sid in idx.order]
    if args.output:
        ensure_parent(args.output)
        with open(args.output, "w", encoding="utf-8") as f:
            json.dump({"file": os.path.basename(args.file), "tables": {
                tid: {"rows": t["rows"], "cols": t["cols"], "place": t["place"]} for tid, t in idx.tables.items()},
                "slots": recs}, f, ensure_ascii=False, indent=1)
    n = 9999 if args.full or args.color else 70
    empty_paras = shown = 0
    print(f"문서: {os.path.basename(args.file)}  구역 {len(pkg.sections)}개 · 문단 자리 "
          f"{sum(1 for r in recs if r['kind'] == '문단')}개 · 표 {len(idx.tables)}개")
    print("읽는 법: [번호] 위치 | 지금 글자.  «빨강|글자»=빨간 글자, «굵게|…»=굵은 글자, «누름틀|…»=누름틀 안의 글자, "
          "←/↑=왼쪽/위 칸 제목, ⏎=줄바꿈, ★=채울 자리로 보이는 곳")
    shown_tables = set()
    for r in recs:
        if args.only and not (r["id"] == args.only if args.only in idx.slots else r["id"].startswith(args.only)):
            continue
        if args.find and args.find not in r["text"] and args.find not in r.get("label", ""):
            continue
        if args.color and not any(args.color in a.split(",") and t.strip()
                                  for a, t in STYLE_PART_RE.findall(r.get("styled", ""))):
            continue
        if r["kind"] == "칸" and r["where"] not in shown_tables:
            shown_tables.add(r["where"])
            t = idx.tables[r["where"]]
            print(f"\n── 표 {r['where']} ({t['rows']}행×{t['cols']}열, {t['place']})")
        if r["kind"] == "문단" and not r["text"].strip() and not args.all:
            empty_paras += 1
            continue
        star = "★" if r.get("placeholders") or (r["kind"] == "칸" and not r["text"].strip()
                                                  and not r.get("note")) else ""
        body = r.get("styled") or r["text"]
        body = short_styled(body, n) if body.strip() else ("(글자 없음)" if r.get("note") else "(빈칸)")
        extra = []
        if r.get("label"):
            extra.append(r["label"])
        if r.get("fields"):
            named = [f for f in r["fields"] if f != "누름틀"]
            extra.append("누름틀 " + (",".join(named) if named else f"{len(r['fields'])}개"))
        if r.get("note"):
            extra.append(r["note"])
        if r.get("placeholders"):
            cnt = {}
            for x in r["placeholders"]:
                cnt[x] = cnt.get(x, 0) + 1
            items = [f"{k}×{v}" if v > 1 else k for k, v in cnt.items()]
            extra.append("채울 곳: " + ", ".join(items[:3]) + (" …" if len(items) > 3 else ""))
        if r.get("hint"):
            extra.append(r["hint"])
        head = f"[{r['id']}]{star}"
        where = "" if r["kind"] == "칸" else f" {r['where']} |"
        ex = f" ({'; '.join(extra)})" if extra else ""
        fit = f"  〔{r['fit']}〕" if r.get("fit") and (r["kind"] == "칸" or args.full) \
            and not r.get("note", "").startswith("장식용") else ""
        print(f"{head}{where}{ex} {body}{fit}")
        shown += 1
    if not shown and args.color:
        print(f"\n({args.color} 글씨가 든 자리가 없습니다. 색 이름은 «…» 안에 보이는 대로 씁니다: 빨강, 파랑, 초록, 주황, 노랑, 보라, 회색)")
    elif not shown and (args.find or args.only):
        print("\n(조건에 맞는 자리가 없습니다)")
    if empty_paras:
        print(f"\n(빈 문단 {empty_paras}개는 숨김. --all로 보기)")
    if args.output:
        print(f"\n전체 정보(JSON): {args.output}")


# ---------------------------------------------------------------- 명령: fill

OBJECT_ID_TAGS = {"tbl", "pic", "container", "ole", "equation", "textart", "video", "line", "rect", "ellipse",
                  "arc", "polygon", "curve", "connectLine", "chart"}
# 지우면 흔적(그림 파일, 각주 번호 등)이 남는 것: 이런 것이 든 행·표는 지우지 않는다
DELETE_BLOCKERS = (VISIBLE_OBJECTS - {"tbl"}) | {"footNote", "endNote", "secPr", "header", "footer"}
# 행을 본떠 빈 행을 만들 때 새 행에는 넣지 않는 것(그림·도형·수식·각주)
ROW_STRIP = (VISIBLE_OBJECTS - {"tbl"}) | {"footNote", "endNote"}


def used_ids(root) -> set:
    out = set()
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        for a in ("id", "instid", "instId", "beginIDRef"):
            v = el.get(a)
            if v:
                out.add(v)
    return out


def fresh_id(old: str, taken: set) -> str:
    """문서에 없는 새 번호(같은 입력이면 늘 같은 결과)."""
    n = 0
    while True:
        new = str(zlib.crc32(f"{old}:{n}".encode("utf-8")) & 0x7FFFFFFF or 1)
        if new not in taken:
            taken.add(new)
            return new
        n += 1


def renew_ids(copies, taken: set):
    """복제한 조각(요소 하나나 이어진 요소 목록) 안의 누름틀·개체 번호를 새로 매긴다.
    한 문서에 같은 번호가 둘이면 서로 구별되지 않는다. 누름틀은 시작과 끝이 다른 문단에 있을 수 있어 한꺼번에 본다."""
    roots = copies if isinstance(copies, list) else [copies]
    begins = {}
    for root in roots:
        for el in root.iter(HP + "fieldBegin", HP + "fieldEnd"):
            if local(el) == "fieldBegin" and el.get("id"):
                old = el.get("id")
                new = fresh_id(old, taken)
                begins.setdefault(old, []).append(new)
                el.set("id", new)
                if el.get("fieldid") == old:
                    el.set("fieldid", new)
            elif local(el) == "fieldEnd":
                old = el.get("beginIDRef")
                if begins.get(old):
                    new = begins[old].pop()
                    el.set("beginIDRef", new)
                    if el.get("fieldid") == old:
                        el.set("fieldid", new)
    for root in roots:
        for el in root.iter():
            if local(el) in OBJECT_ID_TAGS:
                for a in ("id", "instid", "instId"):
                    if el.get(a) not in (None, "", "0"):
                        el.set(a, fresh_id(el.get(a), taken))


def row_spec_list(tid: str, items, key: str) -> list:
    items = items if isinstance(items, list) else [items]
    out = []
    for it in items:
        if key == "add_rows":
            if not isinstance(it, dict):
                raise UserError(f'add_rows: {tid}의 값은 {{"after": 3, "count": 2}} 모양이어야 합니다.')
            try:
                out.append((int(it.get("after", -1)), int(it.get("count", 1))))
            except (TypeError, ValueError):
                raise UserError(f"add_rows: {tid}의 after, count는 숫자여야 합니다.")
        else:
            try:
                out.append(int(str(it).lstrip("r")))
            except (TypeError, ValueError):
                raise UserError(f"del_rows: {tid}의 행 번호는 [5, 6]처럼 숫자 목록이어야 합니다.")
    return out


def apply_rows(idx: Index, add_spec: dict, del_spec: dict, report: list):
    """행 추가·삭제. 행 번호는 모두 원본(slots에서 본) 번호로 받고, 아래 행부터 처리한다."""
    add_spec, del_spec = add_spec or {}, del_spec or {}
    for tid in list(add_spec) + [t for t in del_spec if t not in add_spec]:
        if tid not in idx.tables:
            raise UserError(f"add_rows/del_rows: 표 {tid}가 없습니다. 표 번호는 slots 결과의 '── 표 t0' 같은 줄에서 확인하세요.")
        t = idx.tables[tid]
        adds = row_spec_list(tid, add_spec.get(tid, []), "add_rows")
        dels = sorted(set(row_spec_list(tid, del_spec.get(tid, []), "del_rows")))
        ops = [(after, 0, count) for after, count in adds] + [(r, 1, 0) for r in dels]
        taken = used_ids(t["el"].getroottree().getroot())
        for row, kind, count in sorted(ops, key=lambda o: (-o[0], o[1])):
            if kind == 0:
                grown, left_out = add_rows(t, row, count, tid, taken)
                report.append(f"표 {tid}: r{row} 행을 본떠 빈 행 {count}개 추가" +
                              (f"(그 행에 걸친 세로 합침 칸 {grown}개도 함께 늘림)" if grown else "") +
                              (f"(본뜬 행의 그림·도형·각주 {left_out}개는 새 행에 넣지 않음)" if left_out else ""))
            else:
                del_row(t, row, tid)
        if dels:
            report.append(f"표 {tid}: {', '.join('r%d' % r for r in dels)} 행 삭제")


def shift_cellzones(tbl, row: int, delta: int):
    """칸 묶음(cellzone)의 행 범위를 행 추가(delta>0, row 아래에)·삭제(delta=-1, row를)에 맞춘다."""
    for z in list(tbl.iter(HP + "cellzone")):
        try:
            a, b = int(z.get("startRowAddr")), int(z.get("endRowAddr"))
        except (TypeError, ValueError):
            continue
        if delta > 0:
            if a > row:
                a += delta
            if b >= row:
                b += delta
        else:
            if a > row:
                a -= 1
            if b >= row:
                b -= 1
            if b < a:
                z.getparent().remove(z)
                continue
        z.set("startRowAddr", str(a))
        z.set("endRowAddr", str(b))


def table_rows(tbl):
    return tbl.findall(HP + "tr")


def bump(el, attr: str, delta: int, floor: int = 0):
    if el is not None and el.get(attr, "").lstrip("-").isdigit():
        el.set(attr, str(max(int(el.get(attr)) + delta, floor)))


def merged_over(tbl, row: int) -> list:
    """세로로 합쳐진 칸 가운데 row 행에 걸친 것: [(칸, 정보)]"""
    out = []
    for tr in table_rows(tbl):
        for tc in tr.findall(HP + "tc"):
            ci = cell_info(tc, tbl)
            if ci["rowSpan"] > 1 and ci["row"] <= row <= ci["row"] + ci["rowSpan"] - 1:
                out.append((tc, ci))
    return out


def need_cell_addr(tbl, tid: str, what: str):
    if any(tc.find(HP + "cellAddr") is None for tr in table_rows(tbl) for tc in tr.findall(HP + "tc")):
        raise UserError(f"{what}: 표 {tid}의 칸에 자리 정보(cellAddr)가 없어 행을 바꿀 수 없습니다. 한글에서 직접 고치세요.")


def strip_row_objects(row) -> int:
    """복제한 행에서 그림·도형·수식·각주를 뺀다(빈 행에는 넣지 않는다). 뺀 개수를 돌려준다."""
    gone = 0
    for x in [x for x in row.iter() if isinstance(x.tag, str) and local(x) in ROW_STRIP]:
        if not any(a is row for a in x.iterancestors()):
            continue  # 이미 빠진 것 안에 들어 있었다
        parent = x.getparent()
        parent.remove(x)
        gone += 1
        if local(parent) == "ctrl" and len(parent) == 0 and parent.getparent() is not None:
            parent.getparent().remove(parent)
    return gone


def add_rows(t: dict, after: int, count: int, tid: str, taken: set = None):
    """r{after} 행을 본뜬 빈 행을 그 아래에 count개 넣는다. 그 행에 걸친 세로 합침 칸은 함께 늘린다.
    (늘린 합침 칸 수, 새 행 하나에서 뺀 그림·도형 수)를 돌려준다."""
    tbl = t["el"]
    trs = table_rows(tbl)
    if not (0 <= after < len(trs)) or count < 1 or count > 200:
        raise UserError(f"add_rows: {tid}의 after는 0~{len(trs) - 1}, count는 1~200이어야 합니다.")
    need_cell_addr(tbl, tid, "add_rows")
    template = trs[after]
    grow = merged_over(tbl, after)
    growing = {id(tc) for tc, _ in grow}
    own = [tc for tc in template.findall(HP + "tc") if id(tc) not in growing]
    if not own:
        raise UserError(f"add_rows: {tid}의 r{after} 행은 칸이 모두 세로로 합쳐져 있어 본뜰 칸이 없습니다. 다른 행을 고르세요.")
    if taken is None:
        taken = used_ids(tbl.getroottree().getroot())
    row_h = max((cell_info(tc, tbl)["height"] for tc in own), default=0)
    for tr in trs[after + 1:]:
        for tc in tr.findall(HP + "tc"):
            bump(tc.find(HP + "cellAddr"), "rowAddr", count)
    shift_cellzones(tbl, after, count)
    prev, left_out = template, 0
    for k in range(count):
        nt = copy.deepcopy(template)
        for tc, src in zip(nt.findall(HP + "tc"), template.findall(HP + "tc")):
            if id(src) in growing:
                nt.remove(tc)
                continue
            tc.find(HP + "cellAddr").set("rowAddr", str(after + 1 + k))
        left_out = strip_row_objects(nt)
        for tc in nt.findall(HP + "tc"):
            for p in cell_paras(tc)[1:]:
                if not para_has_object(p) and can_delete_para(p):
                    p.getparent().remove(p)
        for p in nt.iter(HP + "p"):  # 칸 안의 표에 든 글자까지 모두 비운다
            ParaText(p).set_text("")
            remove_lineseg(p)
        renew_ids(nt, taken)
        prev.addnext(nt)
        prev = nt
    for tc, _ in grow:
        bump(tc.find(HP + "cellSpan"), "rowSpan", count)
        bump(tc.find(HP + "cellSz"), "height", row_h * count)
    tbl.set("rowCnt", str(int(tbl.get("rowCnt", str(len(trs)))) + count))
    bump(tbl.find(HP + "sz"), "height", row_h * count)
    return len(grow), left_out


def blockers_in(el) -> list:
    names = {"pic": "그림", "ole": "개체", "equation": "수식", "chart": "차트", "footNote": "각주", "endNote": "미주",
             "secPr": "쪽 설정", "header": "머리말", "footer": "꼬리말"}
    return sorted({names.get(local(x), "도형") for x in el.iter() if local(x) in DELETE_BLOCKERS})


def del_row(t: dict, row: int, tid: str):
    """행 하나를 지운다. 그 행에 걸친 세로 합침 칸은 한 행만큼 줄이고, 그 행에서 시작한 합침 칸은 다음 행으로 옮긴다."""
    tbl = t["el"]
    trs = table_rows(tbl)
    if not (0 <= row < len(trs)):
        raise UserError(f"del_rows: {tid}에 r{row} 행이 없습니다(0~{len(trs) - 1}).")
    if len(trs) == 1:
        raise UserError(f'del_rows: {tid}의 마지막 남은 행은 지울 수 없습니다. 표를 통째로 지우려면 "delete": ["{tid}"]를 쓰세요.')
    need_cell_addr(tbl, tid, "del_rows")
    target = trs[row]
    merged = merged_over(tbl, row)
    keep = {id(tc) for tc, _ in merged}
    own = [tc for tc in target.findall(HP + "tc") if id(tc) not in keep]
    if not own:
        raise UserError(f"del_rows: {tid}의 r{row} 행에는 이 행만의 칸이 없습니다(모두 세로로 합쳐진 칸). 한글에서 직접 고치세요.")
    blk = sorted({b for tc in own for b in blockers_in(tc)})
    if blk:
        raise UserError(f"del_rows: {tid}의 r{row} 행에 {josa('·'.join(blk), '이', '가')} 들어 있어 지우지 않습니다. 한글에서 직접 지우세요.")
    row_h = max((cell_info(tc, tbl)["height"] for tc in own), default=0)
    for tr in trs[row + 1:]:
        for tc in tr.findall(HP + "tc"):
            bump(tc.find(HP + "cellAddr"), "rowAddr", -1)
    for tc, ci in merged:
        bump(tc.find(HP + "cellSpan"), "rowSpan", -1, 1)
        bump(tc.find(HP + "cellSz"), "height", -row_h, 1)
        if ci["row"] == row:  # 이 행에서 시작한 합침 칸: 다음 행으로 옮긴다
            nxt = trs[row + 1]
            target.remove(tc)
            after_me = next((x for x in nxt.findall(HP + "tc") if cell_info(x, tbl)["col"] > ci["col"]), None)
            if after_me is not None:
                after_me.addprevious(tc)
            else:
                nxt.append(tc)
    shift_cellzones(tbl, row, -1)
    tbl.remove(target)
    tbl.set("rowCnt", str(int(tbl.get("rowCnt", str(len(trs)))) - 1))
    bump(tbl.find(HP + "sz"), "height", -row_h)


def apply_delete(idx: Index, ids: list, report: list):
    """표(tN)를 통째로, 문단(pN)을 지운다. 다른 작업이 모두 끝난 뒤에 한다."""
    plan = [(k, "tbl", idx.tables[k]["el"]) if k in idx.tables else (k, "para", idx.slots[k].el) for k in ids]
    for k, kind, el in plan:
        if el.getparent() is None or el.getroottree().getroot() is el:
            continue
        if kind == "para":
            if para_visible_object(el):
                raise UserError(f"delete: {k} 문단에는 {josa('·'.join(para_object_names(el)), '이', '가')} 들어 있습니다. "
                                "표를 지우려면 표 번호(t3)를 적으세요. 그림·도형은 한글에서 지우세요.")
            if can_delete_para(el):
                remove_para(el)
                report.append(f"{k}: 문단 삭제")
            else:
                ParaText(el).set_text("")
                report.append(f"{k}: 글자만 비움(누름틀·책갈피나 보이지 않는 조판 부호가 있어 문단은 남김)")
            continue
        blk = blockers_in(el)
        if blk:
            raise UserError(f"delete: 표 {k} 안에 {josa('·'.join(blk), '이', '가')} 들어 있어 지우지 않습니다. 한글에서 직접 지우세요.")
        text = short(" ".join(ParaText(p).text for p in el.iter(HP + "p")).strip(), 30)
        run = el.getparent()
        host = run.getparent()
        tail = el.tail
        run.remove(el)
        if tail and tail.strip():
            run.text = (run.text or "") + tail
        note = ""
        if local(host) == "p":
            remove_lineseg(host)
            if not ParaText(host).text.strip() and can_delete_para(host):
                remove_para(host)
            else:
                note = ", 표가 있던 문단은 남김"
        report.append(f"표 {k} 삭제('{text}'){note}")


def link_parts(sp):
    """하이퍼링크 주소 요소 → (주소 글자, 적힌 그대로의 주소, 뒤에 붙은 옵션).
    Command는 '주소;옵션;…' 꼴이고 주소 안의 ; : \\ 앞에 \\를 붙여 적기도 한다."""
    t = sp.text or ""
    if sp.get("name") != "Command":
        return t, t, ""
    m = re.match(r"((?:\\.|[^;\\])*)(.*)", t, re.S)
    return re.sub(r"\\(.)", r"\1", m.group(1)), m.group(1), m.group(2)


def link_fields(root):
    """하이퍼링크 필드와 그 주소 요소들: [(fieldBegin, [stringParam])]"""
    for fb in root.iter(HP + "fieldBegin"):
        if fb.get("type") == "HYPERLINK":
            sps = [sp for sp in fb.iter(HP + "stringParam") if sp.get("name") in ("Path", "Command") and sp.text]
            if sps:
                yield fb, sps


def link_address(fb) -> str:
    sps = {sp.get("name"): sp for sp in fb.iter(HP + "stringParam") if sp.get("name") in ("Path", "Command") and sp.text}
    sp = sps.get("Path") if "Path" in sps else sps.get("Command")
    return link_parts(sp)[0] if sp is not None else ""


def apply_replace(pkg: Package, mapping: dict, report: list, warns: list):
    """찾을 글자를 모두 한 번에 바꾼다(바꾼 결과를 다시 바꾸지 않는다). 겹치면 긴 것이 먼저다.
    하이퍼링크의 연결 주소는 글자가 아니라 필드 속성에 적혀 있어 따로 찾아 함께 바꾼다."""
    for old, new in mapping.items():
        if not isinstance(old, str) or not old or not isinstance(new, str):
            raise UserError(f"replace의 '{old}' 값이 글자가 아닙니다.")
    news = {k: clean_text(v) for k, v in mapping.items()}
    rx = re.compile("|".join(re.escape(k) for k in sorted(news, key=len, reverse=True)))
    hits, links = dict.fromkeys(news, 0), dict.fromkeys(news, 0)
    for n in pkg.sections:
        root = pkg.roots[n]
        for p in root.iter(HP + "p"):
            found = [(m.start(), m.end(), m.group(0)) for m in rx.finditer(ParaText(p).text)]
            for a, b, key in reversed(found):
                ParaText(p).replace(a, b, news[key])
                hits[key] += 1
        for fb, sps in link_fields(root):
            seen = set()
            for sp in sps:
                plain, raw, rest = link_parts(sp)
                found = [m.group(0) for m in rx.finditer(plain)]
                if not found or any("\n" in news[k] for k in found):
                    continue
                new = rx.sub(lambda m: news[m.group(0)], plain)
                if sp.get("name") == "Command":
                    if "\\" in raw:
                        new = re.sub(r"([\\;:])", r"\\\1", new)
                    elif ";" in new or "\\" in new:
                        continue
                sp.text = new + rest
                seen.update(found)
            for key in seen:
                links[key] += 1
    for old, new in mapping.items():
        if hits[old] or links[old]:
            where = [f"{hits[old]}곳"] if hits[old] else []
            if links[old]:
                where.append(f"링크 주소 {links[old]}곳")
            report.append(f"바꾸기 '{short(old, 30)}' → '{short(new, 30)}': " + " + ".join(where))
        else:
            warns.append(f"바꾸기 '{short(old, 30)}': 문서에서 찾지 못함(띄어쓰기·특수문자를 slots 결과와 똑같이 적었는지 확인)")


STYLE_MARK_RE = re.compile(r"«[^«»|\n]{1,24}\|([^«»]*)»")
STYLE_PART_RE = re.compile(r"«([^«»|\n]{1,24})\|([^«»]*)»")


def unknown_ids(key: str, bad: list, pool: list, tip: str = "") -> UserError:
    hint = []
    for k in bad[:5]:
        near = difflib.get_close_matches(str(k), pool, n=3)
        hint.append(f"{k}(비슷한 번호: {', '.join(near) or '없음'})")
    return UserError(f"{key}: 없는 자리 번호가 있습니다 → " + "; ".join(hint) +
                     "  slots 명령으로 번호를 다시 확인하세요(행을 늘리거나 지웠다면 그 뒤의 번호). " + tip)


def apply_set(idx: Index, mapping: dict, report: list, born: dict):
    plan = [(idx.slots[k], v) for k, v in mapping.items()]  # 요소를 먼저 잡아 두고 고친다
    notes = []
    for s, v in plan:
        if isinstance(v, list):
            v = "\n".join(str(x) for x in v)
        if v is not None and not isinstance(v, str):
            v = str(v)
        if v and STYLE_MARK_RE.search(v):  # slots 화면의 «빨강|…» 표시를 그대로 옮겨 적은 값
            while STYLE_MARK_RE.search(v):
                v = STYLE_MARK_RE.sub(r"\1", v)
            notes.append(f"{s.id}: 값에 든 «…|…» 표시는 떼고 글자만 썼습니다")
        if s.kind == "cell":
            note = set_cell(s, v, idx.pkg.styles)
        else:
            note, made = set_para(s, v, idx.pkg.styles)
            if made:
                born[s.id] = made
        if note:
            notes.append(f"{s.id}: {note}")
    report.append(f"자리 {len(plan)}곳에 새 글자를 씀(set)")
    report.extend(notes)


def apply_black(pkg: Package, idx: Index, ids: list, report: list, born: dict, was: dict = None):
    """색 글씨를 검정·바른 글씨로. 자리는 set을 하기 전의 번호로 받고, set으로 새로 쓴 글자에도 적용한다.
    was(글자를 바꾸기 전의 글자 조각)를 주면 그때와 글자가 달라진 조각만 바꾼다(black_changed)."""
    for sid in ids:
        if sid in idx.tables:
            paras = [p for s in idx.slots.values() if s.table == sid for p in cell_paras(s.el)]
        else:
            s = idx.slots[sid]
            paras = cell_paras(s.el) if s.kind == "cell" else [s.el] + list(born.get(sid, []))
        paras = [p for p in paras if p.getparent() is not None]
        if not paras:
            report.append(f"{sid}: 지운 문단이라 색을 바꿀 글자가 없음")
            continue
        n = quiet = failed = 0
        for p in paras:
            runs = [r for r in p if local(r) == "run"]
            texts = ["".join(ParaText_run_text(r)) for r in runs]
            hot = [was is None or (bool(t.strip()) and was.get(r) != t) for r, t in zip(runs, texts)]

            def beside(i):  # 바뀐 글자 바로 옆의 띄어쓰기인가(채운 빈칸의 여백)
                for step in (-1, 1):
                    j = i + step
                    while 0 <= j < len(runs) and not texts[j]:
                        j += step
                    if 0 <= j < len(runs) and hot[j]:
                        return True
                return False

            for i, (r, txt) in enumerate(zip(runs, texts)):
                if not hot[i] and not (txt and not txt.strip() and beside(i)):
                    continue
                cid = r.get("charPrIDRef")
                if color_name(pkg.styles.charpr(cid)["color"]) not in ("", "흰색"):
                    twin = pkg.black_twin(cid)
                    if twin == cid:
                        failed += 1 if txt.strip() else 0
                        continue
                    r.set("charPrIDRef", twin)
                    if txt.strip():
                        n += 1
                    else:
                        quiet += 1
        only = "바뀐 글자만 " if was is not None else ""
        none = "바뀐 색 글씨가 없음" if was is not None else (
            "보이는 색 글씨는 없음(빈칸·띄어쓰기에 걸린 색만 검정으로)" if quiet else "색 글씨가 없음(이미 검정)")
        report.append(f"{sid}: " + (f"{only}색 글씨를 검정으로(기울임도 풂, {n}조각)" if n else none) +
                      (f", {failed}조각은 바꾸지 못함(한글에서 직접)" if failed else ""))


def set_para(s: Slot, value, styles):
    """문단 하나를 고친다. (알릴 말, 새로 만든 문단들)"""
    p = s.el
    if value is None:
        if can_delete_para(p):
            remove_para(p)
            return None, []
        ParaText(p).set_text("")
        return "글자만 비움(표·그림·누름틀·책갈피나 보이지 않는 조판 부호가 있어 문단은 남김)", []
    pt = ParaText(p)
    lines = clean_text(value).split("\n")
    if len(lines) == 1 or "\n" in pt.text:
        pt.set_text(clean_text(value))
        return None, []
    sibs = [x for x in p.getparent() if local(x) == "p"]
    me = sibs.index(p)
    near = [(i, x, ParaText(x).text) for i, x in enumerate(sibs) if abs(i - me) <= 15 and not para_has_object(x)]
    pt.set_text(lines[0])
    prev, made = p, []
    for line in lines[1:]:
        tmpl = pick_template(line, near, me, styles, para_color(p, styles))
        q = clone_para(tmpl if tmpl is not None else p)
        prev.addnext(q)
        ParaText(q).set_text(line)
        made.append(q)
        prev = q
    return None, made


def set_cell(s: Slot, value, styles):
    tc = s.el
    value = clean_text(value or "")
    paras = cell_paras(tc)
    if not paras:
        raise UserError(f"{s.id}: 칸 안에 문단이 없어 쓸 수 없습니다.")
    if len(paras) == 1 and "\n" in ParaText(paras[0]).text:
        ParaText(paras[0]).set_text(value)
        return None
    if fill_paras(paras, value.split("\n"), tc.find(HP + "subList"), styles):
        return ("칸 안의 표·그림은 제자리에 두고 글을 그 앞뒤로 나눠 썼습니다(어느 글이 앞이고 뒤인지 정하려면 "
                "slots에서 본 '(표 … 자리)' 줄을 새 글의 그 자리에 그대로 넣으세요)")
    return None


VALUE_KEYS = (("add_rows", dict, "{...}"), ("del_rows", dict, "{...}"), ("replace", dict, "{...}"),
              ("set", dict, "{...}"), ("black", list, "[...]"), ("black_changed", list, "[...]"),
              ("delete", list, "[...]"))


def load_values(path: str) -> dict:
    with open(path, "rb") as f:
        raw = f.read()
    text = None
    for enc in (("utf-16",) if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else ("utf-8-sig", "cp949")):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            pass
    if text is None:
        raise UserError("값 파일의 글자 인코딩을 알 수 없습니다. UTF-8로 저장해 주세요.")
    try:
        values = json.loads(text)
    except json.JSONDecodeError as exc:
        raise UserError(f"값 파일(JSON) 형식이 틀렸습니다: {exc}")
    except RecursionError:
        raise UserError("값 파일의 괄호가 너무 깊게 겹쳐 있습니다.")
    if not isinstance(values, dict):
        raise UserError('값 파일은 {"replace": {...}, "set": {...}} 처럼 중괄호로 감싼 묶음이어야 합니다.')
    for key, typ, shape in VALUE_KEYS:
        if key in values and values[key] is not None and not isinstance(values[key], typ):
            raise UserError(f'값 파일의 "{key}" 항목은 {shape} 모양이어야 합니다.')
    extra = set(values) - {k for k, _, _ in VALUE_KEYS}
    if extra:
        raise UserError(f"값 파일에 모르는 항목이 있습니다: {sorted(extra)}. "
                        "add_rows/del_rows/replace/set/black/black_changed/delete만 씁니다.")

    def plain(x):
        return isinstance(x, (str, int, float)) and not isinstance(x, bool)

    for k, v in (values.get("set") or {}).items():
        if not (v is None or plain(v) or (isinstance(v, list) and all(plain(x) for x in v))):
            raise UserError(f'set: "{k}"의 값은 글자여야 합니다(여러 줄이면 "첫 줄\\n둘째 줄"이나 ["첫 줄", "둘째 줄"], '
                            "문단을 지우려면 null).")
    for k, v in (values.get("replace") or {}).items():
        if not k or not isinstance(v, str):
            raise UserError(f'replace: "{short(k, 30)}"의 값은 글자여야 합니다(지우려면 빈 글자 "").')
    for key in ("black", "black_changed", "delete"):
        for x in values.get(key) or []:
            if not isinstance(x, str):
                raise UserError(f'{key}: 자리 번호는 ["p5", "t0.r1.c2"]처럼 따옴표로 감싼 글자의 목록이어야 합니다'
                                f"(받은 것: {short(json.dumps(x, ensure_ascii=False), 40)}).")
    return values


def apply_values(pkg: Package, values: dict):
    """값 묶음을 문서에 적용한다. (한 일 목록, 적용되지 않은 것 목록, 바뀐 곳 기록)
    set·black·delete의 자리 번호는 모두 '행을 늘리고 줄이고 replace까지 한 뒤'의 번호로 한꺼번에 읽는다."""
    report, warns = [], []
    idx0 = Index(pkg)
    before = {sid: idx0.slot_text(s) for sid, s in idx0.slots.items()}
    if values.get("add_rows") or values.get("del_rows"):
        apply_rows(idx0, values.get("add_rows"), values.get("del_rows"), report)
    partly = list(values.get("black_changed") or [])
    was = None  # 글자를 바꾸기 전의 글자 조각들: 무엇이 바뀌었는지 가려내는 데 쓴다
    if partly:
        was = {r: "".join(ParaText_run_text(r)) for root in pkg.roots.values() for r in root.iter(HP + "run")}
    if values.get("replace"):
        apply_replace(pkg, values["replace"], report, warns)
    idx = Index(pkg)
    sets = values.get("set") or {}
    blacks, doomed = list(values.get("black") or []), list(values.get("delete") or [])
    pool = list(idx.slots)
    bad = [k for k in sets if k not in idx.slots]
    if bad:
        raise unknown_ids("set", bad, pool)
    for key, ids in (("black", blacks), ("black_changed", partly)):
        bad = [k for k in ids if k not in idx.slots and k not in idx.tables]
        if bad:
            raise unknown_ids(key, bad, pool + list(idx.tables))
    bad = [k for k in doomed if not (k in idx.tables or (k in idx.slots and idx.slots[k].kind == "para"))]
    if bad:
        raise unknown_ids("delete", bad, list(idx.tables) + [k for k in pool if k.startswith("p")],
                          'delete에는 표 번호(t3)나 문단 번호(p12)만 씁니다. 칸을 비우려면 "set": {"t0.r1.c1": ""}, '
                          "행을 지우려면 del_rows를 쓰세요.")
    hit = [k for k in sets if k in doomed or any(k.startswith(d + ".") for d in doomed)]
    if hit:
        raise UserError(f"set과 delete에 같은 자리가 있습니다: {hit[:5]}. 지울 자리는 set에서 빼세요.")
    born = {}  # set으로 여러 줄을 써서 새로 생긴 문단: {자리 번호: [문단]}
    if sets:
        apply_set(idx, sets, report, born)
    if blacks:
        apply_black(pkg, idx, blacks, report, born)
    if partly:
        apply_black(pkg, idx, [k for k in partly if k not in blacks], report, born, was)
    if doomed:
        apply_delete(idx, doomed, report)
    return report, warns, make_trace(pkg, idx0, before, idx, born)


def change_text(a: str, b: str, width: int = 100) -> str:
    """바뀐 부분을 앞뒤 글자와 함께 보여 준다(긴 글에서 어디가 바뀌었는지 보이게)."""
    a, b = a.replace("\n", "⏎"), b.replace("\n", "⏎")
    if not a.strip() and not b.strip():
        return "(띄어쓰기만 있던 자리) → (비움)" if not b else "(빈칸의 띄어쓰기만 바뀜)"
    if not a.strip():
        return f"(빈칸) → '{short(b, width - 10)}'"
    if not b.strip():
        return f"'{short(a, width - 10)}' → (비움)"
    if len(a) + len(b) <= width:
        return f"'{a}' → '{b}'"
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    spots = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        if spots and i1 - spots[-1][1] <= 3:
            spots[-1][1], spots[-1][3] = i2, j2
        else:
            spots.append([i1, i2, j1, j2])
    if sm.ratio() < 0.4 or len(spots) > 4:  # 거의 새로 쓴 글
        return f"'{short(a, 30)}' → '{short(b, width - 40)}'"
    for k, sp in enumerate(spots):  # 낱말 중간에서 끊지 않게 앞뒤의 붙은 글자까지 넓힌다(2025 → 2026)
        lo = spots[k - 1][1] if k else 0
        hi = spots[k + 1][0] if k + 1 < len(spots) else len(a)
        n = 0
        while n < 12 and sp[0] - n > lo and not a[sp[0] - n - 1].isspace():
            n += 1
        sp[0], sp[2] = sp[0] - n, sp[2] - n
        n = 0
        while n < 12 and sp[1] + n < hi and not a[sp[1] + n].isspace():
            n += 1
        sp[1], sp[3] = sp[1] + n, sp[3] + n
    out, shown = [], 0  # shown: 원본 글자를 어디까지 보여 줬는지
    for k, (i1, i2, j1, j2) in enumerate(spots):
        old, new = short(a[i1:i2], 30), short(b[j1:j2], 60)
        what = f"{old} → {new}" if old and new else (f"추가: {new}" if new else f"삭제: {old}")
        start = max(i1 - 8, shown)
        if start > shown and not a[start - 1].isspace():  # 앞뒤 글도 낱말 중간에서 끊지 않는다
            cut = next((x + 1 for x in range(start, i1) if a[x].isspace()), None)
            start = cut if cut is not None else start
        stop = min(i2 + 8, spots[k + 1][0] if k + 1 < len(spots) else len(a))
        if stop < len(a) and not a[stop].isspace() and (k + 1 == len(spots) or stop < spots[k + 1][0]):
            cut = next((x for x in range(stop, i2, -1) if a[x - 1].isspace()), None)
            stop = cut if cut is not None else stop
        out.append(("…" if start > shown else "") + a[start:i1] + f"【{what}】" + a[i2:stop])
        shown = stop
    return "".join(out) + ("…" if shown < len(a) else "") + f"  (전체 {len(b)}자)"


def make_trace(pkg: Package, idx0: Index, before: dict, idx: Index, born: dict) -> dict:
    """값 파일을 적용하면서 실제로 달라진 곳. 번호는 값 파일에서 쓴 번호(set·black·delete의 기준)로 적는다.
    요소를 직접 따라가므로 어느 자리가 무엇이 되었는지 정확하다."""
    final = Index(pkg)
    orig_of = {id(s.el): sid for sid, s in idx0.slots.items()}
    mid_of = {id(s.el): sid for sid, s in idx.slots.items()}
    born_of = {id(q): sid for sid, qs in born.items() for q in qs}
    lines, old_of, label_of, alive = [], {}, {}, set()
    for fid in final.order:
        s = final.slots[fid]
        key, text = id(s.el), final.slot_text(s)
        orig, mid = orig_of.get(key), mid_of.get(key)
        if orig is not None:
            alive.add(orig)
            old_of[fid] = orig
            label_of[fid] = mid or orig
            if before[orig] != text:
                lines.append(f"  {mid or orig}: " + change_text(before[orig], text))
        elif mid is not None:
            label_of[fid] = mid
            if text.strip():
                lines.append(f"  {mid}: (새 행) '{short(text, 70)}'")
        else:
            label_of[fid] = f"{born_of.get(key, fid)} 아래 새 문단"
            lines.append(f"  {label_of[fid]}: '{short(text, 70)}'")
    rows, tables, blank = {}, {}, []
    for sid in idx0.order:
        if sid in alive:
            continue
        s = idx0.slots[sid]
        top, under = s.el, s.el  # under: 떼어 낸 조각 바로 아래의 요소
        while top.getparent() is not None:
            top, under = top.getparent(), top
        name = local(top)
        if name == "tr":
            row = idx0.slots.get(idx0.cell_of.get(id(under), ""))
            if row is not None:
                rows.setdefault((row.table, row.row), [])
                if under is s.el and before[sid].strip():
                    rows[(row.table, row.row)].append(before[sid].strip().replace("\n", " "))
        elif name == "tbl":
            tid = idx0.table_of.get(id(top))
            tables.setdefault(tid, [])
            if s.table == tid and before[sid].strip():
                tables[tid].append(before[sid].strip().replace("\n", " "))
        elif s.kind == "para":
            label = mid_of.get(id(s.el), sid)
            if before[sid].strip():
                lines.append(f"  {label}: (문단 삭제) '{short(before[sid], 70)}'")
            else:
                blank.append(label)
    for (tid, r), texts in rows.items():
        lines.append(f"  원본 {tid}.r{r} 행: (행 삭제) " + (f"'{short(' | '.join(texts), 70)}'" if texts else "빈 행"))
    for tid, texts in tables.items():
        lines.append(f"  표 {tid}: (표 삭제) '{short(' | '.join(texts), 70)}'")
    if blank:
        lines.append(f"  빈 문단 {len(blank)}개 삭제(지운 표가 놓여 있던 문단 등): {', '.join(blank[:10])}" +
                     (" …" if len(blank) > 10 else ""))
    return {"slots": [(fid, final.slot_text(final.slots[fid])) for fid in final.order], "lines": lines,
            "old_of": old_of, "label_of": label_of}


def cmd_fill(args):
    pkg = Package(args.form)
    if same_file(args.form, args.output):
        raise UserError("결과 파일 이름을 원본과 다르게 정하세요(원본은 그대로 둡니다).")
    if not args.output.lower().endswith(".hwpx"):
        raise UserError("결과 파일 이름은 .hwpx로 끝나야 합니다(예: 결과.hwpx).")
    values = load_values(args.values)
    report, warns, trace = apply_values(pkg, values)
    expect = struct_counts(pkg)
    changed = pkg.save(args.output, keep_preview=args.keep_preview)
    print(f"저장: {args.output}  (바뀐 파일 조각: {', '.join(changed) or '없음'})")
    for line in report:
        print("  - " + line)
    print()
    ok = run_check(args.form, args.output, args.forbid or [], args.require or [], warns, expect, trace)
    return 0 if ok else 3


# ---------------------------------------------------------------- 명령: check

STRUCT_TAGS = ("tbl", "tr", "tc", "pic", "container", "rect", "ellipse", "line", "arc", "polygon", "curve",
               "connectLine", "textart", "equation", "ole", "video", "chart", "secPr", "colPr", "header", "footer",
               "fieldBegin", "fieldEnd", "bookmark", "footNote", "endNote", "autoNum", "newNum", "pageNum",
               "pageHiding", "memo", "drawText", "caption")
STRUCT_NAMES = {"tbl": "표", "tr": "표 행", "tc": "표 칸", "pic": "그림", "container": "묶음 개체", "rect": "사각형",
                "ellipse": "타원", "line": "선", "equation": "수식", "ole": "개체", "chart": "차트", "secPr": "쪽 설정",
                "colPr": "단 설정", "header": "머리말", "footer": "꼬리말", "fieldBegin": "누름틀·필드 시작",
                "fieldEnd": "누름틀·필드 끝", "bookmark": "책갈피", "footNote": "각주", "endNote": "미주",
                "autoNum": "자동 번호", "pageNum": "쪽 번호", "drawText": "글상자", "caption": "캡션", "memo": "메모"}


def struct_counts(pkg: Package) -> dict:
    c = {k: 0 for k in STRUCT_TAGS}
    for n in pkg.sections:
        for el in pkg.roots[n].iter():
            name = local(el)
            if name in c and el.tag.startswith(HP):
                c[name] += 1
    return c


def page_size(page):
    """(너비, 높이). 가로 방향(NARROWLY)인데 세로 종이 크기로 적혀 있으면 뒤바꿔 읽는다."""
    w, h = int(page.get("width")), int(page.get("height"))
    if page.get("landscape") == "NARROWLY" and w < h:
        w, h = h, w
    return w, h


def section_free_space(pkg: Package, si: int):
    """원본 줄 배치로 마지막 쪽의 남은 높이(HWPUNIT)와 쪽 수를 어림한다."""
    root = pkg.roots[pkg.sections[si]]
    page = root.find(".//" + HP + "pagePr")
    if page is None:
        return None
    mg = page.find(HP + "margin")
    try:
        body_h = page_size(page)[1] - sum(int(mg.get(k, "0")) for k in ("top", "bottom", "header", "footer"))
    except (TypeError, ValueError, AttributeError):
        return None
    pages, last_bottom, prev = 1, 0, -1
    reliable, seen = True, False
    for p in root:
        if local(p) != "p":
            continue
        lay = para_layout(p)
        if p.get("pageBreak") == "1" and prev >= 0:
            pages += 1
            prev = -1
        if not lay:
            if ParaText(p).text.strip() or para_visible_object(p):
                reliable = False  # 줄 배치 정보가 없는 문단(한글로 저장하지 않은 파일)
            continue
        seen = True
        for tbl in p.iter(HP + "tbl"):
            pos = tbl.find(HP + "pos")
            if pos is not None and pos.get("treatAsChar") == "0":
                reliable = False  # 글자처럼 취급하지 않는 표는 줄 배치에 높이가 안 잡힌다
            if lay["vert"][0] + table_height_estimate(tbl, pkg.styles) > body_h:
                reliable = False  # 여러 쪽에 걸친 표
        for v, s in zip(lay["vert"], lay["size"]):
            if v < prev:
                pages += 1
            prev = v
            last_bottom = v + s
    return {"pages": pages, "free": max(body_h - last_bottom, 0), "body_h": body_h,
            "reliable": reliable and seen}


def cell_overflow_warnings(oi: Index, ni: Index, styles: Styles, old_of: dict = None, nm=str):
    """바뀐 칸이 원래 칸 크기보다 길어졌는지 어림한다. old_of: {결과의 자리 번호: 원본의 자리 번호}"""
    warns = []
    for sid in ni.order:
        s = ni.slots[sid]
        if s.kind != "cell":
            continue
        new_t = ni.slot_text(s)
        old = old_of.get(sid) if old_of is not None else sid
        old_t = oi.slot_text(oi.slots[old]) if old in oi.slots else ""
        if old_t == new_t or not new_t.strip():
            continue
        per_line, cap, _ = cell_budget(s.el, ni.tables[s.table]["el"], styles)
        need = lines_needed(new_t, per_line)
        had = lines_needed(old_t, per_line) if old_t.strip() else 1
        if need > cap and need > had:
            warns.append(f"{nm(sid)}: 약 {need}줄 필요(칸은 {cap}줄 크기) → 칸·행 높이가 늘어납니다"
                         + (f" [{s.label}]" if s.label else ""))
    return warns


def page_body_width(root) -> int:
    page = root.find(".//" + HP + "pagePr")
    try:
        mg = page.find(HP + "margin")
        return page_size(page)[0] - int(mg.get("left", "0")) - int(mg.get("right", "0"))
    except (AttributeError, TypeError, ValueError):
        return 42520


def table_height_estimate(tbl, styles: Styles, depth: int = 0) -> float:
    """표 높이 어림: 행마다 가장 큰 칸(적어 둔 높이와 글자·안에 든 표가 차지할 높이 중 큰 쪽)."""
    rows = {}
    for tr in tbl.findall(HP + "tr"):
        for tc in tr.findall(HP + "tc"):
            ci = cell_info(tc, tbl)
            if ci["rowSpan"] != 1:
                continue
            per_line, _, lh = cell_budget(tc, tbl, styles)
            need = ci["margin"]["top"] + ci["margin"]["bottom"]
            for p in cell_paras(tc):
                inner = [x for r in p if local(r) == "run" for x in r if local(x) == "tbl"]
                text = ParaText(p).text
                if text.strip() or not inner:
                    need += lines_needed(text, per_line) * lh
                if depth < 4:
                    need += sum(table_height_estimate(x, styles, depth + 1) for x in inner)
            rows[ci["row"]] = max(rows.get(ci["row"], 0), ci["height"], need)
    return sum(rows.values())


def section_height_estimate(pkg: Package, si: int) -> float:
    """같은 방법으로 원본·결과의 본문 높이를 어림한다(차이만 쓴다)."""
    root = pkg.roots[pkg.sections[si]]
    width = page_body_width(root)
    total = 0.0
    for p in root:
        if local(p) != "p":
            continue
        st = run_font(p, pkg.styles)
        lh = pkg.styles.line_height(p.get("paraPrIDRef"), st["height"])
        text = ParaText(p).text
        per_line = max(width / max(char_width(st), 1), 1)
        total += lines_needed(text, per_line) * lh
        for tbl in p.iter(HP + "tbl"):
            if tbl.getparent() is not None and local(tbl.getparent()) == "run" and tbl.getparent().getparent() is p:
                total += table_height_estimate(tbl, pkg.styles)
    return total


def collect_text(idx: Index) -> str:
    return "\n".join(idx.slot_text(idx.slots[s]) for s in idx.order)


REF_ATTRS = {"charPrIDRef": "charPr", "paraPrIDRef": "paraPr", "styleIDRef": "style", "borderFillIDRef": "borderFill"}
REF_NAMES = {"charPr": "글자 모양", "paraPr": "문단 모양", "style": "스타일", "borderFill": "테두리·배경"}


def xml_head(data: bytes) -> bytes:
    """XML 선언과 뿌리 요소의 여는 태그(이름공간 선언이 여기 있다)."""
    m = re.match(rb"(?:\xef\xbb\xbf)?\s*(?:<\?xml[^>]*\?>\s*)?<[^>]*>", data or b"")
    # 따옴표 종류·빈칸 차이는 같은 것으로 본다(다시 쓰면 달라질 수 있다)
    return re.sub(rb"\s+", b" ", m.group(0).replace(b"'", b'"')).replace(b" >", b">") if m else b""


def para_stream_bound(p) -> int:
    """문단의 글자 흐름 길이(한글 내부 단위)의 넉넉한 위쪽 어림."""
    n = 1
    for r in p:
        if local(r) != "run":
            continue
        for k in r:
            if local(k) == "t":
                n += len("".join(k.itertext()).encode("utf-16-le")) // 2 + 8 * sum(1 for _ in k.iterdescendants())
            else:
                n += 8 * (1 + len(k))
    return n


def para_width(p, styles) -> float:
    """문단 글자를 한 줄로 늘어놓은 너비의 어림(HWPUNIT)."""
    w = 0.0
    for r in p:
        if local(r) == "run":
            txt = "".join(ParaText_run_text(r)).replace("\t", "").replace("\n", "")
            w += text_units(txt) * char_width(styles.charpr(r.get("charPrIDRef")))
    return w


def tag_names(pkg: Package) -> set:
    return {el.tag for n in pkg.sections for el in pkg.roots[n].iter() if isinstance(el.tag, str)}


def integrity_issues(pkg: Package) -> dict:
    """문서 짜임새의 어긋남 {식별 글자: 설명}. 원본에도 있던 것은 빼고 새로 생긴 것만 문제로 삼는다."""
    issues = {}
    defs = None
    hb = pkg.files.get("Contents/header.xml")
    if hb:
        try:
            hroot, _ = parse_xml(hb)
        except etree.XMLSyntaxError:
            hroot = None
            issues["header:xml"] = "header.xml을 읽을 수 없음"
        if hroot is not None:
            defs = {k: set() for k in REF_NAMES}
            for el in hroot.iter():
                if not isinstance(el.tag, str):
                    continue
                n = local(el)
                if n in defs and el.tag.startswith(HH) and el.get("id") is not None:
                    defs[n].add(el.get("id"))
                cnt = el.get("itemCnt")
                real = sum(1 for c in el if isinstance(c.tag, str))
                if cnt is not None and cnt.isdigit() and int(cnt) != real:
                    issues[f"header:itemCnt:{n}"] = f"header.xml의 {n} 개수 표시({cnt})가 실제({real})와 다름"
    tn, seen_tbl = 0, {}
    for si, name in enumerate(pkg.sections):
        opened, seen, dup, orphan, stale = {}, set(), 0, 0, 0
        for el in pkg.roots[name].iter():
            if not isinstance(el.tag, str):
                continue
            n = local(el)
            if defs is not None:
                for a, kind in REF_ATTRS.items():
                    v = el.get(a)
                    if v is not None and v not in defs[kind] and v != "4294967295":
                        issues[f"ref:{a}={v}"] = f"없는 {REF_NAMES[kind]} 번호를 가리킴({a}={v})"
            if n == "fieldBegin":
                fid = el.get("id") or ""
                opened[fid] = opened.get(fid, 0) + 1
                dup += fid in seen
                seen.add(fid)
            elif n == "fieldEnd":
                ref = el.get("beginIDRef") or ""
                if opened.get(ref, 0) > 0:
                    opened[ref] -= 1
                else:
                    orphan += 1
            elif n == "p":
                la = el.find(HP + "linesegarray")
                if la is not None and len(la):
                    try:
                        last = max(int(x.get("textpos") or 0) for x in la)
                        room = sum(int(x.get("horzsize") or 0) for x in la)
                    except ValueError:
                        last = room = 0
                    # 글자가 줄어 줄 시작 위치가 문단 끝을 넘었거나, 글자가 늘어 적어 둔 줄들에 다 들어갈 수 없으면 낡은 정보다
                    stale += last > para_stream_bound(el) or (room > 0 and para_width(el, pkg.styles) > room * 1.5 + 3000)
            elif n == "tbl":
                tid = f"t{tn}"
                tn += 1
                base = el.get("id") or "-"
                seen_tbl[base] = seen_tbl.get(base, 0) + 1
                for kind, msg in table_issues(el):
                    issues[f"tbl:{base}:{seen_tbl[base]}:{kind}"] = f"표 {tid}: {msg}"
        unclosed = sum(opened.values())
        if unclosed:
            issues[f"field:unclosed:{si}:{unclosed}"] = f"끝 표시가 없는 누름틀·필드 {unclosed}개"
        if orphan:
            issues[f"field:orphan:{si}:{orphan}"] = f"시작 표시가 없는 누름틀·필드 끝 {orphan}개"
        if dup:
            issues[f"field:dup:{si}:{dup}"] = f"번호가 겹치는 누름틀·필드 {dup}개"
        if stale:
            issues[f"lineseg:{si}:{stale}"] = f"줄 배치 정보가 글자 수와 맞지 않는 문단 {stale}곳(한글에서 글자가 겹쳐 보일 수 있음)"
    return issues


def table_issues(tbl) -> list:
    out = []
    trs = table_rows(tbl)
    try:
        rows, cols = int(tbl.get("rowCnt", "-1")), int(tbl.get("colCnt", "-1"))
    except ValueError:
        return [("cnt", "행·열 수 표시가 숫자가 아님")]
    if rows != len(trs):
        out.append(("rowCnt", f"행 수 표시({rows})와 실제 행 수({len(trs)})가 다름"))
    occ, overlap, outside, misrow, nopara = set(), 0, 0, 0, 0
    for ri, tr in enumerate(trs):
        for tc in tr.findall(HP + "tc"):
            try:
                ci = cell_info(tc, tbl)
            except ValueError:
                out.append(("addr", "칸 주소가 숫자가 아님"))
                continue
            misrow += ci["row"] != ri
            nopara += not cell_paras(tc)
            if ci["rowSpan"] < 1 or ci["colSpan"] < 1 or ci["rowSpan"] * ci["colSpan"] > 100000:
                outside += 1
                continue
            for dr in range(ci["rowSpan"]):
                for dc in range(ci["colSpan"]):
                    key = (ci["row"] + dr, ci["col"] + dc)
                    overlap += key in occ
                    outside += not (0 <= key[0] < max(rows, len(trs)) and 0 <= key[1] < cols)
                    occ.add(key)
    holes = sum(1 for r in range(len(trs)) for c in range(max(cols, 0)) if (r, c) not in occ)
    if misrow:
        out.append(("rowAddr", f"행 번호가 놓인 행과 다른 칸 {misrow}개"))
    if overlap:
        out.append(("overlap", f"서로 겹치는 칸 자리 {overlap}곳"))
    if outside:
        out.append(("outside", f"표 범위를 벗어난 칸 자리 {outside}곳"))
    if holes:
        out.append(("holes", f"칸이 빠진 자리 {holes}곳"))
    if nopara:
        out.append(("nopara", f"문단이 없는 칸 {nopara}개"))
    return out


_CACHE = {}


def cached(kind: str, path: str, make):
    try:
        key = (kind, os.path.abspath(path), os.path.getmtime(path), os.path.getsize(path))
    except OSError:
        return make()
    if key not in _CACHE:
        _CACHE[key] = make()
    return _CACHE[key]


def link_texts(pkg: Package) -> dict:
    """하이퍼링크마다 {필드 번호: (보이는 글자, 눌렀을 때 가는 주소)}"""
    out = {}
    for n in pkg.sections:
        for p in pkg.roots[n].iter(HP + "p"):
            pt = None
            for r in p:
                if local(r) == "run" and r.find(HP + "ctrl/" + HP + "fieldBegin") is not None:
                    pt = ParaText(p)
                    break
            for f in (pt.fields if pt else []):
                if f["begin"].get("type") == "HYPERLINK" and f["b"] is not None:
                    out[f["id"]] = (pt.text[f["a"]:f["b"]], link_address(f["begin"]))
    return out


def hidden_texts(pkg: Package) -> list:
    """자리 번호가 없어 이 도구로는 고칠 수 없는 곳의 글자: [(곳, 글자)]"""
    out = []
    for name in sorted(pkg.files):
        if re.search(r"(?i)masterpage\d*\.xml$", name):
            try:
                root, _ = parse_xml(pkg.files[name])
            except (etree.XMLSyntaxError, UserError):
                continue
            out.append(("바탕쪽", "\n".join(ParaText(p).text for p in root.iter(HP + "p"))))
    for n in pkg.sections:
        for el in pkg.roots[n].iter(HP + "script"):
            if el.text:
                out.append(("수식", el.text))
    return out


def guess_changes(a: list, b: list):
    """원본·결과의 자리 목록 [(번호, 글자)]만 보고 바뀐 곳을 어림한다(값 파일이 없을 때).
    (보여 줄 줄 목록, {결과 번호: 원본 번호})"""
    sm = difflib.SequenceMatcher(a=[t for _, t in a], b=[t for _, t in b], autojunk=False)
    lines, old_of = [], {}
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            for d in range(i2 - i1):
                old_of[b[j1 + d][0]] = a[i1 + d][0]
            continue
        olds, news = list(range(i1, i2)), list(range(j1, j2))
        pairs, used = {}, set()
        if len(olds) == len(news) and [a[i][0] for i in olds] == [b[j][0] for j in news]:
            pairs = dict(zip(news, olds))  # 번호가 그대로면 같은 자리다
        else:
            for oi_ in olds:  # 비슷한 것끼리 짝짓기
                best, best_r = None, 0.3
                for nj in news:
                    if nj in used:
                        continue
                    r = difflib.SequenceMatcher(None, a[oi_][1], b[nj][1], autojunk=False).ratio()
                    if r > best_r:
                        best, best_r = nj, r
                if best is not None:
                    pairs[best] = oi_
                    used.add(best)
            rest_o = [x for x in olds if x not in set(pairs.values())]
            rest_n = [x for x in news if x not in pairs]
            for x in list(rest_o):  # 같은 자리 번호끼리
                y = next((y for y in rest_n if b[y][0] == a[x][0]), None)
                if y is not None:
                    pairs[y] = x
                    rest_o.remove(x)
                    rest_n.remove(y)
            if len(rest_o) == len(rest_n):
                pairs.update(zip(rest_n, rest_o))
        paired_old = set(pairs.values())
        for nj in news:
            if nj in pairs:
                old_of[b[nj][0]] = a[pairs[nj]][0]
                lines.append(f"  {b[nj][0]}: " + change_text(a[pairs[nj]][1], b[nj][1]))
            elif b[nj][1].strip():
                lines.append(f"  {b[nj][0]}: (새로 생김) '{short(b[nj][1], 70)}'")
        gone = [x for x in olds if x not in paired_old]
        blank = [a[x][0] for x in gone if not a[x][1].strip()]
        for x in gone:
            if a[x][1].strip():
                lines.append(f"  원본 {a[x][0]}: (없어짐) '{short(a[x][1], 70)}'")
        if blank:
            lines.append(f"  원본의 빈 자리 {len(blank)}개 없어짐: {', '.join(blank[:8])}" + (" …" if len(blank) > 8 else ""))
    return lines, old_of


def colored_slots(idx: Index, styles: Styles) -> list:
    """빨강·파랑 글씨가 든 자리: [('p3', [['빨강', '예시…'], ['파랑', '…']])]"""
    out = []
    for sid in idx.order:
        sl = idx.slots[sid]
        spots = []  # [색, 글자]: 같은 색으로 이어진 글자는 한 군데로 센다
        for p in (cell_paras(sl.el) if sl.kind == "cell" else [sl.el]):
            last = None
            for r in p:
                if local(r) != "run":
                    continue
                txt = "".join(ParaText_run_text(r))
                if not txt.strip():
                    continue
                cn = color_name(styles.charpr(r.get("charPrIDRef"))["color"])
                if cn not in ("빨강", "파랑"):
                    last = None
                elif cn == last:
                    spots[-1][1] += txt
                else:
                    spots.append([cn, txt])
                    last = cn
        if spots:
            out.append((sid, spots))
    return out


VALUE_RE = re.compile(
    r"(?<![\d.])(?:20\d\d\s*[.년]\s*\d{1,2}\s*[.월]\s*\d{1,2}\s*[.일]?|20\d\d\s*[.년]\s*\d{1,2}\s*[.월]?|"
    r"20\d\d\s*(?:학년도|년)|"
    r"\d{1,2}\s*월\s*\d{1,2}\s*일|\d{1,2}\.\s*\d{1,2}\.|\d{1,2}:\d{2}|\d[\d,]*\s*원)")


def kept_values(a: list, b: list, old_of: dict) -> list:
    """날짜·시간·금액을 고친 작업(작년 문서를 올해 것으로 등)에서, 원본 값 그대로 남은 날짜·시간·금액.
    [(결과 자리 번호, [값…])]. 그런 값을 하나도 고치지 않은 작업(빈 양식 채우기)이면 빈 목록."""
    old_text = dict(a)
    out, touched = [], False
    for sid, t in b:
        src = old_text.get(old_of.get(sid))
        if src is None:
            continue
        def found(text):  # 000,000원 같은 자리표시는 값이 아니다
            return [x for x in (m.group(0).strip() for m in VALUE_RE.finditer(text)) if re.search(r"[1-9]", x)]
        olds, news = found(src), found(t)
        if not olds:
            continue
        same = [x for x in dict.fromkeys(news) if x in olds]
        touched = touched or len(same) < len(set(olds))
        if same:
            out.append((sid, same))
    return out if touched else []


def run_check(orig_path: str, out_path: str, forbid: list, require: list, not_applied: list = (),
              expect: dict = None, trace: dict = None) -> bool:
    """원본과 결과를 비교해 점검 결과를 찍는다. expect: 값 파일대로 했을 때의 개체 수(행·표를 지웠을 때).
    trace: 값 파일을 적용하며 적어 둔 '바뀐 곳'(결과 파일과 맞을 때만 쓴다)."""
    orig, out = Package(orig_path), Package(out_path)
    st = {"ok": not not_applied, "soft": 0, "broken": False}

    def say(mark: str, msg: str, broken: bool = False):
        if mark == "✗":
            st["ok"] = False
            st["broken"] = st["broken"] or broken
        elif mark == "△":
            st["soft"] += 1
        print(f"{mark} {msg}")

    print("━━ 점검 결과 ━━")
    for w in not_applied:
        print("✗ 값 파일 중 적용되지 않음: " + w)
    # 1) 파일 구조
    names_o, names_n = [i.filename for i in orig.infos], [i.filename for i in out.infos]
    first, first_o = out.infos[0], orig.infos[0]
    probs = []
    if names_o != names_n:
        probs.append("파일 조각 목록이 원본과 다름")
    if first.filename == "mimetype" and first.compress_type != zipfile.ZIP_STORED \
            and first_o.compress_type == zipfile.ZIP_STORED:
        probs.append("mimetype이 압축됨")
    notes = []
    for n in names_o:
        if n in out.files and not n.startswith(("Contents/section", "Preview/")) and orig.files[n] != out.files[n]:
            if n == "Contents/header.xml":
                added = header_added_charpr(orig.files[n], out.files[n])
                if added is not None:
                    notes.append(f"글자 모양 {added}개 추가(검정 글씨용)")
                    continue
            probs.append(f"{n}이 바뀜")
    for n in orig.sections + ["Contents/header.xml"]:
        if n in out.files and xml_head(orig.files.get(n)) != xml_head(out.files[n]):
            probs.append(f"{n}의 첫머리(이름공간 선언)가 바뀜")
    sc_o, sc_n = struct_counts(orig), struct_counts(out)
    base = expect if expect is not None else sc_o
    off = {k: (base.get(k, 0), sc_n[k]) for k in STRUCT_TAGS if base.get(k, 0) != sc_n[k]}
    if expect is None:
        off = {k: v for k, v in off.items() if k not in ("tr", "tc")}
    if off:
        probs.append("개체 수가 " + ("값 파일대로 한 것과" if expect is not None else "원본과") + " 다름 " +
                     ", ".join(f"{STRUCT_NAMES.get(k, k)} {a}→{b}" for k, (a, b) in off.items()) +
                     ("" if expect is not None else " (행·표를 일부러 지운 결과라면 check에 --values 값.json을 함께 주세요)"))
    moved = [f"{STRUCT_NAMES.get(k, k)} {sc_o[k]}→{sc_n[k]}" for k in STRUCT_TAGS if sc_o[k] != sc_n[k] and k != "tc"]
    if probs:
        say("✗", "구조: " + "; ".join(probs), broken=True)
    else:
        say("✓", ("구조: 값 파일대로 바뀐 것(" + ", ".join(moved) + ") 말고는 서식 요소 그대로" if moved else
                  "구조: 표·그림·머리말·누름틀 등 서식 요소 그대로") + (" · " + ", ".join(notes) if notes else ""))
        side = []
        if sum(orig.files[n].count(b"linesegarray>") for n in orig.sections) > \
                sum(out.files[n].count(b"linesegarray>") for n in out.sections if n in out.files):
            side.append("줄 배치 정보(한글이 열 때 다시 계산)를 지움")
        if orig.files.get("Preview/PrvImage.png") != out.files.get("Preview/PrvImage.png"):
            side.append("파일 미리보기 그림을 비움(한글에서 저장하면 다시 생김)")
        if side:
            try:
                small = os.path.getsize(out_path) < os.path.getsize(orig_path) * 0.9
            except OSError:
                small = False
            print("  글자 외 바뀐 것: " + ", ".join(side) + (" · 결과 파일이 원본보다 작은 것은 이 때문(정상)" if small else ""))
    before = cached("integrity", orig_path, lambda: integrity_issues(orig))
    fresh = [msg for key, msg in integrity_issues(out).items() if key not in before]
    alien = sorted(local_name(t) for t in tag_names(out) - tag_names(orig) - {HP + "t", HP + "run", HP + "p"})
    if alien:
        fresh.append("원본에 없던 종류의 요소가 생김: " + ", ".join(alien[:5]))
    if fresh:
        say("✗", "짜임새: " + "; ".join(fresh[:6]) + (f" … 외 {len(fresh) - 6}건" if len(fresh) > 6 else "") +
            "  → 이 결과 파일은 쓰지 말고 원본에서 다시 fill 하세요", broken=True)
    else:
        say("✓", "짜임새: 표 격자·모양 번호·누름틀 짝 이상 없음")
    for mark, msg in engine_checks(orig_path, out_path):
        say(mark, msg, broken=True)
    # 2) 바뀐 곳
    oi, ni = Index(orig), Index(out)
    a = [(sid, oi.slot_text(oi.slots[sid])) for sid in oi.order]
    b = [(sid, ni.slot_text(ni.slots[sid])) for sid in ni.order]
    label_of = {}
    if trace is not None and trace["slots"] == b:
        lines, old_of, label_of, basis = trace["lines"], trace["old_of"], trace["label_of"], ""
        if any(k != v for k, v in label_of.items()):
            basis = "자리 번호는 값 파일에서 쓴 번호. 결과 파일에서는 문단·행을 지우거나 늘린 만큼 밀려 있음"
    else:
        lines, old_of = guess_changes(a, b)
        basis = "원본과 결과를 견주어 어림함. 정확히 보려면 --values 값.json" if trace is None else \
            "결과 파일이 값 파일대로 만든 것과 달라 어림함. 자리 번호는 결과 파일의 번호"

    def nm(sid: str) -> str:
        return label_of.get(sid, sid)

    old_text = dict(a)
    changed = {sid for sid, t in b if old_of.get(sid) is None or old_text.get(old_of[sid]) != t}
    print(f"• 바뀐 곳 {len(lines)}군데" + ((f" ({basis}):" if basis else ":") if lines else " — 아무것도 바뀌지 않았습니다."))
    for ln in lines[:60]:
        print(ln)
    if len(lines) > 60:
        print(f"  … 외 {len(lines) - 60}군데")
    kept = kept_values(a, b, old_of)
    if kept:
        print(f"• 원본 값 그대로인 날짜·시간·금액 {len(kept)}곳(이번 내용과 맞는지 확인): " +
              "; ".join(f"{nm(sid)} {', '.join(repr(x) for x in vals[:3])}" for sid, vals in kept[:10]) +
              (" …" if len(kept) > 10 else ""))
    # 3) 남은 자리표시 / 금지어 / 필수어
    left, empty_field = [], False
    for sid in ni.order:
        ph = slot_placeholders(ni.slot_text(ni.slots[sid]), ni.slots[sid].el)
        if ph:
            cnt = {}
            for x in ph:
                cnt[x] = cnt.get(x, 0) + 1
            left.append((sid, len(ph), ", ".join(f"{k}×{v}" if v > 1 else k for k, v in cnt.items())))
            if sid in changed and any(x.startswith("누름틀") for x in ph):  # 고치다가 누름틀 안 글자를 지웠는가
                src_slot = oi.slots.get(old_of.get(sid))
                before_n = empty_fields(src_slot.el) if src_slot is not None else 0
                empty_field = empty_field or empty_fields(ni.slots[sid].el) > before_n
    if left:
        say("✗", f"아직 채우지 않은 자리표시 {sum(n for _, n, _ in left)}곳: " +
            "; ".join(f"{nm(sid)} {d}" for sid, _, d in left[:12]) + (" …" if len(left) > 12 else ""))
        if empty_field:
            print("  ↳ 고친 자리의 누름틀이 비었습니다(빈 누름틀이 남았습니다). 누름틀 밖의 글자는 원본 그대로 두고, "
                  "slots에서 «누름틀|…»로 보인 부분만 새 값으로 바꿔 쓰세요. 값을 모르는 누름틀은 원래 글자 그대로 둡니다.")
    else:
        say("✓", "남은 자리표시({{ }}, ○○, OO, XX, 몇, 빈 누름틀 등) 없음")
    blanks = [(sid, k, t) for sid in ni.order for k, t in soft_blanks(ni.slot_text(ni.slots[sid]))]
    if blanks:
        kinds = "·".join(dict.fromkeys(k for _, k, _ in blanks))
        say("△", f"{kinds}로 보이는 곳 {len(blanks)}곳: " +
            ", ".join(f"{nm(sid)} '{t}'" for sid, _, t in blanks[:8]) + (" …" if len(blanks) > 8 else "") +
            "  (문서에 들어갈 내용이면 채우고, 받는 사람이 손으로 쓰는 칸이면 그대로)")
    lone = [(sid, t.strip()) for sid, t in b if ni.slots[sid].kind == "para" and lone_bullet(t)]
    if lone:
        say("△", f"기호만 있는 빈 항목 {len(lone)}곳: " + ", ".join(f"{nm(sid)} '{t}'" for sid, t in lone[:10]) +
            (" …" if len(lone) > 10 else "") + "  (내용을 넣을 자리인지, 지울 줄인지 확인)")
    col_o, col_n = colored_slots(oi, orig.styles), colored_slots(ni, out.styles)
    for cn in ("빨강", "파랑"):
        now = [(sid, [t for c, t in spots if c == cn]) for sid, spots in col_n if any(c == cn for c, _ in spots)]
        had = sum(1 for _, spots in col_o if any(c == cn for c, _ in spots))
        if now:
            say("△", f"{cn} 글씨가 남은 자리 {len(now)}곳: " + ", ".join(
                f"{nm(sid)} «{short(ts[0].strip(), 12)}»" + (f" 등 {len(ts)}군데" if len(ts) > 1 else "")
                for sid, ts in now[:10]) + (" …" if len(now) > 10 else "") +
                "  (양식이 이 색 글씨를 지우거나 고치라고 했다면 확인. 모두 보기: slots 결과.hwpx --color " + cn + ")")
        elif had:
            say("✓", f"{cn} 글씨: 원본 {had}곳 → 남은 곳 없음")
    full = collect_text(ni)
    links_o, links_n = link_texts(orig), link_texts(out)
    hidden = hidden_texts(out)
    bad = bad_f = 0
    for w in forbid:
        if not w:
            continue
        hits = [(sid, t.count(w)) for sid, t in b if w in t]
        where = [f"{sum(c for _, c in hits)}번 남음 ({', '.join(nm(sid) for sid, _ in hits[:10])})"] if hits else []
        stale = sorted({addr for _, addr in links_n.values() if w in addr})
        if stale:
            where.append(f"링크 주소에 남음({short(stale[0], 50)}) → replace에 그 글자를 넣으면 주소도 함께 바뀝니다")
        if any(w in t for place, t in hidden if place == "바탕쪽"):
            where.append("바탕쪽(모든 쪽에 깔리는 배경 글자)에 남음 → 한글의 [쪽]-[바탕쪽]에서 직접 고치세요")
        if where:
            bad += 1
            bad_f += 1
            say("✗", f"남으면 안 되는 말 '{w}': " + " · ".join(where))
        elif any(w in t for place, t in hidden if place == "수식"):
            say("△", f"남으면 안 되는 말 '{w}': 수식 안에 같은 글자가 있습니다(수식은 한글에서 직접 확인)")
    for w in require:
        if w and w not in full:
            bad += 1
            say("✗", f"꼭 들어가야 할 말 '{w}': 없음")
    if (forbid or require) and not bad:
        parts = ([f"금지어 {len(forbid)}개 모두 없음"] if forbid else []) + \
                ([f"필수어 {len(require)}개 모두 있음"] if require else [])
        say("✓", " · ".join(parts))
    elif forbid or require:
        nf, nr = len([w for w in forbid if w]), len([w for w in require if w])
        parts = ([f"금지어 {nf}개 중 {nf - bad_f}개 없음"] if nf else []) + \
                ([f"필수어 {nr}개 중 {nr - (bad - bad_f)}개 있음"] if nr else [])
        if nf + nr > bad:  # 통과한 것이 하나라도 있을 때만
            print("  (" + " · ".join(parts) + ")")
    for fid, (text, addr) in links_n.items():
        old = links_o.get(fid)
        if old and old[0].strip() and old[0] != text and old[1] == addr and old[0].strip() in addr:
            say("△", f"링크의 글자는 '{short(text, 30)}'로 바뀌었는데 눌렀을 때 가는 주소는 그대로입니다({short(addr, 50)}). "
                f"주소도 바꾸려면 set 대신 replace로 '{short(old[0].strip(), 30)}'를 바꾸세요(글자와 주소를 함께 바꿉니다)")
    # 4) 칸 넘침 / 쪽수
    warns = cell_overflow_warnings(oi, ni, out.styles, old_of, nm)
    for w in warns[:20]:
        say("△", w)
    pages_note = False
    if len(orig.sections) == len(out.sections):
        for si in range(len(out.sections)):
            fs = section_free_space(orig, si)
            if not fs:
                continue
            delta = section_height_estimate(out, si) - section_height_estimate(orig, si)
            line_h = doc_body_height(orig) * 1.6
            if delta <= 100:
                continue
            pages_note = True
            grow_txt = f"약 {delta / 100:.0f}pt(본문 약 {delta / line_h:.0f}줄)"
            if not fs["reliable"]:
                say("△", f"쪽수: 구역{si + 1} 내용이 {grow_txt} 늘었습니다. 여러 쪽에 걸친 표가 있거나 줄 배치 정보가 "
                    "없어 쪽수 변화는 계산하지 못했습니다. 쪽수를 지켜야 하면 한글에서 확인하세요.")
            elif delta > fs["free"]:
                say("✗", f"쪽수: 구역{si + 1}은 원래 약 {fs['pages']}쪽이고 마지막 쪽 여유가 약 {fs['free'] / 100:.0f}pt인데, "
                    f"내용이 {grow_txt} 늘어 쪽이 늘어날 수 있습니다. 글을 줄이거나 빈 줄을 지우세요.")
            else:
                say("✓", f"쪽수: 구역{si + 1} 내용이 {grow_txt} 늘었지만 마지막 쪽 여유(약 "
                    f"{fs['free'] / 100:.0f}pt) 안이라 쪽수는 그대로일 것으로 보입니다.")
    if not pages_note and not warns:
        say("✓", "칸 넘침·쪽수 변화 위험 없음(어림 계산)")
    print("※ 줄바꿈·쪽 나눔은 한글 프로그램이 최종 결정합니다. 제출 전 한글에서 한 번 열어 확인하세요.")
    if st["ok"]:
        print("결론: 문제없음" + (f" (△ {st['soft']}건은 오류가 아니라, 사용자에게 알리고 확인받을 것입니다)" if st["soft"] else ""))
    elif st["broken"]:
        print("결론: 파일에 문제가 있습니다(구조·짜임새·열기 시험 ✗). 이 결과 파일은 건네지 말고, 값 파일을 고쳐 원본에서 다시 fill 하세요")
    else:
        print("결론: 파일은 멀쩡하고, 남은 ✗는 내용입니다 → 값을 알면 값 파일을 고쳐 원본에서 다시 fill 하고, "
              "사용자가 알려 주지 않은 값이면 지어내지 말고 결과와 함께 무엇이 남았는지 알리고 물으세요")
    return st["ok"]


def header_added_charpr(a: bytes, b: bytes):
    """header.xml 차이가 '글자 모양(charPr) 추가'뿐이면 추가된 개수, 아니면 None."""
    try:
        ra, _ = parse_xml(a)
        rb, _ = parse_xml(b)
    except etree.XMLSyntaxError:
        return None
    ida = {c.get("id") for c in ra.iter(HH + "charPr")}
    extra = [c for c in rb.iter(HH + "charPr") if c.get("id") not in ida]
    if not extra:
        return None
    for c in extra:
        c.getparent().remove(c)
    for cp in rb.iter(HH + "charProperties"):
        cnt = cp.get("itemCnt", "")
        if cnt.isdigit():
            cp.set("itemCnt", str(int(cnt) - len(extra)))
    return len(extra) if etree.tostring(ra, encoding="UTF-8") == etree.tostring(rb, encoding="UTF-8") else None


@contextlib.contextmanager
def quiet():
    """python-hwpx가 내는 경고·기록 글을 화면에 내보내지 않는다."""
    import logging
    import warnings
    prev = logging.root.manager.disable
    logging.disable(logging.CRITICAL)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            yield
    finally:
        logging.disable(prev)


def engine_survey(hwpx, path: str) -> dict:
    """python-hwpx의 규격 검사 결과를 {'error': {...}, 'warn': {...}}로(숫자는 #로 뭉갠다)."""
    def norm(x):
        return re.sub(r"\d+", "#", str(x))[:160]

    found = {"error": set(), "warn": set()}
    with quiet():
        doc = hwpx.HwpxDocument.open(path)
        try:
            from hwpx.tools.package_validator import validate_editor_open_safety
            from hwpx.tools.id_integrity import check_id_integrity
        except ImportError:
            return found
        d = validate_editor_open_safety(path).to_dict()
        pk, dv = d.get("validatePackage") or {}, d.get("validateDocument") or {}
        for e in list(pk.get("errors") or []) + list(pk.get("blockingErrors") or []) + list(dv.get("errors") or []):
            found["error"].add(norm(e))
        for w in list(pk.get("warnings") or []) + list(dv.get("warnings") or []):
            found["warn"].add(norm(w))
        if not (d.get("reopen") or {}).get("ok", True):
            found["error"].add("다시 열기 실패")
        for x in getattr(check_id_integrity(doc), "dangling", None) or []:
            found["error"].add("끊어진 참조: " + norm(x))
    return found


def engine_checks(orig_path: str, out_path: str) -> list:
    """python-hwpx로 열어 보고 규격을 검사한다. 원본에 없던 문제만 알린다. [(표시, 글)]"""
    try:
        hwpx = load_engine()
    except Exception as exc:
        why = str(exc) if isinstance(exc, RuntimeError) else "engine 폴더의 python-hwpx를 불러오지 못함"
        return [("△", f"열기 시험은 건너뜀({why}). 한글에서 열어 확인하세요.")]
    try:
        new = engine_survey(hwpx, out_path)
    except Exception as exc:
        return [("✗", f"열기 시험 실패: {type(exc).__name__}: {str(exc)[:200]}")]
    try:
        old = cached("engine", orig_path, lambda: engine_survey(hwpx, orig_path))
    except Exception:
        old = {"error": set(), "warn": set()}
    out = []
    errs, warns = sorted(new["error"] - old["error"]), sorted(new["warn"] - old["warn"])
    if errs:
        out.append(("✗", "규격 검사에서 원본에 없던 오류: " + "; ".join(errs[:4]) + (" …" if len(errs) > 4 else "")))
    else:
        out.append(("✓", "열기 시험: python-hwpx로 정상 열림 · 규격 검사에서 새 오류 없음"))
    if warns:
        out.append(("△", "규격 검사에서 원본에 없던 경고: " + "; ".join(warns[:4]) + (" …" if len(warns) > 4 else "") +
                    "  (한글에서 열어 확인)"))
    return out


def cmd_check(args):
    expect, warns, trace = None, [], None
    if getattr(args, "values", None):
        sim = Package(args.form)
        _, warns, trace = apply_values(sim, load_values(args.values))
        expect = struct_counts(sim)
    ok = run_check(args.form, args.result, args.forbid or [], args.require or [], warns, expect, trace)
    return 0 if ok else 3


# ---------------------------------------------------------------- 명령: many (명단으로 여러 장)

TOKEN_RE = re.compile(r"(?<!\{)\{([^{}\n]{1,40})\}(?!\})")
SECTION_CTRLS = {"colPr", "header", "footer", "pageNum", "pageHiding", "newNum"}


def read_roster(path: str):
    """명단 파일 → (열 이름 목록, [행 dict]). CSV(쉼표·탭)나 JSON(묶음의 목록)."""
    ext = os.path.splitext(path)[1].lower()
    if ext in (".xlsx", ".xls", ".cell", ".hwpx", ".hwp"):
        raise UserError("명단은 CSV나 JSON으로 주세요. 엑셀이면 '다른 이름으로 저장 → CSV UTF-8(쉼표로 분리)'로 저장하거나, "
                        "AI가 표를 읽어 JSON 명단으로 옮겨 적으면 됩니다.")
    with open(path, "rb") as f:
        raw = f.read()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            text = raw.decode("cp949")
        except UnicodeDecodeError:
            raise UserError("명단 파일의 글자 인코딩을 알 수 없습니다. UTF-8로 저장해 주세요.")
    if ext == ".json" or text.lstrip()[:1] in ("[", "{"):
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise UserError(f"명단(JSON) 형식이 틀렸습니다: {exc}")
        if isinstance(data, dict):
            data = next((v for v in data.values() if isinstance(v, list)), None)
        if not isinstance(data, list) or not all(isinstance(r, dict) for r in data):
            raise UserError('명단(JSON)은 [{"이름": "김하늘", "반": "3"}, ...] 모양이어야 합니다.')
        cols = []
        for r in data:
            for k in r:
                if str(k).strip() not in cols:
                    cols.append(str(k).strip())
        rows = [{str(k).strip(): ("" if v is None else str(v)).strip() for k, v in r.items()} for r in data]
    else:
        first = text.split("\n", 1)[0]
        delim = "\t" if first.count("\t") > first.count(",") else (";" if first.count(";") > first.count(",") else ",")
        table = [r for r in csv.reader(io.StringIO(text), delimiter=delim) if any(c.strip() for c in r)]
        if len(table) < 2:
            raise UserError("명단에는 첫 줄(열 이름)과 한 줄 이상의 내용이 있어야 합니다.")
        cols = [c.strip() for c in table[0]]
        if len(set(cols)) != len(cols) or not all(cols):
            raise UserError(f"명단 첫 줄의 열 이름이 비었거나 겹칩니다: {cols}")
        rows = [{c: (r[i].strip() if i < len(r) else "") for i, c in enumerate(cols)} for r in table[1:]]
    rows = [r for r in rows if any(r.values())]
    if not rows:
        raise UserError("명단에 내용이 없습니다.")
    if len(rows) > 2000:
        raise UserError(f"명단이 너무 깁니다({len(rows)}줄). 2000줄 이하로 나눠 주세요.")
    return cols, rows


def fill_tokens(obj, row: dict, missing: set, used: set):
    """값 안의 {열이름}을 그 사람의 내용으로 바꾼다(자리 번호·찾을 글자 같은 열쇠는 그대로 둔다)."""
    if isinstance(obj, str):
        def sub(m):
            name = m.group(1).strip()
            if name in row:
                used.add(name)
                return row[name]
            missing.add(name)
            return m.group(0)
        return TOKEN_RE.sub(sub, obj)
    if isinstance(obj, list):
        return [fill_tokens(x, row, missing, used) for x in obj]
    if isinstance(obj, dict):
        return {k: fill_tokens(v, row, missing, used) for k, v in obj.items()}
    return obj


def safe_filename(name: str, fallback: str) -> str:
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "", name).strip(" .")
    return name[:80] or fallback


def story_signature(root) -> bytes:
    """머리말·꼬리말·쪽 설정의 내용(사람마다 다르면 한 파일로 합칠 수 없다)."""
    parts = []
    for el in root.iter(HP + "secPr", HP + "header", HP + "footer"):
        c = copy.deepcopy(el)
        c.tail = None
        for x in c.iter(HP + "linesegarray"):
            x.getparent().remove(x)
        parts.append(etree.tostring(c, encoding="UTF-8"))
    return b"|".join(parts)


def merge_blockers(pkg: Package) -> list:
    """한 파일로 이어 붙이면 번호가 앞사람에서 이어져 틀어지는 것들."""
    out = []
    numbered = set()
    hb = pkg.files.get("Contents/header.xml")
    if hb:
        try:
            hroot, _ = parse_xml(hb)
            numbered = {pp.get("id") for pp in hroot.iter(HH + "paraPr")
                        if any(h.get("type") in ("NUMBER", "OUTLINE") for h in pp.iter(HH + "heading"))}
        except etree.XMLSyntaxError:
            pass
    root = pkg.roots[pkg.sections[0]]
    if any(p.get("paraPrIDRef") in numbered and ParaText(p).text.strip() for p in root.iter(HP + "p")):
        out.append("자동으로 매겨지는 문단 번호(개요 번호)")
    if any(True for _ in root.iter(HP + "footNote", HP + "endNote")):
        out.append("각주·미주")
    kinds = {a.get("numType") for a in root.iter(HP + "autoNum")}
    if "TOTAL_PAGE" in kinds:
        out.append("전체 쪽수 표시")
    if kinds - {"PAGE", "TOTAL_PAGE", None}:
        out.append("표·그림 자동 번호")
    return out


def merge_copies(paths: list, out_path: str) -> int:
    """같은 양식으로 만든 결과 파일들을 쪽 나누기로 이어 붙여 한 파일로 만든다. 쪽 번호가 있으면 사람마다 1쪽부터
    다시 시작하게 하고, 그렇게 넣은 '새 쪽 번호' 표시의 개수를 돌려준다."""
    base = Package(paths[0])
    if len(base.sections) != 1:
        raise UserError("구역이 여러 개인 양식은 한 파일로 합칠 수 없습니다(개인별 파일을 쓰세요).")
    blk = merge_blockers(base)
    if blk:
        raise UserError(f"양식에 {', '.join(blk)}가 있어 한 파일로 합치면 번호가 앞사람에서 이어집니다. 개인별 파일을 쓰세요.")
    name = base.sections[0]
    root = base.roots[name]
    paged = any(True for _ in root.iter(HP + "pageNum", HP + "autoNum"))
    restarts = 0
    sig = story_signature(root)
    taken = used_ids(root)
    for path in paths[1:]:
        other = Package(path)
        if other.files.get("Contents/header.xml") != base.files.get("Contents/header.xml"):
            raise UserError("글자 모양 목록이 사람마다 달라 한 파일로 합칠 수 없습니다(개인별 파일을 쓰세요).")
        oroot = other.roots[name]
        if story_signature(oroot) != sig:
            raise UserError("머리말·꼬리말이 사람마다 달라 한 파일로 합칠 수 없습니다(개인별 파일을 쓰세요).")
        paras = [p for p in oroot if local(p) == "p"]
        if not paras:
            continue
        first = paras[0]
        for r in first.findall(HP + "run"):
            for k in list(r):
                if local(k) == "secPr":
                    r.remove(k)
                elif local(k) == "ctrl":
                    for x in list(k):
                        if local(x) in SECTION_CTRLS:
                            k.remove(x)
                    if len(k) == 0:
                        r.remove(k)
        first.set("pageBreak", "1")
        if paged:  # 새 쪽 번호로 시작(1쪽부터)
            lead = first.find(HP + "run")
            run = etree.Element(HP + "run")
            run.set("charPrIDRef", lead.get("charPrIDRef", "0") if lead is not None else "0")
            etree.SubElement(etree.SubElement(run, HP + "ctrl"), HP + "newNum").attrib.update(
                {"num": "1", "numType": "PAGE"})
            first.insert(0, run)
            restarts += 1
        renew_ids(paras, taken)
        for q in paras:
            root.append(q)
    base.save(out_path)
    return restarts


def cmd_many(args):
    form = args.form
    values = load_values(args.values)
    cols, rows = read_roster(args.roster)
    out_dir = args.output
    if os.path.isfile(out_dir) or out_dir.lower().endswith((".hwpx", ".hwp")):
        raise UserError("-o에는 결과를 담을 폴더 이름을 주세요(예: -o 상장_결과). 한 파일로도 받으려면 --merge 합본.hwpx를 더하세요.")
    if args.merge and not args.merge.lower().endswith(".hwpx"):
        raise UserError("--merge에는 .hwpx로 끝나는 파일 이름을 주세요.")
    if args.merge and same_file(args.merge, form):
        raise UserError("--merge 파일 이름을 양식과 다르게 정하세요(양식은 그대로 둡니다).")
    Package(form)  # 양식부터 확인
    missing, used = set(), set()
    fill_tokens(values, rows[0], missing, used)
    if missing:
        raise UserError(f"값 파일의 {{{'}, {'.join(sorted(missing))}}}는 명단에 없는 열입니다. 명단의 열: {', '.join(cols)}")
    if not used:
        raise UserError("값 파일에 {열이름}이 하나도 없어 모든 결과가 똑같아집니다. "
                        f'예: "set": {{"p3": "{{{cols[0]}}}"}}  (명단의 열: {", ".join(cols)})')
    shown_cols = [c for c in cols if c in used]
    os.makedirs(out_dir, exist_ok=True)
    width = max(2, len(str(len(rows))))
    stem = os.path.splitext(os.path.basename(form))[0]
    names, results, first_log = set(), [], ""
    for i, row in enumerate(rows, 1):
        num = str(i).zfill(width)
        if args.name:
            base = safe_filename(fill_tokens(args.name, row, set(), set()), f"{stem}_{num}")
        else:
            base = f"{num}_" + safe_filename(row.get(cols[0], ""), stem)
        k, cand = 2, base
        while cand.lower() in names:
            cand, k = f"{base}_{k}", k + 1
        names.add(cand.lower())
        out = os.path.join(out_dir, cand + ".hwpx")
        if same_file(out, form):
            raise UserError("결과 폴더에 양식과 같은 이름의 파일이 생깁니다. 다른 폴더를 고르세요.")
        if args.merge and same_file(out, args.merge):
            raise UserError("--merge 파일 이름이 개인별 결과 파일과 겹칩니다. 합본은 다른 이름이나 다른 폴더에 두세요.")
        pkg = Package(form)
        vals = fill_tokens(values, row, set(), set())
        _, warns, trace = apply_values(pkg, vals)
        expect = struct_counts(pkg)
        pkg.save(out, keep_preview=args.keep_preview)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            ok = run_check(form, out, fill_tokens(args.forbid or [], row, set(), set()),
                           fill_tokens(args.require or [], row, set(), set()), warns, expect, trace)
        log = buf.getvalue()
        if i == 1:
            first_log = log
        bad = [ln.strip() for ln in log.splitlines() if ln.startswith("✗")]
        spots = tuple(ln.split(":")[0].strip() for ln in trace["lines"])
        who = ", ".join(f"{c}={short(row.get(c, ''), 14)}" for c in shown_cols[:6]) + \
            (" …" if len(shown_cols) > 6 else "")
        results.append((cand + ".hwpx", ok, bad, out, spots, who))
    n_bad = sum(1 for r in results if not r[1])
    print(f"명단 {len(rows)}줄 → {len(results)}개 파일을 '{out_dir}' 폴더에 만들었습니다.")
    shown = 0
    for fname, ok, bad, _, _, who in results:
        if ok and len(results) > 12 and shown >= 5:
            continue
        shown += ok
        print(f"  {'✓' if ok else '✗'} {fname}" + (f"  ← {who}" if who else "") +
              ("" if ok else ": " + " / ".join(short(b, 90) for b in bad[:2])))
    hidden = sum(1 for r in results if r[1]) - shown
    if hidden > 0:
        print(f"  ✓ … 외 {hidden}개도 문제없음")
    odd = [r for r in results if r[4] != results[0][4]]
    if odd:
        print(f"  ※ 바뀐 자리가 첫 파일과 다른 파일 {len(odd)}개: " + ", ".join(r[0] for r in odd[:5]) +
              (" …" if len(odd) > 5 else "") + "  (명단의 빈칸 때문일 수 있습니다. 그 파일만 check로 확인하세요)")
    else:
        print(f"  모든 파일에서 같은 자리 {len(results[0][4])}곳이 바뀌었습니다(내용만 사람마다 다름).")
    merged_ok = True
    if args.merge:
        try:
            restarts = merge_copies([r[3] for r in results], args.merge)
            merged_ok = check_merged(form, args.merge, [r[3] for r in results], restarts)
        except UserError as exc:
            merged_ok = False
            print(f"✗ 합본을 만들지 못함: {exc}")
    print()
    print(f"━━ 첫 번째 파일({results[0][0]})의 점검 결과 · 나머지도 같은 방식으로 점검했습니다 ━━")
    print("\n".join(ln for ln in first_log.splitlines() if not ln.startswith(("━━", "결론:"))))
    all_ok = n_bad == 0 and merged_ok
    print("결론: " + (f"{len(results)}개 모두 문제없음" if all_ok else
                    (f"{n_bad}개 파일에 ✗가 있습니다. " if n_bad else "") + "위 ✗ 항목을 고친 뒤 다시 실행하세요"))
    return 0 if all_ok else 3


def check_merged(form: str, merged: str, parts: list, restarts: int = 0) -> bool:
    """합본 점검: 개인별 파일을 모두 더한 만큼의 개체가 있고 짜임새가 멀쩡한지."""
    orig, out = Package(form), Package(merged)
    want = {k: 0 for k in STRUCT_TAGS}
    once = ("secPr", "colPr", "header", "footer", "pageNum", "pageHiding", "newNum")
    for i, pth in enumerate(parts):
        root = Package(pth)
        sc = struct_counts(root)
        first = next((p for p in root.roots[root.sections[0]] if local(p) == "p"), None)
        lead = {k: 0 for k in once}
        if first is not None:
            for r in first.findall(HP + "run"):
                for k in r:
                    if local(k) == "secPr":
                        lead["secPr"] += 1
                    elif local(k) == "ctrl":
                        for x in k:
                            if local(x) in lead:
                                lead[local(x)] += 1
        for k in STRUCT_TAGS:
            want[k] += sc[k] - (lead.get(k, 0) if i else 0)
    want["newNum"] += restarts
    got = struct_counts(out)
    off = [f"{STRUCT_NAMES.get(k, k)} {want[k]}→{got[k]}" for k in STRUCT_TAGS if want[k] != got[k]]
    before = integrity_issues(orig)
    fresh = [m for key, m in integrity_issues(out).items() if key not in before]
    eng = engine_checks(form, merged)
    ok = not off and not fresh and not any(m == "✗" for m, _ in eng)
    pages = sum(1 for p in out.roots[out.sections[0]] if local(p) == "p" and p.get("pageBreak") == "1")
    print(f"{'✓' if ok else '✗'} 합본: {merged}  ({len(parts)}명분을 쪽 나누기로 이어 붙임, 쪽 나누기 {pages}곳"
          + (" · 개체 수가 개인별 파일의 합과 같고 짜임새·열기 시험 통과" if ok else "") + ")")
    if off:
        print("  ✗ 개체 수가 개인별 파일의 합과 다름: " + ", ".join(off))
    if fresh:
        print("  ✗ 짜임새: " + "; ".join(fresh[:6]))
    for m, msg in eng:
        if m != "✓":
            print(f"  {m} {msg}")
    if restarts:
        print("  ※ 쪽 번호는 사람마다 1쪽부터 다시 시작하게 했습니다. 한글에서 한 번 확인하세요.")
    return ok


# ---------------------------------------------------------------- 명령: convert

ENGINE_BUNDLE = "python-hwpx.zip"  # 경량판: engine/ 안의 엔진 파일들을 하나로 묶은 것(내용은 같다)
_engine_unpacked = None


def unpack_engine(bundle: str) -> str:
    """경량판의 엔진 묶음을 임시 폴더에 풀고 그 폴더를 돌려준다. 프로그램이 끝나면 지운다(스킬 폴더는 건드리지 않는다)."""
    global _engine_unpacked
    if _engine_unpacked is None:
        with zipfile.ZipFile(bundle) as z:
            for name in z.namelist():
                parts = name.replace("\\", "/").split("/")
                if name.startswith("/") or ".." in parts or ":" in name:
                    raise RuntimeError("엔진 묶음에 수상한 경로가 있습니다.")
            tmp = tempfile.mkdtemp(prefix="hwpx_engine_")
            atexit.register(shutil.rmtree, tmp, True)
            z.extractall(tmp)
        _engine_unpacked = tmp
    return _engine_unpacked


def load_engine():
    if sys.version_info < (3, 10):
        raise RuntimeError("python-hwpx 엔진은 Python 3.10 이상이 필요합니다.")
    here = os.path.dirname(os.path.abspath(__file__))
    eng = os.path.normpath(os.path.join(here, "..", "engine"))
    bundle = os.path.join(eng, ENGINE_BUNDLE)
    if not os.path.isdir(os.path.join(eng, "hwpx")) and os.path.isfile(bundle):
        eng = unpack_engine(bundle)
    if os.path.isdir(eng) and eng not in sys.path:
        sys.path.insert(0, eng)
    import hwpx  # noqa: E402
    return hwpx


def cmd_convert(args):
    src = args.file
    with open(src, "rb") as f:
        head = f.read(8)
    out = args.output or os.path.splitext(src)[0] + "_변환.hwpx"
    if not out.lower().endswith(".hwpx"):
        raise UserError("-o에는 .hwpx로 끝나는 파일 이름을 주세요(예: -o 양식.hwpx).")
    if head[:2] == b"PK":
        Package(src)  # 읽을 수 있는 HWPX인지 확인
        if same_file(src, out):
            print(f"이미 .hwpx 파일입니다. 그대로 쓰면 됩니다: {src}")
        else:
            ensure_parent(out)
            shutil.copyfile(src, out)
            print(f"이미 .hwpx 파일입니다. 작업용 사본: {out}")
        return 0
    if head[:8] == b"HWP Docu":
        raise UserError("아주 옛 한글 형식(HWP 3.0)이라 바꿀 수 없습니다. 한글에서 열어 '다른 이름으로 저장 → HWPX'로 저장해 주세요.")
    if head[:4] != b"\xd0\xcf\x11\xe0":
        raise UserError("한글(.hwp/.hwpx) 파일이 아닌 것 같습니다.")
    if same_file(src, out):
        raise UserError("결과 파일 이름을 원본과 다르게 정하세요(원본은 그대로 둡니다).")
    try:
        hwpx = load_engine()
    except Exception as exc:
        raise UserError(f".hwp 변환 엔진을 불러오지 못했습니다({exc}). 한글에서 '다른 이름으로 저장 → HWPX'로 바꿔 주세요.")
    import logging
    import warnings
    ensure_parent(out)
    prev = logging.root.manager.disable
    logging.disable(logging.CRITICAL)
    try:
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            try:
                doc = hwpx.HwpxDocument.open(src)
            except Exception as exc:
                raise UserError(f".hwp를 열지 못했습니다(암호·배포용·손상 문서일 수 있음): {type(exc).__name__}: {exc}")
            try:
                doc.save(out)
            except Exception as exc:
                raise UserError(f".hwpx로 저장하지 못했습니다: {type(exc).__name__}: {str(exc)[:200]}")
    finally:
        logging.disable(prev)
    try:
        os.chmod(out, 0o644)
    except OSError:
        pass
    rep = getattr(doc, "conversion_report", None)
    lost = {}
    if rep is not None:
        for key in ("unconverted", "dropped", "damaged"):
            vals = dict(getattr(rep, key, {}) or {})
            if vals:
                lost[key] = vals
    print(f"변환 완료: {out}")
    if lost:
        print("주의: 옮기지 못한 요소가 있습니다 → " + json.dumps(lost, ensure_ascii=False))
        print("     표·그림이 빠졌을 수 있으니 한글에서 열어 확인하거나, 한글에서 직접 HWPX로 저장한 파일을 쓰세요.")
    else:
        print("옮기지 못한 요소 없음. (그래도 복잡한 양식은 한글에서 HWPX로 직접 저장한 파일이 가장 정확합니다.)")
    for w in caught[:3]:
        print(f"참고: {str(w.message)[:200]}")
    Package(out)  # 다시 열리는지 확인
    return 0


# ---------------------------------------------------------------- main

def main(argv=None):
    ap = argparse.ArgumentParser(description="한글 양식(HWPX)의 모양은 그대로 두고 글자만 바꾸는 도구")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("convert", help=".hwp → .hwpx")
    p.add_argument("file")
    p.add_argument("-o", "--output")
    p.set_defaults(func=cmd_convert)
    p = sub.add_parser("slots", help="고칠 수 있는 자리 보기")
    p.add_argument("file")
    p.add_argument("-o", "--output", help="전체 정보를 JSON으로 저장")
    p.add_argument("--find", help="이 글자가 든 자리만")
    p.add_argument("--only", help="이 번호로 시작하는 자리만(예: t2. 또는 p)")
    p.add_argument("--color", help="이 색 글씨가 든 자리만, 자르지 않고(예: 빨강, 파랑)")
    p.add_argument("--full", action="store_true", help="글자를 자르지 않고 모두 보기")
    p.add_argument("--all", action="store_true", help="빈 문단도 보기")
    p.set_defaults(func=cmd_slots)
    p = sub.add_parser("fill", help="값 파일대로 채워 새 파일로 저장")
    p.add_argument("form")
    p.add_argument("values")
    p.add_argument("-o", "--output", required=True)
    p.add_argument("--forbid", nargs="*", help="결과에 남으면 안 되는 말(예: 작년 날짜, 옛 학교명)")
    p.add_argument("--require", nargs="*", help="결과에 꼭 있어야 하는 말")
    p.add_argument("--keep-preview", action="store_true", help="미리보기 그림을 원본 그대로 둠")
    p.set_defaults(func=cmd_fill)
    p = sub.add_parser("check", help="원본과 결과 비교 점검")
    p.add_argument("form")
    p.add_argument("result")
    p.add_argument("--forbid", nargs="*")
    p.add_argument("--require", nargs="*")
    p.add_argument("--values", help="결과를 만들 때 쓴 값 파일(행·표를 지운 결과를 점검할 때)")
    p.set_defaults(func=cmd_check)
    p = sub.add_parser("many", help="명단(CSV/JSON)의 한 줄마다 결과 파일 하나씩 만들기")
    p.add_argument("form")
    p.add_argument("values", help="값 파일. 값 안의 {열이름}이 명단의 내용으로 바뀐다")
    p.add_argument("roster", help="명단: 첫 줄이 열 이름인 CSV, 또는 JSON 목록")
    p.add_argument("-o", "--output", required=True, help="결과를 담을 폴더")
    p.add_argument("--name", help="파일 이름 틀(예: \"{반}반_{이름}_상장\"). 없으면 '순번_첫째 열의 값'(01_김하늘)")
    p.add_argument("--merge", help="모두를 쪽 나누기로 이어 붙인 합본 파일 이름(.hwpx)")
    p.add_argument("--forbid", nargs="*")
    p.add_argument("--require", nargs="*", help="{열이름}을 쓸 수 있다(예: --require \"{이름}\")")
    p.add_argument("--keep-preview", action="store_true")
    p.set_defaults(func=cmd_many)
    args = ap.parse_args(argv)
    try:
        return args.func(args) or 0
    except UserError as exc:
        print("오류: " + str(exc), file=sys.stderr)
        return 2
    except FileNotFoundError as exc:
        print(f"오류: 파일이 없습니다: {exc.filename}", file=sys.stderr)
        return 2
    except PermissionError as exc:
        print(f"오류: 파일을 읽거나 쓸 권한이 없습니다(한글에서 열려 있으면 닫아 주세요): {exc.filename}", file=sys.stderr)
        return 2
    except IsADirectoryError as exc:
        print(f"오류: 폴더가 아니라 파일 이름을 주세요: {exc.filename}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"오류: 파일을 읽거나 쓰지 못했습니다: {exc.strerror or exc}"
              + (f" ({exc.filename})" if exc.filename else ""), file=sys.stderr)
        return 2
    except RecursionError:
        print("오류: 문서나 값 파일의 겹침이 너무 깊어 처리할 수 없습니다.", file=sys.stderr)
        return 2
    except Exception as exc:  # 도구 안의 문제: 긴 오류 글 대신 한 줄로 알린다
        if os.environ.get("HWPX_FORM_DEBUG") == "1":
            raise
        print(f"도구 안의 문제로 멈췄습니다({type(exc).__name__}: {str(exc)[:200]}). 이번에 만들어진 결과 파일이 있더라도 "
              "쓰지 마세요. 값 파일을 나눠 다시 해 보거나, 환경 변수 HWPX_FORM_DEBUG=1을 주고 다시 실행해 나온 내용을 "
              "도구를 만든 곳에 알려 주세요.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
