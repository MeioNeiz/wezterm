"""List project Claude rules to read for paths relative to the project root."""
import argparse
from fnmatch import fnmatchcase
from functools import lru_cache
from pathlib import Path
import sys

try:
    import yaml
except ImportError:
    yaml = None


@lru_cache(maxsize=2048)
def matches(parts, pattern):
    if not pattern:
        return not parts
    if pattern[0] == '**':
        return matches(parts, pattern[1:]) or bool(parts and matches(parts[1:], pattern))
    return bool(parts and fnmatchcase(parts[0], pattern[0])
                and matches(parts[1:], pattern[1:]))


def applies(rule, targets):
    # Include uncertain cases so a new syntax cannot silently hide a constraint.
    if yaml is None or rule.is_symlink():
        return True
    lines = rule.read_text(encoding='utf-8-sig').splitlines()
    if not lines or lines[0].strip() != '---':
        return True
    try:
        header = yaml.safe_load('\n'.join(lines[1:lines.index('---', 1)]))
    except (ValueError, yaml.YAMLError):
        return True
    paths = header.get('paths') if isinstance(header, dict) else None
    if not isinstance(paths, list) or not paths:
        return True
    for pattern in paths:
        if (not isinstance(pattern, str) or not pattern
                or any(c in pattern for c in '!{}()\\') or pattern.endswith('/')):
            return True
        pattern = Path(pattern.lstrip('/')).parts
        if any(matches(path.parts, pattern) for path in targets):
            return True
    return False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('paths', nargs='+', type=Path)
    targets = parser.parse_args().paths
    groups = {}
    for path in targets:
        if path.is_absolute() or '..' in path.parts:
            parser.error('Use paths inside the project relative to its root')
        for base in reversed(path.parents):
            if base.is_symlink():
                break
            groups.setdefault(base, []).append(path.relative_to(base))
    if yaml is None:
        print('PyYAML unavailable, listing all candidate rules', file=sys.stderr)
    for base, paths in groups.items():
        folder = base/'.claude/rules'
        if folder.is_symlink() or (base/'.claude').is_symlink():
            print(f'Inspect linked rules manually at {folder}', file=sys.stderr)
            continue
        for rule in sorted(folder.rglob('*.md')):
            if applies(rule, paths):
                print(rule)


if __name__ == '__main__':
    main()
