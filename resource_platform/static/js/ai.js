/* AI 应用页面逻辑：Tab 切换、对话、技能调用、定时任务管理 */
(function () {
    'use strict';

    var app = document.getElementById('aiApp');
    if (!app) return;

    var CHAT_URL = app.getAttribute('data-chat-url');
    var TASKS_URL = app.getAttribute('data-tasks-url');
    var SKILLS_URL = app.getAttribute('data-skills-url');
    var SKILLS = [];
    try {
        SKILLS = JSON.parse(document.getElementById('skills-data').textContent);
    } catch (e) {
        SKILLS = [];
    }

    // ---------- 工具函数 ----------
    function getCookie(name) {
        var m = document.cookie.match('(^|;)\\s*' + name + '\\s*=\\s*([^;]+)');
        return m ? decodeURIComponent(m.pop()) : '';
    }

    function api(method, url, data) {
        var opts = {
            method: method,
            headers: {
                'X-CSRFToken': getCookie('csrftoken'),
                'Content-Type': 'application/json'
            },
            credentials: 'same-origin'
        };
        if (data !== undefined) opts.body = JSON.stringify(data);
        return fetch(url, opts).then(function (res) {
            return res.text().then(function (text) {
                var body = null;
                try { body = JSON.parse(text); } catch (e) { /* 非 JSON 响应 */ }
                if (!res.ok) {
                    var msg = (body && body.error) || ('请求失败（' + res.status + '）');
                    if (res.status === 403 || res.redirected) msg = '无权限或会话已过期，请刷新页面重新登录。';
                    throw new Error(msg);
                }
                return body || {};
            });
        });
    }

    function el(tag, className, text) {
        var node = document.createElement(tag);
        if (className) node.className = className;
        if (text !== undefined) node.textContent = text;
        return node;
    }

    // FormData 版上传（multipart，用于 zip 技能包）
    function uploadForm(url, formData) {
        return fetch(url, {
            method: 'POST',
            headers: { 'X-CSRFToken': getCookie('csrftoken') },
            credentials: 'same-origin',
            body: formData
        }).then(function (res) {
            return res.text().then(function (text) {
                var body = null;
                try { body = JSON.parse(text); } catch (e) { /* 非 JSON 响应 */ }
                if (!res.ok) {
                    var msg = (body && body.error) || ('请求失败（' + res.status + '）');
                    if (res.status === 403 || res.redirected) msg = '无权限或会话已过期，请刷新页面重新登录。';
                    throw new Error(msg);
                }
                return body || {};
            });
        });
    }

    function deleteJson(url) {
        return fetch(url, {
            method: 'DELETE',
            headers: { 'X-CSRFToken': getCookie('csrftoken') },
            credentials: 'same-origin'
        }).then(function (res) {
            return res.text().then(function (text) {
                var body = null;
                try { body = JSON.parse(text); } catch (e) { /* 非 JSON 响应 */ }
                if (!res.ok) {
                    var msg = (body && body.error) || ('请求失败（' + res.status + '）');
                    throw new Error(msg);
                }
                return body || {};
            });
        });
    }

    // ---------- Tab 切换 ----------
    var tabs = app.querySelectorAll('.ai-tab');
    var panels = app.querySelectorAll('.ai-panel');
    tabs.forEach(function (tab) {
        tab.addEventListener('click', function () {
            tabs.forEach(function (t) { t.classList.remove('active'); });
            panels.forEach(function (p) { p.classList.remove('active'); });
            tab.classList.add('active');
            var panel = document.getElementById('panel-' + tab.getAttribute('data-tab'));
            if (panel) panel.classList.add('active');
            if (tab.getAttribute('data-tab') === 'tasks') loadTasks();
        });
    });

    // ==========================================================
    // 对话模块
    // ==========================================================
    var messages = [];          // [{role, content}]
    var systemPrompt = '';      // 来自 system 型技能
    var activeSkill = null;     // 当前生效的技能对象
    var sending = false;

    var chatMessages = document.getElementById('chatMessages');
    var chatInput = document.getElementById('chatInput');
    var btnSend = document.getElementById('btnSend');
    var btnNewChat = document.getElementById('btnNewChat');
    var skillBadgeWrap = document.getElementById('skillBadgeWrap');
    var skillPicker = document.getElementById('skillPicker');
    var btnSkillPicker = document.getElementById('btnSkillPicker');

    var STORAGE_KEY = 'ai_chat_state';

    function saveChatState() {
        try {
            sessionStorage.setItem(STORAGE_KEY, JSON.stringify({
                messages: messages,
                systemPrompt: systemPrompt,
                skillId: activeSkill ? activeSkill.id : null
            }));
        } catch (e) { /* sessionStorage 不可用则忽略 */ }
    }

    function renderSkillBadge() {
        skillBadgeWrap.textContent = '';
        if (!activeSkill) return;
        var badge = el('span', 'skill-badge');
        badge.textContent = (activeSkill.icon || '🧩') + ' ' + activeSkill.name;
        if (activeSkill.is_zip) {
            badge.appendChild(el('span', 'skill-badge-zip', '能力已加载'));
        }
        var remove = el('button', 'skill-badge-remove', '✕');
        remove.type = 'button';
        remove.title = '移除技能';
        remove.addEventListener('click', function () {
            activeSkill = null;
            systemPrompt = '';
            renderSkillBadge();
            saveChatState();
        });
        badge.appendChild(remove);
        skillBadgeWrap.appendChild(badge);
    }

    function restoreChatState() {
        try {
            var raw = sessionStorage.getItem(STORAGE_KEY);
            if (!raw) return;
            var state = JSON.parse(raw);
            if (Array.isArray(state.messages)) messages = state.messages;
            systemPrompt = state.systemPrompt || '';
            if (state.skillId) {
                for (var i = 0; i < SKILLS.length; i++) {
                    if (SKILLS[i].id === state.skillId) { activeSkill = SKILLS[i]; break; }
                }
            }
        } catch (e) { /* 数据损坏则忽略 */ }
    }

    function renderMessages() {
        chatMessages.textContent = '';
        if (!messages.length) {
            var empty = el('div', 'chat-empty');
            empty.appendChild(el('p', null, '输入问题开始对话，或点击下方「调用技能」使用预置提示词。'));
            chatMessages.appendChild(empty);
            return;
        }
        messages.forEach(function (m) {
            var row = el('div', 'chat-msg ' + (m.role === 'user' ? 'user' : 'assistant'));
            var who = el('div', 'chat-msg-role', m.role === 'user' ? '我' : 'AI');
            var bubble = el('div', 'chat-msg-bubble');
            bubble.textContent = m.content;
            row.appendChild(who);
            row.appendChild(bubble);
            chatMessages.appendChild(row);
        });
        chatMessages.scrollTop = chatMessages.scrollHeight;
    }

    function appendLoadingBubble() {
        var row = el('div', 'chat-msg assistant');
        row.appendChild(el('div', 'chat-msg-role', 'AI'));
        var bubble = el('div', 'chat-msg-bubble chat-loading');
        bubble.appendChild(el('span', 'dot'));
        bubble.appendChild(el('span', 'dot'));
        bubble.appendChild(el('span', 'dot'));
        row.appendChild(bubble);
        chatMessages.appendChild(row);
        chatMessages.scrollTop = chatMessages.scrollHeight;
        return row;
    }

    function sendChat() {
        if (sending) return;
        var text = chatInput.value.trim();
        if (!text) return;

        messages.push({ role: 'user', content: text });
        chatInput.value = '';
        renderMessages();
        saveChatState();

        var loadingRow = appendLoadingBubble();
        sending = true;
        btnSend.disabled = true;

        var payload = [];
        if (systemPrompt) payload.push({ role: 'system', content: systemPrompt });
        payload = payload.concat(messages);

        var body = { messages: payload };
        // zip 技能：把技能 id 传给后端，由后端读取技能文件注入为系统提示词
        if (activeSkill && activeSkill.is_zip) body.skill_id = activeSkill.id;

        api('POST', CHAT_URL, body)
            .then(function (data) {
                messages.push({ role: 'assistant', content: data.reply || '（空回复）' });
            })
            .catch(function (err) {
                messages.push({ role: 'assistant', content: '⚠ ' + err.message });
                chatInput.value = text; // 保留输入便于重试
            })
            .finally(function () {
                loadingRow.remove();
                renderMessages();
                saveChatState();
                sending = false;
                btnSend.disabled = false;
                chatInput.focus();
            });
    }

    btnSend.addEventListener('click', sendChat);
    chatInput.addEventListener('keydown', function (e) {
        if (e.key === 'Enter' && !e.shiftKey) {
            e.preventDefault();
            sendChat();
        }
    });

    btnNewChat.addEventListener('click', function () {
        messages = [];
        systemPrompt = '';
        activeSkill = null;
        chatInput.value = '';
        try { sessionStorage.removeItem(STORAGE_KEY); } catch (e) {}
        renderSkillBadge();
        renderMessages();
    });

    // ---------- 技能选择 ----------
    function renderSkillPicker() {
        skillPicker.textContent = '';
        if (!SKILLS.length) {
            skillPicker.appendChild(el('p', 'skill-picker-empty', '暂无可用技能，请在管理后台添加。'));
            return;
        }
        SKILLS.forEach(function (skill) {
            var item = el('button', 'skill-picker-item');
            item.type = 'button';
            item.appendChild(el('span', 'skill-picker-icon', skill.icon || '🧩'));
            var info = el('span', 'skill-picker-info');
            info.appendChild(el('span', 'skill-picker-name', skill.name));
            if (skill.description) info.appendChild(el('span', 'skill-picker-desc', skill.description));
            item.appendChild(info);
            item.appendChild(el('span', 'skill-picker-type',
                skill.is_zip ? '能力包' : (skill.prompt_type === 'system' ? '系统' : '预填')));
            item.addEventListener('click', function () {
                applySkill(skill);
                skillPicker.hidden = true;
            });
            skillPicker.appendChild(item);
        });
    }

    function applySkill(skill) {
        activeSkill = skill;
        if (skill.is_zip) {
            // zip 技能：能力文件由后端注入，这里只挂上徽标
            systemPrompt = '';
        } else if (skill.prompt_type === 'system') {
            systemPrompt = skill.prompt_template;
        } else {
            var current = chatInput.value.trim();
            chatInput.value = current ? current + '\n' + skill.prompt_template : skill.prompt_template;
        }
        renderSkillBadge();
        saveChatState();
        chatInput.focus();
    }

    btnSkillPicker.addEventListener('click', function (e) {
        e.stopPropagation();
        skillPicker.hidden = !skillPicker.hidden;
        if (!skillPicker.hidden && !skillPicker.childNodes.length) renderSkillPicker();
    });
    document.addEventListener('click', function (e) {
        if (!skillPicker.hidden && !skillPicker.contains(e.target) && e.target !== btnSkillPicker) {
            skillPicker.hidden = true;
        }
    });

    // 技能中心卡片的「在对话中使用」按钮（事件委托，覆盖动态上传后的新卡片）
    app.addEventListener('click', function (e) {
        var useBtn = e.target.closest('.use-skill-btn');
        if (useBtn) {
            var id = parseInt(useBtn.getAttribute('data-skill-id'), 10);
            var skill = null;
            for (var i = 0; i < SKILLS.length; i++) {
                if (SKILLS[i].id === id) { skill = SKILLS[i]; break; }
            }
            if (!skill) return;
            // 切到对话 Tab
            tabs.forEach(function (t) { t.classList.remove('active'); });
            panels.forEach(function (p) { p.classList.remove('active'); });
            app.querySelector('.ai-tab[data-tab="chat"]').classList.add('active');
            document.getElementById('panel-chat').classList.add('active');
            applySkill(skill);
            return;
        }
        var delBtn = e.target.closest('.skill-del-btn');
        if (delBtn) {
            var sid = parseInt(delBtn.getAttribute('data-skill-id'), 10);
            var sname = delBtn.getAttribute('data-skill-name') || '';
            if (!confirm('确定删除技能「' + sname + '」及其解压文件？')) return;
            deleteJson(SKILLS_URL + sid + '/').then(function () {
                location.reload();
            }).catch(function (err) { alert(err.message); });
        }
    });

    restoreChatState();
    renderSkillBadge();
    renderMessages();

    // ==========================================================
    // 技能中心：上传 zip 技能包
    // ==========================================================
    var skillCardGrid = document.getElementById('skillCardGrid');
    var skillEmpty = document.getElementById('skillEmpty');
    var skillNameInput = document.getElementById('skillName');
    var skillDescInput = document.getElementById('skillDesc');
    var skillZipInput = document.getElementById('skillZip');
    var btnUploadSkill = document.getElementById('btnUploadSkill');

    function buildSkillCard(skill) {
        var card = el('div', 'card skill-card');
        card.setAttribute('data-skill-card', skill.id);
        var body = el('div', 'card-body');
        var title = el('div', 'card-title');
        title.appendChild(el('span', 'skill-icon', skill.icon || '🧩'));
        title.appendChild(document.createTextNode(' ' + skill.name + ' '));
        if (skill.is_zip) title.appendChild(el('span', 'tag skill-zip-tag', 'Zip技能包'));
        body.appendChild(title);
        body.appendChild(el('p', 'card-text', skill.description || '暂无描述'));
        var footer = el('div', 'card-footer');
        footer.appendChild(el('span', 'tag', skill.is_zip ? '能力包' : (skill.prompt_type === 'system' ? '系统提示词' : '预填消息')));
        var useBtn = el('button', 'btn btn-outline btn-sm use-skill-btn', '在对话中使用');
        useBtn.type = 'button';
        useBtn.setAttribute('data-skill-id', skill.id);
        footer.appendChild(useBtn);
        if (skill.is_zip) {
            var delBtn = el('button', 'btn btn-ghost btn-sm btn-danger-text skill-del-btn', '删除');
            delBtn.type = 'button';
            delBtn.setAttribute('data-skill-id', skill.id);
            delBtn.setAttribute('data-skill-name', skill.name);
            footer.appendChild(delBtn);
        }
        body.appendChild(footer);
        card.appendChild(body);
        return card;
    }

    function refreshSkillPicker() {
        // 强制下次打开选择器时重新渲染，保证新技能立即可选
        skillPicker.textContent = '';
    }

    btnUploadSkill.addEventListener('click', function () {
        var name = skillNameInput.value.trim();
        var desc = skillDescInput.value.trim();
        var file = skillZipInput.files && skillZipInput.files[0];
        if (!name) { alert('请填写技能名称'); skillNameInput.focus(); return; }
        if (!file) { alert('请选择 zip 压缩包'); return; }
        if (!file.name.toLowerCase().endsWith('.zip')) { alert('仅支持 .zip 格式的压缩包'); return; }

        var formData = new FormData();
        formData.append('name', name);
        formData.append('description', desc);
        formData.append('file', file);

        btnUploadSkill.disabled = true;
        btnUploadSkill.textContent = '上传中…';
        uploadForm(SKILLS_URL, formData).then(function (data) {
            var skill = data.skill;
            SKILLS.push(skill);
            if (skillCardGrid) {
                skillCardGrid.appendChild(buildSkillCard(skill));
                if (skillEmpty) skillEmpty.hidden = true;
            }
            refreshSkillPicker();
            skillNameInput.value = '';
            skillDescInput.value = '';
            skillZipInput.value = '';
            alert('技能「' + skill.name + '」上传成功，已安装到 media/skill/。');
        }).catch(function (err) {
            alert('上传失败：' + err.message);
        }).finally(function () {
            btnUploadSkill.disabled = false;
            btnUploadSkill.textContent = '上传并安装';
        });
    });

    // ==========================================================
    // 定时任务模块
    // ==========================================================
    var taskList = document.getElementById('taskList');
    var taskFormPanel = document.getElementById('taskFormPanel');
    var taskFormTitle = document.getElementById('taskFormTitle');
    var taskName = document.getElementById('taskName');
    var taskPrompt = document.getElementById('taskPrompt');
    var taskScheduleType = document.getElementById('taskScheduleType');
    var taskInterval = document.getElementById('taskInterval');
    var taskDailyTime = document.getElementById('taskDailyTime');
    var taskActive = document.getElementById('taskActive');
    var intervalGroup = document.getElementById('intervalGroup');
    var dailyGroup = document.getElementById('dailyGroup');
    var editingTaskId = null;
    var runHistoryPanel = document.getElementById('runHistoryPanel');
    var runHistoryList = document.getElementById('runHistoryList');
    var runHistoryTitle = document.getElementById('runHistoryTitle');

    function toggleScheduleInputs() {
        var isDaily = taskScheduleType.value === 'daily';
        intervalGroup.hidden = isDaily;
        dailyGroup.hidden = !isDaily;
    }
    taskScheduleType.addEventListener('change', toggleScheduleInputs);

    function taskFormData() {
        return {
            name: taskName.value.trim(),
            prompt: taskPrompt.value.trim(),
            schedule_type: taskScheduleType.value,
            interval_minutes: taskInterval.value,
            daily_time: taskDailyTime.value,
            is_active: taskActive.checked
        };
    }

    function openTaskForm(task) {
        editingTaskId = task ? task.id : null;
        taskFormTitle.textContent = task ? '编辑任务' : '新建任务';
        taskName.value = task ? task.name : '';
        taskPrompt.value = task ? task.prompt : '';
        taskScheduleType.value = task ? task.schedule_type : 'interval';
        taskInterval.value = task && task.interval_minutes ? task.interval_minutes : 60;
        taskDailyTime.value = task && task.daily_time ? task.daily_time : '09:00';
        taskActive.checked = task ? task.is_active : true;
        toggleScheduleInputs();
        taskFormPanel.hidden = false;
        taskName.focus();
    }

    function closeTaskForm() {
        taskFormPanel.hidden = true;
        editingTaskId = null;
    }

    document.getElementById('btnNewTask').addEventListener('click', function () { openTaskForm(null); });
    document.getElementById('btnCancelTask').addEventListener('click', closeTaskForm);

    document.getElementById('btnSaveTask').addEventListener('click', function () {
        var data = taskFormData();
        var req = editingTaskId
            ? api('PUT', TASKS_URL + editingTaskId + '/', data)
            : api('POST', TASKS_URL, data);
        req.then(function () {
            closeTaskForm();
            loadTasks();
        }).catch(function (err) {
            alert(err.message);
        });
    });

    function renderTasks(tasks) {
        taskList.textContent = '';
        if (!tasks.length) {
            var empty = el('div', 'empty-state');
            empty.appendChild(el('p', null, '暂无定时任务，点击「＋ 新建任务」创建第一个。'));
            taskList.appendChild(empty);
            return;
        }
        tasks.forEach(function (task) {
            var row = el('div', 'task-row' + (task.is_active ? '' : ' task-inactive'));
            var info = el('div', 'task-info');
            var titleLine = el('div', 'task-title-line');
            titleLine.appendChild(el('span', 'task-name', task.name));
            titleLine.appendChild(el('span', 'tag', task.schedule_text));
            if (!task.is_active) titleLine.appendChild(el('span', 'tag tag-inactive', '已停用'));
            info.appendChild(titleLine);
            var meta = el('div', 'task-meta');
            meta.textContent = '上次：' + (task.last_run || '—') + '　下次：' + (task.next_run || '—');
            info.appendChild(meta);
            row.appendChild(info);

            var actions = el('div', 'task-actions');
            var toggleBtn = el('button', 'btn btn-ghost btn-sm', task.is_active ? '停用' : '启用');
            toggleBtn.type = 'button';
            toggleBtn.addEventListener('click', function () {
                api('PUT', TASKS_URL + task.id + '/', Object.assign({}, taskFormDataFromTask(task), { is_active: !task.is_active }))
                    .then(loadTasks).catch(function (err) { alert(err.message); });
            });
            var editBtn = el('button', 'btn btn-ghost btn-sm', '编辑');
            editBtn.type = 'button';
            editBtn.addEventListener('click', function () { openTaskForm(task); });
            var runBtn = el('button', 'btn btn-outline btn-sm', '立即执行');
            runBtn.type = 'button';
            runBtn.addEventListener('click', function () {
                runBtn.disabled = true;
                runBtn.textContent = '执行中…';
                api('POST', TASKS_URL + task.id + '/run/')
                    .then(function () { loadTasks(); })
                    .catch(function (err) { alert(err.message); })
                    .finally(function () { runBtn.disabled = false; runBtn.textContent = '立即执行'; });
            });
            var historyBtn = el('button', 'btn btn-ghost btn-sm', '运行记录');
            historyBtn.type = 'button';
            historyBtn.addEventListener('click', function () { loadRunHistory(task); });
            var delBtn = el('button', 'btn btn-ghost btn-sm btn-danger-text', '删除');
            delBtn.type = 'button';
            delBtn.addEventListener('click', function () {
                if (!confirm('确定删除任务「' + task.name + '」及其全部运行记录？')) return;
                api('DELETE', TASKS_URL + task.id + '/').then(loadTasks)
                    .catch(function (err) { alert(err.message); });
            });
            actions.appendChild(toggleBtn);
            actions.appendChild(editBtn);
            actions.appendChild(runBtn);
            actions.appendChild(historyBtn);
            actions.appendChild(delBtn);
            row.appendChild(actions);
            taskList.appendChild(row);
        });
    }

    function taskFormDataFromTask(task) {
        return {
            name: task.name,
            prompt: task.prompt,
            schedule_type: task.schedule_type,
            interval_minutes: task.interval_minutes,
            daily_time: task.daily_time,
            is_active: task.is_active
        };
    }

    function loadTasks() {
        api('GET', TASKS_URL)
            .then(function (data) { renderTasks(data.tasks || []); })
            .catch(function (err) {
                taskList.textContent = '';
                var empty = el('div', 'empty-state');
                empty.appendChild(el('p', null, '加载失败：' + err.message));
                taskList.appendChild(empty);
            });
    }

    // ---------- 运行记录 ----------
    function loadRunHistory(task) {
        runHistoryTitle.textContent = '运行记录 - ' + task.name;
        runHistoryPanel.hidden = false;
        runHistoryList.textContent = '';
        runHistoryList.appendChild(el('p', null, '加载中…'));
        api('GET', TASKS_URL + task.id + '/')
            .then(function (data) {
                runHistoryList.textContent = '';
                if (!data.runs.length) {
                    runHistoryList.appendChild(el('p', 'run-empty', '暂无运行记录。'));
                    return;
                }
                data.runs.forEach(function (run) {
                    var item = el('div', 'run-item');
                    var head = el('div', 'run-head');
                    var statusClass = 'tag tag-' + (run.status === 'success' ? 'hot' : (run.status === 'failed' ? 'danger' : 'new'));
                    head.appendChild(el('span', statusClass, run.status_text));
                    head.appendChild(el('span', 'run-time', run.created_at));
                    item.appendChild(head);
                    if (run.output) {
                        var out = el('pre', 'run-output', run.output);
                        item.appendChild(out);
                    }
                    if (run.error_message) {
                        item.appendChild(el('pre', 'run-error', run.error_message));
                    }
                    runHistoryList.appendChild(item);
                });
            })
            .catch(function (err) {
                runHistoryList.textContent = '';
                runHistoryList.appendChild(el('p', 'run-error', '加载失败：' + err.message));
            });
    }

    document.getElementById('btnCloseHistory').addEventListener('click', function () {
        runHistoryPanel.hidden = true;
    });

    // 初始加载任务列表（若当前就在任务 Tab）
    loadTasks();
})();