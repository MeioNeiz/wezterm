"""Check local Markdown links and skill entry points in Codex project guidance."""
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import unquote, urlsplit


def pages():
    listing = subprocess.run(
        ['git', 'ls-files', '-z', '--cached', '--others', '--exclude-standard'],
        capture_output=True, text=True)
    if listing.returncode:
        sys.exit('Run from the root of a Git checkout')
    for name in sorted(set(listing.stdout.split('\0'))):
        path = Path(name)
        if (path.name in ('AGENTS.md', 'AGENTS.override.md')
                or name.endswith('/SKILL.md') and '.agents/skills/' in name):
            if path.is_file() and path.resolve().is_relative_to(Path.cwd()):
                yield path


def findings(path):
    text = path.read_text()
    if path.name == 'SKILL.md':
        header = text.split('---', 2)
        if len(header) != 3 or header[0].strip():
            yield 1, 'missing skill frontmatter'
        else:
            for key in ('name', 'description'):
                if not re.search(rf'^{key}:[ \t]*\S', header[1], re.M):
                    yield 1, f'missing {key}'
    fence = ''
    for n, line in enumerate(text.splitlines(), 1):
        if line.lstrip().startswith(('~~~', '```')):
            marker = line.lstrip()[:3]
            fence = '' if fence == marker else fence or marker
        if fence:
            continue
        line = re.sub(r'`[^`]*`', '', line)
        for link in re.findall(r'\]\(([^\s)]+)\)', line):
            url = urlsplit(link)
            if url.scheme or url.netloc or not url.path or url.path.startswith('/'):
                continue
            target = (path.parent/unquote(url.path)).resolve()
            if target.is_relative_to(Path.cwd()) and not target.exists():
                yield n, f'missing local target {link}'


if __name__ == '__main__':
    if subprocess.check_output(['git', 'rev-parse', '--show-prefix'], text=True).strip():
        sys.exit('Run from the root of the checkout')
    files = list(pages())
    count = 0
    for page in files:
        for line, message in findings(page):
            count += 1
            print(f'{page}:{line} {message}')
    print(f'{len(files)} Codex pages checked, {count} findings')
    sys.exit(bool(count))
