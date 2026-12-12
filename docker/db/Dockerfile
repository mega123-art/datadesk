# Postgres 17 with pgvector (meaning search) and pg_textsearch (BM25 keyword search).
FROM pgvector/pgvector:pg17

# Pinned version and checksum: the build fails if the download ever differs.
# amd64 only.
ADD --checksum=sha256:d94b3efa913381ef62f6ac49ee7d89d672794275a94e817cf0d1bc8bb30c33e0 \
    https://github.com/timescale/pg_textsearch/releases/download/v1.6.1/pg-textsearch-v1.6.1-pg17-amd64.zip \
    /tmp/pg_textsearch.zip

RUN apt-get update \
    && apt-get install -y --no-install-recommends unzip \
    && unzip /tmp/pg_textsearch.zip -d /tmp/pg_textsearch \
    && apt-get install -y --no-install-recommends /tmp/pg_textsearch/*.deb \
    && apt-get purge -y unzip \
    && rm -rf /tmp/pg_textsearch /tmp/pg_textsearch.zip /var/lib/apt/lists/*
