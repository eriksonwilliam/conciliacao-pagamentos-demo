import hashlib
from dataclasses import dataclass

from conciliacao.application.ports import GeradorDeId, Relogio, RepositorioDeImportacoes
from conciliacao.domain.importacao import Importacao, Origem, ler_linhas, validar_linhas


@dataclass(frozen=True)
class ResultadoImportacao:
    importacao: Importacao
    repetida: bool


@dataclass(frozen=True)
class ImportarArquivo:
    repositorio: RepositorioDeImportacoes
    agora: Relogio
    novo_id: GeradorDeId

    def executar(self, nome_arquivo: str, conteudo: bytes, origem: Origem) -> ResultadoImportacao:
        linhas = ler_linhas(conteudo)
        sha256 = hashlib.sha256(conteudo).hexdigest()

        with self.repositorio.transacao():
            anterior = self.repositorio.buscar_por_hash(origem, sha256)
            if anterior is not None:
                return ResultadoImportacao(anterior, repetida=True)

            registros, rejeitadas = validar_linhas(
                linhas,
                lambda identificador: self.repositorio.buscar_pagamento(origem, identificador),
            )
            importacao = Importacao(
                id=self.novo_id(),
                nome_arquivo=nome_arquivo,
                sha256=sha256,
                origem=origem,
                importado_em=self.agora(),
                registros=registros,
                rejeitadas=rejeitadas,
            )
            self.repositorio.salvar(importacao)
            return ResultadoImportacao(importacao, repetida=False)
