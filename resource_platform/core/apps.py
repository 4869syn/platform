import os
import sys
import logging

from django.apps import AppConfig


class CoreConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'core'
    verbose_name = '资源平台仓库'

    def ready(self):
        # 仅在 runserver 的实际工作进程中启动 AI 调度线程：
        # RUN_MAIN=true 表示 autoreloader 的子进程；--noreload 时只有主进程
        if 'runserver' in sys.argv and (
            os.environ.get('RUN_MAIN') == 'true' or '--noreload' in sys.argv
        ):
            try:
                from . import ai_services
                ai_services.start_scheduler()
            except Exception:
                logging.getLogger(__name__).exception('AI 调度线程启动失败')