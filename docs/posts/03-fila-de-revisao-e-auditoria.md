# Desfazer sem apagar

Regras automáticas resolvem o que é claro, e a [classificação](02-classificacao-de-divergencias.md) organiza o resto. A partir daí, alguém precisa decidir. Nesta demo, com dados e autores fictícios, a pergunta que guiou a revisão manual foi: como permitir que uma decisão seja desfeita sem perder o registro de que ela existiu?

## Quatro decisões

| Comando | Efeito |
|---|---|
| `casar` | Une um registro interno e um externo que estejam na fila |
| `esperado` | Tira o caso da fila e o soma em um total separado |
| `manter` | Registra a análise, e o caso continua na fila |
| `desfazer` | Anula uma decisão e o seu efeito |

Todas exigem autor e comentário. Deixei `manter` na fila de propósito: analisar e não concluir é um resultado legítimo, mas não é uma solução.

```bash
python -m conciliacao importar dados-ficticios/revisao-internos.csv --origem interno
python -m conciliacao importar dados-ficticios/revisao-externos.csv --origem externo
python -m conciliacao conciliar
python -m conciliacao fila
```

```text
Na fila: 4 (840.30 em aberto)
Caso 1da5728843, idade ... dia(s)
  [alta] data_divergente: 0.00 em aberto (priorizado pelo valor envolvido, 5000.00), 2026-05, data_incorreta
  [media] ausente_externo: 420.00 em aberto, 2026-05, registro_nao_recebido
  [media] ausente_interno: 420.00 em aberto, 2026-05, registro_nao_recebido
```

Os dois casos de 420.00 são o mesmo pagamento com referência trocada e um dia de diferença. As regras não os uniram, e está certo que não tenham unido. Uma pessoa pode:

```bash
python -m conciliacao casar --interno FIC-INT-0302 --externo FIC-EXT-0392 --autor FIC-ana --comentario "mesma operação, referência trocada"
python -m conciliacao fila
```

```text
Na fila: 2 (0.30 em aberto)
Registros conciliados: 2 de 6
```

## A anulação é outra decisão

Apagar a decisão errada seria simples e deixaria um buraco: ninguém saberia que ela valeu por algum tempo. Então `desfazer` grava uma decisão nova, que aponta para a anterior.

```bash
python -m conciliacao desfazer 1 --autor FIC-bia --comentario "casado por engano"
python -m conciliacao fila
python -m conciliacao historico
```

```text
Na fila: 4 (840.30 em aberto)
Decisões: 2
  1. casar, FIC-ana, ...
    comentário: mesma operação, referência trocada
    desfeita pela decisão 2
  2. desfazer a decisão 1, FIC-bia, ...
    comentário: casado por engano
```

A fila voltou ao que era, e o histórico ganhou uma linha em vez de perder uma. Quem garante isso é o banco: gatilhos recusam `UPDATE` e `DELETE` nas tabelas de decisões. A decisão e o seu efeito são gravados na mesma transação. Se algo falha no meio, nenhum dos dois fica.

## Uma decisão vale para o que foi analisado

Um caso foi marcado como esperado e, depois, chega mais um registro com a mesma referência. A decisão ainda vale? Escolhi que não. Ela fica presa ao conjunto exato de registros que a pessoa viu. Se o conjunto muda, o caso volta à fila com outro código, e a decisão antiga permanece no histórico.

Há um efeito menos óbvio: se o conjunto original se recompõe, a decisão volta a valer sem nova confirmação. Aceitei isso porque a análise foi feita sobre aqueles mesmos registros.

## Limitações da demo

- Não há login. O autor é um texto com prefixo `FIC-`, e qualquer pessoa pode digitar qualquer nome. A trilha mostra o que foi declarado, não prova quem decidiu.
- Os gatilhos protegem contra alteração acidental. Quem tem acesso ao arquivo do banco pode removê-los.
- Não existem alçadas, aprovação em duas etapas nem limite de valor por pessoa.
- O casamento manual une um registro a outro. Agrupar vários não é possível.
- Só decisões manuais podem ser desfeitas. Casamento automático, não.

Este texto descreve um projeto de estudo e não é recomendação contábil ou financeira.

## Código e issues

- Issue [#4, revisão](https://github.com/eriksonwilliam/conciliacao-pagamentos-demo/issues/4)
- Anulação e validade das decisões: [`revisao.py`](https://github.com/eriksonwilliam/conciliacao-pagamentos-demo/blob/9271f234f845ea3601a5f9a1bae1fc82a0f25cd6/src/conciliacao/domain/revisao.py#L70-L118)
- Gatilhos do histórico: [`repositorio_sqlite.py`](https://github.com/eriksonwilliam/conciliacao-pagamentos-demo/blob/9271f234f845ea3601a5f9a1bae1fc82a0f25cd6/src/conciliacao/infrastructure/repositorio_sqlite.py#L117-L126)
- Desfazer e falha no meio: [`test_revisar_divergencias.py`](https://github.com/eriksonwilliam/conciliacao-pagamentos-demo/blob/9271f234f845ea3601a5f9a1bae1fc82a0f25cd6/tests/test_revisar_divergencias.py)

Voltar ao [índice](README.md)
