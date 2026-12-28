"""An omitted option and a supplied but unusable proof are different states."""
import json
import math
from pathlib import Path

from stepdiff import Unverified, require

OMITTED = object()


def unique(items):
    result = dict(items)
    require(len(items) == len(result), "Повтор поля JSON в подтверждающем документе")
    return result


def finite(token):
    number = float(token)
    require(math.isfinite(number), "Недопустимое число JSON")
    return number


def load_object(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"), object_pairs_hook=unique,
                          parse_constant=finite, parse_float=finite)
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise Unverified("Неверный формат подтверждающего документа JSON") from exc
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
