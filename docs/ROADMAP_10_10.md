# Fechadura Digital — critérios de aceitação

Não se atribui nota 10/10 sem evidências. Todos os ensaios de software físico são
de bancada, sem fechadura ligada, até homologação elétrica e de saída de emergência.

| Área | Entrega atual | Evidência ainda necessária |
| --- | --- | --- |
| Captura | Mailbox de um quadro, idade máxima e detecção em cada quadro analisado | FPS e p95 no ARM64 |
| Inferência | YuNet/SFace, duas redes anti-spoof e cinco confirmações | FAR/FRR e ensaios supervisionados |
| Arduino | Pulso fixo, confirmação serial e heartbeat sem acionamento | Ensaios de reset, desconexão e bloqueio |
| Segurança | Sessões revogadas por mudança de senha, limitação de login, Host local, embeddings cifrados, V2 HMAC | Revisão externa e proteção física da USB |
| Dados | Backup criptografado e restauração em diretório novo | Ensaio de recuperação operacional |
| Interface | Métricas por etapa e estado do Arduino | Teste de usabilidade no monitor |
| Operação | Scripts, rollback, systemd e diário anônimo de métricas | Teste de rollback e 72 horas no Orange Pi |
| Firmware | V2 autenticado, desafios únicos, watchdog e sensor opcional | Teste no Uno, EEPROM, reset e circuito; V1 só bancada |

## Gate de desempenho

Mantenha resolução 640x480, FPS configurado 20 e condições equivalentes.
Registre 5 minutos sem rosto, 5 minutos com rosto cadastrado voluntário e
5 minutos com rosto não cadastrado. Compare threads 1, 2 e 4; teste MJPEG
se suportado. Registre FPS mediano, p95 de latência, descartes, CPU, RAM e
temperatura; mantenha a configuração mais estável, não necessariamente a mais rápida.
Alvo de 15 FPS de análise sujeito à capacidade da placa; prévia independente
configurável entre 5 e 20 FPS, padrão 15. Meça os dois FPS separadamente. Não reduza os controles de vivacidade para atingir uma meta de FPS.

## Gate biométrico

Use participantes autorizados e dados de teste minimizados. Registre resultados
por tentativa, não por quadro. Teste iluminação e ângulos em sessões independentes.
FAR = acessos falsos / tentativas de impostores; FRR = rejeições falsas /
tentativas genuínas. Documente também números absolutos, intervalos de confiança,
condições de teste e ataques de apresentação supervisionados. Não publique
imagens, nomes ou embeddings. Não confunda ausência de erros em amostras pequenas
com segurança comprovada. A aprovação dos limiares é do responsável técnico.

## Gate de integração e estabilidade

Em bancada isolada, valide partida, desligamento, queda da serial, perda de energia,
reinício, falha da câmera, acesso negado, mudança de permissão e cadastro durante
operação. Não repita comandos de abertura após timeout. Falha serial V1 requer reinício deliberado por padrão; a reconexão opcional
exige validação do circuito no reset USB e nova evidência facial, sem espera de cena livre. Documente 1, 6, 24, 48 e 72 horas de operação.
A confirmação do relé não comprova posição da porta. Autenticação serial V2 e sensor foram implementados e exigem nova gravação do firmware e validação física, sem regressão no V1.

## Evidências de entrega

Registre commit, logs de CI, modelo e versão do sistema, resultados e defeitos.
A release v1.0.0 exige gates aprovados, recuperação testada, validação elétrica,
saída de emergência independente e política de dados revisada. Não publique
release estável enquanto esses requisitos estiverem pendentes.

A pesquisa INT8 é isolada e nunca altera o modelo aprovado. Exige conjuntos reais autorizados, comparação com a referência, teste ARM64 e FAR/FRR antes de eventual promoção. Consulte também POLITICA_DADOS.md para a análise de segundo fator e proteção de dados.

## Cobertura mínima de CI

O CI exige pelo menos 95% de cobertura combinada (linhas e ramificações) dos módulos decision, evidence, capture, arduino_relay e serial_v2. Cobertura geral é relatada separadamente; não equivale a homologação, precisão biométrica ou teste elétrico.
