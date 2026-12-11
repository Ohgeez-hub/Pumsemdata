"""지난 판 블록 ↔ 새 판 블록 짝짓기 (글이 비슷한 것끼리, 순서 유지).
같은 문단은 그대로 짝, 나머지 구간은 비슷한 정도(0~1) 합이 가장 큰 짝을 순서를 지키며 고른다.
비슷한 정도가 MIN 미만이면 짝짓지 않는다 → 왼쪽 '없어짐', 오른쪽 '새로 생김'.
"""
import difflib, re

MIN = 0.5


def nc(s):
    return re.sub(r'\s', '', s or '')


def sig(b):
    return ('T', len(b['rows'][0]) if b['rows'] else 0) if b['type'] == 'table' else ('P', nc(b['text']))


def sim(a, b):
    if a['type'] != b['type']:
        return 0.0
    if a['type'] == 'table':
        return 0.9 if a['rows'] and b['rows'] and len(a['rows'][0]) == len(b['rows'][0]) else 0.6
    x, y = nc(a['text']), nc(b['text'])
    if not x or not y:
        return 0.0
    return difflib.SequenceMatcher(a=x, b=y, autojunk=False).ratio()


def match(o, n):
    """순서 지키는 최대 유사도 짝 (DP)."""
    I, J = len(o), len(n)
    S = [[sim(o[i], n[j]) for j in range(J)] for i in range(I)]
    D = [[0.0] * (J + 1) for _ in range(I + 1)]
    for i in range(I - 1, -1, -1):
        for j in range(J - 1, -1, -1):
            best = max(D[i + 1][j], D[i][j + 1])
            if S[i][j] >= MIN:
                best = max(best, S[i][j] + D[i + 1][j + 1])
            D[i][j] = best
    out, i, j = [], 0, 0
    while i < I and j < J:
        if S[i][j] >= MIN and abs(D[i][j] - (S[i][j] + D[i + 1][j + 1])) < 1e-9:
            out.append((o[i], n[j])); i += 1; j += 1
        elif D[i][j] == D[i + 1][j]:
            out.append((o[i], None)); i += 1
        else:
            out.append((None, n[j])); j += 1
    out += [(x, None) for x in o[i:]] + [(None, y) for y in n[j:]]
    return out


def align(ob, nb):
    out = []
    sm = difflib.SequenceMatcher(a=[sig(b) for b in ob], b=[sig(b) for b in nb], autojunk=False)
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == 'equal':
            out += list(zip(ob[i1:i2], nb[j1:j2]))
        else:
            out += match(ob[i1:i2], nb[j1:j2])
    return out


def char_marks(a, b):
    """글자 단위 차이 → (a 에서 바뀐 글자 위치 집합, b 에서 바뀐 글자 위치 집합). 빈칸 차이는 무시."""
    ia = [k for k, ch in enumerate(a) if not ch.isspace()]
    ib = [k for k, ch in enumerate(b) if not ch.isspace()]
    sa, sb = ''.join(a[k] for k in ia), ''.join(b[k] for k in ib)
    ma, mb = set(), set()
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(a=sa, b=sb, autojunk=False).get_opcodes():
        if op != 'equal':
            ma.update(ia[i1:i2]); mb.update(ib[j1:j2])
    return ma, mb
