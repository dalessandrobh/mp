# MP Hub de Achadinhos — dúvidas em aberto

27/12/2026. Perguntas do MP (Claude Code) antes de montar os planos de ação. Nenhum código foi escrito e nada foi alterado em produção por causa delas.

As duas primeiras bloqueiam o plano. As outras precisam de resposta antes de construir a fase indicada.

## 1. Formato do sub_id (bloqueia as fases 1 e 5)

Hoje o código MP tem produto e criativo, por exemplo `shpc0000p0001c2cre520261226pin`. A spec pede `<canal>-<AAAAMMDD>`.

- **Recomendação do MP:** manter o formato atual e acrescentar os canais `fb`, `ig`, `hub` e `whatsapp`.
- **Por quê:** o formato só com data perde a comissão por produto e por tema, e isso é o que o relatório de conversões da Shopee devolve.

**Resposta:** manter o formato atual com os canais novos, ou trocar para só canal e data?

## 2. Canal de envio do WhatsApp (bloqueia a fase 4)

O MP hoje só usa o n8n com o número do Cristiano. Envio por segmento, em volume, pede um destes caminhos:
- API oficial do WhatsApp Business (custo por conversa, número dedicado);
- lista de transmissão (limite de contatos, só alcança quem salvou o número);
- comunidade ou canal do WhatsApp.

**Resposta:** qual caminho?

## 3. Domínio do hub (antes da fase 2)

O Pinterest bloqueou `mp.dsearch.com.br` como destino de pin. O hub ficaria nesse domínio, e a bio do Instagram e do Facebook apontaria para ele.

**Resposta:** testar com o domínio atual, ou registrar um domínio novo só para o hub? (Registrar domínio é com o Cristiano, por custo e cadastro.)

## 4. Quem alimenta o hub (antes da fase 2)

- Produtos Shopee: o MP seleciona sozinho.
- Mercado Livre e Amazon: o MP não lê preço nem gera link. O Cristiano manda o link (`meli.la` ou `link.amazon`) e o preço, como foi feito com o Echo Dot.

**Resposta:** o hub mostra também ML e Amazon com esse cadastro manual? Quem informa o preço e a nota, o Cristiano ou a Muse (por print)?

## 5. Linha de base do KPI (antes da fase 5)

A escada começa em 1,5 clique por semana. O pin agora vai direto para a Shopee, então o MP só mede cliques que passam pelo hub. O clique de saída do pin vem do relatório da própria Shopee.

**Resposta:** a Muse (ou o Cristiano) exporta o relatório de cliques da Shopee, e o MP importa o número por pin? Com que frequência? (A análise de 3 dias pede ao menos a cada 3 dias.)

## 6. Teste produto direto × hub (UC7)

O documento diz que Stories e posts de produto apontam para "produto direto ou hub, conforme teste".

**Resposta:** quem define o teste e qual a regra de comparação? O MP sugere dois grupos de pins no mesmo período, com o sub_id de canal diferente (`ig-direto` e `ig-hub`), comparados por cliques de saída.

## Já decidido (sem dúvida)

- Link nasce afiliado final (`s.shopee.com.br`, `meli.la`, `link.amazon`); nunca mp.dsearch, link limpo ou `pinads`. Feito e em produção desde 26/12.
- Shopee é orgânico; o pago Pinterest é só ML e Amazon, sem gasto ou aprovação sem o Cristiano.
- Preço e nota verdadeiros em texto, imagem e hub; #publi sempre.
- WhatsApp só com opt-in, preferência respeitada e saída fácil.
