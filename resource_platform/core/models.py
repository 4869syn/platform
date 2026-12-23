import os
from pathlib import Path

from django.conf import settings
from django.db import models
from django.utils import timezone
from datetime import datetime, timedelta


class Banner(models.Model):
    title = models.CharField('标题', max_length=100)
    image = models.ImageField('图片', upload_to='banners/')
    link = models.URLField('链接', blank=True)
    sort_order = models.IntegerField('排序', default=0)
    is_active = models.BooleanField('是否启用', default=True)
    created_at = models.DateTimeField('创建时间', auto_now_add=True)

    class Meta:
        verbose_name = '轮播图'
        verbose_name_plural = '轮播图'
        ordering = ['sort_order', '-created_at']

    def __str__(self):
        return self.title


class KnowledgeDoc(models.Model):
    DOC_TYPE_CHOICES = [('docx', 'Word文档'), ('pdf', 'PDF文档')]
    title = models.CharField('文档名称', max_length=200)
    doc_type = models.CharField('文档类型', max_length=10, choices=DOC_TYPE_CHOICES, default='pdf')
    file = models.FileField('文件', upload_to='knowledge/')
    summary = models.TextField('简介摘要', blank=True)
    category = models.CharField('分类', max_length=50, blank=True)
    views = models.IntegerField('浏览量', default=0)
    is_shared = models.BooleanField('是否分享', default=False, help_text='勾选后游客用户可预览')
    uploaded_at = models.DateTimeField('上传时间', auto_now_add=True)

    class Meta:
        verbose_name = '知识文档'
        verbose_name_plural = '知识文档'
        ordering = ['-uploaded_at']

    def __str__(self):
        return self.title


class Script(models.Model):
    name = models.CharField('脚本名称', max_length=100)
    scene = models.CharField('适用场景', max_length=200)
    version = models.CharField('版本号', max_length=20, default='1.0.0')
    file = models.FileField('脚本文件', upload_to='scripts/')
    tutorial = models.TextField('使用教程', blank=True)
    downloads = models.IntegerField('下载次数', default=0)
    is_shared = models.BooleanField('是否分享', default=False, help_text='勾选后游客用户可预览')
    updated_at = models.DateTimeField('更新时间', auto_now=True)

    class Meta:
        verbose_name = '脚本'
        verbose_name_plural = '脚本'
        ordering = ['-updated_at']

    def __str__(self):
        return self.name


class Note(models.Model):
    TAG_CHOICES = [('tech', '技术'), ('office', '办公'), ('tool', '工具'), ('life', '生活'), ('other', '其他')]
    title = models.CharField('标题', max_length=200)
    tag = models.CharField('分类标签', max_length=20, choices=TAG_CHOICES, default='tech')
    content = models.TextField('内容')
    intro = models.TextField('简短导读', blank=True)
    author = models.CharField('作者', max_length=50, default='管理员')
    file = models.FileField('文档文件', upload_to='note/', blank=True)
    is_shared = models.BooleanField('是否分享', default=False, help_text='勾选后游客用户可预览')
    published_at = models.DateTimeField('发布时间', auto_now_add=True)

    class Meta:
        verbose_name = '笔记'
        verbose_name_plural = '笔记'
        ordering = ['-published_at']

    def __str__(self):
        return self.title


class Tool(models.Model):
    CATEGORY_CHOICES = [
        ('search', '搜索工具'), ('ai', 'AI工具'), ('dev', '开发工具'),
        ('design', '设计工具'), ('ops', '运维工具'), ('convert', '在线转换'), ('other', '其他'),
    ]
    name = models.CharField('工具名称', max_length=100)
    url = models.URLField('官网地址')
    description = models.CharField('简介', max_length=300, blank=True)
    category = models.CharField('分类', max_length=20, choices=CATEGORY_CHOICES, default='other')
    is_hot = models.BooleanField('是否热门', default=False)
    is_new = models.BooleanField('是否新增', default=False)
    created_at = models.DateTimeField('创建时间', auto_now_add=True)

    class Meta:
        verbose_name = '工具'
        verbose_name_plural = '工具'
        ordering = ['-is_hot', '-created_at']

    def __str__(self):
        return self.name


class Announcement(models.Model):
    TYPE_CHOICES = [('new', '资源上新'), ('script', '脚本更新'), ('note', '优质笔记'), ('tool', '工具更新')]
    title = models.CharField('标题', max_length=200)
    content = models.TextField('内容')
    ann_type = models.CharField('类型', max_length=20, choices=TYPE_CHOICES, default='new')
    created_at = models.DateTimeField('发布时间', auto_now_add=True)

    class Meta:
        verbose_name = '通知'
        verbose_name_plural = '通知'
        ordering = ['-created_at']

    def __str__(self):
        return self.title


class Skill(models.Model):
    """AI 技能：预置提示词模板，在 AI 对话中一键调用。

    source='prompt' 为管理后台手工维护的提示词技能；
    source='zip' 为技能中心上传的 zip 包技能（解压到 media/skill/<目录>）。
    """
    PROMPT_TYPE_CHOICES = [('system', '系统提示词'), ('user', '预填用户消息')]
    SOURCE_CHOICES = [('prompt', '提示词模板'), ('zip', 'Zip技能包')]
    name = models.CharField('技能名称', max_length=100)
    description = models.CharField('技能描述', max_length=300, blank=True)
    icon = models.CharField('图标', max_length=10, default='🤖', help_text='单个 emoji')
    source = models.CharField('技能来源', max_length=10, choices=SOURCE_CHOICES, default='prompt')
    package = models.FileField('技能Zip包', upload_to='skill/packages/', blank=True,
                               help_text='上传的原始 zip 压缩包')
    install_dir = models.CharField('解压目录', max_length=60, blank=True,
                                   help_text='media/skill/ 下的目录名')
    prompt_template = models.TextField('提示词模板', blank=True)
    prompt_type = models.CharField('注入方式', max_length=10, choices=PROMPT_TYPE_CHOICES, default='user',
                                   help_text='系统提示词作为对话人设持续生效；预填用户消息仅填入输入框')
    sort_order = models.IntegerField('排序', default=0)
    is_active = models.BooleanField('是否启用', default=True)
    created_at = models.DateTimeField('创建时间', auto_now_add=True)
    updated_at = models.DateTimeField('更新时间', auto_now=True)

    class Meta:
        verbose_name = 'AI技能'
        verbose_name_plural = 'AI技能'
        ordering = ['sort_order', '-created_at']

    def __str__(self):
        return self.name

    @property
    def is_zip_skill(self):
        return self.source == 'zip' and bool(self.install_dir)

    @property
    def skill_dir(self):
        """media/skill/ 下的解压目录绝对路径（未安装返回空）"""
        if not self.install_dir:
            return ''
        return str(Path(settings.MEDIA_ROOT) / 'skill' / self.install_dir)

    def read_skill_files(self):
        """读取解压目录内的技能定义文件。

        返回 {相对路径: 文本内容}，优先 SKILL.md（Claude Agent Skills 规范），
        兼容 skills/*.md、references/*.md、*.txt。文件数与总大小均有限制，
        防止把整个目录塞进大模型上下文。
        """
        base = self.skill_dir
        if not base or not os.path.isdir(base):
            return {}
        preferred = []   # 高优先级：SKILL.md 定义
        secondary = []   # 次优先级：附属参考文件
        result = {}
        total = 0
        for root, _dirs, files in os.walk(base):
            for fn in sorted(files):
                ext = os.path.splitext(fn)[1].lower()
                if ext not in ('.md', '.txt'):
                    continue
                rel = os.path.relpath(os.path.join(root, fn), base).replace('\\', '/')
                if rel.upper() == 'SKILL.MD' or rel.startswith('skills/'):
                    preferred.append((rel, os.path.join(root, fn)))
                elif ext in ('.md', '.txt'):
                    secondary.append((rel, os.path.join(root, fn)))
        for rel, path in preferred + secondary:
            if len(result) >= 12 or total >= 60_000:
                break
            try:
                with open(path, 'r', encoding='utf-8', errors='replace') as f:
                    content = f.read()
            except OSError:
                continue
            content = content.strip()
            if not content:
                continue
            result[rel] = content
            total += len(content)
        return result

    def get_capability_context(self):
        """生成注入对话的能力说明文本；无技能文件时回退到提示词模板。"""
        files = self.read_skill_files()
        if not files:
            return self.prompt_template or ''
        lines = [f'# 已启用技能：{self.name}']
        if self.description:
            lines.append(self.description)
        lines.append('以下是该技能包内附带的说明文件，请严格遵循其中的指引完成用户的请求：')
        for rel, content in files.items():
            lines.append(f'\n## 文件：{rel}\n{content}')
        return '\n'.join(lines)


class ScheduledTask(models.Model):
    """AI 定时任务：到期后把 prompt 发给大模型，结果存入 TaskRun"""
    SCHEDULE_TYPE_CHOICES = [('interval', '间隔执行'), ('daily', '每日定时')]
    name = models.CharField('任务名称', max_length=100)
    prompt = models.TextField('任务内容（发送给AI的提示词）')
    schedule_type = models.CharField('调度方式', max_length=10, choices=SCHEDULE_TYPE_CHOICES, default='interval')
    interval_minutes = models.PositiveIntegerField('间隔分钟数', null=True, blank=True, help_text='间隔执行时使用')
    daily_time = models.TimeField('每日执行时间', null=True, blank=True, help_text='每日定时时使用')
    is_active = models.BooleanField('是否启用', default=True)
    last_run = models.DateTimeField('上次执行时间', null=True, blank=True)
    next_run = models.DateTimeField('下次执行时间', null=True, blank=True)
    created_at = models.DateTimeField('创建时间', auto_now_add=True)
    updated_at = models.DateTimeField('更新时间', auto_now=True)

    class Meta:
        verbose_name = 'AI定时任务'
        verbose_name_plural = 'AI定时任务'
        ordering = ['-created_at']

    def __str__(self):
        return self.name

    def compute_next_run(self, after=None):
        """计算下次执行时间（本地时区语义）"""
        base = after or timezone.now()
        if self.schedule_type == 'daily' and self.daily_time:
            local_base = timezone.localtime(base)
            candidate = timezone.make_aware(
                datetime.combine(local_base.date(), self.daily_time),
                timezone.get_current_timezone(),
            )
            if candidate <= base:
                candidate += timedelta(days=1)
            return candidate
        if self.schedule_type == 'interval':
            return base + timedelta(minutes=self.interval_minutes or 60)
        # 兜底：每日但没设时间，明天同一时刻
        return base + timedelta(days=1)


class TaskRun(models.Model):
    """定时任务的单次执行记录"""
    STATUS_CHOICES = [('running', '执行中'), ('success', '成功'), ('failed', '失败')]
    task = models.ForeignKey(ScheduledTask, on_delete=models.CASCADE, related_name='runs', verbose_name='所属任务')
    status = models.CharField('执行状态', max_length=10, choices=STATUS_CHOICES, default='running')
    output = models.TextField('执行结果', blank=True)
    error_message = models.TextField('错误信息', blank=True)
    created_at = models.DateTimeField('执行时间', auto_now_add=True)

    class Meta:
        verbose_name = '任务执行记录'
        verbose_name_plural = '任务执行记录'
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.task.name} - {self.get_status_display()}'
