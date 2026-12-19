ARG DEBIAN_FRONTEND=noninteractive
FROM debian:12.15-slim@sha256:8fc23199a66929a35c183c2592c022cd5a99f07fd512fc0e1b9cee4b7329fe2c AS builder

# Install dependencies and compile
RUN apt-get update \
    && apt-get --no-install-recommends --yes install \
    git \
    build-essential \
    ca-certificates \
    cmake \
    libicu-dev \
    libpcre2-dev \
    libssl-dev \
    libcrypt-dev \
    zlib1g-dev \
    libmaxminddb-dev \
    gettext \
    libasprintf-dev \
    mariadb-server \
    libmariadb-dev \
    mariadb-client \
    python3 \
    libmariadb-dev-compat

# icu
# RUN git clone --depth 1 --branch release-72-1 https://github.com/unicode-org/icu.git \
#     && cd icu/icu4c/source \
#     && CFLAGS="-fPIC" CXXFLAGS="-fPIC" ./runConfigureICU Linux --enable-shared \
#     && make \
#     && make install

# Verlihub
# renovate: datasource=github-releases packageName=Verlihub/verlihub versioning=loose
ARG VERLIHUB_VERSION="2.0.0.0"
RUN mkdir -p /tmp/verlihub \
    && git clone --depth 1 --branch ${VERLIHUB_VERSION} https://github.com/Verlihub/verlihub.git \
    && mkdir -p verlihub/build \
    && cd verlihub/build \
    && cmake -DWITH_PLUGINS=OFF .. \
    && make -j"$(nproc)" \
    && make install DESTDIR=/tmp/verlihub

FROM debian:12.15-slim@sha256:8fc23199a66929a35c183c2592c022cd5a99f07fd512fc0e1b9cee4b7329fe2c
WORKDIR /opt/verlihub/

# Install s6-overlay installation dependencies
RUN apt-get update \
    && apt-get --no-install-recommends --yes install \
    xz-utils
WORKDIR /tmp/

# s6-overlay
# renovate: datasource=github-releases packageName=just-containers/s6-overlay versioning=loose
ARG S6_OVERLAY_VERSION="v3.2.3.2"
ADD https://github.com/just-containers/s6-overlay/releases/download/${S6_OVERLAY_VERSION}/s6-overlay-noarch.tar.xz /tmp
ADD https://github.com/just-containers/s6-overlay/releases/download/${S6_OVERLAY_VERSION}/s6-overlay-noarch.tar.xz.sha256 /tmp
RUN echo "$(cat s6-overlay-noarch.tar.xz.sha256)" | sha256sum -c - \
    && tar -C / -Jxpf /tmp/s6-overlay-noarch.tar.xz
ADD https://github.com/just-containers/s6-overlay/releases/download/${S6_OVERLAY_VERSION}/s6-overlay-x86_64.tar.xz /tmp
ADD https://github.com/just-containers/s6-overlay/releases/download/${S6_OVERLAY_VERSION}/s6-overlay-x86_64.tar.xz.sha256 /tmp
RUN echo "$(cat s6-overlay-x86_64.tar.xz.sha256)" | sha256sum -c - \
    && tar -C / -Jxpf /tmp/s6-overlay-x86_64.tar.xz
COPY s6-rc.d/ /etc/s6-overlay/s6-rc.d/
COPY user-bundles.d/ /etc/s6-overlay/user-bundles.d/

# Install runtime dependencies
RUN apt-get --no-install-recommends --yes install \
    ca-certificates \
    libpcre2-8-0 \
    libssl3 \
    libmaxminddb0 \
    libicu72 \
    libasprintf0v5 \
    libmariadb3 \
    pip \
    && pip3 install --break-system-packages mysql-connector-python \
    && useradd --system --base-dir /opt verlihub \
    && mkdir -p /opt/verlihub/.config/verlihub/ \
    && chown -R verlihub:verlihub /opt/verlihub/

# Copy files from build image
COPY --from=builder /tmp/verlihub/ /

# Run ldconfig
RUN ldconfig

# Copy files to image
COPY --chmod=700 --chown=verlihub:verlihub scripts/setup.py /opt/verlihub/scripts/setup.py

# Set entrypoint
ENTRYPOINT ["/init"]

LABEL org.opencontainers.image.authors="MattKobayashi <matthew@kobayashi.au>"
