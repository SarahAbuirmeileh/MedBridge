# 1. Package layout for the integration service

Status: accepted

## Context
The integration service started as eight flat modules in the repository root (`import config`, `import db`, ...).
That only works when launched from the root, collides with same-named modules in the HIS/RIS simulators,
and mixed transport (MLLP), protocol (HL7), I/O clients and business workflow in one namespace.

## Decision
A `src/` layout package `medbridge` under `services/integration`, grouped by responsibility:
`hl7/` (pure codec + MLLP transport), `clients/` (FHIR, Orthanc, inference), `persistence/`, `orders.py`
(HL7 order intake), `workflow/` (one module per pipeline step). The MLLP server receives its message handler
as a callable, so transport does not import business logic. The placeholder AI model moved to
`services/inference/fake` as its own service.

## Consequences
- Run with `python -m medbridge` after `pip install -e services/integration`; no cwd assumptions.
- Pure modules (`hl7.codec`) and I/O modules are separated, which is what makes the test suite cheap.
- SQLite stays (single process, one lock). Moving to PostgreSQL only touches `persistence/`.
