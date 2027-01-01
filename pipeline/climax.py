"""Dấu hiệu tăng cao trào / parabol (kiểu O'Neil "climax top", Qullamaggie "parabolic") để cân nhắc CHỐT LỜI.
Dùng chung cho lần chạy đầy đủ (build.py) và cập nhật nhanh trong phiên (intraday.py).
Chưa được kiểm chứng trên dữ liệu của trang: chỉ là bảng kiểm để nhìn, không phải tín hiệu đã chứng minh."""
import numpy as np
import pandas as pd

NAMES = {
    "run": "Tăng ≥ 25% trong 10 phiên",
    "big": "Có phiên tăng mạnh nhất 3 tháng (≥ 5%) trong 5 phiên gần đây",
    "vol": "Khối lượng lớn nhất 3 tháng trong 5 phiên gần đây",
    "ups": "Tăng ít nhất 7/10 phiên gần đây",
    "gap": "Gap tăng chưa lấp trong 3 phiên gần đây",
    "far": "Cách MA 50 ≥ 7 lần ATR% (bội số ATR)",
}
KEYS = list(NAMES)


def frames(H: pd.DataFrame, L: pd.DataFrame, C: pd.DataFrame, V: pd.DataFrame, atr_pct: pd.DataFrame | None = None) -> dict:
    """Mỗi khóa là một DataFrame đúng/sai theo ngày × mã; 'n' là số dấu hiệu đạt."""
    r1 = C / C.shift(1) - 1
    if atr_pct is None:
        atr_pct = ((H / L) - 1).rolling(20, min_periods=15).mean() * 100
    s50 = C.rolling(50, min_periods=40).mean()
    out = {
        "run": C / C.shift(10) - 1 >= 0.25,
        "big": (r1.rolling(5).max() >= r1.rolling(63, min_periods=40).max()) & (r1.rolling(5).max() >= 0.05),
        "vol": V.rolling(5).max() >= V.rolling(63, min_periods=40).max(),
        "ups": (r1 > 0).astype(float).rolling(10).sum() >= 7,
        "gap": (L > H.shift(1) * 1.0).rolling(3).max().fillna(0).astype(bool),
        "far": ((C / s50 - 1) * 100 / atr_pct.replace(0, np.nan)) >= 7,
    }
    e21 = C.ewm(span=21, adjust=False).mean()
    lo63 = L.rolling(63, min_periods=40).min()
    # chỉ tính khi giá còn trên EMA 21 VÀ đã tăng ≥ 30% từ đáy 3 tháng: tránh báo nhầm lúc mã vừa bứt phá khỏi nền
    up = (C > e21) & (C / lo63 - 1 >= 0.30)
    for k in out:
        out[k] = out[k].fillna(False).astype(bool) & up
    out["n"] = sum(out[k].astype(int) for k in KEYS)
    return out


def snapshot(F: dict, t, i=-1) -> dict:
    keys = [k for k in KEYS if bool(F[k][t].iloc[i])]
    return {"clx": int(F["n"][t].iloc[i]), "clx_k": keys}
