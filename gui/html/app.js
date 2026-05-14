/**
 * AnyRouter Check-Pro 前端交互逻辑
 * 通过 pywebview.api 调用 Python 后端 API
 */

// ─────────────────── 主题管理（尽早执行防闪烁） ───────────────────

(function initTheme() {
    const saved = localStorage.getItem('theme-mode');
    if (saved === 'light') {
        document.documentElement.setAttribute('data-theme', 'light');
    } else if (saved === 'dark') {
        document.documentElement.setAttribute('data-theme', 'dark');
    }
    // 'auto' 或无值：不设 data-theme，跟随系统
})();

function getThemeMode() {
    return localStorage.getItem('theme-mode') || 'auto';
}

function applyTheme(mode) {
    if (mode === 'auto') {
        localStorage.removeItem('theme-mode');
        document.documentElement.removeAttribute('data-theme');
    } else {
        localStorage.setItem('theme-mode', mode);
        document.documentElement.setAttribute('data-theme', mode);
    }
    updateThemeIcon(mode);
}

function updateThemeIcon(mode) {
    const btn = document.getElementById('theme-toggle');
    if (!btn) return;
    btn.textContent = mode === 'light' ? '☀️' : mode === 'dark' ? '🌙' : '🌓';
    btn.title = mode === 'light' ? '浅色模式（点击切换）' : mode === 'dark' ? '深色模式（点击切换）' : '跟随系统（点击切换）';
}

// ─────────────────── 工具函数 ───────────────────

/** 等待 pywebview API 就绪 */
function waitForApi() {
    return new Promise(resolve => {
        if (window.pywebview && window.pywebview.api) {
            resolve();
        } else {
            window.addEventListener('pywebviewready', resolve);
        }
    });
}

/** JSON 解析包装 */
function parseJson(str) {
    try {
        return JSON.parse(str);
    } catch {
        return [];
    }
}

/** 格式化金额 */
function formatMoney(value) {
    if (value === null || value === undefined) return '-';
    return '$' + Number(value).toFixed(2);
}

/** 状态中文映射 */
function statusText(status) {
    return { success: '成功', failed: '失败', already_checked: '已签到' }[status] || status;
}

/** Toast 浮窗（右下角，3 秒自动消失） */
function showToast(message, type = 'info') {
    const container = document.getElementById('toast-container');
    const el = document.createElement('div');
    el.className = `toast toast-${type}`;
    el.textContent = message;
    container.appendChild(el);
    setTimeout(() => {
        el.classList.add('toast-out');
        el.addEventListener('animationend', () => el.remove());
    }, 3000);
}

/** 确认弹窗（替代原生 confirm，返回 Promise<boolean>） */
function showConfirm(title, message) {
    return new Promise(resolve => {
        const overlay = document.getElementById('confirm-overlay');
        document.getElementById('confirm-title').textContent = title;
        document.getElementById('confirm-message').textContent = message;
        overlay.classList.remove('hidden');

        const btnOk = document.getElementById('btn-confirm-ok');
        const btnCancel = document.getElementById('btn-confirm-cancel');

        function cleanup() {
            overlay.classList.add('hidden');
            btnOk.removeEventListener('click', onOk);
            btnCancel.removeEventListener('click', onCancel);
            overlay.removeEventListener('click', onBg);
        }
        function onOk() { cleanup(); resolve(true); }
        function onCancel() { cleanup(); resolve(false); }
        function onBg(e) { if (e.target === overlay) { cleanup(); resolve(false); } }

        btnOk.addEventListener('click', onOk);
        btnCancel.addEventListener('click', onCancel);
        overlay.addEventListener('click', onBg);
    });
}

// ─────────────────── 全局状态 ───────────────────

let currentSelectedAccountId = null;
let currentSelectedScheduleId = null;
let currentSelectedProviderId = null;

// ─────────────────── 导航切换 ───────────────────

function initNavigation() {
    document.querySelectorAll('.nav-btn').forEach(btn => {
        btn.addEventListener('click', () => {
            const pageId = btn.dataset.page;
            // 切换导航高亮
            document.querySelectorAll('.nav-btn').forEach(b => b.classList.remove('active'));
            btn.classList.add('active');
            // 切换页面
            document.querySelectorAll('.page').forEach(p => p.classList.remove('active'));
            document.getElementById(pageId).classList.add('active');
            // 刷新页面数据
            refreshPage(pageId);
        });
    });
}

function refreshPage(pageId) {
    switch (pageId) {
        case 'account': loadAccounts(); break;
        case 'checkin': loadCheckinAccounts(); break;
        case 'history': loadHistory(); break;
        case 'balance':
            balancePage = 1;
            loadBalances();
            break;
        case 'provider': loadProviders(); break;
        case 'schedule':
            scheduleLogPage = 1;
            loadSchedules();
            loadScheduleLogs();
            break;
    }
}

// ─────────────────── 账号管理 ───────────────────

async function loadAccounts() {
    const data = parseJson(await pywebview.api.get_accounts());
    const tbody = document.querySelector('#account-table tbody');
    tbody.innerHTML = '';
    currentSelectedAccountId = null;
    updateAccountButtons();

    if (data.length === 0) {
        tbody.innerHTML = '<tr><td colspan="6" class="empty-state">暂无账号，请点击上方按钮添加</td></tr>';
        return;
    }

    data.forEach(acc => {
        const tr = document.createElement('tr');
        tr.dataset.id = acc.id;
        tr.innerHTML = `
            <td>${acc.id}</td>
            <td>${escapeHtml(acc.name)}</td>
            <td>${escapeHtml(acc.provider)}</td>
            <td>${escapeHtml(truncate(acc.api_user, 20))}</td>
            <td><span class="${acc.enabled ? 'status-enabled' : 'status-disabled'}">${acc.enabled ? '启用' : '禁用'}</span></td>
            <td>${acc.created_at || ''}</td>
        `;
        tr.addEventListener('click', () => {
            document.querySelectorAll('#account-table tbody tr').forEach(r => r.classList.remove('selected'));
            tr.classList.add('selected');
            currentSelectedAccountId = acc.id;
            updateAccountButtons();
        });
        tr.addEventListener('dblclick', () => openEditModal(acc));
        tbody.appendChild(tr);
    });
}

// ─────────────────── 账号模态框 ───────────────────

async function openAddModal() {
    document.getElementById('modal-title').textContent = '添加账号';
    document.getElementById('account-id').value = '';
    document.getElementById('account-name').value = '';
    document.getElementById('account-api-user').value = '';
    document.getElementById('account-cookies').value = '';
    await loadProviderSelect('account-provider');
    document.getElementById('account-modal').classList.remove('hidden');
}

async function openEditModal(acc) {
    document.getElementById('modal-title').textContent = '编辑账号';
    document.getElementById('account-id').value = acc.id;
    document.getElementById('account-name').value = acc.name || '';
    document.getElementById('account-api-user').value = acc.api_user || '';
    document.getElementById('account-cookies').value = acc.cookies || '';
    await loadProviderSelect('account-provider', acc.provider);
    document.getElementById('account-modal').classList.remove('hidden');
}

function closeModal() {
    document.getElementById('account-modal').classList.add('hidden');
}

async function confirmModal() {
    const id = document.getElementById('account-id').value;
    const name = document.getElementById('account-name').value.trim();
    const provider = document.getElementById('account-provider').value;
    const apiUser = document.getElementById('account-api-user').value.trim();
    const cookies = document.getElementById('account-cookies').value.trim();

    if (!name || !apiUser || !cookies) {
        alert('请填写完整信息');
        return;
    }

    if (id) {
        await pywebview.api.update_account(Number(id), name, provider, cookies, apiUser);
    } else {
        await pywebview.api.add_account(name, provider, cookies, apiUser);
    }

    closeModal();
    loadAccounts();
}

async function deleteAccount() {
    if (!currentSelectedAccountId) {
        showToast('请先选择一个账号', 'warning');
        return;
    }
    const ok = await showConfirm('删除账号', '确定要删除该账号吗？关联的签到日志和余额记录也会一并删除。');
    if (!ok) return;
    await pywebview.api.delete_account(currentSelectedAccountId);
    currentSelectedAccountId = null;
    loadAccounts();
}

async function toggleAccount() {
    if (!currentSelectedAccountId) {
        showToast('请先选择一个账号', 'warning');
        return;
    }
    await pywebview.api.toggle_account(currentSelectedAccountId);
    loadAccounts();
}

// ─────────────────── 按钮状态管理 ───────────────────

function updateAccountButtons() {
    const has = !!currentSelectedAccountId;
    document.getElementById('btn-edit-account').disabled = !has;
    document.getElementById('btn-delete-account').disabled = !has;
    document.getElementById('btn-toggle-account').disabled = !has;
}

function updateProviderButtons() {
    const has = !!currentSelectedProviderId;
    document.getElementById('btn-edit-provider').disabled = !has;
    document.getElementById('btn-delete-provider').disabled = !has;
}

function updateScheduleButtons() {
    const has = !!currentSelectedScheduleId;
    document.getElementById('btn-edit-schedule').disabled = !has;
    document.getElementById('btn-delete-schedule').disabled = !has;
    document.getElementById('btn-toggle-schedule').disabled = !has;
    document.getElementById('btn-run-schedule').disabled = !has;
}

// ─────────────────── 站点配置管理 ───────────────────

async function loadProviders() {
    const data = parseJson(await pywebview.api.get_providers());
    const tbody = document.querySelector('#provider-table tbody');
    tbody.innerHTML = '';
    currentSelectedProviderId = null;
    updateProviderButtons();

    if (data.length === 0) {
        tbody.innerHTML = '<tr><td colspan="6" class="empty-state">暂无站点配置</td></tr>';
        return;
    }

    data.forEach(p => {
        const tr = document.createElement('tr');
        tr.dataset.id = p.id;
        const signPath = p.sign_in_path || '（自动签到）';
        const bypassLabel = p.bypass_method === 'waf_cookies' ? 'WAF Cookies' : '无';
        const sourceLabel = p.is_builtin ? '内置' : '自定义';
        tr.innerHTML = `
            <td>${p.id}</td>
            <td>${escapeHtml(p.name)}</td>
            <td>${escapeHtml(p.domain)}</td>
            <td>${escapeHtml(signPath)}</td>
            <td>${bypassLabel}</td>
            <td>${sourceLabel}</td>
        `;
        tr.addEventListener('click', () => {
            document.querySelectorAll('#provider-table tbody tr').forEach(r => r.classList.remove('selected'));
            tr.classList.add('selected');
            currentSelectedProviderId = p.id;
            updateProviderButtons();
        });
        tr.addEventListener('dblclick', () => openProviderEditModal(p));
        tbody.appendChild(tr);
    });
}

function openProviderAddModal() {
    document.getElementById('provider-modal-title').textContent = '添加站点';
    document.getElementById('provider-id').value = '';
    document.getElementById('provider-name').value = '';
    document.getElementById('provider-domain').value = '';
    document.getElementById('provider-login-path').value = '/login';
    document.getElementById('provider-sign-in-path').value = '/api/user/sign_in';
    document.getElementById('provider-user-info-path').value = '/api/user/self';
    document.getElementById('provider-api-user-key').value = 'new-api-user';
    document.getElementById('provider-bypass-method').value = '';
    document.getElementById('provider-waf-cookies').value = '[]';
    document.getElementById('provider-modal').classList.remove('hidden');
}

function openProviderEditModal(p) {
    document.getElementById('provider-modal-title').textContent = '编辑站点';
    document.getElementById('provider-id').value = p.id;
    document.getElementById('provider-name').value = p.name || '';
    document.getElementById('provider-domain').value = p.domain || '';
    document.getElementById('provider-login-path').value = p.login_path || '/login';
    document.getElementById('provider-sign-in-path').value = p.sign_in_path || '';
    document.getElementById('provider-user-info-path').value = p.user_info_path || '/api/user/self';
    document.getElementById('provider-api-user-key').value = p.api_user_key || 'new-api-user';
    document.getElementById('provider-bypass-method').value = p.bypass_method || '';
    const cookies = p.waf_cookie_names;
    document.getElementById('provider-waf-cookies').value =
        typeof cookies === 'string' ? cookies : JSON.stringify(cookies || []);
    document.getElementById('provider-modal').classList.remove('hidden');
}

function closeProviderModal() {
    document.getElementById('provider-modal').classList.add('hidden');
}

async function confirmProviderModal() {
    const id = document.getElementById('provider-id').value;
    const name = document.getElementById('provider-name').value.trim();
    const domain = document.getElementById('provider-domain').value.trim();
    const loginPath = document.getElementById('provider-login-path').value.trim() || '/login';
    const signInPath = document.getElementById('provider-sign-in-path').value.trim();
    const userInfoPath = document.getElementById('provider-user-info-path').value.trim() || '/api/user/self';
    const apiUserKey = document.getElementById('provider-api-user-key').value.trim() || 'new-api-user';
    const bypassMethod = document.getElementById('provider-bypass-method').value;
    const wafCookies = document.getElementById('provider-waf-cookies').value.trim() || '[]';

    if (!name) { alert('请填写站点名称'); return; }
    if (!domain) { alert('请填写域名'); return; }

    let result;
    if (id) {
        result = parseJson(await pywebview.api.update_provider(
            Number(id), name, domain, loginPath, signInPath, userInfoPath, apiUserKey, bypassMethod, wafCookies
        ));
    } else {
        result = parseJson(await pywebview.api.add_provider(
            name, domain, loginPath, signInPath, userInfoPath, apiUserKey, bypassMethod, wafCookies
        ));
    }
    if (!result.success) {
        alert('保存失败：' + (result.error || '未知错误'));
        return;
    }
    closeProviderModal();
    loadProviders();
    // 刷新账号管理页面的 Provider 下拉（下次打开时生效）
}

async function deleteProvider() {
    if (!currentSelectedProviderId) { showToast('请先选择一个站点', 'warning'); return; }
    // 找到对应行的 name
    const row = document.querySelector(`#provider-table tr[data-id="${currentSelectedProviderId}"]`);
    const name = row ? row.querySelectorAll('td')[1].textContent : '';
    const ok = await showConfirm('删除站点', `确定要删除站点「${name}」吗？`);
    if (!ok) return;
    const result = parseJson(await pywebview.api.delete_provider(currentSelectedProviderId, name));
    if (!result.success) {
        alert(result.error || '删除失败');
        return;
    }
    currentSelectedProviderId = null;
    loadProviders();
}

// ─────────────────── 签到执行 ───────────────────

async function loadCheckinAccounts() {
    const data = parseJson(await pywebview.api.get_enabled_accounts());
    const container = document.getElementById('account-checkboxes');
    container.innerHTML = '';

    if (data.length === 0) {
        container.innerHTML = '<span class="empty-state">暂无已启用账号，请先在「账号管理」中添加</span>';
        return;
    }

    data.forEach(acc => {
        const label = document.createElement('label');
        label.innerHTML = `<input type="checkbox" value="${acc.id}"> ${escapeHtml(acc.name)} (${escapeHtml(acc.provider)})`;
        container.appendChild(label);
    });
}

async function checkinAll() {
    const logArea = document.getElementById('checkin-log');
    logArea.textContent = '[系统] 开始签到全部已启用账号...\n\n';
    disableCheckinButtons(true);
    await pywebview.api.start_checkin('[]');
}

async function checkinSelected() {
    const checked = document.querySelectorAll('#account-checkboxes input[type="checkbox"]:checked');
    if (checked.length === 0) {
        showToast('请先勾选要签到的账号', 'warning');
        return;
    }
    const ids = Array.from(checked).map(cb => Number(cb.value));
    const logArea = document.getElementById('checkin-log');
    logArea.textContent = `[系统] 开始签到选中的 ${ids.length} 个账号...\n\n`;
    disableCheckinButtons(true);
    await pywebview.api.start_checkin(JSON.stringify(ids));
}

function clearLog() {
    document.getElementById('checkin-log').textContent = '签到日志将在此实时显示...';
}

function disableCheckinButtons(disabled) {
    document.getElementById('btn-checkin-all').disabled = disabled;
    document.getElementById('btn-checkin-selected').disabled = disabled;
}

/** Python 端回调：追加一行日志 */
window.appendLog = function(message) {
    const logArea = document.getElementById('checkin-log');
    logArea.textContent += message + '\n';
    logArea.scrollTop = logArea.scrollHeight;
};

/** Python 端回调：定时任务执行完成 */
window.onScheduleDone = function({name, status, summary}) {
    const typeMap = { success: 'success', failed: 'error', partial: 'warning' };
    const labelMap = { success: '成功', failed: '失败', partial: '部分成功' };
    showToast(`[定时:${name}] ${labelMap[status] || status} — ${summary}`, typeMap[status] || 'info');
};

/** Python 端回调：签到完成 */
window.onCheckinDone = function(resultsJson) {
    const results = parseJson(resultsJson);
    const success = results.filter(r => r.success).length;
    const total = results.length;
    window.appendLog(`\n[系统] 签到完成！成功 ${success}/${total}，失败 ${total - success}/${total}`);
    disableCheckinButtons(false);
};

// ─────────────────── 签到历史 ───────────────────

let historyPage = 1;

function getHistoryPageSize() {
    return parseInt(document.getElementById('history-page-size').value, 10) || 10;
}

async function loadHistory() {
    historyPage = 1;
    await populateAccountFilter('history-account-filter');
    await loadHistoryData();
}

async function loadHistoryData() {
    const filter = document.getElementById('history-account-filter').value;
    const status = document.getElementById('history-status-filter').value;
    const pageSize = getHistoryPageSize();
    const result = parseJson(await pywebview.api.get_checkin_logs(filter, status, String(historyPage), String(pageSize)));
    const data = result.data || [];
    const total = result.total || 0;
    const page = result.page || 1;
    const totalPages = Math.max(Math.ceil(total / pageSize), 1);

    const tbody = document.querySelector('#history-table tbody');
    tbody.innerHTML = '';

    if (data.length === 0) {
        tbody.innerHTML = '<tr><td colspan="8" class="empty-state">暂无签到记录</td></tr>';
    } else {
        data.forEach(log => {
            const tr = document.createElement('tr');
            tr.innerHTML = `
                <td>${log.created_at || ''}</td>
                <td>${escapeHtml(log.account_name || '')}</td>
                <td><span class="${log.status === 'success' ? 'status-success' : 'status-failed'}">${statusText(log.status)}</span></td>
                <td>${formatMoney(log.before_quota)}</td>
                <td>${formatMoney(log.after_quota)}</td>
                <td>${formatMoney(log.before_used)}</td>
                <td>${formatMoney(log.after_used)}</td>
                <td>${escapeHtml(log.message || '')}</td>
            `;
            tbody.appendChild(tr);
        });
    }

    // 渲染分页
    const pagination = document.getElementById('history-pagination');
    pagination.innerHTML = '';

    const info = document.createElement('span');
    info.className = 'pagination-info';
    info.textContent = `共 ${total} 条，第 ${page}/${totalPages} 页`;
    pagination.appendChild(info);

    const controls = document.createElement('span');
    controls.className = 'pagination-controls';

    const btnFirst = createPageBtn('«', 1, page <= 1);
    const btnPrev = createPageBtn('‹', page - 1, page <= 1);
    const btnNext = createPageBtn('›', page + 1, page >= totalPages);
    const btnLast = createPageBtn('»', totalPages, page >= totalPages);

    [btnFirst, btnPrev, btnNext, btnLast].forEach(b => controls.appendChild(b));
    pagination.appendChild(controls);
}

function createPageBtn(text, targetPage, disabled) {
    const btn = document.createElement('button');
    btn.className = 'btn btn-page';
    btn.textContent = text;
    btn.disabled = disabled;
    if (!disabled) {
        btn.addEventListener('click', async () => {
            historyPage = targetPage;
            await loadHistoryData();
        });
    }
    return btn;
}

// ─────────────────── 余额数据 ───────────────────

let balancePage = 1;

function getBalancePageSize() {
    return parseInt(document.getElementById('balance-page-size').value, 10) || 20;
}

async function loadBalances() {
    balancePage = 1;
    await populateAccountFilter('balance-account-filter');
    await loadLatestBalances();
    await loadBalanceHistory();
}

async function loadLatestBalances() {
    const data = parseJson(await pywebview.api.get_latest_balances());
    const tbody = document.querySelector('#latest-balance-table tbody');
    tbody.innerHTML = '';

    if (data.length === 0) {
        tbody.innerHTML = '<tr><td colspan="4" class="empty-state">暂无账号</td></tr>';
        return;
    }

    data.forEach(item => {
        const tr = document.createElement('tr');
        tr.innerHTML = `
            <td>${escapeHtml(item.name)}</td>
            <td>${escapeHtml(item.provider)}</td>
            <td>${formatMoney(item.quota)}</td>
            <td>${formatMoney(item.used_quota)}</td>
        `;
        tbody.appendChild(tr);
    });
}

async function loadBalanceHistory() {
    const filter = document.getElementById('balance-account-filter').value;
    const pageSize = getBalancePageSize();
    const result = parseJson(await pywebview.api.get_balance_records(filter, String(balancePage), String(pageSize)));
    const data = result.data || [];
    const total = result.total || 0;
    const page = result.page || 1;
    const totalPages = Math.max(Math.ceil(total / pageSize), 1);

    const tbody = document.querySelector('#balance-history-table tbody');
    tbody.innerHTML = '';

    if (data.length === 0) {
        tbody.innerHTML = '<tr><td colspan="5" class="empty-state">暂无余额记录</td></tr>';
    } else {
        data.forEach(rec => {
            const quota = rec.quota || 0;
            const used = rec.used_quota || 0;
            const tr = document.createElement('tr');
            tr.innerHTML = `
                <td>${rec.created_at || ''}</td>
                <td>${escapeHtml(rec.account_name || '')}</td>
                <td>${formatMoney(quota)}</td>
                <td>${formatMoney(used)}</td>
                <td>${formatMoney(quota + used)}</td>
            `;
            tbody.appendChild(tr);
        });
    }

    // 渲染分页
    const pagination = document.getElementById('balance-pagination');
    pagination.innerHTML = '';

    const info = document.createElement('span');
    info.className = 'pagination-info';
    info.textContent = `共 ${total} 条，第 ${page}/${totalPages} 页`;
    pagination.appendChild(info);

    const controls = document.createElement('span');
    controls.className = 'pagination-controls';

    const mkBtn = (text, target, disabled) => {
        const btn = document.createElement('button');
        btn.className = 'btn btn-page';
        btn.textContent = text;
        btn.disabled = disabled;
        if (!disabled) {
            btn.addEventListener('click', async () => {
                balancePage = target;
                await loadBalanceHistory();
            });
        }
        return btn;
    };
    controls.appendChild(mkBtn('«', 1, page <= 1));
    controls.appendChild(mkBtn('‹', page - 1, page <= 1));
    controls.appendChild(mkBtn('›', page + 1, page >= totalPages));
    controls.appendChild(mkBtn('»', totalPages, page >= totalPages));
    pagination.appendChild(controls);
}

// ─────────────────── 公共辅助 ───────────────────

/** 动态加载 Provider 下拉选项 */
async function loadProviderSelect(selectId, selectedValue) {
    const names = parseJson(await pywebview.api.get_provider_names());
    const select = document.getElementById(selectId);
    select.innerHTML = '';
    names.forEach(name => {
        const opt = document.createElement('option');
        opt.value = name;
        opt.textContent = name;
        select.appendChild(opt);
    });
    if (selectedValue && names.includes(selectedValue)) {
        select.value = selectedValue;
    }
}

/** 填充账号下拉筛选器 */
async function populateAccountFilter(selectId) {
    const accounts = parseJson(await pywebview.api.get_accounts());
    const select = document.getElementById(selectId);
    const currentValue = select.value;

    select.innerHTML = '<option value="null">全部账号</option>';
    accounts.forEach(acc => {
        const option = document.createElement('option');
        option.value = acc.id;
        option.textContent = acc.name;
        select.appendChild(option);
    });

    // 恢复之前的选中
    if (currentValue !== 'null') {
        select.value = currentValue;
    }
}

/** HTML 转义 */
function escapeHtml(str) {
    if (!str) return '';
    const div = document.createElement('div');
    div.textContent = str;
    return div.innerHTML;
}

/** 截断字符串 */
function truncate(str, maxLen) {
    if (!str) return '';
    return str.length > maxLen ? str.substring(0, maxLen) + '...' : str;
}

// ─────────────────── 定时任务 ───────────────────

async function loadSchedules() {
    const data = parseJson(await pywebview.api.get_schedules());
    const tbody = document.querySelector('#schedule-table tbody');
    tbody.innerHTML = '';
    currentSelectedScheduleId = null;
    updateScheduleButtons();

    // 同时刷新执行历史下拉
    populateScheduleLogFilter(data);

    if (data.length === 0) {
        tbody.innerHTML = '<tr><td colspan="8" class="empty-state">暂无定时任务，请点击上方按钮新增</td></tr>';
        return;
    }

    data.forEach(s => {
        const tr = document.createElement('tr');
        tr.dataset.id = s.id;
        const statusCls = s.last_status === 'success' ? 'status-success'
            : s.last_status === 'failed' ? 'status-failed' : '';
        const accCount = parseAccountIds(s.account_ids).length;
        const accLabel = accCount === 0 ? '全部启用' : `${accCount} 个`;
        tr.innerHTML = `
            <td>${s.id}</td>
            <td>${escapeHtml(s.name)}</td>
            <td><code>${escapeHtml(s.cron)}</code></td>
            <td>${accLabel}</td>
            <td><span class="${s.enabled ? 'status-enabled' : 'status-disabled'}">${s.enabled ? '启用' : '禁用'}</span></td>
            <td>${s.last_run_at || '-'}</td>
            <td><span class="${statusCls}">${escapeHtml(s.last_message || '-')}</span></td>
            <td>${s.created_at || ''}</td>
        `;
        tr.addEventListener('click', () => {
            document.querySelectorAll('#schedule-table tbody tr').forEach(r => r.classList.remove('selected'));
            tr.classList.add('selected');
            currentSelectedScheduleId = s.id;
            updateScheduleButtons();
        });
        tr.addEventListener('dblclick', () => openScheduleEditModal(s));
        tbody.appendChild(tr);
    });
}

/** 把 account_ids JSON 字符串安全解析为数组 */
function parseAccountIds(str) {
    if (!str) return [];
    try {
        const v = JSON.parse(str);
        return Array.isArray(v) ? v : [];
    } catch {
        return [];
    }
}

/** 渲染模态框中的账号 checkbox 组 */
async function renderScheduleAccounts(selectedIds) {
    const container = document.getElementById('schedule-accounts');
    const accounts = parseJson(await pywebview.api.get_enabled_accounts());
    container.innerHTML = '';

    if (accounts.length === 0) {
        container.innerHTML = '<div class="empty-state" style="padding: 16px;">暂无启用账号</div>';
        return;
    }

    const idSet = new Set((selectedIds || []).map(Number));
    // 空集合表示"全部启用账号"——默认全选展示
    const selectAll = idSet.size === 0;

    accounts.forEach(acc => {
        const label = document.createElement('label');
        const checked = selectAll || idSet.has(acc.id);
        label.innerHTML = `<input type="checkbox" value="${acc.id}" ${checked ? 'checked' : ''}> ${escapeHtml(acc.name)} <span class="account-provider">(${escapeHtml(acc.provider)})</span>`;
        container.appendChild(label);
    });
}

/** 收集勾选的账号 ID，返回 JSON 字符串
 *  - 全选时回传 "" 表示"所有启用账号"（向后兼容）
 *  - 部分选中时回传 "[1,3,5]"
 */
function collectAccountIds() {
    const all = document.querySelectorAll('#schedule-accounts input[type="checkbox"]');
    const checked = document.querySelectorAll('#schedule-accounts input[type="checkbox"]:checked');
    if (all.length === 0) return '';
    if (checked.length === all.length) return '';
    return JSON.stringify(Array.from(checked).map(cb => Number(cb.value)));
}

/** 刷新 cron 表达式预览（未来 5 次触发时间） */
async function updateCronPreview() {
    const expr = document.getElementById('cron-custom').value.trim();
    const exprEl = document.getElementById('cron-preview-expr');
    const nextEl = document.getElementById('cron-preview-next');
    exprEl.textContent = expr || '-';
    if (!expr) {
        nextEl.textContent = '-';
        return;
    }
    const result = parseJson(await pywebview.api.preview_cron(expr));
    if (result.success) {
        nextEl.textContent = result.next_runs.join('\n');
    } else {
        nextEl.textContent = '错误：' + (result.error || '未知');
    }
}

async function openScheduleAddModal() {
    document.getElementById('schedule-modal-title').textContent = '新增定时任务';
    document.getElementById('schedule-id').value = '';
    document.getElementById('schedule-name').value = '';
    document.getElementById('cron-custom').value = '*/10 * * * *';
    await renderScheduleAccounts(null);  // 默认全选
    document.getElementById('schedule-modal').classList.remove('hidden');
    updateCronPreview();
}

async function openScheduleEditModal(s) {
    document.getElementById('schedule-modal-title').textContent = '编辑定时任务';
    document.getElementById('schedule-id').value = s.id;
    document.getElementById('schedule-name').value = s.name || '';
    document.getElementById('cron-custom').value = s.cron || '';
    await renderScheduleAccounts(parseAccountIds(s.account_ids));
    document.getElementById('schedule-modal').classList.remove('hidden');
    updateCronPreview();
}

function closeScheduleModal() {
    document.getElementById('schedule-modal').classList.add('hidden');
}

async function confirmScheduleModal() {
    const id = document.getElementById('schedule-id').value;
    const name = document.getElementById('schedule-name').value.trim();
    const cron = document.getElementById('cron-custom').value.trim();
    const accountIds = collectAccountIds();

    if (!name) { alert('请填写任务名称'); return; }
    if (!cron) { alert('请配置 Cron 表达式'); return; }

    let result;
    if (id) {
        result = parseJson(await pywebview.api.update_schedule(Number(id), name, cron, accountIds));
    } else {
        result = parseJson(await pywebview.api.add_schedule(name, cron, accountIds));
    }
    if (!result.success) {
        alert('保存失败：' + (result.error || '未知错误'));
        return;
    }
    closeScheduleModal();
    loadSchedules();
}

async function deleteSchedule() {
    if (!currentSelectedScheduleId) { showToast('请先选择一个定时任务', 'warning'); return; }
    const ok = await showConfirm('删除定时任务', '确定要删除该定时任务吗？');
    if (!ok) return;
    await pywebview.api.delete_schedule(currentSelectedScheduleId);
    currentSelectedScheduleId = null;
    loadSchedules();
}

async function toggleSchedule() {
    if (!currentSelectedScheduleId) { showToast('请先选择一个定时任务', 'warning'); return; }
    await pywebview.api.toggle_schedule(currentSelectedScheduleId);
    loadSchedules();
}

async function runScheduleNow() {
    if (!currentSelectedScheduleId) { showToast('请先选择一个定时任务', 'error'); return; }
    const ok = await showConfirm('立即执行', '确定要立即执行该定时任务吗？\n执行结果将实时显示在签到执行页面的日志区。');
    if (!ok) return;
    await pywebview.api.run_schedule_now(currentSelectedScheduleId);
    showToast('任务已触发，请查看签到执行页面');
}

// ─── 定时任务执行历史 ───

let scheduleLogPage = 1;

/** 打开执行日志详情弹窗 */
function openScheduleLogDetail(msg) {
    document.getElementById('schedule-log-detail').textContent = msg || '（无日志）';
    document.getElementById('schedule-log-modal').classList.remove('hidden');
}

function closeScheduleLogDetail() {
    document.getElementById('schedule-log-modal').classList.add('hidden');
}

function getScheduleLogPageSize() {
    return parseInt(document.getElementById('schedule-log-page-size').value, 10) || 10;
}

function populateScheduleLogFilter(schedules) {
    const select = document.getElementById('schedule-log-filter');
    const currentValue = select.value;
    select.innerHTML = '<option value="null">全部任务</option>';
    schedules.forEach(s => {
        const opt = document.createElement('option');
        opt.value = s.id;
        opt.textContent = s.name;
        select.appendChild(opt);
    });
    if (currentValue !== 'null') select.value = currentValue;
}

async function loadScheduleLogs() {
    const filter = document.getElementById('schedule-log-filter').value;
    const pageSize = getScheduleLogPageSize();
    const result = parseJson(await pywebview.api.get_schedule_logs(filter, String(scheduleLogPage), String(pageSize)));
    const data = result.data || [];
    const total = result.total || 0;
    const page = result.page || 1;
    const totalPages = Math.max(Math.ceil(total / pageSize), 1);

    const tbody = document.querySelector('#schedule-log-table tbody');
    tbody.innerHTML = '';

    if (data.length === 0) {
        tbody.innerHTML = '<tr><td colspan="5" class="empty-state">暂无执行记录</td></tr>';
    } else {
        data.forEach(log => {
            const statusCls = log.status === 'success' ? 'status-success'
                : log.status === 'failed' ? 'status-failed' : 'status-partial';
            const statusLabel = { success: '成功', failed: '失败', partial: '部分成功' }[log.status] || log.status;
            const fullMsg = log.message || '';
            const tr = document.createElement('tr');
            tr.innerHTML = `
                <td>${log.created_at || ''}</td>
                <td>${escapeHtml(log.schedule_name || '')}</td>
                <td><span class="${statusCls}">${statusLabel}</span></td>
                <td>${log.account_success}/${log.account_total}</td>
                <td><button class="btn btn-view-log">查看日志</button></td>
            `;
            tr.querySelector('.btn-view-log').addEventListener('click', () => openScheduleLogDetail(fullMsg));
            tbody.appendChild(tr);
        });
    }

    const pagination = document.getElementById('schedule-log-pagination');
    pagination.innerHTML = '';
    const info = document.createElement('span');
    info.className = 'pagination-info';
    info.textContent = `共 ${total} 条，第 ${page}/${totalPages} 页`;
    pagination.appendChild(info);

    const controls = document.createElement('span');
    controls.className = 'pagination-controls';
    const mkBtn = (text, target, disabled) => {
        const btn = document.createElement('button');
        btn.className = 'btn btn-page';
        btn.textContent = text;
        btn.disabled = disabled;
        if (!disabled) {
            btn.addEventListener('click', async () => {
                scheduleLogPage = target;
                await loadScheduleLogs();
            });
        }
        return btn;
    };
    controls.appendChild(mkBtn('«', 1, page <= 1));
    controls.appendChild(mkBtn('‹', page - 1, page <= 1));
    controls.appendChild(mkBtn('›', page + 1, page >= totalPages));
    controls.appendChild(mkBtn('»', totalPages, page >= totalPages));
    pagination.appendChild(controls);
}

// ─────────────────── 按时间删除日志 ───────────────────

let deleteLogTarget = null; // 'checkin' | 'balance' | 'schedule'

function openDeleteLogModal(target) {
    deleteLogTarget = target;
    const titles = { checkin: '清除签到日志', balance: '清除余额记录', schedule: '清除执行日志' };
    document.getElementById('delete-log-title').textContent = titles[target] || '清除日志';
    document.getElementById('delete-log-scope').value = '7';
    document.getElementById('delete-log-modal').classList.remove('hidden');
}

function closeDeleteLogModal() {
    document.getElementById('delete-log-modal').classList.add('hidden');
    deleteLogTarget = null;
}

async function confirmDeleteLog() {
    const scope = document.getElementById('delete-log-scope').value;
    let before = '';
    let mode = 'before';

    if (scope === 'all') {
        mode = 'all';
    } else {
        const days = parseInt(scope, 10);
        const d = new Date();
        d.setDate(d.getDate() - days);
        const pad = n => String(n).padStart(2, '0');
        before = `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
    }

    let result;
    try {
        if (deleteLogTarget === 'checkin') {
            result = parseJson(await pywebview.api.delete_checkin_logs(before, mode));
        } else if (deleteLogTarget === 'balance') {
            result = parseJson(await pywebview.api.delete_balance_logs(before, mode));
        } else if (deleteLogTarget === 'schedule') {
            result = parseJson(await pywebview.api.delete_schedule_logs(before, mode));
        }
    } catch (e) {
        showToast('删除失败: ' + e, 'error');
        closeDeleteLogModal();
        return;
    }

    if (result && result.success) {
        showToast(`已删除 ${result.deleted} 条记录`, 'success');
        // 刷新对应页面
        if (deleteLogTarget === 'checkin') loadHistoryData();
        else if (deleteLogTarget === 'balance') { balancePage = 1; loadBalanceHistory(); }
        else if (deleteLogTarget === 'schedule') { scheduleLogPage = 1; loadScheduleLogs(); }
    } else {
        showToast('删除失败', 'error');
    }

    closeDeleteLogModal();
}

// ─────────────────── 自定义下拉框（替代原生 select） ───────────────────

function initCustomSelects() {
    document.querySelectorAll('select').forEach(createCustomSelect);
}

function closeAllCustomDropdowns() {
    document.querySelectorAll('.custom-select-dropdown.show').forEach(d => d.classList.remove('show'));
    document.querySelectorAll('.custom-select.open').forEach(d => d.classList.remove('open'));
}

function positionDropdown(display, dropdown) {
    const rect = display.getBoundingClientRect();
    const spaceBelow = window.innerHeight - rect.bottom;

    dropdown.style.left = rect.left + 'px';
    dropdown.style.width = rect.width + 'px';
    // 先显示才能拿到真实高度
    dropdown.style.visibility = 'hidden';
    dropdown.style.display = 'block';
    const dropHeight = dropdown.offsetHeight;

    if (spaceBelow < dropHeight + 8 && rect.top > dropHeight) {
        dropdown.style.top = (rect.top - dropHeight - 4) + 'px';
    } else {
        dropdown.style.top = (rect.bottom + 4) + 'px';
    }
    dropdown.style.display = '';
    dropdown.style.visibility = '';
}

function createCustomSelect(sel) {
    if (sel.dataset.customized) return;
    sel.dataset.customized = '1';
    sel.style.display = 'none';

    const wrapper = document.createElement('div');
    wrapper.className = 'custom-select-wrapper';

    const display = document.createElement('div');
    display.className = 'custom-select';
    display.tabIndex = 0;

    const text = document.createElement('span');
    text.className = 'custom-select-text';
    const arrow = document.createElement('span');
    arrow.className = 'custom-select-arrow';
    display.appendChild(text);
    display.appendChild(arrow);

    // dropdown 挂到 body，避免被 card 的 overflow: hidden 裁剪
    const dropdown = document.createElement('div');
    dropdown.className = 'custom-select-dropdown';
    document.body.appendChild(dropdown);
    display._dropdown = dropdown;

    wrapper.appendChild(display);
    sel.parentNode.insertBefore(wrapper, sel);

    function sync() {
        const opts = sel.options;
        const selectedIdx = sel.selectedIndex;
        text.textContent = selectedIdx >= 0 && opts[selectedIdx] ? opts[selectedIdx].text : '';
        dropdown.innerHTML = '';
        for (let i = 0; i < opts.length; i++) {
            const opt = document.createElement('div');
            opt.className = 'custom-select-option' + (i === selectedIdx ? ' selected' : '');
            opt.textContent = opts[i].text;
            opt.dataset.index = i;
            opt.addEventListener('mousedown', (e) => {
                e.preventDefault();
                sel.selectedIndex = i;
                sel.dispatchEvent(new Event('change', { bubbles: true }));
                display.classList.remove('open');
                dropdown.classList.remove('show');
                sync();
            });
            dropdown.appendChild(opt);
        }
    }

    display.addEventListener('click', (e) => {
        e.stopPropagation();
        const isOpen = dropdown.classList.contains('show');
        closeAllCustomDropdowns();
        if (!isOpen) {
            display.classList.add('open');
            positionDropdown(display, dropdown);
            dropdown.classList.add('show');
        }
    });

    display.addEventListener('blur', () => {
        setTimeout(() => {
            display.classList.remove('open');
            dropdown.classList.remove('show');
        }, 150);
    });

    sync();

    const observer = new MutationObserver(sync);
    observer.observe(sel, { childList: true, subtree: true, attributes: true });

    // patch value setter，捕获 select.value = xxx 的编程赋值
    const desc = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value');
    if (desc && desc.set) {
        Object.defineProperty(sel, 'value', {
            get: desc.get,
            set(v) { desc.set.call(this, v); sync(); },
            configurable: true,
        });
    }
}

document.addEventListener('click', () => {
    document.querySelectorAll('.custom-select-dropdown.show').forEach(d => d.classList.remove('show'));
    document.querySelectorAll('.custom-select.open').forEach(d => d.classList.remove('open'));
});

// 窗口/滚动变化时重新定位已打开的 dropdown
function repositionOpenDropdowns() {
    document.querySelectorAll('.custom-select.open').forEach(display => {
        const wrapper = display.closest('.custom-select-wrapper');
        if (!wrapper) return;
        const sel = wrapper.nextElementSibling;
        if (!sel || !sel.matches('select[data-customized]')) return;
        const dropdown = display._dropdown;
        if (dropdown && dropdown.classList.contains('show')) {
            positionDropdown(display, dropdown);
        }
    });
}
window.addEventListener('resize', repositionOpenDropdowns);
window.addEventListener('scroll', repositionOpenDropdowns, true);

// ─────────────────── 初始化 ───────────────────

document.addEventListener('DOMContentLoaded', async () => {
    initNavigation();
    initCustomSelects();

    // 站点配置按钮
    document.getElementById('btn-add-provider').addEventListener('click', openProviderAddModal);
    document.getElementById('btn-edit-provider').addEventListener('click', async () => {
        if (!currentSelectedProviderId) { showToast('请先选择一个站点', 'warning'); return; }
        const providers = parseJson(await pywebview.api.get_providers());
        const p = providers.find(x => x.id === currentSelectedProviderId);
        if (p) openProviderEditModal(p);
    });
    document.getElementById('btn-delete-provider').addEventListener('click', deleteProvider);
    document.getElementById('btn-provider-cancel').addEventListener('click', closeProviderModal);
    document.getElementById('btn-provider-confirm').addEventListener('click', confirmProviderModal);
    document.getElementById('provider-modal').addEventListener('click', (e) => {
        if (e.target === e.currentTarget) closeProviderModal();
    });

    // 账号管理按钮
    document.getElementById('btn-add-account').addEventListener('click', openAddModal);
    document.getElementById('btn-edit-account').addEventListener('click', async () => {
        if (!currentSelectedAccountId) { showToast('请先选择一个账号', 'warning'); return; }
        const accounts = parseJson(await pywebview.api.get_accounts());
        const acc = accounts.find(a => a.id === currentSelectedAccountId);
        if (acc) await openEditModal(acc);
    });
    document.getElementById('btn-delete-account').addEventListener('click', deleteAccount);
    document.getElementById('btn-toggle-account').addEventListener('click', toggleAccount);

    // 模态框按钮
    document.getElementById('btn-modal-cancel').addEventListener('click', closeModal);
    document.getElementById('btn-modal-confirm').addEventListener('click', confirmModal);
    document.getElementById('account-modal').addEventListener('click', (e) => {
        if (e.target === e.currentTarget) closeModal();
    });

    // 签到按钮
    document.getElementById('btn-checkin-all').addEventListener('click', checkinAll);
    document.getElementById('btn-checkin-selected').addEventListener('click', checkinSelected);
    document.getElementById('btn-clear-log').addEventListener('click', clearLog);

    // 筛选器变化
    document.getElementById('history-account-filter').addEventListener('change', async () => {
        historyPage = 1;
        await loadHistoryData();
    });
    document.getElementById('history-status-filter').addEventListener('change', async () => {
        historyPage = 1;
        await loadHistoryData();
    });
    document.getElementById('history-page-size').addEventListener('change', async () => {
        historyPage = 1;
        await loadHistoryData();
    });
    document.getElementById('balance-account-filter').addEventListener('change', async () => {
        balancePage = 1;
        await loadBalanceHistory();
    });
    document.getElementById('balance-page-size').addEventListener('change', async () => {
        balancePage = 1;
        await loadBalanceHistory();
    });

    // 刷新按钮
    document.getElementById('btn-refresh-history').addEventListener('click', loadHistoryData);
    document.getElementById('btn-refresh-balance').addEventListener('click', () => {
        loadLatestBalances();
        loadBalanceHistory();
    });

    // 清除日志按钮
    document.getElementById('btn-delete-history-log').addEventListener('click', () => openDeleteLogModal('checkin'));
    document.getElementById('btn-delete-balance-log').addEventListener('click', () => openDeleteLogModal('balance'));
    document.getElementById('btn-delete-schedule-log').addEventListener('click', () => openDeleteLogModal('schedule'));

    // 删除日志弹窗
    document.getElementById('btn-delete-log-cancel').addEventListener('click', closeDeleteLogModal);
    document.getElementById('btn-delete-log-confirm').addEventListener('click', confirmDeleteLog);
    document.getElementById('delete-log-modal').addEventListener('click', (e) => {
        if (e.target === e.currentTarget) closeDeleteLogModal();
    });

    // 环境检测按钮
    document.getElementById('btn-env-install').addEventListener('click', installPlaywright);
    document.getElementById('btn-env-skip').addEventListener('click', closeEnvModal);

    // 定时任务按钮
    document.getElementById('btn-add-schedule').addEventListener('click', openScheduleAddModal);
    document.getElementById('btn-edit-schedule').addEventListener('click', async () => {
        if (!currentSelectedScheduleId) { showToast('请先选择一个定时任务', 'warning'); return; }
        const schedules = parseJson(await pywebview.api.get_schedules());
        const s = schedules.find(x => x.id === currentSelectedScheduleId);
        if (s) await openScheduleEditModal(s);
    });
    document.getElementById('btn-delete-schedule').addEventListener('click', deleteSchedule);
    document.getElementById('btn-toggle-schedule').addEventListener('click', toggleSchedule);
    document.getElementById('btn-run-schedule').addEventListener('click', runScheduleNow);

    // 定时任务模态框按钮
    document.getElementById('btn-schedule-cancel').addEventListener('click', closeScheduleModal);
    document.getElementById('btn-schedule-confirm').addEventListener('click', confirmScheduleModal);
    document.getElementById('schedule-modal').addEventListener('click', (e) => {
        if (e.target === e.currentTarget) closeScheduleModal();
    });

    // cron 输入框：实时刷新预览
    document.getElementById('cron-custom').addEventListener('input', updateCronPreview);

    // 账号 全选 / 全不选 快捷按钮
    document.getElementById('btn-acc-all').addEventListener('click', (e) => {
        e.preventDefault();
        document.querySelectorAll('#schedule-accounts input[type="checkbox"]').forEach(cb => cb.checked = true);
    });
    document.getElementById('btn-acc-none').addEventListener('click', (e) => {
        e.preventDefault();
        document.querySelectorAll('#schedule-accounts input[type="checkbox"]').forEach(cb => cb.checked = false);
    });

    // 执行历史筛选
    document.getElementById('schedule-log-filter').addEventListener('change', async () => {
        scheduleLogPage = 1;
        await loadScheduleLogs();
    });
    document.getElementById('schedule-log-page-size').addEventListener('change', async () => {
        scheduleLogPage = 1;
        await loadScheduleLogs();
    });
    document.getElementById('btn-refresh-schedule-log').addEventListener('click', () => loadScheduleLogs());

    // 执行日志详情弹窗：关闭按钮 + 点击遮罩关闭
    document.getElementById('btn-schedule-log-close').addEventListener('click', closeScheduleLogDetail);
    document.getElementById('schedule-log-modal').addEventListener('click', (e) => {
        if (e.target.id === 'schedule-log-modal') closeScheduleLogDetail();
    });

    // 等待 API 就绪后检测环境，再加载首页
    await waitForApi();
    await checkEnvironment();

    // 初始化按钮禁用状态
    updateAccountButtons();
    updateProviderButtons();
    updateScheduleButtons();

    // 主题切换按钮
    updateThemeIcon(getThemeMode());
    document.getElementById('theme-toggle').addEventListener('click', () => {
        const current = getThemeMode();
        const next = current === 'auto' ? 'dark' : current === 'dark' ? 'light' : 'auto';
        applyTheme(next);
    });

    // 标题栏窗口控制
    const btnMax = document.getElementById('btn-maximize');
    async function toggleMaximize() {
        const result = parseJson(await pywebview.api.toggle_maximize());
        btnMax.textContent = result && result.maximized ? '❐' : '□';
    }
    document.getElementById('btn-minimize').addEventListener('click', () => pywebview.api.minimize());
    btnMax.addEventListener('click', toggleMaximize);
    document.getElementById('btn-close').addEventListener('click', () => pywebview.api.close());
    document.querySelector('.title-bar').addEventListener('dblclick', toggleMaximize);

    loadCheckinAccounts();
});

// ─────────────────── 环境检测 ───────────────────

async function checkEnvironment() {
    const result = parseJson(await pywebview.api.check_playwright());

    // 系统浏览器可用，短暂提示后关闭
    if (result.edge && result.edge.found) {
//        document.getElementById('env-status').textContent =
//            `已检测到系统 ${result.edge.browser} 浏览器，签到功能可用。\n路径: ${result.edge.path}`;
//        document.getElementById('env-modal').classList.remove('hidden');
//        setTimeout(closeEnvModal, 1500);
        return;
    }

    // 浏览器未找到但 Playwright Chromium 已安装，直接通过
    if (result.installed) return;

    // 都不可用，提示下载
    document.getElementById('env-status').textContent = '未检测到 Edge 或 Chrome 浏览器，且 Playwright Chromium 未安装。签到功能需要下载浏览器内核（约 180MB）。';
    document.getElementById('btn-env-install').style.display = '';
    document.getElementById('btn-env-skip').style.display = '';
    document.getElementById('env-modal').classList.remove('hidden');
}

async function installPlaywright() {
    document.getElementById('btn-env-install').disabled = true;
    document.getElementById('btn-env-install').textContent = '下载中...';
    document.getElementById('btn-env-skip').style.display = 'none';
    document.getElementById('env-log').style.display = '';
    document.getElementById('env-status').textContent = '正在下载 Chromium 浏览器...';
    await pywebview.api.install_playwright();
}

window.appendEnvLog = function(message) {
    const logArea = document.getElementById('env-log');
    logArea.textContent += message + '\n';
    logArea.scrollTop = logArea.scrollHeight;
};

window.onEnvInstallDone = function(success) {
    const status = document.getElementById('env-status');
    if (success) {
        status.textContent = 'Chromium 安装成功！可以正常使用签到功能了。';
        setTimeout(closeEnvModal, 1500);
    } else {
        status.textContent = '安装失败，请手动执行: playwright install chromium';
        document.getElementById('btn-env-install').disabled = false;
        document.getElementById('btn-env-install').textContent = '重试';
        document.getElementById('btn-env-skip').style.display = '';
    }
};

function closeEnvModal() {
    document.getElementById('env-modal').classList.add('hidden');
}

