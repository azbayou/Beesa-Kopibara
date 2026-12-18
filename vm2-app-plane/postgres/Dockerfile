FROM postgres:15.20-alpine

ARG PGVECTOR_VERSION=v0.8.0

# Build pgvector from source on the exact Alpine/musl PostgreSQL base to preserve
# collation/ABI compatibility with existing postgres_data volumes.
RUN apk add --no-cache --virtual .build-deps \
        build-base \
        ca-certificates \
        git \
    && git clone --branch "${PGVECTOR_VERSION}" --depth 1 https://github.com/pgvector/pgvector.git /tmp/pgvector \
    && cd /tmp/pgvector \
    && make OPTFLAGS="" with_llvm=no \
    && make with_llvm=no install \
    && cd / \
    && rm -rf /tmp/pgvector \
    && apk del .build-deps
