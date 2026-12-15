"""Decisões manuais simuladas sobre divergências e seu efeito na fila."""

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from conciliacao.domain.divergencia import Divergencia, Participante, valor_em_aberto
from conciliacao.domain.importacao import Origem

_FORMATO_AUTOR = re.compile(r"FIC-\S+")


class Acao(StrEnum):
    CASAR = "casar"
    ESPERADO = "esperado"
    MANTER = "manter"
    DESFAZER = "desfazer"


class DecisaoInvalida(Exception):
    """A decisão não pode ser registrada; nada é gravado."""


@dataclass(frozen=True)
class Assinatura:
    """Quem decidiu e por quê. O prefixo evita o uso de nomes reais na demo."""

    autor: str
    comentario: str

    def __post_init__(self) -> None:
        if not _FORMATO_AUTOR.fullmatch(self.autor):
            raise DecisaoInvalida("o autor deve ser fictício, no formato FIC-nome")
        # Um comentário por linha no histórico.
        object.__setattr__(self, "comentario", " ".join(self.comentario.split()))
        if not self.comentario:
            raise DecisaoInvalida("o comentário é obrigatório")


@dataclass(frozen=True)
class Decisao:
    numero: int
    acao: Acao
    assinatura: Assinatura
    decidida_em: datetime
    registros: frozenset[tuple[Origem, str]]
    valor_em_aberto_centavos: int
    anula: int | None = None


def decidir(
    numero: int,
    acao: Acao,
    assinatura: Assinatura,
    decidida_em: datetime,
    participantes: Sequence[Participante],
) -> Decisao:
    return Decisao(
        numero=numero,
        acao=acao,
        assinatura=assinatura,
        decidida_em=decidida_em,
        registros=_chaves(participantes),
        valor_em_aberto_centavos=valor_em_aberto(participantes),
    )


def anular(
    numero: int, alvo: int, assinatura: Assinatura, decidida_em: datetime, historico: list[Decisao]
) -> Decisao:
    """Cria a decisão que anula outra; a original continua no histórico."""
    decisao = next((item for item in historico if item.numero == alvo), None)
    if decisao is None:
        raise DecisaoInvalida(f"a decisão {alvo} não existe")
    if decisao.acao == Acao.DESFAZER:
        raise DecisaoInvalida(f"a decisão {alvo} já é uma anulação e não pode ser desfeita")
    if decisao not in vigentes(historico):
        raise DecisaoInvalida(f"a decisão {alvo} já foi desfeita")
    return Decisao(
        numero=numero,
        acao=Acao.DESFAZER,
        assinatura=assinatura,
        decidida_em=decidida_em,
        registros=decisao.registros,
        valor_em_aberto_centavos=decisao.valor_em_aberto_centavos,
        anula=alvo,
    )


def vigentes(historico: Iterable[Decisao]) -> list[Decisao]:
    decisoes = list(historico)
    anuladas = {decisao.anula for decisao in decisoes}
    return [
        decisao
        for decisao in decisoes
        if decisao.acao != Acao.DESFAZER and decisao.numero not in anuladas
    ]


def separar_esperadas(
    divergencias: Iterable[Divergencia], historico: Iterable[Decisao]
) -> tuple[tuple[Divergencia, ...], tuple[Divergencia, ...]]:
    """Devolve a fila e os casos esperados.

    A decisão vale para o conjunto exato de registros analisado: se o caso ganha
    ou perde um registro, ele volta à fila.
    """
    conjuntos = {
        decisao.registros for decisao in vigentes(historico) if decisao.acao == Acao.ESPERADO
    }
    fila: list[Divergencia] = []
    esperadas: list[Divergencia] = []
    for divergencia in divergencias:
        esperada = _chaves(divergencia.pendentes) in conjuntos
        (esperadas if esperada else fila).append(divergencia)
    return tuple(fila), tuple(esperadas)


def ultima_analise(divergencia: Divergencia, historico: Iterable[Decisao]) -> Decisao | None:
    """Última decisão de manter pendente tomada sobre este mesmo conjunto de registros."""
    registros = _chaves(divergencia.pendentes)
    analises = [
        decisao
        for decisao in vigentes(historico)
        if decisao.acao == Acao.MANTER and decisao.registros == registros
    ]
    return analises[-1] if analises else None


def _chaves(participantes: Iterable[Participante]) -> frozenset[tuple[Origem, str]]:
    return frozenset((item.origem, item.pagamento.identificador) for item in participantes)
