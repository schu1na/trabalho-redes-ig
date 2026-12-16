# analise_p2.py -- Parte 2
# O que este script faz: le os dados brutos de cada rodada (pasta dados/p2/)
# e calcula os numeros usados nas respostas 2.2, 2.3 e 2.4.
# TODAS as metricas ignoram os primeiros 30 s de cada rodada (slow start).
# Nao roda o Mininet. Resultado: tabelas em CSV na pasta tabelas_p2/.

import json
import os
import pandas as pd

# ---------- configuracoes (se precisar mudar algo, e aqui) ----------
buffers = [100, 20]      # tamanhos de buffer que testamos
repeticoes = [1, 2, 3]   # numeros das repeticoes
descarte = 30            # ignora os primeiros 30 s de cada rodada

# lista onde vamos guardar uma linha de resultados por rodada
linhas = []

# ---------- passa por cada rodada (cada buffer, cada repeticao) ----------
for q in buffers:
    for rep in repeticoes:
        pasta = "dados/p2/q" + str(q) + "/rep" + str(rep)

        # 1) RTT: le o ping.txt. Cada linha tem a hora do ping entre colchetes
        #    e o RTT depois de "time=", por exemplo: "[1700000000.12] ... time=21.4 ms".
        #    A hora em que a rodada comecou esta no metadata.json.
        meta = json.load(open(pasta + "/metadata.json"))
        inicio = float(meta["inicio_epoch"])
        rtts = []
        for linha in open(pasta + "/ping.txt"):
            if "time=" in linha:
                hora = float(linha.split("]")[0].replace("[", ""))   # hora do ping
                if hora - inicio > descarte:                         # ignora os 30 s iniciais
                    depois = linha.split("time=")[1]
                    rtts.append(float(depois.split()[0]))
        rtts = pd.Series(rtts)

        # 2) Fila: le o queue.csv (coluna backlog_pkts = pacotes na fila)
        fila = pd.read_csv(pasta + "/queue.csv")
        fila = fila[fila["t_s"] > descarte]

        # 3) Janela: le o flow1.csv (coluna cwnd_pkts = janela em pacotes)
        janela = pd.read_csv(pasta + "/flow1.csv")
        janela = janela[janela["t_s"] > descarte]

        # 4) Vazao depois dos 30 s: o flow1.csv tem a coluna bytes_acked, que
        #    acumula os bytes confirmados. Vazao = bytes recebidos nesse periodo / tempo.
        bytes_no_periodo = janela["bytes_acked"].iloc[-1] - janela["bytes_acked"].iloc[0]
        segundos = janela["t_s"].iloc[-1] - janela["t_s"].iloc[0]
        vazao = bytes_no_periodo * 8 / segundos / 1000000            # em Mb/s

        # 5) So para conferir: a vazao da rodada inteira, segundo o iperf3
        dados_iperf = json.load(open(pasta + "/iperf_flow1.json"))
        vazao_iperf = dados_iperf["end"]["sum_received"]["bits_per_second"] / 1000000

        # guarda os resultados desta rodada numa linha da tabela
        linhas.append({
            "q": q,
            "rodada": "rep" + str(rep),
            "rtt_medio_ms": rtts.mean(),
            "rtt_desvio_ms": rtts.std(),
            "fila_media_pkts": fila["backlog_pkts"].mean(),
            "fila_vazia_pct": 100 * (fila["backlog_pkts"] == 0).mean(),
            "vazao_mbps": vazao,
            "vazao_iperf_mbps": vazao_iperf,
            "cwnd_pico": janela["cwnd_pkts"].max(),
            "cwnd_vale": janela["cwnd_pkts"].min(),
            "cwnd_mediana": janela["cwnd_pkts"].median(),
        })

# ---------- monta as tabelas ----------
por_rodada = pd.DataFrame(linhas)    # uma linha por rodada (6 linhas)

sem_nome = por_rodada.drop(columns="rodada")   # tira a coluna de texto para poder fazer contas
medias = sem_nome.groupby("q").mean()
desvios = sem_nome.groupby("q").std()

# ---------- grava os arquivos CSV ----------
os.makedirs("tabelas_p2", exist_ok=True)
por_rodada.round(3).to_csv("tabelas_p2/por_rodada.csv", index=False)
medias.round(3).to_csv("tabelas_p2/medias.csv")
desvios.round(3).to_csv("tabelas_p2/desvios.csv")

# ---------- mostra na tela ----------
pd.set_option("display.width", 250)
print("POR RODADA")
print(por_rodada.round(2).to_string(index=False))
print()
print("MEDIA DAS 3 REPETICOES (por buffer q)")
print(medias.round(2).to_string())
print()
print("DESVIO PADRAO ENTRE AS REPETICOES (por buffer q)")
print(desvios.round(2).to_string())