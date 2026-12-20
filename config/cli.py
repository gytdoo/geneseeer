"""The geneseeer command: run and manage the app.

    geneseeer                 start it: the server in a terminal, or the tray icon when double-clicked on a desktop
    geneseeer serve           run the server in this terminal until stopped
    geneseeer tray            run the tray icon: starts the server if needed; open, restart or shut down from its menu
    geneseeer status          show whether the server is running and its addresses
    geneseeer service         print a systemd service that starts the server on boot, with install steps
    geneseeer stop | restart  stop or restart the running server
    geneseeer login NAME      create an account or reset its password (--admin to make it an admin)
    geneseeer update          install the latest release from the update address (--check: only report; --yes: do not ask)
    geneseeer backup          create a backup now
    geneseeer restore FILE    restore a backup: a downloaded .zip, a bare db.sqlite3, a backup folder, or the name of one of this installation's backups (--with-settings: also its server settings)
    geneseeer map export BUILDING FILE | map import FILE [--replace]   export or import a building as a map file
    geneseeer catalog export FILE | catalog import FILE       export or import the models and their pictures
    geneseeer dev             developer mode: local only, reloads when the code changes
    geneseeer test            run the automated tests
    geneseeer manage ...      any other Django management command (makemigrations, shell)
    geneseeer setup           install or update the libraries (automatic on first run)
    geneseeer version         show the version
    geneseeer licenses        the software Geneseeer is built on, and its terms
"""
import argparse
import getpass
import json
import logging
import logging.handlers
import os
import shlex
import signal
import sys
import threading
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from . import BUILD, VERSION, hosting


def django():
    os.environ['DJANGO_SETTINGS_MODULE'] = 'config.settings'       # (this app's own, whatever the environment names)
    import django as dj
    dj.setup()


def fail(message, code=1):
    print(f'geneseeer: {message}', file=sys.stderr)
    sys.exit(code)


CANNOT_START = 78           # how the server leaves when starting again would end the same way: nothing is to try it again


def started_by_systemd():
    """How a copy installed as the system service (hosting.the_service) is started: by systemd, as after a reboot. A
    server started any other way beside it would hold its data folder, and the service could not start (78). One that
    systemd gave up on, as it was started too often in a short time, is let go of that first."""
    start = f'sudo systemctl start {hosting.UNIT.stem}'
    return f'sudo systemctl reset-failed {hosting.UNIT.stem} && {start}' if hosting.service_state()[1] == 'start-limit-hit' else start


def service_trouble():
    """What is wrong with the system service, as a clause ('' where nothing is): systemd gave up starting it, or it failed."""
    state, result = hosting.service_state()
    if result == 'start-limit-hit':
        return 'systemd gave up starting it, as it was started too often in a short time'
    return f'it failed (journalctl -u {hosting.UNIT.stem} says why)' if state == 'failed' else ''


def record(text):
    """A line in the activity log for something done with the command rather than from a page. Its time is the copy's
    own (the time zone on the Server page, which the server's lines are written in), not the machine's: a command that
    never sets Django up, as update does not, would stamp its line hours off on a machine kept in another zone."""
    from zoneinfo import ZoneInfo
    try:
        zone = ZoneInfo(((hosting.running() or {}).get('using') or {}).get('timezone') or hosting.load()['timezone'])
    except Exception:                   # (a zone this machine does not know: its own clock instead)
        zone = None
    try:
        with open(hosting.DATA / 'geneseeer.log', 'a', encoding='utf-8') as log:
            log.write(f'{datetime.now(zone):%Y-%m-%d %H:%M:%S} [server] {getpass.getuser()}, on the server: {text}\n')      # (as security.LINE writes a line)
    except OSError:
        pass


@contextmanager
def logged():
    """While a command works on the data with no server running (bringing it up to date, restoring a backup, Django's
    migrate): what it logs goes to the activity log, geneseeer.log, in the server's own lines, and a warning or an
    error to the terminal as well, where Python puts one when no log is set up. The update's steps say there what they did (who was moved,
    say), as they do when the server brings the data up to date. Under a server, which logs everything already, or
    where the log cannot be written, nothing changes."""
    root = logging.getLogger()
    if root.handlers:
        yield
        return
    from inventory import security
    try:
        kept = logging.FileHandler(hosting.DATA / 'geneseeer.log', encoding='utf-8')
    except OSError:
        yield
        return
    kept.setFormatter(security.OneLine(security.LINE, datefmt=security.WHEN))
    kept.addFilter(security.with_kind)
    told = logging.StreamHandler()
    told.setLevel(logging.WARNING)
    level = root.level
    root.setLevel(logging.INFO)
    root.addHandler(kept)
    root.addHandler(told)
    try:
        yield
    finally:
        root.removeHandler(kept)
        root.removeHandler(told)
        root.setLevel(level)
        kept.close()


# ---------- the server ----------

def before_migrating():
    """What comes before the data is brought up to this version's steps, wherever that is done (bring_up_to_date, and
    `geneseeer manage migrate` from source): data with steps this version does not know (a newer version's, or a test
    version's from before 1.0) is refused; data about to be changed by this one is backed up first, so that an update
    can be undone."""
    from django.db import connection
    from django.db.migrations.executor import MigrationExecutor

    from inventory import backups
    steps = MigrationExecutor(connection)
    applied = steps.loader.applied_migrations
    if backups.unknown_steps(applied, steps.loader):
        # (Said with the command that does it: this version does not start on that data, so its Backups page cannot be reached.)
        before = max((found.name for found in backups.backups_in(backups.folder()) if found.name.endswith('-before-update')), default='a backup from before the update')
        fail('this data was last used by a version of Geneseeer this one cannot read (a newer one, or a test version from before 1.0). '
             'Run that version, or restore the backup taken before the update, with this one:  '
             + ' '.join(shlex.quote(part) for part in hosting.as_typed()) + f' restore {before}', CANNOT_START)
    if steps.migration_plan(steps.loader.graph.leaf_nodes()) and applied:
        taken = backups.take('before-update')
        logging.getLogger('geneseeer').info('Updating the data to version %s. The previous data is kept in the backup %s.', VERSION, taken.name)


def bring_up_to_date():
    """Bring the data up to this version (what comes first: before_migrating), and on a brand-new copy load what is
    waiting in the data folder's start/ (a catalog of models, map files)."""
    from django.conf import settings
    from django.core.management import call_command

    from inventory import catalog, mapfile
    from inventory.models import Building, DeviceType, Product
    from inventory.pages import count, read_json
    before_migrating()
    call_command('migrate', interactive=False, verbosity=0)
    os.chmod(settings.DATABASES['default']['NAME'], 0o600)          # the data is for this account only
    if not DeviceType.objects.exists():         # a brand-new copy: the usual kinds of device, before any map file adds its own
        DeviceType.add_usual()
    # A brand-new copy starts with whatever was left for it in the data folder's start/: catalog files (models and
    # their pictures) and map files (buildings). Nothing of either is inside the program.
    if not Product.objects.exists():
        for starter in sorted((hosting.DATA / 'start').glob('*.zip')):
            try:
                added, _ = catalog.bring_in(starter)
                print(f'Added {count(added, "model")} from {starter.name}.', flush=True)
            except ValueError as e:
                print(f'Could not use {starter.name}: {e}', flush=True)
    if not Building.objects.exists():
        untraced = []                   # links between sites to buildings not loaded yet: tried again once all are
        for starter in sorted((hosting.DATA / 'start').glob('*.json')):
            try:
                building = mapfile.load_building(read_json(starter.read_text(encoding='utf-8-sig'), most=10 ** 15))       # (its devices' files are named with their sizes, in bytes)
                later = {said for _, _, said in building.untraced}           # (said once all are loaded, of those still untraced then)
                print(f'Loaded {building.name} from {starter.name}.', *(line for line in building.left_out if line not in later), flush=True)
                untraced += [(thing, up, f'{starter.name}: {said}') for thing, up, said in building.untraced]
            except (OSError, ValueError) as e:
                print(f'Could not load {starter.name}: {e}', flush=True)
        left = mapfile.trace(untraced)
        if len(untraced) > len(left):
            traced = len(untraced) - len(left)
            print(f'Traced {traced} link{"" if traced == 1 else "s"} between buildings once all of them were loaded.', flush=True)
        for _, _, said in left:
            print(said, flush=True)


def first_run():
    """As the server starts: the data brought up to date and, where nobody can log in yet (a new copy), its setup
    link made ready. Returns the word that ends the link, or nothing when there is an admin already."""
    from inventory.security import has_admin
    bring_up_to_date()
    if has_admin():
        hosting.end_setup()
        return ''
    return hosting.begin_setup()


def upkeep_forever():
    """What a running server sees to by itself, looking every ten minutes: a backup when one is due, every backup
    verified once a night (backups.verify_all), and once a day the sweeping away of logins that ran out long ago, a look at how long the certificate has left, a touch of
    the binary's unpacked files (the system clears out temporary files nobody has used in a while), and the sweeping
    away of what is over a day old and nobody's: uploads and catalog imports cut short, and pictures and files that
    nothing names any more (backups.sweep), with the copies made of them (pictures.sweep, previews.sweep)."""
    from django.core.management import call_command
    from config import web
    from inventory import backups, catalog, pictures, previews
    log, daily, complained, unverified = logging.getLogger('geneseeer'), 0, 0, 0
    while True:
        try:
            if backups.due():
                backups.take()
            backups.failure.clear()
        except Exception as e:                      # a failed backup must never take the app down
            backups.failure.update(at=time.time(), said=(e.strerror if isinstance(e, OSError) and e.strerror else str(e)) or type(e).__name__)
            if time.time() - complained > 6 * 3600:
                complained = time.time()
                log.error('Backup failed: %s: %s. Retrying every 10 minutes; this message repeats every 6 hours while it fails.', type(e).__name__, e)
        try:
            if backups.night_due():
                backups.verify_all()
        except Exception as e:                      # (nor does verifying them)
            if time.time() - unverified > 6 * 3600:
                unverified = time.time()
                log.error('Verifying the backups failed: %s: %s. Retrying every 10 minutes; this message repeats every 6 hours while it fails.', type(e).__name__, e)
        try:
            for place in backups.places():          # (the backups' files walked ahead of the Backups page: when the server starts and after the night's check, and a new backup's when it is new)
                backups.measure(place)
        except Exception as e:                      # (the page says what is wrong, when it is looked at)
            log.debug('Measuring the backups failed: %s: %s', type(e).__name__, e)
        if time.time() - daily > 24 * 3600:
            daily = time.time()
            try:
                call_command('clearsessions')
                saved = hosting.load()
                left = web.certificate_facts(saved['certificate']).get('days') if saved['certificate'] else None
                if left is not None and left < 14:
                    log.warning('The certificate %s. Replace both files and restart.', 'has expired' if left < 0 else 'expires within a day' if left == 0 else f'expires in {left} day{"" if left == 1 else "s"}')
                for unpacked in Path(getattr(sys, '_MEIPASS', '')).rglob('*') if hosting.FROZEN else []:
                    os.utime(unpacked)
                for left in hosting.uploads().glob('*'):                # an upload that never finished, a file looked at and never loaded
                    if left.is_file() and time.time() - left.stat().st_mtime > 24 * 3600:
                        left.unlink(missing_ok=True)
                catalog.left_behind()                                   # (and what a catalog import cut short left)
                gone, size = backups.sweep()            # pictures and files nothing names any more (a restore leaves them, say)
                pictures.sweep()                        # (and the copies that were shown of pictures now gone)
                previews.sweep()
                if gone:
                    from django.template.defaultfilters import filesizeformat
                    log.info('Deleted %s %s that nothing here named any more (%s), each over a day old. Backups taken while they were in use still have them, where they hold pictures and files.',
                             gone, 'picture or file' if gone == 1 else 'pictures and files', filesizeformat(size).replace('\xa0', ' '))
            except Exception as e:
                log.error('Daily upkeep failed: %s: %s', type(e).__name__, e)
        time.sleep(600)


class Console(logging.StreamHandler):
    """What the server says where it was started. Started by hand, that is someone's terminal. Started as a
    service, it is the system's journal, which other accounts on the machine may be able to read: a setup link
    is whoever-holds-it's way in, so there it is only said where the link is. (geneseeer.log, in the data folder,
    is private to the account that runs the server, and always has it.)"""

    def format(self, record):
        if record.name == hosting.SETUP_LOG and not (hasattr(self.stream, 'isatty') and self.stream.isatty()):
            record = logging.makeLogRecord({**record.__dict__, 'args': (),
                                            'msg': f'Nobody can log in yet: there is no admin account. The setup link is in {hosting.DATA / "geneseeer.log"}'})
        return super().format(record)


def serve(args):
    other = hosting.running()
    if other or not hosting.hold():             # (the second: one that is still starting, and has not said where it is yet)
        fail('already running here' + (f' (process {other["pid"]}, port {other["port"]})' if other else '') + f'. Stop it with: {hosting.command("stop")}', CANNOT_START)
    hosting.run_file().unlink(missing_ok=True)  # (what a server that was killed left behind)
    os.environ['GENESEEER_MODE'] = hosting.MODE = 'server'
    if args.port:
        os.environ['GENESEEER_PORT'] = str(args.port)
        hosting.PORT_FLAG = hosting.RUNNING['port'] = args.port
    django()
    from config import web
    from config.wsgi import application
    from inventory import security
    port = hosting.RUNNING['port']
    # The activity log: one line for each thing that happened, on the terminal and in geneseeer.log. What an
    # error's line leaves out (where in the code it happened) goes to errors.log beside it.
    said = [Console(), logging.handlers.RotatingFileHandler(hosting.DATA / 'geneseeer.log', maxBytes=2_000_000, backupCount=2)]
    details = logging.handlers.RotatingFileHandler(hosting.DATA / 'errors.log', maxBytes=1_000_000, backupCount=1)
    details.setFormatter(logging.Formatter('%(asctime)s  %(name)s: %(message)s', datefmt='%Y-%m-%d %H:%M:%S'))
    details.addFilter(lambda record: bool(record.exc_info))
    sparing = security.Sparing()
    for handler in said:
        handler.setFormatter(security.OneLine(security.LINE, datefmt=security.WHEN))
    for handler in said + [details]:
        handler.addFilter(security.no_setup_word)         # (before a line is weighed or written: no line but the server's own says a setup link)
        handler.addFilter(sparing)
        handler.addFilter(security.with_kind)
    logging.basicConfig(level=logging.INFO, handlers=said + [details])
    # Files downloaded, in a log of their own beside it (security.downloads), rolled over apart from it.
    taken = logging.handlers.RotatingFileHandler(hosting.DATA / 'downloads.log', maxBytes=2_000_000, backupCount=1)
    taken.setFormatter(security.OneLine(security.LINE, datefmt=security.WHEN))
    taken.addFilter(security.with_kind)
    security.downloads.addHandler(taken)

    # A request for a name this server does not answer to is refused; one line in the log is enough for that.
    def one_line(record):
        asked_for = record.getMessage().split("'")          # Django's message quotes the name that was asked for
        record.exc_info = record.exc_text = None
        record.msg, record.args = f'Refused a request for an address this server does not answer to: {asked_for[1] if len(asked_for) > 1 else "?"}', ()
        return True
    logging.getLogger('django.security.DisallowedHost').addFilter(one_line)
    log = logging.getLogger('geneseeer')

    # Asked to stop (TERM, or INT: Ctrl-C) or to start again (USR1: hosting.RESTART). HUP also means start again (it
    # is what systemd's reload sends), except in a terminal: there it is the terminal going away, which is a reason to
    # stop, not to start again in the background. The first signal stops the server where this thread stands
    # (KeyboardInterrupt); any after it only say whether it is to start again. While the web servers are being made
    # (building) it is held, and acted on once they are, where whatever stops the server stops all of it: taken while
    # their workers were starting, it left those running, and the process could never end.
    again, in_a_terminal, stopping, building = [], sys.stdin.isatty(), [], []

    def on_signal(number, frame):
        again.append(means_restart(number, in_a_terminal))
        if not stopping:
            stopping.append(number)
            if not building:
                raise KeyboardInterrupt
    for number in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP, hosting.RESTART):
        signal.signal(number, on_signal)

    try:
        new_copy = first_run()
        said_if_unfinished(log)
        hosting.note_folder()
        building.append(True)
        server, hosting.HTTPS = web.build(application, port)
    except OSError as e:
        log.error('Could not start: port %s %s. Change the port in %s or start with --port.', port, e, hosting.file())
        sys.exit(CANNOT_START)
    except KeyboardInterrupt:
        sys.exit(0)
    except Exception:                               # whatever it was, it is in the log, where it will be looked for
        log.exception('Could not start')
        sys.exit(1)
    # The web server's own loop runs on a thread of its own, and this one waits for a signal: that is where the signal
    # is taken. (Taken in that loop, which takes and lets go of the web server's locks for each connection, it could
    # leave one of them taken, and stopping would then wait on it until it was given up on: one stop in 43 did.)
    ended = []

    def serving():
        try:
            server.serve()
        except BaseException as e:                  # (what stopped it from inside: raised again below, once it has stopped)
            ended.append(e)
    try:
        building.clear()
        if stopping:                                # (asked while the web servers were being made)
            raise KeyboardInterrupt
        threading.Thread(target=upkeep_forever, daemon=True).start()
        # What it started with goes in the run file, so `geneseeer status` can say what is waiting for a restart.
        # A port given with --port is for this run only: it is not something the saved port is waiting to replace.
        using = {key: value for key, value in hosting.RUNNING.items() if not (key == 'port' and args.port)}
        hosting.run_file().write_text(json.dumps({'pid': os.getpid(), 'port': port, 'started': hosting.STARTED, 'using': using, 'https': hosting.HTTPS,
                                                  'restart': hosting.RESTART}))
        log.info('Geneseeer %s is running. %s', VERSION, '  '.join(hosting.reach(port, hosting.RUNNING['listen'], hosting.HTTPS)))
        if new_copy:                                # (said here and so in the log: however it was started, this is where to look)
            logging.getLogger(hosting.SETUP_LOG).info(
                'This is a new installation, and nobody can log in yet. To set it up, open this link in a browser: %s  '
                '(from another computer, use one of this server\'s addresses in place of localhost)',
                f'http{"s" if hosting.HTTPS else ""}://localhost:{port}/welcome/{new_copy}/')
        loop = threading.Thread(target=serving, name='web server', daemon=True)
        loop.start()
        while loop.is_alive():
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        stopping.append(None)                       # (from here on, a signal only says whether to start again)
        # Stopping waits for whoever is in the middle of something, but not for ever: a download crawling along to a
        # far-off browser, or a request still under way (the web server waits for each to end, however long), does
        # not get to keep the server from stopping, nor from starting again (give_up).
        giving_up = threading.Timer(GIVE_UP, lambda: give_up(bool(again and again[-1])))
        giving_up.daemon = True
        giving_up.start()
        hosting.run_file().unlink(missing_ok=True)
        server.stop()
        giving_up.cancel()
        security.by_anyone.sum_up(stopping=True)    # (what was counted and not written, of the minute it stopped in)
    if ended and not isinstance(ended[0], KeyboardInterrupt):
        raise ended[0]
    if again and again[-1]:
        log.info('Restarting.')
        start_again()
    log.info('Stopped.')
    hosting.let_go()


def said_if_unfinished(log):
    """As the server starts: a restore that was cut short (the server stopped under it) is said in the log, where what
    went wrong is looked for. The Backups page says it too, until that backup or another is restored."""
    from inventory import backups
    cut_short = backups.unfinished()
    if cut_short:
        log.error('The restore of %s did not finish: the server stopped while it was under way. Its data is in place, but its pictures, files and '
                  'settings may not be. Restore it again (Settings → Backups, or: %s).', cut_short, hosting.command('restore', cut_short))


RESTART_CODE = 75           # how the server leaves when it is to be started again by whatever looks after it
GIVE_UP = 15                # seconds that stopping waits for what is under way (serve)


def give_up(restarting):
    """Stopping has waited GIVE_UP seconds for what was still under way: the process ends here, with whatever was
    still running in it. Asked to start again, it does (start_again), as a restart that finished would: a request that
    does not end must not leave a copy stopped that was asked to restart. And if the new one cannot be started, this one
    ends all the same, as a failure (1), for whatever looks after it (systemd) to start it again: never left running
    with nothing answering."""
    log = logging.getLogger('geneseeer')
    log.warning('Stopping waited %s seconds for what was still under way, and ended it%s.', GIVE_UP, ' to start again' if restarting else '')
    code = 1 if restarting else 0           # (a restart that gets past start_again did not start the new one)
    try:
        if restarting:
            start_again(leave=os._exit)
    except Exception:
        log.exception('The server could not be started again')
    finally:
        os._exit(code)


def means_restart(number, in_a_terminal):
    """Whether a signal the server was sent asks it to start again (see serve), rather than to stop."""
    return number == hosting.RESTART or (number == signal.SIGHUP and not in_a_terminal)


def start_again(leave=sys.exit):
    """Start the server afresh after a restart was asked for. leave: how this process goes (os._exit where stopping
    was given up on, from a thread of its own: give_up)."""
    if not hosting.FROZEN:                      # from source: this same process, with the code as it now is (to serve, as below)
        os.execv(sys.executable, [sys.executable, sys.argv[0]] + (sys.argv[1:] or ['serve']))
    # The binary cannot start over in place. What runs it is a small loader that waits for this process, and
    # starting over inside this process would leave one more loader waiting each time. So this one finishes, and
    # the file on disk (which may be a newer version) is started afresh: by systemd when it runs as a service
    # (leaving with a code that is not 0 makes "Restart=on-failure" do it), otherwise as a process of its own.
    if hosting.under_systemd():
        leave(RESTART_CODE)
    hosting.launch(sys.argv[1:] or ['serve'])      # (run with no instructions it chose to serve; say so, or the new one might choose the tray)
    if sys.stdout.isatty():
        print(f'The server is now running in the background. Check it with: {hosting.command("status")}   Stop it with: {hosting.command("stop")}')
    leave(0)


def dev(args):
    os.environ['GENESEEER_MODE'] = hosting.MODE = 'dev'         # (the environment is for the copy that reloads when the code changes)
    manage(['runserver', f'127.0.0.1:{args.port or 8000}'])


def test_named(name):
    """A test as it may be asked for, in full: `update`, `test_update` and `update.PageTests` are short for
    testing.automated.test_update and what is in it. Anything else is passed on as it is."""
    file, dot, rest = name.partition('.')
    file = 'test_' + file.removeprefix('test_')
    return f'testing.automated.{file}{dot}{rest}' if (hosting.BASE_DIR / 'testing' / 'automated' / f'{file}.py').is_file() else name


def manage(argv):
    os.environ['DJANGO_SETTINGS_MODULE'] = 'config.settings'
    from django.core.management import execute_from_command_line
    if argv[:1] == ['migrate']:            # (the data brought up to date by hand: what comes first as for the server, and its steps logged as the server's start logs them)
        django()
        with logged():
            before_migrating()
            return execute_from_command_line(['geneseeer'] + argv)
    execute_from_command_line(['geneseeer'] + argv)


def status(args):
    info = hosting.running()
    print(f'Geneseeer {VERSION}')
    print(f'Data folder: {hosting.DATA}')
    if hosting.broken():
        print(f'Settings file: {hosting.file()} {hosting.broken()}')
    if not info:
        trouble = service_trouble() if hosting.the_service() else ''
        print(f'Not running{": " + trouble if trouble else ""}. Start it with: {started_by_systemd() if hosting.the_service() else hosting.command()}')
        return
    django()
    from inventory import backups
    using = info.get('using') or hosting.RUNNING        # what the server started with, which may not be what is saved now
    print(f'Running: process {info["pid"]}, for {hosting.uptime(info["started"])}')
    print('Addresses:', '  '.join(hosting.reach(info['port'], using['listen'], info.get('https', False))))
    for extra in hosting.extra_names():
        if extra['state'] != 'here':
            print(f'Extra name {extra["name"]}:', 'not in DNS yet (add a DNS record for it)' if extra['state'] == 'nowhere'
                  else f'resolves to {", ".join(extra["addresses"])}, not this server (expected if that is a reverse proxy)')
    from django.utils import timezone
    newest = next(iter(backups.listing()), None)
    print('Newest backup:', f'{timezone.localtime(newest["when"]):%b %-d, %Y, %-I:%M %p} ({newest["why"].lower()})' if newest else 'none',
          '  (two scheduled backups have been missed since: backups are failing, see the log)' if backups.overdue() else '')
    for place in backups.places()[1:]:
        if not backups.reachable(place):
            print(f'Backup location {place}: unreachable, so nothing is copied there (see Settings → Backups)')
    if backups.unfinished():
        print(f'The restore of {backups.unfinished()} did not finish. Restore it again: {hosting.command("restore", backups.unfinished())}')
    for label, now, saved in hosting.waiting(using, info.get('https', False)):
        print(f'Applies after restart: {label} {now} -> {saved}')
    saved = hosting.load()
    if hosting.held_local(using, info.get('https', False)) and saved['listen'] != using['listen']:
        from config import web
        problem = web.certificate_problem(saved['certificate'], saved['certificate_key']) if saved['certificate'] or saved['certificate_key'] else ''
        print(f'Listen on: this server only, because the certificate cannot be used ({problem}). Fix that, then restart.' if problem
              else 'Listen on: this server only, because the certificate could not be used when it started. Restart to answer on the network.')


def tell(what):
    info = hosting.running()
    if not info:
        fail('not running.')
    try:
        os.kill(info['pid'], hosting.signal_for(what, info))
    except PermissionError:
        fail('it is running under another account. Use that account, or the system service (systemctl), to control it.')
    if what == 'restart':
        print('Restarting.')
        return
    # Gone before this says so, so that "stop" can be followed by "serve": the process ended and the data folder let go
    # of. (Its run file goes as it begins to stop, while it may still wait for what is under way, up to GIVE_UP.)
    gone = lambda: not alive(info['pid']) and not hosting.held()
    until = time.monotonic() + GIVE_UP + 5
    while time.monotonic() < until and not gone():
        time.sleep(0.1)
    print('Stopped.' if gone() else 'Stop requested; the server is still shutting down.')
    if hosting.the_service():
        print(f'Start it again with: {started_by_systemd()}')


def alive(pid):
    """Whether a process of that number is still there (under this account or another)."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    return True


# ---------- logins, backups, map files ----------

def ready():
    """For a command that works on the data: Django set up, and the data brought up to this version if no server
    is running to have done it (a new copy has no tables yet, and one just updated has not been migrated)."""
    django()
    if not hosting.running():
        with logged():
            bring_up_to_date()


def set_login(name, admin):
    """Make a login, or give one a new password. admin: True to make it an admin; otherwise an existing login keeps
    what it may do, and a new one has the email logins' permissions. Others are given in Settings → Users &
    permissions."""
    from django.contrib.auth import get_user_model
    from django.contrib.auth.password_validation import validate_password
    from django.core.exceptions import ValidationError
    if name.lower() == 'guest':
        fail('"guest" is reserved for guest access, which is turned on or off in Settings → Users & permissions.')
    User = get_user_model()
    name = User.normalize_username(name)        # (as the login page will read it when it is typed there)
    try:
        User.username_validator(name)
    except ValidationError as e:
        fail(' '.join(e.messages))
    if len(name) > 150:
        fail('a username can be up to 150 characters.')
    from inventory import access, permissions
    from inventory.models import Account
    user = User.objects.filter(username=name).first()
    if user and Account.objects.filter(user=user, person__isnull=False).exists():
        fail(f'"{name}" is an email login, managed in People: an admin resets its password on the person\'s page.')
    created = user is None
    user = user or User(username=name)          # saved only once it has a password
    while True:
        try:
            password = getpass.getpass(f'Password for {name}: ')
            again = getpass.getpass('Confirm password: ')
        except (EOFError, KeyboardInterrupt):   # left without answering: nothing was made or changed
            print()
            fail('no password was given, so nothing was changed.')
        if password != again:
            print('The passwords did not match.')
            continue
        try:
            validate_password(password, user)
            break
        except ValidationError as e:
            print(' '.join(e.messages))
    had = None if created else dict(access.ROLES)[access.kind(user)]
    user.is_active = True                       # this is also the way back in for a login that was switched off
    user.set_password(password)
    user.save()
    if admin or created:
        permissions.give(user, 'admin' if admin else access.EMAIL, {})
    if user.is_staff:
        hosting.end_setup()                     # (a new copy now has its admin: the setup link has done its work)
    access.forget(user)                         # (asked again: it may have just changed)
    now = dict(access.ROLES)[access.kind(user)]
    said = f'{"Created" if created else "Updated"} account "{name}" ({now}' + (f', was {had}' if had and had != now else '') + ').'
    record(said)
    print(said)


def login(args):
    ready()
    set_login(args.name, args.admin)


def backup(args):
    ready()
    from inventory import backups
    taken, new, marked = backups.taking('manual')
    if not new:
        record(f'backup asked for: nothing had changed since {taken.name}{", now marked Manual" if marked else ""}.')
        print(f'Nothing has changed since the backup {taken.name}' + (', so that one is now marked Manual.' if marked else ': no new one was needed.'))
        return
    record(f'backup taken ({taken.name}).')
    print(f'Created {taken.name} in:', '  '.join(str(place) for place in backups.places() if (place / taken.name).exists()))


def restore(args):
    """Restore a backup: one of this copy's by name, a backup folder from anywhere (as it lies in a backup location),
    or a file (a downloaded .zip, or a bare database)."""
    import sqlite3
    if hosting.running():
        fail(f'stop the server first ({hosting.command("stop")}), or restore from Settings → Backups.')
    django()
    from inventory import backups
    given = Path(args.file)
    try:
        if given.is_file():                     # a file from elsewhere: one downloaded with its pictures, or a bare database
            with open(given, 'rb') as sent:
                path = backups.take_in(iter(lambda: sent.read(1024 * 1024), b''), most=0)
        elif (given / 'db.sqlite3').is_file():  # a backup as it lies in a backup location
            path = given.resolve()
        else:                                   # one of this copy's by name (or one an earlier version made, which restore refuses saying why)
            path = backups.find(args.file) or next((b for b in backups.earlier_in(backups.folder()) if b.name == args.file), None)
        if not path:
            fail(f'no such backup: {args.file}')
        # (Its server settings whoever made it, when asked: whoever runs this is at the server. A bare database, or a
        # backup taken without settings, has none.)
        with logged():
            safety, said, came = backups.restore(path, server=args.with_settings, whoever=True)
    except ValueError as e:
        fail(str(e))
    except (OSError, sqlite3.Error) as e:
        fail(f'the backup could not be restored: {e}')
    record(f'restored the backup {path.name}{", with its server settings" if came else ""}.')
    print(f'Restored {path.name}.', *filter(None, [f'The previous data was saved as {safety.name}.' if safety else '', said]))          # (with no such backup, said says what became of the data)
    if hosting.the_service():
        print(f'Start it again with: {started_by_systemd()}')


def map_file(args):
    ready()
    from inventory import backups, mapfile
    from inventory.models import Building
    from inventory.pages import read_json
    if args.action == 'export':
        building = Building.objects.filter(name=args.building).first()
        if not building:
            fail(f'no building called "{args.building}".')
        Path(args.file).write_text(json.dumps(mapfile.dump_building(building), indent=1) + '\n', encoding='utf-8')
        print(f'Saved {building.name} to {args.file}.')
    else:
        try:
            data = read_json(Path(args.file).read_text(encoding='utf-8-sig'), most=10 ** 15)        # (its devices' files are named with their sizes, in bytes)
            name = data.get('building', {}).get('name') if isinstance(data, dict) and isinstance(data.get('building'), dict) else None
            if args.replace and mapfile.named_building(name) is not None:
                backups.take('before-replace')          # the building as it stands goes; this is the way back
            building = mapfile.load_building(data, replace=args.replace)
        except (OSError, ValueError) as e:
            fail(str(e))
        record(f'loaded the building "{building.name}" from a map file.')
        print(f'Loaded {building.name}.', *building.left_out)


def catalog_file(args):
    ready()
    from inventory import catalog
    from inventory.pages import count
    if args.action == 'export':
        try:
            with open(args.file, 'wb') as out:
                catalog.save_to(out)
        except ValueError as e:             # (more than a file holds: none is left that its import would refuse)
            os.remove(args.file)
            fail(str(e))
        print(f'Saved the catalog to {args.file}.')
    else:
        told = []
        try:
            added, gained = catalog.bring_in(args.file, told)
        except (OSError, ValueError) as e:
            fail(str(e))
        print(' '.join([f'Imported {count(added, "new model")}; updated {count(gained, "existing model")}.', *told]))      # (as the page says it)


def update(args):
    """The latest release at the update address: reported, and (unless only asked to check) put in this one's
    place, with the running server restarted into it. See config/update.py."""
    from . import update as updates
    address = hosting.load()['update_source']
    try:
        release = updates.newest(address)
        if not release['newer']:
            print(f'Geneseeer {VERSION} is up to date.' if release['version'] == VERSION
                  else f'Geneseeer {VERSION} is newer than the latest release at {address} ({release["version"]}).')
            return
        print(f'Version {release["version"]} is available at {address}' + (f', released {release["released"]}' if release['released'] else '') + '.'
              + (f'\n{release["notes"]}' if release['notes'] else ''))
        if args.check:
            return
        if updates.unable():
            fail(updates.unable())
        # What is about to replace the program comes from that address: whoever runs this is shown it, and says yes.
        if not args.yes:
            if not sys.stdin.isatty():
                fail('not installed: run this in a terminal to confirm, or add --yes.')
            if input(f'Install version {release["version"]} from {address} in place of {VERSION}? [y/N] ').strip().lower() not in ('y', 'yes'):
                fail('not installed.')
        note = updates.install(release, address)
    except updates.Unpublished as e:            # (nothing to update to: no failure)
        print(e)
        return
    except updates.Refused as e:
        fail(str(e))
    record(f'version {release["version"]} installed in place of {VERSION}, from {address}' + (f'. {note}' if note else ''))
    print(f'Installed.{" " + note if note else f" The version before it is kept as {updates.program().name}.previous."}')
    if hosting.running():
        tell('restart')
    else:
        print(f'Start it with: {started_by_systemd() if hosting.the_service() else hosting.command()}')


def service(args):
    try:
        print(hosting.service_unit(), end='', flush=True)
    except ValueError as e:
        fail(str(e))
    if sys.stdout.isatty():             # (read on a screen, the steps at its top have scrolled out of sight: said again below it)
        print('\nTo install it:', *(f'    {step}' for step in hosting.install_steps()), sep='\n', file=sys.stderr)


def licenses(args):
    from . import notices
    try:
        print(notices.text(), flush=True)
    except BrokenPipeError:             # read through something that stopped early (| head): there is nobody left to tell
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())


def tray(args):
    from . import tray as icon
    icon.main()


def main(argv=None):
    argv = ['--help' if a == 'help' else a for a in (sys.argv[1:] if argv is None else argv)]
    if hosting.FROZEN and argv[:1] in (['dev'], ['test'], ['manage'], ['setup']):
        fail(f'"{argv[0]}" is only available when running from source.')
    os.umask(0o077)                 # whatever this writes, anywhere, is for the account that runs it
    # One account runs Geneseeer and owns its data. A command run as another (with sudo, say) would leave files
    # behind that the server can then neither read nor replace.
    if hosting.DATA.exists() and hosting.DATA.stat().st_uid != os.geteuid() and argv[:1] not in (['version'], ['licenses'], ['--help'], ['-h']):
        import pwd
        owner = pwd.getpwuid(hosting.DATA.stat().st_uid).pw_name
        typed = hosting.command(*argv)
        fail(f'{hosting.DATA} belongs to {owner}. Run this as {owner}:  sudo -u {owner} {"env " if typed.startswith("GENESEEER_DATA=") else ""}{typed}')
    if argv[:1] == ['manage']:                     # anything else Django's own tool can do
        return manage(argv[1:])
    if argv[:1] == ['test']:                        # the automated tests (testing/automated): all of them, or those named
        return manage(['test'] + ([test_named(a) for a in argv[1:]] or ['testing.automated']))
    # The commands for running from the source are none of the binary's: its help leaves them out.
    ours = lambda name: not (hosting.FROZEN and name in ('dev', 'test', 'manage', 'setup'))
    listed = [line for line in __doc__.splitlines() if line.split()[:1] != ['geneseeer'] or len(line.split()) < 2 or ours(line.split()[1])]
    parser = argparse.ArgumentParser(prog='geneseeer', description='\n'.join(listed), formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='command')
    for name in filter(ours, ('serve', 'dev')):
        sub.add_parser(name).add_argument('--port', type=int, help='use this port for this run only')
    for name in filter(ours, ('status', 'stop', 'restart', 'backup', 'setup', 'version', 'licenses', 'tray', 'service')):
        sub.add_parser(name)
    p = sub.add_parser('login')
    p.add_argument('name')
    p.add_argument('--admin', action='store_true', help='make it an admin account. Without it, an existing account keeps its permissions and a new one gets the Email logins permissions')
    p = sub.add_parser('restore')
    p.add_argument('file')
    p.add_argument('--with-settings', action='store_true',
                   help="also restore the backup's server settings: port, names, HTTPS, update address (for a server put back in the old one's place), "
                        "but none that would cut off how this server is reached now. Listen on and Proxy address are this server's own and never come; "
                        "its name, look, Users & permissions settings and time zone come with every restore; how backups are kept never does")
    p = sub.add_parser('update')
    p.add_argument('--check', action='store_true', help='only report whether there is a newer version')
    p.add_argument('--yes', action='store_true', help='install without asking for confirmation')
    p = sub.add_parser('catalog')
    p.add_argument('action', choices=['export', 'import'])
    p.add_argument('file')
    p = sub.add_parser('map')
    p.add_argument('action', choices=['export', 'import'])
    p.add_argument('names', nargs='+', metavar='BUILDING FILE | FILE')
    p.add_argument('--replace', action='store_true', help='replace an existing building of the same name')
    if not argv:        # no instructions: a terminal gets the server; a desktop launcher gets the tray icon
        on_desktop = os.environ.get('DBUS_SESSION_BUS_ADDRESS') and (os.environ.get('WAYLAND_DISPLAY') or os.environ.get('DISPLAY'))
        argv = ['serve'] if sys.stdout.isatty() or not on_desktop else ['tray']
        if argv == ['serve'] and hosting.the_service() and not hosting.under_systemd():
            info = hosting.running()
            if info:
                fail(f'this copy runs as the system service, which is running (process {info["pid"]}).')
            trouble = service_trouble()
            fail(f'this copy runs as the system service{"; " + trouble if trouble else ""}. Start it with: {started_by_systemd()} '
                 f'(or, to run it in this terminal: {hosting.command("serve")})')
    args = parser.parse_args(argv)
    if args.command == 'map':
        if len(args.names) != (2 if args.action == 'export' else 1):
            parser.error('map export BUILDING FILE, or map import FILE')
        args.building, args.file = args.names[0] if args.action == 'export' else None, args.names[-1]
    actions = {'serve': serve, 'dev': dev, 'status': status, 'login': login, 'backup': backup, 'restore': restore,
               'map': map_file, 'catalog': catalog_file, 'stop': lambda a: tell('stop'), 'restart': lambda a: tell('restart'),
               'version': lambda a: print(f'Geneseeer {VERSION}' + (f' (build {BUILD})' if BUILD else '')), 'licenses': licenses,
               'tray': tray, 'service': service, 'update': update,
               'setup': lambda a: print('Libraries are up to date. Start it with: ./geneseeer')}
    actions[args.command](args)
