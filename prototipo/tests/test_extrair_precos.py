import sys
from decimal import Decimal
from functools import lru_cache
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from extrair_precos import parse_preco_br, extrair, main, ocr_disponivel

PDF = Path(__file__).resolve().parents[2] / "tabela-exemplo.pdf"

def test_parse_preco_br():
    assert parse_preco_br("9.870,00") == Decimal("9870.00")
    assert parse_preco_br("R$ 2.350") == Decimal("2350")      # sem centavos
    assert parse_preco_br("1.389,00") == Decimal("1389.00")
    assert parse_preco_br("—") is None
    assert parse_preco_br("sob consulta") is None
    assert parse_preco_br("") is None
    assert parse_preco_br("abc") is None

@lru_cache(maxsize=1)
def _linhas():
    return extrair(PDF)

def test_contagem_total():
    linhas = _linhas()
    if ocr_disponivel():
        assert len(linhas) == 104                  # 75 estofados + 22 cartões + 7 OCR
        assert sum(1 for l in linhas if l.preco is not None) == 100
        assert sum(1 for l in linhas if l.preco is None) == 4
        assert sum(1 for l in linhas if l.revisar == "Sim") == 11
    else:
        # sem OCR: 97 linhas de texto + 1 linha explícita de página não lida
        assert len(linhas) == 98
        assert sum(1 for l in linhas if l.status == "nao_extraido") == 1

def test_sem_ocr_degrada_com_honestidade():
    linhas = extrair(PDF, usar_ocr=False)
    assert len(linhas) == 98                       # 97 de texto + 1 placeholder
    nao_lida = [l for l in linhas if l.status == "nao_extraido"]
    assert len(nao_lida) == 1
    assert nao_lida[0].pagina == 5 and nao_lida[0].preco is None
    assert nao_lida[0].revisar == "Sim" and "OCR" in nao_lida[0].motivo_revisao
    # nenhum dado da página escaneada é inventado
    assert not [l for l in linhas if l.codigo in ("JUC-01", "CAL-01")]

def test_outlier_nao_corrigido_sozinho():
    jat = [l for l in _linhas() if l.codigo == "JAT-02" and l.variacao.endswith("Grade 2")][0]
    assert jat.preco == Decimal("1389.00")         # valor do PDF, sem chute
    assert jat.revisar == "Sim"

def test_errata_aplicada_com_rastro():
    cam = [l for l in _linhas() if l.codigo == "CAM-01" and l.variacao.endswith("Couro")][0]
    assert cam.preco == Decimal("7940.00")
    assert cam.status == "corrigido_errata"
    assert "7.490" in cam.observacao

def test_promocao_e_fora_de_linha():
    linhas = _linhas()
    ale = [l for l in linhas if l.codigo == "ALE-65" and l.variacao == "Freijó"][0]
    assert ale.preco == Decimal("1390.00") and ale.status == "promocao"
    assert "31/01/2027" in ale.observacao
    qua = [l for l in linhas if l.codigo == "QUA-45" and l.variacao == "Travertino"][0]
    assert qua.preco == Decimal("2350") and qua.status == "fora_de_linha"

def test_pagina_escaneada_ocr_marcada():
    if not ocr_disponivel():
        # sem o extra de OCR, a página vira revisão manual (ver teste acima)
        return
    ocr = [l for l in _linhas() if l.pagina == 5]
    assert len(ocr) == 7
    assert all(l.revisar == "Sim" and l.confianca == "Média" for l in ocr)
    juc = {l.variacao: l.preco for l in ocr if l.codigo == "JUC-01"}
    assert juc["Grade 1"] == Decimal("5290.00")
    assert juc["Grade 4"] is None                  # coluna vazia (—)
    assert juc["Couro"] == Decimal("7350.00")

def test_produto_herdado_entre_paginas():
    ipe = [l for l in _linhas() if l.codigo == "IPE-03"]
    assert ipe and all(l.produto == "Sofá Ipê" for l in ipe)

def test_arquivo_inexistente_erro_claro(capsys):
    assert main(["nao-existe.pdf"]) == 2
    assert "não encontrado" in capsys.readouterr().err
