"""Recon: install Taghfila 1.1, dump the real UI hierarchy at each state.

Runs inside GitHub Actions (reactivecircus/android-emulator-runner) where adb is
already pointed at a booted device. Writes out/promo.mp4 plus out/promo-log.txt
with MARKJSON lines giving each beat's offset from the start of the recording,
so the edit can cut on exact frames.
"""
import json
import math
import os
import re
import struct
import subprocess as sp
import time
import traceback
import wave
import xml.etree.ElementTree as ET

PKG = 'com.taghfila.alarm'
ACT = PKG + '/.MainActivity'
APK = os.environ.get('APK', 'taghfila.apk')
OUT = os.path.abspath('out')
os.makedirs(OUT, exist_ok=True)
LOG = open(os.path.join(OUT, 'promo-log.txt'), 'w', encoding='utf-8')
T0 = time.monotonic()
REC0 = None
REC = None
W, H = 1080, 1920


def log(msg):
    line = 'T+%7.2f  %s' % (time.monotonic() - T0, msg)
    print(line, flush=True)
    LOG.write(line + '\n')
    LOG.flush()


def mark(name):
    t = time.monotonic() - REC0 if REC0 else 0.0
    log('beat ' + name)
    line = 'MARKJSON ' + json.dumps({'name': name, 't': round(t, 2)})
    print(line, flush=True)
    LOG.write(line + '\n')
    LOG.flush()


def adb(*a, timeout=300, check=False):
    p = sp.run(['adb'] + [str(x) for x in a], stdout=sp.PIPE, stderr=sp.STDOUT,
               text=True, timeout=timeout)
    if check and p.returncode:
        raise RuntimeError('adb ' + ' '.join(map(str, a)) + ': ' + p.stdout[-900:])
    return p.stdout


def sh(c, **kw):
    return adb('shell', c, **kw)


def dump():
    sh('uiautomator dump /sdcard/ui.xml', check=False)
    s = sh('cat /sdcard/ui.xml', check=False)
    try:
        return ET.fromstring(s[s.index('<?xml'):])
    except Exception:
        return ET.Element('hierarchy')


def _matches(n, needle, contains):
    for attr in ('text', 'content-desc'):
        v = n.get(attr) or ''
        if (needle.casefold() in v.casefold()) if contains else (v.strip().casefold() == needle.casefold()):
            return True
    return False


def _on_screen_bounds(n):
    try:
        x1, y1, x2, y2 = map(int, re.findall(r'-?\d+', n.get('bounds', '')))
    except Exception:
        return False
    return (x2 - x1) > 1 and (y2 - y1) > 1 and y1 < H and y2 > 0 and x1 < W and x2 > 0


def find(root, needle, contains=False):
    for n in root.iter('node'):
        if _matches(n, needle, contains) and _on_screen_bounds(n):
            return n
    return None


def by_id(root, name):
    for n in root.iter('node'):
        if (n.get('resource-id') or '').endswith('id/' + name):
            return n
    return None


def center(n):
    x1, y1, x2, y2 = map(int, re.findall(r'-?\d+', n.get('bounds', '[0,0][0,0]')))
    return (x1 + x2) // 2, (y1 + y2) // 2


def tapn(n):
    x, y = center(n)
    sh('input tap %d %d' % (x, y))
    log('tap %r at %d,%d' % (n.get('text') or n.get('content-desc'), x, y))


def wait(needle, timeout=45, contains=False):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        n = find(dump(), needle, contains)
        if n is not None:
            return n
        time.sleep(0.35)
    raise RuntimeError('UI never showed: ' + needle)


def wait_soft(needle, timeout=8, contains=False):
    try:
        return wait(needle, timeout, contains)
    except RuntimeError:
        return None


def swipe_up(ms=320):
    sh('input swipe %d %d %d %d %d' % (W // 2, int(H * 0.74), W // 2, int(H * 0.30), ms))
    time.sleep(0.7)


def swipe_down(ms=320):
    sh('input swipe %d %d %d %d %d' % (W // 2, int(H * 0.30), W // 2, int(H * 0.74), ms))
    time.sleep(0.7)


def scroll_top(n=7):
    for _ in range(n):
        swipe_down()

def clear_anr():
    """Dismiss the 'isn't responding' dialog the emulator throws on cold boot."""
    d = dump()
    for lbl in ('Wait', 'Close app'):
        n = find(d, lbl)
        if n is not None:
            tapn(n)
            time.sleep(2.0)
            return True
    return False


def launch():
    for _ in range(4):
        sh('am start -n ' + ACT, check=False)
        time.sleep(6.0)
        clear_anr()
        d = dump()
        if find(d, '\u063a\u0641\u0648\u0629', contains=True) or find(d, '\u062f\u0648\u0631\u0629', contains=True):
            return True
        time.sleep(2.0)
    return False


def snap(name):
    sh('screencap -p /sdcard/%s.png' % name, check=False)
    adb('pull', '/sdcard/%s.png' % name, os.path.join(OUT, 'shots', name + '.png'), check=False)
    d = dump()
    with open(os.path.join(OUT, 'dump-%s.xml' % name), 'w', encoding='utf-8') as fh:
        fh.write(ET.tostring(d, encoding='unicode'))
    texts = []
    for n in d.iter('node'):
        t = (n.get('text') or '').strip()
        c = (n.get('content-desc') or '').strip()
        rid = (n.get('resource-id') or '')
        if t or c:
            texts.append('%s|%s|%s|%s' % (t, c, rid.split('/')[-1], n.get('bounds')))
    log('STATE %s: %d texts' % (name, len(texts)))
    for t in texts:
        log('   ' + t)


def run():
    os.makedirs(os.path.join(OUT, 'shots'), exist_ok=True)
    log(adb('install', '-r', APK, check=True).strip())
    log('versionName: ' + sh('dumpsys package %s | grep -m1 versionName' % PKG, check=False).strip())
    log('versionCode: ' + sh('dumpsys package %s | grep -m1 versionCode' % PKG, check=False).strip())
    sh('pm clear ' + PKG, check=False)
    sh('pm grant %s android.permission.POST_NOTIFICATIONS' % PKG, check=False)
    sh('appops set %s USE_FULL_SCREEN_INTENT allow' % PKG, check=False)
    sh('cmd deviceidle whitelist +' + PKG, check=False)
    sh('settings put system screen_off_timeout 1800000', check=False)
    sh('wm size %dx%d' % (W, H), check=False)
    sh('wm density 420', check=False)
    time.sleep(1.5)
    log('launched: %r' % launch())
    clear_anr()
    snap('01-open')
    swipe_up()
    time.sleep(1.2)
    clear_anr(); snap('02-scrolled')
    scroll_top()
    time.sleep(1.2)
    clear_anr()
    n = find(dump(), 'هنام بعد', contains=True) or find(dump(), 'كام دقيقة', contains=True) or find(dump(), 'بعد', contains=True)
    log('nap path node: %r' % (n.get('text') if n is not None else None))
    if n is not None:
        tapn(n)
        time.sleep(2.2)
        clear_anr(); snap('03-nap-sheet')
        for lbl in ('-5', '+5', '\u22125'):
            m = find(dump(), lbl)
            log('button %r: %r' % (lbl, m.get('text') if m is not None else None))
        m = find(dump(), '-5') or find(dump(), '\u22125')
        if m is not None:
            tapn(m); time.sleep(1.0)
            tapn(m); time.sleep(1.2)
            clear_anr(); snap('04-minus5')
        m = find(dump(), '+5')
        if m is not None:
            tapn(m); time.sleep(1.2)
            clear_anr(); snap('05-plus5')
        sh('input keyevent 4', check=False)
        time.sleep(1.2)
    clear_anr(); snap('06-ladder')
    sh('input swipe %d %d %d %d 400' % (W // 2, 1500, W // 2, 500), check=False)
    time.sleep(1.4)
    clear_anr(); snap('07-ladder-mid')
    sh('input swipe %d %d %d %d 400' % (W // 2, 1500, W // 2, 500), check=False)
    time.sleep(1.4)
    clear_anr(); snap('08-ladder-end')
    scroll_top()
    time.sleep(1.2)
    clear_anr(); snap('09-top-again')


if __name__ == '__main__':
    try:
        run()
        log('DONE')
    except Exception:
        log('FAILED\n' + traceback.format_exc())
