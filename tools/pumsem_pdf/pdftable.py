"""쪽의 칸 테두리(클립 사각형) + 글자 위치 → 표(rows, spans).
HWP 에서 만든 PDF 는 표의 칸마다 클립 사각형이 있어 병합 칸 크기를 그대로 알 수 있다.
칸 안에 줄이 여럿이면(숫자 열 등) 줄 위치로 행을 나눈다.
"""
import re
from .pdfgeo import page_geo

TOL = 1.5


def cluster(vals, tol=TOL):
    out = []
    for v in sorted(vals):
        if out and v - out[-1][-1] <= tol:
            out[-1].append(v)
        else:
            out.append([v])
    return [sum(c) / len(c) for c in out]


def touch(a, b):
    ox = min(a[2], b[2]) - max(a[0], b[0])
    oy = min(a[3], b[3]) - max(a[1], b[1])
    return (ox > 1 and (abs(a[1] - b[3]) <= TOL or abs(a[3] - b[1]) <= TOL)) or \
           (oy > 1 and (abs(a[0] - b[2]) <= TOL or abs(a[2] - b[0]) <= TOL))


def cell_rects(clips, W, H):
    rs = []
    seen = set()
    for c in clips:
        w, h = c[2] - c[0], c[3] - c[1]
        if w < 4 or h < 4 or w > W - 40 or h > H - 100 or c[1] < 72:
            continue
        k = tuple(round(v * 2) for v in c)
        if k in seen: continue
        seen.add(k); rs.append(c)
    # 다른 칸 둘 이상을 품은 사각형(표 전체 클립 등) 빼기
    def inside(a, b):
        return a is not b and a[0] >= b[0] - TOL and a[1] >= b[1] - TOL and a[2] <= b[2] + TOL and a[3] <= b[3] + TOL
    rs = [b for b in rs if sum(1 for a in rs if inside(a, b)) < 2]
    return rs


def group(rs):
    n = len(rs); par = list(range(n))
    def fd(i):
        while par[i] != i: par[i] = par[par[i]]; i = par[i]
        return i
    for i in range(n):
        for j in range(i + 1, n):
            if touch(rs[i], rs[j]): par[fd(i)] = fd(j)
    g = {}
    for i in range(n): g.setdefault(fd(i), []).append(rs[i])
    return [v for v in g.values() if len(v) >= 2]


def text_lines(frags):
    lines = []
    for f in sorted(frags, key=lambda f: (-f[1], f[0])):
        for L in lines:
            if abs(L['y'] - f[1]) <= 2.5:
                L['f'].append(f); break
        else:
            lines.append({'y': f[1], 'f': [f]})
    out = []
    for L in sorted(lines, key=lambda L: -L['y']):
        fs = sorted(L['f'], key=lambda f: f[0])
        t = re.sub(r'\s+', ' ', ''.join(f[2] for f in fs)).strip()
        if t: out.append((L['y'], fs[0][0], t))
    return out


def assign(rects, texts):
    T = {i: [] for i in range(len(rects))}
    for t in texts:
        x, y = t[0] + 2, t[1] + 2
        best = None
        for i, R in enumerate(rects):
            if R[0] - 1 <= x <= R[2] and R[1] - 1 <= y <= R[3] + 1:
                if best is None or (R[2] - R[0]) * (R[3] - R[1]) < (rects[best][2] - rects[best][0]) * (rects[best][3] - rects[best][1]):
                    best = i
        if best is not None: T[best].append(t)
    return T


def hline_at(segs, y, x0, x1):
    tot = 0
    for s in segs:
        if s[0] == 'h' and abs(s[1] - y) <= TOL:
            lo, hi = max(x0, s[2]), min(x1, s[3])
            if hi > lo: tot += hi - lo
    return tot >= (x1 - x0) * 0.6


def soften(rects, segs):
    """보이는 선 없이 위아래로 붙은 '여러 행 높이' 칸은 한 칸(줄바꿈)으로 본다.
    예: 1-1-2 '배 관 공' / '보 통 인 부' 칸 → '배 관 공\\n보 통 인 부' (JSON 관례)."""
    rects = list(rects)
    rowh = min(r[3] - r[1] for r in rects)
    tall = lambda r: (r[3] - r[1]) > rowh * 1.6
    changed = True
    merged = set()
    while changed:
        changed = False
        for i, a in enumerate(rects):
            if not tall(a): continue
            for j, b in enumerate(rects):
                if i != j and tall(b) and abs(a[1] - b[3]) <= TOL and abs(a[0] - b[0]) <= TOL and abs(a[2] - b[2]) <= TOL \
                        and not hline_at(segs, a[1], a[0], a[2]):
                    rects[i] = (a[0], b[1], a[2], a[3]); del rects[j]; changed = True
                    merged.add(rects[i]); break
            if changed: break
    return rects, merged


def build(rects, texts, segs):
    rects, merged = soften(rects, segs)
    xs = cluster([r[0] for r in rects] + [r[2] for r in rects])
    ys = sorted(cluster([r[1] for r in rects] + [r[3] for r in rects]), reverse=True)
    ix = lambda v: min(range(len(xs)), key=lambda i: abs(xs[i] - v))
    iy = lambda v: min(range(len(ys)), key=lambda i: abs(ys[i] - v))
    nr, nc = len(ys) - 1, len(xs) - 1
    cells = []
    for r in rects:
        c0, c1, r0, r1 = ix(r[0]), ix(r[2]) - 1, iy(r[3]), iy(r[1]) - 1
        if c1 < c0 or r1 < r0: continue
        cells.append({'rect': r, 'pos': (r0, c0, r1, c1), 't': []})
    for t in texts:
        x, y = t[0] + 2, t[1] + 2
        best = None
        for c in cells:
            R = c['rect']
            if R[0] - 1 <= x <= R[2] and R[1] - 1 <= y <= R[3] + 1:
                if best is None or (R[2] - R[0]) * (R[3] - R[1]) < (best['rect'][2] - best['rect'][0]) * (best['rect'][3] - best['rect'][1]):
                    best = c
        if best: best['t'].append(t)
    for c in cells:
        c['L'] = text_lines(c['t'])
    # 격자 행마다 세부 행
    sub = []
    for r in range(nr):
        own = [c for c in cells if c['pos'][0] == r and c['pos'][2] == r]
        k = max((len(c['L']) for c in own), default=0)
        drv = [c for c in own if len(c['L']) == k]
        if k >= 2 and len(drv) >= 2:
            sub.append([sum(c['L'][i][0] for c in drv) / len(drv) for i in range(k)])
        else:
            sub.append([None])
    base = [0]
    for r in range(1, nr): base.append(base[-1] + len(sub[r - 1]))
    total = base[-1] + len(sub[-1]) if nr else 0
    grid = [[''] * nc for _ in range(total)]
    spans = []
    for c in cells:
        r0, c0, r1, c1 = c['pos']; L = c['L']
        R0, R1 = base[r0], base[r1] + len(sub[r1]) - 1
        if r0 == r1 and sub[r0][0] is not None and L:
            rys = sub[r0]
            near = [min(range(len(rys)), key=lambda j: abs(rys[j] - l[0])) for l in L]
            aligned = len(L) == len(rys) or (c['rect'] not in merged and len(set(near)) == len(L)
                                              and all(abs(rys[n] - l[0]) <= 2.5 for n, l in zip(near, L)))
            if aligned:
                for n, l in zip(near if len(L) != len(rys) else range(len(L)), L):
                    grid[R0 + n][c0] = l[2]
                    if c1 > c0: spans.append([R0 + n, c0, 1, c1 - c0 + 1])
                continue
        grid[R0][c0] = '\n'.join(l[2] for l in L)
        if R1 > R0 or c1 > c0:
            spans.append([R0, c0, R1 - R0 + 1, c1 - c0 + 1])
    return {'rows': grid, 'spans': sorted(spans), 'top': ys[0], 'bot': ys[-1], 'x0': xs[0], 'x1': xs[-1]}


def page_tables(page):
    texts, segs, clips = page_geo(page)
    W, H = float(page.mediabox.width), float(page.mediabox.height)
    out = []
    for g in group(cell_rects(clips, W, H)):
        t = build(g, texts, segs)
        if t['rows'] and len(t['rows'][0]) >= 1:
            out.append(t)
    out.sort(key=lambda t: -t['top'])
    return out, texts


if __name__ == '__main__':
    import sys
    from pypdf import PdfReader
    r = PdfReader(sys.argv[1])
    for pno in sys.argv[2:]:
        for t in page_tables(r.pages[int(pno) - 1])[0]:
            print('--- 쪽', pno, 'y', round(t['top']), round(t['bot']), 'spans', t['spans'])
            for row in t['rows']: print('   ', row)
