# Trabalho de Redes 2026/2 — IC/UFRJ

**Bufferbloat, controle de congestionamento e a geometria da informação do AIMD**

Grupo: Anna Cristina Ferreira Alves, Fábio Correia Souza, Gabriel Santos Schuina, Júlia Vilela da Silva Brito e Vitória Frazão Batista.

---

## Estrutura do Repositório

| Caminho | Descrição |
|---|---|
| `enunciado/` | Enunciado original em LaTeX (`main.tex`) e PDF (`enunciado.pdf`) |
| `ig_starter/` | Scripts de emulação (Mininet), análise, automação (`run_p2.sh`, `run_p4.sh`, `run_p5.sh`, `plot_all.sh`), dados brutos (`dados/`) e tabelas |
| `relatorio/` | Seções do relatório em LaTeX (prontas para integração no Overleaf) |
| `ci/` | Validador de referência (`check_run.py`) |
| `LICENSE` / `DATA_LICENSE` | Licenças do código (MIT) e dos dados (CC-BY 4.0) |

---

## Ambiente e Pré-requisitos

Testado em Ubuntu 24.04 (Mininet 2.3.0, Open vSwitch, `iperf3` 3.16, Python 3.12).

```bash
sudo apt update
sudo apt install mininet openvswitch-switch openvswitch-testcontroller iperf iperf3 \
     ethtool git python3-numpy python3-pandas python3-matplotlib
sudo modprobe -a sch_netem sch_red tcp_scalable
sudo sysctl -w net.ipv4.tcp_no_metrics_save=1
```

---

## Reprodução dos Gráficos e Tabelas (sem Mininet / sem `sudo`)

Para regenerar todos os gráficos obrigatórios (em `ig_starter/figuras/`) e todas as tabelas numéricas diretamente a partir dos CSVs brutos em `ig_starter/dados/`:

```bash
cd ig_starter
./plot_all.sh
```

Gráficos gerados em `ig_starter/figuras/`:
- **Parte 2:** `p2-q20.png`, `p2-q100.png` (mais `rep1..rep3`) e tabelas em `ig_starter/tabelas_p2/`.
- **Parte 4:** `p4-cwnd-reno-n2-B100.png` (4.1), `p4-decomp-reno-n2-B100.png` (4.2), `p4-cycles-summary.png` (4.3 e 4.4) e tabelas em `ig_starter/dados/p4/reno-n2-B100/`.
- **Parte 5:** `p5-scaling.png` (5.1) e tabelas em `ig_starter/dados/p5/`.

---

## Reexecução Completa dos Experimentos no Mininet

Cada script carrega os módulos/sysctls necessários, limpa o Mininet (`mn -c`), pula rodadas que já possuem `metadata.json` (retomada automática) e valida a sanidade de cada rodada (`check_sanity.py`):

```bash
cd ig_starter
sudo ./run_p2.sh   # Parte 2: q=100 e q=20, 3 repeticoes (~20 min)
sudo ./run_p4.sh   # Parte 4: Reno, n=2, B=100, stagger=15 s, dur=120 s, 3 repeticoes (~7 min)
sudo ./run_p5.sh   # Parte 5: Reno, n=1, p in {2e-4, 1e-3, 5e-3, 2e-2}, 3 repeticoes (~40 min)
```

*(Para refazer do zero alguma rodada, remova a subpasta `rep*` correspondente antes de rodar o script.)*

---

## Licenças

- **Código-fonte:** [MIT License](LICENSE)
- **Dados brutos e tabelas (`ig_starter/dados/`, `ig_starter/tabelas_p2/`):** [CC-BY 4.0](DATA_LICENSE)
