"""해마다 새 표준품셈이 나오면: 전년도 판 ↔ 올해 판 PDF 에서 항목 내용(문단·표)을 JSON 형식으로 새로 만들어
바뀐 칸·문단을 찾고, 지금 JSON 과 대조해 반영안을 만든다 → 검토 엑셀 + 반영안 JSON.  (JSON 은 바꾸지 않는다)

    python tools/pdf_review.py --old 원문/2026_건설공사_표준품셈.pdf --new 원문/2027_건설공사_표준품셈.pdf ^
        --out 원문/JSON갱신검토_2026-2027.xlsx --ilwi "<일위대가 정리_rN.xlsx>"

  --ilwi  : 일위대가 비고에 걸린 품셈 항목만 (사용자 결정 2026-12-09: 이 항목부터 반영). 안 주면 전체 항목.
  --ilwi-by old|new : 일위대가 비고 번호가 어느 판 번호인지 (보통 old = 지금 쓰는 판)
  결과: <out>.xlsx (안내·요약·JSON 반영 제안·바뀐 항목 상세) + <out>.json (반영안: 항목별 등급·새 bl·tx)
  반영은 사용자 확인 뒤 tools/fixes/ 스크립트로 → 자료갱신.bat (CLAUDE.md '갱신 절차').

필요: pypdf, openpyxl. 쪽마다 표 읽은 결과는 원문/_추출/<PDF>_<크기>_표.pkl 에 저장해 다음부터 빠름.
한글(HWP)에서 만든 PDF 기준(칸마다 클립 사각형이 있음). 다른 프로그램 PDF 는 표 읽기가 약할 수 있다 → 등급 C 로 나옴.

등급 (새 판에서 만든 내용을 같은 PDF 의 다른 글자 뽑기(pypdf)와 글자 단위로 맞춰 봄)
  A = 원문 글자와 모두 맞고 표 모양도 지난 판과 같음 → 표본 확인 후 한꺼번에 반영
  B = 표 모양이 바뀌었거나(행·열 추가 등) 원문과 1~3글자 다름 → 하나씩 확인
  C = 표를 못 찾았거나 원문과 많이 다름 → 보류
검토 엑셀 표시: 주황 = 바뀜(안의 빨간 굵은 글자 = 바뀐 글자), 줄긋기 = 없어진 문단, 노랑 = 새로 생김, '… 같은 문단 N개 …' = 줄임.
문단 짝은 비슷한 글끼리(pumsem_pdf/pairing.py, 유사도 0.5 이상).
"""
from __future__ import annotations

import argparse
import json
import pickle
import re
import sys
import time
from collections import Counter
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pdf_compare as pc                                    # noqa: E402
from pumsem_pdf.itemgen import (gen_item, self_check, is_noise_p, bl_text, chars, strip_meta,   # noqa: E402
                                mk_tx, tx_sep, ncell)
from pumsem_pdf.pairing import align, char_marks           # noqa: E402

NORMJ = str.maketrans({'ø': '', 'φ': '', 'Ø': '', 'Φ': ''})   # 기계설비 'ø15' 는 사용자 요청으로 JSON 에서 뺐음 → 대조에서 무시


# ---------------------------------------------------------------- 표 읽기 (캐시)
def page_tables_cached(pdf: Path, pages):
    from pypdf import PdfReader
    from pumsem_pdf.pdftable import page_tables
    st = pdf.stat()
    cf = pc.CACHE / f'{pdf.stem}_{st.st_size}_표.pkl'
    PT = pickle.load(open(cf, 'rb')) if cf.exists() else {}
    miss = sorted(p for p in pages if p not in PT)
    if miss:
        print(f'  표 읽는 중: {pdf.name} {len(miss)}쪽 …', flush=True)
        rd, t0 = PdfReader(str(pdf)), time.time()
        for i, p in enumerate(miss, 1):
            PT[p] = page_tables(rd.pages[p - 1])
            if i % 100 == 0:
                print(f'    {i}/{len(miss)} ({time.time() - t0:.0f}초)', flush=True)
        pc.CACHE.mkdir(parents=True, exist_ok=True)
        pickle.dump(PT, open(cf, 'wb'))
    return PT


def span_pages(seq, k):
    end = seq[k + 1]['pdf_page'] if k + 1 < len(seq) else seq[k]['pdf_page']
    return range(seq[k]['pdf_page'], end + 1)


def year_of(p: Path, alt):
    m = re.search(r'(20\d{2})', p.name)
    return m.group(1) if m else alt


# ---------------------------------------------------------------- 비교
def jcmp(bl, e):
    if e is None:
        return 'JSON 에 없음', ''
    jbl = [b for b in e['bl'] if not (b['type'] == 'p' and is_noise_p(b['text']))]
    g, j = chars(bl_text(bl).translate(NORMJ)), chars(bl_text(jbl).translate(NORMJ))
    if g == j:
        return '같음', ''
    m, x = g - j, j - g
    return (f'다름 {sum(m.values())}/{sum(x.values())}',
            f"새로 만든 것에만: {''.join(sorted(m.elements()))[:30]} / JSON 에만: {''.join(sorted(x.elements()))[:30]}")


def changes(pairs):
    cells = paras = shape = 0
    for o, n in pairs:
        if o is None or n is None:
            if (o or n)['type'] == 'p': paras += 1
            else: shape += 1
        elif o['type'] == 'p':
            if ncell(o['text']) != ncell(n['text']): paras += 1
        elif len(o['rows']) == len(n['rows']) and all(len(a) == len(b) for a, b in zip(o['rows'], n['rows'])):
            cells += sum(1 for a, b in zip(o['rows'], n['rows']) for c, d in zip(a, b) if ncell(c) != ncell(d))
        else:
            shape += 1
    return cells, paras, shape


def review(a):
    OLD, NEW = Path(a.old), Path(a.new)
    PA, PB = pc.pages_of(OLD), pc.pages_of(NEW)
    _, A = pc.split(PA); _, B = pc.split(PB)
    offA, offB = pc.page_offset(PA), pc.page_offset(PB)
    J = json.loads(Path(a.json).read_text(encoding='utf-8'))
    report, _ = pc.compare(A, B, J, offB)
    rep_new = {(r[0], r[1]): r for r in report if r[1]}
    rep_old = {(r[0], r[11]): r for r in report if r[1] and r[11]}
    jmap = {}
    for e in J:
        jmap.setdefault((e['b'], e['ic']), e)
    seqA = [it for it in A if it['pdf_page']]; seqB = [it for it in B if it['pdf_page']]
    ixA = {(it['b'], it['ic']): k for k, it in enumerate(seqA)}
    ixB = {(it['b'], it['ic']): k for k, it in enumerate(seqB)}

    use = None
    if a.ilwi:
        use, n, unk = pc.read_ilwi(a.ilwi)
        print(f'  일위대가 {n}개, 품셈 항목 {len(use)}개' + (f' (모르는 접두어: {sorted(unk)})' if unk else ''))
        targets = []
        for (b, ic), lst in use.items():
            r = (rep_old if a.ilwi_by == 'old' else rep_new).get((b, ic))
            targets.append(((b, r[1]) if r else (b, ic if a.ilwi_by == 'new' else ''), r, lst))
    else:
        targets = [((r[0], r[1]), r, []) for r in report if r[1]]

    needB, needA = set(), set()
    for (b, ic), r, _ in targets:
        if (b, ic) in ixB: needB.update(span_pages(seqB, ixB[(b, ic)]))
        if r and r[11] and (b, r[11]) in ixA and r[4] != '같음': needA.update(span_pages(seqA, ixA[(b, r[11])]))
    PTB = page_tables_cached(NEW, needB)
    PTA = page_tables_cached(OLD, needA)

    rows = []
    for (b, ic), r, lst in targets:
        cat = r[4] if r else '새 판에 없음'
        kb = ixB.get((b, ic))
        nb = errn = dn = None
        if kb is not None:
            nb, errn = gen_item(PTB, seqB, kb)
            if nb is not None: dn = self_check(seqB, kb, nb, offB)
        else:
            errn = '새 판 PDF 에 없음'
        oic = r[11] if r else ''
        ka = ixA.get((b, oic)) if oic else None
        ob = None
        if ka is not None and cat != '같음':
            ob, _ = gen_item(PTA, seqA, ka)
        pairs = align(ob or [], nb or []) if cat != '같음' else []
        ch = changes(pairs) if nb is not None else (0, 0, 0)
        jc = jcmp(nb, jmap.get((b, ic))) if nb is not None else ('', '')
        notes = []
        if nb is None:
            grade = 'C'; notes.append(errn)
        else:
            bad = dn[0] + dn[1]
            grade = 'A' if bad == 0 else 'B' if bad <= 3 else 'C'
            if bad:
                notes.append(f'원문과 글자 {bad}개 다름 (새로 만든 것에만: {dn[2]} / 원문에만: {dn[3]})')
            if ch[2] and grade == 'A':
                grade = 'B'; notes.append(f'표 모양 바뀜·추가·삭제 {ch[2]}개 → 표 확인')
            if not any(x['type'] == 'table' for x in nb) and ob and any(x['type'] == 'table' for x in ob):
                grade = 'C'; notes.append('새 판에서 표를 못 찾음')
        rows.append(dict(b=b, ic=ic or (r[11] if r else ''), oic=oic, title=seqB[kb]['it'] if kb is not None else (r[3] if r else ''),
                         cat=cat, grade=grade, notes='; '.join(notes), cells=ch[0], paras=ch[1], shape=ch[2], json=jc[0], jx=jc[1],
                         n=len(lst), codes=', '.join(x[0] for x in lst[:6]) + (' …' if len(lst) > 6 else ''),
                         page=seqB[kb]['pdf_page'] if kb is not None else None, off=offB,
                         opage=seqA[ka]['pdf_page'] if ka is not None else None, ooff=offA,
                         same=cat == '같음', pairs=pairs, nb=nb))
    return rows, jmap, dict(old=OLD.name, new=NEW.name, oldy=year_of(OLD, '지난'), newy=year_of(NEW, '새'),
                            json=Path(a.json).name, ilwi=Path(a.ilwi).name if a.ilwi else '', ilwi_n=len(use) if use else 0)


# ---------------------------------------------------------------- 반영안 JSON
def write_json(path, rows, jmap, info):
    items = []
    for x in rows:
        if x['nb'] is None:
            continue
        e = jmap.get((x['b'], x['ic']))
        item = dict(b=x['b'], ic=x['ic'], old_ic=x['oic'], it=x['title'], change=x['cat'], grade=x['grade'], notes=x['notes'],
                    json_check=x['json'], json_diff=x['jx'], new_pdf_page=x['page'], new_print_page=x['page'] - x['off'] if x['page'] else None)
        if x['json'] != '같음':
            bl = strip_meta(x['nb'])
            item['proposal'] = dict(action='보류' if x['grade'] == 'C' else ('추가' if e is None else '교체'),
                                    bl=bl, tx=mk_tx(bl, tx_sep(e) if e else '\n'))
        items.append(item)
    out = dict(made=date.today().isoformat(), **info,
               summary=dict(Counter(f"{'같음' if x['same'] else '바뀜'}·{x['grade']}" for x in rows)),
               proposals=sum(1 for i in items if 'proposal' in i), items=items)
    Path(path).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')


# ---------------------------------------------------------------- 검토 엑셀
def write_xlsx(path, rows, jmap, info):
    import openpyxl
    from openpyxl.styles import Font, Alignment, PatternFill, Border, Side
    from openpyxl.utils import get_column_letter
    from openpyxl.cell.rich_text import CellRichText, TextBlock
    from openpyxl.cell.text import InlineFont

    def _cell(ws, r, c, v=None):
        # '=' 로 시작하는 글(예: '= 30일/2일×3.5…')을 Excel 이 수식으로 읽어 파일이 깨지지 않게 글자로 고정
        cell = ws.cell(r, c)
        if v is not None:
            cell.value = v
            if isinstance(v, str) and v.startswith('='):
                cell.data_type = 's'
        return cell

    OY, NY = info['oldy'], info['newy']
    thin = Side(style='thin', color='999999'); BD = Border(left=thin, right=thin, top=thin, bottom=thin)
    AL = Alignment(wrap_text=True, vertical='center', horizontal='center')
    HEAD = PatternFill('solid', fgColor='DDEBF7'); CHG = PatternFill('solid', fgColor='F8CBAD')
    NEWF = PatternFill('solid', fgColor='FFF2CC'); GONE = PatternFill('solid', fgColor='EDEDED')
    GF = {'A': PatternFill('solid', fgColor='E2EFDA'), 'B': PatternFill('solid', fgColor='FFF2CC'), 'C': PatternFill('solid', fgColor='F8CBAD')}
    nc = ncell
    order = {b: i for i, b in enumerate(['기계설비부문', '공통부문', '건축부문', '유지관리부문', '토목부문'])}
    key = lambda c: [int(t) for t in c.split('-')] if c else [99]
    rank = lambda x: (0 if not x['same'] else 1, {'C': 0, 'B': 1, 'A': 2}[x['grade']], order.get(x['b'], 9), key(x['ic']))
    PG = lambda p, off: f"{p - off}쪽 (PDF {p})" if p else ''
    nch = sum(1 for x in rows if not x['same']); njs = sum(1 for x in rows if x['json'] not in ('같음', ''))

    def rich(t, marks, color='000000'):
        """바뀐 글자만 빨간 굵게. 빈칸만 있는 조각은 Excel 이 깨진 파일로 보므로 옆 조각에 붙인다."""
        if not marks or not t:
            return t
        parts, cur, buf = [], None, ''
        for k, ch in enumerate(t):
            m = k in marks
            if cur is None or m == cur:
                buf += ch; cur = m
            else:
                parts.append((cur, buf)); buf, cur = ch, m
        parts.append((cur, buf))
        fixed = []
        for m, s in parts:
            if not s.strip() and fixed:
                fixed[-1] = (fixed[-1][0], fixed[-1][1] + s)
            elif fixed and not fixed[-1][1].strip():
                fixed[-1] = (m, fixed[-1][1] + s)
            else:
                fixed.append((m, s))
        if len(fixed) == 1 and not fixed[0][0]:
            return t
        return CellRichText(*[TextBlock(InlineFont(color='FFC00000', b=True) if m else InlineFont(color='FF' + color), s) for m, s in fixed])

    wb = openpyxl.Workbook()
    ws = wb.active; ws.title = '안내'
    scope = f"일위대가({info['ilwi']})가 쓰는 품셈 {len(rows)}항목" if info['ilwi'] else f'전체 {len(rows)}항목'
    guide = [
        f'표준품셈 {OY} 판 → {NY} 판: JSON 갱신 검토  ({scope}, {date.today().isoformat()})',
        f"  지난 판: {info['old']}   새 판: {info['new']}   대조 JSON: {info['json']}",
        '',
        '하는 일: 두 판 PDF 에서 항목 내용(문단·표)을 JSON 형식으로 새로 만들어 바뀐 칸·문단을 찾고, 지금 JSON 과 대조한다.',
        '이 검토 엑셀과 같은 이름의 .json 파일(반영안)이 함께 만들어진다. JSON 은 사용자 확인 뒤에만 고친다.',
        '',
        '등급 (새 판에서 만든 내용을 같은 PDF 의 다른 글자 뽑기와 글자 단위로 맞춰 본 결과)',
        '  A = 원문 글자와 모두 맞고 표 모양도 지난 판과 같음 → 몇 개만 표본 확인 후 한꺼번에 반영',
        '  B = 원문 글자와는 맞지만 표 모양이 바뀌었거나(행·열 추가 등) 1~3글자 다름 → 하나씩 확인 후 반영',
        '  C = 표를 못 찾았거나 원문과 많이 다름 → 반영하지 않고 보류',
        '',
        "시트 '요약': 한 항목 한 줄. 바뀐 것(C → B → A) 먼저, 같은 것은 아래.",
        f"시트 'JSON 반영 제안': 지금 JSON 과 새 판 내용이 다른 {njs}항목 = 실제로 JSON 에 반영할 후보. 왼쪽 지금 JSON / 오른쪽 새 판에서 만든 내용.",
        f"시트 '바뀐 항목 상세': {OY} → {NY} 에서 바뀐 {nch}항목. 왼쪽 지난 판 / 오른쪽 새 판.",
        "  표시: 주황 = 바뀐 칸·문단(그 안의 빨간 굵은 글자 = 바뀐 글자), 노랑 = 새로 생긴 문단·표, 줄긋기 = 없어진 문단, '… 같은 문단 N개 …' = 줄임.",
        f"  파란 '▶ {NY} 판 ○○쪽 (PDF ○○)' 줄 = 그 아래 표·문단이 있는 쪽 (인쇄 쪽, 괄호는 PDF 파일 쪽).",
        '',
        "참고: 글자 비교는 빈칸 무시. ø/φ 는 JSON 대조에서 무시(기계설비 'ø15' 는 사용자 요청으로 JSON 에서 뺐음).",
        "      JSON 쪽 흠(쪽 머리말·장 제목이 항목 끝에 섞임 등)도 'JSON 반영 제안' 에 나온다.",
    ]
    for i, t in enumerate(guide, 1):
        ws.cell(i, 1, t)
    ws['A1'].font = Font(bold=True, size=13)
    ws.column_dimensions['A'].width = 140

    w = wb.create_sheet('요약')
    w.append(['부문', f'항목({NY})', f'{OY} 번호', f'제목({NY})', f'구분({OY}→{NY})', '등급', '바뀐 칸', '바뀐 문단', '표 모양 바뀜', '등급 이유',
              '지금 JSON 대조', 'JSON 반영 제안', 'JSON 차이', '영향 일위대가 수', '일위대가 코드 예',
              f'{NY} 쪽\n인쇄쪽 (PDF쪽)', f'{OY} 쪽\n인쇄쪽 (PDF쪽)'])
    for x in sorted(rows, key=rank):
        prop = '없음 (JSON = 새 판)' if x['json'] == '같음' else ('보류' if x['grade'] == 'C' else '반영 후보')
        w.append([x['b'], x['ic'], x['oic'] if x['oic'] != x['ic'] else '', x['title'], x['cat'], x['grade'],
                  x['cells'] or None, x['paras'] or None, x['shape'] or None, x['notes'], x['json'], prop, x['jx'],
                  x['n'] or None, x['codes'], PG(x['page'], x['off']), PG(x['opage'], x['ooff'])])
        r = w.max_row
        w.cell(r, 6).fill = GF[x['grade']]
        if not x['same']:
            for c in (1, 2, 4, 5): w.cell(r, c).fill = PatternFill('solid', fgColor='FCE4D6')
        if x['json'] != '같음':
            w.cell(r, 11).fill = NEWF; w.cell(r, 12).fill = NEWF
    for c in w[1]:
        c.font = Font(bold=True); c.fill = HEAD; c.alignment = AL
    for col, wd in zip(range(1, 18), (12, 9, 9, 34, 22, 6, 7, 7, 8, 40, 12, 14, 50, 8, 40, 14, 14)):
        w.column_dimensions[get_column_letter(col)].width = wd
    w.freeze_panes = 'E2'
    w.auto_filter.ref = w.dimensions

    LC = 2

    def put_table(d, r0, c0, t, other, fill_all=None):
        rs = t['rows']
        same_shape = other is not None and len(other['rows']) == len(rs) and all(len(p) == len(q) for p, q in zip(other['rows'], rs))
        for i, row in enumerate(rs):
            for j, v in enumerate(row):
                c = _cell(d, r0 + i, c0 + j, v)
                c.border = BD; c.alignment = AL
                if fill_all is not None:
                    c.fill = fill_all
                elif same_shape and nc(v) != nc(other['rows'][i][j]):
                    c.fill = CHG
                    if v: c.value = rich(v, char_marks(other['rows'][i][j] or '', v)[1])
        nr, ncol = len(rs), max((len(r) for r in rs), default=0)
        for (p, q, n1, n2) in t.get('spans') or []:
            n1, n2 = min(n1, nr - p), min(n2, ncol - q)       # 표 밖으로 나가는 병합은 자르고
            if n1 < 1 or n2 < 1 or (n1 == 1 and n2 == 1):     # 한 칸짜리 병합은 Excel 이 깨진 파일로 봄
                continue
            try:
                d.merge_cells(start_row=r0 + p, start_column=c0 + q, end_row=r0 + p + n1 - 1, end_column=c0 + q + n2 - 1)
            except Exception:
                pass
        return len(rs), same_shape

    def draw(d, items, pairs_of, left_lab, right_lab, head, side_names):
        R = 3
        items = [(x, pairs_of(x)) for x in items]
        # 오른쪽 시작 열 = 왼쪽에서 가장 넓은 표 + 2 (넓은 표가 오른쪽을 덮지 않게)
        wmax = max([len(r) for _, ps in items for o, _ in ps if o is not None and o['type'] == 'table' for r in o['rows']] + [14])
        RC = LC + wmax + 1
        for x, pairs in items:
            _cell(d, R, 1, f"{x['b']} {x['ic']} {x['title']}").font = Font(bold=True, size=12)
            _cell(d, R, RC, head(x)).font = Font(color='C00000', bold=True)
            _cell(d, R, RC - 1).fill = GF[x['grade']]
            R += 1
            _cell(d, R, LC, left_lab(x)).font = Font(bold=True, color='808080')
            _cell(d, R, RC, right_lab).font = Font(bold=True)
            R += 1
            last = [None, None]; offs = (x['ooff'], x['off'])
            pgs = lambda pr: tuple((b or {}).get('_pg') for b in pr)

            def label(pr):
                nonlocal R
                cur, out = pgs(pr), False
                for s, col, nm in ((0, LC, side_names[0]), (1, RC, side_names[1])):
                    if cur[s] is not None and cur[s] != last[s]:
                        _cell(d, R, col, f"▶ {nm} {cur[s] - offs[s]}쪽 (PDF {cur[s]})").font = Font(size=9, color='2F5597', bold=True)
                        last[s] = cur[s]; out = True
                if out: R += 1

            same_p = lambda pr: pr[0] is not None and pr[1] is not None and pr[0]['type'] == 'p' and nc(pr[0]['text']) == nc(pr[1]['text'])
            skip = 0
            for idx, (o, n) in enumerate(pairs):
                if same_p((o, n)):
                    skip += 1
                    if idx + 1 < len(pairs) and same_p(pairs[idx + 1]) and pgs(pairs[idx + 1]) == pgs((o, n)):
                        continue
                    label(pairs[idx - skip + 1])
                    if skip <= 2:
                        for oo, nn in pairs[idx - skip + 1: idx + 1]:
                            _cell(d, R, LC, oo['text']).font = Font(color='808080'); _cell(d, R, RC, nn['text']); R += 1
                    else:
                        for col in (LC, RC):
                            _cell(d, R, col, f'… 같은 문단 {skip}개 …').font = Font(italic=True, color='A0A0A0')
                        R += 1
                    skip = 0
                    continue
                label((o, n))
                if (o or n)['type'] == 'p':
                    both = o is not None and n is not None
                    ma, mb = char_marks(o['text'], n['text']) if both else (set(), set())
                    if o is not None:
                        c = _cell(d, R, LC, rich(o['text'], ma, '808080') if both else o['text'])
                        c.font = Font(color='808080', strike=n is None)
                        if both: c.fill = CHG
                    if n is not None:
                        c = _cell(d, R, RC, rich(n['text'], mb) if both else n['text']); c.fill = CHG if both else NEWF
                    R += 1
                    continue
                hl = hr = 0
                if o is not None:
                    hl, _ = put_table(d, R, LC, o, n, None if n is not None else GONE)
                if n is not None:
                    hr, ss = put_table(d, R, RC, n, o, NEWF if o is None else None)
                    if o is not None and not ss:
                        _cell(d, R, RC - 1, '모양\n바뀜').font = Font(color='C00000', size=8)
                R += max(hl, hr) + 1
            R += 2
        for col in range(1, RC + wmax + 2):
            d.column_dimensions[get_column_letter(col)].width = 2 if col in (1, RC - 1) else 10
        d.freeze_panes = 'A3'

    dj = wb.create_sheet('JSON 반영 제안')
    dj['A1'] = (f'왼쪽 = 지금 JSON / 오른쪽 = {NY} PDF 에서 만든 내용. 주황 = 다른 칸·문단(빨간 굵은 글자 = 다른 글자), '
                '줄긋기 = JSON 에서 빠질 것, 노랑 = 새로 들어갈 것.')
    dj['A1'].font = Font(bold=True)
    draw(dj, sorted([x for x in rows if x['json'] not in ('같음', '')], key=rank),
         lambda x: align((jmap.get((x['b'], x['ic'])) or {'bl': []})['bl'], x['nb']),
         lambda x: f"지금 JSON  (pg = {(jmap.get((x['b'], x['ic'])) or {}).get('pg')}쪽)", f'{NY} PDF 에서 만든 내용',
         lambda x: f"등급 {x['grade']}  |  {x['json']}  |  {NY} 판 {PG(x['page'], x['off'])}  |  {x['jx']}", ('JSON', f'{NY} 판'))
    d = wb.create_sheet('바뀐 항목 상세')
    d['A1'] = f'왼쪽 = {OY} 판 / 오른쪽 = {NY} 판. 주황 = 바뀜(빨간 굵은 글자 = 바뀐 글자), 노랑 = 새로 생김, 줄긋기 = 없어짐, 같은 문단은 줄임.'
    d['A1'].font = Font(bold=True)
    draw(d, sorted([x for x in rows if not x['same']], key=rank), lambda x: x['pairs'],
         lambda x: f'{OY} 판' + (f"  {x['oic']}" if x['oic'] and x['oic'] != x['ic'] else ''), f'{NY} 판',
         lambda x: (f"등급 {x['grade']}  |  {x['cat']}  |  바뀐 칸 {x['cells']}, 바뀐 문단 {x['paras']}, 표 모양 {x['shape']}  |  "
                    f"{NY} 판 {PG(x['page'], x['off'])} · {OY} 판 {PG(x['opage'], x['ooff']) or '없음'}" + (f"  |  일위대가 {x['n']}개" if x['n'] else '')),
         (f'{OY} 판', f'{NY} 판'))
    for s in wb.worksheets:
        s.sheet_view.showZeros = False
    wb.save(path)


def main():
    ap = argparse.ArgumentParser(description='전년도 ↔ 올해 품셈 PDF → JSON 갱신 검토 엑셀 + 반영안 JSON')
    ap.add_argument('--old', required=True, help='전년도 판 PDF')
    ap.add_argument('--new', required=True, help='올해 판 PDF')
    ap.add_argument('--out', required=True, help='검토 엑셀 경로 (.xlsx). 같은 이름 .json 에 반영안')
    ap.add_argument('--json', default=str(pc.DATA), help='대조할 JSON (기본 data/pyojunpumsem.json)')
    ap.add_argument('--ilwi', help="일위대가 엑셀 → 비고에 걸린 품셈 항목만 검토")
    ap.add_argument('--ilwi-by', choices=['old', 'new'], default='old', help='일위대가 비고 번호가 어느 판 번호인지 (보통 old)')
    a = ap.parse_args()
    t0 = time.time()
    rows, jmap, info = review(a)
    out = Path(a.out)
    write_xlsx(out, rows, jmap, info)
    write_json(out.with_suffix('.json'), rows, jmap, info)
    c = Counter(f"{'같음' if x['same'] else '바뀜'}·{x['grade']}" for x in rows)
    print(f"  항목 {len(rows)}: " + ', '.join(f'{k} {v}' for k, v in sorted(c.items())))
    print(f"  JSON 반영 후보 {sum(1 for x in rows if x['json'] not in ('같음', ''))}항목 (등급 C 는 보류)")
    print(f'  검토 엑셀: {out}\n  반영안: {out.with_suffix(".json")}  ({time.time() - t0:.0f}초)')


if __name__ == '__main__':
    sys.exit(main())
