import argparse
import re
import sqlite3
import sys
import uuid
from collections.abc import Sequence
from contextlib import closing
from datetime import UTC, date, datetime
from pathlib import Path

from conciliacao.application.classificar_divergencias import (
    ClassificarDivergencias,
    ConciliacaoDesatualizada,
    RelacaoDeDivergencias,
)
from conciliacao.application.conciliar_registros import ConciliarRegistros
from conciliacao.application.emitir_relatorio import EmitirRelatorio
from conciliacao.application.importar_arquivo import ImportarArquivo, ResultadoImportacao
from conciliacao.application.revisar_divergencias import RevisarDivergencias
from conciliacao.domain.casamento import Conciliacao, Pendencia
from conciliacao.domain.divergencia import (
    Divergencia,
    Participante,
    TipoDivergencia,
    Total,
    agrupar_por_periodo_e_causa,
    totalizar,
    totalizar_por_tipo,
)
from conciliacao.domain.importacao import ArquivoInvalido, Origem
from conciliacao.domain.revisao import (
    Acao,
    Assinatura,
    Decisao,
    DecisaoInvalida,
    ultima_analise,
)
from conciliacao.infrastructure.repositorio_sqlite import RepositorioSqlite
from conciliacao.infrastructure.saida_relatorio import (
    exportar_relatorio,
    formatar_centavos,
    formatar_relatorio,
)


def executar(argumentos: Sequence[str] | None = None) -> int:
    opcoes = _criar_analisador().parse_args(argumentos)
    try:
        resumo = opcoes.comando(opcoes)
    except ArquivoInvalido as erro:
        print(f"Arquivo recusado: {erro}", file=sys.stderr)
        return 1
    except DecisaoInvalida as erro:
        print(f"Decisão recusada: {erro}", file=sys.stderr)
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


def _mostrar_fila(opcoes: argparse.Namespace) -> str:
    with closing(_abrir_banco_existente(opcoes.banco)) as conexao:
        relacao = ClassificarDivergencias(RepositorioSqlite(conexao)).executar()
        return formatar_fila(relacao, _agora().date())


def _decidir(opcoes: argparse.Namespace) -> str:
    assinatura = Assinatura(opcoes.autor, opcoes.comentario)
    with closing(_abrir_banco_existente(opcoes.banco)) as conexao:
        revisar = RevisarDivergencias(RepositorioSqlite(conexao), _agora)
        match opcoes.acao:
            case Acao.CASAR:
                decisao = revisar.casar(opcoes.interno, opcoes.externo, assinatura)
            case Acao.ESPERADO:
                decisao = revisar.marcar_como_esperado(opcoes.codigo, assinatura)
            case Acao.MANTER:
                decisao = revisar.manter_pendente(opcoes.codigo, assinatura)
            case _:
                decisao = revisar.desfazer(opcoes.numero, assinatura)
    return f"Decisão registrada\n{_formatar_decisao(decisao)}"


def _mostrar_historico(opcoes: argparse.Namespace) -> str:
    with closing(_abrir_banco_existente(opcoes.banco)) as conexao:
        historico = RevisarDivergencias(RepositorioSqlite(conexao), _agora).historico()
    return formatar_historico(historico)


def _emitir_relatorio(opcoes: argparse.Namespace) -> str:
    with closing(_abrir_banco_existente(opcoes.banco)) as conexao:
        emitido = EmitirRelatorio(RepositorioSqlite(conexao)).executar(opcoes.periodo, opcoes.tipo)
    texto = formatar_relatorio(emitido.relatorio, opcoes.tipo)
    if opcoes.exportar is None:
        return texto
    exportar_relatorio(emitido, opcoes.exportar)
    return f"{texto}\nExportado para: {opcoes.exportar}"


def _ler_periodo(texto: str) -> str:
    if not re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])", texto):
        raise argparse.ArgumentTypeError(f"período fora do formato AAAA-MM: {texto!r}")
    return texto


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
    partes.append(f"Registros esperados: {conciliacao.total_esperados}")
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
        f"  esperados: {relacao.total_esperados}",
        f"Divergências: {_formatar_total(totalizar(divergencias))}",
        f"Casos esperados: {_formatar_total(totalizar(relacao.esperadas))}",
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


def formatar_fila(relacao: RelacaoDeDivergencias, hoje: date) -> str:
    partes = [
        f"Na fila: {_formatar_total(totalizar(relacao.divergencias))}",
        f"Casos esperados: {_formatar_total(totalizar(relacao.esperadas))}",
        f"Registros conciliados: {relacao.total_conciliados} de {relacao.total_registros}",
    ]
    for divergencia in relacao.divergencias:
        dias = max(0, (hoje - divergencia.pendente_desde).days)
        partes.append(f"Caso {divergencia.codigo}, idade {dias} dia(s)")
        partes += _formatar_divergencia(divergencia, relacao)
        analise = ultima_analise(divergencia, relacao.historico)
        if analise is not None:
            partes.append(
                f"    última análise: {analise.assinatura.autor}: {analise.assinatura.comentario}"
            )
    return "\n".join(partes)


def formatar_historico(historico: list[Decisao]) -> str:
    anuladas = {decisao.anula: decisao.numero for decisao in historico}
    partes = [f"Decisões: {len(historico)}"]
    for decisao in historico:
        texto = _formatar_decisao(decisao)
        if decisao.numero in anuladas:
            texto += f"\n    desfeita pela decisão {anuladas[decisao.numero]}"
        partes.append(texto)
    return "\n".join(partes)


def _formatar_decisao(decisao: Decisao) -> str:
    acao = str(decisao.acao)
    if decisao.anula is not None:
        acao += f" a decisão {decisao.anula}"
    registros = sorted(decisao.registros, key=lambda item: (item[0] != Origem.INTERNO, item[1]))
    return (
        f"  {decisao.numero}. {acao}, {decisao.assinatura.autor},"
        f" {decisao.decidida_em.isoformat()}\n"
        f"    comentário: {decisao.assinatura.comentario}\n"
        f"    registros: {', '.join(' '.join(item) for item in registros)}\n"
        f"    valor em aberto: {formatar_centavos(decisao.valor_em_aberto_centavos)}"
    )


def _formatar_divergencia(divergencia: Divergencia, relacao: RelacaoDeDivergencias) -> list[str]:
    def formatar(participante: Participante, situacao: str) -> str:
        pagamento = participante.pagamento
        procedencia = relacao.procedencias[participante.origem, pagamento.identificador]
        return (
            f"    {participante.origem} {pagamento.identificador} {pagamento.data.isoformat()}"
            f" {formatar_centavos(pagamento.valor_centavos)} {pagamento.referencia}"
            f" ({situacao}; {procedencia.nome_arquivo}, linha {procedencia.linha},"
            f" importação {procedencia.importacao_id})"
        )

    prioridade = ""
    if divergencia.valor_de_prioridade_centavos != divergencia.valor_em_aberto_centavos:
        valor = formatar_centavos(divergencia.valor_de_prioridade_centavos)
        prioridade = f" (priorizado pelo valor envolvido, {valor})"
    return [
        f"  [{divergencia.severidade}] {' + '.join(divergencia.tipos)}:"
        f" {formatar_centavos(divergencia.valor_em_aberto_centavos)} em aberto{prioridade},"
        f" {divergencia.periodo}, {divergencia.causa}",
        *(formatar(item, "pendente") for item in divergencia.pendentes),
        *(formatar(item, "já casado") for item in divergencia.relacionados),
    ]


def _formatar_total(total: Total) -> str:
    return f"{total.quantidade} ({formatar_centavos(total.valor_em_aberto_centavos)} em aberto)"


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
    fila = comandos.add_parser("fila", help="lista os casos a revisar, por prioridade")
    fila.set_defaults(comando=_mostrar_fila)
    historico = comandos.add_parser("historico", help="mostra todas as decisões")
    historico.set_defaults(comando=_mostrar_historico)

    relatorio = comandos.add_parser("relatorio", help="resume a conciliação por período")
    relatorio.set_defaults(comando=_emitir_relatorio)
    relatorio.add_argument("--periodo", type=_ler_periodo, metavar="AAAA-MM")
    relatorio.add_argument("--tipo", type=TipoDivergencia, choices=list(TipoDivergencia))
    relatorio.add_argument("--exportar", type=Path, metavar="PASTA")

    casar = comandos.add_parser(Acao.CASAR, help="casa manualmente dois registros pendentes")
    casar.add_argument("--interno", required=True)
    casar.add_argument("--externo", required=True)
    esperado = comandos.add_parser(Acao.ESPERADO, help="tira da fila um caso esperado")
    esperado.add_argument("codigo")
    manter = comandos.add_parser(Acao.MANTER, help="registra a análise e mantém o caso na fila")
    manter.add_argument("codigo")
    desfazer = comandos.add_parser(Acao.DESFAZER, help="desfaz uma decisão")
    desfazer.add_argument("numero", type=int)
    decisoes = {
        Acao.CASAR: casar,
        Acao.ESPERADO: esperado,
        Acao.MANTER: manter,
        Acao.DESFAZER: desfazer,
    }
    for acao, comando in decisoes.items():
        comando.add_argument("--autor", required=True, help="autor fictício, como FIC-ana")
        comando.add_argument("--comentario", required=True)
        comando.set_defaults(comando=_decidir, acao=acao)

    consultas = (divergencias, fila, historico, relatorio)
    for comando in (importar, conciliar, *consultas, *decisoes.values()):
        comando.add_argument("--banco", type=Path, default=Path("conciliacao.db"))
    return analisador
