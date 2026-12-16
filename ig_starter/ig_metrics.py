"""Metricas da geometria da informacao do AIMD e leitura dos dados do dumbbell.py.

Notacao (Secao 3 do enunciado):
    x   vetor de taxas (ou janelas, se os RTTs forem iguais) dos n fluxos
    mu  direcao "justa" (mu = 1 quando todos os RTTs sao iguais)
    c   capacidade (na Parte 4: c = BDP + B, em pacotes)

    U(x) = n log(AM(z)/GM(z)),  z = x/mu                        (injustica)
    I(x) = n (rho - log rho - 1), rho = AM(z) sum(mu) / c        (ineficiencia)
    D_IS(x || x*) = U(x) + I(x),  x* = c mu / sum(mu)            (decomposicao pitagorica)

As funcoes marcadas com TODO fazem parte do trabalho:
    detect_backoffs  -> Parte 4 (pergunta 4.3)
    sync_estimate    -> Parte 6 (pergunta 6.1)
"""

from __future__ import annotations

import glob
import json
import os

import numpy as np
import pandas as pd


# ----------------------------------------------------------------------------- metricas
def unfairness(x, mu) -> float:
    """U = n log(AM/GM) de z = x/mu. Zero sse x e paralelo a mu; invariante por escala."""
    z = np.asarray(x, float) / np.asarray(mu, float)
    return float(z.size * (np.log(z.mean()) - np.log(z).mean()))


def projected_utilization(x, mu, c: float) -> float:
    """rho = AM(x/mu) sum(mu) / c."""
    z = np.asarray(x, float) / np.asarray(mu, float)
    return float(z.mean() * np.sum(mu) / c)


def inefficiency(x, mu, c: float) -> float:
    """I = n (rho - log rho - 1)."""
    rho = projected_utilization(x, mu, c)
    return float(np.size(x) * (rho - np.log(rho) - 1.0))


def itakura_saito(x, y) -> float:
    """D_IS(x || y) = sum_r [x_r/y_r - log(x_r/y_r) - 1]."""
    r = np.asarray(x, float) / np.asarray(y, float)
    return float(np.sum(r - np.log(r) - 1.0))


def optimum(mu, c: float) -> np.ndarray:
    """x* = c mu / sum(mu)."""
    mu = np.asarray(mu, float)
    return c * mu / mu.sum()


def decompose_series(X: np.ndarray, mu, c: float) -> dict[str, np.ndarray]:
    """Aplica U, I e D_IS(x(t) || x*) a cada linha de X (T x n). Linhas com zeros viram NaN."""
    xs = optimum(mu, c)
    out = {"U": [], "I": [], "D": []}
    for x in X:
        if np.any(~np.isfinite(x)) or np.any(x <= 0):
            for k in out:
                out[k].append(np.nan)
            continue
        out["U"].append(unfairness(x, mu))
        out["I"].append(inefficiency(x, mu, c))
        out["D"].append(itakura_saito(x, xs))
    return {k: np.asarray(v) for k, v in out.items()}


# ----------------------------------------------------------------------------- dados
def load_run(run_dir: str) -> tuple[dict[str, pd.DataFrame], dict]:
    """Le flow*.csv e metadata.json de uma rodada do dumbbell.py."""
    flows = {}
    for path in sorted(glob.glob(os.path.join(run_dir, "flow*.csv")),
                       key=lambda p: int("".join(ch for ch in os.path.basename(p) if ch.isdigit()))):
        df = pd.read_csv(path)
        flows[os.path.basename(path)[:-4]] = df
    meta_path = os.path.join(run_dir, "metadata.json")
    meta = json.load(open(meta_path)) if os.path.exists(meta_path) else {}
    return flows, meta


def aligned(flows: dict[str, pd.DataFrame], column: str = "cwnd_pkts",
            dt: float = 0.01) -> tuple[np.ndarray, np.ndarray, list[str]]:
    """Coloca os fluxos numa grade de tempo comum (passo dt), repetindo a ultima amostra.

    Devolve (t, X, nomes), com X de forma T x n. Antes do inicio de um fluxo, X = NaN.
    """
    names = list(flows)
    t_end = max(df["t_s"].max() for df in flows.values())
    t = np.arange(0.0, t_end, dt)
    X = np.full((t.size, len(names)), np.nan)
    for j, name in enumerate(names):
        df = flows[name].dropna(subset=[column])
        idx = np.searchsorted(df["t_s"].to_numpy(), t, side="right") - 1
        ok = idx >= 0
        X[ok, j] = df[column].to_numpy(float)[idx[ok]]
    return t, X, names


def throughput_mbps(df: pd.DataFrame, t_from: float | None = None, t_to: float | None = None) -> float:
    """Vazao media (Mb/s) a partir de bytes_acked entre t_from e t_to."""
    d = df.dropna(subset=["bytes_acked"])
    if t_from is not None:
        d = d[d["t_s"] >= t_from]
    if t_to is not None:
        d = d[d["t_s"] <= t_to]
    dt = d["t_s"].iloc[-1] - d["t_s"].iloc[0]
    return float(8e-6 * (d["bytes_acked"].iloc[-1] - d["bytes_acked"].iloc[0]) / dt)


# ----------------------------------------------------------------------------- TODO
def detect_backoffs(t, cwnd, ssthresh=None, drop_frac: float = 0.2,
                    timeout_cwnd: int = 2) -> tuple[np.ndarray, np.ndarray]:
    """Detecta reducoes de janela de UM fluxo.

    Parametros: t, cwnd (e opcionalmente ssthresh) de um fluxo, na ordem do CSV.
    Combina dois sinais para lidar com o PRR do Linux (RFC 6937), que reduz cwnd
    gradualmente ao longo de ~1 RTT:
      1. Mudanca de ssthresh (inclusive primeira aparicao apos o slow start), desde
         que corresponda a uma reducao real (ssthresh < pico ou cwnd cai abaixo do pico).
      2. Queda acumulada de cwnd >= drop_frac em relacao ao pico local recente,
         capturando reducoes em regime permanente em que ssthresh repete o mesmo
         valor inteiro de um ciclo para o outro.

    Cada episodio de recuperacao (descida ate o vale e retomada de crescimento) e
    contado uma unica vez no instante de inicio da reducao. Episodios cuja janela
    minima atinge cwnd <= timeout_cwnd sao separados em t_timeouts.

    Devolve (t_reducoes, t_timeouts), dois arrays de instantes em segundos.
    """
    t_arr = np.asarray(t, dtype=float)
    c_arr = np.asarray(cwnd, dtype=float)
    if ssthresh is None:
        ss_arr = np.full(t_arr.shape, np.nan, dtype=float)
    else:
        ss_arr = pd.to_numeric(pd.Series(ssthresh), errors="coerce").to_numpy(dtype=float)

    valid = np.isfinite(t_arr) & np.isfinite(c_arr)
    t_arr = t_arr[valid]
    c_arr = c_arr[valid]
    ss_arr = ss_arr[valid]
    if t_arr.size < 2:
        return np.array([], dtype=float), np.array([], dtype=float)

    reducoes: list[float] = []
    timeouts: list[float] = []

    in_drop = False
    ep_start_idx = 0
    ep_min_cwnd = np.inf
    ep_peak_cwnd = c_arr[0]

    peak_cwnd = c_arr[0]
    peak_idx = 0
    last_valid_ss = ss_arr[0] if np.isfinite(ss_arr[0]) else np.nan

    def _close_episode() -> None:
        nonlocal in_drop, peak_cwnd, peak_idx
        if not in_drop:
            return
        # Filtra possiveis transicoes de ssthresh sem queda real (ex.: HyStart do CUBIC)
        if ep_min_cwnd < ep_peak_cwnd or ep_min_cwnd <= timeout_cwnd:
            t_ev = float(t_arr[ep_start_idx])
            if ep_min_cwnd <= timeout_cwnd:
                timeouts.append(t_ev)
            else:
                reducoes.append(t_ev)
        in_drop = False

    for k in range(1, t_arr.size):
        ck = c_arr[k]
        ssk = ss_arr[k]
        ss_changed = False
        if np.isfinite(ssk):
            if not np.isfinite(last_valid_ss) or ssk != last_valid_ss:
                ss_changed = True
                last_valid_ss = ssk

        if in_drop:
            if ss_changed:
                # Nova mudanca de ssthresh durante recuperacao:
                # se escalou imediatamente para timeout no mesmo episodio, absorve;
                # caso contrario fecha o episodio anterior e inicia um novo.
                if ck <= timeout_cwnd and (t_arr[k] - t_arr[ep_start_idx]) < 0.05:
                    ep_min_cwnd = min(ep_min_cwnd, ck)
                    continue
                _close_episode()
                in_drop = True
                ep_start_idx = k
                ep_peak_cwnd = max(c_arr[k - 1], ck)
                ep_min_cwnd = ck
                continue

            if ck <= ep_min_cwnd:
                ep_min_cwnd = ck
            else:
                # cwnd voltou a crescer apos o vale: recuperacao terminou
                _close_episode()
                peak_cwnd = ck
                peak_idx = k
        else:
            if ss_changed and (ssk < max(peak_cwnd, ck) or ck < peak_cwnd or ck <= timeout_cwnd):
                in_drop = True
                ep_start_idx = k
                ep_peak_cwnd = max(peak_cwnd, ck)
                ep_min_cwnd = ck
                continue

            if ck >= peak_cwnd:
                peak_cwnd = ck
                peak_idx = k
            elif ck <= (1.0 - drop_frac) * peak_cwnd:
                # Queda acumulada >= drop_frac sem mudanca de ssthresh (PRR com ssthresh repetido)
                in_drop = True
                ep_start_idx = min(peak_idx + 1, k)
                ep_peak_cwnd = peak_cwnd
                ep_min_cwnd = ck

    _close_episode()
    return np.asarray(reducoes, dtype=float), np.asarray(timeouts, dtype=float)


def sync_estimate(backoffs: list[tuple[float, str]], n: int, delta: float) -> tuple[float, float]:
    """Estimador da sincronizacao de perdas, s_hat = (m_bar - 1)/(n - 1).

    backoffs: lista de (t, fluxo) com as reducoes de TODOS os fluxos.
    Agrupe as reducoes em eventos: um evento comeca na primeira reducao ainda nao
    agrupada e inclui as reducoes ate delta segundos depois. m e o numero de fluxos
    DISTINTOS atingidos no evento; m_bar e a media de m.

    Devolve (s_hat, m_bar).
    """
    # TODO (Parte 6, pergunta 6.1)
    raise NotImplementedError
