from __future__ import annotations

from typing import Any, Sequence

from .card_answers import CardAnswerEngine
from .db import Database
from .providers import ProviderRegistry


class CardAnswerService:
    """Coordinate complete, atomic all-Card coverage through one verified provider."""

    def __init__(self, db: Database, provider_registry: ProviderRegistry):
        self.engine = CardAnswerEngine(db)
        self.providers = provider_registry

    def plan(
        self,
        project_id: str,
        *,
        manuscript_version_id: str | None = None,
        hierarchy_unit_ids: Sequence[str] | None = None,
        cards_per_request: int = 20,
        allow_test: bool = False,
    ) -> dict[str, Any]:
        return self.engine.plan(
            project_id,
            lambda _index, _count: self.providers.card_answer_provenance(
                allow_test=allow_test
            ),
            manuscript_version_id=manuscript_version_id,
            hierarchy_unit_ids=hierarchy_unit_ids,
            cards_per_request=cards_per_request,
            allow_test=allow_test,
        )

    def run(
        self,
        project_id: str,
        *,
        manuscript_version_id: str | None = None,
        hierarchy_unit_ids: Sequence[str] | None = None,
        cards_per_request: int = 20,
        actor_id: str = "system:hapa-wisdom-card-answer-engine",
        allow_test: bool = False,
    ) -> dict[str, Any]:
        plan = self.plan(
            project_id,
            manuscript_version_id=manuscript_version_id,
            hierarchy_unit_ids=hierarchy_unit_ids,
            cards_per_request=cards_per_request,
            allow_test=allow_test,
        )
        invocations = [
            self.providers.invoke_card_answers(request, allow_test=allow_test)
            for request in plan["requests"]
        ]
        return self.engine.seal_and_append(
            plan,
            invocations,
            actor_id=actor_id,
            allow_test=allow_test,
        )

    def coverage(
        self,
        project_id: str,
        *,
        manuscript_version_id: str | None = None,
        status: str | None = None,
        view: str = "all",
        activation_bundle_id: str | None = None,
        deck: str | None = None,
        subdeck: str | None = None,
        tag_id: str | None = None,
    ) -> dict[str, Any]:
        return self.engine.coverage(
            project_id,
            manuscript_version_id=manuscript_version_id,
            status=status,
            view=view,
            activation_bundle_id=activation_bundle_id,
            deck=deck,
            subdeck=subdeck,
            tag_id=tag_id,
        )
