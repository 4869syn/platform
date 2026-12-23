"""AI 应用模块视图：页面 + JSON API（对话 / 技能 / 定时任务）。

全部要求超级管理员权限（复用 core.views.superuser_required）。
"""
import json
import logging
import os

from django.conf import settings
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import ai_services
from .ai_services import AIConfigError
from .models import ScheduledTask, Skill
from .views import superuser_required

logger = logging.getLogger(__name__)


def _body(request):
    """解析请求体 JSON，失败返回 None"""
    try:
        return json.loads(request.body or b'{}')
    except (ValueError, TypeError):
        return None


def _err(msg, status=400):
    return JsonResponse({'ok': False, 'error': msg}, status=status)


@superuser_required
def ai_home(request):
    """AI 应用主页：对话 / 技能中心 / 定时任务 三个模块"""
    skills = Skill.objects.filter(is_active=True)
    tasks = ScheduledTask.objects.all()
    # json_script 需要可序列化数据
    skills_data = [{
        'id': s.id,
        'name': s.name,
        'description': s.description,
        'icon': s.icon,
        'prompt_template': s.prompt_template,
        'prompt_type': s.prompt_type,
        'source': s.source,
        'is_zip': s.is_zip_skill,
    } for s in skills]
    return render(request, 'ai.html', {
        'active_page': 'ai',
        'skills': skills,
        'skills_data': skills_data,
        'tasks': tasks,
        'ai_model': settings.AI_MODEL,
        'ai_configured': bool(settings.AI_API_KEY),
    })


@superuser_required
def ai_skills_api(request):
    """技能包接口：GET 列表 / POST 上传 zip 技能包（multipart）。

    POST 表单字段：file（zip 必填）、name（名称）、description（简介）。
    解压到 media/skill/ 下，成功返回新建技能信息，供前端刷新卡片。
    """
    if request.method == 'GET':
        skills = [{
            'id': s.id,
            'name': s.name,
            'description': s.description,
            'icon': s.icon,
            'source': s.source,
            'is_zip': s.is_zip_skill,
            'prompt_type': s.prompt_type,
            'is_active': s.is_active,
        } for s in Skill.objects.all()]
        return JsonResponse({'ok': True, 'skills': skills})

    if request.method != 'POST':
        return _err('仅支持 GET / POST', 405)

    upload = request.FILES.get('file')
    name = (request.POST.get('name') or '').strip()
    description = (request.POST.get('description') or '').strip()

    if not upload:
        return _err('请选择要上传的 zip 压缩包')
    if not name:
        return _err('技能名称不能为空')
    if len(name) > 100:
        return _err('技能名称不能超过 100 字')
    if len(description) > 300:
        return _err('技能简介不能超过 300 字')
    if not upload.name.lower().endswith('.zip'):
        return _err('仅支持 .zip 格式的压缩包')
    if upload.size > settings.DATA_UPLOAD_MAX_MEMORY_SIZE:
        return _err(f'压缩包超过 {settings.DATA_UPLOAD_MAX_MEMORY_SIZE // 1024 // 1024}MB 上限')

    # 校验 MIME/后缀之外再做一次内容检查（zipfile 魔数 PK）
    try:
        install_dir, meta = ai_services.install_skill_package(upload, display_name=name)
    except ai_services.SkillPackageError as e:
        return _err(str(e))

    try:
        skill = Skill.objects.create(
            name=name,
            description=description or meta.get('description', '')[:300],
            icon='🧩',
            source='zip',
            install_dir=install_dir,
            prompt_template=meta.get('prompt_template', '')[:20000],
            prompt_type='system',  # zip 技能以系统提示词方式在对话中持续生效
            sort_order=50,
        )
        # 关联原始 zip 包（路径已由服务层暂存到 packages/ 下）
        saved = meta.get('saved_zip_path')
        if saved:
            from django.core.files import File
            skill.package.save(os.path.basename(saved), File(open(saved, 'rb')), save=False)
            skill.save(update_fields=['package', 'updated_at'])
    except Exception:
        # 建库失败时清理解压文件，避免留孤儿目录
        ai_services.remove_skill_files(install_dir)
        raise

    return JsonResponse({'ok': True, 'skill': {
        'id': skill.id,
        'name': skill.name,
        'description': skill.description,
        'icon': skill.icon,
        'source': skill.source,
        'is_zip': skill.is_zip_skill,
    }}, status=201)


@superuser_required
def ai_skill_detail(request, pk):
    """zip 技能：GET 详情（含技能文件列表）/ DELETE 删除（含解压文件）。"""
    skill = get_object_or_404(Skill, pk=pk)

    if request.method == 'GET':
        files = list(skill.read_skill_files().keys())
        return JsonResponse({'ok': True, 'skill': {
            'id': skill.id,
            'name': skill.name,
            'description': skill.description,
            'icon': skill.icon,
            'source': skill.source,
            'is_zip': skill.is_zip_skill,
            'install_dir': skill.install_dir,
            'is_active': skill.is_active,
            'files': files,
        }})

    if request.method == 'DELETE':
        if not skill.is_zip_skill:
            return _err('提示词技能请到管理后台删除', 400)
        ai_services.remove_skill_files(skill.install_dir)
        skill.package.delete(save=False)
        skill.delete()
        return JsonResponse({'ok': True})

    return _err('仅支持 GET / DELETE', 405)


@superuser_required
def ai_chat_api(request):
    """对话接口：POST {messages: [...], skill_id?} -> {ok, reply}

    skill_id 为当前激活的技能（技能中心卡片「在对话中使用」或技能选择器）：
    zip 技能会读取其技能文件作为系统提示词注入，让模型获得该技能的能力；
    提示词技能沿用前端注入的 system 消息，这里仅做兜底。
    """
    if request.method != 'POST':
        return _err('仅支持 POST 请求', 405)
    body = _body(request)
    if not isinstance(body, dict):
        return _err('请求体 JSON 格式错误')
    messages = body.get('messages')
    if not isinstance(messages, list) or not messages:
        return _err('messages 不能为空')

    cleaned = []
    for m in messages[-settings.AI_MAX_HISTORY_MESSAGES:]:
        if not isinstance(m, dict):
            continue
        role = m.get('role')
        content = m.get('content')
        if role not in ('system', 'user', 'assistant') or not isinstance(content, str) or not content.strip():
            continue
        cleaned.append({'role': role, 'content': content.strip()[:8000]})

    # 激活技能：zip 技能注入技能文件内容作为系统提示词
    skill_id = body.get('skill_id')
    if skill_id:
        skill = Skill.objects.filter(pk=skill_id, is_active=True).first()
        if skill and skill.is_zip_skill:
            context = skill.get_capability_context()
            if context:
                cleaned.insert(0, {'role': 'system', 'content': context[:16000]})
    if not cleaned:
        return _err('没有有效的对话消息')

    try:
        reply = ai_services.chat_completion(cleaned)
    except AIConfigError as e:
        return _err(str(e), 503)
    except Exception as e:
        # openai SDK 的 API/超时/认证错误等
        logger.exception('AI 对话调用失败')
        return _err(f'AI 服务调用失败：{e}。请检查 AI_API_KEY / AI_API_BASE / AI_MODEL 配置。', 502)
    return JsonResponse({'ok': True, 'reply': reply})


def _task_dict(task):
    def _fmt(dt):
        return timezone.localtime(dt).strftime('%Y-%m-%d %H:%M') if dt else None

    if task.schedule_type == 'interval':
        schedule_text = f'每 {task.interval_minutes or 60} 分钟'
    else:
        schedule_text = f'每日 {task.daily_time.strftime("%H:%M")}' if task.daily_time else '每日（未设时间）'

    return {
        'id': task.id,
        'name': task.name,
        'prompt': task.prompt,
        'schedule_type': task.schedule_type,
        'interval_minutes': task.interval_minutes,
        'daily_time': task.daily_time.strftime('%H:%M') if task.daily_time else None,
        'is_active': task.is_active,
        'last_run': _fmt(task.last_run),
        'next_run': _fmt(task.next_run),
        'schedule_text': schedule_text,
    }


def _validate_task_fields(data, existing=None):
    """校验并返回 (fields_dict, error_msg)。fields_dict 为 None 表示校验失败。"""
    name = (data.get('name') or '').strip()
    prompt = (data.get('prompt') or '').strip()
    if not name:
        return None, '任务名称不能为空'
    if not prompt:
        return None, '任务内容不能为空'

    schedule_type = data.get('schedule_type') or 'interval'
    if schedule_type not in ('interval', 'daily'):
        return None, '调度方式不合法'

    fields = {'name': name, 'prompt': prompt, 'schedule_type': schedule_type}

    if schedule_type == 'interval':
        try:
            interval = int(data.get('interval_minutes') or 60)
        except (TypeError, ValueError):
            return None, '间隔分钟数必须是整数'
        if interval < 1 or interval > 10080:
            return None, '间隔分钟数需在 1 ~ 10080 之间'
        fields['interval_minutes'] = interval
        fields['daily_time'] = None
    else:
        daily_time = (data.get('daily_time') or '').strip()
        if not daily_time:
            return None, '请填写每日执行时间'
        try:
            hour, minute = daily_time.split(':')
            h, m = int(hour), int(minute)
            if not (0 <= h <= 23 and 0 <= m <= 59):
                raise ValueError
        except ValueError:
            return None, '每日执行时间格式应为 HH:MM'
        from datetime import time as dtime
        fields['daily_time'] = dtime(h, m)
        fields['interval_minutes'] = None

    if 'is_active' in data:
        fields['is_active'] = bool(data.get('is_active'))
    return fields, None


@superuser_required
def ai_tasks_api(request):
    """定时任务列表：GET 列表 / POST 新建"""
    if request.method == 'GET':
        tasks = [_task_dict(t) for t in ScheduledTask.objects.all()]
        return JsonResponse({'ok': True, 'tasks': tasks})

    if request.method != 'POST':
        return _err('仅支持 GET / POST', 405)
    body = _body(request)
    if not isinstance(body, dict):
        return _err('请求体 JSON 格式错误')
    fields, err = _validate_task_fields(body)
    if err:
        return _err(err)

    task = ScheduledTask(**fields)
    task.next_run = task.compute_next_run()
    task.save()
    return JsonResponse({'ok': True, 'task': _task_dict(task)}, status=201)


@superuser_required
def ai_task_detail(request, pk):
    """单个任务：GET 详情+运行记录 / PUT 更新 / DELETE 删除"""
    task = get_object_or_404(ScheduledTask, pk=pk)

    if request.method == 'GET':
        runs = [{
            'id': r.id,
            'status': r.status,
            'status_text': r.get_status_display(),
            'output': r.output,
            'error_message': r.error_message,
            'created_at': timezone.localtime(r.created_at).strftime('%Y-%m-%d %H:%M:%S'),
        } for r in task.runs.all()[:20]]
        return JsonResponse({'ok': True, 'task': _task_dict(task), 'runs': runs})

    if request.method == 'PUT':
        body = _body(request)
        if not isinstance(body, dict):
            return _err('请求体 JSON 格式错误')
        fields, err = _validate_task_fields(body, existing=task)
        if err:
            return _err(err)
        schedule_changed = (
            task.schedule_type != fields['schedule_type']
            or task.interval_minutes != fields.get('interval_minutes')
            or task.daily_time != fields.get('daily_time')
        )
        for k, v in fields.items():
            setattr(task, k, v)
        if schedule_changed or not task.is_active:
            task.next_run = task.compute_next_run()
        task.save()
        return JsonResponse({'ok': True, 'task': _task_dict(task)})

    if request.method == 'DELETE':
        task.delete()  # 级联删除运行记录
        return JsonResponse({'ok': True})

    return _err('仅支持 GET / PUT / DELETE', 405)


@superuser_required
@require_POST
def ai_task_run(request, pk):
    """立即执行任务（同步调用大模型，最长约 AI_TIMEOUT 秒）"""
    task = get_object_or_404(ScheduledTask, pk=pk)
    ai_services.execute_task(task)
    run = task.runs.first()
    return JsonResponse({
        'ok': True,
        'task': _task_dict(task),
        'run': {
            'id': run.id,
            'status': run.status,
            'status_text': run.get_status_display(),
            'output': run.output,
            'error_message': run.error_message,
            'created_at': timezone.localtime(run.created_at).strftime('%Y-%m-%d %H:%M:%S'),
        } if run else None,
    })