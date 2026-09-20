# Memory Runbook

Use an isolated database for evaluation:

```sh
python -m hapa_wisdom_studio --db memory-pilot.sqlite3 memory import-codex rollout.jsonl --title "Pilot"
python -m hapa_wisdom_studio --db memory-pilot.sqlite3 memory coverage IMPORT_ID
python -m hapa_wisdom_studio --db memory-pilot.sqlite3 memory query "phrase"
python -m hapa_wisdom_studio --db memory-pilot.sqlite3 memory capsule capsule-request.json
python -m hapa_wisdom_studio --db memory-pilot.sqlite3 memory artifact artifact-request.json
python -m hapa_wisdom_studio --db memory-pilot.sqlite3 memory packet packet-request.json
python -m hapa_wisdom_studio --db memory-pilot.sqlite3 memory replay
```

Back up the target SQLite database with the SQLite Online Backup API before any
deployment. Validate the restored copy with `PRAGMA integrity_check`. Import is
idempotent by source digest, parser version, conversation, realm, and authority
scope. Keep raw exports and pilot databases private; they may contain sensitive
conversation data even when derived projections are redacted.
