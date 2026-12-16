#!/usr/bin/env python3
"""Analise das Questoes 4.3 e 4.4 da Parte 4 (decomposicao pitagorica).

Le todas as repeticoes rep* em um diretorio (ex.: dados/p4/reno-n2-B100),
detecta as reducoes de janela com ig_metrics.detect_backoffs, agrupa-as em
eventos de perda e calcula:
  - Questao 4.3: comparacao de U(t) imediatamente antes e imediatamente depois
    de cada evento de perda (apos o fim da recuperacao PRR), separando eventos
    sincronizados (m = n fluxos) de eventos parciais (m < n) e timeouts.
  - Questao 4.4: razao por ciclo U_{m+1}/U_m nos estados pre-perda, filtrando
    ciclos limpos apos todos os fluxos sairem do slow start e acima do piso de
    ruido de quantizacao ~(2 * w_bar)^{-2} (e sempre > 1e-8), com IC 95% nas
    repeticoes e comparacao com beta^2 = 0.25.

Uso:
    python3 analyze_p4_cycles.py dados/p4/reno-n2-B100
    python3 analyze_p4_cycles.py dados/p4/reno-n2-B100 --plot p4-cycles-summary.png
"""

from __future__ import annotations

import argparse
import glob
import json
import math
import os
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from ig_metrics import aligned, decompose_series, detect_backoffs, load_run, unfairness  # noqa: E402

# Quantis t_{0.975, df} bilaterais (IC 95%) para nao depender de scipy
_T_CRIT_95 = {
    1: 12.7062, 2: 4.3027, 3: 3.1824, 4: 2.7764, 5: 2.5706,
    6: 2.4469, 7: 2.3646, 8: 2.3060, 9: 2.2622, 10: 2.2281,
    11: 2.2010, 12: 2.1788, 13: 2.1604, 14: 2.1448, 15: 2.1314,
    16: 2.1199, 17: 2.1098, 18: 2.1009, 19: 2.0930, 20: 2.0860,
    25: 2.0595, 30: 2.0423,
}


def t_crit_95(df: int) -> float:
    if df <= 0:
        return float("nan")
    if df in _T_CRIT_95:
        return _T_CRIT_95[df]
    if df < 25:
        return 2.0860
    if df < 30:
        return 2.0595
    return 1.9600


def mean_ci95(values: list[float] | np.ndarray) -> dict[str, float]:
    arr = np.asarray(values, dtype=float)
    arr = arr[np.isfinite(arr)]
    k = int(arr.size)
    if k == 0:
        return {"n": 0, "mean": float("nan"), "std": float("nan"), "ci95": float("nan"),
                "low": float("nan"), "high": float("nan")}
    m = float(np.mean(arr))
    if k == 1:
        return {"n": 1, "mean": m, "std": float("nan"), "ci95": float("nan"),
                "low": float("nan"), "high": float("nan")}
    sd = float(np.std(arr, ddof=1))
    half = float(t_crit_95(k - 1) * sd / math.sqrt(k))
    return {"n": k, "mean": m, "std": sd, "ci95": half, "low": m - half, "high": m + half}


def find_prr_end_time(df: pd.DataFrame, t_start: float, max_recovery_s: float) -> float:
    """Encontra o instante em que a descida PRR de um fluxo termina apos t_start.

    A descida termina quando a cwnd atinge o vale local e comeca a subir (ou ao atingir
    ssthresh e estabilizar), limitado por max_recovery_s.
    """
    t = df["t_s"].to_numpy(dtype=float)
    c = df["cwnd_pkts"].to_numpy(dtype=float)
    i0 = int(np.searchsorted(t, t_start, side="left"))
    if i0 >= t.size:
        return t_start
    t_lim = t_start + max_recovery_s
    min_c = c[i0]
    min_idx = i0
    for k in range(i0 + 1, t.size):
        if t[k] > t_lim:
            break
        if c[k] <= min_c:
            min_c = c[k]
            min_idx = k
        else:
            # cwnd comecou a subir: o vale foi em min_idx
            return float(t[min_idx])
    return float(t[min_idx])


def group_events(
    per_flow_backoffs: list[tuple[float, str, bool]],
    delta: float,
) -> list[dict]:
    """Agrupa reducoes individuais (t, flow_name, is_timeout) em eventos dentro de delta s."""
    ordered = sorted(per_flow_backoffs, key=lambda item: item[0])
    events: list[dict] = []
    i = 0
    while i < len(ordered):
        t_first = ordered[i][0]
        group = [ordered[i]]
        j = i + 1
        while j < len(ordered) and (ordered[j][0] - t_first) <= delta:
            group.append(ordered[j])
            j += 1
        flows_hit = sorted({g[1] for g in group})
        has_timeout = any(g[2] for g in group)
        events.append({
            "t_start": float(t_first),
            "t_last_trigger": float(group[-1][0]),
            "flows_hit": flows_hit,
            "m": len(flows_hit),
            "has_timeout": has_timeout,
            "members": [(float(g[0]), g[1], bool(g[2])) for g in group],
        })
        i = j
    return events


def analyze_single_rep(
    run_dir: str,
    delta_s: float | None = None,
    pre_margin_s: float = 0.03,
    post_margin_s: float = 0.03,
    noise_mult: float = 10.0,
) -> dict:
    flows, meta = load_run(run_dir)
    a = meta.get("args", {})
    n = int(a.get("n", len(flows)))
    bw_mbps = float(a.get("bw", 10.0))
    buf_pkts = int(a.get("buffer", 100))
    rtt_prop_ms = float(meta.get("rtt_prop_ms_por_fluxo", [40.0])[0])
    stagger_s = float(a.get("stagger", 15.0))

    # Capacidade c = BDP + B em pacotes (MTU=1500 B e MSS=1448 B)
    bdp_mtu = (bw_mbps * 1e6 * (rtt_prop_ms * 1e-3)) / (8.0 * 1500.0)
    bdp_mss = (bw_mbps * 1e6 * (rtt_prop_ms * 1e-3)) / (8.0 * 1448.0)
    c_mtu = bdp_mtu + buf_pkts
    c_mss = bdp_mss + buf_pkts

    # Grade temporal alinhada (passo 10 ms)
    t_grid, X, names = aligned(flows, column="cwnd_pkts", dt=0.01)
    mu = np.ones(n, dtype=float)
    decomp = decompose_series(X, mu, c_mtu)
    valid_decomp = np.isfinite(decomp["D"])
    max_pyth_err = float(
        np.max(np.abs(decomp["D"][valid_decomp] - (decomp["U"][valid_decomp] + decomp["I"][valid_decomp])))
    ) if np.any(valid_decomp) else float("nan")

    # RTT efetivo medido (srtt) apos todos os fluxos entrarem
    t_all_active = (n - 1) * stagger_s
    srtt_vals = []
    for df in flows.values():
        sub = df[df["t_s"] >= t_all_active + 2.0]["srtt_ms"].dropna()
        if len(sub):
            srtt_vals.append(sub.to_numpy(dtype=float))
    srtt_all = np.concatenate(srtt_vals) if srtt_vals else np.array([rtt_prop_ms])
    srtt_median_ms = float(np.median(srtt_all))
    srtt_p90_ms = float(np.percentile(srtt_all, 90))
    # Janela de agrupamento padrao: ~2 RTTs efetivos (minimo 0.25 s)
    eff_delta = delta_s if delta_s is not None else max(0.25, 2.0 * srtt_p90_ms * 1e-3)
    max_recovery_s = max(0.35, 2.5 * srtt_p90_ms * 1e-3)

    # Deteccao de backoffs por fluxo e fim do slow start de cada fluxo
    all_triggers: list[tuple[float, str, bool]] = []
    first_ss_exit: dict[str, float] = {}
    per_flow_counts: dict[str, dict[str, int]] = {}
    for fname, df in flows.items():
        tr, tt = detect_backoffs(df["t_s"], df["cwnd_pkts"], df["ssthresh_pkts"])
        per_flow_counts[fname] = {"reducoes": int(tr.size), "timeouts": int(tt.size)}
        for x in tr:
            all_triggers.append((float(x), fname, False))
        for x in tt:
            all_triggers.append((float(x), fname, True))
        # Primeiro instante em que ssthresh deixa de ser NaN (saida do slow start)
        ss_valid = df.dropna(subset=["ssthresh_pkts"])
        if len(ss_valid):
            first_ss_exit[fname] = float(ss_valid["t_s"].iloc[0])
        elif tr.size or tt.size:
            first_ss_exit[fname] = float(min(list(tr) + list(tt)))
        else:
            first_ss_exit[fname] = float("inf")

    t_all_exited_ss = max(first_ss_exit.values()) if first_ss_exit else float("inf")

    # Agrupar em eventos de perda
    raw_events = group_events(all_triggers, delta=eff_delta)

    # Avaliar U_antes e U_depois para eventos em que todos os n fluxos estao ativos
    def _sample_at(t_target: float) -> tuple[np.ndarray, float]:
        idx = int(np.searchsorted(t_grid, t_target, side="right")) - 1
        idx = max(0, min(idx, t_grid.size - 1))
        x = X[idx]
        if np.any(~np.isfinite(x)) or np.any(x <= 0):
            return x, float("nan")
        return x, unfairness(x, mu)

    events_eval: list[dict] = []
    for ev_id, ev in enumerate(raw_events):
        t_pre = ev["t_start"] - pre_margin_s
        x_pre, u_pre = _sample_at(t_pre)
        if not np.isfinite(u_pre):
            continue  # antes de todos os n fluxos iniciarem

        # Fim da recuperacao PRR entre todos os fluxos atingidos nesse evento
        prr_ends = [
            find_prr_end_time(flows[fname], t_trig, max_recovery_s=max_recovery_s)
            for (t_trig, fname, _is_to) in ev["members"]
        ]
        t_prr_end = max(prr_ends) if prr_ends else ev["t_last_trigger"]
        t_post = t_prr_end + post_margin_s
        x_post, u_post = _sample_at(t_post)

        # Tambem avalia logo apos t_last_trigger + 1 RTT efetivo para checagem
        du = float(u_post - u_pre) if np.isfinite(u_post) else float("nan")
        ratio_post_pre = float(u_post / u_pre) if (np.isfinite(u_post) and u_pre > 1e-12) else float("nan")

        events_eval.append({
            "event_id": ev_id,
            "t_start": ev["t_start"],
            "t_pre": float(t_pre),
            "t_prr_end": float(t_prr_end),
            "t_post": float(t_post),
            "m": ev["m"],
            "synchronized": bool(ev["m"] == n),
            "flows_hit": ",".join(ev["flows_hit"]),
            "has_timeout": ev["has_timeout"],
            "after_all_ss": bool(ev["t_start"] >= t_all_exited_ss - 1e-6),
            "cwnd_pre": [float(v) for v in x_pre],
            "sum_cwnd_pre": float(np.sum(x_pre)),
            "cwnd_post": [float(v) for v in x_post] if np.all(np.isfinite(x_post)) else [],
            "U_pre": float(u_pre),
            "U_post": float(u_post),
            "dU": du,
            "abs_dU": abs(du) if np.isfinite(du) else float("nan"),
            "U_post_over_U_pre": ratio_post_pre,
        })

    # Estatisticas da Questao 4.2/4.3 (capacidade pre-perda e MD preserva U?)
    sum_pre_all = [e["sum_cwnd_pre"] for e in events_eval if e["after_all_ss"] and not e["has_timeout"]]
    mean_sum_pre = float(np.mean(sum_pre_all)) if sum_pre_all else float("nan")
    w_bar_pre = mean_sum_pre / n if np.isfinite(mean_sum_pre) else (c_mtu / n)
    u1_floor = (2.0 * w_bar_pre) ** (-2)
    noise_floor = max(1e-8, float(noise_mult) * u1_floor)

    # Questao 4.4: ciclos limpos m -> m+1
    # Ciclo limpo:
    #   - evento m ocorreu apos todos os fluxos sairem do slow start (t_start_m >= t_all_exited_ss)
    #   - nenhum timeout em m ou m+1
    #   - U_m acima do piso de ruido (noise_floor) e U_{m+1} > 1e-8 (tambem anotamos se U_{m+1} > noise_floor)
    clean_cycles: list[dict] = []
    for k in range(len(events_eval) - 1):
        e0 = events_eval[k]
        e1 = events_eval[k + 1]
        if not e0["after_all_ss"]:
            continue
        if e0["has_timeout"] or e1["has_timeout"]:
            continue
        u0, u1 = e0["U_pre"], e1["U_pre"]
        if u0 <= noise_floor or u1 <= 1e-8:
            continue
        ratio = float(u1 / u0)
        clean_cycles.append({
            "cycle_idx": len(clean_cycles) + 1,
            "t_m": e0["t_start"],
            "t_m1": e1["t_start"],
            "dt_cycle_s": float(e1["t_start"] - e0["t_start"]),
            "m_at_start": e0["m"],
            "sync_at_start": e0["synchronized"],
            "U_m": u0,
            "U_m1": u1,
            "ratio": ratio,
            "both_above_floor": bool(u1 > noise_floor),
        })

    # Resumo 4.3 por tipo de evento (apenas apos slow start e sem timeout)
    ev_aimd = [e for e in events_eval if e["after_all_ss"] and not e["has_timeout"]]
    ev_sync = [e for e in ev_aimd if e["synchronized"]]
    ev_unsync = [e for e in ev_aimd if not e["synchronized"]]

    def _summarize_43(ev_list: list[dict]) -> dict:
        abs_du = [e["abs_dU"] for e in ev_list if np.isfinite(e["abs_dU"])]
        ratios = [e["U_post_over_U_pre"] for e in ev_list if np.isfinite(e["U_post_over_U_pre"]) and e["U_pre"] > noise_floor]
        return {
            "count": len(ev_list),
            "median_abs_dU": float(np.median(abs_du)) if abs_du else float("nan"),
            "mean_abs_dU": float(np.mean(abs_du)) if abs_du else float("nan"),
            "max_abs_dU": float(np.max(abs_du)) if abs_du else float("nan"),
            "count_above_floor": len(ratios),
            "median_U_post_over_U_pre": float(np.median(ratios)) if ratios else float("nan"),
            "mean_U_post_over_U_pre": float(np.mean(ratios)) if ratios else float("nan"),
        }

    ratios_strict = [c["ratio"] for c in clean_cycles if c["both_above_floor"]]
    ratios_sync_strict = [c["ratio"] for c in clean_cycles if c["both_above_floor"] and c["sync_at_start"]]
    ratios_all_um = [c["ratio"] for c in clean_cycles]

    return {
        "rep": os.path.basename(run_dir),
        "run_dir": run_dir,
        "n": n,
        "bw_mbps": bw_mbps,
        "buffer_pkts": buf_pkts,
        "rtt_prop_ms": rtt_prop_ms,
        "srtt_median_ms": srtt_median_ms,
        "srtt_p90_ms": srtt_p90_ms,
        "delta_s": eff_delta,
        "c_bdp_mtu_plus_B": c_mtu,
        "c_bdp_mss_plus_B": c_mss,
        "mean_sum_cwnd_pre": mean_sum_pre,
        "w_bar_pre": w_bar_pre,
        "u1_floor": u1_floor,
        "noise_floor": noise_floor,
        "max_pythagorean_err": max_pyth_err,
        "t_all_exited_ss": t_all_exited_ss,
        "per_flow_counts": per_flow_counts,
        "n_events_total_all_active": len(events_eval),
        "n_events_aimd": len(ev_aimd),
        "n_events_sync": len(ev_sync),
        "n_events_unsync": len(ev_unsync),
        "n_events_timeout": sum(1 for e in events_eval if e["has_timeout"]),
        "frac_sync_aimd": (len(ev_sync) / len(ev_aimd)) if ev_aimd else float("nan"),
        "q43_sync": _summarize_43(ev_sync),
        "q43_unsync": _summarize_43(ev_unsync),
        "n_clean_cycles_strict": len(ratios_strict),
        "n_clean_cycles_sync_strict": len(ratios_sync_strict),
        "n_clean_cycles_um_above_floor": len(ratios_all_um),
        "mean_ratio_strict": float(np.mean(ratios_strict)) if ratios_strict else float("nan"),
        "mean_ratio_sync_strict": float(np.mean(ratios_sync_strict)) if ratios_sync_strict else float("nan"),
        "mean_ratio_um_above_floor": float(np.mean(ratios_all_um)) if ratios_all_um else float("nan"),
        "events": events_eval,
        "clean_cycles": clean_cycles,
    }


def make_summary_plot(rep_results: list[dict], out_path: str) -> None:
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.4))

    # Painel 1 (Questao 4.3): U_depois vs U_antes (escala log-log) por m=2 vs m=1
    ax = axes[0]
    sync_pre, sync_post = [], []
    unsync_pre, unsync_post = [], []
    floor_val = float(np.nanmean([r["noise_floor"] for r in rep_results]))
    for r in rep_results:
        for e in r["events"]:
            if not e["after_all_ss"] or e["has_timeout"]:
                continue
            if e["U_pre"] <= 1e-8 or e["U_post"] <= 1e-8:
                continue
            if e["synchronized"]:
                sync_pre.append(e["U_pre"])
                sync_post.append(e["U_post"])
            else:
                unsync_pre.append(e["U_pre"])
                unsync_post.append(e["U_post"])

    all_u = sync_pre + sync_post + unsync_pre + unsync_post
    if all_u:
        umin = max(1e-7, min(all_u) * 0.5)
        umax = max(all_u) * 2.0
        ax.plot([umin, umax], [umin, umax], "k--", lw=1.0, label=r"$U_{\mathrm{depois}} = U_{\mathrm{antes}}$ (MD ideal)")
        ax.axvline(floor_val, color="0.5", ls=":", lw=1.0, label=rf"piso filtro $\approx {floor_val:.1e}$")
        ax.axhline(floor_val, color="0.5", ls=":", lw=1.0)
    if sync_pre:
        ax.scatter(sync_pre, sync_post, s=26, alpha=0.8, color="tab:blue", label=f"Sincronizados (m=2, N={len(sync_pre)})")
    if unsync_pre:
        ax.scatter(unsync_pre, unsync_post, s=36, alpha=0.85, marker="x", color="tab:red",
                   label=f"Parciais (m=1, N={len(unsync_pre)})")
    ax.set_xscale("log")
    ax.set_yscale("log")
    ax.set_xlabel(r"$U$ antes da perda")
    ax.set_ylabel(r"$U$ depois da recuperacao PRR")
    ax.set_title("Questao 4.3: Efeito da MD sobre U")
    ax.grid(True, which="both", alpha=0.25)
    ax.legend(fontsize=7.5, loc="upper left")

    # Painel 2 (Questao 4.4): razao U_{m+1}/U_m (ciclos apos perda m=2 acima do piso)
    ax2 = axes[1]
    xs = np.arange(1, len(rep_results) + 1)
    rep_means = []
    for idx, r in enumerate(rep_results, start=1):
        cyc_sync = [c["ratio"] for c in r["clean_cycles"] if c["both_above_floor"] and c["sync_at_start"]]
        if cyc_sync:
            ax2.scatter(np.full(len(cyc_sync), idx), cyc_sync, s=34, color="tab:blue", alpha=0.8,
                        label="Ciclo limpo (m=2)" if idx == 1 else None)
            m = float(np.mean(cyc_sync))
            rep_means.append(m)
            ax2.plot([idx - 0.22, idx + 0.22], [m, m], color="black", lw=2.0,
                     label="Media da repeticao" if idx == 1 else None)

    ax2.axhline(0.25, color="tab:green", ls="--", lw=1.4, label=r"Teoria Reno ($\beta^2 = 0{,}25$)")
    stats = mean_ci95(rep_means)
    if np.isfinite(stats["ci95"]):
        ax2.axhspan(stats["low"], stats["high"], color="tab:orange", alpha=0.20,
                    label=rf"IC 95% reps: ${stats['mean']:.3f} \pm {stats['ci95']:.3f}$")
    ax2.set_xticks(xs)
    ax2.set_xticklabels([r["rep"] for r in rep_results])
    ax2.set_ylabel(r"Razao por ciclo $U_{m+1} / U_m$")
    ax2.set_title("Questao 4.4: Contracao de U por ciclo limpo")
    ax2.set_ylim(bottom=0.0, top=max(0.65, min(1.15, float(np.nanmax([c["ratio"] for r in rep_results for c in r["clean_cycles"] if c["both_above_floor"] and c["sync_at_start"]] + [0.6])) * 1.12)))
    ax2.grid(True, axis="y", alpha=0.25)
    ax2.legend(fontsize=7.5, loc="upper right")

    fig.tight_layout()
    fig.savefig(out_path, dpi=150)
    print(f"gravado {out_path}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("base_dir", help="Diretorio com rep1, rep2, ... (ex.: dados/p4/reno-n2-B100) ou uma unica rodada")
    ap.add_argument("--delta", type=float, default=None, help="Janela de agrupamento de eventos (s); padrao ~2*RTT_p90")
    ap.add_argument("--noise-mult", type=float, default=10.0,
                    help="Multiplicador sobre o piso U_1=(2*w_bar)^-2 (padrao 10, |dcwnd|>=3.2 pkts)")
    ap.add_argument("--plot", default=None, help="Caminho para salvar grafico resumo de 4.3/4.4 (opcional)")
    ap.add_argument("--save-tables", action="store_true", help="Salva summary JSON e CSVs de tabelas em base_dir")
    args = ap.parse_args()

    if os.path.exists(os.path.join(args.base_dir, "metadata.json")):
        rep_dirs = [args.base_dir]
    else:
        rep_dirs = sorted(
            [p for p in glob.glob(os.path.join(args.base_dir, "rep*")) if os.path.isdir(p) and os.path.exists(os.path.join(p, "metadata.json"))],
            key=lambda p: int("".join(ch for ch in os.path.basename(p) if ch.isdigit()) or "0"),
        )
    if not rep_dirs:
        sys.exit(f"Nenhuma rodada encontrada em {args.base_dir}")

    results = [analyze_single_rep(d, delta_s=args.delta, noise_mult=args.noise_mult) for d in rep_dirs]

    print("=" * 78)
    print(f"ANALISE PARTE 4 (4.3 e 4.4) — {args.base_dir} ({len(results)} repeticoes)")
    print("=" * 78)
    for r in results:
        print(
            f"[{r['rep']}] srtt_med={r['srtt_median_ms']:.1f}ms (p90={r['srtt_p90_ms']:.1f}ms) | "
            f"delta={r['delta_s']:.2f}s | c_teor={r['c_bdp_mtu_plus_B']:.1f}(MTU)/{r['c_bdp_mss_plus_B']:.1f}(MSS) "
            f"vs sum_cwnd_pre={r['mean_sum_cwnd_pre']:.1f} | max|D-(U+I)|={r['max_pythagorean_err']:.2e}"
        )
        print(
            f"       t_ss_done={r['t_all_exited_ss']:.2f}s | eventos AIMD={r['n_events_aimd']} "
            f"(sync m=2: {r['n_events_sync']} [{100*r['frac_sync_aimd']:.1f}%], parciais m=1: {r['n_events_unsync']}, "
            f"timeouts: {r['n_events_timeout']})"
        )
        print(
            f"       4.3 sync: med|dU|={r['q43_sync']['median_abs_dU']:.2e}, med(U_post/U_pre)={r['q43_sync']['median_U_post_over_U_pre']:.3f} | "
            f"parcial m=1: med|dU|={r['q43_unsync']['median_abs_dU']:.2e}, med(U_post/U_pre)={r['q43_unsync']['median_U_post_over_U_pre']:.3f}"
        )
        print(
            f"       4.4 piso={r['noise_floor']:.2e} | ciclos limpos (U_m & U_{{m+1}} > piso): {r['n_clean_cycles_strict']} "
            f"(media={r['mean_ratio_strict']:.4f}; so sync m=2: n={r['n_clean_cycles_sync_strict']}, media={r['mean_ratio_sync_strict']:.4f})"
        )

    # Agregacao entre repeticoes (IC 95%)
    rep_strict = [r["mean_ratio_strict"] for r in results if np.isfinite(r["mean_ratio_strict"])]
    rep_sync_strict = [r["mean_ratio_sync_strict"] for r in results if np.isfinite(r["mean_ratio_sync_strict"])]
    rep_um_only = [r["mean_ratio_um_above_floor"] for r in results if np.isfinite(r["mean_ratio_um_above_floor"])]
    all_cycles_strict = [c["ratio"] for r in results for c in r["clean_cycles"] if c["both_above_floor"]]
    all_cycles_sync = [c["ratio"] for r in results for c in r["clean_cycles"] if c["both_above_floor"] and c["sync_at_start"]]
    all_sum_pre = [r["mean_sum_cwnd_pre"] for r in results if np.isfinite(r["mean_sum_cwnd_pre"])]
    all_frac_sync = [r["frac_sync_aimd"] for r in results if np.isfinite(r["frac_sync_aimd"])]

    st_rep = mean_ci95(rep_strict)
    st_rep_sync = mean_ci95(rep_sync_strict)
    st_rep_um = mean_ci95(rep_um_only)
    st_pool = mean_ci95(all_cycles_strict)
    st_pool_sync = mean_ci95(all_cycles_sync)
    st_sum_pre = mean_ci95(all_sum_pre)
    st_fsync = mean_ci95(all_frac_sync)

    print("\n--- RESUMO AGREGADO (IC 95%) ---")
    print(f"sum(cwnd) pre-perda: {st_sum_pre['mean']:.2f} +/- {st_sum_pre['ci95']:.2f} pkts "
          f"(teorico BDP+B = {results[0]['c_bdp_mtu_plus_B']:.1f} [MTU 1500] / {results[0]['c_bdp_mss_plus_B']:.1f} [MSS 1448])")
    print(f"Fracao de perdas sincronizadas (m=2): {100*st_fsync['mean']:.1f}% +/- {100*st_fsync['ci95']:.1f}%")
    print(f"Ciclos limpos totais (U_m & U_{{m+1}} > piso): {len(all_cycles_strict)} "
          f"(sendo {len(all_cycles_sync)} iniciados em perda sincronizada m=2)")
    print(f"4.4 U_{{m+1}}/U_m (media entre repeticoes, todos limpos): "
          f"{st_rep['mean']:.4f} +/- {st_rep['ci95']:.4f}  [IC95: {st_rep['low']:.4f}, {st_rep['high']:.4f}] (teoria beta^2 = 0.2500)")
    print(f"4.4 U_{{m+1}}/U_m (media entre repeticoes, apenas apos m=2): "
          f"{st_rep_sync['mean']:.4f} +/- {st_rep_sync['ci95']:.4f}  [IC95: {st_rep_sync['low']:.4f}, {st_rep_sync['high']:.4f}]")
    print(f"4.4 U_{{m+1}}/U_m (pool de todos os ciclos limpos, N={st_pool['n']}): "
          f"{st_pool['mean']:.4f} +/- {st_pool['ci95']:.4f}")
    print(f"4.4 U_{{m+1}}/U_m (pool ciclos apos m=2, N={st_pool_sync['n']}): "
          f"{st_pool_sync['mean']:.4f} +/- {st_pool_sync['ci95']:.4f}")
    print(f"4.4 U_{{m+1}}/U_m (filtro so U_m > piso, media entre reps): "
          f"{st_rep_um['mean']:.4f} +/- {st_rep_um['ci95']:.4f}")

    if args.save_tables:
        summary = {
            "base_dir": args.base_dir,
            "n_reps": len(results),
            "sum_cwnd_pre_ci95": st_sum_pre,
            "frac_sync_ci95": st_fsync,
            "q44_rep_strict_ci95": st_rep,
            "q44_rep_sync_strict_ci95": st_rep_sync,
            "q44_rep_um_only_ci95": st_rep_um,
            "q44_pool_strict_ci95": st_pool,
            "q44_pool_sync_strict_ci95": st_pool_sync,
            "reps": [{k: v for k, v in r.items() if k not in ("events", "clean_cycles")} for r in results],
        }
        jpath = os.path.join(args.base_dir, "summary_p4_cycles.json")
        with open(jpath, "w") as fh:
            json.dump(summary, fh, indent=2, ensure_ascii=False)
        print(f"gravado {jpath}")

        # Tabela de eventos da rep1 (Questao 4.3)
        ev_rows = []
        for r in results:
            for e in r["events"]:
                ev_rows.append({"rep": r["rep"], **{k: v for k, v in e.items() if k not in ("cwnd_pre", "cwnd_post")}})
        pd.DataFrame(ev_rows).to_csv(os.path.join(args.base_dir, "tabela_43_eventos.csv"), index=False)

        cyc_rows = []
        for r in results:
            for c in r["clean_cycles"]:
                cyc_rows.append({"rep": r["rep"], **c})
        pd.DataFrame(cyc_rows).to_csv(os.path.join(args.base_dir, "tabela_44_ciclos.csv"), index=False)
        print(f"gravados tabela_43_eventos.csv e tabela_44_ciclos.csv em {args.base_dir}")

    if args.plot:
        make_summary_plot(results, args.plot)
    return 0


if __name__ == "__main__":
    sys.exit(main())
