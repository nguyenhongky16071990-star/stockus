"""Cập nhật nhanh trong phiên: top 100 và các mã có setup của lần chạy đầy đủ gần nhất, cộng các mã trong pipeline/theo-doi.txt.

Chạy bởi .github/workflows/intraday.yml. Đọc docs/data/stocks.json (bản đã dựng của lần chạy đầy đủ, được khôi phục từ bộ đệm),
tải giá mới nhất của ~100 mã từ Yahoo trong một lần, rồi ghi docs/data/intraday.json. Không đụng tới các tệp dữ liệu khác.
Giá Yahoo có thể trễ vài phút; mọi số trong tệp này là "trong phiên, chưa đóng cửa".
"""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import climax as _clx  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "docs" / "data"
NY = ZoneInfo("America/New_York")


def _r(x, d=2):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return round(x, d) if np.isfinite(x) else None


def session_info(now_utc: datetime) -> dict:
    ny = now_utc.astimezone(NY)
    open_ = ny.replace(hour=9, minute=30, second=0, microsecond=0)
    close = ny.replace(hour=16, minute=0, second=0, microsecond=0)
    is_open = ny.weekday() < 5 and open_ <= ny <= close
    frac = (ny - open_).total_seconds() / (close - open_).total_seconds() if is_open else (1.0 if ny > close else 0.0)
    return {"ny": ny, "open": is_open, "frac": max(0.0, min(1.0, frac)),
            "status": "Đang trong phiên" if is_open else ("Sau giờ đóng cửa" if ny.weekday() < 5 and ny > close else "Ngoài giờ giao dịch")}


def main():
    now = datetime.now(timezone.utc)
    sp = DATA / "stocks.json"
    if not sp.exists():
        print("Chưa có dữ liệu của lần chạy đầy đủ (docs/data/stocks.json): bỏ qua cập nhật nhanh.", file=sys.stderr)
        sys.exit(2)
    stocks = json.loads(sp.read_text())
    info = {s["t"]: s for s in stocks}
    groups: dict[str, list] = {}
    for s in stocks:
        if s.get("top"):
            groups.setdefault(s["t"], []).append("Top 100")
    setups = json.loads((DATA / "setups.json").read_text()) if (DATA / "setups.json").exists() else []
    su = {r["t"]: r for r in setups if r.get("t")}
    for t in su:
        groups.setdefault(t, []).append("Setup")
    wf = ROOT / "pipeline" / "theo-doi.txt"
    if wf.exists():
        for ln in wf.read_text(encoding="utf-8").splitlines():
            t = ln.split("#")[0].strip().upper()
            if t and t.replace(".", "").replace("-", "").isalnum():
                groups.setdefault(t, []).append("Theo dõi")
    if not groups:
        print("Không có mã nào để cập nhật (top 100, setup, tệp theo dõi đều trống).", file=sys.stderr)
        sys.exit(2)
    latest = json.loads((DATA / "latest.json").read_text()) if (DATA / "latest.json").exists() else {}
    tickers = list(groups)
    ymap = {t.replace(".", "-"): t for t in tickers}
    import yfinance as yf
    names = list(dict.fromkeys(list(ymap) + ["QQQ", "SPY", "IWM"]))
    parts = []
    for k in range(0, len(names), 100):          # tải từng nhóm 100 mã để Yahoo ít chặn
        try:
            parts.append(yf.download(names[k:k + 100], period="6mo", interval="1d", auto_adjust=True,
                                     progress=False, threads=True, group_by="ticker"))
        except Exception as e:
            print("Lỗi tải một nhóm mã:", e, file=sys.stderr)
    parts = [x for x in parts if x is not None and not x.empty]
    if not parts:
        print("Không tải được giá từ Yahoo.", file=sys.stderr)
        sys.exit(1)
    df = pd.concat(parts, axis=1)
    df = df.loc[:, ~df.columns.duplicated()]
    ses = session_info(now)

    def series(yt):
        try:
            d = df[yt][["Open", "High", "Low", "Close", "Volume"]].dropna(subset=["Close"])
            return d if len(d) >= 60 else None
        except Exception:
            return None

    idx = {}
    for k in ("QQQ", "SPY", "IWM"):
        d = series(k)
        if d is not None:
            idx[k] = {"px": _r(d["Close"].iloc[-1]), "chg": _r((d["Close"].iloc[-1] / d["Close"].iloc[-2] - 1) * 100, 2),
                      "bar": d.index[-1].strftime("%Y-%m-%d")}
    rows, bar_date = [], None
    for yt, t in ymap.items():
        d = series(yt)
        if d is None:
            continue
        c, h, l, v = d["Close"], d["High"], d["Low"], d["Volume"]
        px, prev = float(c.iloc[-1]), float(c.iloc[-2])
        bar_date = d.index[-1].strftime("%Y-%m-%d")
        e9 = c.ewm(span=9, adjust=False).mean().iloc[-1]
        e21 = c.ewm(span=21, adjust=False).mean().iloc[-1]
        s50 = c.ewm(span=50, adjust=False).mean().iloc[-1]      # EMA 50, giống lần chạy cuối ngày (cột "cách MA 50")
        tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
        atr_pct = (tr.iloc[-15:-1].mean() / prev) * 100          # ATR 14 phiên đã đóng cửa, tính theo % giá
        d50 = (px / s50 - 1) * 100
        vavg = v.iloc[-51:-1].mean()
        vol_proj = (float(v.iloc[-1]) / max(ses["frac"], 0.05)) / vavg if ses["open"] and vavg else (float(v.iloc[-1]) / vavg if vavg else None)
        s = info.get(t, {})
        g = su.get(t, {})
        piv = g.get("entry") or s.get("piv")        # mã có setup: điểm mua của setup; còn lại: đỉnh nền gần nhất
        stop = g.get("stop")
        try:
            one = lambda x: x.to_frame("x")
            F = _clx.frames(one(h), one(l), one(c), one(v))
            cx = _clx.snapshot(F, "x")
        except Exception:
            cx = {}
        rows.append({
            **cx,
            "t": t, "g": groups[t], "name": s.get("name"), "ind": s.get("ind"), "rs": s.get("rs"),
            "setup": ", ".join(g.get("setups") or []) or None, "stop": stop,
            "to_stop": _r((px / stop - 1) * 100) if stop else None,
            "px": _r(px), "chg": _r((px / prev - 1) * 100), "hi": _r(h.iloc[-1]), "lo": _r(l.iloc[-1]),
            "piv": piv, "vs_piv": _r((px / piv - 1) * 100) if piv else None,
            "d9": _r((px / e9 - 1) * 100), "d21": _r((px / e21 - 1) * 100), "d50": _r(d50),
            "atr": _r(atr_pct), "atrx": _r(d50 / atr_pct if atr_pct else None), "vol": _r(vol_proj),
            "close_prev_site": s.get("close"),
        })
    out = {"generated": now.isoformat(), "ny_time": ses["ny"].strftime("%Y-%m-%d %H:%M"), "status": ses["status"],
           "session_frac": _r(ses["frac"], 2), "bar": bar_date, "base_asof": latest.get("asof"),
           "src": "Yahoo Finance (có thể trễ vài phút)", "index": idx, "rows": rows}
    (DATA / "intraday.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")))
    print(f"Cập nhật nhanh: {len(rows)}/{len(tickers)} mã (top 100, setup, theo dõi), {ses['status']}, giờ New York {out['ny_time']}")


if __name__ == "__main__":
    main()
