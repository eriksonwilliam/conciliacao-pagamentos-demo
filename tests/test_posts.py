"""Os posts são conferidos como documentação executável."""

import re
import shlex
import shutil
import subprocess
from pathlib import Path

import pytest

from conciliacao.infrastructure.cli import executar

RAIZ = Path(__file__).parent.parent
PASTA = RAIZ / "docs" / "posts"
REPOSITORIO = "https://github.com/eriksonwilliam/conciliacao-pagamentos-demo"
ISSUE_E_CODIGO = {
    "01-regras-de-casamento.md": (2, "src/conciliacao/domain/casamento.py"),
    "02-classificacao-de-divergencias.md": (3, "src/conciliacao/domain/divergencia.py"),
    "03-fila-de-revisao-e-auditoria.md": (4, "src/conciliacao/domain/revisao.py"),
}
LINK_DE_CODIGO = re.compile(
    re.escape(REPOSITORIO) + r"/blob/([0-9a-f]{40})/([^)#\s]+)(?:#L(\d+)-L(\d+))?\)"
)

todos_os_posts = pytest.mark.parametrize("nome", ISSUE_E_CODIGO)


def ler(nome: str) -> str:
    return (PASTA / nome).read_text(encoding="utf-8")


def secao(texto: str, titulo: str) -> str:
    _, _, resto = texto.partition(f"\n## {titulo}\n")
    return resto.partition("\n## ")[0].strip()


def test_indice_lista_todos_os_posts() -> None:
    publicados = {arquivo.name for arquivo in PASTA.glob("*.md")} - {"README.md"}
    assert publicados == set(ISSUE_E_CODIGO)
    assert all(f"({nome})" in ler("README.md") for nome in publicados)


@todos_os_posts
def test_post_tem_link_para_a_issue_e_o_codigo(nome: str) -> None:
    issue, codigo = ISSUE_E_CODIGO[nome]
    texto = ler(nome)
    assert f"({REPOSITORIO}/issues/{issue})" in texto
    links = LINK_DE_CODIGO.findall(texto)
    assert codigo in [caminho for _, caminho, _, _ in links]
    assert len(links) == texto.count("/blob/"), "todo link de código aponta para um commit fixo"
    for commit, caminho, inicio, fim in links:
        # O link é fixo, então o que importa é o arquivo naquele commit.
        conteudo = subprocess.run(
            ["git", "show", f"{commit}:{caminho}"], cwd=RAIZ, capture_output=True, check=True
        ).stdout
        if inicio:
            assert int(inicio) < int(fim) <= len(conteudo.splitlines())


@pytest.mark.parametrize("nome", ["README.md", *ISSUE_E_CODIGO])
def test_links_internos_existem(nome: str) -> None:
    for destino in re.findall(r"\]\((?!https?://)([^)#]+)", ler(nome)):
        assert (PASTA / destino).is_file(), destino


@todos_os_posts
def test_comandos_do_post_produzem_a_saida_citada(
    nome: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    shutil.copytree(RAIZ / "dados-ficticios", tmp_path / "dados-ficticios")
    monkeypatch.chdir(tmp_path)
    blocos = re.findall(r"^```(\w+)\n(.*?)^```$", ler(nome), re.MULTILINE | re.DOTALL)
    assert {linguagem for linguagem, _ in blocos} == {"bash", "text"}

    saida: list[str] = []
    for linguagem, conteudo in blocos:
        if linguagem == "bash":
            for comando in conteudo.splitlines():
                prefixo, modulo, programa, *argumentos = shlex.split(comando)
                assert (prefixo, modulo, programa) == ("python", "-m", "conciliacao")
                assert executar(argumentos) == 0, comando
            saida = capsys.readouterr().out.splitlines()
            continue
        # As linhas citadas aparecem na saída, na mesma ordem. "..." marca o que varia.
        restantes = iter(saida)
        for citada in conteudo.splitlines():
            padrao = re.escape(citada).replace(re.escape("..."), ".+")
            assert any(re.fullmatch(padrao, linha) for linha in restantes), citada


@todos_os_posts
def test_post_usa_apenas_dados_ficticios(nome: str) -> None:
    texto = ler(nome)
    assert "fictício" in texto
    for opcao in ("autor", "interno", "externo"):
        for valor in re.findall(rf"--{opcao} (\S+)", texto):
            assert valor.startswith("FIC-"), valor
    for arquivo in re.findall(r"\S+\.csv", texto):
        assert (RAIZ / arquivo).is_file(), arquivo


@todos_os_posts
def test_post_declara_limitacoes(nome: str) -> None:
    limitacoes = secao(ler(nome), "Limitações da demo")
    assert len(re.findall(r"^- ", limitacoes, re.MULTILINE)) >= 3
    assert "não é recomendação contábil ou financeira" in limitacoes
