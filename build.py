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
assert 'pathorbit-airbox/SKILL.md' in names and 'pathorbit-airbox/start.bat' in names
dest = base / 'dist'
dest.mkdir(exist_ok=True)
out = dest / 'pathorbit-airbox.zip'
with zipfile.ZipFile(out, 'w') as z:
    for name in names:
        p = base / name
        assert name.startswith('pathorbit-airbox/') and p.resolve().is_relative_to((base / 'pathorbit-airbox').resolve())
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
    head = z.read('pathorbit-airbox/SKILL.md').decode('utf8').split('---\n')
    assert head[0] == '' and len(head) >= 3
    for field in 'name display_name display_name_en version description description_zh description_en author'.split():
        assert len(re.findall('^'+field+r': +\S.*$',head[1],re.M)) == 1, field
    assert '\nname: pathorbit-airbox\n' in '\n'+head[1]
    assert re.search(r'^version: \d+\.\d+\.\d+$',head[1],re.M)
# One source tree. Only the identifier and installation filename differ.
legacy = dest / 'airbox.zip'
with zipfile.ZipFile(out) as current, zipfile.ZipFile(legacy, 'w') as old:
    for name in names:
        data = current.read(name)
        if name.endswith('/SKILL.md'):
            data = data.replace(b'\nname: pathorbit-airbox\n', b'\nname: airbox\n', 1)
        elif name == 'pathorbit-airbox/README.md':
            data = data.replace(b'pathorbit-airbox.zip', b'airbox.zip')
        old.writestr(zipfile.ZipInfo('airbox/' + name.split('/', 1)[1]), data,
                     compress_type=zipfile.ZIP_DEFLATED)
with zipfile.ZipFile(legacy) as old:
    assert old.testzip() is None
    assert b'\nname: airbox\n' in old.read('airbox/SKILL.md')
checks = ''.join(hashlib.sha256(p.read_bytes()).hexdigest() + '  ' + p.name + '\n'
                 for p in (out, legacy))
(dest / 'SHA256SUMS.txt').write_bytes(checks.encode('ascii'))
print(checks)
