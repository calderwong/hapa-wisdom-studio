"""Install the bounded critique extension without replacing another Studio release.

Two new owner modules, four UI assets, and narrowly matched server/index edits.
--stage builds a fixture runtime under an output root. --install backs up each
affected runtime file before atomic replacement. No daemon, providers or secrets.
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

ROOT = Path(__file__).resolve().parents[1]


def server_extension(source: str) -> str:
    canonical = (ROOT / 'hapa_wisdom_studio/server.py').read_text()
    redaction_start='    def _redact_sensitive_text('
    redaction_end='    def _redact_payload('
    if source.count(redaction_start)!=1 or source.count(redaction_end)!=1:
        raise ValueError('Runtime redaction helper marker changed')
    source=source[:source.index(redaction_start)]+canonical[canonical.index(redaction_start):canonical.index(redaction_end)]+source[source.index(redaction_end):]
    get_start = canonical.index('        if suffix == "critique-journal":')
    get_end = canonical.index('        if suffix is None:', get_start)
    post_start = canonical.index('        if len(parts) >= 4 and parts[3] == "critique-journal":')
    post_end = canonical.index('        if len(parts) >= 4 and parts[3] == "storyboard-workbench":', post_start)
    if 'from .critique_journal import ' in source:
        start=source.index('        if suffix == "critique-journal":')
        end=source.index('        if suffix is None:',start)
        source=source[:start]+canonical[get_start:get_end]+source[end:]
        if 'from .critique_reader import JournalReader' not in source:
            source=source.replace('from .critique_journal import CritiqueJournal, CritiqueJournalError, HUMAN as CRITIQUE_HUMAN\n',
                                  'from .critique_journal import CritiqueJournal, CritiqueJournalError, HUMAN as CRITIQUE_HUMAN\nfrom .critique_reader import JournalReader\n')
        return source
    edits = [
        ('from .db import Database, default_db_path, json_load, utc_now\n',
         'from .db import Database, default_db_path, json_load, utc_now\nfrom .critique_journal import CritiqueJournal, CritiqueJournalError, HUMAN as CRITIQUE_HUMAN\nfrom .critique_reader import JournalReader\n'),
        ('            or "/content-artifacts" in path\n', '            or "/content-artifacts" in path\n            or "/critique-journal" in path\n'),
        ('        suffix = parts[3] if len(parts) > 3 else None\n',
         '        suffix = parts[3] if len(parts) > 3 else None\n' + canonical[get_start:get_end]),
        ('        if len(parts) >= 4 and parts[3] == "storyboard-workbench":\n',
         canonical[post_start:post_end] + '        if len(parts) >= 4 and parts[3] == "storyboard-workbench":\n'),
    ]
    for old, new in edits:
        if source.count(old) != 1:
            raise ValueError(f'Runtime marker changed: {old.strip()}')
        source = source.replace(old, new)
    old = '        except SemanticReviewError as error:\n'
    if source.count(old) != 2:
        raise ValueError('Runtime GET/POST error markers changed')
    return source.replace(old, '        except CritiqueJournalError as error:\n            self._json(error.status, error.document())\n' + old)


def journal_index_extension(source: str) -> str:
    if 'id="critique-journal"' in source:
        return source
    panel = (ROOT / 'web/critique-journal-panel.html').read_text()
    edits = [
        ('  <link rel="stylesheet" href="/styles.css">', '  <link rel="stylesheet" href="/styles.css">\n  <link rel="stylesheet" href="/critique-journal.css">'),
        ('        <div class="timeline" id="event-timeline"', panel + '\n        <div class="timeline" id="event-timeline"'),
        ('  <script src="/ai-jobs.js" defer></script>', '  <script src="/ai-jobs.js" defer></script>\n  <script src="/critique-journal.js" defer></script>'),
    ]
    for old,new in edits:
        if source.count(old) != 1:
            raise ValueError('Runtime UI marker changed')
        source = source.replace(old,new)
    return source


def index_extension(source: str) -> str:
    source=journal_index_extension(source)
    if 'id="view-read-review"' in source:
        start=source.index('      <section class="view story-review" id="view-read-review"')
        end=source.index('\n      </section>',start)+len('\n      </section>')
        source=source[:start]+(ROOT/'web/story-review-panel.html').read_text().rstrip()+source[end:]
        return source.replace('Read &amp; review</button>','Drafts &amp; reviews</button>')
    panel=(ROOT/'web/story-review-panel.html').read_text()
    edits=[
        ('  <link rel="stylesheet" href="/critique-journal.css">','  <link rel="stylesheet" href="/critique-journal.css">\n  <link rel="stylesheet" href="/story-review.css">'),
        ('      <div class="rail-note">','      <button class="nav-item story-review-nav" type="button" data-view="read-review" aria-controls="view-read-review"><span aria-hidden="true">R</span>Drafts &amp; reviews</button>\n      <div class="rail-note">'),
        ('      <section class="view active" id="view-studio"',panel+'\n      <section class="view active" id="view-studio"'),
        ('        <article class="provider-panel"','        <div class="story-project-entry" id="story-project-entry"><b>Read manuscripts with their Wisdom review</b><p>Loading pinned projects…</p></div>\n        <article class="provider-panel"'),
        ('  <script src="/critique-journal.js" defer></script>','  <script src="/critique-journal.js" defer></script>\n  <script src="/story-review.js" defer></script>'),
    ]
    for old,new in edits:
        if source.count(old)!=1:raise ValueError('Runtime reader UI marker changed')
        source=source.replace(old,new)
    return source


def app_extension(source: str) -> str:
    previous="  if (typeof bootStoryReview === 'function' && location.hash.startsWith('#read-review/')) { await bootStoryReview(); return; }"
    current="  if (typeof bootStoryReview === 'function' && await bootStoryReview()) return;"
    if previous in source:source=source.replace(previous,current)
    elif current not in source:
        old='  bindNavigation(); bindForms();\n'
        if source.count(old)!=1:raise ValueError('Runtime boot marker changed')
        source=source.replace(old,old+current+'\n')
    old="await refreshAll();focusSoon($$('.project-row')"
    new="if(typeof openStoryReviewProject==='function'&&await openStoryReviewProject(state.projectId))return;"+old
    if new not in source:
        if source.count(old)!=1:raise ValueError('Runtime project-entry marker changed')
        source=source.replace(old,new)
    if "typeof updateStoryReviewSidebar === 'function'" not in source:
        start=source.index('function updateActiveProject(){');end=source.index('\n',start)
        line=source[start:end]
        if not line.endswith(' }'):raise ValueError('Runtime active-project marker changed')
        source=source[:start]+line[:-2]+" if (typeof updateStoryReviewSidebar === 'function') updateStoryReviewSidebar(); }"+source[end:]
    return source


def files(package: Path, web: Path) -> dict[Path, bytes]:
    index=index_extension((web/'index.html').read_text())
    for asset in ['app.js','story-review.js','story-review.css','critique-journal.js']:
        index=re.sub(r'"/'+re.escape(asset)+r'(?:\?[^"]*)?"','"/'+asset+'?v=author-responses-1"',index)
    changes = {package / 'server.py': server_extension((package/'server.py').read_text()).encode(),
               web / 'index.html': index.encode(),
               web / 'app.js': app_extension((web/'app.js').read_text()).encode()}
    for name in ['critique_journal.py','critique_cli.py','critique_reader.py']:
        changes[package/name]=(ROOT/'hapa_wisdom_studio'/name).read_bytes()
    for name in ['critique-journal.js','critique-journal.css','critique-journal-panel.html','story-review.js','story-review.css','story-review-panel.html']:
        changes[web/name]=(ROOT/'web'/name).read_bytes()
    return changes


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--package',type=Path,required=True)
    parser.add_argument('--web',type=Path,required=True)
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--stage',type=Path)
    mode.add_argument('--install',action='store_true')
    parser.add_argument('--backup',type=Path)
    args=parser.parse_args()
    package,web=args.package.resolve(),args.web.resolve()
    if args.stage:
        target=args.stage.resolve()
        if target.exists():raise ValueError('Use a fresh stage directory')
        shutil.copytree(package,target/'hapa_wisdom_studio',ignore=shutil.ignore_patterns('__pycache__'))
        shutil.copytree(web,target/'web')
        package,web=target/'hapa_wisdom_studio',target/'web'
    elif not args.backup:
        raise ValueError('Installation requires an explicit private backup directory')
    changes=files(package,web)
    receipt=[]
    if args.install:
        args.backup.mkdir(parents=True,exist_ok=False,mode=0o700)
    for path,content in changes.items():
        before=path.read_bytes() if path.exists() else None
        if args.install and before is not None:
            backup=args.backup/('package' if path.parent==package else 'web')/path.name
            backup.parent.mkdir(exist_ok=True,mode=0o700);backup.write_bytes(before);backup.chmod(0o600)
        descriptor,temporary=tempfile.mkstemp(prefix='.critique-install-',dir=path.parent)
        try:
            with os.fdopen(descriptor,'wb') as handle:
                handle.write(content);handle.flush();os.fsync(handle.fileno())
            os.replace(temporary,path)
        finally:
            if Path(temporary).exists():Path(temporary).unlink()
        receipt.append({'path':str(path),'beforeSha256':hashlib.sha256(before).hexdigest() if before is not None else None,
                        'afterSha256':hashlib.sha256(content).hexdigest()})
    result={'ok':True,'installed':args.install,'recordedAt':datetime.now(timezone.utc).isoformat(),'files':receipt}
    if args.install:(args.backup/'receipt.json').write_text(json.dumps(result,indent=2))
    print(json.dumps(result,indent=2))


if __name__=='__main__':main()
