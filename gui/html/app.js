/**
 * AnyRouter Check-Pro 前端交互逻辑
 * 通过 pywebview.api 调用 Python 后端 API
 */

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

// ─────────────────── 全局状态 ───────────────────

let currentSelectedAccountId = null;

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
        case 'balance': loadBalances(); break;
    }
}

// ─────────────────── 账号管理 ───────────────────

async function loadAccounts() {
    const data = parseJson(await pywebview.api.get_accounts());
    const tbody = document.querySelector('#account-table tbody');
    tbody.innerHTML = '';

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
        });
        tr.addEventListener('dblclick', () => openEditModal(acc));
        tbody.appendChild(tr);
    });
}

// ─────────────────── 账号模态框 ───────────────────

function openAddModal() {
    document.getElementById('modal-title').textContent = '添加账号';
    document.getElementById('account-id').value = '';
    document.getElementById('account-name').value = '';
    document.getElementById('account-provider').value = 'anyrouter';
    document.getElementById('account-api-user').value = '';
    document.getElementById('account-cookies').value = '';
    document.getElementById('account-modal').classList.remove('hidden');
}

function openEditModal(acc) {
    document.getElementById('modal-title').textContent = '编辑账号';
    document.getElementById('account-id').value = acc.id;
    document.getElementById('account-name').value = acc.name || '';
    document.getElementById('account-provider').value = acc.provider || 'anyrouter';
    document.getElementById('account-api-user').value = acc.api_user || '';
    document.getElementById('account-cookies').value = acc.cookies || '';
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
        alert('请先选择一个账号');
        return;
    }
    if (!confirm('确定要删除该账号吗？关联的签到日志和余额记录也会一并删除。')) return;
    await pywebview.api.delete_account(currentSelectedAccountId);
    currentSelectedAccountId = null;
    loadAccounts();
}

async function toggleAccount() {
    if (!currentSelectedAccountId) {
        alert('请先选择一个账号');
        return;
    }
    await pywebview.api.toggle_account(currentSelectedAccountId);
    loadAccounts();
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
        alert('请先勾选要签到的账号');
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
    const pageSize = getHistoryPageSize();
    const result = parseJson(await pywebview.api.get_checkin_logs(filter, String(historyPage), String(pageSize)));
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

async function loadBalances() {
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
    const data = parseJson(await pywebview.api.get_balance_records(filter));
    const tbody = document.querySelector('#balance-history-table tbody');
    tbody.innerHTML = '';

    if (data.length === 0) {
        tbody.innerHTML = '<tr><td colspan="5" class="empty-state">暂无余额记录</td></tr>';
        return;
    }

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

// ─────────────────── 公共辅助 ───────────────────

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

// ─────────────────── 初始化 ───────────────────

document.addEventListener('DOMContentLoaded', async () => {
    initNavigation();

    // 账号管理按钮
    document.getElementById('btn-add-account').addEventListener('click', openAddModal);
    document.getElementById('btn-edit-account').addEventListener('click', () => {
        if (!currentSelectedAccountId) { alert('请先选择一个账号'); return; }
        const row = document.querySelector(`#account-table tr[data-id="${currentSelectedAccountId}"]`);
        if (row) {
            const cells = row.querySelectorAll('td');
            openEditModal({
                id: currentSelectedAccountId,
                name: cells[1].textContent,
                provider: cells[2].textContent,
            });
        }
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
    document.getElementById('history-page-size').addEventListener('change', async () => {
        historyPage = 1;
        await loadHistoryData();
    });
    document.getElementById('balance-account-filter').addEventListener('change', loadBalanceHistory);

    // 刷新按钮
    document.getElementById('btn-refresh-history').addEventListener('click', loadHistoryData);
    document.getElementById('btn-refresh-balance').addEventListener('click', () => {
        loadLatestBalances();
        loadBalanceHistory();
    });

    // 环境检测按钮
    document.getElementById('btn-env-install').addEventListener('click', installPlaywright);
    document.getElementById('btn-env-skip').addEventListener('click', closeEnvModal);

    // 等待 API 就绪后检测环境，再加载首页
    await waitForApi();
    await checkEnvironment();
    loadAccounts();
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

