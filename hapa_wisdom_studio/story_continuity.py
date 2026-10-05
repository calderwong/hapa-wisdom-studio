"""Typed, replayable writing stewardship over the existing Foundry event log.

Reader sequence, personal experience and local clocks are distinct axes. No
provider, external fetch, inferred canon, background worker or second database.
"""
from __future__ import annotations

import copy
import difflib
import json
import math
from dataclasses import dataclass

from .db import json_load
from .story_foundry import StoryFoundry, FoundryError, AUTHORITY, digest, text_digest, fields, identifier, record, text

SCHEMA = "hapa.story-continuity.v1"
KINDS = {"continuity-edition", "continuity-wiki", "continuity-event", "continuity-scene-checkpoint", "continuity-review-manifest"}
WIKI_TYPES = {"character", "place", "skill", "mechanic", "term", "faction", "culture", "economy", "item"}
STATE_FIELDS = {"xp", "level", "skills", "cultivation", "inventory", "relationships", "attributes", "mastery", "resources", "prepared", "conditions", "knowledge", "promises", "embodiment", "availability"}
RECORD_KEYS = ("id", "type", "title", "content", "status", "order", "fields", "links")


def kind(r):
    value = r.get("fields", {}).get("kind")
    return value if isinstance(value, str) else None


def data(r):
    return r["fields"]["continuity"]


def record_digest(r):
    return digest(record({k: r[k] for k in RECORD_KEYS if k in r}))


def natural(value, name, minimum=1):
    if type(value) is not int or not minimum <= value <= 10**12:
        raise FoundryError(f"{name} must be a bounded integer >= {minimum}")
    return value


def array(value, name, maximum=2000):
    if not isinstance(value, list) or len(value) > maximum:
        raise FoundryError(f"{name} must be a bounded array")
    return value


def ids(value, name):
    array(value, name)
    for v in value:
        identifier(v, name)
    if len(set(value)) != len(value):
        raise FoundryError(f"{name} contains duplicate identifiers")


def reader(value):
    fields(value, {"book", "chapter", "scene"})
    return tuple(natural(value[k], k) for k in ("book", "chapter", "scene"))


def number(value):
    return type(value) in {int, float} and math.isfinite(value)


def evidence(value):
    array(value, "evidence", 100)
    for e in value:
        fields(e, {"recordId", "contentDigest", "quote"})
        identifier(e["recordId"], "evidence record")
        text(e["contentDigest"], "contentDigest", 64)
        text(e["quote"], "evidence quote", 20000)


def _validate_state(value):
    fields(value, set(), STATE_FIELDS)
    for key, v in value.items():
        if key in {"xp", "level"}:
            if v is not None:
                natural(v, key, 0 if key == "xp" else 1)
        elif not isinstance(v, dict):
            raise FoundryError(f"Initial {key} must be a JSON object")


def validate_record(r):
    """Strict syntax. Semantic diagnostics are evaluated against the project."""
    k = kind(r)
    if k not in KINDS:
        # Legacy Foundry records already use a freeform continuity field. Only
        # the five explicit namespaced kinds opt into this typed contract.
        return
    expected_types = {"lore", "character"} if k == "continuity-wiki" else {"lore"} if k == "continuity-event" else {"plan"}
    if r["type"] not in expected_types: raise FoundryError("Continuity kind requires its documented Foundry record type")
    d = r["fields"].get("continuity")
    common = {"schemaVersion"} | (set() if k == "continuity-edition" else {"editionId"})
    required = {
        "continuity-edition": {"mode", "completionGate", "books"},
        "continuity-wiki": {"wikiType", "validFrom", "validUntil", "sourceRecordIds", "references"},
        "continuity-event": {"reader", "coordinates", "participants", "causes", "definitions", "deltas", "evidence"},
        "continuity-scene-checkpoint": {"reader", "chapterId", "chapterDigest", "eventIds", "introducedIds", "usedIds", "status"},
        "continuity-review-manifest": {"book", "chapterDigests", "seriesDigests", "cards", "assessments", "macroSynthesis", "status"},
    }[k]
    fields(d, common | required, {"initialState", "forkOf", "effectiveEventId", "disclosedAt"} if k == "continuity-wiki" else {"seriesRecordIds"} if k == "continuity-edition" else ())
    if d["schemaVersion"] != SCHEMA:
        raise FoundryError("Unsupported continuity schema")
    if "editionId" in d:
        identifier(d["editionId"], "editionId")
    if k == "continuity-edition":
        if not isinstance(d["mode"], str) or d["mode"] not in {"rehearsal", "tracked"} or type(d["completionGate"]) is not bool:
            raise FoundryError("Edition mode or completion gate invalid")
        if d["mode"] == "rehearsal" and d["completionGate"]:
            raise FoundryError("Rehearsal editions cannot gate manuscript completion")
        ids(d.get("seriesRecordIds", []), "seriesRecordIds")
        array(d["books"], "books", 1000)
        if not d["books"]:
            raise FoundryError("An edition must declare at least one book")
        books, chapters = [], []
        for b in d["books"]:
            fields(b, {"book", "chapterIds"}); natural(b["book"], "book")
            ids(b["chapterIds"], "chapterIds"); books.append(b["book"]); chapters.extend(b["chapterIds"])
        if len(set(books)) != len(books) or len(set(chapters)) != len(chapters):
            raise FoundryError("Edition book numbers and chapter membership must be unique")
    elif k == "continuity-wiki":
        if not isinstance(d["wikiType"], str) or d["wikiType"] not in WIKI_TYPES:
            raise FoundryError("Unknown wiki type")
        start = reader(d["validFrom"])
        if "disclosedAt" in d: reader(d["disclosedAt"])
        if d["validUntil"] is not None and reader(d["validUntil"]) <= start:
            raise FoundryError("Wiki validity ends after its beginning (exclusive)")
        ids(d["sourceRecordIds"], "sourceRecordIds"); ids(d["references"], "references")
        if "effectiveEventId" in d and d["effectiveEventId"] is not None: identifier(d["effectiveEventId"], "effectiveEventId")
        if "initialState" in d or "forkOf" in d:
            if d["wikiType"] != "character" or {"initialState", "forkOf"} <= set(d):
                raise FoundryError("Only characters have one initial state or one fork origin")
        if "initialState" in d:
            _validate_state(d["initialState"])
        if "forkOf" in d:
            fields(d["forkOf"], {"characterId", "eventId"})
            for key, value in d["forkOf"].items(): identifier(value, key)
    elif k == "continuity-event":
        reader(d["reader"])
        c = d["coordinates"]
        fields(c, {"continuumId", "worldId", "timelineId", "placeId", "localTime"}, {"clockId", "referenceFrameId", "geo"})
        for extra in ("clockId", "referenceFrameId"):
            if c.get(extra) is not None: identifier(c[extra], extra)
        if c.get("geo") is not None:
            fields(c["geo"], {"frameId", "axes", "units"})
            identifier(c["geo"]["frameId"], "geo frameId")
            if not isinstance(c["geo"]["axes"], dict) or not 1 <= len(c["geo"]["axes"]) <= 10 or any(v is not None and not number(v) for v in c["geo"]["axes"].values()): raise FoundryError("Geo axes must be finite coordinates or unknown")
            if not isinstance(c["geo"]["units"], dict) or set(c["geo"]["axes"]) != set(c["geo"]["units"]): raise FoundryError("Geo units must name each axis")
            for unit in c["geo"]["units"].values(): text(unit, "axis unit", 100)
        for key in ("continuumId", "worldId", "timelineId", "placeId"):
            if c[key] is not None: identifier(c[key], key)
        fields(c["localTime"], {"label", "value", "unit"}, {"uncertainty", "interval"})
        t = c["localTime"]
        text(t["label"], "localTime.label", 1000, empty=True)
        if t["value"] is not None and not number(t["value"]): raise FoundryError("Local time must be finite or unknown")
        if t["unit"] is not None: text(t["unit"], "localTime.unit", 100)
        if t.get("uncertainty") is not None and (not number(t["uncertainty"]) or t["uncertainty"] < 0): raise FoundryError("Clock uncertainty must be nonnegative")
        if t.get("interval") is not None:
            if not isinstance(t["interval"], list) or len(t["interval"]) != 2 or any(not number(v) for v in t["interval"]) or t["interval"][0] > t["interval"][1]: raise FoundryError("Clock interval must be ordered finite bounds")
        if t["value"] is not None and t["unit"] is None: raise FoundryError("Known local time requires an explicit unit")
        array(d["participants"], "participants", 1000)
        seen = set()
        for p in d["participants"]:
            fields(p, {"characterId", "sequence"}, {"elapsed"}); identifier(p["characterId"], "characterId"); natural(p["sequence"], "subjective sequence")
            if p.get("elapsed") is not None:
                fields(p["elapsed"], {"value", "unit"})
                if p["elapsed"]["value"] is not None and (not number(p["elapsed"]["value"]) or p["elapsed"]["value"] < 0): raise FoundryError("Subjective elapsed time must be nonnegative or unknown")
                text(p["elapsed"]["unit"], "elapsed unit", 100)
            if p["characterId"] in seen: raise FoundryError("Duplicate event participant")
            seen.add(p["characterId"])
        ids(d["causes"], "causes"); ids(d["definitions"], "definitions"); evidence(d["evidence"])
        array(d["deltas"], "deltas", 1000)
        for change in d["deltas"]:
            fields(change, {"characterId", "field", "op", "key", "expected", "value", "reason", "evidence"}, {"mechanicRecordId", "mechanicDigest"})
            if ("mechanicRecordId" in change) != ("mechanicDigest" in change): raise FoundryError("Mechanic source needs both record ID and digest")
            if "mechanicRecordId" in change:
                identifier(change["mechanicRecordId"], "mechanicRecordId"); text(change["mechanicDigest"], "mechanicDigest", 64)
            identifier(change["characterId"], "delta characterId")
            if change["characterId"] not in seen: raise FoundryError("A delta must belong to an event participant")
            if not isinstance(change["field"], str) or not isinstance(change["op"], str) or change["field"] not in STATE_FIELDS or change["op"] not in {"set", "increment", "remove"}:
                raise FoundryError("Unknown character state field or delta operation")
            if change["field"] in {"xp", "level"}:
                if change["key"] is not None or change["op"] == "remove": raise FoundryError("XP/level use a scalar set or increment")
                natural(change["value"], change["field"], 0 if change["op"] == "set" and change["field"] == "xp" else -10**12 if change["op"] == "increment" else 1)
            else:
                identifier(change["key"], "state key")
                if change["op"] == "increment" and not number(change["value"]): raise FoundryError("Increment requires a finite number")
                if change["op"] == "remove" and change["value"] is not None: raise FoundryError("Remove value must be null")
            text(change["reason"], "delta reason"); evidence(change["evidence"])
    elif k == "continuity-scene-checkpoint":
        reader(d["reader"]); identifier(d["chapterId"], "chapterId"); text(d["chapterDigest"], "chapterDigest", 64)
        for key in ("eventIds", "introducedIds", "usedIds"): ids(d[key], key)
        if not isinstance(d["status"], str) or d["status"] not in {"draft", "ready"}: raise FoundryError("Unknown scene checkpoint status")
    else:
        natural(d["book"], "book")
        for key in ("chapterDigests", "seriesDigests"):
            if not isinstance(d[key], dict) or len(d[key]) > 10000: raise FoundryError("Snapshot pins must be a bounded object")
            for rid, pin in d[key].items(): identifier(rid, "snapshot record"); text(pin, "snapshot digest", 64)
        array(d["cards"], "cards", 160)
        if len(d["cards"]) != 160: raise FoundryError("A review manifest pins exactly 160 Wisdom Cards")
        card_ids = []
        for pin in d["cards"]:
            fields(pin, {"cardId", "revisionId", "contractDigest"})
            identifier(pin["cardId"], "cardId"); identifier(pin["revisionId"], "Card revision"); text(pin["contractDigest"], "contractDigest", 64)
            card_ids.append(pin["cardId"])
        if len(set(card_ids)) != 160: raise FoundryError("Review Card IDs must be unique")
        array(d["assessments"], "assessments", 320)
        seen = set()
        for a in d["assessments"]:
            fields(a, {"cardId", "scope", "diagnosis", "priority", "recommendedAction", "preserveNote", "successTest", "disposition", "dispositionReason", "evidence"}, {"applicability", "strength", "concern", "counterevidence", "evidenceGap"})
            if "applicability" in a and a["applicability"] not in ("active", "not-applicable", "insufficient-evidence"): raise FoundryError("Invalid Card applicability")
            for extra in ("strength", "concern", "evidenceGap"):
                if extra in a: text(a[extra], extra, empty=True)
            if "counterevidence" in a: evidence(a["counterevidence"])
            if a["cardId"] not in card_ids or not isinstance(a["scope"], str) or a["scope"] not in {"book", "series"}: raise FoundryError("Assessment must name a pinned Card and book/series scope")
            pair = a["cardId"], a["scope"]
            if pair in seen: raise FoundryError("Duplicate Card scope assessment")
            seen.add(pair)
            if not isinstance(a["priority"], str) or a["priority"] not in {"high", "medium", "low", "deferred"}: raise FoundryError("Invalid qualitative priority")
            if not isinstance(a["disposition"], str) or a["disposition"] not in {"pending", "applied", "declined", "deferred", "not-applicable"}: raise FoundryError("Unknown action disposition")
            for key in ("diagnosis", "recommendedAction", "preserveNote", "successTest", "dispositionReason"): text(a[key], key, empty=True)
            evidence(a["evidence"])
        text(d["macroSynthesis"], "macroSynthesis", 100000, empty=True)
        if not isinstance(d["status"], str) or d["status"] not in {"pending", "ready"}: raise FoundryError("Unknown review manifest status")


def selected(records, edition_id=None):
    return {key: r for key, r in records.items() if kind(r) in KINDS and (edition_id is None or r["id"] == edition_id or data(r).get("editionId") == edition_id)}


def issue(code, record_id, message):
    return {"code": code, "recordId": record_id, "message": message}


def _evidence_issues(refs, records, owner):
    problems = []
    for e in refs:
        source = records.get(e["recordId"])
        if not source or text_digest(source["content"]) != e["contentDigest"] or source["content"].count(e["quote"]) != 1:
            problems.append(issue("evidence-stale-or-ambiguous", owner, "Evidence must match one exact quotation in the current pinned source."))
    return problems


def visible(r, cut):
    if cut is None: return True
    d = data(r)
    if kind(r) in {"continuity-event", "continuity-scene-checkpoint"}: return reader(d["reader"]) <= cut
    if kind(r) == "continuity-wiki": return reader(d["validFrom"]) <= cut and (d["validUntil"] is None or cut < reader(d["validUntil"]))
    return kind(r) == "continuity-edition"


def _graph_issues(records):
    """Causal DAG plus explicit subjective edges; dates never create edges."""
    typed = selected(records)
    problems, edges, sequences = [], {}, {}
    for rid, r in typed.items():
        d, k = data(r), kind(r)
        if k != "continuity-edition":
            edition = records.get(d["editionId"])
            if not edition or kind(edition) != "continuity-edition": problems.append(issue("edition-undefined", rid, "Edition record does not exist."))
        if k == "continuity-edition":
            for ref in d.get("seriesRecordIds", []):
                if ref not in records: problems.append(issue("series-context-undefined", rid, "Declared series context does not exist."))
            for b in d["books"]:
                for cid in b["chapterIds"]:
                    if cid not in records or records[cid]["type"] != "chapter": problems.append(issue("chapter-undefined", rid, f"Undefined chapter {cid}."))
        if k == "continuity-wiki":
            if d.get("effectiveEventId") is not None:
                anchor = records.get(d["effectiveEventId"])
                if not anchor or kind(anchor) != "continuity-event" or data(anchor)["editionId"] != d["editionId"]: problems.append(issue("wiki-effective-event-undefined", rid, "Fictional validity event must exist in the same edition."))
            for target in d["sourceRecordIds"] + d["references"]:
                if target not in records: problems.append(issue("wiki-reference-undefined", rid, f"Undefined reference {target}."))
            if "forkOf" in d:
                fork = d["forkOf"]; base, event = records.get(fork["characterId"]), records.get(fork["eventId"])
                if (not base or kind(base) != "continuity-wiki" or data(base)["wikiType"] != "character" or data(base)["editionId"] != d["editionId"] or not event or kind(event) != "continuity-event" or data(event)["editionId"] != d["editionId"] or not any(p["characterId"] == fork["characterId"] for p in data(event)["participants"])):
                    problems.append(issue("fork-origin-invalid", rid, "Fork must pin a source character's event in the same edition."))
                elif reader(data(event)["reader"]) > reader(d["validFrom"]): problems.append(issue("fork-origin-future", rid, "A fork origin cannot disclose a later reader event."))
        if k != "continuity-event": continue
        edges[rid] = set()
        for p in d["participants"]:
            target = records.get(p["characterId"])
            if not target or kind(target) != "continuity-wiki" or data(target)["wikiType"] != "character" or data(target)["editionId"] != d["editionId"]:
                problems.append(issue("character-undefined", rid, f"Undefined edition character {p['characterId']}."))
            key = d["editionId"], p["characterId"]
            bucket = sequences.setdefault(key, {})
            if p["sequence"] in bucket: problems.append(issue("subjective-sequence-conflict", rid, "Two events claim the same participant subjective sequence."))
            bucket[p["sequence"]] = rid
        for cause in d["causes"]:
            prior = records.get(cause)
            if not prior or kind(prior) != "continuity-event" or data(prior)["editionId"] != d["editionId"]:
                problems.append(issue("cause-undefined", rid, f"Undefined same-edition cause {cause}."))
            else: edges[rid].add(cause)
    for r in typed.values():
        if kind(r) == "continuity-wiki" and "forkOf" in data(r):
            for event_id in sequences.get((data(r)["editionId"], r["id"]), {}).values():
                if data(r)["forkOf"]["eventId"] in edges: edges[event_id].add(data(r)["forkOf"]["eventId"])
    for bucket in sequences.values():
        ordered = [bucket[n] for n in sorted(bucket)]
        for before, after in zip(ordered, ordered[1:]): edges[after].add(before)
    remaining = {rid: set(parents) for rid, parents in edges.items()}
    done = set()
    while remaining:
        ready = {rid for rid, parents in remaining.items() if parents <= done}
        if not ready:
            problems.append(issue("causal-cycle", sorted(remaining)[0], "Directed causal and subjective constraints form a cycle.")); break
        done.update(ready)
        for rid in ready: del remaining[rid]
    return problems


def replay_state(records, edition_id, character_id, cut=None, sequence=None, _stack=None):
    character = records.get(character_id)
    if not character or kind(character) != "continuity-wiki" or data(character)["wikiType"] != "character" or data(character)["editionId"] != edition_id:
        raise FoundryError("Character is not defined in this edition", "continuity_character_unknown", 404)
    if not visible(character, cut): raise FoundryError("Character is beyond the selected reader cut", "continuity_spoiler_cut", 404)
    stack = set(_stack or ())
    if character_id in stack: raise FoundryError("Cyclic fork inheritance", "continuity_fork_cycle", 409)
    stack.add(character_id)
    d = data(character)
    state = {field: None if field in {"xp", "level"} else {} for field in sorted(STATE_FIELDS)}
    provenance = []
    if "forkOf" in d:
        fork = d["forkOf"]; origin = records.get(fork["eventId"])
        if not origin or kind(origin) != "continuity-event": raise FoundryError("Fork event does not exist")
        parent_sequence = next((p["sequence"] for p in data(origin)["participants"] if p["characterId"] == fork["characterId"]), None)
        if parent_sequence is None: raise FoundryError("Fork source is not an origin event participant")
        inherited = replay_state(records, edition_id, fork["characterId"], cut=cut, sequence=parent_sequence, _stack=stack)
        if inherited["conflicts"]: raise FoundryError("Fork origin state has unresolved conflicts", "continuity_fork_conflict", 409)
        epistemic = {"xp", "level", "skills", "mastery", "cultivation", "knowledge"}
        state.update({key: copy.deepcopy(value) for key, value in inherited["state"].items() if key in epistemic})
        provenance.append({"characterId": fork["characterId"], "eventId": fork["eventId"], "subjectiveSequence": parent_sequence, "inheritedFields": sorted(epistemic), "notInheritedFields": sorted(STATE_FIELDS - epistemic)})
    else: state.update(copy.deepcopy(d.get("initialState", {})))
    events = []
    for r in selected(records, edition_id).values():
        if kind(r) != "continuity-event": continue
        seq = next((p["sequence"] for p in data(r)["participants"] if p["characterId"] == character_id), None)
        if seq is not None: events.append((seq, r))
    events.sort(key=lambda pair: (pair[0], pair[1]["id"]))
    included = [(seq, r) for seq, r in events if (sequence is None or seq <= sequence) and visible(r, cut)]
    # A reader flash-forward does not secretly include withheld experiential facts.
    conflicts, applied, known = [], [], (set(inherited["knownFields"]) & epistemic if "forkOf" in d else set(d.get("initialState", {})))
    included_ids = {r["id"] for _, r in included}
    omitted_earlier = set()
    for seq, r in events:
        if r["id"] not in included_ids: omitted_earlier.add(r["id"]); continue
        if omitted_earlier:
            conflicts.append(issue("experiential-gap", r["id"], "Reader cut withholds an earlier subjective event; state is partial, not secretly filled from future prose."))
        changes = []
        for delta in data(r)["deltas"]:
            if delta["characterId"] != character_id: continue
            field, key = delta["field"], delta["key"]
            container = state if key is None else state[field]
            lookup = field if key is None else key
            actual = container.get(lookup)
            if actual != delta["expected"] or type(actual) is not type(delta["expected"]):
                conflicts.append(issue("delta-precondition-conflict", r["id"], f"{field}/{key or ''}: expected prior value does not match. Delta was not applied.")); continue
            if delta["op"] == "increment":
                if not number(actual):
                    conflicts.append(issue("delta-unknown-base", r["id"], "Cannot increment an unknown or nonnumeric value.")); continue
                value = actual + delta["value"]
            else: value = copy.deepcopy(delta["value"])
            if field in {"xp", "level"} and (type(value) is not int or value < (0 if field == "xp" else 1)):
                conflicts.append(issue("delta-range-conflict", r["id"], "XP cannot be negative and level must remain a positive integer.")); continue
            if delta["op"] == "remove": container.pop(lookup, None)
            else: container[lookup] = value
            known.add(field); changes.append(copy.deepcopy(delta))
        applied.append({"eventId": r["id"], "reader": data(r)["reader"], "subjectiveSequence": seq, "deltas": changes})
    ordered = sorted(events, key=(lambda pair: (reader(data(pair[1])["reader"]), pair[0], pair[1]["id"])) if cut is not None else (lambda pair: (pair[0], pair[1]["id"])))
    before = [r["id"] for seq, r in ordered if r["id"] in included_ids]
    after = [r["id"] for seq, r in ordered if r["id"] not in included_ids]
    return {"characterId": character_id, "editionId": edition_id, "state": state, "applied": applied, "conflicts": conflicts,
            "knownFields": sorted(known), "inheritedFrom": provenance, "neighbors": {"previous": before[-2] if len(before) > 1 else None, "next": after[0] if after else None},
            "derivation": "explicit-versioned-deltas", "levelDerivedFromXp": False}


def review_coverage(r, records):
    d = data(r); problems = []
    edition = records.get(d["editionId"])
    chapter_ids = next((b["chapterIds"] for b in data(edition)["books"] if b["book"] == d["book"]), []) if edition and kind(edition) == "continuity-edition" else []
    if not chapter_ids or set(d["chapterDigests"]) != set(chapter_ids): problems.append(issue("review-book-snapshot-incomplete", r["id"], "Review must pin every chapter declared for this book."))
    required_series = {r["id"] for r in selected(records, d["editionId"]).values() if kind(r) in {"continuity-edition", "continuity-wiki", "continuity-event"}}
    if edition and kind(edition) == "continuity-edition":
        required_series.update(cid for b in data(edition)["books"] for cid in b["chapterIds"])
        required_series.update(data(edition).get("seriesRecordIds", []))
        if not data(edition).get("seriesRecordIds"): problems.append(issue("review-series-intent-undeclared", r["id"], "Edition must declare the series intent/protocol records that this review evaluates."))
    if not required_series <= set(d["seriesDigests"]): problems.append(issue("review-series-snapshot-missing", r["id"], "Review must pin the edition, every declared series chapter and its typed wiki/event context."))
    for scope in ("chapterDigests", "seriesDigests"):
        for rid, pin in d[scope].items():
            if rid not in records or record_digest(records[rid]) != pin: problems.append(issue("review-stale-snapshot", r["id"], f"Pinned {scope} record {rid} changed or is missing."))
    if not d["macroSynthesis"].strip(): problems.append(issue("review-macro-missing", r["id"], "A book/series macro synthesis is required."))
    pairs = {(a["cardId"], a["scope"]): a for a in d["assessments"]}
    complete = {"book": 0, "series": 0}; dispositions = 0
    applicability_counts = {"active": 0, "not-applicable": 0, "insufficient-evidence": 0}
    for card in d["cards"]:
        for scope in ("book", "series"):
            a = pairs.get((card["cardId"], scope))
            if not a or any(not a[key].strip() for key in ("diagnosis", "recommendedAction", "preserveNote", "successTest", "dispositionReason")) or a["disposition"] == "pending": continue
            applicability = a.get("applicability")
            if applicability not in applicability_counts or not a.get("strength", "").strip() or not a.get("concern", "").strip(): continue
            if applicability == "not-applicable" and a["disposition"] != "not-applicable": continue
            if applicability == "insufficient-evidence" and (a["disposition"] != "deferred" or not a.get("evidenceGap", "").strip()): continue
            ev = _evidence_issues(a["evidence"] + a.get("counterevidence", []), records, r["id"])
            if not a["evidence"] and applicability == "active": continue
            if ev: problems.extend(ev); continue
            complete[scope] += 1; dispositions += 1; applicability_counts[applicability] += 1
    if complete != {"book": 160, "series": 160}: problems.append(issue("review-coverage-incomplete", r["id"], "Every pinned Card needs a substantive book and series assessment with evidence or explained abstention, and an action disposition."))
    return {"ready": not problems, "pinnedCards": len(d["cards"]), "requiredCards": 160, "bookAssessed": complete["book"], "seriesAssessed": complete["series"], "dispositions": dispositions, "applicabilityCounts": applicability_counts, "reviewExecution": "authored assertions; no provider or reader tests invoked", "issues": problems}


def scene_issues(r, records):
    d = data(r); problems = []
    chapter = records.get(d["chapterId"])
    if not chapter or chapter["type"] != "chapter" or record_digest(chapter) != d["chapterDigest"]:
        problems.append(issue("scene-chapter-stale", r["id"], "Checkpoint must bind the exact current chapter record."))
    cut = reader(d["reader"])
    edition = records.get(d["editionId"])
    membership = next((b["chapterIds"] for b in data(edition)["books"] if b["book"] == cut[0]), []) if edition and kind(edition) == "continuity-edition" else []
    if d["chapterId"] not in membership or membership.index(d["chapterId"]) + 1 != cut[1]: problems.append(issue("scene-reader-chapter-mismatch", r["id"], "Reader chapter number must match edition book membership."))
    for ref in set(d["introducedIds"] + d["usedIds"]):
        target = records.get(ref)
        if not target or kind(target) != "continuity-wiki" or data(target)["editionId"] != d["editionId"] or not visible(target, cut):
            problems.append(issue("scene-definition-missing", r["id"], f"Declared introduction/use {ref} needs an in-scope wiki definition."))
    for ref in d["eventIds"]:
        event = records.get(ref)
        if not event or kind(event) != "continuity-event" or data(event)["editionId"] != d["editionId"] or reader(data(event)["reader"]) != cut:
            problems.append(issue("scene-event-mismatch", r["id"], f"Event {ref} is missing or belongs to a different scene.")); continue
        ed = data(event)
        coordinate_ids = [ed["coordinates"].get(key) for key in ("continuumId", "worldId", "timelineId", "placeId", "clockId", "referenceFrameId")]
        if ed["coordinates"].get("geo"): coordinate_ids.append(ed["coordinates"]["geo"]["frameId"])
        for coordinate_id in coordinate_ids:
            if coordinate_id is None: continue
            target = records.get(coordinate_id)
            if not target or kind(target) != "continuity-wiki" or data(target)["editionId"] != d["editionId"] or not visible(target, cut): problems.append(issue("coordinate-definition-missing", ref, "Named coordinates need a registered in-scope wiki definition; use null for unknowns."))
        for definition in ed["definitions"]:
            target = records.get(definition)
            if not target or kind(target) != "continuity-wiki" or data(target)["editionId"] != d["editionId"] or not visible(target, cut): problems.append(issue("event-definition-missing", ref, f"Undefined skill/mechanic/name {definition}."))
        if not ed["evidence"]: problems.append(issue("event-evidence-missing", ref, "A ready scene needs exact evidence for each event."))
        problems.extend(_evidence_issues(ed["evidence"], records, ref))
        for delta in ed["deltas"]:
            if delta["field"] in {"skills", "mastery", "prepared"}:
                definition = records.get(delta["key"])
                if not definition or kind(definition) != "continuity-wiki" or data(definition)["editionId"] != d["editionId"] or data(definition)["wikiType"] not in {"skill", "mechanic", "item"} or not visible(definition, cut): problems.append(issue("delta-definition-missing", ref, "A skill, mastery or prepared capability change needs its registered definition."))
            if not delta["evidence"]: problems.append(issue("delta-evidence-missing", ref, "An earned change needs exact evidence and a reason."))
            problems.extend(_evidence_issues(delta["evidence"], records, ref))
            if "mechanicRecordId" in delta:
                source = records.get(delta["mechanicRecordId"])
                if not source or record_digest(source) != delta["mechanicDigest"]: problems.append(issue("delta-mechanic-stale", ref, "Delta mechanic source changed or is missing."))
        for p in ed["participants"]:
            try: problems.extend(replay_state(records, d["editionId"], p["characterId"], sequence=p["sequence"])["conflicts"])
            except FoundryError as e: problems.append(issue(e.code, ref, str(e)))
    return problems


def validate_catalog(db, r):
    expected_ids = {row["id"] for row in db.all("SELECT id FROM cards WHERE kind='wisdom'")}
    if expected_ids != {pin["cardId"] for pin in data(r)["cards"]}: raise FoundryError("Review manifest must pin the exact native 160-Card Wisdom roster")
    for pin in data(r)["cards"]:
        row = db.one("SELECT r.payload_json,c.kind FROM card_revisions r JOIN cards c ON c.id=r.card_id WHERE r.id=? AND r.card_id=?", (pin["revisionId"], pin["cardId"]))
        if not row or row["kind"] != "wisdom" or json_load(row["payload_json"], {}).get("outputContract", {}).get("contractDigest") != pin["contractDigest"]:
            raise FoundryError("Review manifest Card revision/contract does not match native custody", "continuity_card_pin_mismatch", 409)


def validate_updates(db, current, merged, updates, expected_digests=None):
    """Called by every Foundry import/revision, inside its original transaction."""
    for r in updates:
        validate_record(r)
        if r["id"] in current and kind(current[r["id"]]) in KINDS:
            old = current[r["id"]]
            if expected_digests is not None and record_digest(old) != record_digest(r) and expected_digests.get(r["id"]) != record_digest(old):
                raise FoundryError("Continuity correction must bind its exact prior record digest", "continuity_stale_revision", 409)
            if kind(old) != kind(r): raise FoundryError("Continuity record kind is stable across revisions")
            if kind(r) != "continuity-edition" and data(old)["editionId"] != data(r)["editionId"]: raise FoundryError("Editorial edition is stable; create a new record in a new edition")
        if kind(r) == "continuity-review-manifest": validate_catalog(db, r)
    problems = _graph_issues(merged)
    if problems: raise FoundryError(problems[0]["message"], "continuity_" + problems[0]["code"].replace("-", "_"), 409)
    # Ensure fork graphs terminate even before they receive their first event.
    for r in selected(merged).values():
        if kind(r) == "continuity-wiki" and "forkOf" in data(r): replay_state(merged, data(r)["editionId"], r["id"])
    for r in updates:
        if kind(r) == "continuity-scene-checkpoint" and data(r)["status"] == "ready":
            failures = scene_issues(r, merged)
            if failures: raise FoundryError(failures[0]["message"], "continuity_scene_not_ready", 409)
        if kind(r) == "continuity-review-manifest" and data(r)["status"] == "ready":
            coverage = review_coverage(r, merged)
            if not coverage["ready"]: raise FoundryError(coverage["issues"][0]["message"], "continuity_review_not_ready", 409)


def completion_issues(records):
    problems = []
    for edition in selected(records).values():
        if kind(edition) != "continuity-edition" or not data(edition)["completionGate"]: continue
        eid = edition["id"]
        for b in data(edition)["books"]:
            reviews = [r for r in selected(records, eid).values() if kind(r) == "continuity-review-manifest" and data(r)["book"] == b["book"] and data(r)["status"] == "ready"]
            if not any(review_coverage(r, records)["ready"] for r in reviews): problems.append(issue("book-review-not-ready", eid, f"Book {b['book']} needs a current, fully disposed 160-Card book/series review."))
            for cid in b["chapterIds"]:
                checkpoints = [r for r in selected(records, eid).values() if kind(r) == "continuity-scene-checkpoint" and data(r)["chapterId"] == cid]
                if not checkpoints or any(data(r)["status"] != "ready" or scene_issues(r, records) for r in checkpoints): problems.append(issue("chapter-checkpoints-not-ready", eid, f"Chapter {cid} needs current ready scene checkpoints."))
            tracked_events = [r for r in selected(records, eid).values() if kind(r) == "continuity-event" and data(r)["reader"]["book"] == b["book"]]
            covered = {ref for r in selected(records, eid).values() if kind(r) == "continuity-scene-checkpoint" and data(r)["status"] == "ready" for ref in data(r)["eventIds"]}
            if any(r["id"] not in covered for r in tracked_events): problems.append(issue("event-checkpoint-missing", eid, "Every declared book event needs a ready scene checkpoint."))
    return problems


def reader_records(model, cut):
    """Use only explicitly disclosed wiki revisions in reader views.

    A later editorial edit is not automatically a fact known in chapter one.
    Legacy/new first revisions use validFrom; further revisions must explicitly
    declare disclosedAt to enter reader views. Full editorial history stays intact.
    """
    records = dict(model["records"])
    gaps = []
    if cut is None: return records, gaps
    for rid, current in list(records.items()):
        if kind(current) != "continuity-wiki": continue
        eligible = []
        for revision in model["history"].get(rid, [current]):
            d = data(revision)
            disclosure = d.get("disclosedAt", d["validFrom"] if revision.get("revisionNumber", 1) == 1 else None)
            if disclosure is not None and reader(disclosure) <= cut and visible(revision, cut): eligible.append(revision)
        if eligible:
            records[rid] = eligible[-1]
            if eligible[-1].get("recordDigest") != current.get("recordDigest"):
                gaps.append({"recordId": rid, "reason": "Later editorial wiki revision is not disclosed at this reader cut; showing the earlier disclosed revision."})
        else: records.pop(rid)
    return records, gaps


def reader_safe_record(r, visible_ids):
    item = copy.deepcopy(r)
    d = data(item)
    if kind(item) == "continuity-event":
        d["causes"] = [rid for rid in d["causes"] if rid in visible_ids]
        d["definitions"] = [rid for rid in d["definitions"] if rid in visible_ids]
        d["evidence"] = []
        for delta in d["deltas"]: delta["evidence"] = []
    if kind(item) == "continuity-wiki":
        d["references"] = [rid for rid in d["references"] if rid in visible_ids]
        d["sourceRecordIds"] = []
    item["links"] = [rid for rid in item.get("links", []) if rid in visible_ids]
    return item


@dataclass(frozen=True)
class JsonlExport:
    content: bytes
    filename: str = "story-continuity.jsonl"


class StoryContinuity:
    def __init__(self, db):
        self.db = db
        self.store = StoryFoundry(db)

    def model(self, project_id, as_of=None):
        events = self.store.events(project_id)
        if as_of is None: as_of = len(events)
        natural(as_of, "asOfSequence", 0)
        if as_of > len(events): raise FoundryError("Editorial sequence is beyond the saved log")
        return self.store._fold(events[:as_of]), events[:as_of], as_of

    def projection(self, project_id, edition_id=None, as_of=None, cut=None):
        model, events, as_of = self.model(project_id, as_of)
        if edition_id is not None and (edition_id not in model["records"] or kind(model["records"][edition_id]) != "continuity-edition"):
            raise FoundryError("Edition does not exist at this editorial revision", "continuity_edition_unknown", 404)
        all_records, disclosure_gaps = reader_records(model, cut)
        typed = selected(all_records, edition_id)
        if cut is None: typed.update({rid: r for rid, r in all_records.items() if kind(r) == "continuity-edition"})
        visible_typed_ids = {rid for rid, r in typed.items() if visible(r, cut)}
        result = {"schemaVersion": SCHEMA, "projectId": project_id, "asOfSequence": as_of, "tail": {"sequence": as_of, "digest": events[-1]["eventDigest"]} if events else None,
                  "editions": [], "events": [], "wiki": [], "checkpoints": [], "reviews": [], "authority": AUTHORITY, "disclosureGaps": disclosure_gaps}
        problems = _graph_issues(all_records)
        groups = {"continuity-edition": "editions", "continuity-event": "events", "continuity-wiki": "wiki", "continuity-scene-checkpoint": "checkpoints", "continuity-review-manifest": "reviews"}
        for r in typed.values():
            if not visible(r, cut): continue
            safe = reader_safe_record(r, visible_typed_ids) if cut is not None else r
            item = {key: copy.deepcopy(value) for key, value in safe.items() if key != "content"}
            if kind(r) == "continuity-wiki":
                item["searchText"] = safe["content"]
            # Edition membership and references can reveal future titles via IDs;
            # reader views retain only chapter positions up to the selected cut.
            if cut is not None and kind(r) == "continuity-edition":
                item["fields"]["continuity"]["books"] = [{"book": b["book"], "chapterIds": b["chapterIds"][:cut[1]] if b["book"] == cut[0] else b["chapterIds"]} for b in data(r)["books"] if b["book"] <= cut[0]]
            if kind(r) == "continuity-review-manifest":
                item["coverage"] = review_coverage(r, all_records)
                problems.extend(item["coverage"]["issues"])
                # Detail loads the long per-Card assessment bodies on demand.
                item["fields"]["continuity"]["assessments"] = []
            if kind(r) == "continuity-scene-checkpoint":
                item["validation"] = {"issues": scene_issues(r, all_records)}
                item["validation"]["ok"] = not item["validation"]["issues"]
                problems.extend(item["validation"]["issues"])
            result[groups[kind(r)]].append(item)
        for group in groups.values(): result[group].sort(key=lambda r: (reader(data(r)["reader"]) if "reader" in data(r) else reader(data(r)["validFrom"]) if "validFrom" in data(r) else (0, 0, 0), r["id"]))
        visible_ids = {r["id"] for group in groups.values() for r in result[group]}
        if cut is not None: problems = [p for p in problems if p["recordId"] in visible_ids]
        result["validation"] = {"ok": not problems, "issues": problems, "extraction": "author-declared references only"}
        result["completionGate"] = {"ready": not completion_issues(all_records), "issues": completion_issues(all_records)} if cut is None else None
        return result

    def detail(self, project_id, record_id, edition_id=None, as_of=None, cut=None):
        model, _, as_of = self.model(project_id, as_of)
        safe_records, disclosure_gaps = reader_records(model, cut)
        r = safe_records.get(record_id)
        if not r or kind(r) not in KINDS or (edition_id and r["id"] != edition_id and data(r).get("editionId") != edition_id) or not visible(r, cut):
            raise FoundryError("Record is outside the selected continuity view", "continuity_record_unknown", 404)
        # Reader mode deliberately omits editorial history and discussion, whose
        # text may reveal later authored intentions even when a record is early.
        if cut is not None: r = reader_safe_record(r, {rid for rid, row in selected(safe_records, edition_id).items() if visible(row, cut)})
        return {"projectId": project_id, "asOfSequence": as_of, "record": r, "disclosureGaps": disclosure_gaps,
                "history": [] if cut is not None else model["history"][record_id],
                "notes": [] if cut is not None else [n for n in model["notes"] if n["recordId"] == record_id], "answers": [],
                "comparisons": [] if cut is not None else [{"beforeRevisionId": a["revisionId"], "afterRevisionId": b["revisionId"], "diff": "".join(difflib.unified_diff(a["content"].splitlines(True), b["content"].splitlines(True)))} for a, b in zip(model["history"][record_id], model["history"][record_id][1:])]}

    def state(self, project_id, edition_id, character_id, as_of=None, cut=None, sequence=None):
        model, _, as_of = self.model(project_id, as_of)
        safe_records, disclosure_gaps = reader_records(model, cut)
        result = replay_state(safe_records, edition_id, character_id, cut, sequence)
        result["disclosureGaps"] = disclosure_gaps
        if cut is not None:
            for applied in result["applied"]:
                for delta in applied["deltas"]: delta["evidence"] = []
        result["asOfSequence"] = as_of
        return result

    def validate(self, project_id, proposed):
        array(proposed, "records")
        normalized = [record(r) for r in proposed]
        if len({r["id"] for r in normalized}) != len(normalized): raise FoundryError("Duplicate proposed record IDs")
        model, _, _ = self.model(project_id)
        merged = {**model["records"], **{r["id"]: r for r in normalized}}
        try: validate_updates(self.db, model["records"], merged, normalized)
        except FoundryError as e: return {"ok": False, "issues": [{"code": e.code, "recordId": None, "message": str(e)}], "persisted": False}
        problems = []
        for r in normalized:
            if kind(r) == "continuity-scene-checkpoint": problems.extend(scene_issues(r, merged))
            if kind(r) == "continuity-review-manifest": problems.extend(review_coverage(r, merged)["issues"])
        return {"ok": not problems, "issues": problems, "persisted": False}

    def review_template(self, project_id, edition_id, book):
        model, _, _ = self.model(project_id); records = model["records"]
        edition = records.get(edition_id)
        if not edition or kind(edition) != "continuity-edition": raise FoundryError("Edition does not exist")
        chapter_ids = next((b["chapterIds"] for b in data(edition)["books"] if b["book"] == book), None)
        if chapter_ids is None: raise FoundryError("Book does not belong to this edition")
        rows = self.db.all("SELECT c.id,c.current_revision_id,r.payload_json FROM cards c JOIN card_revisions r ON r.id=c.current_revision_id WHERE c.kind='wisdom' ORDER BY c.id")
        if len(rows) != 160: raise FoundryError("Native Wisdom catalog must contain exactly 160 Cards for this gate", "continuity_catalog_incomplete", 409)
        pins = [{"cardId": r["id"], "revisionId": r["current_revision_id"], "contractDigest": json_load(r["payload_json"], {}).get("outputContract", {}).get("contractDigest")} for r in rows]
        series_ids = set(data(edition).get("seriesRecordIds", []))
        series_ids.update(cid for b in data(edition)["books"] for cid in b["chapterIds"])
        series_ids.update(rid for rid, r in selected(records, edition_id).items()
                          if kind(r) in {"continuity-edition", "continuity-wiki", "continuity-event"})
        return {"schemaVersion": SCHEMA, "editionId": edition_id, "book": book,
                "chapterDigests": {cid: record_digest(records[cid]) for cid in chapter_ids},
                "seriesDigests": {rid: record_digest(r) for rid, r in records.items() if rid in series_ids},
                "cards": pins, "assessments": [], "macroSynthesis": "", "status": "pending"}

    def export(self, project_id, edition_id=None, as_of=None, cut=None, format="json"):
        # Freeze the owner log once. Per-row detail calls would repeatedly fold
        # the entire manuscript and could mix concurrent editorial revisions.
        model, events, as_of = self.model(project_id, as_of)
        if edition_id is not None and (edition_id not in model["records"] or kind(model["records"][edition_id]) != "continuity-edition"):
            raise FoundryError("Edition does not exist at this editorial revision", "continuity_edition_unknown", 404)
        safe_records, _ = reader_records(model, cut)
        typed = selected(safe_records, edition_id)
        visible_ids = {rid for rid, r in typed.items() if visible(r, cut)}
        group_order = {k: n for n, k in enumerate(("continuity-edition", "continuity-event", "continuity-wiki", "continuity-scene-checkpoint", "continuity-review-manifest"))}
        def order(r):
            d = data(r)
            position = reader(d["reader"]) if "reader" in d else reader(d["validFrom"]) if "validFrom" in d else (0, 0, 0)
            return group_order[kind(r)], position, r["id"]
        rows = [reader_safe_record(r, visible_ids) if cut is not None else copy.deepcopy(r)
                for r in sorted((r for rid, r in typed.items() if rid in visible_ids), key=order)]
        if format == "jsonl": return JsonlExport(("\n".join(json.dumps(r, ensure_ascii=False, sort_keys=True) for r in rows) + ("\n" if rows else "")).encode("utf-8"))
        if format != "json": raise FoundryError("Export format must be json or jsonl")
        return {"schemaVersion": SCHEMA, "projectId": project_id, "asOfSequence": as_of, "tail": {"sequence": as_of, "digest": events[-1]["eventDigest"]} if events else None, "records": rows, "authority": AUTHORITY}
