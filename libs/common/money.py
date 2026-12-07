from decimal import Decimal, InvalidOperation, ROUND_HALF_EVEN

MONEY_QUANT = Decimal("0.0001")


def to_decimal(value: str | int | Decimal) -> Decimal:
    if isinstance(value, float):
        raise TypeError("float non ammesso per valori monetari")
    try:
        dec = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"valore monetario non valido: {value}") from exc
    return dec.quantize(MONEY_QUANT, rounding=ROUND_HALF_EVEN)


def to_money_str(value: Decimal) -> str:
    return f"{to_decimal(value):.4f}"
