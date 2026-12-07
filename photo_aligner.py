#!/usr/bin/env python3
"""
Automatic Astrometric & Star-Triangle Photo Aligner for Nebulocity Desktop.

Aligns two astrophotography frames (Shot A = reference, Shot B = comparison)
using 2D similarity star-triangle matching (invariant to rotation, scale, shift,
and mirror flips) with fallback / guidance from sky WCS corner polygons.
Only uses Python stdlib, NumPy, Pillow, and optional Astropy FITS headers.
"""

import math
import os

import numpy as np
from PIL import Image

try:
    from astropy.io import fits
    HAS_ASTROPY = True
except ImportError:
    HAS_ASTROPY = False


_FILL_RGB = (3, 5, 8)
_BICUBIC = getattr(getattr(Image, "Resampling", Image), "BICUBIC", Image.BICUBIC)
_AFFINE = getattr(getattr(Image, "Transform", Image), "AFFINE", getattr(Image, "AFFINE", 0))


def _valid_sky_quad(corners):
    if not isinstance(corners, (list, tuple)) or len(corners) != 4:
        return None
    pts = []
    for c in corners:
        if not isinstance(c, dict):
            return None
        try:
            ra = float(c.get("ra"))
            dec = float(c.get("dec"))
        except (TypeError, ValueError):
            return None
        if not (math.isfinite(ra) and math.isfinite(dec)):
            return None
        pts.append((ra, dec))
    return pts


def _pixel_to_tan_world(x, y, crval1, crval2, crpix1, crpix2, cd11, cd12, cd21, cd22):
    dx = float(x) - float(crpix1)
    dy = float(y) - float(crpix2)
    xi_deg = cd11 * dx + cd12 * dy
    eta_deg = cd21 * dx + cd22 * dy
    xi = math.radians(xi_deg)
    eta = math.radians(eta_deg)
    ra0 = math.radians(float(crval1))
    dec0 = math.radians(float(crval2))

    rho = math.hypot(xi, eta)
    if rho < 1e-12:
        return float(crval1) % 360.0, float(crval2)
    c = math.atan(rho)
    sin_c = math.sin(c)
    cos_c = math.cos(c)
    sin_d0 = math.sin(dec0)
    cos_d0 = math.cos(dec0)

    dec = math.asin(max(-1.0, min(1.0, cos_c * sin_d0 + (eta * sin_c * cos_d0) / rho)))
    ra = ra0 + math.atan2(xi * sin_c, rho * cos_d0 * cos_c - eta * sin_d0 * sin_c)
    return math.degrees(ra) % 360.0, math.degrees(dec)


def _extract_fits_sky_corners(fits_path):
    """
    Compute sky corners [TL, TR, BR, BL] in top-down preview pixel orientation
    matching render_fits_thumbnail / QImage loading of primary/first 2D image HDU.
    """
    if not (HAS_ASTROPY and fits_path and os.path.isfile(fits_path)):
        return None
    try:
        with fits.open(fits_path, memmap=False) as hdul:
            hdr = None
            data_shape = None
            for hdu in hdul:
                if hdu.data is not None and getattr(hdu.data, "ndim", 0) >= 2:
                    hdr = hdu.header
                    data_shape = hdu.data.shape
                    break
            if hdr is None or data_shape is None:
                return None

            if len(data_shape) == 3:
                if data_shape[0] in (3, 4) and data_shape[1] > 16 and data_shape[2] > 16:
                    h, w = int(data_shape[1]), int(data_shape[2])
                else:
                    h, w = int(data_shape[0]), int(data_shape[1])
            else:
                h, w = int(data_shape[-2]), int(data_shape[-1])
            if w <= 0 or h <= 0:
                return None

            if "CRVAL1" not in hdr or "CRVAL2" not in hdr:
                return None
            crval1 = float(hdr["CRVAL1"])
            crval2 = float(hdr["CRVAL2"])
            crpix1 = float(hdr.get("CRPIX1", w / 2.0))
            crpix2 = float(hdr.get("CRPIX2", h / 2.0))

            if "CD1_1" in hdr and "CD2_2" in hdr:
                cd11 = float(hdr["CD1_1"])
                cd12 = float(hdr.get("CD1_2", 0.0))
                cd21 = float(hdr.get("CD2_1", 0.0))
                cd22 = float(hdr["CD2_2"])
            elif "PC1_1" in hdr and "PC2_2" in hdr:
                cd1 = float(hdr.get("CDELT1", 1.0))
                cd2 = float(hdr.get("CDELT2", 1.0))
                cd11 = float(hdr["PC1_1"]) * cd1
                cd12 = float(hdr.get("PC1_2", 0.0)) * cd1
                cd21 = float(hdr.get("PC2_1", 0.0)) * cd2
                cd22 = float(hdr["PC2_2"]) * cd2
            elif "CDELT1" in hdr and "CDELT2" in hdr:
                cd1 = float(hdr["CDELT1"])
                cd2 = float(hdr["CDELT2"])
                crota = math.radians(float(hdr.get("CROTA2", 0.0)))
                cos_r, sin_r = math.cos(crota), math.sin(crota)
                cd11 = cd1 * cos_r
                cd12 = -cd2 * sin_r
                cd21 = cd1 * sin_r
                cd22 = cd2 * cos_r
            else:
                return None

            # render_fits_thumbnail reads data[y, x] directly as top-down rows (row 0 = top),
            # whereas FITS pixel Y runs bottom-up (row 0 = y=h, row h = y=0).
            px_corners = [(0.0, float(h)), (float(w), float(h)), (float(w), 0.0), (0.0, 0.0)]
            sky_quad = []
            for px, py in px_corners:
                ra, dec = _pixel_to_tan_world(px, py, crval1, crval2, crpix1, crpix2, cd11, cd12, cd21, cd22)
                if not (math.isfinite(ra) and math.isfinite(dec)):
                    return None
                sky_quad.append((ra, dec))
            return sky_quad
    except Exception:
        return None


def _get_sky_corners(meta):
    if not isinstance(meta, dict):
        return None
    quad = _valid_sky_quad(meta.get("corners_sky"))
    if quad is not None:
        return quad
    fits_path = meta.get("_preview_fits_path")
    if fits_path:
        return _extract_fits_sky_corners(fits_path)
    return None


def has_sky_orientation(meta):
    """Return True if metadata carries usable 4-corner sky WCS orientation."""
    return _get_sky_corners(meta) is not None


def _detect_stars(pil_img, max_dim=1000, max_stars=60):
    """Detect bright sub-pixel star centroids in original pil_img pixel coordinates."""
    if pil_img is None:
        return np.zeros((0, 2), dtype=np.float64)

    orig_w, orig_h = pil_img.size
    if orig_w < 48 or orig_h < 48:
        return np.zeros((0, 2), dtype=np.float64)

    gray = pil_img.convert("L")
    if max(orig_w, orig_h) > max_dim:
        scale = max_dim / float(max(orig_w, orig_h))
        work_w = max(48, int(round(orig_w * scale)))
        work_h = max(48, int(round(orig_h * scale)))
        gray = gray.resize((work_w, work_h), Image.BILINEAR)
    else:
        work_w, work_h = orig_w, orig_h

    arr = np.asarray(gray, dtype=np.float32)
    h, w = arr.shape
    fx = orig_w / float(w)
    fy = orig_h / float(h)

    bh = max(2, h // 24)
    bw = max(2, w // 24)
    ch_sz = max(8, h // bh)
    cw_sz = max(8, w // bw)
    bg_grid = np.median(
        arr[: bh * ch_sz, : bw * cw_sz].reshape(bh, ch_sz, bw, cw_sz),
        axis=(1, 3),
    ).astype(np.float32)
    bg_full = np.asarray(
        Image.fromarray(bg_grid, mode="F").resize((w, h), Image.BILINEAR),
        dtype=np.float32,
    )
    sub = arr - bg_full

    m = 10
    if h <= 2 * m + 4 or w <= 2 * m + 4:
        return np.zeros((0, 2), dtype=np.float64)

    core = sub[m:-m, m:-m]
    med = float(np.median(core))
    mad = float(np.median(np.abs(core - med))) + 1e-5
    sigma = 1.4826 * mad

    is_local_max = (
        (core >= sub[m - 1 : h - m - 1, m : w - m])
        & (core >= sub[m + 1 : h - m + 1, m : w - m])
        & (core >= sub[m : h - m, m - 1 : w - m - 1])
        & (core >= sub[m : h - m, m + 1 : w - m + 1])
        & (core >= sub[m - 1 : h - m - 1, m - 1 : w - m - 1])
        & (core >= sub[m - 1 : h - m - 1, m + 1 : w - m + 1])
        & (core >= sub[m + 1 : h - m + 1, m - 1 : w - m - 1])
        & (core >= sub[m + 1 : h - m + 1, m + 1 : w - m + 1])
    )

    xs, ys = np.array([], dtype=np.int64), np.array([], dtype=np.int64)
    for k_sig, floor_dn in ((5.5, 10.0), (3.5, 6.0)):
        thresh = med + max(floor_dn, k_sig * sigma)
        cand_ys, cand_xs = np.where(is_local_max & (core > thresh))
        if len(cand_xs) >= 18 or k_sig == 3.5:
            xs, ys = cand_xs, cand_ys
            break

    if len(xs) == 0:
        return np.zeros((0, 2), dtype=np.float64)

    vals = core[ys, xs]
    order = np.argsort(-vals)
    min_d2 = 81.0  # 9.0 px min separation in work coords
    pts_orig = []
    pts_work = []

    for idx in order:
        wx = float(xs[idx] + m)
        wy = float(ys[idx] + m)
        if any((wx - px) ** 2 + (wy - py) ** 2 < min_d2 for px, py in pts_work):
            continue

        ix = int(wx)
        iy = int(wy)
        patch = sub[iy - 1 : iy + 2, ix - 1 : ix + 2]
        patch = np.maximum(patch - med, 0.0)
        tot = float(patch.sum())
        if tot > 1e-6:
            dx = float(((patch[:, 2] - patch[:, 0]).sum()) / tot)
            dy = float(((patch[2, :] - patch[0, :]).sum()) / tot)
            cx = wx + max(-0.5, min(0.5, dx))
            cy = wy + max(-0.5, min(0.5, dy))
        else:
            cx, cy = wx, wy

        pts_work.append((cx, cy))
        pts_orig.append((cx * fx, cy * fy))
        if len(pts_orig) >= max_stars:
            break

    return np.array(pts_orig, dtype=np.float64)


def _fit_similarity_2d(src, dst, force_flip=False):
    """
    Closed-form Umeyama 2D similarity mapping src -> dst.
    Returns (M_3x3, scale, rot_deg, rms_px) or None if degenerate.
    """
    src = np.asarray(src, dtype=np.float64)
    dst = np.asarray(dst, dtype=np.float64)
    n = src.shape[0]
    if n < 2 or dst.shape[0] != n:
        return None

    c_src = src.mean(axis=0)
    c_dst = dst.mean(axis=0)

    src_m = src.copy()
    if force_flip:
        src_m[:, 0] = -src_m[:, 0]
    c_src_m = src_m.mean(axis=0)

    X = src_m - c_src_m
    Y = dst - c_dst
    var_x = float(np.mean(np.sum(X * X, axis=1)))
    if var_x < 1e-9:
        return None

    cov = (Y.T @ X) / float(n)
    U, S, Vt = np.linalg.svd(cov)
    d = 1.0 if np.linalg.det(U) * np.linalg.det(Vt) >= 0.0 else -1.0
    D = np.diag([1.0, d])
    R = U @ D @ Vt
    scale = float(np.sum(S * np.diag(D)) / var_x)
    if not math.isfinite(scale) or scale <= 1e-6:
        return None

    F = np.diag([-1.0, 1.0]) if force_flip else np.eye(2, dtype=np.float64)
    A = (scale * R) @ F
    t = c_dst - (A @ c_src)

    M = np.eye(3, dtype=np.float64)
    M[:2, :2] = A
    M[:2, 2] = t

    pred = (src @ A.T) + t
    rms = float(np.sqrt(np.mean(np.sum((pred - dst) ** 2, axis=1))))
    rot_deg = math.degrees(math.atan2(R[1, 0], R[0, 0]))
    rot_deg = (rot_deg + 180.0) % 360.0 - 180.0
    return M, scale, rot_deg, rms


def _apply_affine(pts, M):
    if pts is None or len(pts) == 0:
        return np.zeros((0, 2), dtype=np.float64)
    arr = np.asarray(pts, dtype=np.float64)
    return (arr @ M[:2, :2].T) + M[:2, 2]


def _build_triangles(pts, shape, max_stars=34):
    w, h = shape
    n_use = min(len(pts), max_stars)
    if n_use < 3:
        return []
    p = pts[:n_use]
    min_side = max(16.0, 0.015 * min(w, h))

    tris = []
    for i in range(n_use):
        for j in range(i + 1, n_use):
            d_ij = float(np.hypot(*(p[j] - p[i])))
            if d_ij < min_side:
                continue
            for k in range(j + 1, n_use):
                d_ik = float(np.hypot(*(p[k] - p[i])))
                d_jk = float(np.hypot(*(p[k] - p[j])))
                if d_ik < min_side or d_jk < min_side:
                    continue

                dmap = {
                    frozenset((i, j)): d_ij,
                    frozenset((i, k)): d_ik,
                    frozenset((j, k)): d_jk,
                }
                # Sort vertices by length of their opposite edge descending -> (v_opp_c, v_opp_b, v_opp_a)
                vs = []
                for idx_v in (i, j, k):
                    others = [x for x in (i, j, k) if x != idx_v]
                    vs.append((dmap[frozenset(others)], idx_v))
                vs.sort(key=lambda x: -x[0])

                c = vs[0][0]
                b = vs[1][0]
                a = vs[2][0]
                if c <= 1e-6 or b <= 1e-6:
                    continue
                r1 = b / c
                r2 = a / c
                r12 = a / b
                if r2 < 0.16 or r1 > 0.965 or r12 > 0.965:
                    continue

                v0, v1, v2 = vs[0][1], vs[1][1], vs[2][1]
                e1 = p[v1] - p[v0]
                e2 = p[v2] - p[v0]
                cross = float(e1[0] * e2[1] - e1[1] * e2[0])
                if abs(cross) < 1e-3:
                    continue
                orient = 1 if cross > 0.0 else -1
                tris.append((r1, r2, c, orient, (v0, v1, v2)))
    return tris


def _mutual_nearest_pairs(pts_a, pts_b, M_b_to_a, tol_px):
    if len(pts_a) == 0 or len(pts_b) == 0:
        return np.zeros((0, 2)), np.zeros((0, 2))
    proj_b = _apply_affine(pts_b, M_b_to_a)
    diff = proj_b[:, None, :] - pts_a[None, :, :]
    dist2 = np.sum(diff * diff, axis=2)

    best_a_for_b = np.argmin(dist2, axis=1)
    best_b_for_a = np.argmin(dist2, axis=0)

    tol2 = tol_px * tol_px
    matched_b = []
    matched_a = []
    for ib, ia in enumerate(best_a_for_b):
        if best_b_for_a[ia] == ib and dist2[ib, ia] <= tol2:
            matched_b.append(pts_b[ib])
            matched_a.append(pts_a[ia])
    return np.array(matched_b, dtype=np.float64), np.array(matched_a, dtype=np.float64)


def _solve_stars_transform(pts_a, shape_a, pts_b, shape_b):
    if len(pts_a) < 4 or len(pts_b) < 4:
        return None
    tris_a = _build_triangles(pts_a, shape_a)
    tris_b = _build_triangles(pts_b, shape_b)
    if len(tris_a) < 2 or len(tris_b) < 2:
        return None

    tris_b.sort(key=lambda t: t[0])
    r1_b = np.array([t[0] for t in tris_b], dtype=np.float64)

    tol_ratio = 0.0085
    cand_matches = []
    for r1_a, r2_a, ca, oa, va_idx in tris_a:
        lo = int(np.searchsorted(r1_b, r1_a - tol_ratio, side="left"))
        hi = int(np.searchsorted(r1_b, r1_a + tol_ratio, side="right"))
        for j in range(lo, hi):
            r1_bj, r2_bj, cb, ob, vb_idx = tris_b[j]
            if abs(r2_a - r2_bj) >= tol_ratio:
                continue
            sc = ca / cb
            if not (0.18 <= sc <= 5.5):
                continue

            flipped = (oa != ob)
            vec_a = pts_a[va_idx[2]] - pts_a[va_idx[0]]
            vec_b = pts_b[vb_idx[2]] - pts_b[vb_idx[0]]
            vbx = -vec_b[0] if flipped else vec_b[0]
            vby = vec_b[1]
            theta = math.degrees(math.atan2(vec_a[1], vec_a[0]) - math.atan2(vby, vbx)) % 360.0
            cand_matches.append((flipped, math.log(sc), theta, va_idx, vb_idx))

    if len(cand_matches) < 3:
        return None

    # Coarse 2D histogram clustering in (flipped, log_scale, theta)
    # bin sizes: log_scale 0.06 (~6% scale), theta 4.0 deg (90 bins)
    bins = {}
    match_bins = []
    for m_idx, (fl, ls, th, _, _) in enumerate(cand_matches):
        bs = int(math.floor(ls / 0.06))
        bt = int(math.floor(th / 4.0)) % 90
        key = (fl, bs, bt)
        bins[key] = bins.get(key, 0) + 1
        match_bins.append(key)

    # Score each bin with its 3x3 neighborhood
    scored_keys = []
    for fl, bs, bt in bins:
        score = 0
        for ds in (-1, 0, 1):
            for dt in (-1, 0, 1):
                score += bins.get((fl, bs + ds, (bt + dt) % 90), 0)
        scored_keys.append((score, fl, bs, bt))
    scored_keys.sort(key=lambda x: -x[0])

    # Keep top 4 distinct non-flipped peaks and top 2 distinct flipped peaks
    peaks_noflip = []
    peaks_flip = []
    for score, fl, bs, bt in scored_keys:
        if score < 3:
            break
        target_list = peaks_flip if fl else peaks_noflip
        max_keep = 2 if fl else 4
        if len(target_list) >= max_keep:
            continue
        if any(abs(pbs - bs) <= 1 and min(abs(pbt - bt), 90 - abs(pbt - bt)) <= 1 for _, _, pbs, pbt in target_list):
            continue
        target_list.append((score, fl, bs, bt))
    peaks = peaks_noflip + peaks_flip

    w_a, h_a = shape_a
    tol_px = min(4.5, max(3.0, 0.003 * max(w_a, h_a)))
    max_rms = min(2.2, max(1.8, 0.0018 * max(w_a, h_a)))
    best_solution = None
    best_score_key = None

    for _, fl, bs, bt in peaks:
        cluster = []
        for m_idx, (c_fl, c_bs, c_bt) in enumerate(match_bins):
            if c_fl == fl and abs(c_bs - bs) <= 1 and min(abs(c_bt - bt), 90 - abs(c_bt - bt)) <= 1:
                cluster.append(cand_matches[m_idx])
        if len(cluster) < 2:
            continue

        votes = {}
        for _, _, _, va_idx, vb_idx in cluster:
            for m in range(3):
                k = (va_idx[m], vb_idx[m])
                votes[k] = votes.get(k, 0) + 1

        used_a, used_b = set(), set()
        star_pairs = []
        min_votes = 2 if len(votes) >= 12 else 1
        for (ia, ib), cnt in sorted(votes.items(), key=lambda x: -x[1]):
            if cnt < min_votes:
                break
            if ia not in used_a and ib not in used_b:
                used_a.add(ia)
                used_b.add(ib)
                star_pairs.append((pts_b[ib], pts_a[ia]))

        if len(star_pairs) < 4:
            # Relax min_votes to 1 if strictly needed
            used_a.clear()
            used_b.clear()
            star_pairs.clear()
            for (ia, ib), _cnt in sorted(votes.items(), key=lambda x: -x[1]):
                if ia not in used_a and ib not in used_b:
                    used_a.add(ia)
                    used_b.add(ib)
                    star_pairs.append((pts_b[ib], pts_a[ia]))
        if len(star_pairs) < 4:
            continue

        P_b_all = np.array([p[0] for p in star_pairs], dtype=np.float64)
        P_a_all = np.array([p[1] for p in star_pairs], dtype=np.float64)

        ranked_tris = sorted(
            cluster,
            key=lambda x: sum(votes.get((x[3][m], x[4][m]), 0) for m in range(3)),
            reverse=True,
        )

        best_inl = None
        for _, _, _, va_idx, vb_idx in ranked_tris[:30]:
            T_b = np.array([pts_b[vb_idx[0]], pts_b[vb_idx[1]], pts_b[vb_idx[2]]], dtype=np.float64)
            T_a = np.array([pts_a[va_idx[0]], pts_a[va_idx[1]], pts_a[va_idx[2]]], dtype=np.float64)
            fit = _fit_similarity_2d(T_b, T_a, force_flip=fl)
            if fit is None:
                continue
            M_cand, sc_cand, _, _ = fit
            if not (0.18 <= sc_cand <= 5.5):
                continue
            pred_a = _apply_affine(P_b_all, M_cand)
            dists = np.hypot(pred_a[:, 0] - P_a_all[:, 0], pred_a[:, 1] - P_a_all[:, 1])
            inl = np.where(dists <= tol_px)[0]
            if best_inl is None or len(inl) > len(best_inl):
                best_inl = inl
            if len(inl) >= max(8, int(len(star_pairs) * 0.85)):
                break

        if best_inl is None or len(best_inl) < 4:
            continue

        fit2 = _fit_similarity_2d(P_b_all[best_inl], P_a_all[best_inl], force_flip=fl)
        if fit2 is None:
            continue
        M_refit = fit2[0]

        # Expansion pass across all detected stars using mutual nearest neighbors
        exp_b, exp_a = _mutual_nearest_pairs(pts_a, pts_b, M_refit, tol_px)
        if len(exp_b) >= len(best_inl):
            fit3 = _fit_similarity_2d(exp_b, exp_a, force_flip=fl)
            if fit3 is not None:
                M_final, scale, rot_deg, rms = fit3
                inliers_a = exp_a
            else:
                M_final, scale, rot_deg, rms = fit2
                inliers_a = P_a_all[best_inl]
        else:
            M_final, scale, rot_deg, rms = fit2
            inliers_a = P_a_all[best_inl]

        n_inl = len(inliers_a)
        if not fl:
            valid_match = (n_inl >= 6 and rms <= max_rms) or (n_inl >= 5 and rms <= 1.2)
        else:
            valid_match = (n_inl >= 7 and rms <= min(1.8, max_rms)) or (n_inl >= 5 and rms <= 1.0)
        if not valid_match or not (0.18 <= scale <= 5.5):
            continue

        span_x = float(inliers_a[:, 0].max() - inliers_a[:, 0].min())
        span_y = float(inliers_a[:, 1].max() - inliers_a[:, 1].min())
        if span_x < 0.10 * w_a and span_y < 0.10 * h_a:
            continue

        cand_sol = {
            "M_b_to_a": M_final,
            "scale": scale,
            "rot_deg": rot_deg,
            "flipped": fl,
            "matched_stars": n_inl,
            "rms_px": rms,
            "method": "stars",
        }
        cand_key = (not fl and n_inl >= 6, n_inl, -rms)
        if best_solution is None or cand_key > best_score_key:
            best_solution = cand_sol
            best_score_key = cand_key

    return best_solution


def _project_tan_plane(sky_quad, ra0_deg, dec0_deg):
    ra0 = math.radians(ra0_deg)
    dec0 = math.radians(dec0_deg)
    sin_d0 = math.sin(dec0)
    cos_d0 = math.cos(dec0)

    pts = []
    for ra_deg, dec_deg in sky_quad:
        ra = math.radians(ra_deg)
        dec = math.radians(dec_deg)
        dr = ra - ra0
        cos_c = sin_d0 * math.sin(dec) + cos_d0 * math.cos(dec) * math.cos(dr)
        if cos_c <= 1e-4:
            return None
        xi = math.degrees(math.cos(dec) * math.sin(dr) / cos_c)
        eta = math.degrees((cos_d0 * math.sin(dec) - sin_d0 * math.cos(dec) * math.cos(dr)) / cos_c)
        pts.append((xi, eta))
    return np.array(pts, dtype=np.float64)


def _fit_affine_quad(src_quad, dst_quad):
    """Least-squares 2D affine matrix M (3x3) mapping src_quad (4x2) -> dst_quad (4x2)."""
    A = np.column_stack([src_quad[:, 0], src_quad[:, 1], np.ones(4, dtype=np.float64)])
    cx, _, _, _ = np.linalg.lstsq(A, dst_quad[:, 0], rcond=None)
    cy, _, _, _ = np.linalg.lstsq(A, dst_quad[:, 1], rcond=None)
    M = np.eye(3, dtype=np.float64)
    M[0, :] = cx
    M[1, :] = cy
    return M


def _poly_area(poly):
    if poly is None or len(poly) < 3:
        return 0.0
    x = np.array([p[0] for p in poly], dtype=np.float64)
    y = np.array([p[1] for p in poly], dtype=np.float64)
    return 0.5 * float(abs(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))))


def _ensure_ccw(poly):
    if len(poly) < 3:
        return list(poly)
    area2 = 0.0
    for i in range(len(poly)):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % len(poly)]
        area2 += (x1 * y2 - x2 * y1)
    return list(poly) if area2 >= 0.0 else list(reversed(poly))


def _clip_polygon(subject_poly, clip_poly):
    """Sutherland-Hodgman polygon clipping (both convex quads, returns intersection)."""
    if not subject_poly or not clip_poly:
        return []
    clip = _ensure_ccw(clip_poly)
    output = list(subject_poly)

    def _inside(p, a, b):
        return ((b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])) >= -1e-9

    def _intersect(p1, p2, a, b):
        dx1, dy1 = p2[0] - p1[0], p2[1] - p1[1]
        dx2, dy2 = b[0] - a[0], b[1] - a[1]
        denom = dx1 * dy2 - dy1 * dx2
        if abs(denom) < 1e-12:
            return p2
        t = ((a[0] - p1[0]) * dy2 - (a[1] - p1[1]) * dx2) / denom
        return (p1[0] + t * dx1, p1[1] + t * dy1)

    for i in range(len(clip)):
        a = clip[i]
        b = clip[(i + 1) % len(clip)]
        inp = output
        output = []
        if not inp:
            break
        s = inp[-1]
        for e in inp:
            if _inside(e, a, b):
                if not _inside(s, a, b):
                    output.append(_intersect(s, e, a, b))
                output.append(e)
            elif _inside(s, a, b):
                output.append(_intersect(s, e, a, b))
            s = e
    return output


def _tan_center_from_quad(sky_quad):
    xs = [math.cos(math.radians(dec)) * math.cos(math.radians(ra)) for ra, dec in sky_quad]
    ys = [math.cos(math.radians(dec)) * math.sin(math.radians(ra)) for ra, dec in sky_quad]
    zs = [math.sin(math.radians(dec)) for _, dec in sky_quad]
    mx, my, mz = sum(xs), sum(ys), sum(zs)
    ra0 = math.degrees(math.atan2(my, mx)) % 360.0
    dec0 = math.degrees(math.atan2(mz, math.hypot(mx, my)))
    return ra0, dec0


def _tan_to_px_a(sky_quad_a, shape_a):
    w_a, h_a = shape_a
    ra0, dec0 = _tan_center_from_quad(sky_quad_a)
    tan_a = _project_tan_plane(sky_quad_a, ra0, dec0)
    if tan_a is None:
        return None
    px_a = np.array([[0.0, 0.0], [float(w_a), 0.0], [float(w_a), float(h_a)], [0.0, float(h_a)]], dtype=np.float64)
    return _fit_affine_quad(tan_a, px_a), ra0, dec0


def _solve_wcs_transform(meta_a, shape_a, meta_b, shape_b, pts_a=None, pts_b=None):
    sky_a = _get_sky_corners(meta_a)
    sky_b = _get_sky_corners(meta_b)
    if sky_a is None or sky_b is None:
        return None

    res_a = _tan_to_px_a(sky_a, shape_a)
    if res_a is None:
        return None
    M_tan_to_a, ra0, dec0 = res_a

    tan_b = _project_tan_plane(sky_b, ra0, dec0)
    if tan_b is None:
        return None
    w_b, h_b = shape_b
    px_b = np.array([[0.0, 0.0], [float(w_b), 0.0], [float(w_b), float(h_b)], [0.0, float(h_b)]], dtype=np.float64)
    M_tan_to_b = _fit_affine_quad(tan_b, px_b)
    try:
        M_b_to_tan = np.linalg.inv(M_tan_to_b)
    except np.linalg.LinAlgError:
        return None

    M_b_to_a = M_tan_to_a @ M_b_to_tan
    lin = M_b_to_a[:2, :2]
    det = float(np.linalg.det(lin))
    if abs(det) < 1e-8:
        return None
    scale = math.sqrt(abs(det))
    if not (0.10 <= scale <= 10.0):
        return None

    w_a, h_a = shape_a
    quad_a = [(0.0, 0.0), (float(w_a), 0.0), (float(w_a), float(h_a)), (0.0, float(h_a))]
    quad_b_in_a = [tuple(p) for p in _apply_affine(px_b, M_b_to_a)]
    overlap_poly = _clip_polygon(quad_b_in_a, quad_a)
    if _poly_area(overlap_poly) <= 10.0:
        return None

    flipped = det < 0.0
    R_norm = (lin @ (np.diag([-1.0, 1.0]) if flipped else np.eye(2))) / scale
    rot_deg = math.degrees(math.atan2(R_norm[1, 0], R_norm[0, 0]))
    rot_deg = (rot_deg + 180.0) % 360.0 - 180.0

    # WCS-guided local star refinement if both star sets are available
    if pts_a is not None and pts_b is not None and len(pts_a) >= 5 and len(pts_b) >= 5:
        tol_ref = max(14.0, 0.015 * max(w_a, h_a))
        exp_b, exp_a = _mutual_nearest_pairs(pts_a, pts_b, M_b_to_a, tol_ref)
        if len(exp_b) >= 5:
            fit = _fit_similarity_2d(exp_b, exp_a, force_flip=flipped)
            if fit is not None:
                M_ref, sc_ref, rot_ref, rms_ref = fit
                # Tighter refinement pass
                exp_b2, exp_a2 = _mutual_nearest_pairs(pts_a, pts_b, M_ref, 4.5)
                if len(exp_b2) >= 5:
                    fit2 = _fit_similarity_2d(exp_b2, exp_a2, force_flip=flipped)
                    if fit2 is not None:
                        M_ref, sc_ref, rot_ref, rms_ref = fit2
                        exp_a = exp_a2
                if len(exp_a) >= 5 and rms_ref <= 2.5 and 0.10 <= sc_ref <= 10.0:
                    return {
                        "M_b_to_a": M_ref,
                        "scale": sc_ref,
                        "rot_deg": rot_ref,
                        "flipped": flipped,
                        "matched_stars": len(exp_a),
                        "rms_px": rms_ref,
                        "method": "wcs+stars",
                    }

    return {
        "M_b_to_a": M_b_to_a,
        "scale": scale,
        "rot_deg": rot_deg,
        "flipped": flipped,
        "matched_stars": None,
        "rms_px": None,
        "method": "wcs",
    }


def _rotation_about_point(angle_rad, cx, cy):
    c = math.cos(angle_rad)
    s = math.sin(angle_rad)
    tx = cx - c * cx + s * cy
    ty = cy - s * cx - c * cy
    return np.array([[c, -s, tx], [s, c, ty], [0.0, 0.0, 1.0]], dtype=np.float64)


def _pil_affine_tuple(M_in_to_out):
    inv = np.linalg.inv(M_in_to_out)
    return (
        float(inv[0, 0]),
        float(inv[0, 1]),
        float(inv[0, 2]),
        float(inv[1, 0]),
        float(inv[1, 1]),
        float(inv[1, 2]),
    )


def align_photo_pair(
    pil_a,
    pil_b,
    meta_a=None,
    meta_b=None,
    north_up=False,
    fit_overlap=True,
    max_output_dim=1600,
):
    """
    Align & orient Shot B to Shot A (reference) on a common pixel grid.

    Returns dict:
      ok, aligned_a, aligned_b, method, rot_deg, scale, flipped,
      north_up_applied, overlap_pct, matched_stars, rms_px, summary
    """
    if pil_a is None or pil_b is None:
        return {"ok": False, "summary": "Images unavailable for alignment."}

    img_a = pil_a if pil_a.mode == "RGB" else pil_a.convert("RGB")
    img_b = pil_b if pil_b.mode == "RGB" else pil_b.convert("RGB")
    w_a, h_a = img_a.size
    w_b, h_b = img_b.size

    pts_a = _detect_stars(img_a)
    pts_b = _detect_stars(img_b)

    sol = _solve_wcs_transform(meta_a, (w_a, h_a), meta_b, (w_b, h_b), pts_a=pts_a, pts_b=pts_b)
    if sol is None:
        sol = _solve_stars_transform(pts_a, (w_a, h_a), pts_b, (w_b, h_b))

    if sol is None:
        return {
            "ok": False,
            "aligned_a": img_a,
            "aligned_b": img_b,
            "method": None,
            "summary": "Could not match stars or sky WCS between these shots — showing original framing.",
        }

    M_b_to_a = sol["M_b_to_a"]
    M_a_to_out = np.eye(3, dtype=np.float64)
    M_b_to_out = M_b_to_a.copy()
    out_w, out_h = float(w_a), float(h_a)
    north_up_applied = False

    corners_a = np.array([[0.0, 0.0], [float(w_a), 0.0], [float(w_a), float(h_a)], [0.0, float(h_a)]], dtype=np.float64)
    corners_b = np.array([[0.0, 0.0], [float(w_b), 0.0], [float(w_b), float(h_b)], [0.0, float(h_b)]], dtype=np.float64)

    if north_up:
        sky_a = _get_sky_corners(meta_a)
        if sky_a is not None:
            res_tan = _tan_to_px_a(sky_a, (w_a, h_a))
            if res_tan is not None:
                M_tan_to_a = res_tan[0]
                vN = M_tan_to_a[:2, :2] @ np.array([0.0, 1.0], dtype=np.float64)
                n_len = float(np.hypot(vN[0], vN[1]))
                if n_len > 1e-6:
                    d_ang = (-math.pi / 2.0) - math.atan2(vN[1], vN[0])
                    M_rot = _rotation_about_point(d_ang, w_a / 2.0, h_a / 2.0)
                    rot_corners_a = _apply_affine(corners_a, M_rot)
                    min_x = float(rot_corners_a[:, 0].min())
                    min_y = float(rot_corners_a[:, 1].min())
                    max_x = float(rot_corners_a[:, 0].max())
                    max_y = float(rot_corners_a[:, 1].max())
                    M_shift = np.array([[1.0, 0.0, -min_x], [0.0, 1.0, -min_y], [0.0, 0.0, 1.0]], dtype=np.float64)
                    M_a_to_out = M_shift @ M_rot
                    M_b_to_out = M_a_to_out @ M_b_to_a
                    out_w = max(1.0, max_x - min_x)
                    out_h = max(1.0, max_y - min_y)
                    north_up_applied = True

    quad_a_out = [tuple(p) for p in _apply_affine(corners_a, M_a_to_out)]
    quad_b_out = [tuple(p) for p in _apply_affine(corners_b, M_b_to_out)]
    area_a_out = max(1.0, _poly_area(quad_a_out))
    overlap_poly = _clip_polygon(quad_b_out, quad_a_out)
    overlap_area = _poly_area(overlap_poly)
    overlap_pct = max(0.0, min(100.0, 100.0 * (overlap_area / area_a_out)))

    if fit_overlap and overlap_poly and overlap_area > 0.0:
        xs = [p[0] for p in overlap_poly]
        ys = [p[1] for p in overlap_poly]
        x0 = max(0.0, min(xs))
        y0 = max(0.0, min(ys))
        x1 = min(out_w, max(xs))
        y1 = min(out_h, max(ys))
        bw = x1 - x0
        bh = y1 - y0
        if bw >= 64.0 and bh >= 64.0 and (bw * bh) < 0.98 * (out_w * out_h):
            mx = 0.02 * bw
            my = 0.02 * bh
            cx0 = max(0.0, x0 - mx)
            cy0 = max(0.0, y0 - my)
            cx1 = min(out_w, x1 + mx)
            cy1 = min(out_h, y1 + my)
            M_crop = np.array([[1.0, 0.0, -cx0], [0.0, 1.0, -cy0], [0.0, 0.0, 1.0]], dtype=np.float64)
            M_a_to_out = M_crop @ M_a_to_out
            M_b_to_out = M_crop @ M_b_to_out
            out_w = max(1.0, cx1 - cx0)
            out_h = max(1.0, cy1 - cy0)

    if max_output_dim and max(out_w, out_h) > float(max_output_dim):
        cap_s = float(max_output_dim) / max(out_w, out_h)
        M_cap = np.array([[cap_s, 0.0, 0.0], [0.0, cap_s, 0.0], [0.0, 0.0, 1.0]], dtype=np.float64)
        M_a_to_out = M_cap @ M_a_to_out
        M_b_to_out = M_cap @ M_b_to_out
        out_w *= cap_s
        out_h *= cap_s

    final_w = max(16, int(round(out_w)))
    final_h = max(16, int(round(out_h)))

    aligned_a = img_a.transform(
        (final_w, final_h),
        _AFFINE,
        _pil_affine_tuple(M_a_to_out),
        resample=_BICUBIC,
        fillcolor=_FILL_RGB,
    )
    aligned_b = img_b.transform(
        (final_w, final_h),
        _AFFINE,
        _pil_affine_tuple(M_b_to_out),
        resample=_BICUBIC,
        fillcolor=_FILL_RGB,
    )

    method = sol["method"]
    rot_deg = sol["rot_deg"]
    scale = sol["scale"]
    flipped = sol["flipped"]
    m_stars = sol["matched_stars"]
    rms_px = sol["rms_px"]

    if method == "stars":
        m_label = f"Aligned ({m_stars} stars, {rms_px:.1f} px RMS)"
    elif method == "wcs+stars":
        m_label = f"Aligned (WCS + {m_stars} stars, {rms_px:.1f} px RMS)"
    else:
        m_label = "Aligned (Sky WCS)"

    details = [f"Rot {rot_deg:+.1f}°", f"Scale {scale:.2f}×"]
    if flipped:
        details.append("Mirrored")
    details.append(f"Overlap {overlap_pct:.0f}%")
    if north_up_applied:
        details.append("North Up")

    return {
        "ok": True,
        "aligned_a": aligned_a,
        "aligned_b": aligned_b,
        "method": method,
        "rot_deg": round(rot_deg, 2),
        "scale": round(scale, 3),
        "flipped": bool(flipped),
        "north_up_applied": north_up_applied,
        "overlap_pct": round(overlap_pct, 1),
        "matched_stars": m_stars,
        "rms_px": round(rms_px, 2) if rms_px is not None else None,
        "summary": f"{m_label} • " + " • ".join(details),
    }
