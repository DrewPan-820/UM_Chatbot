"""
管理命令：清理过期的长期记忆。

根据 MEMORY_STALE_DAYS 和 MEMORY_STALE_MIN_ACCESS 配置删除低频过期记忆。
"""

from django.conf import settings
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "清理过期低频长期记忆"

    def add_arguments(self, parser):
        parser.add_argument(
            "--days",
            type=int,
            default=None,
            help="覆盖 MEMORY_STALE_DAYS 配置值",
        )
        parser.add_argument(
            "--min-access",
            type=int,
            default=None,
            help="覆盖 MEMORY_STALE_MIN_ACCESS 配置值",
        )

    def handle(self, *args, **options):
        from agent.memory_store import get_memory_store

        days = options["days"] or getattr(settings, "MEMORY_STALE_DAYS", 90)
        min_access = options["min_access"] or getattr(settings, "MEMORY_STALE_MIN_ACCESS", 3)

        self.stdout.write(f"清理参数: 过期天数={days}, 最低访问次数={min_access}")

        store = get_memory_store()
        deleted = store.delete_stale(days, min_access)

        self.stdout.write(self.style.SUCCESS(f"已清理 {deleted} 条过期记忆"))
