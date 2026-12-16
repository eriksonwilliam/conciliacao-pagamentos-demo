import sqlite3
from pathlib import Path

import pytest
from conftest import INSTANTE

from conciliacao.application.classificar_divergencias import (
    ClassificarDivergencias,
    ConciliacaoDesatualizada,
    RelacaoDeDivergencias,
)
from conciliacao.application.conciliar_registros import ConciliarRegistros
from conciliacao.application.importar_arquivo import ImportarArquivo
from conciliacao.application.revisar_divergencias import RevisarDivergencias
from conciliacao.domain.divergencia import Divergencia, Total, totalizar
from conciliacao.domain.importacao import Origem
from conciliacao.domain.revisao import Assinatura, DecisaoInvalida, ultima_analise
from conciliacao.infrastructure.repositorio_sqlite import RepositorioSqlite

DADOS = Path(__file__).parent.parent / "dados-ficticios"
CABECALHO = "identificador,data,valor,referencia"
ANA = Assinatura("FIC-ana", "conferido na massa fictícia")
BIA = Assinatura("FIC-bia", "decisão revista")


class Cenario:
    """Banco com a massa dados-ficticios/revisao-*.csv já conciliada."""

    def __init__(self, conexao: sqlite3.Connection, importar: ImportarArquivo) -> None:
        self.conexao = conexao
        self._importar = importar
        self._repositorio = RepositorioSqlite(conexao)
        self.revisar = RevisarDivergencias(self._repositorio, lambda: INSTANTE)
        for origem in Origem:
            arquivo = DADOS / f"revisao-{origem}s.csv"
            importar.executar(arquivo.name, arquivo.read_bytes(), origem)
        self.conciliar("inicial")

    def conciliar(self, identificador: str) -> None:
        ConciliarRegistros(self._repositorio, lambda: INSTANTE, lambda: identificador).executar()

    def importar(self, origem: Origem, linha: str) -> None:
        self._importar.executar("novo.csv", f"{CABECALHO}\n{linha}".encode(), origem)

    def relacao(self) -> RelacaoDeDivergencias:
        return ClassificarDivergencias(self._repositorio).executar()

    def caso(self, identificador: str) -> Divergencia:
        (caso,) = [
            caso
            for caso in self.relacao().divergencias
            if identificador in [item.pagamento.identificador for item in caso.pendentes]
        ]
        return caso


@pytest.fixture
def cenario(conexao: sqlite3.Connection, importar: ImportarArquivo) -> Cenario:
    return Cenario(conexao, importar)


def resumo(relacao: RelacaoDeDivergencias) -> tuple[list[str], int, int, Total]:
    return (
        [caso.codigo for caso in relacao.divergencias],
        relacao.total_conciliados,
        relacao.total_esperados,
        totalizar(relacao.divergencias),
    )


def test_fila_comeca_pela_data_incorreta_de_valor_alto(cenario: Cenario) -> None:
    relacao = cenario.relacao()
    assert [(caso.severidade, caso.tipos[0]) for caso in relacao.divergencias] == [
        ("alta", "data_divergente"),
        ("media", "ausente_externo"),
        ("media", "ausente_interno"),
        ("baixa", "valor_divergente"),
    ]
    assert totalizar(relacao.divergencias) == Total(4, 840_30)


def test_casar_tira_da_fila_casos_diferentes_e_atualiza_totais(cenario: Cenario) -> None:
    decisao = cenario.revisar.casar("FIC-INT-0302", "FIC-EXT-0392", ANA)

    relacao = cenario.relacao()
    assert totalizar(relacao.divergencias) == Total(2, 30)
    assert (relacao.total_conciliados, relacao.total_em_divergencia) == (2, 4)
    assert decisao.valor_em_aberto_centavos == 0
    gravado = cenario.conexao.execute(
        "SELECT decisao_numero, conciliacao_id, identificador_interno, identificador_externo,"
        " regra, confianca FROM casamentos"
    ).fetchall()
    assert gravado == [(1, None, "FIC-INT-0302", "FIC-EXT-0392", "manual", "manual")]


def test_casar_com_valores_diferentes_registra_a_diferenca_aceita(cenario: Cenario) -> None:
    assert cenario.revisar.casar("FIC-INT-0303", "FIC-EXT-0303", ANA).valor_em_aberto_centavos == 30
    assert totalizar(cenario.relacao().divergencias) == Total(3, 840_00)


def test_esperado_sai_da_fila_e_soma_em_total_separado(cenario: Cenario) -> None:
    caso = cenario.caso("FIC-INT-0302")
    decisao = cenario.revisar.marcar_como_esperado(caso.codigo, ANA)

    relacao = cenario.relacao()
    assert decisao.valor_em_aberto_centavos == 420_00
    assert totalizar(relacao.divergencias) == Total(3, 420_30)
    assert totalizar(relacao.esperadas) == Total(1, 420_00)
    assert (relacao.total_em_divergencia, relacao.total_esperados) == (5, 1)
    assert relacao.total_registros == 6


def test_manter_deixa_na_fila_com_a_ultima_analise_visivel(cenario: Cenario) -> None:
    antes = resumo(cenario.relacao())
    caso = cenario.caso("FIC-INT-0302")
    assert ultima_analise(caso, cenario.relacao().historico) is None

    cenario.revisar.manter_pendente(caso.codigo, ANA)
    ultima = cenario.revisar.manter_pendente(caso.codigo, BIA)

    relacao = cenario.relacao()
    assert resumo(relacao) == antes
    assert ultima_analise(caso, relacao.historico) == ultima
    assert ultima_analise(cenario.caso("FIC-INT-0301"), relacao.historico) is None


@pytest.mark.parametrize("acao", ["casar", "esperado", "manter"])
def test_desfazer_restaura_fila_e_totais_e_preserva_o_historico(
    cenario: Cenario, acao: str
) -> None:
    antes = resumo(cenario.relacao())
    codigo = cenario.caso("FIC-INT-0302").codigo
    if acao == "casar":
        decisao = cenario.revisar.casar("FIC-INT-0302", "FIC-EXT-0392", ANA)
    elif acao == "esperado":
        decisao = cenario.revisar.marcar_como_esperado(codigo, ANA)
    else:
        decisao = cenario.revisar.manter_pendente(codigo, ANA)

    anulacao = cenario.revisar.desfazer(decisao.numero, BIA)

    relacao = cenario.relacao()
    assert resumo(relacao) == antes
    assert ultima_analise(cenario.caso("FIC-INT-0302"), relacao.historico) is None
    assert cenario.revisar.historico() == [decisao, anulacao]
    assert (anulacao.acao, anulacao.anula) == ("desfazer", 1)
    assert anulacao.registros == decisao.registros
    assert anulacao.valor_em_aberto_centavos == decisao.valor_em_aberto_centavos


def test_decisao_pode_ser_refeita_depois_de_desfeita(cenario: Cenario) -> None:
    cenario.revisar.casar("FIC-INT-0302", "FIC-EXT-0392", ANA)
    cenario.revisar.desfazer(1, ANA)
    cenario.revisar.casar("FIC-INT-0302", "FIC-EXT-0392", BIA)
    assert cenario.relacao().total_conciliados == 2
    assert [decisao.numero for decisao in cenario.revisar.historico()] == [1, 2, 3]


def test_toda_decisao_grava_autor_comentario_horario_e_registros(cenario: Cenario) -> None:
    codigo = cenario.caso("FIC-INT-0303").codigo
    cenario.revisar.manter_pendente(codigo, ANA)
    cenario.revisar.marcar_como_esperado(codigo, ANA)
    cenario.revisar.casar("FIC-INT-0302", "FIC-EXT-0392", ANA)
    cenario.revisar.desfazer(2, BIA)

    horario = INSTANTE.isoformat()
    assert cenario.conexao.execute("SELECT * FROM decisoes").fetchall() == [
        (1, "manter", ANA.autor, ANA.comentario, horario, 30, None),
        (2, "esperado", ANA.autor, ANA.comentario, horario, 30, None),
        (3, "casar", ANA.autor, ANA.comentario, horario, 0, None),
        (4, "desfazer", BIA.autor, BIA.comentario, horario, 30, 2),
    ]
    registros = cenario.conexao.execute(
        "SELECT decisao_numero, identificador FROM decisoes_registros ORDER BY 1, 2"
    ).fetchall()
    assert registros == [
        (1, "FIC-EXT-0303"),
        (1, "FIC-INT-0303"),
        (2, "FIC-EXT-0303"),
        (2, "FIC-INT-0303"),
        (3, "FIC-EXT-0392"),
        (3, "FIC-INT-0302"),
        (4, "FIC-EXT-0303"),
        (4, "FIC-INT-0303"),
    ]


@pytest.mark.parametrize(
    "comando",
    [
        "UPDATE decisoes SET comentario = 'outro'",
        "DELETE FROM decisoes",
        "UPDATE decisoes_registros SET origem = 'externo'",
        "DELETE FROM decisoes_registros",
    ],
)
def test_banco_impede_alterar_ou_apagar_o_historico(cenario: Cenario, comando: str) -> None:
    cenario.revisar.manter_pendente(cenario.caso("FIC-INT-0302").codigo, ANA)
    with pytest.raises(sqlite3.IntegrityError, match="histórico de decisões"):
        cenario.conexao.execute(comando)


def test_falha_ao_casar_nao_deixa_decisao_sem_efeito(cenario: Cenario) -> None:
    cenario.conexao.execute(
        "CREATE TRIGGER falha BEFORE INSERT ON casamentos"
        " BEGIN SELECT RAISE(ABORT, 'falha simulada'); END"
    )
    with pytest.raises(sqlite3.IntegrityError, match="falha simulada"):
        cenario.revisar.casar("FIC-INT-0302", "FIC-EXT-0392", ANA)
    assert cenario.revisar.historico() == []


def test_falha_ao_desfazer_mantem_o_casamento(cenario: Cenario) -> None:
    decisao = cenario.revisar.casar("FIC-INT-0302", "FIC-EXT-0392", ANA)
    cenario.conexao.execute(
        "CREATE TRIGGER falha BEFORE DELETE ON casamentos"
        " BEGIN SELECT RAISE(ABORT, 'falha simulada'); END"
    )
    with pytest.raises(sqlite3.IntegrityError, match="falha simulada"):
        cenario.revisar.desfazer(1, ANA)
    assert cenario.revisar.historico() == [decisao]
    assert cenario.relacao().total_conciliados == 2


def test_registro_novo_devolve_a_fila_um_caso_esperado(cenario: Cenario) -> None:
    codigo = cenario.caso("FIC-INT-0303").codigo
    cenario.revisar.marcar_como_esperado(codigo, ANA)
    cenario.importar(Origem.EXTERNO, "FIC-EXT-0399,2026-05-06,35.60,FIC-REF-5003")

    assert cenario.relacao().esperadas == ()
    assert len(cenario.caso("FIC-INT-0303").pendentes) == 3
    assert len(cenario.revisar.historico()) == 1


def test_conciliar_nao_desfaz_nem_refaz_casamento_manual(cenario: Cenario) -> None:
    cenario.revisar.casar("FIC-INT-0302", "FIC-EXT-0392", ANA)
    antes = resumo(cenario.relacao())
    cenario.conciliar("posterior")
    assert resumo(cenario.relacao()) == antes


def test_casar_exige_os_dois_registros_na_fila(cenario: Cenario) -> None:
    cenario.revisar.casar("FIC-INT-0302", "FIC-EXT-0392", ANA)
    cenario.revisar.marcar_como_esperado(cenario.caso("FIC-INT-0303").codigo, ANA)
    for interno, externo, ausente in (
        ("FIC-INT-0302", "FIC-EXT-0301", "interno 'FIC-INT-0302'"),
        ("FIC-INT-0301", "FIC-EXT-0392", "externo 'FIC-EXT-0392'"),
        ("FIC-INT-0303", "FIC-EXT-0301", "interno 'FIC-INT-0303'"),
        ("FIC-EXT-0301", "FIC-INT-0301", "interno 'FIC-EXT-0301'"),
    ):
        with pytest.raises(DecisaoInvalida, match=ausente):
            cenario.revisar.casar(interno, externo, ANA)
    assert len(cenario.revisar.historico()) == 2


def test_caso_fora_da_fila_e_recusado(cenario: Cenario) -> None:
    codigo = cenario.caso("FIC-INT-0302").codigo
    cenario.revisar.marcar_como_esperado(codigo, ANA)
    with pytest.raises(DecisaoInvalida, match="não está na fila"):
        cenario.revisar.manter_pendente(codigo, ANA)


def test_desfazer_recusa_decisao_inexistente_repetida_ou_anulacao(cenario: Cenario) -> None:
    cenario.revisar.manter_pendente(cenario.caso("FIC-INT-0302").codigo, ANA)
    cenario.revisar.desfazer(1, ANA)
    for numero, mensagem in ((9, "não existe"), (1, "já foi desfeita"), (2, "anulação")):
        with pytest.raises(DecisaoInvalida, match=mensagem):
            cenario.revisar.desfazer(numero, ANA)
    assert len(cenario.revisar.historico()) == 2


def test_nao_decide_com_conciliacao_desatualizada(cenario: Cenario) -> None:
    cenario.importar(Origem.EXTERNO, "FIC-EXT-0302,2026-05-05,420.00,FIC-REF-5002")
    with pytest.raises(ConciliacaoDesatualizada):
        cenario.revisar.casar("FIC-INT-0302", "FIC-EXT-0392", ANA)
    assert cenario.revisar.historico() == []


@pytest.mark.parametrize("autor", ["", "ana", "FIC-", "FIC-ana silva", "fic-ana"])
def test_autor_precisa_ser_ficticio(autor: str) -> None:
    with pytest.raises(DecisaoInvalida, match="autor"):
        Assinatura(autor, "comentário")


@pytest.mark.parametrize("comentario", ["", "  \n\t"])
def test_comentario_e_obrigatorio(comentario: str) -> None:
    with pytest.raises(DecisaoInvalida, match="comentário"):
        Assinatura("FIC-ana", comentario)


def test_comentario_fica_em_uma_linha() -> None:
    assert Assinatura("FIC-ana", " uma\nlinha ").comentario == "uma linha"
