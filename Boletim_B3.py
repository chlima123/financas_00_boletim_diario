# %% [markdown]
# # 📊 Setups Diários — Candles + Médias Móveis + MACD (últimos 120 pregões)
# 
# ### 🧱 Versão 5 — Corrige `x and y must have same first dimension`
# 
# Ajustes:
# - Slices consistentes (`.tail(BARS)`) **também** no painel do MACD (linhas e histograma) para evitar o erro de dimensões 120×240.
# - Mantidos: backoff exponencial contra `Too Many Requests`, conversão numérica e correção de `MultiIndex` do `yfinance`.
# 

# %%
# pip install --upgrade pip
# pip install yfinance mplfinance pandas matplotlib
print('Dependências instaladas (caso já estivessem, ignore mensagens de aviso).')

# %%
from datetime import datetime
from pathlib import Path
import time
import warnings
import pandas as pd
import yfinance as yf
import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
import mplfinance as mpf

warnings.filterwarnings('ignore')

TICKERS = ["ABEV3.SA", "BRAP4.SA", "GGBR4.SA", "GOLD11.SA", "INBR32.SA", "ITSA4.SA", "PETR4.SA", "VALE3.SA", "VULC3.SA", "RENT3.SA", "BPAC11.SA", "PRIO3.SA", "CURY3.SA", "BOVA11.SA", "WEGE3.SA", "KEPL3.SA", "QBTC11.SA", "CDII11.SA"]
BARS = 120
MACD_FAST, MACD_SLOW, MACD_SIGNAL = 12, 26, 9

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

def fetch_data(ticker: str, retries: int = 5, delay: int = 5):
    for attempt in range(retries):
        try:
            data = yf.download(ticker, period='2y', interval='1d', auto_adjust=False, progress=False, timeout=30)
            if isinstance(data.columns, pd.MultiIndex):
                data.columns = [c[0] for c in data.columns]
            data = data[['Open','High','Low','Close','Volume']].apply(pd.to_numeric, errors='coerce')
            data = data.dropna(subset=['Open','High','Low','Close'])
            if len(data) == 0:
                raise ValueError('Sem dados válidos retornados.')
            return data.tail(BARS * 2)
        except Exception as e:
            msg = str(e)
            print(f"[TENTATIVA {attempt+1}/{retries}] {ticker} falhou: {msg}")
            if 'Rate limited' in msg or 'Too Many Requests' in msg:
                sleep_time = delay * (2 ** attempt)
                print(f'⏳ Aguardando {sleep_time}s devido ao limite de taxa do Yahoo Finance...')
                time.sleep(sleep_time)
            else:
                time.sleep(delay)
    raise RuntimeError(f'⚠️ Falha definitiva ao baixar {ticker} após {retries} tentativas.')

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
pdf_path = Path(f'Setups_Diarios_B3_{today}.pdf')

with PdfPages(pdf_path) as pdf:
    for i, tk in enumerate(TICKERS):
        try:
            df = fetch_data(tk)
            df = compute_indicators(df)
            # Garante pelo menos 60 barras após indicadores para um gráfico legível
            if len(df) < 60:
                print(f'[AVISO] Poucos dados para {tk} — pulando.')
                continue
            plot_ticker(tk, df, pdf)
            print(f'[OK] {tk}')
        except Exception as e:
            print(f'[ERRO] {tk}: {e}')
        time.sleep(3)

print(f'📁 PDF gerado: {pdf_path.resolve()}')


