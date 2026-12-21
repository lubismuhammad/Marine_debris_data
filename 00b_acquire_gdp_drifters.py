#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
STEP 0b (R1) - GLOBAL DRIFTER PROGRAM (GDP) INDEPENDENT VALIDATION DATA
Scans NOAA NCEI AOML GDP 6-hourly drifter files for 2022-2025 and extracts
all trajectory segments inside the IMC domain (90-140 E, 15 S - 25 N).
Saves 1_Raw Data/GDP_drifters_IMC_2022_2025.csv (drogued & undrogued flags included).
"""
from __future__ import annotations
import os
import re
import tempfile
from concurrent.futures import ThreadPoolExecutor, as_completed
import numpy as np
import pandas as pd
import requests
import xarray as xr

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, "1_Raw Data")
OUT_CSV = os.path.join(RAW, "GDP_drifters_IMC_2022_2025.csv")

LON0, LON1 = 90.0, 140.0
LAT0, LAT1 = -15.0, 25.0
BASE = "https://www.ncei.noaa.gov/data/oceans/aoml/gdp/"


def list_year_files(yr: int):
    url = f"{BASE}{yr}/"
    r = requests.get(url, timeout=30)
    r.raise_for_status()
    files = sorted(set(re.findall(r'href="(drifter_6h_[^"]+\.nc)"', r.text)))
    return [(yr, f, url + f) for f in files]


def fetch_and_filter(item):
    yr, fname, url = item
    try:
        r = requests.get(url, timeout=30)
        if r.status_code != 200:
            return None
        with tempfile.NamedTemporaryFile(suffix=".nc", delete=False) as tf:
            tf.write(r.content)
            tmp = tf.name
        try:
            ds = xr.open_dataset(tmp)
            lon = np.asarray(ds["longitude"].values, dtype=float).ravel()
            lat = np.asarray(ds["latitude"].values, dtype=float).ravel()
            # Normalize lon to [-180, 180]
            lon = ((lon + 180.0) % 360.0) - 180.0
            in_box = (lon >= LON0) & (lon <= LON1) & (lat >= LAT0) & (lat <= LAT1)
            if not np.any(in_box):
                ds.close()
                return None
            t = pd.to_datetime(np.asarray(ds["time"].values).ravel())
            ve = np.asarray(ds["ve"].values, dtype=float).ravel()
            vn = np.asarray(ds["vn"].values, dtype=float).ravel()
            did = str(ds["ID"].values.ravel()[0]) if "ID" in ds else fname
            drogue_lost = pd.NaT
            if "drogue_lost_date" in ds:
                try:
                    dl = ds["drogue_lost_date"].values.ravel()[0]
                    if pd.notna(dl):
                        drogue_lost = pd.to_datetime(dl)
                except Exception:
                    pass
            ds.close()
            df = pd.DataFrame({
                "drifter_id": did,
                "time": t,
                "lon": lon,
                "lat": lat,
                "ve": ve,
                "vn": vn,
                "drogue_on": (t < drogue_lost) if pd.notna(drogue_lost) else True,
                "year_file": yr,
            })
            df = df[in_box & np.isfinite(df["ve"]) & np.isfinite(df["vn"]) & (np.abs(df["ve"]) < 5.0) & (np.abs(df["vn"]) < 5.0)]
            return df if len(df) > 0 else None
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)
    except Exception:
        return None


def main():
    if os.path.exists(OUT_CSV) and os.path.getsize(OUT_CSV) > 10000:
        print(f"[cached] {OUT_CSV}", flush=True)
        return
    all_items = []
    for yr in [2022, 2023, 2024, 2025]:
        items = list_year_files(yr)
        print(f"GDP {yr}: {len(items)} drifter files", flush=True)
        all_items.extend(items)
    print(f"Scanning {len(all_items)} drifters for IMC domain ...", flush=True)
    dfs = []
    done = 0
    with ThreadPoolExecutor(max_workers=20) as ex:
        futs = [ex.submit(fetch_and_filter, it) for it in all_items]
        for fut in as_completed(futs):
            done += 1
            res = fut.result()
            if res is not None:
                dfs.append(res)
            if done % 300 == 0 or done == len(all_items):
                print(f"  scanned {done}/{len(all_items)} (IMC hits: {len(dfs)})", flush=True)
    if not dfs:
        raise RuntimeError("No GDP drifters found in IMC!")
    out = pd.concat(dfs, ignore_index=True)
    out = out.sort_values(["drifter_id", "time"]).reset_index(drop=True)
    out.to_csv(OUT_CSV, index=False)
    print(f"Saved {OUT_CSV}: {len(out)} 6-h observations from {out['drifter_id'].nunique()} drifters", flush=True)


if __name__ == "__main__":
    main()
