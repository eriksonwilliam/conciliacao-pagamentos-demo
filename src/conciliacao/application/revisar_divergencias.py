from dataclasses import dataclass

from conciliacao.application.classificar_divergencias import (
    RelacaoDeDivergencias,
    levantar_divergencias,
)
from conciliacao.application.ports import Relogio, RepositorioDeRevisoes
from conciliacao.domain.divergencia import Divergencia, Participante
from conciliacao.domain.importacao import Origem
from conciliacao.domain.revisao import (
    Acao,
    Assinatura,
    Decisao,
    DecisaoInvalida,
    anular,
    decidir,
)


@dataclass(frozen=True)
class RevisarDivergencias:
    repositorio: RepositorioDeRevisoes
    agora: Relogio

    def casar(self, interno: str, externo: str, assinatura: Assinatura) -> Decisao:
        with self.repositorio.transacao():
            relacao = levantar_divergencias(self.repositorio)
            participantes = [
                _buscar_pendente(relacao, Origem.INTERNO, interno),
                _buscar_pendente(relacao, Origem.EXTERNO, externo),
            ]
            decisao = self._registrar(Acao.CASAR, assinatura, participantes, relacao)
            self.repositorio.salvar_casamento_manual(decisao.numero, interno, externo)
            return decisao

    def marcar_como_esperado(self, codigo: str, assinatura: Assinatura) -> Decisao:
        return self._decidir_sobre_caso(Acao.ESPERADO, codigo, assinatura)

    def manter_pendente(self, codigo: str, assinatura: Assinatura) -> Decisao:
        return self._decidir_sobre_caso(Acao.MANTER, codigo, assinatura)

    def desfazer(self, numero: int, assinatura: Assinatura) -> Decisao:
        with self.repositorio.transacao():
            historico = self.repositorio.listar_decisoes()
            decisao = anular(len(historico) + 1, numero, assinatura, self.agora(), historico)
            self.repositorio.salvar_decisao(decisao)
            self.repositorio.remover_casamento_manual(numero)
            return decisao

    def historico(self) -> list[Decisao]:
        with self.repositorio.transacao():
            return self.repositorio.listar_decisoes()

    def _decidir_sobre_caso(self, acao: Acao, codigo: str, assinatura: Assinatura) -> Decisao:
        with self.repositorio.transacao():
            relacao = levantar_divergencias(self.repositorio)
            caso = _buscar_caso(relacao, codigo)
            return self._registrar(acao, assinatura, list(caso.pendentes), relacao)

    def _registrar(
        self,
        acao: Acao,
        assinatura: Assinatura,
        participantes: list[Participante],
        relacao: RelacaoDeDivergencias,
    ) -> Decisao:
        # O histórico nunca perde itens, então o tamanho dá o próximo número.
        numero = len(relacao.historico) + 1
        decisao = decidir(numero, acao, assinatura, self.agora(), participantes)
        self.repositorio.salvar_decisao(decisao)
        return decisao


def _buscar_caso(relacao: RelacaoDeDivergencias, codigo: str) -> Divergencia:
    for divergencia in relacao.divergencias:
        if divergencia.codigo == codigo:
            return divergencia
    raise DecisaoInvalida(f"o caso {codigo!r} não está na fila")


def _buscar_pendente(
    relacao: RelacaoDeDivergencias, origem: Origem, identificador: str
) -> Participante:
    for divergencia in relacao.divergencias:
        for participante in divergencia.pendentes:
            if (participante.origem, participante.pagamento.identificador) == (
                origem,
                identificador,
            ):
                return participante
    raise DecisaoInvalida(f"o registro {origem} {identificador!r} não está na fila")
