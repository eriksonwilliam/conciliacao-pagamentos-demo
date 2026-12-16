from dataclasses import dataclass

from conciliacao.application.ports import GeradorDeId, Relogio, RepositorioDeConciliacoes
from conciliacao.domain.casamento import Conciliacao, casar
from conciliacao.domain.divergencia import classificar
from conciliacao.domain.importacao import Origem
from conciliacao.domain.revisao import separar_esperadas


@dataclass(frozen=True)
class ConciliarRegistros:
    repositorio: RepositorioDeConciliacoes
    agora: Relogio
    novo_id: GeradorDeId

    def executar(self) -> Conciliacao:
        with self.repositorio.transacao():
            internos = self.repositorio.listar_pagamentos(Origem.INTERNO)
            externos = self.repositorio.listar_pagamentos(Origem.EXTERNO)
            existentes = self.repositorio.listar_casamentos()
            casamentos, pendencias = casar(internos, externos, existentes)

            _, esperadas = separar_esperadas(
                classificar(internos, externos, (*existentes, *casamentos), pendencias),
                self.repositorio.listar_decisoes(),
            )
            esperados = {
                (participante.origem, participante.pagamento.identificador)
                for divergencia in esperadas
                for participante in divergencia.pendentes
            }
            conciliacao = Conciliacao(
                id=self.novo_id(),
                executada_em=self.agora(),
                casamentos=casamentos,
                pendencias=tuple(
                    item
                    for item in pendencias
                    if (item.origem, item.identificador) not in esperados
                ),
                total_esperados=len(esperados),
            )
            self.repositorio.salvar_conciliacao(conciliacao)
            return conciliacao
