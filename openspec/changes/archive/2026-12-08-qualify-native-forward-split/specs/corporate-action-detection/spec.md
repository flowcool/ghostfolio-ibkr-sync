## ADDED Requirements

### Requirement: Non-admin proof for a forward split

After a verified HTTP 403 on the profile read, the connector SHALL read the authenticated asset endpoint. Stable Ghostfolio 3.103.0 is the first qualified native-read version. Older or unproven versions SHALL retain the native hold.

A native forward split with one unchanged ISIN MAY proceed when the profile omits the ISIN. Require an explicit unique mapping from the source ISIN to the Yahoo symbol. Require one or more active pre-event BUY rows bound to that profile and destination account. At least one SHALL match a unique source-scoped v2 trade identity, exact execution instant and raw quantity in the retained source reports. A conflicting identity, duplicate binding or explicit conflicting ISIN SHALL retain the hold. Existing source position, effective date, ratio, coverage and exact destination holding requirements SHALL apply.

#### Scenario: Read and qualify a native forward split

- **WHEN** `.venv/bin/python -m pytest -q tests/test_corporate_actions.py -k native_forward_split` runs the authenticated alternate read and matching and conflicting proof cases
- **THEN** only complete evidence releases effective holdings. HTTP failures other than 403 do not select the alternate endpoint.
