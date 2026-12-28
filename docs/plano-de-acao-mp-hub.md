# MP Hub de Achadinhos — plano de ação

28/12/2026. Baseado na especificação v1.0, nos casos de uso e nas respostas do Cristiano de 27/12. Nenhum código foi escrito. Cada fase só começa com aprovação.

## Ordem recomendada

A spec diz que cada fase só entra com a anterior medida. Por isso a ordem muda um pouco: a medição vem primeiro, porque sem linha de base não há como saber se o hub ajudou.

A. Canais e importação do relatório da Shopee (linha de base do KPI)
B. Hub `/achadinhos`
C. Teste produto direto × hub
D. Cadastro WhatsApp
E. Comunidade ou canal do WhatsApp

## O que já está pronto

- Link orgânico final na planilha, com validação de domínio (26/12).
- Seleção por comissão em R$, título de busca, imagem 1000x1500 com preço, peso de tema, revalidação antes da fila.
- Medição por pin (EPC) e estimativa de comissão calibrada pela taxa paga.
- Página `/l` (link na bio) com aviso de afiliado, `noindex`, clique registrado e redirecionamento 302.
- Financeiro por marketplace, fila sincronizada com a planilha e rodada de teste pago ML/Amazon.

## Fase A — canais e linha de base do KPI

**Objetivo:** saber os cliques de saída por canal por semana, com uma linha de base real.

1. **Canais novos.** O sub_id atual é mantido. O link já tem o campo `channel` no banco (hoje `pin` e `pinads`). Acrescentar `fb`, `ig`, `hub` e `whatsapp`. O KPI soma por esse campo, sem interpretar o texto do sub_id. Conferir o limite de tamanho do sub_id (48) com o canal mais longo.
2. **Importação do relatório da Shopee.** O MP define um CSV simples e a Muse entrega a cada 3 dias. Colunas propostas: data, sub_id (se existir), cliques, pedidos, comissão. Se o relatório trouxer sub_id, o dado entra por pin. Se só trouxer total, entra como agregado.
3. **Painel semanal.** Cliques de saída por canal por semana, contra a escada (1,5 → 100 → 500 → 1.000 → 2.500 → ~5.800). Conversão e comissão média ao lado.
4. **Registro de teste pago.** Marcar o Echo Dot como rejeitado (3 vezes pelo Pinterest) na Rodada 1, só no registro.

**Pronto quando:** a importação de um CSV real aparece no painel com a semana certa e sem duplicar.

**Precisa da Muse:** um exemplo real do relatório da Shopee, para eu fechar o leiaute do CSV.

## Fase B — hub `/achadinhos`

**Objetivo:** um link só na bio, com as ofertas de todos os marketplaces.

1. **Rota nova** `mp.dsearch.com.br/achadinhos`, reaproveitando a página `/l`: `noindex`, #publi visível, aviso de afiliado, leve no celular.
2. **Ofertas Shopee:** vêm da seleção do MP, com preço e nota revalidados todo dia. Esgotado sai da grade.
3. **Ofertas ML e Amazon:** cadastro manual, com link final (`meli.la` ou `link.amazon`), preço, nota, categoria e imagem. O MP valida o domínio e guarda o link exatamente como veio.
4. **Filtro** por categoria (as mesmas dos boards e do cadastro) e por marketplace.
5. **Clique por canal.** Cada clique passa pelo MP e leva o canal (`hub`). Visitas à página são contadas só como total, sem dado pessoal.
6. **Conferência diária** de preço e estoque (UC8). O hub é a fonte da verdade.
7. **Regra de divergência de preço** da Muse aplicada: menor corrige, maior até 30% corrige, acima disso ou nota menor ou esgotado, a oferta fica retida e vira aviso.

**Pronto quando:** a bio abre o hub, o filtro funciona, o clique sai com o canal certo e aparece no painel da fase A.

**Risco:** em ML e Amazon eu não posso acrescentar sub_id ao link, porque o link é seu e não pode ser alterado. A atribuição desses cliques vem só do clique no hub. A comissão deles vem do relatório de cada marketplace, por total.

## Fase C — teste produto direto × hub (UC7)

1. Dois grupos de publicações no mesmo período, com canais distintos (`ig-direto` e `ig-hub`, e igual para `fb`).
2. Alternar produtos de preço e tema parecidos entre os grupos, para medir o caminho e não o produto.
3. O painel compara os dois por cliques de saída. A Muse lê na análise de 3 dias.

**Dúvida:** como a Muse sabe de qual grupo cada pin é? A planilha tem 11 colunas fixas e eu não altero o cabeçalho. Duas saídas: uma coluna nova no fim, combinada com a Muse, ou o grupo ir dentro do sub_id (o canal já diz). Prefiro a segunda.

## Fase D — cadastro WhatsApp

**Objetivo:** medir demanda e guardar preferência, ainda sem envio segmentado.

1. Formulário no hub: nome, número validado, categorias (1 ou mais), frequência, consentimento explícito com data e hora.
2. Duplicado atualiza a preferência. Alterar ou sair por link com chave própria, com efeito imediato. Cancelado nunca volta.
3. Texto de finalidade e de privacidade atualizados na página de privacidade que já existe.
4. Exclusão a pedido (LGPD). Guardar o mínimo: nome, número, preferência, consentimento.
5. Após o cadastro, a pessoa recebe o convite da comunidade ou canal.

**Precisa do Cristiano:** o link de convite da comunidade ou canal, e a decisão final sobre o texto de consentimento.

## Fase E — comunidade ou canal do WhatsApp

1. O MP prepara a mensagem do dia (oferta, link com canal `whatsapp`, #publi). O canal do WhatsApp não tem API de publicação, então alguém publica (Cristiano ou Muse).
2. Segmentação por categoria e frequência fica para depois. A API oficial só entra quando o volume de cadastros justificar.

**Confirmar:** quem publica na comunidade, e se a Muse consegue fazer isso.

## Dúvidas que ainda restam

1. Exemplo real do relatório da Shopee (Muse), antes da fase A.
2. Como marcar o grupo de cada pin no teste da fase C (minha sugestão: no canal do sub_id).
3. Quem publica na comunidade do WhatsApp e quando existe o link de convite (fases D e E).
4. Atribuição de ML e Amazon só por clique no hub: está bom assim?
5. TikTok Shop: entra no hub com cadastro manual, igual a ML e Amazon?
6. Confirmar a marcação do Echo Dot como rejeitado.

## Não muda

Pin vai direto para o link de afiliado da Shopee. Pago só ML e Amazon, sem gasto sem aprovação. Preço e nota verdadeiros. #publi sempre. WhatsApp só com opt-in.
