#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
STEP 2 (R1) - LAGRANGIAN PROBABILISTIC TRANSPORT MODEL
Addresses all Reviewer 1 & 2 methodological points:
  1. N_PART = 30 particles/bin production runs + convergence test (8, 15, 30, 60)
     reporting center displacement (km) and peak C/C0 difference (%).
  2. Explicit open-boundary absorption & coastal beaching sink (beached mass
     removed: P_ji = N_{i->j} / N_PART, so colsum <= 1), PLUS mass-conserving
     coastal-reflection sensitivity test.
  3. Realistic seasonal-cycling 10-yr integration (DJF->MAM->JJA->SON) alongside
     stationary ANN and end-member DJF/JJA diagnostics.
  4. Non-circular H1 test: compares analytical Rc = sqrt(4*kappa/|D|) against
     empirical e-folding radius R_eff fitted directly to the 10-yr C field.
  5. Quantitative H2 test: DJF vs JJA center displacement (km), peak C/C0
     change (%), Jaccard hotspot overlap, and r / r^2.
  6. Probability-weighted median & mean backward arrival times (as well as
     1e-6 first-passage time) to each center.
"""
from __future__ import annotations
import json
import os
import time
import numpy as np
import xarray as xr
from scipy.ndimage import gaussian_filter, maximum_filter
from scipy.sparse import csr_matrix, save_npz

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "2_Pengolahan data")

RES = 0.5
LON = np.arange(90.0, 140.0 + RES / 2, RES)
LAT = np.arange(-15.0, 25.0 + RES / 2, RES)
NY, NX = len(LAT), len(LON)
N = NY * NX
R_EARTH = 6.371e6
T_DAYS = 5.0
DT_H = 6.0
KAPPA = 500.0
N_PART = 60
SEED = 20241121
D_THRESH = 0.004e-6  # s^-1 threshold for Rc reporting


def idx_of(i, j):
    return j * NX + i


def haversine_km(lon1, lat1, lon2, lat2):
    rlon1, rlat1, rlon2, rlat2 = map(np.deg2rad, [lon1, lat1, lon2, lat2])
    dlon = rlon2 - rlon1
    dlat = rlat2 - rlat1
    a = np.sin(dlat / 2.0) ** 2 + np.cos(rlat1) * np.cos(rlat2) * np.sin(dlon / 2.0) ** 2
    return 2.0 * (R_EARTH / 1000.0) * np.arcsin(np.sqrt(np.clip(a, 0.0, 1.0)))


def bilinear(arr, x, y):
    x0 = np.floor(x).astype(int)
    y0 = np.floor(y).astype(int)
    x1 = x0 + 1
    y1 = y0 + 1
    x0 = np.clip(x0, 0, NX - 1)
    x1 = np.clip(x1, 0, NX - 1)
    y0 = np.clip(y0, 0, NY - 1)
    y1 = np.clip(y1, 0, NY - 1)
    wx = x - x0
    wy = y - y0
    return (
        arr[y0, x0] * (1 - wx) * (1 - wy)
        + arr[y0, x1] * wx * (1 - wy)
        + arr[y1, x0] * (1 - wx) * wy
        + arr[y1, x1] * wx * wy
    )


def build_transition(u, v, ocean, rng, n_part=N_PART, remove_beached=True):
    """Build forward matrix P and backward matrix PB.
    If remove_beached=True: particles exiting open boundaries or hitting land
    are absorbed/removed, and P is normalized by n_part (total released) so
    beached mass is genuinely removed (colsum <= 1).
    If remove_beached=False: surviving particles are renormalized to colsum=1
    (coastal-retention sensitivity test).
    """
    ocean_ij = np.argwhere(ocean)
    m = len(ocean_ij)
    # Vectorized over ALL m * n_part particles at once!
    j0 = np.repeat(ocean_ij[:, 0], n_part)
    i0 = np.repeat(ocean_ij[:, 1], n_part)
    x = i0.astype(np.float64)
    y = j0.astype(np.float64)
    s0 = idx_of(i0, j0)
    alive = np.ones(len(x), dtype=bool)
    beached = np.zeros(len(x), dtype=bool)
    exited = np.zeros(len(x), dtype=bool)

    nsteps = int(T_DAYS * 24 / DT_H)
    dt = DT_H * 3600.0
    dx_m = R_EARTH * np.cos(np.deg2rad(LAT)) * np.deg2rad(RES)
    dy_m = R_EARTH * np.deg2rad(RES)

    def vel(xx, yy):
        jj = np.clip(np.round(yy).astype(int), 0, NY - 1)
        uu = np.nan_to_num(bilinear(u, xx, yy))
        vv = np.nan_to_num(bilinear(v, xx, yy))
        return uu / dx_m[jj], vv / dy_m

    for _ in range(nsteps):
        act = alive
        if not np.any(act):
            break
        xa, ya = x[act], y[act]
        k1x, k1y = vel(xa, ya)
        k2x, k2y = vel(xa + 0.5 * dt * k1x, ya + 0.5 * dt * k1y)
        k3x, k3y = vel(xa + 0.5 * dt * k2x, ya + 0.5 * dt * k2y)
        k4x, k4y = vel(xa + dt * k3x, ya + dt * k3y)
        xa = xa + dt * (k1x + 2 * k2x + 2 * k3x + k4x) / 6.0
        ya = ya + dt * (k1y + 2 * k2y + 2 * k3y + k4y) / 6.0

        jj = np.clip(np.round(ya).astype(int), 0, NY - 1)
        sx = np.sqrt(2.0 * KAPPA * dt) / dx_m[jj]
        sy = np.sqrt(2.0 * KAPPA * dt) / dy_m
        xa = xa + rng.normal(0.0, sx)
        ya = ya + rng.normal(0.0, sy)

        out = (xa < 0) | (xa > NX - 1) | (ya < 0) | (ya > NY - 1)
        xi = np.clip(np.round(xa).astype(int), 0, NX - 1)
        yi = np.clip(np.round(ya).astype(int), 0, NY - 1)
        land_hit = (~out) & (~ocean[yi, xi])

        idx_act = np.where(act)[0]
        if np.any(out):
            exited[idx_act[out]] = True
            alive[idx_act[out]] = False
        if np.any(land_hit):
            beached[idx_act[land_hit]] = True
            alive[idx_act[land_hit]] = False
        keep = ~(out | land_hit)
        x[idx_act[keep]] = xa[keep]
        y[idx_act[keep]] = ya[keep]

    xi = np.clip(np.round(x).astype(int), 0, NX - 1)
    yi = np.clip(np.round(y).astype(int), 0, NY - 1)
    ok = alive & ocean[yi, xi]
    src = s0[ok]
    dst = idx_of(xi[ok], yi[ok])

    data = np.ones(len(src), dtype=np.float32)
    P_raw = csr_matrix((data, (dst, src)), shape=(N, N))
    if remove_beached:
        P = P_raw.multiply(1.0 / float(n_part)).tocsr()
    else:
        cs = np.asarray(P_raw.sum(axis=0)).ravel()
        cs[cs == 0] = 1.0
        P = P_raw.multiply(1.0 / cs).tocsr()

    # Backward matrix PB: normalized over origins for each destination
    PB_raw = csr_matrix((data, (src, dst)), shape=(N, N))
    csb = np.asarray(PB_raw.sum(axis=0)).ravel()
    csb[csb == 0] = 1.0
    PB = PB_raw.multiply(1.0 / csb).tocsr()

    stats = {
        "total_released": int(len(x)),
        "survived_frac": float(ok.mean()),
        "beached_frac": float(beached.mean()),
        "exited_frac": float(exited.mean()),
        "mean_destinations": float(P.getnnz() / max(m, 1)),
    }
    return P, PB, stats


def run_forward(P, ocean, years, normalize_surviving=True, continuous_source=True):
    """Iterate C(t+T) = P C(t) + S on ocean bins.
    When continuous_source=True (default for open/beaching-sink operator),
    S = 1/73 per 5-day step (unit annual input per ocean bin) so total mass
    approaches a true physical steady state balancing input against beaching
    and open-boundary export."""
    C = np.zeros(N, dtype=np.float64)
    oc = ocean.ravel()
    C[oc] = 1.0
    S = np.zeros(N, dtype=np.float64)
    if continuous_source:
        S[oc] = T_DAYS / 365.25
    M0 = C.sum()
    spy = 365.25 / T_DAYS
    snaps = {}
    mass_frac = {}
    t = 0
    for yr in years:
        target = int(round(yr * spy))
        while t < target:
            C = P.dot(C) + S
            t += 1
        mf = float(C.sum() / M0)
        mass_frac[yr] = mf
        Cout = C.copy()
        if normalize_surviving and mf > 0:
            mean_oc = float(Cout[oc].mean())
            if mean_oc > 0:
                Cout[oc] /= mean_oc
        snaps[yr] = Cout.astype(np.float32)
    return snaps, mass_frac


def run_forward_seasonal_cycle(P_dict, ocean, years, normalize_surviving=True, continuous_source=True):
    """Realistic seasonal-cycling 10-yr integration:
    18 DJF steps -> 18 MAM steps -> 18 JJA steps -> 19 SON steps = 73 steps/yr."""
    C = np.zeros(N, dtype=np.float64)
    oc = ocean.ravel()
    C[oc] = 1.0
    S = np.zeros(N, dtype=np.float64)
    if continuous_source:
        S[oc] = T_DAYS / 365.25
    M0 = C.sum()
    seq = [("DJF", 18), ("MAM", 18), ("JJA", 18), ("SON", 19)]
    snaps = {}
    mass_frac = {}
    max_yr = max(years)
    for yr in range(1, max_yr + 1):
        for tag, nst in seq:
            Pt = P_dict[tag]
            for _ in range(nst):
                C = Pt.dot(C) + S
        if yr in years:
            mf = float(C.sum() / M0)
            mass_frac[yr] = mf
            Cout = C.copy()
            if normalize_surviving and mf > 0:
                mean_oc = float(Cout[oc].mean())
                if mean_oc > 0:
                    Cout[oc] /= mean_oc
            snaps[yr] = Cout.astype(np.float32)
    return snaps, mass_frac


def find_centers(field, ocean, threshold_frac=0.04, min_sep=5, edge=4, max_k=5):
    f = np.full((NY, NX), np.nan, np.float32)
    f[ocean] = np.asarray(field).reshape(NY, NX)[ocean]
    sm = gaussian_filter(np.nan_to_num(f), 1.2)
    interior = ocean.copy()
    interior[:edge, :] = False
    interior[-edge:, :] = False
    interior[:, :edge] = False
    interior[:, -edge:] = False
    mx = maximum_filter(sm, size=2 * min_sep + 1)
    raw = np.nan_to_num(np.asarray(field, dtype=float).reshape(NY, NX))
    smax = float(np.nanmax(sm[interior])) if interior.any() else 1.0
    rmax = float(np.nanmax(raw[interior])) if interior.any() else 1.0
    cand = (sm >= mx) & (sm >= threshold_frac * smax) & interior
    cand &= raw > 0.05 * rmax
    coords = np.argwhere(cand)
    order = np.argsort(sm[cand])[::-1]
    coords = coords[order]
    keep = []
    for (j, i) in coords:
        if all((j - cj) ** 2 + (i - ci) ** 2 > min_sep ** 2 for cj, ci in keep):
            keep.append((int(j), int(i)))
        if len(keep) >= max_k:
            break
    return keep, sm


def empirical_efolding_km(C2d, ocean, j0, i0):
    """Non-circular H1 metric: measure the actual e-folding radius R_eff (km)
    of the 10-yr concentration hotspot around (j0, i0) where C falls to
    C_bg + (C_peak - C_bg) / e."""
    c_peak = float(C2d[j0, i0])
    c_bg = float(np.nanmedian(C2d[ocean]))
    target = c_bg + (c_peak - c_bg) / np.e
    yy, xx = np.mgrid[0:NY, 0:NX]
    dist = haversine_km(LON[i0], LAT[j0], LON[xx], LAT[yy])
    # Radial bins of 55 km (~0.5 deg) up to 900 km
    radii = np.arange(0, 950, 55.0)
    prof = []
    rmid = []
    for r0, r1 in zip(radii[:-1], radii[1:]):
        m = (dist >= r0) & (dist < r1) & ocean
        if m.any():
            prof.append(float(np.nanmean(C2d[m])))
            rmid.append(0.5 * (r0 + r1))
    prof = np.array(prof)
    rmid = np.array(rmid)
    below = np.where(prof <= target)[0]
    if len(below) > 0:
        idx = below[0]
        if idx == 0:
            return float(rmid[0])
        # Linear interpolation
        p0, p1 = prof[idx - 1], prof[idx]
        r0, r1 = rmid[idx - 1], rmid[idx]
        if p0 != p1:
            return float(r0 + (target - p0) * (r1 - r0) / (p1 - p0))
        return float(r1)
    return float(rmid[-1]) if len(rmid) else np.nan


def backward_arrival(pb_dict, centers, ocean):
    """Compute both first-passage time (1e-6 threshold) and probability-weighted
    median/mean arrival time by propagating an absorbing-target backward chain
    under realistic reversed seasonal cycling (SON -> JJA -> MAM -> DJF)."""
    spy = 365.25 / T_DAYS
    maxit = int(12 * spy)
    seq_b = [("SON", 19), ("JJA", 18), ("MAM", 18), ("DJF", 18)]
    # Flatten 12-year backward sequence of PB operators
    pb_seq = []
    for _ in range(12):
        for tag, nst in seq_b:
            pb_seq.extend([pb_dict[tag]] * nst)

    k_n = len(centers)
    first_pass = np.full((k_n, N), np.nan, np.float32)
    med_arrival = np.full((k_n, N), np.nan, np.float32)
    mean_arrival = np.full((k_n, N), np.nan, np.float32)

    for k, (j, i) in enumerate(centers):
        c_idx = idx_of(i, j)
        CB_fp = np.zeros(N, dtype=np.float64)
        CB_fp[c_idx] = 1.0
        tt_fp = np.zeros(N, dtype=np.int32)
        for it in range(1, min(maxit, len(pb_seq)) + 1):
            CBn = pb_seq[it - 1].dot(CB_fp)
            new = (CBn > 1e-6) & (tt_fp == 0)
            tt_fp[new] = it
            CB_fp = CBn
            if it > 200 and not np.any(new):
                break
        first_pass[k] = np.where(tt_fp > 0, tt_fp * T_DAYS, np.nan)

        # Absorbing arrival distribution over 8 years
        CB_abs = np.zeros(N, dtype=np.float64)
        CB_abs[c_idx] = 1.0
        cum_p = np.zeros(N, dtype=np.float64)
        weighted_t = np.zeros(N, dtype=np.float64)
        steps_arr, probs_arr = [], []
        n_abs = min(int(8 * spy), len(pb_seq))
        for it in range(1, n_abs + 1):
            CBn = pb_seq[it - 1].dot(CB_abs)
            CBn[c_idx] = 0.0
            cum_p += CBn
            weighted_t += (it * T_DAYS) * CBn
            if it <= 73 or it % 5 == 0:
                steps_arr.append(it * T_DAYS)
                probs_arr.append(cum_p.copy())
            CB_abs = CBn

        reach = cum_p > 1e-4
        mean_arrival[k, reach] = (weighted_t[reach] / cum_p[reach]).astype(np.float32)
        if probs_arr:
            P_stack = np.stack(probs_arr, axis=0)
            t_stack = np.array(steps_arr)
            tot = cum_p[reach]
            half_idx = np.argmax(P_stack[:, reach] >= 0.5 * tot[None, :], axis=0)
            med_arrival[k, reach] = t_stack[half_idx].astype(np.float32)

    return first_pass, med_arrival, mean_arrival


def main():
    t0 = time.time()
    fld = xr.open_dataset(os.path.join(OUT, "IMC_seasonal_fields.nc"))
    ocean = np.load(os.path.join(OUT, "ocean_mask.npy"))
    rng = np.random.default_rng(SEED)

    # 1. Build transition matrices for ANN, DJF, MAM, JJA, SON (beached mass removed)
    matrices = {}
    pb_matrices = {}
    trans_stats = {}
    for tag in ["ANN", "DJF", "MAM", "JJA", "SON"]:
        print(f"Building transition matrix {tag} (N_PART={N_PART}, beached removed) ...", flush=True)
        u = fld[f"us_{tag}"].values.astype(np.float64)
        v = fld[f"vs_{tag}"].values.astype(np.float64)
        u[~ocean] = 0.0
        v[~ocean] = 0.0
        P, PB, st = build_transition(u, v, ocean, rng, n_part=N_PART, remove_beached=True)
        matrices[tag] = P
        pb_matrices[tag] = PB
        trans_stats[tag] = st
        save_npz(os.path.join(OUT, f"P_{tag}.npz"), P)
        save_npz(os.path.join(OUT, f"PB_{tag}.npz"), PB)
        print(f"  {tag}: survived={st['survived_frac']*100:.1f}%, beached={st['beached_frac']*100:.1f}%, "
              f"exited={st['exited_frac']*100:.1f}%, mean_dst={st['mean_destinations']:.1f}", flush=True)

    # 2. Forward integrations: ANN, CYC (seasonal cycling), DJF, JJA
    results = {}
    mass_logs = {}
    for tag in ["ANN", "DJF", "JJA"]:
        snaps, mf = run_forward(matrices[tag], ocean, [1, 3, 10], normalize_surviving=True)
        mass_logs[tag] = mf
        for yr, C in snaps.items():
            f2 = np.where(ocean, C.reshape(NY, NX), 0.0)
            fs = gaussian_filter(f2, 0.8)
            fs[~ocean] = 0.0
            results[f"C_{tag}_{yr}y"] = fs.astype(np.float32)

    snaps_cyc, mf_cyc = run_forward_seasonal_cycle(matrices, ocean, [1, 3, 10], normalize_surviving=True)
    mass_logs["CYC"] = mf_cyc
    for yr, C in snaps_cyc.items():
        f2 = np.where(ocean, C.reshape(NY, NX), 0.0)
        fs = gaussian_filter(f2, 0.8)
        fs[~ocean] = 0.0
        results[f"C_CYC_{yr}y"] = fs.astype(np.float32)

    # 3. Sensitivity: coastal-retention (remove_beached=False) on ANN
    P_ret, _, _ = build_transition(
        np.where(ocean, fld["us_ANN"].values, 0.0),
        np.where(ocean, fld["vs_ANN"].values, 0.0),
        ocean, np.random.default_rng(SEED + 1), n_part=N_PART, remove_beached=False
    )
    snaps_ret, _ = run_forward(P_ret, ocean, [10], normalize_surviving=True)
    f_ret = gaussian_filter(np.where(ocean, snaps_ret[10].reshape(NY, NX), 0.0), 0.8)
    f_ret[~ocean] = 0.0
    results["C_ANN_retained_10y"] = f_ret.astype(np.float32)

    # 4. Identify top 5 accumulation centers from realistic seasonal-cycling 10-yr field
    C10 = results["C_CYC_10y"]
    centers, _ = find_centers(C10, ocean)
    print("Centers (CYC 10y):", [(float(LAT[j]), float(LON[i]), round(float(C10[j, i]), 2)) for j, i in centers], flush=True)

    # 5. Particle-count convergence test (8, 15, 30, 60 vs 120) on ANN
    conv_test = {}
    u_ann = np.where(ocean, fld["us_ANN"].values.astype(np.float64), 0.0)
    v_ann = np.where(ocean, fld["vs_ANN"].values.astype(np.float64), 0.0)
    fields_np = {}
    for np_cnt in [8, 15, 30, 60, 120]:
        Pn, _, _ = build_transition(u_ann, v_ann, ocean, np.random.default_rng(SEED + np_cnt), n_part=np_cnt, remove_beached=True)
        sn, _ = run_forward(Pn, ocean, [10], normalize_surviving=True)
        fn = gaussian_filter(np.where(ocean, sn[10].reshape(NY, NX), 0.0), 0.8)
        fn[~ocean] = 0.0
        fields_np[np_cnt] = fn
    ref_hi = fields_np[120]
    ref_centers, _ = find_centers(ref_hi, ocean)
    for np_cnt in [8, 15, 30, 60]:
        f_cur = fields_np[np_cnt]
        interior_oc = ocean.copy()
        interior_oc[:4, :] = False; interior_oc[-4:, :] = False
        interior_oc[:, :4] = False; interior_oc[:, -4:] = False
        ok_c = interior_oc & (f_cur > 1e-6) & (ref_hi > 1e-6)
        r_corr = float(np.corrcoef(np.log10(f_cur[ok_c]), np.log10(ref_hi[ok_c]))[0, 1])
        cur_c, _ = find_centers(f_cur, ocean)
        disps = []
        peak_diffs = []
        for (j, i) in cur_c:
            d_all = [haversine_km(LON[i], LAT[j], LON[ri], LAT[rj]) for (rj, ri) in ref_centers]
            k_near = int(np.argmin(d_all))
            disps.append(d_all[k_near])
            rj, ri = ref_centers[k_near]
            peak_diffs.append(abs(float(f_cur[j, i]) - float(ref_hi[rj, ri])) / max(float(ref_hi[rj, ri]), 1e-6) * 100.0)
        conv_test[str(np_cnt)] = {
            "corr_vs_120": round(r_corr, 4),
            "mean_center_disp_km": round(float(np.mean(disps)), 1),
            "max_center_disp_km": round(float(np.max(disps)), 1),
            "mean_peak_diff_pct": round(float(np.mean(peak_diffs)), 1),
        }
    print("Convergence test (vs 120):", conv_test, flush=True)

    # 6. Rc = sqrt(4 kappa / |D|) masked where |D| < D_THRESH
    D = fld["divergence_ANN"].values
    Ds = gaussian_filter(np.nan_to_num(D), 1.5)
    Rc = np.full((NY, NX), np.nan, dtype=np.float32)
    valid_D = ocean & (np.abs(Ds) >= D_THRESH)
    Rc[valid_D] = np.sqrt(4.0 * KAPPA / np.abs(Ds[valid_D]))

    # Center properties: annulus D, analytical Rc (NaN if divergent/weak), empirical R_eff
    Rc_c, D_c, Reff_c = [], [], []
    yy, xx = np.mgrid[0:NY, 0:NX]
    for (j, i) in centers:
        r2 = (yy - j) ** 2 + (xx - i) ** 2
        ring = (r2 >= 1.0) & (r2 <= 9.0) & ocean
        dmean = float(np.nanmean(Ds[ring])) if ring.any() else np.nan
        D_c.append(dmean)
        if np.isfinite(dmean) and dmean < -D_THRESH:
            Rc_c.append(float(np.sqrt(4.0 * KAPPA / abs(dmean)) / 1000.0))
        else:
            Rc_c.append(np.nan)
        Reff_c.append(empirical_efolding_km(C10, ocean, j, i))

    # 7. H2 quantitative DJF vs JJA comparison
    c_djf = results["C_DJF_10y"]
    c_jja = results["C_JJA_10y"]
    ok_log = ocean & (c_djf > 1e-6) & (c_jja > 1e-6)
    r_djf_jja = float(np.corrcoef(np.log10(c_djf[ok_log]), np.log10(c_jja[ok_log]))[0, 1])
    mask_djf = ocean & (c_djf > 5.0)
    mask_jja = ocean & (c_jja > 5.0)
    jaccard = float((mask_djf & mask_jja).sum() / max((mask_djf | mask_jja).sum(), 1))
    djf_c, _ = find_centers(c_djf, ocean, max_k=3)
    jja_c, _ = find_centers(c_jja, ocean, max_k=3)
    djf_top = (LAT[djf_c[0][0]], LON[djf_c[0][1]]) if djf_c else (np.nan, np.nan)
    jja_top = (LAT[jja_c[0][0]], LON[jja_c[0][1]]) if jja_c else (np.nan, np.nan)
    top_shift_km = float(haversine_km(djf_top[1], djf_top[0], jja_top[1], jja_top[0]))

    # 8. Backward arrival times (seasonal-cycling PB)
    fp_arr, med_arr, mean_arr = backward_arrival(pb_matrices, centers, ocean)
    with np.errstate(invalid="ignore"):
        min_fp = np.nanmin(fp_arr, axis=0)
        min_med = np.nanmin(med_arr, axis=0)
        min_mean = np.nanmin(mean_arr, axis=0)
    src_index = np.full(N, np.nan, dtype=np.float32)
    ok_mean = np.isfinite(min_mean)
    src_index[ok_mean] = np.nanargmin(np.where(ok_mean, mean_arr, np.inf), axis=0)[ok_mean].astype(np.float32)

    # Save NetCDF
    ds = xr.Dataset()
    ds = ds.assign_coords(lat=LAT, lon=LON)
    for k_name, val in results.items():
        ds[k_name] = (("lat", "lon"), val.astype(np.float32))
    ds["Rc"] = (("lat", "lon"), Rc)
    ds["divergence_smooth"] = (("lat", "lon"), Ds.astype(np.float32))
    ds["min_arrival_days"] = (("lat", "lon"), min_fp.reshape(NY, NX).astype(np.float32))
    ds["median_arrival_days"] = (("lat", "lon"), min_med.reshape(NY, NX).astype(np.float32))
    ds["source_index"] = (("lat", "lon"), src_index.reshape(NY, NX).astype(np.float32))
    for k in range(len(centers)):
        ds[f"arrival_med_center_{k+1}"] = (("lat", "lon"), med_arr[k].reshape(NY, NX).astype(np.float32))
    ds["center_lat"] = ("center", [float(LAT[j]) for j, _ in centers])
    ds["center_lon"] = ("center", [float(LON[i]) for _, i in centers])
    ds["center_C"] = ("center", [float(C10[j, i]) for j, i in centers])
    ds["center_C_ret"] = ("center", [float(results["C_ANN_retained_10y"][j, i]) for j, i in centers])
    ds["center_Rc_km"] = ("center", Rc_c)
    ds["center_Reff_km"] = ("center", Reff_c)
    ds["center_D"] = ("center", D_c)
    ds.attrs = {"T_days": T_DAYS, "kappa_m2s": KAPPA, "n_particles_per_bin": N_PART, "period": "2022-2025"}
    ds.to_netcdf(os.path.join(OUT, "IMC_model_results.nc"))

    # Save summary stats JSON
    summary = {
        "centers": [[float(LON[i]), float(LAT[j])] for j, i in centers],
        "peak_C_CYC": [round(float(C10[j, i]), 2) for j, i in centers],
        "peak_C_retained": [round(float(results["C_ANN_retained_10y"][j, i]), 2) for j, i in centers],
        "Rc_km": [round(x, 1) if np.isfinite(x) else None for x in Rc_c],
        "Reff_km": [round(x, 1) if np.isfinite(x) else None for x in Reff_c],
        "D_u6": [round(x * 1e6, 3) for x in D_c],
        "center_med_transit_days": [round(float(np.nanmedian(med_arr[k][ocean.ravel()])), 1) for k in range(len(centers))],
        "global_med_arrival_days": round(float(np.nanmedian(min_med[ocean.ravel()])), 1),
        "global_fp_min_days": round(float(np.nanmin(min_fp[ocean.ravel()])), 1),
        "global_fp_max_days": round(float(np.nanmax(min_fp[ocean.ravel()])), 1),
        "djf_jja_r": round(r_djf_jja, 3),
        "djf_jja_r2": round(r_djf_jja ** 2, 3),
        "djf_jja_jaccard_gt5": round(jaccard, 3),
        "djf_jja_top_shift_km": round(top_shift_km, 1),
        "max_DJF": round(float(c_djf[ocean].max()), 2),
        "max_JJA": round(float(c_jja[ocean].max()), 2),
        "max_CYC": round(float(C10[ocean].max()), 2),
        "frac_gt5_CYC": round(float((C10[ocean] > 5.0).mean() * 100.0), 2),
        "frac_lt01_CYC": round(float((C10[ocean] < 0.1).mean() * 100.0), 2),
        "trans_stats": trans_stats,
        "mass_logs": mass_logs,
        "conv_test": conv_test,
    }
    with open(os.path.join(OUT, "stats_r1.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)
    print(f"Done in {time.time()-t0:.1f}s. Saved IMC_model_results.nc & stats_r1.json", flush=True)


if __name__ == "__main__":
    main()
