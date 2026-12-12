"""Historical forecasts and out-of-sample evaluation."""

import itertools
from datetime import date, timedelta
from statistics import mean


def forecast(records):
    rows = [(date.fromisoformat(x["date"]), float(x["revenue_usd"])) for x in records]
    if len(rows) < 42 or any(b[0] - a[0] != timedelta(days=1) for a, b in itertools.pairwise(rows)):
        raise ValueError("Need 42 or more consecutive days")
    values = [v for _, v in rows]
    if not all(0 <= v < float("inf") for v in values):
        raise ValueError("Invalid revenue")

    def estimate(i):
        return mean(values[i - lag] for lag in (7, 14, 21, 28))

    errors = [abs(values[i] - estimate(i)) for i in range(28, len(values))]
    naive = [abs(values[i] - values[i - 7]) for i in range(28, len(values))]
    split = len(errors) // 2
    weekly = mean(naive[:split]) <= mean(errors[:split])
    chosen = naive if weekly else errors
    return {
        "method": "prior week" if weekly else "four-week weekday mean",
        "holdout_days": len(errors) - split,
        "holdout_mae_usd": round(mean(chosen[split:]), 2),
        "alternative_mae_usd": round(mean((errors if weekly else naive)[split:]), 2),
        "next_day": str(rows[-1][0] + timedelta(days=1)),
        "forecast_usd": round(values[-7] if weekly else estimate(len(rows)), 2),
        "evaluated_days": len(errors),
        "mae_usd": round(mean(errors), 2),
        "prior_week_mae_usd": round(mean(naive), 2),
    }
