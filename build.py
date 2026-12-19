"""Build the WorkBuddy upload artifact from the reviewed file list."""
import ast
import hashlib
import json
import re
import zipfile
from pathlib import Path

base = Path(__file__).resolve().parent
names = json.loads((base / 'files.json').read_text('utf8'))
assert names == sorted(set(names))
assert 'airbox/SKILL.md' in names and 'airbox/start.bat' in names
dest = base / 'dist'
dest.mkdir(exist_ok=True)
out = dest / 'airbox.zip'
with zipfile.ZipFile(out, 'w') as z:
    for name in names:
        p = base / name
        assert name.startswith('airbox/') and p.resolve().is_relative_to((base / 'airbox').resolve())
        assert not any(x.startswith('.') or x in ('data','__pycache__') for x in p.relative_to(base).parts)
        assert p.suffix in ('.py','.md','.bat','.ico','.js','.css','.html','.txt')
        data = p.read_bytes()
        if p.suffix == '.bat':
            assert data.isascii() and b'\r\n' in data and b'\n' not in data.replace(b'\r\n', b'')
        if p.suffix == '.py':
            ast.parse(data)
        if p.suffix != '.ico':
            assert not re.search(rb'(?i)(?<![a-z])[a-z]:[\\/]|ghp_[a-z0-9]{20,}|-----BEGIN .*PRIVATE KEY-----',data)
        z.writestr(zipfile.ZipInfo(name), data, compress_type=zipfile.ZIP_DEFLATED)
with zipfile.ZipFile(out) as z:
    assert z.testzip() is None and z.namelist() == names
    head = z.read('airbox/SKILL.md').decode('utf8').split('---\n')
    assert head[0] == '' and len(head) >= 3
    for field in 'name display_name display_name_en version description description_zh description_en author'.split():
        assert len(re.findall('^'+field+r': +\S.*$',head[1],re.M)) == 1, field
    assert '\nname: airbox\n' in '\n'+head[1]
    assert re.search(r'^version: \d+\.\d+\.\d+$',head[1],re.M)
checksum = hashlib.sha256(out.read_bytes()).hexdigest()
(dest / 'SHA256SUMS.txt').write_text(checksum + '  airbox.zip\n', 'ascii')
print(len(names), 'files', checksum)
