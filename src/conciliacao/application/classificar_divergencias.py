from dataclasses import dataclass

from conciliacao.application.ports import ConsultaDeRegistros
from conciliacao.domain.casamento import Casamento, casar
from conciliacao.domain.divergencia import Divergencia, classificar
from conciliacao.domain.importacao import Origem, Pagamento, Procedencia
from conciliacao.domain.revisao import Decisao, separar_esperadas


class ConciliacaoDesatualizada(Exception):
    """Há registros que casariam, então classificá-los como divergência seria errado."""


@dataclass(frozen=True)
class RelacaoDeDivergencias:
    """As divergências em aberto formam a fila; as esperadas já saíram dela."""

    registros: dict[Origem, list[Pagamento]]
    casamentos: list[Casamento]
    divergencias: tuple[Divergencia, ...]
    esperadas: tuple[Divergencia, ...]
    historico: list[Decisao]
    procedencias: dict[tuple[Origem, str], Procedencia]

    @property
    def total_conciliados(self) -> int:
        return 2 * len(self.casamentos)

    @property
    def total_em_divergencia(self) -> int:
        return sum(len(divergencia.pendentes) for divergencia in self.divergencias)

    @property
    def total_esperados(self) -> int:
        return sum(len(divergencia.pendentes) for divergencia in self.esperadas)

    @property
    def total_registros(self) -> int:
        return len(self.procedencias)


@dataclass(frozen=True)
class ClassificarDivergencias:
    consulta: ConsultaDeRegistros

    def executar(self) -> RelacaoDeDivergencias:
        with self.consulta.transacao():
            return levantar_divergencias(self.consulta)


def levantar_divergencias(consulta: ConsultaDeRegistros) -> RelacaoDeDivergencias:
    """Deve ser chamada dentro de uma transação da consulta."""
    internos = consulta.listar_pagamentos(Origem.INTERNO)
    externos = consulta.listar_pagamentos(Origem.EXTERNO)
    casamentos = consulta.listar_casamentos()
    historico = consulta.listar_decisoes()

    novos, pendencias = casar(internos, externos, casamentos)
    if novos:
        raise ConciliacaoDesatualizada(f"há {len(novos)} par(es) ainda não conciliado(s)")
    fila, esperadas = separar_esperadas(
        classificar(internos, externos, casamentos, pendencias), historico
    )
    return RelacaoDeDivergencias(
        registros={Origem.INTERNO: internos, Origem.EXTERNO: externos},
        casamentos=casamentos,
        divergencias=fila,
        esperadas=esperadas,
        historico=historico,
        procedencias=consulta.listar_procedencias(),
    )
