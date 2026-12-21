"""Regression checks for revision detection and invalid updates."""
from copy import deepcopy
from quality import validate

old = {"built":"2026-12-21","series":{"population||Canada":{"s":"2026-07","f":"Q","v":[42,43]}}}
new = deepcopy(old)
new["series"]["population||Canada"]["v"][0] = 41
assert validate(new,old)[0]["previous"] == 42
for field,value in (("v",[None,43]),("v",[42,-1]),("v",[42]),("s","2020-01")):
    new = deepcopy(old)
    new["series"]["population||Canada"][field] = value
    try:
        validate(new,old)
    except ValueError:
        continue
    raise AssertionError(field)
