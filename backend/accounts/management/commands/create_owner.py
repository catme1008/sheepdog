"""Create the single owner account. Registration via API is disabled."""

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "创建 SheepDog 唯一登录账号（不开放注册）。"

    def add_arguments(self, parser):
        parser.add_argument("--username", required=True)
        parser.add_argument("--password", required=True)

    def handle(self, *args, **options):
        User = get_user_model()
        username = options["username"].strip()
        password = options["password"]
        if not username or not password:
            raise CommandError("用户名和密码不能为空。")

        if User.objects.filter(username=username).exists():
            user = User.objects.get(username=username)
            user.set_password(password)
            user.is_staff = True
            user.is_superuser = True
            user.is_active = True
            user.save()
            self.stdout.write(self.style.WARNING(f"已更新账号密码: {username}"))
            return

        # Prefer a single owner account; warn if others already exist.
        if User.objects.exists():
            self.stdout.write(
                self.style.WARNING("检测到已有其他用户；仍将创建指定账号。")
            )

        User.objects.create_superuser(username=username, password=password, email="")
        self.stdout.write(self.style.SUCCESS(f"已创建账号: {username}"))
