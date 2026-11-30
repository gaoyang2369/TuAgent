import math


def positive_seconds(name: str, value: float | None) -> float | None:
    if value is not None and (
        type(value) not in (int, float) or not math.isfinite(value) or value <= 0
    ):
        raise ValueError(f"{name} must be a positive finite number")
    return value


def positive_count(name: str, value: int | None) -> int | None:
    if value is not None and (type(value) is not int or value < 1):
        raise ValueError(f"{name} must be a positive integer")
    return value
