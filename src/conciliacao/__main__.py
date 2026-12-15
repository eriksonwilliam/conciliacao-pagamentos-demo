import io
import sys

from conciliacao.infrastructure.cli import executar

# No Windows, a saída redirecionada usaria a página de código local.
for saida in (sys.stdout, sys.stderr):
    if isinstance(saida, io.TextIOWrapper):
        saida.reconfigure(encoding="utf-8")

sys.exit(executar())
