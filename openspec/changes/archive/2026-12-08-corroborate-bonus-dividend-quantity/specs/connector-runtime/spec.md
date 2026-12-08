## ADDED Requirements

### Requirement: Corroborated bonus dividend quantity

In normal import and its simulation, a bonus action with one positive dividend cash row and no associated accrual evidence MAY use the structured quantity of one distinct ordinary dividend action. Require explicit IBKR bonus and ordinary labels. If Flex supplies `dividendType`, it SHALL agree with the labels. Require the same account, contract, currency, ex-date and payment day. Require exactly one matching positive ordinary action and validate its quantity with the existing structured rules. Require a positive rate in the bonus cash description in the cash currency. The rate multiplied by the proven quantity SHALL equal the actual gross cash exactly. Existing or potentially matching bonus accrual evidence SHALL use or fail the structured path. Reject ambiguity, invalid rates and disagreement under the existing whole-group rule. Use the bonus action identity, actual gross and associated withholding. Existing deduplication SHALL apply.

The historical comparison, correction and recovery paths SHALL retain their structured evidence requirements.

#### Scenario: Corroborated bonus import

- **WHEN** `.venv/bin/python -m pytest -q tests/test_orchestration.py -k bonus_dividend_quantity` runs the two reported payment shapes, repeat import, and missing, ambiguous or contradictory evidence
- **THEN** the matching payments retain distinct identities and exact cash and withholding, repeat import emits no duplicate, and an invalid action holds its group.
