# Trabalho de Redes 2026/2 — IC/UFRJ

**Bufferbloat, controle de congestionamento e a geometria da informação do AIMD**

**Grupo:** Anna Cristina Ferreira Alves (122121459), Fábio Correia Souza (122073606), Gabriel Santos Schuina (121056295), Júlia Vilela da Silva Brito (122167081) e Vitória Frazão Batista (122156975).

**Repositório:** https://github.com/schu1na/trabalho-redes-ig

---

## 1. Estrutura do Repositório

| Caminho | Descrição |
|---|---|
| `enunciado/` | Enunciado original em LaTeX (`main.tex`) e PDF (`enunciado.pdf`) |
| `ig_starter/` | Scripts de emulação (Mininet), análise, automação, dados brutos (`dados/`), tabelas (`tabelas_p2/`) e gráficos (`figuras/`) |
| `relatorio/` | Relatório técnico em LaTeX (`main.tex`), PDF compilado (`main.pdf`), figuras (`figuras/`) e arquivos auxiliares de texto (`parte4_43_44.tex`, `parte5.tex`) |
| `ci/` | Scripts de validação de referência fornecidos pela disciplina (`check_run.py`, `experimentos.sh`) |
| `LICENSE` | Licença **MIT** para o código-fonte |
| `DATA_LICENSE` | Licença **CC-BY 4.0** para os dados brutos e tabelas |

### Scripts em `ig_starter/`

| Arquivo | Origem | Função |
|---|---|---|
| `dumbbell.py` | Fornecido | Monta a topologia haltere no Mininet (`n` emissores, gargalo `s1->s2` com HTB + `pfifo`/`netem`/`red`), desativa TSO/GSO/GRO, configura `tcp_no_metrics_save=1` e `tcp_rmem`/`tcp_wmem`, roda `iperf3`, monitores e grava CSVs + `metadata.json` |
| `cwnd_monitor.py` | Fornecido | Amostra `ss -tin` a cada 10 ms no namespace de cada emissor e grava `flow<i>.csv` (`t_s, flow_id, cc, cwnd_pkts, ssthresh_pkts, srtt_ms, bytes_acked`) |
| `ig_metrics.py` | Fornecido + TODO implementado | Calcula $\mathcal{U}$, $\mathcal{I}$, $D_{\mathrm{IS}}$, leitura/alinhamento (`load_run`, `aligned`, `throughput_mbps`). **Implementado:** `detect_backoffs` (combina mudanças de `ssthresh` com queda acumulada de `cwnd` sob PRR para capturar ciclos com `ssthresh` repetido, separando *timeouts*) |
| `plot_cwnd.py` | Fornecido | Gera gráficos de `cwnd` (+ fila `--qmon` e RTT `--ping`) para a Parte 2 e Questão 4.1 |
| `simula_aimd.py` / `simula_cubic.py` | Fornecidos | Verificações numéricas da teoria (referência para Parte 3 e comparação de $2\times 10^5$ RTTs na Parte 5.2) |
| `analise_p2.py` | Grupo | Calcula médias, desvios padrão e tabelas da Parte 2 em `tabelas_p2/` (descartando os primeiros 30 s) |
| `p4_decomp.py` | Grupo | Calcula $\mathcal{U}(t)$, $\mathcal{I}(t)$ e $D_{\mathrm{IS}}(x\|x^\star)$, verifica $\max|D_{\mathrm{IS}} - (\mathcal{U}+\mathcal{I})|$, compara $c = \mathrm{BDP} + B$ com a média de $\sum_r \texttt{cwnd}_r$ pré-perda e gera `p4-decomp-reno-n2-B100.png` (Questão 4.2) |
| `analyze_p4_cycles.py` | Grupo | Agrupa perdas em eventos ($\Delta \approx 2\,\mathrm{RTT}_{\mathrm{p90}}$), avalia $\mathcal{U}_{\mathrm{antes}}$ vs. $\mathcal{U}_{\mathrm{depois}}$ pós-PRR (Questão 4.3), estima $\mathcal{U}_{m+1}/\mathcal{U}_m$ em ciclos limpos com IC 95% (Questão 4.4) e gera `summary_p4_cycles.json`, `tabela_43_eventos.csv`, `tabela_44_ciclos.csv` e `p4-cycles-summary.png` |
| `analyze_p5.py` | Grupo | Descarta os primeiros 20 s, estima $\bar{w}(p)$ com IC 95%, ajusta a reta log-log para $\hat{\alpha}$ (OLS pool e por repetição), compara com a lei de Mathis, contabiliza eventos de perda/`netem dropped` (Questões 5.1 e 5.2) e gera `p5-scaling.png` e tabelas em `dados/p5/` |
| `check_sanity.py` | Grupo | Valida CPU (`loadavg_fim`), RTT de ping, erros do `iperf3`, backoffs, vazão total vs. $C$ e ocupação da fila (no modo `--mode loss`, checa overflow especificamente em $t \ge 20\ \text{s}$) |
| `run_p2.sh` / `run_p4.sh` / `run_p5.sh` | Grupo | Automação completa das Partes 2, 4 e 5 com pré-carga de módulos/sysctls, `mn -c`, retomada automática e `check_sanity.py` após cada rodada |
| `plot_all.sh` | Grupo | Regenera **todos** os gráficos (em `ig_starter/figuras/`) e tabelas a partir dos dados brutos, sem rodar o Mininet e sem `sudo` |

---

## 2. Ambiente e Pré-requisitos

Cada parte foi executada de forma homogênea em **Ubuntu 24.04** (Mininet `2.3.0`, Open vSwitch, `iperf3 3.16`, Python `3.12.3`), conforme registrado nos arquivos `metadata.json` de cada rodada:

- **Partes 2 e 4** (6 rodadas + 3 rodadas): kernel Linux `7.2.15-76070215-generic`.
- **Parte 5** (12 rodadas): VM Ubuntu 24.04 com 12 vCPUs, kernel Linux `6.8.0-155-generic`.

Instalação das dependências:

```bash
sudo apt update
sudo apt install mininet openvswitch-switch openvswitch-testcontroller iperf iperf3 \
     ethtool git python3-numpy python3-pandas python3-matplotlib
sudo modprobe -a sch_netem sch_red tcp_scalable
sudo sysctl -w net.ipv4.tcp_no_metrics_save=1
```

---

## 3. Reproduzir Todos os Gráficos e Tabelas (sem Mininet)

```bash
cd ig_starter
./plot_all.sh
```

Mapa dos gráficos obrigatórios gerados em `ig_starter/figuras/` (e também copiados para `relatorio/figuras/`):

| Gráfico obrigatório | Parte / Questão | Script que gera | Dados de entrada |
|---|---|---|---|
| `p2-q20.png` | Parte 2 (2.2–2.4) | `plot_cwnd.py` | `dados/p2/q20/rep1` |
| `p2-q100.png` | Parte 2 (2.2–2.4) | `plot_cwnd.py` | `dados/p2/q100/rep1` |
| `p4-cwnd-reno-n2-B100.png` | Parte 4 (4.1) | `plot_cwnd.py` | `dados/p4/reno-n2-B100/rep1` |
| `p4-decomp-reno-n2-B100.png` | Parte 4 (4.2) | `p4_decomp.py` | `dados/p4/reno-n2-B100/rep1` |
| `p4-cycles-summary.png` *(apoio)* | Parte 4 (4.3–4.4) | `analyze_p4_cycles.py` | `dados/p4/reno-n2-B100/rep{1..3}` |
| `p5-scaling.png` | Parte 5 (5.1) | `analyze_p5.py` | `dados/p5/reno-p*/rep{1..3}` |

Tabelas numéricas geradas:
- `ig_starter/tabelas_p2/{por_rodada,medias,desvios}.csv` (`analise_p2.py`)
- `ig_starter/dados/p4/reno-n2-B100/{summary_p4_cycles.json,tabela_43_eventos.csv,tabela_44_ciclos.csv}` (`analyze_p4_cycles.py`)
- `ig_starter/dados/p5/{summary_p5_reno.json,tabela_51_por_rodada_reno.csv,tabela_51_resumo_reno.csv}` (`analyze_p5.py`)

---

## 4. Reexecutar os Experimentos no Mininet

Cada script pula rodadas que já possuem `metadata.json` (para refazer alguma rodada do zero, remova a pasta `rep*` correspondente):

```bash
cd ig_starter
sudo ./run_p2.sh   # Parte 2: Reno, n=1, C=1.5 Mb/s, RTT=20 ms, B in {100, 20}, dur=200 s, 3 reps (~20 min)
sudo ./run_p4.sh   # Parte 4: Reno, n=2, C=10 Mb/s, RTT=40 ms, B=100, stagger=15 s, dur=120 s, 3 reps (~7 min)
sudo ./run_p5.sh   # Parte 5: Reno, n=1, C=50 Mb/s, RTT=100 ms, B=2000, loss in {0.02,0.1,0.5,2.0}%, dur=200 s, 3 reps (~40 min)
```

### Sanidade e rodadas descartadas
Todas as **21 rodadas** (6 da Parte 2, 3 da Parte 4 e 12 da Parte 5) passaram em `check_sanity.py` sem saturação de CPU (`loadavg ≤ 1,55` nas Partes 2/4 e `≤ 0,63` na Parte 5 em 12 vCPUs). **Nenhuma rodada foi descartada.** Em `dados/p5/reno-p2e-4/rep2` e `rep3`, houve estouro transitório do buffer nos primeiros segundos do *slow start* (`t < 5 s`), antes da janela estacionária analisada (`t ≥ 20 s`), onde a fila permaneceu vazia (`≤ 0,05` pacotes em média).

---

## 5. Compilar o Relatório em PDF

```bash
cd relatorio
pdflatex main.tex && pdflatex main.tex
```

---

## 6. Licenças

- **Código-fonte:** [MIT License](LICENSE)
- **Dados brutos e tabelas (`ig_starter/dados/`, `ig_starter/tabelas_p2/`):** [CC-BY 4.0](DATA_LICENSE)
