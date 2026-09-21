# Applicable stack parity audit

Date: 2026-09-20 PDT  
Audited source revision: `343d61c4dbfa4010d1fdb7b7c44eb72b30cdbf4b`  
Repository root: `/Users/calderwong/Documents/Codex/2026-05-27/can-you-do-a-servey-of/work/hapa-wisdom-memory-wisdom-20260919`  
Truth class: verified source/runtime audit; no literary-quality claim

## Result

The detected `web-ui`, `mlx`, `unity`, and `python` inventory labels are not four
equivalent application stacks. The applicable node surfaces are:

- Python core;
- loopback HTTP API;
- JSON CLI;
- first-party browser UI;
- SQLite data/replay/backup plane;
- the manifest-declared local macOS desktop lifecycle;
- automated domain/surface/security/recovery/package tests; and
- an optional external oMLX provider adapter.

Unity is not declared by `hapa-node.json`, `pyproject.toml`, an interface,
dependency, capability plane, project file, package, or source directory. It is
non-applicable. Creating a Unity client would add a second product surface with
no requirement, owner, contract, or acceptance value.

The machine-readable audit is
`reports/stack-parity/2026-09-20/stack-parity.json`, validated by
`schemas/stack-parity-report.schema.json` and `tests/test_stack_parity.py`.

## Hapa Protocol review

The active Hapa Protocol standard was re-read for this card. The current repo
already provides README, AGENTS, health, capabilities, feature spine, UI/API/CLI,
same-origin session and CSRF protection, truth boundaries, provenance, recovery,
desktop packaging, and an extensive test suite. Two node-minimum surfaces are
partial rather than complete:

1. Source documentation exists, but no bounded in-app docs viewer ships.
2. The smoke command returns successful JSON with eight exact checks, but not
   the canonical `ok`, `run_id`, `steps_results[]`, duration, error, and
   provenance envelope.

Both gaps are explicit board successors rather than hidden in a “parity” claim:

- `wis-stack-001-in-app-docs` — bounded in-app documentation viewer;
- `wis-stack-002-smoke-receipt` — canonical structured smoke receipt.

The manifest lists the corresponding planned capabilities. No other missing
surface is left untracked by this audit.

## Verification

```text
python3 -m unittest \
  tests.test_stack_parity tests.test_cli \
  tests.test_desktop_package tests.test_desktop_lifecycle \
  tests.test_desktop_cli tests.test_providers \
  tests.test_web_security tests.test_workspace_shell_ui

Ran 63 tests in 19.455s — OK

python3 -m hapa_wisdom_studio --db /tmp/hapa-wisdom-stack-parity.sqlite3 health
python3 -m hapa_wisdom_studio --db /tmp/hapa-wisdom-stack-parity.sqlite3 capabilities
python3 -m hapa_wisdom_studio --db /tmp/hapa-wisdom-stack-parity.sqlite3 smoke

health.ok = true
capabilities.schemaVersion = hapa.capabilities.v1
smoke.ok = true; 8/8 checks passed; 160 Cards imported

python3 -m json.tool hapa-node.json
python3 -m json.tool schemas/stack-parity-report.schema.json
python3 -m json.tool reports/stack-parity/2026-09-20/stack-parity.json
git diff --check

All static checks passed.
```

The provider probe truthfully remained degraded for the currently configured
legacy Ollama selection; that is runtime readiness, not a parity failure. oMLX
is an implemented optional adapter and current model capability requires its own
separate verified canaries. No provider or Unity availability is fabricated.

## Authority boundary

This audit names and verifies software surfaces. It does not install, start,
sign, notarize, publish, or mutate an external application. It does not prove
literary quality, model superiority, Avatar participation, or production-grade
compatibility beyond the exact tests and local probes above.

