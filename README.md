# Ayo Finanças

Controle de gastos familiar com a essência e sabedoria da cultura negra. Inclui importação de planilhas Excel/CSV, dados isolados por conta, análise inteligente com IA (Groq, OpenAI, Google Gemini) e interface inspirada no clássico livro de caixa em papel.

---

## 🚀 Rodar Localmente

1. Copie `.env.example` para `.env`:
   ```bash
   cp .env.example .env
   ```
2. Execute com Docker Compose:
   ```bash
   docker compose up --build
   ```
3. Abra `http://localhost:8000` no seu navegador.

---

## 🌐 Deploy Gratuito no Render.com

Para colocar o sistema online gratuitamente acessível do seu celular:

### 1. Enviar o projeto para o GitHub
Se você ainda não enviou o código para o seu GitHub, rode os comandos no terminal:
```bash
git init
git add .
git commit -m "Inicializando Livro-caixa"
git branch -M main
git remote add origin https://github.com/SEU_USUARIO/livro-caixa.git
git push -u origin main
```

### 2. Criar o Banco PostgreSQL no Render
1. Acesse [render.com](https://render.com) e clique em **New +** > **PostgreSQL**.
2. Nomeie como `livro-caixa-db` e selecione o plano **Free**.
3. Copie o valor do campo **Internal Database URL**.

### 3. Criar o Web Service no Render
1. Clique em **New +** > **Web Service**.
2. Conecte o repositório `livro-caixa` do seu GitHub.
3. Escolha o Runtime **Docker** e o plano **Free**.
4. Em **Environment Variables**, adicione:
   - `DATABASE_URL`: URL do PostgreSQL copiada no passo anterior (usando `postgresql://`).
   - `JWT_SECRET`: Uma senha longa secreta.
   - `ENCRYPTION_KEY`: Chave Fernet de 32 bytes (`python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`).
   - `GROQ_MODEL`: `llama-3.1-8b-instant`
5. Clique em **Create Web Service**.

---

## 📊 Como Importar Planilhas

Escolha uma planilha `.xlsx` ou `.csv` e use os cabeçalhos: `Descrição`, `Valor`, `Seção`, `Categoria` e, opcionalmente, `Vencimento`. Valores em formato brasileiro como `R$ 1.234,56` são aceitos automaticamente.

---

## 🔒 Segurança

- Senhas usam hash `bcrypt`; a autenticação utiliza tokens JWT.
- Toda rota financeira isola rigorosamente os dados por usuário autenticado.
- A chave de IA é criptografada no banco com `ENCRYPTION_KEY` via Fernet e nunca é retornada para o navegador.

---

## 🤖 Integração com IA (Financial Advisor)

Cada usuário informa sua própria chave em **Configurar IA**. O sistema suporta:
- **Groq**: Modelo padrão `llama-3.1-8b-instant`.
- **OpenAI**: Modelos `gpt-4o`, `gpt-4o-mini`.
- **Google Gemini**: Modelo `gemini-1.5-flash`.
