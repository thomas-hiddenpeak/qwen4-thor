"""Run all three audit entrypoints. No network listener or model is used."""
import base64
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
AUDIT = ROOT/'tools/serve_audit'
original = runpy.run_path(str(HERE/'cases.py'))


def run(tag, sdk, root):
    directory = root/tag
    directory.mkdir()
    campaign, spoken, replies = original['capture'](tag)
    asr = dict(model='qwen3-asr-0.6b',response_format='json')
    packets = campaign['http']
    session, _, speech = packets[:3]
    source = original['wire'](speech,'response')
    audio = b''.join(base64.b64decode(json.loads(line[6:]).get('audio',''))
                     for line in source.splitlines() if line.startswith(b'data: '))
    wav = directory/'speech.wav'
    wav.write_bytes(audio)
    plan = dict(base='https://127.0.0.1/v1', key='fixture', sdk=tag, ca=None, certificate=None,
                owner='fixture', peer='peer', audio=str(wav), asr=asr, control=False,
                session=json.loads(original['wire'](session,'request')),
                speech=json.loads(original['wire'](speech,'request')))
    result = {}

    def call(label, name, rows, *, expected_error=None, **fields):
        peer = directory/(label+'.json')
        peer.write_text(json.dumps(rows))
        if tag.startswith('node-'):
            cmd = ['node','--import', HERE/'adapter.mjs', AUDIT/(name+'.mjs'), sdk]
        else:
            cmd = [sdk,'-IB',HERE/'adapter.py',AUDIT/(name+'.py')]
        child = subprocess.run(cmd,env=dict(os.environ,Q4T_AUDIO_PEER=str(peer)),
                               input=json.dumps(dict(plan,output=str(directory/label),**fields)),
                               capture_output=True,text=True,timeout=20)
        trace = peer.with_suffix('.trace')
        paths = trace.read_text().splitlines() if trace.exists() else []
        if not expected_error and child.returncode:
            raise RuntimeError((tag,label,paths,child.stderr[-1200:]))
        if expected_error:
            assert child.returncode and expected_error in child.stderr, (tag,label,paths,child.stderr[-800:])
        assert len(paths) == len(rows), (tag,label,paths)
        result[label] = dict(paths=paths,outcome=expected_error or 'ok')
        return None if expected_error else json.loads(child.stdout)

    def row(code, media, body):
        return [code, media, base64.b64encode(body).decode()]

    session_rows = [row(record['status'], record['media'], original['wire'](p,'response'))
                    for p,record in zip(packets[:4],campaign['sdk_result']['requests'])]
    label = 'session_speech_reader'
    ok = call('session',label,session_rows)
    for key in ('transcript','speech_sha256','wav_sha256'):
        assert ok[key] == campaign['sdk_result'][key]
    call('cut',label,session_rows[:2]+[row(200,'text/event-stream',source.rstrip())],
         expected_error='Incomplete audio event')
    call('mismatch',label,session_rows[:2]+[row(200,'text/event-stream',source.replace(
         b'event: speech.audio.done',b'event: error'))],expected_error='Audio event mismatch')
    transcript = dict(asr,response_format='diarized_json')
    paired = [row(200,'application/json',json.dumps(spoken['unary']).encode()),
              row(200,'text/event-stream',original['frames'](spoken['events']))]
    ok = call('asr','transcription_readers',paired,request=transcript)
    assert ok['unary'] == spoken['unary'] and ok['events'] == spoken['events']
    call('lost','transcription_readers',[paired[0],row(200,'text/event-stream',
         original['frames'](spoken['events'][:-1]))],request=transcript,expected_error='Missing audio terminal')
    call('partial-asr','transcription_readers',[[206,*paired[0][1:]]],request=transcript,
         expected_error='Unexpected status response')
    source_row = replies[tag]['rows'][1]
    request = {k:v for k,v in source_row['form'].items() if k not in ('file','temperature')}
    translated = row(200,source_row['content_type'],source_row['response'].encode())
    ok = call('translation','translation_reader',[translated],requests=[request])
    assert ok['rows'][0]['parsed'] == source_row['parsed']
    call('partial','translation_reader',[[206,*translated[1:]]],requests=[request],
         expected_error='Unexpected status response')
    return result


if __name__ == '__main__':
    paths = json.loads(Path(sys.argv[1]).read_bytes())
    with TemporaryDirectory(dir=ROOT/'.q4t-work') as tmp, ThreadPoolExecutor(max_workers=3) as pool:
        checks = {tag:pool.submit(run,tag,path,Path(tmp)) for tag,path in paths.items()}
        results = {tag:task.result() for tag,task in checks.items()}
    with Path(sys.argv[2]).open('x') as out:
        json.dump(results,out,indent=2)
        out.write('\n')
    print('Readers', len(results), 'x', len(next(iter(results.values()))))
