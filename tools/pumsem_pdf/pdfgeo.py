"""pypdf 로 쪽마다 글자 조각(위치)과 가로·세로 선분 뽑기."""
from pypdf import PdfReader


def mul(m, n):
    a, b, c, d, e, f = m; A, B, C, D, E, F = n
    return [a*A + b*C, a*B + b*D, c*A + d*C, c*B + d*D, e*A + f*C + E, e*B + f*D + F]


def tp(cm, x, y):
    a, b, c, d, e, f = cm
    return x*a + y*c + e, x*b + y*d + f


def page_geo(page):
    texts, segs, clips = [], [], []
    clipflag = [False]
    path, start, cur = [], None, None

    def vt(text, cm, tm, fd, fs):
        if text and text.strip():
            m = mul(tm, cm)
            texts.append((m[4], m[5], text, abs(m[3]) * (fs or 1) if fs else abs(m[3])))

    def vo(op, args, cm, tm):
        nonlocal path, start, cur
        try:
            if op == b'm':
                cur = start = tp(cm, float(args[0]), float(args[1]))
            elif op == b'l':
                p = tp(cm, float(args[0]), float(args[1]))
                if cur is not None: path.append((cur, p))
                cur = p
            elif op == b'h':
                if cur is not None and start is not None: path.append((cur, start))
                cur = start
            elif op == b're':
                x, y, w, h = (float(v) for v in args)
                pts = [tp(cm, x, y), tp(cm, x+w, y), tp(cm, x+w, y+h), tp(cm, x, y+h)]
                for i in range(4): path.append((pts[i], pts[(i+1) % 4]))
            elif op in (b'S', b's', b'f', b'F', b'f*', b'B', b'B*', b'b', b'b*'):
                fill = op in (b'f', b'F', b'f*')
                if fill:
                    # 얇게 채운 사각형 = 선
                    xs = [p[0] for s in path for p in s]; ys = [p[1] for s in path for p in s]
                    if xs:
                        w, h = max(xs) - min(xs), max(ys) - min(ys)
                        if h < 2.5 and w > 3:
                            segs.append(('h', (min(ys)+max(ys))/2, min(xs), max(xs)))
                        elif w < 2.5 and h > 3:
                            segs.append(('v', (min(xs)+max(xs))/2, min(ys), max(ys)))
                else:
                    for (x1, y1), (x2, y2) in path:
                        if abs(y1 - y2) < 0.6 and abs(x1 - x2) > 2:
                            segs.append(('h', (y1+y2)/2, min(x1, x2), max(x1, x2)))
                        elif abs(x1 - x2) < 0.6 and abs(y1 - y2) > 2:
                            segs.append(('v', (x1+x2)/2, min(y1, y2), max(y1, y2)))
                path, start, cur = [], None, None
            elif op in (b'W', b'W*'):
                clipflag[0] = True
            elif op == b'n':
                if clipflag[0] and path:
                    xs = [p[0] for s in path for p in s]; ys = [p[1] for s in path for p in s]
                    if all(abs(x1 - x2) < 0.6 or abs(y1 - y2) < 0.6 for (x1, y1), (x2, y2) in path):
                        clips.append((min(xs), min(ys), max(xs), max(ys)))
                clipflag[0] = False
                path, start, cur = [], None, None
        except Exception:
            pass

    page.extract_text(visitor_text=vt, visitor_operand_before=vo)
    return texts, segs, clips


if __name__ == '__main__':
    import sys
    r = PdfReader(sys.argv[1])
    t, s = page_geo(r.pages[int(sys.argv[2]) - 1])
    W = float(r.pages[0].mediabox.width)
    for x in sorted(s, key=lambda z: (z[0], -z[1])):
        if not (x[0] == 'h' and x[3] - x[2] > W - 20) and not (x[0] == 'v' and x[3]-x[2] > 800):
            print(x[0], round(x[1], 1), round(x[2], 1), round(x[3], 1))
