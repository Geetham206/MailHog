# Test runner image: the backend image plus pytest. The repo is mounted at /src at run time
# (see scripts/test.ps1), so tests and sandbox sources are always the working-tree versions.
FROM resolve-backend:latest
RUN pip install "pytest>=8.2" "pytest-timeout>=2.3" "tzdata>=2024.1"
ENV PYTHONPATH=/src/backend:/src \
    POLICY_FILE=/src/infra/policy.yaml \
    KNOWLEDGE_DIR=/src/knowledge \
    COLLECTPRO_SOURCE_DIR=/src/sandbox/collectpro
WORKDIR /src
ENTRYPOINT ["pytest"]
