from __future__ import annotations

import copy
import csv
import hashlib
from pathlib import Path
from typing import Any, Iterable


REGISTRY_SCHEMA_VERSION = "hapa.activation-bundle-registry.v1"
QUERY_SCHEMA_VERSION = "hapa.activation-bundle-query.v1"
RETRIEVAL_SCHEMA_VERSION = "hapa.activation-bundle-retrieval.v1"

DEFAULT_SOURCE_ROOT = Path("/Users/calderwong/Desktop/boba-tea-strum-set")

SOURCE_FILE_SPECS = (
    ("deep-research-report.md", "4861c1310066fb85ae54520aefabca261d091601a66e576c16df5ea182707009", 46162),
    ("deep-research-report (1).md", "147c2f05fbacc3e1cc498d69668f845b7238c7e7736bf3207f87bf340516cac6", 50753),
    ("deep-research-report (2).md", "066ffee61b12036b0cca9b8a38a8f1905d8b1fb935299a7a548ddadb3a2ea01c", 26122),
    ("deep-research-report (3).md", "4861c1310066fb85ae54520aefabca261d091601a66e576c16df5ea182707009", 46162),
    ("deep-research-report (4).md", "aeb4c83f33333acef1b4ceb2da545b14cd79a3b3dfd42c0dfbeda91de6d387e4", 39415),
    ("deep-research-report (5).md", "a47e581bf2501b8e03478ac48ce114cc27a35790b0cbadf3611dc66dc358daf1", 43660),
    ("deep-research-report (6).md", "231d04de7711e90bbf573bfff6c81a8bd1e191a89fe12210178240152f71ae1d", 42345),
    ("hapa_card_catalog.csv", "ee629749684d290889165e2fcda94b96ac0a904b8b7882a8cc4a0147c445dd08", 226939),
    ("hapa_continuous_improvement_framework.md", "1604e159ffaeb50fc3c5140189a7c2f7559486e8bb39120e6d270d47b272ea87", 31116),
)

SOURCE_FILE_COUNT = 9
SOURCE_BYTE_COUNT = 552674
UNIQUE_SOURCE_DIGEST_COUNT = 8
RESEARCH_REPORT_FILE_COUNT = 7
UNIQUE_RESEARCH_REPORT_DIGEST_COUNT = 6
CATALOG_CARD_COUNT = 160
CATALOG_COLUMN_COUNT = 19
CATALOG_DEPENDENCY_EDGE_COUNT = 278
DEPENDENCY_SCC_COUNT = 26
DEPENDENCY_SCC_CARD_COUNT = 80
SOURCE_CLAIMED_BUNDLE_COUNT = 26
VERIFIED_BUNDLE_COUNT = 0
LABEL_ONLY_BUNDLE_COUNT = 3

FRAMEWORK_FILE = "hapa_continuous_improvement_framework.md"
CATALOG_FILE = "hapa_card_catalog.csv"
FRAMEWORK_SHA256 = SOURCE_FILE_SPECS[-1][1]
CATALOG_SHA256 = SOURCE_FILE_SPECS[-2][1]

SOURCE_LOCATORS = (
    {
        "locatorId": "activation-bundle-count-claim",
        "lineStart": 5,
        "lineEnd": 5,
        "lineSha256": "e0c721e7d22af51e66626ee0e9146f4b26e419508d4fcf33f52f1694e3b69859",
        "exactText": "**Compatible card catalog:** Hapa Card Catalog v0.1 (160 cards, 26 activation bundles)  ",
    },
    {
        "locatorId": "activation-bundle-labels",
        "lineStart": 665,
        "lineEnd": 665,
        "lineSha256": "0bfc876c2554cac8feb8957f42506e848790e477d25218c85105444a9f7e8b94",
        "exactText": "Candidate bundles: Scene/Chapter Review, Reader Engagement and Pacing, Worldbuilding in a Scene.",
    },
    {
        "locatorId": "activation-bundle-example-card-roles",
        "lineStart": 669,
        "lineEnd": 671,
        "lineSha256": "524fa28a7f7380cb20190bd01a13afc7bf134a8970f4dfe8e5a01eda0dae8dd7",
        "exactText": (
            "1. **Primary — WLD-042, Narrative Integration: Event Requires Location.**\n"
            "2. **Companion — NAR-009, Scene Purpose / Yield.**\n"
            "3. **Sentinel — REV-023, Voice Preservation Test.**"
        ),
    },
)

ROLE_VALUES = ("primary", "companion", "sentinel")
OPERATIONAL_STATUSES = ("verified-source", "curator-approved")
PROHIBITED_FALLBACKS = ("dependency-scc", "lexical-card-matching", "example-adjacency")


class ActivationBundleSourceAuditError(ValueError):
    """The pinned source corpus no longer matches the audited evidence."""

    def __init__(self, message: str, *, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.code = "activation_bundle_source_drift"
        self.details = details or {}

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": str(self), "details": copy.deepcopy(self.details)}


def _sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _sha256_text(value: str) -> str:
    return _sha256_bytes(value.encode("utf-8"))


def _cyclic_dependency_diagnostics(rows: list[dict[str, str]]) -> dict[str, int]:
    graph: dict[str, list[str]] = {}
    for row in rows:
        card_id = row["Card ID"].strip()
        graph[card_id] = [
            value.strip()
            for value in row["Dependencies"].split(";")
            if value.strip() and value.strip().casefold() != "none"
        ]

    index = 0
    indices: dict[str, int] = {}
    lowlinks: dict[str, int] = {}
    stack: list[str] = []
    on_stack: set[str] = set()
    components: list[list[str]] = []

    def visit(card_id: str) -> None:
        nonlocal index
        indices[card_id] = index
        lowlinks[card_id] = index
        index += 1
        stack.append(card_id)
        on_stack.add(card_id)
        for target in graph[card_id]:
            if target not in indices:
                visit(target)
                lowlinks[card_id] = min(lowlinks[card_id], lowlinks[target])
            elif target in on_stack:
                lowlinks[card_id] = min(lowlinks[card_id], indices[target])
        if lowlinks[card_id] != indices[card_id]:
            return
        component: list[str] = []
        while True:
            target = stack.pop()
            on_stack.remove(target)
            component.append(target)
            if target == card_id:
                break
        components.append(component)

    for card_id in sorted(graph):
        if card_id not in indices:
            visit(card_id)

    cyclic = [
        component
        for component in components
        if len(component) > 1 or component[0] in graph[component[0]]
    ]
    return {
        "dependencyEdgeCount": sum(len(targets) for targets in graph.values()),
        "cyclicSccCount": len(cyclic),
        "cardsInCyclicSccs": sum(len(component) for component in cyclic),
    }


def verify_source_corpus(source_root: str | Path = DEFAULT_SOURCE_ROOT) -> dict[str, Any]:
    """Verify every audited source file and return immutable audit facts."""

    root = Path(source_root).expanduser().resolve()
    if not root.is_dir():
        raise ActivationBundleSourceAuditError("The audited source folder is missing", details={"path": str(root)})

    expected_names = [item[0] for item in SOURCE_FILE_SPECS]
    actual_names = sorted(path.name for path in root.iterdir() if path.is_file())
    if sorted(expected_names) != actual_names:
        raise ActivationBundleSourceAuditError(
            "The audited source inventory changed",
            details={"expected": sorted(expected_names), "actual": actual_names},
        )

    files: list[dict[str, Any]] = []
    for file_name, expected_digest, expected_bytes in SOURCE_FILE_SPECS:
        path = root / file_name
        raw = path.read_bytes()
        actual_digest = _sha256_bytes(raw)
        if actual_digest != expected_digest or len(raw) != expected_bytes:
            raise ActivationBundleSourceAuditError(
                "An audited source file changed",
                details={
                    "path": str(path),
                    "expectedSha256": expected_digest,
                    "actualSha256": actual_digest,
                    "expectedByteCount": expected_bytes,
                    "actualByteCount": len(raw),
                },
            )
        files.append({
            "fileName": file_name,
            "path": str(path),
            "sha256": expected_digest,
            "byteCount": expected_bytes,
        })

    framework_path = root / FRAMEWORK_FILE
    framework_lines = framework_path.read_text(encoding="utf-8").splitlines()
    locators: list[dict[str, Any]] = []
    for expected in SOURCE_LOCATORS:
        exact_text = "\n".join(framework_lines[expected["lineStart"] - 1:expected["lineEnd"]])
        if exact_text != expected["exactText"] or _sha256_text(exact_text) != expected["lineSha256"]:
            raise ActivationBundleSourceAuditError(
                "An activation-bundle source locator changed",
                details={"locatorId": expected["locatorId"], "actualText": exact_text},
            )
        locators.append({
            "locatorId": expected["locatorId"],
            "path": str(framework_path),
            "sourceSha256": FRAMEWORK_SHA256,
            "lineStart": expected["lineStart"],
            "lineEnd": expected["lineEnd"],
            "lineSha256": expected["lineSha256"],
        })

    catalog_path = root / CATALOG_FILE
    with catalog_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        columns = list(reader.fieldnames or [])
        rows = list(reader)
    if len(columns) != CATALOG_COLUMN_COUNT or len(rows) != CATALOG_CARD_COUNT:
        raise ActivationBundleSourceAuditError(
            "The audited Card catalog counts changed",
            details={"columnCount": len(columns), "cardCount": len(rows)},
        )
    if any("bundle" in column.casefold() for column in columns):
        raise ActivationBundleSourceAuditError(
            "The source catalog now contains a bundle field and requires a new audit",
            details={"columns": columns},
        )
    graph = _cyclic_dependency_diagnostics(rows)
    expected_graph = {
        "dependencyEdgeCount": CATALOG_DEPENDENCY_EDGE_COUNT,
        "cyclicSccCount": DEPENDENCY_SCC_COUNT,
        "cardsInCyclicSccs": DEPENDENCY_SCC_CARD_COUNT,
    }
    if graph != expected_graph:
        raise ActivationBundleSourceAuditError(
            "The audited dependency graph counts changed",
            details={"expected": expected_graph, "actual": graph},
        )

    research_paths = [root / item[0] for item in SOURCE_FILE_SPECS if item[0].startswith("deep-research-report")]
    if any("bundle" in path.read_text(encoding="utf-8").casefold() for path in research_paths):
        raise ActivationBundleSourceAuditError(
            "A research report now contains bundle evidence and requires a new audit"
        )

    return {
        "sourceRoot": str(root),
        "fileCount": SOURCE_FILE_COUNT,
        "byteCount": SOURCE_BYTE_COUNT,
        "uniqueContentDigestCount": UNIQUE_SOURCE_DIGEST_COUNT,
        "researchReportFileCount": RESEARCH_REPORT_FILE_COUNT,
        "uniqueResearchReportDigestCount": UNIQUE_RESEARCH_REPORT_DIGEST_COUNT,
        "files": files,
        "locators": locators,
        "catalog": {
            "path": str(catalog_path),
            "sha256": CATALOG_SHA256,
            "version": "0.1",
            "cardCount": CATALOG_CARD_COUNT,
            "columnCount": CATALOG_COLUMN_COUNT,
            "bundleColumnCount": 0,
        },
        "dependencyGraphDiagnostics": {
            **graph,
            "classification": "excluded-non-bundle-diagnostic",
            "eligibleForBundleRetrieval": False,
        },
        "integrity": "verified",
    }


def _provenance(source_root: Path, locator_id: str) -> list[dict[str, Any]]:
    locator = next(item for item in SOURCE_LOCATORS if item["locatorId"] == locator_id)
    return [{
        "locatorId": locator_id,
        "path": str(source_root / FRAMEWORK_FILE),
        "sourceSha256": FRAMEWORK_SHA256,
        "lineStart": locator["lineStart"],
        "lineEnd": locator["lineEnd"],
        "lineSha256": locator["lineSha256"],
    }]


def _bundle(source_root: Path, bundle_id: str, name: str, source_order: int) -> dict[str, Any]:
    return {
        "bundleId": bundle_id,
        "name": name,
        "sourceOrder": source_order,
        "status": "label-only-source",
        "activation": {
            "unitTypes": [],
            "developmentStages": [],
            "genreTags": [],
            "symptomTags": [],
            "requiredEvidence": [],
            "authorityRequirements": [],
        },
        "members": [],
        "roleEligibility": {"status": "unresolved", "allowedRoles": []},
        "provenance": _provenance(source_root, "activation-bundle-labels"),
        "ambiguities": [
            "The source names this candidate bundle but supplies no membership mapping.",
            "The source supplies no bundle-specific Primary, Companion, or Sentinel eligibility.",
        ],
    }


def build_registry_document(source_root: str | Path = DEFAULT_SOURCE_ROOT) -> dict[str, Any]:
    root = Path(source_root).expanduser().resolve()
    source_audit = verify_source_corpus(root)
    bundles = [
        _bundle(root, "scene-chapter-review", "Scene/Chapter Review", 1),
        _bundle(root, "reader-engagement-and-pacing", "Reader Engagement and Pacing", 2),
        _bundle(root, "worldbuilding-in-a-scene", "Worldbuilding in a Scene", 3),
    ]
    return {
        "schemaVersion": REGISTRY_SCHEMA_VERSION,
        "registryId": "hapa-wisdom-activation-bundles",
        "status": "source-incomplete",
        "sourceAudit": source_audit,
        "countAudit": {
            "sourceClaimedBundles": SOURCE_CLAIMED_BUNDLE_COUNT,
            "verifiedBundles": VERIFIED_BUNDLE_COUNT,
            "labelOnlyBundles": LABEL_ONLY_BUNDLE_COUNT,
            "membershipMappings": 0,
            "roleEligibilityMappings": 0,
            "exampleCandidateBundleLabels": 3,
            "exampleSelectedCards": 3,
        },
        "routingPolicy": {
            "operationalStatuses": list(OPERATIONAL_STATUSES),
            "unknownBundlePolicy": "fail-closed",
            "partiallyOperationalRequestPolicy": "fail-closed",
            "membershipInference": "forbidden",
            "prohibitedFallbacks": list(PROHIBITED_FALLBACKS),
        },
        "bundles": bundles,
        "examples": [{
            "exampleId": "progression-fantasy-checkpoint",
            "candidateBundleIds": [item["bundleId"] for item in bundles],
            "selectedCards": [
                {"cardId": "WLD-042", "role": "primary"},
                {"cardId": "NAR-009", "role": "companion"},
                {"cardId": "REV-023", "role": "sentinel"},
            ],
            "bundleMembershipAttribution": "not-stated",
            "membershipInference": "forbidden",
            "provenance": _provenance(root, "activation-bundle-example-card-roles"),
        }],
        "truthBoundary": (
            "The framework claims 26 activation bundles, but this corpus proves only three labels and one "
            "unattributed example selection. No Card membership or bundle-specific role eligibility is source-backed."
        ),
    }


class ActivationBundleRegistry:
    """Source-audited bundle discovery with fail-closed Card retrieval."""

    def __init__(self, source_root: str | Path = DEFAULT_SOURCE_ROOT):
        self._document = build_registry_document(source_root)
        self._by_id = {item["bundleId"]: item for item in self._document["bundles"]}

    def document(self) -> dict[str, Any]:
        return copy.deepcopy(self._document)

    def query(self, text: str | None = None, *, status: str | None = None) -> dict[str, Any]:
        """Query registry labels only; never search Cards or infer membership."""

        needle = (text or "").strip().casefold()
        bundles = [
            item
            for item in self._document["bundles"]
            if (not needle or needle in item["bundleId"].casefold() or needle in item["name"].casefold())
            and (status is None or item["status"] == status)
        ]
        bundles.sort(key=lambda item: (item["sourceOrder"], item["bundleId"]))
        return {
            "schemaVersion": QUERY_SCHEMA_VERSION,
            "query": text or "",
            "statusFilter": status,
            "count": len(bundles),
            "bundles": copy.deepcopy(bundles),
            "cards": [],
            "membershipInference": "forbidden",
            "fallbackUsed": False,
            "fallbackSources": [],
        }

    def retrieve(self, bundle_ids: Iterable[str] | str, *, role: str | None = None) -> dict[str, Any]:
        """Retrieve explicit verified memberships or return a zero-Card failure document."""

        raw_ids: list[Any] = [bundle_ids] if isinstance(bundle_ids, str) else list(bundle_ids)
        invalid_ids = [value for value in raw_ids if not isinstance(value, str) or not value.strip()]
        normalized = {value.strip() for value in raw_ids if isinstance(value, str) and value.strip()}
        resolved = sorted(
            (self._by_id[bundle_id] for bundle_id in normalized if bundle_id in self._by_id),
            key=lambda item: (item["sourceOrder"], item["bundleId"]),
        )
        unknown = sorted(bundle_id for bundle_id in normalized if bundle_id not in self._by_id)
        requested = [item["bundleId"] for item in resolved] + unknown
        response: dict[str, Any] = {
            "schemaVersion": RETRIEVAL_SCHEMA_VERSION,
            "requestedBundleIds": requested,
            "requestedRole": role,
            "resolvedBundleIds": [item["bundleId"] for item in resolved],
            "unknownBundleIds": unknown,
            "bundles": copy.deepcopy(resolved),
            "cards": [],
            "cardCount": 0,
            "membershipInference": "forbidden",
            "fallbackUsed": False,
            "fallbackSources": [],
            "prohibitedFallbacks": list(PROHIBITED_FALLBACKS),
        }

        if invalid_ids:
            response.update({
                "status": "unavailable",
                "code": "bundle_id_invalid",
                "message": "Bundle IDs must be non-empty strings; retrieval failed closed.",
            })
            return response
        if role is not None and role not in ROLE_VALUES:
            response.update({
                "status": "unavailable",
                "code": "bundle_role_invalid",
                "message": "Role must be primary, companion, or sentinel; retrieval failed closed.",
            })
            return response
        if not requested:
            response.update({
                "status": "unavailable",
                "code": "bundle_required",
                "message": "At least one explicit bundle ID is required; retrieval failed closed.",
            })
            return response
        if unknown:
            response.update({
                "status": "unavailable",
                "code": "bundle_unknown",
                "message": "One or more bundle IDs are not present in the source-audited registry; no fallback was used.",
            })
            return response

        non_operational = [item["bundleId"] for item in resolved if item["status"] not in OPERATIONAL_STATUSES]
        if non_operational:
            response.update({
                "status": "unavailable",
                "code": "bundle_not_operational",
                "nonOperationalBundleIds": non_operational,
                "message": "Named source bundles have no verified memberships or role eligibility; zero Cards were returned.",
            })
            return response

        cards: dict[str, dict[str, Any]] = {}
        for bundle in resolved:
            members = sorted(bundle["members"], key=lambda item: (item["ordinal"], item["cardId"]))
            for member in members:
                if role is not None and role not in member["eligibleRoles"]:
                    continue
                card_id = member["cardId"]
                if card_id not in cards:
                    cards[card_id] = {
                        "cardId": card_id,
                        "cardRevisionId": member["cardRevisionId"],
                        "eligibleRoles": list(member["eligibleRoles"]),
                        "bundleIds": [],
                        "ordinal": member["ordinal"],
                    }
                cards[card_id]["bundleIds"].append(bundle["bundleId"])
        ordered_cards = sorted(cards.values(), key=lambda item: (item["ordinal"], item["cardId"]))
        response.update({
            "status": "operational",
            "code": "ok",
            "message": "Verified explicit bundle memberships were retrieved.",
            "cards": ordered_cards,
            "cardCount": len(ordered_cards),
        })
        return response
