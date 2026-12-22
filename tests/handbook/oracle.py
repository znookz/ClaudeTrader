"""ตัวตรวจอิสระ: เขียนกฎ 12.2–12.9 ใหม่แบบไล่ตามนิยามบน array (ไม่ใช้ detectors/engine) เพื่อเทียบสัญญาณกับบอท

    python -m tests.handbook.oracle        เทียบบนข้อมูลจริงที่ดึงไว้
สัญญาณ = (เวลาปิดแท่งยืนยัน, setup, ฝั่ง, ระดับอ้างอิง SL, TP ก่อน G3) ไม่รวม P3/G4/G8"""
import sys
from collections import defaultdict

import numpy as np

N, TOL, WAIT, RMIN, LOOK, BODY = 2, 0.5, 12, 12, 48, 0.5


def swings(h):
    """index ของ Swing High ทั้งหมด (D1)"""
    return [j for j in range(N, len(h) - N) if all(h[j] > h[j + k] for k in range(-N, N + 1) if k)]


class TF:
    def __init__(self, a, sec, sign):
        self.t, self.sec = a[:, 0].astype(np.int64), sec
        o, h, l, c = (sign * a[:, k] for k in (1, 2, 3, 4))
        self.o, self.c = o, c
        self.h, self.l = (h, l) if sign > 0 else (l, h)
        self.sh, self.sl = swings(self.h), swings(-self.l)
        n = len(c)
        # Swing ล่าสุดที่ยืนยันแล้ว ณ แท่ง i (ตำแหน่งในรายการ)
        self.hk = np.searchsorted(np.array(self.sh), np.arange(n) - N, "right") - 1
        self.lk = np.searchsorted(np.array(self.sl), np.arange(n) - N, "right") - 1
        # แท่งแรกหลัง Swing ที่ปิดเหนือ (ไม่มี = n)
        self.broke = {}
        for j in self.sh:
            k = j + 1
            while k < n and c[k] <= self.h[j]:
                k += 1
            self.broke[j] = k

    def trend(self, i):
        a, b = self.hk[i], self.lk[i]
        if i < 0 or a < 1 or b < 1:
            return 0
        h, l = self.h[self.sh[a]] - self.h[self.sh[a - 1]], self.l[self.sl[b]] - self.l[self.sl[b - 1]]
        return 1 if h > 0 and l > 0 else -1 if h < 0 and l < 0 else 0

    def last_closed(self, T):
        return int(np.searchsorted(self.t + self.sec, T, "right")) - 1

    def last_low(self, i):
        return self.sl[self.lk[i]] if self.lk[i] >= 0 else None

    def first_break(self, i):
        """D4: แท่ง i ปิดเหนือ Swing High ล่าสุดเป็นครั้งแรก — ครั้งแรกนับหลัง Swing ยืนยัน"""
        k = self.hk[i]
        return self.sh[k] if k >= 0 and self.broke[self.sh[k]] == i else None

    def d7(self, i):
        r = self.h[i] - self.l[i]
        return self.c[i] > self.o[i] and r > 0 and (self.c[i] - self.o[i]) / r >= BODY - 1e-12

    def zones(self):
        """[(ชนิด, แท่งต้นกำเนิด, lo, hi, เริ่มใช้ T, เลิกเป็นตัวล่าสุด T)] ตาม D9"""
        out = []
        b = [("b", j, self.l[j], min(self.o[j], self.c[j]), j + N) for j in self.sl]
        a, best = [], -1
        for j, k in sorted(self.broke.items(), key=lambda x: (max(x[1], x[0] + N), x[0])):
            k = max(k, j + N)
            if k < len(self.c) and j > best:
                best = j
                a.append(("a", j, max(self.o[j], self.c[j]), self.h[j], k))
        a = [z for z, nx in zip(a, a[1:] + [None]) if nx is None or nx[4] != z[4]]
        for seq in (a, b):
            for z, nx in zip(seq, seq[1:] + [None]):
                out.append((*z[:4], int(self.t[z[4]]) + self.sec, int(self.t[nx[4]]) + self.sec if nx else 1 << 60))
        return out


def signals(raw, sign):
    m, h1, h4 = TF(raw["M15"], 900, sign), TF(raw["H1"], 3600, sign), TF(raw["H4"], 14400, sign)
    n = len(m.c)
    T = m.t + 900
    d1 = np.array([h1.trend(h1.last_closed(x)) for x in T])
    d4 = np.array([h4.trend(h4.last_closed(x)) for x in T])
    up, rev = (d4 == 1) & (d1 == 1), (d4 == 1) & (d1 != 1)
    out = []

    # ---- โซนของ M15 (D10)
    fvg = [(i, m.h[i - 2], m.l[i]) for i in range(2, n) if m.first_break(i - 1) is not None and m.l[i] > m.h[i - 2]]
    fvg_at = {i: (lo, hi) for i, lo, hi in fvg}

    def first_entry(lo, hi, avail, end, extra=lambda i: True):
        """แท่งแรกที่เข้าโซนขณะยังเป็นโซนล่าสุด หรือ None ถ้าปิดต่ำกว่าขอบล่างไปก่อน"""
        for i in range(int(np.searchsorted(m.t, avail)), n):
            if T[i] >= end:
                return None
            if m.l[i] <= hi and extra(i):
                return i
            if m.c[i] < lo:
                return None
        return None

    def swept(i, hi):
        s = m.last_low(i)
        return s is not None and m.l[i] < m.l[s] < m.c[i] and m.l[i] <= hi

    # ---- Setup 1/2
    entries = defaultdict(list)
    pool = [(0 if z[0] == "a" else 1, *z[1:]) for z in h1.zones() if z[4] >= m.t[0]]
    # โซน FVG: ตัวใหม่แทนตัวเก่าหลังประเมินแท่งนั้นแล้ว จึงยังเข้าได้ที่แท่งที่โซนใหม่เกิด (+1 วินาที)
    pool += [(2, i - 1, lo, hi, int(T[i]), int(T[fvg[k + 1][0]]) + 1 if k + 1 < len(fvg) else 1 << 60) for k, (i, lo, hi) in enumerate(fvg)]
    for kind, org, lo, hi, avail, end in pool:
        i = first_entry(lo, hi, avail, end)
        if i is not None:
            entries[i].append((kind, org, lo, hi, avail))
    v5_fvgs = set()

    def pullback(i, z):
        kind, org, lo, hi, avail = z
        a, s = int(np.searchsorted(m.t, avail)), None
        for k in range(i, min(i + WAIT, n - 1) + 1):
            q = h1.last_closed(T[k])
            fresh_h1 = h1.t[q] + 3600 == T[k]
            low = h1.last_low(q)
            if m.c[k] < lo or (fresh_h1 and low is not None and h1.c[q] < h1.l[low]):
                return
            if s is not None:
                if m.c[k] < m.l[s]:
                    return
                if m.first_break(k) is not None and m.d7(k):
                    if not up[k]:
                        return
                    top = m.h[a:s + 1].max()
                    if any(a <= j <= s and m.h[j] == top and j + N <= k for j in m.sh[max(0, m.hk[k] - 400):m.hk[k] + 1]):
                        out.append((int(T[k]), 1 if sign > 0 else 2, sign, m.l[s:k + 1].min(), top))
                    return
            elif swept(k, hi):
                s = k

    # ---- Setup 5
    zone4 = [z for z in h4.zones() if z[4] >= m.t[0]]
    sweeps = defaultdict(list)
    for kind, org, lo, hi, avail, end in zone4:
        for i in range(int(np.searchsorted(m.t, avail)), n):
            if T[i] >= end or m.c[i] < lo:
                break
            if m.l[i] <= hi and swept(i, hi) and lo <= m.l[i] and m.trend(i) == -1:
                sweeps[i].append((kind, lo, hi))
                break

    def reversal(s, zlo):
        ch = None
        for k in range(s + 1, min(s + WAIT, n - 1) + 1):
            if m.c[k] < zlo or m.c[k] < m.l[s]:
                return
            if m.first_break(k) is not None:
                ch = k
                break
        if ch is None or ch + 1 >= n or m.c[ch + 1] < max(zlo, m.l[s]) or ch + 1 not in fvg_at:
            return
        v5_fvgs.add(ch)
        flo, fhi = fvg_at[ch + 1]
        ret = None
        for k in range(ch + 2, n):
            if m.c[k] < max(zlo, m.l[s], flo):
                return
            if ret is None:
                if m.l[k] <= fhi:
                    ret = k
                elif k in fvg_at or k - ch >= WAIT:
                    return
                else:
                    continue
            if k - ret > WAIT:
                return
            if flo <= m.l[k] <= fhi and m.c[k] > m.h[k - 1] and m.d7(k):
                if not rev[k]:
                    return
                p = m.sh.index(m.first_break(ch))
                if p > 0 and m.h[m.sh[p - 1]] > m.c[k]:
                    out.append((int(T[k]), 5, sign, m.l[s:k + 1].min(), m.h[m.sh[p - 1]]))
                return

    for s in sorted(sweeps):
        if rev[s]:
            zs = sorted(sweeps[s])
            reversal(s, zs[0][1])
    for i in sorted(entries):
        zs = sorted(z for z in entries[i] if not (z[0] == 2 and z[1] in v5_fvgs))
        if up[i] and zs:
            pullback(i, zs[0])

    # ---- Setup 3/4
    used = []  # (ระดับ, แท่งที่แผนจบ)
    live = []  # แผน Retest ที่เดินอยู่: (ระดับ, แท่งที่จบ)

    def retest(level, height, b):
        """คืน (แท่งที่แผนจบ, สัญญาณ)"""
        touch = None
        for k in range(b + 1, n):
            if m.c[k] < level - TOL or m.h[k] >= level + height:
                return k, None
            if touch is None and m.l[k] <= level + TOL:
                touch = k
            if touch is not None and m.l[k] <= level + TOL and m.c[k] > level and m.c[k] > m.h[k - 1] and m.d7(k):
                return k, (int(T[k]), 4, sign, m.l[touch:k + 1].min(), level + height) if up[k] else None
            if (touch is None and k - b >= WAIT) or (touch is not None and k - touch >= WAIT):
                return k, None
        return n, None

    for i in range(n):
        k = m.hk[i]
        if k < 0 or i - m.sh[k] > LOOK:
            continue
        ref = m.h[m.sh[k]]
        g = [j for j in m.sh[max(0, k - LOOK):k + 1] if i - j <= LOOK and abs(m.h[j] - ref) <= TOL + 1e-9]
        if len(g) < 2:
            continue
        level, t1 = max(m.h[j] for j in g), g[0]
        if m.c[t1:i].max() > level:
            continue
        brk = [x for x in range(t1 + 1, i + 1) if m.last_low(x) is not None and m.last_low(x) > t1 and m.c[x] < m.l[m.last_low(x)]]
        busy = any(abs(lv - level) <= TOL + 1e-9 and (e >= i or i - e <= LOOK) for lv, e in used if e >= 0) or any(
            abs(lv - level) <= TOL + 1e-9 and b < i <= e for lv, b, e in live)
        if m.c[i] <= level:
            if i in brk and not busy:
                used.append((level, i))
            continue
        if busy:
            continue
        if not m.d7(i) or brk or not up[i]:
            used.append((level, i))
            continue
        height = level - m.l[t1:i].min()
        if i - t1 >= RMIN:
            low = m.last_low(i)
            if low is None or low <= t1:
                used.append((level, i))
                continue
            out.append((int(T[i]), 3, sign, m.l[low], level + height))
        end, sig = retest(level, height, i)  # สมมติว่า Breakout ไม่เปิดออเดอร์ (ผู้เรียกกำหนด gate ให้ตอบ G4 เสมอ)
        live.append((level, i, end - 1))
        used.append((level, end))
        if sig:
            out.append(sig)
    return out


def bot_signals(bars, tick):
    """สัญญาณจาก Engine จริงโดย gate ตอบ "ไม่ผ่าน G4" ทุกครั้ง · เรียกก่อน G7 เพื่อเทียบทุกตัว"""
    from handbook_bot.engine import FAIL_G4, Engine, Outcome
    from handbook_bot.feed import Feeder

    from .helpers import rules
    got = []

    class G:
        def position_open(self):
            return False

        def try_open(self, s):
            return Outcome(FAIL_G4)

    e = Engine(rules(tol=round(TOL / tick)))
    orig = e._resolve
    e._resolve = lambda c, g: (got.extend((x.signal.t, x.signal.setup, x.signal.dir, x.signal.sl_ref, x.signal.tp) for x in c), orig(c, g))
    f, g = Feeder(e), G()
    for b in bars["M15"]:
        f.step_m15(bars, b, g)
    return got


def compare(bars, tick=0.001):
    raw = {n: np.array([(b.t, b.o * tick, b.h * tick, b.l * tick, b.c * tick) for b in s]).round(3) for n, s in bars.items() if n != "M5"}
    want = {(t, s, d, round(a / tick), round(b / tick)) for d in (1, -1) for t, s, d, a, b in signals(raw, d)}
    return want, set(bot_signals(bars, tick))


if __name__ == "__main__":
    from handbook_bot.config import load
    from handbook_bot.data import load_history

    sys.stdout.reconfigure(encoding="utf-8")
    want, got = compare(load_history(load())[0])
    print(f"ตัวตรวจอิสระ {len(want)} · บอท {len(got)} · ตรงกัน {len(want & got)}")
    for name, s in (("เฉพาะตัวตรวจ", want - got), ("เฉพาะบอท", got - want)):
        for x in sorted(s)[:25]:
            print(name, x)
