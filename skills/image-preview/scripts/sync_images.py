"""Build a cmux gallery from images visible in an agy conversation."""

from collections import Counter
from contextlib import ExitStack, contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import stat
import sys
import time
import uuid


DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
FILE = os.O_NOFOLLOW | os.O_NONBLOCK
LOGS = ('transcript.jsonl', 'transcript_full.jsonl')
RASTER = frozenset('.png .jpg .jpeg .webp .gif .bmp .tiff .tif .heic .heif'.split())
IMAGE = RASTER | {'.svg'}
ORIGINS = '<!-- agy-image-origins: '
ASSET = re.compile(r'img_[0-9]{3,}_[0-9a-f]{8}\.[a-z]+')
FENCE = re.compile(r'^[ \t]*(?:(?:[-+*]|\d+[.)])[ \t]+)?(`{3,}|~{3,})(.*)$')
LINK = re.compile(
    r'(?<!\\)(!?)\[(?:\\.|[^\]\\\n])*\]\(\s*'
    r'(?:<([^<>\n]+)>|((?:\\.|\([^()\s]*\)|[^()\s\\])+))'
    r'''(?:[ \t]+(?:"[^"\n]*"|'[^'\n]*'|\([^()\n]*\)))?\s*\)'''
)


@contextmanager
def directory(path, parent=None, create=False):
    if create:
        try:
            os.mkdir(path, mode=0o700, dir_fd=parent)
        except FileExistsError:
            pass
    fd = os.open(path, DIRECTORY, dir_fd=parent)
    try:
        yield fd
    finally:
        os.close(fd)


@contextmanager
def regular_file(name, parent=None, flags=os.O_RDONLY, mode='rb'):
    fd = os.open(name, flags | FILE, mode=0o600, dir_fd=parent)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise ValueError('Expected a regular file')
        if flags & os.O_APPEND and info.st_nlink != 1:
            raise ValueError('Unexpected hard-linked log')
        with os.fdopen(fd, mode, closefd=False) as stream:
            yield stream
    finally:
        os.close(fd)


def scan_log(log_fd, name):
    records = {}
    occurrences = Counter()
    incomplete = False
    try:
        with regular_file(name, log_fd) as stream:
            for line in stream:
                incomplete = not line.endswith(b'\n')
                if b'USER_INPUT"' not in line and b'PLANNER_RESPONSE"' not in line:
                    continue
                try:
                    step = json.loads(line)
                except (ValueError, UnicodeError):
                    continue
                if not isinstance(step, dict):
                    continue
                pair = step.get('source'), step.get('type')
                if pair == ('USER_EXPLICIT', 'USER_INPUT'):
                    role = 'user'
                elif pair == ('MODEL', 'PLANNER_RESPONSE'):
                    role = 'assistant'
                else:
                    continue
                stamp, index = step.get('created_at'), step.get('step_index')
                if not isinstance(stamp, str) or type(index) is not int:
                    continue
                bucket = stamp, index, role
                occurrences[bucket] += 1
                records[(*bucket, occurrences[bucket])] = step
    except FileNotFoundError:
        incomplete = True
    return records, incomplete


def prefer_full(slim, full, role):
    fields = {'media'} if role == 'user' else {'content', 'tool_calls'}
    if full is not None and not fields.intersection(full.get('truncated_fields') or ()):
        return full
    return slim if slim is not None else full


def transcript_records(log_fd, payload, event):
    wait_until = time.monotonic() + 0.15
    while True:
        slim, slim_partial = scan_log(log_fd, LOGS[0])
        full, full_partial = scan_log(log_fd, LOGS[1])
        keys = sorted(dict.fromkeys((*full, *slim)), key=lambda key: key[0])
        records = [(key, prefer_full(slim.get(key), full.get(key), key[2])) for key in keys]
        if not (slim_partial and full_partial) and not pending_turn(records, payload, event):
            return records
        remaining = wait_until - time.monotonic()
        if remaining <= 0:
            return records
        time.sleep(min(0.025, remaining))


def pending_turn(records, payload, event):
    request = payload.get('lastUserInput')
    for key, step in reversed(records):
        if key[2] == 'assistant':
            if event == 'Stop':
                truncated = set(step.get('truncated_fields') or ())
                return (step.get('status') != 'DONE' or bool(step.get('tool_calls'))
                        or bool(truncated & {'content', 'tool_calls'}))
            continue
        if isinstance(request, str) and request.strip():
            body = step.get('content') or ''
            wrapped = re.match(r'\s*<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>', body, re.S)
            return (wrapped[1] if wrapped else body.strip()) != request.strip() or event == 'Stop'
        return event == 'Stop'
    return isinstance(request, str) and bool(request.strip())


def prose(text):
    marker = ''
    lines = []
    for line in text.splitlines(keepends=True):
        # Block quotes can contain fenced examples just like ordinary paragraphs.
        unquoted = re.sub(r'^(?: {0,3}> ?)+', '', line)
        match = FENCE.match(unquoted)
        if marker:
            if match and match[1].startswith(marker) and not match[2].strip():
                marker = ''
            continue
        if match and (match[1][0] == '~' or '`' not in match[2]):
            marker = match[1]
            if lines:
                yield ''.join(lines)
                lines.clear()
        else:
            lines.append(line)
    if lines:
        yield ''.join(lines)


def targets(step, role):
    truncated = set(step.get('truncated_fields') or ())
    if role == 'user':
        if 'media' in truncated:
            return
        for media in step.get('media') or ():
            if isinstance(media, dict) and str(media.get('mime_type', '')).startswith('image/'):
                uri = media.get('uri')
                if isinstance(uri, str):
                    yield uri
        return
    body = step.get('content')
    if (step.get('status') != 'DONE' or step.get('tool_calls') or not isinstance(body, str)
            or truncated & {'content', 'tool_calls'} or ('![' not in body and 'file:///' not in body)):
        return
    for segment in prose(body):
        for match in LINK.finditer(segment):
            target = re.sub(r'\\([()\\ ])', r'\1', match[2] or match[3])
            if match[1] or target.startswith('file:///'):
                yield target


def image_path(target):
    from urllib.parse import unquote, urlsplit

    if target.startswith('file://'):
        parsed = urlsplit(target)
        if parsed.netloc or parsed.query or parsed.fragment:
            return None
        target = parsed.path
    if not target.startswith(('/', '~/')):
        return None
    path = Path(unquote(target)).expanduser()
    if path.suffix.lower() not in IMAGE:
        return None
    return path.resolve()


def candidates(records, assets):
    for key, step in records:
        seen = set()
        for ordinal, target in enumerate(targets(step, key[2]), 1):
            try:
                path = image_path(target)
                if path is None or path.is_relative_to(assets) or path in seen:
                    continue
                seen.add(path)
                if path.is_file():
                    yield (*key, ordinal), path
            except (OSError, ValueError, RuntimeError):
                continue


def lock(fd):
    end = time.monotonic() + 0.1
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return
        except BlockingIOError:
            remaining = end - time.monotonic()
            if remaining <= 0:
                raise
            time.sleep(min(0.01, remaining))


def read_gallery(images_fd):
    try:
        with regular_file('gallery.md', images_fd) as stream:
            previous = stream.read()
    except FileNotFoundError:
        return None, []
    origin_line = previous.decode('utf-8').split('\n', 3)[2]
    if not origin_line.startswith(ORIGINS) or not origin_line.endswith(' -->'):
        raise ValueError('Gallery is missing its origins index')
    entries = json.loads(origin_line[len(ORIGINS):-4])
    for entry in entries:
        if entry['asset'] is not None and not ASSET.fullmatch(entry['asset']):
            raise ValueError('Invalid asset name in origins index')
    return previous, entries


def atomic_write(fd, name, write):
    temp = f'.sync-images-{uuid.uuid4().hex}.tmp'
    try:
        with regular_file(temp, fd, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 'wb') as stream:
            write(stream)
        os.replace(temp, name, src_dir_fd=fd, dst_dir_fd=fd)
    finally:
        try:
            os.unlink(temp, dir_fd=fd)
        except FileNotFoundError:
            pass


def image_digest(stream):
    digest = hashlib.sha256()
    for chunk in iter(lambda: stream.read(65536), b''):
        digest.update(chunk)
    return digest.hexdigest()[:8]


def store_image(assets_fd, path, number):
    import shutil

    with directory(path.parent) as source_fd, regular_file(path.name, source_fd) as source:
        digest = image_digest(source)
        name = f'img_{number:03d}_{digest}{path.suffix.lower()}'
        try:
            os.link(path.name, name, src_dir_fd=source_fd, dst_dir_fd=assets_fd, follow_symlinks=False)
            if not os.path.samestat(os.fstat(source.fileno()), os.stat(name, dir_fd=assets_fd, follow_symlinks=False)):
                os.unlink(name, dir_fd=assets_fd)
                raise OSError('Image source changed while linking')
        except OSError:
            # A retry after an interrupted gallery write can reuse the asset.
            try:
                with regular_file(name, assets_fd) as existing:
                    if image_digest(existing) != digest:
                        raise ValueError('Asset content no longer matches its name')
            except FileNotFoundError:
                source.seek(0)
                atomic_write(assets_fd, name, lambda output: shutil.copyfileobj(source, output))
        return name


def code_span(value):
    value = ' '.join(value.splitlines())
    delimiter = '`' * (1 + max((len(run) for run in re.findall(r'`+', value)), default=0))
    if value.startswith(('`', ' ')) or value.endswith(('`', ' ')):
        value = f' {value} '
    return f'{delimiter}{value}{delimiter}'


def render(entries):
    metadata = json.dumps(entries, ensure_ascii=False, separators=(',', ':')).replace('--', r'\u002d\u002d')
    sections = ['# 图片预览', f'{ORIGINS}{metadata} -->']
    for number, entry in enumerate(entries, 1):
        label = '用户发出' if entry['role'] == 'user' else '助手提及'
        image = (f"![图 {number}](assets/{entry['asset']})" if entry['asset'] else
                 f"此图片格式不支持预览，可用 `cmux open` 查看：{code_span(entry['src'])}")
        info = f"{code_span(entry['time'])} · {code_span(entry['label'])}"
        sections.append(f'## 图 {number} · {label}\n\n{image}\n\n{info}')
    return ('\n\n'.join(sections) + '\n').encode('utf-8')


def update_gallery(images_fd, found):
    lock(images_fd)
    previous, entries = read_gallery(images_fd)
    known = {tuple(entry['key']) for entry in entries}
    with ExitStack() as stack:
        assets_fd = None
        for key, path in found:
            if key in known:
                continue
            asset = None
            if path.suffix.lower() in RASTER:
                if assets_fd is None:
                    assets_fd = stack.enter_context(directory('assets', images_fd, create=True))
                try:
                    asset = store_image(assets_fd, path, len(entries) + 1)
                except (OSError, ValueError) as error:
                    log_error(images_fd, error)
                    continue
            role = key[2]
            entries.append({'key': key, 'role': role, 'src': str(path), 'asset': asset,
                            'label': path.name if role == 'user' else str(path),
                            'time': key[0].replace('T', ' ').removesuffix('Z')})
            known.add(key)
    if not entries:
        return False
    entries.sort(key=lambda entry: entry['key'][0])
    data = render(entries)
    if data != previous:
        atomic_write(images_fd, 'gallery.md', lambda stream: stream.write(data))
    return previous is None


def open_panel(gallery):
    import shutil
    import subprocess

    socket = Path(os.environ['CMUX_SOCKET_PATH']) if os.environ.get('CMUX_SOCKET_PATH') else None
    if socket is None or not socket.is_socket():
        socket = Path.home() / '.local/state/cmux/cmux.sock'
        if not os.environ.get('CMUX_WORKSPACE_ID') or not socket.is_socket():
            return
    programs = (os.environ.get('CMUX_BUNDLED_CLI_PATH'), '/Applications/cmux.app/Contents/Resources/bin/cmux',
                shutil.which('cmux'))
    program = next((path for path in programs if path and os.access(path, os.X_OK) and os.path.isfile(path)), None)
    if program is None:
        raise FileNotFoundError('cmux CLI not found')
    command = [program, '--socket', str(socket), 'markdown', 'open', str(gallery),
               '--direction', 'right', '--focus', 'false']
    if os.environ.get('CMUX_SURFACE_ID'):
        command.extend(('--surface', os.environ['CMUX_SURFACE_ID']))
    subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL, timeout=0.5, check=True)


def log_error(images_fd, error):
    try:
        flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND
        with regular_file('.sync_images.log', images_fd, flags, 'a') as stream:
            stream.write(f'{time.strftime("%Y-%m-%d %H:%M:%S")} {type(error).__name__}: {error!r}\n')
    except Exception:
        pass


def sync(payload, event):
    if not isinstance(payload, dict) or payload.get('hookEventName') not in (None, event):
        return
    if event == 'Stop' and payload.get('terminationReason') != 'NO_TOOL_CALL':
        return
    conversation = payload.get('conversationId')
    if not isinstance(conversation, str) or not re.fullmatch(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}', conversation):
        return
    home = Path.home().resolve()
    parts = ('.gemini', 'antigravity-cli', 'brain', conversation)
    session = home.joinpath(*parts)
    if payload.get('artifactDirectoryPath') != str(session):
        return
    log_path = session / '.system_generated/logs'
    if payload.get('transcriptPath') not in {str(log_path / name) for name in LOGS}:
        return
    with ExitStack() as stack:
        session_fd = stack.enter_context(directory(home))
        for part in parts:
            session_fd = stack.enter_context(directory(part, session_fd))
        try:
            system_fd = stack.enter_context(directory('.system_generated', session_fd))
            log_fd = stack.enter_context(directory('logs', system_fd))
            records = transcript_records(log_fd, payload, event)
            found = list(candidates(records, session / 'images/assets'))
            if not found:
                return
            with directory('images', session_fd, create=True) as images_fd:
                created = update_gallery(images_fd, found)
            if created:
                open_panel(session / 'images/gallery.md')
        except Exception as error:
            try:
                with directory('images', session_fd) as images_fd:
                    log_error(images_fd, error)
            except OSError:
                pass


def deadline(_signum, _frame):
    raise TimeoutError('Image preview exceeded its execution budget')


def main():
    signal.signal(signal.SIGALRM, deadline)
    signal.setitimer(signal.ITIMER_REAL, 1.8)
    try:
        event = sys.argv[1]
        if event in ('PreInvocation', 'Stop'):
            sync(json.load(sys.stdin), event)
    except Exception:
        pass
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        print('{}')


if __name__ == '__main__':
    main()
