# Applicable stack parity

Status: audited at source revision `343d61c4dbfa4010d1fdb7b7c44eb72b30cdbf4b`  
Machine report: `reports/stack-parity/2026-09-20/stack-parity.json`

Hapa Wisdom Studio is a Python application with a loopback API, JSON CLI,
first-party browser UI, SQLite storage, a local macOS desktop lifecycle, and an
automated test harness. Those are the required shipped surfaces for this node.

| Inventory signal / surface | Classification | Reason |
| --- | --- | --- |
| Python | Required · shipped | Sole declared application runtime and shared feature spine. |
| Web UI | Required · shipped | Same authenticated `/v1/*` contracts, provenance, recovery and responsive verification. |
| API | Required · shipped | Public health; authenticated capabilities and v1; loopback-first security. |
| CLI | Required · shipped | JSON `hapa-wisdom` and desktop lifecycle entry points over the same core. |
| SQLite data | Required · shipped | Declared local store with immutable revisions, append-only ledgers, backup and replay. |
| macOS desktop | Required by manifest · shipped | One verified local `.hwsbundle`, LaunchAgent service and reversible lifecycle. |
| Tests | Required · shipped | Domain, surface, security, recovery, desktop and browser-contract coverage. |
| oMLX / MLX | Optional adapter · shipped | External loopback provider adapter with exact capability canaries; not the application runtime and no model is mandatory. |
| In-app docs viewer | Required · shipped after audit | Authenticated Guide UI and API read one explicit allowlist shared with desktop packaging; no caller path, private custody, HTML execution, or mutation authority. |
| Standard smoke receipt | Required · shipped after audit | The eight-check smoke now emits the canonical step/duration/error/provenance envelope while preserving legacy detail. |
| Unity | Non-applicable | No Unity project, runtime, interface, package or manifest dependency exists. No Unity client will be created from an inventory false positive. |

The machine report remains the immutable audit snapshot at revision `343d61c`;
it correctly registered both then-partial surfaces as successor cards. Both
successors are now implemented without rewriting that historical report. There
are no untracked missing surfaces. “Shipped” here is bounded to current source
and tests; it is not a claim of universal production readiness.
