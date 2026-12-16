"""Totais da conciliação por período."""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from conciliacao.domain.casamento import REGRAS_AUTOMATICAS, Casamento
from conciliacao.domain.divergencia import Divergencia, TipoDivergencia
from conciliacao.domain.importacao import Origem, Pagamento
from conciliacao.domain.revisao import Decisao, ultima_analise


class Situacao(StrEnum):
    CONCILIADO_AUTOMATICO = "conciliado_automatico"
    CONCILIADO_MANUAL = "conciliado_manual"
    DIVERGENTE = "divergente"
    EM_REVISAO = "em_revisao"
    ESPERADO = "esperado"


@dataclass(frozen=True)
class PendenciaDoRelatorio:
    divergencia: Divergencia
    situacao: Situacao


@dataclass(frozen=True)
class Resumo:
    importados: int
    por_situacao: Mapping[Situacao, int]
    casos_pendentes: int
    valor_pendente_centavos: int

    @property
    def taxa_automatica_centesimos(self) -> int | None:
        """Taxa em centésimos de ponto percentual: 2500 é 25,00%.

        Trunca em vez de arredondar, para só mostrar 100% quando tudo casou.
        Sem registros importados não há taxa.
        """
        if self.importados == 0:
            return None
        return self.por_situacao[Situacao.CONCILIADO_AUTOMATICO] * 10_000 // self.importados


@dataclass(frozen=True)
class Relatorio:
    periodos: dict[str, Resumo]
    total: Resumo
    pendencias: tuple[PendenciaDoRelatorio, ...]


def periodo_de(data: date) -> str:
    return data.isoformat()[:7]


def gerar_relatorio(
    registros: Mapping[Origem, Sequence[Pagamento]],
    casamentos: Iterable[Casamento],
    fila: Iterable[Divergencia],
    esperadas: Iterable[Divergencia],
    historico: Sequence[Decisao],
    periodo: str | None = None,
    tipo: TipoDivergencia | None = None,
) -> Relatorio:
    """Resume os registros pelo mês da própria data e os casos pelo mês do caso.

    O filtro por tipo só restringe as pendências e o valor pendente: registro
    conciliado não tem tipo de divergência.
    """
    pendencias = [
        PendenciaDoRelatorio(
            divergencia,
            Situacao.EM_REVISAO if ultima_analise(divergencia, historico) else Situacao.DIVERGENTE,
        )
        for divergencia in fila
    ]
    situacoes = _situacao_por_registro(casamentos, pendencias, esperadas)
    datados = [
        (periodo_de(pagamento.data), situacoes[origem, pagamento.identificador])
        for origem, pagamentos in registros.items()
        for pagamento in pagamentos
        if periodo in (None, periodo_de(pagamento.data))
    ]
    selecionadas = tuple(
        pendencia
        for pendencia in pendencias
        if periodo in (None, pendencia.divergencia.periodo)
        and (tipo is None or tipo in pendencia.divergencia.tipos)
    )
    # O mês de um caso é sempre o de um registro, então os registros já trazem todos.
    meses = [periodo] if periodo is not None else sorted({mes for mes, _ in datados})
    return Relatorio(
        periodos={
            mes: _resumir(
                [situacao for outro, situacao in datados if outro == mes],
                [item for item in selecionadas if item.divergencia.periodo == mes],
            )
            for mes in meses
        },
        total=_resumir([situacao for _, situacao in datados], selecionadas),
        pendencias=selecionadas,
    )


def _situacao_por_registro(
    casamentos: Iterable[Casamento],
    pendencias: Iterable[PendenciaDoRelatorio],
    esperadas: Iterable[Divergencia],
) -> dict[tuple[Origem, str], Situacao]:
    situacoes: dict[tuple[Origem, str], Situacao] = {}
    for casamento in casamentos:
        situacao = (
            Situacao.CONCILIADO_AUTOMATICO
            if casamento.regra in REGRAS_AUTOMATICAS
            else Situacao.CONCILIADO_MANUAL
        )
        situacoes[Origem.INTERNO, casamento.interno] = situacao
        situacoes[Origem.EXTERNO, casamento.externo] = situacao
    casos = [(item.divergencia, item.situacao) for item in pendencias]
    casos += [(divergencia, Situacao.ESPERADO) for divergencia in esperadas]
    for divergencia, situacao in casos:
        for participante in divergencia.pendentes:
            situacoes[participante.origem, participante.pagamento.identificador] = situacao
    return situacoes


def _resumir(situacoes: list[Situacao], pendencias: Sequence[PendenciaDoRelatorio]) -> Resumo:
    return Resumo(
        importados=len(situacoes),
        por_situacao={situacao: situacoes.count(situacao) for situacao in Situacao},
        casos_pendentes=len(pendencias),
        valor_pendente_centavos=sum(
            item.divergencia.valor_em_aberto_centavos for item in pendencias
        ),
    )
