import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime

from conciliacao.domain.casamento import Casamento, Conciliacao, Regra
from conciliacao.domain.importacao import (
    CodigoMotivo,
    Importacao,
    LinhaRejeitada,
    Motivo,
    Origem,
    Pagamento,
    Procedencia,
    Registro,
)
from conciliacao.domain.revisao import Acao, Assinatura, Decisao

# Cada item é uma versão do esquema. Migração aplicada não muda: acrescente outra.
MIGRACOES: tuple[tuple[str, ...], ...] = (
    (
        # UNIQUE (origem, sha256) impede repetir o arquivo e serve a buscar_por_hash.
        """
        CREATE TABLE importacoes (
            id TEXT PRIMARY KEY,
            nome_arquivo TEXT NOT NULL,
            sha256 TEXT NOT NULL,
            origem TEXT NOT NULL CHECK (origem IN ('interno', 'externo')),
            importado_em TEXT NOT NULL,
            total_aceitos INTEGER NOT NULL,
            total_rejeitados INTEGER NOT NULL,
            UNIQUE (origem, sha256)
        )
        """,
        # UNIQUE (origem, identificador) impede duplicar e serve a buscar_pagamento.
        """
        CREATE TABLE registros (
            importacao_id TEXT NOT NULL REFERENCES importacoes (id),
            linha INTEGER NOT NULL,
            origem TEXT NOT NULL,
            identificador TEXT NOT NULL,
            data TEXT NOT NULL,
            valor_centavos INTEGER NOT NULL CHECK (valor_centavos > 0),
            referencia TEXT NOT NULL,
            PRIMARY KEY (importacao_id, linha),
            UNIQUE (origem, identificador)
        )
        """,
        """
        CREATE TABLE linhas_rejeitadas (
            importacao_id TEXT NOT NULL REFERENCES importacoes (id),
            linha INTEGER NOT NULL,
            conteudo TEXT NOT NULL,
            PRIMARY KEY (importacao_id, linha)
        )
        """,
        """
        CREATE TABLE motivos_rejeicao (
            importacao_id TEXT NOT NULL,
            linha INTEGER NOT NULL,
            ordem INTEGER NOT NULL,
            codigo TEXT NOT NULL,
            mensagem TEXT NOT NULL,
            PRIMARY KEY (importacao_id, linha, ordem),
            FOREIGN KEY (importacao_id, linha)
                REFERENCES linhas_rejeitadas (importacao_id, linha)
        )
        """,
    ),
    (
        """
        CREATE TABLE conciliacoes (
            id TEXT PRIMARY KEY,
            executada_em TEXT NOT NULL
        )
        """,
        # As colunas de origem são fixas para que as chaves estrangeiras garantam
        # que cada lado existe. Os UNIQUE impedem um registro de ter dois pares.
        """
        CREATE TABLE casamentos (
            conciliacao_id TEXT NOT NULL REFERENCES conciliacoes (id),
            origem_interna TEXT NOT NULL DEFAULT 'interno' CHECK (origem_interna = 'interno'),
            identificador_interno TEXT NOT NULL UNIQUE,
            origem_externa TEXT NOT NULL DEFAULT 'externo' CHECK (origem_externa = 'externo'),
            identificador_externo TEXT NOT NULL UNIQUE,
            regra TEXT NOT NULL,
            confianca TEXT NOT NULL,
            FOREIGN KEY (origem_interna, identificador_interno)
                REFERENCES registros (origem, identificador),
            FOREIGN KEY (origem_externa, identificador_externo)
                REFERENCES registros (origem, identificador)
        )
        """,
    ),
    (
        # O UNIQUE em anula impede desfazer a mesma decisão duas vezes.
        """
        CREATE TABLE decisoes (
            numero INTEGER PRIMARY KEY,
            acao TEXT NOT NULL CHECK (acao IN ('casar', 'esperado', 'manter', 'desfazer')),
            autor TEXT NOT NULL,
            comentario TEXT NOT NULL CHECK (comentario <> ''),
            decidida_em TEXT NOT NULL,
            valor_em_aberto_centavos INTEGER NOT NULL,
            anula INTEGER UNIQUE REFERENCES decisoes (numero),
            CHECK ((acao = 'desfazer') = (anula IS NOT NULL))
        )
        """,
        """
        CREATE TABLE decisoes_registros (
            decisao_numero INTEGER NOT NULL REFERENCES decisoes (numero),
            origem TEXT NOT NULL,
            identificador TEXT NOT NULL,
            PRIMARY KEY (decisao_numero, origem, identificador),
            FOREIGN KEY (origem, identificador) REFERENCES registros (origem, identificador)
        )
        """,
        # A trilha de auditoria só cresce.
        *(
            f"""
            CREATE TRIGGER {tabela}_sem_{operacao} BEFORE {operacao} ON {tabela}
            BEGIN SELECT RAISE(ABORT, 'o histórico de decisões não pode ser alterado'); END
            """
            for tabela in ("decisoes", "decisoes_registros")
            for operacao in ("UPDATE", "DELETE")
        ),
        # O SQLite não remove NOT NULL de uma coluna, então a tabela é recriada
        # para aceitar casamentos feitos por uma decisão em vez de uma execução.
        """
        CREATE TABLE casamentos_com_decisao (
            conciliacao_id TEXT REFERENCES conciliacoes (id),
            decisao_numero INTEGER UNIQUE REFERENCES decisoes (numero),
            origem_interna TEXT NOT NULL DEFAULT 'interno' CHECK (origem_interna = 'interno'),
            identificador_interno TEXT NOT NULL UNIQUE,
            origem_externa TEXT NOT NULL DEFAULT 'externo' CHECK (origem_externa = 'externo'),
            identificador_externo TEXT NOT NULL UNIQUE,
            regra TEXT NOT NULL,
            confianca TEXT NOT NULL,
            CHECK ((conciliacao_id IS NULL) <> (decisao_numero IS NULL)),
            CHECK ((regra = 'manual') = (decisao_numero IS NOT NULL)),
            FOREIGN KEY (origem_interna, identificador_interno)
                REFERENCES registros (origem, identificador),
            FOREIGN KEY (origem_externa, identificador_externo)
                REFERENCES registros (origem, identificador)
        )
        """,
        """
        INSERT INTO casamentos_com_decisao
            (conciliacao_id, identificador_interno, identificador_externo, regra, confianca)
        SELECT conciliacao_id, identificador_interno, identificador_externo, regra, confianca
        FROM casamentos
        """,
        "DROP TABLE casamentos",
        "ALTER TABLE casamentos_com_decisao RENAME TO casamentos",
    ),
)


class RepositorioSqlite:
    def __init__(self, conexao: sqlite3.Connection) -> None:
        self._conexao = conexao
        # As transações são abertas explicitamente em transacao().
        self._conexao.isolation_level = None
        self._conexao.execute("PRAGMA foreign_keys = ON")
        self._migrar()

    @contextmanager
    def transacao(self) -> Iterator[None]:
        # IMMEDIATE bloqueia outro escritor desde a leitura: duas importações
        # simultâneas do mesmo arquivo viram uma nova e uma repetida.
        self._conexao.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            self._conexao.execute("ROLLBACK")
            raise
        self._conexao.execute("COMMIT")

    def buscar_por_hash(self, origem: Origem, sha256: str) -> Importacao | None:
        linha = self._conexao.execute(
            "SELECT id, nome_arquivo, importado_em FROM importacoes"
            " WHERE origem = ? AND sha256 = ?",
            (origem, sha256),
        ).fetchone()
        if linha is None:
            return None
        importacao_id, nome_arquivo, importado_em = linha
        return Importacao(
            id=importacao_id,
            nome_arquivo=nome_arquivo,
            sha256=sha256,
            origem=origem,
            importado_em=datetime.fromisoformat(importado_em),
            registros=self._carregar_registros(importacao_id),
            rejeitadas=self._carregar_rejeitadas(importacao_id),
        )

    def buscar_pagamento(self, origem: Origem, identificador: str) -> Pagamento | None:
        linha = self._conexao.execute(
            "SELECT data, valor_centavos, referencia FROM registros"
            " WHERE origem = ? AND identificador = ?",
            (origem, identificador),
        ).fetchone()
        if linha is None:
            return None
        data, valor_centavos, referencia = linha
        return Pagamento(identificador, date.fromisoformat(data), valor_centavos, referencia)

    def salvar(self, importacao: Importacao) -> None:
        self._conexao.execute(
            "INSERT INTO importacoes VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                importacao.id,
                importacao.nome_arquivo,
                importacao.sha256,
                importacao.origem,
                importacao.importado_em.isoformat(),
                importacao.total_aceitos,
                importacao.total_rejeitados,
            ),
        )
        self._conexao.executemany(
            "INSERT INTO registros VALUES (?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    importacao.id,
                    registro.linha,
                    importacao.origem,
                    registro.pagamento.identificador,
                    registro.pagamento.data.isoformat(),
                    registro.pagamento.valor_centavos,
                    registro.pagamento.referencia,
                )
                for registro in importacao.registros
            ],
        )
        self._conexao.executemany(
            "INSERT INTO linhas_rejeitadas VALUES (?, ?, ?)",
            [(importacao.id, item.linha, item.conteudo) for item in importacao.rejeitadas],
        )
        self._conexao.executemany(
            "INSERT INTO motivos_rejeicao VALUES (?, ?, ?, ?, ?)",
            [
                (importacao.id, item.linha, ordem, motivo.codigo, motivo.mensagem)
                for item in importacao.rejeitadas
                for ordem, motivo in enumerate(item.motivos)
            ],
        )

    def listar_pagamentos(self, origem: Origem) -> list[Pagamento]:
        linhas = self._conexao.execute(
            "SELECT identificador, data, valor_centavos, referencia FROM registros"
            " WHERE origem = ?",
            (origem,),
        )
        return [
            Pagamento(identificador, date.fromisoformat(data), valor_centavos, referencia)
            for identificador, data, valor_centavos, referencia in linhas
        ]

    def listar_casamentos(self) -> list[Casamento]:
        linhas = self._conexao.execute(
            "SELECT identificador_interno, identificador_externo, regra FROM casamentos"
        )
        return [Casamento(interno, externo, Regra(regra)) for interno, externo, regra in linhas]

    def listar_procedencias(self) -> dict[tuple[Origem, str], Procedencia]:
        linhas = self._conexao.execute(
            "SELECT registros.origem, identificador, importacao_id, nome_arquivo, linha"
            " FROM registros JOIN importacoes ON importacoes.id = importacao_id"
        )
        return {
            (Origem(origem), identificador): Procedencia(importacao_id, nome_arquivo, linha)
            for origem, identificador, importacao_id, nome_arquivo, linha in linhas
        }

    def listar_decisoes(self) -> list[Decisao]:
        registros: dict[int, set[tuple[Origem, str]]] = {}
        for numero, origem, identificador in self._conexao.execute(
            "SELECT decisao_numero, origem, identificador FROM decisoes_registros"
        ):
            registros.setdefault(numero, set()).add((Origem(origem), identificador))
        linhas = self._conexao.execute(
            "SELECT numero, acao, autor, comentario, decidida_em, valor_em_aberto_centavos, anula"
            " FROM decisoes ORDER BY numero"
        )
        return [
            Decisao(
                numero=numero,
                acao=Acao(acao),
                assinatura=Assinatura(autor, comentario),
                decidida_em=datetime.fromisoformat(decidida_em),
                registros=frozenset(registros[numero]),
                valor_em_aberto_centavos=valor,
                anula=anula,
            )
            for numero, acao, autor, comentario, decidida_em, valor, anula in linhas
        ]

    def salvar_decisao(self, decisao: Decisao) -> None:
        self._conexao.execute(
            "INSERT INTO decisoes VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                decisao.numero,
                decisao.acao,
                decisao.assinatura.autor,
                decisao.assinatura.comentario,
                decisao.decidida_em.isoformat(),
                decisao.valor_em_aberto_centavos,
                decisao.anula,
            ),
        )
        self._conexao.executemany(
            "INSERT INTO decisoes_registros VALUES (?, ?, ?)",
            [
                (decisao.numero, origem, identificador)
                for origem, identificador in sorted(decisao.registros)
            ],
        )

    def salvar_casamento_manual(self, numero: int, interno: str, externo: str) -> None:
        casamento = Casamento(interno, externo, Regra.MANUAL)
        self._conexao.execute(
            "INSERT INTO casamentos (decisao_numero, identificador_interno,"
            " identificador_externo, regra, confianca) VALUES (?, ?, ?, ?, ?)",
            (numero, interno, externo, casamento.regra, casamento.confianca),
        )

    def remover_casamento_manual(self, numero: int) -> None:
        self._conexao.execute("DELETE FROM casamentos WHERE decisao_numero = ?", (numero,))

    def salvar_conciliacao(self, conciliacao: Conciliacao) -> None:
        self._conexao.execute(
            "INSERT INTO conciliacoes VALUES (?, ?)",
            (conciliacao.id, conciliacao.executada_em.isoformat()),
        )
        self._conexao.executemany(
            "INSERT INTO casamentos (conciliacao_id, identificador_interno,"
            " identificador_externo, regra, confianca) VALUES (?, ?, ?, ?, ?)",
            [
                (conciliacao.id, item.interno, item.externo, item.regra, item.confianca)
                for item in conciliacao.casamentos
            ],
        )

    def _carregar_registros(self, importacao_id: str) -> tuple[Registro, ...]:
        linhas = self._conexao.execute(
            "SELECT linha, identificador, data, valor_centavos, referencia FROM registros"
            " WHERE importacao_id = ? ORDER BY linha",
            (importacao_id,),
        )
        return tuple(
            Registro(numero, Pagamento(identificador, date.fromisoformat(data), valor, referencia))
            for numero, identificador, data, valor, referencia in linhas
        )

    def _carregar_rejeitadas(self, importacao_id: str) -> tuple[LinhaRejeitada, ...]:
        motivos: dict[int, list[Motivo]] = {}
        for numero, codigo, mensagem in self._conexao.execute(
            "SELECT linha, codigo, mensagem FROM motivos_rejeicao"
            " WHERE importacao_id = ? ORDER BY linha, ordem",
            (importacao_id,),
        ):
            motivos.setdefault(numero, []).append(Motivo(CodigoMotivo(codigo), mensagem))
        linhas = self._conexao.execute(
            "SELECT linha, conteudo FROM linhas_rejeitadas WHERE importacao_id = ? ORDER BY linha",
            (importacao_id,),
        )
        return tuple(
            LinhaRejeitada(numero, conteudo, tuple(motivos[numero])) for numero, conteudo in linhas
        )

    def _migrar(self) -> None:
        with self.transacao():
            (versao_atual,) = self._conexao.execute("PRAGMA user_version").fetchone()
            for versao, comandos in enumerate(MIGRACOES[versao_atual:], start=versao_atual + 1):
                for comando in comandos:
                    self._conexao.execute(comando)
                self._conexao.execute(f"PRAGMA user_version = {versao}")
