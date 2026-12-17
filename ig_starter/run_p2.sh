#!/usr/bin/env bash
# Parte 2: bufferbloat com um fluxo Reno, buffers de 100 e 20 pacotes (3 repeticoes cada).
# Uso: sudo ./run_p2.sh   (cerca de 20 min; pula rodadas que ja existem)
set -e
cd "$(dirname "$0")"

REPS=${REPS:-3}

# Garante modulos e sysctl exigidos pelo enunciado
modprobe sch_netem 2>/dev/null || true
modprobe sch_red 2>/dev/null || true
sysctl -qw net.ipv4.tcp_no_metrics_save=1

for q in 100 20; do
  for i in $(seq 1 "$REPS"); do
    out="dados/p2/q${q}/rep${i}"
    if [ -f "$out/metadata.json" ]; then
      echo "[skip] $out ja existe"
      continue
    fi
    mn -c >/dev/null 2>&1 || true
    echo ">>> Rodando Parte 2: q=$q rep=$i/$REPS"
    python3 dumbbell.py --n 1 --cc reno --rtt-ms 20 --bw 1.5 --buffer "$q" \
        --duration 200 --qmon --ping --out "$out"
    mn -c >/dev/null 2>&1 || true
    python3 check_sanity.py "$out"
  done
done
