## 1. Bonus dividend import

- [x] 1.1 Cover the two payment shapes and the rejection and repeat-run cases at the normal account entry point in `tests/test_orchestration.py`. Implement the approved rule in `ghostfolio_ibkr_sync/sync.py` and enable it for import in `ghostfolio_ibkr_sync/app.py`. Update `docs/configuration.md`. Run `.venv/bin/python -m pytest -q tests/test_orchestration.py -k bonus_dividend_quantity` and `scripts/check.sh`.
