import random
from datetime import date

import pytest

from conciliacao.domain.casamento import Casamento, Regra, casar
from conciliacao.domain.divergencia import (
    Divergencia,
    classificar,
    totalizar,
    totalizar_por_tipo,
)
from conciliacao.domain.importacao import Origem, Pagamento

INTERNO, EXTERNO = Origem.INTERNO, Origem.EXTERNO


def pagamento(
    identificador: str, referencia: str, valor: int = 10000, data: str = "2026-01-05"
) -> Pagamento:
    return Pagamento(
        f"FIC-{identificador}", date.fromisoformat(data), valor, f"FIC-REF-{referencia}"
    )


def divergir(
    internos: list[Pagamento],
    externos: list[Pagamento],
    existentes: tuple[Casamento, ...] = (),
) -> tuple[Divergencia, ...]:
    novos, pendencias = casar(internos, externos, existentes)
    return classificar(internos, externos, (*existentes, *novos), pendencias)


def ids(participantes) -> list[str]:
    return [item.pagamento.identificador for item in participantes]


def test_tudo_conciliado_nao_gera_divergencia() -> None:
    assert divergir([pagamento("INT-1", "A")], [pagamento("EXT-1", "A")]) == ()


@pytest.mark.parametrize(
    ("internos", "externos", "tipo"),
    [
        ([pagamento("INT-1", "A")], [], "ausente_externo"),
        ([], [pagamento("EXT-1", "A")], "ausente_interno"),
    ],
)
def test_ausente_fica_com_o_valor_inteiro_em_aberto(internos, externos, tipo: str) -> None:
    (caso,) = divergir(internos, externos)
    assert caso.tipos == (tipo,)
    assert caso.causa == "registro_nao_recebido"
    assert caso.valor_em_aberto_centavos == 10000
    assert caso.periodo == "2026-01"
    assert len(caso.pendentes) == 1


@pytest.mark.parametrize(
    ("valor", "data", "tipos", "causa", "em_aberto"),
    [
        (10100, "2026-01-05", ["valor_divergente"], "arredondamento", 100),
        (9899, "2026-01-05", ["valor_divergente"], "valor_alterado", 101),
        (10000, "2026-01-08", ["data_divergente"], "defasagem_de_data", 0),
        (10000, "2026-01-01", ["data_divergente"], "data_incorreta", 0),
        (10001, "2026-01-20", ["valor_divergente", "data_divergente"], "arredondamento", 1),
        (20000, "2026-01-06", ["valor_divergente", "data_divergente"], "valor_alterado", 10000),
    ],
)
def test_mesma_referencia_com_diferenca_gera_um_unico_caso(
    valor: int, data: str, tipos: list[str], causa: str, em_aberto: int
) -> None:
    (caso,) = divergir([pagamento("INT-1", "A")], [pagamento("EXT-1", "A", valor, data)])
    assert list(caso.tipos) == tipos
    assert (caso.causa, caso.valor_em_aberto_centavos) == (causa, em_aberto)
    assert ids(caso.pendentes) == ["FIC-INT-1", "FIC-EXT-1"]


@pytest.mark.parametrize(
    ("valor", "severidade"),
    [(9999, "baixa"), (10000, "media"), (99999, "media"), (100000, "alta")],
)
def test_severidade_segue_o_valor_em_aberto(valor: int, severidade: str) -> None:
    (caso,) = divergir([pagamento("INT-1", "A", valor)], [])
    assert caso.severidade == severidade


@pytest.mark.parametrize(("valor", "severidade"), [(1, "media"), (100000, "alta")])
@pytest.mark.parametrize(
    ("referencias", "tipo"), [(("B", "B"), "duplicado"), (("B", "C"), "ambiguo")]
)
def test_duplicado_e_ambiguo_tem_severidade_minima_media(
    valor: int, severidade: str, referencias: tuple[str, str], tipo: str
) -> None:
    externos = [
        pagamento(f"EXT{indice}-1", referencia, valor)
        for indice, referencia in enumerate(referencias)
    ]
    (caso,) = divergir([pagamento("INT-1", "A", valor)], externos)
    assert (caso.tipos, caso.severidade) == ((tipo,), severidade)
    assert caso.valor_em_aberto_centavos == valor


def test_duplicado_com_os_dois_lados_livres_abre_so_o_excedente() -> None:
    (caso,) = divergir(
        [pagamento("INT-1", "A")], [pagamento("EXT-1", "A"), pagamento("EXT-2", "A")]
    )
    assert (caso.tipos, caso.causa) == (("duplicado",), "envio_repetido")
    assert caso.valor_em_aberto_centavos == 10000
    assert ids(caso.pendentes) == ["FIC-INT-1", "FIC-EXT-1", "FIC-EXT-2"]


def test_duplicado_sem_registro_do_outro_lado_e_um_caso_so() -> None:
    (caso,) = divergir([pagamento("INT-1", "A"), pagamento("INT-2", "A")], [])
    assert caso.tipos == ("duplicado",)
    assert caso.valor_em_aberto_centavos == 20000


def test_copia_de_registro_ja_casado_cita_o_par_como_contexto() -> None:
    (caso,) = divergir(
        [pagamento("INT-1", "A", data="2025-12-31")],
        [
            pagamento("EXT-1", "A", data="2025-12-31"),
            pagamento("EXT-2", "A", data="2025-12-31"),
        ],
        (Casamento("FIC-INT-1", "FIC-EXT-1", Regra.REFERENCIA_EXATA),),
    )
    assert caso.tipos == ("duplicado",)
    assert caso.valor_em_aberto_centavos == 10000
    assert ids(caso.pendentes) == ["FIC-EXT-2"]
    assert ids(caso.relacionados) == ["FIC-INT-1", "FIC-EXT-1"]
    assert caso.periodo == "2025-12"


def test_registro_ja_casado_nao_entra_no_valor_em_aberto() -> None:
    (caso,) = divergir(
        [pagamento("INT-1", "A")],
        [pagamento("EXT-1", "A"), pagamento("EXT-B-1", "B")],
        (Casamento("FIC-INT-1", "FIC-EXT-1", Regra.REFERENCIA_EXATA),),
    )
    assert caso.tipos == ("ambiguo",)
    assert ids(caso.pendentes) == ["FIC-EXT-B-1"]
    assert ids(caso.relacionados) == ["FIC-INT-1"]
    assert caso.valor_em_aberto_centavos == 10000


def test_mesma_referencia_no_mesmo_lado_com_valor_diferente_nao_e_copia() -> None:
    casos = divergir([pagamento("INT-1", "A"), pagamento("INT-2", "A", 5000)], [])
    assert [caso.tipos for caso in casos] == [("ausente_externo",), ("ausente_externo",)]


def test_periodo_usa_a_data_do_interno() -> None:
    (caso,) = divergir(
        [pagamento("INT-1", "A", data="2026-02-01")],
        [pagamento("EXT-1", "A", data="2026-01-31")],
    )
    assert caso.periodo == "2026-02"


def test_caso_com_dois_tipos_conta_nos_dois_mas_uma_vez_no_total() -> None:
    casos = divergir([pagamento("INT-1", "A")], [pagamento("EXT-1", "A", 10050, "2026-01-06")])
    por_tipo = totalizar_por_tipo(casos)
    contados = {tipo for tipo, total in por_tipo.items() if total.quantidade == 1}
    assert contados == {"valor_divergente", "data_divergente"}
    assert (totalizar(casos).quantidade, totalizar(casos).valor_em_aberto_centavos) == (1, 50)


@pytest.mark.parametrize(
    ("valor_externo", "data", "prioridade", "severidade"),
    [
        (500000, "2026-01-08", 0, "baixa"),
        (500000, "2026-01-09", 500000, "alta"),
        (500001, "2026-01-09", 500001, "alta"),
        (500001, "2026-01-08", 1, "baixa"),
    ],
    ids=["3 dias", "4 dias", "4 dias e 1 centavo", "3 dias e 1 centavo"],
)
def test_data_incorreta_e_priorizada_pelo_valor_envolvido(
    valor_externo: int, data: str, prioridade: int, severidade: str
) -> None:
    (caso,) = divergir(
        [pagamento("INT-1", "A", 500000)], [pagamento("EXT-1", "A", valor_externo, data)]
    )
    assert (caso.valor_de_prioridade_centavos, caso.severidade) == (prioridade, severidade)
    assert caso.valor_em_aberto_centavos == valor_externo - 500000


@pytest.mark.parametrize(
    ("valor", "severidade"),
    [(9999, "baixa"), (10000, "media"), (99999, "media"), (100000, "alta")],
)
def test_data_incorreta_segue_as_mesmas_faixas_de_valor(valor: int, severidade: str) -> None:
    (caso,) = divergir(
        [pagamento("INT-1", "A", valor)], [pagamento("EXT-1", "A", valor, "2026-02-05")]
    )
    assert (caso.severidade, caso.valor_em_aberto_centavos) == (severidade, 0)


def test_valor_envolvido_considera_o_registro_ja_casado_do_caso() -> None:
    (caso,) = divergir(
        [pagamento("INT-1", "A", 500000)],
        [pagamento("EXT-1", "A", 500000), pagamento("EXT-2", "A", 1000, "2026-01-25")],
    )
    assert ids(caso.relacionados) == ["FIC-INT-1"]
    assert (caso.valor_em_aberto_centavos, caso.valor_de_prioridade_centavos) == (1000, 500000)
    assert caso.severidade == "alta"


def test_mesma_severidade_e_valor_desempata_pela_pendencia_mais_antiga() -> None:
    casos = divergir(
        [pagamento("INT-1", "A", data="2026-01-09"), pagamento("INT-2", "B", data="2026-01-03")],
        [pagamento("EXT-3", "C", data="2026-01-06")],
    )
    assert [caso.pendente_desde.day for caso in casos] == [3, 6, 9]


def test_codigo_do_caso_depende_so_dos_registros_pendentes() -> None:
    interno, externo = pagamento("INT-1", "A"), pagamento("EXT-1", "A", 1)
    (caso,) = divergir([interno], [externo])
    (caso_repetido,) = divergir([interno], [externo])
    (caso_maior,) = divergir([interno], [externo, pagamento("EXT-2", "A", 2)])
    assert caso.codigo == caso_repetido.codigo
    assert caso.codigo != caso_maior.codigo


def test_casos_saem_por_severidade_e_valor_em_aberto() -> None:
    internos = [
        pagamento("INT-1", "A", 100),
        pagamento("INT-2", "B", 500000),
        pagamento("INT-3", "C", 200),
        pagamento("INT-4", "D", 20000),
    ]
    casos = divergir(internos, [])
    assert [caso.valor_em_aberto_centavos for caso in casos] == [500000, 20000, 200, 100]


@pytest.mark.parametrize("semente", range(300))
def test_todo_registro_esta_conciliado_ou_em_exatamente_um_caso(semente: int) -> None:
    sorteio = random.Random(semente)

    def gerar(lado: str) -> list[Pagamento]:
        return [
            pagamento(
                f"{lado}{indice}-{sorteio.randint(1, 3)}",
                sorteio.choice("ABCDEF"),
                valor=sorteio.randint(1, 2),
                data=f"2026-01-0{sorteio.randint(1, 2)}",
            )
            for indice in range(sorteio.randint(0, 8))
        ]

    internos, externos = gerar("INT"), gerar("EXT")
    # Uma conciliação parcial antes, como ocorre quando os arquivos chegam aos poucos.
    existentes, _ = casar(internos[:4], externos[:4])
    novos, pendencias = casar(internos, externos, existentes)
    casamentos = (*existentes, *novos)
    casos = classificar(internos, externos, casamentos, pendencias)

    situacoes = [(INTERNO, item.interno) for item in casamentos]
    situacoes += [(EXTERNO, item.externo) for item in casamentos]
    conciliados = set(situacoes)
    for caso in casos:
        assert caso.tipos
        situacoes += [(item.origem, item.pagamento.identificador) for item in caso.pendentes]
        assert {
            (item.origem, item.pagamento.identificador) for item in caso.relacionados
        } <= conciliados
    registros = [(INTERNO, item.identificador) for item in internos]
    registros += [(EXTERNO, item.identificador) for item in externos]
    assert sorted(situacoes) == sorted(registros)

    # Toda cópia pendente está em um caso do tipo duplicado, e só elas geram esse tipo.
    def copias(origem: Origem, procurado: Pagamento) -> int:
        lado = internos if origem == INTERNO else externos
        return sum(
            (item.referencia, item.valor_centavos, item.data)
            == (procurado.referencia, procurado.valor_centavos, procurado.data)
            for item in lado
        )

    for caso in casos:
        tem_copia = any(copias(item.origem, item.pagamento) > 1 for item in caso.pendentes)
        assert (caso.tipos == ("duplicado",)) == tem_copia

    # A ordem de entrada não muda o resultado.
    a, b = (sorteio.sample(lado, len(lado)) for lado in (internos, externos))
    assert classificar(a, b, casamentos, pendencias[::-1]) == casos
