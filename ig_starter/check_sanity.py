#!/usr/bin/env python3
"""Checagem de sanidade para rodadas do dumbbell.py (Partes 2, 4 e 5).

Verifica:
  - carga da CPU da VM (loadavg_fim[0] vs numero de CPUs)
  - amostras, erros do iperf3 e reducoes de janela (via detect_backoffs)
  - RTT minimo medido por ping vs --rtt-ms configurado
  - vazao total vs capacidade C (no modo gargalo saturado, ex. Parte 4:
    0.85*C <= vazao_total <= 1.05*C; no modo --loss da Parte 5: verifica que
    a vazao nao saturou C nem houve overflow de buffer)

Uso:
    python3 check_sanity.py dados/p4/reno-n2-B100/rep1
    python3 check_sanity.py dados/p5/reno-p1e-3/rep1 --mode loss
"""

from __future__ import annotations

import argparse
import json
import os
import sys

import numpy as np
import pandas as pd

from ig_metrics import detect_backoffs, load_run, throughput_mbps


def check_run(run_dir: str, mode: str = "auto", min_samples: int = 500) -> list[str]:
    erros: list[str] = []
    flows, meta = load_run(run_dir)
    if not meta:
        return [f"{run_dir}: metadata.json ausente"]

    a = meta["args"]
    n = int(a["n"])
    bw = float(a["bw"])
    buf = int(a["buffer"])
    loss_pct = float(a.get("loss", 0.0))
    stagger = float(a.get("stagger", 0.0))
    dur = float(a.get("duration", 60.0))
    if mode == "auto":
        mode = "loss" if loss_pct > 0 else "bottleneck"

    ncpu = os.cpu_count() or 1
    load1 = float(meta.get("loadavg_fim", [0.0])[0])
    print(f"== {run_dir} [modo={mode}, n={n}, C={bw} Mb/s, B={buf}, loss={loss_pct}%]")
    print(f"   kernel={meta.get('kernel')} | CPU loadavg_1m={load1:.2f} / {ncpu} CPUs")
    if load1 >= 0.8 * ncpu:
        erros.append(f"CPU possivelmente saturada: loadavg_1m={load1:.2f} (ncpu={ncpu})")

    # RTT ping
    rtts_alvo = meta.get("rtt_prop_ms_por_fluxo", [])
    rtts_med = meta.get("rtt_medido_ping_ms", {})
    print(f"   RTT ping (ms): {rtts_med} (alvo: {rtts_alvo})")
    for i, alvo in enumerate(rtts_alvo, start=1):
        med = rtts_med.get(f"h{i}")
        if med is None or not (0.9 * alvo <= med <= 1.1 * alvo + 2.0):
            erros.append(f"h{i}: RTT ping {med} ms fora da faixa esperada (~{alvo} ms)")

    # Vazoes e backoffs por fluxo
    # No regime com todos os fluxos ativos: t_start_all = (n - 1) * stagger
    t_all = (n - 1) * stagger + 2.0
    t_end = (n - 1) * stagger + dur - 1.0
    total_mbps_csv = 0.0
    total_mbps_iperf = 0.0

    for i in range(1, n + 1):
        fname = f"flow{i}"
        if fname not in flows:
            erros.append(f"{fname}.csv ausente")
            continue
        df = flows[fname]
        if len(df) < min_samples:
            erros.append(f"{fname}: apenas {len(df)} amostras (< {min_samples})")
        tr, tt = detect_backoffs(df["t_s"], df["cwnd_pkts"], df["ssthresh_pkts"])
        # Vazao durante a janela comum
        mbps_csv = throughput_mbps(df, t_from=t_all, t_to=t_end) if t_end > t_all else throughput_mbps(df)
        total_mbps_csv += mbps_csv

        ipath = os.path.join(run_dir, f"iperf_flow{i}.json")
        retrans = None
        mbps_iperf = np.nan
        if os.path.exists(ipath):
            it = json.load(open(ipath))
            if "error" in it:
                erros.append(f"iperf3 {fname}: {it['error']}")
            else:
                mbps_iperf = it["end"]["sum_received"]["bits_per_second"] / 1e6
                total_mbps_iperf += mbps_iperf
                retrans = it["end"]["streams"][0]["sender"].get("retransmits")
        cwnd_min = float(df["cwnd_pkts"].min())
        cwnd_max = float(df["cwnd_pkts"].max())
        print(
            f"   {fname}: {len(df)} amostras | cwnd=[{cwnd_min:.0f}, {cwnd_max:.0f}] | "
            f"backoffs={len(tr)}, timeouts={len(tt)} | "
            f"vazao_csv(comum)={mbps_csv:.2f} Mb/s, iperf={mbps_iperf:.2f} Mb/s, retrans={retrans}"
        )

    print(f"   Vazao total (janela comum CSV): {total_mbps_csv:.2f} Mb/s (C={bw:.2f} Mb/s)")
    if mode == "bottleneck":
        if not (0.85 * bw <= total_mbps_csv <= 1.05 * bw):
            erros.append(f"Vazao total {total_mbps_csv:.2f} Mb/s incoerente com C={bw:.2f} Mb/s")
    else:
        # Modo perda aleatoria (Parte 5): nao pode saturar C
        if total_mbps_csv > 0.90 * bw:
            erros.append(
                f"Modo loss saturando gargalo: vazao {total_mbps_csv:.2f} Mb/s >= 90% de C={bw:.2f} Mb/s"
            )
        if "loss" not in meta.get("qdisc_gargalo", ""):
            erros.append("netem loss nao encontrado em qdisc_gargalo")

    qpath = os.path.join(run_dir, "queue.csv")
    if os.path.exists(qpath):
        q = pd.read_csv(qpath)
        if len(q):
            bmax = int(q["backlog_pkts"].max())
            bmean = float(q["backlog_pkts"].mean())
            drops = int(q["dropped"].iloc[-1])
            if mode == "loss":
                q_steady = q[q["t_s"] >= 20.0]
                bmax_st = int(q_steady["backlog_pkts"].max()) if len(q_steady) else bmax
                bmean_st = float(q_steady["backlog_pkts"].mean()) if len(q_steady) else bmean
                drops_pre = int(q[q["t_s"] < 20.0]["dropped"].iloc[-1]) if len(q[q["t_s"] < 20.0]) else 0
                drops_st = drops - drops_pre
                print(
                    f"   fila: total max={bmax}/{buf} (dropped={drops}) | "
                    f"t>=20s: media={bmean_st:.2f}, max={bmax_st}/{buf} pkts, dropped={drops_st}"
                )
                if bmax_st >= int(0.9 * buf):
                    erros.append(f"Possivel overflow de buffer no modo loss (t>=20s): max={bmax_st}/{buf}")
            else:
                print(f"   fila: media={bmean:.1f}, max={bmax}/{buf} pkts, dropped={drops}")
                if bmax < int(0.8 * buf):
                    erros.append(f"Fila nao encheu: max={bmax} pkts (esperado ~{buf})")

    if erros:
        for e in erros:
            print(f"   [ERRO] {e}")
    else:
        print("   [OK] Sanidade aprovada.")
    return erros


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("run_dirs", nargs="+", help="Um ou mais diretorios de rodada do dumbbell.py")
    ap.add_argument("--mode", choices=["auto", "bottleneck", "loss"], default="auto")
    ap.add_argument("--min-samples", type=int, default=500)
    args = ap.parse_args()

    total_erros = 0
    for d in args.run_dirs:
        total_erros += len(check_run(d, mode=args.mode, min_samples=args.min_samples))
    return 1 if total_erros else 0


if __name__ == "__main__":
    sys.exit(main())
