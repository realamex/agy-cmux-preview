"""Update the conversation's Mermaid preview after an agy turn (Stop hook)."""

import fcntl
import json
import os
from pathlib import Path
import re
import stat
import sys
import time
import uuid


OPEN_DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
OPEN_FILE = os.O_NOFOLLOW | os.O_NONBLOCK
TRANSCRIPTS = ("transcript.jsonl", "transcript_full.jsonl")
USER_REQUEST = re.compile(r"\A\s*<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", re.S)
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
SUMMARY_NAME = "diagrams.md"
SUMMARY_TITLE = "# Mermaid 图表汇总"
ORIGINS_PREFIX = "<!-- agy-diagram-origins: "


def snapshot(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def read_transcript(path):
    transcript_fd = os.open(path, os.O_RDONLY | OPEN_FILE)
    with os.fdopen(transcript_fd, "rb") as transcript:
        info = os.fstat(transcript.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise ValueError("Transcript is not a regular file")
        before = snapshot(info)
        data = transcript.read()
        after = snapshot(os.fstat(transcript.fileno()))
    return data.splitlines(), before != after or after != snapshot(path.stat())


def parse_step(line):
    try:
        step = json.loads(line)
    except (ValueError, UnicodeError):
        return None
    return step if isinstance(step, dict) else None


def planner_response(step):
    return step.get("source") == "MODEL" and step.get("type") == "PLANNER_RESPONSE"


def complete_body(step):
    return (step.get("status") == "DONE" and isinstance(step.get("content"), str)
            and "content" not in (step.get("truncated_fields") or []))


def read_turn(lines, user_input):
    reply = None
    tail = True
    changing = False
    for line in reversed(lines):
        if not line.strip():
            continue
        step = parse_step(line)
        if step is None:
            changing |= tail
            continue
        tail = False
        if step.get("source") == "USER_EXPLICIT" and step.get("type") == "USER_INPUT":
            text = step.get("content") or ""
            wrapped = USER_REQUEST.match(text)
            request = wrapped[1] if wrapped else text.strip()
            boundary = step.get("step_index")
            if user_input and request != user_input:
                reply = None
            return boundary, reply, changing
        if reply is None and planner_response(step):
            reply = step
    return None, None, changing


def final_reply(log_dir, user_input):
    deadline = time.monotonic() + 0.2
    while True:
        candidates = []
        transcripts = []
        latest_user = -1
        changing = False
        for name in TRANSCRIPTS:
            path = log_dir / name
            try:
                if path.resolve(strict=True) != path:
                    raise ValueError("Transcript is outside the expected path")
                lines, updating = read_transcript(path)
            except FileNotFoundError:
                continue
            transcripts.append(lines)
            boundary, step, partial_tail = read_turn(lines, user_input)
            changing |= updating or partial_tail
            if isinstance(boundary, int):
                latest_user = max(latest_user, boundary)
                if step is not None and isinstance(step.get("step_index"), int):
                    candidates.append((boundary, step["step_index"], complete_body(step),
                                       name == "transcript_full.jsonl", step))
        if candidates and not changing:
            boundary, _, complete, _, step = max(candidates)
            if boundary == latest_user and complete and not step.get("tool_calls"):
                return step, transcripts
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return None
        time.sleep(min(0.05, remaining))


def opening_fence(line):
    match = FENCE.match(line)
    if match and (match[1][0] != "`" or "`" not in match[2]):
        return match
    return None


def diagrams(text):
    lines = text.splitlines(keepends=True)
    start = None
    for index, line in enumerate(lines):
        if start is None:
            fence = opening_fence(line)
            if fence:
                start = index
                marker = fence[1]
                mermaid = fence[2].strip().split()[:1] == ["mermaid"]
            continue
        close = FENCE.match(line)
        if not (close and close[1][0] == marker[0] and len(close[1]) >= len(marker)
                and not close[2].strip(" \t\r\n")):
            continue
        if mermaid:
            yield "".join(lines[start:index + 1]).rstrip("\r\n")
        start = None


def transcript_diagrams(transcripts, current_index, current_blocks):
    replies = {}
    # Full logs come last and replace the slim copy only when their body is complete.
    for lines in transcripts:
        for line in lines:
            step = parse_step(line)
            if step is None or not planner_response(step) or not complete_body(step):
                continue
            index = step.get("step_index")
            if isinstance(index, int) and index < current_index:
                replies[index] = step["content"]
    blocks = {(index, ordinal): block for index, text in replies.items()
              for ordinal, block in enumerate(diagrams(text), start=1)}
    blocks.update({(current_index, ordinal): block
                   for ordinal, block in enumerate(current_blocks, start=1)})
    return blocks


def mermaid_directory(session_fd):
    try:
        os.mkdir("mermaid", mode=0o700, dir_fd=session_fd)
    except FileExistsError:
        pass
    return os.open("mermaid", OPEN_DIRECTORY, dir_fd=session_fd)


def open_session(home, conversation):
    directory_fd = os.open(home, OPEN_DIRECTORY)
    for component in (".gemini", "antigravity-cli", "brain", conversation):
        try:
            child_fd = os.open(component, OPEN_DIRECTORY, dir_fd=directory_fd)
        finally:
            os.close(directory_fd)
        directory_fd = child_fd
    return directory_fd


def read_summary(directory_fd):
    try:
        existing = os.open(SUMMARY_NAME, os.O_RDONLY | OPEN_FILE, dir_fd=directory_fd)
    except FileNotFoundError:
        return b"", {}
    with os.fdopen(existing, "rb") as current:
        if not stat.S_ISREG(os.fstat(current.fileno()).st_mode):
            raise ValueError("Preview target is not a regular file")
        previous = current.read()
    _, origins, body = previous.decode("utf-8").split("\n\n", 2)
    if not origins.startswith(ORIGINS_PREFIX) or not origins.endswith(" -->"):
        raise ValueError("Preview is missing its diagram origins")
    keys = json.loads(origins[len(ORIGINS_PREFIX):-4])
    blocks = list(diagrams(body))
    if len(keys) != len(blocks):
        raise ValueError("Diagram origins do not match the stored blocks")
    return previous, dict(zip(map(tuple, keys), blocks))


def write_summary(directory_fd, blocks):
    # Serialize read/merge/write for concurrent stops without another artifact on disk.
    deadline = time.monotonic() + 0.1
    while True:
        try:
            fcntl.flock(directory_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except BlockingIOError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.01)
    previous, merged = read_summary(directory_fd)
    merged.update(blocks)
    keys = sorted(merged)
    # Hidden origins preserve numbering after pruning and distinguish identical diagrams.
    origins = json.dumps(keys, separators=(",", ":"))
    sections = [f"## 图 {number}\n\n{merged[key]}" for number, key in enumerate(keys, start=1)]
    data = ("\n\n".join([SUMMARY_TITLE, f"{ORIGINS_PREFIX}{origins} -->", *sections]) + "\n").encode("utf-8")
    if previous == data:
        return
    temporary = f".extract-{uuid.uuid4().hex}.tmp"
    temporary_fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | OPEN_FILE,
                           mode=0o600, dir_fd=directory_fd)
    try:
        with os.fdopen(temporary_fd, "wb") as output:
            output.write(data)
        os.replace(temporary, SUMMARY_NAME, src_dir_fd=directory_fd, dst_dir_fd=directory_fd)
    finally:
        try:
            os.unlink(temporary, dir_fd=directory_fd)
        except FileNotFoundError:
            pass


def log_error(session_fd, error):
    try:
        directory_fd = mermaid_directory(session_fd)
        try:
            log_fd = os.open(".extract_mermaid.log", os.O_WRONLY | os.O_CREAT | os.O_APPEND | OPEN_FILE,
                             mode=0o600, dir_fd=directory_fd)
            with os.fdopen(log_fd, "a", encoding="utf-8") as log:
                info = os.fstat(log.fileno())
                if stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
                    log.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {type(error).__name__}: {error!r}\n")
        finally:
            os.close(directory_fd)
    except Exception:
        pass


def extract(payload):
    if payload.get("terminationReason") != "NO_TOOL_CALL":
        return
    conversation = payload.get("conversationId", "")
    if not isinstance(conversation, str) or not re.fullmatch(
            r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", conversation):
        return
    home = Path.home().resolve()
    session = home / ".gemini" / "antigravity-cli" / "brain" / conversation
    if payload.get("artifactDirectoryPath") != str(session):
        return
    session_fd = open_session(home, conversation)
    try:
        log_dir = session / ".system_generated" / "logs"
        if payload.get("transcriptPath") not in {str(log_dir / name) for name in TRANSCRIPTS}:
            raise ValueError("Unexpected Stop transcript path")
        result = final_reply(log_dir, (payload.get("lastUserInput") or "").strip())
        if result is None:
            return
        step, transcripts = result
        if "mermaid" not in step["content"]:
            return
        current_blocks = list(diagrams(step["content"]))
        if not current_blocks:
            return
        blocks = transcript_diagrams(transcripts, step["step_index"], current_blocks)
        directory_fd = mermaid_directory(session_fd)
        try:
            write_summary(directory_fd, blocks)
        finally:
            os.close(directory_fd)
    except Exception as error:
        log_error(session_fd, error)
    finally:
        os.close(session_fd)


if __name__ == "__main__":
    try:
        extract(json.load(sys.stdin))
    except Exception:
        # Input without a validated session directory has no permitted log location.
        pass
    print("{}")
