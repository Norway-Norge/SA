"""Enumerate matching workspace files."""

import json

from secureagent.capabilities.filesystem.file_search_service import validate_glob_pattern
from secureagent.tools.spec import spec

GLOB_RESULT_LIMIT = 100

TOOL = spec("glob", "列出本地目录内匹配相对 glob 的普通文件绝对路径，按修改时间从新到旧；最多直接显示 100 项，更多匹配可用 read_spill 查看。扫描可能不完整。",
            {"pattern": {"type": "string", "description": "相对 glob，例如 **/*、*.py；不支持花括号。"},
             "path": {"type": "string", "description": "绝对路径或相对于工作区的起始目录，默认 ."}}, ["pattern"])


def glob_files(search, pattern: str, path: str = ".", spill_store=None) -> dict:
    try:
        validate_glob_pattern(pattern)
    except ValueError as exc:
        return {"error": str(exc)}
    scan = search.glob(pattern, path)
    if "error" in scan:
        return scan
    files = scan["files"]
    result = {**scan, "files": files[:GLOB_RESULT_LIMIT], "result_limit": GLOB_RESULT_LIMIT,
              "truncated": scan["truncated"] or len(files) > GLOB_RESULT_LIMIT}
    if len(files) > GLOB_RESULT_LIMIT and spill_store is not None:
        full = {**scan, "result_limit": GLOB_RESULT_LIMIT,
                "note": "结果只覆盖本次实际扫描；扫描中断或达到上限时仍不完整。"}
        try:
            result["spill_id"] = spill_store.save(json.dumps(full, ensure_ascii=False))
            result["read_hint"] = "使用 read_spill 分页读取本次扫描的全部匹配结果。"
        except (OSError, ValueError, UnicodeError):
            result["spill_error"] = "完整扫描结果无法保存；请缩小搜索范围。"
    return result


def install(scope, ctx):
    # 注册工具定义和执行函数。
    scope.register(TOOL, lambda args: glob_files(
        ctx.fileSearch, args["pattern"], args.get("path", "."), ctx.spillStore))
    # 注册工具使用指引，并在插件卸载时撤销。
    scope.register_cleanup(ctx.systemPrompt.section(
        "tool:glob",
        '用户要求查看目录结构时，可用 glob 枚举文件并按路径组织；glob 不返回目录或空目录且会排除部分路径，结果截断时如实说明，不要声称完整列出。',
        order=100, required_tool="glob"))
