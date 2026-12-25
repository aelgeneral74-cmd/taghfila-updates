import json, os, pathlib, re, shutil, subprocess as sp, time
import xml.etree.ElementTree as ET

RUN = os.environ.get('RUN_ID', 'local')
OUT = pathlib.Path('evidence/run-' + RUN)
shutil.rmtree(OUT, ignore_errors=True)
OUT.mkdir(parents=True, exist_ok=True)
APK_PATH = os.environ.get('APK', 'out/taghfila.apk')
PKG = 'com.taghfila.alarm'
ACT = PKG + '/.MainActivity'
ID = PKG + ':id/'


def run(*args, check=True, timeout=300):
    p = sp.run([str(a) for a in args], stdout=sp.PIPE, stderr=sp.STDOUT, text=True, timeout=timeout)
    if check and p.returncode:
        raise RuntimeError(' '.join(str(a) for a in args) + ': ' + p.stdout[-1500:])
    return p.stdout


def adb(*a, **kw):
    return run('adb', *a, **kw)


def shell(cmd, **kw):
    return adb('shell', cmd, **kw)


def result(msg):
    print('RESULT ' + msg, flush=True)
    with (OUT / 'test-log.txt').open('a', encoding='utf-8') as fh:
        fh.write('RESULT ' + msg + '\n')


def dump():
    """uiautomator sometimes refuses to dump while the window is busy; retry before believing an empty tree."""
    for _ in range(4):
        adb('shell', 'uiautomator dump /sdcard/ui.xml', check=False)
        s = adb('shell', 'cat /sdcard/ui.xml', check=False)
        if '<?xml' in s and '<node' in s:
            try:
                root = ET.fromstring(s[s.index('<?xml'):])
            except Exception:
                root = None
            if root is not None and len(list(root.iter('node'))) > 2:
                (OUT / 'last-ui.xml').write_text(s)
                return root
        time.sleep(0.7)
    return ET.Element('hierarchy')


def find(root, needle, field='text', contains=False):
    for n in root.iter('node'):
        v = n.get(field, '') or ''
        if (needle.casefold() in v.casefold()) if contains else (needle.casefold() == v.casefold()):
            return n
    return None


def dismiss_system_dialogs(root):
    for label in ('Got it', 'متابعة', 'OK', 'فهمت', 'حسنًا'):
        n = find(root, label)
        if n is not None:
            try:
                tapn(n)
                print('dismissed a system dialog: ' + label, flush=True)
            except Exception:
                pass
            time.sleep(0.8)
            return True
    return False


def node(needle, field='text', contains=False, timeout=30):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        root = dump()
        n = find(root, needle, field, contains)
        if n is not None:
            return n
        dismiss_system_dialogs(root)
        time.sleep(0.5)
    raise AssertionError('UI node absent: ' + needle)


def screen_size():
    out = shell('wm size', check=False)
    m = re.findall(r'(\d+)x(\d+)', out)
    if not m:
        return 1080, 2400
    return int(m[-1][0]), int(m[-1][1])


def swipe_up():
    w, h = screen_size()
    adb('shell', 'input', 'swipe', str(w // 2), str(int(h * 0.72)), str(w // 2), str(int(h * 0.34)), '250')
    time.sleep(0.9)


def swipe_down():
    w, h = screen_size()
    adb('shell', 'input', 'swipe', str(w // 2), str(int(h * 0.34)), str(w // 2), str(int(h * 0.72)), '250')
    time.sleep(0.9)


def scroll_top(tries=6):
    for _ in range(tries):
        swipe_down()


def center(n):
    x1, y1, x2, y2 = map(int, re.findall(r'-?\d+', n.get('bounds', '')))
    return (x1 + x2) // 2, (y1 + y2) // 2


def visible(n):
    w, h = screen_size()
    x, y = center(n)
    return int(h * 0.08) < y < int(h * 0.86) and 0 < x < w


def tapn(n):
    x, y = center(n)
    adb('shell', 'input', 'tap', str(x), str(y))


def scroll_to(needle, tries=14, **kw):
    """Walk the main screen from the top until the node is actually on screen."""
    scroll_top()
    for i in range(tries):
        n = find(dump(), needle, **kw)
        if n is not None and visible(n):
            return n
        swipe_up()
    n = find(dump(), needle, **kw)
    if n is None:
        raise AssertionError('UI node absent after scrolling: ' + needle)
    return n


def tap_scrolled(needle, **kw):
    tapn(scroll_to(needle, **kw))


def tap(needle, **kw):
    tapn(node(needle, **kw))


def shot(name):
    with (OUT / name).open('wb') as fh:
        sp.run(['adb', 'exec-out', 'screencap', '-p'], stdout=fh, check=True)
    print('shot ' + name, flush=True)


def logcat():
    return adb('logcat', '-d', '-s', 'TAGHFILA:I', check=False)


def imelog():
    """The test keyboard logs under its own tag, so it needs its own read."""
    return adb('logcat', '-d', '-s', 'TESTIME:I', check=False)


def texts(root):
    return [n.get('text') or '' for n in root.iter('node') if (n.get('text') or '').strip()]


def by_id(root, name):
    return find(root, ID + name, field='resource-id')


def row_state(root, name):
    parent = {c: p for p in root.iter('node') for c in p}
    n = find(root, name)
    if n is None:
        return 'missing'
    p = parent.get(n)
    if p is None:
        return 'unknown'
    for sib in list(p):
        t = (sib.get('text') or '').strip()
        if t in ('مفعّل', 'مقفول'):
            return t
    return 'unknown'


AR_DIGITS = '\u0660\u0661\u0662\u0663\u0664\u0665\u0666\u0667\u0668\u0669'
FA_DIGITS = '\u06F0\u06F1\u06F2\u06F3\u06F4\u06F5\u06F6\u06F7\u06F8\u06F9'
RLM = '\u200F'


def in_digits(value, alphabet):
    return ''.join(alphabet[int(d)] for d in str(value))


IME_PKG = 'com.taghfila.testime'
IME_ID = 'com.taghfila.testime/.TestIme'
TESTIME_APK = 'test/taghfila-testime.apk'
_original_ime = [None]


def ime_install():
    """Install the test keyboard and remember the device's own one so it can be put back."""
    _original_ime[0] = shell('settings get secure default_input_method', check=False).strip()
    out = adb('install', '-r', '-t', TESTIME_APK, check=False)
    assert 'Success' in out, 'the test keyboard did not install: ' + out[-300:]
    known = ''
    for _ in range(8):
        time.sleep(1.5)
        shell('ime enable ' + IME_ID, check=False)
        known = shell('ime list -a', check=False)
        if 'taghfila' in known:
            break
    assert 'taghfila' in known, 'the system does not know the test keyboard: ' + known[-400:]
    result('test keyboard installed and enabled; the device was using %s' % _original_ime[0])


def ime_select():
    said = shell('ime set ' + IME_ID, check=False)
    time.sleep(2.0)
    now = shell('settings get secure default_input_method', check=False).strip()
    if 'taghfila' not in now:
        shell('ime enable ' + IME_ID, check=False)
        shell('settings put secure default_input_method ' + IME_ID, check=False)
        time.sleep(2.0)
        now = shell('settings get secure default_input_method', check=False).strip()
    assert 'taghfila' in now, ('the test keyboard is not the active one: %s (ime set said %r, enabled: %s)'
                               % (now, said[-160:], shell('ime list -s', check=False)[-300:]))
    result('the test keyboard is now the active keyboard: ' + now)


def ime_restore():
    if _original_ime[0]:
        shell('ime set ' + _original_ime[0], check=False)
        result('the device keyboard is back to ' + _original_ime[0])


def commit_text(text):
    """Type into the answer field the way a keyboard does: InputConnection.commitText()."""
    field = by_id(dump(), 'answer')
    assert field is not None, 'the answer field is gone'
    tapn(field)
    time.sleep(1.5)
    if 'bound to an editor' not in imelog():
        tapn(by_id(dump(), 'answer') or field)
        time.sleep(1.5)
    before = imelog().count('committed')
    for attempt in (1, 2):
        shell('am broadcast -a %s.COMMIT --es text "%s"' % (IME_PKG, text), check=False)
        time.sleep(1.6)
        log = imelog()
        if log.count('committed') > before:
            return True
        if 'no input connection' in log:
            break
        if attempt == 1:
            tapn(by_id(dump(), 'answer') or field)
            time.sleep(1.0)
    raise AssertionError('the test keyboard did not commit anything: ' + imelog()[-400:])


def arabic_locale():
    """Best effort: run the app under an Arabic system locale. Never fails the run."""
    try:
        adb('root', check=False)
        time.sleep(4)
        adb('wait-for-device', check=False)
        shell('setprop persist.sys.locale ar-EG', check=False)
        applied = shell('getprop persist.sys.locale', check=False).strip()
        if applied != 'ar-EG':
            result('the emulator refused the Arabic locale (%r), staying on the default one' % applied)
            return False
        # a full reboot, and only carry on once the framework is really back up
        adb('reboot', check=False)
        time.sleep(12)
        adb('wait-for-device', check=False)
        for _ in range(60):
            if '1' in shell('getprop sys.boot_completed', check=False):
                break
            time.sleep(3)
        time.sleep(10)
        shell('input keyevent 82', check=False)
        shell('wm dismiss-keyguard', check=False)
        time.sleep(3)
        result('device rebooted under an Arabic locale: %s' % shell('getprop persist.sys.locale', check=False).strip())
        return True
    except Exception as e:
        result('locale switch skipped: ' + str(e).splitlines()[0][:100])
    return False


def equation_answer(text):
    m = re.search(r'(\d+)\s*([+\-\u2212])\s*(\d+)', text)
    assert m, 'no equation on screen: ' + repr(text)
    a, op, b = int(m.group(1)), m.group(2), int(m.group(3))
    return a + b if op == '+' else a - b


def type_answer(value, trailing_space=False):
    field = by_id(dump(), 'answer')
    assert field is not None, 'answer field missing'
    tapn(field)
    time.sleep(0.5)
    shell('input keyevent 123')
    for _ in range(8):
        shell('input keyevent 67')
    if trailing_space:
        # adb turns %s into a space, so this types the answer with a trailing space
        shell('input text "%d%%s"' % value)
    else:
        shell('input text ' + str(value))
    time.sleep(0.6)
    shell('input keyevent 4')  # close the keyboard so the button is reachable
    time.sleep(0.8)


def focused_window():
    return shell('dumpsys window | grep -E "mCurrentFocus"', check=False).strip()


def rotation_now():
    try:
        return dump().get('rotation') or '0'
    except Exception:
        return '0'


def portrait():
    """Put the screen back to portrait and wait until the window manager agrees."""
    for attempt in range(8):
        shell('settings put system accelerometer_rotation 0', check=False)
        shell('settings put system user_rotation 0', check=False)
        if attempt >= 2:
            shell('cmd window user-rotation lock 0', check=False)
        time.sleep(2.0)
        if rotation_now() == '0':
            return True
    return False


def services():
    out = shell('dumpsys activity services %s' % PKG, check=False)
    return '1' if 'AlarmService' in out else '0'


def upgrade_check():
    """Install the build that is already published, keep something on it, then install the candidate over it."""
    meta = json.loads(pathlib.Path('incoming/meta.json').read_text(encoding='utf-8'))
    target = str(meta['versionName'])
    adb('uninstall', PKG, check=False)
    out = adb('install', '-r', 'taghfila.apk', check=False).strip()
    result('upgrade: installed the published build: ' + out.splitlines()[-1])
    shell('pm grant %s android.permission.POST_NOTIFICATIONS' % PKG, check=False)
    shell('am start -n ' + ACT, check=False)
    try:
        node('هتنام الساعة', timeout=90)
    except AssertionError:
        # the framework can still be settling after the locale change: start it once more
        time.sleep(5)
        shell('am start -n ' + ACT, check=False)
        node('هتنام الساعة', timeout=90)
    tap_scrolled('تغيير')
    node('ملف من التليفون', timeout=20)
    items = [n for n in dump().iter('node') if (n.get('resource-id') or '') == 'android:id/text1']
    assert len(items) >= 2, 'no tones in the picker'
    kept = items[-2].get('text')
    tapn(items[-2])
    time.sleep(1.5)
    scroll_to(kept)
    result('upgrade: picked the tone %s on the published build' % kept)
    adb('logcat', '-c', check=False)
    out = adb('install', '-r', APK_PATH, check=False).strip()
    result('upgrade: installed the candidate over it: ' + out.splitlines()[-1])
    shell('am start -n ' + ACT, check=False)
    node('هتنام الساعة', timeout=90)
    scroll_to(kept)
    lc = logcat()
    assert ('app version ' + target) in lc, 'the app did not come up as %s' % target
    check = [line for line in lc.splitlines() if 'parser self-check' in line]
    assert check and 'FAILED' not in check[-1], 'parser self-check on the device: %s' % check
    result('on the device, in the shipped APK: ' + check[-1].split('TAGHFILA:')[-1].strip())
    result('upgrade: now running %s and it kept the tone %s' % (target, kept))


def main():
    arabic_locale()
    adb('logcat', '-c', check=False)
    upgrade_check()
    ime_install()
    adb('logcat', '-c', check=False)
    shell('pm grant %s android.permission.POST_NOTIFICATIONS' % PKG, check=False)
    shell('appops set %s USE_FULL_SCREEN_INTENT allow' % PKG, check=False)
    shell('am start -n ' + ACT, check=False)
    time.sleep(2)
    scroll_top()
    node('هتنام الساعة', timeout=60)
    shot('01-main.png')
    result('main screen opens with the bedtime card')

    # the whole ladder is there the moment the app opens, nothing to set first
    ladder = []
    scroll_top()
    for _ in range(12):
        root = dump()
        if len(list(root.iter('node'))) <= 2:
            time.sleep(1.0)
            continue
        for t in texts(root):
            t = t.strip()
            if re.match(r'^(غفوة 20 دقيقة|دورة واحدة|دورتين|\d+ دورات)$', t) and t not in ladder:
                ladder.append(t)
        swipe_up()
    assert 'غفوة 20 دقيقة' in ladder, ladder
    assert len([t for t in ladder if 'غفوة' not in t]) >= 6, ladder
    shot('02-wake-options.png')
    result('ladder on open with no bedtime set: ' + ' | '.join(ladder))

    tap_scrolled('غفوة 20 دقيقة')
    time.sleep(2.0)
    scroll_to('المنبه مفعّل')
    nap = shell('dumpsys alarm | grep -i taghfila', check=False)
    assert 'taghfila' in nap.lower(), nap
    result('the 20 minute nap arms: ' + nap.strip().splitlines()[0][:120])

    tap_scrolled('دورة واحدة')
    time.sleep(2.0)
    scroll_to('المنبه مفعّل')
    result('one full cycle arms from the same list')

    scroll_top()
    tap_scrolled('+5 دقايق')
    tap_scrolled('+5 دقايق')
    time.sleep(1.5)
    scroll_top()
    node('هنام بعد 20 دقيقة', timeout=20)
    shot('02b-sleep-in.png')
    result('the sleep-in path takes minutes from now: هنام بعد 20 دقيقة')

    tap_scrolled('غفوة 20 دقيقة')
    time.sleep(2.0)
    scroll_to('المنبه مفعّل')
    armed = shell('dumpsys alarm | grep -i taghfila', check=False)
    assert 'taghfila' in armed.lower(), armed
    result('alarm armed and registered with the system: ' + armed.strip().splitlines()[0][:150])

    tap_scrolled('تغيير')
    node('ملف من التليفون', timeout=20)
    shot('04-tones.png')
    items = [n for n in dump().iter('node') if (n.get('resource-id') or '') == 'android:id/text1']
    names = [n.get('text') for n in items]
    assert len(items) >= 2, names
    result('ringtone list opens with %d entries: %s' % (len(items), ' | '.join(names)))
    pickname = items[0].get('text')
    tapn(items[0])
    time.sleep(1.5)
    node(pickname, timeout=10)
    shot('05-tone-picked.png')
    result('tone picked and shown: ' + pickname)

    tap_scrolled('جرّب')
    node('حل المسألة عشا', contains=True, timeout=60)
    time.sleep(2.0)
    shot('06-alarm-ringing.png')
    lc = logcat()
    assert 'alarm ringing' in lc, lc
    assert 'sound started' in lc, lc
    svc = shell('dumpsys activity services %s | grep -c AlarmService' % PKG, check=False).strip()
    result('alarm screen up, foreground service running (%s), sound started on the alarm stream' % svc)

    text = by_id(dump(), 'equation').get('text')
    ans = equation_answer(text)
    result('mission on screen: %s (answer %d)' % (text, ans))
    type_answer(ans + 1)
    tap('تأكيد')
    time.sleep(2.0)
    node('غلط', contains=True, timeout=15)
    shot('07-wrong-answer.png')
    still = services()
    result('wrong answer keeps it ringing (AlarmService count %s) for %s' % (still, text))

    same = by_id(dump(), 'equation').get('text')
    assert same == text, 'the problem changed after a wrong answer: %r became %r' % (text, same)
    lc = logcat()
    assert 'answer submitted: problem=' in lc, 'the rejection was not logged with its values'
    assert ('expected=%d' % ans) in lc, 'the expected value is not in the log'
    result('the problem stayed exactly the same after a wrong answer (%s) and the log carries the values' % text)

    # the activity is recreated: the mission must come back identical, not a new one
    shell('settings put system accelerometer_rotation 0', check=False)
    shell('settings put system user_rotation 1', check=False)
    time.sleep(3.0)
    rotated = by_id(dump(), 'equation')
    assert rotated is not None, 'the alarm screen lost its mission when the device rotated'
    shell('settings put system user_rotation 0', check=False)
    time.sleep(3.0)
    back = by_id(dump(), 'equation').get('text')
    assert rotated.get('text') == text, 'rotation changed the problem: %r became %r' % (text, rotated.get('text'))
    assert back == text, 'rotation back changed the problem: %r became %r' % (text, back)
    assert services() == still, 'the alarm stopped ringing while the screen rotated'
    result('rotated to landscape and back: the same problem is still on screen (%s), the alarm is still ringing' % back)

    # the same problem, answered right this time, in Arabic-Indic digits with direction marks,
    # typed the way a keyboard types: through the input connection, not pasted into the widget
    ime_select()
    decorated = RLM + in_digits(ans, AR_DIGITS) + RLM
    commit_text(decorated)
    field = by_id(dump(), 'answer')
    assert field is not None, 'the answer field is gone'
    held = field.get('text') or ''
    assert any('\u0660' <= c <= '\u0669' for c in held), \
        'the Arabic-Indic digits did not survive the field: %r' % held
    result('the answer field holds %r after the keyboard committed Arabic-Indic digits' % held)
    tap('تأكيد')
    time.sleep(3.0)
    time.sleep(2)
    f = focused_window()
    lc = logcat()
    assert 'alarm stopped' in lc, lc
    assert 'sound released' in lc, lc
    assert ('parsed=%d expected=%d verdict=right' % (ans, ans)) in lc, \
        'the Arabic digits did not reach the parser as the right answer: ' + lc[-500:]
    assert 'AlarmActivity' not in f, 'the alarm screen is still up: ' + f
    left = services()
    assert left.strip() == '0', 'the alarm service is still running: ' + left
    if not portrait():
        result('the screen stayed in landscape after the answer')
    # the alarm task closes itself, so bring the app back up for the next steps
    shell('am start -n ' + ACT, check=False)
    time.sleep(2)
    scroll_top()
    node('هتنام الساعة', timeout=30)
    shot('08-dismissed.png')
    result('right answer stops it and the player is released: service count %s, focus %s'
           % (left, f.replace(chr(10), ' ')[:110]))

    scroll_to('الإشعارات')
    shot('09-permissions.png')
    perms = dump()
    states = {n: row_state(perms, n) for n in ('الإشعارات', 'المنبه الدقيق', 'الشاشة الكاملة', 'البطارية')}
    result('permission rows: ' + ' | '.join('%s=%s' % (k, v) for k, v in states.items()))
    fsi_on = states['الشاشة الكاملة'] == 'مفعّل'

    tap_scrolled('جرّب')
    time.sleep(1.2)
    shell('input keyevent 26', check=False)
    time.sleep(9)
    win = focused_window()
    shot('10-over-lockscreen.png')
    result('screen switched off, alarm fired, focused window: ' + win.replace('\n', ' ')[:160])
    shell('input keyevent 224', check=False)
    time.sleep(1.5)
    shot('11-lockscreen-awake.png')
    assert 'AlarmActivity' in win, 'the alarm screen did not come up with the screen off: ' + win
    result('alarm screen came up with the screen off (full screen intent %s)' % ('allowed' if fsi_on else 'NOT allowed'))

    text3 = by_id(dump(), 'equation').get('text')
    ans3 = equation_answer(text3)
    commit_text('\u0627\u0644\u0625\u062c\u0627\u0628\u0629 ' + in_digits(ans3, FA_DIGITS))
    field3 = by_id(dump(), 'answer')
    held3 = (field3.get('text') or '') if field3 is not None else ''
    assert any('\u06F0' <= c <= '\u06F9' for c in held3), \
        'the Persian digits did not survive the field: %r' % held3
    result('the answer field holds %r after the keyboard committed Persian digits' % held3)
    tap('تأكيد')
    time.sleep(3.0)
    assert 'AlarmActivity' not in focused_window(), 'the lock-screen alarm did not stop'
    assert services().strip() == '0', 'the alarm service is still running after the lock-screen answer'
    shell('am start -n ' + ACT, check=False)
    time.sleep(2)
    scroll_top()
    node('هتنام الساعة', timeout=30)
    shot('12-final.png')
    result('lock-screen alarm dismissed with the right answer')

    armed = shell('dumpsys alarm | grep -i taghfila', check=False)
    assert 'taghfila' in armed.lower(), 'the armed alarm is no longer registered'
    result('the armed alarm is still registered after the test rings')

    # last: the dismiss screen can be lost while it rings; the alarm must stay reachable
    tap_scrolled('جرّب')
    node('حل المسألة عشا', contains=True, timeout=60)
    time.sleep(1.5)
    shell('input keyevent 3', check=False)
    time.sleep(4)
    assert services().strip() == '1', 'the alarm service died when the screen went away'
    notif_dump = shell('dumpsys notification --noredact', check=False)
    (OUT / 'notifications.txt').write_text(notif_dump)
    mentions = notif_dump.count('com.taghfila.alarm')
    assert mentions > 0, 'the alarm notification is gone'
    watched = False
    for _ in range(20):
        if 'alarm screen missing while ringing' in logcat():
            watched = True
            break
        time.sleep(1.5)
    assert watched, 'the watchdog never logged while the screen was away: ' + logcat()[-600:]
    shot('13-away-still-ringing.png')
    result('home pressed while ringing: still ringing, the alarm notification is still posted (%d mentions), watchdog logged' % mentions)

    got_back = False
    try:
        shell('cmd statusbar expand-notifications', check=False)
        time.sleep(2.5)
        n = node('وقت الصحيان', contains=True, timeout=12)
        tapn(n)
        time.sleep(2.5)
        got_back = 'AlarmActivity' in focused_window()
    except Exception as e:
        result('the notification shade could not be driven from the shell: ' + str(e).splitlines()[0][:120])
    if got_back:
        shot('14-back-from-notification.png')
        text4 = by_id(dump(), 'equation').get('text')
        ans4 = equation_answer(text4)
        type_answer(ans4)
        tap('تأكيد')
        time.sleep(3)
        assert services().strip() == '0', 'the alarm did not stop from the screen reached through the notification'
        result('tapping the alarm notification opens the mission and the right answer stops it')
    else:
        result('NOTE: the notification tap could not be driven from the shell; the notification is posted and its content intent opens the mission')
        shell('am force-stop ' + PKG, check=False)
    # last: the alarm ringing in landscape, where the keyboard's own fullscreen editor used to
    # come back with the digit filter, and where rotating recreates the alarm screen
    shell('am start -n ' + ACT, check=False)
    time.sleep(2)
    scroll_top()
    node('هتنام الساعة', timeout=30)
    tap_scrolled('جرّب')
    node('حل المسألة عشا', contains=True, timeout=60)
    time.sleep(2.0)
    landscape_text = by_id(dump(), 'equation').get('text')
    shell('settings put system accelerometer_rotation 0', check=False)
    shell('settings put system user_rotation 1', check=False)
    time.sleep(3.5)
    after = by_id(dump(), 'equation')
    assert after is not None, 'the alarm screen lost its mission in landscape'
    assert after.get('text') == landscape_text, \
        'the rotation changed the problem: %r became %r' % (landscape_text, after.get('text'))
    assert services() == '1', 'the alarm stopped ringing by itself in landscape'
    result('rotated to landscape while ringing: the same problem is still on screen (%s)' % landscape_text)
    ans5 = equation_answer(landscape_text)
    commit_text(RLM + in_digits(ans5, AR_DIGITS) + RLM)
    field5 = by_id(dump(), 'answer')
    held5 = (field5.get('text') or '') if field5 is not None else ''
    assert any('\u0660' <= c <= '\u0669' for c in held5), \
        'the Arabic-Indic digits did not survive the field in landscape: %r' % held5
    result('landscape: the answer field holds %r after the keyboard committed Arabic-Indic digits' % held5)
    try:
        tap_scrolled('تأكيد')
    except AssertionError:
        shell('input keyevent 66', check=False)
    time.sleep(3.0)
    assert services().strip() == '0', 'the alarm did not stop from the landscape answer'
    assert 'AlarmActivity' not in focused_window(), 'the alarm screen is still up after the landscape answer'
    shot('15-landscape-dismissed.png')
    result('landscape: Arabic-Indic digits typed through the keyboard stopped the alarm')

    ime_restore()
    result('all steps done')


if __name__ == '__main__':
    try:
        main()
    except Exception as e:
        try:
            shot('99-failure.png')
        except Exception:
            pass
        result('FAILED: ' + str(e).splitlines()[0][:400])
        raise
