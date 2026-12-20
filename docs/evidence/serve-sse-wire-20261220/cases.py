"""Mutate the original beta and ordinary recovery frames, never the expected cursor."""
import runpy


def fixtures(evidence):
    source = runpy.run_path(str(evidence/'serve-sdk-beta-recovery-20261219/cases.py'))['fixtures']()
    rows = []
    for event in source['rows']:
        if event['name'] not in ('stream', 'stream-regular', 'resume-zero', 'resume-regular'):
            continue
        raw = event['raw']
        frames = raw.removesuffix('\r\n\r\n').split('\r\n\r\n')
        assert len(frames) == 9 - event.get('position', -1)
        assert 'response.completed' in frames[-1]

        def add(label, content, seq=9, *, split=0, result='ok'):
            # Output deltas are held privately until the terminal snapshot
            # verifies the complete message. Only progress 0 and 1 are safe.
            published = seq if result == 'ok' else min(1, seq) if seq is not None else None
            rows.append(dict(name=event['name']+'/'+label, action=event['action'], beta=event['beta'],
                             id=event['id'], request=event['body'], position=event.get('position'), raw=content,
                             result=result, split=split, seq=published if event['action']=='resume' else None))

        def bad(label, index, before, after, split=0):
            parts = frames.copy()
            i = index if index >= 0 else len(parts)+index
            assert before in parts[i], (index, before)
            parts[i] = parts[i].replace(before, after, 1)
            add(label, '\r\n\r\n'.join(parts)+'\r\n\r\n', 9-len(parts)+i, result='protocol', split=split)

        add('original', raw)
        add('one-byte', '\ufeff: heartbeat\r\n\r\n'+raw.replace('data: {', 'data: {"extra":"资料📂",', 1), split=1)
        add('lf', raw.replace('\r\n', '\n'), split=11)
        add('cr', raw.replace('\r\n', '\r'), split=7)
        add('data-only', ''.join(x+'\r\n' for x in raw.split('\r\n')[:-1] if not x.startswith('event:')))
        add('multi', raw.replace('data: {', 'data: {\r\ndata: '), split=23)
        add('heartbeat', raw+': pong\r\n')
        add('retry-line', raw+'retry: 50\r\n')
        add('done', raw+'data: [DONE]\r\n\r\n')
        add('error-done', raw+'event: error\r\ndata: [DONE]\r\n\r\n', 8, result='protocol')
        add('frame-done', raw+'event: response.completed\r\ndata: [DONE]\r\n\r\n', 8, result='protocol')
        for label, extra in [('bad-logprobs', dict(top_logprobs=21)),
                             ('bad-schema', dict(text=dict(format=dict(type='json_schema', name='demo'))))]:
            add(label, raw, event.get('position'), result='protocol')
            rows[-1]['request'] = dict(event['body'], **extra)
        bad('duplicate-sequence', 0, 'data: {', 'data: {"sequence_number":-1,')
        first = 10 - len(frames)
        needle = '"sequence_number":'+str(first)+'}'
        # A second per-line BOM pass can reinterpret a non-field as a
        # data line, appending an apparently correct number after a bad one.
        hidden = '"sequence_number":7\r\n\ufeffdata: ,'+needle[:-1]+'\r\ndata: }'
        bad('bom-data', 0, needle, hidden)
        bad('bom-split', 0, needle, hidden, 1)
        bad('bom-event', 0, 'data: ', '\ufeffevent: response.failed\r\ndata: ')
        bad('bom-twice', 0, 'event: ', '\ufeff\ufeffevent: ')
        bad('escaped-name', 0, 'data: {', r'data: {"sequence_\u006eumber":99,', 5)
        bad('event', 0, 'event: ', 'event: response.failed\r\nevent: ')
        bad('wrong-name', -1, 'event: response.completed', 'event: response.failed')
        bad('nested', -1, '"response":{', r'"response":{"\u0069d":"resp_other",', 31)
        bad('duplicate-type', -5, 'data: {', 'data: {"type":"response.failed",')
        bad('utf8', -5, 'data: {', 'data: {"unknown":"@invalid@",')
        bad('near', -5, '"sequence_number":5', '"sequence_number":5.000000000000000001')
        bad('multi-duplicate', -5, 'data: {', 'data: {"type":null,\r\ndata: ', 13)
        bad('broken', -1, 'data: {', 'data: {,')
        add('partial', raw[:-2], 8, result='protocol')
        add('disconnect', '\r\n\r\n'.join(frames[:-1])+'\r\n\r\n', 8, result='disconnect')
    return dict(rows=rows, capabilities=source['capabilities'])
