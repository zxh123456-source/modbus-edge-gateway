import io
import sqlite3
import tempfile
from pathlib import Path
from types import SimpleNamespace

import live

with tempfile.TemporaryDirectory() as tmp:
    live.folder = Path(tmp)
    frames = [
        'broken', '{}', '[1]', '[1,1,1,1,1,true]', '[1234567890123456789012345,1,1,1,1,1]',
        '[1,1,245,550,0,0]', '[1,1,245,550,0,0]', '[1,1,333,550,1,1]', '[2,2,240,0,0,0]'
    ]
    live.sub = SimpleNamespace(stdout=io.StringIO('\n'.join(frames)))
    live.pub = SimpleNamespace(stdin=io.StringIO())
    live.receiver()
    assert live.pub.stdin.getvalue() == '1\n1\n2\n'
    assert live.duplicates == 1
    with sqlite3.connect(live.folder/'receiver.db') as db:
        assert db.execute('SELECT * FROM received ORDER BY id').fetchall() == [
            (1,1,245,550,0,0), (2,2,240,0,0,0)
        ]
    print('PASS malformed payloads ignored, exact replay acknowledged, conflicting ID rejected')
