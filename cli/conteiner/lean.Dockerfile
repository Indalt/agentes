# Verificador formal Lean 4 + Std do AGENTES (v4.36.0, offline e somente leitura em execução).
# Baseado na imagem glibc local agentes/hermes:1.0.2 (sha256:92eaf018959f66a77ee4cc4b51a08f44bb37b03708e1a33476b5e48bd9caa624).
# Montar passando o diretório que contém lean-4.36.0-linux.tar.zst (como lean.tar.zst):
#   docker build --pull=false --network default -f cli/conteiner/lean.Dockerfile -t agentes-lean <pasta_com_tarball>
# e fixar em cli/conteiner/config.json ("imagem_lean") o digest sha256 resultante.
FROM agentes/hermes:1.0.2
USER root
COPY lean.tar.zst /tmp/lean.tar.zst
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends zstd \
    && rm -rf /var/lib/apt/lists/* \
    && mkdir -p /opt/lean \
    && tar --zstd -xf /tmp/lean.tar.zst -C /opt/lean --strip-components=1 \
    && rm -f /tmp/lean.tar.zst \
    && chmod -R a+rX /opt/lean
ENV PATH="/opt/lean/bin:${PATH}"
USER 65534:65534
WORKDIR /trabalho
