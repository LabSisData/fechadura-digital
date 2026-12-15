# Política operacional de dados — minuta para aprovação

O laboratório deve definir responsável, finalidade, base legal, informação ao
titular, procedimentos de acesso/exclusão e avaliação de risco antes de uso real.
Este documento é uma minuta técnica, não conclusão de conformidade jurídica.

- Cadastre apenas pessoas autorizadas e informadas; não colete imagens de teste
  sem autorização. Não mantenha fotografias no aplicativo: armazena embeddings
  cifrados e os metadados necessários à autorização.
- O diretório privado contém a chave biométrica e SQLite. Restringir acesso
  físico e lógico, não copiar para repositórios ou compartilhar por canais abertos.
- Logs de auditoria são retidos por sete dias no banco ativo; limpeza ocorre na
  inicialização e periodicamente em novos eventos. A exclusão retira o cadastro,
  desvincula eventos históricos e solicita checkpoint de WAL. Isso não garante
  eliminação forense em SSD, backups ou cópias anteriores.
- Backups são cifrados e requerem senha distinta; definir prazo de retenção,
  custódia da senha, exclusão e teste de restauração. Chave serial tem custódia
  separada, não pode ser reutilizada após apagar EEPROM ou substituir a placa.
- A prévia de câmera local não é gravada pelo aplicativo. O quiosque não deve
  mostrar nomes de usuários sem sessão administrativa.
- Não enviar dados biométricos ou imagens aos serviços de CI. Ensaios de
  desempenho exportam apenas números e estados operacionais.
- Registrar incidentes, revogar cadastros e chaves afetadas; avaliar com a
  instituição as obrigações de comunicação e resposta.

## Segundo fator

A face continua sendo o fator principal para o fluxo contínuo pretendido.
Vivacidade passiva não equivale a uma autenticação independente. Para áreas
de maior risco, avaliar cartão/credencial institucional ou outro fator validado
e mecanismo de revogação. Não habilitar acesso real se o responsável exigir
um segundo fator ainda não implementado. Não reduzir limiares para compensar
iluminação ruim ou hardware lento.
