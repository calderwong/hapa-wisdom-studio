"""Stage/install the native Story Foundry extension with exact-match edits.

No subprocess, model, service lifecycle, database mutation or credential read.
Every existing file is backed up before atomic replacement. Install only after
the staged runtime and a consistent database copy have been verified.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]


def insert(source,old,new,count=1):
    if new in source:return source
    if source.count(old)!=count:raise ValueError('Runtime integration marker changed: '+old.strip()[:100])
    return source.replace(old,new)


def server_extension(source):
    canonical=(ROOT/'hapa_wisdom_studio/server.py').read_text()
    source=insert(source,'from .critique_reader import JournalReader',
                  'from .critique_reader import JournalReader\nfrom .story_foundry import FoundryError\nfrom .story_foundry_surfaces import get_foundry, post_foundry')
    source=insert(source,'from .story_foundry_surfaces import get_foundry, post_foundry',
                  'from .story_foundry_surfaces import get_foundry, post_foundry\nfrom .story_continuity import JsonlExport')
    source=insert(source,'from .story_foundry_surfaces import get_foundry, post_foundry',
                  'from .story_foundry_surfaces import get_foundry, post_foundry\nfrom .kindle_delivery import get_delivery, post_delivery')
    source=insert(source,'            or "/critique-journal" in path','            or "/critique-journal" in path\n            or "/story-foundry" in path')
    source=insert(source,'        except CritiqueJournalError as error:',
                  '        except FoundryError as error:\n            self._json(error.status, error.document())\n        except CritiqueJournalError as error:',2)
    source=insert(source,'        if suffix == "critique-journal":',
                  '        if suffix == "story-foundry":\n            self._require_empty_experience_get_body()\n            self._json(HTTPStatus.OK, get_foundry(studio.db, parts, query))\n            return\n        if suffix == "critique-journal":')
    # Upgrade only the already-owned Foundry GET block, including binary EPUB.
    start=source.index('        if suffix == "story-foundry":')
    end=source.index('        if suffix == "critique-journal":',start)
    canonical_start=canonical.index('        if suffix == "story-foundry":')
    canonical_end=canonical.index('        if suffix == "critique-journal":',canonical_start)
    source=source[:start]+canonical[canonical_start:canonical_end]+source[end:]
    source=insert(source,'        if suffix == "story-foundry":',
                  '        if suffix == "story-delivery":\n            self._require_empty_experience_get_body()\n            self._json(HTTPStatus.OK, get_delivery(studio.db, parts, query))\n            return\n        if suffix == "story-foundry":')
    source=insert(source,'        if len(parts) >= 4 and parts[3] == "critique-journal":',
                  '        if len(parts) >= 4 and parts[3] == "story-foundry":\n            context, _ = self._authorization_context()\n            return post_foundry(studio.db, parts, urllib.parse.urlsplit(self.path).query, body, context == "session")\n        if len(parts) >= 4 and parts[3] == "critique-journal":')
    source=insert(source,'    "features": [','    "features": [\n        "story-foundry-planning-characters-chapters-discussion-checkpoints",')
    source=insert(source,'        "story-foundry-planning-characters-chapters-discussion-checkpoints",',
                  '        "story-foundry-planning-characters-chapters-discussion-checkpoints",\n        "story-foundry-kindle-preferences-and-connector-drained-outbox",')
    source=insert(source,'        if path in {"/", "/index.html", "/session"}:','        if path in {"/", "/index.html", "/session", "/session/first-party"}:')
    source=insert(source,'                or "/heuristic-semantic-" in path','                or "/heuristic-semantic-" in path\n                or "/story-foundry" in path')
    source=insert(source,'                or "/story-foundry" in path',
                  '                or "/story-foundry" in path\n                or "/story-delivery" in path')
    source=insert(source,'        if len(parts) >= 4 and parts[3] == "story-foundry":',
                  '        if len(parts) >= 4 and parts[3] == "story-delivery":\n            context, _ = self._authorization_context()\n            return post_delivery(studio.db, parts, urllib.parse.urlsplit(self.path).query, body, context == "session")\n        if len(parts) >= 4 and parts[3] == "story-foundry":')
    start=canonical.index('            if parsed.path == "/session/first-party":')
    end=canonical.index('            if not self._require_auth():',start)
    marker='    def do_POST(self) -> None:\n        try:\n            parsed = self._prepare_request()\n'
    source=insert(source,marker,marker+canonical[start:end])
    old='            if path == \"/session\":\n'
    new='            if path == \"/session/first-party\":\n                self._json(HTTPStatus.METHOD_NOT_ALLOWED, {\"ok\": False, \"code\": \"method_not_allowed\", \"error\": \"Use the empty first-party POST\"})\n                return\n'+old
    return insert(source,old,new)


def index_extension(source):
    source=insert(source,'  <link rel="stylesheet" href="/styles.css">','  <link rel="stylesheet" href="/styles.css">\n  <link rel="stylesheet" href="/story-foundry.css?v=1">')
    source=insert(source,'      <div class="rail-note">','      <button class="nav-item" type="button" data-view="story-foundry" aria-controls="view-story-foundry"><span aria-hidden="true">F</span>Story Foundry</button>\n      <div class="rail-note">')
    if 'id="view-story-foundry"' not in source:
        source=insert(source,'      <section class="view story-review"',(ROOT/'web/story-foundry-panel.html').read_text()+'\n      <section class="view story-review"')
    else:
        source,count=re.subn(r'      <section class="view story-foundry".*?</section>',
                             lambda _: (ROOT/'web/story-foundry-panel.html').read_text().rstrip(),source,count=1,flags=re.S)
        if count!=1:raise ValueError('Native Foundry panel marker changed')
    if 'src="/story-foundry.js' not in source:
        marker=next((line for line in source.splitlines() if '<script src="/app.js' in line),None)
        if not marker:raise ValueError('Native app script marker missing')
        source=insert(source,marker,marker+'\n  <script src="/story-foundry.js?v=1" defer></script>')
    return source


def app_extension(source):
    source=insert(source,"projectId: localStorage.getItem('hapa-wisdom-project') || null", "projectId: location.hash.startsWith('#story-foundry/') ? null : localStorage.getItem('hapa-wisdom-project') || null")
    source=insert(source,'async function refreshAll() {\n', "async function refreshAll() {\n  if (location.hash.startsWith('#story-foundry/') && !$('#view-story-foundry')?.hidden && typeof routeStoryFoundry === 'function') { await routeStoryFoundry(true); return; }\n")
    source=insert(source,'  bindNavigation(); bindForms();','  bindNavigation(); bindForms();\n  if (typeof bootStoryFoundry === \'function\' && await bootStoryFoundry()) return;')
    return insert(source,'      const targetId = `view-${button.dataset.view}`;',
                  '      const targetId = `view-${button.dataset.view}`;\n      if (button.dataset.view !== \'story-foundry\') $(\'#ai-readiness\').hidden = false;')


def changes(package,web):
    result={package/'server.py':server_extension((package/'server.py').read_text()).encode(),
            web/'index.html':index_extension((web/'index.html').read_text()).encode(),
            web/'app.js':app_extension((web/'app.js').read_text()).encode()}
    reader=(web/'story-review.js').read_text()
    result[web/'story-review.js']=reader.replace('.nav-item:not([data-view="read-review"])\'', '.nav-item:not([data-view="read-review"]):not([data-view="story-foundry"])\'').encode()
    for name in ['story_foundry.py','story_foundry_cli.py','story_foundry_surfaces.py','story_foundry_epub.py',
                 'story_continuity.py','story_continuity_surfaces.py','story_writing.py','story_writing_delivery.py',
                 'kindle_delivery.py','kindle_delivery_cli.py']:
        result[package/name]=(ROOT/'hapa_wisdom_studio'/name).read_bytes()
    for name in ['story-foundry.js','story-foundry.css','story-foundry-panel.html']:
        result[web/name]=(ROOT/'web'/name).read_bytes()
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--package',type=Path,required=True);parser.add_argument('--web',type=Path,required=True)
    mode=parser.add_mutually_exclusive_group(required=True);mode.add_argument('--stage',type=Path);mode.add_argument('--install',action='store_true')
    parser.add_argument('--backup',type=Path)
    args=parser.parse_args();package=args.package.resolve();web=args.web.resolve()
    if args.stage:
        target=args.stage.resolve()
        if target.exists():raise ValueError('Stage root must be new')
        shutil.copytree(package,target/'hapa_wisdom_studio',ignore=shutil.ignore_patterns('__pycache__'))
        shutil.copytree(web,target/'web');package=target/'hapa_wisdom_studio';web=target/'web'
    elif not args.backup:raise ValueError('Installation requires a private backup directory')
    replacements=changes(package,web)
    if args.install:args.backup.mkdir(parents=True,exist_ok=False,mode=0o700)
    receipt=[]
    for path,content in replacements.items():
        before=path.read_bytes() if path.exists() else None
        if args.install and before is not None:
            backup=args.backup/('package' if path.parent==package else 'web')/path.name
            backup.parent.mkdir(exist_ok=True,mode=0o700);backup.write_bytes(before);backup.chmod(0o600)
        descriptor,temporary=tempfile.mkstemp(prefix='.foundry-install-',dir=path.parent)
        try:
            with os.fdopen(descriptor,'wb') as handle:handle.write(content);handle.flush();os.fsync(handle.fileno())
            os.replace(temporary,path)
        finally:
            if Path(temporary).exists():Path(temporary).unlink()
        receipt.append({'path':str(path),'beforeSha256':hashlib.sha256(before).hexdigest() if before else None,'afterSha256':hashlib.sha256(content).hexdigest()})
    result={'ok':True,'installed':args.install,'recordedAt':datetime.now(timezone.utc).isoformat(),'files':receipt}
    if args.install:(args.backup/'receipt.json').write_text(json.dumps(result,indent=2))
    print(json.dumps(result,indent=2))


if __name__=='__main__':main()
