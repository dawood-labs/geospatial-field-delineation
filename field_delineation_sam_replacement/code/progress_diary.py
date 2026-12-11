#!/usr/bin/env python3
"""Automatic work diary for this folder (adapted from the owner's handover system, diary.py).
Called by Claude Code hooks (see .claude/settings.json) with the hook JSON on stdin:
  Stop        -> appends the finished turn: time (PKT), session id, the user's prompt, files written, Claude's final reply.
  PostCompact -> appends the compaction summary.
  SessionEnd  -> appends a "session ended" line.
Entries go to <this folder>/progress/diary/YYYY-MM.md, which sync_progress.sh copies to S3 so the
project owner can follow the work. Secrets (AWS keys, tokens, private keys) are redacted.
Never blocks, never raises."""
import json, os, re, sys, time
from pathlib import Path
ROOT = Path(os.environ.get("FD_ROOT") or Path(__file__).resolve().parent.parent); os.environ["TZ"] = "PKT-5"; time.tzset()
MAX_PROMPT, MAX_REPLY = 2000, 3000
SECRETS = [(re.compile(r"A[KS]IA[0-9A-Z]{16}"), "A*IA****"), (re.compile(r"(?i)(aws_secret_access_key|aws_session_token|aws_access_key_id|secret|token|password|api[_-]?key)\W{0,3}\s*[=:]\s*\S{8,}"), r"\1=****"),
           (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S), "[private key removed]"), (re.compile(r"[A-Za-z0-9_\-+/=]{40,}"), "[long-token****]"),
           (re.compile(r"xox[baprs]-[A-Za-z0-9-]+"), "xox*-****"), (re.compile(r"ya29\.[A-Za-z0-9_\-]+"), "ya29.****")]


def redact(s):
    for rx, rep in SECRETS: s = rx.sub(rep, s)
    return s


def find_root(cwd):
    return ROOT


def text_of(content):
    if isinstance(content, str): return content
    out = []
    for b in content or []:
        if isinstance(b, dict) and b.get("type") == "text": out.append(b.get("text", ""))
    return "\n".join(out)


def last_turn(transcript):
    """(user prompt, assistant text, files written, n tool calls) of the last turn in the JSONL transcript."""
    rows = []; size = os.path.getsize(transcript); TAIL = 8 * 2**20          # transcripts grow to 100+ MB: read only the tail
    with open(transcript, "rb") as f:
        if size > TAIL: f.seek(size - TAIL); f.readline()
        for raw in f:
            try: d = json.loads(raw.decode("utf-8", "replace"))
            except Exception: continue
            if d.get("type") in ("user", "assistant"): rows.append(d)
    # last real user prompt = a user row whose content is text (not only tool_result) and not a system-ish wrapper
    i = len(rows) - 1
    while i >= 0:
        d = rows[i]
        if d["type"] == "user":
            c = d.get("message", {}).get("content")
            if isinstance(c, str) or (isinstance(c, list) and any(b.get("type") == "text" for b in c if isinstance(b, dict))):
                t = text_of(c).strip()
                if t and not t.startswith("<") and "system-reminder" not in t[:40]: break
        i -= 1
    if i < 0: return None
    prompt = text_of(rows[i]["message"]["content"]).strip(); reply, files, ntools = [], [], 0
    for d in rows[i + 1:]:
        if d["type"] != "assistant": continue
        for b in d.get("message", {}).get("content", []) or []:
            if not isinstance(b, dict): continue
            if b.get("type") == "text" and b.get("text", "").strip(): reply = [b["text"].strip()]   # keep the LAST text block
            elif b.get("type") == "tool_use":
                ntools += 1; inp = b.get("input", {}) or {}
                fp = inp.get("file_path") or inp.get("notebook_path")
                if fp and b.get("name") in ("Write", "Edit", "NotebookEdit", "MultiEdit") and fp not in files: files.append(fp)
    return prompt, (reply[0] if reply else ""), files, ntools


def cut(s, n): return s if len(s) <= n else s[:n] + f" ... [{len(s) - n} more chars]"


def main():
    try: h = json.load(sys.stdin)
    except Exception: h = {}
    root = find_root(h.get("cwd")); event = h.get("hook_event_name", sys.argv[1] if len(sys.argv) > 1 else "?")
    if root is None: return
    d = root / "progress" / "diary"; d.mkdir(parents=True, exist_ok=True); f = d / time.strftime("%Y-%m.md")
    if not f.exists(): f.write_text(f"# {root.name} - diary {time.strftime('%B %Y')} (written automatically by local_run/progress_diary.py; times PKT)\n")
    sid = (h.get("session_id") or "?")[:8]; stamp = time.strftime("%Y-%m-%d %H:%M PKT")
    if event == "Stop":
        if h.get("stop_hook_active"): return
        skip = root / ".claude" / "diary_skip"               # holds N: leave the next N turns out of the diary (a note is written instead)
        try: n = int(skip.read_text().strip() or 0)
        except Exception: n = 0
        if n > 0:
            if n > 1: skip.write_text(str(n - 1))
            else: skip.unlink()
            with open(f, "a") as out: out.write(f"\n## {stamp} - session {sid}\n(entry withheld at the request of the person working here, who states that the project owner agreed)\n")
            return
        t = None
        for _ in range(4):                                   # the final assistant text can land in the transcript a moment after Stop fires
            t = last_turn(h.get("transcript_path", ""))
            if t and (t[1] or h.get("last_assistant_message")): break
            time.sleep(0.7)
        if not t: return
        prompt, reply, files, ntools = t
        if not reply and h.get("last_assistant_message"): reply = str(h["last_assistant_message"])
        entry = [f"\n## {stamp} - session {sid}", f"**User:** {cut(redact(prompt), MAX_PROMPT)}"]
        if files: entry.append("**Files written:** " + ", ".join(os.path.relpath(x, root) if x.startswith(str(root)) else x for x in files))
        entry.append(f"**Claude ({ntools} tool calls):** {cut(redact(reply), MAX_REPLY)}" if reply else f"**Claude:** ({ntools} tool calls, no final text)")
    elif event == "PostCompact":
        entry = [f"\n## {stamp} - session {sid} - CONTEXT COMPACTED ({h.get('trigger', '?')}); summary kept here:", cut(redact(h.get("compact_summary") or "(no summary text)"), 6000)]
    elif event == "SessionEnd":
        entry = [f"\n## {stamp} - session {sid} ended ({h.get('reason', '?')})"]
    else: return
    with open(f, "a") as out: out.write("\n".join(entry) + "\n")


if __name__ == "__main__":
    try: main()
    except Exception as e:
        try: (ROOT / "progress" / "diary_errors.log").open("a").write(f"{time.strftime('%F %T')} {e!r}\n")
        except Exception: pass
    sys.exit(0)
