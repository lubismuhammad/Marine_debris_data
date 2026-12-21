#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
STEP 2b (R1) - INDEPENDENT VALIDATION AGAINST GLOBAL DRIFTER PROGRAM (GDP) & RADS
Addresses Reviewer 1 Point 6:
  1. Velocity synthesis (V = Vg + VE + VS) vs observed 6-h GDP drifter velocities
     (drogued and undrogued) in 2022-2025.
  2. Model-predicted 5-day Lagrangian displacements & dispersion (RK4 + kappa)
     vs observed 5-day GDP trajectory segments in the IMC.
  3. Inter-product comparison: AOML geostrophic vs NESDIS RADS geostrophic.
"""
from __future__ import annotations
import json
import os
import numpy as np
import pandas as pd
import xarray as xr

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, "1_Raw Data")
OUT = os.path.join(ROOT, "2_Pengolahan data")

R_EARTH = 6.371e6
LON = np.arange(90.0, 140.5, 0.5)
LAT = np.arange(-15.0, 25.5, 0.5)
NY, NX = len(LAT), len(LON)


def haversine_km(lon1, lat1, lon2, lat2):
    rlon1, rlat1, rlon2, rlat2 = map(np.deg2rad, [lon1, lat1, lon2, lat2])
    dlon = rlon2 - rlon1
    dlat = rlat2 - rlat1
    a = np.sin(dlat / 2.0) ** 2 + np.cos(rlat1) * np.cos(rlat2) * np.sin(dlon / 2.0) ** 2
    return 2.0 * (R_EARTH / 1000.0) * np.arcsin(np.sqrt(np.clip(a, 0.0, 1.0)))


def main():
    vel = xr.open_dataset(os.path.join(OUT, "IMC_5day_velocities_2022_2025.nc"))
    ocean = np.load(os.path.join(OUT, "ocean_mask.npy"))
    gdp = pd.read_csv(os.path.join(RAW, "GDP_drifters_IMC_2022_2025.csv"), parse_dates=["time"])
    print(f"Loaded GDP: {len(gdp)} obs, {gdp['drifter_id'].nunique()} drifters", flush=True)

    # 1. AOML vs RADS geostrophic inter-comparison
    ug = vel["ug"].values
    vg = vel["vg"].values
    uga = vel["uga"].values
    vga = vel["vga"].values
    ok_g = np.isfinite(ug) & np.isfinite(vg) & np.isfinite(uga) & np.isfinite(vga)
    ru_g = float(np.corrcoef(ug[ok_g], uga[ok_g])[0, 1])
    rv_g = float(np.corrcoef(vg[ok_g], vga[ok_g])[0, 1])
    rmse_g = float(np.sqrt(np.mean((ug[ok_g] - uga[ok_g]) ** 2 + (vg[ok_g] - vga[ok_g]) ** 2)))

    # 2. Collocate GDP 6-h obs to nearest 5-day velocity slice and bilinearly in space
    # Compute daily/5-day binned GDP averages for fair 5-day comparison
    t_vals = pd.to_datetime(vel.time.values)
    t_ns = t_vals.values.astype("datetime64[s]").astype(np.int64)
    gdp_ns = gdp["time"].values.astype("datetime64[s]").astype(np.int64)

    # Map each GDP point to nearest time index within +/- 2.5 days (216000 s)
    idx_t = np.searchsorted(t_ns, gdp_ns)
    idx_t = np.clip(idx_t, 0, len(t_ns) - 1)
    # check left neighbor
    left = np.clip(idx_t - 1, 0, len(t_ns) - 1)
    use_left = np.abs(t_ns[left] - gdp_ns) < np.abs(t_ns[idx_t] - gdp_ns)
    idx_t = np.where(use_left, left, idx_t)
    dt_sec = np.abs(t_ns[idx_t] - gdp_ns)
    valid = dt_sec <= 2.5 * 86400

    gdp_v = gdp[valid].copy()
    gdp_v["t_idx"] = idx_t[valid]
    # Bin per drifter and 5-day slice to match the 5-day temporal resolution of the model
    binned = gdp_v.groupby(["drifter_id", "t_idx"], as_index=False).agg({
        "lon": "mean", "lat": "mean", "ve": "mean", "vn": "mean", "drogue_on": "mean"
    })
    # Sample model us, vs at binned (t_idx, lat, lon)
    us_arr = vel["us"].values
    vs_arr = vel["vs"].values
    xi = np.clip(np.round((binned["lon"].values - 90.0) / 0.5).astype(int), 0, NX - 1)
    yi = np.clip(np.round((binned["lat"].values + 15.0) / 0.5).astype(int), 0, NY - 1)
    ti = binned["t_idx"].values
    in_oc = ocean[yi, xi]
    mod_u = us_arr[ti, yi, xi]
    mod_v = vs_arr[ti, yi, xi]
    ok_m = in_oc & np.isfinite(mod_u) & np.isfinite(mod_v) & np.isfinite(binned["ve"].values) & np.isfinite(binned["vn"].values)

    obs_u = binned["ve"].values[ok_m]
    obs_v = binned["vn"].values[ok_m]
    m_u = mod_u[ok_m]
    m_v = mod_v[ok_m]
    drog = binned["drogue_on"].values[ok_m] >= 0.5

    def vel_stats(ou, ov, mu, mv):
        ru = float(np.corrcoef(ou, mu)[0, 1])
        rv = float(np.corrcoef(ov, mv)[0, 1])
        osp = np.hypot(ou, ov)
        msp = np.hypot(mu, mv)
        rmse = float(np.sqrt(np.mean((ou - mu) ** 2 + (ov - mv) ** 2)))
        bias_sp = float(np.mean(msp - osp))
        return {
            "n_samples": int(len(ou)),
            "r_u": round(ru, 3), "r_v": round(rv, 3),
            "obs_mean_speed": round(float(np.mean(osp)), 3),
            "mod_mean_speed": round(float(np.mean(msp)), 3),
            "vector_rmse_ms": round(rmse, 3),
            "speed_bias_ms": round(bias_sp, 3),
        }

    vs_all = vel_stats(obs_u, obs_v, m_u, m_v)
    vs_drog = vel_stats(obs_u[drog], obs_v[drog], m_u[drog], m_v[drog]) if drog.sum() > 10 else {}
    vs_undrog = vel_stats(obs_u[~drog], obs_v[~drog], m_u[~drog], m_v[~drog]) if (~drog).sum() > 10 else {}

    # 3. 5-day Lagrangian displacement validation:
    # For consecutive 5-day slices (t_idx -> t_idx + 1) of the same drifter,
    # advect from observed start (lon0, lat0) using 5-day RK4 on us[t_idx], vs[t_idx]
    binned = binned.sort_values(["drifter_id", "t_idx"]).reset_index(drop=True)
    obs_disp_km, mod_disp_km, sep_err_km = [], [], []
    dt_step = 6.0 * 3600.0
    nsteps = 20
    for did, grp in binned.groupby("drifter_id"):
        if len(grp) < 2:
            continue
        tids = grp["t_idx"].values
        lons = grp["lon"].values
        lats = grp["lat"].values
        for k in range(len(grp) - 1):
            if tids[k + 1] - tids[k] != 1:
                continue
            lo0, la0 = lons[k], lats[k]
            lo1, la1 = lons[k + 1], lats[k + 1]
            yi0 = int(np.clip(round((la0 + 15.0) / 0.5), 0, NY - 1))
            xi0 = int(np.clip(round((lo0 - 90.0) / 0.5), 0, NX - 1))
            if not ocean[yi0, xi0]:
                continue
            # Simple RK4 advection over 5 days on slice tids[k]
            u_sl = np.nan_to_num(us_arr[tids[k]])
            v_sl = np.nan_to_num(vs_arr[tids[k]])
            x, y = lo0, la0
            for _ in range(nsteps):
                def svel(xx, yy):
                    jj = int(np.clip(round((yy + 15.0) / 0.5), 0, NY - 1))
                    ii = int(np.clip(round((xx - 90.0) / 0.5), 0, NX - 1))
                    dx_deg = R_EARTH * np.cos(np.deg2rad(yy)) * np.deg2rad(1.0)
                    dy_deg = R_EARTH * np.deg2rad(1.0)
                    return u_sl[jj, ii] / max(dx_deg, 1e3), v_sl[jj, ii] / dy_deg
                k1x, k1y = svel(x, y)
                k2x, k2y = svel(x + 0.5 * dt_step * k1x, y + 0.5 * dt_step * k1y)
                k3x, k3y = svel(x + 0.5 * dt_step * k2x, y + 0.5 * dt_step * k2y)
                k4x, k4y = svel(x + dt_step * k3x, y + dt_step * k3y)
                x += dt_step * (k1x + 2 * k2x + 2 * k3x + k4x) / 6.0
                y += dt_step * (k1y + 2 * k2y + 2 * k3y + k4y) / 6.0
            d_obs = haversine_km(lo0, la0, lo1, la1)
            d_mod = haversine_km(lo0, la0, x, y)
            d_err = haversine_km(lo1, la1, x, y)
            if d_obs < 500.0:
                obs_disp_km.append(d_obs)
                mod_disp_km.append(d_mod)
                sep_err_km.append(d_err)

    obs_disp_km = np.array(obs_disp_km)
    mod_disp_km = np.array(mod_disp_km)
    sep_err_km = np.array(sep_err_km)

    val_out = {
        "aoml_vs_rads": {
            "r_u": round(ru_g, 3), "r_v": round(rv_g, 3), "vector_rmse_ms": round(rmse_g, 3)
        },
        "gdp_velocity_all": vs_all,
        "gdp_velocity_drogued": vs_drog,
        "gdp_velocity_undrogued": vs_undrog,
        "gdp_5day_displacement": {
            "n_pairs": int(len(obs_disp_km)),
            "obs_median_km": round(float(np.median(obs_disp_km)), 1) if len(obs_disp_km) else None,
            "mod_median_km": round(float(np.median(mod_disp_km)), 1) if len(mod_disp_km) else None,
            "obs_rms_disp_km": round(float(np.sqrt(np.mean(obs_disp_km ** 2))), 1) if len(obs_disp_km) else None,
            "mod_rms_disp_km": round(float(np.sqrt(np.mean(mod_disp_km ** 2))), 1) if len(mod_disp_km) else None,
            "sep_median_km": round(float(np.median(sep_err_km)), 1) if len(sep_err_km) else None,
            "sep_mean_km": round(float(np.mean(sep_err_km)), 1) if len(sep_err_km) else None,
            "disp_r": round(float(np.corrcoef(obs_disp_km, mod_disp_km)[0, 1]), 3) if len(obs_disp_km) > 2 else None,
        },
    }
    with open(os.path.join(OUT, "validation_r1.json"), "w", encoding="utf-8") as f:
        json.dump(val_out, f, indent=2)
    print("Saved validation_r1.json:", json.dumps(val_out, indent=2), flush=True)

    # Generate Figure 16: Independent GDP Drifter Validation (300 dpi)
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig_dir = os.path.join(ROOT, "4_Hasil HD Figure")
    os.makedirs(fig_dir, exist_ok=True)
    fig, axes = plt.subplots(1, 2, figsize=(12.5, 5.5))
    ax1, ax2 = axes
    ax1.scatter(obs_u, m_u, s=12, alpha=0.45, color="#2166ac", label=f"Zonal u (r={vs_all['r_u']:.2f})")
    ax1.scatter(obs_v, m_v, s=12, alpha=0.45, color="#b2182b", label=f"Meridional v (r={vs_all['r_v']:.2f})")
    lim = 1.2
    ax1.plot([-lim, lim], [-lim, lim], "k--", lw=1.2)
    ax1.set_xlim(-lim, lim); ax1.set_ylim(-lim, lim)
    ax1.set_xlabel("Observed GDP velocity (m s$^{-1}$)", fontsize=13)
    ax1.set_ylabel("Modeled surface velocity (m s$^{-1}$)", fontsize=13)
    ax1.set_title("(a)", loc="left", fontsize=14, fontweight="bold")
    ax1.legend(frameon=True, fontsize=11)
    ax1.grid(True, alpha=0.25)

    if len(obs_disp_km):
        ax2.scatter(obs_disp_km, mod_disp_km, s=14, alpha=0.5, color="#1b7837")
        dlim = min(350, max(float(np.percentile(obs_disp_km, 98)), float(np.percentile(mod_disp_km, 98))) * 1.1)
        ax2.plot([0, dlim], [0, dlim], "k--", lw=1.2)
        ax2.set_xlim(0, dlim); ax2.set_ylim(0, dlim)
        ax2.set_title("(b)", loc="left", fontsize=14, fontweight="bold")
    ax2.set_xlabel("Observed 5-day GDP displacement (km)", fontsize=13)
    ax2.set_ylabel("Modeled 5-day displacement (km)", fontsize=13)
    ax2.grid(True, alpha=0.25)
    fig.tight_layout()
    fig.savefig(os.path.join(fig_dir, "Figure_16_GDP_Validation.png"), dpi=300)
    plt.close(fig)
    print("Saved Figure_16_GDP_Validation.png", flush=True)


if __name__ == "__main__":
    main()
