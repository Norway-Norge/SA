"""Install the basic context compaction provider in the current runtime."""

from secureagent.capabilities.compaction.basic import BasicCompactionProvider


def installer(*, threshold_ratio=0.8, headroom_tokens=0):
    def install(scope, ctx):
        provider = BasicCompactionProvider(ctx.tokenMeter, threshold_ratio=threshold_ratio, headroom_tokens=headroom_tokens)
        # 卸载时撤销 provider；守卫等待正在进行的压缩完成。
        provider.compact_if_needed = scope.guard(provider.compact_if_needed)
        provider.compact_now = scope.guard(provider.compact_now)
        scope.register_cleanup(ctx.compaction.register_provider(provider))
    return install
