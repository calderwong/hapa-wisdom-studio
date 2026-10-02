"""Read-only chapter/annotation projection over immutable critique journal pins."""
from __future__ import annotations
import json
import re
from typing import Any
from .critique_journal import CritiqueJournal, CritiqueJournalError, digest, text_digest

FINDINGS = {'assessment-imported','assessment-corrected','reassessment-imported'}


def chapters(content: str) -> list[dict[str, Any]]:
    headings = list(re.finditer(r'(?m)^#{1,2}\s+(?:Chapter\s+)?(\d{1,3})[ .:—–-]+([^\n]+)', content))
    if not headings:
        headings = list(re.finditer(r'(?m)^#\s+([^\n]+)', content))
        if len(headings)>1: headings=headings[1:]
    if not headings:
        return [{'id':'chapter-01','title':'Manuscript','start':0,'end':len(content),'frontMatter':False}]
    result=[]
    if headings[0].start()>0:
        result.append({'id':'front','title':'Front matter','start':0,'end':headings[0].start(),'frontMatter':True})
    for number,match in enumerate(headings,1):
        title=match.group(0).lstrip('#').strip()
        result.append({'id':f'chapter-{number:02}','title':title,'start':match.start(),
                       'end':headings[number].start() if number<len(headings) else len(content),'frontMatter':False})
    return result


def blocks(content: str, chapter: dict[str, Any], manuscript_id: str) -> list[dict[str, Any]]:
    output=[];start=chapter['start'];pending='';fenced=False;cursor=start
    def flush():
        nonlocal pending,start
        if pending.strip():
            left=len(pending)-len(pending.lstrip());value=pending.strip();begin=start+left;end=begin+len(value)
            first=value.splitlines()[0];heading=re.match(r'^(#{1,6})\s+(.+)',first)
            kind='heading' if heading else 'code' if value.startswith('```') else 'list' if re.match(r'^(?:[-*+] |\d+\. )',first) else 'paragraph'
            output.append({'id':'block-'+digest({'manuscript':manuscript_id,'start':begin,'end':end})[:18],
                           'start':begin,'end':end,'text':value,'kind':kind,
                           'level':len(heading.group(1)) if heading else None,'title':heading.group(2) if heading else None})
        pending=''
    for line in content[chapter['start']:chapter['end']].splitlines(keepends=True):
        if not pending:start=cursor
        if line.lstrip().startswith('```'):fenced=not fenced
        if not line.strip() and not fenced:flush()
        else:pending+=line
        cursor+=len(line)
    flush();return output


class JournalReader:
    def __init__(self,journal: CritiqueJournal):self.journal=journal

    @staticmethod
    def editorial_proposals(events,pin):
        if pin is None:return []
        groups={}
        for event in events:
            if event['kind'] not in {'action-proposed','response-added'}:continue
            try:receipt=json.loads(event['data']['rationale'])
            except (ValueError,TypeError):continue
            if not isinstance(receipt,dict) or receipt.get('schemaVersion') not in {
                'hapa.editorial-alternative-receipt.v1','hapa.editorial-plan-receipt.v1','hapa.editorial-document-part.v1'}:continue
            if receipt.get('basisManuscriptEventId')!=pin['eventId'] or receipt.get('basisSha256')!=pin['data']['sha256']:continue
            if receipt.get('status')!='unapplied-unaccepted-unreassessed':continue
            key=(receipt.get('proposalId'),receipt.get('proposalSourceSha256'))
            group=groups.setdefault(key,{'proposalId':key[0],'sourceSha256':key[1],'status':'unapplied-unaccepted-unreassessed','plan':None,'alternatives':{},'parts':[],'eventIds':[]})
            group['eventIds'].append(event['eventId'])
            kind=receipt['schemaVersion']
            if kind=='hapa.editorial-plan-receipt.v1':group['plan']={**receipt,'eventId':event['eventId']}
            elif kind=='hapa.editorial-alternative-receipt.v1':
                entry=group['alternatives'].setdefault(receipt['changeId'],{**receipt,'actionEventIds':[]})
                entry['actionEventIds'].append(event['eventId'])
            else:group['parts'].append(receipt)
        output=[]
        for group in groups.values():
            parts=sorted(group.pop('parts'),key=lambda p:p['part']);text=''.join(p['text'] for p in parts)
            expected=group['plan']['beforeAfterSha256'] if group['plan'] else None
            complete=bool(parts) and [p['part'] for p in parts]==list(range(1,parts[0]['parts']+1)) and all(p['documentSha256']==expected for p in parts) and text_digest(text)==expected
            group.update(alternatives=list(group['alternatives'].values()),beforeAfterText=text if complete else None,comparisonStatus='complete-exact-source' if complete else 'missing-or-incomplete',readModelRebuiltFromEvents=True)
            output.append(group)
        return output

    def _context(self,project: str,manuscript_id: str|None):
        events=self.journal.events(project);pins=[e for e in events if e['kind']=='manuscript-pinned']
        target=next((e for e in reversed(events) if e['kind']=='reading-target-selected'),None)
        selected=manuscript_id or (target['data']['manuscriptEventId'] if target else None)
        pin=next((e for e in pins if e['eventId']==selected),None) if selected else (pins[-1] if pins else None)
        if manuscript_id and pin is None:raise CritiqueJournalError('Manuscript snapshot outside this project','critique_scope_unknown',404)
        if pin and text_digest(pin['data']['content'])!=pin['data']['sha256']:raise CritiqueJournalError('Manuscript snapshot digest mismatch','critique_source_mismatch',409)
        return events,pins,pin

    def manifest(self,project: str,manuscript_id: str|None=None) -> dict[str,Any]:
        events,pins,pin=self._context(project,manuscript_id)
        project_row=self.journal.db.one('SELECT id,name FROM projects WHERE id=?',(project,))
        catalog=next((e for e in reversed(events) if e['kind']=='catalog-pinned'),None)
        findings=[e for e in events if e['kind'] in FINDINGS]
        content=pin['data']['content'] if pin else '';sections=chapters(content) if pin else []
        annotations=[];unresolved=[];unlocated=[];seen=set()
        by_id={e['eventId']:e for e in events}
        def annotate(card,finding,start,end,kind,label,revision=None,responses=None):
            if not 0<=start<end<=len(content):return
            key=(card,finding,start,end,kind,revision)
            if key in seen:return
            seen.add(key)
            section=next((c for c in sections if c['start']<=start<c['end']),None)
            annotations.append({'id':'anchor-'+digest(key)[:20],'cardId':card,'findingEventId':finding,
                                'start':start,'end':end,'kind':kind,'label':label,
                                'chapterId':section['id'] if section else None,'revisionEventId':revision,
                                'responseEventIds':responses or []})
        def evidence(value):
            if isinstance(value,dict):
                for key,item in value.items():
                    if key in {'quote','exact_text','exact_excerpt','exact_baseline_excerpt','exact_baseline_evidence'} and isinstance(item,str) and item.strip():yield item
                    yield from evidence(item)
            elif isinstance(value,list):
                for item in value:yield from evidence(item)
        if pin:
            for finding in findings:
                data=finding['data']
                if data['manuscriptEventId']!=pin['eventId']:continue
                for quote in dict.fromkeys(evidence([data['vector'],data['outputs']['preserve note']])):
                    if content.count(quote)==1:
                        start=content.index(quote);annotate(data['cardId'],finding['eventId'],start,start+len(quote),'assessment-evidence','Exact evidence quoted by this assessment',data['revisionEventId'],data['responseEventIds'])
                    else:unlocated.append({'cardId':data['cardId'],'findingEventId':finding['eventId'],'reason':'Quoted evidence did not resolve uniquely in this snapshot; no exact location claimed.'})
            for revision in (e for e in events if e['kind']=='revision-linked'):
                data=revision['data'];after=data['manuscriptEventId']==pin['eventId'];before=data['baselineManuscriptEventId']==pin['eventId']
                if not (after or before):continue
                for finding_id in data['findingEventIds']:
                    finding=by_id[finding_id];card=finding['data']['cardId']
                    for passage in data['passages']:
                        if passage['label'].startswith('Whole manuscript comparison'):continue
                        start,end=(passage['afterStart'],passage['afterEnd']) if after else (passage['beforeStart'],passage['beforeEnd'])
                        if start==0 and end==len(content):continue
                        annotate(card,finding_id,start,end,'candidate-context' if after else 'baseline-context',passage['label'],revision['eventId'],data['responseEventIds'])
                    try:receipt=json.loads(data['rationale'])
                    except (ValueError,TypeError):receipt={}
                    if after and isinstance(receipt,dict) and receipt.get('schemaVersion')=='hapa.editorial-revision-link-receipt.v1':
                        unresolved.extend({'cardId':card,'findingEventId':finding_id,'revisionEventId':revision['eventId'],**item} for item in receipt.get('unresolvedSpanLinks',[]) if isinstance(item,dict))
        cards=[]
        for card in catalog['data']['cards'] if catalog else []:
            linked=[f for f in findings if f['data']['cardId']==card['cardId']]
            current=[f for f in linked if pin and f['data']['manuscriptEventId']==pin['eventId']]
            latest=(current or linked)[-1] if linked else None
            cards.append({'cardId':card['cardId'],'name':card['name'],'deck':card['deck'],
                          'findingEventId':latest['eventId'] if latest else None,
                          'assessmentManuscriptEventId':latest['data']['manuscriptEventId'] if latest else None,
                          'priority':latest['data']['outputs']['priority score'] if latest else None,
                          'exactAnchorCount':sum(a['cardId']==card['cardId'] for a in annotations),
                          'findingEventIds':[f['eventId'] for f in linked]})
        for section in sections:
            section['cardIds']=sorted({a['cardId'] for a in annotations if section['start']<=a['start']<section['end']})
            section['anchorCount']=sum(section['start']<=a['start']<section['end'] for a in annotations)
        summaries=[{'eventId':e['eventId'],'revisionLabel':e['data']['revisionLabel'],'sha256':e['data']['sha256'],
                    'chapterCount':sum(not c['frontMatter'] for c in chapters(e['data']['content']))} for e in pins]
        journal_projection=self.journal.projection(project);summary=journal_projection['summary']
        target=journal_projection['readingTarget'];target_pin=by_id.get(target['manuscriptEventId']) if target else None
        if target:
            target={**target,'revisionLabel':target_pin['data']['revisionLabel'],'chapterCount':sum(not c['frontMatter'] for c in chapters(target_pin['data']['content'])),'authority':'reading-intent-only; no approval or canon acceptance'}
        initial=pins[0] if pins else None
        timeline=[]
        if initial:
            timeline.append({'kind':'initial-draft','label':'Initial short draft','revisionLabel':initial['data']['revisionLabel'],'manuscriptEventId':initial['eventId']})
            timeline.append({'kind':'initial-critiques','label':'Initial Wisdom reviews','count':sum(f['kind']=='assessment-imported' for f in findings),'manuscriptEventId':initial['eventId']})
        if target:
            timeline.append({'kind':'intended-draft','label':'Rewritten and expanded reading draft','revisionLabel':target['revisionLabel'],'wordCount':target['narrativeWordCount'],'manuscriptEventId':target['manuscriptEventId']})
            timeline.append({'kind':'reassessments','label':'Reviews of the expanded draft','count':sum(f['kind']=='reassessment-imported' and f['data']['manuscriptEventId']==target['manuscriptEventId'] for f in findings),'manuscriptEventId':target['manuscriptEventId']})
            proposals=self.editorial_proposals(events,target_pin)
            timeline.append({'kind':'unapplied-proposals','label':'Unapplied editorial proposals','count':sum(len(p['alternatives']) for p in proposals),'manuscriptEventId':target['manuscriptEventId']})
        summary={**summary,'assessmentsForSelectedRevision':sum(pin is not None and f['data']['manuscriptEventId']==pin['eventId'] for f in findings),
                 'revisionLinks':sum(e['kind']=='revision-linked' for e in events),'exactPassageLinks':len(annotations),'unresolvedAnchors':len(unresolved)}
        return {'schemaVersion':'hapa.critique-reader.v1','projectId':project,'projectName':project_row['name'],
                'manuscripts':summaries,'selectedManuscriptEventId':pin['eventId'] if pin else None,
                'sha256':pin['data']['sha256'] if pin else None,'revisionLabel':pin['data']['revisionLabel'] if pin else None,
                'chapters':sections,'annotations':annotations,'cards':cards,'unresolvedAnchors':unresolved,
                'unlocatedEvidence':unlocated,'summary':summary,'editorialProposals':self.editorial_proposals(events,pin),
                'readingTarget':target,'viewingIntendedDraft':bool(target and pin and target['manuscriptEventId']==pin['eventId']),'historyTimeline':timeline,
                'status':'pinned-private-review-snapshot' if pin else 'no-journal-manuscript',
                'acceptedHeadMutationPerformed':False,'readModelRebuiltFromEvents':True}

    def chapter(self,project: str,manuscript_id: str,chapter_id: str) -> dict[str,Any]:
        manifest=self.manifest(project,manuscript_id)
        section=next((c for c in manifest['chapters'] if c['id']==chapter_id),None)
        if section is None:raise CritiqueJournalError('Chapter outside this manuscript','critique_scope_unknown',404)
        pin=self.journal.get(project,manuscript_id);content=pin['data']['content']
        anchors=[a for a in manifest['annotations'] if a['start']<section['end'] and a['end']>section['start']]
        return {'schemaVersion':'hapa.critique-reader-chapter.v1','projectId':project,'manuscriptEventId':manuscript_id,
                'sha256':pin['data']['sha256'],'revisionLabel':pin['data']['revisionLabel'],'chapter':section,
                'blocks':blocks(content,section,manuscript_id),'annotations':anchors,
                'text':content[section['start']:section['end']],'textSha256':text_digest(content[section['start']:section['end']])}

    def comparison(self,project: str,finding_id: str) -> dict[str,Any]:
        """Exact original evidence and attributed current context, without inferred alignment."""
        events,pins,current=self._context(project,None)
        by_id={e['eventId']:e for e in events};selected=self.journal.get(project,finding_id)
        if selected['kind'] not in FINDINGS:
            raise CritiqueJournalError('Comparison requires an assessment','critique_scope_unknown',404)
        original=selected;seen=set()
        while original['data'].get('supersedesEventId'):
            if original['eventId'] in seen:raise CritiqueJournalError('Assessment lineage cycle')
            seen.add(original['eventId']);previous=by_id.get(original['data']['supersedesEventId'])
            if previous is None or previous['kind'] not in FINDINGS:break
            original=previous
        source=by_id[original['data']['manuscriptEventId']]
        def descriptor(pin):
            return {'manuscriptEventId':pin['eventId'],'revisionLabel':pin['data']['revisionLabel'],'sha256':pin['data']['sha256']}
        def location(pin,start,end):
            content=pin['data']['content'];section=next(c for c in chapters(content) if c['start']<=start<c['end'])
            block=next((b for b in blocks(content,section,pin['eventId']) if b['start']<=start<b['end']),None)
            left=max(section['start'],start-240);right=min(section['end'],end+240)
            return {**descriptor(pin),'chapterId':section['id'],'chapterTitle':section['title'],'blockId':block['id'] if block else None,
                    'start':start,'end':end,'quote':content[start:end],'context':content[left:right],'contextStart':left,'contextEnd':right}
        def evidence(value):
            if isinstance(value,dict):
                for key,item in value.items():
                    if key in {'quote','exact_text','exact_excerpt','exact_baseline_excerpt','exact_baseline_evidence'} and isinstance(item,str) and item.strip():yield item
                    yield from evidence(item)
            elif isinstance(value,list):
                for item in value:yield from evidence(item)
        quotes=[];source_text=source['data']['content'];current_text=current['data']['content'] if current else ''
        for quote in dict.fromkeys(evidence([original['data']['vector'],original['data']['outputs']['preserve note']])):
            count=source_text.count(quote);source_location=location(source,source_text.index(quote),source_text.index(quote)+len(quote)) if count==1 else None
            retained=count==1 and current is not None and current_text.count(quote)==1
            current_location=location(current,current_text.index(quote),current_text.index(quote)+len(quote)) if retained else None
            quotes.append({'quote':quote,'originalLocation':source_location,'originalStatus':'exact-unique' if count==1 else 'ambiguous' if count else 'not-located',
                           'currentLocation':current_location,'currentStatus':'retained-exact' if retained else 'no-direct-match'})
        related=[]
        for revision in events:
            if revision['kind']!='revision-linked' or not current:continue
            d=revision['data']
            if original['eventId'] not in d['findingEventIds'] or d['baselineManuscriptEventId']!=source['eventId'] or d['manuscriptEventId']!=current['eventId']:continue
            for passage in d['passages']:
                if passage['label'].startswith('Whole manuscript comparison') or (passage['afterStart']==0 and passage['afterEnd']==len(current_text)):continue
                related.append({'revisionEventId':revision['eventId'],'label':passage['label'],'directReplacementClaimed':False,
                    'original':location(source,passage['beforeStart'],passage['beforeEnd']),
                    'current':location(current,passage['afterStart'],passage['afterEnd'])})
        assessed=by_id[selected['data']['manuscriptEventId']]
        return {'schemaVersion':'hapa.critique-reader-comparison.v1','projectId':project,'cardId':selected['data']['cardId'],
                'findingEventId':selected['eventId'],'originalFindingEventId':original['eventId'],
                'assessedVersion':descriptor(assessed),'original':descriptor(source),'current':descriptor(current) if current else None,
                'originalEvidence':quotes,'relatedCurrentContexts':related,
                'alignmentLimit':'Only an unchanged unique exact quote is a direct match. Recorded revision contexts are related context, not asserted replacements.',
                'readModelRebuiltFromEvents':True}
