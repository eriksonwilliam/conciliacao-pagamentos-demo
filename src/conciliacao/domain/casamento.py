"""Regras de casamento automático entre registros internos e externos fictícios."""

from collections import Counter
from collections.abc import Callable, Hashable, Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from conciliacao.domain.importacao import Origem, Pagamento


class Regra(StrEnum):
    REFERENCIA_EXATA = "referencia_exata"
    VALOR_DATA_IDENTIFICADOR = "valor_data_identificador"
    MANUAL = "manual"


REGRAS_AUTOMATICAS = (Regra.REFERENCIA_EXATA, Regra.VALOR_DATA_IDENTIFICADOR)


class Confianca(StrEnum):
    ALTA = "alta"
    MEDIA = "media"
    MANUAL = "manual"


CONFIANCA_POR_REGRA = {
    Regra.REFERENCIA_EXATA: Confianca.ALTA,
    Regra.VALOR_DATA_IDENTIFICADOR: Confianca.MEDIA,
    Regra.MANUAL: Confianca.MANUAL,
}


class MotivoPendencia(StrEnum):
    AMBIGUO = "ambiguo"
    REFERENCIA_COM_DIFERENCA = "referencia_com_diferenca"
    SEM_PAR = "sem_par"


@dataclass(frozen=True)
class Casamento:
    interno: str
    externo: str
    regra: Regra

    @property
    def confianca(self) -> Confianca:
        return CONFIANCA_POR_REGRA[self.regra]


@dataclass(frozen=True)
class Candidato:
    identificador: str
    casado_com: str | None = None


@dataclass(frozen=True)
class Pendencia:
    origem: Origem
    identificador: str
    motivo: MotivoPendencia
    candidatos: tuple[Candidato, ...] = ()


@dataclass(frozen=True)
class Conciliacao:
    id: str
    executada_em: datetime
    casamentos: tuple[Casamento, ...]
    pendencias: tuple[Pendencia, ...]
    total_esperados: int = 0

    @property
    def casamentos_por_regra(self) -> dict[Regra, int]:
        contagem = Counter(casamento.regra for casamento in self.casamentos)
        return {regra: contagem[regra] for regra in REGRAS_AUTOMATICAS}

    @property
    def pendencias_por_motivo(self) -> dict[MotivoPendencia, int]:
        contagem = Counter(pendencia.motivo for pendencia in self.pendencias)
        return {motivo: contagem[motivo] for motivo in MotivoPendencia}


type _Chave = tuple[Origem, str]
type _Pares = dict[_Chave, str]
type _Lados = dict[Origem, list[Pagamento]]


def casar(
    internos: Sequence[Pagamento],
    externos: Sequence[Pagamento],
    existentes: Iterable[Casamento] = (),
) -> tuple[tuple[Casamento, ...], tuple[Pendencia, ...]]:
    """Casa o que for inequívoco e devolve os casamentos novos e todas as pendências.

    Recebe todos os registros, inclusive os já casados: eles não mudam de par, mas
    continuam contando como candidatos, para que um registro novo que dispute com
    eles fique ambíguo em vez de ser casado.
    """
    lados: _Lados = {Origem.INTERNO: list(internos), Origem.EXTERNO: list(externos)}
    pares: _Pares = {}
    for casamento in existentes:
        _registrar_par(pares, casamento)

    referencias_comuns = {p.referencia for p in internos} & {p.referencia for p in externos}

    casamentos, pendencias = _aplicar_regra(
        Regra.REFERENCIA_EXATA,
        _filtrar(lados, lambda _, pagamento: pagamento.referencia in referencias_comuns),
        lambda pagamento: (pagamento.referencia, pagamento.valor_centavos, pagamento.data),
        pares,
    )
    pendencias += _referencias_com_diferenca(lados, referencias_comuns, pares, pendencias)

    # Referência presente dos dois lados já foi decidida acima. Só os casados
    # voltam aqui, como concorrentes.
    casamentos_aproximados, ambiguos = _aplicar_regra(
        Regra.VALOR_DATA_IDENTIFICADOR,
        _filtrar(
            lados,
            lambda origem, pagamento: (
                identificador_parcial(pagamento) != ""
                and (
                    pagamento.referencia not in referencias_comuns
                    or (origem, pagamento.identificador) in pares
                )
            ),
        ),
        lambda pagamento: (
            pagamento.valor_centavos,
            pagamento.data,
            identificador_parcial(pagamento),
        ),
        pares,
    )
    casamentos += casamentos_aproximados
    pendencias += ambiguos

    resolvidos = pares.keys() | _chaves(pendencias)
    pendencias += [
        Pendencia(origem, pagamento.identificador, MotivoPendencia.SEM_PAR)
        for origem, pagamentos in lados.items()
        for pagamento in pagamentos
        if (origem, pagamento.identificador) not in resolvidos
    ]

    # A ordenação torna o resultado independente da ordem de entrada.
    return (
        tuple(sorted(casamentos, key=lambda item: item.interno)),
        tuple(
            sorted(
                pendencias,
                key=lambda item: (item.origem != Origem.INTERNO, item.identificador),
            )
        ),
    )


def _aplicar_regra(
    regra: Regra,
    lados: _Lados,
    chave: Callable[[Pagamento], Hashable],
    pares: _Pares,
) -> tuple[list[Casamento], list[Pendencia]]:
    grupos: dict[Hashable, _Lados] = {}
    for origem, pagamentos in lados.items():
        for pagamento in pagamentos:
            grupo = grupos.setdefault(chave(pagamento), {lado: [] for lado in Origem})
            grupo[origem].append(pagamento)

    casamentos: list[Casamento] = []
    pendencias: list[Pendencia] = []
    for grupo in grupos.values():
        internos, externos = grupo[Origem.INTERNO], grupo[Origem.EXTERNO]
        if not internos or not externos:
            continue
        livres = [
            (origem, pagamento.identificador)
            for origem, pagamentos in grupo.items()
            for pagamento in pagamentos
            if (origem, pagamento.identificador) not in pares
        ]
        if len(internos) == len(externos) == 1 and len(livres) == 2:
            casamento = Casamento(internos[0].identificador, externos[0].identificador, regra)
            _registrar_par(pares, casamento)
            casamentos.append(casamento)
            continue
        pendencias += [
            Pendencia(
                origem,
                identificador,
                MotivoPendencia.AMBIGUO,
                _candidatos(origem, grupo, pares),
            )
            for origem, identificador in livres
        ]
    return casamentos, pendencias


def _referencias_com_diferenca(
    lados: _Lados, referencias_comuns: set[str], pares: _Pares, ambiguos: list[Pendencia]
) -> list[Pendencia]:
    resolvidos = pares.keys() | _chaves(ambiguos)
    por_referencia: dict[str, _Lados] = {
        referencia: {lado: [] for lado in Origem} for referencia in referencias_comuns
    }
    for origem, pagamentos in lados.items():
        for pagamento in pagamentos:
            if pagamento.referencia in referencias_comuns:
                por_referencia[pagamento.referencia][origem].append(pagamento)
    return [
        Pendencia(
            origem,
            pagamento.identificador,
            MotivoPendencia.REFERENCIA_COM_DIFERENCA,
            _candidatos(origem, grupo, pares),
        )
        for grupo in por_referencia.values()
        for origem, pagamentos in grupo.items()
        for pagamento in pagamentos
        if (origem, pagamento.identificador) not in resolvidos
    ]


def _candidatos(origem: Origem, grupo: _Lados, pares: _Pares) -> tuple[Candidato, ...]:
    oposta = Origem.EXTERNO if origem == Origem.INTERNO else Origem.INTERNO
    identificadores = sorted(pagamento.identificador for pagamento in grupo[oposta])
    return tuple(Candidato(item, pares.get((oposta, item))) for item in identificadores)


def _filtrar(lados: _Lados, condicao: Callable[[Origem, Pagamento], bool]) -> _Lados:
    return {
        origem: [pagamento for pagamento in pagamentos if condicao(origem, pagamento)]
        for origem, pagamentos in lados.items()
    }


def identificador_parcial(pagamento: Pagamento) -> str:
    return pagamento.identificador.rpartition("-")[2]


def _registrar_par(pares: _Pares, casamento: Casamento) -> None:
    pares[Origem.INTERNO, casamento.interno] = casamento.externo
    pares[Origem.EXTERNO, casamento.externo] = casamento.interno


def _chaves(pendencias: list[Pendencia]) -> set[_Chave]:
    return {(pendencia.origem, pendencia.identificador) for pendencia in pendencias}
