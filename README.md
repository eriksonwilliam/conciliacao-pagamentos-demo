# Conciliação de Pagamentos — Demo

Demo educacional de conciliação de pagamentos com **dados fictícios**, criada para estudar importação, casamento automático e tratamento de divergências sem usar extratos ou transações reais.

## Objetivo

Demonstrar como registros internos de pagamento podem ser comparados com uma fonte externa simulada, gerando divergências revisáveis e relatórios confiáveis.

## Escopo

- Importação: leitura e validação de arquivos fictícios em formato simples.
- Casamento: regras por identificador, valor, data e referência externa.
- Divergência: classificação de ausentes, duplicados e diferenças de valor ou data.
- Revisão: fila manual simulada para aprovar, rejeitar ou ajustar casos.
- Relatório: totais por período, taxa de conciliação e pendências.
- Posts: notas técnicas sobre regras de casamento e qualidade de dados.

## Fora de escopo

- Extratos bancários, arquivos de adquirentes ou dados de clientes reais.
- Lançamentos contábeis ou ajustes financeiros reais.
- Integração com instituições financeiras.

## Dados

Todos os pagamentos, empresas, documentos, valores e arquivos usados neste repositório são fictícios e servem apenas para fins de estudo e portfólio. Os arquivos de exemplo ficam em `dados-ficticios/` e usam o prefixo `FIC-`.

## Como executar

Requer Python 3.12 ou superior. A aplicação usa só a biblioteca padrão; as ferramentas do extra `dev` entram apenas no desenvolvimento.

```bash
python -m venv .venv
source .venv/bin/activate   # no Windows: .venv\Scripts\activate
pip install -e ".[dev]"

python -m conciliacao importar dados-ficticios/casamento-internos.csv --origem interno
python -m conciliacao importar dados-ficticios/casamento-externos.csv --origem externo
python -m conciliacao conciliar
python -m conciliacao divergencias

pytest                      # falha se a cobertura ficar abaixo de 100%
```

Os dados são gravados em um arquivo SQLite (`conciliacao.db`, ou o caminho passado em `--banco`).

## Verificação contínua

A cada pull request e a cada push na `main`, a CI roda em Linux, com Python 3.12 e 3.14, as mesmas etapas que podem ser executadas localmente:

```bash
ruff check .
ruff format --check .
mypy
pytest
python -m build --wheel
```

Depois, ela instala o pacote construído em um ambiente limpo e executa [`tests/caminho-principal/verificar.sh`](tests/caminho-principal/verificar.sh): importa as massas fictícias, concilia, lista as divergências e compara o relatório com o resultado esperado.

O teste dos links das notas técnicas consulta o histórico do git. Por isso, os testes precisam de um `git clone` completo.

## Importação

O arquivo é um CSV em UTF-8, separado por vírgula, com o cabeçalho `identificador,data,valor,referencia`. Os quatro campos são obrigatórios, a data segue `AAAA-MM-DD` e o valor é positivo, com ponto e duas casas (`150.00`). A origem, `interno` ou `externo`, é informada no comando.

- **Arquivo recusado por inteiro:** vazio, sem linhas de dados, fora de UTF-8 ou com outro cabeçalho. Nada é gravado.
- **Linha rejeitada:** fica guardada com número, conteúdo original e todos os motivos; as linhas válidas são importadas normalmente. Linhas em branco são ignoradas.
- **Identificador repetido no arquivo:** vale a primeira ocorrência com campos válidos; as demais são rejeitadas com a indicação da linha original.
- **Mesmo arquivo de novo:** se conteúdo e origem forem iguais, nada é gravado e o resumo original é exibido, mesmo que o nome tenha mudado.
- **Identificador já importado por outro arquivo da mesma origem:** rejeitado como `ja_importado` ou, se os dados mudaram, `conflito_com_importado`. O registro existente não é alterado.

Cada registro aceito aponta para a importação e a linha de origem. A importação guarda nome do arquivo, SHA-256, origem, horário em UTC e totais.

## Casamento

O comando `conciliar` casa os registros internos e externos já importados, aplicando as regras nesta ordem:

| Regra | Condição | Confiança |
|---|---|---|
| `referencia_exata` | Mesma referência, valor e data | alta |
| `valor_data_identificador` | Mesmo valor, data e trecho do identificador após o último hífen, sem referência em comum | média |

Não há tolerância de valor nem de data. Cada casamento guarda o par, a regra, a confiança e a execução que o produziu. O que não casa aparece no resumo como pendência:

- **`ambiguo`:** há mais de um candidato em algum dos lados, ou o candidato já tem par. Ninguém é casado e os candidatos são listados.
- **`referencia_com_diferenca`:** a referência existe dos dois lados, mas o valor ou a data não coincide. O registro não passa para a segunda regra.
- **`sem_par`:** nenhum candidato.

Um casamento feito não é alterado por importações posteriores. Por isso, o resultado pode depender da ordem das importações: um registro que chega depois e disputa com um par existente fica `ambiguo`. As pendências são recalculadas a cada execução e não são gravadas. Registros de casos marcados como esperados na revisão são contados à parte.

## Divergências

O comando `divergencias` classifica o que não conciliou e lista os casos por severidade, valor e idade, com o arquivo e a linha de cada registro. Ele só lê os dados: nada é gravado nem apagado. Se ainda houver pares a casar, ele pede para executar `conciliar` antes.

Um caso pode reunir vários registros: um interno e um externo com valores diferentes são uma divergência só.

| Tipo | Quando | Causa provável |
|---|---|---|
| `ausente_interno`, `ausente_externo` | O registro só existe do outro lado | `registro_nao_recebido` |
| `valor_divergente` | Mesma referência, valor diferente | `arredondamento` até 1.00; `valor_alterado` acima disso |
| `data_divergente` | Mesma referência, data diferente | `defasagem_de_data` até 3 dias; `data_incorreta` acima disso |
| `duplicado` | Mesma referência, valor e data repetidos no mesmo lado | `envio_repetido` |
| `ambiguo` | Registros distintos disputam o mesmo par | `identificacao_insuficiente` |

- **Prioridade entre tipos:** `duplicado` prevalece sobre `ambiguo`, e os dois prevalecem sobre os demais.
- **Valor e data diferentes juntos:** o caso recebe os dois tipos, e a causa vem do valor. Ele conta nos totais dos dois tipos, mas uma vez no total geral.
- **Valor em aberto:** diferença entre a soma dos registros internos e a dos externos pendentes no caso. Diferença só de data fica com zero.
- **Severidade:** `alta` a partir de 1000.00 em aberto, `media` a partir de 100.00 e `baixa` abaixo disso. `duplicado` e `ambiguo` são no mínimo `media`.
- **Data incorreta:** em `data_divergente` com mais de 3 dias, a severidade e a ordem usam o maior valor entre os registros do caso, porque o valor em aberto seria quase zero. Os totais não mudam.
- **Período:** mês da data mais antiga entre os registros internos do caso ou, se não houver, entre os externos.

Linhas rejeitadas na importação não são divergências; elas continuam no resumo da importação.

As faixas e causas são convenções desta demo, não regras de mercado.

## Revisão manual

A revisão é simulada. O comando `fila` mostra os casos em aberto na ordem de prioridade, cada um com um código e a idade, contada da data do registro pendente mais antigo.

```bash
python -m conciliacao fila
python -m conciliacao casar --interno FIC-INT-0302 --externo FIC-EXT-0392 --autor FIC-ana --comentario "mesma operação, referência trocada"
python -m conciliacao esperado CODIGO --autor FIC-ana --comentario "diferença prevista"
python -m conciliacao manter CODIGO --autor FIC-ana --comentario "aguardando novo arquivo"
python -m conciliacao desfazer 1 --autor FIC-ana --comentario "casado por engano"
python -m conciliacao historico
```

O exemplo usa a massa `dados-ficticios/revisao-*.csv`, que precisa ser importada e conciliada antes.

- **`casar`:** une um registro interno e um externo que estejam na fila, mesmo de casos ou valores diferentes. A diferença aceita fica registrada na decisão.
- **`esperado`:** tira o caso da fila e o soma em um total separado.
- **`manter`:** registra a análise. O caso continua na fila, com o último comentário visível.
- **`desfazer`:** anula uma decisão e o seu efeito. A decisão original continua no histórico.

Autor e comentário são obrigatórios, e o autor usa o prefixo `FIC-`. O banco recusa alterar ou apagar decisões.

Uma decisão sobre um caso vale para o conjunto exato de registros analisado. Se o caso ganhar ou perder um registro, ele recebe outro código e volta à fila. Se o conjunto original se recompuser, a decisão volta a valer.

## Relatório

O comando `relatorio` resume a conciliação por mês e no total. Ele só lê os dados e, se ainda houver pares a casar, pede para executar `conciliar` antes.

```bash
python -m conciliacao relatorio
python -m conciliacao relatorio --periodo 2026-04 --tipo valor_divergente
python -m conciliacao relatorio --exportar saida/relatorio
```

Cada registro importado entra em exatamente um grupo, e a soma dos grupos é igual ao total de importados:

| Grupo | O que conta |
|---|---|
| Conciliados automaticamente | Casados pelas regras do comando `conciliar` |
| Conciliados manualmente | Casados na revisão |
| Divergentes | Na fila, ainda sem análise |
| Em revisão | Na fila, com uma decisão `manter` em vigor |
| Esperados | Fora da fila por decisão |

- **Período:** cada registro conta no mês da própria data. O caso e o seu valor contam só no mês do caso, definido em [Divergências](#divergências). Por isso, um mês pode ter registros divergentes cujo caso aparece em outro.
- **Taxa de conciliação automática:** registros casados automaticamente divididos por todos os importados do período. É truncada em duas casas, para só mostrar 100% quando tudo casou.
- **Valor pendente:** soma do valor em aberto dos casos divergentes e em revisão, sem os esperados.
- **Filtro por tipo:** restringe só os casos e o valor pendente. Os demais totais continuam os do período.
- **Exportação:** grava `resumo.csv` e `pendencias.csv` na pasta indicada, sem sobrescrever arquivos existentes. Em `pendencias.csv` há uma linha por registro, então `valor_em_aberto_do_caso` se repete e não deve ser somado diretamente.
- **Proteção contra fórmulas:** nos dois arquivos, texto iniciado por `=`, `+`, `-`, `@`, tabulação ou retorno de carro recebe um apóstrofo na frente, para que um programa de planilhas não o execute. Quem ler o CSV por código deve considerar esse apóstrofo.

Há um exemplo em [`exemplos/relatorio`](exemplos/relatorio), gerado com as massas `divergencias-*.csv` e `revisao-*.csv` e três decisões: um casamento manual, uma análise e um caso esperado.

Linhas rejeitadas na importação não entram no relatório.

## Notas técnicas

Os textos em [`docs/posts`](docs/posts/README.md) explicam as decisões do projeto: regras de casamento, classificação de divergências e revisão com histórico reversível.

## Como acompanhar

As issues organizam o trabalho por tema, com objetivo, escopo, fora de escopo e critérios de aceite.

## Licença

Distribuído sob a [licença MIT](LICENSE).
