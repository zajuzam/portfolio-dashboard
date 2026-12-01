"""One-off: recompute mf_value/total_value in portfolio_snapshot with the correct
AMFI scheme codes. Units are interpolated linearly between the 30-Apr-2026 and
30-Nov-2026 ICICI Direct statements (SIP growth). Stocks values are untouched.
Also moves the snapshot labelled 2026-12-01 (Nov-30 close, run after midnight UTC)
to 2026-11-30. A full backup table is created first."""
import os, json, time, urllib.request
from datetime import date
from urllib.parse import urlparse, unquote
import psycopg2

FUNDS = {  # code: (units on 30-Apr-2026, units on 30-Nov-2026)
    "108466": (65634.94 / 106.66,   90090.54 / 115.75),     # ICICI Pru Large Cap
    "106235": (129590.54 / 88.6707, 179995.20 / 96.4726),   # Nippon India Large Cap
    "106823": (270582.88 / 84.73,   286486.37 / 89.71),     # ICICI Pru Small Cap
}
T0, T1 = date(2026, 4, 30), date(2026, 11, 30)

def navs(code):
    for _ in range(5):
        try:
            with urllib.request.urlopen(f"https://api.mfapi.in/mf/{code}", timeout=60) as r:
                d = json.loads(r.read())["data"]
            out = {}
            for x in d:
                dd, mm, yy = x["date"].split("-")
                out[date(int(yy), int(mm), int(dd))] = float(x["nav"])
            return sorted(out.items())
        except Exception as e:
            print("retry", code, e); time.sleep(5)
    raise SystemExit(f"could not fetch {code}")

def nav_on(series, d):
    best = None
    for dt, v in series:
        if dt <= d: best = v
        else: break
    return best

def units(code, d):
    u0, u1 = FUNDS[code]
    f = min(max((d - T0).days / (T1 - T0).days, 0), 1)
    return u0 + (u1 - u0) * f

hist = {c: navs(c) for c in FUNDS}
p = urlparse(os.environ["DATABASE_URL"])
conn = psycopg2.connect(host=p.hostname, port=p.port or 5432, dbname=p.path.lstrip("/"),
                        user=p.username, password=unquote(p.password), sslmode="require")
cur = conn.cursor()
cur.execute("CREATE TABLE IF NOT EXISTS portfolio_snapshot_bak_20261201 AS SELECT * FROM portfolio_snapshot")
cur.execute("SELECT count(*) FROM portfolio_snapshot_bak_20261201"); print("backup rows:", cur.fetchone()[0])

cur.execute("SELECT snapshot_date FROM portfolio_snapshot WHERE snapshot_date='2026-11-30'")
if not cur.fetchone():
    cur.execute("UPDATE portfolio_snapshot SET snapshot_date='2026-11-30' WHERE snapshot_date='2026-12-01'")
    print("moved 2026-12-01 -> 2026-11-30:", cur.rowcount)

cur.execute("SELECT snapshot_date, stocks_value, mf_value FROM portfolio_snapshot WHERE snapshot_date < '2026-11-30' ORDER BY snapshot_date")
n = 0
for d, sv, old_mf in cur.fetchall():
    mf = sum(units(c, d) * nav_on(hist[c], d) for c in FUNDS)
    cur.execute("UPDATE portfolio_snapshot SET mf_value=%s, total_value=%s WHERE snapshot_date=%s",
                (round(mf, 2), round(float(sv) + mf, 2), d))
    n += 1
    print(f"{d}  mf {float(old_mf):>11,.0f} -> {mf:>11,.0f}   total {float(sv)+mf:>13,.0f}")
conn.commit(); print("updated rows:", n)
