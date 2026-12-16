"""The pre-commit hook against a small repository: what each rule refuses and what it lets through."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
pytestmark = [pytest.mark.unit, pytest.mark.skipif(shutil.which("git") is None, reason="needs git")]

IMPORT_RULES = """\
[importlinter]
root_package = app

[importlinter:contract:shared]
name = shared no depende de ningún módulo
type = forbidden
source_modules = app.shared
forbidden_modules = app.modules
"""


class Repo:
    def __init__(self, path: Path) -> None:
        self.path = path
        # Run from a hook, git would pass on its own repository.
        self.env = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
        self.env |= {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}

    def git(self, *args: str, check: bool = True) -> subprocess.CompletedProcess:
        return subprocess.run(["git", *args], cwd=self.path, env=self.env, check=check, capture_output=True, text=True)

    def write(self, name: str, text: str) -> None:
        file = self.path / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8")

    def commit_files(self, files: dict[str, str]) -> subprocess.CompletedProcess:
        for name, text in files.items():
            self.write(name, text)
        self.git("add", "--force", "--", *files)
        return self.git("commit", "-m", "chore: try", check=False)


@pytest.fixture
def repo(tmp_path) -> Repo:
    repo = Repo(tmp_path)
    for name in ("tools/hooks/pre-commit", "tools/check_agents_md.sh"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / name, tmp_path / name)
    for name in ("app/__init__.py", "app/shared/__init__.py", "app/modules/__init__.py"):
        repo.write(name, "")
    for folder in ("tests", "migrations", "config"):
        repo.write(f"{folder}/.gitkeep", "")
    repo.write("AGENTS.md", "# Rules\n")
    repo.write(".importlinter", IMPORT_RULES)
    repo.write(".private-terms", "# names\nSecret-Host.example\n\n")
    # The hook looks for lint-imports and ruff here.
    (tmp_path / ".venv").symlink_to(sys.prefix)
    repo.git("init", "--quiet")
    repo.git("config", "user.name", "Test")
    repo.git("config", "user.email", "test@example.com")
    repo.git("add", "--", "AGENTS.md", ".importlinter", "app", "tests", "migrations", "config", "tools")
    repo.git("commit", "--quiet", "-m", "chore: start")
    repo.git("config", "core.hooksPath", "tools/hooks")
    return repo


def test_a_clean_commit_goes_through(repo):
    result = repo.commit_files({"docs/rules/code.md": "[rules](../../AGENTS.md)\n", "notes.txt": "Version 10.1.2, 192.0.2.7\n"})

    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize(
    ("name", "text", "reason"),
    [
        ("AGENTS.md", "x\n" * 201, "cap is 200"),
        ("docs/rules/code.md", "x\n" * 151, "cap is 150"),
        ("docs/notes/api.md", "[gone](missing.md)\n", "broken link"),
        ("docs/plans/2026-01-01-plan.md", "# Plan\n", "Estado"),
    ],
)
def test_documentation_that_breaks_the_rules_is_refused(repo, name, text, reason):
    result = repo.commit_files({name: text})

    assert result.returncode != 0 and reason in result.stderr


@pytest.mark.parametrize("name", [".env", "stack.env", "settings.env", "deploy/settings.env", ".env.local", ".private-terms"])
def test_files_with_local_configuration_are_refused(repo, name):
    result = repo.commit_files({name: "A=1\n"})

    assert result.returncode != 0 and f"{name} no se sube" in result.stderr


def test_the_example_environment_file_goes_through(repo):
    assert repo.commit_files({".env.example": "A=1\n"}).returncode == 0


# Written in pieces: this file goes through the hook too.
PRIVATE = {
    "192.168" + ".1.20": "IP interna",
    "http://10" + ".0.0.5:8000/x": "IP interna",
    "host 172" + ".20.1.1.": "IP interna",
    "cd /home" + "/someone/project": "ruta personal",
    "/Users" + "/someone": "ruta personal",
    "-----BEGIN RSA " + "PRIVATE KEY-----": "clave privada",
    "glpat" + "-abcdefghij12345": "token de GitLab",
    "https://discord" + ".com/api/webhooks/123/abc": "webhook de Discord",
    "ssh SECRET-host.example": "nombre de .private-terms",
}


@pytest.mark.parametrize(("text", "kind"), PRIVATE.items())
def test_private_data_is_refused_and_not_repeated(repo, text, kind):
    result = repo.commit_files({"docs/notes/año.md": f"one\n{text}\n"})

    assert result.returncode != 0
    assert f"docs/notes/año.md:2: {kind}." in result.stderr
    assert text not in result.stderr


def test_private_data_that_is_removed_does_not_stop_the_commit(repo):
    repo.write("old.txt", "keep\n192.168" + ".1.20\n")
    repo.git("add", "old.txt")
    repo.git("-c", "core.hooksPath=/dev/null", "commit", "--quiet", "-m", "chore: old")

    assert repo.commit_files({"old.txt": "keep\n"}).returncode == 0


def test_an_import_that_breaks_the_limits_is_refused(repo):
    result = repo.commit_files({"app/modules/videos.py": "X = 1\n", "app/shared/use.py": "from app.modules.videos import X\n\nY = X\n"})

    assert result.returncode != 0 and "los límites entre módulos" in result.stderr


@pytest.mark.skipif(
    shutil.which("ruff") is None and not Path(sys.prefix, "bin/ruff").exists(), reason="ruff is not installed (B-132)"
)
def test_code_that_fails_ruff_is_refused(repo):
    result = repo.commit_files({"app/shared/unused.py": "import os\n"})

    assert result.returncode != 0 and "ruff (./run lint)" in result.stderr


def test_it_checks_what_is_staged_and_not_the_working_tree(repo):
    repo.write("AGENTS.md", "x\n" * 201)
    repo.git("add", "AGENTS.md")
    repo.write("AGENTS.md", "# Fixed, but not added\n")
    assert repo.git("commit", "-m", "chore: try", check=False).returncode != 0

    repo.git("add", "AGENTS.md")
    repo.write("AGENTS.md", "x\n" * 201)
    assert repo.git("commit", "-m", "chore: try", check=False).returncode == 0


def test_without_the_private_list_it_warns_and_goes_on(repo):
    (repo.path / ".private-terms").unlink()

    result = repo.commit_files({"notes.txt": "hello\n"})

    assert result.returncode == 0 and "falta .private-terms" in result.stderr
