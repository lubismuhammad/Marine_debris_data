#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
STEP 1 (R1) - PREPROCESSING (2022-2025, 4 complete years)
Builds a common 0.5-degree grid over the IMC (90-140 E, 15 S - 25 N),
regrids all 2022-2025 observational/reanalysis products, applies equatorial
Ekman regularization (Lagerloef et al., 1999; Bonjean & Lagerloef, 2002)
within +/-5 deg of the equator, combines V = V_geo + V_Ekman + 0.012 * U10,
and derives seasonal (DJF, MAM, JJA, SON) and annual diagnostic fields.
"""
from __future__ import annotations
import os
import numpy as np
import xarray as xr

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, "1_Raw Data")
OUT = os.path.join(ROOT, "2_Pengolahan data")
os.makedirs(OUT, exist_ok=True)

LON0, LON1, LAT0, LAT1 = 90.0, 140.0, -15.0, 25.0
RES = 0.5
lon = np.arange(LON0, LON1 + RES / 2, RES)
lat = np.arange(LAT0, LAT1 + RES / 2, RES)
R_EARTH = 6.371e6
OMEGA = 7.2921159e-5
RHO_W = 1025.0
H_EK = 30.0
R_EK = 2.15e-5  # equatorial Rayleigh damping (Lagerloef et al., 1999)
ALPHA_STOKES = 0.012  # 1.2% of U10 (1-1.5% range; Ardhuin et al., 2009)


def open_raw(name):
    p = os.path.join(RAW, name)
    if not os.path.exists(p):
        raise FileNotFoundError(p)
    return xr.open_dataset(p)


def regrid(ds, names, target_lat=lat, target_lon=lon):
    out = {}
    ds = ds.sortby([d for d in ["lat", "lon"] if d in ds.dims])
    for n in names:
        if n not in ds:
            continue
        a = ds[n]
        if "altitude" in a.dims and a.sizes["altitude"] == 1:
            a = a.isel(altitude=0)
        try:
            out[n] = a.interp(lat=target_lat, lon=target_lon, method="linear")
        except Exception as e:
            print(f"    interp failed for {n}: {e}; using nearest")
            out[n] = a.reindex(lat=target_lat, lon=target_lon, method="nearest")
    return xr.Dataset(out)


def spherical_div(u, v, la, lo):
    phi = np.deg2rad(la)
    dlo = np.deg2rad(lo[1] - lo[0])
    dphi = np.deg2rad(la[1] - la[0])
    dudl = np.gradient(u, dlo, axis=-1)
    dvcp = np.gradient(v * np.cos(phi)[:, None], dphi, axis=0)
    return dudl / (R_EARTH * np.cos(phi)[:, None]) + dvcp / (R_EARTH * np.cos(phi)[:, None])


def spherical_curl(u, v, la, lo):
    phi = np.deg2rad(la)
    dlo = np.deg2rad(lo[1] - lo[0])
    dphi = np.deg2rad(la[1] - la[0])
    dvdl = np.gradient(v, dlo, axis=-1)
    ducp = np.gradient(u * np.cos(phi)[:, None], dphi, axis=0)
    return dvdl / (R_EARTH * np.cos(phi)[:, None]) - ducp / (R_EARTH * np.cos(phi)[:, None])


def season_of(t):
    m = np.asarray(t.dt.month)
    return np.where(np.isin(m, [12, 1, 2]), 0,
           np.where(np.isin(m, [3, 4, 5]), 1,
           np.where(np.isin(m, [6, 7, 8]), 2, 3)))


def equatorial_ekman_blend(ue_raw, ve_raw, taux, tauy, lat_arr):
    """Regularize Ekman velocity near the equator (|lat| <= 5 deg) using the
    damped equatorial Ekman balance (Lagerloef et al., 1999; Bonjean &
    Lagerloef, 2002) and smoothly blend with ASCAT Ekman off-equator."""
    f = 2.0 * OMEGA * np.sin(np.deg2rad(lat_arr))[None, :, None]
    denom = RHO_W * H_EK * (f**2 + R_EK**2)
    ue_eq = (R_EK * taux + f * tauy) / denom
    ve_eq = (R_EK * tauy - f * taux) / denom
    w = 1.0 - np.exp(-((lat_arr / 4.0) ** 2))[None, :, None]
    finite = np.isfinite(ue_raw) & np.isfinite(ve_raw)
    ue_out = np.where(finite, w * ue_raw + (1.0 - w) * ue_eq, ue_eq)
    ve_out = np.where(finite, w * ve_raw + (1.0 - w) * ve_eq, ve_eq)
    return ue_out, ve_out


def main():
    print("Loading bathymetry ...", flush=True)
    bathy = open_raw("ETOPO2022_IMC_bathy.nc").z
    bathy = bathy.rename({"latitude": "lat", "longitude": "lon"}) if "latitude" in bathy.dims else bathy
    bathy = bathy.interp(lat=lat, lon=lon)
    land = (bathy.values >= 0)
    ocean = (~land) & (bathy.values < -20)
    np.save(os.path.join(OUT, "land_mask.npy"), land)
    np.save(os.path.join(OUT, "ocean_mask.npy"), ocean)

    grids = xr.Dataset(
        {"bathymetry": (("lat", "lon"), bathy.values),
         "land_mask": (("lat", "lon"), land.astype(np.int8)),
         "ocean_mask": (("lat", "lon"), ocean.astype(np.int8))},
        coords={"lat": lat, "lon": lon},
        attrs={"description": "Common 0.5-deg IMC grid; bathymetry from ETOPO 2022 (m)"})
    grids.to_netcdf(os.path.join(OUT, "IMC_grids.nc"))
    print(f"  ocean bins: {ocean.sum()} / {ocean.size}", flush=True)

    print("Loading 2022-2025 satellite / reanalysis products ...", flush=True)
    mi = open_raw("Miami_geo_currents_IMC_2022_2025.nc")
    mi = mi.rename({"latitude": "lat", "longitude": "lon"}) if "latitude" in mi.dims else mi
    mi = regrid(mi, ["u_current", "v_current"]).rename({"u_current": "ug", "v_current": "vg"})

    ascat = open_raw("ASCAT_wind_Ekman_IMC_2022_2025.nc")
    ascat = ascat.rename({"latitude": "lat", "longitude": "lon"}) if "latitude" in ascat.dims else ascat
    ascat = regrid(ascat, ["wind_u", "wind_v", "wind_speed", "stress_u", "stress_v",
                           "curl", "divergence", "ekman_current_u", "ekman_current_v", "ekman_upwelling"])
    ascat = ascat.rename({"wind_u": "u10", "wind_v": "v10", "wind_speed": "ws",
                          "stress_u": "taux", "stress_v": "tauy",
                          "curl": "wind_stress_curl", "divergence": "wind_div",
                          "ekman_current_u": "ue_raw", "ekman_current_v": "ve_raw",
                          "ekman_upwelling": "wE"})

    ssh = open_raw("NESDIS_SLA_geostrophic_IMC_2022_2025.nc")
    ssh = ssh.rename({"latitude": "lat", "longitude": "lon"}) if "latitude" in ssh.dims else ssh
    ssh = regrid(ssh, ["sla", "ugos", "vgos"]).rename({"ugos": "uga", "vgos": "vga"})

    sst = open_raw("MUR_SST_monthly_IMC_2022_2025.nc")
    sst = sst.rename({"latitude": "lat", "longitude": "lon"}) if "latitude" in sst.dims else sst
    sst = regrid(sst, ["sst"])

    ncep = open_raw("NCEP_R1_10m_wind_IMC_2022_2025.nc")
    ncep = ncep.rename({"latitude": "lat", "longitude": "lon"}) if "latitude" in ncep.dims else ncep
    ncep = regrid(ncep, ["u10", "v10"]).rename({"u10": "u10r", "v10": "v10r"})

    common_t = mi.time.values
    print(f"  common time steps: {len(common_t)} ({str(common_t[0])[:10]} to {str(common_t[-1])[:10]})", flush=True)

    def align(ds):
        return ds.reindex(time=common_t, method="nearest", tolerance=np.timedelta64(8, "D"))

    ascat, ssh, ncep = align(ascat), align(ssh), align(ncep)
    sst_t = sst.reindex(time=common_t, method="nearest", tolerance=np.timedelta64(20, "D"))
    ds = xr.merge([mi, ascat, ssh, ncep, sst_t], join="override")

    # QC extreme geostrophic speeds (> 2.5 m/s) using RADS fallback; fill remaining
    # coastal altimetry gaps on active ocean bins with 0 so Ekman+Stokes remain active
    bad_g = (np.hypot(ds.ug, ds.vg) > 2.5)
    ds["ug"] = ds.ug.where(~bad_g, ds.uga).fillna(0.0)
    ds["vg"] = ds.vg.where(~bad_g, ds.vga).fillna(0.0)

    # Regularize Ekman near equator
    ue_reg, ve_reg = equatorial_ekman_blend(
        ds.ue_raw.values, ds.ve_raw.values, ds.taux.values, ds.tauy.values, lat
    )
    ds["ue"] = (("time", "lat", "lon"), ue_reg)
    ds["ve"] = (("time", "lat", "lon"), ve_reg)

    # Stokes drift: 1.2% of 10-m wind
    ds["us_stokes"] = ALPHA_STOKES * ds.u10
    ds["vs_stokes"] = ALPHA_STOKES * ds.v10

    # Total surface current: V = Vg + VE + VS
    ds["us"] = ds.ug + ds.ue + ds.us_stokes
    ds["vs"] = ds.vg + ds.ve + ds.vs_stokes
    for c in ["ug", "vg", "ue", "ve", "us_stokes", "vs_stokes", "us", "vs"]:
        ds[c] = ds[c].where(xr.DataArray(ocean, dims=["lat", "lon"]))

    # Save 5-day time-series dataset for drifter validation & time-dependent runs
    ds[["ug", "vg", "ue", "ve", "us_stokes", "vs_stokes", "us", "vs", "uga", "vga", "u10", "v10"]].to_netcdf(
        os.path.join(OUT, "IMC_5day_velocities_2022_2025.nc")
    )

    # Divergence and vorticity per time step
    D = np.zeros((ds.sizes["time"], ds.sizes["lat"], ds.sizes["lon"]), np.float32)
    Z = np.zeros_like(D)
    for i in range(ds.sizes["time"]):
        u = np.nan_to_num(ds.us.isel(time=i).values)
        v = np.nan_to_num(ds.vs.isel(time=i).values)
        D[i] = spherical_div(u, v, lat, lon)
        Z[i] = spherical_curl(u, v, lat, lon)
    D[:, ~ocean] = np.nan
    Z[:, ~ocean] = np.nan
    ds["divergence"] = (("time", "lat", "lon"), D)
    ds["vorticity"] = (("time", "lat", "lon"), Z)

    seasons = ["DJF", "MAM", "JJA", "SON"]
    sid = season_of(ds.time)
    out_vars = ["ug", "vg", "ue", "ve", "us_stokes", "vs_stokes", "us", "vs",
                "u10", "v10", "ws", "wind_stress_curl", "wind_div", "wE", "sla",
                "uga", "vga", "sst", "u10r", "v10r", "divergence", "vorticity"]
    means = {}
    for s, name in enumerate(seasons):
        sub = ds.isel(time=np.where(sid == s)[0])
        means[name] = sub[out_vars].mean("time", skipna=True)
    means["ANN"] = ds[out_vars].mean("time", skipna=True)

    out = xr.Dataset()
    for name in seasons + ["ANN"]:
        for v in out_vars:
            out[f"{v}_{name}"] = means[name][v]
    out = out.assign_coords(lat=lat, lon=lon)
    out.attrs["source"] = "NOAA CoastWatch ERDDAP + NASA JPL MUR + NOAA PSL NCEP R1"
    out.attrs["period"] = "2022-2025, 5-day sampling (4 complete years)"
    out.attrs["alpha_stokes"] = ALPHA_STOKES
    out.to_netcdf(os.path.join(OUT, "IMC_seasonal_fields.nc"))
    print("Saved IMC_seasonal_fields.nc and IMC_5day_velocities_2022_2025.nc", flush=True)

    for s in seasons + ["ANN"]:
        sp = np.hypot(out[f"us_{s}"].values, out[f"vs_{s}"].values)
        st = np.hypot(out[f"us_stokes_{s}"].values, out[f"vs_stokes_{s}"].values)
        dv = out[f"divergence_{s}"].values
        print(f"  {s}: |V| mean={np.nanmean(sp):.3f} m/s, |Vs| mean={np.nanmean(st):.3f} m/s, "
              f"D<0 frac={(dv[ocean]<0).mean()*100:.1f}%, mean|D|={np.nanmean(np.abs(dv[ocean])):.2e}", flush=True)


if __name__ == "__main__":
    main()
