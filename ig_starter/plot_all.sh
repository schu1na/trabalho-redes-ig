#!/usr/bin/env bash
# plot_all.sh -- regenera TODOS os graficos e tabelas (Partes 2, 4 e 5)
# a partir dos dados brutos em dados/, sem rodar o Mininet e sem sudo.
# Uso: ./plot_all.sh
set -e
cd "$(dirname "$0")"

mkdir -p figuras

# ---------- Parte 2: Bufferbloat e dente de serra ----------
echo "=== Parte 2 ==="
for q in 100 20; do
    for i in 1 2 3; do
        python3 plot_cwnd.py "dados/p2/q${q}/rep${i}" -o "figuras/p2-q${q}-rep${i}.png"
    done
    cp "figuras/p2-q${q}-rep1.png" "figuras/p2-q${q}.png"
done
python3 analise_p2.py

# ---------- Parte 4: Decomposicao pitagorica (4.1 a 4.4) ----------
echo ""
echo "=== Parte 4 ==="
if [ -d "dados/p4/reno-n2-B100/rep1" ]; then
    python3 plot_cwnd.py dados/p4/reno-n2-B100/rep1 -o figuras/p4-cwnd-reno-n2-B100.png
    python3 p4_decomp.py dados/p4/reno-n2-B100/rep1 figuras/p4-decomp-reno-n2-B100.png
    python3 analyze_p4_cycles.py dados/p4/reno-n2-B100 --save-tables --plot figuras/p4-cycles-summary.png
fi

# ---------- Parte 5: Leis de escala janela x perda (5.1 e 5.2) ----------
echo ""
echo "=== Parte 5 ==="
if compgen -G "dados/p5/reno-p*/rep*/metadata.json" > /dev/null; then
    python3 analyze_p5.py dados/p5 --cc reno -o figuras/p5-scaling.png --save-tables
else
    echo "[aviso] dados/p5/reno-p* ainda nao encontrados; pulando Parte 5."
fi

echo ""
echo "Graficos gerados em ig_starter/figuras/:"
ls -1 figuras/
