"""Search workspace text files."""

import json

from secureagent.tools.spec import spec

MAX_MATCHES = 50

TOOL = spec("search_files", "在本地目录内按文字搜索 UTF-8 文件。",
              {"path": {"type": "string", "description": "绝对路径或相对于工作区的目录。"}, "query": {"type": "string", "minLength": 1, "maxLength": 200}},
              ["path", "query"])


def search_files(search, path: str, query: str, spill_store=None) -> dict:
    scan = search.search(path, query)
    if "error" in scan:
        return scan
    matches = scan["matches"]
    result = {**scan, "matches": matches[:MAX_MATCHES],
              "truncated": scan["truncated"] or len(matches) > MAX_MATCHES}
    if len(matches) > MAX_MATCHES and spill_store is not None:
        full = {**scan,
                "note": "每条匹配文本最多 500 字符；只包含本次扫描并保留的匹配。"}
        try:
            result["spill_id"] = spill_store.save(json.dumps(full, ensure_ascii=False))
            result["read_hint"] = "使用 read_spill 分页读取本次扫描保留的全部匹配。"
        except (OSError, ValueError, UnicodeError):
            result["spill_error"] = "完整扫描结果无法保存；请缩小搜索范围。"
    return result


def install(scope, ctx):
    # 注册工具定义和执行函数。
    scope.register(TOOL, lambda args: search_files(
        ctx.fileSearch, args["path"], args["query"], ctx.spillStore))
    # 注册工具使用指引，并在插件卸载时撤销。
    scope.register_cleanup(ctx.systemPrompt.section(
        "tool:search_files",
        '需要在本地文件中查找文字时使用 search_files；根据工具结果如实说明搜索范围和截断情况。',
        order=100, required_tool="search_files"))
