"""Create, update and read the GitLab merge request of the current branch.

Runs through `./run mr`, which loads GITLAB_URL and GITLAB_TOKEN from settings.env and passes
POLARIS_BRANCH and POLARIS_GITLAB_PROJECT. The description is read from stdin. Standard library
only, so it works before `./run install`.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, NoReturn

TARGET_BRANCH = "develop"
USAGE = (
    "./run mr create|update|show|comments [--title T] [--reviewer U] [--draft|--ready] "
    "[--branch R]"
)


def fail(message: str) -> NoReturn:
    print(f"mr: {message}", file=sys.stderr)
    sys.exit(1)


class GitLab:
    """Thin client for the merge request endpoints of one project.

    Why it exists:
        The agent opens and updates merge requests itself, with a token limited to merge
        requests, so that a session's questions and answers live in the MR body instead of in
        the conversation. Any non-2xx answer ends the process through `fail`, with GitLab's
        reason, and the token never appears in the output.
    """

    def __init__(self, base_url: str, token: str, project: str) -> None:
        encoded = urllib.parse.quote(project, safe="")
        self._project_url = f"{base_url.rstrip('/')}/api/v4/projects/{encoded}"
        self._token = token

    def call(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(f"{self._project_url}{path}", data=data, method=method)
        request.add_header("PRIVATE-TOKEN", self._token)
        if data is not None:
            request.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            try:
                payload = json.load(error)
            except ValueError:
                payload = {}
            reason = payload.get("error_description") or payload.get("message") or payload
            fail(f"{method} {path} respondió {error.code}: {reason}")
        except urllib.error.URLError as error:
            fail(f"{method} {path}: no se pudo conectar ({error.reason})")


def find_merge_request(gitlab: GitLab, branch: str) -> dict[str, Any] | None:
    query = urllib.parse.urlencode({"source_branch": branch, "state": "opened"})
    found = gitlab.call("GET", f"/merge_requests?{query}")
    return found[0] if found else None


def require_merge_request(gitlab: GitLab, branch: str) -> dict[str, Any]:
    merge_request = find_merge_request(gitlab, branch)
    if merge_request is None:
        fail(f"la rama {branch} no tiene una merge request abierta.")
    return merge_request


def reviewer_id(gitlab: GitLab, username: str) -> int:
    users = gitlab.call("GET", f"/users?search={urllib.parse.quote(username)}")
    for user in users:
        if user["username"].lower() == username.lower():
            return user["id"]
    fail(f"no hay ningún usuario «{username}» en el proyecto.")


def read_description() -> str | None:
    if sys.stdin.isatty():
        return None
    description = sys.stdin.read().strip()
    return description or None


def with_draft(title: str, draft: bool) -> str:
    bare = re.sub(r"^\s*(\[draft\]|draft:|\(draft\))\s*", "", title, flags=re.IGNORECASE)
    return f"Draft: {bare}" if draft else bare


def summary(merge_request: dict[str, Any]) -> str:
    reviewers = ", ".join(reviewer["username"] for reviewer in merge_request["reviewers"])
    draft = " (borrador)" if merge_request["draft"] else ""
    return "\n".join(
        [
            f"!{merge_request['iid']}  {merge_request['title']}",
            f"Estado: {merge_request['state']}{draft}",
            f"Rama: {merge_request['source_branch']} -> {merge_request['target_branch']}",
            f"Revisa: {reviewers or 'nadie'}",
            f"Squash: {'sí' if merge_request['squash'] else 'no'}",
            merge_request["web_url"],
        ]
    )


def create(gitlab: GitLab, branch: str, args: argparse.Namespace) -> None:
    if not args.title:
        fail("create necesita --title.")
    if find_merge_request(gitlab, branch) is not None:
        fail(f"la rama {branch} ya tiene una merge request abierta; usa update.")
    description = read_description()
    if description is None:
        fail("create necesita la descripción por la entrada estándar.")
    body: dict[str, Any] = {
        "source_branch": branch,
        "target_branch": TARGET_BRANCH,
        "title": with_draft(args.title, args.draft),
        "description": description,
        "squash": True,
        "remove_source_branch": True,
    }
    if args.reviewer:
        body["reviewer_ids"] = [reviewer_id(gitlab, args.reviewer)]
    print(summary(gitlab.call("POST", "/merge_requests", body)))


def update(gitlab: GitLab, branch: str, args: argparse.Namespace) -> None:
    current = require_merge_request(gitlab, branch)
    changes: dict[str, Any] = {}
    description = read_description()
    if description is not None:
        changes["description"] = description
    if args.title or args.draft or args.ready:
        draft = False if args.ready else (args.draft or current["draft"])
        changes["title"] = with_draft(args.title or current["title"], draft)
    if args.reviewer:
        changes["reviewer_ids"] = [reviewer_id(gitlab, args.reviewer)]
    if not changes:
        fail("update no tiene nada que cambiar: --title, --reviewer, --draft, --ready o descripción.")
    print(summary(gitlab.call("PUT", f"/merge_requests/{current['iid']}", changes)))


def show(gitlab: GitLab, branch: str) -> None:
    current = require_merge_request(gitlab, branch)
    print(f"{summary(current)}\n\n{current.get('description') or ''}")


def comments(gitlab: GitLab, branch: str) -> None:
    """Print the unresolved discussions of the branch's merge request.

    Why it exists:
        Review comments are written in GitLab on the line they refer to; this is how the agent
        reads them. A discussion counts as open while it has a human note that is not resolvable
        or not yet resolved; system notes (pushes, label changes) are skipped.
    """
    current = require_merge_request(gitlab, branch)
    discussions = gitlab.call("GET", f"/merge_requests/{current['iid']}/discussions?per_page=100")
    open_discussions = [
        discussion
        for discussion in discussions
        if any(
            not note["system"] and (not note.get("resolvable") or not note.get("resolved"))
            for note in discussion["notes"]
        )
    ]
    if not open_discussions:
        print("Sin comentarios abiertos.")
    for discussion in open_discussions:
        position = discussion["notes"][0].get("position")
        if position:
            line = position.get("new_line") or position.get("old_line")
            where = f"{position.get('new_path')}:{line}"
        else:
            where = "general"
        print(f"--- {where}")
        for note in discussion["notes"]:
            if not note["system"]:
                print(f"{note['author']['username']}: {note['body']}")


def main() -> None:
    parser = argparse.ArgumentParser(prog="./run mr", usage=USAGE)
    parser.add_argument("command", choices=["create", "update", "show", "comments"])
    parser.add_argument("--title")
    parser.add_argument("--reviewer")
    parser.add_argument("--draft", action="store_true")
    parser.add_argument("--ready", action="store_true")
    # --branch reads another branch's merge request, for a review done in detached HEAD.
    parser.add_argument("--branch")
    args = parser.parse_args()

    base_url = os.environ.get("GITLAB_URL")
    token = os.environ.get("GITLAB_TOKEN")
    if not base_url or not token:
        fail("faltan GITLAB_URL o GITLAB_TOKEN en settings.env.")
    branch = args.branch or os.environ.get("POLARIS_BRANCH")
    project = os.environ.get("POLARIS_GITLAB_PROJECT")
    if not branch or not project:
        fail("no hay rama actual; en modo detached, pasa --branch <rama>.")

    gitlab = GitLab(base_url, token, project)
    if args.command == "create":
        create(gitlab, branch, args)
    elif args.command == "update":
        update(gitlab, branch, args)
    elif args.command == "show":
        show(gitlab, branch)
    else:
        comments(gitlab, branch)


if __name__ == "__main__":
    main()
