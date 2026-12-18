"""Local client for CowAgent's native Web SSE and SQLite conversation data.

Use only with synthetic or approved inputs. Text, tool arguments and tool
results may contain sensitive data. This client does not subscribe globally.
"""
import argparse
import json
import os
import sqlite3
import time
import uuid
from pathlib import Path

import requests

OUT = Path(__file__).resolve().parents[1] / "output" / "traces"
WEB = "http://127.0.0.1:9899"
EVENTS = {"tool_start", "tool_end", "delta", "user_stored", "message_end",
          "error", "done", "stream_end", "cancelled", "model_fallback"}


def ask(question):
    """Make one new Web conversation and save selected events as they arrive."""
    sid = "trace-" + uuid.uuid4().hex[:12]
    dest = OUT / (sid + ".jsonl")
    start = time.monotonic()
    with requests.Session() as client, dest.open("x", encoding="utf-8") as file:
        client.trust_env = False

        def save(event):
            row = {"elapsed_ms": round(1000 * (time.monotonic() - start)), **event}
            line = json.dumps(row, ensure_ascii=False)
            print(line, file=file, flush=True)
            if event["type"] != "delta":
                print(line, flush=True)

        response = client.post(WEB + "/message", timeout=60, json={
            "session_id": sid, "message": question, "stream": True,
        }, allow_redirects=False)
        response.raise_for_status()
        result = response.json()
        if result.get("status") != "success":
            raise RuntimeError(result.get("message", "Request rejected"))
        rid = result["request_id"]
        save(dict(type="request", session_id=sid, request_id=rid, message=question))
        with client.get(WEB + "/stream", params={"request_id": rid},
                        stream=True, timeout=620, allow_redirects=False) as stream:
            stream.raise_for_status()
            for raw in stream.iter_lines(chunk_size=1):
                if not raw.startswith(b"data:"):
                    continue
                event = json.loads(raw[5:])
                if event.get("type") in EVENTS:
                    save(event)
                if event.get("type") == "stream_end":
                    break
            else:
                raise SystemExit(f"Stream ended early. Review {dest} and retry --session {sid}.")
    print(dest)
    return sid


def visible(content):
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    fields = {"text": ("text",), "tool_use": ("id", "name", "input"),
              "tool_result": ("tool_use_id", "content", "is_error")}
    blocks = []
    for item in content if isinstance(content, list) else ():
        if not isinstance(item, dict) or item.get("type") not in fields:
            continue
        kind = item["type"]
        subset = {k: item[k] for k in fields[kind] if k in item}
        if isinstance(subset.get("content"), list):
            subset["content"] = [b["text"] for b in subset["content"]
                                 if isinstance(b, dict) and b.get("type") == "text" and "text" in b]
        blocks.append({"type": kind, **subset})
    return blocks


def export(db, session=None, run=None, wait=False):
    """Produce a read-only snapshot of each run, even if it failed."""
    conn = sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        sql = """SELECT run_id, parent_run_id, session_id, agent_id, status,
                        started_at, ended_at, error FROM runs WHERE """
        if run:
            records = conn.execute(sql + "run_id=?", (run,)).fetchall()
        else:
            # Web may finish its stream just before the final DB commit.
            deadline = time.monotonic() + 5
            while True:
                records = conn.execute(sql + "session_id=? ORDER BY started_at", (session,)).fetchall()
                if not wait or (records and all(r["status"] != "running" for r in records)):
                    break
                if time.monotonic() >= deadline:
                    raise SystemExit(f"Run not finalized. Check --workspace and retry --session {session}.")
                time.sleep(0.2)
        if not records:
            raise SystemExit("No persisted run yet. Check Web status or retry --session.")
        for record in records:
            meta = dict(record)
            key = meta["run_id"]
            if not key or not all(c.isascii() and (c.isalnum() or c in "-_") for c in key):
                raise ValueError("Invalid run ID for filename")
            rows = conn.execute("""SELECT seq,role,content FROM messages
                WHERE run_id=? AND session_id=? ORDER BY seq""", (key, meta["session_id"]))
            messages = [dict(seq=r["seq"], role=r["role"], blocks=visible(json.loads(r["content"])))
                        for r in rows]
            target = OUT / (key + ".json")
            target.write_text(json.dumps({"run": meta, "messages": messages},
                                         indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            print(meta["status"], target)
    finally:
        conn.close()


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--workspace", type=Path,
                      default=Path(os.environ.get("AGENT_WORKSPACE") or "~/cow"),
                      help="default Agent workspace containing memory/long-term/index.db")
    group = args.add_mutually_exclusive_group(required=True)
    group.add_argument("--ask", help="send a new message to the running local agent")
    group.add_argument("--session", help="export stored messages by session ID")
    group.add_argument("--run", help="export a single stored run by run ID")
    options = args.parse_args()
    db = options.workspace.expanduser().resolve() / "memory" / "long-term" / "index.db"
    if not db.is_file():
        args.error(f"No database at {db}. Start CowAgent and check --workspace.")
    OUT.mkdir(exist_ok=True)
    if options.ask is not None:
        if not options.ask.strip():
            args.error("A non-empty question is required.")
        export(db, session=ask(options.ask), wait=True)
    else:
        export(db, session=options.session, run=options.run)


if __name__ == "__main__":
    main()
