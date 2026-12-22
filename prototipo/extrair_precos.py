#!/usr/bin/env python3
"""Extrai tabelas de preço em PDF para planilha conferível.

Estratégia (honesta e reproduzível):
- Páginas com texto: extração determinística por coordenadas (PyMuPDF),
  sem modelo de linguagem decidindo preço.
- Página escaneada (sem camada de texto): OCR local opcional (RapidOCR,
  requirements-ocr.txt) e todas as linhas marcadas para conferência humana.
  Sem o OCR instalado, a página vira uma linha explícita de revisão manual:
  nenhum dado é inventado e o restante do documento é extraído normalmente.
- Validações determinísticas sinalizam outlier, correção de errata,
  promoção com prazo, item fora de linha e preço ausente.
Nenhum valor é inventado: o que não dá para ler vira revisão humana.
"""
from __future__ import annotations
import argparse, csv, importlib.util, os, re, sys, tempfile
from dataclasses import dataclass, field, asdict
from decimal import Decimal, InvalidOperation
from pathlib import Path

import pymupdf

CODE_RE = re.compile(r"^[A-Z]{3}-\d{2,3}$")
PRICE_RE = re.compile(r"^(?:R\$\s*)?(\d{1,3}(?:\.\d{3})*(?:,\d{2})?|\d+(?:,\d{2})?)$")
GRADES = ["Grade 1", "Grade 2", "Grade 3", "Grade 4", "Couro"]
# ESPECÍFICO DO PDF DE EXEMPLO: restauração de acentos perdidos no OCR
# (dicionário explícito e auditável, com os nomes deste documento fictício;
# um fornecedor real pediria o seu próprio dicionário, não é regra genérica)
OCR_ACCENTS = {"Jucara": "Juçara", "Calcario": "Calcário", "Freijo": "Freijó",
               "decentro": "de centro", "Moveis": "Móveis"}

def parse_preco_br(texto: str) -> Decimal | None:
    """'9.870,00' -> 9870.00 ; 'R$ 2.350' -> 2350 ; '—'/'sob consulta' -> None"""
    if texto is None:
        return None
    t = texto.strip().replace("R$", "").strip()
    if t in {"", "—", "-", "sob consulta"}:
        return None
    m = PRICE_RE.match(t)
    if not m:
        return None
    try:
        return Decimal(t.replace(".", "").replace(",", "."))
    except InvalidOperation:
        return None

def fmt_br(v: Decimal | None) -> str:
    if v is None:
        return ""
    return f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")

@dataclass
class Linha:
    codigo: str
    produto: str
    variacao: str
    medidas_cm: str
    preco: Decimal | None
    preco_original_pdf: str
    status: str = "ok"               # ok | sem_preco | corrigido_errata | promocao | fora_de_linha
    confianca: str = "Alta"          # Alta (texto) | Média (OCR)
    revisar: str = "Não"
    motivo_revisao: str = ""
    pagina: int = 0
    fonte: str = "texto do PDF"
    observacao: str = ""

    def flag(self, motivo: str):
        self.revisar = "Sim"
        self.motivo_revisao = (self.motivo_revisao + "; " if self.motivo_revisao else "") + motivo

# ---------- páginas em tabela (paisagem, grades) ----------
def extrair_tabela_grades(page, pagina: int, estado: dict | None = None) -> list[Linha]:
    words = page.get_text("words")  # x0,y0,x1,y1,texto,...
    # centros x das colunas de preço a partir do cabeçalho
    centros = {}
    for w in words:
        if w[4] == "Couro" and w[1] < 130:
            centros["Couro"] = (w[0] + w[2]) / 2
    grade_words = [w for w in words if w[4] == "Grade" and w[1] < 130]
    for gw in grade_words:
        num = [w for w in words if abs(w[1] - gw[1]) < 3 and w[0] > gw[2] and w[4] in "1234"]
        if num:
            centros[f"Grade {num[0][4]}"] = (gw[0] + num[0][2]) / 2
    if len(centros) < 5:
        return []
    codigos = [w for w in words if CODE_RE.match(w[4]) and w[0] < 90]
    linhas, produto_atual = [], (estado or {}).get("produto", "")
    for cw in sorted(codigos, key=lambda w: w[1]):
        y = cw[1]
        row = [w for w in words if abs(w[1] - y) < 7]
        produto = " ".join(w[4] for w in sorted(row, key=lambda w: w[0]) if 90 <= w[0] < 250)
        if produto:
            produto_atual = produto
        config = " ".join(w[4] for w in sorted(row, key=lambda w: w[0]) if 250 <= w[0] < 370)
        medidas = " ".join(w[4] for w in sorted(row, key=lambda w: w[0]) if 370 <= w[0] < 470)
        for grade in GRADES:
            cx = centros[grade]
            cand = [w for w in row if w[0] >= 470 and abs((w[0] + w[2]) / 2 - cx) < 45]
            texto = " ".join(w[4] for w in sorted(cand, key=lambda w: w[0]))
            preco = parse_preco_br(texto)
            ln = Linha(cw[4], produto_atual, f"{config} · {grade}" if config else grade,
                       medidas, preco, texto, pagina=pagina)
            if preco is None:
                ln.status = "sem_preco"
                ln.observacao = "Indisponível nesta variação (—)" if texto == "—" else "Preço sob consulta no PDF"
            linhas.append(ln)
    if estado is not None:
        estado["produto"] = produto_atual
    return linhas

# ---------- página em cartões (duas colunas, pontilhado) ----------
def extrair_cartoes(page, pagina: int) -> list[Linha]:
    # linhas de texto com fonte, separadas por coluna
    d = page.get_text("dict")
    spans = []
    for b in d["blocks"]:
        for l in b.get("lines", []):
            for s in l["spans"]:
                spans.append((s["bbox"][0], s["bbox"][1], s["size"], s["text"]))
    # agrupa spans por (coluna, y arredondado)
    from collections import defaultdict
    grupos = defaultdict(list)
    for x, y, size, text in spans:
        if y > 500:      # caixa de correções (errata) e rodapé fora dos cartões
            continue
        col = 0 if x < 297 else 1
        grupos[(col, round(y / 4))].append((x, size, text))
    linhas_texto = []
    for (col, yk), items in sorted(grupos.items()):
        items.sort()
        texto = " ".join(t for _, _, t in items).strip()
        size = max(s for _, s, _ in items)
        linhas_texto.append((col, yk, size, texto))
    linhas, produto, codigo, medidas = [], "", "", ""
    for col, yk, size, texto in linhas_texto:
        m = re.match(r"^([A-Z]{3}-\d{2,3})\s*·\s*(.+)$", texto)
        if m:
            codigo, medidas = m.group(1), re.sub(r"\s*cm$", "", m.group(2)).strip()
            continue
        if size >= 10.5 and not texto.startswith("Mesas"):   # título do cartão (11pt negrito)
            produto = texto
            continue
        # linha de variação: nome .... R$ preço  (pode ter preço riscado + promocional)
        precos = re.findall(r"R\$\s*([\d.]+(?:,\d{2})?)", texto)
        if precos and codigo:
            nome = re.split(r"\s*\.\s*\.", texto)[0].strip()
            nome = re.sub(r"\s*R\$.*$", "", nome).strip()
            promo = "*" in nome
            nome = nome.replace("*", "").strip()
            preco = parse_preco_br(precos[-1])
            ln = Linha(codigo, produto, nome, medidas, preco,
                       "R$ " + precos[-1], pagina=pagina)
            if len(precos) > 1:  # preço riscado + promocional
                ln.status = "promocao"
                ln.observacao = f"Preço cheio riscado no PDF: R$ {precos[0]}"
                ln.flag("promoção com prazo: confirmar vigência antes de usar")
            elif promo:
                ln.status = "promocao"
            linhas.append(ln)
        elif "sob consulta" in texto and codigo:
            nome = re.split(r"\s*\.\s*\.", texto)[0].strip()
            ln = Linha(codigo, produto, nome, medidas, None, "sob consulta",
                       status="sem_preco", pagina=pagina,
                       observacao="Preço sob consulta no PDF")
            linhas.append(ln)
    return linhas

# ---------- página escaneada (OCR opcional) ----------
def ocr_disponivel() -> bool:
    return importlib.util.find_spec("rapidocr_onnxruntime") is not None

def linha_pagina_nao_lida(pagina: int, motivo: str) -> Linha:
    ln = Linha("—", "(página escaneada não lida)", "digitar manualmente ou instalar o OCR",
               "", None, "", status="nao_extraido", confianca="Baixa",
               pagina=pagina, fonte="página escaneada sem OCR")
    ln.flag(motivo)
    return ln

def extrair_ocr(page, pagina: int) -> list[Linha]:
    if not ocr_disponivel():
        return [linha_pagina_nao_lida(pagina,
            "página escaneada não lida: OCR opcional não instalado "
            "(pip install -r requirements-ocr.txt) ou digitar manualmente")]
    from rapidocr_onnxruntime import RapidOCR
    caminho = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
            caminho = f.name
        page.get_pixmap(dpi=200).save(caminho)
        res, _ = RapidOCR()(caminho)
    except Exception as e:  # OCR falhou: degrada para revisão, nunca inventa
        return [linha_pagina_nao_lida(pagina,
            f"página escaneada não lida: OCR falhou ({type(e).__name__}: {e}); digitar manualmente")]
    finally:
        if caminho and os.path.exists(caminho):
            os.unlink(caminho)
    itens = []
    for box, texto, score in res or []:
        xs = [p[0] for p in box]; ys = [p[1] for p in box]
        itens.append({"x": sum(xs) / 4, "y": sum(ys) / 4, "texto": texto, "score": score})
    def limpa(t):
        for k, v in OCR_ACCENTS.items():
            t = t.replace(k, v)
        return re.sub(r"(?<=[a-zà-ÿ])(?=[A-ZÀ-Þ])", " ", t).strip()
    linhas = []
    codigos = [i for i in itens if CODE_RE.match(i["texto"])]
    # cabeçalhos de grade (primeira tabela) para mapear colunas por x
    headers = {}
    for i in itens:
        m = re.match(r"Grade([1-4])$", i["texto"])
        if m and i["y"] < 600:
            headers[f"Grade {m.group(1)}"] = i["x"]
        if i["texto"] == "Couro" and i["y"] < 600:
            headers["Couro"] = i["x"]
    for c in sorted(codigos, key=lambda i: i["y"]):
        mesma = [i for i in itens if abs(i["y"] - c["y"]) < 28]
        produto = limpa(" ".join(i["texto"] for i in sorted(mesma, key=lambda i: i["x"])
                                 if 250 < i["x"] < 700 and not CODE_RE.match(i["texto"]) and not re.search(r"\d+×\d+", i["texto"])))
        medidas_m = [i["texto"] for i in mesma if re.search(r"\d+×\d+", i["texto"])]
        medidas = medidas_m[0].replace("×", " × ") if medidas_m else ""
        precos = [i for i in mesma if parse_preco_br(i["texto"]) is not None and "," in i["texto"]]
        if headers and len(precos) >= 3:   # tabela de grades
            usados = set()
            for grade in GRADES:
                if grade not in headers:
                    continue
                cand = [p for p in precos if id(p) not in usados]
                if not cand:
                    break
                p = min(cand, key=lambda p: abs(p["x"] - headers[grade]))
                if abs(p["x"] - headers[grade]) > 130:   # coluna vazia (—)
                    ln = Linha(c["texto"], produto, grade, medidas, None, "— (OCR)",
                               status="sem_preco", confianca="Média", pagina=pagina,
                               fonte="OCR (página escaneada)",
                               observacao="Variação indisponível (—) lida por OCR")
                    ln.flag("página escaneada: conferir visualmente")
                    linhas.append(ln)
                    continue
                usados.add(id(p))
                ln = Linha(c["texto"], produto, grade, medidas,
                           parse_preco_br(p["texto"]), p["texto"], confianca="Média",
                           pagina=pagina, fonte=f"OCR (página escaneada, score {p['score']:.2f})")
                ln.flag("página escaneada: conferir visualmente")
                linhas.append(ln)
        else:   # tabela de acabamentos: linhas seguintes com acabamento + preço
            abaixo = [i for i in itens if c["y"] - 28 < i["y"] < c["y"] + 130]
            for p in sorted([i for i in abaixo if parse_preco_br(i["texto"]) is not None and "," in i["texto"]],
                            key=lambda i: i["y"]):
                acab = [i["texto"] for i in abaixo if abs(i["y"] - p["y"]) < 28 and 900 < i["x"] < 1250]
                ln = Linha(c["texto"], produto, limpa(acab[0]) if acab else "?",
                           medidas, parse_preco_br(p["texto"]), p["texto"],
                           confianca="Média", pagina=pagina,
                           fonte=f"OCR (página escaneada, score {p['score']:.2f})")
                ln.flag("página escaneada: conferir visualmente")
                linhas.append(ln)
    return linhas

# ---------- validações e errata ----------
def aplicar_validacoes(linhas: list[Linha], texto_completo: str) -> list[Linha]:
    # 1) monotonicidade das grades por código (Grade1<2<3<4<Couro)
    por_codigo = {}
    for ln in linhas:
        for g in GRADES:
            if ln.variacao.endswith(g):
                por_codigo.setdefault(ln.codigo, []).append((GRADES.index(g), ln))
    for codigo, itens in por_codigo.items():
        itens.sort(key=lambda t: t[0])
        precos = [(i, ln) for i, ln in itens if ln.preco is not None]
        for (i1, a), (i2, b) in zip(precos, precos[1:]):
            if b.preco <= a.preco:
                b.flag(f"preço fora da sequência das grades ({fmt_br(a.preco)} → {fmt_br(b.preco)}): "
                       "possível erro de digitação no PDF, não corrigir sem confirmar com o fornecedor")
    # 2) errata impressa no próprio documento
    # ESPECÍFICO DO PDF DE EXEMPLO: os códigos e textos abaixo (CAM-01,
    # QUA-45, ALE-65) são as erratas deste documento fictício, casadas pelo
    # texto exato. Num fornecedor real, isto viraria uma regra genérica de
    # errata ou um mapeamento configurável por documento — não confundir
    # com validação genérica de preço.
    m = re.search(r"Poltrona Cambará \(CAM-01\), couro: R\$ ([\d.]+,\d{2})", texto_completo)
    if m:
        for ln in linhas:
            if ln.codigo == "CAM-01" and ln.variacao.endswith("Couro"):
                ln.observacao = f"Errata da página 4: vale R$ {m.group(1)}; impresso na página 2: R$ {fmt_br(ln.preco)}"
                ln.preco = parse_preco_br(m.group(1))
                ln.status = "corrigido_errata"
                ln.flag("preço substituído pela errata do documento: conferir antes de publicar")
    if "Quartzo em Travertino (QUA-45) sai de linha em 31/03/2027" in texto_completo:
        for ln in linhas:
            if ln.codigo == "QUA-45" and "Travertino" in ln.variacao:
                ln.status = "fora_de_linha"
                ln.observacao = "Sai de linha em 31/03/2027; pedidos aceitos até essa data (errata p.4)"
                ln.flag("item com data de saída de linha")
    m = re.search(r"Banqueta Alecrim 65 cm em Freijó \(ALE-65\): depois de 31/01/2027, volta a valer R\$ ([\d.]+,\d{2})",
                  texto_completo)
    if m:
        for ln in linhas:
            if ln.codigo == "ALE-65" and ln.status == "promocao":
                ln.observacao += f"; promoção até 31/01/2027, depois volta a R$ {m.group(1)}"
    return linhas

def extrair(pdf: Path, usar_ocr: bool = True) -> list[Linha]:
    doc = pymupdf.open(pdf)
    linhas, texto, estado = [], "", {}
    for i, page in enumerate(doc, 1):
        t = page.get_text()
        texto += t + "\n"
        if len(page.get_text("words")) < 10:      # página-imagem
            linhas += extrair_ocr(page, i) if usar_ocr else [linha_pagina_nao_lida(i,
                "página escaneada não lida: OCR desativado (--sem-ocr); digitar manualmente")]
        elif page.rect.width > page.rect.height:  # tabela paisagem
            linhas += extrair_tabela_grades(page, i, estado)
        elif i > 1:                                # cartões (p.1 é capa/condições)
            linhas += extrair_cartoes(page, i)
    return aplicar_validacoes(linhas, texto)

# ---------- saídas ----------
COLUNAS = ["codigo", "produto", "variacao", "medidas_cm", "preco", "preco_original_pdf",
           "status", "confianca", "revisar", "motivo_revisao", "pagina", "fonte", "observacao"]

def salvar_xlsx(linhas: list[Linha], destino: Path, titulo: str):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.utils import get_column_letter
    wb = Workbook()
    verde, claro, amarelo = "1F4D45", "E7F0ED", "FFF3CD"
    def cabecalho(ws, cols, larguras):
        for j, (c, w) in enumerate(zip(cols, larguras), 1):
            cell = ws.cell(row=1, column=j, value=c)
            cell.font = Font(bold=True, color="FFFFFF"); cell.fill = PatternFill("solid", fgColor=verde)
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            ws.column_dimensions[get_column_letter(j)].width = w
        ws.row_dimensions[1].height = 30
        ws.freeze_panes = "A2"; ws.auto_filter.ref = ws.dimensions
    # aba principal
    ws = wb.active; ws.title = "Preços extraídos"
    cols = ["Código", "Produto", "Variação", "Medidas (cm)", "Preço (R$)", "Preço no PDF",
            "Status", "Confiança", "Revisar?", "Motivo da revisão", "Página", "Fonte", "Observação"]
    cabecalho(ws, cols, [11, 26, 30, 16, 14, 15, 17, 11, 10, 44, 8, 26, 44])
    fina = Side(style="thin", color="D9D9D9")
    for r, ln in enumerate(linhas, 2):
        vals = [ln.codigo, ln.produto, ln.variacao, ln.medidas_cm,
                float(ln.preco) if ln.preco is not None else None, ln.preco_original_pdf,
                ln.status, ln.confianca, ln.revisar, ln.motivo_revisao, ln.pagina, ln.fonte, ln.observacao]
        for j, v in enumerate(vals, 1):
            c = ws.cell(row=r, column=j, value=v)
            c.border = Border(bottom=fina)
            c.alignment = Alignment(vertical="center", wrap_text=j in (10, 13))
            if j == 5 and v is not None:
                c.number_format = '#,##0.00'
            if ln.revisar == "Sim":
                c.fill = PatternFill("solid", fgColor=amarelo)
            elif r % 2 == 0:
                c.fill = PatternFill("solid", fgColor=claro)
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.orientation = "landscape"; ws.page_setup.fitToWidth = 1
    ws.print_title_rows = "1:1"
    # aba de revisão
    rev = [ln for ln in linhas if ln.revisar == "Sim"]
    ws2 = wb.create_sheet("Revisão humana")
    cabecalho(ws2, ["Código", "Produto", "Variação", "Preço extraído (R$)", "Página", "Motivo", "Decisão (preencher)"],
              [11, 26, 30, 18, 8, 70, 30])
    for r, ln in enumerate(rev, 2):
        for j, v in enumerate([ln.codigo, ln.produto, ln.variacao,
                               float(ln.preco) if ln.preco is not None else None,
                               ln.pagina, ln.motivo_revisao, ""], 1):
            c = ws2.cell(row=r, column=j, value=v)
            c.alignment = Alignment(wrap_text=j == 6, vertical="center")
            if j == 4 and v is not None:
                c.number_format = '#,##0.00'
    # aba resumo
    ws3 = wb.create_sheet("Resumo e condições")
    ws3.column_dimensions["A"].width = 42; ws3.column_dimensions["B"].width = 90
    com_preco = sum(1 for ln in linhas if ln.preco is not None)
    info = [
        ("Documento", titulo),
        ("Linhas extraídas (produto × variação)", len(linhas)),
        ("Com preço", com_preco),
        ("Sem preço (— / sob consulta)", len(linhas) - com_preco),
        ("Marcadas para revisão humana", len(rev)),
        ("Condições do documento (p.1)", "Preços por unidade, sem IPI (IPI de 5% na nota). "
         "Tecido do cliente (COM): preço da Grade 1 + 8%. Desconto de 3% à vista. "
         "Nenhuma dessas regras foi aplicada aos preços desta planilha: são regras de venda, não de extração."),
        ("Como conferir", "Filtre a aba 'Revisão humana'. Cada linha amarela tem o motivo e a página de origem."),
    ]
    for r, (k, v) in enumerate(info, 1):
        a = ws3.cell(row=r, column=1, value=k); a.font = Font(bold=True, color=verde)
        b = ws3.cell(row=r, column=2, value=v); b.alignment = Alignment(wrap_text=True, vertical="center")
        ws3.row_dimensions[r].height = 42 if r == 6 else 18
    wb.save(destino)

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("pdf"); ap.add_argument("--xlsx", default="precos-extraidos.xlsx")
    ap.add_argument("--csv", default=None)
    ap.add_argument("--sem-ocr", action="store_true",
                    help="não usar OCR: página escaneada vira revisão manual")
    args = ap.parse_args(argv)
    pdf = Path(args.pdf)
    if not pdf.is_file():
        print(f"Erro: arquivo não encontrado: {pdf}", file=sys.stderr)
        return 2
    try:
        linhas = extrair(pdf, usar_ocr=not args.sem_ocr)
    except Exception as e:
        print(f"Erro ao ler o PDF {pdf}: {e}", file=sys.stderr)
        return 2
    if any(ln.status == "nao_extraido" for ln in linhas):
        print("Aviso: há página escaneada não lida (marcada para revisão manual). "
              "Para ler com OCR: pip install -r requirements-ocr.txt", file=sys.stderr)
    Path(args.xlsx).parent.mkdir(parents=True, exist_ok=True)
    salvar_xlsx(linhas, Path(args.xlsx), pdf.name)
    if args.csv:
        Path(args.csv).parent.mkdir(parents=True, exist_ok=True)
        # utf-8-sig: abre com acentos corretos no Excel em português
        with open(args.csv, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=COLUNAS); w.writeheader()
            for ln in linhas:
                d = asdict(ln); d["preco"] = str(ln.preco) if ln.preco is not None else ""
                w.writerow({k: d[k] for k in COLUNAS})
    rev = sum(1 for ln in linhas if ln.revisar == "Sim")
    print(f"{len(linhas)} linhas | com preço: {sum(1 for l in linhas if l.preco is not None)} | "
          f"sem preço: {sum(1 for l in linhas if l.preco is None)} | para revisão: {rev}")
    print(f"Planilha: {args.xlsx}")
    return 0

if __name__ == "__main__":
    sys.exit(main())
