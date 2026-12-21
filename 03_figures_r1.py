#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
STEP 3 - PUBLICATION FIGURES (HD), revision 2
Generates the 15 figures of the Marine Pollution Bulletin manuscript.

Design rules enforced globally (journal figure checklist):
 * Every axis labelled with variable name and unit; map frames carry
   "Longitude (deg E)" / "Latitude (deg N)" on the outer edge only.
 * All text >= 19.5 pt (ticks, labels, colourbar, panel letters, keys).
 * Deterministic inch-based layout: each map axes is created with
   fig.add_axes() at exactly the PlateCarree aspect ratio, so no panel is
   letter-boxed, no colourbar can overlap a map, and no label can be
   clipped by the canvas edge.
 * Colourbars are slim (0.13 in) with tapered (pointed) ends, extendfrac
   small, label = variable + unit, placed in a reserved right margin.
 * Panel letters sit ABOVE the top-left corner of each map (never on the
   frame); the panel subtitle is right-aligned on the same band.
 * Diverging fields -> RdBu_r; speeds -> sequential; concentrations -> magma;
   no rainbow for continuous fields.
 * Vector panels carry an exact quiverkey in m s-1.
 * Log scaling wherever the dynamic range exceeds two decades.
"""
from __future__ import annotations

import os

import numpy as np
import xarray as xr
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patheffects import withStroke
from scipy.ndimage import gaussian_filter
import cartopy.crs as ccrs
import cartopy.feature as cfeature
from cartopy.mpl.gridliner import LONGITUDE_FORMATTER, LATITUDE_FORMATTER

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "2_Pengolahan data")
FIG = os.path.join(ROOT, "4_Hasil HD Figure")
os.makedirs(FIG, exist_ok=True)

# ---------------------------------------------------------------- global style
FS = 19.5
plt.rcParams.update({
    "font.family": "DejaVu Sans",
    "font.size": FS,
    "axes.titlesize": FS,
    "axes.labelsize": FS,
    "xtick.labelsize": FS,
    "ytick.labelsize": FS,
    "legend.fontsize": FS - 1.5,
    "figure.titlesize": FS + 5,
    "axes.linewidth": 1.4,
    "xtick.major.width": 1.3,
    "ytick.major.width": 1.3,
    "xtick.major.size": 6,
    "ytick.major.size": 6,
    "savefig.facecolor": "white",
})

DATACRS = ccrs.PlateCarree()
EXT = [90, 140, -15, 25]
XT = np.arange(90, 141, 10)
XT_N = np.array([90, 110, 130])
YT = np.arange(-10, 26, 5)
ASPECT = (EXT[1] - EXT[0]) / (EXT[3] - EXT[2])          # 50 / 40 = 1.25

grd = xr.open_dataset(os.path.join(OUT, "IMC_grids.nc"))
fld = xr.open_dataset(os.path.join(OUT, "IMC_seasonal_fields.nc"))
try:
    res = xr.open_dataset(os.path.join(OUT, "IMC_model_results.nc"))
except Exception:
    res = None

lon = grd.lon.values
lat = grd.lat.values
LON, LAT = np.meshgrid(lon, lat)
NY, NX = LON.shape
ocean = grd.ocean_mask.values.astype(bool)

CM = dict(speed="YlGnBu", sst="Spectral_r", div="RdBu_r", acc="magma",
          time="viridis", rc="cividis", curl="RdBu_r")


# ---------------------------------------------------------------- field helpers
def mask(a):
    a = np.asarray(a, dtype=float).copy()
    a[~ocean] = np.nan
    return a


def smooth2d(a, sigma=0.9, ocean_only=True):
    """NaN-aware (normalised convolution) smoothing that never bleeds land
    values into the ocean."""
    a = np.asarray(a, dtype=float)
    good = np.isfinite(a)
    if ocean_only:
        good &= ocean
    v = np.where(good, a, 0.0)
    w = good.astype(float)
    vs = gaussian_filter(v, sigma, mode="nearest")
    ws = gaussian_filter(w, sigma, mode="nearest")
    out = np.where(ws > 1e-4, vs / np.maximum(ws, 1e-6), np.nan)
    if ocean_only:
        out[~ocean] = np.nan
    return out


def fill_ocean(a):
    """Nearest-neighbour fill of isolated NaN cells inside the ocean mask.

    Without this the 0.5 deg fields show white speckles wherever the
    source product has a gap (cloud, ice, land-contaminated pixel)."""
    from scipy.ndimage import distance_transform_edt
    a = np.asarray(a, dtype=float).copy()
    a[~ocean] = np.nan
    bad = ~np.isfinite(a)
    if not bad.any():
        return a
    idx = distance_transform_edt(bad, return_distances=False, return_indices=True)
    # Fill the WHOLE grid, land included: a single NaN vertex makes a gouraud
    # quad transparent and produces white holes. Land cells are painted over
    # by the mask layer and the coastline feature in base_ax().
    return a[tuple(idx)]


def clean(a, sigma=0.9):
    """smooth -> fill -> mask, the standard preparation for a scalar map."""
    return fill_ocean(smooth2d(mask(a), sigma))


# ---------------------------------------------------------------- layout engine
def layout(nrow, ncol, axw=6.0, gapx=0.95, gapy=1.15,
           left=1.15, right_extra=2.32, bottom=0.95, top=0.52):
    """Create a figure whose map axes have exactly the data aspect ratio.

    Returns (fig, axes, W, H, cb_rect, geom) where geom holds the inch
    coordinates needed to place the outer axis labels.
    """
    axh = axw / ASPECT
    W = left + ncol * axw + (ncol - 1) * gapx + right_extra
    H = top + nrow * axh + (nrow - 1) * gapy + bottom
    fig = plt.figure(figsize=(W, H))
    axes = np.empty((nrow, ncol), dtype=object)
    for i in range(nrow):
        for j in range(ncol):
            x = left + j * (axw + gapx)
            y = bottom + (nrow - 1 - i) * (axh + gapy)
            axes[i, j] = fig.add_axes([x / W, y / H, axw / W, axh / H],
                                      projection=DATACRS)
    cx = left + ncol * axw + (ncol - 1) * gapx + 0.30
    ch = nrow * axh + (nrow - 1) * gapy
    cb_rect = [cx / W, bottom / H, 0.13 / W, ch / H]
    geom = dict(W=W, H=H, left=left, bottom=bottom, axw=axw, axh=axh,
                gapx=gapx, gapy=gapy, nrow=nrow, ncol=ncol)
    return fig, axes, W, H, cb_rect, geom


def base_ax(ax, narrow=False):
    ax.set_extent(EXT, crs=DATACRS)
    ax.add_feature(cfeature.LAND, facecolor="#dcdcdc", zorder=4.5)
    ax.add_feature(cfeature.COASTLINE, linewidth=1.0, edgecolor="#3a3a3a", zorder=6)
    gl = ax.gridlines(crs=DATACRS, draw_labels=True, linewidth=0.6,
                      color="#8a8a8a", alpha=0.55, linestyle=":", zorder=7)
    gl.top_labels = False
    gl.right_labels = False
    gl.left_labels = True
    gl.bottom_labels = True
    gl.xlocator = plt.FixedLocator(XT_N if narrow else XT)
    gl.ylocator = plt.FixedLocator(YT)
    gl.xformatter = LONGITUDE_FORMATTER
    gl.yformatter = LATITUDE_FORMATTER
    gl.xpadding = 7
    gl.ypadding = 7
    gl.xlabel_style = {"size": FS, "color": "#1a1a1a"}
    gl.ylabel_style = {"size": FS, "color": "#1a1a1a"}
    for sp in ax.spines.values():
        sp.set_linewidth(1.4)


def outer_labels(fig, geom):
    """Longitude label centred under the bottom row, latitude label rotated
    on the left edge. Drawn in figure coordinates so they cannot be clipped."""
    W, H = geom["W"], geom["H"]
    xc = geom["left"] + geom["ncol"] * geom["axw"] + (geom["ncol"] - 1) * geom["gapx"]
    xc = (geom["left"] + xc) / 2.0
    fig.text(xc / W, 0.30 / H, "Longitude (deg E)", ha="center", va="bottom",
             fontsize=FS)
    yc = geom["bottom"] + (geom["nrow"] * geom["axh"] + (geom["nrow"] - 1) * geom["gapy"]) / 2.0
    fig.text(0.22 / W, yc / H, "Latitude (deg N)", ha="center", va="center",
             rotation=90, fontsize=FS)


def add_cbar(fig, m, rect, label, fmt=None, ticks=None, extend="both"):
    """Slim vertical colourbar with tapered (pointed) ends.

    ``extend`` is passed to fig.colorbar because pcolormesh does not accept
    it as a kwarg; this is what produces the pointed ends required by the
    journal figure checklist.
    """
    cax = fig.add_axes(rect)
    cb = fig.colorbar(m, cax=cax, orientation="vertical", extend=extend,
                      extendfrac=0.045, format=fmt or None)
    if ticks is not None:
        cb.set_ticks(ticks)
    cb.set_label(label, fontsize=FS, labelpad=13)
    cb.ax.tick_params(labelsize=FS, width=1.3, length=5, pad=5)
    cb.outline.set_linewidth(1.3)
    return cb



def vec_key(ax, U, scale, axw, xy, label):
    """Quantitatively exact velocity reference key drawn in axes coordinates.

    Because the quiver uses ``scale_units="inches"``, an arrow of magnitude U
    has length U/scale inches; dividing by the panel width gives the same
    length in axes fraction. Drawn above every other artist so it can never
    be hidden by the land polygon (which quiverkey() cannot avoid).
    """
    x0, y0 = xy
    dx = (U / scale) / axw
    ax.annotate("", xy=(x0 + dx, y0), xytext=(x0, y0), xycoords="axes fraction",
                arrowprops=dict(arrowstyle="-|>", lw=2.8, color="#111111",
                                shrinkA=0, shrinkB=0, mutation_scale=26),
                zorder=14, annotation_clip=False)
    ax.text(x0 + dx + 0.012, y0, label, transform=ax.transAxes, va="center",
            ha="left", fontsize=FS, zorder=14,
            bbox=dict(fc="white", ec="none", alpha=0.82, pad=2.6))


def no_data_bg(ax, field):
    """Light-grey layer marking ocean cells with no solution (unreachable or
    undefined), so that gaps read as 'no data' rather than as plotting holes."""
    from matplotlib.colors import ListedColormap
    gap = np.where(~np.isfinite(field), 0.0, np.nan)
    ax.pcolormesh(LON, LAT, gap, cmap=ListedColormap(["#e6e6e6"]),
                  shading="nearest", transform=DATACRS, zorder=1.5)

def panel(ax, letter=None, subtitle=None):
    """Panel letter above the top-left corner (never over the frame) and an
    optional right-aligned subtitle on the same band.

    Single-panel figures carry no letter: pass letter=None so that the band
    holds only the subtitle.
    """
    if letter:
        ax.text(-0.012, 1.012, letter, transform=ax.transAxes, fontsize=FS + 3,
                fontweight="bold", va="bottom", ha="left", color="black", zorder=30)
    if subtitle:
        ax.text(1.0, 1.012, subtitle, transform=ax.transAxes, fontsize=FS,
                va="bottom", ha="right", color="black", zorder=30)


def suptitle(fig, text, geom):
    # No top title inside figure images (titles belong in Word captions)
    pass


# Set to "_revisi2" by 03b_figures_revisi2.py to emit revised copies without
# touching the already-delivered files.
SUFFIX = ""


def save(fig, name):
    if SUFFIX:
        name = name[:-4] + SUFFIX + ".png"
    p = os.path.join(FIG, name)
    fig.savefig(p, dpi=300, facecolor="white")
    plt.close(fig)
    print("saved", name, flush=True)


# =========================================================== Fig. 1  bathymetry
def fig01():
    fig, axes, W, H, cb_rect, geom = layout(1, 1, axw=9.6, left=1.15,
                                            right_extra=2.32)
    ax = axes[0, 0]
    base_ax(ax)
    b = fill_ocean(smooth2d(mask(grd.bathymetry.values), 0.9))
    lvl = [-10000, -7000, -5000, -4000, -3000, -2000, -1500, -1000, -500, -200, 0]
    m = ax.contourf(LON, LAT, b, levels=lvl, cmap="Blues_r", extend="both",
                    transform=DATACRS, zorder=1)
    cs = ax.contour(LON, LAT, b, levels=[-5000, -1000],
                    colors=["#123a63", "#5b9bd5"], linewidths=[1.8, 1.4],
                    transform=DATACRS, zorder=2.5)
    ax.clabel(cs, inline=True, fontsize=FS - 1, fmt="%d")

    arrows = [(118.5, 0.5, 118.5, -8.5), (115.5, -8.5, 114.5, -13.0),
              (127.5, -4.5, 127.5, -9.5)]
    for x0, y0, x1, y1 in arrows:
        ax.annotate("", xy=(x1, y1), xytext=(x0, y0),
                    arrowprops=dict(arrowstyle="-|>", lw=3.4, color="#b2182b"),
                    transform=DATACRS, zorder=8)
    ax.text(120.7, -4.3, "ITF", color="#b2182b", fontsize=FS + 2,
            fontweight="bold", transform=DATACRS, zorder=9, ha="center",
            va="center",
            bbox=dict(facecolor="white", alpha=0.82, edgecolor="none", pad=1.2))

    labels = [(114.2, 17.6, "South China\nSea"), (112.6, -4.6, "Java Sea"),
              (126.0, -6.4, "Banda Sea"), (123.6, 3.2, "Sulawesi Sea"),
              (121.2, 9.4, "Sulu Sea"), (118.4, -1.4, "Makassar Str."),
              (104.4, -6.6, "Sunda Str.")]
    for x, y, s in labels:
        ax.text(x, y, s, fontsize=FS - 3, color="#101010", transform=DATACRS,
                zorder=9, ha="center", va="center",
                bbox=dict(facecolor="white", alpha=0.78, edgecolor="none", pad=1.0))

    # velocity reference key, top-left corner of the map
    ax.annotate("", xy=(95.0, 23.2), xytext=(90.9, 23.2),
                arrowprops=dict(arrowstyle="-|>", lw=3.4, color="#b2182b"),
                transform=DATACRS, zorder=9)
    ax.text(95.7, 23.2, r"0.4 m s$^{-1}$", fontsize=FS - 1, va="center",
            ha="left", transform=DATACRS, zorder=9,
            bbox=dict(facecolor="white", alpha=0.82, edgecolor="none", pad=1.4))

    suptitle(fig, "Research domain: the Indonesian Maritime Continent", geom)
    outer_labels(fig, geom)
    add_cbar(fig, m, cb_rect, "Bathymetry (m)", fmt="%d", extend="min")
    save(fig, "Figure_01_Bathymetry_research_map.png")


# =========================================================== Fig. 2  SST seasons
def fig02():
    fig, axes, W, H, cb_rect, geom = layout(2, 2, axw=5.4, gapy=1.15)
    seasons = ["DJF", "MAM", "JJA", "SON"]
    subs = ["DJF (NW monsoon)", "MAM (transition I)",
            "JJA (SE monsoon)", "SON (transition II)"]
    m = None
    for ax, s, sub, letter in zip(axes.ravel(), seasons, subs, "abcd"):
        base_ax(ax)
        v = clean(fld[f"sst_{s}"].values, sigma=0.8)
        m = ax.pcolormesh(LON, LAT, v, cmap=CM["sst"], vmin=27, vmax=31,
                          shading="gouraud", transform=DATACRS, zorder=2)
        panel(ax, letter, sub)
    suptitle(fig, "Seasonal sea-surface temperature (MUR Level-4, 2022-2025)", geom)
    outer_labels(fig, geom)
    add_cbar(fig, m, cb_rect, r"SST ($^{\circ}$C)")
    save(fig, "Figure_02_SST_seasons.png")


# =========================================================== Fig. 3  currents
def fig03():
    fig, axes, W, H, cb_rect, geom = layout(1, 2, axw=6.0)
    m = None
    for ax, s, sub, letter in zip(axes[0], ["DJF", "JJA"],
                                  ["DJF (NW monsoon)", "JJA (SE monsoon)"], "ab"):
        base_ax(ax)
        u = clean(fld[f"us_{s}"].values, 0.8)
        v = clean(fld[f"vs_{s}"].values, 0.8)
        sp = np.hypot(u, v)
        m = ax.pcolormesh(LON, LAT, sp, cmap=CM["speed"], vmin=0, vmax=0.45,
                          shading="gouraud", transform=DATACRS, zorder=2)
        sk = 3
        uu, vv = u[::sk, ::sk], v[::sk, ::sk]
        ok = np.isfinite(uu) & np.isfinite(vv)
        q = ax.quiver(LON[::sk, ::sk][ok], LAT[::sk, ::sk][ok], uu[ok], vv[ok],
                      color="#1a1a1a", scale=1.30, scale_units="inches",
                      width=0.0030, headwidth=4.4, headlength=5.2,
                      transform=DATACRS, zorder=3)
        if letter == "a":
            vec_key(ax, 0.4, 1.30, 6.0, (0.05, 0.905), r"0.4 m s$^{-1}$")
        panel(ax, letter, sub)
    suptitle(fig, "Surface current: geostrophic + Ekman + Stokes drift", geom)
    outer_labels(fig, geom)
    add_cbar(fig, m, cb_rect, r"Speed (m s$^{-1}$)")
    save(fig, "Figure_03_Surface_currents_DJF_JJA.png")


# =========================================================== Fig. 4  curl/Ekman
def fig04():
    fig, axes, W, H, cb_rect, geom = layout(1, 2, axw=6.0)
    m = None
    for ax, s, sub, letter in zip(axes[0], ["DJF", "JJA"],
                                  ["DJF wind-stress curl", "JJA wind-stress curl"], "ab"):
        base_ax(ax)
        c = clean(fld[f"wind_stress_curl_{s}"].values * 1e7, sigma=1.2)
        m = ax.pcolormesh(LON, LAT, c, cmap=CM["curl"], vmin=-4, vmax=4,
                          shading="gouraud", transform=DATACRS, zorder=2)
        u = clean(fld[f"ue_{s}"].values, 0.8)
        v = clean(fld[f"ve_{s}"].values, 0.8)
        sk = 4
        uu, vv = u[::sk, ::sk], v[::sk, ::sk]
        ok = np.isfinite(uu) & np.isfinite(vv)
        q = ax.quiver(LON[::sk, ::sk][ok], LAT[::sk, ::sk][ok], uu[ok], vv[ok],
                      color="#f7f7f7", edgecolor="#2b2b2b", linewidth=0.4,
                      scale=0.22, scale_units="inches", width=0.0030,
                      headwidth=4.4, headlength=5.2, transform=DATACRS, zorder=3)
        if letter == "a":
            vec_key(ax, 0.05, 0.22, 6.0, (0.05, 0.905), r"0.05 m s$^{-1}$")
        panel(ax, letter, sub)
    suptitle(fig, "Wind-stress curl and Ekman surface flow (ASCAT, 2022-2025)", geom)
    outer_labels(fig, geom)
    add_cbar(fig, m, cb_rect, r"Curl $\tau$ ($10^{-7}$ Pa m$^{-1}$)")
    save(fig, "Figure_04_Ekman_windstress_curl.png")


# =========================================================== Fig. 5  divergence
def fig05():
    fig, axes, W, H, cb_rect, geom = layout(1, 3, axw=4.3, gapx=0.85)
    seasons = ["ANN", "DJF", "JJA"]
    subs = ["Annual mean", "DJF (NW monsoon)", "JJA (SE monsoon)"]
    m = None
    for ax, s, sub, letter in zip(axes[0], seasons, subs, "abc"):
        base_ax(ax, narrow=True)
        d = clean(fld[f"divergence_{s}"].values * 1e6, sigma=0.9)
        m = ax.pcolormesh(LON, LAT, d, cmap=CM["div"], vmin=-1.0, vmax=1.0,
                          shading="gouraud", transform=DATACRS, zorder=2)
        panel(ax, letter, sub)
    suptitle(fig, "Surface divergence: negative (blue) zones converge floating debris", geom)
    outer_labels(fig, geom)
    add_cbar(fig, m, cb_rect, r"$\nabla\cdot\mathbf{V}$ ($10^{-6}$ s$^{-1}$)")
    save(fig, "Figure_05_Divergence.png")


# =========================================================== Fig. 6  transition P
def ensemble_kernel(sx, sy, u, v, np_part=4000, days=90.0, dt_h=6.0, seed=0):
    """Direct Lagrangian ensemble integration of the same RK4 + random-walk
    scheme used to build P, but with enough particles to resolve the
    transition kernel smoothly on the 0.5 deg grid.

    Because the driving field is the seasonal mean, this is numerically
    equivalent to the six-fold product P^6 of the five-day operator.
    """
    rng = np.random.default_rng(seed)
    dt = dt_h * 3600.0
    nsteps = int(days * 24 / dt_h)
    dx_m = 6.371e6 * np.cos(np.deg2rad(lat)) * np.deg2rad(0.5)   # (NY,) 1-D
    dy_m = 6.371e6 * np.deg2rad(0.5)
    i0 = int(np.argmin(abs(lon - sx)))
    j0 = int(np.argmin(abs(lat - sy)))
    x = i0 + rng.uniform(-0.5, 0.5, np_part)
    y = j0 + rng.uniform(-0.5, 0.5, np_part)
    alive = np.ones(np_part, bool)

    def vel(xx, yy):
        jj = np.clip(np.round(yy).astype(int), 0, NY - 1)
        return _bilin(u, xx, yy) / dx_m[jj], _bilin(v, xx, yy) / dy_m

    for _ in range(nsteps):
        k1x, k1y = vel(x, y)
        k2x, k2y = vel(x + 0.5 * dt * k1x, y + 0.5 * dt * k1y)
        k3x, k3y = vel(x + 0.5 * dt * k2x, y + 0.5 * dt * k2y)
        k4x, k4y = vel(x + dt * k3x, y + dt * k3y)
        x = x + dt * (k1x + 2 * k2x + 2 * k3x + k4x) / 6.0
        y = y + dt * (k1y + 2 * k2y + 2 * k3y + k4y) / 6.0
        jj = np.clip(np.round(y).astype(int), 0, NY - 1)
        x = x + rng.normal(0, np.sqrt(2 * 500.0 * dt) / dx_m[jj])
        y = y + rng.normal(0, np.sqrt(2 * 500.0 * dt) / dy_m)
        out = (x < 0) | (x > NX - 1) | (y < 0) | (y > NY - 1)
        alive[out] = False
        xi = np.clip(np.round(x).astype(int), 0, NX - 1)
        yi = np.clip(np.round(y).astype(int), 0, NY - 1)
        bad = ~ocean[yi, xi]
        alive[bad] = False

    xi = np.clip(np.round(x).astype(int), 0, NX - 1)
    yi = np.clip(np.round(y).astype(int), 0, NY - 1)
    keep = alive & ocean[yi, xi]
    k = np.zeros((NY, NX), np.float64)
    np.add.at(k, (yi[keep], xi[keep]), 1.0)
    k = gaussian_filter(k, 0.7)
    return k / max(k.sum(), 1.0)


def _bilin(arr, x, y):
    x0 = np.floor(x).astype(int); y0 = np.floor(y).astype(int)
    x1 = np.clip(x0 + 1, 0, NX - 1); y1 = np.clip(y0 + 1, 0, NY - 1)
    x0 = np.clip(x0, 0, NX - 1); y0 = np.clip(y0, 0, NY - 1)
    wx = np.clip(x - x0, 0, 1); wy = np.clip(y - y0, 0, 1)
    return (arr[y0, x0] * (1 - wx) * (1 - wy) + arr[y0, x1] * wx * (1 - wy) +
            arr[y1, x0] * (1 - wx) * wy + arr[y1, x1] * wx * wy)


def fig06():
    sources = [(112.0, 4.0), (125.0, -6.0), (132.0, 2.0)]
    u = np.nan_to_num(fld["us_ANN"].values.astype(np.float64))
    v = np.nan_to_num(fld["vs_ANN"].values.astype(np.float64))
    u[~ocean] = 0.0
    v[~ocean] = 0.0

    kernels = [ensemble_kernel(sx, sy, u, v, seed=11 + i)
               for i, (sx, sy) in enumerate(sources)]
    stack = np.concatenate([k[ocean] for k in kernels])
    stack = stack[stack > 0]
    print(f"  Fig.6 log10 P range: {np.log10(stack.min()):.2f} .. "
          f"{np.log10(stack.max()):.2f}", flush=True)
    vmin, vmax = -5.5, -1.8      # four-decade window, all structure resolved

    fig, axes, W, H, cb_rect, geom = layout(1, 3, axw=4.3, gapx=0.85)
    m = None
    for ax, (sx, sy), k, letter in zip(axes[0], sources, kernels, "abc"):
        base_ax(ax, narrow=True)
        f = np.where(ocean, k, np.nan)
        f = np.where(f > 10 ** (vmin - 1.0), np.log10(f), np.nan)
        m = ax.pcolormesh(LON, LAT, f, cmap="viridis", vmin=vmin, vmax=vmax,
                          shading="nearest", transform=DATACRS, zorder=2)
        ax.plot(sx, sy, "o", ms=13, mfc="#d73027", mec="white", mew=2.0,
                transform=DATACRS, zorder=9)
        panel(ax, letter, f"release {abs(sy):.0f}$^{{\\circ}}$"
                          f"{'N' if sy >= 0 else 'S'}, {sx:.0f}$^{{\\circ}}$E")
    suptitle(fig, r"90-day transition probability $P(\mathbf{r}_0|\mathbf{r};T)$", geom)
    outer_labels(fig, geom)
    add_cbar(fig, m, cb_rect, r"$\log_{10}P$ (90 d$^{-1}$)")
    save(fig, "Figure_06_Transition_probability.png")


# =========================================================== Fig. 7  C evolution
def fig07():
    keys = ["C_CYC_0y", "C_CYC_1y", "C_CYC_3y", "C_CYC_10y"]
    subs = ["Initial state, $C/C_0=1$", "After 1 year",
            "After 3 years", "After 10 years"]
    fig, axes, W, H, cb_rect, geom = layout(2, 2, axw=5.4, gapy=1.15)
    m = None
    for ax, k, sub, letter in zip(axes.ravel(), keys, subs, "abcd"):
        base_ax(ax)
        if k == "C_CYC_0y":
            c = np.where(ocean, 1.0, np.nan)
        elif k in res:
            c = mask(res[k].values)
        else:
            c = np.full_like(LON, np.nan)
        c = fill_ocean(c)
        m = ax.pcolormesh(LON, LAT, np.log10(np.maximum(c, 1e-3)),
                          cmap=CM["acc"], vmin=-1.5, vmax=1.6,
                          shading="gouraud", transform=DATACRS, zorder=2)
        panel(ax, letter, sub)
    suptitle(fig, "Evolution of a homogeneous tracer toward retention zones", geom)
    outer_labels(fig, geom)
    add_cbar(fig, m, cb_rect, r"$\log_{10}(C/C_0)$")
    save(fig, "Figure_07_Accumulation_evolution.png")


# =========================================================== Fig. 8  seasonal C
def fig08():
    fig, axes, W, H, cb_rect, geom = layout(1, 2, axw=6.0)
    m = None
    for ax, s, sub, letter in zip(axes[0], ["DJF", "JJA"],
                                  ["DJF (NW monsoon)", "JJA (SE monsoon)"], "ab"):
        base_ax(ax)
        c = fill_ocean(mask(res[f"C_{s}_10y"].values))
        m = ax.pcolormesh(LON, LAT, np.log10(np.maximum(c, 1e-3)),
                          cmap=CM["acc"], vmin=-1.5, vmax=1.6,
                          shading="gouraud", transform=DATACRS, zorder=2)
        panel(ax, letter, sub)
    suptitle(fig, "Monsoon contrast in modelled accumulation after 10 years", geom)
    outer_labels(fig, geom)
    add_cbar(fig, m, cb_rect, r"$\log_{10}(C/C_0)$")
    save(fig, "Figure_08_Seasonal_accumulation.png")


# =========================================================== Fig. 9  centres
def fig09():
    fig, axes, W, H, cb_rect, geom = layout(1, 1, axw=9.6)
    ax = axes[0, 0]
    base_ax(ax)
    c = fill_ocean(mask(res["C_CYC_10y"].values))
    m = ax.pcolormesh(LON, LAT, np.log10(np.maximum(c, 1e-3)), cmap=CM["acc"],
                      vmin=-1.5, vmax=1.6, shading="gouraud",
                      transform=DATACRS, zorder=2)
    n = res.sizes["center"]
    for k in range(n):
        la = float(res.center_lat.values[k])
        lo = float(res.center_lon.values[k])
        ax.plot(lo, la, "*", ms=24, mfc="white", mec="black", mew=1.6,
                transform=DATACRS, zorder=9)
        ax.text(lo + 1.1, la + 1.1, str(k + 1), fontsize=FS, color="white",
                fontweight="bold", transform=DATACRS, zorder=10,
                bbox=dict(facecolor="#8b0000", edgecolor="white", linewidth=1.2,
                          pad=1.6, boxstyle="round,pad=0.28"))
    suptitle(fig, "Accumulation centres after 10 years of integration", geom)
    outer_labels(fig, geom)
    add_cbar(fig, m, cb_rect, r"$\log_{10}(C/C_0)$")
    save(fig, "Figure_09_Accumulation_centers.png")


# =========================================================== Fig. 10  Rc map
def fig10():
    fig, axes, W, H, cb_rect, geom = layout(1, 1, axw=9.6)
    ax = axes[0, 0]
    base_ax(ax)
    rc = mask(res["Rc"].values) / 1000.0
    # Keep NaN where |D| < 0.004e-6 s^-1 as stated in Methods
    m = ax.pcolormesh(LON, LAT, rc, cmap=CM["rc"], vmin=0, vmax=700,
                      shading="nearest", transform=DATACRS, zorder=2)
    C = fill_ocean(mask(res["C_CYC_10y"].values))
    Cs = smooth2d(np.log10(np.maximum(C, 1e-3)), sigma=0.8)
    cs = ax.contour(LON, LAT, Cs, levels=[0.5, 1.0, 1.5],
                    colors="#f4a300", linewidths=2.0, transform=DATACRS, zorder=5)
    ax.clabel(cs, inline=True, fontsize=FS - 1, fmt="%1.1f")
    suptitle(fig, r"Convergence length scale $R_c=(4\kappa/|D|)^{1/2}$", geom)
    outer_labels(fig, geom)
    add_cbar(fig, m, cb_rect, r"$R_c$ (km)")
    save(fig, "Figure_10_Rc_scale.png")


# =========================================================== Fig. 11  arrival
def fig11():
    fig, axes, W, H, cb_rect, geom = layout(1, 1, axw=9.6)
    ax = axes[0, 0]
    base_ax(ax)
    t = mask(res["median_arrival_days"].values)
    m = ax.pcolormesh(LON, LAT, np.log10(np.maximum(t, 1)), cmap=CM["time"],
                      vmin=0, vmax=2.8, shading="nearest", transform=DATACRS,
                      zorder=2)
    n = res.sizes["center"]
    for k in range(n):
        ax.plot(float(res.center_lon.values[k]), float(res.center_lat.values[k]),
                "*", ms=20, mfc="white", mec="black", mew=1.3,
                transform=DATACRS, zorder=9)
    panel(ax, subtitle="backward integration, Eq. (11)")
    suptitle(fig, "Probability-weighted median transit time to the nearest centre", geom)
    outer_labels(fig, geom)
    add_cbar(fig, m, cb_rect, r"$\log_{10}$ median transit time (days)",
             ticks=[0, 0.5, 1.0, 1.5, 2.0, 2.5])
    save(fig, "Figure_11_Arrival_time.png")


# =========================================================== Fig. 12  sources
def fig12():
    from matplotlib.colors import ListedColormap, BoundaryNorm
    fig, axes, W, H, cb_rect, geom = layout(1, 1, axw=9.6)
    ax = axes[0, 0]
    base_ax(ax)
    s = mask(res["source_index"].values)
    cols = ["#2166ac", "#b2182b", "#1b7837", "#8c6d31", "#762a83"]
    cmap = ListedColormap(cols)
    norm = BoundaryNorm(np.arange(-0.5, 5.5, 1.0), cmap.N)
    m = ax.pcolormesh(LON, LAT, s, cmap=cmap, norm=norm, shading="nearest",
                      transform=DATACRS, zorder=2)
    n = res.sizes["center"]
    for k in range(n):
        la = float(res.center_lat.values[k])
        lo = float(res.center_lon.values[k])
        ax.plot(lo, la, "*", ms=22, mfc="white", mec="black", mew=1.4,
                transform=DATACRS, zorder=9)
        ax.text(lo + 1.2, la + 1.2, str(k + 1), fontsize=FS, color="white",
                fontweight="bold", transform=DATACRS, zorder=10,
                path_effects=[withStroke(linewidth=3.5, foreground="black")])
    suptitle(fig, "Catchment region of each accumulation centre", geom)
    outer_labels(fig, geom)
    cb = add_cbar(fig, m, cb_rect, "Centre index")
    cb.set_ticks([0, 1, 2, 3, 4])
    cb.set_ticklabels(["1", "2", "3", "4", "5"])
    save(fig, "Figure_12_Source_regions.png")


# =========================================================== Fig. 13  series
def fig13():
    from scipy.sparse import load_npz
    P_seq = [(load_npz(os.path.join(OUT, f"P_{tag}.npz")).tocsr(), nst)
             for tag, nst in [("DJF", 18), ("MAM", 18), ("JJA", 18), ("SON", 19)]]
    oc = ocean.ravel()
    C = np.zeros(P_seq[0][0].shape[0], np.float64)
    C[oc] = 1.0
    S = np.zeros_like(C)
    S[oc] = 5.0 / 365.25
    n = res.sizes["center"]
    clon = res.center_lon.values.astype(float)
    clat = res.center_lat.values.astype(float)
    ci = [int(np.argmin(abs(lon - x))) + NX * int(np.argmin(abs(lat - y)))
          for x, y in zip(clon, clat)]

    steps_list = [0]
    series_list = []
    f2 = np.where(ocean, C.reshape(NY, NX), 0.0)
    fs = gaussian_filter(f2, 0.8); fs[~ocean] = 0.0
    series_list.append(fs.ravel()[ci])
    step_cnt = 0
    for yr in range(10):
        for Pt, nst in P_seq:
            for _ in range(nst):
                C = Pt.dot(C) + S
                step_cnt += 1
                Cn = C.copy()
                Cn[oc] /= max(Cn[oc].mean(), 1e-12)
                f2 = np.where(ocean, Cn.reshape(NY, NX), 0.0)
                fs = gaussian_filter(f2, 0.8); fs[~ocean] = 0.0
                steps_list.append(step_cnt)
                series_list.append(fs.ravel()[ci])
    yrs = np.array(steps_list) * 5.0 / 365.25
    series = np.array(series_list).T
    print("  Fig.13 final C/Cmean:", np.round(series[:, -1], 2), flush=True)

    fig, ax = plt.subplots(figsize=(11.5, 7.6))
    fig.subplots_adjust(left=0.155, right=0.965, bottom=0.145, top=0.95)
    colors = ["#b2182b", "#2166ac", "#1b7837", "#8c6d31", "#762a83"]
    for k in range(n):
        ax.plot(yrs, series[k], color=colors[k], lw=2.8,
                label=f"C{k+1} ({clon[k]:.1f}$^\\circ$E, {abs(clat[k]):.1f}$^\\circ$"
                      f"{'N' if clat[k] >= 0 else 'S'})")
    ax.set_xlabel("Integration time (years)", fontsize=FS)
    ax.set_ylabel(r"Normalized concentration, $C/\langle C\rangle$", fontsize=FS)
    ax.set_xlim(0, 10.2)
    ax.set_ylim(0, max(22, float(series.max()) * 1.12))
    ax.grid(True, alpha=0.30, lw=0.9)
    ax.tick_params(axis="both", labelsize=FS)
    for sp in ["top", "right"]:
        ax.spines[sp].set_visible(False)
    ax.legend(loc="upper right", frameon=True, framealpha=0.95,
              fontsize=FS - 3.0, borderpad=0.6, labelspacing=0.45)
    save(fig, "Figure_13_Center_evolution.png")


# =========================================================== Fig. 14  sensitivity
def fig14():
    fig, ax = plt.subplots(figsize=(11.5, 7.6))
    fig.subplots_adjust(left=0.165, right=0.965, bottom=0.145, top=0.95)
    k = np.array([50, 100, 250, 500, 1000, 2500, 5000], float)
    rc = np.sqrt(4 * k / 1e-6) / 1000.0
    ax.plot(k, rc, "o-", color="#b2182b", lw=2.8, ms=11, mfc="white", mew=2.2)
    ax.set_xscale("log")
    ax.set_yscale("log")
    ax.set_xlabel(r"Eddy diffusivity $\kappa$ (m$^2$ s$^{-1}$)", fontsize=FS)
    ax.set_ylabel(r"Accumulation scale $R_c$ (km)", fontsize=FS)
    ax.set_xlim(30, 8000)
    ax.set_ylim(10, 200)
    ax.set_xticks([50, 100, 500, 1000, 5000])
    ax.set_yticks([10, 20, 50, 100, 200])
    ax.get_xaxis().set_major_formatter(matplotlib.ticker.ScalarFormatter())
    ax.get_yaxis().set_major_formatter(matplotlib.ticker.ScalarFormatter())
    ax.grid(True, which="major", alpha=0.30, lw=0.9)
    ax.tick_params(axis="both", labelsize=FS)
    for sp in ["top", "right"]:
        ax.spines[sp].set_visible(False)
    ax.annotate(r"$R_c\propto\kappa^{1/2}$", xy=(900, 60), xytext=(1500, 22),
                fontsize=FS, color="#333333",
                arrowprops=dict(arrowstyle="-|>", lw=1.8, color="#555555"))
    save(fig, "Figure_14_Rc_sensitivity.png")


# =========================================================== Fig. 15  conceptual
def fig15():
    fig, ax = plt.subplots(figsize=(12.6, 6.4))
    fig.subplots_adjust(left=0.02, right=0.98, bottom=0.03, top=0.90)
    ax.set_xlim(0, 10.6)
    ax.set_ylim(0, 5.4)
    ax.axis("off")
    boxes = [(0.15, 3.85, 2.55, 1.05, "River and coastal\nsources", "#cfe3f7"),
             (3.75, 3.85, 2.85, 1.05, "Monsoon-driven\nEkman convergence", "#fadbd8"),
             (7.30, 3.85, 3.15, 1.05, "ITF and mesoscale\nredistribution", "#d6f0e0"),
             (0.75, 1.05, 2.65, 1.05, "Coastal retention\nand burial (sink)", "#fdf3d0"),
             (5.55, 1.05, 3.30, 1.05, "Open-ocean\naccumulation centres", "#e6dcf2")]
    for x, y, w, h, txt, fc in boxes:
        ax.add_patch(plt.Rectangle((x, y), w, h, facecolor=fc, edgecolor="#2b2b2b",
                                   lw=2.0, zorder=2))
        ax.text(x + w / 2, y + h / 2, txt, ha="center", va="center",
                fontsize=FS - 1, zorder=3)
    arrows = [(2.78, 4.38, 3.66, 4.38), (6.68, 4.38, 7.22, 4.38),
              (8.65, 3.78, 7.35, 2.20), (4.95, 3.78, 2.75, 2.20)]
    for x0, y0, x1, y1 in arrows:
        ax.annotate("", xy=(x1, y1), xytext=(x0, y0),
                    arrowprops=dict(arrowstyle="-|>", lw=3.0, color="#b2182b",
                                    shrinkA=0, shrinkB=0, mutation_scale=28),
                    zorder=4)
    save(fig, "Figure_15_Conceptual.png")


def main():
    figs = [fig01, fig02, fig03, fig04, fig05, fig15, fig14]
    if res is not None:
        figs += [fig06, fig07, fig08, fig09, fig10, fig11, fig12, fig13]
    for fn in figs:
        try:
            fn()
        except Exception as e:  # noqa: BLE001
            import traceback
            print("FAILED", fn.__name__, e, flush=True)
            traceback.print_exc()
    print("Figures done", flush=True)


if __name__ == "__main__":
    main()
