#!/bin/bash
set -euo pipefail

export PATH="/opt/ejudge/bin:$PATH"
install -d -m 0755 -o ejudge -g ejudge /home/judges /var/lib/ejudge /var/log/ejudge
install -d -m 0775 -o ejudge -g ejcompile /home/ej-compile-spool
install -d -m 0755 -o ejudge -g ejudge /home/ej-run-spool
install -d -m 0775 -o ejudge -g ejudge /home/judges/data
install -d -m 0750 -o ejudge -g ejudge /home/ejudge/setup

setup_marker=/home/judges/data/.ubuntu-baseline-initialized
if [ ! -f "$setup_marker" ]; then
    if [ -e /home/judges/data/ejudge.xml ]; then
        printf 'Previous setup did not finish. Start with a fresh test container and MariaDB volume.\n' >&2
        exit 1
    fi
    umask 077
    printf '%s\n' "$EJUDGE_MYSQL_USER" "$EJUDGE_MYSQL_PASSWORD" \
        "$EJUDGE_MYSQL_DATABASE" "$EJUDGE_MYSQL_HOST" "$EJUDGE_MYSQL_PORT" \
        > /home/judges/data/mysql_password
    chown ejudge:ejudge /home/judges/data/mysql_password
    umask 022

    for ((attempt = 1; ; attempt++)); do
        if MYSQL_PWD="$EJUDGE_MYSQL_PASSWORD" mariadb --connect-timeout=3 \
            --host "$EJUDGE_MYSQL_HOST" --port "$EJUDGE_MYSQL_PORT" \
            --user "$EJUDGE_MYSQL_USER" "$EJUDGE_MYSQL_DATABASE" \
            --execute 'SELECT 1' >/dev/null 2>&1; then
            break
        fi
        if [ "$attempt" -ge 45 ]; then
            printf 'MariaDB was unavailable during setup\n' >&2
            exit 1
        fi
        sleep 1
    done

    ejudge-upgrade-web
    cd /home/ejudge/setup
    ejudge-setup -u ejudge -g ejudge -b -B
    test -s ejudge-install.sh
    bash -e ejudge-install.sh
    ejudge-configure-compilers --batch
    touch "$setup_marker"
fi

install -d -m 0775 -o ejudge -g ejcompile /home/ej-compile-spool
touch /home/judges/var/ej-compile.log
chown ejudge:ejcompile /home/judges/var/ej-compile.log
chmod 0660 /home/judges/var/ej-compile.log

unset EJUDGE_MYSQL_PASSWORD EJUDGE_MYSQL_USER EJUDGE_MYSQL_HOST EJUDGE_MYSQL_PORT EJUDGE_MYSQL_DATABASE
ejudge-control -u ejudge -g ejudge start
# Container restarts can reuse the Apache PID while its old CGI socket remains.
# Apache has not started yet; these are runtime files from the previous boot.
rm -f /var/run/apache2/apache2.pid
if [ -d /var/run/apache2/socks ]; then
    find /var/run/apache2/socks -maxdepth 1 -type s -name 'cgisock.*' -delete
fi
exec apache2ctl -D FOREGROUND
