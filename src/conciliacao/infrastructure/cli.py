import argparse
import sqlite3
import sys
import uuid
from collections.abc import Sequence
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from conciliacao.application.conciliar_registros import ConciliarRegistros
from conciliacao.application.importar_arquivo import ImportarArquivo, ResultadoImportacao
from conciliacao.domain.casamento import Conciliacao, Pendencia
from conciliacao.domain.importacao import ArquivoInvalido, Origem
from conciliacao.infrastructure.repositorio_sqlite import RepositorioSqlite


def executar(argumentos: Sequence[str] | None = None) -> int:
    opcoes = _criar_analisador().parse_args(argumentos)
    try:
        resumo = opcoes.comando(opcoes)
    except ArquivoInvalido as erro:
        print(f"Arquivo recusado: {erro}", file=sys.stderr)
        return 1
    except (OSError, sqlite3.Error) as erro:
        print(f"Falha na execução: {erro}", file=sys.stderr)
        return 1
    print(resumo)
    return 0


def _importar(opcoes: argparse.Namespace) -> str:
    conteudo = opcoes.arquivo.read_bytes()
    with closing(sqlite3.connect(opcoes.banco)) as conexao:
        caso_de_uso = ImportarArquivo(RepositorioSqlite(conexao), _agora, _novo_id)
        return formatar_resumo(caso_de_uso.executar(opcoes.arquivo.name, conteudo, opcoes.origem))


def _conciliar(opcoes: argparse.Namespace) -> str:
    # O SQLite criaria um banco vazio, e um caminho errado pareceria "nada a conciliar".
    if not opcoes.banco.is_file():
        raise FileNotFoundError(f"banco não encontrado: {opcoes.banco}")
    with closing(sqlite3.connect(opcoes.banco)) as conexao:
        caso_de_uso = ConciliarRegistros(RepositorioSqlite(conexao), _agora, _novo_id)
        return formatar_conciliacao(caso_de_uso.executar())


def _agora() -> datetime:
    return datetime.now(UTC)


def _novo_id() -> str:
    return str(uuid.uuid4())


def formatar_resumo(resultado: ResultadoImportacao) -> str:
    importacao = resultado.importacao
    situacao = "repetida, nada foi gravado" if resultado.repetida else "nova"
    partes = [
        f"Importação {importacao.id} ({situacao})",
        f"Arquivo: {importacao.nome_arquivo}",
        f"SHA-256: {importacao.sha256}",
        f"Origem: {importacao.origem}",
        f"Importado em: {importacao.importado_em.isoformat()}",
        f"Linhas: {importacao.total_linhas}",
        f"Aceitos: {importacao.total_aceitos}",
        f"Rejeitados: {importacao.total_rejeitados}",
    ]
    if importacao.rejeitadas:
        partes.append("Motivos:")
        partes += [
            f"  {codigo}: {quantidade}"
            for codigo, quantidade in importacao.contagem_por_motivo.items()
        ]
        partes.append("Linhas rejeitadas:")
        partes += [
            f"  linha {item.linha}: [{motivo.codigo}] {motivo.mensagem}"
            for item in importacao.rejeitadas
            for motivo in item.motivos
        ]
    return "\n".join(partes)


def formatar_conciliacao(conciliacao: Conciliacao) -> str:
    partes = [
        f"Conciliação {conciliacao.id}",
        f"Executada em: {conciliacao.executada_em.isoformat()}",
        f"Casamentos novos: {len(conciliacao.casamentos)}",
    ]
    partes += [
        f"  {regra}: {quantidade}" for regra, quantidade in conciliacao.casamentos_por_regra.items()
    ]
    partes.append(f"Registros pendentes: {len(conciliacao.pendencias)}")
    partes += [
        f"  {motivo}: {quantidade}"
        for motivo, quantidade in conciliacao.pendencias_por_motivo.items()
    ]
    if conciliacao.casamentos:
        partes.append("Casamentos:")
        partes += [
            f"  {item.interno} = {item.externo} [{item.regra}, confiança {item.confianca}]"
            for item in conciliacao.casamentos
        ]
    if conciliacao.pendencias:
        partes.append("Pendências:")
        partes += [f"  {_formatar_pendencia(item)}" for item in conciliacao.pendencias]
    return "\n".join(partes)


def _formatar_pendencia(pendencia: Pendencia) -> str:
    texto = f"{pendencia.origem} {pendencia.identificador}: [{pendencia.motivo}]"
    candidatos = [
        candidato.identificador
        if candidato.casado_com is None
        else f"{candidato.identificador} (já casado com {candidato.casado_com})"
        for candidato in pendencia.candidatos
    ]
    return f"{texto} candidatos: {', '.join(candidatos)}" if candidatos else texto


def _criar_analisador() -> argparse.ArgumentParser:
    analisador = argparse.ArgumentParser(prog="conciliacao")
    comandos = analisador.add_subparsers(required=True, metavar="comando")
    importar = comandos.add_parser("importar", help="importa um arquivo CSV fictício")
    importar.add_argument("arquivo", type=Path)
    importar.add_argument("--origem", type=Origem, choices=list(Origem), required=True)
    importar.set_defaults(comando=_importar)
    conciliar = comandos.add_parser("conciliar", help="casa registros internos e externos")
    conciliar.set_defaults(comando=_conciliar)
    for comando in (importar, conciliar):
        comando.add_argument("--banco", type=Path, default=Path("conciliacao.db"))
    return analisador
