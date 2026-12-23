"""AI 服务层：大模型调用、定时任务执行与后台调度线程、技能包解压。

供 core/ai_views.py 与 core/apps.py 使用；本模块不依赖任何视图代码。
"""
import logging
import os
import re
import shutil
import threading
import time
import zipfile

from django.conf import settings
from django.db import close_old_connections
from django.utils import timezone

logger = logging.getLogger(__name__)

# 单个技能包限制：解压后总大小 50MB、文件数 500、单文件 10MB
SKILL_MAX_TOTAL_SIZE = 50 * 1024 * 1024
SKILL_MAX_FILE_COUNT = 500
SKILL_MAX_SINGLE_SIZE = 10 * 1024 * 1024


class AIConfigError(Exception):
    """AI 配置缺失（如未设置 API Key）"""


class SkillPackageError(Exception):
    """技能 zip 包非法（格式错误 / 路径穿越 / 超限）"""


def _client():
    """懒创建 OpenAI 兼容客户端；未配置密钥时抛 AIConfigError"""
    if not settings.AI_API_KEY:
        raise AIConfigError('未配置 AI_API_KEY，请在环境变量中设置后重启服务。')
    from openai import OpenAI
    return OpenAI(
        api_key=settings.AI_API_KEY,
        base_url=settings.AI_API_BASE,
        timeout=settings.AI_TIMEOUT,
        max_retries=1,
    )


def chat_completion(messages):
    """调用大模型对话接口，返回回复文本。

    messages: [{'role': 'system'|'user'|'assistant', 'content': str}, ...]
    """
    resp = _client().chat.completions.create(
        model=settings.AI_MODEL,
        messages=messages,
        ###阿里百炼修改
        extra_body={"enable_thinking": True},
        stream=True
    )
    ###阿里百炼修改
    reasoning_parts = []
    answer_parts = []
    is_answering = False  # 是否进入回复阶段
    logger.info("\n" + "=" * 20 + "思考过程" + "=" * 20)
    for chunk in resp:
        if not chunk.choices:
            continue
        delta = chunk.choices[0].delta

        reasoning = getattr(delta, "reasoning_content", None)
        if reasoning:
            reasoning_parts.append(reasoning)
            logger.info(reasoning, end="", flush=True)

        if delta.content:
            if not is_answering:
                logger.info("\n" + "=" * 20 + "完整回复" + "=" * 20)
                #print("\n" + "=" * 20 + "完整回复" + "=" * 20)
                is_answering = True
            answer_parts.append(delta.content)
            logger.info(delta.content, end="", flush=True)
    #print("回复返回test:",answer_parts)  # 收尾换行
    #print()  # 收尾换行
    return "".join(answer_parts).strip()


def execute_task(task):
    """执行单个定时任务：调用大模型并把结果写入 TaskRun。不抛异常。"""
    from .models import TaskRun
    run = TaskRun.objects.create(task=task, status='running')
    try:
        output = chat_completion([{'role': 'user', 'content': task.prompt}])
        run.output = output
        run.status = 'success'
    except Exception as e:
        logger.exception('定时任务执行失败: %s', task.name)
        run.status = 'failed'
        run.error_message = str(e)[:2000]
    run.save()

    now = timezone.now()
    task.last_run = now
    task.next_run = task.compute_next_run(now)
    task.save(update_fields=['last_run', 'next_run', 'updated_at'])


def run_due_tasks():
    """拾取所有到期的启用任务并执行。

    先把 next_run 推进到未来再执行，避免大模型调用期间被重复拾取，
    也避免长期逾期任务在恢复后瞬间全部触发。
    """
    from django.db.models import Q
    from .models import ScheduledTask

    now = timezone.now()
    due = ScheduledTask.objects.filter(is_active=True).filter(
        Q(next_run__lte=now) | Q(next_run__isnull=True)
    )
    for task in due:
        base = max(now, task.next_run) if task.next_run else now
        task.next_run = task.compute_next_run(base)
        task.save(update_fields=['next_run', 'updated_at'])
        execute_task(task)


def _scheduler_loop():
    while True:
        close_old_connections()
        try:
            if settings.AI_SCHEDULER_ENABLED:
                run_due_tasks()
        except Exception:
            logger.exception('AI 调度线程本轮执行出错')
        time.sleep(settings.AI_SCHEDULER_POLL_SECONDS)


_started = False


def start_scheduler():
    """启动后台调度线程（daemon，进程退出自动结束）。重复调用无效果。"""
    global _started
    if _started or not settings.AI_SCHEDULER_ENABLED:
        return
    _started = True
    thread = threading.Thread(target=_scheduler_loop, name='ai-scheduler', daemon=True)
    thread.start()
    logger.info('AI 调度线程已启动，轮询间隔 %s 秒', settings.AI_SCHEDULER_POLL_SECONDS)


# ==================== 技能包处理 ====================

def _safe_member_name(name):
    """规范化 zip 内成员路径；返回 None 表示不安全（拒绝解压）。"""
    name = name.replace('\\', '/').lstrip('/')
    parts = [p for p in name.split('/') if p not in ('', '.')]
    if not parts or any('..' in p for p in parts):
        return None
    return '/'.join(parts)


def _parse_front_matter(md_text):
    """解析 SKILL.md 头部的 YAML front matter（name / description），失败返回 {}"""
    m = re.match(r'^﻿?---\s*\n(.*?)\n---\s*\n', md_text, re.S)
    if not m:
        return {}
    data = {}
    for line in m.group(1).splitlines():
        if ':' not in line:
            continue
        key, _, val = line.partition(':')
        key = key.strip().lower()
        val = val.strip().strip('"').strip("'")
        if key in ('name', 'description') and val:
            data[key] = val
    return data


def install_skill_package(uploaded_file, display_name=''):
    """把上传的技能 zip 解压到 media/skill/<install_dir>。

    返回 (install_dir, meta)：
      install_dir: media/skill/ 下的目录名；
      meta: {'name': 从 SKILL.md 解析的名称或显示名, 'description': ..., 'prompt_template': 定义全文}
    非法包抛 SkillPackageError。
    """
    skill_root = os.path.join(settings.MEDIA_ROOT, 'skill')
    packages_dir = os.path.join(skill_root, 'packages')
    os.makedirs(packages_dir, exist_ok=True)

    # 目录名：时间戳保证唯一
    install_dir = timezone.localtime(timezone.now()).strftime('%Y%m%d_%H%M%S_') + str(
        timezone.now().microsecond // 1000).zfill(3)

    # 先暂存原始 zip（保留上传原件，便于重新安装/审计）
    saved_path = None
    if uploaded_file:
        suffix = os.path.splitext(uploaded_file.name)[1].lower() or '.zip'
        if suffix not in ('.zip',):
            raise SkillPackageError('仅支持 .zip 格式的压缩包')
        saved_path = os.path.join(packages_dir, install_dir + suffix)
        with open(saved_path, 'wb') as out:
            for chunk in uploaded_file.chunks():
                out.write(chunk)

    extract_dir = os.path.join(skill_root, install_dir)
    os.makedirs(extract_dir, exist_ok=False)

    total_size = 0
    file_count = 0
    skill_md_content = ''
    meta = {'name': display_name.strip(), 'description': '', 'prompt_template': ''}

    try:
        try:
            zf = zipfile.ZipFile(saved_path or uploaded_file)
        except (zipfile.BadZipFile, FileNotFoundError) as e:
            raise SkillPackageError(f'无法读取压缩包：{e}')
        with zf:
            infos = [i for i in zf.infolist() if not i.is_dir()]
            if len(infos) > SKILL_MAX_FILE_COUNT:
                raise SkillPackageError(f'压缩包文件数超过上限（{SKILL_MAX_FILE_COUNT} 个）')
            for info in infos:
                rel = _safe_member_name(info.filename)
                if rel is None:
                    raise SkillPackageError(f'压缩包包含不安全路径：{info.filename}')
                if info.file_size > SKILL_MAX_SINGLE_SIZE:
                    raise SkillPackageError(f'单文件超过上限（10MB）：{rel}')
                total_size += info.file_size
                if total_size > SKILL_MAX_TOTAL_SIZE:
                    raise SkillPackageError(f'解压后总大小超过上限（50MB）：{rel}')
                dest = os.path.join(extract_dir, *rel.split('/'))
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                with zf.open(info) as src, open(dest, 'wb') as dst:
                    shutil.copyfileobj(src, dst)
                if rel.lower() == 'skill.md' and info.file_size <= SKILL_MAX_SINGLE_SIZE:
                    try:
                        with open(dest, 'r', encoding='utf-8', errors='replace') as f:
                            skill_md_content = f.read()
                    except OSError:
                        pass
    except SkillPackageError:
        shutil.rmtree(extract_dir, ignore_errors=True)
        if saved_path and os.path.exists(saved_path):
            os.remove(saved_path)
        raise
    except (OSError, zipfile.Error) as e:
        shutil.rmtree(extract_dir, ignore_errors=True)
        if saved_path and os.path.exists(saved_path):
            os.remove(saved_path)
        raise SkillPackageError(f'解压失败：{e}')

    # 优先用 SKILL.md front matter 里的名称/描述，其次用用户填写的名称
    fm = _parse_front_matter(skill_md_content)
    if not meta['name']:
        meta['name'] = fm.get('name') or os.path.splitext(os.path.basename(uploaded_file.name))[0]
    meta['description'] = fm.get('description', '')
    meta['prompt_template'] = skill_md_content.strip()

    # 上传原件随模型保存（FileField 指向已暂存路径）
    from django.core.files import File
    meta['saved_zip_path'] = saved_path
    return install_dir, meta


def remove_skill_files(install_dir):
    """删除 media/skill/<install_dir> 解压目录及对应 packages 下的原始 zip。"""
    if not install_dir:
        return
    skill_root = os.path.join(settings.MEDIA_ROOT, 'skill')
    target = os.path.join(skill_root, os.path.basename(install_dir))
    # 双重保险：确保目标就在 skill 目录内
    if os.path.commonpath([os.path.abspath(target), os.path.abspath(skill_root)]) != os.path.abspath(skill_root):
        return
    shutil.rmtree(target, ignore_errors=True)
    packages_dir = os.path.join(skill_root, 'packages')
    base = os.path.basename(install_dir)
    if os.path.isdir(packages_dir):
        for fn in os.listdir(packages_dir):
            if fn.rsplit('.', 1)[0] == base:
                try:
                    os.remove(os.path.join(packages_dir, fn))
                except OSError:
                    pass