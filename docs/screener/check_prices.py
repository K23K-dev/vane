"""Offline price checks. Supply an Alpha Vantage TIME_SERIES_DAILY JSON file.
Optionally test close-only functions on Vane's bundled stock/ETF archive.
"""
import argparse
import json
import math
from datetime import date, timedelta
from pathlib import Path
from statistics import fmean, pstdev

def smooth(values, n, alpha):
    if len(values) < n:
        raise ValueError(f"Need {n} observations")
    state = fmean(values[:n])
    for x in values[n:]:
        state += alpha * (x - state)
    return state


def rsi(c, n=14):
    delta = [b-a for a, b in zip(c, c[1:])]
    g = smooth([max(v, 0) for v in delta], n, 1/n)
    d = smooth([max(-v, 0) for v in delta], n, 1/n)
    return 100*g/(g+d) if g+d else None


def closes(c):
    if len(c) < 50 or any(not math.isfinite(v) or v <= 0 for v in c):
        raise ValueError("50 valid positive closing prices required")
    mean = fmean(c[-20:])
    sigma = pstdev(c[-20:])
    result = dict(SMA20=mean, EMA50=smooth(c, 50, 2/51), RSI14=rsi(c),
                  ROC10=100*(c[-1]/c[-11]-1), MOM10=c[-1]-c[-11],
                  BBupper=mean+2*sigma, BBlower=mean-2*sigma)
    assert result['BBlower'] <= mean <= result['BBupper']
    assert result['RSI14'] is None or 0 <= result['RSI14'] <= 100
    return result


def daily(path):
    series = json.loads(path.read_text(encoding='utf-8'))['Time Series (Daily)']
    keys = sorted(series)
    o,h,l,c,v = [[float(series[d][k]) for d in keys]
                 for k in ('1. open','2. high','3. low','4. close','5. volume')]
    assert all(lo <= min(a,b) <= max(a,b) <= hi and lo > 0 and vol >= 0
               for a,hi,lo,b,vol in zip(o,h,l,c,v))
    tr = [max(hi-lo, abs(hi-prev), abs(lo-prev)) for hi,lo,prev in zip(h[1:],l[1:],c[:-1])]
    ref = date.fromisoformat(keys[-1])-timedelta(days=30)
    k = max(i for i,d in enumerate(keys) if date.fromisoformat(d) <= ref)
    atr = smooth(tr,14,1/14)
    avg = fmean(v[-11:-1])
    vals = dict(**closes(c), ATR14=atr, ATRpct=100*atr/c[-1],
                ADR14=fmean(h[-14:])-fmean(l[-14:]),
                RVOL=v[-1]/avg if avg else None, Perf30=100*(c[-1]/o[k]-1))
    print(len(c),keys[-1],keys[k],{k:round(x,6) if x is not None else None for k,x in vals.items()})


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--daily',type=Path)
    cli.add_argument('--archive',type=Path)
    args = cli.parse_args()
    assert rsi(list(range(15))) == 100
    assert rsi(list(range(15,0,-1))) == 0
    assert rsi([50]*15) is None
    assert closes([25]*50)['EMA50'] == 25
    assert math.isclose(closes(list(range(1,51)))['SMA20'],40.5)
    print("Five synthetic checks passed.")
    if args.daily:
        daily(args.daily)
    if args.archive:
        paths = sorted(args.archive.glob('*.json'))
        if not paths:
            raise ValueError("No bundled histories found")
        for path in paths:
            data = json.loads(path.read_text(encoding='utf-8'))['prices']
            assert all(a['date'] < b['date'] for a,b in zip(data,data[1:]))
            closes([p['value'] for p in data])
        print("Archive series checked:",len(paths))


if __name__ == '__main__':
    main()
