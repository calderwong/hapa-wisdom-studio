"""Read-only chapter/annotation projection over immutable critique journal pins."""
from __future__ import annotations
import json
import re
from typing import Any
from .critique_journal import CritiqueJournal, CritiqueJournalError, digest, text_digest

FINDINGS = {'assessment-imported','assessment-corrected','reassessment-imported'}


def chapters(content: str) -> list[dict[str, Any]]:
    headings = list(re.finditer(r'(?m)^#{1,2}\s+(?:(?:Chapter\s+)?(?P<number>\d{1,3})(?P<suffix>[a-z]?)[ .:—–·-]+|(?P<interlude>Interlude)[ .:—–·-]+)(?P<title>[^\n]+)', content))
    numbered=bool(headings)
    if not headings:
        headings = list(re.finditer(r'(?m)^#\s+([^\n]+)', content))
        if len(headings)>1: headings=headings[1:]
    if not headings:
        return [{'id':'chapter-01','title':'Manuscript','start':0,'end':len(content),'frontMatter':False}]
    result=[]
    if headings[0].start()>0:
        result.append({'id':'front','title':'Front matter','start':0,'end':headings[0].start(),'frontMatter':True})
    preceding=0;interludes={}
    for number,match in enumerate(headings,1):
        title=match.group(0).lstrip('#').strip()
        if numbered and match.group('interlude'):
            interludes[preceding]=interludes.get(preceding,0)+1
            section_id=f'chapter-{preceding:02}'+chr(96+interludes[preceding]);kind='interlude'
        else:
            preceding=int(match.group('number')) if numbered else number
            suffix=match.group('suffix') if numbered else ''
            section_id=f'chapter-{preceding:02}'+suffix;kind='interlude' if suffix else 'chapter'
        result.append({'id':section_id,'kind':kind,'title':title,'start':match.start(),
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


QUOTE_KEYS = {'quote','exact_text','exact_excerpt','exact_baseline_excerpt','exact_baseline_evidence'}


def evidence_locations(value, content, manuscript_hash):
    """Resolve source-bound Unicode spans; never guess a repeated quotation."""
    seen=set()
    def walk(node):
        if isinstance(node,dict):
            for key,quote in node.items():
                if key not in QUOTE_KEYS or not isinstance(quote,str) or not quote.strip():continue
                start=end=None;status='not-located'
                pairs=[('manuscript_unicode_start','manuscript_unicode_end'),
                       ('manuscript_start_offset_unicode','manuscript_end_offset_unicode'),('start_char','end_char')]
                if node.get('manuscript_path') or str(node.get('path','')).endswith('/MANUSCRIPT.md'):
                    pairs.extend([('unicode_start','unicode_end_exclusive'),('unicode_start','unicode_end')])
                pair=next(((a,b) for a,b in pairs if b in node),None) or next(((a,b) for a,b in pairs if a in node),None)
                hashes=[node[k] for k in ('quote_sha256','span_sha256','text_sha256') if k in node]
                bound=node.get('manuscript_sha256',manuscript_hash)==manuscript_hash and all(h==text_digest(quote) for h in hashes)
                if not bound:status='source-mismatch'
                elif pair:
                    a,b=(node.get(k) for k in pair)
                    if type(a)==int and type(b)==int and 0<=a<b<=len(content) and content[a:b]==quote:
                        start,end,status=a,b,'exact-recorded-span'
                    else:status='invalid-recorded-span'
                elif content.count(quote)==1:start=content.index(quote);end=start+len(quote);status='exact-unique'
                elif content.count(quote)>1:status='ambiguous'
                item=(quote,start,end,status)
                if item not in seen:seen.add(item);yield item
            for child in node.values():yield from walk(child)
        elif isinstance(node,list):
            for child in node:yield from walk(child)
    yield from walk(value)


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

    @staticmethod
    def narrative_preview(events):
        for event in reversed(events):
            if event['kind']!='reading-target-selected':continue
            try:receipt=json.loads(event['data']['rationale'])
            except (ValueError,TypeError):continue
            if not isinstance(receipt,dict) or receipt.get('schemaVersion')!='hapa.narrative-preview-reading-target.v1':continue
            pin=next((e for e in events if e['eventId']==event['data']['manuscriptEventId'] and e['kind']=='manuscript-pinned'),None)
            if not pin or receipt.get('manuscriptSha256')!=pin['data']['sha256'] or receipt.get('completeBook') is not False or receipt.get('narrativeWordCount')!=event['data']['narrativeWordCount'] or receipt.get('priorCompleteTargetEventId')!=event['data']['supersedesEventId']:continue
            notes=receipt.get('sourceNotes',[])
            if not isinstance(notes,list) or any(not isinstance(n,dict) or not isinstance(n.get('content'),str) or text_digest(n['content'])!=n.get('sha256') for n in notes):continue
            previous=next((e for e in events if e['eventId']==receipt.get('priorCompleteTargetEventId') and e['kind']=='reading-target-selected'),None)
            prior=next((e for e in events if previous and e['eventId']==previous['data']['manuscriptEventId'] and e['kind']=='manuscript-pinned'),None)
            if not prior:continue
            return {**receipt,'manuscriptEventId':pin['eventId'],'readingTargetEventId':event['eventId'],
                    'revisionLabel':pin['data']['revisionLabel'],'priorCompleteManuscriptEventId':prior['eventId'],
                    'priorCompleteRevisionLabel':prior['data']['revisionLabel'],'priorCompleteTarget':previous['data']}
        return None

    def _context(self,project: str,manuscript_id: str|None):
        events=self.journal.events(project);pins=[e for e in events if e['kind']=='manuscript-pinned']
        target=next((e for e in reversed(events) if e['kind']=='reading-target-selected'),None)
        selected=manuscript_id or (target['data']['manuscriptEventId'] if target else None)
        pin=next((e for e in pins if e['eventId']==selected),None) if selected else (pins[-1] if pins else None)
        if manuscript_id and pin is None:raise CritiqueJournalError('Manuscript snapshot outside this project','critique_scope_unknown',404)
        if pin and text_digest(pin['data']['content'])!=pin['data']['sha256']:raise CritiqueJournalError('Manuscript snapshot digest mismatch','critique_source_mismatch',409)
        return events,pins,pin

    @staticmethod
    def narrative_draft(events):
        by_id={e['eventId']:e for e in events}
        for event in reversed(events):
            if event['kind']!='reading-target-selected':continue
            try:receipt=json.loads(event['data']['rationale'])
            except (ValueError,TypeError):continue
            if not isinstance(receipt,dict) or receipt.get('schemaVersion')!='hapa.narrative-draft-reading-target.v1':continue
            pin=by_id.get(event['data']['manuscriptEventId']);document=by_id.get(receipt.get('supportingDocumentEventId'));previous=by_id.get(receipt.get('priorCompleteTargetEventId'))
            if not pin or not document or document['kind']!='source-document-pinned' or document['data']['manuscriptEventId']!=pin['eventId'] or document['data']['sha256']!=receipt.get('supportingDocumentSha256') or receipt.get('manuscriptSha256')!=pin['data']['sha256'] or receipt.get('narrativeWordCount')!=event['data']['narrativeWordCount'] or not previous or previous['kind']!='reading-target-selected':continue
            try:bundle=json.loads(document['data']['content'])
            except (ValueError,TypeError):continue
            if not isinstance(bundle,dict) or bundle.get('schemaVersion')!='hapa.narrative-companion-bundle.v1':continue
            sections=chapters(pin['data']['content']);section_ids=[c['id'] for c in sections if not c['frontMatter']]
            notes=bundle.get('sourceNotes',[]);review=bundle.get('authorReadthrough',{})
            if receipt.get('sectionOrder')!=section_ids or not isinstance(notes,list) or [n.get('chapterId') for n in notes if isinstance(n,dict)]!=section_ids:continue
            if any(not isinstance(n.get('content'),str) or text_digest(n['content'])!=n.get('sha256') for n in notes) or not isinstance(review,dict) or not isinstance(review.get('content'),str) or text_digest(review['content'])!=review.get('sha256'):continue
            return {**receipt,'manuscriptEventId':pin['eventId'],'readingTargetEventId':event['eventId'],
                    'revisionLabel':pin['data']['revisionLabel'],'priorCompleteTarget':previous['data'],
                    'priorCompleteManuscriptEventId':previous['data']['manuscriptEventId'],'sourceNotes':notes,
                    'authorReadthrough':review,'deliveryDocuments':bundle.get('deliveryDocuments',[])}
        return None

    @staticmethod
    def author_responses(events,pin):
        if not pin:return None
        for event in reversed(events):
            if event['kind']!='source-document-pinned' or event['data']['documentRole']!='editorial-response-bundle' or event['data']['manuscriptEventId']!=pin['eventId']:continue
            try:bundle=json.loads(event['data']['content'])
            except (ValueError,TypeError):continue
            if bundle.get('schemaVersion')!='hapa.editorial-response-bundle.v1' or bundle.get('manuscriptSha256')!=pin['data']['sha256']:continue
            docs={d['path']:d for d in bundle.get('documents',[]) if text_digest(d['content'])==d['sha256']}
            if not all(path in docs for path in ['SUMMARY.md','PRIORITIZED_PROPOSAL.md','RESPONSES.json','PROPOSALS.json']):continue
            responses=json.loads(docs['RESPONSES.json']['content']);proposals=json.loads(docs['PROPOSALS.json']['content'])
            registered=0
            for response in events:
                if response['kind']!='response-added':continue
                try:receipt=json.loads(response['data']['rationale'])
                except (ValueError,TypeError):continue
                if isinstance(receipt,dict) and receipt.get('schemaVersion')=='hapa.editorial-author-response-receipt.v1' and receipt.get('sourceBundleEventId')==event['eventId']:registered+=1
            return {'sourceBundleEventId':event['eventId'],'sourceBundleSha256':event['data']['sha256'],'manuscriptEventId':pin['eventId'],
                    'authorship':'machine-authored','status':'responses-and-proposals-only; no revision or human acceptance',
                    'registeredResponseCount':registered,'sourceResponseRecordCount':responses['response_count'],'dispositionCounts':responses['disposition_counts'],
                    'summary':docs['SUMMARY.md'],'proposal':docs['PRIORITIZED_PROPOSAL.md'],'proposals':proposals['proposals']}
        return None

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
        if pin:
            for finding in findings:
                data=finding['data']
                if data['manuscriptEventId']!=pin['eventId']:continue
                for quote,start,end,status in evidence_locations([data['vector'],data['outputs']['preserve note']],content,pin['data']['sha256']):
                    if start is not None:
                        annotate(data['cardId'],finding['eventId'],start,end,'assessment-evidence','Exact evidence quoted by this assessment',data['revisionEventId'],data['responseEventIds'])
                    else:unlocated.append({'cardId':data['cardId'],'findingEventId':finding['eventId'],'reason':status+'; no exact location claimed.'})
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
                          'reassessmentManuscriptEventId':next((f['data']['manuscriptEventId'] for f in reversed(linked) if f['kind']=='reassessment-imported'),None),
                          'priority':latest['data']['outputs']['priority score'] if latest else None,
                          'exactAnchorCount':sum(a['cardId']==card['cardId'] for a in annotations),
                          'findingEventIds':[f['eventId'] for f in linked]})
        for section in sections:
            section['cardIds']=sorted({a['cardId'] for a in annotations if section['start']<=a['start']<section['end']})
            section['anchorCount']=sum(section['start']<=a['start']<section['end'] for a in annotations)
        summaries=[{'eventId':e['eventId'],'revisionLabel':e['data']['revisionLabel'],'sha256':e['data']['sha256'],
                    'chapterCount':sum(not c['frontMatter'] and c.get('kind')!='interlude' for c in chapters(e['data']['content'])),
                    'interludeCount':sum(c.get('kind')=='interlude' for c in chapters(e['data']['content']))} for e in pins]
        journal_projection=self.journal.projection(project);summary=journal_projection['summary']
        target=journal_projection['readingTarget'];target_pin=by_id.get(target['manuscriptEventId']) if target else None
        if target:
            target_sections=chapters(target_pin['data']['content'])
            target={**target,'revisionLabel':target_pin['data']['revisionLabel'],'chapterCount':sum(not c['frontMatter'] and c.get('kind')!='interlude' for c in target_sections),'interludeCount':sum(c.get('kind')=='interlude' for c in target_sections),'authority':'reading-intent-only; no approval or canon acceptance'}
        viewed_count=next((e['data'] for e in reversed(events) if pin and e['kind']=='reading-target-selected' and e['data']['manuscriptEventId']==pin['eventId']),None)
        viewed={'manuscriptEventId':pin['eventId'],'revisionLabel':pin['data']['revisionLabel'],
                'chapterCount':sum(not c['frontMatter'] and c.get('kind')!='interlude' for c in sections),'interludeCount':sum(c.get('kind')=='interlude' for c in sections),
                'narrativeWordCount':viewed_count['narrativeWordCount'] if viewed_count else sum(len(content[c['start']:c['end']].split('## Source notes')[0].split()) for c in sections if not c['frontMatter']),
                'wordCountMethod':viewed_count['wordCountMethod'] if viewed_count else 'Calculated legacy count: whitespace words in numbered chapters before Source notes, including chapter headings and citation markers; front matter and source notes excluded.',
                'wordCountBasis':'recorded-reading-target' if viewed_count else 'calculated-legacy-before-source-notes'} if pin else None
        preview=self.narrative_preview(events)
        narrative=self.narrative_draft(events)
        history_target=narrative['priorCompleteTarget'] if narrative and target and target['manuscriptEventId']==narrative['manuscriptEventId'] else preview['priorCompleteTarget'] if preview and target and target['manuscriptEventId']==preview['manuscriptEventId'] else target
        history_pin=by_id.get(history_target['manuscriptEventId']) if history_target else None
        initial=pins[0] if pins else None
        timeline=[]
        if initial:
            timeline.append({'kind':'initial-draft','label':'Initial short draft','revisionLabel':initial['data']['revisionLabel'],'manuscriptEventId':initial['eventId']})
            timeline.append({'kind':'initial-critiques','label':'Initial Wisdom reviews','count':sum(f['kind']=='assessment-imported' and f['data']['manuscriptEventId']==initial['eventId'] for f in findings),'manuscriptEventId':initial['eventId']})
        if history_target:
            timeline.append({'kind':'intended-draft','label':'Rewritten and expanded complete draft','revisionLabel':history_pin['data']['revisionLabel'],'wordCount':history_target['narrativeWordCount'],'manuscriptEventId':history_target['manuscriptEventId']})
            timeline.append({'kind':'reassessments','label':'Reviews of the expanded draft','count':sum(f['kind']=='reassessment-imported' and f['data']['manuscriptEventId']==history_target['manuscriptEventId'] for f in findings),'manuscriptEventId':history_target['manuscriptEventId']})
            proposals=self.editorial_proposals(events,history_pin)
            timeline.append({'kind':'unapplied-proposals','label':'Unapplied editorial proposals','count':sum(len(p['alternatives']) for p in proposals),'manuscriptEventId':history_target['manuscriptEventId']})
        if preview:
            timeline.append({'kind':'narrative-preview','label':'New narrative preview; full draft in progress','wordCount':preview['narrativeWordCount'],'sampleCount':len(preview['sampleChapters']),'manuscriptEventId':preview['manuscriptEventId']})
        if narrative:
            timeline.append({'kind':'intended-narrative-draft','label':'Current full narrative draft; independent Card reviews','wordCount':narrative['narrativeWordCount'],'manuscriptEventId':narrative['manuscriptEventId'],'revisionLabel':narrative['revisionLabel']})
        summary={**summary,'assessmentsForSelectedRevision':sum(pin is not None and f['data']['manuscriptEventId']==pin['eventId'] for f in findings),
                 'assessedCardsForSelectedRevision':len({f['data']['cardId'] for f in findings if pin and f['data']['manuscriptEventId']==pin['eventId']}),
                 'selectedRevisionResponses':sum(e['kind']=='response-added' and by_id[e['data']['findingEventId']]['data']['manuscriptEventId']==pin['eventId'] for e in events) if pin else 0,
                 'selectedRevisionMissingResponses':sum(pin is not None and f['data']['manuscriptEventId']==pin['eventId'] and not any(e['kind']=='response-added' and e['data']['findingEventId']==f['eventId'] for e in events) for f in findings),
                 'selectedRevisionMissingHumanDecisions':sum(pin is not None and f['data']['manuscriptEventId']==pin['eventId'] and not any(e['kind']=='decision-recorded' and e['data']['findingEventId']==f['eventId'] for e in events) for f in findings),
                 'selectedRevisionOutstandingFindings':sum(pin is not None and by_id[o['findingEventId']]['data']['manuscriptEventId']==pin['eventId'] for o in journal_projection['outstanding']),
                 'revisionLinks':sum(e['kind']=='revision-linked' for e in events),'exactPassageLinks':len(annotations),'unresolvedAnchors':len(unresolved)}
        return {'schemaVersion':'hapa.critique-reader.v1','projectId':project,'projectName':project_row['name'],
                'manuscripts':summaries,'selectedManuscriptEventId':pin['eventId'] if pin else None,
                'sha256':pin['data']['sha256'] if pin else None,'revisionLabel':pin['data']['revisionLabel'] if pin else None,
                'viewedManuscript':viewed,
                'chapters':sections,'annotations':annotations,'cards':cards,'unresolvedAnchors':unresolved,
                'authorResponses':self.author_responses(events,pin),'unlocatedEvidence':unlocated,'summary':summary,'editorialProposals':self.editorial_proposals(events,pin),
                'previewEntry':preview,'preview':preview if pin and preview and pin['eventId']==preview['manuscriptEventId'] else None,
                'narrativeDraftEntry':narrative,'narrativeDraft':narrative if pin and narrative and pin['eventId']==narrative['manuscriptEventId'] else None,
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

    def comparison(self,project: str,finding_id: str,manuscript_id: str|None=None) -> dict[str,Any]:
        """Exact original evidence and attributed current context, without inferred alignment."""
        events,pins,current=self._context(project,manuscript_id)
        by_id={e['eventId']:e for e in events};selected=self.journal.get(project,finding_id)
        if selected['kind'] not in FINDINGS:
            raise CritiqueJournalError('Comparison requires an assessment','critique_scope_unknown',404)
        independent=selected['data']['source'].get('wrapper',{}).get('assessmentPhase')=='independent-new-candidate'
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
        if independent:
            assessed=by_id[selected['data']['manuscriptEventId']];d=selected['data']
            exact=[{'quote':quote,'location':location(assessed,start,end) if start is not None else None,'status':status}
                   for quote,start,end,status in evidence_locations([d['vector'],d['outputs']['preserve note']],assessed['data']['content'],assessed['data']['sha256'])]
            prior=[{'findingEventId':event_id,'version':descriptor(by_id[by_id[event_id]['data']['manuscriptEventId']]),
                    'quality':by_id[event_id]['data']['vector']['quality_score'],'priority':by_id[event_id]['data']['outputs']['priority score']}
                   for event_id in d['source']['wrapper'].get('priorReviewEventIds',[])]
            return {'schemaVersion':'hapa.critique-reader-comparison.v1','projectId':project,'cardId':d['cardId'],
                    'findingEventId':selected['eventId'],'mode':'independent-new-candidate','assessedVersion':descriptor(assessed),
                    'assessedEvidence':exact,'priorReviews':prior,'sourcePacketEventId':d['source']['wrapper'].get('packetEventId'),
                    'alignmentLimit':'Independent judgment of this exact manuscript. Prior reviews are historical references; no replacement alignment, measured gain or acceptance is asserted.',
                    'readModelRebuiltFromEvents':True}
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
        # A whole-book revision link may have no explicit passage pair. The
        # descendant reassessment's exact current evidence still supplies
        # related context; it never creates original/replacement equivalence.
        current_assessments=[];unlocated_current=[]
        def descends_from_original(finding):
            cursor=finding;visited=set()
            while cursor['eventId'] not in visited:
                if cursor['eventId']==original['eventId']:return True
                visited.add(cursor['eventId']);previous=by_id.get(cursor['data'].get('supersedesEventId'))
                if previous is None or previous['kind'] not in FINDINGS:return False
                cursor=previous
            return False
        if current:
            for finding in events:
                d=finding['data']
                if finding['kind'] not in FINDINGS or d['cardId']!=original['data']['cardId'] or d['manuscriptEventId']!=current['eventId'] or finding['eventId']==original['eventId'] or not descends_from_original(finding):continue
                current_assessments.append(finding['eventId'])
                for quote in dict.fromkeys(evidence([d['vector'],d['outputs']['preserve note']])):
                    count=current_text.count(quote)
                    if count!=1:
                        unlocated_current.append({'findingEventId':finding['eventId'],'quote':quote,'reason':'Quoted current evidence is not uniquely located in the pinned current manuscript.'})
                        continue
                    start=current_text.index(quote);end=start+len(quote)
                    if any(pair['current']['start']==start and pair['current']['end']==end and pair.get('findingEventId')==finding['eventId'] for pair in related):continue
                    related.append({'revisionEventId':d['revisionEventId'],'findingEventId':finding['eventId'],
                        'contextSource':'linked-current-reassessment-evidence','label':'Exact current passage cited by the linked reassessment',
                        'directReplacementClaimed':False,'original':None,'current':location(current,start,end)})
        related.sort(key=lambda pair:(pair['current']['start'],pair['current']['end']))
        direct_count=sum(q['currentLocation'] is not None for q in quotes)
        if direct_count:
            reason='Uniquely retained original quotations are identified individually. Additional current contexts are related evidence, not replacement matches.'
        elif related:
            reason='No original quotation has a unique unchanged match in the current draft. The recorded revision/reassessment supplies related current passages; no one-to-one replacement alignment is recorded.'
        else:
            reason='No original quotation has a unique unchanged match, and no uniquely located current passage is supplied by this judgment’s revision or linked current reassessment. No counterpart is inferred.'
        assessed=by_id[selected['data']['manuscriptEventId']]
        return {'schemaVersion':'hapa.critique-reader-comparison.v1','projectId':project,'cardId':selected['data']['cardId'],
                'findingEventId':selected['eventId'],'originalFindingEventId':original['eventId'],
                'assessedVersion':descriptor(assessed),'original':descriptor(source),'current':descriptor(current) if current else None,
                'originalEvidence':quotes,'relatedCurrentContexts':related,'currentAssessmentEventIds':current_assessments,
                'currentContextReason':reason,'unlocatedCurrentEvidence':unlocated_current,
                'alignmentLimit':'Only an unchanged unique exact quote is a direct match. Recorded revision contexts are related context, not asserted replacements.',
                'readModelRebuiltFromEvents':True}
