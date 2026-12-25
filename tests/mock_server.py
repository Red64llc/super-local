"""A stand-in for a model server, with fixed delays, so the tests cost nothing. Speaks OpenAI's chat format."""

import json
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import ClassVar

FIRST_TOKEN_S = 0.2
TOKEN_S = 0.01
REASONING = 25  # tokens of reasoning before the answer starts
ANSWER = 25


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    key = "test-key"
    first_token_s = FIRST_TOKEN_S
    remembers = True
    requests: ClassVar = []

    def log_message(self, *args):
        pass

    def allowed(self):
        if self.key and self.headers.get("Authorization") != f"Bearer {self.key}":
            self.reply(401, {"error": {"message": "bad key"}})
            return False
        return True

    def reply(self, code, body):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def event(self, data):
        text = data if isinstance(data, str) else json.dumps(data)
        chunk = f"data: {text}\n\n".encode()
        self.wfile.write(b"%x\r\n%s\r\n" % (len(chunk), chunk))
        self.wfile.flush()

    def do_GET(self):
        if self.allowed():
            self.reply(200, {"data": [{"id": "bench"}]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if not self.allowed():
            return
        Handler.requests.append(body)
        if not body.get("stream"):
            self.reply(200, {"choices": [{"index": 0, "message": {"role": "assistant", "content": "Hi"}}]})
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        time.sleep(self.first_token_s)
        for i in range(REASONING + ANSWER):
            self.chunk({"reasoning" if i < REASONING else "content": "word "})
            time.sleep(TOKEN_S)
        self.chunk({}, finish_reason="stop")
        total = REASONING + ANSWER
        usage = {"prompt_tokens": 1000, "completion_tokens": total, "total_tokens": 1000 + total}
        if self.remembers and len(body["messages"]) > 1:  # like vLLM, says nothing when nothing was reused
            usage["prompt_tokens_details"] = {"cached_tokens": 800}
        self.event({"id": "1", "object": "chat.completion.chunk", "model": "bench", "choices": [], "usage": usage})
        self.event("[DONE]")
        self.wfile.write(b"0\r\n\r\n")

    def chunk(self, delta, finish_reason=None):
        choice = {"index": 0, "delta": delta, "finish_reason": finish_reason}
        self.event({"id": "1", "object": "chat.completion.chunk", "model": "bench", "choices": [choice]})


def serve(port=0):
    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


if __name__ == "__main__":
    Handler.key = os.environ.get("MOCK_KEY")
    serve(int(sys.argv[1])).serve_forever()
