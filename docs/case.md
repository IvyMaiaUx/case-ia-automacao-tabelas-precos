# Case prático — Tabelas de preço de fornecedores

**Isabelle Maia** · Analista de IA e Automação de Processos · Novo Ambiente

> Resumo em uma frase: em vez de uma pessoa digitar preço por preço, o PDF
> entra, um extrator determinístico lê o que está escrito, validações
> apontam o que está estranho e uma pessoa confere só as exceções — com a
> página de origem de cada linha ao lado.

---

## 1. O problema, como eu entendi

Todo mês chegam tabelas de preço de fornecedores em PDF, cada uma num
formato. Hoje alguém confere e digita os preços. O custo disso não é só o
tempo de digitação: é o preço errado que entra no sistema e aparece depois
no orçamento, na margem ou na conversa com o cliente — quando corrigir já
custa retrabalho e desgaste.

O PDF de exemplo (Oficina Modelo Móveis, tabela nº 27, fictícia) mostra bem
por que "só jogar num robô" não resolve. Em 5 páginas ele tem **três
formatos diferentes**:

| Página | Formato | Dificuldade |
|---|---|---|
| 1 | Capa + condições comerciais | Regras que afetam preço (IPI, tecido do cliente, desconto) não estão na tabela |
| 2–3 | Tabela paisagem, 5 colunas de grade | Nome do produto só na primeira linha do grupo; continua na página seguinte |
| 4 | Cartões em duas colunas, pontilhado | Preço riscado de promoção, preço sem centavos, errata no rodapé |
| 5 | Página escaneada, torta, sem texto | Só OCR lê; acento e dígito podem falhar |

E tem armadilhas que um extrator ingênuo passaria direto:

- **JAT-02, Grade 2: R$ 1.389,00** entre R$ 12.950,00 e R$ 15.210,00 —
  quase certamente falta um dígito no PDF do fornecedor.
- **CAM-01, couro**: impresso R$ 7.490,00 na página 2, mas a errata da
  página 4 manda valer **R$ 7.940,00**.
- **ALE-65, Freijó**: R$ 1.650,00 riscado, promoção a R$ 1.390,00 até
  31/01/2027; depois volta ao preço cheio.
- **QUA-45, Travertino**: sai de linha em 31/03/2027.
- Variações **sem preço** (`—` e `sob consulta`) que não podem virar zero.
- Preço **sem centavos** (`R$ 2.350`) no meio de preços com centavos.

Minha leitura: o problema não é "ler PDF". É **ler, desconfiar do que foi
lido e deixar rastro** para a pessoa conferir rápido só onde importa.

## 2. Discovery — quem eu entrevistaria e o que mediria

Antes de automatizar, eu passaria a primeira semana entendendo o processo
real. Automatizar o processo errado só produz erro mais rápido.

### Quem entrevistar (30–45 min cada, acompanhando o trabalho real)

| Pessoa | O que eu quero descobrir |
|---|---|
| Quem digita as tabelas hoje | Passo a passo real, atalhos, onde trava, o que ela confere "de cabeça" |
| Compras / relacionamento com fornecedor | Quantos fornecedores, frequência, quem manda errata e como, quem confirma dúvida de preço |
| Comercial / quem orça | Onde o preço errado aparece, quanto custa corrigir, prazo que o cliente espera |
| Financeiro | IPI, desconto, tecido do cliente: onde essas regras são aplicadas hoje |
| TI / dono do sistema (ERP) | Formato de importação, campos obrigatórios, código do produto é chave? |
| Gestor da área | O que é sucesso: tempo, erro, prazo de atualização da tabela? |

Também pediria **as últimas 10 tabelas reais recebidas** (formatos variados)
e acompanharia uma atualização completa, cronometrando, sem interromper.

### O que medir (linha de base, antes de qualquer automação)

- Volume: tabelas/mês, páginas e linhas de preço por tabela, fornecedores ativos.
- Tempo: minutos por tabela, do e-mail recebido até o preço no sistema
  (separando digitação, conferência e espera).
- Erro: quantos preços errados foram encontrados depois, em quanto tempo,
  e qual foi o impacto (orçamento refeito, margem, cliente).
- Exceções: % de linhas com errata, promoção, `sob consulta`, item novo,
  item que saiu de linha.
- Retrabalho: quantas vezes a mesma tabela volta para correção.

Sem essa linha de base, qualquer "ganho" que eu prometer é chute. Com ela,
o antes/depois se mede na mesma régua (seção 6).

### Perguntas que mudam o desenho da solução

1. O preço extraído entra direto no ERP ou numa planilha de conferência?
2. Quem tem autoridade para aprovar uma exceção (ex.: o outlier de R$ 1.389)?
3. A tabela nova substitui a anterior inteira ou só o que mudou? Precisa de
   comparativo "o que mudou desde o mês passado"?
4. Existe código de produto estável entre fornecedor e ERP, ou o casamento
   é por nome (fuzzy)?
5. Qual o prazo entre a tabela chegar e o preço precisar estar valendo?

## 3. Desenho da solução — onde entra IA, onde entra gente

Princípio: **código determinístico lê preço; IA ajuda onde há linguagem e
ambiguidade; pessoa decide exceção e publica.** Modelo de linguagem não
decide valor de preço sozinho, porque preço errado com cara de certo é o
pior resultado possível aqui.

```
PDF do fornecedor
      │
      ▼
[1] Triagem do documento ── tem texto? ── sim ─► extração por coordenadas
      │                            não ─► OCR local (página escaneada)
      ▼
[2] Normalização ── produto × variação, preço BR, medidas, código
      ▼
[3] Validações automáticas ── sequência de grades, errata, promoção com
      │                        prazo, fora de linha, sem preço, duplicidade
      ▼
[4] Fila de revisão humana ── só exceções, com página de origem e motivo
      ▼
[5] Aprovação e publicação ── planilha/ERP, com registro de quem aprovou
      ▼
[6] Comparativo com a tabela anterior ── o que mudou, item novo, item que saiu
```

| Etapa | Quem faz | Por quê |
|---|---|---|
| Ler tabela com texto | Código (coordenadas do PDF) | Determinístico, auditável, custo zero por página |
| Ler página escaneada | OCR local | Documento não sai da empresa; resultado marcado p/ conferência |
| Entender layout novo de fornecedor | IA (modelo de linguagem) propõe o mapeamento, pessoa valida | É onde há ambiguidade de linguagem; uma vez mapeado, vira código |
| Detectar outlier/errata/promoção | Regras determinísticas | Sequência de grades e datas não precisam de opinião |
| Resumir condições comerciais (p.1) | IA resume, pessoa confirma | Texto corrido; regra de venda não pode ser inferida em silêncio |
| Decidir exceção e publicar preço | **Pessoa** | Responsabilidade comercial é humana; a máquina só aponta |
| Comparar com mês anterior | Código | Diferença de conjuntos é conta, não interpretação |

### O que eu **não** automatizaria

- Aplicar regra comercial (IPI +5%, tecido do cliente Grade 1 +8%, desconto
  à vista −3%) dentro da extração. Isso é regra de venda, aplicada no
  orçamento, com a regra visível — não escondida num extrator.
- "Corrigir" o outlier de R$ 1.389 para R$ 13.890 por conta própria. Pode
  ser o valor certo, mas quem confirma é o fornecedor/compras.
- Publicar direto no ERP sem aprovação enquanto a taxa de exceção não for
  conhecida e baixa.

## 4. Protótipo — o que eu construí e rodei de verdade

Código em Python (`prototipo/extrair_precos.py`), com testes automatizados
(9 testes, todos passando) e README de como rodar. Ele lê o PDF de exemplo
e gera a planilha entregue junto (`precos-extraidos.xlsx`, 3 abas:
**Preços extraídos**, **Revisão humana** e **Resumo e condições**).

**Resultado real da execução neste PDF, com o extra de OCR instalado:**

- **104 linhas** produto × variação (75 dos estofados + 22 dos cartões +
  7 da página escaneada);
- **100 com preço** e **4 sem preço** (`—`/`sob consulta`, nunca zero);
- **11 linhas marcadas para revisão humana**, cada uma com motivo e página:
  o outlier do JAT-02, o preço corrigido pela errata (CAM-01), a promoção
  com prazo (ALE-65), o item fora de linha (QUA-45) e as 7 linhas do OCR;
- tempo de execução: **~12 segundos** nesta máquina, incluindo OCR.

Sem o extra de OCR, a mesma execução gera **98 linhas**: as 97 das páginas de texto mais 1 linha explícita de pendência da página escaneada, marcada para digitação manual sem dado inventado. Ou seja, com OCR: em vez de conferir 104 preços, a pessoa confere 11 — e sabe
exatamente por que cada um foi separado. As outras 93 linhas continuam
auditáveis (página e fonte em cada linha), só não exigem atenção.

Detalhes que o protótipo já trata: nome do produto herdado nas linhas em
branco e na virada de página (Sofá Ipê continua na página 3), preço sem
centavos, preço riscado de promoção, errata aplicada **com rastro** do
valor impresso, coluna vazia na página escaneada detectada pela posição
(Grade 4 do JUC-01), e as condições da página 1 registradas na planilha
sem serem aplicadas aos preços.

## 5. Ferramentas usadas — e por quê

| Ferramenta | Uso | Motivo |
|---|---|---|
| Python | Protótipo inteiro | Linguagem que eu uso nos meus projetos; fácil de a equipe manter |
| PyMuPDF | Extração por coordenadas | Lê posição de cada palavra: coluna de grade não vira chute |
| RapidOCR (ONNX, local) | Página escaneada | Roda na máquina, documento não vai para serviço externo |
| openpyxl | Planilha formatada | Formato que compras/comercial já abrem e conferem |
| pytest | 9 testes automatizados | As armadilhas do PDF viram teste: se quebrar, a gente sabe |

Nenhuma API paga foi usada neste protótipo, e ele **não usa IA generativa**:
é Python + PyMuPDF + OCR + regras determinísticas. O OCR é dependência
opcional (`requirements-ocr.txt`); sem ele, as páginas de texto são
extraídas normalmente e a página escaneada é marcada para digitação manual,
sem dado inventado. Na solução completa, IA generativa (modelo de
linguagem) entraria só nas etapas de linguagem da tabela da
seção 3 — mapear layout novo e resumir condições — com custo por documento
baixo e previsível, medido no piloto antes de escalar.

## 6. Métricas — antes/depois sem inventar número

Eu não medi o processo atual da Novo Ambiente, então **não vou inventar
ganho**. O que eu proponho é o método:

| Métrica | Como medir antes | Como medir depois | Meta do piloto* |
|---|---|---|---|
| Tempo por tabela | Cronometrar 5 atualizações reais | Mesmo cronômetro, incluindo revisão das exceções | −70% do tempo de digitação |
| Erros que escapam | Erros achados depois ÷ linhas publicadas (últimos 3 meses) | Mesmo cálculo no piloto | Zero erro conhecido sem rastro |
| Taxa de exceção | Não existe hoje (tudo é manual) | Linhas p/ revisão ÷ total | < 15% após mapear os layouts |
| Prazo de atualização | E-mail recebido → preço valendo | Idem, com carimbo no fluxo | Mesmo dia útil |

\* Meta é hipótese a validar no piloto, não promessa. Exemplo de conta,
**só para ilustrar o método** (números hipotéticos, rotulados): se forem
20 tabelas/mês × 2 h de digitação = 40 h/mês, e a revisão das exceções
levar 20 min por tabela, sobram ~7 h/mês de conferência — a diferença é o
tempo que volta para compras/comercial fazer trabalho que exige gente.
Os números reais saem do discovery.

## 7. Riscos, LGPD e custo

- **Preço errado publicado** é o risco central. Mitigação: validação de
  sequência, fila de exceção, aprovação humana, rastro por linha e
  comparativo com a tabela anterior antes de publicar.
- **Fornecedor muda o layout** sem avisar. Mitigação: o extrator falha
  alto (taxa de exceção dispara) em vez de extrair errado em silêncio;
  layout novo entra pelo mapeamento assistido por IA + validação.
- **LGPD/confidencialidade**: tabela de preço é dado comercial sensível,
  mesmo sem dado pessoal. Por isso OCR e extração rodam localmente; se um
  modelo de linguagem externo for usado para layout/resumo, vai só o trecho
  necessário, sem preço de cliente, e com contrato/termos avaliados por TI.
  Nome, e-mail e telefone que aparecem nos PDFs de fornecedor são tratados
  como dado pessoal e não são extraídos para a planilha.
- **Custo**: o protótipo roda com bibliotecas abertas, custo de
  infraestrutura perto de zero. O custo real é tempo de mapeamento por
  fornecedor novo e a conferência das exceções — que é exatamente o tempo
  que a medição do piloto vai quantificar.
- **Dependência de uma pessoa**: código com testes e README, para outra
  pessoa rodar e manter sem mim.

## 8. Plano de implantação

| Fase | Duração sugerida | Entrega |
|---|---|---|
| 1. Discovery | 1 semana | Linha de base medida, layouts reais coletados, formato de saída combinado com TI/compras |
| 2. Piloto | 2–3 semanas | 3–5 fornecedores mais frequentes extraindo, revisão humana em 100% das exceções, métricas do antes/depois |
| 3. Ajuste | 1 semana | Regras de validação calibradas com os erros reais do piloto; comparativo mês a mês |
| 4. Escala | Contínuo | Novos fornecedores por mapeamento; publicação assistida; painel simples de tempo/erro/exceção |

Critério para sair do piloto: taxa de exceção e erro medidos, e a pessoa
que confere dizendo que confia na fila — não só o gráfico bonito.

## 9. Limites honestos deste case

- O protótipo conhece os **três layouts deste PDF**. Fornecedor novo exige
  mapeamento novo; o que se reaproveita é a arquitetura
  extrair → validar → revisar, não o parser pronto.
- OCR perde acento e pode trocar dígito. Por isso confiança "Média" e
  revisão obrigatória nas 7 linhas escaneadas, em vez de fingir certeza.
- Eu construo com IA e tenho projetos pessoais publicados (automação,
  agentes, CRM, prospecção), além de formação em logística — que é onde
  esse processo mora. Não tenho experiência corporativa implantando isso
  numa empresa do tamanho da Novo Ambiente; o que eu trago é o método, o
  protótipo funcionando e a medição honesta do piloto.

---

*Arquivos entregues: planilha gerada (`precos-extraidos.xlsx`), código do
protótipo com testes e README, este documento e a apresentação.*
