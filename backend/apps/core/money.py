"""Decimal helpers. Never use float for money or quantities."""

from decimal import ROUND_HALF_UP, Decimal

ZERO = Decimal("0")


def D(value) -> Decimal:  # noqa: N802
    return value if isinstance(value, Decimal) else Decimal(str(value))


def q2(value) -> Decimal:
    """Money and meters: 2 decimals."""
    return D(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def q3(value) -> Decimal:
    """Kilograms: 3 decimals."""
    return D(value).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)


def q4(value) -> Decimal:
    """Unit rates: 4 decimals."""
    return D(value).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def vat_split(taxable, vat_rate) -> tuple[Decimal, Decimal]:
    """(vat, total) for a taxable amount. VAT is rounded half-up to paisa per line."""
    taxable = q2(taxable)
    vat = q2(taxable * D(vat_rate) / Decimal("100"))
    return vat, taxable + vat
