#!/usr/bin/env python3

"""List the statically registered web actions and CSP files in an Ejudge checkout."""

import argparse
from pathlib import Path
import re
import subprocess
import sys


def read_table(source, file_name, table_name):
    code = (source / file_name).read_text()
    code = re.sub(
        r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|/\*.*?\*/|//[^\n]*',
        lambda match: match[0] if match[0][0] in ('"', "'") else ' ',
        code,
        flags=re.S,
    )
    match = re.search(
        rf'^[^\n]*\b{table_name}\[\w+\]\s*=\s*\{{(.*?)^\}};',
        code,
        flags=re.M | re.S,
    )
    if not match:
        raise ValueError(f'{file_name}: table {table_name} not found')
    body = match[1]
    entries = dict(re.findall(r'\[(\w+)\]\s*=\s*("[^"]*"|\w+)\s*,?', body))
    if not entries or body.count('=') != len(entries):
        raise ValueError(f'{file_name}: unparsed or duplicate entries in {table_name}')
    return entries


def read_admin_handlers(source):
    handlers = {}
    for path in sorted((source / 'lib').glob('super_html*.c')):
        for kind, name in re.findall(r'^super_serve_(op|api)_(\w+)\(', path.read_text(), re.M):
            handlers.setdefault('SSERV_CMD_' + name, []).append((kind, path.name))
    return handlers


def print_actions(title, source, names, tables, extra=None):
    actions = extra.copy() if extra else {}
    for kind, file_name, table_name in tables:
        for action, target in read_table(source, file_name, table_name).items():
            target = target.strip('"')
            actions.setdefault(action, []).append(f'{kind} `{target}`')

    print(f'## {title}')
    print()
    print(f'Действий в разделе — {len(actions)}.')
    print()
    print('| Действие | Идентификатор | Обработчик, модуль или перенаправление |')
    print('| --- | --- | --- |')
    for action in sorted(actions, key=lambda item: (names.get(item, item), item)):
        name = names.get(action, '—').strip('"')
        print(f'| `{name}` | `{action}` | {", ".join(actions[action])} |')
    print()
    return actions


def write_inventory(source):
    revision = subprocess.check_output(
        ['git', '-C', str(source), 'rev-parse', 'HEAD'], text=True
    ).strip()
    contest_file = 'lib/new_server_html.c'
    registration_file = 'lib/new_server_html_5.c'
    admin_file = 'lib/super_html_4.c'
    contest_names = read_table(source, 'lib/new_server_at.c', 'ns_symbolic_action_table')
    admin_names = read_table(source, 'lib/super_proto.c', 'super_proto_cmd_names')
    admin_handlers = read_admin_handlers(source)

    print('# Индекс маршрутов и CSP')
    print()
    print(f'Исходная ревизия `{revision}`. Индекс генерирует `tests/web_inventory.py`.')
    print('Один маршрут может встречаться в нескольких разделах. Названия из протокола')
    print('управления обозначают команды. Условия показа и права проверяются отдельно.')
    print()
    unpriv = print_actions('Участник', source, contest_names, [
        ('C', contest_file, 'user_actions_table'),
        ('CSP', contest_file, 'external_unpriv_action_names'),
        ('алиас', contest_file, 'external_unpriv_action_aliases'),
    ])
    reg = print_actions('Регистрация', source, contest_names, [
        ('C до входа', registration_file, 'action_handlers'),
        ('C после входа', registration_file, 'reg_handlers'),
        ('CSP', registration_file, 'external_reg_action_names'),
        ('алиас', registration_file, 'external_reg_action_aliases'),
    ])
    priv = print_actions('Жюри и мастер контеста', source, contest_names, [
        ('C', contest_file, 'actions_table'),
        ('C', contest_file, 'priv_actions_table_2'),
        ('CSP', contest_file, 'external_priv_action_names'),
        ('алиас', contest_file, 'external_priv_action_aliases'),
    ])
    print_actions('Управление экземпляром', source, admin_names, [
        ('C', admin_file, 'op_handlers'),
        ('CSP', admin_file, 'external_action_names'),
        ('алиас', admin_file, 'external_action_aliases'),
        ('переход протокола', 'lib/super_proto.c', 'super_proto_op_redirect'),
        ('переход CGI', 'cgi-bin/serve-control.c', 'next_action_map'),
    ], {
        action: [f'{kind} в `{file_name}`' for kind, file_name in handlers]
        for action, handlers in admin_handlers.items()
    })

    remainder = contest_names.keys() - unpriv.keys() - reg.keys() - priv.keys() - {'0'}
    print('## Символьные действия вне перечисленных таблиц')
    print()
    print('Они могут обслуживаться отдельными ветками или остаться зарезервированными.')
    print()
    for action in sorted(remainder):
        name = contest_names[action].strip('"')
        print(f'- `{action}` — `{name}`')
    print()
    for directory in ('contests', 'super-server'):
        pages = sorted((source / 'csp' / directory).glob('*.csp'))
        print(f'## CSP в {directory}')
        print()
        print(f'Файлов — {len(pages)}. В списке есть страницы, действия и включаемые шаблоны.')
        print()
        for path in pages:
            print(f'- `{path.relative_to(source).as_posix()}`')
        print()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path, help='path to the Ejudge Git checkout')
    args = parser.parse_args()
    try:
        write_inventory(args.source)
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
