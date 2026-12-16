"""Classificação e priorização do que não conciliou automaticamente."""

import hashlib
import json
from collections.abc import Hashable, Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from conciliacao.domain.casamento import (
    Casamento,
    MotivoPendencia,
    Pendencia,
    identificador_parcial,
)
from conciliacao.domain.importacao import Origem, Pagamento

LIMITE_ARREDONDAMENTO_CENTAVOS = 1_00
LIMITE_DEFASAGEM_DIAS = 3
SEVERIDADE_MEDIA_CENTAVOS = 100_00
SEVERIDADE_ALTA_CENTAVOS = 1_000_00


class TipoDivergencia(StrEnum):
    AUSENTE_INTERNO = "ausente_interno"
    AUSENTE_EXTERNO = "ausente_externo"
    VALOR_DIVERGENTE = "valor_divergente"
    DATA_DIVERGENTE = "data_divergente"
    DUPLICADO = "duplicado"
    AMBIGUO = "ambiguo"


class Severidade(StrEnum):
    ALTA = "alta"
    MEDIA = "media"
    BAIXA = "baixa"


class CausaProvavel(StrEnum):
    REGISTRO_NAO_RECEBIDO = "registro_nao_recebido"
    ENVIO_REPETIDO = "envio_repetido"
    IDENTIFICACAO_INSUFICIENTE = "identificacao_insuficiente"
    ARREDONDAMENTO = "arredondamento"
    VALOR_ALTERADO = "valor_alterado"
    DEFASAGEM_DE_DATA = "defasagem_de_data"
    DATA_INCORRETA = "data_incorreta"


@dataclass(frozen=True)
class Participante:
    origem: Origem
    pagamento: Pagamento


@dataclass(frozen=True)
class Divergencia:
    """Um caso a investigar.

    Os pendentes são os registros sem par. Os relacionados já estão casados e
    aparecem só como contexto, por disputarem ou repetirem um pendente.
    """

    tipos: tuple[TipoDivergencia, ...]
    causa: CausaProvavel
    severidade: Severidade
    valor_em_aberto_centavos: int
    valor_de_prioridade_centavos: int
    periodo: str
    pendentes: tuple[Participante, ...]
    relacionados: tuple[Participante, ...]

    @property
    def codigo(self) -> str:
        """Identifica o caso pelos registros pendentes: muda se um deles entrar ou sair."""
        chaves = [(item.origem, item.pagamento.identificador) for item in self.pendentes]
        return hashlib.sha256(json.dumps(chaves).encode()).hexdigest()[:10]

    @property
    def pendente_desde(self) -> date:
        return min(item.pagamento.data for item in self.pendentes)


@dataclass(frozen=True)
class Total:
    quantidade: int = 0
    valor_em_aberto_centavos: int = 0

    def somar(self, divergencia: Divergencia) -> "Total":
        return Total(
            self.quantidade + 1,
            self.valor_em_aberto_centavos + divergencia.valor_em_aberto_centavos,
        )


def totalizar(divergencias: Iterable[Divergencia]) -> Total:
    total = Total()
    for divergencia in divergencias:
        total = total.somar(divergencia)
    return total


def totalizar_por_tipo(divergencias: Iterable[Divergencia]) -> dict[TipoDivergencia, Total]:
    """Um caso com valor e data divergentes conta nos dois tipos."""
    totais = {tipo: Total() for tipo in TipoDivergencia}
    for divergencia in divergencias:
        for tipo in divergencia.tipos:
            totais[tipo] = totais[tipo].somar(divergencia)
    return totais


def agrupar_por_periodo_e_causa(
    divergencias: Iterable[Divergencia],
) -> dict[tuple[str, CausaProvavel], Total]:
    grupos: dict[tuple[str, CausaProvavel], Total] = {}
    for divergencia in divergencias:
        chave = (divergencia.periodo, divergencia.causa)
        grupos[chave] = grupos.get(chave, Total()).somar(divergencia)
    return dict(sorted(grupos.items()))


def valor_em_aberto(participantes: Iterable[Participante]) -> int:
    """Diferença entre a soma dos internos e a dos externos."""
    return abs(
        sum(
            item.pagamento.valor_centavos * (1 if item.origem == Origem.INTERNO else -1)
            for item in participantes
        )
    )


def classificar(
    internos: Sequence[Pagamento],
    externos: Sequence[Pagamento],
    casamentos: Iterable[Casamento],
    pendencias: Iterable[Pendencia],
) -> tuple[Divergencia, ...]:
    """Reúne as pendências em casos e devolve os casos por prioridade.

    Cada pendência entra em exatamente um caso.
    """
    participantes = {
        (origem, pagamento.identificador): Participante(origem, pagamento)
        for origem, pagamentos in ((Origem.INTERNO, internos), (Origem.EXTERNO, externos))
        for pagamento in pagamentos
    }
    copias: dict[Hashable, list[Participante]] = {}
    for participante in participantes.values():
        copias.setdefault(_chave_de_copia(participante), []).append(participante)
    casados = {
        participantes[chave]
        for casamento in casamentos
        for chave in (
            (Origem.INTERNO, casamento.interno),
            (Origem.EXTERNO, casamento.externo),
        )
    }
    referencias_comuns = {p.referencia for p in internos} & {p.referencia for p in externos}

    casos = _reunir_em_casos(
        [(participantes[item.origem, item.identificador], item) for item in pendencias],
        referencias_comuns,
    )
    divergencias = []
    for caso in casos:
        candidatos = {
            participante: [
                participantes[_oposta(participante.origem), candidato.identificador]
                for candidato in pendencia.candidatos
            ]
            for participante, pendencia in caso
        }
        repetidos = {
            participante: copias[_chave_de_copia(participante)] for participante in candidatos
        }
        relacionados = {
            vizinho
            for vizinhos in (*candidatos.values(), *repetidos.values())
            for vizinho in vizinhos
            if vizinho in casados
        }
        divergencias.append(
            _criar_divergencia(
                candidatos=candidatos,
                relacionados=relacionados,
                duplicado=any(len(grupo) > 1 for grupo in repetidos.values()),
                motivos={pendencia.motivo for _, pendencia in caso},
            )
        )
    return tuple(sorted(divergencias, key=_prioridade))


def _reunir_em_casos(
    pendentes: list[tuple[Participante, Pendencia]], referencias_comuns: set[str]
) -> list[list[tuple[Participante, Pendencia]]]:
    chaves = [_chaves_de_caso(*pendente, referencias_comuns) for pendente in pendentes]
    indices_por_chave: dict[Hashable, list[int]] = {}
    for indice, chaves_do_pendente in enumerate(chaves):
        for chave in chaves_do_pendente:
            indices_por_chave.setdefault(chave, []).append(indice)

    # Quem compartilha qualquer chave, direta ou indiretamente, fica no mesmo caso.
    casos = []
    visitados: set[int] = set()
    for inicio in range(len(pendentes)):
        if inicio in visitados:
            continue
        visitados.add(inicio)
        a_visitar, caso = [inicio], []
        while a_visitar:
            indice = a_visitar.pop()
            caso.append(pendentes[indice])
            for chave in chaves[indice]:
                # pop: cada grupo só precisa ser percorrido uma vez.
                novos = set(indices_por_chave.pop(chave, ())) - visitados
                visitados |= novos
                a_visitar.extend(novos)
        casos.append(caso)
    return casos


def _chaves_de_caso(
    participante: Participante, pendencia: Pendencia, referencias_comuns: set[str]
) -> list[Hashable]:
    pagamento = participante.pagamento
    if pagamento.referencia in referencias_comuns:
        return [("referencia", pagamento.referencia)]
    chaves: list[Hashable] = [("copia", _chave_de_copia(participante))]
    if pendencia.motivo == MotivoPendencia.AMBIGUO:
        parcial = identificador_parcial(pagamento)
        chaves.append(("aproximado", pagamento.valor_centavos, pagamento.data, parcial))
    return chaves


def _criar_divergencia(
    candidatos: dict[Participante, list[Participante]],
    relacionados: set[Participante],
    duplicado: bool,
    motivos: set[MotivoPendencia],
) -> Divergencia:
    pares = [
        (participante.pagamento, candidato.pagamento)
        for participante, opostos in candidatos.items()
        for candidato in opostos
    ]
    diferenca_valor = max((abs(a.valor_centavos - b.valor_centavos) for a, b in pares), default=0)
    diferenca_dias = max((abs((a.data - b.data).days) for a, b in pares), default=0)

    tipos: tuple[TipoDivergencia, ...]
    if duplicado:
        tipos, causa = (TipoDivergencia.DUPLICADO,), CausaProvavel.ENVIO_REPETIDO
    elif MotivoPendencia.AMBIGUO in motivos:
        tipos, causa = (TipoDivergencia.AMBIGUO,), CausaProvavel.IDENTIFICACAO_INSUFICIENTE
    elif MotivoPendencia.SEM_PAR in motivos:
        (participante,) = candidatos
        tipos = (
            TipoDivergencia.AUSENTE_EXTERNO
            if participante.origem == Origem.INTERNO
            else TipoDivergencia.AUSENTE_INTERNO,
        )
        causa = CausaProvavel.REGISTRO_NAO_RECEBIDO
    else:
        tipos = tuple(
            tipo
            for tipo, diferenca in (
                (TipoDivergencia.VALOR_DIVERGENTE, diferenca_valor),
                (TipoDivergencia.DATA_DIVERGENTE, diferenca_dias),
            )
            if diferenca
        )
        causa = _causa_da_diferenca(diferenca_valor, diferenca_dias)

    # Os relacionados não entram na conta: cada um já está compensado pelo seu par.
    em_aberto = valor_em_aberto(candidatos)
    # Data incorreta quase não deixa valor em aberto; sem isso, um pagamento alto
    # com data errada ficaria no fim da fila.
    prioridade = em_aberto
    if TipoDivergencia.DATA_DIVERGENTE in tipos and diferenca_dias > LIMITE_DEFASAGEM_DIAS:
        envolvidos = (*candidatos, *relacionados)
        prioridade = max(em_aberto, *(item.pagamento.valor_centavos for item in envolvidos))
    return Divergencia(
        tipos=tipos,
        causa=causa,
        severidade=_severidade(tipos, prioridade),
        valor_em_aberto_centavos=em_aberto,
        valor_de_prioridade_centavos=prioridade,
        periodo=_periodo([*candidatos, *relacionados]),
        pendentes=tuple(sorted(candidatos, key=_ordem)),
        relacionados=tuple(sorted(relacionados, key=_ordem)),
    )


def _causa_da_diferenca(diferenca_valor: int, diferenca_dias: int) -> CausaProvavel:
    if diferenca_valor > LIMITE_ARREDONDAMENTO_CENTAVOS:
        return CausaProvavel.VALOR_ALTERADO
    if diferenca_valor > 0:
        return CausaProvavel.ARREDONDAMENTO
    if diferenca_dias > LIMITE_DEFASAGEM_DIAS:
        return CausaProvavel.DATA_INCORRETA
    return CausaProvavel.DEFASAGEM_DE_DATA


def _severidade(tipos: tuple[TipoDivergencia, ...], valor_centavos: int) -> Severidade:
    if valor_centavos >= SEVERIDADE_ALTA_CENTAVOS:
        return Severidade.ALTA
    if valor_centavos >= SEVERIDADE_MEDIA_CENTAVOS:
        return Severidade.MEDIA
    if TipoDivergencia.DUPLICADO in tipos or TipoDivergencia.AMBIGUO in tipos:
        return Severidade.MEDIA
    return Severidade.BAIXA


def _periodo(participantes: list[Participante]) -> str:
    datas: dict[Origem, list[date]] = {origem: [] for origem in Origem}
    for participante in participantes:
        datas[participante.origem].append(participante.pagamento.data)
    return min(datas[Origem.INTERNO] or datas[Origem.EXTERNO]).isoformat()[:7]


def _prioridade(divergencia: Divergencia) -> tuple[int, int, date, tuple[bool, str]]:
    return (
        list(Severidade).index(divergencia.severidade),
        -divergencia.valor_de_prioridade_centavos,
        divergencia.pendente_desde,
        _ordem(divergencia.pendentes[0]),
    )


def _ordem(participante: Participante) -> tuple[bool, str]:
    return participante.origem != Origem.INTERNO, participante.pagamento.identificador


def _oposta(origem: Origem) -> Origem:
    return Origem.EXTERNO if origem == Origem.INTERNO else Origem.INTERNO


def _chave_de_copia(participante: Participante) -> Hashable:
    pagamento = participante.pagamento
    return participante.origem, pagamento.referencia, pagamento.valor_centavos, pagamento.data
