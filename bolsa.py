import os
import requests
import pandas as pd
import yfinance as yf
from dotenv import load_dotenv

load_dotenv()

SALDO = 273.00

ACOES = [
    "PETR4.SA",
    "VALE3.SA",
    "ITUB4.SA",
    "BBDC4.SA",
    "BBAS3.SA",
    "WEGE3.SA",
    "ABEV3.SA",
    "PRIO3.SA",
    "RENT3.SA",
    "MGLU3.SA",
    "BOVA11.SA",
    "IVVB11.SA",
]

TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")


def calcular_rsi(fechamento, periodo=14):
    delta = fechamento.diff()

    ganho = delta.where(delta > 0, 0)
    perda = -delta.where(delta < 0, 0)

    media_ganho = ganho.ewm(alpha=1 / periodo, adjust=False).mean()
    media_perda = perda.ewm(alpha=1 / periodo, adjust=False).mean()

    rs = media_ganho / media_perda
    rsi = 100 - (100 / (1 + rs))

    return rsi


def analisar_acao(ticker):
    try:
        df = yf.download(
            ticker,
            period="6mo",
            interval="1d",
            auto_adjust=True,
            progress=False
        )

        if df.empty or len(df) < 60:
            return None

        df["EMA20"] = df["Close"].ewm(span=20, adjust=False).mean()
        df["EMA50"] = df["Close"].ewm(span=50, adjust=False).mean()
        df["RSI"] = calcular_rsi(df["Close"])
        df["VOL_MEDIA"] = df["Volume"].rolling(20).mean()

        ultimo = df.iloc[-1]
        anterior = df.iloc[-2]

        preco = float(ultimo["Close"])
        ema20 = float(ultimo["EMA20"])
        ema50 = float(ultimo["EMA50"])
        rsi = float(ultimo["RSI"])
        volume = float(ultimo["Volume"])
        volume_medio = float(ultimo["VOL_MEDIA"])

        variacao = ((preco / float(anterior["Close"])) - 1) * 100

        score = 0

        if preco > ema20:
            score += 1
        else:
            score -= 1

        if ema20 > ema50:
            score += 2
        else:
            score -= 2

        if rsi > 55:
            score += 1
        elif rsi < 45:
            score -= 1

        if volume > volume_medio:
            score += 1

        if score >= 3:
            tendencia = "ALTA"
        elif score <= -3:
            tendencia = "BAIXA"
        else:
            tendencia = "LATERAL"

        quantidade_cabe = int(SALDO // preco)

        return {
            "Ativo": ticker.replace(".SA", ""),
            "Preço": round(preco, 2),
            "Cabe no saldo": quantidade_cabe,
            "Variação %": round(variacao, 2),
            "RSI": round(rsi, 2),
            "EMA20": round(ema20, 2),
            "EMA50": round(ema50, 2),
            "Volume Forte": "SIM" if volume > volume_medio else "NÃO",
            "Tendência": tendencia,
            "Score": score,
        }

    except Exception as erro:
        print(f"Erro ao analisar {ticker}: {erro}")
        return None


def enviar_telegram(mensagem):
    if not TELEGRAM_TOKEN or not TELEGRAM_CHAT_ID:
        return

    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"

    requests.post(url, json={
        "chat_id": TELEGRAM_CHAT_ID,
        "text": mensagem
    }, timeout=10)


def montar_mensagem_telegram(df):
    altas = df[df["Tendência"] == "ALTA"].head(5)
    baixas = df[df["Tendência"] == "BAIXA"].head(5)

    mensagem = "📊 SCANNER DE AÇÕES B3\n\n"

    mensagem += "🟢 Tendência de ALTA:\n"
    if altas.empty:
        mensagem += "Nenhuma ação em alta clara.\n"
    else:
        for _, linha in altas.iterrows():
            mensagem += (
                f"{linha['Ativo']} | R$ {linha['Preço']} | "
                f"RSI {linha['RSI']} | Cabe: {linha['Cabe no saldo']} un.\n"
            )

    mensagem += "\n🔴 Tendência de BAIXA:\n"
    if baixas.empty:
        mensagem += "Nenhuma ação em baixa clara.\n"
    else:
        for _, linha in baixas.iterrows():
            mensagem += (
                f"{linha['Ativo']} | R$ {linha['Preço']} | "
                f"RSI {linha['RSI']}\n"
            )

    mensagem += "\n⚠️ Isso é filtro de tendência, não recomendação de compra."

    return mensagem


def main():
    resultados = []

    print("Analisando ações...\n")

    for acao in ACOES:
        resultado = analisar_acao(acao)
        if resultado:
            resultados.append(resultado)

    if not resultados:
        print("Nenhum resultado encontrado.")
        return

    df = pd.DataFrame(resultados)

    df = df.sort_values(by=["Score", "Variação %"], ascending=False)

    print(df.to_string(index=False))

    df.to_csv("resultado_scanner_acoes.csv", index=False, encoding="utf-8-sig")

    mensagem = montar_mensagem_telegram(df)
    enviar_telegram(mensagem)

    print("\nArquivo salvo: resultado_scanner_acoes.csv")
    print("Análise finalizada.")


if __name__ == "__main__":
    main()