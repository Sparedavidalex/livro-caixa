const $ = (s) => document.querySelector(s);
const $$ = (s) => document.querySelectorAll(s);
const token = localStorage.getItem('token');

if (!token) location.href = '/';

function formatCash(n) {
  return new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' }).format(n || 0);
}

function parseBrl(val) {
  if (!val) return 0;
  return Number(String(val).replace(/[^0-9,.-]/g, '').replace(/\./g, '').replace(',', '.')) || 0;
}

async function apiCall(path, options = {}) {
  const headers = {
    Authorization: `Bearer ${token}`,
    ...(options.body ? { 'Content-Type': 'application/json' } : {})
  };
  const res = await fetch('/api' + path, { ...options, headers });
  const data = await res.json().catch(() => ({}));

  if (res.status === 401) {
    localStorage.removeItem('token');
    location.href = '/';
    throw new Error('Sessão expirada.');
  }
  if (!res.ok) throw new Error(data.detail || 'Erro na operação.');
  return data;
}

document.addEventListener('DOMContentLoaded', () => {
  loadGoals();

  if ($('#newGoalBtn')) $('#newGoalBtn').onclick = () => openGoalModal();

  $$('[data-preset]').forEach((btn) => {
    btn.onclick = () => openGoalModal(btn.dataset.preset, btn.dataset.target);
  });

  if ($('#cancelGoalBtn')) {
    $('#cancelGoalBtn').onclick = (e) => {
      e.preventDefault();
      $('#goalDialog').close();
    };
  }

  if ($('#goalForm')) {
    $('#goalForm').onsubmit = async (e) => {
      e.preventDefault();
      try {
        await apiCall('/goals', {
          method: 'POST',
          body: JSON.stringify({
            title: $('#goalTitle').value.trim(),
            target_amount: parseBrl($('#goalTarget').value),
            current_amount: parseBrl($('#goalCurrent').value),
            target_date: $('#goalDate').value || null
          })
        });
        $('#goalDialog').close();
        $('#goalTitle').value = '';
        $('#goalTarget').value = '';
        $('#goalCurrent').value = '';
        $('#goalDate').value = '';
        await loadGoals();
      } catch (err) {
        alert(err.message);
      }
    };
  }
});

function openGoalModal(title = '', target = '') {
  $('#goalTitle').value = title;
  $('#goalTarget').value = target ? formatCash(target) : '';
  $('#goalCurrent').value = '';
  $('#goalDate').value = '';
  $('#goalDialog').showModal();
}

async function loadGoals() {
  try {
    const goals = await apiCall('/goals');
    const container = $('#goalsList');

    if (!goals.length) {
      container.innerHTML = `<p class="empty">Nenhuma meta criada ainda.</p>`;
      return;
    }

    container.innerHTML = goals.map((g) => {
      const target = Number(g.target_amount);
      const current = Number(g.current_amount);
      const pct = Math.min(100, Math.round((current / target) * 100));
      const remaining = Math.max(0, target - current);

      return `
        <article class="card" data-id="${g.id}">
          <div class="section-title">
            <h2>${g.title}</h2>
            <button class="outline delete-goal" data-action="delete">×</button>
          </div>
          <p><strong>${formatCash(current)}</strong> de ${formatCash(target)} · ${pct}%</p>
          <div class="goal-progress">
            <div class="goal-progress-fill" style="width: ${pct}%;"></div>
          </div>
          <p>Faltam <strong>${formatCash(remaining)}</strong> ${g.target_date ? 'até ' + new Date(g.target_date + 'T12:00:00').toLocaleDateString('pt-BR') : ''}.</p>
          <div style="margin-top:14px;">
            <button class="outline" data-action="update">Atualizar valor guardado</button>
            <button data-action="analyze">✦ Analisar meta</button>
          </div>
          <div class="insight-box" id="insight-${g.id}" style="display:none; margin-top:12px;"></div>
        </article>
      `;
    }).join('');

    bindGoalActions();
  } catch (err) {
    console.error(err);
  }
}

function bindGoalActions() {
  $$('[data-action="delete"]').forEach((btn) => {
    btn.onclick = async (e) => {
      const id = e.target.closest('[data-id]').dataset.id;
      if (!confirm('Deseja remover esta meta?')) return;
      try {
        await apiCall(`/goals/${id}`, { method: 'DELETE' });
        await loadGoals();
      } catch (err) { alert(err.message); }
    };
  });

  $$('[data-action="update"]').forEach((btn) => {
    btn.onclick = async (e) => {
      const id = e.target.closest('[data-id]').dataset.id;
      const val = prompt('Quanto já está reservado para esta meta?');
      if (val === null) return;
      try {
        await apiCall(`/goals/${id}`, {
          method: 'PATCH',
          body: JSON.stringify({ current_amount: parseBrl(val) })
        });
        await loadGoals();
      } catch (err) { alert(err.message); }
    };
  });

  $$('[data-action="analyze"]').forEach((btn) => {
    btn.onclick = async (e) => {
      const card = e.target.closest('[data-id]');
      const id = card.dataset.id;
      const box = $(`#insight-${id}`);
      box.style.display = 'block';
      box.textContent = 'Analisando a meta…';

      try {
        const res = await apiCall(`/goals/${id}/analysis`, { method: 'POST' });
        box.textContent = res.content || 'Não foi possível analisar esta meta.';
      } catch (err) {
        box.textContent = 'Erro ao consultar IA: ' + err.message;
      }
    };
  });
}
