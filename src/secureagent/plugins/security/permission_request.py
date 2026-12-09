"""Reusable one-call elevation requests declared by trusted tool plugins."""


def explicit(args, mode):
    return args.get("sandbox_permissions"), args.get("justification", "")


def file_write(args, mode):
    requested, justification = explicit(args, mode)
    if requested is None and not justification.strip() and mode == "read-only":
        return "workspace-write", "只读模式下修改工作区文件"
    return requested, justification
