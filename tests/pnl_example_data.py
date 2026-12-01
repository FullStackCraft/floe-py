"""Shared illustrative AAPL dataset helper for Python P&L tests."""

from __future__ import annotations

from dataclasses import dataclass

from floe import (
    MILLISECONDS_PER_DAY,
    BlackScholesParams,
    IVSurface,
    OptionType,
    PnLLeg,
    PnLMarketContext,
    PnLOptionLeg,
    PnLPosition,
    PnLStockLeg,
    black_scholes,
)

DAY = int(MILLISECONDS_PER_DAY)

_SMILES: dict[int, list[float]] = {
    7: [30.7, 29.7, 28.8, 28, 27.2, 26.6, 26, 25.5, 25, 24.6, 24.3, 24, 23.8, 23.7, 23.6, 23.5, 23.5],
    30: [30.9, 30.3, 29.6, 29.1, 28.6, 28.1, 27.7, 27.3, 27, 26.7, 26.5, 26.2, 26.1, 25.9, 25.8, 25.7, 25.7],
    540: [29.8, 29.5, 29.3, 29, 28.8, 28.6, 28.4, 28.2, 28, 27.8, 27.7, 27.5, 27.4, 27.3, 27.2, 27.1, 27],
}


@dataclass
class NamedStrategy:
    name: str
    position: PnLPosition


def example_data(as_of_timestamp: int, spot: float) -> tuple[PnLMarketContext, list[NamedStrategy]]:
    risk_free_rate = 0.04
    dividend_yield = 0.004
    step = next((s for s in (1.0, 2.5, 5.0, 10.0, 25.0) if s >= spot * 0.012), 50.0)
    # Match JS Math.round(x) for positive x: floor(x + 0.5)
    atm = float(int(spot / step + 0.5)) * step
    strikes = [atm + (i - 8) * step for i in range(17)]

    surfaces: list[IVSurface] = []
    for days, ivs in _SMILES.items():
        for put_call in ("call", "put"):
            surfaces.append(
                IVSurface(
                    put_call=put_call,  # type: ignore[arg-type]
                    expiration_date=as_of_timestamp + days * DAY,
                    strikes=list(strikes),
                    raw_ivs=list(ivs),
                    smoothed_ivs=list(ivs),
                )
            )

    market = PnLMarketContext(
        spot=spot,
        as_of_timestamp=as_of_timestamp,
        risk_free_rate=risk_free_rate,
        dividend_yield=dividend_yield,
        iv_surfaces=surfaces,
    )

    def option(option_type: OptionType, quantity: float, offset: int = 0, days: int = 7) -> PnLOptionLeg:
        strike = atm + offset * step
        iv = _SMILES[days][offset + 8] / 100.0
        entry_price = black_scholes(
            BlackScholesParams(
                spot=spot,
                strike=strike,
                option_type=option_type,
                time_to_expiry=days / 365.0,
                volatility=iv,
                risk_free_rate=risk_free_rate,
                dividend_yield=dividend_yield,
            )
        )
        return PnLOptionLeg(
            option_type=option_type,
            quantity=quantity,
            strike=strike,
            expiration_timestamp=as_of_timestamp + days * DAY,
            implied_volatility=iv,
            entry_price=entry_price,
        )

    def c(q: float, k: int = 0, d: int = 7) -> PnLOptionLeg:
        return option("call", q, k, d)

    def p(q: float, k: int = 0, d: int = 7) -> PnLOptionLeg:
        return option("put", q, k, d)

    stock = PnLStockLeg(quantity=100, entry_price=spot)

    def make(sid: str, name: str, *legs: PnLLeg) -> NamedStrategy:
        return NamedStrategy(name=name, position=PnLPosition(id=sid, symbol="AAPL", legs=list(legs)))

    strategies = [
        make("CC", "Covered call", stock, c(-1, 1)),
        make("CSP", "Cash-secured put", p(-1, -1)),
        make("LC", "Long call", c(1)),
        make("LP", "Long put", p(1)),
        make("CDS", "Call debit spread", c(1, -1), c(-1, 1)),
        make("CCS", "Call credit spread", c(-1, -1), c(1, 1)),
        make("PDS", "Put debit spread", p(1, 1), p(-1, -1)),
        make("PCS", "Put credit spread", p(-1, 1), p(1, -1)),
        make("LSTRAD", "Long straddle", c(1), p(1)),
        make("LSTRANGLE", "Long strangle", p(1, -2), c(1, 2)),
        make("LCCS", "Long call calendar", c(-1), c(1, 0, 30)),
        make("LPCS", "Long put calendar", p(-1), p(1, 0, 30)),
        make("SCCS", "Short call calendar", c(1), c(-1, 0, 30)),
        make("SPCS", "Short put calendar", p(1), p(-1, 0, 30)),
        make("LEAPS", "Call LEAPS", c(1, -4, 540)),
        make("PLEAPS", "Put LEAPS", p(1, 4, 540)),
        make("IC", "Iron condor", p(1, -4), p(-1, -2), c(-1, 2), c(1, 4)),
        make("BF", "Call butterfly", c(1, -2), c(-2), c(1, 2)),
    ]
    return market, strategies
