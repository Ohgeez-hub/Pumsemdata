"""공개 적산 자료 새 판 확인·내려받기 → data/noim/, data/g2b/ 갱신 + 변경 보고(마크다운).

    python tools/source_check.py                 # 확인하고 바뀐 것만 고침. 보고는 화면과 --report 파일에
    python tools/source_check.py --report 보고.md

GitHub Actions(.github/workflows/source_check.yml)가 매월 자동으로 돌리고, 바뀐 것이 있으면 Pull Request 를 연다.
사람이 Pull Request 를 보고 Merge 해야 main 에 들어간다(먼저 검토하고 적용).

1) KOSIS 노임단가 (Open API, 인증키 = 환경변수 KOSIS_API_KEY 또는 --key-file)
   건설      대한건설협회 건설업임금실태조사 개별직종 노임단가   365/TX_36504_A001_1  반기 = 적용 반기
   엔지니어링 한국엔지니어링협회 엔지니어링 노임단가            372/TX_37201_A000    연 (KOSIS 연도 = 공표 연도, 다음 해 적용)
   측량      한국공간정보산업협회 측량기술자 등급별 임금         377/TX_37701_A002    연 (조사 연도, 다음 해 적용)
   → data/noim/kosis_noim.json (받은 날짜는 넣지 않음: 값이 같으면 파일도 같게)
2) 조달청 공사원가 표준코드 (공공데이터포털 파일데이터, 이용허락 제한 없음)
   자원코드 · 세부공종코드 · 세부공종분류코드 · 표준시장단가 — 페이지의 파일 이름(기준일)·수정일이 바뀌면 내려받음
   → data/g2b/<이름>.csv (UTF-8 로 바꿔 저장), data/g2b/sources.json
   ※ 2025-09-11 기준 자원코드 파일은 조달청 전체 코드가 아니다(건설 일반 직종 L0010101… 없음). 바뀜 감지·참고용.
   ※ 내려받기에 보안문자(CAPTCHA)가 요구되면 건너뛰고 보고에 적는다(자동으로 풀지 않음).
3) 조달청 공사원가통합관리시스템(npccs) 자료실 「표준공사코드 YYYY년 MM월 DD일자」 (매월, 로그인 없이 공개)
   새 게시물이면 전체 엑셀 '표준공사코드(YYYYMMDD).xlsx' 를 받아 순수자원 시트의 노무·건설기계만 CSV 로 저장
   → data/npccs/순수자원_노무.csv, 순수자원_건설기계.csv, sources.json (게시물·시트별 행 수)
   노무 코드 = 단가표 노임 코드 (L0010101… 건설, L00102… 엔지니어링, L00104… 측량). 필요: openpyxl
4) 국토교통부 공지사항 「… 건설공사 표준품셈 (개정) 공고」 — 새 공고는 **알림만** (품셈 JSON 은 바꾸지 않음)
   → data/notices/pumsem_notices.json (본 공고 목록). 새 공고가 있으면 GitHub Actions 가 Issue 를 연다.
   PDF 를 받아 검토·JSON 반영은 PC 에서 (tools/pdf_review.py, CLAUDE.md '해마다 새 판 PDF 가 나왔을 때').
"""
from __future__ import annotations

import argparse
import csv
import http.cookiejar
import io
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NOIM = ROOT / "data" / "noim" / "kosis_noim.json"
G2B = ROOT / "data" / "g2b"
NPCCS = ROOT / "data" / "npccs"
NPCCS_URL = "https://npccs.g2b.go.kr:8785"
NOTICES = ROOT / "data" / "notices" / "pumsem_notices.json"
MOLIT_LIST = "https://www.molit.go.kr/USR/BORD0201/m_69/LST.jsp?"
MOLIT_VIEW = "https://www.molit.go.kr/USR/BORD0201/m_69/DTL.jsp?id=N01_B&mode=view&idx="
NPCCS_KEEP = {"노무": "순수자원_노무", "건설기계": "순수자원_건설기계"}   # 순수자원 시트 '물품관리구분' → 파일 이름
KOSIS_URL = "https://kosis.kr/openapi/Param/statisticsParameterData.do?"
UA = "Mozilla/5.0 (Pumsemdata source_check)"

ENG_FIELDS = ["16373AAE1", "16373AAE2", "16373AAE3", "16373AAE4", "16373AAE5", "16373AAE6", "16373AAE7"]
G2B_SETS = {"15151393": "자원코드", "15151273": "세부공종코드", "15151207": "세부공종분류코드", "15151298": "표준시장단가"}


# ------------------------------------------------------------------ KOSIS
def _kosis(key: str, **q) -> list:
    q = dict(method="getList", apiKey=key, format="json", jsonVD="Y", **q)
    try:
        raw = urllib.request.urlopen(KOSIS_URL + urllib.parse.urlencode(q, safe="+"), timeout=90).read().decode("utf-8")
    except Exception as e:
        raise RuntimeError(f"KOSIS 호출 실패: {type(e).__name__} {str(e).replace(key, '***')}")
    d = json.loads(raw)
    if isinstance(d, dict):
        raise RuntimeError(f"KOSIS 응답 오류: {str(d).replace(key, '***')[:200]}")
    return d


def _num(v):
    v = (v or "").strip()
    return int(float(v)) if v not in ("", "-") else None


def fetch_noim(key: str) -> dict:
    y = date.today().year
    con: dict[int, dict] = {}
    for x in _kosis(key, orgId="365", tblId="TX_36504_A001_1", itmId="B001+", objL1="ALL", prdSe="S",
                    startPrdDe="201001", endPrdDe=f"{y + 1}02"):
        no_s, name = x["C1_NM"].split("-", 1)
        j = con.setdefault(int(no_s), {"no": int(no_s), "name": name.strip(), "v": {}})
        j["v"][x["PRD_DE"]] = _num(x.get("DT"))
    eng = {}
    for x in _kosis(key, orgId="372", tblId="TX_37201_A000", itmId="00+", objL1="+".join(ENG_FIELDS), objL2="ALL",
                    prdSe="Y", startPrdDe="2008", endPrdDe=str(y + 1)):
        eng.setdefault(f"{x['C1']}|{x['C2']}", {})[x["PRD_DE"]] = _num(x.get("DT"))
    sur, names = {}, {}
    for x in _kosis(key, orgId="377", tblId="TX_37701_A002", itmId="16377AAB9+", objL1="ALL", prdSe="Y",
                    startPrdDe="2008", endPrdDe=str(y + 1)):
        sur.setdefault(x["C1"], {})[x["PRD_DE"]] = _num(x.get("DT"))
        names[x["C1"]] = x["C1_NM"]
    srt = lambda d: {k: dict(sorted(v.items())) for k, v in sorted(d.items())}
    return {"note": "KOSIS Open API. 공표 없는 칸 = null. 엔지니어링·측량의 연도는 공표·조사 연도(다음 해 적용).",
            "construction": {"source": "KOSIS 365/TX_36504_A001_1 대한건설협회 건설업임금실태조사 개별직종 노임단가 (반기)",
                             "jobs": [dict(con[k], v=dict(sorted(con[k]["v"].items()))) for k in sorted(con)]},
            "engineering": {"source": "KOSIS 372/TX_37201_A000 한국엔지니어링협회 엔지니어링 노임단가 (연, 다음 해 적용)",
                            "v": srt(eng)},
            "survey": {"source": "KOSIS 377/TX_37701_A002 한국공간정보산업협회 측량기술자 등급별 임금 (연, 다음 해 적용)",
                       "v": srt(sur), "names": dict(sorted(names.items()))}}


def noim_diff(old: dict | None, new: dict) -> list[str]:
    if not old:
        return ["처음 저장"]
    out = []
    op = {p for j in old["construction"]["jobs"] for p, v in j["v"].items() if v is not None}
    np_ = {p for j in new["construction"]["jobs"] for p, v in j["v"].items() if v is not None}
    for p in sorted(np_ - op):
        out.append(f"건설 노임 새 반기: {p[:4]} {'상반기' if p[4:] == '01' else '하반기'}")
    for part, nm in (("engineering", "엔지니어링"), ("survey", "측량")):
        oy = {y for v in old[part]["v"].values() for y, x in v.items() if x is not None}
        ny = {y for v in new[part]["v"].values() for y, x in v.items() if x is not None}
        for y in sorted(ny - oy):
            out.append(f"{nm} 노임 새 연도: KOSIS {y} (= {int(y) + 1}년 적용)")
    if not out and old != new:
        out.append("이미 있던 시점의 값이 고쳐짐 (KOSIS 정정) — Pull Request 의 바뀐 줄 확인")
    return out


# ------------------------------------------------------------------ 공공데이터포털 (조달청)
def retry(fn, tries=4, wait=15):
    """공공데이터포털은 가끔 연결이 끊긴다 → 잠시 쉬었다 다시 (보안문자 요구는 다시 하지 않음)"""
    import time
    for k in range(tries):
        try:
            return fn()
        except RuntimeError:
            raise
        except Exception:
            if k == tries - 1:
                raise
            time.sleep(wait * (k + 1))


def _opener(referer):
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    op.addheaders = [("User-Agent", UA), ("Referer", referer)]
    return op


def g2b_check(pk: str) -> dict:
    page = f"https://www.data.go.kr/data/{pk}/fileData.do"
    op = _opener(page)
    html = op.open(page, timeout=60).read().decode("utf-8")
    title = re.search(r"<title>\s*([^<|]+)", html).group(1).strip()
    i = html.find("수정일")
    mod = re.search(r"(\d{4}-\d{2}-\d{2})", re.sub(r"<[^>]+>", " ", html[i:i + 400])) if i >= 0 else None
    m = re.search(r"fn_fileDataDown\('(\d+)',\s*'([^']+)',\s*'([^']*)',\s*'(\d+)',\s*'(\d+)'\)", html)
    return {"page": page, "file": title, "modified": mod.group(1) if mod else "", "_args": m.groups() if m else None, "_op": op}


def g2b_download(info: dict) -> bytes:
    op, (pk, dpk, af, sn, _) = info["_op"], info["_args"]
    j = json.loads(op.open("https://www.data.go.kr/tcs/dss/selectFileDataDownload.do", urllib.parse.urlencode(
        dict(publicDataDetailPk=dpk, publicDataPk=pk, atchFileId=af, fileDetailSn=sn, publicDataTyCode="PR0051")).encode(),
        timeout=60).read().decode())
    if not j.get("status"):
        raise RuntimeError(f"다운로드 정보 실패: {j.get('error')}")
    lim = json.loads(op.open("https://www.data.go.kr/cmm/cmm/check-limit.json", urllib.parse.urlencode(
        dict(atchFileId=j["atchFileId"], fileDetailSn=j["fileDetailSn"])).encode(), timeout=60).read().decode())
    if lim.get("needCaptcha"):
        raise RuntimeError("보안문자(CAPTCHA) 요구 — 자동으로 받지 않음. 사람이 페이지에서 직접 받아야 함")
    nm = j["dataSetFileDetailInfo"].get("dataNm") or info["file"]
    return op.open("https://www.data.go.kr/cmm/cmm/fileDownload.do?" + urllib.parse.urlencode(
        dict(atchFileId=j["atchFileId"], fileDetailSn=j["fileDetailSn"], dataNm=nm)), timeout=300).read()


def to_utf8_rows(raw: bytes) -> list[list[str]]:
    for enc in ("utf-8-sig", "cp949"):
        try:
            t = raw.decode(enc); break
        except UnicodeDecodeError:
            continue
    else:
        raise RuntimeError("CSV 글자 인코딩을 알 수 없음")
    rows = [[c.strip() for c in r] for r in csv.reader(io.StringIO(t))]
    if not rows or len(rows[0]) < 2:
        raise RuntimeError("CSV 가 아닌 응답 (사이트 화면이 바뀌었을 수 있음)")
    return rows


def csv_diff(old_rows: list | None, new_rows: list) -> str:
    if old_rows is None:
        return f"처음 저장 ({len(new_rows) - 1:,}행)"
    o, n = {tuple(r) for r in old_rows[1:]}, {tuple(r) for r in new_rows[1:]}
    ok = {r[0] for r in o}; nk = {r[0] for r in n}
    return (f"{len(old_rows) - 1:,} → {len(new_rows) - 1:,}행, 코드 추가 {len(nk - ok):,} · 삭제 {len(ok - nk):,} · "
            f"내용 바뀐 줄 {len(n - o):,}")


# ------------------------------------------------------------------ npccs 자료실 (조달청 표준공사코드)
def npccs_latest() -> dict:
    """자료실에서 가장 최근 「표준공사코드 …일자」 게시물과 첨부 목록. 로그인 필요 없음."""
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    op.addheaders = [("User-Agent", UA), ("Referer", NPCCS_URL + "/portal/bbs/dta/bbsForm.do"),
                     ("X-Requested-With", "XMLHttpRequest")]
    op.open(NPCCS_URL + "/portal/main/main/portalMainForm.do", timeout=60).read()

    def post(path, **d):
        return op.open(NPCCS_URL + path, urllib.parse.urlencode(d).encode(), timeout=300)

    def table(raw):
        t = json.loads(raw)["list1"]
        return [dict(zip(t[0], x)) for x in t[1:]]

    posts = [x for x in table(post("/portal/bbs/dta/getBbsPostList.do").read().decode())
             if re.fullmatch(r"표준공사코드 \d{4}년 \d{2}월 \d{2}일자", (x.get("bltns_titl") or "").strip())]
    if not posts:
        raise RuntimeError("npccs 자료실에서 「표준공사코드 …일자」 게시물을 찾지 못함 (사이트 화면이 바뀌었을 수 있음)")
    top = max(posts, key=lambda x: x["inpt_dt"])
    info = json.loads(post("/portal/bbs/dta/getInqryPostInfo.do", instt_idnt_no=top["instt_idnt_no"],
                           bltns_sno=top["bltns_sno"], bbs_ty_cd=top["bbs_ty_cd"]).read().decode())["info1"]
    files = table(post("/pccs/common/file/getAtchFileList.do", encuafn=info["encuafn"]).read().decode())
    full = [f for f in files if f["orgnl_file_nm"].endswith(".xlsx") and "변경" not in f["orgnl_file_nm"]]
    if not full:
        raise RuntimeError(f"{top['bltns_titl']}: 전체 자료 엑셀 첨부를 찾지 못함")
    return {"title": top["bltns_titl"].strip(), "posted": top["inpt_dt"], "file": full[0]["orgnl_file_nm"],
            "size": full[0]["atch_file_size"],
            "_get": lambda: post("/pccs/common/file/downAtchFile.do", encuafn=info["encuafn"],
                                 atch_file_sno=full[0]["atch_file_sno"], errortype="json").read()}


def npccs_extract(raw: bytes) -> tuple[dict, dict]:
    """엑셀 → ({파일이름: rows}, {시트: 행 수})"""
    import openpyxl
    if raw[:2] != b"PK":
        raise RuntimeError("엑셀이 아닌 응답 (사이트 화면이 바뀌었을 수 있음)")
    wb = openpyxl.load_workbook(io.BytesIO(raw), read_only=True)
    counts = {ws.title: max(ws.max_row - 1, 0) for ws in wb.worksheets}
    if "순수자원" not in wb.sheetnames:
        raise RuntimeError(f"순수자원 시트가 없음: {wb.sheetnames}")
    it = wb["순수자원"].iter_rows(values_only=True)
    head = [str(h).strip() for h in next(it) if h is not None]
    out = {nm: [head] for nm in NPCCS_KEEP.values()}
    for r in it:
        nm = NPCCS_KEEP.get(str(r[0] or "").strip())
        if nm and r[1]:
            out[nm].append(["" if v is None else str(v).strip() for v in r[:len(head)]])
    for nm in out:
        out[nm][1:] = sorted(out[nm][1:])
    return out, counts


# ------------------------------------------------------------------ 국토교통부 표준품셈 공고
def molit_pumsem_notices() -> list[dict]:
    """국토교통부 공지사항에서 제목에 '표준품셈' 이 들어간 공고 (최근 6년)."""
    import html as H
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    op.addheaders = [("User-Agent", UA)]
    y = date.today()
    q = dict(id="N01_B", search="표준품셈", srch_usr_titl="Y", search_regdate_s=f"{y.year - 6}-01-01",
             search_regdate_e=y.isoformat(), lcmspage=1)
    h = op.open(MOLIT_LIST + urllib.parse.urlencode(q), timeout=90).read().decode("utf-8", "replace")
    out = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", h, re.S):
        m = re.search(r"idx=(\d+)", tr)
        a = re.search(r"<a[^>]*>(.*?)</a>", tr, re.S)
        if not (m and a):
            continue
        title = H.unescape(re.sub(r"<[^>]+>|\s+", " ", a.group(1))).strip()
        d = re.search(r"(\d{4}-\d{2}-\d{2})", re.sub(r"<[^>]+>", " ", tr[a.end():]))
        if "표준품셈" in title:
            out.append({"idx": m.group(1), "date": d.group(1) if d else "", "title": title, "url": MOLIT_VIEW + m.group(1)})
    if not out:
        raise RuntimeError("국토교통부 공지사항에서 표준품셈 공고를 하나도 찾지 못함 (사이트 화면이 바뀌었을 수 있음)")
    return out


def read_csv(p: Path):
    return [r for r in csv.reader(io.StringIO(p.read_text(encoding="utf-8")))] if p.is_file() else None


def write_csv(p: Path, rows):
    buf = io.StringIO()
    csv.writer(buf, lineterminator="\n").writerows(rows)
    p.write_text(buf.getvalue(), encoding="utf-8", newline="\n")


# ------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description="공개 적산 자료 새 판 확인")
    ap.add_argument("--key-file", help="KOSIS 인증키 파일 (없으면 환경변수 KOSIS_API_KEY)")
    ap.add_argument("--report", help="변경 보고를 쓸 마크다운 파일")
    ap.add_argument("--skip-kosis", action="store_true"); ap.add_argument("--skip-g2b", action="store_true")
    ap.add_argument("--skip-npccs", action="store_true")
    ap.add_argument("--skip-notice", action="store_true")
    ap.add_argument("--notice", help="새 표준품셈 공고가 있을 때 Issue 본문을 쓸 파일")
    a = ap.parse_args()
    lines, changed, problems = [f"# 공개 적산 자료 확인 ({date.today().isoformat()})", ""], False, []

    if not a.skip_kosis:
        key = os.environ.get("KOSIS_API_KEY", "").strip()
        if a.key_file:
            key = next((l.strip() for l in Path(a.key_file).read_text(encoding="utf-8-sig").splitlines()
                        if l.strip() and not l.strip().startswith("#")), "")
        lines.append("## KOSIS 노임단가")
        if not key:
            problems.append("KOSIS 인증키 없음 (GitHub Secrets 의 KOSIS_API_KEY 확인)")
            lines.append("- 건너뜀: 인증키 없음")
        else:
            try:
                new = fetch_noim(key)
                old = json.loads(NOIM.read_text(encoding="utf-8")) if NOIM.is_file() else None
                if new != old:
                    NOIM.parent.mkdir(parents=True, exist_ok=True)
                    NOIM.write_text(json.dumps(new, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
                    changed = True
                    lines += [f"- {t}" for t in noim_diff(old, new)]
                else:
                    lines.append("- 변경 없음")
            except Exception as e:
                problems.append(str(e)); lines.append(f"- 실패: {e}")
        lines.append("")

    if not a.skip_g2b:
        lines.append("## 조달청 공사원가 표준코드 (공공데이터포털)")
        G2B.mkdir(parents=True, exist_ok=True)
        sf = G2B / "sources.json"
        src = json.loads(sf.read_text(encoding="utf-8")) if sf.is_file() else {}
        for pk, nm in G2B_SETS.items():
            try:
                info = retry(lambda: g2b_check(pk))
                prev = src.get(nm, {})
                out = G2B / f"{nm}.csv"
                if prev.get("file") == info["file"] and prev.get("modified") == info["modified"] and out.is_file():
                    lines.append(f"- {nm}: 변경 없음 ({info['file']}, 수정일 {info['modified']})")
                    continue
                if not info["_args"]:
                    raise RuntimeError("다운로드 단추를 찾지 못함 (사이트 화면이 바뀌었을 수 있음)")
                rows = to_utf8_rows(retry(lambda: g2b_download(info)))
                msg = csv_diff(read_csv(out), rows)
                write_csv(out, rows)
                src[nm] = {"page": info["page"], "file": info["file"], "modified": info["modified"], "rows": len(rows) - 1}
                changed = True
                lines.append(f"- **{nm}**: {info['file']} (수정일 {info['modified']}) — {msg}")
            except Exception as e:
                problems.append(f"{nm}: {e}"); lines.append(f"- {nm}: 실패 — {e}")
        sf.write_text(json.dumps(src, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
        lines.append("")

    if not a.skip_npccs:
        lines.append("## 조달청 표준공사코드 (npccs 자료실, 매월)")
        NPCCS.mkdir(parents=True, exist_ok=True)
        sf = NPCCS / "sources.json"
        prev = json.loads(sf.read_text(encoding="utf-8")) if sf.is_file() else {}
        try:
            info = retry(npccs_latest)
            if prev.get("file") == info["file"] and all((NPCCS / f"{n}.csv").is_file() for n in NPCCS_KEEP.values()):
                lines.append(f"- 변경 없음 ({info['title']})")
            else:
                data, counts = npccs_extract(retry(info["_get"]))
                lines.append(f"- 새 게시물: **{info['title']}** — {info['file']}")
                for nm, rows in data.items():
                    p = NPCCS / f"{nm}.csv"
                    old_rows = read_csv(p)
                    lines.append(f"  - {nm}: {csv_diff(old_rows, rows)}")
                    write_csv(p, rows)
                if prev.get("sheets"):
                    lines.append("  - 시트별 행 수: " + ", ".join(
                        f"{k} {prev['sheets'].get(k, 0):,}→{v:,}" for k, v in counts.items()))
                sf.write_text(json.dumps({"page": NPCCS_URL + "/portal/bbs/dta/bbsForm.do", "title": info["title"],
                                          "posted": info["posted"], "file": info["file"], "sheets": counts},
                                         ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
                changed = True
        except Exception as e:
            problems.append(f"npccs: {e}"); lines.append(f"- 실패 — {e}")
        lines.append("")

    notice_lines = []
    if not a.skip_notice:
        lines.append("## 표준품셈 공고 (국토교통부 공지사항)")
        try:
            got = retry(molit_pumsem_notices)
            seen = json.loads(NOTICES.read_text(encoding="utf-8")) if NOTICES.is_file() else None
            known = {x["idx"] for x in seen} if seen is not None else None
            if known is None:      # 처음: 지금 있는 공고는 '이미 본 것'으로 저장만
                lines.append(f"- 처음 저장: 공고 {len(got)}건 (최근: {got[0]['date']} {got[0]['title']})")
            else:
                new = [x for x in got if x["idx"] not in known]
                for x in new:
                    notice_lines.append(f"- **{x['title']}** ({x['date']}) — {x['url']}")
                lines += notice_lines or ["- 새 공고 없음"]
            merged = {x["idx"]: x for x in (seen or [])}
            merged.update({x["idx"]: x for x in got})
            new_all = sorted(merged.values(), key=lambda x: (x["date"], x["idx"]), reverse=True)
            if new_all != seen:
                NOTICES.parent.mkdir(parents=True, exist_ok=True)
                NOTICES.write_text(json.dumps(new_all, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
                changed = True
        except Exception as e:
            problems.append(f"국토교통부 공고: {e}"); lines.append(f"- 실패 — {e}")
        lines.append("")
    if notice_lines and a.notice:
        Path(a.notice).write_text("\n".join([
            "국토교통부 공지사항에 새 **건설공사 표준품셈** 공고가 올라왔습니다.", "", *notice_lines, "",
            "할 일 (PC 에서):",
            "1. 공고의 첨부 PDF 를 받아 `원문/` 폴더에 둔다.",
            "2. Claude 에게 'PDF 받았어, JSON 으로 변환해 줘' — 전년도 판과 비교한 검토 엑셀(tools/pdf_review.py)을 먼저 보고 반영한다.",
            "3. 반영 후 자료갱신.bat → GitHub Desktop 으로 Push. 끝나면 이 Issue 를 닫는다.", ""]), encoding="utf-8")

    if problems:
        lines += ["## 확인 필요", *[f"- {p}" for p in problems], ""]
    lines.append("바뀐 자료는 이 Pull Request 의 'Files changed' 에서 볼 수 있다. 확인 후 Merge 하면 main 에 들어간다."
                 if changed else "새 자료 없음.")
    rep = "\n".join(lines)
    print(rep)
    if a.report:
        Path(a.report).write_text(rep + "\n", encoding="utf-8")
    gh = os.environ.get("GITHUB_OUTPUT")
    if gh:
        with open(gh, "a", encoding="utf-8") as f:
            f.write(f"changed={'true' if changed else 'false'}\nproblems={'true' if problems else 'false'}\n"
                    f"notice={'true' if notice_lines else 'false'}\n")


if __name__ == "__main__":
    sys.exit(main())
