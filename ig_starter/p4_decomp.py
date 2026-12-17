#!/usr/bin/env python3
"""p4_decomp.py -- Parte 4, item 4.2.

Calcula U(t) (injustica), I(t) (ineficiencia) e D_IS(x(t) || x*) (distancia total
ate o ideal) a partir das janelas dos fluxos, confere numericamente a identidade
pitagorica D_IS = U + I, e compara c = BDP + B com a media de sum(cwnd_r)
imediatamente antes das perdas.

Uso:
    python3 p4_decomp.py dados/p4/reno-n2-B100/rep1 figuras/p4-decomp-reno-n2-B100.png
"""

from __future__ import annotations

import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

from ig_metrics import aligned, decompose_series, detect_backoffs, load_run  # noqa: E402


def main() -> None:
    pasta = sys.argv[1] if len(sys.argv) > 1 else "dados/p4/reno-n2-B100/rep1"
    saida = sys.argv[2] if len(sys.argv) > 2 else "figuras/p4-decomp-reno-n2-B100.png"

    # Le as janelas dos fluxos e parametros da rodada
    flows, meta = load_run(pasta)
    args = meta.get("args", {})
    c_mbps = float(args.get("bw", 10.0))
    rtt_s = float(meta.get("rtt_prop_ms_por_fluxo", [40.0])[0]) * 1e-3
    buf_pkts = int(args.get("buffer", 100))

    # Capacidade c = BDP + B em pacotes (MTU=1500 B e MSS TCP=1448 B)
    bdp_mtu = c_mbps * 1e6 * rtt_s / (1500.0 * 8.0)
    bdp_mss = c_mbps * 1e6 * rtt_s / (1448.0 * 8.0)
    c = bdp_mtu + buf_pkts
    c_mss = bdp_mss + buf_pkts
    print(f"BDP = {bdp_mtu:.1f} pkts (MTU 1500 B) / {bdp_mss:.1f} pkts (MSS 1448 B)")
    print(f"c = BDP + B = {c:.1f} pkts (MTU) / {c_mss:.1f} pkts (MSS)")

    # Coloca todos os fluxos na mesma grade de tempo (passo 10 ms)
    t, X, _nomes = aligned(flows, "cwnd_pkts", dt=0.01)
    n = X.shape[1]
    mu = np.ones(n, dtype=float)  # mesmo RTT para todos -> pesos iguais

    # Calcula U, I e D_IS em cada instante
    res = decompose_series(X, mu, c)
    U, I, DIS = res["U"], res["I"], res["D"]

    # Confere numericamente a identidade pitagorica D_IS = U + I
    erro = np.abs(DIS - (U + I))
    print(f"Identidade D_IS = U + I: erro maximo = {np.nanmax(erro):.3e}")

    # Compara c = BDP + B com a media de sum(cwnd_r) imediatamente antes das perdas
    all_tr = []
    ss_exits = []
    for df in flows.values():
        tr, _tt = detect_backoffs(df["t_s"], df["cwnd_pkts"], df["ssthresh_pkts"])
        all_tr.extend(float(x) for x in tr)
        ss_v = df.dropna(subset=["ssthresh_pkts"])
        if len(ss_v):
            ss_exits.append(float(ss_v["t_s"].iloc[0]))
    t_ss_done = max(ss_exits) if ss_exits else 0.0
    all_tr.sort()
    # Agrupa reducoes dentro de ~0.32 s num unico evento de perda
    ev_starts = []
    for x in all_tr:
        if x >= t_ss_done - 1e-6 and (not ev_starts or x - ev_starts[-1] > 0.32):
            ev_starts.append(x)
    sums_pre = []
    for te in ev_starts:
        idx = int(np.searchsorted(t, te - 0.03, side="right")) - 1
        if 0 <= idx < t.size and np.all(np.isfinite(X[idx])):
            sums_pre.append(float(np.sum(X[idx])))
    if sums_pre:
        print(
            f"Media de sum(cwnd_r) pre-perda ({len(sums_pre)} eventos AIMD): "
            f"{np.mean(sums_pre):.2f} +/- {np.std(sums_pre, ddof=1):.2f} pkts "
            f"(diferenca vs c_MTU={c:.1f}: {np.mean(sums_pre) - c:+.2f} pkts; "
            f"vs c_MSS={c_mss:.1f}: {np.mean(sums_pre) - c_mss:+.2f} pkts)"
        )

    # Grafico (mascara zeros exatos em escala log para evitar linhas verticais ate o fundo)
    U_plot = np.where(U > 1e-6, U, np.nan)
    I_plot = np.where(I > 1e-6, I, np.nan)
    DIS_plot = np.where(DIS > 1e-6, DIS, np.nan)

    fig, ax = plt.subplots(figsize=(10, 4.5))
    ax.plot(t, U_plot, label=r"$\mathcal{U}$ (injustica)", lw=1.1)
    ax.plot(t, I_plot, label=r"$\mathcal{I}$ (ineficiencia)", lw=1.0, alpha=0.85)
    ax.plot(t, DIS_plot, label=r"$D_{\mathrm{IS}}(x \| x^\star)$ (total)", lw=1.0, ls="--", alpha=0.9)
    ax.set_yscale("log")
    ax.set_ylim(bottom=1e-5)
    ax.set_xlabel("tempo (s)")
    ax.set_ylabel("valor (escala log)")
    ax.set_title(f"Reno, n={n}, B={buf_pkts}: decomposicao pitagorica D_IS = U + I (c = {c:.1f} pkts)")
    ax.grid(True, which="both", alpha=0.25)
    ax.legend(loc="lower left", fontsize=8.5)
    fig.tight_layout()
    fig.savefig(saida, dpi=150)
    print(f"gravado {saida}")


if __name__ == "__main__":
    main()
