"""Data structures and type definitions for the FLOE profit and loss engine."""

from __future__ import annotations

from array import array
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Literal

from floe.types import IVSurface, OptionType

PnLFloat64Array = array
PnLVolatilityModelKind = Literal["constant", "stickyStrike", "stickyMoneyness", "coupled", "dynamic", "custom"]
PnLBoundKind = Literal["finite", "unlimited", "unavailable"]
PnLBreakEvenMethod = Literal["analytic", "numerical"]
PnLHorizon = Literal["stock", "expiration", "frontExpiration"]
PnLScenarioDimension = Literal["spot", "time", "volatilityShift"]
PnLBatchErrorMode = Literal["throw", "collect"]


@dataclass(frozen=True)
class PnLOptionLeg:
    """An option leg in a P&L position."""

    option_type: OptionType
    strike: float
    expiration_timestamp: int
    quantity: float
    entry_price: float
    implied_volatility: float | None = None
    multiplier: float | None = None
    id: str | None = None
    type: Literal["option"] = "option"


@dataclass(frozen=True)
class PnLStockLeg:
    """An underlying share leg in a P&L position."""

    quantity: float
    entry_price: float
    id: str | None = None
    type: Literal["stock"] = "stock"


PnLLeg = PnLOptionLeg | PnLStockLeg


@dataclass
class PnLPosition:
    """A single-underlying stock and/or option strategy."""

    legs: Sequence[PnLLeg]
    id: str | None = None
    symbol: str | None = None
    fees: float | None = None


@dataclass
class PnLMarketContext:
    """Reference market conditions for valuing a P&L position."""

    spot: float
    as_of_timestamp: int
    risk_free_rate: float
    dividend_yield: float = 0.0
    iv_surfaces: Sequence[IVSurface] = field(default_factory=list)


@dataclass(frozen=True)
class PnLVolatilityModel:
    """Built-in implied-volatility scenario model configuration."""

    kind: PnLVolatilityModelKind = "constant"
    beta_return: float | None = None
    beta_abs_return: float | None = None
    skew: float | None = None
    curvature: float | None = None
    annual_drift: float | None = None


@dataclass(frozen=True)
class PnLVolatilityContext:
    """Context passed to a custom implied-volatility resolver."""

    leg: PnLOptionLeg
    reference_spot: float
    scenario_spot: float
    reference_timestamp: int
    evaluation_timestamp: int
    time_to_expiry: float
    elapsed_time: float
    base_iv: float | None = None


PnLVolatilityResolver = Callable[[PnLVolatilityContext], float]


@dataclass
class PnLScenario:
    """Hypothetical spot, evaluation timestamp, and volatility stress."""

    spot: float | None = None
    evaluation_timestamp: int | float | None = None
    volatility_shift: float | None = None
    volatility_model: PnLVolatilityModel | None = None
    volatility_resolver: PnLVolatilityResolver | None = None


@dataclass
class PnLOutputOptions:
    """Optional detail flags for P&L evaluation."""

    include_expiration_curve: bool | None = None
    include_leg_breakdown: bool | None = None
    include_greeks: bool | None = None
    include_break_evens: bool | None = None
    include_statistics: bool | None = None


@dataclass
class PnLPointOptions(PnLScenario, PnLOutputOptions):
    """Combined scenario and output detail options for single-spot evaluation."""


@dataclass(frozen=True)
class PnLPriceRange:
    """Uniform spot grid specification [min, max] with `points` samples."""

    min: float
    max: float
    points: int


@dataclass(frozen=True)
class PnLRootSearch:
    """Numerical break-even root search parameters."""

    min: float | None = None
    max: float | None = None
    samples: int | None = None
    spot_tolerance: float | None = None
    pnl_tolerance: float | None = None


@dataclass
class PnLCurveOptions(PnLScenario, PnLOutputOptions):
    """Configuration for P&L curve evaluation."""

    price_range: PnLPriceRange | None = None
    spots: Sequence[float] | PnLFloat64Array | None = None
    root_search: PnLRootSearch | None = None


@dataclass
class PnLRegion:
    """Closed underlying price interval [min, max], where `max=None` means +infinity."""

    min: float
    max: float | None = None


@dataclass
class PnLBound:
    """Maximum profit or loss bound at expiration."""

    kind: PnLBoundKind
    amount: float | None = None


@dataclass
class PnLExpirationStatistics:
    """Exact global profit and loss bounds at expiration."""

    max_profit: PnLBound
    max_loss: PnLBound
    max_profit_regions: list[PnLRegion]
    max_loss_regions: list[PnLRegion]


@dataclass
class PnLBreakEvens:
    """Isolated break-even prices and zero-P&L intervals."""

    prices: list[float]
    ranges: list[PnLRegion]
    domain: PnLRegion
    method: PnLBreakEvenMethod
    complete: bool
    converged: bool


@dataclass
class PnLSampledStatistics:
    """Sampled minimum and maximum P&L across the evaluated grid."""

    min_pnl: float
    max_pnl: float
    min_pnl_spot: float
    max_pnl_spot: float


@dataclass
class PnLGreeks:
    """Conventional fixed-IV Black-Scholes Greeks summed over signed contract/share units."""

    delta: float = 0.0
    gamma: float = 0.0
    theta: float = 0.0
    vega: float = 0.0
    rho: float = 0.0


@dataclass
class PnLScenarioSensitivities:
    """Total finite-difference spot sensitivities including spot-dependent IV models."""

    delta: float
    gamma: float
    bump: float


@dataclass
class PnLLegResult:
    """Per-leg valuation detail before position-level fees."""

    leg_index: int
    theoretical_price: float
    position_value: float
    pnl: float
    leg_id: str | None = None
    implied_volatility: float | None = None
    time_to_expiry: float | None = None


@dataclass
class PnLScenarioMetadata:
    """Resolved scenario metadata."""

    reference_spot: float
    reference_timestamp: int
    evaluation_timestamp: int
    earliest_expiration: int | None
    remaining_years: float | None
    horizon: PnLHorizon
    volatility_model: PnLVolatilityModel
    volatility_shift: float
    position_id: str | None = None
    symbol: str | None = None


@dataclass
class PnLPoint:
    """Evaluated position state at one underlying price."""

    spot: float
    position_value: float
    pnl: float
    total_entry_cost: float
    expiration_pnl: float | None = None
    legs: list[PnLLegResult] | None = None
    greeks: PnLGreeks | None = None
    scenario_sensitivities: PnLScenarioSensitivities | None = None


@dataclass
class PnLPointResult(PnLPoint):
    """Single-spot valuation result including scenario metadata."""

    scenario: PnLScenarioMetadata | None = None  # populated on creation


@dataclass
class PnLCurveMetadata:
    """Curve-level metadata, break-evens, and statistics."""

    scenario: PnLScenarioMetadata
    current_spot: float
    pnl_at_current_spot: float
    total_entry_cost: float
    price_range: PnLPriceRange
    break_evens: PnLBreakEvens | None = None
    expiration_statistics: PnLExpirationStatistics | None = None
    sampled_statistics: PnLSampledStatistics | None = None


@dataclass
class PnLCurveResult(PnLCurveMetadata):
    """Evaluated P&L curve points and metadata."""

    points: list[PnLPoint] = field(default_factory=list)


@dataclass
class PnLScenarioAxis:
    """One strictly increasing coordinate axis of a 2D scenario surface."""

    dimension: PnLScenarioDimension
    values: Sequence[float] | PnLFloat64Array


@dataclass
class PnLSurfaceAxis:
    """Resolved packed float64 coordinate axis of a 2D scenario surface."""

    dimension: PnLScenarioDimension
    values: PnLFloat64Array


@dataclass
class PnLSurfaceOptions(PnLScenario):
    """Options for evaluating a 2D scenario surface."""

    x: PnLScenarioAxis | None = None
    y: PnLScenarioAxis | None = None


@dataclass
class PnLSurfaceResult:
    """Evaluated row-major 2D P&L surface."""

    x: PnLSurfaceAxis
    y: PnLSurfaceAxis
    width: int
    height: int
    pnl: PnLFloat64Array
    min_pnl: float
    max_pnl: float
    scenario: PnLScenarioMetadata
    fixed_spot: float


@dataclass
class PnLSmileResult:
    """Resolved decimal implied volatilities across strikes for one option leg."""

    strikes: PnLFloat64Array
    implied_volatilities: PnLFloat64Array


@dataclass
class PnLEnvelopeResult:
    """Pointwise lowest and highest P&L across stress scenarios."""

    spots: PnLFloat64Array
    min_pnl: PnLFloat64Array
    max_pnl: PnLFloat64Array


@dataclass
class PnLBatchOptions(PnLCurveOptions):
    """Shared curve options and error handling mode for `calculate_pnl_curves`."""

    on_error: PnLBatchErrorMode = "throw"


@dataclass
class PnLBatchRow(PnLCurveMetadata):
    """Successfully evaluated row in `calculate_pnl_curves`."""

    index: int = 0
    offset: int = 0
    length: int = 0
    grid_index: int = 0
    significant_spots: list[float] = field(default_factory=list)
    points: list[PnLPoint] | None = None
    error: None = None


@dataclass
class PnLBatchFailure:
    """Failed row in `calculate_pnl_curves(..., PnLBatchOptions(on_error='collect'))`."""

    index: int
    offset: int
    length: int
    grid_index: int
    error: str
    position_id: str | None = None


@dataclass
class PnLCurveBatch:
    """Packed batch of P&L curves sharing interned coordinate grids."""

    grids: list[PnLFloat64Array]
    pnl: PnLFloat64Array
    rows: list[PnLBatchRow | PnLBatchFailure]
    position_ids: list[str | None]
    points_per_curve: int | None
