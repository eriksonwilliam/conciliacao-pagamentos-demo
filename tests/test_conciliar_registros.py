import sqlite3
from itertools import count

import pytest
from conftest import INSTANTE

from conciliacao.application.conciliar_registros import ConciliarRegistros
from conciliacao.application.importar_arquivo import ImportarArquivo
from conciliacao.domain.casamento import Casamento, Conciliacao, Regra
from conciliacao.domain.importacao import Origem
from conciliacao.infrastructure import repositorio_sqlite
from conciliacao.infrastructure.repositorio_sqlite import MIGRACOES, RepositorioSqlite

CABECALHO = "identificador,data,valor,referencia"
INTERNOS = ("FIC-INT-1,2026-01-05,10.00,FIC-REF-A", "FIC-INT-2,2026-01-05,20.00,FIC-REF-B")
EXTERNOS = ("FIC-EXT-1,2026-01-05,10.00,FIC-REF-A", "FIC-EXT-2,2026-01-05,20.00,FIC-REF-Z")


def arquivo(*linhas: str) -> bytes:
    return "\n".join((CABECALHO, *linhas)).encode()


@pytest.fixture
def conciliar(importar: ImportarArquivo, conexao: sqlite3.Connection) -> ConciliarRegistros:
    importar.executar("internos.csv", arquivo(*INTERNOS), Origem.INTERNO)
    importar.executar("externos.csv", arquivo(*EXTERNOS), Origem.EXTERNO)
    sequencia = count(1)
    return ConciliarRegistros(
        repositorio=RepositorioSqlite(conexao),
        agora=lambda: INSTANTE,
        novo_id=lambda: f"conciliacao-{next(sequencia)}",
    )


def casamentos_gravados(conexao: sqlite3.Connection) -> list[tuple]:
    return conexao.execute(
        "SELECT conciliacao_id, identificador_interno, identificador_externo, regra, confianca"
        " FROM casamentos ORDER BY identificador_interno"
    ).fetchall()


def test_todo_casamento_gravado_indica_regra_confianca_e_execucao(
    conciliar: ConciliarRegistros, conexao: sqlite3.Connection
) -> None:
    resultado = conciliar.executar()

    assert resultado.casamentos_por_regra == {
        "referencia_exata": 1,
        "valor_data_identificador": 1,
    }
    assert casamentos_gravados(conexao) == [
        ("conciliacao-1", "FIC-INT-1", "FIC-EXT-1", "referencia_exata", "alta"),
        ("conciliacao-1", "FIC-INT-2", "FIC-EXT-2", "valor_data_identificador", "media"),
    ]
    assert conexao.execute("SELECT * FROM conciliacoes").fetchall() == [
        ("conciliacao-1", INSTANTE.isoformat())
    ]


def test_repetir_sem_dados_novos_nao_cria_casamentos(
    conciliar: ConciliarRegistros, conexao: sqlite3.Connection
) -> None:
    conciliar.executar()
    antes = casamentos_gravados(conexao)
    assert conciliar.executar().casamentos == ()
    assert casamentos_gravados(conexao) == antes


def test_importacao_posterior_nao_altera_par_existente(
    conciliar: ConciliarRegistros, importar: ImportarArquivo, conexao: sqlite3.Connection
) -> None:
    conciliar.executar()
    antes = casamentos_gravados(conexao)
    concorrente = arquivo("FIC-EXT-9,2026-01-05,10.00,FIC-REF-A")
    importar.executar("concorrente.csv", concorrente, Origem.EXTERNO)

    (pendencia,) = conciliar.executar().pendencias

    assert (pendencia.identificador, pendencia.motivo) == ("FIC-EXT-9", "ambiguo")
    assert pendencia.candidatos[0].casado_com == "FIC-EXT-1"
    assert casamentos_gravados(conexao) == antes


def test_falha_no_meio_da_gravacao_desfaz_tudo(
    conciliar: ConciliarRegistros, conexao: sqlite3.Connection
) -> None:
    conexao.execute(
        "CREATE TRIGGER falha BEFORE INSERT ON casamentos WHEN NEW.confianca = 'media'"
        " BEGIN SELECT RAISE(ABORT, 'falha simulada'); END"
    )
    with pytest.raises(sqlite3.IntegrityError, match="falha simulada"):
        conciliar.executar()
    assert casamentos_gravados(conexao) == []
    assert conexao.execute("SELECT * FROM conciliacoes").fetchall() == []


@pytest.mark.parametrize(
    ("interno", "externo", "erro"),
    [
        ("FIC-INT-1", "FIC-EXT-2", "identificador_interno"),
        ("FIC-INT-2", "FIC-EXT-1", "identificador_externo"),
        ("FIC-INT-2", "FIC-EXT-INEXISTENTE", "FOREIGN KEY"),
    ],
)
def test_banco_impede_segundo_par_e_registro_inexistente(
    conciliar: ConciliarRegistros,
    conexao: sqlite3.Connection,
    interno: str,
    externo: str,
    erro: str,
) -> None:
    repositorio = RepositorioSqlite(conexao)

    def salvar(identificador: str, interno: str, externo: str) -> None:
        casamento = Casamento(interno, externo, Regra.REFERENCIA_EXATA)
        repositorio.salvar_conciliacao(Conciliacao(identificador, INSTANTE, (casamento,), ()))

    salvar("a", "FIC-INT-1", "FIC-EXT-1")
    with pytest.raises(sqlite3.IntegrityError, match=erro):
        salvar("b", interno, externo)


def test_banco_da_versao_anterior_e_migrado_sem_perder_registros(
    conexao: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    with monkeypatch.context() as contexto:
        contexto.setattr(repositorio_sqlite, "MIGRACOES", MIGRACOES[:1])
        antigo = ImportarArquivo(RepositorioSqlite(conexao), lambda: INSTANTE, lambda: "antiga")
        antigo.executar("internos.csv", arquivo(*INTERNOS), Origem.INTERNO)
    assert conexao.execute("PRAGMA user_version").fetchone() == (1,)

    repositorio = RepositorioSqlite(conexao)

    assert conexao.execute("PRAGMA user_version").fetchone() == (len(MIGRACOES),)
    assert len(repositorio.listar_pagamentos(Origem.INTERNO)) == 2
    assert repositorio.listar_casamentos() == []


def test_migracao_da_versao_dois_preserva_casamentos(
    conexao: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    with monkeypatch.context() as contexto:
        contexto.setattr(repositorio_sqlite, "MIGRACOES", MIGRACOES[:2])
        antigo = RepositorioSqlite(conexao)
        importar = ImportarArquivo(antigo, lambda: INSTANTE, count(1).__next__)
        importar.executar("internos.csv", arquivo(*INTERNOS), Origem.INTERNO)
        importar.executar("externos.csv", arquivo(*EXTERNOS), Origem.EXTERNO)
        casamentos = (
            Casamento("FIC-INT-1", "FIC-EXT-1", Regra.REFERENCIA_EXATA),
            Casamento("FIC-INT-2", "FIC-EXT-2", Regra.VALOR_DATA_IDENTIFICADOR),
        )
        antigo.salvar_conciliacao(Conciliacao("antiga", INSTANTE, casamentos, ()))
    antes = casamentos_gravados(conexao)
    assert len(antes) == 2

    RepositorioSqlite(conexao)

    assert conexao.execute("PRAGMA user_version").fetchone() == (len(MIGRACOES),)
    assert casamentos_gravados(conexao) == antes
    assert conexao.execute("PRAGMA foreign_key_check").fetchall() == []
