"""Verify the canonical input-anchor table in a committed implementation package."""

import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

REQUIRED_COLUMNS = ("输入绝对路径", "提交", "SHA-256")


def git(repo, *args):
    result = subprocess.run(["git", "-C", repo, *args], capture_output=True)
    if result.returncode:
        detail = result.stderr.decode(errors="replace").strip()
        raise ValueError(f"{repo}: git {' '.join(args)} 失败\n{detail}")
    return result.stdout


def canonical(path):
    if str(Path(path).resolve(strict=True)) != path:
        raise ValueError(f"非规范绝对路径 {path}")
    return Path(path)


def cells(line):
    return [cell.strip() for cell in line.strip()[1:-1].split("|")]


def verify(docs, target, release, package_rel, reservation_rel=None, skill_root=None):
    declared_roots = [docs, target] + ([skill_root] if skill_root else [])
    roots = [canonical(value) for value in declared_roots]
    if len(set(roots)) != len(roots):
        raise ValueError("docs、target 与 skill roots 必须互不相同")
    for root in roots:
        if git(root, "rev-parse", "--show-toplevel").decode().rstrip("\n") != str(root):
            raise ValueError(f"不是仓库根目录 {root}")
    worktrees = [Path(record[len(b"worktree "):].decode()) for record in
                 git(docs, "worktree", "list", "--porcelain").splitlines()
                 if record.startswith(b"worktree ")]
    if not worktrees:
        raise ValueError(f"无法确认 Docs 主工作区 {docs}")
    if worktrees[0] != roots[0]:
        raise ValueError(f"Docs 根目录必须是主工作区 {worktrees[0]}")
    if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", release):
        raise ValueError("签发提交必须是完整 Git 提交 ID")
    if git(docs, "cat-file", "-t", release) != b"commit\n":
        raise ValueError("签发 ID 不是提交")
    package = git(docs, "show", f"{release}:{package_rel}")
    if reservation_rel:
        reservation = json.loads(git(docs, "show", f"{release}:{reservation_rel}"))
        if not isinstance(reservation, dict) or (
                reservation.get("review_status") != "pending"
                or reservation.get("package_consumed") is not False):
            raise ValueError(f"{reservation_rel}: 预留回执必须是 pending 且未消费")
        if reservation.get("package_ref") != str(roots[0] / package_rel):
            raise ValueError(f"{reservation_rel}: package_ref 不匹配")
        if reservation.get("package_sha256") != hashlib.sha256(package).hexdigest():
            raise ValueError(f"{reservation_rel}: package_sha256 不匹配签发包")
    lines = package.decode().splitlines()
    header_rows = [(i, cells(line)) for i, raw in enumerate(lines)
                   if (line := raw.strip()).startswith("|") and line.endswith("|")
                   and "输入绝对路径" in cells(line)]
    if len(header_rows) != 1:
        raise ValueError("必须包含一张统一输入锚表（输入绝对路径 / 提交 / SHA-256）")
    start, header = header_rows[0]
    if any(header.count(name) != 1 for name in REQUIRED_COLUMNS):
        raise ValueError("输入锚表必需列缺失或重复")
    separator = lines[start + 1].strip() if start + 1 < len(lines) else ""
    if (not separator.startswith("|") or not separator.endswith("|")
            or len(cells(separator)) != len(header)
            or not all(re.fullmatch(r":?-{3,}:?", cell) for cell in cells(separator))):
        raise ValueError("输入锚表缺少有效 Markdown 分隔行")
    columns = [header.index(name) for name in REQUIRED_COLUMNS]
    count = 0
    for i, line in enumerate(lines[start + 2:], start + 3):
        line = line.strip()
        if not line.startswith("|"):
            break
        try:
            if not line.endswith("|") or len(row := cells(line)) != len(header):
                raise ValueError("输入锚表列数不符")
            raw_path, revision, sha = (row[column].strip("`") for column in columns)
            if not Path(raw_path).is_absolute():
                raise ValueError(f"输入路径必须是绝对路径 {raw_path}")
            path = Path(raw_path)
            if any(path.is_relative_to(tree) for tree in worktrees[1:]) or (
                    path.is_relative_to(roots[0] / ".slim/worktrees")):
                raise ValueError(f"输入路径经过 Docs 临时 worktree {raw_path}")
            path = canonical(raw_path)
            matches = [root for root in roots if path.is_relative_to(root)]
            if not matches or not path.is_file():
                raise ValueError(f"输入路径必须是声明仓库内可读文件 {path}")
            with path.open("rb"):
                pass
            repo = max(matches, key=lambda root: len(root.parts))
            if git(path.parent, "rev-parse", "--show-toplevel").decode().rstrip("\n") != str(repo):
                raise ValueError(f"输入路径位于另一个仓库或 worktree {path}")
            if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", revision):
                raise ValueError(f"输入提交必须是完整 Git 提交 ID {path}")
            if not re.fullmatch(r"[0-9a-fA-F]{64}", sha):
                raise ValueError(f"无效 SHA-256 {path}")
            if git(repo, "cat-file", "-t", revision) != b"commit\n":
                raise ValueError(f"输入 ID 不是提交 {path}")
            rel = str(path.relative_to(repo))
            entry = git(repo, "--literal-pathspecs", "ls-tree", "-z", revision, "--", rel)
            if not entry.startswith((b"100644 blob ", b"100755 blob ")):
                raise ValueError(f"提交中无普通文件 {revision}:{rel}")
            actual = hashlib.sha256(git(repo, "show", f"{revision}:{rel}")).hexdigest()
            if actual != sha.lower():
                raise ValueError(f"SHA-256 不匹配 {path}（期望 {sha}，实际 {actual}）")
        except (OSError, ValueError, RuntimeError) as exc:
            raise ValueError(f"{package_rel}:{i}: {exc}") from exc
        count += 1
    if not count:
        raise ValueError("输入锚表没有数据行")
    return count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("docs_root")
    parser.add_argument("target_root")
    parser.add_argument("release_commit")
    parser.add_argument("package_rel")
    parser.add_argument("reservation_rel", nargs="?")
    parser.add_argument(
        "--skill-root",
        help="optional explicit skill repository root for executor protocol anchors",
    )
    args = parser.parse_args()
    try:
        count = verify(args.docs_root, args.target_root, args.release_commit, args.package_rel,
                       args.reservation_rel, args.skill_root)
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"签发输入锚检查失败: {exc}", file=sys.stderr)
        return 1
    print(f"签发输入锚检查通过: {count} 行")
    return 0


if __name__ == "__main__":
    sys.exit(main())
