import hashlib


def constraint_name(table: str, column: str) -> str:
    """The name of an index or a key of a column, within Postgres' 63 bytes."""
    name = f"{table}_{column}"
    if len(name.encode()) <= 60:
        return name
    prefix = name.encode()[:48].decode(errors="ignore")
    return f"{prefix}_{hashlib.sha1(name.encode()).hexdigest()[:8]}"
