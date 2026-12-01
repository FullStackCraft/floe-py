"""Black-Scholes-Merton option pricing, complete Greeks, and IV inversion."""

from __future__ import annotations

import math

from floe.statistics import cumulative_normal_distribution, normal_pdf
from floe.types import (
    DAYS_PER_YEAR,
    MILLISECONDS_PER_YEAR,
    BlackScholesParams,
    Greeks,
    OptionType,
)


def _round(value: float, decimals: int) -> float:
    factor = 10**decimals
    return round(value * factor) / factor


def _zero_greeks() -> Greeks:
    return Greeks()


def _is_real_number(x: object) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _nonnegative_finite(x: object) -> bool:
    return _is_real_number(x) and math.isfinite(x) and x >= 0.0  # type: ignore[arg-type]


def intrinsic_value(spot: float, strike: float, option_type: OptionType) -> float:
    """Payoff of one option at expiration, per unit of the underlying."""
    return max(0.0, spot - strike if option_type == "call" else strike - spot)


def _normal_cdf(x: float) -> float:
    """West's rational normal-tail approximation at full double precision."""
    z = abs(x)
    if z > 38.0:
        return 1.0 if x > 0.0 else 0.0
    if z < 7.0710678118654755:
        numerator = (
            (((((0.0352624965998911 * z + 0.700383064443688) * z + 6.37396220353165) * z + 33.912866078383) * z +
              112.079291497871) * z +
             221.213596169931) * z +
            220.206867912376
        )
        denominator = (
            ((((((0.0883883476483184 * z + 1.75566716318264) * z + 16.064177579207) * z + 86.7807322029461) * z +
               296.564248779674) * z +
              637.333633378831) * z +
             793.826512519948) * z +
            440.413735824752
        )
        tail = (math.exp((-z * z) / 2.0) * numerator) / denominator
    else:
        tail = (
            math.exp((-z * z) / 2.0)
            / math.sqrt(2.0 * math.pi)
            / (z + 1.0 / (z + 2.0 / (z + 3.0 / (z + 4.0 / (z + 0.65)))))
        )
    return 1.0 - tail if x > 0.0 else tail


def discounted_price(s: float, k: float, deviation: float, option_type: OptionType) -> float:
    """Internal fast path for dividend-discounted spot `s`, rate-discounted strike `k`, and `sigma * sqrt(T)`."""
    if not math.isfinite(s) or not math.isfinite(k):
        raise ValueError("Discounted price overflow")
    if deviation == 0.0 or s == 0.0 or k == 0.0:
        return intrinsic_value(s, k, option_type)
    half = deviation / 2.0
    center = math.log(s / k) / deviation
    sign = 1.0 if option_type == "call" else -1.0
    return max(
        intrinsic_value(s, k, option_type),
        sign * (s * _normal_cdf(sign * (center + half)) - k * _normal_cdf(sign * (center - half))),
    )


def black_scholes(params: BlackScholesParams) -> float:
    """European Black-Scholes-Merton premium per unit of the underlying at full double precision.

    Computes the price only, without Greeks or rounding. At zero time to expiration it returns
    the intrinsic value. At zero volatility it returns the discounted deterministic payoff
    ``max(0, ±(S·exp(-qT) - K·exp(-rT)))``. Raises ``ValueError`` on invalid or non-finite inputs.
    """
    spot = params.spot
    strike = params.strike
    t = params.time_to_expiry
    vol = params.volatility
    r = params.risk_free_rate
    q = params.dividend_yield
    opt_type = params.option_type

    if (
        not _nonnegative_finite(spot)
        or not (_is_real_number(strike) and math.isfinite(strike) and strike > 0.0)
        or not _nonnegative_finite(t)
        or not _nonnegative_finite(vol)
        or not (_is_real_number(r) and math.isfinite(r))
        or not (_is_real_number(q) and math.isfinite(q))
        or opt_type not in ("call", "put")
    ):
        raise ValueError("Invalid Black-Scholes parameters")

    spot_f = float(spot)
    strike_f = float(strike)
    t_f = float(t)
    if t_f == 0.0:
        return intrinsic_value(spot_f, strike_f, opt_type)
    try:
        s_disc = spot_f * math.exp(-float(q) * t_f)
        k_disc = strike_f * math.exp(-float(r) * t_f)
    except OverflowError as exc:
        raise ValueError("Discounted price overflow") from exc
    return discounted_price(s_disc, k_disc, float(vol) * math.sqrt(t_f), opt_type)


def calculate_greeks(params: BlackScholesParams) -> Greeks:
    """Compute the complete set of option Greeks using Black-Scholes-Merton.

    Includes all first, second, and third-order Greeks:
    price, delta, gamma, theta, vega, rho, charm, vanna, volga,
    speed, zomma, color, ultima.
    """
    S = params.spot
    K = params.strike
    t = params.time_to_expiry
    vol = params.volatility
    r = params.risk_free_rate
    q = params.dividend_yield

    if t < 0:
        return _zero_greeks()
    if vol <= 0 or S <= 0 or t <= 0:
        return _zero_greeks()

    sqrt_t = math.sqrt(t)
    d1 = (math.log(S / K) + (r - q + vol * vol / 2) * t) / (vol * sqrt_t)
    d2 = d1 - vol * sqrt_t

    nd1 = normal_pdf(d1)
    Nd1 = cumulative_normal_distribution(d1)
    Nd2 = cumulative_normal_distribution(d2)
    eqt = math.exp(-q * t)
    ert = math.exp(-r * t)

    if params.option_type == "call":
        return _calculate_call_greeks(S, K, r, q, t, vol, d1, d2, nd1, Nd1, Nd2, eqt, ert)
    return _calculate_put_greeks(S, K, r, q, t, vol, d1, d2, nd1, Nd1, Nd2, eqt, ert)


def _calculate_call_greeks(
    S: float, K: float, r: float, q: float, t: float, vol: float,
    d1: float, d2: float, nd1: float, Nd1: float, Nd2: float,
    eqt: float, ert: float,
) -> Greeks:
    sqrt_t = math.sqrt(t)

    price = S * eqt * Nd1 - K * ert * Nd2

    delta = eqt * Nd1
    gamma = (eqt * nd1) / (S * vol * sqrt_t)
    theta = -(S * vol * eqt * nd1) / (2 * sqrt_t) - r * K * ert * Nd2 + q * S * eqt * Nd1
    vega = S * eqt * sqrt_t * nd1
    rho = K * t * ert * Nd2

    vanna = -eqt * nd1 * (d2 / vol)
    charm = -q * eqt * Nd1 - (eqt * nd1 * (2 * (r - q) * t - d2 * vol * sqrt_t)) / (2 * t * vol * sqrt_t)
    volga = vega * ((d1 * d2) / (S * vol))
    speed = nd1 / (S * vol)
    zomma = (nd1 * d1) / (S * vol * vol)

    color = -(d1 * d2 * nd1) / (vol * vol)
    ultima = (d1 * d2 * d2 * nd1) / (vol * vol * vol)

    return Greeks(
        price=_round(price, 2),
        delta=_round(delta, 5),
        gamma=_round(gamma, 5),
        theta=_round(theta / DAYS_PER_YEAR, 5),
        vega=_round(vega * 0.01, 5),
        rho=_round(rho * 0.01, 5),
        charm=_round(charm / DAYS_PER_YEAR, 5),
        vanna=_round(vanna, 5),
        volga=_round(volga, 5),
        speed=_round(speed, 5),
        zomma=_round(zomma, 5),
        color=_round(color, 5),
        ultima=_round(ultima, 5),
    )


def _calculate_put_greeks(
    S: float, K: float, r: float, q: float, t: float, vol: float,
    d1: float, d2: float, nd1: float, Nd1: float, Nd2: float,
    eqt: float, ert: float,
) -> Greeks:
    sqrt_t = math.sqrt(t)

    NmD1 = cumulative_normal_distribution(-d1)
    NmD2 = cumulative_normal_distribution(-d2)

    price = K * ert * NmD2 - S * eqt * NmD1

    delta = -eqt * NmD1
    gamma = (eqt * nd1) / (S * vol * sqrt_t)
    theta = -(S * vol * eqt * nd1) / (2 * sqrt_t) + r * K * ert * NmD2 - q * S * eqt * NmD1
    vega = S * eqt * sqrt_t * nd1
    rho = -K * t * ert * NmD2

    vanna = -eqt * nd1 * (d2 / vol)
    charm = -q * eqt * NmD1 - (eqt * nd1 * (2 * (r - q) * t - d2 * vol * sqrt_t)) / (2 * t * vol * sqrt_t)
    volga = vega * ((d1 * d2) / (S * vol))
    speed = (nd1 * d1 * d1) / vol
    zomma = ((1 + d1 * d2) * nd1) / (vol * vol * sqrt_t)

    color = ((1 - d1 * d2) * nd1) / S
    ultima = (t * S * nd1 * d1 * d1) / vol

    return Greeks(
        price=_round(price, 2),
        delta=_round(delta, 5),
        gamma=_round(gamma, 5),
        theta=_round(theta / DAYS_PER_YEAR, 5),
        vega=_round(vega * 0.01, 5),
        rho=_round(rho * 0.01, 5),
        charm=_round(charm / DAYS_PER_YEAR, 5),
        vanna=_round(vanna, 5),
        volga=_round(volga, 5),
        speed=_round(speed, 5),
        zomma=_round(zomma, 5),
        color=_round(color, 5),
        ultima=_round(ultima, 5),
    )


def calculate_implied_volatility(
    price: float,
    spot: float,
    strike: float,
    risk_free_rate: float,
    dividend_yield: float,
    time_to_expiry: float,
    option_type: str,
) -> float:
    """Recover implied volatility from an observed option price using bisection.

    Returns IV as a percentage (e.g. 20.0 for 20%).
    """
    if (
        not math.isfinite(price)
        or not math.isfinite(spot)
        or not math.isfinite(strike)
        or not math.isfinite(risk_free_rate)
        or not math.isfinite(dividend_yield)
        or not math.isfinite(time_to_expiry)
        or option_type not in ("call", "put")
    ):
        return 0.0
    if price <= 0 or spot <= 0 or strike <= 0 or time_to_expiry <= 0:
        return 0.0

    eqt = math.exp(-dividend_yield * time_to_expiry)
    ert = math.exp(-risk_free_rate * time_to_expiry)

    if option_type == "call":
        intrinsic = max(0.0, spot * eqt - strike * ert)
    else:
        intrinsic = max(0.0, strike * ert - spot * eqt)

    extrinsic = price - intrinsic
    if extrinsic <= 0.01:
        return 1.0

    low = 0.0001
    high = 5.0
    mid = 0.0

    for _ in range(100):
        mid = 0.5 * (low + high)

        model_price = black_scholes(BlackScholesParams(
            spot=spot,
            strike=strike,
            time_to_expiry=time_to_expiry,
            volatility=mid,
            risk_free_rate=risk_free_rate,
            dividend_yield=dividend_yield,
            option_type=option_type,  # type: ignore[arg-type]
        ))

        diff = model_price - price
        if abs(diff) < 1e-6:
            return mid * 100.0

        if diff > 0:
            high = mid
        else:
            low = mid

    return 0.5 * (low + high) * 100.0


def get_time_to_expiration_in_years(expiration_timestamp: int, now: int) -> float:
    """Convert an expiration timestamp (ms) to years from a reference time."""
    ms = float(expiration_timestamp - now)
    return ms / MILLISECONDS_PER_YEAR
