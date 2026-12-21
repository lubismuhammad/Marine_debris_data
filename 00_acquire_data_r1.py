#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
STEP 0 (R1) - DATA ACQUISITION (2022-2025, 4 complete years)
Downloads real observational and reanalysis products over the IMC domain
(90-140 E, 15 S - 25 N) at 5-day sampling (2022-01-01 to 2025-12-31)
and generates DATA_MANIFEST.csv with URLs and MD5 checksums.
"""
from __future__ import annotations
import csv
import hashlib
import os
import time
from datetime import datetime, timezone
import requests
import xarray as xr

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, "1_Raw Data")
os.makedirs(RAW, exist_ok=True)

LON0, LON1 = 90.0, 140.0
LAT0, LAT1 = -15.0, 25.0
T0 = "2022-01-01T12:00:00Z"
T1 = "2025-12-31T12:00:00Z"
STEP = 5

CW = "https://coastwatch.pfeg.noaa.gov/erddap/griddap/"
PSL = "https://downloads.psl.noaa.gov/Datasets/ncep.reanalysis.dailyavgs/surface_gauss/"

MANIFEST = []


def fetch(url: str, outname: str, timeout: int = 900, max_retry: int = 3) -> str:
    out = os.path.join(RAW, outname)
    if os.path.exists(out) and os.path.getsize(out) > 1000:
        print(f"  [cached] {outname}", flush=True)
    else:
        for k in range(max_retry):
            try:
                print(f"  downloading {outname} (attempt {k+1}) ...", flush=True)
                with requests.get(url, stream=True, timeout=timeout) as r:
                    r.raise_for_status()
                    with open(out, "wb") as f:
                        for chunk in r.iter_content(1024 * 1024):
                            if chunk:
                                f.write(chunk)
                break
            except Exception as e:
                print(f"  retry {k+1}: {e}", flush=True)
                if k == max_retry - 1:
                    raise
                time.sleep(4)
    h = hashlib.md5()
    with open(out, "rb") as f:
        for ch in iter(lambda: f.read(1 << 20), b""):
            h.update(ch)
    with open(out + ".source", "w", encoding="utf-8") as f:
        f.write(url + "\nMD5 " + h.hexdigest() + "\n")
    return out


def reg(fname, product, agency, url, desc, temporal, spatial, var):
    out = os.path.join(RAW, fname)
    md5 = ""
    if os.path.exists(out + ".source"):
        for line in open(out + ".source", encoding="utf-8"):
            if line.startswith("MD5 "):
                md5 = line.split()[1]
    MANIFEST.append(dict(
        file=fname, product=product, agency=agency,
        source_url=url, description=desc,
        temporal_coverage=temporal, spatial_coverage=spatial,
        variables=var, md5=md5,
        access_date=datetime.now(timezone.utc).strftime("%Y-%m-%d"),
    ))


def ts():
    return f"[({T0}):{STEP}:({T1})]"


def xy(lat0=LAT0, lat1=LAT1, lon0=LON0, lon1=LON1, la=1, lo=1):
    return f"[({lat0}):{la}:({lat1})][({lon0}):{lo}:({lon1})]"


def main():
    # 1. Bathymetry (static)
    url = CW + "ETOPO_2022_v1_15s.nc?z[(-15):20:(25)][(90):20:(140)]"
    fetch(url, "ETOPO2022_IMC_bathy.nc")
    reg("ETOPO2022_IMC_bathy.nc", "ETOPO 2022 v1 (15 arc-s)", "NOAA NCEI", url,
        "Global relief model: land topography + ocean bathymetry", "static (2022 release)",
        "15S-25N, 90-140E, 1/12 deg", "z (m)")

    # 2. MUR SST monthly (2022-2025)
    url = (CW + "jplMURSST41mday.nc?sst[(2022-01-16T12:00:00Z):1:(2025-12-16T12:00:00Z)]"
           "[(-15):10:(25)][(90):10:(140)]")
    fetch(url, "MUR_SST_monthly_IMC_2022_2025.nc")
    reg("MUR_SST_monthly_IMC_2022_2025.nc", "MUR SST Level-4 (0.01 deg, monthly)",
        "NASA JPL / GHRSST", url, "Multi-sensor satellite SST analysis",
        "2022-2025 monthly", "15S-25N, 90-140E, 0.1 deg", "sst (deg C)")

    # 3. Miami geostrophic currents (2022-2025, 5-day)
    parts = [f"{v}{ts()}{xy()}" for v in ["u_current", "v_current"]]
    url = CW + "miamicurrents.nc?" + ",".join(parts)
    fetch(url, "Miami_geo_currents_IMC_2022_2025.nc")
    reg("Miami_geo_currents_IMC_2022_2025.nc", "NRT geostrophic currents (0.2 deg)",
        "NOAA AOML / CoastWatch", url,
        "Satellite altimetry-derived absolute geostrophic surface velocity",
        "2022-2025, 5-day", "15S-25N, 90-140E, 0.2 deg", "u_current, v_current (m/s)")

    # 4. ASCAT Metop-C wind / Ekman (2022-2025, 5-day)
    vars_ = ["wind_u", "wind_v", "wind_speed", "stress_u", "stress_v",
             "curl", "divergence", "ekman_current_u", "ekman_current_v", "ekman_upwelling"]
    parts = [f"{v}{ts()}[(10):1:(10)]{xy(la=1, lo=1)}" for v in vars_]
    url = CW + "erdQCwindproducts1day.nc?" + ",".join(parts)
    fetch(url, "ASCAT_wind_Ekman_IMC_2022_2025.nc")
    reg("ASCAT_wind_Ekman_IMC_2022_2025.nc", "ASCAT Metop-C wind/Ekman merged (1/3 deg)",
        "NOAA NESDIS CoastWatch / ERD", url,
        "Scatterometer wind, wind stress, curl, divergence, Ekman current and upwelling",
        "2022-2025, 5-day", "15S-25N, 90-140E, 1/3 deg", ", ".join(vars_))

    # 5. NESDIS RADS altimetry (2022-2025, 5-day)
    parts = [f"{v}{ts()}{xy()}" for v in ["sla", "ugos", "vgos"]]
    url = CW + "nesdisSSH1day.nc?" + ",".join(parts)
    fetch(url, "NESDIS_SLA_geostrophic_IMC_2022_2025.nc")
    reg("NESDIS_SLA_geostrophic_IMC_2022_2025.nc", "RADS altimetry SLA + geostrophic (0.25 deg)",
        "NOAA NESDIS STAR (RADS)", url,
        "Sea-level anomaly and absolute geostrophic currents from multi-mission altimetry",
        "2022-2025, 5-day", "15S-25N, 90-140E, 0.25 deg", "sla (m), ugos/vgos (m/s)")

    # 6. NCEP/NCAR R1 reanalysis wind (2022-2025, 5-day)
    fn = os.path.join(RAW, "NCEP_R1_10m_wind_IMC_2022_2025.nc")
    if not (os.path.exists(fn) and os.path.getsize(fn) > 1000):
        ds_list = []
        for yr in range(2022, 2026):
            for v in ["uwnd", "vwnd"]:
                local_ncep = os.path.join(RAW, f"ncep_{v}_{yr}.nc")
                u = PSL + f"{v}.10m.gauss.{yr}.nc"
                if not (os.path.exists(local_ncep) and os.path.getsize(local_ncep) > 100000):
                    print(f"  downloading {v} {yr} from PSL ...", flush=True)
                    with requests.get(u, stream=True, timeout=300) as r:
                        r.raise_for_status()
                        with open(local_ncep, "wb") as f:
                            for chunk in r.iter_content(1024 * 1024):
                                if chunk:
                                    f.write(chunk)
                with xr.open_dataset(local_ncep) as d:
                    s = d.sel(lat=slice(LAT1, LAT0)) if d.lat[0] > d.lat[-1] else d.sel(lat=slice(LAT0, LAT1))
                    s = s.assign_coords(lon=(((s.lon + 180) % 360) - 180)).sortby("lon")
                    s = s.sel(lon=slice(LON0, LON1)).sel(time=slice(f"{yr}-01-01", f"{yr}-12-31"))
                    ds_list.append(s.load())
        uu = xr.concat([d for d in ds_list if "uwnd" in d], dim="time")
        vv = xr.concat([d for d in ds_list if "vwnd" in d], dim="time")
        out = xr.Dataset({"u10": uu.uwnd, "v10": vv.vwnd})
        out = out.sel(time=slice("2022-01-01", "2025-12-31")).isel(time=slice(0, None, 5))
        out.attrs["title"] = "NCEP/NCAR Reanalysis 1, daily 10-m wind, IMC subset, 5-day"
        out.attrs["source"] = "NOAA PSL data.ncep.reanalysis.html"
        out.to_netcdf(fn)
    h = hashlib.md5()
    with open(fn, "rb") as f:
        for ch in iter(lambda: f.read(1 << 20), b""):
            h.update(ch)
    with open(fn + ".source", "w", encoding="utf-8") as f:
        f.write("https://psl.noaa.gov/data/gridded/data.ncep.reanalysis.html\nMD5 " + h.hexdigest() + "\n")
    reg("NCEP_R1_10m_wind_IMC_2022_2025.nc", "NCEP/NCAR Reanalysis 1 10-m wind (2.5 deg)",
        "NOAA Physical Sciences Laboratory",
        "https://psl.noaa.gov/data/gridded/data.ncep.reanalysis.html",
        "Atmospheric reanalysis wind at 10 m, daily means",
        "2022-2025, 5-day", "15S-25N, 90-140E, 2.5 deg", "u10, v10 (m/s)")

    mf = os.path.join(RAW, "DATA_MANIFEST.csv")
    with open(mf, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(MANIFEST[0].keys()))
        w.writeheader()
        w.writerows(MANIFEST)
    print(f"\nManifest saved: {mf} ({len(MANIFEST)} datasets)", flush=True)


if __name__ == "__main__":
    main()
