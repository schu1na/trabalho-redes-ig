#!/usr/bin/env python3
"""Analise da Parte 5: leis de escala janela x perda (Questoes 5.1 e 5.2).

Le todas as rodadas em dados/p5/<cc>-p*/rep*, descarta os primeiros 20 s,
calcula w_bar(p) por repeticao e com IC 95%, ajusta a reta log(w_bar) vs log(p),
estima alpha_hat = -1/inclinacao com IC 95%, compara com a lei de Mathis
(w_bar ~= 1.22 / sqrt(p)), contabiliza eventos de perda/timeouts por ponto e
gera o grafico obrigatorio p5-scaling.png.

Uso:
    python3 analyze_p5.py dados/p5 --cc reno -o p5-scaling.png --save-tables
"""

from __future__ import annotations

import argparse
import glob
import json
import math
import os
import re
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from ig_metrics import detect_backoffs, load_run, throughput_mbps  # noqa: E402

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


def parse_netem_stats(qdisc_str: str) -> tuple[int | None, int | None]:
    """Extrai (sent_pkts, dropped_pkts) do bloco netem handle 20: em metadata.json."""
    blocos = ["qdisc " + b for b in qdisc_str.split("qdisc ") if b.strip()]
    bloco = next((b for b in blocos if b.split("\n")[0].split()[2:3] == ["20:"]), "")
    m_sent = re.search(r"Sent \d+ bytes (\d+) pkt", bloco)
    m_drop = re.search(r"dropped (\d+)", bloco)
    return (int(m_sent.group(1)) if m_sent else None,
            int(m_drop.group(1)) if m_drop else None)


def ols_log_log(p_vals: np.ndarray, w_vals: np.ndarray) -> dict[str, float]:
    """Ajuste OLS em log(w) = intercept + slope * log(p), com IC 95% para slope e alpha."""
    x = np.log(np.asarray(p_vals, dtype=float))
    y = np.log(np.asarray(w_vals, dtype=float))
    n = int(x.size)
    if n < 3:
        return {"n": n, "slope": float("nan"), "intercept": float("nan"), "r2": float("nan"),
                "alpha_hat": float("nan"), "alpha_se": float("nan"), "alpha_ci95": float("nan")}
    xm, ym = float(np.mean(x)), float(np.mean(y))
    sxx = float(np.sum((x - xm) ** 2))
    sxy = float(np.sum((x - xm) * (y - ym)))
    slope = sxy / sxx
    intercept = ym - slope * xm
    yhat = intercept + slope * x
    resid = y - yhat
    rss = float(np.sum(resid ** 2))
    tss = float(np.sum((y - ym) ** 2))
    r2 = 1.0 - rss / tss if tss > 0 else float("nan")
    s2 = rss / (n - 2)
    se_slope = math.sqrt(s2 / sxx)
    tc = t_crit_95(n - 2)
    ci_slope = tc * se_slope

    alpha_hat = -1.0 / slope
    # Metodo delta: d(-1/b)/db = 1/b^2
    se_alpha = se_slope / (slope ** 2)
    ci_alpha_delta = tc * se_alpha
    # Tambem transforma os extremos do IC da inclinacao diretamente (slope < 0 => ordem invertida)
    slope_lo, slope_hi = slope - ci_slope, slope + ci_slope
    alpha_from_slope_lo = (-1.0 / slope_lo) if slope_lo < 0 else float("nan")
    alpha_from_slope_hi = (-1.0 / slope_hi) if slope_hi < 0 else float("nan")

    return {
        "n": n,
        "slope": float(slope),
        "slope_se": float(se_slope),
        "slope_ci95": float(ci_slope),
        "intercept": float(intercept),
        "prefactor_K": float(math.exp(intercept)),
        "r2": float(r2),
        "alpha_hat": float(alpha_hat),
        "alpha_se": float(se_alpha),
        "alpha_ci95_delta": float(ci_alpha_delta),
        "alpha_ci95_low": float(alpha_from_slope_lo),
        "alpha_ci95_high": float(alpha_from_slope_hi),
    }


def analyze_run(run_dir: str, discard_s: float = 20.0) -> dict:
    flows, meta = load_run(run_dir)
    a = meta["args"]
    cc = meta.get("cc_por_fluxo", [a.get("cc", "reno")])[0]
    loss_pct = float(a["loss"])
    p = loss_pct / 100.0
    rtt_prop_ms = float(meta.get("rtt_prop_ms_por_fluxo", [a.get("rtt_ms", 100.0)])[0])
    dur_s = float(a["duration"])

    df = flows["flow1"]
    df_steady = df[df["t_s"] >= discard_s].copy()
    w_bar = float(df_steady["cwnd_pkts"].mean())
    w_std = float(df_steady["cwnd_pkts"].std())
    w_med = float(df_steady["cwnd_pkts"].median())
    srtt_mean_ms = float(df_steady["srtt_ms"].mean())
    mbps = throughput_mbps(df, t_from=discard_s)

    # Deteccao de backoffs na janela util (>= discard_s) e na rodada inteira
    tr_full, tt_full = detect_backoffs(df["t_s"], df["cwnd_pkts"], df["ssthresh_pkts"])
    tr_steady = tr_full[tr_full >= discard_s]
    tt_steady = tt_full[tt_full >= discard_s]
    # Checagem extra com timeout_cwnd=1 (para distinguir RTO puro de corte 4->2 em p=2%)
    tr_rto1, tt_rto1 = detect_backoffs(df["t_s"], df["cwnd_pkts"], df["ssthresh_pkts"], timeout_cwnd=1)
    tt_rto1_steady = tt_rto1[tt_rto1 >= discard_s]

    sent_netem, drop_netem = parse_netem_stats(meta.get("qdisc_gargalo", ""))
    p_emp = (drop_netem / sent_netem) if (sent_netem and drop_netem is not None) else float("nan")

    ipath = os.path.join(run_dir, "iperf_flow1.json")
    retrans = None
    iperf_mbps = float("nan")
    if os.path.exists(ipath):
        it = json.load(open(ipath))
        if "end" in it:
            retrans = it["end"]["streams"][0]["sender"].get("retransmits")
            iperf_mbps = it["end"]["sum_received"]["bits_per_second"] / 1e6

    qpath = os.path.join(run_dir, "queue.csv")
    q_max = None
    q_max_steady = None
    drop_netem_steady = None
    if os.path.exists(qpath):
        q = pd.read_csv(qpath)
        if len(q):
            q_max = int(q["backlog_pkts"].max())
            q_st = q[q["t_s"] >= discard_s]
            q_pre = q[q["t_s"] < discard_s]
            if len(q_st):
                q_max_steady = int(q_st["backlog_pkts"].max())
                d_pre = int(q_pre["dropped"].iloc[-1]) if len(q_pre) else 0
                drop_netem_steady = int(q_st["dropped"].iloc[-1]) - d_pre

    steady_dur_s = float(df_steady["t_s"].iloc[-1] - df_steady["t_s"].iloc[0])
    rtts_in_steady = steady_dur_s / (srtt_mean_ms * 1e-3) if srtt_mean_ms > 0 else float("nan")

    return {
        "cc": cc,
        "p": p,
        "loss_pct": loss_pct,
        "rep": os.path.basename(run_dir),
        "run_dir": run_dir,
        "duration_s": dur_s,
        "steady_dur_s": steady_dur_s,
        "rtt_prop_ms": rtt_prop_ms,
        "srtt_mean_ms": srtt_mean_ms,
        "rtts_steady": rtts_in_steady,
        "w_bar": w_bar,
        "w_std": w_std,
        "w_median": w_med,
        "w_mathis": math.sqrt(1.5 / p),
        "K_mathis_emp": w_bar * math.sqrt(p),
        "mbps_steady": mbps,
        "iperf_mbps": iperf_mbps,
        "backoffs_steady": int(tr_steady.size),
        "timeouts_cwnd_le2_steady": int(tt_steady.size),
        "timeouts_cwnd_eq1_steady": int(tt_rto1_steady.size),
        "events_total_steady": int(tr_steady.size + tt_steady.size),
        "events_total_full": int(tr_full.size + tt_full.size),
        "retransmits_iperf": retrans,
        "netem_sent_pkts": sent_netem,
        "netem_dropped_pkts": drop_netem,
        "netem_dropped_steady": drop_netem_steady,
        "p_empirico_netem": p_emp,
        "queue_max_pkts": q_max,
        "queue_max_steady": q_max_steady,
        "loadavg_1m": float(meta.get("loadavg_fim", [np.nan])[0]),
    }


def make_scaling_plot(summary_df: pd.DataFrame, runs_df: pd.DataFrame, fit_all: dict,
                      rep_alpha_stats: dict, out_path: str, cc: str) -> None:
    fig, ax = plt.subplots(figsize=(7.5, 5.0))

    p_grid = np.logspace(math.log10(summary_df["p"].min()) - 0.15,
                         math.log10(summary_df["p"].max()) + 0.15, 200)

    # Reta teorica de Mathis: w_bar = sqrt(3/2) / sqrt(p) ~= 1.2247 / sqrt(p)
    w_mathis = np.sqrt(1.5 / p_grid)
    ax.plot(p_grid, w_mathis, "k--", lw=1.4, label=r"Lei de Mathis: $\bar w = 1{,}22/\sqrt{p}$ ($\alpha = 2$)")

    # Reta ajustada OLS sobre todas as rodadas
    w_fit = fit_all["prefactor_K"] * (p_grid ** fit_all["slope"])
    if np.isfinite(rep_alpha_stats["ci95"]):
        fit_lbl = (rf"Ajuste log-log: $\hat\alpha = {rep_alpha_stats['mean']:.2f} \pm {rep_alpha_stats['ci95']:.2f}$ "
                   rf"(IC 95% reps, $R^2 = {fit_all['r2']:.4f}$)")
    else:
        fit_lbl = (rf"Ajuste log-log: $\hat\alpha = {fit_all['alpha_hat']:.2f} \pm {fit_all['alpha_ci95_delta']:.2f}$ "
                   rf"($R^2 = {fit_all['r2']:.4f}$)")
    ax.plot(p_grid, w_fit, color="tab:blue", lw=1.8, label=fit_lbl)

    # Pontos individuais das repeticoes (discretos)
    ax.scatter(runs_df["p"], runs_df["w_bar"], s=22, color="tab:blue", alpha=0.45, zorder=3,
               label="Repeticoes individuais")

    # Medias com barras de erro IC 95%
    yerr = summary_df["w_bar_ci95"].to_numpy(dtype=float)
    yerr = np.where(np.isfinite(yerr), yerr, 0.0)
    ax.errorbar(summary_df["p"], summary_df["w_bar_mean"], yerr=yerr,
                fmt="o", color="tab:red", ecolor="tab:red", capsize=4, ms=6, lw=1.4, zorder=4,
                label=rf"Media {cc.upper()} $\pm$ IC 95% (descarte 20 s)")

    ax.set_xscale("log")
    ax.set_yscale("log")
    ax.set_xlabel(r"Probabilidade de perda por pacote $p$")
    ax.set_ylabel(r"Janela media $\bar w$ (pacotes)")
    ax.set_title(f"Parte 5: Lei de escala janela x perda (TCP {cc.upper()}, RTT=100 ms, C=50 Mb/s)")
    ax.grid(True, which="both", alpha=0.28)
    ax.legend(fontsize=8.5, loc="upper right")

    fig.tight_layout()
    fig.savefig(out_path, dpi=150)
    print(f"gravado {out_path}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("base_dir", nargs="?", default="dados/p5", help="Diretorio raiz da Parte 5 (padrao: dados/p5)")
    ap.add_argument("--cc", default="reno", help="Algoritmo a analisar (padrao: reno)")
    ap.add_argument("--discard", type=float, default=20.0, help="Segundos iniciais descartados (padrao: 20)")
    ap.add_argument("-o", "--output", default="p5-scaling.png", help="Caminho do grafico log-log")
    ap.add_argument("--save-tables", action="store_true", help="Salva summary_p5.json e CSVs em base_dir")
    args = ap.parse_args()

    pattern = os.path.join(args.base_dir, f"{args.cc}-p*", "rep*")
    rep_dirs = sorted(
        [d for d in glob.glob(pattern) if os.path.isdir(d) and os.path.exists(os.path.join(d, "metadata.json"))]
    )
    if not rep_dirs:
        sys.exit(f"Nenhuma rodada encontrada em {pattern}")

    rows = [analyze_run(d, discard_s=args.discard) for d in rep_dirs]
    runs_df = pd.DataFrame(rows).sort_values(["p", "rep"]).reset_index(drop=True)

    # Agregacao por valor de p
    sum_rows = []
    for p_val, grp in runs_df.groupby("p"):
        ws = mean_ci95(grp["w_bar"])
        evs = mean_ci95(grp["events_total_steady"])
        tos2 = mean_ci95(grp["timeouts_cwnd_le2_steady"])
        tos1 = mean_ci95(grp["timeouts_cwnd_eq1_steady"])
        drops = mean_ci95(grp["netem_dropped_steady"].dropna()) if grp["netem_dropped_steady"].notna().any() else mean_ci95(grp["netem_dropped_pkts"].dropna())
        retrans = mean_ci95(grp["retransmits_iperf"].dropna())
        srtt = float(grp["srtt_mean_ms"].mean())
        cv_pct = 100.0 * ws["std"] / ws["mean"] if np.isfinite(ws["std"]) else float("nan")
        sum_rows.append({
            "p": float(p_val),
            "loss_pct": float(p_val * 100.0),
            "n_reps": ws["n"],
            "w_bar_mean": ws["mean"],
            "w_bar_std": ws["std"],
            "w_bar_ci95": ws["ci95"],
            "w_bar_cv_pct": cv_pct,
            "w_mathis": math.sqrt(1.5 / float(p_val)),
            "K_emp_mean": float(grp["K_mathis_emp"].mean()),
            "srtt_mean_ms": srtt,
            "rtts_steady_mean": float(grp["rtts_steady"].mean()),
            "events_steady_mean": evs["mean"],
            "events_steady_std": evs["std"],
            "timeouts_le2_mean": tos2["mean"],
            "timeouts_eq1_mean": tos1["mean"],
            "retrans_mean": retrans["mean"],
            "netem_dropped_mean": drops["mean"],
            "p_emp_mean": float(grp["p_empirico_netem"].mean()),
        })
    summary_df = pd.DataFrame(sum_rows).sort_values("p").reset_index(drop=True)

    # Regressao log-log: (1) sobre todas as rodadas individuais, (2) por repeticao (rep1, rep2, rep3)
    fit_all = ols_log_log(runs_df["p"].to_numpy(), runs_df["w_bar"].to_numpy())
    fit_means = ols_log_log(summary_df["p"].to_numpy(), summary_df["w_bar_mean"].to_numpy())

    per_rep_alphas = []
    per_rep_fits = {}
    for rep_name, grp in runs_df.groupby("rep"):
        if grp["p"].nunique() >= 3:
            f = ols_log_log(grp["p"].to_numpy(), grp["w_bar"].to_numpy())
            per_rep_fits[rep_name] = f
            per_rep_alphas.append(f["alpha_hat"])
    rep_alpha_stats = mean_ci95(per_rep_alphas)

    # Duracao equivalente a 2e5 RTTs do simula_aimd.py
    srtt_global_s = float(runs_df["srtt_mean_ms"].mean()) * 1e-3
    sim_equiv_s = 200_000.0 * srtt_global_s
    sim_equiv_h = sim_equiv_s / 3600.0

    print("=" * 84)
    print(f"ANALISE PARTE 5 (5.1 e 5.2) — TCP {args.cc.upper()} ({len(runs_df)} rodadas, descarte {args.discard:.0f} s)")
    print("=" * 84)
    cols_show = ["p", "n_reps", "w_bar_mean", "w_bar_ci95", "w_mathis", "K_emp_mean",
                 "events_steady_mean", "timeouts_eq1_mean", "netem_dropped_mean"]
    print(summary_df[cols_show].to_string(index=False))

    print("\n--- AJUSTE LOG-LOG (QUESTAO 5.1) ---")
    print(f"OLS (todas as {fit_all['n']} rodadas): inclinacao = {fit_all['slope']:.4f} +/- {fit_all['slope_ci95']:.4f}, "
          f"R^2 = {fit_all['r2']:.5f}")
    print(f"  alpha_hat (OLS pool) = {fit_all['alpha_hat']:.4f} +/- {fit_all['alpha_ci95_delta']:.4f} "
          f"(extremos IC95: [{fit_all['alpha_ci95_low']:.4f}, {fit_all['alpha_ci95_high']:.4f}])")
    print(f"  prefator K (w = K * p^(-1/alpha)) = {fit_all['prefactor_K']:.3f} | "
          f"K forcando alpha=2 (media de w*sqrt(p)) = {runs_df['K_mathis_emp'].mean():.3f} (Mathis = 1.225)")
    if per_rep_fits:
        print("Ajuste por repeticao:")
        for rn, f in sorted(per_rep_fits.items()):
            print(f"  {rn}: slope={f['slope']:.4f}, alpha_hat={f['alpha_hat']:.4f}, R^2={f['r2']:.5f}")
        print(f"  alpha_hat (media entre {rep_alpha_stats['n']} reps, IC 95%) = "
              f"{rep_alpha_stats['mean']:.4f} +/- {rep_alpha_stats['ci95']:.4f} "
              f"[{rep_alpha_stats['low']:.4f}, {rep_alpha_stats['high']:.4f}] (teoria Reno: 2.0000)")

    print("\n--- CONTAGEM DE PERDAS E DURACAO EQUIVALENTE (QUESTAO 5.2) ---")
    print(f"RTT medio medido (srtt): {srtt_global_s*1e3:.2f} ms -> 180 s uteis ~= {180.0/srtt_global_s:.0f} RTTs/rodada")
    print(f"2e5 RTTs do simula_aimd.py equivalem a {sim_equiv_s:.0f} s (~{sim_equiv_h:.2f} h) por ponto de p "
          f"(~{sim_equiv_h * len(summary_df):.1f} h para {len(summary_df)} pontos, 1 rep)")

    if args.save_tables:
        os.makedirs(args.base_dir, exist_ok=True)
        runs_df.to_csv(os.path.join(args.base_dir, f"tabela_51_por_rodada_{args.cc}.csv"), index=False)
        summary_df.to_csv(os.path.join(args.base_dir, f"tabela_51_resumo_{args.cc}.csv"), index=False)
        summary = {
            "cc": args.cc,
            "discard_s": args.discard,
            "n_runs": len(runs_df),
            "fit_all_runs": fit_all,
            "fit_means": fit_means,
            "per_rep_fits": per_rep_fits,
            "alpha_hat_reps_ci95": rep_alpha_stats,
            "K_forced_alpha2_mean": float(runs_df["K_mathis_emp"].mean()),
            "srtt_global_ms": srtt_global_s * 1e3,
            "simula_2e5_rtts_equiv_s": sim_equiv_s,
            "simula_2e5_rtts_equiv_h": sim_equiv_h,
            "by_p": sum_rows,
        }
        jpath = os.path.join(args.base_dir, f"summary_p5_{args.cc}.json")
        with open(jpath, "w") as fh:
            json.dump(summary, fh, indent=2, ensure_ascii=False)
        print(f"gravados summary_p5_{args.cc}.json e CSVs em {args.base_dir}")

    make_scaling_plot(summary_df, runs_df, fit_all, rep_alpha_stats, args.output, args.cc)
    return 0


if __name__ == "__main__":
    sys.exit(main())
