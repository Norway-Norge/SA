"""Adapter for the pinned DSH Windows ACL runner."""

import os
from pathlib import Path
import shutil
import tempfile

from secureagent.capabilities.shell.sandbox_service import SandboxUnavailable


class WindowsAclProvider:
    def prepare(self, argv, policy):
        if os.name != "nt" or policy.mode not in {"read-only", "workspace-write"}:
            raise SandboxUnavailable("Windows ACL 沙箱无法执行该模式")
        node = shutil.which("node")
        runner = (Path(__file__).resolve().parents[5] / "sandbox" / "node_modules" /
                  "@deepseek-ai" / "dsh-sandbox-windows-acl" / "lib" / "runner.js")
        if not node or not runner.is_file():
            raise SandboxUnavailable("Windows ACL runner 不可用；请安装 sandbox 目录的依赖")
        root = policy.workspace_root.resolve(strict=True)
        temp_root = Path(tempfile.gettempdir()).resolve(strict=True)
        if not root.is_dir() or not temp_root.is_dir():
            raise SandboxUnavailable("工作区或临时目录不可用")
        if policy.mode == "workspace-write" and (temp_root == root or root in temp_root.parents):
            raise SandboxUnavailable("临时目录不能位于工作区内")
        return [node, str(runner), "--workspace", str(root), "--temp", str(temp_root),
                "--mode", policy.mode, "--", *argv]


def install(scope, ctx):
    # Runner 不负责审批；卸载插件时撤销 provider 注册。
    scope.register_cleanup(ctx.sandbox.register_provider(WindowsAclProvider()))
