"""항목 구간(목차로 나눈 항목) → JSON 형식 블록(bl) 만들기 + PDF 원문 글자와 스스로 점검.

JSON 관례: PDF 한 줄 = 문단 하나, 표 = rows/spans(값은 병합 칸 왼쪽 위에만), 표 안 '비 고' 행부터는 문단.
PT = {PDF 쪽: (표 목록, 글자 조각 목록)}  (pdftable.page_tables 결과)
블록의 '_pg'(PDF 쪽)는 검토용 — JSON 에 넣을 때 뺀다(strip_meta).
"""
import re
from collections import Counter

from .pdftable import text_lines

NOISE = [re.compile(p) for p in (r'^→$', r'^\d{1,4}\s*\S*부문$', r'^\S*부문\s*\d{1,4}$', r'^제\s*\d+\s*장\s*\S.*$',
                                 r'^\d{1,4}\s*제\s*\d+\s*장.*$', r'^\d{1,2}-\d{1,2}\s+[^\d\s].*$', r'^\d{1,4}$')]
TRN = str.maketrans({'･': '·', '∼': '~', '〜': '~', '－': '-', '–': '-', '‘': "'", '’': "'", '“': '"', '”': '"'})


def is_noise(t):
    """쪽 머리말·꼬리말, 장·절 머리, 이어짐 화살표"""
    t = re.sub(r'\s+', ' ', t).strip()
    return not t or any(p.match(t) for p in NOISE)


def is_noise_p(t):
    return is_noise(t) or bool(re.match(r'^\d{1,4}\s*제\s*\d+\s*장', t))


def ncell(c):
    return re.sub(r'\s', '', c or '')


def head_y(PT, p, ic):
    for y, x, t in text_lines(PT[p][1]):
        if x < 130 and re.match(re.escape(ic) + r'(?![\d-])', t):
            return y
    return None


def split_table(t, orphans=()):
    """빈 행 빼기, 표 안 '비 고' 행부터는 문단으로. 칸 테두리 밖 글(orphans)은 표 바로 뒤 문단으로.
    반환: [('table', rows, spans) | ('p', text)]"""
    rows, spans = t['rows'], t['spans']
    keepi = [i for i, r in enumerate(rows) if any(ncell(c) for c in r) or any(s[0] == i for s in spans)]
    if len(keepi) < len(rows):
        mp = {i: k for k, i in enumerate(keepi)}
        rows = [rows[i] for i in keepi]
        spans = [[mp[s[0]], s[1], max(1, sum(1 for i in keepi if s[0] <= i < s[0] + s[2])), s[3]] for s in spans if s[0] in mp]
    cut = next((i for i, r in enumerate(rows) if i > 0 and r and ncell(r[0]) == '비고'), None)
    out = []
    keep = rows if cut is None else rows[:cut]
    if keep:
        out.append(('table', [list(r) for r in keep], [s for s in spans if s[0] < len(keep)]))
    out += [('p', o) for o in orphans]
    if cut is not None:
        for r in rows[cut:]:
            for c in r:
                for l in c.split('\n'):
                    if l.strip():
                        out.append(('p', l.strip()))
    return out


def gen_item(PT, seq, k):
    """seq = 본문에서 찾은 항목 목록(pdf_compare.split 결과 중 pdf_page 있는 것). → (bl, 오류)"""
    it = seq[k]; nx = seq[k + 1] if k + 1 < len(seq) else None
    p0 = it['pdf_page']; p1 = nx['pdf_page'] if nx else p0
    y0 = head_y(PT, p0, it['ic'])
    y1 = head_y(PT, p1, nx['ic']) if nx else None
    if y0 is None:
        return None, '항목 머리를 PDF 에서 못 찾음'
    ev = []   # (쪽, -y, 종류, 내용)
    for p in range(p0, p1 + 1):
        tabs, texts = PT[p]
        lo = y1 if (nx and p == p1 and y1 is not None) else -1
        hi = y0 - 1 if p == p0 else 99999
        if nx and p == p1 and y1 is None and p1 != p0:
            continue
        orph = {}
        for t in tabs:
            if lo < t['top'] <= hi + 1:
                orph[id(t)] = []
                ev.append((p, -t['top'], 't', (t, orph[id(t)])))
        inb = lambda t, x, y: t['bot'] - 1 <= y + 2 <= t['top'] + 1 and t['x0'] - 2 <= x + 2 <= t['x1'] + 2
        free, of = [], {}
        for f in texts:
            host = min((t for t in tabs if inb(t, f[0], f[1])), key=lambda t: (t['top'] - t['bot']) * (t['x1'] - t['x0']), default=None)
            if host is None:
                free.append(f)
            elif id(host) in orph:
                body = host.setdefault('_body', ncell(''.join(c for r in host['rows'] for c in r)))
                of.setdefault(id(host), []).append((f, len(ncell(f[2])) >= 2 and ncell(f[2]) not in body))
        for hid, fl in of.items():     # 칸 테두리 밖 글 (예: 1-1-3 비고 문장): 그런 조각이 있는 줄 전체
            ys = [f[1] for f, bad in fl if bad]
            fs = [f for f, bad in fl if any(abs(f[1] - y) <= 2.5 for y in ys)]
            orph[hid] += [s for y, x, s in text_lines(fs) if not is_noise(s)]
        for y, x, s in text_lines(free):
            if not (lo < y < hi) or y < 70 or is_noise(s):
                continue
            ev.append((p, -y, 'p', s))
    ev.sort(key=lambda e: (e[0], e[1]))
    bl = []
    for p, _, kind, x in ev:
        if kind == 'p':
            bl.append({'type': 'p', 'text': x, '_pg': p})
        else:
            for part in split_table(*x):
                if part[0] == 'p':
                    bl.append({'type': 'p', 'text': part[1], '_pg': p})
                else:
                    b = {'type': 'table', 'rows': part[1], '_pg': p}
                    if part[2]:
                        b['spans'] = part[2]
                    bl.append(b)
    return bl, ''


def strip_meta(bl):
    return [{k: v for k, v in b.items() if not k.startswith('_')} for b in bl]


def bl_text(bl, sep=' '):
    parts = []
    for b in bl:
        if b['type'] == 'p':
            parts.append(b['text'])
        else:
            parts += [c for r in b['rows'] for c in r if c]
    return sep.join(parts)


def chars(s):
    return Counter(re.sub(r'\s', '', s.translate(TRN)))


def cdiff(a, b):
    """a 에만, b 에만 있는 글자 → (숫자 수, 그 밖 수, a 에만, b 에만)"""
    m, e = a - b, b - a
    dg = sum(v for c, v in (m + e).items() if c.isdigit())
    return dg, sum((m + e).values()) - dg, ''.join(sorted(m.elements()))[:40], ''.join(sorted(e.elements()))[:40]


def pdf_ref_text(item, pages=()):
    """pypdf 글자(다른 방법으로 뽑은 원문)에서 머리말·꼬리말 빼기. 숫자만 있는 줄은 쪽 번호(pages)만 뺀다."""
    pn = {str(p) for p in pages}
    keep = []
    for l in item['text'].split('\n'):
        s = l.strip()
        if re.fullmatch(r'\d{1,4}', s):
            if s not in pn:
                keep.append(s)
        elif not is_noise(s):
            keep.append(s)
    return '\n'.join(keep)


def self_check(seq, k, bl, off):
    """만든 내용 ↔ 같은 PDF 를 다른 방법(pypdf 글자 뽑기)으로 읽은 원문, 글자 비교."""
    it = seq[k]
    nxp = seq[k + 1]['pdf_page'] if k + 1 < len(seq) else it['pdf_page']
    return cdiff(chars(bl_text(bl)), chars(pdf_ref_text(it, range(it['pdf_page'] - off - 1, nxp - off + 2))))


def mk_tx(bl, sep='\n'):
    """JSON tx: 문단 그대로, 표는 행마다 빈칸 뺀 셀을 공백으로 → sep 로 연결 (tools/fixes 와 같은 방식)"""
    out = []
    for b in bl:
        if b['type'] == 'p':
            out.append(b['text'])
        else:
            for r in b['rows']:
                s = ' '.join(c for c in r if c.strip())
                if s:
                    out.append(s)
    return sep.join(out)


def tx_sep(e):
    for sep in ('\n', ' '):
        if e['tx'] == mk_tx(e['bl'], sep):
            return sep
    return '\n'
