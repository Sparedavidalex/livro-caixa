const $ = (selector) => document.querySelector(selector);
const messageEl = $('#message');

// Redirect to dashboard if token exists
if (localStorage.getItem('token')) {
  location.href = '/dashboard';
}

async function postAuth(endpoint, data) {
  const response = await fetch(`/api/auth/${endpoint}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data)
  });

  const resData = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(resData.detail || 'Não foi possível concluir a ação.');
  }

  return resData;
}

async function handleAuth(action) {
  messageEl.style.color = 'var(--danger)';
  messageEl.textContent = '';

  const email = $('#email').value.trim();
  const password = $('#password').value;

  if (!email || password.length < 8) {
    messageEl.textContent = 'Informe um e-mail válido e uma senha com pelo menos 8 caracteres.';
    return;
  }

  try {
    const data = await postAuth(action, { email, password });
    if (data.access_token) {
      localStorage.setItem('token', data.access_token);
      location.href = '/dashboard';
    }
  } catch (err) {
    messageEl.textContent = err.message;
  }
}

const loginBtn = $('#login') || $('#loginBtn');
const registerBtn = $('#register') || $('#registerBtn');
const forgotBtn = $('#forgot') || $('#forgotBtn');

if (loginBtn) loginBtn.onclick = () => handleAuth('login');
if (registerBtn) registerBtn.onclick = () => handleAuth('register');

if (forgotBtn) {
  forgotBtn.onclick = async () => {
    const email = $('#email').value.trim();
    if (!email) {
      messageEl.style.color = 'var(--warning)';
      messageEl.textContent = 'Digite seu e-mail acima e clique em "Esqueci minha senha" novamente.';
      return;
    }

    try {
      const res = await postAuth('forgot-password', { email });
      messageEl.style.color = 'var(--success)';
      messageEl.textContent = res.message;
    } catch (err) {
      messageEl.style.color = 'var(--danger)';
      messageEl.textContent = err.message;
    }
  };
}
