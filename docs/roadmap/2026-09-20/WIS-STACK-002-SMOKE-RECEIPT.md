# WIS-STACK-002 — canonical smoke receipt

Date: 2026-09-20 PDT  
Truth class: verified implementation; deterministic synthetic CLI evidence  
Authority boundary: no provider, Avatar, accepted-head, canon, or external write

## Result

The existing end-to-end smoke retains its exact eight checks and now returns the
Hapa standard structured envelope `hapa.wisdom-smoke-receipt.v1`:

- stable source/contract-bound `run_id`;
- start/completion/total duration;
- eight timed `steps_results` with nullable structured errors;
- project/analysis task summaries;
- manuscript-version/revision-transaction artifact summaries;
- top-level errors and body-free provenance; and
- legacy `checks` and `catalogImport` compatibility fields.

The successful live CLI fixture imported 160 Cards, passed all eight checks,
created two task and two artifact summaries, and reported no errors. It explicitly
records provider participation `none`, Avatar participation `not-invoked`, and
false accepted-head, canon, and external-write mutations.

The failure fixture uses a missing catalog. It returns exit code 1, the same
schema, one exact failed step, no task/artifact claims, and a machine-readable
exception class. Its message does not echo the missing absolute path.

## Verification

```text
python3 -m unittest \
  tests.test_smoke_receipt tests.test_cli tests.test_core \
  tests.test_desktop_package tests.test_stack_parity tests.test_web_security

Ran 30 tests in 12.236s — OK

python3 -m hapa_wisdom_studio --db <fresh-temp>/studio.sqlite3 smoke
ok = true
steps_results = 8/8 passed
tasks = 2
artifacts = 2
errors = 0
duration_seconds = 0.632057

python3 -m json.tool schemas/smoke-receipt.schema.json
python3 -m json.tool hapa-node.json
PYTHONPYCACHEPREFIX=/tmp/hapa-wisdom-smoke-pycache \
  python3 -m py_compile hapa_wisdom_studio/cli.py
git diff --check

All static checks passed.
```

Elapsed time is one observed local synthetic run, not a performance guarantee.
The receipt proves deterministic workflow integration only; it does not certify
model availability, literary quality, production readiness, or Avatar execution.

