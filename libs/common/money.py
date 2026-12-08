from decimal import Decimal, InvalidOperation, ROUND_HALF_EVEN

MONEY_QUANT = Decimal("0.0001")


def to_decimal(value: str | int | Decimal) -> Decimal:
    if isinstance(value, (float, bool)):
        raise TypeError("float e bool non ammessi per valori monetari")
    try:
        dec = Decimal(str(value))
        if not dec.is_finite():
            raise ValueError(f"valore monetario non finito: {value}")
        return dec.quantize(MONEY_QUANT, rounding=ROUND_HALF_EVEN)
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"valore monetario non valido: {value}") from exc


def to_money_str(value: Decimal | str | int) -> str:
    return f"{to_decimal(value):.4f}"
