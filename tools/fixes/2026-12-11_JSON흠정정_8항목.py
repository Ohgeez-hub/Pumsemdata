"""JSON 흠 정정 8항목 (2026-12-11, 사용자 승인).
'JSON 갱신 검토'(2025·2024 판 ↔ 2026 판, 일위대가 76항목)에서 2026 PDF 원문과 다르게 나온 JSON 쪽 흠.
품 숫자·단위·[주] 문장은 바꾸지 않는다.

  1. 항목 끝에 섞인 쪽 머리말·다음 장 제목 문단 제거 (7항목)
       예: 기계설비 2-2-6 끝의 '663 제2장 덕트공사', '보온공사 제3장'
           공통 1-2-6·건축 11-2-6 은 마지막 문단 끝에 붙은 꼬리말('14 공통부문', '638 건축부문')만 뗀다
       기계설비 1-6-3, 2-2-6, 3-4-2, 4-2-5, 5-4-1, 공통부문 1-2-6, 건축부문 11-2-6
  2. 기계설비 13-3-1 플랜트 배관보온 (원문 PDF 838~844쪽 무렵, <구경별상수> 표)
       - 'd : 파이프의 외경(m)' → 'd0 : …', 'd : 파이프보온의 외경(m)' → 'd1 : …' (아래첨자 빠짐)
       - 구경별상수 표의 K 값은 여러 행에 걸친 병합 칸: 가운데 행에 있던 값을 맨 위 행으로 옮기고 spans 기록
         (1.13: ø50이하 / 1.17: 65~150 / 1.21: 200~300 / 1.28: 350~700)
  유지관리 4-1-3(병합 칸 값 되풀이)은 내용이 맞아 이번에는 고치지 않는다(사용자 결정).

고친 항목의 tx 는 블록에서 다시 만든다(원래 tx 처럼 공백 또는 줄바꿈으로 이음).
사용:  python 2026-12-11_JSON흠정정_8항목.py <입력 json> <출력 json>
"""
import json
import re
import sys

TAIL = [re.compile(p) for p in (
    r"^\d{1,4}\s*제\s*\d+\s*장\s*\S.*$",      # 663 제2장 덕트공사
    r"^\S.*\s제\s*\d+\s*장$",                 # 보온공사 제3장
    r"^\d{1,4}\s*\S*부문$", r"^\S*부문\s*\d{1,4}$",   # 368 건축부문 / 공통부문 14
)]
TAIL_ITEMS = [("기계설비부문", "1-6-3"), ("기계설비부문", "2-2-6"), ("기계설비부문", "3-4-2"), ("기계설비부문", "4-2-5"),
              ("기계설비부문", "5-4-1"), ("공통부문", "1-2-6"), ("건축부문", "11-2-6")]

# 13-3-1 구경별상수 표 (원문 그대로; 값은 병합 칸 왼쪽 위에만)
K1_BEFORE = [["ipe Size(㎜)", "C", "K"], ["ø50이하", "102", "1.13"], ["65", "92", ""], ["80", "90", ""], ["90", "90", "1.17"],
             ["100", "95", ""], ["125", "99", ""], ["150", "107", ""]]
K1_AFTER = [["ipe Size(㎜)", "C", "K"], ["ø50이하", "102", "1.13"], ["65", "92", "1.17"], ["80", "90", ""], ["90", "90", ""],
            ["100", "95", ""], ["125", "99", ""], ["150", "107", ""]]
K1_SPANS = [[2, 2, 6, 1]]
K2_BEFORE = [["ipe Size(㎜)", "C", "K"], ["200", "104", ""], ["250", "110", "1.21"], ["300", "112", ""], ["350", "106", ""],
             ["400", "109", ""], ["450", "111", ""], ["500", "107", "1.28"], ["600", "109", ""], ["650", "113", ""], ["700", "114", ""]]
K2_AFTER = [["ipe Size(㎜)", "C", "K"], ["200", "104", "1.21"], ["250", "110", ""], ["300", "112", ""], ["350", "106", "1.28"],
            ["400", "109", ""], ["450", "111", ""], ["500", "107", ""], ["600", "109", ""], ["650", "113", ""], ["700", "114", ""]]
K2_SPANS = [[1, 2, 3, 1], [4, 2, 7, 1]]


def mk_tx(bl, sep="\n"):
    out = []
    for b in bl:
        if b["type"] == "p":
            out.append(b["text"])
        else:
            for r in b["rows"]:
                s = " ".join(c for c in r if c.strip())
                if s:
                    out.append(s)
    return sep.join(out)


def tx_sep(e):
    for sep in ("\n", " "):
        if e["tx"] == mk_tx(e["bl"], sep):
            return sep
    raise AssertionError(("tx 형식을 알 수 없음", e["b"], e["ic"]))


def find(J, b, ic):
    hits = [e for e in J if e["b"] == b and e["ic"] == ic]
    assert len(hits) == 1, (b, ic, len(hits))
    return hits[0]


def cut_tail(e):
    gone = []
    while e["bl"] and e["bl"][-1]["type"] == "p" and \
            (not e["bl"][-1]["text"].strip() or any(p.match(e["bl"][-1]["text"].strip()) for p in TAIL)):
        gone.insert(0, e["bl"].pop()["text"])
    # 마지막 문단 끝에 붙은 쪽 꼬리말 (예: '… 소규모의 것. 14 공통부문', '… 적용한다. 638 건축부문')
    last = e["bl"][-1] if e["bl"] and e["bl"][-1]["type"] == "p" else None
    m = re.search(r"\s+\d{1,4}\s*(공통|토목|건축|기계설비|유지관리)부문$", last["text"]) if last else None
    if m:
        gone.append("(문단 끝) " + m.group(0).strip())
        last["text"] = last["text"][:m.start()]
    assert any(g.strip() for g in gone), (e["ic"], "지울 문단 없음")
    return gone


def fix_1331(e):
    ps = [b for b in e["bl"] if b["type"] == "p"]
    d0 = [b for b in ps if b["text"] == "d : 파이프의 외경(m)"]
    d1 = [b for b in ps if b["text"] == "d : 파이프보온의 외경(m)"]
    assert len(d0) == 1 and len(d1) == 1
    d0[0]["text"] = "d0 : 파이프의 외경(m)"
    d1[0]["text"] = "d1 : 파이프보온의 외경(m)"
    ts = [b for b in e["bl"] if b["type"] == "table"]
    k1 = [t for t in ts if t["rows"] == K1_BEFORE]
    k2 = [t for t in ts if t["rows"] == K2_BEFORE]
    assert len(k1) == 1 and len(k2) == 1 and "spans" not in k1[0] and "spans" not in k2[0]
    k1[0]["rows"], k1[0]["spans"] = [list(r) for r in K1_AFTER], K1_SPANS
    k2[0]["rows"], k2[0]["spans"] = [list(r) for r in K2_AFTER], K2_SPANS


def main(src, dst):
    J = json.load(open(src, encoding="utf-8"))
    n0 = len(J)
    for b, ic in TAIL_ITEMS:
        e = find(J, b, ic)
        sep = tx_sep(e)
        gone = cut_tail(e)
        e["tx"] = mk_tx(e["bl"], sep)
        print(f"{b} {ic}: 끝 문단 제거 {gone}")
    e = find(J, "기계설비부문", "13-3-1")
    sep = tx_sep(e)
    fix_1331(e)
    e["tx"] = mk_tx(e["bl"], sep)
    print("기계설비부문 13-3-1: d0·d1, 구경별상수 K 병합 칸")
    assert len(J) == n0
    with open(dst, "w", encoding="utf-8", newline="") as f:
        f.write(json.dumps(J, ensure_ascii=False))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
