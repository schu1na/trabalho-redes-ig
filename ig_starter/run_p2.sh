cat > run_p2.sh <<'EOF'
#!/usr/bin/env bash
# Parte 2: bufferbloat com um fluxo Reno, buffers de 100 e 20 pacotes.
# Uso: sudo ./run_p2.sh   (cerca de 20 min; pula rodadas que ja existem)
set -e
cd "$(dirname "$0")"
REPS=3

for q in 100 20; do
  for i in $(seq 1 "$REPS"); do
    out="dados/p2/q${q}/rep${i}"
    [ -f "$out/metadata.json" ] && continue   # retoma de onde parou
    echo "== q=$q rep$i =="
    python3 dumbbell.py --n 1 --cc reno --rtt-ms 20 --bw 1.5 --buffer "$q" \
        --duration 200 --qmon --ping --out "$out"
    mn -c >/dev/null 2>&1 || true
  done
done
EOF
chmod +x run_p2.sh