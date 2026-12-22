# Case IA e Automação — Tabelas de Preços em PDF

**Case de automação com regras determinísticas.** Não há IA generativa
implementada neste protótipo: quem lê o preço é código, quem aponta o que
está estranho são regras, e quem aprova a exceção é uma pessoa. A IA
generativa está planejada na arquitetura para interpretar layouts novos de
fornecedor e resumir condições comerciais — nunca para inventar um dígito
de preço.

Protótipo de automação para transformar tabelas de preços de fornecedores,
recebidas em PDF em formatos diferentes, em uma planilha estruturada e
conferível: uma linha por produto × variação, com código, produto,
variação, preço, página de origem, confiança e o que precisa de revisão
humana antes de usar.

**Princípio do projeto:** código extrai, regras identificam
inconsistências e pessoas aprovam exceções. Valor suspeito nunca é
corrigido no chute; é sinalizado com a evidência original preservada.

> Os dados do PDF de exemplo são fictícios, criados para um case prático.
> Nenhum dado real de fornecedor é usado neste repositório.

![Prévia do case: 104 linhas com OCR, 100 com preço, 4 sem preço, 11 para revisão humana](previa.png)

## O problema

Todo mês chegam tabelas de preço de fornecedores em PDF, cada uma num
formato. Hoje, alguém confere e digita os preços manualmente. O documento
de exemplo tem 5 páginas e 3 formatos: condições comerciais, tabela de
grades que continua na página seguinte, cartões em duas colunas e uma
página escaneada sem camada de texto. Ele também traz armadilhas reais de
processo: um preço fora da sequência das grades, uma errata que corrige
um valor impresso, uma promoção com prazo, um item fora de linha e
variações sem preço (`sob consulta`).

## Arquitetura

```text
PDF do fornecedor
      │
      ├─ página com texto ──► extração determinística por coordenadas (PyMuPDF)
      └─ página escaneada ──► OCR local opcional (RapidOCR), revisão obrigatória
      │
      ▼
Normalização e validações (regras, sem chutar valor)
  · sequência de grades → outlier vira revisão
  · errata aplicada com rastro do valor original
  · promoção, fora de linha e "sob consulta" viram status explícito
      │
      ▼
Revisão humana das exceções (aba própria na planilha)
      │
      ▼
Planilha estruturada (.xlsx com 3 abas + .csv)
```

### Onde entra a IA, com honestidade

O protótipo implementado usa **Python, PyMuPDF, OCR local e regras
determinísticas**. Não há IA generativa implementada neste código, e
isso é uma escolha: preço não é decidido por modelo de linguagem.

Na arquitetura proposta, um modelo de linguagem entra como componente
planejado em dois pontos específicos: interpretar o layout de um
fornecedor novo para acelerar o mapeamento inicial e resumir condições
comerciais para a equipe. A extração dos valores e a aprovação das
exceções continuam determinísticas e humanas, respectivamente.

## Ferramentas

- Python 3.12
- PyMuPDF — extração de texto com coordenadas
- openpyxl — geração da planilha `.xlsx`
- RapidOCR (ONNX), opcional — OCR local da página escaneada, sem enviar
  o documento para fora
- pytest — testes automatizados

## Instalação e execução

As dependências base e o extra de OCR são separados de propósito: sem o
OCR, tudo o resto funciona e a página escaneada é marcada para digitação
manual, sem dado inventado.

```bash
cd prototipo
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt        # base: PyMuPDF + openpyxl
.venv/bin/pip install -r requirements-ocr.txt    # opcional: + RapidOCR
.venv/bin/python extrair_precos.py ../tabela-exemplo.pdf \
    --xlsx ../exemplo/precos-extraidos.xlsx \
    --csv ../exemplo/precos-extraidos.csv
```

Sem o extra de OCR (ou com `--sem-ocr`), a saída tem 97 linhas das
páginas de texto + 1 linha explícita "página escaneada não lida" para
revisão manual. Com o OCR, são as 104 linhas completas.

## Testes

```bash
cd prototipo
.venv/bin/pip install pytest
.venv/bin/python -m pytest tests -q
```

São 9 testes, incluindo a degradação honesta sem OCR (nenhum produto da
página escaneada é inventado) e o tratamento de arquivo inexistente.

## Resultado no PDF de exemplo

Com o extra de OCR instalado:

- **104 linhas** produto × variação
- **100 com preço, 4 sem preço** (nunca viram zero)
- **11 para revisão humana**, com motivo e página: 1 outlier provável
  erro de digitação do fornecedor, 1 preço corrigido por errata,
  1 promoção com prazo, 1 item fora de linha e 7 linhas da página
  escaneada
- Planilha com 3 abas: **Preços extraídos**, **Revisão humana** e
  **Resumo e condições**. Linhas amarelas = olhar antes de usar.
- Tempo de execução: ~12 s com OCR.

Exemplo de saída — recorte da aba **Revisão humana** da planilha gerada
(as 11 linhas que uma pessoa precisa aprovar antes de usar, cada uma com
o motivo; nada é corrigido sozinho):

| Código | Produto | Variação | Preço (R$) | Pág. | Motivo |
|---|---|---|---:|---:|---|
| JAT-02 | Sofá Jatobá | 3 lugares · Grade 2 | 1.389,00 | 2 | preço fora da sequência das grades (12.950,00 → 1.389,00): possível erro de digitação no PDF, não corrigir sem confirmar com o fornecedor |
| CAM-01 | Poltrona Cambará | Única · Couro | 7.940,00 | 2 | preço substituído pela errata do documento: conferir antes de publicar |
| QUA-45 | Mesa lateral Quartzo | Travertino | 2.350,00 | 4 | item com data de saída de linha |
| ALE-65 | Banqueta Alecrim | Freijó | 1.390,00 | 4 | promoção com prazo: confirmar vigência antes de usar |
| JUC-01 | Poltrona Juçara | Grade 1–4 e Couro (5 linhas) | 5.290,00–7.350,00 | 5 | página escaneada: conferir visualmente |
| CAL-01 | Mesa de centro Calcário | Freijó e Travertino (2 linhas) | 3.780,00–4.250,00 | 5 | página escaneada: conferir visualmente |

Sem o extra de OCR: **98 linhas** (97 das páginas de texto + 1 linha explícita de pendência da página escaneada, para digitação manual), 94 com preço e 5 para revisão.

As condições comerciais da primeira página (IPI, tecido do cliente,
desconto à vista) são registradas na planilha, mas **não aplicadas** aos
preços: regra comercial é regra de venda, não de extração.

## Estrutura do repositório

```text
.
├── README.md
├── LICENSE
├── tabela-exemplo.pdf          # PDF fictício do case
├── prototipo/
│   ├── extrair_precos.py       # extrator + validações + geração da planilha
│   ├── requirements.txt        # dependências base
│   ├── requirements-ocr.txt    # base + OCR opcional
│   └── tests/
│       └── test_extrair_precos.py
├── exemplo/
│   ├── precos-extraidos.xlsx   # planilha gerada pelo protótipo
│   └── precos-extraidos.csv
└── docs/
    ├── case.md                 # discovery, desenho da solução e decisões
    ├── apresentacao-case-novo-ambiente.pptx
    └── apresentacao-case-novo-ambiente.pdf
```

## Limites honestos

- Os parsers conhecem os layouts deste documento (tabela de grades,
  cartões, tabela escaneada). Fornecedor novo = novo layout para mapear;
  a arquitetura extrair → validar → revisar é a que se reaproveita.
- OCR perde acento e pode trocar dígito: por isso confiança "Média" e
  revisão obrigatória nas linhas escaneadas, em vez de fingir certeza.
- O protótipo não decide preço, não corrige outlier sozinho e não aplica
  regra comercial. Essas decisões são de pessoas, com a evidência ao lado.

## Licença

MIT — veja [LICENSE](LICENSE).
