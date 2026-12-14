"""Capture Taghfila 1.1 on the emulator: the new ladder, the two inputs, the tone, the ring and the mission.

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


def on_screen(n):
    x, y = center(n)
    return int(H * 0.10) < y < int(H * 0.88) and 0 < x < W


def scroll_down_to(needle, tries=8, contains=False):
    """Walk down the page for the node; if it is above us, restart from the top."""
    for _ in range(tries):
        n = find(dump(), needle, contains)
        if n is not None and on_screen(n):
            return n
        swipe_up()
    scroll_top()
    for _ in range(tries):
        n = find(dump(), needle, contains)
        if n is not None and on_screen(n):
            return n
        swipe_up()
    raise RuntimeError('UI never showed after scrolling: ' + needle)


def write_chime(path):
    """A short soft two-note chime, so the tone picker has a real file to pick."""
    rate = 44100
    frames = bytearray()
    for freq, dur in ((784, 0.55), (1046, 0.9)):
        n = int(rate * dur)
        for i in range(n):
            env = min(1.0, i / (rate * 0.02)) * min(1.0, (n - i) / (rate * 0.25))
            v = 0.32 * env * (0.7 * math.sin(2 * math.pi * freq * i / rate)
                              + 0.3 * math.sin(2 * math.pi * freq * 2 * i / rate))
            frames += struct.pack('<h', int(v * 32767))
    with wave.open(path, 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(frames))


def equation_answer(text):
    m = re.search(r'(\d+)\s*([+\-\u2212])\s*(\d+)', text)
    if not m:
        raise RuntimeError('no equation on screen: ' + repr(text))
    a, op, b = int(m.group(1)), m.group(2), int(m.group(3))
    return a + b if op == '+' else a - b


def type_answer(value):
    field = by_id(dump(), 'answer')
    if field is None:
        raise RuntimeError('answer field missing')
    tapn(field)
    time.sleep(0.6)
    sh('input keyevent 123')
    for _ in range(8):
        sh('input keyevent 67')
    sh('input text ' + str(value))
    time.sleep(0.7)
    sh('input keyevent 4')
    time.sleep(0.9)


def rec_start():
    global REC0, REC
    sh('rm -f /sdcard/promo.mp4', check=False)
    REC = sp.Popen(['adb', 'shell', 'screenrecord', '--size', '%dx%d' % (W, H),
                    '--bit-rate', '16000000', '--time-limit', '170', '/sdcard/promo.mp4'],
                   stdout=sp.DEVNULL, stderr=sp.DEVNULL)
    REC0 = time.monotonic()
    log('screen recording started')


def rec_stop():
    sh('pkill -INT screenrecord', check=False)
    try:
        if REC is not None:
            REC.wait(timeout=30)
    except Exception:
        pass
    time.sleep(2)
    adb('pull', '/sdcard/promo.mp4', os.path.join(OUT, 'promo.mp4'), check=True)
    log('recording pulled: ' + os.path.join(OUT, 'promo.mp4'))


def back_to_app():
    """Recover to a known state: the main screen, scrolled to the top."""
    sh('am force-stop ' + PKG, check=False)
    time.sleep(1.0)
    sh('am start -n ' + ACT, check=False)
    time.sleep(3.0)
    scroll_top()


def clear_anr():
    """Dismiss the emulator's 'isn't responding' dialog before it eats a beat."""
    d = dump()
    for lbl in ('Wait', 'Close app'):
        n = find(d, lbl)
        if n is not None:
            tapn(n)
            time.sleep(2.0)
            return True
    return False


def centers():
    out = {}
    for n in dump().iter('node'):
        t = (n.get('text') or '').strip()
        if t and t not in out:
            try:
                out[t] = center(n)
            except Exception:
                pass
    return out


def texts():
    out = []
    for n in dump().iter('node'):
        t = (n.get('text') or '').strip()
        if t:
            out.append(t)
    return out


def note(tag):
    """Log every visible string at a beat, so the edit can be built from facts."""
    log('TEXTS %s: %s' % (tag, ' | '.join(texts())[:600]))


def run():
    log(adb('install', '-r', APK, check=True).strip())
    log('versionName: ' + sh('dumpsys package %s | grep -m1 versionName' % PKG, check=False).strip())
    log('versionCode: ' + sh('dumpsys package %s | grep -m1 versionCode' % PKG, check=False).strip())
    sh('pm clear ' + PKG, check=False)
    sh('pm grant %s android.permission.POST_NOTIFICATIONS' % PKG, check=False)
    sh('appops set %s USE_FULL_SCREEN_INTENT allow' % PKG, check=False)
    sh('cmd deviceidle whitelist +' + PKG, check=False)
    sh('settings put system screen_off_timeout 1800000', check=False)
    sh('settings put global hide_error_dialogs 1', check=False)
    sh('settings put secure anr_show_background 0', check=False)
    sh('wm size %dx%d' % (W, H), check=False)
    sh('wm density 420', check=False)
    time.sleep(1.5)

    chime = os.path.join(OUT, 'calm.wav')
    write_chime(chime)
    adb('push', chime, '/sdcard/Download/calm.wav', check=False)
    sh('am broadcast -a android.intent.action.MEDIA_SCANNER_SCAN_FILE -d file:///sdcard/Download/calm.wav', check=False)
    time.sleep(1.2)

    for _ in range(4):
        sh('am start -n ' + ACT, check=False)
        time.sleep(6.0)
        clear_anr()
        if find(dump(), '\u0627\u062d\u0633\u0628 \u0623\u0648\u0642\u0627\u062a', contains=True) is not None:
            break
    clear_anr()
    time.sleep(1.5)
    note('main-pre')
    rec_start()
    time.sleep(3.2)
    mark('main')

    C = {}
    for _ in range(5):
        clear_anr()
        C = centers()
        if '\u0633\u0627\u0639\u0629 +' in C:
            break
        log('app not on screen yet, retrying the map')
        time.sleep(1.8)
    log('coords: ' + ' | '.join('%s=%s' % (k, v) for k, v in C.items())[:400])

    def tap_lbl(lbl):
        pt = C.get(lbl)
        if pt is None:
            for k, v in C.items():
                if k.startswith(lbl) or lbl.startswith(k):
                    pt = v
                    break
        if pt is None:
            raise RuntimeError('no coordinates for ' + lbl)
        sh('input tap %d %d' % (pt[0], pt[1]))
        log('tap %r at %d,%d' % (lbl, pt[0], pt[1]))

    # clock input
    for _ in range(2):
        tap_lbl('\u0633\u0627\u0639\u0629 +'); time.sleep(0.9)
    for _ in range(3):
        tap_lbl('\u062f\u0642\u064a\u0642\u0629 +'); time.sleep(0.9)
    time.sleep(1.2)
    mark('clock_input')
    note('clock_input')

    # sleep-in-N quick choices
    for lbl in ('\u0628\u0639\u062f 10 \u062f\u0642\u0627\u064a\u0642', '\u0628\u0639\u062f \u0631\u0628\u0639 \u0633\u0627\u0639\u0629', '\u0628\u0639\u062f \u0646\u0635 \u0633\u0627\u0639\u0629'):
        try:
            tap_lbl(lbl); time.sleep(1.6)
        except Exception:
            log('missing quick button ' + lbl)
    mark('quick_picks')
    note('quick_picks')

    # the -5 / +5 stepper
    C = centers()
    minus = ('-5', C.get('-5 \u062f\u0642\u0627\u064a\u0642'))
    plus = ('+5', C.get('+5 \u062f\u0642\u0627\u064a\u0642'))
    log('stepper minus=%r plus=%r' % (minus[1], plus[1]))
    for _ in range(2):
        if minus[1]:
            sh('input tap %d %d' % minus[1]); time.sleep(0.8)
    time.sleep(0.8)
    for _ in range(2):
        if plus[1]:
            sh('input tap %d %d' % plus[1]); time.sleep(0.8)
    time.sleep(1.2)
    mark('nap_stepper')
    note('nap_stepper')

    # the full ladder
    try:
        sh('input swipe %d %d %d %d 380' % (W // 2, 700, W // 2, 1650), check=False)
        time.sleep(1.2)
        nb = find(dump(), '\u0627\u062d\u0633\u0628', contains=True)
        if nb is None:
            tap_lbl('\u0627\u062d\u0633\u0628 \u0623\u0648\u0642\u0627\u062a \u0627\u0644\u0635\u062d\u064a\u0627\u0646')
        else:
            tapn(nb)
    except Exception:
        log('ladder open failed:\n' + traceback.format_exc())
    time.sleep(2.6)
    mark('ladder_top')
    note('ladder_top')
    for i in range(3):
        sh('input swipe %d %d %d %d 420' % (W // 2, 1500, W // 2, 480), check=False)
        time.sleep(1.6)
        mark('ladder_%d' % (i + 1))
        note('ladder_%d' % (i + 1))
    time.sleep(0.8)

    # pick a rung -> confirmation card
    try:
        for lbl in ('\u062f\u0648\u0631\u062a\u064a\u0646', '\u062f\u0648\u0631\u0629 \u0648\u0627\u062d\u062f\u0629'):
            n = find(dump(), lbl)
            if n is not None:
                tapn(n); time.sleep(2.8); mark('confirmed'); note('confirmed'); break
    except Exception:
        log('confirm step failed:\n' + traceback.format_exc())
    time.sleep(1.0)
    sh('input keyevent 4', check=False)
    time.sleep(1.2)
    mark('back_main')
    note('back_main')

    # ringtone
    try:
        tapn(scroll_down_to('\u062a\u063a\u064a\u064a\u0631'))
        time.sleep(1.8)
        mark('tone_dialog')
        note('tone_dialog')
        for _ in range(3):
            sh('input swipe %d %d %d %d 420' % (W // 2, 1100, W // 2, 380), check=False)
            time.sleep(0.8)
        mark('tone_phone_row')
        for _ in range(3):
            sh('input swipe %d %d %d %d 380' % (W // 2, 380, W // 2, 1100), check=False)
            time.sleep(0.6)
        items = [n for n in dump().iter('node') if (n.get('resource-id') or '') == 'android:id/text1']
        if items:
            tapn(items[0]); time.sleep(2.0)
        mark('tone_picked')
    except Exception:
        log('tone step failed:\n' + traceback.format_exc())

    # the ring and the mission
    back_to_app()
    try:
        tapn(scroll_down_to('\u062c\u0631\u0651\u0628', tries=8))
    except Exception:
        log('try button not found')
    time.sleep(1.3)
    mark('try_toast')
    sh('input keyevent 26', check=False)
    time.sleep(1.0)
    mark('screen_off')
    wait('\u062d\u0644 \u0627\u0644\u0645\u0633\u0623\u0644\u0629', 70, contains=True)
    time.sleep(2.5)
    mark('alarm_up')
    note('alarm_up')
    sh('input keyevent 224', check=False)
    time.sleep(0.8)
    text = by_id(dump(), 'equation').get('text')
    ans = equation_answer(text)
    log('mission %s (answer %d)' % (text, ans))
    type_answer(ans + 1)
    tapn(wait('\u062a\u0623\u0643\u064a\u062f'))
    time.sleep(2.8)
    mark('wrong_answer')
    text2 = by_id(dump(), 'equation').get('text')
    ans2 = equation_answer(text2)
    log('second mission %s (answer %d)' % (text2, ans2))
    type_answer(ans2)
    tapn(wait('\u062a\u0623\u0643\u064a\u062f'))
    time.sleep(1.4)
    mark('solved')
    note('solved')
    time.sleep(3.0)
    mark('after_solved')
    note('after_solved')
    sh('am start -n ' + ACT, check=False)
    time.sleep(2.4)
    scroll_top()
    time.sleep(2.0)
    mark('end')
    rec_stop()


if __name__ == '__main__':
    try:
        run()
        log('DONE')
    except Exception:
        log('FAILED\n' + traceback.format_exc())
        try:
            rec_stop()
        except Exception:
            pass
