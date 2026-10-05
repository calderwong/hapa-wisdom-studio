"""Closed, read-only projections and explicit owner writes for continuity."""
from .story_foundry import FoundryError, StoryFoundry, HUMAN, fields
from .story_continuity import StoryContinuity, natural, identifier


def options(query, allowed):
    if not isinstance(query, dict) or set(query) - set(allowed):
        raise FoundryError("Unknown continuity query field")
    result = {}
    for key, values in query.items():
        if not isinstance(values, list) or len(values) != 1 or not isinstance(values[0], str):
            raise FoundryError("Each continuity query field has one value")
        value = values[0]
        if key in {"asOfSequence", "book", "chapter", "scene", "sequence"}:
            if not value.isascii() or not value.isdigit(): raise FoundryError(f"{key} must be a nonnegative integer")
            value = natural(int(value), key, 0 if key in {"asOfSequence", "sequence"} else 1)
        elif key in {"editionId", "characterId"}: identifier(value, key)
        result[key] = value
    return result


def reader_cut(opts):
    if "chapter" in opts and "book" not in opts or "scene" in opts and "chapter" not in opts:
        raise FoundryError("Reader cut needs book before chapter and chapter before scene")
    return (opts["book"], opts.get("chapter", 10**12), opts.get("scene", 10**12)) if "book" in opts else None


def get_continuity(db, project, tail, query):
    store = StoryContinuity(db)
    base = {"editionId", "asOfSequence", "book", "chapter", "scene"}
    if tail == ["writing-delivery"]:
        from .story_writing_delivery import WritingDelivery
        opts = options(query, {"transactionId", "outboxId", "verifyDestination"})
        if not {"transactionId", "outboxId"} <= set(opts) or opts.get("verifyDestination", "false") not in {"true", "false"}:
            raise FoundryError("Delivery status needs transactionId, outboxId and an optional true/false verification flag")
        return WritingDelivery(db).status(project, opts["transactionId"], opts["outboxId"], opts.get("verifyDestination") == "true")
    if not tail or tail == ["export"] or len(tail) == 2 and tail[0] == "records":
        opts = options(query, base | ({"format"} if tail == ["export"] else set()))
        args = dict(edition_id=opts.get("editionId"), as_of=opts.get("asOfSequence"), cut=reader_cut(opts))
        if not tail: return store.projection(project, **args)
        if tail[0] == "records": return store.detail(project, tail[1], **args)
        return store.export(project, format=opts.get("format", "json"), **args)
    if tail == ["writing-packet"]:
        from .story_writing import StoryWriting
        opts = options(query, base | {"chapterId", "recordIds", "branchId"})
        if not {"editionId", "chapterId"} <= set(opts): raise FoundryError("Writing packet needs editionId and chapterId")
        return StoryWriting(db).packet(project, opts["editionId"], opts["chapterId"],
            record_ids=opts.get("recordIds", "").split(",") if opts.get("recordIds") else [],
            as_of=opts.get("asOfSequence"), cut=reader_cut(opts), branch_id=opts.get("branchId", "draft-main"))
    if tail == ["state"]:
        opts = options(query, base | {"characterId", "cut", "sequence"})
        if not {"editionId", "characterId"} <= set(opts): raise FoundryError("State needs editionId and characterId")
        mode = opts.get("cut", "reader")
        if mode not in {"reader", "subjective"}: raise FoundryError("State cut must be reader or subjective")
        if mode == "reader" and "sequence" in opts or mode == "subjective" and any(k in opts for k in ("book", "chapter", "scene")):
            raise FoundryError("Do not combine reader and subjective cut axes")
        return store.state(project, opts["editionId"], opts["characterId"], as_of=opts.get("asOfSequence"),
                           cut=reader_cut(opts), sequence=opts.get("sequence"))
    if tail == ["review-template"]:
        opts = options(query, {"editionId", "book"})
        if set(opts) != {"editionId", "book"}: raise FoundryError("Review template needs editionId and book")
        return store.review_template(project, opts["editionId"], opts["book"])
    raise FoundryError("Unknown continuity route", "foundry_route_unknown", 404)


def post_continuity(db, project, tail, query, body, browser_session=False):
    if query: raise FoundryError("Continuity mutations accept no query fields")
    if tail in (["writing-commit"], ["writing-delivery"]):
        from .story_writing_delivery import WritingDelivery
        delivery = WritingDelivery(db)
        return delivery.commit(project, body) if tail == ["writing-commit"] else delivery.deliver(project, body)
    if tail == ["validate"]:
        fields(body, {"records"})
        return StoryContinuity(db).validate(project, body["records"])
    if not tail:
        fields(body, {"commands"})
        return StoryFoundry(db).append(project, body["commands"], actor=HUMAN if browser_session else "requester:authenticated-api")
    raise FoundryError("Unknown continuity mutation route", "foundry_route_unknown", 404)
