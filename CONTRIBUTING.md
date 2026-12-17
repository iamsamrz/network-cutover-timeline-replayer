# Contributing

Check out the three upstream v1.0.0 releases as shown in the [quick start](README.md#quick-start). Tests discover sibling checkouts by default. Set `CUTOVER_EVALUATOR`, `CUTOVER_ENGINE`, and `CUTOVER_VERIFIER` to script paths when using a different checkout layout.

```sh
python3 -m unittest discover -s tests -v
python3 -m pip install 'coverage==7.15.4'
python3 -m coverage erase
python3 -m coverage run -m unittest discover -s tests
python3 -m coverage combine
python3 -m coverage report --fail-under=95
```

CI runs Python 3.9 and 3.14 and requires at least 95% combined line and branch coverage. Use fictional observations and record user-facing changes under [Unreleased](CHANGELOG.md#unreleased).
