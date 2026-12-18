# Capture a local CowAgent trace

This client uses CowAgent's Web event stream and reads the conversation database in read-only mode. It runs on demand and leaves the Agent and Web server unchanged.

## Capture a new conversation

Run these commands from the repository root with the project's Python dependencies installed. Start CowAgent with its local Web console at `http://127.0.0.1:9899`, conversation persistence enabled and a model you are authorized to use. The client assumes the local console accepts requests without a password. Keep authentication enabled on protected instances and use the offline export options below.

```sh
python eval/trace/capture.py --ask "Use the time tool and report the local time."
```

Each `--ask` starts a new session. It sends a real message to the configured Agent, which can invoke tools and incur model charges. Use a disposable workspace and synthetic inputs.

The script looks for `memory/long-term/index.db` under `--workspace`, then the `AGENT_WORKSPACE` environment setting if the flag is omitted, then `~/cow`. For a custom setup, pass the default Agent's actual workspace directory using `--workspace`. The directory selects the database to read. It does not change the workspace used by the running Web server.

## Export existing runs

These commands work offline and make no model calls. Replace the example directory and IDs with your own values.

```sh
python eval/trace/capture.py --workspace ./example-workspace --session SESSION_ID
python eval/trace/capture.py --workspace ./example-workspace --run RUN_ID
```

To find recent IDs, run this query in a read-only SQLite viewer on the conversation database.

```sql
SELECT run_id, session_id, status, started_at
FROM runs
ORDER BY started_at DESC, rowid DESC
LIMIT 10;
```

## Read the results

Files go to `eval/output/traces/`, which is ignored by Git.

| File | Contents |
| --- | --- |
| `<session_id>.jsonl` | Only for `--ask`. The sent question, request ID and selected Web events in receive order. `elapsed_ms` measures client time since the request began. |
| `<run_id>.json` | Run metadata and visible text, tool calls and tool results in database order. Re-exporting a run refreshes its snapshot. |

Match `tool_start.tool_call_id` to `tool_end.tool_call_id` in the stream. In the database snapshot, match `tool_use.id` to `tool_result.tool_use_id`. A `user` message may contain a tool result. The Web stream can shorten long results and may omit internal retries. Check server logs for timeouts, even when the run status is `done`.

Treat every export as sensitive. The script skips reasoning events but does not redact prompts, tool arguments, file contents, errors or replies. Review and redact them before sharing.
