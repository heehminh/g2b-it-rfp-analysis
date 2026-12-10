"""xhtml_layout.convert 결과 → 표준 양식(standard.json) 내용.

기관·사업 고유 내용은 자리표시({발주기관} 등)나 '[작성 필요…]'·'[확인 필요]' 줄로 바꾼다.
장 범위는 convert 결과의 줄 번호(1부터)로 정해져 있다 → 원본 쪽이 바뀌면(source_sha256.json 불일치) 다시 맞춰야 한다.
"""
import json
import re

from pipeline.docs.layout import PREFIX
from pipeline.rfp_template.build import people

# 원본 기관·사업·담당자 흔적. 하나라도 남으면 build() 가 실패로 알림
LEFTOVERS = ("인터넷진흥원", "KISA", "kisa", "진흥원", "데이터 금고", "061-", "2022", "나주")
# 원본 담당자 이름은 저장소에 글로 두지 않고 SHA-256 만 둔다 (people.hits)
PERSON_SHA256 = {
    "4155098258b583be011f0210f8d2e5308a6a28de19adf7649ddc4e25edc53bfc",
    "72fd4a9b2ff4b42e389e19a0bcca4237956aceb662f74ce4594e7af887479579",
}

GLYPH = {"": "○", "□": "□", "❍": "❍"}
CHECK = "[확인 필요] "


def norm(line: str) -> str:
    s = line.rstrip()
    if s and s[0] in GLYPH:
        s = GLYPH[s[0]] + " " + s[1:].lstrip()
    s = re.sub(r"『데이터 금고 지원 사업』\s*운영 시스템 구축(?:\s*용역)?\s*", "{사업명}", s)
    s = s.replace("데이터 금고 사업", "본 사업").replace("데이터 금고", "본 사업")
    s = s.replace("한국인터넷진흥원장", "{발주기관}장").replace("한국인터넷진흥원", "{발주기관}")
    s = s.replace("KISA전자계약시스템", "전자조달시스템").replace("KISA", "{발주기관}")
    s = s.replace("귀 진흥원", "귀 기관").replace("진흥원", "기관")
    s = s.replace("(과기정통부 정보보안기본지침 등)", "(소관 부처 정보보안기본지침 등)")
    s = s.replace("제2022- 호", "제    -    호").replace("2022년 월 일", "    년   월   일")
    s = s.replace("2022. 1. 10.", "[작성 필요: 날짜]")   # 기술적용계획표 작성일 (표 칸에 따로 있음)
    if "작성일" in s:   # 법령 개정일 등 다른 날짜는 그대로
        s = re.sub(r"20\d\d\. ?\d{1,2}\. ?\d{1,2}\.?", "[작성 필요: 날짜]", s)
    s = s.replace("2022. . .( 요일)", "    .   .   .(  요일)").replace("{발주기관} 원장 귀하", "{발주기관}장 귀하")
    s = s.replace("일반형황", "일반현황").replace("평기 1위", "평가 1위")
    return s


# Ⅳ 입찰 안내의 제출 안내(549~569줄)는 이 사업 고유 → 아래 일반 문구로
SUBMIT = [
    "○ 사업명 : {사업명}", "○ 사업범위 : “Ⅱ. 제안요청 사항” 참조", "○ 사업기간 : {사업기간}",
    "[작성 필요: 사업기간을 개발·운영 등으로 나누면 기간별로 적고, 지체 시 정산 방법을 적음]",
    "○ 제출방법 : [작성 필요: 전자조달시스템 등 제출 방법]",
    "○ 제출기한 : 입찰공고문 확인 요망",
    "○ 제안문의 : {발주기관} {담당부서}({담당자} : {연락처})",
    "○ 입찰문의 : [작성 필요: 계약 담당 부서·담당자·연락처]",
    "○ 제출서류",
    "- 제안서(필수) 1부 및 제안요약서(선택) 1부",
    "[작성 필요: 제안 발표 여부와 평가 방식(대면·서면)]",
    "※ 입찰참가 등록마감 일시 이후 제안서 제출 및 수정은 불가능 하며 기한 내 제출된 제안서만으로 평가합니다.",
    "- 입찰서 세부산출내역",
    "※ 입찰서 및 가격제안 금액은 부가세 포함 금액으로 하여야 하며, 향후 계약상대자가 면세기관 또는 계산서 발행기관일 경우에는 부가세를 제외한 금액으로 계약을 체결함",
    "- 입찰참가신청서 및 첨부서류",
    "※ 상기 제출 서류는 입찰공고문을 기준으로 함",
]


def build(src: dict) -> tuple[dict, dict[str, int]]:
    """→ (standard.json 내용, 남은 원본 흔적 {낱말: 개수} — 모두 0 이어야 함)"""
    L = [x["line"] for x in src["lines"]]
    TID = [x["tid"] for x in src["lines"]]
    TABLES = src["tables"]

    def lines_in(a, b):
        """a~b 줄(1부터, 끝 포함). 표의 행 줄들은 그 표 하나('[[표]]' JSON)로 (표의 첫 행에서 한 번)"""
        res, seen = [], set()
        for i in range(a, b + 1):
            tid = TID[i - 1]
            if tid is None:
                res.append((i, norm(L[i - 1])))
            elif tid not in seen:
                seen.add(tid)
                t = TABLES[tid]
                cells = [{**c, "t": "\n".join(norm(x) for x in c["t"].split("\n"))} for c in t["cells"]]
                w = {"w": [round(x, 1) for x in t["w"]]} if t.get("w") else {}
                h = {"h": [round(x, 1) for x in t["h"]]} if t.get("h") else {}
                res.append((i, PREFIX + json.dumps({"nr": t["nr"], "nc": t["nc"], **w, **h, "cells": cells},
                                                   ensure_ascii=False, separators=(",", ":"))))
        return res

    # Ⅲ 보안 준수사항: 289~542 (붙임 1~4 포함, 붙임 5·6 은 사업별 서류라 뺌)
    sec3 = [x for _, x in lines_in(289, 542)]
    sec3 = [CHECK + x if "작성근거" in x and not x.startswith(PREFIX) else x for x in sec3]

    # Ⅳ 입찰 및 제안서 작성 안내
    sec4 = []
    for i, x in lines_in(546, 629):
        if 549 <= i <= 569:
            if i == 549:
                sec4 += SUBMIT
            continue
        s = x
        if i == 573:
            s = "○ {발주기관}이(가) 지정한 전자조달시스템에 이용자 등록을 하고 선정방식에 이의가 없음을 확약한 업체이어야 함"
        elif 575 <= i <= 582:          # 예산 규모·품목에 따라 달라지는 참가 자격
            if s.startswith(PREFIX):
                sec4.append(CHECK + "아래 표의 확인서 기준도 사업에 맞는지 확인하세요.")
            else:
                s = CHECK + s
        sec4.append(s)

    sec5 = [x for _, x in lines_in(631, 679)]
    sec6 = [x for _, x in lines_in(681, 715)]
    sec6.insert(sec6.index(next(x for x in sec6 if x.startswith("○ 기술제안서 평가항목"))) + 1,
                CHECK + "평가항목과 배점은 사업 특성에 맞게 조정하세요.")

    # Ⅶ 양식: 서식 8호(기관 인권경영헌장)·10호(기관 퇴직자 확인서) 빼고 번호를 다시 매김
    drop = {8, 10}
    renum = {k: n for n, k in enumerate((k for k in range(1, 15) if k not in drop), 1)}
    sec7, skip = [], False
    for _, x in lines_in(717, len(L)):
        m = None if x.startswith(PREFIX) else re.match(r"\[서식 ?(\d+)호\]", x)
        if m:
            k = int(m.group(1))
            skip = k in drop
            if skip:
                continue
            x = x.replace(m.group(0), f"[서식 {renum[k]}호]", 1)
        if not skip:
            sec7.append(x)

    def clean(lines):
        return "\n".join(l for l in lines if l.strip())

    data = {
        "source": "공공기관 SW 개발·운영 용역 제안요청서(2022)에서 기관·사업 고유 내용을 지운 공통 양식",
        "placeholders": ["{발주기관}", "{사업명}", "{사업기간}", "{담당부서}", "{담당자}", "{연락처}"],
        "chapters": [
            {"title": "사업 개요", "kind": "overview"},
            {"title": "제안요청 사항", "kind": "requirements"},
            {"title": "보안 준수사항", "kind": "common", "body": clean(sec3)},
            {"title": "입찰 및 제안서 작성 안내", "kind": "common", "body": clean(sec4)},
            {"title": "제안서 작성 요령", "kind": "common", "body": clean(sec5)},
            {"title": "제안서 평가 및 사업자 선정 방식", "kind": "common", "body": clean(sec6)},
            {"title": "제안서 작성관련 양식", "kind": "common", "body": clean(sec7)},
        ],
    }
    body = "\n".join(c.get("body", "") for c in data["chapters"])
    return data, {**{w: body.count(w) for w in LEFTOVERS}, "담당자 이름": people.hits(body, PERSON_SHA256)}


def dumps(data: dict) -> str:
    return json.dumps(data, ensure_ascii=False, indent=1)
