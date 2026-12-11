"""Plugin for loading discovered local skills."""

from secureagent.capabilities.skills.skill import SKILL
from secureagent.capabilities.skills.render import render_skill_content


def install(scope, ctx):
    skills = ctx.skills
    # 注册工具定义和执行函数。
    scope.register(SKILL, lambda args: skills.load(args["name"]), render_result=render_skill_content)
    # 注册工具使用指引，并在插件卸载时撤销。
    scope.register_cleanup(ctx.get("systemPrompt").section(
        "tool:skill",
        '需要使用本地技能时调用 skill 加载正文；如果结果被保存，先读取完成任务所需的内容，不要将预览当作完整技能正文。'
        '已发现 Firecrawl 相关技能时，可根据用户要求和任务选择加载合适的搜索、页面读取或交互技能；'
        '先查看其正文，并依据实际环境确认所需工具和认证是否可用，不要假定已经安装、授权或可执行。'
        '无需固定与其他联网方式的调用顺序。',
        order=100, required_tool="skill"))
