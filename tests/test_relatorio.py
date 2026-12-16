import random
from collections import Counter
from datetime import UTC, date, datetime

import pytest

from conciliacao.domain.casamento import Casamento, Regra, casar
from conciliacao.domain.divergencia import TipoDivergencia, classificar
from conciliacao.domain.importacao import Origem, Pagamento
from conciliacao.domain.relatorio import Relatorio, Situacao, gerar_relatorio
from conciliacao.domain.revisao import Acao, Assinatura, decidir, separar_esperadas

AGORA = datetime(2026, 6, 1, tzinfo=UTC)
ANA = Assinatura("FIC-ana", "conferido")


def pagamento(identificador: str, referencia: str, valor: int, data: str) -> Pagamento:
    return Pagamento(
        f"FIC-{identificador}", date.fromisoformat(data), valor, f"FIC-REF-{referencia}"
    )


# O caso B tem um registro em março e outro em abril.
INTERNOS = [
    pagamento("INT-1", "A", 1000, "2026-03-10"),
    pagamento("INT-2", "B", 2000, "2026-03-30"),
    pagamento("INT-3", "C", 3000, "2026-04-05"),
]
EXTERNOS = [
    pagamento("EXT-1", "A", 1000, "2026-03-10"),
    pagamento("EXT-2", "B", 2500, "2026-04-01"),
]


def relatar(periodo: str | None = None, tipo: TipoDivergencia | None = None) -> Relatorio:
    casamentos, pendencias = casar(INTERNOS, EXTERNOS)
    casos = classificar(INTERNOS, EXTERNOS, casamentos, pendencias)
    registros = {Origem.INTERNO: INTERNOS, Origem.EXTERNO: EXTERNOS}
    return gerar_relatorio(registros, casamentos, casos, (), [], periodo, tipo)


def test_registro_conta_no_seu_mes_e_caso_so_no_mes_do_interno() -> None:
    relatorio = relatar()
    marco, abril = relatorio.periodos["2026-03"], relatorio.periodos["2026-04"]
    assert list(relatorio.periodos) == ["2026-03", "2026-04"]
    assert (marco.importados, marco.por_situacao[Situacao.DIVERGENTE]) == (3, 1)
    assert (abril.importados, abril.por_situacao[Situacao.DIVERGENTE]) == (2, 2)
    assert (marco.casos_pendentes, marco.valor_pendente_centavos) == (1, 500)
    assert (abril.casos_pendentes, abril.valor_pendente_centavos) == (1, 3000)
    assert (relatorio.total.importados, relatorio.total.valor_pendente_centavos) == (5, 3500)


def test_taxa_trunca_e_so_existe_com_registros() -> None:
    relatorio = relatar()
    assert relatorio.periodos["2026-03"].taxa_automatica_centesimos == 6666
    assert relatorio.periodos["2026-04"].taxa_automatica_centesimos == 0
    assert relatar("2025-01").total.taxa_automatica_centesimos is None


def test_filtro_por_periodo_restringe_registros_e_casos() -> None:
    relatorio = relatar("2026-04")
    assert relatorio.periodos == {"2026-04": relatar().periodos["2026-04"]}
    assert relatorio.total == relatorio.periodos["2026-04"]
    assert [item.divergencia.periodo for item in relatorio.pendencias] == ["2026-04"]


def test_filtro_por_periodo_sem_registros_devolve_zeros() -> None:
    relatorio = relatar("2025-01")
    assert list(relatorio.periodos) == ["2025-01"]
    assert relatorio.total.importados == relatorio.total.casos_pendentes == 0
    assert relatorio.pendencias == ()


@pytest.mark.parametrize(
    ("periodo", "tipo", "casos", "valor"),
    [
        (None, TipoDivergencia.VALOR_DIVERGENTE, 1, 500),
        (None, TipoDivergencia.DATA_DIVERGENTE, 1, 500),
        (None, TipoDivergencia.AUSENTE_EXTERNO, 1, 3000),
        (None, TipoDivergencia.DUPLICADO, 0, 0),
        ("2026-03", TipoDivergencia.VALOR_DIVERGENTE, 1, 500),
        ("2026-04", TipoDivergencia.VALOR_DIVERGENTE, 0, 0),
        ("2026-04", TipoDivergencia.AUSENTE_EXTERNO, 1, 3000),
    ],
)
def test_filtro_por_tipo_so_restringe_pendencias_e_valor(
    periodo: str | None, tipo: TipoDivergencia, casos: int, valor: int
) -> None:
    filtrado, completo = relatar(periodo, tipo), relatar(periodo)
    assert (filtrado.total.casos_pendentes, filtrado.total.valor_pendente_centavos) == (
        casos,
        valor,
    )
    assert all(tipo in item.divergencia.tipos for item in filtrado.pendencias)
    assert filtrado.total.importados == completo.total.importados
    assert filtrado.total.por_situacao == completo.total.por_situacao


@pytest.mark.parametrize("semente", range(200))
def test_totais_batem_com_os_registros_de_cada_mes(semente: int) -> None:
    sorteio = random.Random(semente)

    def gerar(lado: str) -> list[Pagamento]:
        return [
            pagamento(
                f"{lado}{indice}-{sorteio.randint(1, 3)}",
                sorteio.choice("ABCDEFGH"),
                sorteio.randint(1, 2),
                f"2026-0{sorteio.randint(1, 3)}-0{sorteio.randint(1, 2)}",
            )
            for indice in range(sorteio.randint(0, 10))
        ]

    internos, externos = gerar("INT"), gerar("EXT")
    automaticos, pendencias = casar(internos, externos)
    casamentos = list(automaticos)
    livres = {
        origem: [item.identificador for item in pendencias if item.origem == origem]
        for origem in Origem
    }
    if livres[Origem.INTERNO] and livres[Origem.EXTERNO]:
        casamentos.append(
            Casamento(livres[Origem.INTERNO][0], livres[Origem.EXTERNO][0], Regra.MANUAL)
        )
    _, pendencias = casar(internos, externos, casamentos)
    casos = classificar(internos, externos, casamentos, pendencias)
    acoes = [Acao.ESPERADO, Acao.MANTER]
    historico = [
        decidir(numero, sorteio.choice(acoes), ANA, AGORA, caso.pendentes)
        for numero, caso in enumerate(casos, start=1)
        if sorteio.random() < 0.6
    ]
    fila, esperadas = separar_esperadas(casos, historico)
    registros = {Origem.INTERNO: internos, Origem.EXTERNO: externos}
    relatorio = gerar_relatorio(registros, casamentos, fila, esperadas, historico)

    # A contagem esperada vem direto dos registros, sem passar pelo relatório.
    por_mes = Counter(item.data.strftime("%Y-%m") for item in internos + externos)
    assert {mes: resumo.importados for mes, resumo in relatorio.periodos.items()} == por_mes
    for resumo in (*relatorio.periodos.values(), relatorio.total):
        assert sum(resumo.por_situacao.values()) == resumo.importados
    assert relatorio.total.importados == len(internos) + len(externos)
    assert relatorio.total.por_situacao[Situacao.CONCILIADO_AUTOMATICO] == 2 * len(automaticos)
    assert relatorio.total.valor_pendente_centavos == sum(
        resumo.valor_pendente_centavos for resumo in relatorio.periodos.values()
    )
    assert relatorio.total.casos_pendentes == len(fila)
    for mes in relatorio.periodos:
        filtrado = gerar_relatorio(registros, casamentos, fila, esperadas, historico, mes)
        assert filtrado.total == relatorio.periodos[mes]
