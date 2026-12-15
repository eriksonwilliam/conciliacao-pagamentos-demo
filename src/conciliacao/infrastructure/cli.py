import argparse
import sqlite3
import sys
import uuid
from collections.abc import Sequence
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from conciliacao.application.classificar_divergencias import (
    ClassificarDivergencias,
    ConciliacaoDesatualizada,
    RelacaoDeDivergencias,
)
from conciliacao.application.conciliar_registros import ConciliarRegistros
from conciliacao.application.importar_arquivo import ImportarArquivo, ResultadoImportacao
from conciliacao.domain.casamento import Conciliacao, Pendencia
from conciliacao.domain.divergencia import (
    Divergencia,
    Participante,
    Total,
    agrupar_por_periodo_e_causa,
    totalizar,
    totalizar_por_tipo,
)
from conciliacao.domain.importacao import ArquivoInvalido, Origem
from conciliacao.infrastructure.repositorio_sqlite import RepositorioSqlite


def executar(argumentos: Sequence[str] | None = None) -> int:
    opcoes = _criar_analisador().parse_args(argumentos)
    try:
        resumo = opcoes.comando(opcoes)
    except ArquivoInvalido as erro:
        print(f"Arquivo recusado: {erro}", file=sys.stderr)
        return 1
    except ConciliacaoDesatualizada as erro:
        print(f"{erro}; execute o comando conciliar antes", file=sys.stderr)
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
    with closing(_abrir_banco_existente(opcoes.banco)) as conexao:
        caso_de_uso = ConciliarRegistros(RepositorioSqlite(conexao), _agora, _novo_id)
        return formatar_conciliacao(caso_de_uso.executar())


def _listar_divergencias(opcoes: argparse.Namespace) -> str:
    with closing(_abrir_banco_existente(opcoes.banco)) as conexao:
        return formatar_divergencias(ClassificarDivergencias(RepositorioSqlite(conexao)).executar())


def _abrir_banco_existente(banco: Path) -> sqlite3.Connection:
    # O SQLite criaria um banco vazio, e um caminho errado pareceria "nada a conciliar".
    if not banco.is_file():
        raise FileNotFoundError(f"banco não encontrado: {banco}")
    return sqlite3.connect(banco)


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


def formatar_divergencias(relacao: RelacaoDeDivergencias) -> str:
    divergencias = relacao.divergencias
    partes = [
        f"Registros: {relacao.total_registros}",
        f"  conciliados: {relacao.total_conciliados}",
        f"  em divergência: {relacao.total_em_divergencia}",
        f"Divergências: {_formatar_total(totalizar(divergencias))}",
        "Por tipo:",
    ]
    partes += [
        f"  {tipo}: {_formatar_total(total)}"
        for tipo, total in totalizar_por_tipo(divergencias).items()
    ]
    if divergencias:
        partes.append("Por período e causa provável:")
        partes += [
            f"  {periodo} {causa}: {_formatar_total(total)}"
            for (periodo, causa), total in agrupar_por_periodo_e_causa(divergencias).items()
        ]
        partes.append("Casos por prioridade:")
        for divergencia in divergencias:
            partes += _formatar_divergencia(divergencia, relacao)
    return "\n".join(partes)


def _formatar_divergencia(divergencia: Divergencia, relacao: RelacaoDeDivergencias) -> list[str]:
    def formatar(participante: Participante, situacao: str) -> str:
        pagamento = participante.pagamento
        procedencia = relacao.procedencias[participante.origem, pagamento.identificador]
        return (
            f"    {participante.origem} {pagamento.identificador} {pagamento.data.isoformat()}"
            f" {_formatar_centavos(pagamento.valor_centavos)} {pagamento.referencia}"
            f" ({situacao}; {procedencia.nome_arquivo}, linha {procedencia.linha},"
            f" importação {procedencia.importacao_id})"
        )

    return [
        f"  [{divergencia.severidade}] {' + '.join(divergencia.tipos)}:"
        f" {_formatar_centavos(divergencia.valor_em_aberto_centavos)} em aberto,"
        f" {divergencia.periodo}, {divergencia.causa}",
        *(formatar(item, "pendente") for item in divergencia.pendentes),
        *(formatar(item, "já casado") for item in divergencia.relacionados),
    ]


def _formatar_total(total: Total) -> str:
    return f"{total.quantidade} ({_formatar_centavos(total.valor_em_aberto_centavos)} em aberto)"


def _formatar_centavos(centavos: int) -> str:
    return f"{centavos // 100}.{centavos % 100:02d}"


def _criar_analisador() -> argparse.ArgumentParser:
    analisador = argparse.ArgumentParser(prog="conciliacao")
    comandos = analisador.add_subparsers(required=True, metavar="comando")
    importar = comandos.add_parser("importar", help="importa um arquivo CSV fictício")
    importar.add_argument("arquivo", type=Path)
    importar.add_argument("--origem", type=Origem, choices=list(Origem), required=True)
    importar.set_defaults(comando=_importar)
    conciliar = comandos.add_parser("conciliar", help="casa registros internos e externos")
    conciliar.set_defaults(comando=_conciliar)
    divergencias = comandos.add_parser("divergencias", help="classifica o que não conciliou")
    divergencias.set_defaults(comando=_listar_divergencias)
    for comando in (importar, conciliar, divergencias):
        comando.add_argument("--banco", type=Path, default=Path("conciliacao.db"))
    return analisador
