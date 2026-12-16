# p4_decomp.py -- Parte 4, item 4.2
# Calcula U(t) (injustica), I(t) (ineficiencia) e DIS(t) (distancia total ate o ideal)
# a partir das janelas dos dois fluxos, e confere a identidade DIS = U + I.
# Uso: python3 p4_decomp.py dados/p4/reno-n2-B100/rep1 p4-decomp-reno-n2-B100.png

import sys
import numpy as np
import matplotlib
matplotlib.use("Agg")                      # gera a imagem sem abrir janela
import matplotlib.pyplot as plt
from ig_metrics import load_run, aligned, decompose_series

# ---------- configuracoes da Parte 4 ----------
pasta = sys.argv[1] if len(sys.argv) > 1 else "dados/p4/reno-n2-B100/rep1"
saida = sys.argv[2] if len(sys.argv) > 2 else "p4-decomp-reno-n2-B100.png"
C_MBPS = 10        # capacidade do gargalo (Mb/s)
RTT_S = 0.040      # RTT de propagacao (s)
B = 100            # buffer (pacotes)

# ---------- capacidade "c" em pacotes (a mesma conta da 4.1) ----------
bdp = C_MBPS * 1e6 * RTT_S / (1500 * 8)    # BDP em pacotes
c = bdp + B                                 # c = BDP + B
print("BDP =", round(bdp, 1), "pacotes;  c = BDP + B =", round(c, 1), "pacotes")

# ---------- le as janelas dos fluxos e coloca todos na mesma grade de tempo ----------
flows, meta = load_run(pasta)
t, X, nomes = aligned(flows, "cwnd_pkts", dt=0.01)    # X: uma linha por instante, uma coluna por fluxo
n = X.shape[1]
mu = np.ones(n)                             # mesmo RTT para todos os fluxos -> pesos iguais

# ---------- calcula U, I e DIS em cada instante ----------
res = decompose_series(X, mu, c)
U, I, DIS = res["U"], res["I"], res["D"]

# ---------- confere a identidade DIS = U + I ----------
erro = np.abs(DIS - (U + I))
print("Identidade DIS = U + I: erro maximo =", np.nanmax(erro))

# ---------- grafico ----------
fig, ax = plt.subplots(figsize=(10, 4.5))
ax.plot(t, U, label="U (injustica)", lw=1)
ax.plot(t, I, label="I (ineficiencia)", lw=1)
ax.plot(t, DIS, label="DIS (distancia total)", lw=1, ls="--")
ax.set_yscale("log")                        # escala log no eixo y
ax.set_xlabel("tempo (s)")
ax.set_ylabel("valor (escala log)")
ax.set_title("Reno, n=2, B=100: decomposicao DIS = U + I")
ax.grid(alpha=0.3)
ax.legend()
fig.tight_layout()
fig.savefig(saida, dpi=150)
print("gravado", saida)