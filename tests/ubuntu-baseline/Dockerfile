FROM ubuntu:24.04
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    apache2 autoconf automake bison build-essential bzip2 ca-certificates file flex gawk gettext git \
    libcap-dev libcurl4-openssl-dev libelf-dev libexpat1-dev libhiredis-dev liblzma-dev \
    libmariadb-dev-compat libmongoc-dev libncurses-dev libqrencode-dev libssl-dev libtool libuv1-dev \
    libwebsockets-dev libzip-dev mariadb-client pkg-config python3 uuid-dev zlib1g-dev \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /src
COPY . .
RUN ./configure --prefix=/opt/ejudge --enable-charset=utf-8 --enable-ajax \
    --enable-local-dir=/var/lib/ejudge --enable-hidden-server-bins \
    --with-primary-user=ejudge --with-exec-user=ejexec --with-compile-user=ejcompile \
    --with-httpd-cgi-bin-dir=/usr/lib/cgi-bin --with-httpd-htdocs-dir=/var/www/html \
    --enable-compile-spool-dir --enable-run-spool-dir --enable-contests-status-dir
RUN make RELEASE=1 prereq_all && make -j2 RELEASE=1
RUN useradd -m -s /bin/bash ejudge \
    && useradd -M -d / -s /usr/sbin/nologin ejexec \
    && useradd -M -d /home/judges/compile -s /usr/sbin/nologin ejcompile \
    && make RELEASE=1 install
RUN apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends locales \
    && localedef -i ru_RU -f UTF-8 ru_RU.UTF-8 \
    && localedef -i uk_UA -f UTF-8 uk_UA.UTF-8 \
    && localedef -i kk_KZ -f UTF-8 kk_KZ.UTF-8 \
    && rm -rf /var/lib/apt/lists/*
