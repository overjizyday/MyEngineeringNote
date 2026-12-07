"""Syntax-check all inline JavaScript in app.html."""
import re
import subprocess
import tempfile
from pathlib import Path

html=Path('app.html').read_text(encoding='utf-8')
for index, script in enumerate(re.findall(r'<script(?:\s[^>]*)?>(.*?)</script>',html,re.S|re.I)):
    if not script.strip(): continue
    with tempfile.TemporaryDirectory() as temp:
        file=Path(temp)/f'inline-{index}.js'
        file.write_text(script,encoding='utf-8')
        subprocess.run(['node','--check',str(file)],check=True)
