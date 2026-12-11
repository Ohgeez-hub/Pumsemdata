"""해마다 새 표준품셈 PDF 가 나오면: 지난 판 PDF ↔ 새 판 PDF 항목별 비교 + 지금 JSON 대조 → 엑셀 보고서.

    python tools/pdf_compare.py --old 원문/2026_건설공사_표준품셈.pdf --new 원문/2027_건설공사_표준품셈.pdf --out 원문/품셈비교_2026-2027.xlsx
    (--json 을 안 주면 data/pyojunpumsem.json 과 대조)
    --ilwi "…\일위대가 정리_rN.xlsx" 를 주면 맨 앞에 '일위대가 영향' 시트: 일위대가 비고의 품셈 번호(기품·건품·유지·공통…)
    마다 바뀐 내용과 영향받는 일위대가 코드. 일위대가가 새 판 번호를 쓰고 있으면 --ilwi-by new.

필요: pypdf, openpyxl  (pip install pypdf openpyxl). PDF 하나에 30초쯤 걸린다.
PDF 글자는 '원문/_추출/' 에 저장해 두고 다음에는 다시 뽑지 않는다(원문/ 은 GitHub 에 안 올라감).

하는 일
  1) 두 PDF 의 글자를 쪽마다 뽑는다.
  2) 목차 쪽에서 'N-N-N 제목 ···· 쪽' 을 읽어 부문별 항목 순서를 만들고(번호가 1-1-1 로 돌아가면 다음 부문),
     본문에서 그 순서대로 항목 머리를 찾아 항목별 글자로 나눈다.
  3) 같은 부문·같은 번호(또는 번호가 바뀐 같은 제목)끼리 짝지어 숫자 순서와 문장(숫자·빈칸 뺀 글자)을 비교.
     구분: 같음 / 수치 변경 / 문장 변경 / 신설 / 삭제(또는 통합) / 번호 변경 / 같은 번호(제목 바뀜)
  4) 새 판 PDF 항목의 숫자 묶음을 JSON 같은 항목 tx 의 숫자 묶음과 비교(쪽 번호는 뺌).
     '숫자 차이' 는 대개 PDF 글자 뽑기 흔적(숫자 붙음·빠짐)이라 반드시 원문을 보고 판단한다.

보고서 시트: 요약 / 항목별 비교(바뀐 것만) / 기계설비 상세(바뀐 줄) / 전체 항목.
이 도구는 JSON 을 바꾸지 않는다. 고칠 것은 사용자 확인 뒤 tools/fixes/ 스크립트로 고치고 자료갱신.bat.
주의: 표 칸 순서만 바뀌어도 '수치 변경' 으로 잡힐 수 있음 → 상세 시트의 바뀐 줄로 확인.
"""
from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "pyojunpumsem.json"
CACHE = ROOT / "원문" / "_추출"
BU = ['공통부문', '토목부문', '건축부문', '기계설비부문', '유지관리부문']

TOC = re.compile(r'^\s*(\d{1,2}-\d{1,2}-\d{1,2})\s*(.+?)\s*[·.…]{3,}\s*(\d+)\s*$')
HEAD = re.compile(r'^\s*(\d{1,2}-\d{1,2}-\d{1,2})\s*(.+)$')
HDR = [re.compile(p) for p in (r'^\d{1,4}$', r'^\d{1,4}\s*\S*부문$', r'^\S*부문\s*\d{1,4}$',
                                r'^제\s*\d+\s*장\s*\S.*?(\s\d{1,4})?$', r'^목\s*차.*$',
                                r'^\d{1,2}-\d{1,2}\s+[^\d\s].*$')]  # 쪽 머리말, 절 머리
TR = str.maketrans({'･': '·', '∼': '~', '〜': '~', '－': '-', '–': '-', '‘': "'", '’': "'", '㎜': 'mm'})
NUM = re.compile(r'\d+(?:,\d{3})*(?:\.\d+)?')


# ---------------------------------------------------------------- 1) 글자 뽑기
def pages_of(pdf: Path) -> list[str]:
    CACHE.mkdir(parents=True, exist_ok=True)
    st = pdf.stat()
    cf = CACHE / f'{pdf.stem}_{st.st_size}.json'
    if cf.exists():
        return json.loads(cf.read_text(encoding='utf-8'))
    from pypdf import PdfReader
    print(f'  글자 뽑는 중: {pdf.name} …', flush=True)
    pages = [(p.extract_text() or '') for p in PdfReader(str(pdf)).pages]
    cf.write_text(json.dumps(pages, ensure_ascii=False), encoding='utf-8')
    return pages


# ---------------------------------------------------------------- 2) 항목 나누기
def norm(t):
    t = re.sub(r"\(['’‘]?\d{2}.*?(신설|보완|개정|삭제)\)", '', t)
    return re.sub(r'[\s·.…()（）\[\]]', '', t)


def body_start(pages):
    return next(i for i, t in enumerate(pages) if re.search(r'^\s*1-1-1\s*목적\s*$', t, re.M) and '····' not in t)


def page_offset(pages):
    """PDF 쪽 - 인쇄 쪽. 본문 첫 쪽들의 맨 앞 숫자에서 가장 흔한 차이."""
    st, c = body_start(pages), Counter()
    for i in range(st, min(st + 40, len(pages))):
        m = re.match(r'\s*(\d{1,4})\b', pages[i]) or re.search(r'(\d{1,4})\s*$', pages[i].split('\n')[0])
        if m:
            c[i + 1 - int(m.group(1))] += 1
    return c.most_common(1)[0][0] if c else 0


def read_toc(pages):
    toc, bu, prev, last = [], 0, None, 0
    for i, t in enumerate(pages[:body_start(pages)]):
        if '·····' not in t:
            continue
        last = i
        joined, buf = [], ''
        for l in t.split('\n'):           # 두 줄로 나뉜 목차 줄 잇기
            if buf:
                l = buf + ' ' + l.strip(); buf = ''
            if re.match(r'^\s*\d{1,2}-\d{1,2}-\d{1,2}\s', l) and not TOC.match(l):
                buf = l.rstrip(); continue
            joined.append(l)
        for l in joined:
            m = TOC.match(l)
            if not m:
                continue
            code = tuple(int(x) for x in m.group(1).split('-'))
            if prev is not None and code == (1, 1, 1):
                bu += 1
            toc.append((BU[bu] if bu < len(BU) else f'부문{bu}', m.group(1), m.group(2).strip()))
            prev = code
    return toc, last


def split(pages):
    toc, last = read_toc(pages)
    items, cur, idx = [], None, 0
    for pno in range(last + 1, len(pages)):
        for l in pages[pno].split('\n'):
            m = HEAD.match(l)
            hit = False
            if m and idx < len(toc):
                for j in (idx, idx + 1, idx + 2):
                    if j >= len(toc):
                        break
                    b, code, title = toc[j]
                    if m.group(1) == code and norm(m.group(2))[:4] == norm(title)[:4]:
                        for k in range(idx, j):  # 본문에서 못 찾고 건너뛴 항목
                            items.append({'b': toc[k][0], 'ic': toc[k][1], 'it': toc[k][2], 'pdf_page': None, 'text': '', 'missing': True})
                        cur = {'b': b, 'ic': code, 'it': m.group(2).strip(), 'pdf_page': pno + 1, 'lines': []}
                        items.append(cur); idx = j + 1; hit = True
                        break
            if not hit and cur is not None:
                cur['lines'].append(l)
    for k in range(idx, len(toc)):
        items.append({'b': toc[k][0], 'ic': toc[k][1], 'it': toc[k][2], 'pdf_page': None, 'text': '', 'missing': True})
    for it in items:
        if 'lines' in it:
            it['text'] = '\n'.join(it.pop('lines')).strip()
    return toc, items


# ---------------------------------------------------------------- 3) 비교
def lines_of(t):
    out = []
    for l in t.translate(TR).split('\n'):
        l = re.sub(r'\s+', ' ', l).strip()
        if l and not any(h.match(l) for h in HDR):
            out.append(l)
    return out


def nums(ls):
    return [n.replace(',', '') for l in ls for n in NUM.findall(l)]


def words(ls):
    return re.sub(r'[\s\d.,]', '', ''.join(ls))


def norm_title(t):
    t = re.sub(r"\(['\d,\s년]*?(신설|보완|개정)\)", '', t.translate(TR))
    return re.sub(r'[\s·()（）\[\]_,-]', '', t)


def hist(t):
    m = re.search(r"\((['\d,\s년]*?(신설|보완|개정))\)", t.translate(TR))
    return m.group(1) if m else ''


def code_key(c):
    return [int(t) for t in c.split('-')]


def compare(A, B, J, off_new):
    a_by_code = {(x['b'], x['ic']): x for x in A}
    a_by_title = defaultdict(list)
    for x in A:
        a_by_title[(x['b'], norm_title(x['it']))].append(x)
    used, pairs = set(), []
    for y in B:
        nt = norm_title(y['it'])
        x = a_by_code.get((y['b'], y['ic']))
        if x is not None and norm_title(x['it'])[:5] == nt[:5]:
            kind = '같은 번호'
        else:
            cands = [c for c in a_by_title.get((y['b'], nt), []) if id(c) not in used]
            if cands:
                x, kind = cands[0], '번호 변경'
            elif x is not None and norm_title(x['it'])[:2] == nt[:2]:
                kind = '같은 번호(제목 바뀜)'
            else:
                x, kind = None, None
        if x is not None:
            used.add(id(x))
        pairs.append((y, x, kind))
    removed = [x for x in A if id(x) not in used]

    jmap = {}
    for e in J:
        jmap.setdefault((e['b'], e['ic']), e)
    nxt = {}
    for k, y in enumerate(B):
        nxt[(y['b'], y['ic'])] = next((z['pdf_page'] for z in B[k + 1:] if z['pdf_page']), y['pdf_page'])

    def json_check(y):
        e = jmap.get((y['b'], y['ic']))
        if e is None:
            return '없음', ''
        if not y['pdf_page']:
            return '', ''
        pp = y['pdf_page'] - off_new
        noise = {str(p) for p in range(pp - 1, pp + (nxt[(y['b'], y['ic'])] - y['pdf_page']) + 2)} | {str(e.get('cn', '')).strip()}
        pn = Counter(n for n in nums(lines_of(y['text'])) if n not in noise)
        jn = Counter(n.replace(',', '') for n in NUM.findall(e['tx'].translate(TR)) if n.replace(',', '') not in noise)
        miss, extra = pn - jn, jn - pn
        if not miss and not extra:
            return '일치', ''
        return (f'숫자 차이 {sum(miss.values())}/{sum(extra.values())}',
                f"PDF에만: {', '.join(list(miss.elements())[:6])} / JSON에만: {', '.join(list(extra.elements())[:6])}")

    def num_diff(la, lb):
        na, nb = nums(la), nums(lb)
        ch = []
        for op, i1, i2, j1, j2 in difflib.SequenceMatcher(a=na, b=nb, autojunk=False).get_opcodes():
            if op != 'equal':
                ch.append(f"{' '.join(na[i1:i2]) or '(없음)'} → {' '.join(nb[j1:j2]) or '(없음)'}")
        return ch

    report, detail = [], []
    for y, x, kind in pairs:
        lb = lines_of(y['text'])
        jc, jx = json_check(y)
        if x is None:
            report.append([y['b'], y['ic'], y['it'], '', '신설', hist(y['it']), None, '', y['pdf_page'], jc, jx, '']); continue
        la = lines_of(x['text'])
        nd = num_diff(la, lb)
        cat = '수치 변경' if nd else ('문장 변경' if words(la) != words(lb) else '같음')
        if kind != '같은 번호':
            cat = kind + (' · ' + cat if cat != '같음' else '')
        report.append([y['b'], y['ic'], y['it'], (x['ic'] + ' ' + x['it']) if kind != '같은 번호' else x['it'], cat, hist(y['it']),
                       len(nd), ' | '.join(nd[:6]) + (' …' if len(nd) > 6 else ''), y['pdf_page'], jc, jx, x['ic']])
        if cat != '같음':
            for d in difflib.ndiff(la, lb):
                if d[:2] in ('- ', '+ '):
                    detail.append([y['b'], y['ic'], y['it'], '지난 판' if d[0] == '-' else '새 판', d[2:]])
    for x in removed:
        report.append([x['b'], '', '', x['ic'] + ' ' + x['it'], '삭제(또는 통합)', '', None, '', None, '', '', x['ic']])
    order = {b: i for i, b in enumerate(BU)}
    report.sort(key=lambda r: (order.get(r[0], 9), code_key(r[1] or r[3].split()[0])))
    return report, detail


# ---------------------------------------------------------------- 일위대가 연결
PREFIX = {'기품': '기계설비부문', '기계': '기계설비부문', '건품': '건축부문', '건축': '건축부문',
          '유지': '유지관리부문', '유품': '유지관리부문', '공통': '공통부문', '공품': '공통부문', '토품': '토목부문', '토목': '토목부문'}


def read_ilwi(path):
    """일위대가 엑셀(도화 양식) '일위대가' 시트: 머리 행(A=HPM 코드, C=호표)의 비고(P)에서 품셈 번호 모으기.
    → {(부문, 항목번호): [(코드, 명칭, 규격), ...]}"""
    import openpyxl
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    ws = wb['일위대가']
    use, seen, unknown = defaultdict(list), set(), set()
    for row in ws.iter_rows(values_only=True):
        if len(row) < 16: continue
        a, c, d, e, p = row[0], row[2], row[3], row[4], row[15]
        if not (isinstance(a, str) and a.startswith('HPM') and c) or a in seen:
            continue
        seen.add(a)
        for k, ic in re.findall(r'([가-힣]+)\s*(\d{1,2}-\d{1,2}-\d{1,2})', str(p or '')):
            b = PREFIX.get(k)
            if b: use[(b, ic)].append((a, d or '', e or ''))
            else: unknown.add(k)
    wb.close()
    return use, len(seen), unknown


def ilwi_sheet(wb, report, detail, use, by):
    """by='old': 일위대가가 지난 판 번호를 씀(해마다 쓰는 경우) / 'new': 새 판 번호를 씀"""
    from openpyxl.styles import Font, PatternFill
    idx = {}
    for r in report:
        key = (r[0], r[11] if by == 'old' else r[1])
        if key[1]: idx[key] = r
    ws = wb.create_sheet('일위대가 영향', 0)
    ws.append(['부문', '일위대가 품셈 번호', '새 판 번호', '제목(새 판)', '구분', '수치 변경 (지난 판 → 새 판)', '개정연혁(새 판)',
               '새 판 PDF 쪽', '영향 일위대가 수', '일위대가 코드', '명칭·규격 예'])
    order = {b: i for i, b in enumerate(BU)}
    rows = []
    for (b, ic), lst in use.items():
        r = idx.get((b, ic))
        cat = r[4] if r else '새 판에 없음(삭제·번호 변경 확인)'
        codes = ', '.join(x[0] for x in lst[:8]) + (f' 외 {len(lst) - 8}' if len(lst) > 8 else '')
        names = ' / '.join(sorted({f'{x[1]} {x[2]}'.strip() for x in lst})[:4])
        rows.append([b, ic, r[1] if r else '', r[2] if r else '', cat, r[7] if r else '', r[5] if r else '',
                     r[8] if r else None, len(lst), codes, names])
    rank = lambda c: 0 if ('없음' in c or '삭제' in c) else 1 if '수치' in c else 2 if ('번호' in c or '제목' in c or '신설' in c) else 3 if '문장' in c else 4
    rows.sort(key=lambda x: (rank(x[4]), order.get(x[0], 9), code_key(x[1])))
    red = PatternFill('solid', fgColor='FCE4D6'); yel = PatternFill('solid', fgColor='FFF2CC')
    for x in rows:
        ws.append(x)
        if rank(x[4]) <= 2:
            for c in ws[ws.max_row]: c.fill = red if rank(x[4]) <= 1 else yel
    for col, wd in zip('ABCDEFGHIJK', (12, 10, 9, 34, 18, 60, 22, 8, 8, 50, 50)):
        ws.column_dimensions[col].width = wd
    used_new = {(x[0], x[2]) for x in rows if x[2]}
    w = wb.create_sheet('일위대가 항목 상세', 1)
    w.append(['부문', '항목', '제목(새 판)', '판', '바뀐 줄'])
    for d in detail:
        if (d[0], d[1]) in used_new:
            w.append(d)
    w.column_dimensions['C'].width = 30; w.column_dimensions['E'].width = 110
    return Counter(x[4] if rank(x[4]) != 4 else '같음' for x in rows), sum(x[8] for x in rows if rank(x[4]) <= 2)


# ---------------------------------------------------------------- 4) 엑셀
def write_xlsx(out, report, detail, info, use=None, by='old'):
    import openpyxl
    from openpyxl.styles import Font, PatternFill
    wb = openpyxl.Workbook()
    ws = wb.active; ws.title = '요약'
    cats = ['같음', '수치 변경', '문장 변경', '신설', '삭제(또는 통합)']
    ws.append(['부문', '항목 수(새 판)'] + cats + ['번호·제목 바뀜', 'JSON 숫자 차이(바뀐 항목 중)'])
    for b in BU:
        rs = [r for r in report if r[0] == b]
        c = Counter()
        for r in rs:
            for k in cats:
                if r[4] == k or (k in ('수치 변경', '문장 변경') and r[4].endswith(k)):
                    c[k] += 1
            if '번호 변경' in r[4] or '제목 바뀜' in r[4]:
                c['번호'] += 1
        jd = sum(1 for r in rs if r[4] != '같음' and (r[9] or '').startswith('숫자'))
        ws.append([b, sum(1 for r in rs if r[1])] + [c[k] for k in cats] + [c['번호'], jd])
    ws.append([])
    for k, v in info:
        ws.append([k, v])
    ws.append(['비교 방법: 목차 기준으로 항목을 나눠 숫자 순서와 글자(숫자·빈칸 제외)를 비교. 쪽 머리말은 뺌. '
               '표 칸 순서가 달라지면 수치 변경으로 잡힐 수 있음 → 상세 시트에서 확인. JSON 숫자 차이는 대개 PDF 글자 뽑기 흔적.'])
    head = ['부문', '항목', '제목(새 판)', '지난 판 (번호·제목 다를 때)', '구분', '개정연혁(새 판)', '수치 변경 수',
            '수치 변경 (지난 판 → 새 판)', '새 판 PDF 쪽', 'JSON 대조', 'JSON 차이 예', '지난 판 번호']
    ilwi = None
    if use:
        ilwi = ilwi_sheet(wb, report, detail, use, by)
        ws.append([]); ws.append(['일위대가 영향', ', '.join(f'{k} {v}' for k, v in ilwi[0].items()),
                                  f'확인할 일위대가(수치·번호 변경·삭제 항목에 걸린 것) {ilwi[1]}개'])
    w2 = wb.create_sheet('항목별 비교'); w2.append(head)
    for r in report:
        if r[4] != '같음':
            w2.append(r)
    w3 = wb.create_sheet('기계설비 상세'); w3.append(['부문', '항목', '제목(새 판)', '판', '바뀐 줄'])
    for d in detail:
        if d[0] == '기계설비부문':
            w3.append(d)
    w4 = wb.create_sheet('전체 항목'); w4.append(head)
    for r in report:
        w4.append(r)
    for w in wb.worksheets:
        for c in w[1]:
            c.font = Font(bold=True); c.fill = PatternFill('solid', fgColor='DDEBF7')
        w.freeze_panes = 'A2'
        if w.title in ('일위대가 영향', '일위대가 항목 상세'):
            continue
        for col, wd in zip('ABCDEFGHIJKL', (12, 9, 36, 30, 16, 22, 8, 60, 9, 14, 40, 9)):
            w.column_dimensions[col].width = wd
    w3.column_dimensions['D'].width = 7; w3.column_dimensions['E'].width = 110
    wb.save(out)
    return [list(r) for r in ws.iter_rows(min_row=1, max_row=6, values_only=True)], ilwi


def main():
    ap = argparse.ArgumentParser(description='지난 판 ↔ 새 판 품셈 PDF 비교 + JSON 대조')
    ap.add_argument('--old', required=True, help='지난 판 PDF')
    ap.add_argument('--new', required=True, help='새 판 PDF')
    ap.add_argument('--json', default=str(DATA), help='대조할 JSON (기본 data/pyojunpumsem.json)')
    ap.add_argument('--out', required=True, help='보고서 엑셀 경로')
    ap.add_argument('--ilwi', help="일위대가 엑셀(도화 양식, '일위대가' 시트 비고의 품셈 번호) → '일위대가 영향' 시트")
    ap.add_argument('--ilwi-by', choices=['old', 'new'], default='old',
                    help='일위대가 비고 번호가 어느 판 번호인지 (보통 old = 지금 쓰는 판)')
    a = ap.parse_args()
    use = None
    if a.ilwi:
        use, n, unk = read_ilwi(a.ilwi)
        print(f'  일위대가 {n}개, 품셈 항목 {len(use)}개' + (f' (모르는 접두어: {sorted(unk)})' if unk else ''))
    PA, PB = pages_of(Path(a.old)), pages_of(Path(a.new))
    _, A = split(PA)
    _, B = split(PB)
    J = json.loads(Path(a.json).read_text(encoding='utf-8'))
    off = page_offset(PB)
    miss = [(i['b'], i['ic'], i['it']) for i in A + B if i.get('missing')]
    if miss:
        print('  본문에서 못 찾은 목차 항목:', miss[:20])
    jk, bk = Counter((e['b'], e['ic']) for e in J), Counter((e['b'], e['ic']) for e in B)
    info = [('지난 판 PDF', f'{Path(a.old).name} — {len(PA)}쪽, 항목 {len(A)}'),
            ('새 판 PDF', f'{Path(a.new).name} — {len(PB)}쪽, 항목 {len(B)}, PDF 쪽 = 인쇄 쪽 + {off}'),
            ('JSON', f'{Path(a.json).name} — 항목 {len(J)}'),
            ('JSON 에만 있는 항목', ', '.join(f'{b} {c}' for b, c in (jk - bk)) or '없음'),
            ('새 판 PDF 에만 있는 항목(JSON 에 없음)', ', '.join(f'{b} {c}' for b, c in (bk - jk)) or '없음')]
    report, detail = compare(A, B, J, off)
    summ, ilwi = write_xlsx(a.out, report, detail, info, use, a.ilwi_by)
    for r in summ:
        print(' ', r)
    if ilwi:
        print('  일위대가 영향:', dict(ilwi[0]), f'/ 확인할 일위대가 {ilwi[1]}개')
    for k, v in info:
        print(f'  {k}: {v}')
    print('  보고서:', a.out)


if __name__ == '__main__':
    sys.exit(main())
