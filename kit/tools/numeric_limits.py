"""Inclusive decimal limits, expressed in the unit of the measured quantity."""
from decimal import Decimal, localcontext


def inside(actual, *, center=None, tolerance=None, low=None, high=None):
    # Use the decimal numbers as written in JSON. No extra engineering tolerance.
    # A finite binary64 can range from 5e-324 to 1.8e308.
    x=Decimal(str(actual))
    if center is not None:
        with localcontext() as ctx:
            ctx.prec=680
            c,t=Decimal(str(center)),Decimal(str(tolerance))
            return c-t <= x <= c+t
    return ((low is None or Decimal(str(low))<=x)
            and (high is None or x<=Decimal(str(high))))
