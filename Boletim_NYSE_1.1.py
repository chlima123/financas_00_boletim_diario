# %% [markdown]
# # 📊 Setups Diários — Candles + Médias Móveis + MACD (últimos 120 pregões)
# 
# ### 🧱 Versão 5 — Corrige `x and y must have same first dimension`
# 
# Ajustes:
# - Slices consistentes (`.tail(BARS)`) **também** no painel do MACD (linhas e histograma) para evitar o erro de dimensões 120×240.
# - Mantidos: backoff exponencial contra `Too Many Requests`, conversão numérica e correção de `MultiIndex` do `yfinance`.
# 

# pip install --upgrade pip
# pip install yfinance mplfinance pandas matplotlib
print('Dependências instaladas (caso já estivessem, ignore mensagens de aviso).')

# %%
from datetime import datetime
from pathlib import Path
import random
import time
import warnings
import pandas as pd
import yfinance as yf
from yfinance import exceptions as yf_exceptions
import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
import mplfinance as mpf

warnings.filterwarnings('ignore')

CACHE_DIR = Path("cache_prices")
CACHE_DIR.mkdir(exist_ok=True)

TICKERS = ["NVDA", "MSFT", "AAPL", "GOOGL", "AMZN", "META", "AVGO", "TSLA", "TSM", "ORCL", "PLTR", "BABA", "AMD", "ASML", "CSCO", "MU", "INTC", "ANET", "QCOM", "ARM", "AMAT", "PANW", "CRWD", "DELL", "MRVL", "VST", "MDB", "TEM"]
BARS = 120
MACD_FAST, MACD_SLOW, MACD_SIGNAL = 12, 26, 9
BATCH_SIZE = 3

def compute_indicators(df: pd.DataFrame) -> pd.DataFrame:
    df['EMA9'] = df['Close'].ewm(span=9, adjust=False).mean()
    df['SMA21'] = df['Close'].rolling(window=21).mean()
    df['SMA50'] = df['Close'].rolling(window=50).mean()
    df['SMA200'] = df['Close'].rolling(window=200).mean()
    ema12 = df['Close'].ewm(span=MACD_FAST, adjust=False).mean()
    ema26 = df['Close'].ewm(span=MACD_SLOW, adjust=False).mean()
    df['MACD'] = ema12 - ema26
    df['MACD_signal'] = df['MACD'].ewm(span=MACD_SIGNAL, adjust=False).mean()
    df['MACD_hist'] = df['MACD'] - df['MACD_signal']
    return df

def _download(tickers, period: str) -> pd.DataFrame:
    return yf.download(
        tickers,
        period=period,
        interval="1d",
        group_by="ticker",
        auto_adjust=False,
        progress=False,
        timeout=30,
        threads=False,
    )

def _extract_ticker_frame(data: pd.DataFrame, ticker: str) -> pd.DataFrame:
    if data is None or data.empty:
        return pd.DataFrame()
    if isinstance(data.columns, pd.MultiIndex):
        if ticker in data.columns.get_level_values(0):
            return data[ticker].copy()
        if ticker in data.columns.get_level_values(-1):
            return data.xs(ticker, level=-1, axis=1).copy()
        return pd.DataFrame()
    return data.copy()

def baixar_lote_com_cache(tickers, lookback_update_days: int = 10, period_full: str = "2y"):
    """Baixa preços em lote usando cache local em Parquet."""
    cached = {}
    for ticker in tickers:
        arq = CACHE_DIR / f"{ticker.replace('.', '_')}.parquet"
        if arq.exists():
            try:
                cached[ticker] = pd.read_parquet(arq)
            except Exception:
                cached[ticker] = pd.DataFrame()
        else:
            cached[ticker] = pd.DataFrame()

    data_new = _download(tickers, period=f"{lookback_update_days}d")
    if data_new is None or data_new.empty:
        data_new = _download(tickers, period=period_full)
    if data_new is None or data_new.empty:
        raise yf_exceptions.YFRateLimitError("Too Many Requests. Rate limited.")
    if isinstance(data_new.columns, pd.MultiIndex):
        tickers_present = set(data_new.columns.get_level_values(0))
        if not tickers_present.intersection(set(tickers)):
            raise yf_exceptions.YFRateLimitError("Too Many Requests. Rate limited.")

    result = {}
    for ticker in tickers:
        df_old = cached.get(ticker, pd.DataFrame())
        df_new = _extract_ticker_frame(data_new, ticker)
        if not df_old.empty or not df_new.empty:
            df = pd.concat([df_old, df_new]).sort_index()
            df = df[~df.index.duplicated(keep="last")]
        else:
            df = pd.DataFrame()

        if df is not None and not df.empty:
            arq = CACHE_DIR / f"{ticker.replace('.', '_')}.parquet"
            try:
                df.to_parquet(arq)
            except Exception:
                pass
        result[ticker] = df
    return result

def fetch_batch(tickers, retries: int = 5, delay: int = 15):
    for attempt in range(retries):
        try:
            data_map = baixar_lote_com_cache(tickers, lookback_update_days=10, period_full="2y")
            cleaned = {}
            for ticker, data in data_map.items():
                if isinstance(data.columns, pd.MultiIndex):
                    data.columns = [c[0] for c in data.columns]
                if not data.empty:
                    data = data[['Open','High','Low','Close','Volume']].apply(pd.to_numeric, errors='coerce')
                    data = data.dropna(subset=['Open','High','Low','Close'])
                cleaned[ticker] = data.tail(BARS * 2) if not data.empty else pd.DataFrame()
            return cleaned
        except Exception as e:
            msg = str(e)
            print(f"[TENTATIVA {attempt+1}/{retries}] lote {tickers} falhou: {msg}")
            if isinstance(e, yf_exceptions.YFRateLimitError) or 'Rate limited' in msg or 'Too Many Requests' in msg:
                sleep_time = max(delay * (2 ** attempt), 120) + random.uniform(0, delay)
                print(f'⏳ Aguardando {sleep_time:.0f}s devido ao limite de taxa do Yahoo Finance...')
                time.sleep(sleep_time)
            else:
                time.sleep(delay + random.uniform(0, delay))
    raise RuntimeError(f'⚠️ Falha definitiva ao baixar lote {tickers} após {retries} tentativas.')

def _split_batches(items, size: int):
    for i in range(0, len(items), size):
        yield items[i:i + size]

def plot_ticker(ticker, df, pdf):
    # Usa os últimos BARS para ambos os painéis, garantindo mesmas dimensões.
    d = df.tail(BARS)

    apds = [
        mpf.make_addplot(d['EMA9'], color='blue', width=1.0),
        mpf.make_addplot(d['SMA21'], color='orange', width=1.0),
        mpf.make_addplot(d['SMA50'], color='green', width=1.0),
        mpf.make_addplot(d['SMA200'], color='red', width=1.0),
    ]
    fig1, _ = mpf.plot(d, type='candle', style='yahoo', addplot=apds,
                      title=f'{ticker} — Candles + MAs (últimos {BARS} pregões)',
                      volume=True, returnfig=True, figsize=(12,7), tight_layout=True)
    pdf.savefig(fig1)
    plt.close(fig1)

    fig2, ax = plt.subplots(figsize=(12,4))
    ax.plot(d.index, d['MACD'], label='MACD (12,26)')
    ax.plot(d.index, d['MACD_signal'], label='Sinal (9)')
    ax.bar(d.index, d['MACD_hist'], color='gray', alpha=0.3, label='Histograma')
    ax.legend(); ax.grid(True, linestyle='--', alpha=0.4)
    ax.set_title(f'{ticker} — MACD (12,26,9)')
    pdf.savefig(fig2)
    plt.close(fig2)

today = datetime.now().strftime('%Y-%m-%d')
default_dir = Path("/Users/chlima/Library/CloudStorage/OneDrive-Pessoal/Python/Financas/Relatorios")
default_dir.mkdir(parents=True, exist_ok=True)
pdf_path = default_dir / f'Boletim_NYSE_{today}.pdf'

with PdfPages(pdf_path) as pdf:
    for batch in _split_batches(TICKERS, BATCH_SIZE):
        try:
            batch_data = fetch_batch(batch)
        except Exception as e:
            print(f'[ERRO] lote {batch}: {e}')
            time.sleep(5)
            continue

        for tk in batch:
            try:
                df = batch_data.get(tk, pd.DataFrame())
                if df.empty:
                    print(f'[AVISO] Sem dados para {tk} — pulando.')
                    continue
                df = compute_indicators(df)
                # Garante pelo menos 60 barras após indicadores para um gráfico legível
                if len(df) < 60:
                    print(f'[AVISO] Poucos dados para {tk} — pulando.')
                    continue
                plot_ticker(tk, df, pdf)
                print(f'[OK] {tk}')
            except Exception as e:
                print(f'[ERRO] {tk}: {e}')
            time.sleep(2)

print(f'📁 PDF gerado: {pdf_path.resolve()}')
