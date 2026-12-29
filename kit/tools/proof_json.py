"""An omitted option and a supplied but unusable proof are different states."""
from pathlib import Path
from engineering import read_json, unique, finite, require, Unverified

OMITTED = object()


def load_object(path):
    data = read_json(Path(path).read_bytes())
    require(isinstance(data, dict) and data, "Требуется непустой объект JSON для сверки")
    return data


def same_document(actual, expected):
    """JSON booleans must never compare equal to 0/1 in a trusted document."""
    if type(actual) is not type(expected):
        return False
    if isinstance(actual, dict):
        return actual.keys() == expected.keys() and all(
            same_document(v, expected[k]) for k, v in actual.items())
    if isinstance(actual, list):
        return len(actual) == len(expected) and all(
            same_document(x, y) for x, y in zip(actual, expected))
    return actual == expected
