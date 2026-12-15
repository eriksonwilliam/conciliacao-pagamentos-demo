from dataclasses import dataclass

from conciliacao.application.ports import ConsultaDeRegistros
from conciliacao.domain.casamento import casar
from conciliacao.domain.divergencia import Divergencia, classificar
from conciliacao.domain.importacao import Origem, Procedencia


class ConciliacaoDesatualizada(Exception):
    """Há registros que casariam, então classificá-los como divergência seria errado."""


@dataclass(frozen=True)
class RelacaoDeDivergencias:
    total_conciliados: int
    divergencias: tuple[Divergencia, ...]
    procedencias: dict[tuple[Origem, str], Procedencia]

    @property
    def total_em_divergencia(self) -> int:
        return sum(len(divergencia.pendentes) for divergencia in self.divergencias)

    @property
    def total_registros(self) -> int:
        return len(self.procedencias)


@dataclass(frozen=True)
class ClassificarDivergencias:
    consulta: ConsultaDeRegistros

    def executar(self) -> RelacaoDeDivergencias:
        with self.consulta.transacao():
            internos = self.consulta.listar_pagamentos(Origem.INTERNO)
            externos = self.consulta.listar_pagamentos(Origem.EXTERNO)
            casamentos = self.consulta.listar_casamentos()
            procedencias = self.consulta.listar_procedencias()

        novos, pendencias = casar(internos, externos, casamentos)
        if novos:
            raise ConciliacaoDesatualizada(f"há {len(novos)} par(es) ainda não conciliado(s)")
        return RelacaoDeDivergencias(
            total_conciliados=2 * len(casamentos),
            divergencias=classificar(internos, externos, casamentos, pendencias),
            procedencias=procedencias,
        )
