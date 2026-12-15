# Validação do protótipo — LabSisData

## Estado da entrega

Esta versão é um protótipo de demonstração local. A integração contínua verifica Python 3.11 e 3.12 em Ubuntu, sem depender de câmera ou GPIO. Ela não substitui a avaliação do equipamento Orange Pi 3 LTS. Nenhuma homologação física é declarada neste documento.

| Etapa | Situação de implementação |
| --- | --- |
| Interface visual | Implementada |
| Painel administrativo | Implementada |
| Histórico de eventos | Implementado |
| Segundo fator | Adiado |
| Detecção de vivacidade | Implementada com dois modelos; homologação pendente |
| Otimização facial | Implementada; desempenho a medir |
| Diagnósticos | Implementados |
| Revisão e testes finais | Checklist disponível; validação física pendente |

## Verificação automatizada

Em um ambiente virtual com as dependências do projeto instaladas:

```bash
python -m compileall -q lockapp scripts tests
python -m unittest discover -s tests -v
```

Confira também a execução correspondente ao commit atual em [GitHub Actions](https://github.com/LabSisData/fechadura-digital/actions).

## Checklist de demonstração local

Mantenha a aplicação em modo simulado (mock), sem atuador ou porta conectados. Execute com supervisão do responsável pelo laboratório. Use dados de teste e pessoas voluntárias devidamente informadas; não compartilhe imagens, vetores, nomes ou chaves nos relatórios.

- [ ] Confirmar versão do Python e arquitetura ARM64.
- [ ] Confirmar que os modelos foram baixados e verificados pelo script oficial do projeto.
- [ ] Verificar carregamento da interface local e do painel administrativo.
- [ ] Conferir que o painel exige login e que o encerramento da sessão restringe o acesso novamente.
- [ ] Conferir prévia da câmera e legibilidade do status no monitor utilizado.
- [ ] Verificar cadastro, reconhecimento simulado, bloqueio e exclusão de um cadastro de teste autorizado.
- [ ] Confirmar os totais do painel com os cadastros de teste.
- [ ] Validar filtros do histórico, datas e paginação.
- [ ] Verificar diagnósticos e exibição de informações indisponíveis sem valores inventados.
- [ ] Observar a recuperação da interface após falha de comunicação.
- [ ] Confirmar que os eventos de liberação são identificados como simulação.
- [ ] Excluir dados de teste após concluir a demonstração.

## Registro de desempenho

Preencha com medições reais do painel em condições equivalentes. Não use estimativas como resultados medidos.

| Indicador | Sem pessoa em frente à câmera | Reconhecimento simulado |
| --- | --- | --- |
| CPU do sistema (%) | Pendente | Pendente |
| RAM do sistema (%) | Pendente | Pendente |
| Temperatura CPU/SoC (°C) | Pendente | Pendente |
| FPS de análise | Pendente | Pendente |
| Tempo médio por quadro (ms) | Pendente | Pendente |

Registre também commit, distribuição Linux, versão do Python, resolução e FPS configurados da câmera, iluminação e duração da observação. O tempo de análise por quadro não é a latência de abertura da porta.

## Limites e critérios para encerramento

- Uma execução verde de CI confirma somente os testes automatizados executados.
- A precisão biométrica e o desempenho no Orange Pi ainda precisam de avaliação.
- A detecção de vivacidade ainda precisa de validação; a autenticação adicional não foi implementada; o protótipo não está aprovado para controle de uma porta real.
- A segurança elétrica, a saída de emergência e a proteção de dados devem ser avaliadas pelo responsável técnico antes de qualquer implantação física.
- Não exponha o serviço local à internet.

O responsável pelo laboratório deve registrar os resultados e eventuais falhas antes de considerar a demonstração validada.
