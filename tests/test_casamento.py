import random
from datetime import date

import pytest

from conciliacao.domain.casamento import (
    REGRAS_AUTOMATICAS,
    Candidato,
    Casamento,
    Confianca,
    MotivoPendencia,
    Pendencia,
    Regra,
    casar,
)
from conciliacao.domain.importacao import Origem, Pagamento

EXATA, APROXIMADA = Regra.REFERENCIA_EXATA, Regra.VALOR_DATA_IDENTIFICADOR
INTERNO, EXTERNO = Origem.INTERNO, Origem.EXTERNO


def pagamento(identificador: str, referencia: str, valor: int = 10000, dia: int = 5) -> Pagamento:
    return Pagamento(f"FIC-{identificador}", date(2026, 1, dia), valor, f"FIC-REF-{referencia}")


def motivos(pendencias: tuple[Pendencia, ...]) -> dict[str, str]:
    return {item.identificador: item.motivo for item in pendencias}


def test_mesma_referencia_valor_e_data_casa_com_confianca_alta() -> None:
    (casamento,), pendencias = casar([pagamento("INT-1", "A")], [pagamento("EXT-2", "A")])
    assert casamento == Casamento("FIC-INT-1", "FIC-EXT-2", EXATA)
    assert casamento.confianca == Confianca.ALTA
    assert pendencias == ()


def test_sem_referencia_comum_casa_por_valor_data_e_identificador_parcial() -> None:
    (casamento,), pendencias = casar([pagamento("INT-1", "A")], [pagamento("EXT-1", "B")])
    assert casamento == Casamento("FIC-INT-1", "FIC-EXT-1", APROXIMADA)
    assert casamento.confianca == Confianca.MEDIA
    assert pendencias == ()


def test_regra_exata_vence_quando_as_duas_servem() -> None:
    (casamento,), _ = casar([pagamento("INT-1", "A")], [pagamento("EXT-1", "A")])
    assert casamento.regra == EXATA


@pytest.mark.parametrize(
    "externo",
    [
        pagamento("EXT-2", "B"),
        pagamento("EXT-1", "B", valor=10001),
        pagamento("EXT-1", "B", dia=6),
    ],
    ids=["identificador", "valor", "data"],
)
def test_aproximado_exige_os_tres_criterios_sem_tolerancia(externo: Pagamento) -> None:
    casamentos, pendencias = casar([pagamento("INT-1", "A")], [externo])
    assert casamentos == ()
    assert [(item.motivo, item.candidatos) for item in pendencias] == [("sem_par", ())] * 2


def test_identificador_terminado_em_hifen_nao_tem_parte_para_comparar() -> None:
    casamentos, pendencias = casar([pagamento("INT-", "A")], [pagamento("EXT-", "B")])
    assert casamentos == ()
    assert set(motivos(pendencias).values()) == {"sem_par"}


@pytest.mark.parametrize("diferenca", [{"valor": 10001}, {"dia": 6}], ids=["valor", "data"])
def test_mesma_referencia_com_diferenca_fica_pendente(diferenca: dict[str, int]) -> None:
    casamentos, pendencias = casar(
        [pagamento("INT-1", "A")], [pagamento("EXT-1", "A", **diferenca)]
    )
    motivo = MotivoPendencia.REFERENCIA_COM_DIFERENCA
    assert casamentos == ()
    assert pendencias == (
        Pendencia(INTERNO, "FIC-INT-1", motivo, (Candidato("FIC-EXT-1"),)),
        Pendencia(EXTERNO, "FIC-EXT-1", motivo, (Candidato("FIC-INT-1"),)),
    )


def test_mesma_referencia_com_diferenca_nao_passa_para_a_regra_aproximada() -> None:
    casamentos, pendencias = casar(
        [pagamento("INT-1", "A")],
        [pagamento("EXT-9", "A", valor=1), pagamento("EXT-1", "B")],
    )
    assert casamentos == ()
    assert motivos(pendencias) == {
        "FIC-INT-1": "referencia_com_diferenca",
        "FIC-EXT-1": "sem_par",
        "FIC-EXT-9": "referencia_com_diferenca",
    }


def test_par_exato_nao_e_desfeito_por_outro_de_mesma_referencia_e_valor_diferente() -> None:
    casamentos, pendencias = casar(
        [pagamento("INT-1", "A")],
        [pagamento("EXT-1", "A"), pagamento("EXT-2", "A", valor=1)],
    )
    assert casamentos == (Casamento("FIC-INT-1", "FIC-EXT-1", EXATA),)
    assert pendencias == (
        Pendencia(
            EXTERNO,
            "FIC-EXT-2",
            MotivoPendencia.REFERENCIA_COM_DIFERENCA,
            (Candidato("FIC-INT-1", casado_com="FIC-EXT-1"),),
        ),
    )


@pytest.mark.parametrize("regra", REGRAS_AUTOMATICAS)
@pytest.mark.parametrize(("quantos_internos", "quantos_externos"), [(1, 2), (2, 1), (2, 2)])
def test_ambiguo_nao_concilia_em_nenhuma_ordem(
    regra: Regra, quantos_internos: int, quantos_externos: int
) -> None:
    def criar(lado: str, indice: int) -> Pagamento:
        if regra == EXATA:
            return pagamento(f"{lado}-{indice}", "A")
        return pagamento(f"{lado}{indice}-1", f"{lado}{indice}")

    internos = [criar("INT", indice) for indice in range(quantos_internos)]
    externos = [criar("EXT", indice) for indice in range(quantos_externos)]
    candidatos = {
        INTERNO: tuple(Candidato(item.identificador) for item in externos),
        EXTERNO: tuple(Candidato(item.identificador) for item in internos),
    }
    esperadas = tuple(
        Pendencia(origem, item.identificador, MotivoPendencia.AMBIGUO, candidatos[origem])
        for origem, lado in ((INTERNO, internos), (EXTERNO, externos))
        for item in lado
    )
    assert casar(internos, externos) == ((), esperadas)
    assert casar(internos[::-1], externos[::-1]) == ((), esperadas)


@pytest.mark.parametrize("referencia", ["A", "C"], ids=["exata", "aproximada"])
def test_registro_novo_que_disputa_com_par_existente_fica_ambiguo(referencia: str) -> None:
    existente = Casamento("FIC-INT-1", "FIC-EXT-1", EXATA)
    casamentos, pendencias = casar(
        [pagamento("INT-1", "A")],
        [pagamento("EXT-1", "A"), pagamento("EXT-B-1", referencia)],
        [existente],
    )
    assert casamentos == ()
    assert pendencias == (
        Pendencia(
            EXTERNO,
            "FIC-EXT-B-1",
            MotivoPendencia.AMBIGUO,
            (Candidato("FIC-INT-1", casado_com="FIC-EXT-1"),),
        ),
    )


def test_unico_candidato_ja_casado_por_outra_regra_nao_e_tomado() -> None:
    casamentos, pendencias = casar(
        [pagamento("INT-1", "A")],
        [pagamento("EXT-1", "B"), pagamento("EXT-2", "A")],
        [Casamento("FIC-INT-1", "FIC-EXT-1", APROXIMADA)],
    )
    assert casamentos == ()
    assert motivos(pendencias) == {"FIC-EXT-2": "ambiguo"}


@pytest.mark.parametrize("semente", range(300))
def test_propriedades_em_cenarios_aleatorios(semente: int) -> None:
    sorteio = random.Random(semente)

    def gerar(lado: str) -> list[Pagamento]:
        return [
            pagamento(
                f"{lado}{indice}-{sorteio.randint(1, 3)}",
                sorteio.choice("ABCDEF"),
                valor=sorteio.randint(1, 2),
                dia=sorteio.randint(1, 2),
            )
            for indice in range(sorteio.randint(0, 7))
        ]

    internos, externos = gerar("INT"), gerar("EXT")
    casamentos, pendencias = casar(internos, externos)

    # Todo registro termina casado ou pendente, exatamente uma vez.
    situacoes = [(INTERNO, item.interno) for item in casamentos]
    situacoes += [(EXTERNO, item.externo) for item in casamentos]
    situacoes += [(item.origem, item.identificador) for item in pendencias]
    registros = [(INTERNO, item.identificador) for item in internos]
    registros += [(EXTERNO, item.identificador) for item in externos]
    assert sorted(situacoes) == sorted(registros)

    # Todo par casado tem o mesmo valor e a mesma data.
    por_id = {item.identificador: item for item in internos + externos}
    for item in casamentos:
        interno, externo = por_id[item.interno], por_id[item.externo]
        assert (interno.valor_centavos, interno.data) == (externo.valor_centavos, externo.data)
        assert (interno.referencia == externo.referencia) == (item.regra == EXATA)

    # A ordem de entrada não muda o resultado.
    embaralhados = [sorteio.sample(lado, len(lado)) for lado in (internos, externos)]
    assert casar(*embaralhados) == (casamentos, pendencias)

    # Repetir sem dados novos não casa nada e mantém as mesmas pendências.
    novos, pendencias_depois = casar(internos, externos, casamentos)
    assert novos == ()
    assert motivos(pendencias_depois) == motivos(pendencias)
