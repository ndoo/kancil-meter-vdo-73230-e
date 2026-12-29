"""Compiled Dijkstra for search.Sketch.route, over array snapshots of the sketch.

Chord ends are encoded as (kind, a, b): kind 0 a site (a = vertex,
b = cutout contact or 0), kind 1 an
existing crossing (a = edge, b = index in the edge's order), kind 2 a new
crossing (a = edge, b = slot).
"""
import heapq

import numpy as np
from numba import njit

INF = 1e18


@njit(cache=True)
def _perim(t, kind, a, b, tri_v, voff, side_rev, side_e, n_order, ins_e, ins_s):
    if kind == 0:
        for m in range(3):
            if tri_v[t, m] == a:
                return m + voff[b, t]
        return -1.0
    k = a
    n = n_order[k]
    if kind == 1:
        s = -1
        for q in range(2):
            if ins_e[q] == k:
                s = ins_s[q]
        if s >= 0:
            frac = ((b + 1) if b < s else (b + 2)) / (n + 2)
        else:
            frac = (b + 1) / (n + 1)
    else:
        frac = (b + 1) / (n + 2)
    for m in range(3):
        if side_e[t, m] == k:
            return m + (1.0 - frac if side_rev[t, m] else frac)
    return -1.0


@njit(cache=True)
def _crossed(t, k1, a1, b1, k2, a2, b2, ins_e, ins_s, tri_v, voff, side_rev, side_e,
             n_order, ch_ptr, ch_end, ch_net, own_net, nets_out):
    """Number of distinct nets crossed (written to nets_out); -1 if own_net is
    among them."""
    p1 = _perim(t, k1, a1, b1, tri_v, voff, side_rev, side_e, n_order, ins_e, ins_s)
    p2 = _perim(t, k2, a2, b2, tri_v, voff, side_rev, side_e, n_order, ins_e, ins_s)
    if p1 > p2:
        p1, p2 = p2, p1
    cnt = 0
    hit_own = False
    for c in range(ch_ptr[t], ch_ptr[t + 1]):
        q1 = _perim(t, ch_end[c, 0], ch_end[c, 1], ch_end[c, 2], tri_v, voff, side_rev,
                    side_e, n_order, ins_e, ins_s)
        q2 = _perim(t, ch_end[c, 3], ch_end[c, 4], ch_end[c, 5], tri_v, voff, side_rev,
                    side_e, n_order, ins_e, ins_s)
        d = min(abs(q1 - p1), abs(q1 - p2), abs(q2 - p1), abs(q2 - p2))
        if d < 1e-9:
            continue
        if (p1 < q1 < p2) != (p1 < q2 < p2):
            nn = ch_net[c]
            if nn == own_net:
                hit_own = True
            seen = False
            for i in range(cnt):
                if nets_out[i] == nn:
                    seen = True
            if not seen:
                nets_out[cnt] = nn
                cnt += 1
    if hit_own and cnt > 0:
        return -1 - cnt
    return cnt


@njit(cache=True)
def _free(t, k1, a1, b1, k2, a2, b2, ins_e, ins_s, tri_v, voff, side_rev, side_e,
          n_order, ch_ptr, ch_end, ch_net, net, soft, pres, thist, buf):
    c = _crossed(t, k1, a1, b1, k2, a2, b2, ins_e, ins_s, tri_v, voff, side_rev, side_e,
                 n_order, ch_ptr, ch_end, ch_net, net, buf)
    if c == 0:
        return 0.0
    if not soft or c < 0:
        return INF
    return pres * (1.0 + thist[t]) * c


@njit(cache=True)
def _step(k, cap, own_i, own_j, capvals, cnt, av, fits_w, fits_k, K, NECK, hist, x1, x0):
    """Length factor of a step across edge k: 1, plus the width the new track
    takes from the tracks already there and from itself; INF when the tracks do not fit.
    x1, x0: room taken by larger clearances with the new track and without it."""
    n0 = 0
    for c in range(capvals.shape[0]):
        n0 += cnt[k, c]
    a1 = av[k, own_i + 2 * own_j] - x1
    w1 = -1.0
    k1 = 0.0
    for f in range(fits_w.shape[0]):
        wb, kk = fits_w[f], fits_k[f]
        s = min(cap, wb)
        for c in range(capvals.shape[0]):
            s += cnt[k, c] * min(capvals[c], wb)
        if s + n0 * kk <= a1 + 1e-6:
            w1, k1 = wb, kk
            break
    if w1 < 0:
        return INF
    c0 = 0.0
    if n0 > 0:
        c0 = -1.0
        a0 = av[k, 0] - x0
        for f in range(fits_w.shape[0]):
            wb, kk = fits_w[f], fits_k[f]
            s = 0.0
            for c in range(capvals.shape[0]):
                s += cnt[k, c] * min(capvals[c], wb)
            if s + (n0 - 1) * kk <= a0 + 1e-6:
                lost = 0.0
                for c in range(capvals.shape[0]):
                    lost += cnt[k, c] * (capvals[c] - min(capvals[c], wb))
                c0 = NECK * (lost + (n0 - 1) * (K - kk))
                break
        if c0 < 0:
            return INF
    lost = cap - min(cap, w1)
    for c in range(capvals.shape[0]):
        lost += cnt[k, c] * (capvals[c] - min(capvals[c], w1))
    n1 = n0 + 1
    return 1.0 + hist[k] + max(0.0, NECK * (lost + (n1 - 1) * (K - k1)) - c0)


@njit(cache=True)
def _beside(p, q, net, nb):
    """Do slots p and q have a neighbouring track of the same other net?"""
    for a in range(2):
        n = nb[p, a]
        if n >= 0 and n != net and (n == nb[q, 0] or n == nb[q, 1]):
            return True
    return False


@njit(cache=True)
def route(net, cap, sv, src_c, src_ok, tgt_site, tgt_ok, join_e, join_i,
          tri_v, tri_raw, tri_e_raw, voff, side_rev, side_e, etri, edges, blocked,
          src_d, tgt_row, tgt_c, tgt_d, emid, n_order, base, ch_ptr, ch_end, ch_net, capvals, cnt, av,
          fits_w, fits_k, K, NECK, hist, soft, pres, thist, nb, weight, x_slot, x_now):
    """Returns (found, cost, end_kind, end_a, t0, steps[n, 3]).
    tgt_site: per site, 1 if the net's copper; tgt_ok[t, m]: wedge test for
    tri_raw[t, m] as a target; src_ok[t]: wedge test for sv; src_d[k] and
    tgt_d[tgt_row[v], k]: distance from edge k's middle to the pad's copper.
    nb[base[k] // 2 + s]: nets on either side of slot s of edge k, -1 for none;
    a step that keeps a neighbour costs weight less per unit of length.
    x_slot[base[k] // 2 + s], x_now[k]: room taken by larger clearances on edge k
    with a track of net added at slot s, and without it."""
    nst = base[-1]
    dist = np.full(nst, INF)
    prev = np.full(nst, -1, np.int64)
    st_k = np.empty(nst, np.int64)
    st_s = np.empty(nst, np.int64)
    st_t = np.empty(nst, np.int64)
    E = edges.shape[0]
    for k in range(E):
        for s in range(n_order[k] + 1):
            for side in range(2):
                i = base[k] + 2 * s + side
                st_k[i], st_s[i], st_t[i] = k, s, etri[k, side]
    buf = np.empty(64, np.int64)
    ins_e = np.full(2, -1, np.int64)
    ins_s = np.full(2, -1, np.int64)
    heap = [(0.0, 0, 0)]
    heap.pop()
    cnt_push = 0
    T = tri_v.shape[0]
    for t in range(T):
        if blocked[t] or not src_ok[t]:
            continue
        has = False
        for m in range(3):
            if tri_raw[t, m] == sv:
                has = True
        if not has:
            continue
        for q in range(3):
            k = tri_e_raw[t, q]
            oi = 1 if edges[k, 0] == sv else 0
            oj = 1 if edges[k, 1] == sv else 0
            side = 1 if etri[k, 0] == t else 0
            nt = etri[k, side]
            if nt < 0 or blocked[nt]:
                continue
            d = src_d[k]
            x = -1.0
            for s in range(n_order[k] + 1):
                if x_slot[base[k] // 2 + s] != x:
                    x = x_slot[base[k] // 2 + s]
                    c = _step(k, cap, oi, oj, capvals, cnt, av, fits_w, fits_k, K, NECK, hist, x, x_now[k])
                if c >= INF:
                    continue
                ins_e[0], ins_s[0] = k, s
                fc = _free(t, 0, sv, src_c, 2, k, s, ins_e, ins_s, tri_v, voff, side_rev,
                           side_e, n_order, ch_ptr, ch_end, ch_net, net, soft, pres, thist, buf)
                if fc >= INF:
                    continue
                cost = d * c + fc
                i = base[k] + 2 * s + side
                if cost < dist[i] - 1e-9:
                    dist[i] = cost
                    prev[i] = -1 - t
                    cnt_push += 1
                    heapq.heappush(heap, (cost, cnt_push, i))
    ins_e[0], ins_s[0] = -1, -1
    best_c, best_st, best_kind, best_a = INF, -1, -1, -1
    while len(heap) > 0:
        cost, _, i = heapq.heappop(heap)
        if cost > dist[i] + 1e-9:
            continue
        if best_st >= 0 and cost >= best_c:
            break
        k, s, t = st_k[i], st_s[i], st_t[i]
        here = emid[k]
        ins_e[0], ins_s[0] = k, s
        ins_e[1], ins_s[1] = -1, -1
        for m in range(3):
            v = tri_raw[t, m]
            if tgt_site[v] and tgt_ok[t, m]:
                fc = _free(t, 2, k, s, 0, v, tgt_c[tgt_row[v]], ins_e, ins_s, tri_v, voff, side_rev,
                           side_e, n_order, ch_ptr, ch_end, ch_net, net, soft, pres, thist, buf)
                if fc >= INF:
                    continue
                c = cost + tgt_d[tgt_row[v], k] + fc
                if best_st < 0 or c < best_c:
                    best_c, best_st, best_kind, best_a = c, i, 0, v
        for jx in range(join_e.shape[0]):
            kx = join_e[jx]
            if etri[kx, 0] != t and etri[kx, 1] != t:
                continue
            if kx == k:
                idx = join_i[jx]
                if idx == s - 1 or idx == s:
                    if best_st < 0 or cost < best_c:
                        best_c, best_st, best_kind, best_a = cost, i, 1, jx
            else:
                fc = _free(t, 2, k, s, 1, kx, join_i[jx], ins_e, ins_s, tri_v, voff,
                           side_rev, side_e, n_order, ch_ptr, ch_end, ch_net, net, soft,
                           pres, thist, buf)
                if fc < INF:
                    c = cost + np.sqrt(((emid[kx] - here) ** 2).sum()) + fc
                    if best_st < 0 or c < best_c:
                        best_c, best_st, best_kind, best_a = c, i, 1, jx
        for q in range(3):
            mm = tri_e_raw[t, q]
            if mm == k:
                continue
            oi = tgt_site[edges[mm, 0]]
            oj = tgt_site[edges[mm, 1]]
            side = 1 if etri[mm, 0] == t else 0
            nt = etri[mm, side]
            if nt < 0 or blocked[nt]:
                continue
            L = np.sqrt(((emid[mm] - here) ** 2).sum())
            x = -1.0
            for s2 in range(n_order[mm] + 1):
                if x_slot[base[mm] // 2 + s2] != x:
                    x = x_slot[base[mm] // 2 + s2]
                    c = _step(mm, cap, oi, oj, capvals, cnt, av, fits_w, fits_k, K, NECK, hist, x, x_now[mm])
                if c >= INF:
                    continue
                ins_e[1], ins_s[1] = mm, s2
                fc = _free(t, 2, k, s, 2, mm, s2, ins_e, ins_s, tri_v, voff, side_rev,
                           side_e, n_order, ch_ptr, ch_end, ch_net, net, soft, pres, thist, buf)
                if fc >= INF:
                    continue
                gain = weight if _beside(base[k] // 2 + s, base[mm] // 2 + s2, net, nb) else 0.0
                nc = cost + L * (c - gain) + fc
                j = base[mm] + 2 * s2 + side
                if nc < dist[j] - 1e-9:
                    dist[j] = nc
                    prev[j] = i
                    cnt_push += 1
                    heapq.heappush(heap, (nc, cnt_push, j))
            ins_e[1], ins_s[1] = -1, -1
    if best_st < 0:
        return False, 0.0, -1, -1, -1, np.empty((0, 3), np.int64)
    path = []
    i = best_st
    while i >= 0:
        path.append(i)
        i = prev[i]
    t0 = -1 - i
    steps = np.empty((len(path), 3), np.int64)
    for q in range(len(path)):
        j = path[len(path) - 1 - q]
        steps[q, 0], steps[q, 1], steps[q, 2] = st_k[j], st_s[j], st_t[j]
    return True, best_c, best_kind, best_a, t0, steps
