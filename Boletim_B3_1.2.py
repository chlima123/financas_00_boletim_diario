#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Boletim_B3.py

Gera um PDF com gráficos (candles + médias móveis + MACD) para uma lista de tickers.

Destaques desta versão:
- Download de preços com cache local (Parquet) para reduzir chamadas ao Yahoo Finance e evitar rate limit.
- Backoff exponencial para tentativas quando ocorrerem falhas temporárias.
- Execução headless (matplotlib backend padrão funciona sem UI; para cron/launchd é recomendado definir MPLBACKEND=Agg).

Dependências:
    pip install yfinance mplfinance pandas matplotlib pyarrow

Uso:
    python Boletim_B3.py --tickers ativos.txt --saida boletim_b3.pdf
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
import argparse
import random
import time
import warnings
import pandas as pd
import yfinance as yf
from yfinance import exceptions as yf_exceptions
import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
import mplfinance as mpf

warnings.filterwarnings("ignore", category=UserWarning)

# -------------------------
# Cache de preços (Parquet)
# -------------------------
CACHE_DIR = Path("cache_prices")
CACHE_DIR.mkdir(exist_ok=True)


def baixar_com_cache(ticker: str, lookback_update_days: int = 10, period_full: str = "2y") -> pd.DataFrame:
    """Baixa preços usando cache local em Parquet.

    - Se existir cache: atualiza apenas um pedaço recente (lookback_update_days) e mescla.
    - Se não existir cache: baixa um período maior (period_full) e salva.
    """
    arq = CACHE_DIR / f"{ticker.replace('.', '_')}.parquet"

    def _download(period: str) -> pd.DataFrame:
        return yf.download(
            ticker,
            period=period,
            interval="1d",
            auto_adjust=True,
            progress=False,
            threads=False,
        )

    if arq.exists():
        try:
            df_old = pd.read_parquet(arq)
        except Exception:
            # Cache corrompido ou ausência de engine -> refaz do zero
            df_old = pd.DataFrame()

        try:
            df_new = _download(f"{lookback_update_days}d")
        except yf_exceptions.YFRateLimitError:
            # Se estiver rate-limited, usa o cache atual como fallback
            return df_old if not df_old.empty else pd.DataFrame()
        except Exception:
            return df_old if not df_old.empty else pd.DataFrame()

        df = pd.concat([df_old, df_new]).sort_index()
        df = df[~df.index.duplicated(keep="last")]
    else:
        try:
            df = _download(period_full)
        except yf_exceptions.YFRateLimitError:
            return pd.DataFrame()
        except Exception:
            return pd.DataFrame()

    if df is not None and not df.empty:
        try:
            df.to_parquet(arq)
        except Exception:
            # Se não houver engine parquet (pyarrow/fastparquet), segue sem cache persistente
            pass

    return df


# -------------------------
# Parâmetros do relatório
# -------------------------
BARS = 120  # últimos pregões no gráfico
SMA_FAST = 9
SMA_SLOW = 21
EMA_FAST = 12
EMA_SLOW = 26
MACD_SIGNAL = 9


@dataclass(frozen=True)
class PlotStyle:
    title_fontsize: int = 12
    dpi: int = 140


STYLE = PlotStyle()


def ler_tickers(arquivo: Path) -> list[str]:
    """Lê tickers de um arquivo txt (um por linha). Ignora vazios e comentários (#)."""
    if not arquivo.is_absolute():
        candidato = Path(__file__).resolve().parent / arquivo
        if candidato.exists():
            arquivo = candidato
    if not arquivo.exists():
        raise FileNotFoundError(f"Arquivo de tickers não encontrado: {arquivo}")
    tickers: list[str] = []
    for line in arquivo.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        tickers.append(s)
    return tickers


def compute_indicators(df: pd.DataFrame) -> pd.DataFrame:
    """Calcula SMA, EMA e MACD a partir de Close."""
    out = df.copy()

    # Garantia de colunas mínimas
    for col in ("Open", "High", "Low", "Close", "Volume"):
        if col not in out.columns:
            raise ValueError(f"Coluna ausente no DataFrame: {col}")

    close = out["Close"]
    out[f"SMA_{SMA_FAST}"] = close.rolling(SMA_FAST).mean()
    out[f"SMA_{SMA_SLOW}"] = close.rolling(SMA_SLOW).mean()

    ema_fast = close.ewm(span=EMA_FAST, adjust=False).mean()
    ema_slow = close.ewm(span=EMA_SLOW, adjust=False).mean()
    out["MACD"] = ema_fast - ema_slow
    out["MACD_signal"] = out["MACD"].ewm(span=MACD_SIGNAL, adjust=False).mean()
    out["MACD_hist"] = out["MACD"] - out["MACD_signal"]

    return out


def fetch_data(ticker: str, retries: int = 5, delay: int = 5) -> pd.DataFrame:
    """Obtém dados diários com cache + backoff exponencial."""
    last_err: Exception | None = None

    for attempt in range(1, retries + 1):
        try:
            data = baixar_com_cache(ticker, lookback_update_days=10, period_full="2y")

            # yfinance pode retornar MultiIndex em alguns cenários (ex.: ações/BDRs)
            if isinstance(data.columns, pd.MultiIndex):
                data.columns = [c[0] for c in data.columns]

            # Normaliza e filtra colunas essenciais (auto_adjust=True já ajusta OHLC)
            keep = [c for c in ["Open", "High", "Low", "Close", "Volume"] if c in data.columns]
            data = data[keep].apply(pd.to_numeric, errors="coerce")
            data = data.dropna(subset=[c for c in ["Open", "High", "Low", "Close"] if c in data.columns])

            if data.empty:
                raise ValueError("Sem dados válidos retornados.")

            # Padroniza índice datetime e ordena
            if not isinstance(data.index, pd.DatetimeIndex):
                data.index = pd.to_datetime(data.index)
            data = data.sort_index()

            return data

        except Exception as e:
            last_err = e
            # Backoff exponencial simples
            wait = delay * (2 ** (attempt - 1))
            if isinstance(e, yf_exceptions.YFRateLimitError):
                wait = max(wait, 60)
            jitter = random.uniform(0, min(5.0, wait * 0.1))
            print(f"[TENTATIVA {attempt}/{retries}] {ticker} falhou: {e}")
            if attempt < retries:
                time.sleep(wait + jitter)

    raise RuntimeError(f"Falha ao obter dados de {ticker} após {retries} tentativas: {last_err}")


def plot_ticker(ticker: str, df: pd.DataFrame, pdf: PdfPages) -> None:
    """Plota candle + SMAs e MACD no PDF."""
    d = df.tail(BARS).copy()

    # Painel 1: Candle + médias
    apds = [
        mpf.make_addplot(d[f"SMA_{SMA_FAST}"], panel=0),
        mpf.make_addplot(d[f"SMA_{SMA_SLOW}"], panel=0),
    ]

    # Painel 2: MACD (linhas + hist)
    apds += [
        mpf.make_addplot(d["MACD"], panel=1),
        mpf.make_addplot(d["MACD_signal"], panel=1),
        mpf.make_addplot(d["MACD_hist"], panel=1, type="bar"),
    ]

    title = f"{ticker} — {datetime.now().strftime('%d/%m/%Y %H:%M')}"

    fig, _ = mpf.plot(
        d,
        type="candle",
        style="yahoo",
        addplot=apds,
        volume=True,
        panel_ratios=(3, 1),
        title=title,
        figsize=(11, 7),
        returnfig=True,
        warn_too_much_data=999999,
    )

    # Ajustes finos
    fig.suptitle(title, fontsize=STYLE.title_fontsize)
    fig.tight_layout()
    pdf.savefig(fig, dpi=STYLE.dpi)
    plt.close(fig)


def build_argparser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Gera boletim B3 em PDF com candles + MM + MACD.")
    p.add_argument("--tickers", default="ativos.txt", help="Arquivo .txt com tickers (um por linha)")
    p.add_argument("--saida", default=None, help="Arquivo PDF de saída (default: boletim_b3_YYYYMMDD.pdf)")
    p.add_argument("--sleep", type=float, default=10.0, help="Pausa (s) entre tickers")
    return p


def main() -> None:
    args = build_argparser().parse_args()

    tickers_file = Path(args.tickers)
    tickers = ler_tickers(tickers_file)

    base_dir = Path(__file__).resolve().parents[1]
    default_dir = base_dir / "Relatorios"
    default_dir.mkdir(parents=True, exist_ok=True)
    out_name = args.saida or f"boletim_b3_{datetime.now().strftime('%Y%m%d')}.pdf"
    pdf_path = Path(out_name) if args.saida else default_dir / out_name

    print(f"Tickers: {len(tickers)} | Saída: {pdf_path.resolve()}")
    print(f"Cache: {CACHE_DIR.resolve()}")
    print("Iniciando...")

    with PdfPages(pdf_path) as pdf:
        for tk in tickers:
            try:
                df = fetch_data(tk)
                df = compute_indicators(df)

                # Garante pelo menos 60 barras após indicadores para um gráfico legível
                if len(df.dropna()) < 60:
                    print(f"[AVISO] Poucos dados para {tk} — pulando.")
                    continue

                plot_ticker(tk, df, pdf)
                print(f"[OK] {tk}")

            except Exception as e:
                print(f"[ERRO] {tk}: {e}")

            time.sleep(args.sleep + random.uniform(0, 2.0))

    print(f"📁 PDF gerado: {pdf_path.resolve()}")


if __name__ == "__main__":
    main()
