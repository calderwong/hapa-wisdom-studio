"""Closed authenticated HTTP routes, called after Studio security dispatch."""
from .story_foundry import StoryFoundry, FoundryError, HUMAN, fields
from .story_foundry_epub import export_epub


def get_foundry(db, parts, query):
    if len(parts) >= 5 and parts[4] == "continuity":
        from .story_continuity_surfaces import get_continuity
        return get_continuity(db, parts[2], parts[5:], query)
    if query:
        raise FoundryError("Story Foundry reads accept no query fields")
    store, project = StoryFoundry(db), parts[2]
    if len(parts) == 5 and parts[4] == "book.epub":
        return export_epub(db, project)
    if len(parts) == 4:
        return store.projection(project)
    if len(parts) == 5 and parts[4] == "replay":
        return store.replay(project)
    if len(parts) == 5 and parts[4] == "completion-template":
        return store.completion_template(project)
    if len(parts) == 5 and parts[4] == "export":
        return {"schemaVersion": "hapa.story-foundry-export.v1", "projection": store.projection(project, full=True),
                "events": store.events(project), "integrity": store.replay(project)}
    if len(parts) == 6 and parts[4] == "records":
        return store.detail(project, parts[5])
    raise FoundryError("Unknown Story Foundry route", "foundry_route_unknown", 404)


def post_foundry(db, parts, query, body, browser_session=False):
    if len(parts) >= 5 and parts[4] == "continuity":
        from .story_continuity_surfaces import post_continuity
        return post_continuity(db, parts[2], parts[5:], query, body, browser_session)
    if not query and len(parts) == 5 and parts[4] == "complete":
        return StoryFoundry(db).complete(parts[2], body,
                                        actor=HUMAN if browser_session else "requester:authenticated-api")
    if query or len(parts) != 4:
        raise FoundryError("Unknown Story Foundry mutation route", "foundry_route_unknown", 404)
    fields(body, {"commands"})
    return StoryFoundry(db).append(parts[2], body["commands"],
                                   actor=HUMAN if browser_session else "requester:authenticated-api")
