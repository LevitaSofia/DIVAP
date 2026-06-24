"""
DIVAP PRO v3 — lógica traduzida do Pine Script v3.

Melhorias em relação ao v2:
  • EMA de confirmação no gatilho (close > ema para compra, < para venda)
  • Volume verificado no candle do PIVÔ (não no candle de entrada)
  • Checklist do sinal inclui pilar_ema
"""
from dataclasses import dataclass
from typing import List, Optional
import pandas as pd
import numpy as np

from .indicators import rsi, ema, sma, find_pivot_lows, find_pivot_highs


@dataclass
class DIVAPSignal:
    bar_index: int
    timestamp: pd.Timestamp
    symbol:    str
    timeframe: str
    side:      str        # "COMPRA" | "VENDA"
    entrada:   float
    stop:      float
    alvo:      float
    risco:     float
    rr:        float
    pilar_d:   bool
    pilar_v:   bool       # volume no candle do pivô
    pilar_a:   bool       # fibonacci
    pilar_p:   bool       # padrão de candle
    pilar_ema: bool       # ema de confirmação
    outcome:   str = "PENDENTE"   # PENDENTE | TP | STOP — calculado após o sinal

    def to_dict(self) -> dict:
        retorno_pct = abs(self.alvo - self.entrada) / self.entrada * 100 if self.entrada else 0
        return {
            "bar_index":   self.bar_index,
            "timestamp":   str(self.timestamp),
            "symbol":      self.symbol,
            "timeframe":   self.timeframe,
            "side":        self.side,
            "entrada":     self.entrada,
            "stop":        self.stop,
            "alvo":        self.alvo,
            "risco":       self.risco,
            "rr":          self.rr,
            "retorno_pct": round(retorno_pct, 2),
            "outcome":     self.outcome,
            "pilares": {
                "D":   self.pilar_d,
                "V":   self.pilar_v,
                "A":   self.pilar_a,
                "P":   self.pilar_p,
                "EMA": self.pilar_ema,
            },
        }

    def telegram_msg(self) -> str:
        icon = "🟦" if self.side == "COMPRA" else "🟪"
        p    = self.to_dict()
        pl   = p["pilares"]
        pstr = " ".join([
            "✅D"   if pl["D"]   else "❌D",
            "✅V"   if pl["V"]   else "❌V",
            "✅A"   if pl["A"]   else "❌A",
            "✅P"   if pl["P"]   else "❌P",
            "✅EMA" if pl["EMA"] else "❌EMA",
        ])
        return (
            f"{icon} *DIVAP {self.side}*\n"
            f"`{self.symbol}` • `{self.timeframe}`\n"
            f"📅 {self.timestamp}\n\n"
            f"💰 *Entrada:* `{self.entrada:.8g}`\n"
            f"🛑 *Stop:*    `{self.stop:.8g}`\n"
            f"🎯 *Alvo:*    `{self.alvo:.8g}`\n"
            f"📊 *R:R* {self.rr:.1f}  (~{p['retorno_pct']:.2f}%)\n\n"
            f"Pilares: {pstr}"
        )


class DIVAPAnalyzer:
    def __init__(self, config: dict):
        self.cfg = config

    def _patterns(self, df: pd.DataFrame):
        """Retorna (serie_padrao_compra, serie_padrao_venda) booleanas."""
        corpo    = (df["close"] - df["open"]).abs()
        pav_sup  = df["high"] - df[["close", "open"]].max(axis=1)
        pav_inf  = df[["close", "open"]].min(axis=1) - df["low"]
        altista  = df["close"] > df["open"]
        baixista = df["close"] < df["open"]

        eng_alta = (
            altista
            & (df["close"].shift(1) < df["open"].shift(1))
            & (df["close"] >= df["open"].shift(1))
            & (df["open"]  <= df["close"].shift(1))
        )
        eng_baixa = (
            baixista
            & (df["close"].shift(1) > df["open"].shift(1))
            & (df["close"] <= df["open"].shift(1))
            & (df["open"]  >= df["close"].shift(1))
        )
        martelo     = (pav_inf > corpo * 2) & (pav_sup < corpo) & (corpo > 0)
        estrela_cad = (pav_sup > corpo * 2) & (pav_inf < corpo) & (corpo > 0)

        return (eng_alta | martelo), (eng_baixa | estrela_cad)

    def analyze(self, df: pd.DataFrame, symbol: str = "", timeframe: str = "") -> List[DIVAPSignal]:
        cfg   = self.cfg
        n     = len(df)
        left  = cfg["pivo_esquerda"]
        right = cfg["pivo_direita"]

        min_bars = max(cfg["rsi_period"], cfg["volume_period"], cfg["ema_period"]) + left + right + 5
        if n < min_bars:
            return []

        rsi_vals  = rsi(df["close"], cfg["rsi_period"])
        ema_vals  = ema(df["close"], cfg["ema_period"])
        vol_media = sma(df["volume"], cfg["volume_period"])
        vol_forte = df["volume"] > vol_media * cfg["volume_mult"]
        pad_c, pad_v = self._patterns(df)

        piv_lows  = find_pivot_lows(df,  rsi_vals, left, right)
        piv_highs = find_pivot_highs(df, rsi_vals, left, right)

        # ── Estado (var do Pine Script) ──────────────────────────────────────
        fundo_ant: Optional[dict] = None
        topo_ant:  Optional[dict] = None
        swing_high: Optional[float] = None
        swing_low:  Optional[float] = None

        s_compra    = False
        s_comp_max: Optional[float] = None
        s_comp_min: Optional[float] = None
        fib_compra  = False
        vol_compra  = False   # v3: volume no candle do pivô, guardado no setup

        s_venda     = False
        s_vend_max: Optional[float] = None
        s_vend_min: Optional[float] = None
        fib_venda   = False
        vol_venda   = False

        signals: List[DIVAPSignal] = []

        for i in range(n):
            row = df.iloc[i]

            # ── Pivô de fundo ────────────────────────────────────────────────
            if i in piv_lows:
                p        = piv_lows[i]
                piv_bar  = i - right          # posição real do pivô no df

                div_compra = (
                    fundo_ant is not None
                    and p["price"] < fundo_ant["price"]
                    and p["rsi"]   > fundo_ant["rsi"]
                )

                # v3: volume verificado no candle DO PIVÔ
                vol_no_pivo = bool(vol_forte.iloc[max(0, piv_bar)])

                fib_flag = False
                if div_compra and swing_high is not None and fundo_ant is not None:
                    amp = swing_high - fundo_ant["price"]
                    if amp > 0:
                        a100 = swing_high - amp * 1.0
                        fib_flag = p["price"] <= a100 * (1 + cfg["fib_tol"])

                if div_compra:
                    s_compra   = True
                    s_venda    = False
                    s_comp_max = p["high"]
                    s_comp_min = p["low"]
                    fib_compra = fib_flag
                    vol_compra = vol_no_pivo   # guarda volume do pivô

                fundo_ant = p
                swing_low = p["price"]

            # ── Pivô de topo ─────────────────────────────────────────────────
            if i in piv_highs:
                p       = piv_highs[i]
                piv_bar = i - right

                div_venda = (
                    topo_ant is not None
                    and p["price"] > topo_ant["price"]
                    and p["rsi"]   < topo_ant["rsi"]
                )

                vol_no_pivo = bool(vol_forte.iloc[max(0, piv_bar)])

                fib_flag = False
                if div_venda and swing_low is not None and topo_ant is not None:
                    amp = topo_ant["price"] - swing_low
                    if amp > 0:
                        a100 = swing_low + amp * 1.0
                        fib_flag = p["price"] >= a100 * (1 - cfg["fib_tol"])

                if div_venda:
                    s_venda    = True
                    s_compra   = False
                    s_vend_max = p["high"]
                    s_vend_min = p["low"]
                    fib_venda  = fib_flag
                    vol_venda  = vol_no_pivo

                topo_ant   = p
                swing_high = p["price"]

            # ── Gatilhos ─────────────────────────────────────────────────────
            if cfg["exigir_padrao"]:
                gt_c = bool(pad_c.iloc[i])
                gt_v = bool(pad_v.iloc[i])
            else:
                gt_c = s_compra and s_comp_max is not None and float(row["close"]) > s_comp_max
                gt_v = s_venda  and s_vend_min is not None and float(row["close"]) < s_vend_min

            # v3: EMA confirmação
            ema_cur  = float(ema_vals.iloc[i])
            close_cur = float(row["close"])
            ema_ok_c = not cfg.get("exigir_ema", True) or close_cur > ema_cur
            ema_ok_v = not cfg.get("exigir_ema", True) or close_cur < ema_cur

            # ── Sinais finais ─────────────────────────────────────────────────
            sinal_c = (
                s_compra and gt_c and ema_ok_c
                and (not cfg["exigir_volume"] or vol_compra)
                and (not cfg["exigir_fib"]    or fib_compra)
            )
            sinal_v = (
                s_venda and gt_v and ema_ok_v
                and (not cfg["exigir_volume"] or vol_venda)
                and (not cfg["exigir_fib"]    or fib_venda)
            )

            # ── Invalidação ───────────────────────────────────────────────────
            inv_c = s_compra and s_comp_min is not None and float(row["low"])  < s_comp_min
            inv_v = s_venda  and s_vend_max is not None and float(row["high"]) > s_vend_max

            # ── Consumir sinal de compra ──────────────────────────────────────
            if sinal_c:
                entrada = close_cur
                stop    = s_comp_min * (1 - cfg["buffer_stop_pct"])  # type: ignore
                risco   = entrada - stop
                alvo    = entrada + risco * cfg["rr"]
                signals.append(DIVAPSignal(
                    bar_index=i, timestamp=df.index[i],
                    symbol=symbol, timeframe=timeframe, side="COMPRA",
                    entrada=round(entrada, 8), stop=round(stop, 8),
                    alvo=round(alvo, 8),       risco=round(risco, 8),
                    rr=cfg["rr"],
                    pilar_d=True,
                    pilar_v=vol_compra,
                    pilar_a=fib_compra,
                    pilar_p=bool(pad_c.iloc[i]),
                    pilar_ema=ema_ok_c,
                ))
                s_compra = False

            # ── Consumir sinal de venda ───────────────────────────────────────
            if sinal_v:
                entrada = close_cur
                stop    = s_vend_max * (1 + cfg["buffer_stop_pct"])  # type: ignore
                risco   = stop - entrada
                alvo    = entrada - risco * cfg["rr"]
                signals.append(DIVAPSignal(
                    bar_index=i, timestamp=df.index[i],
                    symbol=symbol, timeframe=timeframe, side="VENDA",
                    entrada=round(entrada, 8), stop=round(stop, 8),
                    alvo=round(alvo, 8),       risco=round(risco, 8),
                    rr=cfg["rr"],
                    pilar_d=True,
                    pilar_v=vol_venda,
                    pilar_a=fib_venda,
                    pilar_p=bool(pad_v.iloc[i]),
                    pilar_ema=ema_ok_v,
                ))
                s_venda = False

            # ── Aplicar invalidação ───────────────────────────────────────────
            if inv_c:
                s_compra = False
            if inv_v:
                s_venda = False

        # ── Calcular outcome para cada sinal (barras posteriores ao gatilho) ──
        for sig in signals:
            j = sig.bar_index + 1
            while j < n:
                hi = float(df.iloc[j]["high"])
                lo = float(df.iloc[j]["low"])
                if sig.side == "COMPRA":
                    if lo <= sig.stop:
                        sig.outcome = "STOP"; break
                    if hi >= sig.alvo:
                        sig.outcome = "TP";   break
                else:
                    if hi >= sig.stop:
                        sig.outcome = "STOP"; break
                    if lo <= sig.alvo:
                        sig.outcome = "TP";   break
                j += 1
            # se não fechou, permanece PENDENTE

        return signals
