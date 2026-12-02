"""PowerShell executor with optional Windows sandbox confinement."""

import os
from pathlib import Path
import shutil
import subprocess
import threading
from secureagent.capabilities.shell.sandbox_service import SandboxUnavailable

MAX_OUTPUT = 64000
ENCODING_PREAMBLE = ("[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false); "
                     "$OutputEncoding = [System.Text.UTF8Encoding]::new($false); ")
DENIAL_SIGNATURES = ("access is denied", "access to the path", "permission denied",
                     "operation not permitted", "拒绝访问", "无权访问")


def matches_sandbox_denial(exit_code, stderr):
    """Detect known denial text in a failed process; this is not proof of cause."""
    return exit_code not in (None, 0) and any(text in stderr.casefold() for text in DENIAL_SIGNATURES)


def resolve_powershell():
    """Prefer a trusted explicit path, then PowerShell 7 and Windows PowerShell 5.1."""
    if os.name != "nt":
        return None
    configured = os.environ.get("SA_PWSH_PATH", "").strip()
    if configured:
        if not Path(configured).is_absolute() or not Path(configured).is_file():
            raise ValueError("SA_PWSH_PATH 必须指向存在的 PowerShell 可执行文件绝对路径")
        return configured
    standard = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "PowerShell" / "7" / "pwsh.exe"
    if standard.is_file():
        return str(standard)
    found = shutil.which("pwsh")
    if found:
        return found
    fallback = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    return str(fallback) if fallback.is_file() else None


class LocalPowerShell:
    def __init__(self, executable, workspace, on_change=lambda: None, sandbox=None, get_policy=None):
        self.executable = executable
        self.workspace = workspace
        self.on_change = on_change
        self.sandbox = sandbox
        self.get_policy = get_policy

    def execute(self, command, timeout):
        argv = [self.executable, "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", ENCODING_PREAMBLE + command]
        policy = self.get_policy() if self.get_policy else None
        confined = policy is not None and policy.mode != "danger-full-access"
        if confined:
            try:
                if self.sandbox is None:
                    raise SandboxUnavailable("沙箱服务不可用")
                argv = self.sandbox.prepare(argv, policy)
            except (SandboxUnavailable, OSError, ValueError) as exc:
                return {"error": str(exc), "code": "SANDBOX_UNAVAILABLE", "status": "FAILED"}
        try:
            process = subprocess.Popen(argv,
                                       cwd=self.workspace, stdin=subprocess.DEVNULL,
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        except OSError:
            return {"error": "无法启动 PowerShell", "status": "FAILED"}
        # Shell can mutate files outside the file tools; prior observations and approvals are stale.
        self.on_change()
        buffers = [bytearray(), bytearray()]
        truncated = [False, False]

        def drain(stream, index):
            try:
                while chunk := stream.read(8192):
                    room = MAX_OUTPUT - len(buffers[index])
                    buffers[index].extend(chunk[:max(room, 0)])
                    truncated[index] |= len(chunk) > room
            except (OSError, ValueError):
                truncated[index] = True
            finally:
                stream.close()

        threads = [threading.Thread(target=drain, args=(stream, i), daemon=True)
                   for i, stream in enumerate((process.stdout, process.stderr))]
        for thread in threads:
            thread.start()
        timed_out = False
        try:
            process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            if os.name == "nt":
                try:
                    subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, timeout=5, check=False)
                except (OSError, subprocess.TimeoutExpired):
                    pass
            if process.poll() is None:
                process.kill()
            process.wait()
        for thread in threads:
            thread.join(timeout=1)
        incomplete = any(thread.is_alive() for thread in threads)
        self.on_change()
        # The runner uses an in-band stderr marker for setup and cleanup failures;
        # a child may imitate it, so do not infer that execution never started.
        runner_failure = confined and b"windows-acl-run:" in buffers[1]
        stderr = bytes(buffers[1]).decode("utf-8", "replace")
        denial = (confined and not timed_out and not incomplete and not runner_failure
                  and matches_sandbox_denial(process.returncode, stderr))
        enforcement = ("unknown" if runner_failure or timed_out else "partial") if confined else "none"
        result = {"status": "UNKNOWN" if timed_out or incomplete or runner_failure else "COMPLETED",
                "executable": Path(self.executable).name,
                "sandbox_mode": policy.mode if policy else "unconfined",
                "sandbox_enforcement": enforcement,
                **({"code": "SANDBOX_RUNNER_FAILURE", "error": "沙箱启动或清理失败；目标进程是否执行请检查结果。"} if runner_failure else {}),
                "exit_code": process.returncode, "timed_out": timed_out,
                "stdout": bytes(buffers[0]).decode("utf-8", "replace"),
                "stderr": stderr,
                "truncated": any(truncated) or incomplete,
                **({"notice": "命令可能已产生副作用或子进程仍在运行，请检查后再重试。"} if timed_out or incomplete else {})}
        if policy is not None:
            result["sandbox"] = {"mode": policy.mode, "denied": bool(denial), "enforcement": enforcement}
        if denial:
            result["escalation_hint"] = ("检测到可能的沙箱权限拒绝；如完成用户请求确需更宽权限，选择足以完成任务的最窄权限；"
                "只读模式下仅需写入工作区时优先申请 workspace-write，仅确需更广权限时申请 danger-full-access；"
                "可使用 sandbox_permissions 和 justification 请求单次升级。"
                "错误文本不能证明拒绝原因；命令可能已产生部分效果，请先检查实际状态再决定重试。")
        return result


def installer(executable, workspace, on_change=lambda: None, get_policy=None):
    def install(scope, ctx):
        provider = LocalPowerShell(executable, workspace, on_change, ctx.sandbox, get_policy)
        provider.execute = scope.guard(provider.execute)
        scope.register_cleanup(ctx.shell.register_provider(provider))
    return install
