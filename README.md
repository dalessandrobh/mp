# Affiliate Intelligence & Automation Platform

Plataforma que gerencia de forma autônoma um portfólio de produtos de afiliado
(Shopee, Amazon, Mercado Livre), do descobrimento à decisão de investimento.

- `ARCHITECTURE.md` — especificação (fonte da verdade)
- `PLANNING.md` — plano técnico, schema e roadmap
- `VALIDATION_STATUS.md` — status de validação das APIs externas
- `docs/shopee_api_schema_reference.md` — referência completa da API Shopee

## Trilhos de segurança

Três invariantes garantidos por código **e** por schema:

1. Nada muda o estado de um produto fora de `domain/state_machine.py`.
2. Nada cria estrutura no Meta fora de `services/ads_gateway.py`.
3. Nada aloca orçamento fora de `services/budget_guard.py`.

Campanhas são **sempre** criadas com status `PAUSED` — a ativação é manual no
Gerenciador do Meta. A constraint `campaigns_must_be_created_paused` grava essa
regra no banco, não apenas na aplicação.

## Rodando local

```bash
cp .env.example .env          # ajuste o que precisar
docker compose up -d postgres
cd backend
pip install -e ".[dev]"
alembic upgrade head          # cria o schema + seeds de parâmetros
uvicorn app.main:app --reload
```

API em `http://localhost:8000`, docs em `/docs`, health em `/api/v1/health`.

Com `MOCK_MARKETPLACE=true` e `MOCK_ADS=true` (default) nenhum sistema externo
é tocado — a plataforma roda inteira contra adapters de mock.

### Dashboard

```bash
cd frontend
npm install
npm run dev
```

Em `http://localhost:5173`. Se o backend não estiver na 8000, aponte o dev server com
`API_PROXY_TARGET=http://localhost:PORTA npm run dev`.

O dashboard exige login (Supabase Auth). Defina `VITE_SUPABASE_URL` e
`VITE_SUPABASE_ANON_KEY` (valores públicos, embutidos no bundle no build) e, no backend,
`DASHBOARD_ALLOWED_EMAILS` — o JWT de qualquer usuário do seu Supabase seria válido, então
quem pode entrar é uma lista explícita (obrigatória em produção). Telas: Visão geral,
Financeiro, Produtos (o funil inteiro, com o motivo de cada decisão), Portfólio, Inteligência
(aprovar/rejeitar recomendações) e Campanhas (revisão manual). Nenhuma tela ativa
campanha: isso é sempre manual no Gerenciador do Meta. O dev server encaminha `/api` para o backend na
8000, replicando o que o Traefik faz em produção — assim o código do front
nunca precisa saber onde a API mora.

## Planilha "Pins do dia" (Google Sheets)

O pacote diário (06:00) escreve **uma linha por pin** na planilha "Pins do dia - Shopee
Pinterest", aba `Página1`, em vez de mandar cada pin para o WhatsApp. A linha de cabeçalho
tem de ser exatamente: `Data, Título, Descrição, Board, Link orgânico, Link da imagem,
Preço, Vendidos, Nota, Status, Link do pin publicado`. O MP só **anexa** no fim, nunca
edita nem apaga linha, e pula o pin se já houver linha com a mesma Data e o mesmo Link
orgânico. Status entra como `Pendente` e o último campo fica em branco (a automação que
publica o preenche depois).

Configuração, uma vez:

1. No [Google Cloud Console](https://console.cloud.google.com/): crie um projeto, ative a
   **Google Sheets API** e crie uma **conta de serviço** (IAM e administrador > Contas de
   serviço). Em *Chaves*, adicione uma chave **JSON**.
2. Abra a planilha > **Compartilhar** > adicione o `client_email` do JSON (termina em
   `iam.gserviceaccount.com`) como **Editor**.
3. No servidor, em `deploy/.env.prod` (nunca no git): `GOOGLE_SHEETS_SPREADSHEET_ID` (o trecho
   entre `/d/` e `/edit` da URL) e `GOOGLE_SERVICE_ACCOUNT_JSON` com o JSON em uma linha
   (`jq -c . chave.json`). Para uso local dá para apontar `GOOGLE_SERVICE_ACCOUNT_FILE`.
4. Refaça o deploy (`build`, `up -d`) e **reimporte o workflow `04_content_package`** no n8n
   (`n8n/install.sh`), que não manda mais cada pin por WhatsApp.

Se a escrita falhar (permissão, cabeçalho diferente, rede), o erro vai para o log e para a
linha de resumo do pacote, nada na planilha muda, e os pins continuam no banco e na página
**Pins do dia** do painel.

## Testes

```bash
cd backend
pytest
ruff check .
```

## Deploy na VPS

`deploy/RUNBOOK.md` cobre o cenário de uma VPS que já roda Coolify (com
Traefik), Supabase self-hosted e n8n: backend e frontend sobem ao lado deles,
sem publicar porta no host nem tocar no proxy existente.

Os dois dividem o mesmo domínio, separados por path — `/` serve o dashboard e
`/api/v1/*` a API. Mesma origem significa nenhum CORS para manter e um só
certificado.

As tabelas ficam num banco `mp` dedicado, e não no banco `postgres` do
Supabase — assim o PostgREST não tem como publicá-las, já que ele só enxerga o
banco ao qual se conecta.

## Pins da Amazon (Fase 1, sem API)

A Creators API da Amazon só libera os dados de produto com 10 vendas qualificadas em 30 dias, então
a Fase 1 não usa API: no painel, página **Amazon**, você cola uma linha por produto
(`ASIN ou link | título | quadro | frase opcional`). O MP monta o link com a sua tag
(`https://www.amazon.com.br/dp/<ASIN>?tag=<AMAZON_PARTNER_TAG>`), escreve a descrição com a frase de
divulgação da Amazon (sem preço) e grava na aba `GOOGLE_SHEETS_AMAZON_TAB` da mesma planilha, com
Status "Pendente". Só anexa, não mexe no cabeçalho e não repete um link dos últimos 30 dias. A aba
precisa existir, com o mesmo cabeçalho A–K da aba da Shopee, e compartilhada com a conta de serviço.

`backend/scripts/amazon_creators_smoke.py` testa a credencial da Creators API e a elegibilidade
(só leitura): com zero vendas o resultado esperado é `AssociateNotEligible`.
