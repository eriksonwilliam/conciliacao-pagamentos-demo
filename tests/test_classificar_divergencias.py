import sqlite3
from pathlib import Path

import pytest
from conftest import INSTANTE

from conciliacao.application.classificar_divergencias import (
    ClassificarDivergencias,
    ConciliacaoDesatualizada,
)
from conciliacao.application.conciliar_registros import ConciliarRegistros
from conciliacao.application.importar_arquivo import ImportarArquivo
from conciliacao.domain.divergencia import (
    Total,
    agrupar_por_periodo_e_causa,
    totalizar,
    totalizar_por_tipo,
)
from conciliacao.domain.importacao import Origem, Procedencia
from conciliacao.infrastructure.repositorio_sqlite import RepositorioSqlite

DADOS = Path(__file__).parent.parent / "dados-ficticios"


@pytest.fixture
def importados(importar: ImportarArquivo) -> None:
    for origem in Origem:
        arquivo = DADOS / f"divergencias-{origem}s.csv"
        importar.executar(arquivo.name, arquivo.read_bytes(), origem)


@pytest.fixture
def conciliados(importados: None, conexao: sqlite3.Connection) -> None:
    ConciliarRegistros(RepositorioSqlite(conexao), lambda: INSTANTE, lambda: "c").executar()


def test_totais_conferem_com_a_massa_ficticia(
    conciliados: None, conexao: sqlite3.Connection
) -> None:
    relacao = ClassificarDivergencias(RepositorioSqlite(conexao)).executar()

    # Valores calculados à mão a partir de dados-ficticios/divergencias-*.csv.
    assert (relacao.total_registros, relacao.total_conciliados) == (20, 2)
    assert relacao.total_em_divergencia == 18
    assert totalizar(relacao.divergencias) == Total(9, 1482_80)
    assert totalizar_por_tipo(relacao.divergencias) == {
        "ausente_interno": Total(1, 12_30),
        "ausente_externo": Total(1, 1200_00),
        "valor_divergente": Total(3, 130_50),
        "data_divergente": Total(3, 10_00),
        "duplicado": Total(1, 80_00),
        "ambiguo": Total(1, 60_00),
    }
    assert agrupar_por_periodo_e_causa(relacao.divergencias) == {
        ("2026-03", "arredondamento"): Total(1, 50),
        ("2026-03", "defasagem_de_data"): Total(1, 0),
        ("2026-03", "registro_nao_recebido"): Total(1, 1200_00),
        ("2026-03", "valor_alterado"): Total(1, 120_00),
        ("2026-04", "data_incorreta"): Total(1, 0),
        ("2026-04", "envio_repetido"): Total(1, 80_00),
        ("2026-04", "identificacao_insuficiente"): Total(1, 60_00),
        ("2026-04", "registro_nao_recebido"): Total(1, 12_30),
        ("2026-04", "valor_alterado"): Total(1, 10_00),
    }


def test_duplicados_sao_identificados_sem_alterar_o_banco(
    conciliados: None, conexao: sqlite3.Connection
) -> None:
    antes = list(conexao.iterdump())
    relacao = ClassificarDivergencias(RepositorioSqlite(conexao)).executar()

    (duplicado,) = [caso for caso in relacao.divergencias if "duplicado" in caso.tipos]
    procedencias = {
        item.pagamento.identificador: relacao.procedencias[
            item.origem, item.pagamento.identificador
        ]
        for item in duplicado.pendentes
    }
    assert procedencias == {
        "FIC-INT-0208": Procedencia("importacao-1", "divergencias-internos.csv", 9),
        "FIC-EXT-0208": Procedencia("importacao-2", "divergencias-externos.csv", 8),
        "FIC-EXT-0209": Procedencia("importacao-2", "divergencias-externos.csv", 9),
    }
    assert list(conexao.iterdump()) == antes


def test_recusa_classificar_enquanto_houver_pares_a_casar(
    importados: None, conexao: sqlite3.Connection
) -> None:
    with pytest.raises(ConciliacaoDesatualizada, match=r"há 1 par\(es\)"):
        ClassificarDivergencias(RepositorioSqlite(conexao)).executar()
