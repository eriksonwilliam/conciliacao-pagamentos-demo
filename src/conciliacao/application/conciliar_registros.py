from dataclasses import dataclass

from conciliacao.application.ports import GeradorDeId, Relogio, RepositorioDeConciliacoes
from conciliacao.domain.casamento import Conciliacao, casar
from conciliacao.domain.importacao import Origem


@dataclass(frozen=True)
class ConciliarRegistros:
    repositorio: RepositorioDeConciliacoes
    agora: Relogio
    novo_id: GeradorDeId

    def executar(self) -> Conciliacao:
        with self.repositorio.transacao():
            casamentos, pendencias = casar(
                internos=self.repositorio.listar_pagamentos(Origem.INTERNO),
                externos=self.repositorio.listar_pagamentos(Origem.EXTERNO),
                existentes=self.repositorio.listar_casamentos(),
            )
            conciliacao = Conciliacao(
                id=self.novo_id(),
                executada_em=self.agora(),
                casamentos=casamentos,
                pendencias=pendencias,
            )
            self.repositorio.salvar_conciliacao(conciliacao)
            return conciliacao
