import hashlib
import sqlite3
from dataclasses import replace
from pathlib import Path

import pytest
from conftest import INSTANTE

from conciliacao.application.importar_arquivo import ImportarArquivo
from conciliacao.domain.importacao import ArquivoInvalido, Origem
from conciliacao.infrastructure.repositorio_sqlite import RepositorioSqlite

CABECALHO = "identificador,data,valor,referencia"
MISTO = "\n".join(
    (
        CABECALHO,
        "FIC-1,2026-01-05,150.00,FIC-REF-1",
        "FIC-2,invalida,0.00,FIC-REF-2",
        "FIC-3,2026-01-05,70.00,FIC-REF-3",
    )
).encode()
TABELAS = ("importacoes", "registros", "linhas_rejeitadas", "motivos_rejeicao")


def retrato(conexao: sqlite3.Connection) -> dict[str, list[tuple]]:
    return {tabela: conexao.execute(f"SELECT * FROM {tabela}").fetchall() for tabela in TABELAS}


def test_grava_validas_e_rejeitadas_com_rastreabilidade(
    importar: ImportarArquivo, conexao: sqlite3.Connection
) -> None:
    resultado = importar.executar("misto.csv", MISTO, Origem.INTERNO)

    importacao = resultado.importacao
    assert not resultado.repetida
    assert (importacao.total_linhas, importacao.total_aceitos, importacao.total_rejeitados) == (
        3,
        2,
        1,
    )
    assert importacao.contagem_por_motivo == {"data_invalida": 1, "valor_nao_positivo": 1}

    sha256 = hashlib.sha256(MISTO).hexdigest()
    gravado = retrato(conexao)
    assert gravado["importacoes"] == [
        ("importacao-1", "misto.csv", sha256, "interno", INSTANTE.isoformat(), 2, 1)
    ]
    assert gravado["registros"] == [
        ("importacao-1", 2, "interno", "FIC-1", "2026-01-05", 15000, "FIC-REF-1"),
        ("importacao-1", 4, "interno", "FIC-3", "2026-01-05", 7000, "FIC-REF-3"),
    ]
    assert gravado["linhas_rejeitadas"] == [("importacao-1", 3, "FIC-2,invalida,0.00,FIC-REF-2")]
    assert [linha[:4] for linha in gravado["motivos_rejeicao"]] == [
        ("importacao-1", 3, 0, "data_invalida"),
        ("importacao-1", 3, 1, "valor_nao_positivo"),
    ]


@pytest.mark.parametrize("nome", ["misto.csv", "outro-nome.csv"])
def test_reimportar_o_mesmo_arquivo_nao_grava_nada(
    importar: ImportarArquivo, conexao: sqlite3.Connection, nome: str
) -> None:
    primeira = importar.executar("misto.csv", MISTO, Origem.INTERNO)
    antes = retrato(conexao)

    segunda = importar.executar(nome, MISTO, Origem.INTERNO)

    assert segunda.repetida
    assert segunda.importacao == primeira.importacao
    assert retrato(conexao) == antes


def test_reimportar_apos_reabrir_o_banco_nao_duplica(tmp_path: Path) -> None:
    resultados = []
    for tentativa in ("primeira", "segunda"):
        conexao = sqlite3.connect(tmp_path / "demo.db")
        caso = ImportarArquivo(RepositorioSqlite(conexao), lambda: INSTANTE, lambda t=tentativa: t)
        resultados.append(caso.executar("misto.csv", MISTO, Origem.INTERNO))
        total = conexao.execute("SELECT COUNT(*) FROM registros").fetchone()
        conexao.close()
    assert [resultado.repetida for resultado in resultados] == [False, True]
    assert total == (2,)


def test_mesmo_arquivo_em_outra_origem_e_outra_importacao(importar: ImportarArquivo) -> None:
    importar.executar("misto.csv", MISTO, Origem.INTERNO)
    resultado = importar.executar("misto.csv", MISTO, Origem.EXTERNO)
    assert not resultado.repetida
    assert resultado.importacao.total_aceitos == 2


def test_arquivo_corrigido_importa_so_o_que_faltava(
    importar: ImportarArquivo, conexao: sqlite3.Connection
) -> None:
    importar.executar("misto.csv", MISTO, Origem.INTERNO)
    corrigido = MISTO.replace(b"invalida,0.00", b"2026-01-06,10.00").replace(b"70.00", b"71.00")

    importacao = importar.executar("corrigido.csv", corrigido, Origem.INTERNO).importacao

    assert [registro.pagamento.identificador for registro in importacao.registros] == ["FIC-2"]
    assert importacao.contagem_por_motivo == {"ja_importado": 1, "conflito_com_importado": 1}
    valores = conexao.execute("SELECT identificador, valor_centavos FROM registros ORDER BY 1")
    assert valores.fetchall() == [("FIC-1", 15000), ("FIC-2", 1000), ("FIC-3", 7000)]


def test_arquivo_invalido_nao_grava_nada(
    importar: ImportarArquivo, conexao: sqlite3.Connection
) -> None:
    with pytest.raises(ArquivoInvalido):
        importar.executar("vazio.csv", b"", Origem.INTERNO)
    assert not any(retrato(conexao).values())


def test_falha_no_meio_da_gravacao_desfaz_tudo(
    importar: ImportarArquivo, conexao: sqlite3.Connection
) -> None:
    conexao.execute(
        "CREATE TRIGGER falha BEFORE INSERT ON motivos_rejeicao"
        " BEGIN SELECT RAISE(ABORT, 'falha simulada'); END"
    )
    with pytest.raises(sqlite3.IntegrityError, match="falha simulada"):
        importar.executar("misto.csv", MISTO, Origem.INTERNO)
    assert not any(retrato(conexao).values())

    conexao.execute("DROP TRIGGER falha")
    assert not importar.executar("misto.csv", MISTO, Origem.INTERNO).repetida


def test_banco_impede_arquivo_e_identificador_duplicados(
    importar: ImportarArquivo, conexao: sqlite3.Connection
) -> None:
    importacao = importar.executar("misto.csv", MISTO, Origem.INTERNO).importacao
    repositorio = RepositorioSqlite(conexao)
    with pytest.raises(sqlite3.IntegrityError, match="importacoes.sha256"):
        repositorio.salvar(replace(importacao, id="outra"))
    with pytest.raises(sqlite3.IntegrityError, match="registros.identificador"):
        with repositorio.transacao():
            repositorio.salvar(replace(importacao, id="outra", sha256="outro"))
