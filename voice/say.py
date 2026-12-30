"""Озвучка реплик из voice/job.json через Gemini TTS и прослушивание дублей другой моделью.
Результат: out/*.wav и out/report.json. Только стандартная библиотека."""
import base64, json, os, pathlib, time, urllib.error, urllib.request

API = 'https://generativelanguage.googleapis.com/v1beta/interactions'
KEY = os.environ.get('GEMINI_API_KEY', '').strip()
OUT = pathlib.Path('out'); OUT.mkdir(exist_ok=True)
JOB = json.loads(pathlib.Path('voice/job.json').read_text('utf-8'))
REP = {'id': JOB['id'], 'sha': os.environ.get('GITHUB_SHA', ''), 'key': bool(KEY), 'takes': [], 'refs': []}


def save():
    (OUT / 'report.json').write_text(json.dumps(REP, ensure_ascii=False, indent=1), 'utf-8')


def clean(s):
    return s.replace(KEY, '***') if KEY else s


def call(body, tries=4):
    """Возвращает (ответ, ошибка). На 429 и 5xx ждёт и повторяет."""
    err = ''
    for i in range(tries):
        rq = urllib.request.Request(API, json.dumps(body).encode(), {'x-goog-api-key': KEY, 'Content-Type': 'application/json'})
        try:
            with urllib.request.urlopen(rq, timeout=240) as r:
                return json.load(r), ''
        except urllib.error.HTTPError as e:
            err = f'HTTP {e.code}: ' + clean(e.read().decode('utf-8', 'replace'))[:900]
            if e.code != 429 and e.code < 500:
                break
        except Exception as e:  # сеть
            err = clean(repr(e))[:300]
        time.sleep(20 * (i + 1))
    return None, err


def items(ans, kind):
    return [c for s in ans.get('steps', []) if s.get('type') == 'model_output' for c in s.get('content', []) if c.get('type') == kind]


ASK = """Ты режиссёр озвучки русских мультиков. Послушай запись и оцени честно и строго, без вежливости.
Ответь только JSON с полями: "text" (что сказано, дословно), "natural" (0-10, насколько похоже на живого человека),
"emotion" (0-10, насколько живо и эмоционально), "mood" (какие эмоции слышны), "accent" (есть ли нерусский акцент или неверные ударения, какие слова),
"bad" (что плохо: робот, монотонность, шум, обрывы, странные паузы), "verdict" (одно предложение)."""


def judge(data, mime):
    ans, err = call({'model': JOB.get('ear', 'gemini-3.8-flash'), 'input': [{'type': 'text', 'text': ASK}, {'type': 'audio', 'data': data, 'mime_type': mime}]})
    if err:
        return {'error': err}
    t = ''.join(c.get('text', '') for c in items(ans, 'text')).strip()
    a, b = t.find('{'), t.rfind('}')
    try:
        return json.loads(t[a:b + 1])
    except ValueError:
        return {'raw': t[:1500]}


save()
if KEY:
    for p in sorted(pathlib.Path('voice/ref').glob('*.mp3')):
        if p.name in JOB.get('refs', []):
            REP['refs'].append({'file': p.name, 'ear': judge(base64.b64encode(p.read_bytes()).decode(), 'audio/mp3')}); save()
    for ln in JOB['lines']:
        for n in range(1, ln.get('takes', 1) + 1):
            name = f"{ln['k']}_{n}.wav"
            ans, err = call({'model': JOB.get('model', 'gemini-3.8-flash-tts'),
                             'input': [{'type': 'user_input', 'content': [{'type': 'text', 'text': ln['text'], 'annotations': [{'type': 'speech_metadata', 'style': ln['style']}]}]}],
                             'response_format': {'type': 'audio'}, 'generation_config': {'speech_config': [{'voice': ln['voice']}]}})
            row = {'file': name, 'k': ln['k'], 'voice': ln['voice']}
            au = items(ans, 'audio') if ans else []
            if au:
                (OUT / name).write_bytes(base64.b64decode(au[-1]['data']))
                row['ear'] = judge(au[-1]['data'], 'audio/wav')
            else:
                row['error'] = err or 'в ответе нет звука: ' + json.dumps(ans, ensure_ascii=False)[:700]
            REP['takes'].append(row); save(); time.sleep(JOB.get('pause', 8))
REP['done'] = True; save()
print('готово, дублей:', sum('ear' in t for t in REP['takes']), 'ошибок:', sum('error' in t for t in REP['takes']))
