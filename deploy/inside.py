"""What is inside a built binary.

    python deploy/inside.py dist/geneseeer                  how its size is made up
    python deploy/inside.py dist/geneseeer NAME [NAME...]   whether these Python modules are in it, or these files (a NAME
                                                            with a slash: tzdata/zoneinfo/US/Central); the exit code says

Run with the build's own Python (.build/venv/bin/python), which has the packaging tool. deploy/build.sh uses the
second form for what the tray icon, the command line and an update over https load, which its walk through the
binary cannot reach, and for the time zones.
"""
import collections
import os
import sys
import tempfile

from PyInstaller.archive.readers import CArchiveReader, ZlibArchiveReader

binary, asked = sys.argv[1], sys.argv[2:]
packed = CArchiveReader(binary)
with tempfile.TemporaryDirectory() as scratch:
    code = os.path.join(scratch, 'PYZ.pyz')
    with open(code, 'wb') as out:
        out.write(packed.extract('PYZ.pyz'))
    modules = {name: length for name, (_, _, length) in ZlibArchiveReader(code).toc.items()}

if asked:
    files = {name.replace(os.sep, '/') for name in packed.toc}
    missing = [name for name in asked if name not in (files if '/' in name else modules)]
    sys.exit(f'Not in {binary}: {", ".join(missing)}' if missing else 0)

parts = collections.Counter()
for name, (_, size, _, _, kind) in packed.toc.items():
    if kind == 'z':
        continue                        # (the Python code, counted module by module below)
    where = name.replace(os.sep, '/')
    parts['Python itself' if 'libpython' in where or where == 'base_library.zip'
          else 'Pictures: reading and writing them' if where.startswith(('PIL/', 'pillow.libs/'))
          else "Geneseeer's pages, scripts and styles" if where.startswith(('inventory/', 'config/'))
          else "Django's templates and data" if where.startswith('django') else 'Other files'] += size
for name, size in modules.items():
    top = name.split('.')[0]
    parts[{'inventory': "Geneseeer's own code", 'config': "Geneseeer's own code", 'django': 'Django', 'reportlab': 'PDF export (ReportLab)', 'openpyxl': 'Excel export (openpyxl)',
           'PIL': 'Pictures: reading and writing them'}.get(top, "Python's standard library and small libraries")] += size
total = os.path.getsize(binary)
for what, size in parts.most_common():
    print(f'{size / 1e6:6.2f} MB  {what}')
print(f'{total / 1e6:6.2f} MB  in all ({len(modules)} Python modules, {sum(1 for entry in packed.toc.values() if entry[4] != "z")} files)')
