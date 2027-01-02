#!/usr/bin/env python3
"""Full verification of AI Vortex corpus records against source documents.
Fixed checks (same as verify-run-2027-01-01.md sample):
  1) plaintiff surname present in document text
  2) record year present in document text
  3) AI fake-citation term present in document text
Resume-safe: ids already in the results JSONL are skipped.
Per-host throttle >= 1.1s. On 429/403 a host is stopped for the rest of the run.
"""
import csv, json, os, re, subprocess, sys, tempfile, time
import urllib.request, urllib.error
from urllib.parse import urlparse
from html.parser import HTMLParser

BASE = os.path.dirname(os.path.abspath(__file__))
CSV_PATH = os.path.join(BASE, 'aivortex-all.csv')
OUT_PATH = os.path.join(BASE, 'aivortex-full-verify-results.jsonl')
AI_TERMS = ['hallucin', 'fabricat', 'artificial intelligence', 'fictitious',
            'nonexistent', 'non-existent', 'does not exist', 'chatgpt', 'generative']
MIN_INTERVAL = 1.1
MAX_BYTES = 30 * 1024 * 1024
UA = {'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36'}

class TextStripper(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.skip = 0
    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style'):
            self.skip += 1
    def handle_endtag(self, tag):
        if tag in ('script', 'style') and self.skip:
            self.skip -= 1
    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)

def surname_of(case_name):
    name = (case_name or '').strip()
    head = re.split(r'\s+v\.?\s+', name)[0]
    words = re.findall(r"[A-Za-zÀ-ÿ'’-]+", head)
    if not words:
        words = re.findall(r"[A-Za-zÀ-ÿ'’-]+", name)
    return words[-1].lower() if words else ''

def fetch(url):
    """Returns (status, text, note). status: ok/http-<code>/error/no-url/host-stopped"""
    req = urllib.request.Request(url, headers=UA)
    try:
        with urllib.request.urlopen(req, timeout=40) as resp:
            ctype = (resp.headers.get('Content-Type') or '').lower()
            data = resp.read(MAX_BYTES + 1)
    except urllib.error.HTTPError as e:
        return (f'http-{e.code}', '', f'HTTP {e.code}')
    except Exception as e:
        return ('error', '', f'{type(e).__name__}: {str(e)[:100]}')
    if len(data) > MAX_BYTES:
        data = data[:MAX_BYTES]
    if 'pdf' in ctype or url.lower().split('?')[0].endswith('.pdf') or data[:4] == b'%PDF':
        try:
            with tempfile.NamedTemporaryFile(suffix='.pdf', delete=False) as tf:
                tf.write(data)
                path = tf.name
            out = subprocess.run(['pdftotext', path, '-'], capture_output=True, timeout=120)
            os.unlink(path)
            return ('ok', out.stdout.decode('utf-8', 'ignore'), 'pdf')
        except Exception as e:
            return ('error', '', f'pdftotext: {str(e)[:80]}')
    try:
        html = data.decode('utf-8', 'ignore')
        st = TextStripper()
        st.feed(html)
        return ('ok', ' '.join(st.parts), 'html')
    except Exception as e:
        return ('error', '', f'html: {str(e)[:80]}')

def main():
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else None
    rows = list(csv.DictReader(open(CSV_PATH, encoding='utf-8')))
    done = set()
    if os.path.exists(OUT_PATH):
        for line in open(OUT_PATH, encoding='utf-8'):
            try:
                done.add(json.loads(line)['id'])
            except Exception:
                pass
    todo = [r for r in rows if r['id'] not in done]
    if limit:
        todo = todo[:limit]
    print(f'total={len(rows)} done={len(done)} todo={len(todo)}', flush=True)

    # Round-robin interleave by host so non-main hosts progress during main-host throttle waits
    by_host = {}
    for r in todo:
        h = urlparse((r.get('source_url') or '').strip()).netloc or '(none)'
        by_host.setdefault(h, []).append(r)
    queue = []
    while any(by_host.values()):
        for h in list(by_host.keys()):
            if by_host[h]:
                queue.append(by_host[h].pop(0))

    last_req = {}
    stopped_hosts = set()
    out = open(OUT_PATH, 'a', encoding='utf-8')
    n = 0
    for r in queue:
        url = (r.get('source_url') or '').strip()
        host = urlparse(url).netloc if url else '(none)'
        rec = {'id': r['id'], 'case_name': r['case_name'], 'severity': r['severity'],
               'country': r['country'], 'source_url': url}
        if not url:
            rec.update(fetch='no-url', check_name=None, check_year=None, check_ai=None,
                       verdict='fetch-fail', note='empty source_url')
        elif host in stopped_hosts:
            rec.update(fetch='host-stopped', check_name=None, check_year=None, check_ai=None,
                       verdict='fetch-fail', note=f'host {host} stopped earlier in run')
        else:
            wait = MIN_INTERVAL - (time.time() - last_req.get(host, 0))
            if wait > 0:
                time.sleep(wait)
            last_req[host] = time.time()
            status, text, note = fetch(url)
            rec['fetch'] = status
            rec['note'] = note
            if status in ('http-429', 'http-403'):
                stopped_hosts.add(host)
                rec.update(check_name=None, check_year=None, check_ai=None, verdict='fetch-fail')
            elif status != 'ok':
                rec.update(check_name=None, check_year=None, check_ai=None, verdict='fetch-fail')
            else:
                low = text.lower()
                term = surname_of(r['case_name'])
                c_name = bool(term) and term in low
                year = (r.get('date') or '')[:4]
                c_year = bool(year) and year in text
                c_ai = any(t in low for t in AI_TERMS)
                rec.update(check_name=c_name, check_year=c_year, check_ai=c_ai,
                           text_chars=len(text))
                passed = sum([c_name, c_year, c_ai])
                rec['verdict'] = 'verified' if passed == 3 else ('partial' if passed >= 1 else 'failed')
        out.write(json.dumps(rec, ensure_ascii=False) + '\n')
        out.flush()
        n += 1
        if n % 100 == 0:
            print(f'processed {n}/{len(queue)}', flush=True)
    out.close()
    print('DONE', flush=True)

if __name__ == '__main__':
    main()
