#!/usr/bin/env python3
"""시험용 양식(tests/fixtures/*.hwpx)을 만든다.

실제 학교 양식은 저작권 때문에 저장소에 넣지 않는다. 대신 이 스크립트가 python-hwpx(스킬에 들어 있는
엔진)로 비슷한 짜임새의 양식을 직접 만든다. 만든 파일은 저장소에 함께 들어 있으므로 평소에는 다시 돌릴
필요가 없다(엔진을 바꾼 뒤 다시 만들고 싶을 때만).

    python tests/make_fixtures.py
"""
import datetime
import os
import sys
import warnings

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "skills", "school-hwpx-form", "engine"))
warnings.simplefilter("ignore")
import hwpx  # noqa: E402

OUT = os.path.join(HERE, "fixtures")
NOW = datetime.datetime(2026, 1, 1, 9, 0, 0)
RED, BLUE = "#FF0000", "#0000FF"


def new_doc(seed):
    return hwpx.HwpxDocument.new(seed=seed, now=NOW)


def first_para(doc, text="", **run):
    p = doc.paragraphs[0]
    if text:
        p.add_run(text, **run)
    return p


def para(doc, text="", **run):
    if not run:
        return doc.add_paragraph(text)
    p = doc.add_paragraph("")
    p.add_run(text, **run)
    return p


def notice():
    """가정통신문: 본문 문단 + 회신서 표."""
    doc = new_doc(11)
    first_para(doc, "2025학년도 1학년 현장체험학습 안내", bold=True, size=16)
    for line in ("",
                 "학부모님, 안녕하십니까? 가정에 건강과 행복이 가득하시기를 기원합니다.",
                 "본교에서는 학생들의 견문을 넓히고 공동체 의식을 기르기 위하여 아래와 같이 1학년 현장체험학습을 "
                 "실시하고자 합니다. 자녀가 안전하고 즐거운 체험을 할 수 있도록 가정에서도 많은 관심과 지도 부탁드립니다.",
                 "",
                 "1. 일시: 2025. 5. 14.(수) 09:00 ~ 15:00",
                 "2. 장소: 국립중앙과학관(대전광역시 유성구)",
                 "3. 대상: 1학년 전체(5개 반, 128명)",
                 "4. 준비물: 도시락, 물, 돗자리, 필기도구",
                 "5. 참가비: 15,000원(교통비 및 입장료, 스쿨뱅킹 출금 예정)",
                 "",
                 "※ 참가 여부를 아래 회신서에 표시하여 2025. 5. 7.(수)까지 담임교사에게 제출하여 주시기 바랍니다.",
                 "",
                 "2025. 4. 28.",
                 "한빛초등학교장",
                 "",
                 "------------------------------- 자르는 선 -------------------------------",
                 "현장체험학습 참가 회신서"):
        para(doc, line)
    t = doc.add_table(4, 4)
    rows = [("학년 반 번호", "1학년   반   번", "학생 이름", ""),
            ("참가 여부", "□ 참가   □ 불참", "보호자 연락처", ""),
            ("특이사항", "", "", ""),
            ("보호자 성명", "", "서명", "")]
    for r, row in enumerate(rows):
        for c, text in enumerate(row):
            if text:
                t.set_cell_text(r, c, text)
    t.merge_cells(2, 1, 2, 3)
    doc.save(os.path.join(OUT, "notice.hwpx"))


def plan():
    """계획서: 색 글씨 규칙, 자리표시, 합친 칸, 여러 문단 칸, 안내 상자, 머리말·쪽 번호."""
    doc = new_doc(22)
    first_para(doc, "{{학교명}} 2025학년도 ○○○ 운영 계획서", bold=True, size=15)
    para(doc, "※ 빨간색 글씨는 작성 안내입니다. 작성 후 반드시 삭제하세요.", color=RED)
    para(doc, "※ 파란색 글씨는 예시입니다. 지우고 검정색으로 작성하세요.", color=BLUE)
    para(doc, "")
    para(doc, "1. 추진 목적")
    para(doc, "(예시) 학생 참여 중심 수업으로 미래 역량을 기른다.", color=BLUE, italic=True)
    para(doc, "")
    para(doc, "2. 운영 개요")
    t = doc.add_table(6, 4)
    grid = [("구분", "항목", "내용", "비고"),
            ("기본\n사항", "사업명", "○○○ 프로그램", ""),
            ("", "기간", "2025. 3. ~ 2025. 12.", ""),
            ("", "대상", "OO학년 XX명", ""),
            ("세부 추진 내용", "", "", ""),
            ("예산", "", "000,000원", "")]
    for r, row in enumerate(grid):
        for c, text in enumerate(row):
            if text:
                t.set_cell_text(r, c, text, split_paragraphs=True)
    t.merge_cells(1, 0, 3, 0)          # '기본 사항' 세로 합침
    t.merge_cells(4, 1, 4, 3)          # 세부 추진 내용: 가로 합침, 여러 문단
    big = t.cell(4, 1)
    big.set_text("□ 추진 방향")
    for line in ("ㅇ 학생 참여 중심 수업 운영", "- 토의·토론, 프로젝트 수업", "□ 세부 일정", "ㅇ 3월: 계획 수립",
                 "ㅇ 4~11월: 운영", "※ 일정은 학교 사정에 따라 바뀔 수 있음"):
        big.add_paragraph(line)
    t.merge_cells(5, 1, 5, 2)
    para(doc, "")
    para(doc, "3. 참여 교사 명단")
    t2 = doc.add_table(5, 4)
    for c, text in enumerate(("연번", "성명", "담당 과목", "역할")):
        t2.set_cell_text(0, c, text)
    t2.set_cell_text(1, 0, "1")
    t2.set_cell_text(1, 1, "홍길동")
    t2.set_cell_text(1, 2, "국어")
    t2.set_cell_text(1, 3, "총괄")
    para(doc, "")
    box = doc.add_table(1, 1)
    c = box.cell(0, 0)
    c.set_text("< 작성 요령 >")
    c.add_paragraph("1. 분량은 2쪽 이내로 작성합니다.")
    c.add_paragraph("2. 이 상자는 제출 전에 삭제합니다.")
    para(doc, "")
    para(doc, "2025.   .   .")
    para(doc, "{{학교명}}장")
    para(doc, "담당 교사: (이름)", color=RED, bold=True, size=13)
    doc.page.set_header(text="{{학교명}} 교육과정 운영 계획")
    doc.page.set_page_number()
    doc.save(os.path.join(OUT, "plan.hwpx"))


def fields():
    """누름틀이 든 시험 원안지 머리 표."""
    doc = new_doc(33)
    first_para(doc, "2026학년도 1학기 1차 정기시험 문항지", bold=True, size=14)
    t = doc.add_table(3, 4)
    for c, text in enumerate(("과목", "과목 코드", "시행일시", "학년 반")):
        t.set_cell_text(0, c, text)
    guides = (("과목명",), ("번호",), ("몇", "몇"), ("몇", "몇"))
    tails = (("",), ("",), ("월 ", "일"), ("학년 ", "반"))
    for c, (names, after) in enumerate(zip(guides, tails)):
        p = t.cell(1, c).paragraphs[0]
        for name, tail in zip(names, after):
            p.add_form_field("", prompt=name)
            if tail:
                p.add_run(tail)
    t.set_cell_text(2, 0, "출제 교사")
    t.merge_cells(2, 1, 2, 3)
    p = t.cell(2, 1).paragraphs[0]
    p.add_form_field("", prompt="이름")
    p.add_run(" (인)")
    para(doc, "")
    p = para(doc, "총 (")
    p.add_form_field("", prompt="몇")
    p.add_run(")쪽입니다.")
    doc.save(os.path.join(OUT, "fields.hwpx"))


def award():
    """상장: 명단으로 여러 장 만들기용."""
    doc = new_doc(44)
    first_para(doc, "제 2026-{{번호}} 호")
    para(doc, "")
    para(doc, "상        장", bold=True, size=28)
    para(doc, "")
    para(doc, "{{상이름}}")
    para(doc, "제 {{학년}} 학년 {{반}} 반   이름: {{이름}}")
    para(doc, "")
    para(doc, "위 학생은 2026학년도 교내 독서 한마당에서 위와 같이 우수한 성적을 거두었으므로 이에 상장을 주어 칭찬합니다.")
    para(doc, "")
    para(doc, "2026년 7월 15일")
    para(doc, "")
    para(doc, "한빛초등학교장  ○ ○ ○", bold=True, size=16)
    doc.save(os.path.join(OUT, "award.hwpx"))


def notice_hwp():
    """옛 형식(.hwp) 변환 시험용: 가정통신문을 .hwp로도 저장해 둔다."""
    target = os.path.join(OUT, "notice.hwp")
    if os.path.exists(target):
        os.remove(target)  # 엔진은 이미 있는 .hwp 위에 덮어쓰지 않는다
    hwpx.HwpxDocument.open(os.path.join(OUT, "notice.hwpx")).save(target)


if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    for make in (notice, plan, fields, award, notice_hwp):
        make()
        print("만듦:", make.__name__)
    for name in os.listdir(OUT):
        os.chmod(os.path.join(OUT, name), 0o644)
