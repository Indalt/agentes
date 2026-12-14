# Hermes do AGENTES: a imagem oficial v1.0.2 (fixada por sha256) + o plugin oficial "google", fixado por commit.
# O plugin saiu do núcleo do Hermes e era baixado a cada chamado, com a rede aberta. Aqui ele entra uma vez,
# na montagem, e fica entre os plugins de fábrica; no chamado o bot não tem internet e fala só com o porteiro.
# Montar (da pasta cli/conteiner):
#   docker build --network default -f hermes.Dockerfile -t agentes-hermes .
# e fixar na ficha o identificador sha256 que sair.
FROM sha256:92eaf018959f66a77ee4cc4b51a08f44bb37b03708e1a33476b5e48bd9caa624
USER root
RUN HERMES_HOME=/tmp/montagem hermes plugins install google \
        --ref 006253fa6fd766b05461b44b28aa613111be701b --no-deps --no-enable \
    && test -f /tmp/montagem/plugins/google/plugin.yaml \
    && cp -r /tmp/montagem/plugins/google /opt/hermes/plugins/model-providers/google \
    && rm -rf /opt/hermes/plugins/model-providers/google/.git /tmp/montagem \
    && chmod -R a+rX,go-w /opt/hermes/plugins/model-providers/google
