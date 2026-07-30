// Livro-caixa Dashboard Engine - Classic Ledger Style
const $ = (selector) => document.querySelector(selector);
const $$ = (selector) => document.querySelectorAll(selector);

let token = localStorage.getItem('token');
let currentPeriodId = null;
let periodsList = [];
let periodTransactions = [];
let activeEntryType = 'expense';
let currentStatusFilter = 'all';
let currentSearchTerm = '';

let flowChartInstance = null;
let categoryChartInstance = null;

const MONTH_NAMES = ['JAN', 'FEV', 'MAR', 'ABR', 'MAI', 'JUN', 'JUL', 'AGO', 'SET', 'OUT', 'NOV', 'DEZ'];

if (!token) {
  location.href = '/';
}

async function apiCall(path, options = {}) {
  const headers = {
    Authorization: `Bearer ${token}`,
    ...(options.body ? { 'Content-Type': 'application/json' } : {}),
    ...(options.headers || {})
  };

  const response = await fetch('/api' + path, { ...options, headers });
  const data = await response.json().catch(() => ({}));

  if (response.status === 401) {
    localStorage.removeItem('token');
    location.href = '/';
    throw new Error('Sessão encerrada.');
  }

  if (!response.ok) {
    throw new Error(data.detail || 'Não foi possível concluir.');
  }

  return data;
}

function formatCash(num) {
  return new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' }).format(num || 0);
}

function safeHtml(str) {
  return String(str || '').replace(/[&<>'"]/g, (c) => ({
    '&': '&amp;',
    '<': '&lt;',
    '>': '&gt;',
    "'": '&#39;',
    '"': '&quot;'
  }[c]));
}

function parseBrl(val) {
  if (!val) return 0;
  const cleaned = String(val).replace(/[^0-9,.-]/g, '').replace(/\./g, '').replace(',', '.');
  return Number(cleaned) || 0;
}

function showNotice(msg) {
  const el = $('#message');
  if (!el) return;
  el.textContent = msg;
  setTimeout(() => { el.textContent = ''; }, 4000);
}

function groupBySection(items) {
  return items.reduce((acc, item) => {
    const sec = item.section || 'Outros';
    (acc[sec] = acc[sec] || []).push(item);
    return acc;
  }, {});
}

document.addEventListener('DOMContentLoaded', () => {
  setupEventListeners();
  loadPeriods();
  checkAiSettings();
});

function setupEventListeners() {
  $('#logoutBtn').onclick = () => {
    localStorage.removeItem('token');
    location.href = '/';
  };

  // Add Entry Buttons
  $$('[data-add]').forEach((btn) => {
    btn.onclick = () => {
      activeEntryType = btn.dataset.add;
      $('#entryTitle').textContent = activeEntryType === 'income' ? 'Adicionar receita' : 'Adicionar despesa';
      $('#entryDialog').showModal();
    };
  });

  $('#cancelEntryBtn').onclick = (e) => {
    e.preventDefault();
    $('#entryDialog').close();
  };

  $('#entryForm').onsubmit = async (e) => {
    e.preventDefault();
    if (!currentPeriodId) return;

    try {
      await apiCall(`/periods/${currentPeriodId}/transactions`, {
        method: 'POST',
        body: JSON.stringify({
          description: $('#newDescription').value.trim(),
          section: $('#newCategory').value.trim(),
          amount: parseBrl($('#newAmount').value),
          entry_type: activeEntryType
        })
      });

      $('#entryDialog').close();
      $('#newDescription').value = '';
      $('#newCategory').value = '';
      $('#newAmount').value = '';
      showNotice('Lançamento adicionado.');
      await reloadPeriodData();
    } catch (err) {
      alert(err.message);
    }
  };

  // Search & Filter
  if ($('#searchInput')) {
    $('#searchInput').oninput = (e) => {
      currentSearchTerm = e.target.value.toLowerCase().trim();
      renderTransactionsTable();
    };
  }

  $$('.filter-btn').forEach((btn) => {
    btn.onclick = () => {
      $$('.filter-btn').forEach((b) => b.classList.remove('active'));
      btn.classList.add('active');
      currentStatusFilter = btn.dataset.filter;
      renderTransactionsTable();
    };
  });

  // Import Planilha
  $('#fileImportInput').onchange = async (e) => {
    const file = e.target.files[0];
    if (!file) return;

    const now = new Date();
    const formData = new FormData();
    formData.append('file', file);

    showNotice('Importando planilha…');
    try {
      const res = await fetch(`/api/imports?year=${now.getFullYear()}&month=${now.getMonth() + 1}`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${token}` },
        body: formData
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || 'Erro na importação.');

      showNotice(`Sucesso! ${data.rows_imported} lançamentos importados.`);
      currentPeriodId = data.period_id;
      await loadPeriods();
    } catch (err) {
      alert(err.message);
    } finally {
      e.target.value = '';
    }
  };

  // AI Modal
  const updateAiHelpText = (provider) => {
    const helpEl = $('#aiHelpText');
    if (!helpEl) return;
    if (provider === 'groq') {
      helpEl.innerHTML = 'Obtenha sua chave grátis e sem cartão em: <a href="https://console.groq.com/keys" target="_blank" style="color:var(--rust); font-weight:bold;">console.groq.com/keys</a>';
    } else if (provider === 'gemini') {
      helpEl.innerHTML = 'Obtenha sua chave grátis no Google AI Studio: <a href="https://aistudio.google.com/app/apikey" target="_blank" style="color:var(--rust); font-weight:bold;">aistudio.google.com</a>';
    } else if (provider === 'openai') {
      helpEl.innerHTML = 'Obtenha sua chave no painel da OpenAI: <a href="https://platform.openai.com/api-keys" target="_blank" style="color:var(--rust); font-weight:bold;">platform.openai.com/api-keys</a>';
    }
  };

  $('#aiSettingsBtn').onclick = () => {
    updateAiHelpText($('#aiProviderSelect').value);
    $('#settingsDialog').showModal();
  };

  $('#cancelSettingsBtn').onclick = (e) => {
    e.preventDefault();
    $('#settingsDialog').close();
  };

  $('#aiProviderSelect').onchange = (e) => {
    const provider = e.target.value;
    const modelInput = $('#aiModelInput');
    if (provider === 'groq') modelInput.value = 'llama-3.1-8b-instant';
    else if (provider === 'openai') modelInput.value = 'gpt-4o-mini';
    else if (provider === 'gemini') modelInput.value = 'gemini-1.5-flash';
    updateAiHelpText(provider);
  };

  $('#aiForm').onsubmit = async (e) => {
    e.preventDefault();
    const provider = $('#aiProviderSelect').value;
    const model = $('#aiModelInput').value.trim();
    const apiKey = $('#aiApiKeyInput').value.trim();

    try {
      await apiCall('/settings/ai', {
        method: 'PUT',
        body: JSON.stringify({ provider, model, api_key: apiKey })
      });
      $('#settingsDialog').close();
      showNotice('Configuração de IA salva.');
      checkAiSettings();
    } catch (err) {
      alert(err.message);
    }
  };

  // Feedback Modal
  if ($('#feedbackBtn')) {
    $('#feedbackBtn').onclick = () => $('#feedbackDialog').showModal();
  }
  if ($('#cancelFeedbackBtn')) {
    $('#cancelFeedbackBtn').onclick = (e) => {
      e.preventDefault();
      $('#feedbackDialog').close();
    };
  }
  if ($('#feedbackForm')) {
    $('#feedbackForm').onsubmit = async (e) => {
      e.preventDefault();
      const msg = $('#feedbackText').value.trim();
      if (!msg) return;
      try {
        const res = await apiCall('/feedback', {
          method: 'POST',
          body: JSON.stringify({ message: msg })
        });
        $('#feedbackDialog').close();
        $('#feedbackText').value = '';
        showNotice(res.message || 'Obrigado pelo feedback!');
      } catch (err) {
        alert(err.message);
      }
    };
  }

  // Toggle Charts
  if ($('#showChartsBtn')) {
    $('#showChartsBtn').onclick = () => {
      const sec = $('#chartSection');
      sec.style.display = sec.style.display === 'none' ? 'block' : 'none';
      if (sec.style.display === 'block') renderCharts();
    };
  }
  if ($('#toggleCharts')) {
    $('#toggleCharts').onclick = () => {
      $('#chartSection').style.display = 'none';
    };
  }

  // Analyze Button
  $('#analyzeBtn').onclick = async () => {
    const btn = $('#analyzeBtn');
    btn.disabled = true;
    showNotice('Análise iniciada. Consultando IA…');
    $('#insightsText').textContent = 'Preparando análise com o histórico completo…';

    try {
      const res = await apiCall('/insights', {
        method: 'POST',
        body: JSON.stringify({ period_id: currentPeriodId })
      });
      $('#insightsText').textContent = res.content || 'Não foi possível concluir a análise.';
    } catch (err) {
      $('#insightsText').textContent = err.message;
    } finally {
      btn.disabled = false;
    }
  };
}

async function checkAiSettings() {
  try {
    const me = await apiCall('/me');
    $('#aiStatusNote').textContent = me.has_groq_key
      ? 'Chave de IA já cadastrada para esta conta.'
      : 'Nenhuma chave de IA cadastrada.';
  } catch (e) {}
}

async function loadPeriods() {
  try {
    periodsList = await apiCall('/periods');
    periodsList.sort((a, b) => a.year - b.year || a.month - b.month);

    if (!periodsList.length) return;

    if (!currentPeriodId) {
      currentPeriodId = periodsList[0].id;
    }

    const tabsContainer = $('#monthTabs');
    tabsContainer.innerHTML = periodsList.map((p) => `
      <button class="month-tab ${p.id === currentPeriodId ? 'active' : ''}" data-period="${p.id}">
        ${MONTH_NAMES[p.month - 1]} ${p.year}
      </button>
    `).join('');

    $$('[data-period]').forEach((btn) => {
      btn.onclick = () => {
        currentPeriodId = Number(btn.dataset.period);
        loadPeriods();
        reloadPeriodData();
      };
    });

    await reloadPeriodData();
  } catch (err) {
    console.error(err);
  }
}

async function reloadPeriodData() {
  if (!currentPeriodId) return;

  try {
    const data = await apiCall(`/periods/${currentPeriodId}`);
    periodTransactions = data.transactions || [];

    updateMetricsSummary();
    renderTransactionsTable();
    if ($('#chartSection') && $('#chartSection').style.display !== 'none') {
      renderCharts();
    }
    loadLatestInsight();
  } catch (err) {
    console.error(err);
  }
}

function updateMetricsSummary() {
  const incomes = periodTransactions.filter((t) => t.entry_type === 'income');
  const expenses = periodTransactions.filter((t) => t.entry_type !== 'income');

  const totalIncome = incomes.reduce((acc, t) => acc + Number(t.amount), 0);
  const totalExpense = expenses.reduce((acc, t) => acc + Number(t.amount), 0);
  const committedPct = totalIncome > 0 ? Math.round((totalExpense / totalIncome) * 100) : 0;

  $('#incomeTotal').textContent = formatCash(totalIncome);
  $('#expenseTotal').textContent = formatCash(totalExpense);
  $('#incomeCount').textContent = `${incomes.length} itens`;
  $('#expenseCount').textContent = `${expenses.length} itens · ${Object.keys(groupBySection(expenses)).length} categorias`;
  $('#committed').textContent = `${committedPct}%`;
}

function renderCharts() {
  const incomes = periodTransactions.filter((t) => t.entry_type === 'income');
  const expenses = periodTransactions.filter((t) => t.entry_type !== 'income');

  const totalIncome = incomes.reduce((acc, t) => acc + Number(t.amount), 0);
  const totalExpense = expenses.reduce((acc, t) => acc + Number(t.amount), 0);

  const ctxFlow = $('#flowChart')?.getContext('2d');
  if (ctxFlow) {
    if (flowChartInstance) flowChartInstance.destroy();
    flowChartInstance = new Chart(ctxFlow, {
      type: 'bar',
      data: {
        labels: ['Receitas', 'Despesas'],
        datasets: [{
          data: [totalIncome, totalExpense],
          backgroundColor: ['#234d3b', '#b75c3f']
        }]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { display: false } }
      }
    });
  }

  const ctxCategory = $('#categoryChart')?.getContext('2d');
  if (ctxCategory) {
    if (categoryChartInstance) categoryChartInstance.destroy();

    const grouped = groupBySection(expenses);
    const labels = Object.keys(grouped);
    const dataValues = labels.map((cat) => grouped[cat].reduce((acc, t) => acc + Number(t.amount), 0));

    categoryChartInstance = new Chart(ctxCategory, {
      type: 'doughnut',
      data: {
        labels: labels.length ? labels : ['Sem dados'],
        datasets: [{
          data: dataValues.length ? dataValues : [1],
          backgroundColor: ['#234d3b', '#b75c3f', '#9ba68e', '#183a2d', '#d97706', '#2563eb', '#7c3aed']
        }]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { position: 'bottom' } }
      }
    });
  }
}

function renderTransactionsTable() {
  let items = periodTransactions;

  if (currentSearchTerm) {
    items = items.filter((t) =>
      t.description.toLowerCase().includes(currentSearchTerm) ||
      (t.section || '').toLowerCase().includes(currentSearchTerm)
    );
  }

  if (currentStatusFilter === 'pending') {
    items = items.filter((t) => !t.is_paid);
  } else if (currentStatusFilter === 'paid') {
    items = items.filter((t) => t.is_paid);
  }

  const incomes = items.filter((t) => t.entry_type === 'income');
  const expenses = items.filter((t) => t.entry_type !== 'income');

  // Income Rows
  const incomeTbody = $('#incomeRows');
  if (!incomes.length) {
    incomeTbody.innerHTML = `<tr><td colspan="4" class="empty">Nenhuma receita neste mês.</td></tr>`;
  } else {
    incomeTbody.innerHTML = incomes.map((t) => `
      <tr data-id="${t.id}" data-kind="receita">
        <td><span class="tx-title">${safeHtml(t.description)}</span></td>
        <td><button class="category-btn" data-edit="section">${safeHtml(t.section)}</button></td>
        <td style="text-align:right;"><button class="amount-btn" data-edit="amount">${formatCash(t.amount)}</button></td>
        <td><button class="delete-btn" data-action="delete">×</button></td>
      </tr>
    `).join('');
  }

  // Expense Rows
  const expenseTbody = $('#expenseRows');
  if (!expenses.length) {
    expenseTbody.innerHTML = `<tr><td colspan="5" class="empty">Nenhuma despesa neste mês.</td></tr>`;
  } else {
    const grouped = groupBySection(expenses);
    let html = '';

    Object.entries(grouped).forEach(([catName, rows], idx) => {
      const catTotal = rows.reduce((acc, r) => acc + Number(r.amount), 0);
      html += `
        <tr class="category-row cat-${idx % 5}">
          <td colspan="5">
            ${safeHtml(catName)}
            <span class="category-total">${formatCash(catTotal)}</span>
          </td>
        </tr>
      `;

      rows.forEach((t) => {
        html += `
          <tr data-id="${t.id}" data-kind="despesa" class="tx-row ${t.is_paid ? 'paid' : ''}">
            <td><input type="checkbox" class="checkbox pay" data-action="toggle-paid" ${t.is_paid ? 'checked' : ''}></td>
            <td><span class="tx-title">${safeHtml(t.description)}</span></td>
            <td><button class="category-btn" data-edit="section">${safeHtml(t.section)}</button></td>
            <td style="text-align:right;"><button class="amount-btn" data-edit="amount">${formatCash(t.amount)}</button></td>
            <td><button class="delete-btn" data-action="delete">×</button></td>
          </tr>
        `;
      });
    });

    expenseTbody.innerHTML = html;
  }

  bindTableInteractions();
}

function bindTableInteractions() {
  $$('[data-action="toggle-paid"]').forEach((chk) => {
    chk.onchange = async (e) => {
      const tr = e.target.closest('tr');
      const id = tr.dataset.id;
      try {
        await apiCall(`/transactions/${id}`, {
          method: 'PATCH',
          body: JSON.stringify({ is_paid: e.target.checked })
        });
        await reloadPeriodData();
      } catch (err) {
        alert(err.message);
      }
    };
  });

  $$('[data-action="delete"]').forEach((btn) => {
    btn.onclick = async (e) => {
      const tr = e.target.closest('tr');
      const id = tr.dataset.id;
      const kind = tr.dataset.kind || 'lançamento';
      if (!confirm(`Deseja remover ${kind}?`)) return;

      try {
        await apiCall(`/transactions/${id}`, { method: 'DELETE' });
        showNotice('Lançamento removido.');
        await reloadPeriodData();
      } catch (err) {
        alert(err.message);
      }
    };
  });

  $$('[data-edit]').forEach((element) => {
    element.onclick = (e) => {
      const btn = e.currentTarget;
      const field = btn.dataset.edit;
      const tr = btn.closest('tr');
      const id = tr.dataset.id;

      const currentVal = field === 'amount' ? btn.textContent.replace(/[^0-9,]/g, '') : btn.textContent;
      const input = document.createElement('input');
      input.type = 'text';
      input.value = currentVal;
      input.style.width = '90px';

      btn.replaceWith(input);
      input.focus();

      let isSaved = false;
      const saveEdit = async () => {
        if (isSaved) return;
        isSaved = true;

        const newVal = field === 'amount' ? parseBrl(input.value) : input.value.trim();
        if (!newVal && field === 'section') {
          await reloadPeriodData();
          return;
        }

        try {
          await apiCall(`/transactions/${id}`, {
            method: 'PATCH',
            body: JSON.stringify({ [field]: newVal })
          });
          await reloadPeriodData();
        } catch (err) {
          alert(err.message);
          await reloadPeriodData();
        }
      };

      input.onblur = saveEdit;
      input.onkeydown = (ev) => ev.key === 'Enter' && saveEdit();
    };
  });
}

async function loadLatestInsight() {
  if (!currentPeriodId) return;
  try {
    const insights = await apiCall(`/insights?period_id=${currentPeriodId}`);
    if (insights && insights.length > 0 && insights[0].content) {
      $('#insightsText').textContent = insights[0].content;
    } else {
      $('#insightsText').textContent = 'Ainda não há análise para este mês.';
    }
  } catch (e) {}
}
