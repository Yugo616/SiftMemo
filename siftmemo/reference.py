"""Compare matched pairs against independent, exact JSON answers."""

import math


def _value(value):
    # Booleans compare equal to integers in Python. Tuples cannot occur in JSON.
    if type(value) is bool:
        return (bool, value)
    if value is None or type(value) in (int, str):
        return value
    if type(value) is float and math.isfinite(value):
        return value
    if type(value) is list:
        return [_value(item) for item in value]
    if type(value) is dict and all(type(k) is str for k in value):
        return {k: _value(v) for k, v in value.items()}
    raise ValueError("答案必须是标准 JSON 值，数字必须有限。")


def _groups(record: dict, *fields: str) -> list[dict]:
    if type(record) is not dict or record.keys() != {"suite", *fields}:
        raise ValueError("验证数据字段不匹配。")
    if type(record["suite"]) is not str or not record["suite"].strip():
        raise ValueError("suite 必须是非空字符串。")
    groups = []
    for field in fields:
        cases = record[field]
        if (
            type(cases) is not dict
            or not cases
            or not all(type(k) is str and k.strip() for k in cases)
        ):
            raise ValueError("每组必须包含至少一个用例，且用例 ID 必须是非空字符串。")
        try:
            groups.append(_value(cases))
        except RecursionError:
            raise ValueError("答案包含循环引用或嵌套过深。") from None
    return groups


def validate_reference(reference: dict) -> None:
    """Reject malformed reference sets before they are registered."""
    _groups(reference, "expected")


def compare(reference: dict, submission: dict) -> dict:
    """A newly incorrect answer takes precedence over any number of gains."""
    (expected,) = _groups(reference, "expected")
    baseline, trial = _groups(submission, "baseline", "trial")
    if reference["suite"] != submission["suite"]:
        raise ValueError("验证集名称不一致。")
    if not expected.keys() == baseline.keys() == trial.keys():
        raise ValueError("验证集和两组结果的用例 ID 必须完全一致。")

    gains = regressions = 0
    for key, answer in expected.items():
        before = baseline[key] == answer
        after = trial[key] == answer
        if before and not after:
            regressions += 1
        elif after and not before:
            gains += 1
    return {
        "suite": reference["suite"],
        "result": "loss" if regressions else "win" if gains else "tie",
        "gains": gains,
        "regressions": regressions,
        "total": len(expected),
    }
