import re

HUNK_HEADER = re.compile(r'^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@(.*)$')
MAX_DIFF_LINES = 5000


def _unquote(path):
    if path.startswith('"') and path.endswith('"'):
        path = path[1:-1].encode('latin-1', 'backslashreplace').decode('unicode_escape')
        path = path.encode('latin-1', 'replace').decode('utf-8', 'replace')
    return path


def _strip_prefix(path):
    path = _unquote(path)
    if path == '/dev/null':
        return None
    return path[2:] if path[:2] in ('a/', 'b/') else path


def parse_diff(text):
    """Parse `git diff` unified output into files -> hunks -> lines for rendering."""
    files = []
    current = None
    hunk = None
    old_no = new_no = 0
    budget = MAX_DIFF_LINES

    for line in text.splitlines():
        if line.startswith('diff --git '):
            current = {
                'old_path': None, 'new_path': None, 'status': 'modified',
                'binary': False, 'additions': 0, 'deletions': 0, 'hunks': [], 'truncated': False,
            }
            files.append(current)
            hunk = None
            parts = line[len('diff --git '):].split(' b/', 1)
            if len(parts) == 2:
                current['old_path'] = _strip_prefix(parts[0])
                current['new_path'] = parts[1]
            continue
        if current is None:
            continue

        if hunk is None:
            if line.startswith('new file mode'):
                current['status'] = 'added'
            elif line.startswith('deleted file mode'):
                current['status'] = 'deleted'
            elif line.startswith('rename from '):
                current['status'] = 'renamed'
                current['old_path'] = _unquote(line[len('rename from '):])
            elif line.startswith('rename to '):
                current['new_path'] = _unquote(line[len('rename to '):])
            elif line.startswith('Binary files '):
                current['binary'] = True
            elif line.startswith('--- '):
                current['old_path'] = _strip_prefix(line[4:]) or current['old_path']
            elif line.startswith('+++ '):
                current['new_path'] = _strip_prefix(line[4:]) or current['new_path']

        match = HUNK_HEADER.match(line)
        if match:
            old_no, new_no = int(match.group(1)), int(match.group(2))
            hunk = {'header': line, 'lines': []}
            current['hunks'].append(hunk)
            continue
        if hunk is None:
            continue

        if budget <= 0:
            current['truncated'] = True
            continue
        budget -= 1

        if line.startswith('+'):
            hunk['lines'].append({'type': 'add', 'old': None, 'new': new_no, 'text': line[1:]})
            current['additions'] += 1
            new_no += 1
        elif line.startswith('-'):
            hunk['lines'].append({'type': 'del', 'old': old_no, 'new': None, 'text': line[1:]})
            current['deletions'] += 1
            old_no += 1
        elif line.startswith('\\'):
            hunk['lines'].append({'type': 'meta', 'old': None, 'new': None, 'text': line})
        else:
            hunk['lines'].append({'type': 'ctx', 'old': old_no, 'new': new_no, 'text': line[1:]})
            old_no += 1
            new_no += 1

    for f in files:
        f['path'] = f['new_path'] or f['old_path']
        if f['status'] == 'deleted':
            f['path'] = f['old_path']
    return files
