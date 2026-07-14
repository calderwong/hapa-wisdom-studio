from __future__ import annotations

import copy
import csv
import hashlib
import io
import json
from collections import defaultdict
from pathlib import Path
from typing import Any, Mapping, Sequence


TAXONOMY_SCHEMA_VERSION = "hapa.wisdom-subdeck-learning-taxonomy.v1"
TRACK_SCHEMA_VERSION = "hapa.wisdom-learning-track.v1"
FAMILY_SCHEMA_VERSION = "hapa.wisdom-learning-family.v1"
FACET_SCHEMA_VERSION = "hapa.wisdom-learning-facet.v1"
ASSIGNMENT_SCHEMA_VERSION = "hapa.wisdom-subdeck-learning-assignment.v1"
CARD_MAPPING_SCHEMA_VERSION = "hapa.wisdom-card-learning-mapping.v1"
REPLAY_SCHEMA_VERSION = "hapa.wisdom-subdeck-learning-taxonomy-replay.v1"

TAXONOMY_ID = "hapa-wisdom-subdeck-learning-taxonomy"
TAXONOMY_VERSION = "1.0.0"
TAXONOMY_REVIEWED_AT = "2026-07-13T09:45:00Z"

DEFAULT_SOURCE_ROOT = Path("/Users/calderwong/Desktop/boba-tea-strum-set")
CATALOG_FILE_NAME = "hapa_card_catalog.csv"
CATALOG_SHA256 = "ee629749684d290889165e2fcda94b96ac0a904b8b7882a8cc4a0147c445dd08"
CATALOG_BYTE_COUNT = 226939
EXPECTED_CARD_COUNT = 160
EXPECTED_SUBDECK_COUNT = 140
EXPECTED_TRACK_COUNT = 5
EXPECTED_FAMILY_COUNT = 20
EXPECTED_FACET_COUNT = 12

CATALOG_COLUMNS = (
    "Card ID",
    "Card Name",
    "Deck",
    "Subdeck",
    "Wisdom / Claim",
    "Activate When",
    "Evaluation Protocol",
    "Evidence to Extract",
    "Score Anchors (0 / 2 / 4)",
    "Compare Against",
    "Advice Pattern",
    "Guardrails / Misuse",
    "Lineage",
    "Source Reports",
    "Source Sections",
    "Group Tags",
    "Dependencies",
    "Output Artifact",
    "Version",
)


# The taxonomy is deliberately smaller than the source's 140 exact Subdeck
# labels. These tracks and families are origin-writer curation for navigation;
# they are not claimed catalog fields and never replace a source label.
LEARNING_TRACKS: tuple[dict[str, Any], ...] = (
    {
        "trackId": "wlearntrack-01-narrative-craft",
        "order": 1,
        "name": "Narrative Craft Foundations",
        "description": "Move from intent and reader promise through structure, scene movement, perspective, time, information, and tension.",
        "learningQuestion": "How does a narrative make and fulfill a coherent experience for a reader?",
    },
    {
        "trackId": "wlearntrack-02-character-reader",
        "order": 2,
        "name": "Character & Reader Dynamics",
        "description": "Build motivated, choosing, socially embedded characters whose interior and emotional lives create reader investment.",
        "learningQuestion": "How do character systems produce meaningful choices and reader response?",
    },
    {
        "trackId": "wlearntrack-03-world-systems",
        "order": 3,
        "name": "Worldbuilding Systems",
        "description": "Develop worlds as interacting environmental, social, institutional, cultural, and speculative systems with narrative consequences.",
        "learningQuestion": "How does a world behave, change, and matter to the story?",
    },
    {
        "trackId": "wlearntrack-04-genre-logic",
        "order": 4,
        "name": "Genre Logic",
        "description": "Understand genre promises, signals, blends, and the distinct experience patterns of major forms.",
        "learningQuestion": "What experience does the chosen genre promise, and how does the work deliver or transform it?",
    },
    {
        "trackId": "wlearntrack-05-revision-stewardship",
        "order": 5,
        "name": "Revision & AI Stewardship",
        "description": "Diagnose and revise from macro structure to line craft while preserving evidence, intent, continuity, and human authority.",
        "learningQuestion": "How can a writer improve the work in safe, evidenced, reversible passes?",
    },
)


LEARNING_FAMILIES: tuple[dict[str, Any], ...] = (
    {
        "familyId": "wlearnfam-01-intent-reader-promise",
        "trackId": "wlearntrack-01-narrative-craft",
        "order": 1,
        "name": "Intent & Reader Promise",
        "description": "Define purpose, audience, promised experience, and the standards by which the reader will judge delivery.",
        "learningQuestion": "What is this work trying to make this reader understand, feel, or do?",
        "placementRationale": "the primary learning outcome is a clear author-to-reader purpose or promise",
    },
    {
        "familyId": "wlearnfam-02-architecture-causality",
        "trackId": "wlearntrack-01-narrative-craft",
        "order": 2,
        "name": "Story Architecture & Causality",
        "description": "Organize beginnings, developments, endings, threads, turns, themes, and causal chains across long-form structure.",
        "learningQuestion": "How do events and patterns build a complete, causally meaningful whole?",
        "placementRationale": "the primary learning outcome is coherent story architecture or causal movement",
    },
    {
        "familyId": "wlearnfam-03-scene-serial-momentum",
        "trackId": "wlearntrack-01-narrative-craft",
        "order": 3,
        "name": "Scene, Chapter & Serial Momentum",
        "description": "Shape local dramatic units and their exits so each unit changes state and carries energy forward.",
        "learningQuestion": "What changes in this unit, and why does the reader continue?",
        "placementRationale": "the primary learning outcome is purposeful local-unit design and forward momentum",
    },
    {
        "familyId": "wlearnfam-04-perspective-consciousness-voice",
        "trackId": "wlearntrack-01-narrative-craft",
        "order": 4,
        "name": "Perspective, Consciousness & Voice",
        "description": "Control focalization, knowledge boundaries, reliability, interior access, psychic distance, and expressive voice.",
        "learningQuestion": "Through whose consciousness and language does the reader experience the story?",
        "placementRationale": "the primary learning outcome is controlled access to consciousness, perspective, or voice",
    },
    {
        "familyId": "wlearnfam-05-time-information-tension",
        "trackId": "wlearntrack-01-narrative-craft",
        "order": 5,
        "name": "Time, Information & Tension",
        "description": "Manage chronology, duration, repetition, information gaps, suspense, pacing, and reader orientation.",
        "learningQuestion": "What does the reader know, when do they know it, and how does timing create pressure?",
        "placementRationale": "the primary learning outcome is deliberate control of time, information, orientation, or tension",
    },
    {
        "familyId": "wlearnfam-06-motivation-identity-pattern",
        "trackId": "wlearntrack-02-character-reader",
        "order": 6,
        "name": "Motivation, Identity & Behavioral Pattern",
        "description": "Connect motives, needs, flaws, identity, adaptive history, personality, and recurring behavior.",
        "learningQuestion": "Why does this character repeatedly perceive and act this way?",
        "placementRationale": "the primary learning outcome is an intelligible motivational, identity, or behavioral pattern",
    },
    {
        "familyId": "wlearnfam-07-agency-choice-arc",
        "trackId": "wlearntrack-02-character-reader",
        "order": 7,
        "name": "Agency, Choice & Arc",
        "description": "Test how constraints, pressure, cost, consequence, reframing, and choice produce character change.",
        "learningQuestion": "What can the character choose, what does it cost, and how does the choice change them?",
        "placementRationale": "the primary learning outcome is consequential character choice or transformation",
    },
    {
        "familyId": "wlearnfam-08-relationships-social-power",
        "trackId": "wlearntrack-02-character-reader",
        "order": 8,
        "name": "Relationships, Social Cognition & Power",
        "description": "Model intimacy, trust, deception, roles, groups, moral judgments, status, power, dialogue, and offstage agency.",
        "learningQuestion": "How do people read, influence, depend on, and change one another?",
        "placementRationale": "the primary learning outcome is socially embedded behavior, relationship change, or power",
    },
    {
        "familyId": "wlearnfam-09-emotion-empathy-bond",
        "trackId": "wlearntrack-02-character-reader",
        "order": 9,
        "name": "Emotion, Empathy & Reader Bond",
        "description": "Render affect and meaning in ways that support understanding, concern, transportation, attachment, and changing evaluation.",
        "learningQuestion": "How does lived emotion become a durable reader-character relationship?",
        "placementRationale": "the primary learning outcome is emotional rendering or reader-character investment",
    },
    {
        "familyId": "wlearnfam-10-world-dynamics-consequences",
        "trackId": "wlearntrack-03-world-systems",
        "order": 10,
        "name": "World Systems & Dynamic Consequences",
        "description": "Frame boundaries, feedback, stocks, flows, delays, leverage, scale, resilience, and higher-order consequences.",
        "learningQuestion": "What interacting mechanisms make this world behave over time?",
        "placementRationale": "the primary learning outcome is systems-level world coherence, dynamics, or consequence",
    },
    {
        "familyId": "wlearnfam-11-environment-population-place",
        "trackId": "wlearntrack-03-world-systems",
        "order": 11,
        "name": "Environment, Population & Place",
        "description": "Connect geography, water, climate, ecology, carrying pressure, demography, settlement, and urban form.",
        "learningQuestion": "How do physical conditions and populations shape lived places?",
        "placementRationale": "the primary learning outcome is ecological, demographic, geographic, or settlement plausibility",
    },
    {
        "familyId": "wlearnfam-12-economy-institutions-power",
        "trackId": "wlearntrack-03-world-systems",
        "order": 12,
        "name": "Economy, Infrastructure, Institutions & Power",
        "description": "Trace resources, logistics, maintenance, law, governance, legitimacy, formal and shadow rules, and political geography.",
        "learningQuestion": "How do material flows and institutions distribute capacity and power?",
        "placementRationale": "the primary learning outcome is institutional, economic, infrastructural, or political operation",
    },
    {
        "familyId": "wlearnfam-13-culture-language-information-ethics",
        "trackId": "wlearntrack-03-world-systems",
        "order": 13,
        "name": "Culture, Language, Information & Ethics",
        "description": "Develop patterned practice, internal diversity, belief, ritual, language, archives, propaganda, and ethical research context.",
        "learningQuestion": "How is meaning made, contested, transmitted, and borrowed responsibly?",
        "placementRationale": "the primary learning outcome is cultural, linguistic, informational, or research-ethical integrity",
    },
    {
        "familyId": "wlearnfam-14-speculative-emergent-integration",
        "trackId": "wlearntrack-03-world-systems",
        "order": 14,
        "name": "Speculative Systems & Narrative Integration",
        "description": "Make selected detail, magic, technology, progression, and agent rules plausible, consequential, and necessary to narrative events.",
        "learningQuestion": "How do invented systems create changed possibilities that the story actually uses?",
        "placementRationale": "the primary learning outcome is efficient speculative-system design or narrative integration",
    },
    {
        "familyId": "wlearnfam-15-genre-contract-signals-hybrids",
        "trackId": "wlearntrack-04-genre-logic",
        "order": 15,
        "name": "Genre Contracts, Signals & Hybrids",
        "description": "State emotional and structural promises, use tropes functionally, signal subgenre, innovate, and resolve blended-contract collisions.",
        "learningQuestion": "What contract does the work signal, and how do familiar and novel elements cooperate?",
        "placementRationale": "the primary learning outcome is genre-contract design, signaling, innovation, or blending",
    },
    {
        "familyId": "wlearnfam-16-genre-experience-patterns",
        "trackId": "wlearntrack-04-genre-logic",
        "order": 16,
        "name": "Genre-Specific Experience Patterns",
        "description": "Apply the characteristic evidence, pressures, closures, rhythms, and cultural logics of distinct genre forms.",
        "learningQuestion": "What concrete pattern makes this genre experience legible and satisfying?",
        "placementRationale": "the primary learning outcome is a specific genre or subgenre experience pattern",
    },
    {
        "familyId": "wlearnfam-17-revision-diagnosis-priorities",
        "trackId": "wlearntrack-05-revision-stewardship",
        "order": 17,
        "name": "Revision Orientation, Diagnosis & Priorities",
        "description": "Gain distance, externalize intent, read globally, distinguish scale and root cause, rank leverage, and synthesize feedback.",
        "learningQuestion": "What is actually wrong, at what scale, and what should be addressed first?",
        "placementRationale": "the primary learning outcome is reliable revision diagnosis, sequencing, or prioritization",
    },
    {
        "familyId": "wlearnfam-18-structural-continuity-revision",
        "trackId": "wlearntrack-05-revision-stewardship",
        "order": 18,
        "name": "Structural, Continuity & Story Revision",
        "description": "Audit premise, ending, scenes, promises, clues, arcs, stakes, world rules, timelines, and exposition at story scale.",
        "learningQuestion": "Which story-level structures must be kept, cut, moved, rebuilt, or reconnected?",
        "placementRationale": "the primary learning outcome is story-scale structural or continuity repair",
    },
    {
        "familyId": "wlearnfam-19-reader-evidence-dialogue-style",
        "trackId": "wlearntrack-05-revision-stewardship",
        "order": 19,
        "name": "Reader Evidence, Dialogue & Style Revision",
        "description": "Use reader and critique evidence to improve dialogue, emphasis, description, repetition, voice preservation, and demonstrated gain.",
        "learningQuestion": "What evidence supports a craft-level change, and did the change improve the reading experience?",
        "placementRationale": "the primary learning outcome is evidenced reader-, dialogue-, scene-, or style-level revision",
    },
    {
        "familyId": "wlearnfam-20-ai-governed-completion",
        "trackId": "wlearntrack-05-revision-stewardship",
        "order": 20,
        "name": "AI-Governed Workflow & Completion",
        "description": "Maintain version control, stopping criteria, evidence requirements, hallucination checks, pass boundaries, voice protection, and human authority.",
        "learningQuestion": "How can human and AI collaborators finish safely without losing evidence, voice, or authority?",
        "placementRationale": "the primary learning outcome is trustworthy revision workflow, AI governance, or completion",
    },
)


SECONDARY_FACETS: tuple[dict[str, Any], ...] = (
    {"facetId": "wlearnfacet-reader-experience", "order": 1, "name": "Reader Experience", "description": "Cross-navigation for promises, orientation, engagement, evaluation, and payoff as experienced by a reader."},
    {"facetId": "wlearnfacet-structure-causality", "order": 2, "name": "Structure & Causality", "description": "Cross-navigation for architecture, causal dependency, state change, and consequence."},
    {"facetId": "wlearnfacet-time-pacing", "order": 3, "name": "Time & Pacing", "description": "Cross-navigation for chronology, duration, delay, rhythm, serialization, and momentum."},
    {"facetId": "wlearnfacet-information-revelation", "order": 4, "name": "Information & Revelation", "description": "Cross-navigation for knowledge boundaries, clues, gaps, exposition, secrecy, and discovery."},
    {"facetId": "wlearnfacet-voice-perspective", "order": 5, "name": "Voice & Perspective", "description": "Cross-navigation for narration, focalization, interiority, dialogue, register, and stylistic identity."},
    {"facetId": "wlearnfacet-agency-stakes", "order": 6, "name": "Agency & Stakes", "description": "Cross-navigation for motive, constraint, choice, cost, pressure, and consequence."},
    {"facetId": "wlearnfacet-relationships-power", "order": 7, "name": "Relationships & Power", "description": "Cross-navigation for trust, social roles, intimacy, status, institutions, and influence."},
    {"facetId": "wlearnfacet-emotion-empathy", "order": 8, "name": "Emotion & Empathy", "description": "Cross-navigation for affect, embodiment, understanding, concern, attachment, and judgment."},
    {"facetId": "wlearnfacet-systems-dynamics", "order": 9, "name": "Systems & Dynamics", "description": "Cross-navigation for feedback, emergence, interdependence, accumulation, resilience, and scale."},
    {"facetId": "wlearnfacet-culture-ethics", "order": 10, "name": "Culture & Ethics", "description": "Cross-navigation for belief, language, cultural logic, moral context, borrowing, and responsibility."},
    {"facetId": "wlearnfacet-evidence-diagnostics", "order": 11, "name": "Evidence & Diagnostics", "description": "Cross-navigation for observation, comparison, critique, testing, root cause, and demonstrated revision gain."},
    {"facetId": "wlearnfacet-ai-governance", "order": 12, "name": "AI Governance", "description": "Cross-navigation for AI evidence, reliability, workflow boundaries, voice preservation, and human authority."},
)


# Every source label is written here exactly as it appears in the pinned CSV.
# The value is (one primary family ID, explicitly declared secondary facet IDs).
# Empty tuples are valid, deliberate declarations; there is no inferred facet.
CURATED_ASSIGNMENTS: dict[str, tuple[str, tuple[str, ...]]] = {
    "Rhetorical design": ("wlearnfam-01-intent-reader-promise", ("wlearnfacet-reader-experience",)),
    "Causality": ("wlearnfam-02-architecture-causality", ("wlearnfacet-structure-causality",)),
    "Macro architecture": ("wlearnfam-02-architecture-causality", ("wlearnfacet-structure-causality",)),
    "Reader contract": ("wlearnfam-01-intent-reader-promise", ("wlearnfacet-reader-experience",)),
    "Thread architecture": ("wlearnfam-02-architecture-causality", ("wlearnfacet-structure-causality", "wlearnfacet-information-revelation")),
    "Turning points": ("wlearnfam-02-architecture-causality", ("wlearnfacet-structure-causality", "wlearnfacet-agency-stakes")),
    "Scene design": ("wlearnfam-03-scene-serial-momentum", ("wlearnfacet-structure-causality", "wlearnfacet-agency-stakes")),
    "Serialization and chaptering": ("wlearnfam-03-scene-serial-momentum", ("wlearnfacet-time-pacing", "wlearnfacet-reader-experience")),
    "Long-form architecture": ("wlearnfam-02-architecture-causality", ("wlearnfacet-structure-causality",)),
    "Theme and pattern": ("wlearnfam-02-architecture-causality", ("wlearnfacet-reader-experience",)),
    "Point of view": ("wlearnfam-04-perspective-consciousness-voice", ("wlearnfacet-voice-perspective", "wlearnfacet-information-revelation")),
    "Consciousness representation": ("wlearnfam-04-perspective-consciousness-voice", ("wlearnfacet-voice-perspective", "wlearnfacet-emotion-empathy")),
    "Narratorial reliability": ("wlearnfam-04-perspective-consciousness-voice", ("wlearnfacet-voice-perspective", "wlearnfacet-information-revelation")),
    "Time": ("wlearnfam-05-time-information-tension", ("wlearnfacet-time-pacing",)),
    "Time and pacing": ("wlearnfam-05-time-information-tension", ("wlearnfacet-time-pacing",)),
    "Time and pattern": ("wlearnfam-05-time-information-tension", ("wlearnfacet-time-pacing", "wlearnfacet-structure-causality")),
    "Narrative levels": ("wlearnfam-05-time-information-tension", ("wlearnfacet-information-revelation", "wlearnfacet-voice-perspective")),
    "Curiosity": ("wlearnfam-05-time-information-tension", ("wlearnfacet-information-revelation", "wlearnfacet-reader-experience")),
    "Information architecture": ("wlearnfam-05-time-information-tension", ("wlearnfacet-information-revelation", "wlearnfacet-structure-causality")),
    "Suspense": ("wlearnfam-05-time-information-tension", ("wlearnfacet-time-pacing", "wlearnfacet-reader-experience")),
    "Pacing": ("wlearnfam-05-time-information-tension", ("wlearnfacet-time-pacing", "wlearnfacet-reader-experience")),
    "Reader orientation": ("wlearnfam-05-time-information-tension", ("wlearnfacet-reader-experience", "wlearnfacet-information-revelation")),
    "Voice": ("wlearnfam-04-perspective-consciousness-voice", ("wlearnfacet-voice-perspective",)),
    "Reader-response design": ("wlearnfam-01-intent-reader-promise", ("wlearnfacet-reader-experience", "wlearnfacet-emotion-empathy")),
    "Motivation": ("wlearnfam-06-motivation-identity-pattern", ("wlearnfacet-agency-stakes",)),
    "Character architecture": ("wlearnfam-06-motivation-identity-pattern", ("wlearnfacet-agency-stakes", "wlearnfacet-structure-causality")),
    "Motivation science": ("wlearnfam-06-motivation-identity-pattern", ("wlearnfacet-agency-stakes", "wlearnfacet-relationships-power")),
    "Identity": ("wlearnfam-06-motivation-identity-pattern", ("wlearnfacet-voice-perspective",)),
    "Adaptive history": ("wlearnfam-06-motivation-identity-pattern", ("wlearnfacet-emotion-empathy",)),
    "Character arc": ("wlearnfam-07-agency-choice-arc", ("wlearnfacet-agency-stakes", "wlearnfacet-structure-causality")),
    "Agency": ("wlearnfam-07-agency-choice-arc", ("wlearnfacet-agency-stakes",)),
    "Agency and stakes": ("wlearnfam-07-agency-choice-arc", ("wlearnfacet-agency-stakes", "wlearnfacet-structure-causality")),
    "Complex motivation": ("wlearnfam-06-motivation-identity-pattern", ("wlearnfacet-agency-stakes", "wlearnfacet-emotion-empathy")),
    "Personality": ("wlearnfam-06-motivation-identity-pattern", ("wlearnfacet-relationships-power",)),
    "Relationships": ("wlearnfam-08-relationships-social-power", ("wlearnfacet-relationships-power", "wlearnfacet-emotion-empathy")),
    "Emotion and motivation": ("wlearnfam-09-emotion-empathy-bond", ("wlearnfacet-emotion-empathy", "wlearnfacet-agency-stakes")),
    "Behavioral pattern": ("wlearnfam-06-motivation-identity-pattern", ("wlearnfacet-systems-dynamics",)),
    "Group psychology": ("wlearnfam-08-relationships-social-power", ("wlearnfacet-relationships-power", "wlearnfacet-culture-ethics")),
    "Power and social dynamics": ("wlearnfam-08-relationships-social-power", ("wlearnfacet-relationships-power", "wlearnfacet-systems-dynamics")),
    "Moral psychology": ("wlearnfam-08-relationships-social-power", ("wlearnfacet-culture-ethics", "wlearnfacet-emotion-empathy")),
    "Social cognition": ("wlearnfam-08-relationships-social-power", ("wlearnfacet-relationships-power", "wlearnfacet-information-revelation")),
    "NPC behavior": ("wlearnfam-08-relationships-social-power", ("wlearnfacet-relationships-power", "wlearnfacet-systems-dynamics")),
    "Interiority": ("wlearnfam-04-perspective-consciousness-voice", ("wlearnfacet-voice-perspective", "wlearnfacet-emotion-empathy")),
    "Dialogue and social inference": ("wlearnfam-08-relationships-social-power", ("wlearnfacet-relationships-power", "wlearnfacet-voice-perspective")),
    "Dialogue": ("wlearnfam-08-relationships-social-power", ("wlearnfacet-relationships-power", "wlearnfacet-voice-perspective")),
    "Emotion rendering": ("wlearnfam-09-emotion-empathy-bond", ("wlearnfacet-emotion-empathy", "wlearnfacet-voice-perspective")),
    "Empathy design": ("wlearnfam-09-emotion-empathy-bond", ("wlearnfacet-emotion-empathy", "wlearnfacet-reader-experience")),
    "Reader engagement": ("wlearnfam-09-emotion-empathy-bond", ("wlearnfacet-reader-experience", "wlearnfacet-emotion-empathy")),
    "Reader-character bond": ("wlearnfam-09-emotion-empathy-bond", ("wlearnfacet-reader-experience", "wlearnfacet-emotion-empathy")),
    "Reader evaluation": ("wlearnfam-09-emotion-empathy-bond", ("wlearnfacet-reader-experience", "wlearnfacet-culture-ethics")),
    "Socially embedded character": ("wlearnfam-08-relationships-social-power", ("wlearnfacet-relationships-power", "wlearnfacet-systems-dynamics")),
    "Foundational framing": ("wlearnfam-10-world-dynamics-consequences", ("wlearnfacet-systems-dynamics", "wlearnfacet-structure-causality")),
    "Systems framing": ("wlearnfam-10-world-dynamics-consequences", ("wlearnfacet-systems-dynamics",)),
    "Coherence": ("wlearnfam-10-world-dynamics-consequences", ("wlearnfacet-systems-dynamics",)),
    "Narrative utility": ("wlearnfam-14-speculative-emergent-integration", ("wlearnfacet-structure-causality", "wlearnfacet-reader-experience")),
    "Information design": ("wlearnfam-14-speculative-emergent-integration", ("wlearnfacet-information-revelation", "wlearnfacet-reader-experience")),
    "Efficient plausibility": ("wlearnfam-14-speculative-emergent-integration", ("wlearnfacet-systems-dynamics", "wlearnfacet-reader-experience")),
    "Interdependence": ("wlearnfam-10-world-dynamics-consequences", ("wlearnfacet-systems-dynamics",)),
    "Feedback modeling": ("wlearnfam-10-world-dynamics-consequences", ("wlearnfacet-systems-dynamics", "wlearnfacet-structure-causality")),
    "Accumulation": ("wlearnfam-10-world-dynamics-consequences", ("wlearnfacet-systems-dynamics", "wlearnfacet-time-pacing")),
    "Time dynamics": ("wlearnfam-10-world-dynamics-consequences", ("wlearnfacet-systems-dynamics", "wlearnfacet-time-pacing")),
    "Intervention": ("wlearnfam-10-world-dynamics-consequences", ("wlearnfacet-systems-dynamics", "wlearnfacet-agency-stakes")),
    "Consequences": ("wlearnfam-10-world-dynamics-consequences", ("wlearnfacet-systems-dynamics", "wlearnfacet-structure-causality")),
    "Resilience": ("wlearnfam-10-world-dynamics-consequences", ("wlearnfacet-systems-dynamics", "wlearnfacet-agency-stakes")),
    "Scale": ("wlearnfam-10-world-dynamics-consequences", ("wlearnfacet-systems-dynamics",)),
    "Physical geography": ("wlearnfam-11-environment-population-place", ("wlearnfacet-systems-dynamics",)),
    "Environment": ("wlearnfam-11-environment-population-place", ("wlearnfacet-systems-dynamics",)),
    "Environment and population": ("wlearnfam-11-environment-population-place", ("wlearnfacet-systems-dynamics",)),
    "Population": ("wlearnfam-11-environment-population-place", ("wlearnfacet-systems-dynamics", "wlearnfacet-relationships-power")),
    "Economics": ("wlearnfam-12-economy-institutions-power", ("wlearnfacet-systems-dynamics", "wlearnfacet-relationships-power")),
    "Logistics and exchange": ("wlearnfam-12-economy-institutions-power", ("wlearnfacet-systems-dynamics",)),
    "Built systems": ("wlearnfam-12-economy-institutions-power", ("wlearnfacet-systems-dynamics",)),
    "Cities": ("wlearnfam-11-environment-population-place", ("wlearnfacet-systems-dynamics", "wlearnfacet-relationships-power")),
    "Governance": ("wlearnfam-12-economy-institutions-power", ("wlearnfacet-relationships-power", "wlearnfacet-systems-dynamics")),
    "Law": ("wlearnfam-12-economy-institutions-power", ("wlearnfacet-relationships-power", "wlearnfacet-culture-ethics")),
    "Institutions": ("wlearnfam-12-economy-institutions-power", ("wlearnfacet-relationships-power", "wlearnfacet-systems-dynamics")),
    "Political geography": ("wlearnfam-12-economy-institutions-power", ("wlearnfacet-relationships-power", "wlearnfacet-systems-dynamics")),
    "Culture": ("wlearnfam-13-culture-language-information-ethics", ("wlearnfacet-culture-ethics", "wlearnfacet-relationships-power")),
    "Belief systems": ("wlearnfam-13-culture-language-information-ethics", ("wlearnfacet-culture-ethics", "wlearnfacet-relationships-power")),
    "Linguistics": ("wlearnfam-13-culture-language-information-ethics", ("wlearnfacet-culture-ethics", "wlearnfacet-voice-perspective")),
    "Information systems": ("wlearnfam-13-culture-language-information-ethics", ("wlearnfacet-information-revelation", "wlearnfacet-relationships-power")),
    "Speculative systems": ("wlearnfam-14-speculative-emergent-integration", ("wlearnfacet-systems-dynamics", "wlearnfacet-agency-stakes")),
    "Progression systems": ("wlearnfam-14-speculative-emergent-integration", ("wlearnfacet-systems-dynamics", "wlearnfacet-agency-stakes")),
    "Interactive and emergent behavior": ("wlearnfam-14-speculative-emergent-integration", ("wlearnfacet-systems-dynamics", "wlearnfacet-agency-stakes")),
    "Research ethics": ("wlearnfam-13-culture-language-information-ethics", ("wlearnfacet-culture-ethics", "wlearnfacet-evidence-diagnostics")),
    "Narrative interface": ("wlearnfam-14-speculative-emergent-integration", ("wlearnfacet-structure-causality", "wlearnfacet-systems-dynamics")),
    "Core contract": ("wlearnfam-15-genre-contract-signals-hybrids", ("wlearnfacet-reader-experience",)),
    "Reader experience": ("wlearnfam-15-genre-contract-signals-hybrids", ("wlearnfacet-reader-experience", "wlearnfacet-emotion-empathy")),
    "Arc logic": ("wlearnfam-15-genre-contract-signals-hybrids", ("wlearnfacet-structure-causality", "wlearnfacet-reader-experience")),
    "Endings": ("wlearnfam-15-genre-contract-signals-hybrids", ("wlearnfacet-reader-experience", "wlearnfacet-structure-causality")),
    "Tropes": ("wlearnfam-15-genre-contract-signals-hybrids", ("wlearnfacet-reader-experience", "wlearnfacet-structure-causality")),
    "Innovation": ("wlearnfam-15-genre-contract-signals-hybrids", ("wlearnfacet-reader-experience",)),
    "Hybrid genres": ("wlearnfam-15-genre-contract-signals-hybrids", ("wlearnfacet-reader-experience", "wlearnfacet-structure-causality")),
    "Hybrid diagnostics": ("wlearnfam-15-genre-contract-signals-hybrids", ("wlearnfacet-evidence-diagnostics", "wlearnfacet-reader-experience")),
    "Signaling": ("wlearnfam-15-genre-contract-signals-hybrids", ("wlearnfacet-reader-experience", "wlearnfacet-information-revelation")),
    "Science fiction": ("wlearnfam-16-genre-experience-patterns", ("wlearnfacet-systems-dynamics", "wlearnfacet-reader-experience")),
    "Fantasy": ("wlearnfam-16-genre-experience-patterns", ("wlearnfacet-systems-dynamics", "wlearnfacet-reader-experience")),
    "Romance": ("wlearnfam-16-genre-experience-patterns", ("wlearnfacet-relationships-power", "wlearnfacet-emotion-empathy")),
    "Mystery": ("wlearnfam-16-genre-experience-patterns", ("wlearnfacet-information-revelation", "wlearnfacet-evidence-diagnostics")),
    "Thriller": ("wlearnfam-16-genre-experience-patterns", ("wlearnfacet-time-pacing", "wlearnfacet-agency-stakes")),
    "Horror": ("wlearnfam-16-genre-experience-patterns", ("wlearnfacet-emotion-empathy", "wlearnfacet-agency-stakes")),
    "Progression fantasy": ("wlearnfam-16-genre-experience-patterns", ("wlearnfacet-systems-dynamics", "wlearnfacet-agency-stakes")),
    "LitRPG": ("wlearnfam-16-genre-experience-patterns", ("wlearnfacet-systems-dynamics", "wlearnfacet-reader-experience")),
    "Web fiction and serialization": ("wlearnfam-16-genre-experience-patterns", ("wlearnfacet-time-pacing", "wlearnfacet-reader-experience")),
    "Cozy and slice of life": ("wlearnfam-16-genre-experience-patterns", ("wlearnfacet-emotion-empathy", "wlearnfacet-reader-experience")),
    "Literary fiction": ("wlearnfam-16-genre-experience-patterns", ("wlearnfacet-information-revelation", "wlearnfacet-voice-perspective")),
    "Comedy": ("wlearnfam-16-genre-experience-patterns", ("wlearnfacet-time-pacing", "wlearnfacet-reader-experience")),
    "Tragedy": ("wlearnfam-16-genre-experience-patterns", ("wlearnfacet-structure-causality", "wlearnfacet-emotion-empathy")),
    "Cross-cultural subgenres": ("wlearnfam-16-genre-experience-patterns", ("wlearnfacet-culture-ethics", "wlearnfacet-reader-experience")),
    "Revision sequencing": ("wlearnfam-17-revision-diagnosis-priorities", ("wlearnfacet-evidence-diagnostics", "wlearnfacet-structure-causality")),
    "Metacognition": ("wlearnfam-17-revision-diagnosis-priorities", ("wlearnfacet-evidence-diagnostics",)),
    "Global diagnosis": ("wlearnfam-17-revision-diagnosis-priorities", ("wlearnfacet-evidence-diagnostics", "wlearnfacet-reader-experience")),
    "Whole-book structure": ("wlearnfam-18-structural-continuity-revision", ("wlearnfacet-structure-causality", "wlearnfacet-evidence-diagnostics")),
    "Structural externalization": ("wlearnfam-18-structural-continuity-revision", ("wlearnfacet-structure-causality", "wlearnfacet-evidence-diagnostics")),
    "Structural editing": ("wlearnfam-18-structural-continuity-revision", ("wlearnfacet-structure-causality", "wlearnfacet-evidence-diagnostics")),
    "Diagnosis": ("wlearnfam-17-revision-diagnosis-priorities", ("wlearnfacet-evidence-diagnostics",)),
    "Prioritization": ("wlearnfam-17-revision-diagnosis-priorities", ("wlearnfacet-evidence-diagnostics",)),
    "Debugging": ("wlearnfam-17-revision-diagnosis-priorities", ("wlearnfacet-evidence-diagnostics", "wlearnfacet-structure-causality")),
    "Structural revision": ("wlearnfam-18-structural-continuity-revision", ("wlearnfacet-structure-causality", "wlearnfacet-reader-experience")),
    "Setup and revelation": ("wlearnfam-18-structural-continuity-revision", ("wlearnfacet-information-revelation", "wlearnfacet-structure-causality")),
    "Character revision": ("wlearnfam-18-structural-continuity-revision", ("wlearnfacet-agency-stakes", "wlearnfacet-structure-causality")),
    "Scene diagnostics": ("wlearnfam-18-structural-continuity-revision", ("wlearnfacet-structure-causality", "wlearnfacet-evidence-diagnostics")),
    "Reader investment": ("wlearnfam-18-structural-continuity-revision", ("wlearnfacet-reader-experience", "wlearnfacet-agency-stakes")),
    "Continuity": ("wlearnfam-18-structural-continuity-revision", ("wlearnfacet-time-pacing", "wlearnfacet-systems-dynamics")),
    "Beta-reader evidence": ("wlearnfam-19-reader-evidence-dialogue-style", ("wlearnfacet-reader-experience", "wlearnfacet-evidence-diagnostics")),
    "Worldbuilding and information": ("wlearnfam-18-structural-continuity-revision", ("wlearnfacet-information-revelation", "wlearnfacet-systems-dynamics")),
    "Dialogue revision": ("wlearnfam-19-reader-evidence-dialogue-style", ("wlearnfacet-voice-perspective", "wlearnfacet-evidence-diagnostics")),
    "Style revision": ("wlearnfam-19-reader-evidence-dialogue-style", ("wlearnfacet-voice-perspective", "wlearnfacet-evidence-diagnostics")),
    "Style diagnostics": ("wlearnfam-19-reader-evidence-dialogue-style", ("wlearnfacet-voice-perspective", "wlearnfacet-evidence-diagnostics")),
    "Line and scene editing": ("wlearnfam-19-reader-evidence-dialogue-style", ("wlearnfacet-voice-perspective", "wlearnfacet-structure-causality")),
    "Feedback synthesis": ("wlearnfam-19-reader-evidence-dialogue-style", ("wlearnfacet-reader-experience", "wlearnfacet-evidence-diagnostics")),
    "Reflective practice": ("wlearnfam-17-revision-diagnosis-priorities", ("wlearnfacet-evidence-diagnostics",)),
    "Critique": ("wlearnfam-19-reader-evidence-dialogue-style", ("wlearnfacet-evidence-diagnostics", "wlearnfacet-reader-experience")),
    "Assessment": ("wlearnfam-19-reader-evidence-dialogue-style", ("wlearnfacet-evidence-diagnostics",)),
    "Process reliability": ("wlearnfam-20-ai-governed-completion", ("wlearnfacet-evidence-diagnostics",)),
    "Completion": ("wlearnfam-20-ai-governed-completion", ("wlearnfacet-evidence-diagnostics", "wlearnfacet-reader-experience")),
    "AI governance": ("wlearnfam-20-ai-governed-completion", ("wlearnfacet-ai-governance", "wlearnfacet-evidence-diagnostics")),
    "AI reliability": ("wlearnfam-20-ai-governed-completion", ("wlearnfacet-ai-governance", "wlearnfacet-evidence-diagnostics")),
    "AI and workflow control": ("wlearnfam-20-ai-governed-completion", ("wlearnfacet-ai-governance", "wlearnfacet-evidence-diagnostics")),
    "AI risks": ("wlearnfam-20-ai-governed-completion", ("wlearnfacet-ai-governance", "wlearnfacet-voice-perspective")),
}


# Filled after the public v1 projection is frozen. Any source or curator change
# must append a new taxonomy version rather than silently changing this digest.
EXPECTED_TAXONOMY_SHA256 = "ffaaaee56c2d0578c8a28df51df959974be319dab46516e08cfefa2eb9b6f55b"


class SubdeckTaxonomyError(ValueError):
    """A source, curation, membership, or replay contract failed closed."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "subdeck_taxonomy_invalid",
        details: dict[str, Any] | None = None,
    ):
        super().__init__(message)
        self.code = code
        self.details = details or {}

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": str(self), "details": copy.deepcopy(self.details)}


def _digest(value: Any) -> str:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _without_digest(value: Mapping[str, Any], field: str) -> dict[str, Any]:
    result = copy.deepcopy(dict(value))
    result.pop(field, None)
    return result


def _catalog_source_uri() -> str:
    return f"hapa-source://wisdom-card-catalog/sha256-{CATALOG_SHA256}"


def _verify_catalog(root: Path) -> bytes:
    path = root / CATALOG_FILE_NAME
    if not path.is_file():
        raise SubdeckTaxonomyError(
            "The pinned Wisdom Card catalog is missing",
            code="subdeck_taxonomy_source_missing",
            details={"fileName": CATALOG_FILE_NAME},
        )
    raw = path.read_bytes()
    actual_sha256 = hashlib.sha256(raw).hexdigest()
    if actual_sha256 != CATALOG_SHA256 or len(raw) != CATALOG_BYTE_COUNT:
        raise SubdeckTaxonomyError(
            "The pinned Wisdom Card catalog drifted",
            code="subdeck_taxonomy_source_drift",
            details={
                "fileName": CATALOG_FILE_NAME,
                "expectedSha256": CATALOG_SHA256,
                "actualSha256": actual_sha256,
                "expectedByteCount": CATALOG_BYTE_COUNT,
                "actualByteCount": len(raw),
            },
        )
    return raw


def _read_rows(raw: bytes) -> list[dict[str, str]]:
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline=""))
    fields = reader.fieldnames or []
    missing = [column for column in CATALOG_COLUMNS if column not in fields]
    if missing:
        raise SubdeckTaxonomyError(
            "The catalog is missing fields required by the learning taxonomy",
            code="subdeck_taxonomy_source_shape_drift",
            details={"missingFields": missing},
        )
    return [
        {column: (row.get(column) or "").strip() for column in CATALOG_COLUMNS}
        for row in reader
    ]


def _validate_definitions() -> None:
    track_ids = [item["trackId"] for item in LEARNING_TRACKS]
    family_ids = [item["familyId"] for item in LEARNING_FAMILIES]
    facet_ids = [item["facetId"] for item in SECONDARY_FACETS]
    expected_orders = {
        "tracks": list(range(1, EXPECTED_TRACK_COUNT + 1)),
        "families": list(range(1, EXPECTED_FAMILY_COUNT + 1)),
        "facets": list(range(1, EXPECTED_FACET_COUNT + 1)),
    }
    actual_orders = {
        "tracks": [item["order"] for item in LEARNING_TRACKS],
        "families": [item["order"] for item in LEARNING_FAMILIES],
        "facets": [item["order"] for item in SECONDARY_FACETS],
    }
    if (
        len(track_ids) != EXPECTED_TRACK_COUNT
        or len(set(track_ids)) != len(track_ids)
        or len(family_ids) != EXPECTED_FAMILY_COUNT
        or len(set(family_ids)) != len(family_ids)
        or len(facet_ids) != EXPECTED_FACET_COUNT
        or len(set(facet_ids)) != len(facet_ids)
        or actual_orders != expected_orders
    ):
        raise SubdeckTaxonomyError(
            "The frozen learning definitions contain a count, ID, or order error",
            code="subdeck_taxonomy_definition_drift",
            details={"actualOrders": actual_orders, "expectedOrders": expected_orders},
        )
    unknown_tracks = sorted(
        {item["trackId"] for item in LEARNING_FAMILIES} - set(track_ids)
    )
    if unknown_tracks:
        raise SubdeckTaxonomyError(
            "A learning family names an unknown track",
            code="subdeck_taxonomy_unknown_track",
            details={"trackIds": unknown_tracks},
        )
    declared_families = set(family_ids)
    declared_facets = set(facet_ids)
    unknown_families = sorted(
        {family_id for family_id, _ in CURATED_ASSIGNMENTS.values()} - declared_families
    )
    unknown_facets = sorted(
        {
            facet_id
            for _, facets in CURATED_ASSIGNMENTS.values()
            for facet_id in facets
        }
        - declared_facets
    )
    duplicate_facets = sorted(
        label
        for label, (_, facets) in CURATED_ASSIGNMENTS.items()
        if len(facets) != len(set(facets))
    )
    if unknown_families or unknown_facets or duplicate_facets:
        raise SubdeckTaxonomyError(
            "A curated assignment contains an unknown or duplicate navigation target",
            code="subdeck_taxonomy_assignment_definition_invalid",
            details={
                "unknownFamilyIds": unknown_families,
                "unknownFacetIds": unknown_facets,
                "duplicateFacetLabels": duplicate_facets,
            },
        )


def _source_projection(rows: Sequence[Mapping[str, str]]) -> tuple[list[str], dict[str, dict[str, Any]], list[dict[str, Any]]]:
    card_ids = [row["Card ID"] for row in rows]
    if len(rows) != EXPECTED_CARD_COUNT or len(set(card_ids)) != EXPECTED_CARD_COUNT:
        raise SubdeckTaxonomyError(
            "The catalog Card count or identity set drifted",
            code="subdeck_taxonomy_card_count_drift",
            details={"cardCount": len(rows), "distinctCardIdCount": len(set(card_ids))},
        )
    exact_labels: list[str] = []
    by_label: dict[str, dict[str, Any]] = {}
    card_source: list[dict[str, Any]] = []
    for row_number, row in enumerate(rows, start=2):
        card_id = row["Card ID"]
        deck = row["Deck"]
        label = row["Subdeck"]
        if not card_id or not deck or not label:
            raise SubdeckTaxonomyError(
                "A catalog Card lacks an identity, Deck, or exact Subdeck label",
                code="subdeck_taxonomy_source_value_missing",
                details={"catalogRowNumber": row_number},
            )
        if label not in by_label:
            exact_labels.append(label)
            by_label[label] = {
                "sourceOrdinal": len(exact_labels),
                "catalogRowNumbers": [],
                "cardIds": [],
                "sourceDeckLabels": [],
            }
        projection = by_label[label]
        projection["catalogRowNumbers"].append(row_number)
        projection["cardIds"].append(card_id)
        if deck not in projection["sourceDeckLabels"]:
            projection["sourceDeckLabels"].append(deck)
        card_source.append(
            {
                "cardOrdinal": row_number - 1,
                "catalogRowNumber": row_number,
                "cardId": card_id,
                "cardName": row["Card Name"],
                "sourceDeckLabel": deck,
                "exactSubdeckLabel": label,
            }
        )
    if len(exact_labels) != EXPECTED_SUBDECK_COUNT:
        raise SubdeckTaxonomyError(
            "The exact source Subdeck count drifted",
            code="subdeck_taxonomy_subdeck_count_drift",
            details={"expected": EXPECTED_SUBDECK_COUNT, "actual": len(exact_labels)},
        )
    curated_labels = set(CURATED_ASSIGNMENTS)
    source_labels = set(exact_labels)
    if curated_labels != source_labels:
        raise SubdeckTaxonomyError(
            "The frozen curation has orphan or unknown exact Subdeck labels",
            code="subdeck_taxonomy_assignment_coverage_invalid",
            details={
                "orphanSourceLabels": sorted(source_labels - curated_labels),
                "unknownCuratedLabels": sorted(curated_labels - source_labels),
            },
        )
    return exact_labels, by_label, card_source


def _entry_with_digest(entry: dict[str, Any], field: str) -> dict[str, Any]:
    result = copy.deepcopy(entry)
    result[field] = _digest(result)
    return result


def build_subdeck_taxonomy(source_root: str | Path = DEFAULT_SOURCE_ROOT) -> dict[str, Any]:
    """Build the frozen public learning taxonomy from the pinned source catalog."""

    root = Path(source_root).expanduser().resolve()
    if not root.is_dir():
        raise SubdeckTaxonomyError(
            "The learning-taxonomy source root is unavailable",
            code="subdeck_taxonomy_root_missing",
            details={"configured": True},
        )
    _validate_definitions()
    raw = _verify_catalog(root)
    rows = _read_rows(raw)
    exact_labels, source_by_label, card_source = _source_projection(rows)

    family_defs = {item["familyId"]: item for item in LEARNING_FAMILIES}
    facet_defs = {item["facetId"]: item for item in SECONDARY_FACETS}
    family_assignments: dict[str, list[str]] = defaultdict(list)
    family_cards: dict[str, list[str]] = defaultdict(list)
    facet_assignments: dict[str, list[str]] = defaultdict(list)
    facet_cards: dict[str, list[str]] = defaultdict(list)
    assignment_ids_by_label: dict[str, str] = {}
    assignments: list[dict[str, Any]] = []

    for label in exact_labels:
        source = source_by_label[label]
        primary_family_id, secondary_facet_ids = CURATED_ASSIGNMENTS[label]
        family = family_defs[primary_family_id]
        assignment_id = f"wsubdeck-{source['sourceOrdinal']:03d}"
        assignment_ids_by_label[label] = assignment_id
        source_projection = {
            "exactSubdeckLabel": label,
            "sourceOrdinal": source["sourceOrdinal"],
            "catalogRowNumbers": source["catalogRowNumbers"],
            "cardIds": source["cardIds"],
            "sourceDeckLabels": source["sourceDeckLabels"],
        }
        assignment = {
            "schemaVersion": ASSIGNMENT_SCHEMA_VERSION,
            "assignmentId": assignment_id,
            "sourceOrdinal": source["sourceOrdinal"],
            "exactSubdeckLabel": label,
            "exactSubdeckLabelSha256": hashlib.sha256(label.encode("utf-8")).hexdigest(),
            "sourceDeckLabels": source["sourceDeckLabels"],
            "catalogRowNumbers": source["catalogRowNumbers"],
            "cardIds": source["cardIds"],
            "sourceProjectionSha256": _digest(source_projection),
            "primaryFamilyId": primary_family_id,
            "secondaryFacetIds": list(secondary_facet_ids),
            "placementBasis": "manual-agent-assisted-review-of-all-140-exact-subdecks-and-their-card-claims",
            "rationaleCode": f"primary-outcome-{primary_family_id}",
            "rationale": (
                f"The origin-writer curator placed the exact source Subdeck label “{label}” "
                f"in {family['name']} because {family['placementRationale']}. Secondary facets "
                "are explicit cross-navigation only."
            ),
            "curatorId": "hapa-wisdom-studio:wis-012-curation",
            "curatedAt": TAXONOMY_REVIEWED_AT,
            "truthStatus": "curator-classified-primary-family-preserving-exact-source-subdeck",
            "assignmentSha256": "",
        }
        assignment["assignmentSha256"] = _digest(_without_digest(assignment, "assignmentSha256"))
        assignments.append(assignment)
        family_assignments[primary_family_id].append(assignment_id)
        for card_id in source["cardIds"]:
            if card_id not in family_cards[primary_family_id]:
                family_cards[primary_family_id].append(card_id)
        for facet_id in secondary_facet_ids:
            facet_assignments[facet_id].append(assignment_id)
            for card_id in source["cardIds"]:
                if card_id not in facet_cards[facet_id]:
                    facet_cards[facet_id].append(card_id)

    tracks: list[dict[str, Any]] = []
    for definition in LEARNING_TRACKS:
        family_ids = [
            family["familyId"]
            for family in LEARNING_FAMILIES
            if family["trackId"] == definition["trackId"]
        ]
        assignment_ids = [
            assignment["assignmentId"]
            for assignment in assignments
            if assignment["primaryFamilyId"] in family_ids
        ]
        card_ids = list(
            dict.fromkeys(
                card_id
                for assignment in assignments
                if assignment["primaryFamilyId"] in family_ids
                for card_id in assignment["cardIds"]
            )
        )
        tracks.append(
            _entry_with_digest(
                {
                    "schemaVersion": TRACK_SCHEMA_VERSION,
                    **definition,
                    "familyIds": family_ids,
                    "exactSubdeckCount": len(assignment_ids),
                    "assignmentIds": assignment_ids,
                    "cardCount": len(card_ids),
                    "cardIds": card_ids,
                    "truthStatus": "curator-defined-learning-navigation-not-catalog-field",
                },
                "trackSha256",
            )
        )

    families: list[dict[str, Any]] = []
    for definition in LEARNING_FAMILIES:
        family_id = definition["familyId"]
        assignment_ids = family_assignments[family_id]
        labels = [
            assignment["exactSubdeckLabel"]
            for assignment in assignments
            if assignment["assignmentId"] in assignment_ids
        ]
        public_definition = {key: value for key, value in definition.items() if key != "placementRationale"}
        families.append(
            _entry_with_digest(
                {
                    "schemaVersion": FAMILY_SCHEMA_VERSION,
                    **public_definition,
                    "exactSubdeckCount": len(labels),
                    "exactSubdeckLabels": labels,
                    "assignmentIds": assignment_ids,
                    "cardCount": len(family_cards[family_id]),
                    "cardIds": family_cards[family_id],
                    "truthStatus": "curator-defined-learning-navigation-not-catalog-field",
                },
                "familySha256",
            )
        )

    facets: list[dict[str, Any]] = []
    for definition in SECONDARY_FACETS:
        facet_id = definition["facetId"]
        assignment_ids = facet_assignments[facet_id]
        labels = [
            assignment["exactSubdeckLabel"]
            for assignment in assignments
            if assignment["assignmentId"] in assignment_ids
        ]
        facets.append(
            _entry_with_digest(
                {
                    "schemaVersion": FACET_SCHEMA_VERSION,
                    **definition,
                    "exactSubdeckCount": len(labels),
                    "exactSubdeckLabels": labels,
                    "assignmentIds": assignment_ids,
                    "cardCount": len(facet_cards[facet_id]),
                    "cardIds": facet_cards[facet_id],
                    "truthStatus": "curator-defined-secondary-cross-navigation-not-catalog-field",
                },
                "facetSha256",
            )
        )

    assignment_by_label = {item["exactSubdeckLabel"]: item for item in assignments}
    card_mappings: list[dict[str, Any]] = []
    for source in card_source:
        assignment = assignment_by_label[source["exactSubdeckLabel"]]
        mapping = {
            "schemaVersion": CARD_MAPPING_SCHEMA_VERSION,
            **source,
            "assignmentId": assignment_ids_by_label[source["exactSubdeckLabel"]],
            "primaryFamilyId": assignment["primaryFamilyId"],
            "secondaryFacetIds": assignment["secondaryFacetIds"],
            "truthStatus": "exact-card-subdeck-projection-with-separate-curator-navigation",
        }
        card_mappings.append(_entry_with_digest(mapping, "mappingSha256"))

    source_manifest = {
        "schemaVersion": "hapa.wisdom-subdeck-source-manifest.v1",
        "sourceId": "hapa-wisdom-card-catalog-v0.1",
        "sourceUri": _catalog_source_uri(),
        "custodyFileName": CATALOG_FILE_NAME,
        "catalogVersion": "0.1",
        "catalogSha256": CATALOG_SHA256,
        "byteCount": CATALOG_BYTE_COUNT,
        "sourceField": "Subdeck",
        "cardCount": len(rows),
        "exactSubdeckCount": len(exact_labels),
        "exactSubdeckSequenceSha256": _digest(exact_labels),
        "cardProjectionSha256": _digest(card_source),
        "truthStatus": "verified-pinned-source-projection",
        "manifestSha256": "",
    }
    source_manifest["manifestSha256"] = _digest(
        _without_digest(source_manifest, "manifestSha256")
    )

    family_card_occurrences = sum(len(item["cardIds"]) for item in families)
    document = {
        "schemaVersion": TAXONOMY_SCHEMA_VERSION,
        "taxonomyId": TAXONOMY_ID,
        "taxonomyVersion": TAXONOMY_VERSION,
        "title": "Hapa Wisdom Card Subdeck Learning Taxonomy",
        "reviewedAt": TAXONOMY_REVIEWED_AT,
        "purpose": "A deterministic learning-navigation layer over every exact Wisdom Card Subdeck label and Card.",
        "truthBoundary": {
            "sourceClaim": "Only exact Subdeck labels, Deck labels, Card identities, row order, and source digests are catalog claims.",
            "curatedNavigation": "Tracks, primary learning families, secondary facets, order, descriptions, and rationales are explicit origin-writer curation.",
            "semanticRewrite": "No source label, Card claim, protocol, advice, relationship, or semantic content is altered, normalized away, merged, or replaced.",
            "consumerBoundary": "Hapa Wisdom Studio retains authoring custody; Hapa Anvil and other nodes may consume this immutable envelope but do not become its source authority.",
            "truthStatus": "source-facts-separated-from-curator-navigation",
        },
        "curation": {
            "curatorId": "hapa-wisdom-studio:wis-012-curation",
            "curatorName": "Hapa Wisdom Studio",
            "curatorType": "agent-assisted-origin-writer-curation",
            "method": "manual exhaustive classification of all 140 exact source Subdeck labels after review of their 160 Card claims and protocols",
            "reviewStatus": "frozen-origin-writer-v1",
            "correctionPolicy": "append-a-new-version-never-rewrite-v1",
            "reviewedAt": TAXONOMY_REVIEWED_AT,
        },
        "sourceManifest": source_manifest,
        "tracks": tracks,
        "families": families,
        "secondaryFacets": facets,
        "assignments": assignments,
        "cardMappings": card_mappings,
        "countAudit": {
            "cardCount": len(card_mappings),
            "exactSubdeckCount": len(assignments),
            "primaryAssignmentCount": len(assignments),
            "orphanExactSubdeckCount": 0,
            "duplicatePrimaryAssignmentCount": 0,
            "unknownCuratedLabelCount": 0,
            "trackCount": len(tracks),
            "familyCount": len(families),
            "secondaryFacetCount": len(facets),
            "familyCardOccurrenceCount": family_card_occurrences,
            "familyPartitionCardCount": len({card_id for item in families for card_id in item["cardIds"]}),
            "sourceOrderPreserved": True,
        },
        "integrity": "verified",
        "taxonomySha256": "",
    }
    document["taxonomySha256"] = _digest(_without_digest(document, "taxonomySha256"))
    return document


def _entry_digests_valid(document: Mapping[str, Any]) -> bool:
    try:
        source_manifest = document["sourceManifest"]
        if source_manifest["manifestSha256"] != _digest(
            _without_digest(source_manifest, "manifestSha256")
        ):
            return False
        collections = (
            (document["tracks"], "trackSha256"),
            (document["families"], "familySha256"),
            (document["secondaryFacets"], "facetSha256"),
            (document["assignments"], "assignmentSha256"),
            (document["cardMappings"], "mappingSha256"),
        )
        return all(
            entry[digest_field] == _digest(_without_digest(entry, digest_field))
            for entries, digest_field in collections
            for entry in entries
        )
    except (KeyError, TypeError):
        return False


def _membership_valid(document: Mapping[str, Any]) -> bool:
    try:
        assignments = document["assignments"]
        mappings = document["cardMappings"]
        labels = [item["exactSubdeckLabel"] for item in assignments]
        assignment_ids = [item["assignmentId"] for item in assignments]
        card_ids = [item["cardId"] for item in mappings]
        by_assignment = {item["assignmentId"]: item for item in assignments}
        family_ids = {item["familyId"] for item in document["families"]}
        facet_ids = {item["facetId"] for item in document["secondaryFacets"]}
        if (
            len(labels) != EXPECTED_SUBDECK_COUNT
            or len(set(labels)) != len(labels)
            or len(set(assignment_ids)) != len(assignment_ids)
            or len(card_ids) != EXPECTED_CARD_COUNT
            or len(set(card_ids)) != len(card_ids)
        ):
            return False
        for assignment in assignments:
            if assignment["primaryFamilyId"] not in family_ids:
                return False
            if len(assignment["secondaryFacetIds"]) != len(set(assignment["secondaryFacetIds"])):
                return False
            if not set(assignment["secondaryFacetIds"]).issubset(facet_ids):
                return False
        for mapping in mappings:
            assignment = by_assignment.get(mapping["assignmentId"])
            if not assignment:
                return False
            if (
                mapping["exactSubdeckLabel"] != assignment["exactSubdeckLabel"]
                or mapping["primaryFamilyId"] != assignment["primaryFamilyId"]
                or mapping["secondaryFacetIds"] != assignment["secondaryFacetIds"]
                or mapping["cardId"] not in assignment["cardIds"]
            ):
                return False
        if {card_id for item in document["families"] for card_id in item["cardIds"]} != set(card_ids):
            return False
        return True
    except (KeyError, TypeError):
        return False


class SubdeckTaxonomy:
    """Read-only exact-label curriculum and deterministic replay verifier."""

    def __init__(self, source_root: str | Path = DEFAULT_SOURCE_ROOT):
        self._source_root = Path(source_root).expanduser().resolve()
        self._document = build_subdeck_taxonomy(self._source_root)
        actual = self._document["taxonomySha256"]
        if EXPECTED_TAXONOMY_SHA256 and actual != EXPECTED_TAXONOMY_SHA256:
            raise SubdeckTaxonomyError(
                "The frozen v1 Subdeck learning taxonomy drifted; append a new version instead",
                code="subdeck_taxonomy_projection_drift",
                details={"expectedTaxonomySha256": EXPECTED_TAXONOMY_SHA256, "actualTaxonomySha256": actual},
            )
        self._tracks = {item["trackId"]: item for item in self._document["tracks"]}
        self._families = {item["familyId"]: item for item in self._document["families"]}
        self._facets = {item["facetId"]: item for item in self._document["secondaryFacets"]}
        self._assignments_by_id = {item["assignmentId"]: item for item in self._document["assignments"]}
        self._assignments_by_label = {item["exactSubdeckLabel"]: item for item in self._document["assignments"]}
        self._cards = {item["cardId"]: item for item in self._document["cardMappings"]}

    def document(self) -> dict[str, Any]:
        return copy.deepcopy(self._document)

    def track(self, track_id: str) -> dict[str, Any]:
        item = self._tracks.get(track_id)
        if item is None:
            raise SubdeckTaxonomyError("Unknown learning track ID", code="subdeck_taxonomy_track_unknown", details={"trackId": track_id})
        return copy.deepcopy(item)

    def family(self, family_id: str) -> dict[str, Any]:
        item = self._families.get(family_id)
        if item is None:
            raise SubdeckTaxonomyError("Unknown learning family ID", code="subdeck_taxonomy_family_unknown", details={"familyId": family_id})
        return copy.deepcopy(item)

    def facet(self, facet_id: str) -> dict[str, Any]:
        item = self._facets.get(facet_id)
        if item is None:
            raise SubdeckTaxonomyError("Unknown secondary learning facet ID", code="subdeck_taxonomy_facet_unknown", details={"facetId": facet_id})
        return copy.deepcopy(item)

    def assignment(self, exact_subdeck_label: str) -> dict[str, Any]:
        item = self._assignments_by_label.get(exact_subdeck_label)
        if item is None:
            raise SubdeckTaxonomyError(
                "Unknown exact Subdeck label; lookup is exact and has no fuzzy fallback",
                code="subdeck_taxonomy_label_unknown",
                details={"exactSubdeckLabel": exact_subdeck_label},
            )
        return copy.deepcopy(item)

    def card_mapping(self, card_id: str) -> dict[str, Any]:
        item = self._cards.get(card_id)
        if item is None:
            raise SubdeckTaxonomyError("Unknown Wisdom Card ID", code="subdeck_taxonomy_card_unknown", details={"cardId": card_id})
        return copy.deepcopy(item)

    def replay(self, supplied: Mapping[str, Any] | None = None) -> dict[str, Any]:
        candidate = copy.deepcopy(dict(supplied)) if supplied is not None else self.document()
        rebuilt = build_subdeck_taxonomy(self._source_root)
        supplied_digest = str(candidate.get("taxonomySha256") or "")
        computed_digest = _digest(_without_digest(candidate, "taxonomySha256"))
        entry_digests_valid = _entry_digests_valid(candidate)
        membership_valid = _membership_valid(candidate)
        document_matches_rebuild = candidate == rebuilt
        deterministic = bool(
            supplied_digest
            and supplied_digest == computed_digest
            and computed_digest == rebuilt["taxonomySha256"]
            and (not EXPECTED_TAXONOMY_SHA256 or computed_digest == EXPECTED_TAXONOMY_SHA256)
            and entry_digests_valid
            and membership_valid
            and document_matches_rebuild
        )
        return {
            "schemaVersion": REPLAY_SCHEMA_VERSION,
            "taxonomyId": TAXONOMY_ID,
            "taxonomyVersion": TAXONOMY_VERSION,
            "sourceIntegrity": "verified",
            "suppliedTaxonomySha256": supplied_digest,
            "computedTaxonomySha256": computed_digest,
            "rebuiltTaxonomySha256": rebuilt["taxonomySha256"],
            "pinnedTaxonomySha256": EXPECTED_TAXONOMY_SHA256,
            "sourceManifestSha256": rebuilt["sourceManifest"]["manifestSha256"],
            "entryDigestsValid": entry_digests_valid,
            "membershipAuditValid": membership_valid,
            "documentMatchesRebuild": document_matches_rebuild,
            "deterministic": deterministic,
        }

    def assert_replay(self, supplied: Mapping[str, Any] | None = None) -> dict[str, Any]:
        replay = self.replay(supplied)
        if not replay["deterministic"]:
            raise SubdeckTaxonomyError(
                "The Subdeck learning taxonomy failed deterministic replay",
                code="subdeck_taxonomy_replay_failed",
                details=replay,
            )
        return replay
