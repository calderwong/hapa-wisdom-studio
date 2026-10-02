import json
import unittest
import copy
import test_critique_journal as fixture
from hapa_wisdom_studio.critique_cli import event_id,pin_requests
from hapa_wisdom_studio.critique_journal import command,CritiqueJournalError,text_digest,digest,HUMAN
from hapa_wisdom_studio.critique_reader import JournalReader,blocks,chapters,evidence_locations


class CritiqueReaderTests(unittest.TestCase):
    setUpFixture=fixture.CritiqueJournalTests.setUp
    tearDown=fixture.CritiqueJournalTests.tearDown
    finding=fixture.CritiqueJournalTests.finding
    add_finding=fixture.CritiqueJournalTests.add_finding
    response=fixture.CritiqueJournalTests.response

    def setUp(self):
        self.setUpFixture()
        self.baseline='# Story\n\n# 01 Opening\n\nA baseline passage. 🌱\n\n# 02 Return\n\nA second line.\n'
        pin=pin_requests(self.cards,self.baseline,'r0004','fixture.md')[1]
        self.store.append_batch(self.project,[pin]);self.manuscript_id=event_id(self.project,pin['idempotencyKey'])
        self.finding_id=self.add_finding();response=self.response(self.finding_id);self.store.append_batch(self.project,[response])
        self.response_id=event_id(self.project,response['idempotencyKey'])
        self.candidate='# Story\n\n# 01 Opening\n\nAn evidenced candidate. 🌱\n\n## Source notes\n\n[S01] Source remains qualified.\n\n# 02 Return\n\nThe return changes a choice.\n'
        pin=pin_requests(self.cards,self.candidate,'r0005','fixture.md')[1]
        self.store.append_batch(self.project,[pin]);self.candidate_id=event_id(self.project,pin['idempotencyKey'])
        before=self.baseline.index('A baseline passage.');after=self.candidate.index('An evidenced candidate.')
        data={'manuscriptEventId':self.candidate_id,'baselineManuscriptEventId':self.manuscript_id,
              'findingEventIds':[self.finding_id],'responseEventIds':[self.response_id],
              'summary':'Private revised candidate; improvement not yet assessed.',
              'rationale':json.dumps({'schemaVersion':'hapa.editorial-revision-link-receipt.v1','unresolvedSpanLinks':[{'proposal_reference':'missing-source','reason':'No unique span found.'}]}),
              'passages':[{'label':'Whole manuscript comparison; action completion and gain unclaimed','beforeStart':0,'beforeEnd':len(self.baseline),'afterStart':0,'afterEnd':len(self.candidate)},
                          {'label':'NAR-001 exact candidate context; replacement alignment unclaimed','beforeStart':before,'beforeEnd':before+len('A baseline passage.'),'afterStart':after,'afterEnd':after+len('An evidenced candidate.')}]}
        self.store.append_batch(self.project,[command('revision-linked','reader-revision',data)])
        self.reader=JournalReader(self.store)

    def test_recorded_unicode_span_disambiguates_repetition_and_rejects_bad_binding(self):
        content='Same. 🌱 Same.';start=content.rindex('Same.')
        anchor={'quote':'Same.','start_char':start,'end_char':start+5,'span_sha256':text_digest('Same.'),'manuscript_sha256':text_digest(content)}
        self.assertEqual([('Same.',start,start+5,'exact-recorded-span')],list(evidence_locations(anchor,content,text_digest(content))))
        anchor['end_char']-=1
        self.assertEqual('invalid-recorded-span',list(evidence_locations(anchor,content,text_digest(content)))[0][3])
        anchor['manuscript_sha256']='a'*64
        self.assertEqual('source-mismatch',list(evidence_locations(anchor,content,text_digest(content)))[0][3])
        self.assertEqual('ambiguous',list(evidence_locations({'quote':'Same.'},content,text_digest(content)))[0][3])

    def test_machine_response_keeps_human_decision_pending_and_preserves_source(self):
        finding=self.finding();finding['idempotencyKey']='responded-candidate'
        d=finding['data'];d.update(manuscriptEventId=self.candidate_id,manuscriptSha256=text_digest(self.candidate))
        fid=self.store.append_batch(self.project,[finding])['eventIds'][0]
        public={'authorship':'machine-authored','disposition':'retain','rationale':'Keep this strength; testing remains unperformed.',
                'proposal_labels':[],'revision_executed':False,'candidate_sha256':None,'human_decision':False,'formal_gain_accepted':False}
        record={'actual_finding_event_id':fid,'card_id':d['cardId'],'manuscript_sha256':d['manuscriptSha256'],'author_response':public,
                'card_binding':{'card_revision_id':d['cardRevisionId'],'output_contract_digest':d['outputContractDigest'],'source_digest_as_recorded':d['cardSourceDigest']},
                'source':{'packet_sha256':d['source']['sha256'],'record_canonical_sha256':d['source']['recordDigest']}}
        sources={'RESPONSES.json':json.dumps({'responses':[record],'response_count':1,'disposition_counts':{'retain':1}}),
                 'PROPOSALS.json':json.dumps({'proposals':[]}), 'SUMMARY.md':'Machine response; no revision.', 'PRIORITIZED_PROPOSAL.md':'No proposed edit applied.'}
        documents=[{'path':path,'content':content,'sha256':text_digest(content)} for path,content in sources.items()]
        bundle=json.dumps({'schemaVersion':'hapa.editorial-response-bundle.v1','manuscriptSha256':d['manuscriptSha256'],'authorship':'machine-authored','documents':documents})
        doc=command('source-document-pinned','response-bundle',{'manuscriptEventId':self.candidate_id,'manuscriptSha256':d['manuscriptSha256'],
                    'documentRole':'editorial-response-bundle','sourceLabel':'Public machine fixture','content':bundle,'sha256':text_digest(bundle)})
        bid=self.store.append_batch(self.project,[doc])['eventIds'][0]
        self.assertEqual(0,self.reader.manifest(self.project)['authorResponses']['registeredResponseCount'])
        receipt={'schemaVersion':'hapa.editorial-author-response-receipt.v1','authorship':'machine-authored','disposition':'retain','rationale':public['rationale'],'publicResponse':public,
                 'basisManuscriptEventId':self.candidate_id,'basisManuscriptSha256':d['manuscriptSha256'], 'sourceBundleEventId':bid,'sourceBundleSha256':text_digest(bundle),
                 'sourceDocumentPath':'RESPONSES.json','sourceDocumentSha256':text_digest(sources['RESPONSES.json']),'sourceRecordIndex':0,'sourceRecordDigest':digest(record)}
        response=command('response-added','machine-response',{'findingEventId':fid,'summary':'Machine retain response; human decision pending.','rationale':json.dumps(receipt),'supersedesEventId':None})
        rid=self.store.append_batch(self.project,[response])['eventIds'][0]
        self.assertEqual(1,self.store.append_batch(self.project,[response])['deduplicated'])
        m=self.reader.manifest(self.project)
        self.assertEqual(1,m['authorResponses']['registeredResponseCount']);self.assertEqual(sources['SUMMARY.md'],m['authorResponses']['summary']['content'])
        self.assertEqual(1,m['summary']['selectedRevisionResponses']);self.assertEqual(0,m['summary']['selectedRevisionMissingResponses'])
        self.assertEqual(1,m['summary']['selectedRevisionMissingHumanDecisions']);self.assertEqual(1,m['summary']['selectedRevisionOutstandingFindings'])
        bad=copy.deepcopy(response);bad['idempotencyKey']='wrong-source-response';receipt['disposition']='accept';bad['data']['rationale']=json.dumps(receipt)
        with self.assertRaises(CritiqueJournalError):self.store.append_batch(self.project,[bad])
        bad=copy.deepcopy(response);bad['idempotencyKey']='wrong-human-attribution'
        with self.assertRaises(CritiqueJournalError):self.store.append_batch(self.project,[bad],actor=HUMAN)
        decision=command('decision-recorded','actual-human-defer',{'findingEventId':fid,'summary':'Fixture human choice','rationale':'Defer the proposed action.',
                         'supersedesEventId':None,'decision':'defer','responseEventId':rid})
        self.store.append_batch(self.project,[decision],actor=HUMAN)
        self.assertEqual(0,self.reader.manifest(self.project)['summary']['selectedRevisionOutstandingFindings'])
        self.assertTrue(self.store.replay(self.project)['ok'])
        self.assertEqual(bundle,self.store.get(self.project,bid)['data']['content'])

    def test_independent_candidate_keeps_prior_reference_without_fake_revision_chain(self):
        request=self.finding();request['idempotencyKey']='independent-candidate'
        d=request['data'];d.update(manuscriptEventId=self.candidate_id,manuscriptSha256=text_digest(self.candidate))
        d['source']['wrapper'].update(assessmentPhase='independent-new-candidate',priorReviewEventIds=[self.finding_id])
        d['vector']['evidence']=[{'quote':'An evidenced candidate. 🌱'}]
        d['source']['recordDigest']=digest(d['publicRecord'])
        finding=self.store.append_batch(self.project,[request])['eventIds'][0]
        compared=self.reader.comparison(self.project,finding,self.manuscript_id)
        self.assertEqual('independent-new-candidate',compared['mode'])
        self.assertEqual(self.candidate_id,compared['assessedVersion']['manuscriptEventId'])
        self.assertEqual(self.finding_id,compared['priorReviews'][0]['findingEventId'])
        self.assertEqual('An evidenced candidate. 🌱',compared['assessedEvidence'][0]['location']['quote'])
        self.assertIsNone(self.store.get(self.project,finding)['data']['supersedesEventId'])
        self.assertEqual([],d['responseEventIds']);self.assertIsNone(d['revisionEventId'])
        self.assertTrue(self.store.replay(self.project)['ok'])

    def test_full_chapter_text_and_annotations_rebuild_without_writes(self):
        before=self.db.all('SELECT * FROM critique_journal_events')
        manifest=self.reader.manifest(self.project)
        self.assertEqual(self.candidate_id,manifest['selectedManuscriptEventId'])
        self.assertEqual(2,len([c for c in manifest['chapters'] if not c['frontMatter']]))
        self.assertEqual(0,manifest['summary']['assessmentsForSelectedRevision'])
        self.assertEqual(1,manifest['summary']['responses'])
        self.assertEqual(1,len(manifest['annotations']))
        self.assertEqual('missing-source',manifest['unresolvedAnchors'][0]['proposal_reference'])
        chapter=self.reader.chapter(self.project,self.candidate_id,'chapter-01')
        self.assertIn('An evidenced candidate. 🌱',chapter['text'])
        self.assertEqual(text_digest(chapter['text']),chapter['textSha256'])
        for block in chapter['blocks']:self.assertEqual(block['text'],self.candidate[block['start']:block['end']])
        anchor=chapter['annotations'][0]
        self.assertEqual('An evidenced candidate.',self.candidate[anchor['start']:anchor['end']])
        self.assertEqual(self.finding_id,anchor['findingEventId'])
        self.assertEqual([self.response_id],anchor['responseEventIds'])
        self.assertEqual(before,self.db.all('SELECT * FROM critique_journal_events'))
        self.assertEqual(0,self.db.one('SELECT count(*) n FROM manuscript_versions')['n'])

    def test_revision_selection_preserves_original_evidence_and_stable_block_links(self):
        manifest=self.reader.manifest(self.project,self.manuscript_id)
        self.assertEqual(1,manifest['summary']['assessmentsForSelectedRevision'])
        self.assertTrue(any(a['kind']=='assessment-evidence' for a in manifest['annotations']))
        a=self.reader.chapter(self.project,self.manuscript_id,'chapter-01')
        b=self.reader.chapter(self.project,self.manuscript_id,'chapter-01')
        self.assertEqual([x['id'] for x in a['blocks']],[x['id'] for x in b['blocks']])
        self.assertIn('A baseline passage. 🌱',a['text'])
        self.assertNotIn('An evidenced candidate.',a['text'])
        self.assertTrue(self.store.replay(self.project)['ok'])

    def test_cross_scope_chapter_and_snapshot_rejected(self):
        with self.assertRaises(CritiqueJournalError):self.reader.manifest(self.other,self.candidate_id)
        with self.assertRaises(CritiqueJournalError):self.reader.chapter(self.project,self.candidate_id,'chapter-99')

    def test_intended_reading_target_survives_new_snapshots_and_historical_navigation(self):
        target=command('reading-target-selected','reading-target-fixture',{'manuscriptEventId':self.candidate_id,
            'manuscriptSha256':text_digest(self.candidate),'narrativeWordCount':20,'wordCountMethod':'Attributed fixture narrative count',
            'stage':'Expanded working draft','summary':'Intended reading draft','rationale':'Reading intent; no approval.', 'supersedesEventId':None})
        first=self.store.append_batch(self.project,[target]);self.assertEqual(1,self.store.append_batch(self.project,[target])['deduplicated'])
        later=pin_requests(self.cards,self.candidate+'\nA later snapshot.','r0006','fixture.md')[1];self.store.append_batch(self.project,[later])
        manifest=self.reader.manifest(self.project)
        self.assertEqual(self.candidate_id,manifest['selectedManuscriptEventId'])
        self.assertTrue(manifest['viewingIntendedDraft'])
        self.assertEqual('requester:local-cli',manifest['readingTarget']['actorId'])
        historical=self.reader.manifest(self.project,self.manuscript_id)
        self.assertFalse(historical['viewingIntendedDraft'])
        self.assertEqual(self.candidate_id,historical['readingTarget']['manuscriptEventId'])
        self.assertEqual(5,len(historical['historyTimeline']))
        self.assertEqual(first['eventIds'][0],self.store.projection(self.project)['readingTarget']['eventId'])
        self.assertTrue(self.store.replay(self.project)['ok'])
        self.assertEqual(0,manifest['summary']['humanDecisions'])
        self.assertEqual(0,self.db.one('SELECT count(*) n FROM manuscript_versions')['n'])

    def test_reading_target_rejects_cross_scope_wrong_hash_and_stale_selection(self):
        target=command('reading-target-selected','reading-scope-fixture',{'manuscriptEventId':self.candidate_id,
            'manuscriptSha256':'a'*64,'narrativeWordCount':20,'wordCountMethod':'Fixture count','stage':'Working draft',
            'summary':'Reading target','rationale':'No approval.','supersedesEventId':None})
        with self.assertRaises(CritiqueJournalError):self.store.append_batch(self.project,[target])
        target['data']['manuscriptSha256']=text_digest(self.candidate)
        with self.assertRaises(CritiqueJournalError):self.store.append_batch(self.other,[target])
        first=self.store.append_batch(self.project,[target])
        target['idempotencyKey']='next-target-fixture'
        with self.assertRaises(CritiqueJournalError):self.store.append_batch(self.project,[target])
        target['data']['supersedesEventId']=first['eventIds'][0]
        self.store.append_batch(self.project,[target])
        self.assertTrue(self.store.replay(self.project)['ok'])

    def test_exact_text_reassessment_evidence_resolves_only_unique_pinned_spans(self):
        request=self.finding();request['kind']='reassessment-imported';request['idempotencyKey']='exact-text-reassessment'
        d=request['data'];revision_id=event_id(self.project,'reader-revision')
        d.update(manuscriptEventId=self.candidate_id,manuscriptSha256=text_digest(self.candidate),
                 supersedesEventId=self.finding_id,responseEventIds=[self.response_id],revisionEventId=revision_id)
        d['vector']['evidence']=[{'exact_text':'An evidenced candidate. 🌱'},
                                 {'exact_text':'Absent source sentence.'},{'exact_text':'# '}]
        d['source']['recordDigest']=digest(d['publicRecord'])
        reassessment_id=self.store.append_batch(self.project,[request])['eventIds'][0]
        before=self.db.all('SELECT * FROM critique_journal_events')
        manifest=self.reader.manifest(self.project)
        evidence=[a for a in manifest['annotations'] if a['findingEventId']==reassessment_id]
        self.assertEqual(1,len(evidence))
        anchor=evidence[0]
        self.assertEqual('An evidenced candidate. 🌱',self.candidate[anchor['start']:anchor['end']])
        self.assertEqual(revision_id,anchor['revisionEventId'])
        self.assertEqual([self.response_id],anchor['responseEventIds'])
        self.assertEqual(2,len(manifest['unlocatedEvidence']))
        self.assertEqual(before,self.db.all('SELECT * FROM critique_journal_events'))

    def test_original_current_comparison_keeps_exact_evidence_and_does_not_infer_replacement(self):
        before=self.db.all('SELECT * FROM critique_journal_events')
        comparison=self.reader.comparison(self.project,self.finding_id)
        self.assertEqual(self.manuscript_id,comparison['assessedVersion']['manuscriptEventId'])
        self.assertEqual(self.candidate_id,comparison['current']['manuscriptEventId'])
        evidence=comparison['originalEvidence'][0]
        self.assertEqual('A baseline passage.',evidence['originalLocation']['quote'])
        self.assertIn('A baseline passage. 🌱',evidence['originalLocation']['context'])
        self.assertEqual('no-direct-match',evidence['currentStatus'])
        self.assertIsNone(evidence['currentLocation'])
        related=comparison['relatedCurrentContexts'][0]
        self.assertFalse(related['directReplacementClaimed'])
        self.assertEqual('An evidenced candidate.',related['current']['quote'])
        self.assertEqual('chapter-01',related['original']['chapterId'])
        self.assertEqual(before,self.db.all('SELECT * FROM critique_journal_events'))
        unlocated=self.finding();unlocated['idempotencyKey']='unlocated-original-quote'
        unlocated['data']['vector']['evidence']=[{'exact_excerpt':'An evidenced candidate.'}]
        unlocated['data']['source']['recordDigest']=digest(unlocated['data']['publicRecord'])
        unlocated_id=self.store.append_batch(self.project,[unlocated])['eventIds'][0]
        quoted=self.reader.comparison(self.project,unlocated_id)['originalEvidence'][0]
        self.assertEqual('not-located',quoted['originalStatus'])
        self.assertEqual('no-direct-match',quoted['currentStatus'])
        self.assertIsNone(quoted['currentLocation'])
        with self.assertRaises(CritiqueJournalError):self.reader.comparison(self.other,self.finding_id)
        with self.assertRaises(CritiqueJournalError):self.reader.comparison(self.project,self.candidate_id)

    def test_reassessment_comparison_walks_to_original_and_marks_only_exact_retained_quotes(self):
        initial=self.finding();initial['idempotencyKey']='retained-original';initial['data']['vector']['evidence']=[{'exact_excerpt':'# Story'}];initial['data']['source']['recordDigest']=digest(initial['data']['publicRecord'])
        original=self.store.append_batch(self.project,[initial])['eventIds'][0]
        request=self.finding();request['kind']='reassessment-imported';request['idempotencyKey']='comparison-reassessment'
        request['data'].update(manuscriptEventId=self.candidate_id,manuscriptSha256=text_digest(self.candidate),
                               supersedesEventId=self.finding_id,responseEventIds=[self.response_id],revisionEventId=event_id(self.project,'reader-revision'))
        selected=self.store.append_batch(self.project,[request])['eventIds'][0]
        comparison=self.reader.comparison(self.project,selected)
        self.assertEqual(self.candidate_id,comparison['assessedVersion']['manuscriptEventId'])
        self.assertEqual(self.finding_id,comparison['originalFindingEventId'])
        evidence=self.reader.comparison(self.project,original)['originalEvidence'][0]
        self.assertEqual('retained-exact',evidence['currentStatus'])
        self.assertEqual('# Story',evidence['originalLocation']['quote'])
        self.assertEqual('# Story',evidence['currentLocation']['quote'])
        self.assertEqual(0,self.db.one('SELECT count(*) n FROM manuscript_versions')['n'])

    def test_nar001_whole_book_revision_exposes_five_current_reassessment_contexts(self):
        source_quotes=['A baseline passage.','A second line.','# Story','# 01 Opening','# 02 Return','A baseline passage. 🌱','# Story\n\n# 01 Opening']
        initial=self.finding();initial['idempotencyKey']='nar001-original-route'
        initial['data']['vector']['evidence']=[{'quote':q} for q in source_quotes]
        initial['data']['source']['recordDigest']=digest(initial['data']['publicRecord'])
        original=self.store.append_batch(self.project,[initial])['eventIds'][0]
        response=self.response(original,'nar001-response');response_id=self.store.append_batch(self.project,[response])['eventIds'][0]
        candidate='# Rewritten story\n\n'+''.join(f'# {n:02}. Rewritten chapter {n}\n\nCurrent passage for chapter {n}. 🌱\n\n' for n in range(1,29))
        pin=pin_requests(self.cards,candidate,'r0005','nar001-case.md')[1];candidate_id=self.store.append_batch(self.project,[pin])['eventIds'][0]
        revision=command('revision-linked','nar001-whole-book-only',{'manuscriptEventId':candidate_id,'baselineManuscriptEventId':self.manuscript_id,
            'findingEventIds':[original],'responseEventIds':[response_id],'summary':'Whole-book link; no literal pair.', 'rationale':'No one-to-one passage replacement is recorded.',
            'passages':[{'label':'Whole manuscript comparison; action completion and gain unclaimed','beforeStart':0,'beforeEnd':len(self.baseline),'afterStart':0,'afterEnd':len(candidate)}]})
        revision_id=self.store.append_batch(self.project,[revision])['eventIds'][0]
        current=self.finding();current['kind']='reassessment-imported';current['idempotencyKey']='nar001-current-route'
        d=current['data'];d.update(manuscriptEventId=candidate_id,manuscriptSha256=text_digest(candidate),supersedesEventId=original,responseEventIds=[response_id],revisionEventId=revision_id)
        d['vector']['evidence']=[{'quote':f'Current passage for chapter {n}. 🌱'} for n in [1,13,17,26,28]]+[{'quote':'Current passage'}]
        d['source']['recordDigest']=digest(d['publicRecord']);current_id=self.store.append_batch(self.project,[current])['eventIds'][0]
        before=self.db.all('SELECT * FROM critique_journal_events')
        for selected in [original,current_id]:
            comparison=self.reader.comparison(self.project,selected,candidate_id)
            self.assertEqual(7,len(comparison['originalEvidence']))
            self.assertTrue(all(q['currentLocation'] is None for q in comparison['originalEvidence']))
            contexts=comparison['relatedCurrentContexts'];self.assertEqual(5,len(contexts))
            self.assertEqual(['chapter-01','chapter-13','chapter-17','chapter-26','chapter-28'],[c['current']['chapterId'] for c in contexts])
            self.assertEqual([current_id],comparison['currentAssessmentEventIds'])
            self.assertEqual(1,len(comparison['unlocatedCurrentEvidence']))
            self.assertIn('no one-to-one',comparison['currentContextReason'])
            for context in contexts:
                self.assertEqual(current_id,context['findingEventId']);self.assertEqual(revision_id,context['revisionEventId'])
                self.assertFalse(context['directReplacementClaimed']);self.assertIsNone(context['original'])
                location=context['current'];self.assertEqual(location['quote'],candidate[location['start']:location['end']])
        self.assertEqual(before,self.db.all('SELECT * FROM critique_journal_events'))

    def test_frozen_partial_preview_recovers_notes_and_preserves_prior_complete_history(self):
        initial_target=command('reading-target-selected','prior-complete',{'manuscriptEventId':self.candidate_id,'manuscriptSha256':text_digest(self.candidate),'narrativeWordCount':20,'wordCountMethod':'Fixture count','stage':'Prior complete draft','summary':'Read prior draft','rationale':'No acceptance.', 'supersedesEventId':None})
        prior=self.store.append_batch(self.project,[initial_target])['eventIds'][0]
        preview='# Story\n\n# 1. First sample\n\nA new narrative sample.\n\n# 12. Second sample\n\nExplicit illustrative fiction.\n'
        pin=pin_requests(self.cards,preview,'r0006-preview-p0001','preview.md')[1];preview_id=self.store.append_batch(self.project,[pin])['eventIds'][0]
        note='Exact source and fiction notes. 🌱'
        receipt={'schemaVersion':'hapa.narrative-preview-reading-target.v1','draftRevision':'r0006','previewId':'p0001','manuscriptSha256':text_digest(preview),'sampleChapters':['01','12'],'completeBook':False,'accepted':False,'narrativeWordCount':8,'priorCompleteTargetEventId':prior,'sourceNotes':[{'path':'notes/01.source-notes.md','chapterNumber':'01','content':note,'sha256':text_digest(note)}]}
        target=command('reading-target-selected','preview-reading',{'manuscriptEventId':preview_id,'manuscriptSha256':text_digest(preview),'narrativeWordCount':8,'wordCountMethod':'Fixture attributed sample count','stage':'Work in progress: two samples; full draft pending','summary':'Read new narrative preview','rationale':json.dumps(receipt),'supersedesEventId':prior})
        self.store.append_batch(self.project,[target]);before=self.db.all('SELECT * FROM critique_journal_events')
        m=self.reader.manifest(self.project)
        self.assertEqual(preview_id,m['selectedManuscriptEventId']);self.assertFalse(m['preview']['completeBook'])
        self.assertEqual(['chapter-01','chapter-12'],[c['id'] for c in m['chapters'] if not c['frontMatter']])
        self.assertEqual(note,m['preview']['sourceNotes'][0]['content']);self.assertEqual(0,m['summary']['assessmentsForSelectedRevision'])
        self.assertEqual(self.candidate_id,m['previewEntry']['priorCompleteManuscriptEventId'])
        self.assertEqual(6,len(m['historyTimeline']));self.assertIsNone(self.reader.manifest(self.project,self.candidate_id)['preview'])
        for pin_id,label,words,basis in [(self.manuscript_id,'r0004',13,'calculated-legacy-before-source-notes'),(self.candidate_id,'r0005',20,'recorded-reading-target'),(preview_id,'r0006-preview-p0001',8,'recorded-reading-target')]:
            with self.subTest(viewed=label):
                viewed=self.reader.manifest(self.project,pin_id)
                self.assertEqual(pin_id,viewed['viewedManuscript']['manuscriptEventId']);self.assertEqual(label,viewed['viewedManuscript']['revisionLabel'])
                self.assertEqual(words,viewed['viewedManuscript']['narrativeWordCount']);self.assertEqual(2,viewed['viewedManuscript']['chapterCount'])
                self.assertEqual(basis,viewed['viewedManuscript']['wordCountBasis']);self.assertEqual(8,viewed['readingTarget']['narrativeWordCount'])
                self.assertEqual(preview_id,viewed['readingTarget']['manuscriptEventId']);self.assertEqual(pin_id==preview_id,viewed['viewingIntendedDraft'])
        self.assertTrue(self.store.replay(self.project)['ok']);self.assertEqual(before,self.db.all('SELECT * FROM critique_journal_events'))
        self.assertEqual(0,m['summary']['humanDecisions'])

    def test_full_narrative_interlude_companion_and_independent_assessment(self):
        prior=self.store.append_batch(self.project,[command('reading-target-selected','full-prior',{'manuscriptEventId':self.candidate_id,'manuscriptSha256':text_digest(self.candidate),'narrativeWordCount':20,'wordCountMethod':'Fixture count','stage':'Prior complete','summary':'Prior complete','rationale':'No acceptance.','supersedesEventId':None})])['eventIds'][0]
        content='# Story\n\n'+''.join(f'# {i}{" · " if 15<=i<=19 else ". "}Section {i}\n\nExact body {i}. 🌱\n\n'+('# Interlude. Help instead of weather\n\nExact interlude body.\n\n' if i==20 else '') for i in range(1,25))
        pin=pin_requests(self.cards,content,'r0006-i0002','fixture.md')[1];pin_id=self.store.append_batch(self.project,[pin])['eventIds'][0]
        sections=chapters(content);ids=[s['id'] for s in sections if not s['frontMatter']]
        self.assertEqual([f'chapter-{i:02}' for i in range(1,21)]+['chapter-20a']+[f'chapter-{i:02}' for i in range(21,25)],ids)
        self.assertEqual(content,''.join(content[s['start']:s['end']] for s in sections))
        note=lambda i:{'chapterId':i,'chapterNumber':i.removeprefix('chapter-'),'path':'notes/'+i.removeprefix('chapter-')+'.source-notes.md','content':'Exact source notes '+i,'sha256':text_digest('Exact source notes '+i)}
        review='Author continuity reading; no independent literary acceptance.'
        bundle=json.dumps({'schemaVersion':'hapa.narrative-companion-bundle.v1','sourceNotes':[note(i) for i in ids],'authorReadthrough':{'content':review,'sha256':text_digest(review)},'deliveryDocuments':[]})
        supporting=command('source-document-pinned','full-support',{'manuscriptEventId':pin_id,'manuscriptSha256':text_digest(content),'documentRole':'source-notes-and-author-readthrough','sourceLabel':'Public fixture source notes and author reading','content':bundle,'sha256':text_digest(bundle)})
        support_id=self.store.append_batch(self.project,[supporting])['eventIds'][0];self.assertEqual(1,self.store.append_batch(self.project,[supporting])['deduplicated'])
        wrong=json.loads(json.dumps(supporting));wrong['idempotencyKey']='wrong-support';wrong['data']['manuscriptSha256']='a'*64
        with self.assertRaises(CritiqueJournalError):self.store.append_batch(self.project,[wrong])
        receipt={'schemaVersion':'hapa.narrative-draft-reading-target.v1','manuscriptSha256':text_digest(content),'narrativeWordCount':100,'sectionOrder':ids,'supportingDocumentEventId':support_id,'supportingDocumentSha256':text_digest(bundle),'priorCompleteTargetEventId':prior}
        self.store.append_batch(self.project,[command('reading-target-selected','full-target',{'manuscriptEventId':pin_id,'manuscriptSha256':text_digest(content),'narrativeWordCount':100,'wordCountMethod':'Attributed fixture count','stage':'Full private draft; no acceptance','summary':'Full draft','rationale':json.dumps(receipt),'supersedesEventId':prior})])
        before=self.db.all('SELECT * FROM critique_journal_events');m=self.reader.manifest(self.project)
        self.assertEqual(24,m['viewedManuscript']['chapterCount']);self.assertEqual(1,m['viewedManuscript']['interludeCount']);self.assertEqual(0,m['summary']['assessmentsForSelectedRevision'])
        self.assertEqual(25,len(m['narrativeDraft']['sourceNotes']));self.assertEqual(review,m['narrativeDraft']['authorReadthrough']['content']);self.assertEqual(self.candidate_id,m['historyTimeline'][2]['manuscriptEventId'])
        for section in sections:
            chapter=self.reader.chapter(self.project,pin_id,section['id']);self.assertEqual(content[section['start']:section['end']],chapter['text'])
            for block in chapter['blocks']:self.assertEqual(block['text'],content[block['start']:block['end']])
        self.assertEqual(before,self.db.all('SELECT * FROM critique_journal_events'));self.assertTrue(self.store.replay(self.project)['ok'])
        independent=self.finding()['data'];independent['manuscriptEventId']=pin_id;independent['manuscriptSha256']=text_digest(content);independent['assessmentId']='fixture-full-independent';independent['runId']='fixture-full-run';independent['publicRecord']['priorReviewEventIds']=[self.finding_id];independent['source']['recordDigest']=digest(independent['publicRecord'])
        self.store.append_batch(self.project,[command('assessment-imported','full-independent',independent)])
        m=self.reader.manifest(self.project);self.assertEqual(1,m['summary']['assessedCardsForSelectedRevision']);self.assertEqual(1,m['summary']['assessmentsForSelectedRevision']);self.assertEqual(0,m['historyTimeline'][1]['count']);self.assertEqual(0,m['summary']['humanDecisions']);self.assertTrue(self.store.replay(self.project)['ok'])

    def test_fenced_source_text_is_preserved_and_html_not_rendered_by_projection(self):
        text='# 01 Test\n\n```html\n<script>bad()</script>\n\nraw\n```\n\nLast paragraph.\n'
        result=blocks(text,chapters(text)[0],'fixture-pin')
        code=next(b for b in result if b['kind']=='code')
        self.assertIn('<script>bad()</script>',code['text'])
        self.assertIn('\n\nraw',code['text'])
        self.assertEqual(code['text'],text[code['start']:code['end']])

    def test_unapplied_editorial_history_recovers_complete_documents_and_preserves_selection(self):
        common={'proposalId':'fixture-p1','proposalSourceSha256':'a'*64,'basisManuscriptEventId':self.candidate_id,
                'basisSha256':text_digest(self.candidate),'status':'unapplied-unaccepted-unreassessed'}
        document='## Before\n\nAn evidenced candidate. 🌱\n\n## Proposed\n\nA shorter alternative.\n'
        def append(kind,key,receipt):
            return self.store.append_batch(self.project,[command(kind,key,{'findingEventId':self.finding_id,
                'summary':'Unapplied machine proposal fixture','rationale':json.dumps(receipt),'supersedesEventId':None})])
        alternative={**common,'schemaVersion':'hapa.editorial-alternative-receipt.v1','changeId':'EP01',
                     'before':{'text':'An evidenced candidate. 🌱'},'after':{'text':'A shorter alternative.'}}
        first=append('action-proposed','editorial-case',alternative)
        self.assertEqual(1,append('action-proposed','editorial-case',alternative)['deduplicated'])
        append('response-added','editorial-plan',{**common,'schemaVersion':'hapa.editorial-plan-receipt.v1',
               'planText':'Public plan, not acceptance.','beforeAfterSha256':text_digest(document)})
        halfway=len(document)//2
        for number,text in [(1,document[:halfway]),(2,document[halfway:])]:
            if number==2:
                incomplete=self.reader.manifest(self.project)['editorialProposals'][0]
                self.assertIsNone(incomplete['beforeAfterText'])
                self.assertEqual('missing-or-incomplete',incomplete['comparisonStatus'])
            append('response-added','editorial-document-'+str(number),{**common,'schemaVersion':'hapa.editorial-document-part.v1',
                   'part':number,'parts':2,'documentSha256':text_digest(document),'text':text})
        before=self.db.all('SELECT * FROM critique_journal_events')
        manifest=self.reader.manifest(self.project);proposal=manifest['editorialProposals'][0]
        self.assertEqual(self.candidate_id,manifest['selectedManuscriptEventId'])
        self.assertEqual(document,proposal['beforeAfterText'])
        self.assertEqual('complete-exact-source',proposal['comparisonStatus'])
        self.assertEqual(1,len(proposal['alternatives']))
        self.assertEqual(first['eventIds'],proposal['alternatives'][0]['actionEventIds'])
        self.assertEqual([],self.reader.manifest(self.project,self.manuscript_id)['editorialProposals'])
        self.assertEqual(before,self.db.all('SELECT * FROM critique_journal_events'))
        self.assertTrue(self.store.replay(self.project)['ok'])
        self.assertEqual(0,manifest['summary']['humanDecisions'])
        self.assertEqual(0,self.db.one('SELECT count(*) n FROM manuscript_versions')['n'])


if __name__=='__main__':unittest.main()
