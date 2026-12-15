import argparse
import sqlite3
import sys
import uuid
from collections.abc import Sequence
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from conciliacao.application.importar_arquivo import ImportarArquivo, ResultadoImportacao
from conciliacao.domain.importacao import ArquivoInvalido, Origem
from conciliacao.infrastructure.repositorio_sqlite import RepositorioSqlite


def executar(argumentos: Sequence[str] | None = None) -> int:
    opcoes = _criar_analisador().parse_args(argumentos)
    try:
        conteudo = opcoes.arquivo.read_bytes()
        with closing(sqlite3.connect(opcoes.banco)) as conexao:
            caso_de_uso = ImportarArquivo(
                repositorio=RepositorioSqlite(conexao),
                agora=lambda: datetime.now(UTC),
                novo_id=lambda: str(uuid.uuid4()),
            )
            resultado = caso_de_uso.executar(opcoes.arquivo.name, conteudo, opcoes.origem)
    except ArquivoInvalido as erro:
        print(f"Arquivo recusado: {erro}", file=sys.stderr)
        return 1
    except (OSError, sqlite3.Error) as erro:
        print(f"Falha na importação: {erro}", file=sys.stderr)
        return 1
    print(formatar_resumo(resultado))
    return 0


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


def _criar_analisador() -> argparse.ArgumentParser:
    analisador = argparse.ArgumentParser(prog="conciliacao")
    comandos = analisador.add_subparsers(required=True, metavar="comando")
    importar = comandos.add_parser("importar", help="importa um arquivo CSV fictício")
    importar.add_argument("arquivo", type=Path)
    importar.add_argument("--origem", type=Origem, choices=list(Origem), required=True)
    importar.add_argument("--banco", type=Path, default=Path("conciliacao.db"))
    return analisador
