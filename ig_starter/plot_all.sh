#!/usr/bin/env bash
# plot_all.sh -- regenera os graficos e as tabelas a partir dos dados brutos.
# Nao roda o Mininet e nao precisa de sudo.
# Uso: ./plot_all.sh

# para o script se algum comando der erro
set -e

# garante que o script roda na pasta onde ele esta, nao importa de onde voce o chame
cd "$(dirname "$0")"

# pasta onde os graficos vao ficar
mkdir -p figuras

# ---------- Parte 2 ----------
# repete para os dois buffers (100 e 20)
for q in 100 20; do

    # gera o grafico de cada uma das 3 repeticoes
    for i in 1 2 3; do
        python3 plot_cwnd.py dados/p2/q$q/rep$i -o figuras/p2-q$q-rep$i.png
    done

    # copia a repeticao 1 com o nome exigido pelo enunciado (grafico "oficial")
    cp figuras/p2-q$q-rep1.png figuras/p2-q$q.png

done

# calcula as tabelas (vao para a pasta tabelas_p2)
python3 analise_p2.py