"""Request the exact release from Codemagic. Only GitHub publishes releases."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import time
import urllib.error
import urllib.request


def api(path, payload=None):
    request = urllib.request.Request(
        'https://codemagic.io/api/v3/' + path,
        data=json.dumps(payload).encode() if payload else None,
        headers={'x-auth-token': os.environ['CM_TOKEN'], 'Content-Type': 'application/json'})
    with urllib.request.urlopen(request, timeout=45) as response:
        return json.load(response)['data']


def download(artifacts, name):
    matches = [a for a in artifacts if Path(a['name']).name == name]
    if len(matches) != 1:
        raise SystemExit('Expected one Codemagic artifact named ' + name)
    item = matches[0]
    url = item['short_lived_download_url']
    if not url.startswith('https://'):
        raise SystemExit('Expected HTTPS artifact')
    # Signed URLs are temporary. Never send the API token to storage.
    with urllib.request.urlopen(url, timeout=90) as response:
        data = response.read()
    if len(data) != item['size_in_bytes']:
        raise SystemExit('Incomplete download')
    return data


def main():
    app = os.environ.get('CM_APP', '')
    if not re.fullmatch('[0-9a-f]{24}', app) or not os.environ.get('CM_TOKEN'):
        raise SystemExit('Set CODEMAGIC_APP_ID and CODEMAGIC_API_TOKEN in GitHub Actions secrets.')
    ref = os.environ['GITHUB_REF']
    tag = re.fullmatch(r'refs/tags/v(\d+\.\d+\.\d+)', ref)
    if tag:
        target = {'tag': 'v' + tag[1]}
    elif ref == 'refs/heads/main' and os.environ['GITHUB_EVENT_NAME'] == 'workflow_dispatch':
        target = {'branch': 'main'}
    else:
        raise SystemExit('Expected a version tag or manual main check')
    commit = subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip()
    build_id = api(f'apps/{app}/builds', {'workflow_id': 'apple-silicon', **target})['id']
    for _ in range(100):
        time.sleep(20)
        try:
            build = api('builds/' + build_id)
        except urllib.error.HTTPError as error:
            if error.code == 429 or error.code >= 500:
                continue
            raise
        status = build['status']
        print('Codemagic:', status, flush=True)
        if status == 'finished':
            break
        if status in ('failed', 'canceled', 'timeout', 'skipped'):
            raise SystemExit('Check the Apple Silicon build log in Codemagic.')
    else:
        raise SystemExit('Timed out waiting for Codemagic.')
    if build['app_id'] != app or (build.get('commit') or {}).get('hash') != commit:
        raise SystemExit('Codemagic app or commit mismatch')
    artifacts = build['artifacts']
    digest, name = download(artifacts, 'SHA256SUMS-arm64.txt').decode().split()
    version = re.escape(tag[1]) if tag else r'\d+\.\d+\.\d+'
    if not re.fullmatch(r'POD-Sentinel-' + version + r'-macOS-arm64\.pkg', name):
        raise SystemExit('Unexpected package version or architecture')
    data = download(artifacts, name)
    if not data.startswith(b'xar!') or hashlib.sha256(data).hexdigest() != digest:
        raise SystemExit('Invalid installer or checksum')
    Path('dist').mkdir(exist_ok=True)
    (Path('dist') / name).write_bytes(data)


if __name__ == '__main__':
    try:
        main()
    except urllib.error.HTTPError as error:
        raise SystemExit(f'Codemagic request failed (HTTP {error.code}).') from None
