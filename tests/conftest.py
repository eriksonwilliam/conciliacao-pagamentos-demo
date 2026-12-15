import sqlite3
from collections.abc import Iterator
from datetime import UTC, datetime
from itertools import count

import pytest

from conciliacao.application.importar_arquivo import ImportarArquivo
from conciliacao.infrastructure.repositorio_sqlite import RepositorioSqlite

INSTANTE = datetime(2026, 1, 10, 12, 0, tzinfo=UTC)


@pytest.fixture
def conexao() -> Iterator[sqlite3.Connection]:
    conexao = sqlite3.connect(":memory:")
    yield conexao
    conexao.close()


@pytest.fixture
def importar(conexao: sqlite3.Connection) -> ImportarArquivo:
    sequencia = count(1)
    return ImportarArquivo(
        repositorio=RepositorioSqlite(conexao),
        agora=lambda: INSTANTE,
        novo_id=lambda: f"importacao-{next(sequencia)}",
    )
