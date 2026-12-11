# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Lufox Digital GmbH
"""Run the published bash examples with real gh against a local GraphQL fixture."""

import json
import os
import re
import socketserver
import subprocess
import tempfile
import threading
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from unittest import TestCase, main

SKILL = Path(__file__).resolve().parents[1] / "skills/github-project"
STATUS = {
    "mergeStateStatus": "BLOCKED",
    "reviewDecision": "REVIEW_REQUIRED",
    "mergeable": "MERGEABLE",
}
FIRST = {
    "body": "The default bypasses the check. Please fix it.",
    "url": "https://example.org/1",
}
LAST = {
    "body": ("Rechecked the patch. " * 90) + "The upstream fix addresses this finding.",
    "url": "https://example.org/2",
}


def connection(nodes, cursor=None):
    return {
        "nodes": nodes,
        "pageInfo": {"hasNextPage": bool(cursor), "endCursor": cursor},
    }


def response(query, variables):
    # Only let gh advance through the connection actually bound to its cursor.
    compact = "".join(query.split())
    cursor = variables.get("endCursor")

    def require_page(connection_name):
        assert "$endCursor:String" in compact
        assert f"{connection_name}(first:100,after:$endCursor)" in compact
        assert re.search(
            r"pageInfo\{(?:hasNextPageendCursor|endCursorhasNextPage)\}", compact
        )

    def require_fields(*fields):
        assert set(fields) <= set(re.findall(r"\w+", query))

    if "reviewThreads(" in compact:
        require_page("reviewThreads")
        require_fields("id", "isResolved")
        if "comments(" in compact:
            assert "comments(first:1)" in compact
            require_fields("path", "line", "originalLine", "totalCount", "url", "body")
        assert variables["owner"] == "cli" and variables["repo"] == "cli"
        single = variables["pr"] == 1
        opened = single or cursor == "next-thread"
        thread = {
            "id": "T",
            "isResolved": not opened,
            "path": "app.py",
            "line": 8 if single else None,
            "originalLine": 3,
            "comments": {"nodes": [FIRST], "totalCount": 1 if single else 2},
        }
        # The batch sweep requests only the thread ID and resolution flag.
        if "comments(" not in compact:
            thread = {key: thread[key] for key in ("id", "isResolved")}
        page = connection([thread], None if opened else "next-thread")
        return {"repository": {"pullRequest": {"reviewThreads": page}}}
    if "comments(" in compact:
        require_page("comments")
        assert "node(id:$id){...onPullRequestReviewThread" in compact
        require_fields("url", "body")
        assert variables["id"] == "T"
        page = (
            connection([LAST])
            if cursor == "next-reply"
            else connection([FIRST], "next-reply")
        )
        return {"node": {"comments": page}}
    return {"repository": {"pullRequest": STATUS}}


class GraphQL(BaseHTTPRequestHandler):
    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        result = response(request["query"], request.get("variables", {}))
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps({"data": result}).encode())

    def log_message(self, format, *args):
        pass


def example(doc, heading):
    section = doc.read_text().split(heading + "\n", 1)[1]
    match = re.search(r"```bash\n(.*?)\n```", section, re.DOTALL)
    assert match, f"Missing bash example under {heading}"
    return match[1]


class ReviewThreads(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        sock = str(Path(tmp.name) / "gh.sock")
        Path(tmp.name, "config.yml").write_text(f"http_unix_socket: {sock}\n")
        self.env = {
            "PATH": os.environ["PATH"],
            "HOME": tmp.name,
            "GH_CONFIG_DIR": tmp.name,
            "GH_TOKEN": "offline",
            "GH_HOST": "github.com",
            "GH_NO_UPDATE_NOTIFIER": "1",
        }
        server = socketserver.UnixStreamServer(sock, GraphQL)
        self.addCleanup(server.server_close)
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)

    def shell(self, cmd):
        return subprocess.check_output(
            ["bash", "-ec", cmd], env=self.env, text=True, timeout=10
        ).splitlines()

    def rows(self, cmd):
        return [json.loads(row) for row in self.shell(cmd)]

    def test_status(self):
        skill = SKILL / "SKILL.md"
        self.assertNotRegex(skill.read_text(), r"--json[^\n]*reviewThreads")
        status = (
            example(skill, "### PR Won't Merge")
            .replace("OWNER/REPO", "cli/cli")
            .replace(" PR ", " 1 ")
        )
        self.assertEqual(self.rows(status), [STATUS])

    def test_open_threads(self):
        listing = example(
            SKILL / "references/security-config.md",
            "### List unresolved review threads",
        )
        for pr, line, count in [(1, 8, 1), (2, 3, 2)]:
            with self.subTest(pr=pr):
                cmd = (
                    listing.replace("OWNER", "cli")
                    .replace("REPO", "cli")
                    .replace("NUMBER", str(pr))
                )
                expected = {
                    "id": "T",
                    "path": "app.py",
                    "line": line,
                    "comments": count,
                    **FIRST,
                }
                self.assertEqual(self.rows(cmd), [expected])

    def test_reply_changes_diagnosis(self):
        detail = example(
            SKILL / "references/security-config.md",
            "### Read a thread's full discussion",
        )
        self.assertEqual(
            self.rows(detail.replace("THREAD_NODE_ID", "T")), [FIRST, LAST]
        )

    def test_batch_sweep(self):
        sweep = example(
            SKILL / "references/auto-merge-guide.md",
            "**Sweep process — run at the end of any batched-merge session:**",
        )
        sweep = sweep.replace("owner/repo1#123", "cli/cli#1").replace(
            "owner/repo2#456", "cli/cli#2"
        )
        self.assertEqual(
            self.shell(sweep),
            ["UNRESOLVED: cli/cli#1", "T", "UNRESOLVED: cli/cli#2", "T"],
        )


if __name__ == "__main__":
    main()
