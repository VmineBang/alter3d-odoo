"""Algerian Droit de Timbre (cash receipts) bracket helper.

The default scale below is the commonly published statutory table and stays a
*proposal until the accountant signs the FICHE_COMPTABLE section 4*. It is only
ever used for informational output on official-mode, cash-settled invoices.
"""

from decimal import ROUND_CEILING, Decimal

# (upper bound inclusive, DA per 100 DA or fraction of 100 DA); None = no upper bound.
DEFAULT_TIMBRE_SCALE = (
    (Decimal('300'), Decimal('0')),
    (Decimal('30000'), Decimal('1')),
    (Decimal('100000'), Decimal('1.5')),
    (None, Decimal('2')),
)
DEFAULT_TIMBRE_MINIMUM = Decimal('5')
DEFAULT_TIMBRE_MAXIMUM = Decimal('10000')


def compute_timbre(amount, minimum=DEFAULT_TIMBRE_MINIMUM, maximum=DEFAULT_TIMBRE_MAXIMUM, scale=DEFAULT_TIMBRE_SCALE):
    """Return the stamp duty in whole DZD (rounded up) for a cash amount, capped at the statutory maximum."""
    amt = Decimal(str(amount or 0))
    if amt <= 0:
        return 0.0
    rate = Decimal('0')
    for upper, bracket_rate in scale:
        if upper is None or amt <= upper:
            rate = bracket_rate
            break
    if rate == 0:
        return 0.0
    units = (amt / Decimal('100')).to_integral_value(rounding=ROUND_CEILING)
    duty = (units * rate).to_integral_value(rounding=ROUND_CEILING)
    duty = max(duty, Decimal(str(minimum)))
    if maximum is not None:
        duty = min(duty, Decimal(str(maximum)))
    return float(duty)
