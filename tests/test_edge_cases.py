"""hwpx_form.py 자동 시험 2: 까다로운 경우(누름틀, 칸 안의 표, 쪽 나누기, 링크, 잘못된 입력 등).

tests/fixtures의 양식을 시험 안에서 조금씩 고쳐(XML을 직접 손봐) 여러 모양의 양식을 만든다.
"""
import json
import os
import sys
import unittest
import zipfile

from test_hwpx_form import ENGINE, FIX, Case, H, rewrite, run, section, texts

HP = H.HP
etree = H.etree


def edit(src, dst, fn):
    """section0.xml을 요소 나무로 고쳐 다른 이름으로 저장한다."""
    def change(data):
        root, prolog = H.parse_xml(data)
        fn(root)
        return H.dump_xml(root, prolog)
    rewrite(src, dst, change)
    return dst


def body_paras(root):
    return [p for p in root if H.local(p) == "p"]


def xml(text):
    return etree.fromstring(f'<x xmlns:hp="{H.NS_HP}">{text}</x>')[0]


def slots_of(path):
    return H.Index(H.Package(path))


LINK = ('<hp:run charPrIDRef="0"><hp:ctrl><hp:fieldBegin id="777" type="HYPERLINK" name="" editable="0" dirty="1" '
        'zorder="-1" fieldid="777"><hp:parameters cnt="2" name=""><hp:stringParam name="Command">%s</hp:stringParam>'
        '<hp:stringParam name="Path">%s</hp:stringParam></hp:parameters></hp:fieldBegin></hp:ctrl><hp:t>%s</hp:t>'
        '<hp:ctrl><hp:fieldEnd beginIDRef="777" fieldid="777"/></hp:ctrl></hp:run>')


class ReplaceTest(Case):
    def test_replace_does_not_chain(self):
        code, out, dst = self.fill("notice.hwpx", {"replace": {"09:00": "15:00", "15:00": "18:00"}})
        self.assertEqual(code, 0, out)
        self.assertIn("15:00 ~ 18:00", texts(dst)["p5"])

    def test_longer_key_wins(self):
        code, out, dst = self.fill("notice.hwpx", {"replace": {"2025": "X", "2025학년도": "2026학년도"}})
        self.assertTrue(texts(dst)["p0"].startswith("2026학년도"), out)
        self.assertIn("X. 5. 14.", texts(dst)["p5"])

    def with_link(self, command, path, shown):
        def add(root):
            body_paras(root)[14].append(xml(LINK % (command, path, shown)))
        return edit(os.path.join(FIX, "notice.hwpx"), self.path("link.hwpx"), add)

    def test_replace_also_changes_link_address(self):
        form = self.with_link("mailto:old@school.kr;2;0;0", "mailto:old@school.kr", "old@school.kr")
        code, out, _ = run("fill", form, self.values({"replace": {"old@school.kr": "new@school.kr"}}),
                           "-o", self.path("o.hwpx"), "--forbid", "old@school.kr")
        self.assertEqual(code, 0, out)
        self.assertIn("링크 주소 1곳", out)
        data = section(self.path("o.hwpx"))
        self.assertIn(b"mailto:new@school.kr;2;0;0", data)
        self.assertIn(b'name="Path">mailto:new@school.kr<', data)
        self.assertNotIn(b"old@school.kr", data)

    def test_escaped_link_address(self):
        form = self.with_link("https\\://old.example.kr/a;1;0;0;", "https://old.example.kr/a", "누리집")
        code, out, _ = run("fill", form, self.values({"replace": {"old.example.kr": "new.example.kr"}}),
                           "-o", self.path("o.hwpx"))
        self.assertEqual(code, 0, out)
        self.assertIn(b"https\\://new.example.kr/a;1;0;0;", section(self.path("o.hwpx")))

    def test_stale_link_address_is_noticed(self):
        form = self.with_link("mailto:old@school.kr;2;0;0", "mailto:old@school.kr", "old@school.kr")
        code, out, _ = run("fill", form, self.values({"set": {"p14": "한빛초등학교장new@school.kr"}}),
                           "-o", self.path("o.hwpx"), "--forbid", "old@school.kr")
        self.assertEqual(code, 3, out)
        self.assertIn("링크 주소에 남음", out)
        self.assertIn("△ 링크의 글자는", out)


class NumberingTest(Case):
    """set·black·delete의 번호는 모두 같은 기준(set으로 문단이 지워지거나 늘어도 밀리지 않는다)."""

    def colors(self, path):
        pkg = H.Package(path)
        idx = H.Index(pkg)
        out = {}
        for sid in idx.order:
            s = idx.slots[sid]
            if s.kind == "para":
                out[idx.slot_text(s)] = {H.color_name(pkg.styles.charpr(r.get("charPrIDRef"))["color"])
                                         for r in s.el if H.local(r) == "run" and "".join(H.ParaText_run_text(r))}
        return out

    def test_black_after_deleting_earlier_paragraphs(self):
        code, out, dst = self.fill("plan.hwpx", {"set": {"p3": None, "p4": None, "p7": "학생이 스스로 배우는 수업을 만든다."},
                                                 "black": ["p7"]})
        col = self.colors(dst)
        self.assertEqual(col["학생이 스스로 배우는 수업을 만든다."], {""})
        self.assertIn("빨강", col["담당 교사: (이름)"])  # 다른 문단은 그대로
        self.assertIn("p7: 색 글씨를 검정으로", out)

    def test_black_covers_paragraphs_added_by_the_same_set(self):
        _, out, dst = self.fill("plan.hwpx", {"set": {"p7": "첫째 목적\n둘째 목적"}, "black": ["p7"]})
        col = self.colors(dst)
        self.assertEqual(col["첫째 목적"], {""})
        self.assertEqual(col["둘째 목적"], {""})
        self.assertIn("p7 아래 새 문단", out)

    def test_delete_after_deleting_earlier_paragraphs(self):
        _, out, dst = self.fill("plan.hwpx", {"set": {"p3": None}, "delete": ["p4"]})
        got = list(texts(dst).values())
        self.assertFalse([t for t in got if "빨간색 글씨" in t or "파란색 글씨" in t], out)
        self.assertTrue([t for t in got if t.startswith("(예시)")])

    def test_black_takes_a_whole_table(self):
        _, out, _ = self.fill("plan.hwpx", {"black": ["t0"]})
        self.assertIn("t0: 색 글씨가 없음", out)

    def test_bad_numbers_are_refused_before_anything_changes(self):
        for values, word in (({"black": ["p999"]}, "black"), ({"delete": ["t0.r1.c1"]}, "delete"),
                             ({"set": {"p7": None}, "delete": ["p7"]}, "같은 자리")):
            code, out, dst = self.fill("plan.hwpx", values)
            self.assertEqual(code, 2, out)
            self.assertIn(word, out)
            self.assertFalse(os.path.exists(dst))


class ParagraphTest(Case):
    def test_page_break_moves_to_the_next_paragraph(self):
        form = edit(os.path.join(FIX, "notice.hwpx"), self.path("pb.hwpx"),
                    lambda root: body_paras(root)[5].set("pageBreak", "1"))
        for values in ({"set": {"p5": None}}, {"delete": ["p5"]}):
            code, out, _ = run("fill", form, self.values(values), "-o", self.path("o.hwpx"))
            root, _ = H.parse_xml(section(self.path("o.hwpx")))
            paras = body_paras(root)
            self.assertTrue(H.ParaText(paras[5]).text.startswith("2. 장소"), out)
            self.assertEqual(paras[5].get("pageBreak"), "1")
            self.assertEqual(sum(p.get("pageBreak") == "1" for p in paras), 1)

    def test_bookmark_paragraph_is_emptied_not_removed(self):
        def add(root):
            body_paras(root)[6].append(xml('<hp:run charPrIDRef="0"><hp:ctrl><hp:bookmark name="여기"/></hp:ctrl></hp:run>'))
        form = edit(os.path.join(FIX, "notice.hwpx"), self.path("bm.hwpx"), add)
        code, out, _ = run("fill", form, self.values({"set": {"p6": None}}), "-o", self.path("o.hwpx"))
        self.assertEqual(code, 0, out)
        self.assertIn("글자만 비움", out)
        self.assertIn(b"<hp:bookmark", section(self.path("o.hwpx")))
        self.assertEqual(texts(self.path("o.hwpx"))["p6"], "")


def nested_form(dst):
    """plan.hwpx의 t0.r4.c1 칸을 '글 / 안에 든 표 / 글' 모양으로 만든다."""
    def build(root):
        idx_cells = [tc for tc in root.iter(HP + "tc")]
        cell = next(tc for tc in idx_cells if H.cell_text(tc).startswith("□ 추진 방향"))
        paras = H.cell_paras(cell)
        inner = xml(
            '<hp:tbl id="424242" zOrder="9" numberingType="TABLE" textWrap="TOP_AND_BOTTOM" textFlow="BOTH_SIDES" lock="0" '
            'dropcapstyle="None" pageBreak="CELL" repeatHeader="1" rowCnt="1" colCnt="1" cellSpacing="0" '
            'borderFillIDRef="1" noAdjust="0"><hp:sz width="20000" widthRelTo="ABSOLUTE" height="2000" '
            'heightRelTo="ABSOLUTE" protect="0"/><hp:pos treatAsChar="1" affectLSpacing="0" flowWithText="1" '
            'allowOverlap="0" holdAnchorAndSO="0" vertRelTo="PARA" horzRelTo="PARA" vertAlign="TOP" horzAlign="LEFT" '
            'vertOffset="0" horzOffset="0"/><hp:inMargin left="510" right="510" top="141" bottom="141"/><hp:tr>'
            '<hp:tc name="" header="0" hasMargin="0" protect="0" editable="0" dirty="0" borderFillIDRef="1">'
            '<hp:subList id="" textDirection="HORIZONTAL" lineWrap="BREAK" vertAlign="CENTER" linkListIDRef="0" '
            'linkListNextIDRef="0" textWidth="0" textHeight="0" hasTextRef="0" hasNumRef="0">'
            '<hp:p id="0" paraPrIDRef="0" styleIDRef="0" pageBreak="0" columnBreak="0" merged="0">'
            '<hp:run charPrIDRef="0"><hp:t>핵심 목표</hp:t></hp:run></hp:p></hp:subList>'
            '<hp:cellAddr colAddr="0" rowAddr="0"/><hp:cellSpan colSpan="1" rowSpan="1"/>'
            '<hp:cellSz width="20000" height="2000"/><hp:cellMargin left="510" right="510" top="141" bottom="141"/>'
            '</hp:tc></hp:tr></hp:tbl>')
        host = H.clone_para(paras[0])
        run_ = host.find(HP + "run")
        run_.insert(0, inner)
        paras[1].addnext(host)
    return edit(os.path.join(FIX, "plan.hwpx"), dst, build)


class CellTest(Case):
    def kinds(self, path, sid):
        """칸 안 문단을 차례로: 글자 또는 '<표>'"""
        idx = slots_of(path)
        return ["<표>" if H.is_anchor(p) else H.ParaText(p).text for p in H.cell_paras(idx.slots[sid].el)]

    def test_slots_show_where_the_inner_table_sits(self):
        form = nested_form(self.path("n.hwpx"))
        _, out, _ = run("slots", form, "--only", "t0.r4.c1", "--full")
        self.assertRegex(out, r"ㅇ 학생 참여 중심 수업 운영⏎\(표 t1 자리\)⏎- 토의")

    def test_marker_line_pins_the_inner_table(self):
        form = nested_form(self.path("n.hwpx"))
        new = "□ 새 방향\nㅇ 첫째\nㅇ 둘째\n(표 t1 자리)\n- 표 아래 글"
        code, out, _ = run("fill", form, self.values({"set": {"t0.r4.c1": new}}), "-o", self.path("o.hwpx"))
        self.assertIn("✓ 짜임새", out)
        self.assertEqual(self.kinds(self.path("o.hwpx"), "t0.r4.c1"), ["□ 새 방향", "ㅇ 첫째", "ㅇ 둘째", "<표>", "- 표 아래 글"])
        self.assertNotIn("자리)", texts(self.path("o.hwpx"))["t0.r4.c1"])
        self.assertNotIn("나눠 썼습니다", out)

    def test_without_marker_text_stays_on_its_side_of_the_table(self):
        form = nested_form(self.path("n.hwpx"))
        before = self.kinds(form, "t0.r4.c1")
        new = [("ㅇ 고친 줄" if t.startswith("ㅇ") else "- 고친 줄" if t.startswith("-") else t)
               for t in before if t != "<표>"]
        code, out, _ = run("fill", form, self.values({"set": {"t0.r4.c1": "\n".join(new)}}), "-o", self.path("o.hwpx"))
        after = self.kinds(self.path("o.hwpx"), "t0.r4.c1")
        self.assertEqual(after.index("<표>"), before.index("<표>"), out)
        self.assertEqual([t for t in after if t != "<표>"], new)
        self.assertIn("나눠 썼습니다", out)

    def test_reworded_lines_before_the_table_stay_before_it(self):
        """표 아래 한 줄만 원래 글과 비슷해도, 표 위에 있던 줄 수만큼은 표 위에 남는다."""
        form = nested_form(self.path("n.hwpx"))
        before = self.kinds(form, "t0.r4.c1")
        cut = before.index("<표>")
        below = [t for t in before[cut + 1:] if t.strip()]
        new = ["가나다라 %d" % n for n in range(len([t for t in before[:cut] if t.strip()]))]
        new += [below[0] + " (고침)"] + ["마바사아 %d" % n for n in range(len(below) - 1)]
        run("fill", form, self.values({"set": {"t0.r4.c1": "\n".join(new)}}), "-o", self.path("o.hwpx"))
        after = self.kinds(self.path("o.hwpx"), "t0.r4.c1")
        self.assertEqual([t for t in after if t != "<표>"], new)
        self.assertEqual(after.index("<표>"), len([t for t in before[:cut] if t.strip()]), after)

    def test_text_with_a_spaces_only_line_for_the_table_goes_back_in_place(self):
        """표 문단에 공백이 들어 있는 양식: 읽은 글(표 자리가 공백 줄)을 고쳐 되돌려 써도 표가 제자리에 있고 문단이 늘지 않는다."""
        form = nested_form(self.path("n.hwpx"))

        def pad(root):
            tbl = next(t for t in root.iter(HP + "tbl") if t.get("id") == "424242")
            etree.SubElement(tbl.getparent(), HP + "t").text = "  "
        form = edit(form, self.path("n2.hwpx"), pad)
        before = self.kinds(form, "t0.r4.c1")
        old = texts(form)["t0.r4.c1"]
        self.assertIn("\n  \n", old)
        run("fill", form, self.values({"set": {"t0.r4.c1": old}}), "-o", self.path("same.hwpx"))
        self.assertEqual(section(form), section(self.path("same.hwpx")))
        new = old.replace("학생 참여", "학생 주도")
        self.assertNotEqual(new, old)
        run("fill", form, self.values({"set": {"t0.r4.c1": new}}), "-o", self.path("o.hwpx"))
        after = self.kinds(self.path("o.hwpx"), "t0.r4.c1")
        self.assertEqual(len(after), len(before))
        self.assertEqual(after.index("<표>"), before.index("<표>"))
        self.assertEqual(texts(self.path("o.hwpx"))["t0.r4.c1"], new)

    def test_emptying_or_shortening_a_cell_keeps_the_inner_table(self):
        form = nested_form(self.path("n.hwpx"))
        for new, want in (("", ["<표>"]), ("한 줄만", ["한 줄만", "<표>"]),
                          ("□ 하나\nㅇ 둘\n- 셋\n- 넷", ["□ 하나", "ㅇ 둘", "<표>", "- 셋", "- 넷"])):
            code, out, _ = run("fill", form, self.values({"set": {"t0.r4.c1": new}}), "-o", self.path("o.hwpx"))
            self.assertIn("✓ 짜임새", out)
            self.assertEqual(self.kinds(self.path("o.hwpx"), "t0.r4.c1"), want, out)

    def test_paragraph_order_is_kept_when_a_pinned_paragraph_is_reused(self):
        def build(root):
            cell = next(tc for tc in root.iter(HP + "tc") if H.cell_text(tc).startswith("□ 추진 방향"))
            paras = H.cell_paras(cell)
            for p in paras[2:]:
                p.getparent().remove(p)
            paras[1].find(HP + "run").insert(0, xml(
                '<hp:pic id="77"><hp:sz width="10" height="10"/><hp:pos treatAsChar="0"/></hp:pic>'))
            H.ParaText(paras[0]).set_text("제목")
            H.ParaText(paras[1]).set_text("")
        form = edit(os.path.join(FIX, "plan.hwpx"), self.path("pin.hwpx"), build)
        new = "□ 하나\n ㅇ 둘\n  - 셋\n□ 넷"
        run("fill", form, self.values({"set": {"t0.r4.c1": new}}), "-o", self.path("o.hwpx"))
        self.assertEqual(texts(self.path("o.hwpx"))["t0.r4.c1"], new)
        self.assertEqual(section(self.path("o.hwpx")).count(b"<hp:pic"), 1)

    def test_unchanged_text_around_the_table_changes_nothing(self):
        form = nested_form(self.path("n.hwpx"))
        same = texts(form)["t0.r4.c1"]
        run("fill", form, self.values({"set": {"t0.r4.c1": same}}), "-o", self.path("o.hwpx"))
        self.assertEqual(section(form), section(self.path("o.hwpx")))

    def test_forced_line_breaks_stay_inside_one_paragraph(self):
        def build(root):
            cell = next(tc for tc in root.iter(HP + "tc") if H.cell_text(tc).startswith("□ 추진 방향"))
            first = H.cell_paras(cell)[0].find(HP + "run/" + HP + "t")
            first.text = "□ 추진"
            etree.SubElement(first, HP + "lineBreak").tail = "방향"
        form = edit(os.path.join(FIX, "plan.hwpx"), self.path("lb.hwpx"), build)
        old = texts(form)["t0.r4.c1"]
        self.assertTrue(old.startswith("□ 추진\n방향\n"))
        run("fill", form, self.values({"set": {"t0.r4.c1": old}}), "-o", self.path("same.hwpx"))
        self.assertEqual(section(form), section(self.path("same.hwpx")))
        run("fill", form, self.values({"set": {"t0.r4.c1": old.replace("방향", "방침")}}), "-o", self.path("o.hwpx"))
        idx = slots_of(self.path("o.hwpx"))
        n_before = len(H.cell_paras(slots_of(form).slots["t0.r4.c1"].el))
        self.assertEqual(len(H.cell_paras(idx.slots["t0.r4.c1"].el)), n_before)
        self.assertEqual(section(self.path("o.hwpx")).count(b"<hp:lineBreak"), 1)


class FieldTest(Case):
    def inside(self, path, sid):
        """자리 안 누름틀들에 든 글자"""
        s = slots_of(path).slots[sid]
        out = []
        for p in (H.cell_paras(s.el) if s.kind == "cell" else [s.el]):
            pt = H.ParaText(p)
            out += [pt.text[f["a"]:f["b"]] for f in pt.click_fields()]
        return out

    def test_values_land_inside_the_fields(self):
        code, out, dst = self.fill("fields.hwpx", {"set": {
            "t0.r1.c0": "국어", "t0.r1.c2": "4월 28일", "t0.r1.c3": "2학년 1반", "t0.r2.c1": "김하늘 (인)",
            "p3": "총 (4)쪽입니다.", "t0.r1.c1": "03"}})
        self.assertEqual(code, 0, out)
        self.assertEqual(self.inside(dst, "t0.r1.c0"), ["국어"])
        self.assertEqual(self.inside(dst, "t0.r1.c2"), ["4", "28"])
        self.assertEqual(self.inside(dst, "t0.r1.c3"), ["2", "1"])
        self.assertEqual(self.inside(dst, "t0.r2.c1"), ["김하늘"])
        self.assertEqual(self.inside(dst, "p3"), ["4"])

    def test_emptied_field_can_be_filled_again(self):
        _, _, first = self.fill("fields.hwpx", {"set": {"t0.r1.c2": "월 일"}}, out="empty.hwpx")
        self.assertEqual(self.inside(first, "t0.r1.c2"), ["", ""])
        code, out, _ = run("slots", first, "--only", "t0.r1.c2")
        self.assertIn("«누름틀|»월 «누름틀|»일", out)
        run("fill", first, self.values({"set": {"t0.r1.c2": "4월 28일"}}), "-o", self.path("o.hwpx"))
        self.assertEqual(self.inside(self.path("o.hwpx"), "t0.r1.c2"), ["4", "28"])

    def test_rewritten_frame_still_gives_the_exact_text(self):
        code, out, dst = self.fill("fields.hwpx", {"set": {"t0.r1.c2": "2026. 4. 28.(화) 2교시"}})
        self.assertEqual(texts(dst)["t0.r1.c2"], "2026. 4. 28.(화) 2교시")
        self.assertEqual(section(dst).count(b"<hp:fieldBegin"), section(os.path.join(FIX, "fields.hwpx")).count(b"<hp:fieldBegin"))
        if any(not t.strip() for t in self.inside(dst, "t0.r1.c2")):
            self.assertIn("누름틀 밖의 글자는 원본 그대로", out)

    def test_marks_copied_from_slots_are_stripped(self):
        _, out, dst = self.fill("fields.hwpx", {"set": {"t0.r1.c0": "«누름틀|국어»", "p0": "«굵게|2026학년도 정기시험»"}})
        self.assertEqual(texts(dst)["t0.r1.c0"], "국어")
        self.assertEqual(texts(dst)["p0"], "2026학년도 정기시험")
        self.assertIn("표시는 떼고", out)


class RowsTest(Case):
    def test_new_rows_do_not_copy_pictures(self):
        def add(root):
            tbl = list(root.iter(HP + "tbl"))[1]
            cell = tbl.findall(HP + "tr")[1].findall(HP + "tc")[3]
            cell.find(".//" + HP + "run").append(xml('<hp:pic id="909090"><hp:sz width="100" height="100"/></hp:pic>'))
        form = edit(os.path.join(FIX, "plan.hwpx"), self.path("pic.hwpx"), add)
        code, out, _ = run("fill", form, self.values({"add_rows": {"t1": {"after": 1, "count": 2}}}), "-o", self.path("o.hwpx"))
        self.assertEqual(section(self.path("o.hwpx")).count(b"<hp:pic"), 1, out)
        self.assertIn("새 행에 넣지 않음", out)
        self.assertIn("✓ 구조", out)

    def test_new_rows_are_empty_even_inside_inner_tables(self):
        form = nested_form(self.path("n.hwpx"))
        code, out, _ = run("fill", form, self.values({"add_rows": {"t0": {"after": 4, "count": 1}}}), "-o", self.path("o.hwpx"))
        got = texts(self.path("o.hwpx"))
        new_inner = [sid for sid, t in got.items() if sid.startswith("t2.")]
        self.assertEqual([got[s] for s in new_inner], [""], out)
        self.assertEqual(got["t1.r0.c0"], "핵심 목표")
        self.assertIn("✓ 짜임새", out)

    def test_table_without_cell_addresses_is_refused(self):
        def drop(root):
            addr = next(root.iter(HP + "cellAddr"))
            addr.getparent().remove(addr)
        form = edit(os.path.join(FIX, "plan.hwpx"), self.path("noaddr.hwpx"), drop)
        code, out, err = run("fill", form, self.values({"add_rows": {"t0": {"after": 1, "count": 1}}}), "-o", self.path("o.hwpx"))
        self.assertEqual(code, 2)
        self.assertIn("cellAddr", err)


class ReportTest(Case):
    def test_changes_are_listed_once_with_the_numbers_used(self):
        code, out, _ = self.fill("plan.hwpx", {"del_rows": {"t1": [2, 3]}, "delete": ["t2"],
                                               "set": {"p3": None, "p7": "새 목적", "t1.r2.c1": "김하늘"}})
        self.assertIn("원본 t1.r2 행: (행 삭제) 빈 행", out)
        self.assertIn("원본 t1.r3 행: (행 삭제) 빈 행", out)
        self.assertIn("표 t2: (표 삭제)", out)
        self.assertIn("p3: (문단 삭제)", out)
        self.assertIn("  t1.r2.c1: (빈칸) → '김하늘'", out)
        self.assertNotIn("새로 생김", out)
        self.assertEqual(out.count("  p7: "), 1)

    def test_long_text_shows_the_changed_part(self):
        old = texts(os.path.join(FIX, "notice.hwpx"))["p11"]
        _, out, _ = self.fill("notice.hwpx", {"set": {"p11": old.replace("5. 7.(수)", "5. 12.(화)")}})
        self.assertIn("【7.(수)까지 → 12.(화)까지】", out)

    def test_check_without_values_still_reports(self):
        _, _, dst = self.fill("notice.hwpx", {"set": {"p6": "2. 장소: 서대문자연사박물관"}})
        code, out, _ = run("check", os.path.join(FIX, "notice.hwpx"), dst)
        self.assertEqual(code, 0, out)
        self.assertIn("p6: '2. 장소: 국립중앙과학관(대전광역시 유성구)' → '2. 장소: 서대문자연사박물관'", out)

    def test_soft_findings_are_counted_in_the_conclusion(self):
        _, out, _ = self.fill("plan.hwpx", {"replace": {"{{학교명}}": "한빛초", "○○○": "독서", "OO": "3", "XX": "25",
                                                        "000,000": "500,000", "홍길동": "김하늘"}})
        self.assertRegex(out, r"결론: 문제없음 \(△ \d+건")

    def test_color_guide_gone_is_confirmed(self):
        _, out, _ = self.fill("plan.hwpx", {"set": {"p3": None, "p4": None, "p7": "새 목적", "p19": "담당 교사: 김하늘"},
                                            "black": ["p7", "p19"]})
        self.assertIn("✓ 빨강 글씨: 원본 2곳 → 남은 곳 없음", out)
        self.assertIn("✓ 파랑 글씨: 원본 2곳 → 남은 곳 없음", out)

    def test_compressed_mimetype_in_the_original_is_not_blamed(self):
        src, form = os.path.join(FIX, "notice.hwpx"), self.path("deflated.hwpx")
        with zipfile.ZipFile(src) as zin, zipfile.ZipFile(form, "w", zipfile.ZIP_DEFLATED) as zout:
            for info in zin.infolist():
                zout.writestr(info.filename, zin.read(info.filename))
        code, out, _ = run("fill", form, self.values({"replace": {"2025": "2026"}}), "-o", self.path("o.hwpx"))
        self.assertNotIn("mimetype", out)

    def test_master_page_text_is_searched_for_forbidden_words(self):
        src, form = os.path.join(FIX, "notice.hwpx"), self.path("master.hwpx")
        page = (f'<?xml version="1.0" encoding="UTF-8"?><masterPage xmlns:hp="{H.NS_HP}"><hp:subList><hp:p id="0">'
                '<hp:run charPrIDRef="0"><hp:t>2025 대외비</hp:t></hp:run></hp:p></hp:subList></masterPage>')
        with zipfile.ZipFile(src) as zin, zipfile.ZipFile(form, "w") as zout:
            for info in zin.infolist():
                zout.writestr(info, zin.read(info.filename))
            zout.writestr("Contents/masterpage0.xml", page)
        code, out, _ = run("fill", form, self.values({"replace": {"2025": "2026"}}), "-o", self.path("o.hwpx"), "--forbid", "2025")
        self.assertEqual(code, 3)
        self.assertIn("바탕쪽", out)


class TrialFeedbackTest(Case):
    """처음 쓰는 AI에게 시켜 본 시험에서 헷갈린다고 나온 점들."""

    def test_verdict_tells_content_problems_from_file_problems(self):
        code, out, dst = self.fill("plan.hwpx", {"set": {"p7": "새 목적"}})
        self.assertEqual(code, 3)
        self.assertIn("결론: 파일은 멀쩡하고, 남은 ✗는 내용입니다", out)
        bad = self.path("bad.hwpx")
        rewrite(dst, bad, lambda d: d.replace(b'rowCnt="6"', b'rowCnt="9"', 1))
        code, out, err = run("check", os.path.join(FIX, "plan.hwpx"), bad)
        self.assertEqual(code, 3)
        self.assertIn("결론: 파일에 문제가 있습니다", out + err)

    def test_dates_left_as_they_were_are_pointed_out_when_dates_were_updated(self):
        code, out, _ = self.fill("notice.hwpx", {"set": {"p5": "1. 일시: 2026. 5. 20.(수) 09:00 ~ 15:30"}})
        line = next(ln for ln in out.splitlines() if ln.startswith("• 원본 값 그대로인 날짜·시간·금액"))
        self.assertIn("p5 '09:00'", line)
        self.assertIn("p13 '2025. 4. 28.'", line)
        self.assertIn("p9 '15,000원'", line)
        self.assertNotIn("15:30", line)
        # 날짜·시간·금액을 고치지 않은 작업(빈 양식 채우기)에는 나오지 않는다
        code, out, _ = self.fill("fields.hwpx", {"set": {"t0.r1.c0": "국어"}})
        self.assertNotIn("원본 값 그대로인", out)

    def test_forbid_and_require_report_the_ones_that_passed_too(self):
        code, out, _ = self.fill("notice.hwpx", {"replace": {"2025학년도": "2026학년도"}},
                                 "--forbid", "2025학년도", "국립중앙과학관", "--require", "2026학년도", "없는 말")
        self.assertEqual(code, 3)
        self.assertIn("✗ 남으면 안 되는 말 '국립중앙과학관'", out)
        self.assertIn("✗ 꼭 들어가야 할 말 '없는 말': 없음", out)
        self.assertIn("(금지어 2개 중 1개 없음 · 필수어 2개 중 1개 있음)", out)

    def test_value_cells_are_not_used_as_titles_of_other_cells(self):
        idx = slots_of(os.path.join(FIX, "notice.hwpx"))
        label = {sid: idx.slots[sid].label for sid in idx.order if idx.slots[sid].kind == "cell"}
        self.assertEqual(label["t0.r0.c1"], "←학년 반 번호")
        self.assertEqual(label["t0.r0.c2"], "")           # '학생 이름'은 제목 칸: 옆의 값 칸을 제목으로 삼지 않는다
        self.assertEqual(label["t0.r0.c3"], "←학생 이름")
        self.assertEqual(label["t0.r3.c2"], "")
        self.assertEqual(label["t0.r3.c3"], "←서명")
        idx = slots_of(os.path.join(FIX, "fields.hwpx"))
        label = {sid: idx.slots[sid].label for sid in idx.order if idx.slots[sid].kind == "cell"}
        self.assertEqual(label["t0.r1.c1"], "↑과목 코드")   # 왼쪽 칸(누름틀 '과목명')은 제목이 아니다
        self.assertEqual(label["t0.r2.c1"], "←출제 교사")   # 여러 열에 걸친 칸에는 위 칸 제목을 붙이지 않는다

    def test_json_text_carries_the_table_marker_too(self):
        form = nested_form(self.path("n.hwpx"))
        run("slots", form, "-o", self.path("slots.json"))
        with open(self.path("slots.json"), encoding="utf-8") as f:
            data = json.load(f)
        recs = data["slots"] if isinstance(data, dict) else data
        rec = next(r for r in recs if r["id"] == "t0.r4.c1")
        self.assertIn("\n(표 t1 자리)\n", rec["text"])
        code, out, _ = run("fill", form, self.values({"set": {"t0.r4.c1": rec["text"]}}), "-o", self.path("o.hwpx"))
        self.assertEqual(section(form), section(self.path("o.hwpx")))

    def test_many_lists_every_column_that_was_used(self):
        roster = self.path("r.csv")
        with open(roster, "w", encoding="utf-8") as f:
            f.write("번호,이름,학년,반,상\n17,김하늘,3,2,최우수상\n18,이바다,3,4,우수상\n")
        vals = self.values({"replace": {"{{번호}}": "{번호}", "{{상이름}}": "{상}", "{{학년}}": "{학년}",
                                        "{{반}}": "{반}", "{{이름}}": "{이름}", "○ ○ ○": "박 한 결"}})
        code, out, err = run("many", os.path.join(FIX, "award.hwpx"), vals, roster, "-o", self.path("out"))
        self.assertEqual(code, 0, out + err)
        self.assertIn("← 번호=17, 이름=김하늘, 학년=3, 반=2, 상=최우수상", out)


class PartlyFilledCellTest(Case):
    """한 칸에 채운 자리와 남긴 자리가 섞여 있을 때(시험 원안지 표지의 주의사항 상자 같은 칸)."""

    def colored_fields(self):
        """누름틀 안의 글자('몇')가 색 글씨인 양식"""
        def paint(root):
            for r in root.iter(HP + "run"):
                if "".join(H.ParaText_run_text(r)) == "몇":
                    r.set("charPrIDRef", "5")
        return edit(os.path.join(FIX, "fields.hwpx"), self.path("colored.hwpx"), paint)

    def run_colors(self, path, sid):
        pkg = H.Package(path)
        s = H.Index(pkg).slots[sid]
        return [("".join(H.ParaText_run_text(r)), H.color_name(pkg.styles.charpr(r.get("charPrIDRef"))["color"]))
                for p in (H.cell_paras(s.el) if s.kind == "cell" else [s.el]) for r in p
                if H.local(r) == "run" and "".join(H.ParaText_run_text(r)).strip()]

    def test_black_changed_turns_only_the_filled_value_black(self):
        src = self.colored_fields()
        dst = self.path("o.hwpx")
        code, out, err = run("fill", src, self.values({"set": {"t0.r1.c2": "4월 몇일"},
                                                       "black_changed": ["t0.r1.c2", "t0.r1.c3"]}), "-o", dst)
        self.assertEqual(code, 3, out + err)  # 남긴 누름틀 때문에 ✗(내용)
        self.assertEqual(self.run_colors(dst, "t0.r1.c2"), [("4", ""), ("월 ", ""), ("몇", "파랑"), ("일", "")])
        self.assertEqual([c for _, c in self.run_colors(dst, "t0.r1.c3") if c], ["파랑", "파랑"])  # 손대지 않은 칸
        self.assertIn("t0.r1.c2: 바뀐 글자만 색 글씨를 검정으로", out)
        self.assertIn("t0.r1.c3: 바뀐 색 글씨가 없음", out)
        self.assertIn("결론: 파일은 멀쩡하고", out)

    def test_black_changed_also_sees_what_replace_changed(self):
        code, out, dst = self.fill("plan.hwpx", {"replace": {"(이름)": "김하늘"}, "black_changed": ["p19", "p7"]})
        col = dict(self.run_colors(dst, "p19"))
        self.assertEqual(col, {"담당 교사: 김하늘": ""})
        self.assertEqual({c for _, c in self.run_colors(dst, "p7")}, {"파랑"})  # 바뀌지 않은 예시 글은 색 그대로

    def test_black_changed_wants_real_slot_numbers(self):
        code, out, _ = self.fill("plan.hwpx", {"black_changed": ["p999"]})
        self.assertEqual(code, 2)
        self.assertIn("black_changed", out)

    def test_left_placeholder_fields_are_not_called_emptied(self):
        code, out, dst = self.fill("fields.hwpx", {"set": {"t0.r1.c2": "4월 몇일"}})
        self.assertIn("누름틀 '몇'", out)
        self.assertNotIn("누름틀이 비었습니다", out)   # 값을 몰라 남긴 누름틀은 비운 것이 아니다
        code, out, dst = self.fill("fields.hwpx", {"set": {"t0.r1.c2": "월 일"}})
        self.assertIn("누름틀이 비었습니다", out)

    def test_page_number_in_a_footer_hung_on_the_cell_is_not_the_cells(self):
        def hang(root):  # 칸 안 문단에 꼬리말(쪽 번호가 든)이 걸려 있는 양식
            p = slots_of_root(root)
            p.append(xml('<hp:run charPrIDRef="0"><hp:ctrl><hp:footer id="9" applyPageType="BOTH"><hp:subList id="" '
                         'textDirection="HORIZONTAL" lineWrap="BREAK" vertAlign="BOTTOM"><hp:p id="0" paraPrIDRef="0" '
                         'styleIDRef="0" pageBreak="0" columnBreak="0" merged="0"><hp:run charPrIDRef="0"><hp:ctrl>'
                         '<hp:autoNum num="1" numType="PAGE"><hp:autoNumFormat type="DIGIT" userChar="" prefixChar="" '
                         'suffixChar="" supscript="0"/></hp:autoNum></hp:ctrl></hp:run></hp:p></hp:subList></hp:footer>'
                         '</hp:ctrl></hp:run>'))
        def slots_of_root(root):
            tc = next(root.iter(HP + "tc"))
            return next(tc.iter(HP + "p"))
        src = edit(os.path.join(FIX, "fields.hwpx"), self.path("footer.hwpx"), hang)
        code, out, _ = run("slots", src, "--only", "t0.r0.c0")
        self.assertEqual(code, 0)
        self.assertIn("[t0.r0.c0] 과목", out)
        self.assertNotIn("쪽 번호", out)

    def test_slots_does_not_cut_short_cells_because_of_marks(self):
        code, out, _ = run("slots", self.colored_fields(), "--only", "t0.r1.c2")
        self.assertIn("«누름틀,파랑|몇»월 «누름틀,파랑|몇»일", out)
        self.assertNotIn("…(총", out)
        self.assertEqual(H.short_styled("«빨강,굵게|가나다라마»바사", 3), "«빨강,굵게|가나다»…(총 7자)")
        self.assertEqual(H.short_styled("가나«빨강|다»", 5), "가나«빨강|다»")

    def test_leftover_colors_are_counted_by_color(self):
        code, out, dst = self.fill("plan.hwpx", {"set": {"p3": None, "t0.r1.c2": "독서 프로그램"}})
        self.assertIn("△ 빨강 글씨가 남은 자리 1곳: p19 «담당 교사: (이름)»", out)   # 빨강과 파랑을 따로 센다
        self.assertIn("△ 파랑 글씨가 남은 자리 2곳: p4 ", out)
        self.assertIn("slots 결과.hwpx --color 파랑", out)
        src = self.colored_fields()
        code, out, err = run("check", src, src)
        self.assertIn("t0.r1.c2 «몇» 등 2군데", out)

    def test_slots_can_list_one_color_in_full(self):
        code, out, _ = run("slots", os.path.join(FIX, "plan.hwpx"), "--color", "빨강")
        self.assertIn("[p3]", out)
        self.assertIn("[p19]", out)
        self.assertNotIn("[p4]", out)      # 파랑
        self.assertNotIn("[p6]", out)      # 검정
        self.assertNotIn("…(총", out)

    def test_filters_say_so_when_nothing_matches(self):
        code, out, _ = run("slots", os.path.join(FIX, "notice.hwpx"), "--color", "빨강")
        self.assertEqual(code, 0)
        self.assertIn("(빨강 글씨가 든 자리가 없습니다", out)
        code, out, _ = run("slots", os.path.join(FIX, "notice.hwpx"), "--find", "없는말")
        self.assertIn("(조건에 맞는 자리가 없습니다)", out)

    def test_cut_text_says_when_color_is_hidden_behind_the_cut(self):
        self.assertEqual(H.short_styled("가나다라«빨강|마바»", 3), "가나다…(총 6자 · 잘린 뒤쪽에 빨강 글씨 있음)")
        self.assertEqual(H.short_styled("«빨강|가나»다라«빨강|마바»", 3), "«빨강|가나»다…(총 6자)")  # 앞에서 이미 보인 색

    def test_black_also_clears_color_on_blank_runs(self):
        def blank_red(root):  # 빨간 글씨 문단을 띄어쓰기만 남긴다(나중에 그 자리에 쓰는 글이 빨강이 됨)
            p = next(p for p in body_paras(root) if "".join(p.itertext()).startswith("담당 교사"))
            for t in p.iter(HP + "t"):
                t.text = "  "
        src = edit(os.path.join(FIX, "plan.hwpx"), self.path("blank.hwpx"), blank_red)
        dst = self.path("o.hwpx")
        code, out, err = run("fill", src, self.values({"black": ["p19"]}), "-o", dst)
        self.assertIn("p19: 보이는 색 글씨는 없음(빈칸·띄어쓰기에 걸린 색만 검정으로)", out)
        code, out, _ = run("slots", dst, "--only", "p19", "--all")
        self.assertNotIn("빨강", out.split("\n", 2)[2])

    def test_star_placeholders_and_lone_bullets_are_reported(self):
        def stars(root):
            ps = body_paras(root)
            p6 = next(p for p in ps if "".join(p.itertext()).strip() == "1. 추진 목적")
            next(p6.iter(HP + "t")).text = "가."
            p9 = next(p for p in ps if "".join(p.itertext()).strip() == "2. 운영 개요")
            next(p9.iter(HP + "t")).text = "**과목 운영 개요 (**)"
        src = edit(os.path.join(FIX, "plan.hwpx"), self.path("stars.hwpx"), stars)
        code, out, _ = run("slots", src, "--only", "p9")
        self.assertIn("채울 곳: **, (**)", out)
        code, out, err = run("check", src, src)
        self.assertIn("△ 기호만 있는 빈 항목 1곳: p6 '가.'", out)
        self.assertEqual(H.find_placeholders("** 단, 3학년은 제외"), [])       # 주석 기호는 자리표시가 아니다
        self.assertEqual([m for _, m in H.find_placeholders("저작권은 샘플지역고등학교에 있습니다")], ["샘플지역고등학교"])

    def test_paragraph_holding_a_table_names_the_table(self):
        def note(root):  # 표가 놓인 문단에 글자도 있는 양식
            p = next(p for p in body_paras(root) if next(p.iter(HP + "tbl"), None) is not None)
            run_ = xml('<hp:run charPrIDRef="0"><hp:t>※ 아래 표를 채우세요</hp:t></hp:run>')
            p.insert(0, run_)
        src = edit(os.path.join(FIX, "plan.hwpx"), self.path("note.hwpx"), note)
        code, out, _ = run("slots", src, "--find", "아래 표를")
        self.assertRegex(out, r"\(표 t0 자리: 글자만 바뀌고 개체는 그대로 남음\) ※ 아래 표를 채우세요")

    def test_black_changed_takes_the_padding_beside_the_filled_value(self):
        def pad(root):  # 누름틀 양옆에 색 걸린 띄어쓰기가 있는 칸: «파랑| »«누름틀,파랑|몇»월 «누름틀,파랑|몇»«파랑| »일
            for r in list(root.iter(HP + "run")):
                if "".join(H.ParaText_run_text(r)) == "몇":
                    r.set("charPrIDRef", "5")
            tc = [tc for tc in root.iter(HP + "tc")][6]
            runs = [r for r in next(tc.iter(HP + "p")) if H.local(r) == "run"]
            begins = [r for r in runs if next(r.iter(HP + "fieldBegin"), None) is not None]
            ends = [r for r in runs if next(r.iter(HP + "fieldEnd"), None) is not None]
            begins[0].addprevious(xml('<hp:run charPrIDRef="5"><hp:t> </hp:t></hp:run>'))
            ends[1].addnext(xml('<hp:run charPrIDRef="5"><hp:t> </hp:t></hp:run>'))
        src = edit(os.path.join(FIX, "fields.hwpx"), self.path("pad.hwpx"), pad)
        code, out, _ = run("slots", src, "--only", "t0.r1.c2")
        self.assertIn("«파랑| »«누름틀,파랑|몇»월 «누름틀,파랑|몇»«파랑| »일", out)
        dst = self.path("o.hwpx")
        code, out, err = run("fill", src, self.values({"set": {"t0.r1.c2": " 4월 몇 일"},
                                                       "black_changed": ["t0.r1.c2"]}), "-o", dst)
        code, out, _ = run("slots", dst, "--only", "t0.r1.c2")
        # 채운 값 옆의 띄어쓰기는 함께 검정으로, 남긴 누름틀 옆의 띄어쓰기는 색 그대로
        self.assertIn(" «누름틀|4»월 «누름틀,파랑|몇»«파랑| »일", out)

    def test_approval_cell_is_known_by_either_heading(self):
        form = os.path.join(FIX, "notice.hwpx")
        code, out, _ = run("slots", form, "--only", "t0.r3.c3")
        self.assertIn("(←서명; 결재·서명 칸, 요청 없으면 비움)", out)
        pkg = H.Package(form)
        idx = H.Index(pkg)
        s = idx.slots["t0.r3.c3"]
        note = lambda: H.slot_record(idx, s, H.doc_body_height(pkg)).get("note", "")
        s.label = "←과목 ↑계"                       # 왼쪽·위 제목이 함께 붙은 칸(결재란의 '계' 아래 빈칸)
        self.assertIn("결재·서명 칸", note())
        s.label = "←과목 ↑합계"
        self.assertEqual(note(), "")

    def test_clearing_a_blank_but_spaced_slot_reads_as_clearing(self):
        self.assertEqual(H.change_text("  ", ""), "(띄어쓰기만 있던 자리) → (비움)")
        self.assertEqual(H.change_text("", "가"), "(빈칸) → '가'")
        self.assertEqual(H.change_text("가", ""), "'가' → (비움)")

    def test_delete_refuses_a_paragraph_that_holds_a_table(self):
        def note(root):
            p = next(p for p in body_paras(root) if next(p.iter(HP + "tbl"), None) is not None)
            p.insert(0, xml('<hp:run charPrIDRef="0"><hp:t>※ 안내</hp:t></hp:run>'))
        src = edit(os.path.join(FIX, "plan.hwpx"), self.path("note.hwpx"), note)
        idx = slots_of(src)
        sid = next(k for k in idx.order if idx.slot_text(idx.slots[k]).startswith("※ 안내"))
        dst = self.path("o.hwpx")
        code, out, err = run("fill", src, self.values({"delete": [sid]}), "-o", dst)
        self.assertEqual(code, 2)
        self.assertIn("문단에는 표가 들어 있습니다", out + err)
        code, out, err = run("fill", src, self.values({"set": {sid: ""}}), "-o", dst)   # 글자만 비우면 표는 남는다
        self.assertIn("'※ 안내' → (비움)", out)
        self.assertEqual(len(slots_of(dst).tables), len(slots_of(src).tables))

    def test_new_black_style_is_recorded_as_upright(self):
        pkg = H.Package(os.path.join(FIX, "plan.hwpx"))
        cid = next(c for c, st in pkg.styles.char.items() if st["italic"] and H.color_name(st["color"]) == "파랑")
        twin = pkg.black_twin(cid)
        self.assertNotEqual(twin, cid)
        self.assertEqual((pkg.styles.charpr(twin)["color"], pkg.styles.charpr(twin)["italic"]), ("#000000", False))
        el = next(c for c in pkg.header_root.iter(H.HH + "charPr") if c.get("id") == twin)
        self.assertEqual((el.get("textColor"), el.findall(H.HH + "italic")), ("#000000", []))
        self.assertEqual(pkg.black_twin(cid), twin)     # 두 번째에는 새로 만들지 않고 같은 것을 쓴다

    def test_tool_leaves_no_cache_folders_in_the_skill(self):
        self.assertTrue(sys.dont_write_bytecode)


class PatternTest(unittest.TestCase):
    def test_ordinary_words_are_not_placeholders(self):
        for t in ("몇 번의 전투", "OOP 수업", "XXL 사이즈", "09:00 시간", "홍길동전 읽기", "샘플링 조사", "총 100명", "1,000원"):
            self.assertEqual(H.find_placeholders(t), [], t)

    def test_real_placeholders_are_found(self):
        for t in ("몇 학년 몇 반", "(몇)명", "OO초등학교", "참가 00명", "홍길동", "0,000원", "{{이름}}", "○○○"):
            self.assertTrue(H.find_placeholders(t), t)

    def test_maybe_blanks_are_soft(self):
        for t in ("성명: ____", "담당 (이름)", "2025.   .   ."):
            self.assertEqual(H.find_placeholders(t), [], t)
            self.assertTrue(H.soft_blanks(t), t)
        self.assertEqual(H.soft_blanks("성명(이름)을 적는다"), [])

    def test_landscape_page_is_read_sideways(self):
        page = etree.Element(HP + "pagePr", width="59528", height="84188", landscape="NARROWLY")
        self.assertEqual(H.page_size(page), (84188, 59528))
        page.set("landscape", "WIDELY")
        self.assertEqual(H.page_size(page), (59528, 84188))


class XmlTest(Case):
    def variant(self, change, name="v.hwpx"):
        rewrite(os.path.join(FIX, "notice.hwpx"), self.path(name), change)
        return self.path(name)

    def test_doctype_is_refused(self):
        form = self.variant(lambda d: d.replace(b"?>", b'?><!DOCTYPE x [<!ENTITY a "b">]>', 1))
        code, out, err = run("slots", form)
        self.assertEqual(code, 2)
        self.assertNotIn("Traceback", err)

    def test_carriage_returns_inside_text_survive(self):
        form = self.variant(lambda d: d.replace("한빛초등학교장".encode(), "한빛\r\n초등학교장".encode(), 1))
        code, out, _ = run("fill", form, self.values({"replace": {"2025학년도": "2026학년도"}}), "-o", self.path("o.hwpx"))
        self.assertEqual(code, 0, out)
        self.assertIn("한빛\r\n초등학교장".encode(), section(self.path("o.hwpx")))

    def test_byte_order_mark_and_crlf_prolog(self):
        def change(d):
            head, rest = d.split(b"?>", 1)
            return b"\xef\xbb\xbf" + head + b"?>\r\n" + rest.lstrip()
        form = self.variant(change)
        code, out, _ = run("fill", form, self.values({"replace": {"2025학년도": "2026학년도"}}), "-o", self.path("o.hwpx"))
        self.assertEqual(code, 0, out)
        self.assertTrue(section(self.path("o.hwpx")).startswith(b"\xef\xbb\xbf<?xml"))

    def test_other_document_kinds_are_explained(self):
        form = self.variant(lambda d: d.replace(b"http://www.hancom.co.kr/hwpml/2011/", b"http://example.org/other/"))
        code, out, err = run("slots", form)
        self.assertEqual(code, 2)
        self.assertNotIn("Traceback", err)


class GuardTest(Case):
    FORM = os.path.join(FIX, "notice.hwpx")

    def copy(self):
        dst = self.path("form.hwpx")
        with open(self.FORM, "rb") as f, open(dst, "wb") as g:
            g.write(f.read())
        return dst

    def test_broken_cell_address_is_reported_in_one_plain_line(self):
        for old, bad in ((b'rowAddr="0"', b'rowAddr=""'), (b'rowSpan="1"', b'rowSpan="0"'),
                         (b'colSpan="1"', b'colSpan="99999999"')):
            dst = self.path("bad.hwpx")
            rewrite(self.FORM, dst, lambda d: d.replace(old, bad, 1))
            code, out, err = run("slots", dst)
            self.assertEqual(code, 2, out + err)
            self.assertIn("칸 주소·크기 값이 올바른 숫자가 아니어서", out + err)
            self.assertNotIn("Traceback", out + err)

    @staticmethod
    def read(path):
        with open(path, "rb") as f:
            return f.read()

    def test_slots_never_writes_over_a_document(self):
        form = self.copy()
        before = self.read(form)
        for target in (form, self.path("other.hwpx"), self.path("old.hwp")):
            code, _, err = run("slots", form, "-o", target)
            self.assertEqual(code, 2, target)
        self.assertEqual(self.read(form), before)

    def test_fill_sees_through_another_name_for_the_form(self):
        form = self.copy()
        link = self.path("alias.hwpx")
        try:
            os.symlink(form, link)
        except (OSError, NotImplementedError, AttributeError):
            self.skipTest("바로 가기(symlink)를 만들 수 없는 환경")
        before = self.read(form)
        code, _, err = run("fill", form, self.values({"replace": {"2025": "2026"}}), "-o", link)
        self.assertEqual(code, 2)
        self.assertEqual(self.read(form), before)

    def test_fill_makes_missing_output_folders(self):
        code, out, _ = run("fill", self.FORM, self.values({"replace": {"2025": "2026"}}),
                           "-o", os.path.join(self.tmp, "새 폴더", "안쪽", "결과.hwpx"))
        self.assertEqual(code, 0, out)

    def test_merge_must_not_be_the_form_or_a_personal_file(self):
        form = os.path.join(FIX, "award.hwpx")
        vals = self.values({"replace": {"{{이름}}": "{이름}", "{{번호}}": "1", "{{상이름}}": "상", "{{학년}}": "1", "{{반}}": "1",
                                        "○ ○ ○": "김교장"}})
        roster = self.path("r.csv")
        with open(roster, "w", encoding="utf-8") as f:
            f.write("이름\n가\n나\n")
        own = self.copy()
        code, _, err = run("many", own, vals, roster, "-o", self.path("out"), "--merge", own)
        self.assertEqual(code, 2)
        code, _, err = run("many", form, vals, roster, "-o", self.path("out"), "--merge", os.path.join(self.path("out"), "01_가.hwpx"))
        self.assertEqual(code, 2)
        self.assertIn("겹칩니다", err)

    def test_convert_wants_an_hwpx_name(self):
        code, _, err = run("convert", os.path.join(FIX, "notice.hwp"), "-o", self.path("out.hwp"))
        self.assertEqual(code, 2)
        self.assertIn(".hwpx", err)

    @unittest.skipUnless(ENGINE, "엔진은 Python 3.10 이상")
    def test_convert_into_a_new_folder_is_quiet(self):
        code, out, err = run("convert", os.path.join(FIX, "notice.hwp"), "-o", os.path.join(self.tmp, "새", "양식.hwpx"))
        self.assertEqual(code, 0, out + err)
        self.assertEqual(err, "")


class ValuesTest(Case):
    def bad(self, data):
        code, out, dst = self.fill("notice.hwpx", data)
        self.assertEqual(code, 2, out)
        self.assertNotIn("Traceback", out)
        self.assertFalse(os.path.exists(dst))
        return out

    def test_wrong_shapes_are_explained(self):
        self.assertIn("black", self.bad({"black": [["p1"]]}))
        self.assertIn("delete", self.bad({"delete": [{"p": 1}]}))
        self.assertIn("set", self.bad({"set": {"p5": {"text": "x"}}}))
        self.assertIn("set", self.bad({"set": {"p5": True}}))
        self.assertIn("replace", self.bad({"replace": {"2025": 2026}}))

    def test_numbers_and_line_lists_are_fine(self):
        code, out, dst = self.fill("notice.hwpx", {"set": {"t0.r0.c3": 7, "t0.r2.c1": ["첫 줄", "둘째 줄"]}})
        self.assertEqual(code, 0, out)
        self.assertEqual(texts(dst)["t0.r0.c3"], "7")
        self.assertEqual(texts(dst)["t0.r2.c1"], "첫 줄\n둘째 줄")

    def test_values_saved_by_windows_notepad(self):
        for enc in ("cp949", "utf-16", "utf-8-sig"):
            p = self.path(f"v_{enc}.json")
            with open(p, "w", encoding=enc) as f:
                json.dump({"replace": {"국립중앙과학관": "서대문자연사박물관"}}, f, ensure_ascii=False)
            code, out, _ = run("fill", os.path.join(FIX, "notice.hwpx"), p, "-o", self.path(f"o_{enc}.hwpx"))
            self.assertEqual(code, 0, enc + out)

    def test_odd_characters_in_values_do_not_break_the_file(self):
        p = self.path("odd.json")
        with open(p, "w", encoding="ascii") as f:  # 짝 없는 대리 문자 같은 것은 \u 표기로만 적을 수 있다
            json.dump({"set": {"p6": "장소\x00\x0b: \ud800과학관￿", "p7": "첫 줄\r\n둘째 줄"}}, f)
        code, out, _ = run("fill", os.path.join(FIX, "notice.hwpx"), p, "-o", self.path("o.hwpx"))
        self.assertEqual(code, 0, out)
        got = list(texts(self.path("o.hwpx")).values())
        self.assertIn("장소: 과학관", got)
        self.assertIn("둘째 줄", got)
        self.assertNotIn(b"&#13;", section(self.path("o.hwpx")))

    def test_tool_bug_is_one_line_and_exit_1(self):
        keep = H.apply_values
        H.apply_values = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("일부러 낸 오류"))
        try:
            code, out, err = run("fill", os.path.join(FIX, "notice.hwpx"), self.values({}), "-o", self.path("o.hwpx"))
        finally:
            H.apply_values = keep
        self.assertEqual(code, 1)
        self.assertIn("도구 안의 문제", err)
        self.assertNotIn("Traceback", err)


if __name__ == "__main__":
    unittest.main()
