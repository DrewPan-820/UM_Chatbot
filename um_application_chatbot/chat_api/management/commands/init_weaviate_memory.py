"""
管理命令：初始化 Weaviate UserMemory collection。

幂等操作，如果 collection 已存在则跳过。
"""

from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "初始化 Weaviate UserMemory collection（幂等）"

    def handle(self, *args, **options):
        from agent.memory_store import get_memory_store

        store = get_memory_store()
        self.stdout.write(self.style.SUCCESS(
            f"Weaviate collection '{store._collection_name}' 已就绪"
        ))
