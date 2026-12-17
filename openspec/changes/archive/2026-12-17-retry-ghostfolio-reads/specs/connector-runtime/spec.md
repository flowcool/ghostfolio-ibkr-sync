## ADDED Requirements

### Requirement: Ghostfolio transport recovery

The connector SHALL retry Ghostfolio reads and anonymous token exchange after a timeout or connection error. It SHALL make at most three retries. It SHALL wait 1, 2 and 4 seconds before the respective retries. HTTP responses SHALL follow the existing response rules. Retry logs SHALL use fixed operation labels and omit exception text.

The existing correction confirmation schedule SHALL send one request per scheduled read. Explicit maintenance recovery SHALL send one request per verification read. Transport failures SHALL NOT cause a financial write to be resent. The existing reduced-batch import after a proven symbol rejection SHALL remain.

#### Scenario: Transient read failure
- **WHEN** a Ghostfolio read or token exchange succeeds after one or two transient transport errors
- **THEN** the connector uses that response and continues.

#### Scenario: Transport recovery exhausted
- **WHEN** the initial request and all three retries fail
- **THEN** the connector reports failure through its existing error path.

#### Scenario: Uncertain financial write
- **WHEN** a financial request times out or loses its connection
- **THEN** the connector follows the existing uncertainty rules and sends no repeat request.

## MODIFIED Requirements

### Requirement: Account read timeout

Ghostfolio account list and account detail GET requests SHALL use a 120-second socket inactivity timeout. Cash PUT SHALL retain its 30-second timeout. The Ghostfolio transport recovery requirement governs retries. Redirect rejection and simulation rules SHALL remain.

Baseline: ghost_get_accounts and ghost_update_cash_balance use timeout=30. Existing redirect tests assert that value.

#### Scenario: Account reads with more time
- **WHEN** mocked account lookup and cash preflight requests complete successfully
- **THEN** both GET requests use timeout=120 and the cash PUT uses timeout=30.

#### Scenario: Read timeout before cash write
- **WHEN** the cash preflight GET and its three retries time out in simulation or live mode
- **THEN** the exception propagates after four GET requests and no PUT occurs.

Check: `.venv/bin/python -m pytest -q tests/test_ghostfolio.py -k 'account_read_timeout or cash_read_retries or accounts_reject_redirect or cash_balance_get_rejects_redirect'`.
