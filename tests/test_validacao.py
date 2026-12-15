from datetime import date

import pytest

from conciliacao.domain.importacao import (
    ArquivoInvalido,
    CodigoMotivo,
    Pagamento,
    Registro,
    ler_linhas,
    validar_linhas,
)

CABECALHO = "identificador,data,valor,referencia"
VALIDA = "FIC-1,2026-01-05,150.00,FIC-REF-1"


def validar(*linhas: str, importados: dict[str, Pagamento] | None = None):
    conteudo = "\n".join((CABECALHO, *linhas)).encode()
    return validar_linhas(ler_linhas(conteudo), (importados or {}).get)


def codigos(linha_rejeitada) -> list[CodigoMotivo]:
    return [motivo.codigo for motivo in linha_rejeitada.motivos]


@pytest.mark.parametrize(
    ("conteudo", "mensagem"),
    [
        (b"", "vazio"),
        (b"\n  \n", "vazio"),
        (CABECALHO.encode(), "não tem linhas de dados"),
        (f"{CABECALHO}\n\n  \n".encode(), "não tem linhas de dados"),
        (f"{CABECALHO}\nFIC-ção".encode("latin-1"), "UTF-8"),
        (VALIDA.encode(), "cabeçalho inválido"),
        (f"data,identificador,valor,referencia\n{VALIDA}".encode(), "cabeçalho inválido"),
    ],
)
def test_arquivo_invalido_e_recusado_por_inteiro(conteudo: bytes, mensagem: str) -> None:
    with pytest.raises(ArquivoInvalido, match=mensagem):
        ler_linhas(conteudo)


def test_aceita_bom_e_fim_de_linha_do_windows() -> None:
    conteudo = f"﻿{CABECALHO}\r\n{VALIDA}\r\n".encode()
    assert ler_linhas(conteudo) == [(2, VALIDA)]


def test_linha_valida_vira_registro_em_centavos() -> None:
    registros, rejeitadas = validar(" FIC-1 ,2026-01-05,150.07,FIC-REF-1")
    assert registros == (Registro(2, Pagamento("FIC-1", date(2026, 1, 5), 15007, "FIC-REF-1")),)
    assert rejeitadas == ()


def test_linha_em_branco_e_ignorada_sem_deslocar_a_numeracao() -> None:
    registros, rejeitadas = validar("", VALIDA)
    assert [registro.linha for registro in registros] == [3]
    assert rejeitadas == ()


@pytest.mark.parametrize(
    ("linha", "codigo", "trecho"),
    [
        ('FIC-1,2026-01-05,"150.00,FIC-REF-1', "csv_malformado", "CSV"),
        ("FIC-1,2026-01-05,150.00", "colunas_invalidas", "encontradas 3"),
        (f"{VALIDA},extra", "colunas_invalidas", "encontradas 5"),
        (",2026-01-05,150.00,FIC-REF-1", "campo_obrigatorio", "identificador"),
        ("FIC-1,,150.00,FIC-REF-1", "campo_obrigatorio", "data"),
        ("FIC-1,2026-01-05,,FIC-REF-1", "campo_obrigatorio", "valor"),
        ("FIC-1,2026-01-05,150.00,  ", "campo_obrigatorio", "referencia"),
        ("FIC-1,2026-02-30,150.00,FIC-REF-1", "data_invalida", "2026-02-30"),
        ("FIC-1,20260105,150.00,FIC-REF-1", "data_invalida", "20260105"),
        ("FIC-1,05/01/2026,150.00,FIC-REF-1", "data_invalida", "05/01/2026"),
        ('FIC-1,2026-01-05,"150,00",FIC-REF-1', "valor_invalido", "150,00"),
        ("FIC-1,2026-01-05,150.0,FIC-REF-1", "valor_invalido", "150.0"),
        ("FIC-1,2026-01-05,1e3,FIC-REF-1", "valor_invalido", "1e3"),
        ("FIC-1,2026-01-05,1000000000000.00,FIC-REF-1", "valor_invalido", "12 dígitos"),
        ("FIC-1,2026-01-05,0.00,FIC-REF-1", "valor_nao_positivo", "0.00"),
        ("FIC-1,2026-01-05,-0.01,FIC-REF-1", "valor_nao_positivo", "-0.01"),
    ],
)
def test_linha_invalida_informa_o_motivo(linha: str, codigo: str, trecho: str) -> None:
    registros, (rejeitada,) = validar(linha)
    assert registros == ()
    assert (rejeitada.linha, rejeitada.conteudo) == (2, linha)
    assert codigos(rejeitada) == [codigo]
    assert trecho in rejeitada.motivos[0].mensagem


def test_linha_com_varios_erros_acumula_todos_os_motivos() -> None:
    _, (rejeitada,) = validar("FIC-1,ontem,-1.00,")
    assert codigos(rejeitada) == ["campo_obrigatorio", "data_invalida", "valor_nao_positivo"]


def test_aspas_abertas_nao_engolem_as_linhas_seguintes() -> None:
    registros, rejeitadas = validar('"FIC-0,2026-01-05,150.00,FIC-REF-0', VALIDA)
    assert [registro.linha for registro in registros] == [3]
    assert [linha.linha for linha in rejeitadas] == [2]


def test_identificador_repetido_aceita_a_primeira_e_cita_a_original() -> None:
    registros, rejeitadas = validar(VALIDA, VALIDA, "FIC-1,invalida,9.00,FIC-REF-9")
    assert [registro.linha for registro in registros] == [2]
    assert [codigos(linha) for linha in rejeitadas] == [
        ["duplicado_no_arquivo"],
        ["data_invalida", "duplicado_no_arquivo"],
    ]
    assert all("linha 2" in linha.motivos[-1].mensagem for linha in rejeitadas)


def test_ocorrencia_invalida_nao_reserva_o_identificador() -> None:
    registros, rejeitadas = validar("FIC-1,invalida,150.00,FIC-REF-1", VALIDA)
    assert [registro.linha for registro in registros] == [3]
    assert [codigos(linha) for linha in rejeitadas] == [["data_invalida"]]


@pytest.mark.parametrize(
    ("linha", "codigo"),
    [
        (VALIDA, "ja_importado"),
        ("FIC-1,2026-01-06,150.00,FIC-REF-1", "conflito_com_importado"),
        ("FIC-1,2026-01-05,150.01,FIC-REF-1", "conflito_com_importado"),
        ("FIC-1,2026-01-05,150.00,FIC-REF-2", "conflito_com_importado"),
    ],
)
def test_identificador_ja_importado_distingue_repeticao_de_conflito(
    linha: str, codigo: str
) -> None:
    importado = Pagamento("FIC-1", date(2026, 1, 5), 15000, "FIC-REF-1")
    registros, (rejeitada,) = validar(linha, importados={"FIC-1": importado})
    assert registros == ()
    assert codigos(rejeitada) == [codigo]
