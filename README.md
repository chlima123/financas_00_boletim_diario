# 00_Boletim_Diario

Geração de boletins em PDF com gráficos de análise técnica (candles, médias móveis e MACD) para ativos da B3 e da NYSE usando dados do Yahoo Finance.

## O que esta pasta contém

- `Boletim_B3_1.2.py`: versão mais organizada para B3, com `argparse`, cache local em Parquet e saída em `../Relatorios`.
- `Boletim_B3.py`: versão direta para B3 (lista fixa de tickers no código).
- `Boletim_NYSE_1.1.py`: versão direta para NYSE (lista fixa de tickers no código).
- `ativos.txt`: tickers usados pela versão `Boletim_B3_1.2.py` (um por linha).
- `cache_prices/`: cache local de preços para reduzir chamadas ao Yahoo e evitar rate limit.
- `Setups_Diarios_*.ipynb`: notebooks com versões de desenvolvimento.

## Requisitos

Python 3.10+.

Instalação de dependências:

```bash
pip install yfinance mplfinance pandas matplotlib pyarrow
```

## Execução recomendada (B3)

No terminal, dentro desta pasta:

```bash
python Boletim_B3_1.2.py --tickers ativos.txt
```

Opções úteis:

```bash
python Boletim_B3_1.2.py --tickers ativos.txt --saida boletim_b3.pdf --sleep 10
```

- `--tickers`: arquivo `.txt` com tickers (um por linha, comentários com `#` são ignorados).
- `--saida`: caminho/nome do PDF final. Se omitido, usa `boletim_b3_YYYYMMDD.pdf` em `../Relatorios`.
- `--sleep`: pausa (segundos) entre tickers.

## Execuções legadas

Scripts sem parâmetros CLI (listas de tickers definidas no próprio arquivo):

```bash
python Boletim_B3.py
python Boletim_NYSE_1.1.py
```

## Saídas

- O script recomendado salva o PDF em `../Relatorios/`.
- Os scripts legados geram:
  - `Setups_Diarios_B3_YYYY-MM-DD.pdf` (B3)
  - `Boletim_NYSE_YYYY-MM-DD.pdf` (NYSE)

## Observações

- Em ambiente agendado/headless (cron/launchd), pode ser útil:

```bash
export MPLBACKEND=Agg
```

- O diretório `cache_prices/` tende a crescer com o tempo; limpe periodicamente se necessário.
- Quando o Yahoo Finance limita requisições, os scripts aplicam retentativas com backoff.
