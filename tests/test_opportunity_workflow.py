from __future__ import annotations

import sqlite3
import tempfile
import unittest
import io
import json
from contextlib import redirect_stdout
from pathlib import Path

from hapa_wisdom_studio.db import Database, json_dump, utc_now
from hapa_wisdom_studio import cli
from hapa_wisdom_studio.opportunity_workflow import (
    OpportunityWorkflowError,
    OpportunityWorkflowStore,
)
from hapa_wisdom_studio.story import StoryStudio


class OpportunityWorkflowTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.temp.name) / "studio.sqlite3")
        self.project_id = StoryStudio(self.db).create_project("Opportunity Test")["id"]
        self.store = OpportunityWorkflowStore(self.db)

    def tearDown(self) -> None:
        self.db.close()
        self.temp.cleanup()

    def ticket(
        self,
        ticket_id: str,
        *,
        unit_id: str,
        priority: float,
        dependency_status: str = "ready",
    ) -> None:
        stamp = utc_now()
        run_id = f"run-{ticket_id}"
        with self.db.transaction() as cx:
            cx.execute(
                """INSERT INTO analysis_runs(
                   id,project_id,mode,status,context_packet_json,selected_cards_json,
                   agent_roster_json,output_json,created_by,created_at,completed_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    run_id,
                    self.project_id,
                    "evaluate",
                    "complete",
                    json_dump({"evaluationUnitId": unit_id, "unitType": "scene"}),
                    "[]",
                    "[]",
                    "{}",
                    "test",
                    stamp,
                    stamp,
                ),
            )
            cx.execute(
                """INSERT INTO opportunity_tickets(
                   id,project_id,card_id,run_id,scope,title,evidence_json,priority,
                   dependency_status,status,expected_gain,regression_risk,created_at,updated_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    ticket_id,
                    self.project_id,
                    None,
                    run_id,
                    "scene",
                    f"Improve {ticket_id}",
                    json_dump([{"kind": "source-span", "unitId": unit_id}]),
                    priority,
                    dependency_status,
                    "observed",
                    1.0,
                    0.25,
                    stamp,
                    stamp,
                ),
            )

    def move(self, ticket_id: str, to_state: str, *, priority: float | None = None) -> dict:
        current = self.store.get(self.project_id, ticket_id)
        assert current is not None
        request = {
            "toState": to_state,
            "reason": f"Move {ticket_id} to {to_state} with exact evidence.",
            "expectedTailEventDigest": current["tailEventDigest"],
        }
        if priority is not None:
            request["authorPriority"] = priority
        return self.store.transition(
            self.project_id,
            ticket_id,
            request,
            actor_id="human:test-author",
        )

    def test_full_workflow_is_append_only_and_recoverable(self) -> None:
        self.ticket("ticket-main", unit_id="scene-1", priority=42)
        for state in ("eligible", "queued", "active", "trial", "validated"):
            item = self.move("ticket-main", state)
            self.assertEqual(state, item["status"])
        self.assertEqual(5, item["eventCount"])
        self.assertEqual("observed", self.db.one(
            "SELECT status FROM opportunity_tickets WHERE id=?", ("ticket-main",)
        )["status"])
        recovery = self.store.recover(self.project_id)
        self.assertTrue(recovery["healthy"])
        self.assertEqual(5, recovery["eventCount"])
        self.assertFalse(recovery["mutationPerformed"])
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.connection.execute(
                "UPDATE opportunity_ticket_events SET reason='rewritten' WHERE ticket_id=?",
                ("ticket-main",),
            )

    def test_dependencies_queue_state_and_author_priority_choose_next(self) -> None:
        self.ticket("ticket-low", unit_id="scene-low", priority=10)
        self.ticket("ticket-high", unit_id="scene-high", priority=90)
        for ticket_id in ("ticket-low", "ticket-high"):
            self.move(ticket_id, "eligible")
            self.move(ticket_id, "queued")
        projection = self.store.projection(self.project_id)
        self.assertEqual("ticket-high", projection["nextAction"]["ticketId"])
        with self.assertRaises(OpportunityWorkflowError) as raised:
            self.move("ticket-low", "active")
        self.assertEqual("opportunity_workflow_not_next", raised.exception.code)
        self.move("ticket-low", "queued", priority=100)
        self.assertEqual("ticket-low", self.store.projection(self.project_id)["nextAction"]["ticketId"])
        self.move("ticket-low", "active")

    def test_one_active_or_trial_transaction_per_exact_unit(self) -> None:
        self.ticket("ticket-a", unit_id="scene-shared", priority=90)
        self.ticket("ticket-b", unit_id="scene-shared", priority=80)
        for ticket_id in ("ticket-a", "ticket-b"):
            self.move(ticket_id, "eligible")
            self.move(ticket_id, "queued")
        self.move("ticket-a", "active")
        with self.assertRaises(OpportunityWorkflowError) as raised:
            self.move("ticket-b", "active")
        self.assertEqual("opportunity_workflow_wip_limit", raised.exception.code)
        self.assertEqual("ticket-a", raised.exception.details["conflictingTicketId"])

    def test_blocked_deferred_and_rejected_histories_remain_visible(self) -> None:
        self.ticket("ticket-history", unit_id="scene-history", priority=50)
        self.move("ticket-history", "blocked")
        self.move("ticket-history", "deferred")
        self.move("ticket-history", "eligible")
        item = self.move("ticket-history", "rejected")
        self.assertEqual(["blocked", "deferred", "eligible", "rejected"], [event["toState"] for event in item["history"]])
        self.assertEqual("rejected", item["status"])
        with self.assertRaises(OpportunityWorkflowError):
            self.move("ticket-history", "eligible")

    def test_blocked_dependency_and_stale_tail_fail_closed(self) -> None:
        self.ticket("ticket-blocked", unit_id="scene-blocked", priority=70, dependency_status="blocked: missing source")
        current = self.store.get(self.project_id, "ticket-blocked")
        with self.assertRaises(OpportunityWorkflowError) as raised:
            self.store.transition(
                self.project_id,
                "ticket-blocked",
                {
                    "toState": "eligible",
                    "reason": "Attempt despite missing source.",
                    "expectedTailEventDigest": current["tailEventDigest"],
                },
                actor_id="human:test-author",
            )
        self.assertEqual("opportunity_workflow_dependency_blocked", raised.exception.code)

        self.ticket("ticket-stale", unit_id="scene-stale", priority=60)
        before = self.store.get(self.project_id, "ticket-stale")
        self.move("ticket-stale", "eligible")
        with self.assertRaises(OpportunityWorkflowError) as stale:
            self.store.transition(
                self.project_id,
                "ticket-stale",
                {
                    "toState": "queued",
                    "reason": "Use stale history tail.",
                    "expectedTailEventDigest": before["tailEventDigest"],
                },
                actor_id="human:test-author",
            )
        self.assertEqual("opportunity_workflow_stale", stale.exception.code)

    def test_cli_projection_transition_show_and_recovery_match_store(self) -> None:
        self.ticket("ticket-cli", unit_id="scene-cli", priority=55)

        def invoke(*arguments: str) -> dict:
            output = io.StringIO()
            with redirect_stdout(output):
                exit_code = cli.main(["--db", str(self.db.path), "opportunity", *arguments])
            self.assertEqual(0, exit_code)
            return json.loads(output.getvalue())

        status = invoke("status", self.project_id)
        self.assertEqual("ticket-cli", status["nextAction"]["ticketId"])
        moved = invoke(
            "transition",
            self.project_id,
            "ticket-cli",
            "eligible",
            "--reason",
            "CLI preserves exact append-only workflow custody.",
        )
        self.assertEqual("eligible", moved["status"])
        self.assertEqual("human:operator", moved["history"][0]["actorId"])
        shown = invoke("show", self.project_id, "ticket-cli")
        self.assertEqual(moved["tailEventDigest"], shown["tailEventDigest"])
        self.assertTrue(invoke("recover", self.project_id)["healthy"])


if __name__ == "__main__":
    unittest.main()
