# Tests

Run `python3 -m unittest discover -v` from the project directory. The suite opens temporary stores and does not require the deployed API.

`tests/test_wash_handover.py` covers the forty-costume handover: the whole-day ticket count, the two-crew split, one-per-isolated bag count, single-signature under two concurrent seats, late-withdrawal status, and the fifty-lookup latency check.

Where pytest is already available, `pytest -q` may run the same unittest-compatible suite. Deployment and the standard-library test runner require no package installation. Use `python3 -m app demo` to replay the domain example as a JSON document, and `python3 -m app demo-wash` for the wash-handover example.
