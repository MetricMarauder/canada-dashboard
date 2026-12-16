"""
Smoke test for the Streamlit app: run each page headless and fail on any error.

    python tests/smoke_app.py

Also clicks through the Job market tab's controls (occupation level and occupation).
"""

import os
import sys

from streamlit.testing.v1 import AppTest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)


def check(app, what):
    if app.exception:
        for error in app.exception:
            print(error.value, file=sys.stderr)
        raise SystemExit(f"{what}: the page raised an error")
    print(f"{what}: ok")


canada = AppTest.from_file("canada_dashboard.py", default_timeout=600)
canada.run()
check(canada, "Canada page")

level = canada.radio(key="job_detail")
level.set_value("Major groups (about 45)").run()
check(canada, "Job market tab, major groups")
occupation = canada.selectbox(key="job_occupation")
assert len(occupation.options) > 40, f"expected about 45 major groups, got {len(occupation.options)}"
occupation.select_index(1).run()
check(canada, f"Job market tab, {canada.selectbox(key='job_occupation').value}")
level = canada.radio(key="job_detail")
level.set_value("Broad categories (10)").run()
occupation = canada.selectbox(key="job_occupation")
assert len(occupation.options) == 11, f"expected total + 10 broad categories, got {len(occupation.options)}"
check(canada, "Job market tab, broad categories")

us = AppTest.from_file("us_dashboard.py", default_timeout=300)
us.run()
check(us, "United States page")
