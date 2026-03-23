"""
收拢画像中的平坦语言字段（ielts/toefl/…）到 language_tests 数组，并删除冗余键。

用法：python manage.py clean_profile_schema [--dry-run]
"""

from django.core.management.base import BaseCommand

LANG_FLAT_TO_TEST_TYPE = {
    "ielts": "IELTS",
    "toefl": "TOEFL",
    "pte": "PTE",
    "gre": "GRE",
    "gmat": "GMAT",
    "duolingo": "Duolingo",
    "muet": "MUET",
}


class Command(BaseCommand):
    help = "将画像中的平坦语言字段收拢到 language_tests 数组，清理冗余键"

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="仅预览，不实际修改")

    def handle(self, *args, **options):
        from chat_api.models import UserProfile

        dry_run = options["dry_run"]
        profiles = UserProfile.objects.all()
        total = profiles.count()
        updated = 0

        for profile in profiles:
            data = profile.profile_data
            if not data or not isinstance(data, dict):
                continue

            tests = list(data.get("language_tests") or [])
            existing_types = {
                str(t.get("test_type", "")).upper()
                for t in tests if isinstance(t, dict)
            }

            changed = False
            for flat_key, test_type in LANG_FLAT_TO_TEST_TYPE.items():
                if flat_key not in data:
                    continue
                score = data[flat_key]
                if score is not None and test_type.upper() not in existing_types:
                    tests.append({"test_type": test_type, "score": score})
                    self.stdout.write(
                        f"  user_id={profile.user_id}: {flat_key}={score} → language_tests[{test_type}]"
                    )
                else:
                    self.stdout.write(
                        f"  user_id={profile.user_id}: 删除冗余键 {flat_key}={score}"
                    )
                del data[flat_key]
                changed = True

            if "education_level" in data:
                del data["education_level"]
                changed = True

            if changed:
                data["language_tests"] = tests
                if not dry_run:
                    profile.profile_data = data
                    profile.save(update_fields=["profile_data", "updated_at"])
                updated += 1

        action = "将修改" if dry_run else "已修改"
        self.stdout.write(self.style.SUCCESS(f"\n{action} {updated}/{total} 个画像"))
