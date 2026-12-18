#!/usr/bin/env python3
"""OpenAI-compatible /v1/chat/completions on localhost, answered by the `claude` CLI (your Claude login, no API key).
Lets tools that support a custom OpenAI endpoint translate with Claude.

usage: python claude_shim.py [port=8765]   env: MODEL (sonnet), GUIDE (file added as extra context, e.g. book.vi/_guide.md)
Point a tool at base URL http://127.0.0.1:8765/v1 with any API key.
"""
import json, os, subprocess, sys, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MODEL = os.environ.get("MODEL", "sonnet")
GUIDE = open(os.environ["GUIDE"]).read() if os.environ.get("GUIDE") else ""
EXTRA = (f"\n\nContext for translating this comic to Vietnamese. Follow this pronoun guide (xưng hô); "
         f"do not default to cậu/tớ:\n{GUIDE}") if GUIDE else ""


def text_of(content):
    return content if isinstance(content, str) else "\n".join(p.get("text", "") for p in content or [] if isinstance(p, dict))


class H(BaseHTTPRequestHandler):
    def send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):  # /v1/models
        self.send(200, {"object": "list", "data": [{"id": MODEL, "object": "model", "owned_by": "claude"}]})

    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        msgs = req.get("messages", [])
        system = "\n".join(text_of(m.get("content")) for m in msgs if m.get("role") == "system") + EXTRA
        convo = "\n\n".join(f"[{m['role']}]\n{text_of(m.get('content'))}" for m in msgs if m.get("role") != "system")
        r = subprocess.run(["claude", "-p", "--model", MODEL, "--tools", "", "--no-session-persistence",
                            "--system-prompt", system or "You are a helpful assistant."],
                           input=convo, capture_output=True, text=True, timeout=900)
        if r.returncode:
            return self.send(500, {"error": {"message": (r.stderr or r.stdout)[:500]}})
        out = r.stdout.strip()
        base = {"id": f"shim-{time.time_ns()}", "created": int(time.time()), "model": req.get("model", MODEL)}
        if req.get("stream"):
            chunk = {**base, "object": "chat.completion.chunk",
                     "choices": [{"index": 0, "delta": {"role": "assistant", "content": out}, "finish_reason": "stop"}]}
            return self.send(200, f"data: {json.dumps(chunk, ensure_ascii=False)}\n\ndata: [DONE]\n\n".encode(), "text/event-stream")
        self.send(200, {**base, "object": "chat.completion",
                        "choices": [{"index": 0, "message": {"role": "assistant", "content": out}, "finish_reason": "stop"}],
                        "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}})


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    print(f"claude shim on http://127.0.0.1:{port}/v1 (model {MODEL}, guide: {bool(GUIDE)})", flush=True)
    ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
