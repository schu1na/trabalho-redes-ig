#!/bin/bash
# Experimentos da Parte 4: decomposicao pitagorica (padrao: Reno, n=2, B=100, 3 repeticoes).
# Uso:
#   sudo ./run_p4.sh                             # obrigatorio (3 reps x 135 s ~= 7 min)
#   REPS=5 DUR=150 sudo ./run_p4.sh              # mais repeticoes / maior duracao
#   CCS="reno cubic" NS="2 3" sudo ./run_p4.sh   # extensoes / bonus
set -e
cd "$(dirname "$0")"

REPS=${REPS:-3}
CCS=${CCS:-"reno"}
NS=${NS:-"2"}
BS=${BS:-"100"}
RTT=${RTT:-40}          # ms, igual para todos os fluxos
BW=${BW:-10}            # Mb/s
STAGGER=${STAGGER:-15}  # s entre inicios dos fluxos
DUR=${DUR:-120}         # s apos o inicio do ultimo fluxo (>= 120 s)

# Garante modulos e sysctl exigidos pelo enunciado
modprobe sch_netem 2>/dev/null || true
modprobe sch_red 2>/dev/null || true
modprobe tcp_scalable 2>/dev/null || true
sysctl -qw net.ipv4.tcp_no_metrics_save=1

for cc in $CCS; do
  for n in $NS; do
    for B in $BS; do
      for rep in $(seq 1 "$REPS"); do
        out="dados/p4/${cc}-n${n}-B${B}/rep${rep}"
        if [ -f "$out/metadata.json" ]; then
          echo "[skip] $out ja existe"
          continue
        fi
        mn -c >/dev/null 2>&1 || true
        echo ">>> Rodando Parte 4: cc=$cc n=$n B=$B rep=$rep/$REPS (stagger=${STAGGER}s, dur=${DUR}s)"
        python3 dumbbell.py --n "$n" --cc "$cc" --rtt-ms "$RTT" --bw "$BW" \
                --buffer "$B" --stagger "$STAGGER" --duration "$DUR" --qmon --out "$out"
        mn -c >/dev/null 2>&1 || true
        python3 check_sanity.py "$out"
      done
    done
  done
done
