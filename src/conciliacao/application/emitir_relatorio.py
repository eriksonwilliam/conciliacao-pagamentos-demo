from dataclasses import dataclass

from conciliacao.application.classificar_divergencias import levantar_divergencias
from conciliacao.application.ports import ConsultaDeRegistros
from conciliacao.domain.divergencia import TipoDivergencia
from conciliacao.domain.importacao import Origem, Procedencia
from conciliacao.domain.relatorio import Relatorio, gerar_relatorio


@dataclass(frozen=True)
class RelatorioEmitido:
    relatorio: Relatorio
    procedencias: dict[tuple[Origem, str], Procedencia]


@dataclass(frozen=True)
class EmitirRelatorio:
    consulta: ConsultaDeRegistros

    def executar(
        self, periodo: str | None = None, tipo: TipoDivergencia | None = None
    ) -> RelatorioEmitido:
        with self.consulta.transacao():
            relacao = levantar_divergencias(self.consulta)
        relatorio = gerar_relatorio(
            registros=relacao.registros,
            casamentos=relacao.casamentos,
            fila=relacao.divergencias,
            esperadas=relacao.esperadas,
            historico=relacao.historico,
            periodo=periodo,
            tipo=tipo,
        )
        return RelatorioEmitido(relatorio, relacao.procedencias)
