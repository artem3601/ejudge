FROM fedora:43
RUN dnf -y install gcc gcc-c++ make autoconf automake libtool bison flex gawk git which findutils diffutils file tar gzip bzip2 python3 gettext gettext-devel zlib-devel ncurses-devel expat-devel libzip-devel libcurl-devel libuuid-devel openssl-devel elfutils-libelf-devel libcap-devel xz-devel libuv-devel libwebsockets-devel mariadb-connector-c-devel hiredis-devel mongo-c-driver-devel && dnf clean all
RUN dnf -y install glibc-static libstdc++-static shadow-utils && dnf clean all
WORKDIR /src
COPY . .
RUN ./configure --prefix=/opt/ejudge --enable-charset=utf-8 --enable-ajax --enable-local-dir=/var/lib/ejudge --enable-hidden-server-bins --with-primary-user=ejudge --with-exec-user=ejexec --with-compile-user=ejcompile --enable-compile-spool-dir --enable-run-spool-dir --enable-contests-status-dir
RUN rm -rf .git && make RELEASE=1 prereq_all && make -j2 RELEASE=1
RUN useradd -m -s /bin/bash ejudge \
    && useradd -M -d / -s /sbin/nologin ejexec \
    && useradd -M -d /home/judges/compile -s /sbin/nologin ejcompile \
    && make RELEASE=1 install
