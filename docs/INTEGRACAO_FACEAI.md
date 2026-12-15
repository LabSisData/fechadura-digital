# Integração FaceAI V3 — revisão inicial

Origem: LabSisData/Deteccao-facial, commit 8d105123b2a896dfec0674dd7c1cf70cd8ae3bf3.
Destino: LabSisData/fechadura-digital, base e7dc60aa375613a00b60538a12b1e44a78858e4b.

A interface web, autenticação, SQLite criptografado, auditoria, modelos YuNet/SFace,
scripts e diagnósticos originais foram preservados. A decisão Gate, a variação
temporal e o ensemble MiniFASNet foram incorporados a lockapp; Evidence adapta
identificadores do SQLite e as observações da única câmera. Não são iniciados
o serviço Qt ou outro banco do FaceAI. Os modelos anti-spoof são obtidos de
commit fixo; a licença Apache-2.0 acompanha a integração.

Fluxo: captura → qualidade/rosto único → SFace → identidade não ambígua →
evidência temporal e vivacidade → Gate → revalidação no SQLite → relé mock →
auditoria. A saída física atualmente é exclusivamente Arduino USB; a homologação permanece necessária.
A confirmação de pulso não prova que a porta abriu. A falta de sensor de porta
e de segundo fator permanece uma limitação. A proteção passiva pode falhar
contra ataques de apresentação; testes com pessoas autorizadas são necessários.

## Validação pendente
- CI e testes locais; operação em ARM64 e latência dos dois modelos.
- Comportamento em cenas estáticas, fotografias, telas, iluminação variável.
- Circuito 3,3 V, fonte externa de 12 V e carga indutiva; não presuma pinagem.
- Reinício, queda de energia, liberação de emergência, autorização do responsável.
- Migração dos perfis do FaceAI se houver necessidade (não automática).
- Backup e restauração dos dados e chaves do SQLite; política LGPD.

Nenhum teste físico foi executado nesta revisão. Mantenha simulação por padrão.
