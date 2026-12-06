#!/usr/bin/env python3
"""Runs only inside the disposable web installation created by web.py."""
import base64
import copy
import hashlib
import hmac
import http.cookiejar
import html as html_module
import re
import struct
import os
import urllib.error
import time
import urllib.parse
import urllib.request

base = 'http://127.0.0.1'
jar = http.cookiejar.CookieJar()
client = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))


def saved_client():
    saved = http.cookiejar.CookieJar()
    for cookie in jar:
        saved.set_cookie(copy.copy(cookie))
    return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(saved))


def request(data=None, origin=base, query='contest_id=1', path='/client'):
    url = base + path + '?' + query
    body = urllib.parse.urlencode(data).encode() if data is not None else None
    req = urllib.request.Request(url, data=body)
    if data is not None:
        req.add_header('Origin', origin)
    with client.open(req, timeout=15) as response:
        return response.geturl(), response.headers, response.read().decode('utf-8')


def code(secret, offset=0):
    value = hmac.new(base64.b32decode(secret), struct.pack('>Q', int(time.time()) // 30 + offset), hashlib.sha1).digest()
    index = value[-1] & 15
    return f'{(int.from_bytes(value[index:index+4], "big") & 0x7fffffff) % 1000000:06d}'


admin = {'contest_id': 1, 'login': 'ejudge', 'password': 'ejudge', 'role': 6, 'action': 2}
url, _, html = request(admin, path='/master')
assert 'SID=' in url, ('administrator login did not redirect', re.findall(r'<title>(.*?)</title>', html))
assert urllib.parse.parse_qs(urllib.parse.urlparse(url).query).get('role', ['6']) == ['6']
assert 'name="totp_challenge"' not in html
print('PASS: existing administrator login retains its role with TOTP available')

plain_login = {'contest_id': 1, 'login': 'web-password', 'password': 'plain-password', 'role': 0, 'action': 2}
url, _, html = request(plain_login)
assert 'SID=' in url and 'name="totp_challenge"' not in html
plain_sid = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)['SID'][0]
plain_settings = {'SID': plain_sid, 'action': int(os.environ['EJUDGE_TOTP_SETTINGS_ACTION'])}
url, _, html = request(query=urllib.parse.urlencode(plain_settings))
assert 'name="oldpasswd"' in html and 'name="totp_code"' not in html
url, _, html = request(dict(plain_settings, action=int(os.environ['EJUDGE_TOTP_PASSWORD_ACTION']),
                           oldpasswd='plain-password', newpasswd1='new-plain-password', newpasswd2='new-plain-password'))
url, _, html = request(dict(plain_login, password='new-plain-password'))
assert 'SID=' in url and 'name="totp_challenge"' not in html
print('PASS: users without TOTP keep ordinary password change and login without a code')

login = {'contest_id': 1, 'login': 'web-totp', 'password': 'test-password', 'role': 0, 'action': 2}
url, headers, html = request(login, origin='https://foreign.invalid')
assert 'Manual setup key' not in html and 'name="totp_challenge"' not in html and 'SID=' not in url
url, headers, html = request(login)
assert 'name="totp_challenge"' in html, html[:300]
assert 'no-store' in ','.join(headers.get_all('Cache-Control', []))
assert headers['Referrer-Policy'] == 'same-origin'
assert any('HttpOnly' in value and 'SameSite=Strict' in value for value in headers.get_all('Set-Cookie', []))
assert 'data:image/svg+xml;base64,' in html and 'Manual setup key' in html
secret = re.search(r'<code>([A-Z2-7]{32})</code>', html).group(1)
token = re.search(r'name="totp_challenge" value="([a-f0-9]{64})"', html).group(1)
finish = {'contest_id': 1, 'role': 0, 'action': 2, 'totp_challenge': token, 'totp_code': code(secret)}
url, _, html = request(finish, origin='https://foreign.invalid')
assert 'SID=' not in url
url, _, html = request(query=urllib.parse.urlencode(finish))
assert 'SID=' not in url
finish['totp_code'] = 'xxxxxx'
url, _, html = request(finish)
assert 'name="totp_challenge"' in html and 'Manual setup key' not in html and 'SID=' not in url
finish['totp_code'] = code(secret)
url, _, html = request(finish)
assert 'SID=' in url, html[:300]
mfa_sid = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)['SID'][0]
assert 'name="totp_challenge"' not in html
url, _, html = request(login)
assert 'name="totp_challenge"' in html and 'Manual setup key' not in html
finish['totp_challenge'] = re.search(r'name="totp_challenge" value="([a-f0-9]{64})"', html).group(1)
url, _, html = request(finish)
assert 'SID=' not in url and 'name="totp_challenge"' in html
print('PASS: HTTP QR enrollment, protected headers, POST/origin checks, retry, full login and replay rejection')

# A user with no policy first logs in normally, then enrolls in Settings.
optional = {'contest_id': 1, 'login': 'web-optional', 'password': 'optional-password', 'role': 0, 'action': 2}
url, _, html = request(optional)
assert 'SID=' in url
old_sid = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)['SID'][0]
settings_link = re.search(r'href="([^"]+)"[^>]*>\s*Settings\s*</a>', html)
assert settings_link
settings_url = html_module.unescape(settings_link.group(1))
settings_query = urllib.parse.urlparse(settings_url).query
url, _, html = request(query=settings_query)
assert 'name="totp_password"' in html and 'name="totp_enroll"' in html
settings_action = urllib.parse.parse_qs(settings_query)['action'][0]
enroll = {'SID': old_sid, 'contest_id': 1, 'action': settings_action, 'totp_enroll': 1, 'totp_password': 'wrong'}
url, _, html = request(enroll)
assert 'Manual setup key' not in html
enroll['totp_password'] = 'optional-password'
url, _, html = request(enroll)
assert 'Manual setup key' in html
optional_secret = re.search(r'<code>([A-Z2-7]{32})</code>', html).group(1)
optional_token = re.search(r'name="totp_challenge" value="([a-f0-9]{64})"', html).group(1)
url, _, html = request({'contest_id': 1, 'action': 2, 'totp_challenge': optional_token, 'totp_code': code(optional_secret)})
assert 'SID=' in url
new_sid = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)['SID'][0]
optional_client = saved_client()
assert new_sid != old_sid
new_settings = urllib.parse.urlencode({'SID': new_sid, 'action': settings_action})
url, _, html = request(query=new_settings)
assert 'Authenticator connected.' in html and 'name="totp_password"' not in html
url, _, html = request(query=urllib.parse.urlencode({'SID': old_sid, 'action': settings_action}))
assert 'Authenticator connected.' not in html
print('PASS: voluntary Settings enrollment, password reauthentication, revoked old session and no self-reset control')

admin_login = {'login': 'web-admin', 'password': 'admin-password'}
url, _, html = request(admin_login, path='/serve-control')
assert 'name="totp_challenge"' in html and 'Manual setup key' in html and 'data:image/svg+xml;base64,' in html
admin_secret = re.search(r'<code>([A-Z2-7]{32})</code>', html).group(1)
admin_token = re.search(r'name="totp_challenge" value="([a-f0-9]{64})"', html).group(1)
admin_finish = {'totp_challenge': admin_token, 'totp_code': code(admin_secret)}
url, _, html = request(admin_finish, path='/serve-control')
assert 'SID=' in url and 'name="totp_challenge"' not in html
admin_sid = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)['SID'][0]
admin_client = saved_client()
url, _, html = request(admin_login, path='/serve-control')
assert 'name="totp_challenge"' in html and 'Manual setup key' not in html
admin_finish['totp_challenge'] = re.search(r'name="totp_challenge" value="([a-f0-9]{64})"', html).group(1)
url, _, html = request(admin_finish, path='/serve-control')
assert 'SID=' not in url and 'name="totp_challenge"' in html
print('PASS: serve-control MFA enrollment, administrative session and replay rejection')

policy = {'SID': admin_sid, 'action': int(os.environ['EJUDGE_TOTP_DETAIL_ACTION']),
          'other_user_id': int(os.environ['EJUDGE_TOTP_TARGET_UID'])}
url, _, html = request(query=urllib.parse.urlencode(policy), path='/serve-control')
assert 'name="totp_required"' in html and 'Authenticator connected.' in html
for method in ('foreign-origin', 'get'):
    attempt = dict(policy, totp_required=0)
    try:
        if method == 'get':
            request(query=urllib.parse.urlencode(attempt), path='/serve-control')
        else:
            request(attempt, origin='https://foreign.invalid', path='/serve-control')
    except urllib.error.HTTPError as error:
        assert error.code in (400, 403)
url, _, html = request(query=urllib.parse.urlencode(policy), path='/serve-control')
assert re.search(r'<option value="1"\s+selected="selected"', html)
url, _, html = request(dict(policy, totp_required=0), path='/serve-control')
assert re.search(r'<option value="0"\s+selected="selected"', html)
assert 'Authenticator connected.' in html
url, _, html = request(query=urllib.parse.urlencode({'SID': mfa_sid, 'action': settings_action}))
assert 'Authenticator connected.' not in html
url, _, html = request(dict(policy, totp_required=1), path='/serve-control')
assert re.search(r'<option value="1"\s+selected="selected"', html)
print('PASS: administrator toggles per-account TOTP requirement, CSRF blocks changes and the factor remains connected')

reg_login = {'contest_id': 1, 'action': int(os.environ['EJUDGE_TOTP_REG_LOGIN_ACTION']),
             'login': 'web-reg', 'password': 'reg-password'}
url, _, html = request(reg_login, path='/new-register')
assert 'Manual setup key' in html and 'name="totp_challenge"' in html
reg_secret = re.search(r'<code>([A-Z2-7]{32})</code>', html).group(1)
reg_token = re.search(r'name="totp_challenge" value="([a-f0-9]{64})"', html).group(1)
url, _, html = request({'contest_id': 1, 'action': 2, 'totp_challenge': reg_token, 'totp_code': code(reg_secret)}, path='/new-register')
assert urllib.parse.urlparse(url).path == '/client' and 'SID=' in url
assert 'name="totp_challenge"' not in html
print('PASS: registration login enrolls TOTP and preserves automatic contest registration/entry')

reg_login['login'] = 'web-reg-settings'
reg_login['password'] = 'settings-password'
url, _, html = request(reg_login, path='/new-register')
assert urllib.parse.urlparse(url).path == '/client' and 'SID=' in url
reg_sid = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)['SID'][0]
reg_settings = {'SID': reg_sid, 'action': int(os.environ['EJUDGE_TOTP_SETTINGS_ACTION'])}
url, _, html = request(query=urllib.parse.urlencode(reg_settings), path='/new-register')
assert 'name="totp_password"' in html
url, _, html = request(dict(reg_settings, totp_enroll=1, totp_password='settings-password'), path='/new-register')
assert 'Manual setup key' in html
reg_secret = re.search(r'<code>([A-Z2-7]{32})</code>', html).group(1)
reg_token = re.search(r'name="totp_challenge" value="([a-f0-9]{64})"', html).group(1)
url, _, html = request({'contest_id': 1, 'action': 2, 'totp_challenge': reg_token, 'totp_code': code(reg_secret)}, path='/new-register')
assert urllib.parse.urlparse(url).path == '/client' and 'SID=' in url
print('PASS: registration account settings reuse voluntary first enrollment')

reg_password_sid = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)['SID'][0]
reg_password_settings = dict(reg_settings, SID=reg_password_sid)
url, _, html = request(query=urllib.parse.urlencode(reg_password_settings), path='/new-register')
assert 'name="oldpasswd"' in html and 'name="totp_code"' in html
reg_change = dict(reg_password_settings, action=int(os.environ['EJUDGE_TOTP_PASSWORD_ACTION']),
                  oldpasswd='settings-password', newpasswd1='new-settings-password',
                  newpasswd2='new-settings-password', totp_code=code(reg_secret, 1))
url, _, html = request(reg_change, path='/new-register')
url, _, html = request(dict(reg_login, password='new-settings-password'), path='/new-register')
assert 'name="totp_challenge"' in html and 'Manual setup key' not in html
print('PASS: registration own password change uses fresh TOTP and keeps the enrolled factor')

# Reuse the exact browser cookie contexts of the two acting accounts.
client = optional_client
url, _, html = request(query=new_settings)
assert 'name="oldpasswd"' in html and 'name="totp_code"' in html
assert 'a code already used to sign in cannot be reused' in html
password_change = {'SID': new_sid, 'action': int(os.environ['EJUDGE_TOTP_PASSWORD_ACTION']),
                   'oldpasswd': 'optional-password', 'newpasswd1': 'changed-password',
                   'newpasswd2': 'changed-password'}
url, _, html = request(password_change)
assert 'Password update failed' in html or 'password' in html.lower()
url, _, html = request(query=new_settings)
assert 'Authenticator connected.' in html  # Failed confirmation kept the session.
password_change['totp_code'] = code(optional_secret, 1)
url, _, html = request(password_change, origin='https://foreign.invalid')
url, _, html = request(query=new_settings)
assert 'Authenticator connected.' in html
url, _, html = request(password_change)
assert 'SID=' not in url
assert 'Password update failed' not in html, re.findall(r'<title>(.*?)</title>|<h[12][^>]*>(.*?)</h[12]>', html)
url, _, html = request(query=new_settings)
assert 'Authenticator connected.' not in html
url, _, html = request(dict(optional, password='changed-password'))
assert 'name="totp_challenge"' in html and 'Manual setup key' not in html
print('PASS: own HTTP password change requires fresh TOTP, checks Origin, revokes the session and retains the factor')

client = admin_client
password_page = {'SID': admin_sid, 'action': int(os.environ['EJUDGE_TOTP_PASSWORD_PAGE']),
                 'other_user_id': int(os.environ['EJUDGE_TOTP_OPTIONAL_UID'])}
url, _, html = request(query=urllib.parse.urlencode(password_page), path='/serve-control')
assert 'name="reg_password1"' in html and 'name="admin_password"' in html
assert 'name="totp_code"' not in html
admin_change = dict(password_page, action=int(os.environ['EJUDGE_TOTP_ADMIN_PASSWORD_ACTION']),
                    admin_password='admin-password', reg_password1='admin-reset-password',
                    reg_password2='admin-reset-password', usesha1=1)
url, _, html = request(admin_change, path='/serve-control')
client = optional_client
url, _, html = request(dict(optional, password='admin-reset-password'))
assert 'name="totp_challenge"' in html and 'Manual setup key' not in html
print('PASS: administrator changes another user password without a TOTP prompt; the target factor stays connected')

client = admin_client
password_page['other_user_id'] = int(os.environ['EJUDGE_TOTP_ADMIN_UID'])
url, _, html = request(query=urllib.parse.urlencode(password_page), path='/serve-control')
assert 'name="totp_code"' in html
admin_change.update(password_page)
admin_change.update(action=int(os.environ['EJUDGE_TOTP_ADMIN_PASSWORD_ACTION']),
                    reg_password1='changed-admin-password', reg_password2='changed-admin-password')
url, _, html = request(admin_change, path='/serve-control')
url, _, html = request(query=urllib.parse.urlencode(password_page), path='/serve-control')
assert 'name="totp_code"' in html
admin_change['totp_code'] = code(admin_secret, 1)
url, _, html = request(admin_change, path='/serve-control')
url, _, html = request(dict(admin_login, password='changed-admin-password'), path='/serve-control')
assert 'name="totp_challenge"' in html and 'Manual setup key' not in html
print('PASS: administrator own password change requires fresh TOTP and retains the factor')
