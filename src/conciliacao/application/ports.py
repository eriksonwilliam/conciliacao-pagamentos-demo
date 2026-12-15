from collections.abc import Callable
from contextlib import AbstractContextManager
from datetime import datetime
from typing import Protocol

from conciliacao.domain.casamento import Casamento, Conciliacao
from conciliacao.domain.importacao import Importacao, Origem, Pagamento, Procedencia

type Relogio = Callable[[], datetime]
type GeradorDeId = Callable[[], str]


class RepositorioDeImportacoes(Protocol):
    def transacao(self) -> AbstractContextManager[None]:
        """Isola leitura e gravação: confirma tudo no fim ou desfaz tudo em caso de erro."""
        ...

    def buscar_por_hash(self, origem: Origem, sha256: str) -> Importacao | None: ...

    def buscar_pagamento(self, origem: Origem, identificador: str) -> Pagamento | None: ...

    def salvar(self, importacao: Importacao) -> None: ...


class RepositorioDeConciliacoes(Protocol):
    def transacao(self) -> AbstractContextManager[None]:
        """Isola leitura e gravação: confirma tudo no fim ou desfaz tudo em caso de erro."""
        ...

    def listar_pagamentos(self, origem: Origem) -> list[Pagamento]: ...

    def listar_casamentos(self) -> list[Casamento]: ...

    def salvar_conciliacao(self, conciliacao: Conciliacao) -> None: ...


class ConsultaDeRegistros(Protocol):
    def transacao(self) -> AbstractContextManager[None]:
        """Garante que todas as leituras vejam o mesmo estado."""
        ...

    def listar_pagamentos(self, origem: Origem) -> list[Pagamento]: ...

    def listar_casamentos(self) -> list[Casamento]: ...

    def listar_procedencias(self) -> dict[tuple[Origem, str], Procedencia]: ...
