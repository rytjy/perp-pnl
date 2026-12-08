# perp-pnl 0.1.0 - release checklist (2026-12-08)

Status: **published to PyPI on 2026-12-08** - https://pypi.org/project/perp-pnl/0.1.0/

## Published files

- wheel: perp_pnl-0.1.0-py3-none-any.whl
- sdist: perp_pnl-0.1.0.tar.gz (rebuilt with setuptools 84.2.1; the first sdist used a hyphen and PyPI rejected it with 400)

## Verified

- python3 -m unittest discover -s tests -v -> 40 tests OK
- python3 -m twine check dist/* -> PASSED
- clean venv install of the wheel -> perp-pnl --help works, import perp_pnl ok
- clean venv from PyPI: pip install perp-pnl==0.1.0 -> CLI + example reconcile run

## Next

- 30-day criterion: 2026-12-08 to 2027-01-07, >=3 non-self installs/issues; otherwise stop.
