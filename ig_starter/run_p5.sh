#!/bin/bash
# Experimentos da Parte 5: leis de escala janela x perda (padrao: Reno, 4 taxas de perda, 3 reps).
# Uso:
#   sudo ./run_p5.sh                          # obrigatorio (4 x 3 x 200 s ~= 40 min)
#   REPS=1 LOSS_PCTS="0.5" sudo ./run_p5.sh   # validacao rapida de 1 ponto (~3.3 min)
set -e
cd "$(dirname "$0")"

REPS=${REPS:-3}
CC=${CC:-"reno"}
RTT=${RTT:-100}       # ms
BW=${BW:-50}          # Mb/s (alto para nao limitar a vazao)
BUF=${BUF:-2000}      # pacotes (grande para evitar perdas por overflow de buffer)
DUR=${DUR:-200}       # s por rodada
# Valores de p: 2e-4, 1e-3, 5e-3, 2e-2 -> --loss em PORCENTO: 0.02, 0.1, 0.5, 2.0
LOSS_PCTS=${LOSS_PCTS:-"0.02 0.1 0.5 2.0"}

# Garante modulos e sysctl exigidos pelo enunciado
modprobe sch_netem 2>/dev/null || true
modprobe sch_red 2>/dev/null || true
modprobe tcp_scalable 2>/dev/null || true
sysctl -qw net.ipv4.tcp_no_metrics_save=1

loss_tag() {
  case "$1" in
    0.02) echo "p2e-4" ;;
    0.05) echo "p5e-4" ;;
    0.1)  echo "p1e-3" ;;
    0.2)  echo "p2e-3" ;;
    0.5)  echo "p5e-3" ;;
    1|1.0) echo "p1e-2" ;;
    2|2.0) echo "p2e-2" ;;
    *)    echo "p${1}pct" ;;
  esac
}

for pct in $LOSS_PCTS; do
  tag=$(loss_tag "$pct")
  for rep in $(seq 1 "$REPS"); do
    out="dados/p5/${CC}-${tag}/rep${rep}"
    if [ -f "$out/metadata.json" ]; then
      echo "[skip] $out ja existe"
      continue
    fi
    mn -c >/dev/null 2>&1 || true
    echo ">>> Rodando Parte 5: cc=$CC loss=${pct}% ($tag) rep=$rep/$REPS (dur=${DUR}s)"
    python3 dumbbell.py --n 1 --cc "$CC" --rtt-ms "$RTT" --bw "$BW" \
            --buffer "$BUF" --loss "$pct" --duration "$DUR" --qmon --out "$out"
    mn -c >/dev/null 2>&1 || true
    python3 check_sanity.py "$out" --mode loss
  done
done
