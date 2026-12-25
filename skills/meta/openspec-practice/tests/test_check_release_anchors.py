import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/check_release_anchors.py"
PACKAGE = "demo/30-products/sample/reconciliation/implementation-package-fixture.md"


def git(repo, *args):
    return subprocess.check_output(["git", "-C", repo, *args], text=True).strip()


def commit(repo):
    git(repo, "add", ".")
    git(repo, "-c", "user.email=fixture@example.invalid", "-c", "user.name=Fixture",
        "commit", "-qm", "fixture")
    return git(repo, "rev-parse", "HEAD")


@pytest.mark.parametrize(("case", "message"), [
    ("valid", "通过: 2 行"),
    ("valid-reservation", "通过: 2 行"),
    ("stale-reservation", "package_sha256 不匹配签发包"),
    ("relative", "必须是绝对路径"),
    ("worktree", "临时 worktree"),
    ("wrong-sha", "SHA-256 不匹配"),
    ("wrong-repo", "git cat-file -t"),
    ("empty", "没有数据行"),
    ("missing-table", "必须包含一张"),
])
def test_signed_package(tmp_path, case, message):
    docs, target = [tmp_path / name for name in ("docs root", "target root")]
    payload = b"signed bytes\n"
    sha = hashlib.sha256(payload).hexdigest()
    for repo in (docs, target):
        repo.mkdir()
        git(repo, "init", "-q")
        (repo / "input.md").write_bytes(payload)
    # Give the two repositories distinct content trees and commit IDs.
    (target / "target-only.md").write_bytes(b"target\n")
    docs_commit, target_commit = commit(docs), commit(target)
    path = docs / "input.md"
    if case == "relative":
        path = Path("input.md")
    if case == "worktree":
        other = tmp_path / "temporary docs"
        git(docs, "worktree", "add", "-q", "--detach", str(other), docs_commit)
        path = other / "input.md"
    header = "| 输入绝对路径 | 提交 | SHA-256 | 用途 |\n|---|---|---|---|\n"
    row = f"| `{path}` | `{docs_commit}` | `{sha if case != 'wrong-sha' else '0' * 64}` | Docs |\n"
    revision = docs_commit if case == "wrong-repo" else target_commit
    row += f"| `{target / 'input.md'}` | `{revision}` | `{sha}` | 目标仓 |\n"
    signed = docs / PACKAGE
    signed.parent.mkdir(parents=True)
    signed.write_text("# Fixture\n\n" + ("" if case == "missing-table" else header)
                      + ("" if case in {"empty", "missing-table"} else row))
    extra = []
    if case.endswith("-reservation"):
        stub_rel = str(Path(PACKAGE).with_name("implementation-return-fixture.json"))
        (docs / stub_rel).write_text(json.dumps({
            "review_status": "pending",
            "package_consumed": False,
            "package_ref": str(signed),
            "package_sha256": (hashlib.sha256(signed.read_bytes()).hexdigest()
                               if case == "valid-reservation" else "0" * 64),
        }))
        extra = [stub_rel]
    release = commit(docs)
    # Verify the committed package and pinned inputs despite checkout drift.
    signed.write_text("changed package\n")
    (docs / "input.md").write_bytes(b"later bytes\n")
    result = subprocess.run([sys.executable, str(SCRIPT), str(docs), str(target), release, PACKAGE, *extra],
                            capture_output=True, text=True)
    assert result.returncode == (0 if case in {"valid", "valid-reservation"} else 1), result.stderr
    assert message in result.stdout + result.stderr


def test_explicit_skill_root_anchor_is_verified(tmp_path):
    docs, target, skill = [tmp_path / name for name in ("docs root", "target root", "skill root")]
    for repo in (docs, target, skill):
        repo.mkdir()
        git(repo, "init", "-q")
    payload = b"skill executor protocol bytes\n"
    (skill / "executor.md").write_bytes(payload)
    skill_commit = commit(skill)
    package = docs / PACKAGE
    package.parent.mkdir(parents=True)
    digest = hashlib.sha256(payload).hexdigest()
    package.write_text(
        "# Fixture\n\n| 输入绝对路径 | 提交 | SHA-256 | 用途 |\n|---|---|---|---|\n"
        f"| `{skill / 'executor.md'}` | `{skill_commit}` | `{digest}` | executor |\n"
    )
    release = commit(docs)
    result = subprocess.run(
        [sys.executable, str(SCRIPT), str(docs), str(target), release, PACKAGE,
         "--skill-root", str(skill)],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert "通过: 1 行" in result.stdout


def test_skill_anchor_requires_explicit_skill_root(tmp_path):
    docs, target, skill = [tmp_path / name for name in ("docs root", "target root", "skill root")]
    for repo in (docs, target, skill):
        repo.mkdir()
        git(repo, "init", "-q")
    payload = b"skill executor protocol bytes\n"
    (skill / "executor.md").write_bytes(payload)
    skill_commit = commit(skill)
    package = docs / PACKAGE
    package.parent.mkdir(parents=True)
    digest = hashlib.sha256(payload).hexdigest()
    package.write_text(
        "# Fixture\n\n| 输入绝对路径 | 提交 | SHA-256 | 用途 |\n|---|---|---|---|\n"
        f"| `{skill / 'executor.md'}` | `{skill_commit}` | `{digest}` | executor |\n"
    )
    release = commit(docs)
    result = subprocess.run(
        [sys.executable, str(SCRIPT), str(docs), str(target), release, PACKAGE],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 1
    assert "声明仓库内可读文件" in result.stderr
