import random


def check_digit(first12: str) -> int:
    total = sum(int(d) * (3 if i % 2 else 1) for i, d in enumerate(first12))
    return (10 - total % 10) % 10


def is_valid(code: str) -> bool:
    return len(code) == 13 and code.isdigit() and check_digit(code[:12]) == int(code[12])


def internal_ean(rng: random.Random) -> str:
    """EAN-13 from GS1 prefixes 200-299, which are reserved for internal use."""
    first12 = f"{rng.randint(200, 299)}{rng.randrange(10**9):09d}"
    return first12 + str(check_digit(first12))


def with_wrong_check_digit(code: str) -> str:
    return code[:12] + str((int(code[12]) + 1) % 10)
