"""hwpx_form.py 자동 시험.  실행:  python -m unittest discover -s tests -v

저장소에 든 직접 만든 양식(tests/fixtures)만 쓴다. lxml만 있으면 돌아가고,
엔진(python-hwpx)이 필요한 시험은 Python 3.10 미만에서 건너뛴다.
"""
import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.normpath(os.path.join(HERE, "..", "skills", "school-hwpx-form"))
SCRIPT = os.path.join(SKILL, "scripts", "hwpx_form.py")
FIX = os.path.join(HERE, "fixtures")
sys.path.insert(0, os.path.dirname(SCRIPT))
sys.dont_write_bytecode = True  # 시험을 돌려도 스킬 폴더에 __pycache__를 남기지 않는다

import hwpx_form as H  # noqa: E402

ENGINE = sys.version_info >= (3, 10)
HP = H.HP


def run(*argv):
    """명령을 돌려 (끝남 코드, 화면 출력, 오류 출력)을 돌려준다."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = H.main([str(a) for a in argv])
    return code, out.getvalue(), err.getvalue()


def sha(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def section(path, n=0):
    with zipfile.ZipFile(path) as z:
        return z.read(f"Contents/section{n}.xml")


def texts(path):
    idx = H.Index(H.Package(path))
    return {sid: idx.slot_text(idx.slots[sid]) for sid in idx.order}


def skeleton(xml: bytes) -> bytes:
    """글자와 줄 배치 정보를 뺀 뼈대. 글자만 바꿨다면 원본과 결과의 뼈대가 같아야 한다."""
    root, _ = H.parse_xml(xml)
    for la in list(root.iter(HP + "linesegarray")):
        la.getparent().remove(la)
    for t in root.iter(HP + "t"):
        t.text = None
        for k in list(t):
            t.remove(k)
    return H.etree.tostring(root)


def rewrite(src, dst, edit, member="Contents/section0.xml"):
    """zip 안의 한 조각만 고쳐 다른 이름으로 저장(일부러 망가뜨린 파일을 만들 때)."""
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dst, "w") as zout:
        for info in zin.infolist():
            data = zin.read(info.filename)
            if info.filename == member:
                new = edit(data)
                assert new != data, "바뀐 것이 없습니다"
                data = new
            zi = zipfile.ZipInfo(info.filename, date_time=info.date_time)
            zi.compress_type = info.compress_type
            zout.writestr(zi, data)


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="hwpxform_")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def path(self, name):
        return os.path.join(self.tmp, name)

    def values(self, data, name="values.json"):
        p = self.path(name)
        with open(p, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        return p

    def fill(self, form, data, *extra, out="out.hwpx"):
        src = os.path.join(FIX, form)
        dst = self.path(out)
        code, text, err = run("fill", src, self.values(data), "-o", dst, *extra)
        return code, text + err, dst


class SlotsTest(Case):
    def test_lists_paragraphs_and_cells(self):
        code, out, _ = run("slots", os.path.join(FIX, "notice.hwpx"))
        self.assertEqual(code, 0)
        self.assertIn("[p5] 본문 | 1. 일시: 2025. 5. 14.(수) 09:00 ~ 15:00", out)
        self.assertIn("[t0.r0.c3]★", out)
        self.assertIn("결재·서명 칸", out)

    def test_marks_placeholders_and_colors(self):
        _, out, _ = run("slots", os.path.join(FIX, "plan.hwpx"), "--full")
        self.assertIn("{{학교명}}", out)
        self.assertIn("«빨강|", out)
        self.assertIn("«파랑,기울임|", out)
        self.assertIn("채울 곳: 000,000", out)
        self.assertIn("채울 곳: 홍길동", out)
        self.assertIn("빈 날짜로 보임", out)
        self.assertIn("머리말", out)

    def test_fields_are_reported(self):
        _, out, _ = run("slots", os.path.join(FIX, "fields.hwpx"))
        self.assertIn("누름틀 '과목명'", out)
        self.assertIn("누름틀 '몇'×2", out)

    def test_json_and_filters(self):
        js = self.path("slots.json")
        code, out, _ = run("slots", os.path.join(FIX, "plan.hwpx"), "--only", "t1.", "-o", js)
        self.assertEqual(code, 0)
        self.assertIn("[t1.r1.c1]", out)
        self.assertNotIn("[t0.r0.c0]", out)
        with open(js, encoding="utf-8") as f:
            data = json.load(f)
        self.assertEqual(data["tables"]["t0"]["rows"], 6)
        self.assertTrue(any(s["id"] == "t0.r4.c1" for s in data["slots"]))
        _, found, _ = run("slots", os.path.join(FIX, "notice.hwpx"), "--find", "준비물")
        self.assertIn("[p8]", found)
        self.assertNotIn("[p5]", found)


class FillTest(Case):
    def test_replace_and_set_keep_everything_else(self):
        src = os.path.join(FIX, "notice.hwpx")
        before = sha(src)
        code, out, dst = self.fill("notice.hwpx", {
            "replace": {"2025학년도": "2026학년도", "2025. 4. 28.": "2026. 5. 4."},
            "set": {"p5": "1. 일시: 2026. 5. 20.(수) 09:00 ~ 15:30", "p6": "2. 장소: 서대문자연사박물관",
                    "p11": "※ 참가 여부를 2026. 5. 12.(화)까지 알려 주시기 바랍니다.", "t0.r0.c1": "2학년   반   번"},
        }, "--forbid", "2025", "국립중앙과학관", "--require", "2026. 5. 20.")
        self.assertEqual(code, 0, out)
        self.assertIn("결론: 문제없음", out)
        self.assertIn("✓ 구조", out)
        self.assertIn("✓ 짜임새", out)
        self.assertEqual(sha(src), before, "원본이 바뀌었습니다")
        t = texts(dst)
        self.assertEqual(t["p0"], "2026학년도 1학년 현장체험학습 안내")
        self.assertEqual(t["p6"], "2. 장소: 서대문자연사박물관")
        self.assertEqual(t["t0.r0.c1"], "2학년   반   번")
        self.assertEqual(skeleton(section(src)), skeleton(section(dst)), "글자 말고 다른 것이 바뀌었습니다")
        with zipfile.ZipFile(src) as a, zipfile.ZipFile(dst) as b:
            self.assertEqual(a.namelist(), b.namelist())
            self.assertEqual(b.infolist()[0].filename, "mimetype")
            self.assertEqual(b.infolist()[0].compress_type, zipfile.ZIP_STORED)
            for name in a.namelist():
                if not name.startswith(("Contents/section", "Preview/")):
                    self.assertEqual(a.read(name), b.read(name), name)

    def test_forbid_and_require_fail_the_check(self):
        code, out, _ = self.fill("notice.hwpx", {"set": {"p13": "2026. 5. 4."}}, "--forbid", "2025", "--require", "없는말")
        self.assertEqual(code, 3)
        self.assertIn("✗ 남으면 안 되는 말 '2025'", out)
        self.assertIn("✗ 꼭 들어가야 할 말 '없는말'", out)

    def test_leftover_placeholders_fail_the_check(self):
        code, out, _ = self.fill("plan.hwpx", {"set": {"p6": "1. 추진 목적"}})
        self.assertEqual(code, 3)
        self.assertIn("✗ 아직 채우지 않은 자리표시", out)
        self.assertIn("{{학교명}}", out)
        self.assertIn("△ 빨강 글씨가 남은 자리", out)
        self.assertIn("△ 파랑 글씨가 남은 자리", out)
        self.assertIn("△ 빈 날짜·괄호 자리로 보이는 곳 2곳: p17 '2025.   .   .', p19 '(이름)'", out)

    def test_replace_not_found_is_reported(self):
        code, out, _ = self.fill("notice.hwpx", {"replace": {"없는 글자": "새 글자"}})
        self.assertEqual(code, 3)
        self.assertIn("✗ 값 파일 중 적용되지 않음", out)

    def test_multiline_cell_keeps_bullet_paragraphs(self):
        lines = ["□ 추진 방향", "ㅇ 학생 주도 프로젝트 운영", "ㅇ 지역 연계 체험", "- 마을 도서관, 과학관", "□ 세부 일정",
                 "ㅇ 3월: 계획 수립", "※ 일정은 바뀔 수 있음"]
        code, out, dst = self.fill("plan.hwpx", {"set": {"t0.r4.c1": "\n".join(lines)}})
        self.assertIn("✓ 구조", out)
        idx = H.Index(H.Package(dst))
        got = [H.ParaText(p).text for p in H.cell_paras(idx.slots["t0.r4.c1"].el)]
        self.assertEqual(got, lines)

    def test_null_deletes_paragraph_and_newline_adds_one(self):
        src = os.path.join(FIX, "plan.hwpx")
        n0 = len(H.Index(H.Package(src)).order)
        code, out, dst = self.fill("plan.hwpx", {"set": {"p3": None, "p4": None, "p6": "1. 추진 목적\n가. 첫째\n나. 둘째"}})
        t = texts(dst)
        self.assertEqual(len(H.Index(H.Package(dst)).order), n0)  # 2개 지우고 2개 늘림
        self.assertNotIn("빨간색 글씨는", "".join(t.values()))
        self.assertIn("가. 첫째", t.values())
        self.assertIn("✓ 짜임새", out)

    def test_black_makes_colored_text_plain(self):
        code, out, dst = self.fill("plan.hwpx", {
            "set": {"p7": "학생 참여 중심 수업으로 미래 역량을 기른다.", "p19": "담당 교사: 김하늘"}, "black": ["p7", "p19"]})
        self.assertIn("글자 모양 1개 추가(검정 글씨용)", out)   # 굵은 13pt 검정은 원래 없던 모양이라 새로 만든다
        self.assertIn("✓ 짜임새", out)
        pkg = H.Package(dst)
        idx = H.Index(pkg)
        for sid in ("p7", "p19"):
            for r in idx.slots[sid].el.findall(HP + "run"):
                st = pkg.styles.charpr(r.get("charPrIDRef"))
                self.assertEqual(st["color"], "#000000")
                self.assertFalse(st["italic"])
        st = pkg.styles.charpr(H.dominant_run(idx.slots["p19"].el).get("charPrIDRef"))
        self.assertTrue(st["bold"])
        self.assertEqual(st["height"], 1300)
        self.assertNotIn("p7 «파랑", out)
        self.assertNotIn("p19 «빨강", out)

    def test_fields_are_filled_in_place(self):
        src = os.path.join(FIX, "fields.hwpx")
        code, out, dst = self.fill("fields.hwpx", {"set": {
            "t0.r1.c0": "국어", "t0.r1.c1": "03", "t0.r1.c2": "4월 28일", "t0.r1.c3": "2학년 1반",
            "t0.r2.c1": "김하늘 (인)", "p3": "총 (4)쪽입니다."}})
        self.assertEqual(code, 0, out)
        self.assertIn("✓ 남은 자리표시", out)
        self.assertEqual(section(src).count(b"<hp:fieldBegin"), section(dst).count(b"<hp:fieldBegin"))
        self.assertEqual(section(src).count(b"<hp:fieldEnd"), section(dst).count(b"<hp:fieldEnd"))
        self.assertEqual(texts(dst)["t0.r1.c0"], "국어")

    def test_unfilled_fields_fail_the_check(self):
        code, out, _ = self.fill("fields.hwpx", {"set": {"t0.r1.c0": "국어"}})
        self.assertEqual(code, 3)
        self.assertIn("누름틀 '번호'", out)


class RowsAndDeleteTest(Case):
    def table(self, path, tid):
        return H.Index(H.Package(path)).tables[tid]["el"]

    def test_add_rows(self):
        code, out, dst = self.fill("plan.hwpx", {
            "add_rows": {"t1": {"after": 1, "count": 3}},
            "set": {"t1.r2.c0": "2", "t1.r2.c1": "김하늘", "t1.r4.c1": "이바다"}})
        self.assertIn("✓ 구조: 값 파일대로 바뀐 것(표 행", out)
        self.assertIn("✓ 짜임새", out)
        tbl = self.table(dst, "t1")
        self.assertEqual(tbl.get("rowCnt"), "8")
        self.assertEqual(len(tbl.findall(HP + "tr")), 8)
        self.assertEqual(H.table_issues(tbl), [])
        t = texts(dst)
        self.assertEqual(t["t1.r2.c1"], "김하늘")
        self.assertEqual(t["t1.r3.c1"], "")
        self.assertEqual(t["t1.r1.c1"], "홍길동")

    def test_add_rows_inside_vertical_merge_grows_it(self):
        code, out, dst = self.fill("plan.hwpx", {"add_rows": {"t0": {"after": 2, "count": 2}}})
        self.assertIn("세로 합침 칸 1개도 함께 늘림", out)
        tbl = self.table(dst, "t0")
        self.assertEqual(H.table_issues(tbl), [])
        idx = H.Index(H.Package(dst))
        self.assertEqual(H.cell_info(idx.slots["t0.r1.c0"].el, tbl)["rowSpan"], 5)
        self.assertEqual(texts(dst)["t0.r6.c0"], "세부 추진 내용")

    def test_del_rows_with_merged_cells(self):
        code, out, dst = self.fill("plan.hwpx", {"del_rows": {"t0": [1], "t1": [3, 4]}})
        self.assertIn("✓ 짜임새", out)
        t0, t1 = self.table(dst, "t0"), self.table(dst, "t1")
        self.assertEqual(H.table_issues(t0), [])
        self.assertEqual(t0.get("rowCnt"), "5")
        self.assertEqual(t1.get("rowCnt"), "3")
        t = texts(dst)
        self.assertEqual(t["t0.r1.c0"], "기본\n사항")   # 합친 칸은 다음 행으로 옮겨 남는다
        self.assertEqual(t["t0.r1.c1"], "기간")
        idx = H.Index(H.Package(dst))
        self.assertEqual(H.cell_info(idx.slots["t0.r1.c0"].el, t0)["rowSpan"], 2)

    def test_row_numbers_refer_to_the_original(self):
        code, out, dst = self.fill("plan.hwpx", {
            "add_rows": {"t1": {"after": 1, "count": 1}}, "del_rows": {"t1": [4]},
            "set": {"t1.r2.c1": "새 사람"}})
        tbl = self.table(dst, "t1")
        self.assertEqual(tbl.get("rowCnt"), "5")
        self.assertEqual(H.table_issues(tbl), [])
        self.assertEqual(texts(dst)["t1.r2.c1"], "새 사람")

    def test_delete_table_and_paragraph(self):
        src = os.path.join(FIX, "plan.hwpx")
        vals = {"delete": ["t2", "p3", "p4"]}
        code, out, dst = self.fill("plan.hwpx", vals)
        self.assertIn("표 t2 삭제('< 작성 요령 >", out)
        self.assertIn("✓ 구조: 값 파일대로 바뀐 것(표 3→2", out)
        self.assertNotIn("작성 요령", "".join(texts(dst).values()))
        self.assertEqual(len(H.Index(H.Package(dst)).tables), 2)
        code2, out2, _ = run("check", src, dst)
        self.assertIn("✗ 구조: 개체 수가 원본과 다름", out2)
        code3, out3, _ = run("check", src, dst, "--values", self.values(vals))
        self.assertIn("✓ 구조: 값 파일대로", out3)

    def test_cloned_rows_get_fresh_field_ids(self):
        code, out, dst = self.fill("fields.hwpx", {"add_rows": {"t0": {"after": 1, "count": 2}}})
        self.assertIn("✓ 짜임새", out)
        xml = section(dst).decode("utf-8")
        begins = re.findall(r'<hp:fieldBegin id="(\d+)"', xml)
        ends = re.findall(r'<hp:fieldEnd beginIDRef="(\d+)"', xml)
        self.assertEqual(len(begins), len(set(begins)))
        self.assertEqual(sorted(begins), sorted(ends))
        self.assertEqual(len(begins), 8 + 6 * 2)


class ManyTest(Case):
    VALUES = {"replace": {"{{번호}}": "{번호}", "{{상이름}}": "{상}", "{{학년}}": "{학년}", "{{반}}": "{반}",
                          "{{이름}}": "{이름}", "○ ○ ○": "박 한 결"}}

    def roster(self, encoding="utf-8", name="roster.csv"):
        p = self.path(name)
        text = "번호,이름,학년,반,상\r\n17,김하늘,3,2,최우수상\r\n18,이바다,3,4,우수상\r\n19,박솔잎,4,1,장려상\r\n"
        with open(p, "wb") as f:
            f.write(text.encode(encoding))
        return p

    def test_one_file_per_row(self):
        out_dir = self.path("상장")
        code, out, err = run("many", os.path.join(FIX, "award.hwpx"), self.values(self.VALUES), self.roster(),
                             "-o", out_dir, "--name", "{반}반_{이름}", "--require", "{이름}")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(sorted(os.listdir(out_dir)), ["1반_박솔잎.hwpx", "2반_김하늘.hwpx", "4반_이바다.hwpx"])
        t = texts(os.path.join(out_dir, "4반_이바다.hwpx"))
        self.assertEqual(t["p0"], "제 2026-18 호")
        self.assertEqual(t["p4"], "우수상")
        self.assertEqual(t["p5"], "제 3 학년 4 반   이름: 이바다")
        self.assertIn("결론: 3개 모두 문제없음", out)

    def test_cp949_roster_and_merge(self):
        out_dir = self.path("out")
        merged = self.path("합본.hwpx")
        code, out, err = run("many", os.path.join(FIX, "award.hwpx"), self.values(self.VALUES),
                             self.roster("cp949"), "-o", out_dir, "--merge", merged)
        self.assertEqual(code, 0, out + err)
        self.assertIn("✓ 합본", out)
        pkg = H.Package(merged)
        root = pkg.roots[pkg.sections[0]]
        self.assertEqual(sum(1 for p in root if p.get("pageBreak") == "1"), 2)
        self.assertEqual(len(list(root.iter(HP + "secPr"))), 1)
        body = "".join(texts(merged).values())
        for name in ("김하늘", "이바다", "박솔잎"):
            self.assertIn(name, body)
        self.assertEqual(H.integrity_issues(pkg), {})

    def test_json_roster(self):
        p = self.path("roster.json")
        with open(p, "w", encoding="utf-8") as f:
            json.dump([{"번호": 1, "이름": "최가람", "학년": 5, "반": 3, "상": "금상"}], f, ensure_ascii=False)
        code, out, _ = run("many", os.path.join(FIX, "award.hwpx"), self.values(self.VALUES), p, "-o", self.path("o"))
        self.assertEqual(code, 0, out)
        self.assertEqual(os.listdir(self.path("o")), ["01_1.hwpx"])

    def test_unknown_column_is_an_error(self):
        code, _, err = run("many", os.path.join(FIX, "award.hwpx"), self.values({"set": {"p4": "{성명}"}}),
                           self.roster(), "-o", self.path("o"))
        self.assertEqual(code, 2)
        self.assertIn("명단에 없는 열", err)
        self.assertFalse(os.path.exists(self.path("o")))

    def test_merge_refuses_page_total_and_reports(self):
        code, out, _ = run("many", os.path.join(FIX, "plan.hwpx"), self.values({"replace": {"{{학교명}}": "{이름}초등학교"}}),
                           self.roster(), "-o", self.path("o"), "--merge", self.path("m.hwpx"))
        self.assertIn("명단 3줄 → 3개 파일", out)
        self.assertTrue("✓ 합본" in out or "합본을 만들지 못함" in out)


class CheckCatchesDamageTest(Case):
    """일부러 망가뜨린 파일을 check가 잡아내는지."""

    def damaged(self, form, edit, member="Contents/section0.xml"):
        src = os.path.join(FIX, form)
        dst = self.path("damaged.hwpx")
        rewrite(src, dst, edit, member)
        code, out, err = run("check", src, dst)
        return code, out + err

    def test_wrong_row_count(self):
        code, out = self.damaged("plan.hwpx", lambda b: b.replace(b'rowCnt="6"', b'rowCnt="9"', 1))
        self.assertEqual(code, 3)
        self.assertIn("행 수 표시(9)와 실제 행 수(6)가 다름", out)

    def test_duplicate_cell_address(self):
        code, out = self.damaged("plan.hwpx", lambda b: b.replace(b'colAddr="1" rowAddr="0"', b'colAddr="0" rowAddr="0"', 1))
        self.assertEqual(code, 3)
        self.assertIn("서로 겹치는 칸", out)

    def test_dangling_style_reference(self):
        code, out = self.damaged("plan.hwpx", lambda b: re.sub(rb'charPrIDRef="\d+"', b'charPrIDRef="9999"', b, count=1))
        self.assertEqual(code, 3)
        self.assertIn("없는 글자 모양 번호를 가리킴(charPrIDRef=9999)", out)

    def test_missing_cell(self):
        def drop(b):
            i = b.index(b"<hp:tc ")
            j = b.index(b"</hp:tc>", i) + len(b"</hp:tc>")
            return b[:i] + b[j:]
        code, out = self.damaged("notice.hwpx", drop)
        self.assertEqual(code, 3)
        self.assertIn("칸이 빠진 자리", out)

    def test_unpaired_field(self):
        code, out = self.damaged("fields.hwpx", lambda b: re.sub(rb"<hp:fieldEnd [^>]*/>", b"", b, count=1))
        self.assertEqual(code, 3)
        self.assertIn("끝 표시가 없는 누름틀·필드 1개", out)

    def test_unknown_element(self):
        code, out = self.damaged("notice.hwpx", lambda b: b.replace(b"<hp:run ", b"<hp:bogus/><hp:run ", 1))
        self.assertEqual(code, 3)
        self.assertIn("원본에 없던 종류의 요소가 생김: bogus", out)

    def test_header_item_count(self):
        code, out = self.damaged(
            "notice.hwpx",
            lambda b: re.sub(rb'(<hh:charProperties itemCnt=")(\d+)"', lambda m: m.group(1) + b'%d"' % (int(m.group(2)) + 5), b, count=1),
            member="Contents/header.xml")
        self.assertEqual(code, 3)
        self.assertIn("Contents/header.xml이 바뀜", out)
        self.assertIn("개수 표시", out)

    def test_stale_layout_cache(self):
        stale = (b'<hp:linesegarray><hp:lineseg textpos="0" vertpos="0" vertsize="1000" textheight="1000" baseline="850" '
                 b'spacing="600" horzpos="0" horzsize="42520" flags="393216"/><hp:lineseg textpos="900" vertpos="1600" '
                 b'vertsize="1000" textheight="1000" baseline="850" spacing="600" horzpos="0" horzsize="42520" '
                 b'flags="393216"/></hp:linesegarray></hp:p>')
        code, out = self.damaged("notice.hwpx", lambda b: b.replace(b"</hp:p>", stale, 1))
        self.assertEqual(code, 3)
        self.assertIn("줄 배치 정보가 글자 수와 맞지 않는 문단 1곳", out)

    def test_removed_namespace_declaration_is_noticed(self):
        def edit(b):
            m = re.search(rb' xmlns:hp10="[^"]*"', b)
            return b.replace(m.group(0), b"", 1)
        code, out = self.damaged("notice.hwpx", edit)
        self.assertEqual(code, 3)
        self.assertIn("첫머리(이름공간 선언)가 바뀜", out)


class ErrorsTest(Case):
    def test_missing_file(self):
        code, _, err = run("slots", self.path("없는파일.hwpx"))
        self.assertEqual(code, 2)
        self.assertIn("파일이 없습니다", err)

    def test_unknown_slot_suggests_neighbours(self):
        code, out, _ = self.fill("notice.hwpx", {"set": {"t0.r9.c9": "x"}})
        self.assertEqual(code, 2)
        self.assertIn("없는 자리 번호", out)
        self.assertFalse(os.path.exists(self.path("out.hwpx")))

    def test_output_must_differ_from_form(self):
        work = self.path("form.hwpx")
        shutil.copy(os.path.join(FIX, "notice.hwpx"), work)
        code, _, err = run("fill", work, self.values({"set": {"p13": "2026. 5. 4."}}), "-o", work)
        self.assertEqual(code, 2)
        self.assertIn("원본과 다르게", err)

    def test_bad_values_file(self):
        p = self.path("bad.json")
        with open(p, "w", encoding="utf-8") as f:
            f.write("{ 이건 JSON이 아님 }")
        code, _, err = run("fill", os.path.join(FIX, "notice.hwpx"), p, "-o", self.path("o.hwpx"))
        self.assertEqual(code, 2)
        self.assertIn("JSON", err)
        code, _, err = run("fill", os.path.join(FIX, "notice.hwpx"), self.values({"sets": {}}), "-o", self.path("o.hwpx"))
        self.assertEqual(code, 2)
        self.assertIn("모르는 항목", err)

    def test_hwp_and_non_hwpx_are_explained(self):
        code, _, err = run("slots", os.path.join(FIX, "notice.hwp"))
        self.assertEqual(code, 2)
        self.assertIn("convert", err)
        junk = self.path("junk.hwpx")
        with open(junk, "wb") as f:
            f.write(b"hello")
        code, _, err = run("slots", junk)
        self.assertEqual(code, 2)
        self.assertIn("HWPX(zip) 파일이 아닙니다", err)

    def test_refuses_rows_that_cannot_be_deleted(self):
        code, out, _ = self.fill("plan.hwpx", {"del_rows": {"t2": [0]}})
        self.assertEqual(code, 2)
        self.assertIn('"delete": ["t2"]', out)


class PathsAndCliTest(Case):
    def test_korean_names_with_spaces(self):
        form = self.path("가정 통신문 (2025).hwpx")
        shutil.copy(os.path.join(FIX, "notice.hwpx"), form)
        dst = self.path("가정 통신문 (2026) 결과.hwpx")
        code, out, err = run("fill", form, self.values({"set": {"p13": "2026. 5. 4."}}), "-o", dst)
        self.assertEqual(code, 0, out + err)
        self.assertTrue(os.path.exists(dst))

    def test_command_line_entry_point(self):
        env = dict(os.environ, PYTHONIOENCODING="")
        r = subprocess.run([sys.executable, SCRIPT, "slots", os.path.join(FIX, "notice.hwpx")],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
        self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8", "replace"))
        self.assertIn("현장체험학습", r.stdout.decode("utf-8"))
        r = subprocess.run([sys.executable, SCRIPT, "slots", self.path("no.hwpx")],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
        self.assertEqual(r.returncode, 2)

    def test_repo_tools_print_korean_on_any_console(self):
        """영어 윈도우(cp1252)처럼 한글을 못 찍는 화면에서도 저장소 도구가 안내를 찍다가 멈추지 않는다."""
        env = dict(os.environ, PYTHONIOENCODING="ascii", PYTHONUTF8="0")
        tools = os.path.join(HERE, "..", "tools")
        r = subprocess.run([sys.executable, os.path.join(tools, "build_zip.py")],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
        self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8", "replace"))
        self.assertIn("개 파일", r.stdout.decode("utf-8"))
        for name in ("set_repo.py", "update_engine.py"):      # 인자 없이 부르면 사용법만 보여 주고 끝난다
            r = subprocess.run([sys.executable, os.path.join(tools, name)],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
            err = r.stderr.decode("utf-8", "replace")
            self.assertNotEqual(r.returncode, 0, name)
            self.assertNotIn("Traceback", err, name)
            self.assertIn("python tools/" + name, err, name)

    def test_script_does_not_touch_the_network_modules(self):
        with open(SCRIPT, encoding="utf-8") as f:
            src = f.read()
        for word in ("import socket", "urllib", "requests", "http.client", "subprocess"):
            self.assertNotIn(word, src)


def build_tool():
    """tools/build_zip.py를 모듈로 불러온다."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("build_zip", os.path.join(HERE, "..", "tools", "build_zip.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class LiteZipTest(Case):
    """경량판 zip: 엔진 파일 200여 개를 하나로 묶어, 파일 수 제한이 있는 곳에도 올릴 수 있게 한 것."""

    def build(self, name="dist"):
        made = build_tool().build(self.path(name))
        return made["full"][0], made["lite"][0]

    def test_lite_zip_is_small_and_holds_the_same_skill(self):
        full_path, lite_path = self.build()
        with zipfile.ZipFile(full_path) as full, zipfile.ZipFile(lite_path) as lite:
            self.assertGreater(len(full.namelist()), 50)
            self.assertLessEqual(len(lite.namelist()), 15)          # 업로드 제한(50개)보다 넉넉히 적다
            bundle = "school-hwpx-form/engine/" + H.ENGINE_BUNDLE   # 도구가 찾는 이름과 같아야 한다
            self.assertIn(bundle, lite.namelist())
            for name in lite.namelist():                            # 묶음 말고는 기본판과 한 글자도 다르지 않다
                if name != bundle:
                    self.assertEqual(lite.read(name), full.read(name), name)
            outside = [n for n in full.namelist() if "/engine/" not in n]
            self.assertEqual([n for n in outside if n not in lite.namelist()], [])
            with zipfile.ZipFile(io.BytesIO(lite.read(bundle))) as inner:   # 묶음 안 = 기본판의 engine/ 파일들
                packed = {n: inner.read(n) for n in inner.namelist()}
            engine = {n.split("/engine/", 1)[1]: full.read(n) for n in full.namelist()
                      if "/engine/" in n and not n.endswith("/VENDOR.md")}
            self.assertEqual(packed, engine)
            self.assertIn("hwpx/__init__.py", packed)
        again_full, again_lite = self.build("dist2")                # 같은 내용이면 늘 같은 zip
        self.assertEqual((sha(full_path), sha(lite_path)), (sha(again_full), sha(again_lite)))

    @unittest.skipUnless(ENGINE, "python-hwpx 엔진은 Python 3.10 이상에서만 돈다")
    def test_lite_zip_runs_like_the_full_one(self):
        _, lite_path = self.build()
        with zipfile.ZipFile(lite_path) as z:
            z.extractall(self.path("skill"))
        script = os.path.join(self.path("skill"), "school-hwpx-form", "scripts", "hwpx_form.py")
        listing = lambda: sorted(os.path.join(b, n) for b, _, names in os.walk(self.path("skill")) for n in names)
        before = listing()
        os.makedirs(self.path("tmp"))
        env = dict(os.environ, TMPDIR=self.path("tmp"), TEMP=self.path("tmp"), TMP=self.path("tmp"))
        env.pop("PYTHONPATH", None)

        def lite(*argv):
            r = subprocess.run([sys.executable, script] + [str(a) for a in argv],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
            return r.returncode, r.stdout.decode("utf-8"), r.stderr.decode("utf-8", "replace")

        code, out, err = lite("convert", os.path.join(FIX, "notice.hwp"), "-o", self.path("lite.hwpx"))
        self.assertEqual(code, 0, out + err)
        code, out, err = run("convert", os.path.join(FIX, "notice.hwp"), "-o", self.path("full.hwpx"))
        self.assertEqual(code, 0, out + err)
        self.assertEqual(sha(self.path("lite.hwpx")), sha(self.path("full.hwpx")))   # 기본판과 같은 결과
        vals = self.values({"replace": {"2025": "2026"}})
        code, out, err = lite("fill", os.path.join(FIX, "notice.hwpx"), vals, "-o", self.path("o.hwpx"))
        self.assertEqual(code, 0, out + err)
        self.assertIn("✓ 열기 시험: python-hwpx로 정상 열림", out)
        self.assertEqual(listing(), before)                    # 스킬 폴더에는 아무것도 생기지 않는다
        self.assertEqual(os.listdir(self.path("tmp")), [])     # 임시로 푼 엔진은 끝나면 지워진다

    def test_engine_bundle_with_odd_paths_is_refused(self):
        bad = self.path("bad.zip")
        with zipfile.ZipFile(bad, "w") as z:
            z.writestr("../outside.py", "x = 1")
        saved = H._engine_unpacked
        H._engine_unpacked = None
        try:
            with self.assertRaises(RuntimeError):
                H.unpack_engine(bad)
            self.assertIsNone(H._engine_unpacked)
        finally:
            H._engine_unpacked = saved
        self.assertFalse(os.path.exists(os.path.join(os.path.dirname(bad), "..", "outside.py")))


@unittest.skipUnless(ENGINE, "python-hwpx 엔진은 Python 3.10 이상에서만 돈다")
class EngineTest(Case):
    def test_convert_hwp(self):
        dst = self.path("변환.hwpx")
        code, out, err = run("convert", os.path.join(FIX, "notice.hwp"), "-o", dst)
        self.assertEqual(code, 0, out + err)
        self.assertIn("변환 완료", out)
        self.assertIn("현장체험학습 참가 회신서", "".join(texts(dst).values()))
        code, out, _ = run("fill", dst, self.values({"set": {"p13": "2026. 5. 4."}}), "-o", self.path("r.hwpx"))
        self.assertEqual(code, 0, out)

    def test_open_check_runs(self):
        code, out, _ = self.fill("notice.hwpx", {"set": {"p13": "2026. 5. 4."}})
        self.assertIn("✓ 열기 시험: python-hwpx로 정상 열림 · 규격 검사에서 새 오류 없음", out)

    def test_engine_flags_dangling_reference(self):
        src = os.path.join(FIX, "plan.hwpx")
        dst = self.path("d.hwpx")
        rewrite(src, dst, lambda b: re.sub(rb'charPrIDRef="\d+"', b'charPrIDRef="9999"', b, count=1))
        _, out, _ = run("check", src, dst)
        self.assertIn("규격 검사에서 원본에 없던 오류", out)


if __name__ == "__main__":
    unittest.main(verbosity=2)
