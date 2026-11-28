"""The program on other systems: each of a list of Linux distributions started as a throwaway virtual machine,
and a release tried in it the way someone installing it there would.

    python3 testing/distros.py --old BINARY --site FOLDER --source ZIP [--work FOLDER] [--at-once 4] [NAME ...]

    --old     the binary of the release before the newest (what is installed first, then updated)
    --site    a folder of releases to update from, as deploy/release.py lays them out (an update address)
    --source  the newest release's source zip (to run the program from the source as well)
    --work    where images and machines are kept (default: ~/geneseeer-vm); NAME: only these systems

It runs on a Linux machine that has QEMU with KVM and xorriso, and needs nothing else but Python and Pillow
(for the walk). Each system's own cloud image is fetched once into the work folder (images/); every machine is
a copy-on-write disk over its image, deleted when its run ends. In each machine, as an ordinary account:

    1. the release before is downloaded-and-run: it starts, and is walked through page by page (walk.py);
    2. it is installed as the system service with the unit it writes itself (`geneseeer service`), for real:
       where the system will not run a program out of a home folder, it is moved to /opt and tried again;
    3. as a service: the Server page says so and will not replace its own program; a restart asked from the
       page is carried out by systemd; it answers on port 80; `geneseeer update` installs the newest release
       and the service comes back as it; that release serves HTTPS of its own (a certificate made there with
       openssl, where the system has it) on port 443 with the redirect on 80, under its own unit (an update keeps
       the unit the release before wrote: it is written again, as whoever updates is to do), and is restarted and
       stopped, each timed; a release that is not what was signed is refused;
    4. the machine is restarted, and the service is there again;
    5. the newest release's source is unpacked and run with the system's own Python, and runs its tests.

What each machine said is kept in the work folder (results/NAME.json), all that its tests printed beside it
(results/NAME-tests.txt), and a table is printed at the end. distros.sh, beside this file, is what runs inside
the machines.
"""
import json
import os
import secrets
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from visitor import Visitor         # noqa: E402  (found beside this file, however it was started)

# Each system's own image for virtual machines. (The three ports its machine is given here go by its place in the run: Machine.)
SYSTEMS = {
    'ubuntu-18.04': 'https://cloud-images.ubuntu.com/releases/18.04/release/ubuntu-18.04-server-cloudimg-amd64.img',
    'ubuntu-22.04': 'https://cloud-images.ubuntu.com/releases/22.04/release/ubuntu-22.04-server-cloudimg-amd64.img',
    'ubuntu-24.04': 'https://cloud-images.ubuntu.com/releases/24.04/release/ubuntu-24.04-server-cloudimg-amd64.img',
    'ubuntu-26.04': 'https://cloud-images.ubuntu.com/releases/26.04/release/ubuntu-26.04-server-cloudimg-amd64.img',
    'debian-12': 'https://cloud.debian.org/images/cloud/bookworm/latest/debian-12-generic-amd64.qcow2',
    'debian-13': 'https://cloud.debian.org/images/cloud/trixie/latest/debian-13-generic-amd64.qcow2',
    'fedora-45': 'https://dl.fedoraproject.org/pub/fedora/linux/releases/45/Cloud/x86_64/images/Fedora-Cloud-Base-Generic-45-1.4.x86_64.qcow2',
    'rocky-8': 'https://dl.rockylinux.org/pub/rocky/8/images/x86_64/Rocky-8-GenericCloud-Base.latest.x86_64.qcow2',
    'rocky-9': 'https://dl.rockylinux.org/pub/rocky/9/images/x86_64/Rocky-9-GenericCloud-Base.latest.x86_64.qcow2',
    'rocky-10': 'https://dl.rockylinux.org/pub/rocky/10/images/x86_64/Rocky-10-GenericCloud-Base.latest.x86_64.qcow2',
    'opensuse-15.6': 'https://download.opensuse.org/distribution/leap/15.6/appliances/openSUSE-Leap-15.6-Minimal-VM.x86_64-Cloud.qcow2',
    'arch': 'https://geo.mirror.pkgbuild.com/images/latest/Arch-Linux-x86_64-cloudimg.qcow2',
}
UEFI = '/usr/share/edk2/x64/OVMF.4m.fd'         # for an image that will not start the old way
said_lock = threading.Lock()


def say(name, text):
    with said_lock:
        print(f'{time.strftime("%H:%M:%S")} {name:14} {text}', flush=True)


class Machine:
    def __init__(self, name, number, work, kit):
        self.name, self.work, self.kit = name, work, kit
        self.ssh_port, self.web, self.web80 = 22200 + number * 10, 22201 + number * 10, 22202 + number * 10
        self.disk, self.seed, self.pid = work / 'run' / f'{name}.qcow2', work / 'run' / f'{name}-seed.iso', work / 'run' / f'{name}.pid'
        self.found, self.password = {}, secrets.token_urlsafe(12)

    # ---------- the machine ----------
    def start(self, uefi=False):
        image = self.work / 'images' / f'{self.name}.qcow2'
        subprocess.run(['qemu-img', 'create', '-q', '-f', 'qcow2', '-F', 'qcow2', '-b', str(image), str(self.disk), '14G'], check=True)
        seed = self.work / 'run' / f'{self.name}-seed'
        seed.mkdir(exist_ok=True)
        (seed / 'meta-data').write_text(f'instance-id: geneseeer-{self.name}\nlocal-hostname: {self.name.replace(".", "-")}\n')
        (seed / 'user-data').write_text('#cloud-config\nusers:\n  - name: tester\n    sudo: ALL=(ALL) NOPASSWD:ALL\n    shell: /bin/bash\n    lock_passwd: true\n'
                                        f'    ssh_authorized_keys:\n      - {(self.work / "key.pub").read_text().strip()}\nssh_pwauth: false\n')
        subprocess.run(['xorriso', '-as', 'mkisofs', '-quiet', '-o', str(self.seed), '-V', 'cidata', '-J', '-r', str(seed / 'user-data'), str(seed / 'meta-data')],
                       check=True, capture_output=True)
        forwards = ','.join(f'hostfwd=tcp:127.0.0.1:{here}-:{there}' for here, there in ((self.ssh_port, 22), (self.web, 8000), (self.web80, 80)))
        subprocess.run(['qemu-system-x86_64', '-enable-kvm', '-cpu', 'host', '-smp', '2', '-m', '2048', '-display', 'none', '-daemonize', '-pidfile', str(self.pid),
                        *(['-bios', UEFI] if uefi else []),
                        '-drive', f'file={self.disk},if=virtio,format=qcow2', '-drive', f'file={self.seed},if=virtio,format=raw,readonly=on',
                        '-netdev', f'user,id=n0,{forwards}', '-device', 'virtio-net-pci,netdev=n0', '-serial', f'file:{self.work / "run" / (self.name + ".console")}'], check=True)

    def stop(self):
        try:
            os.kill(int(self.pid.read_text()), 15)
        except (OSError, ValueError):
            pass
        time.sleep(1)
        for left in (self.disk, self.seed, self.pid):
            left.unlink(missing_ok=True)
        shutil.rmtree(self.work / 'run' / f'{self.name}-seed', ignore_errors=True)

    def ssh(self, command, timeout=120, text=True):
        return subprocess.run(['ssh', '-p', str(self.ssh_port), '-i', str(self.work / 'key'), '-o', 'StrictHostKeyChecking=no', '-o', 'UserKnownHostsFile=/dev/null',
                               '-o', 'LogLevel=ERROR', '-o', 'ConnectTimeout=8', '-o', 'BatchMode=yes', 'tester@127.0.0.1', command],
                              capture_output=True, text=text, timeout=timeout)

    def reachable(self, within):
        until = time.time() + within
        while time.time() < until:
            try:
                if self.ssh('test -e /var/lib/cloud/instance/boot-finished || sudo cloud-init status --wait >/dev/null 2>&1; echo there', timeout=60).stdout.strip() == 'there':
                    return True
            except subprocess.TimeoutExpired:
                pass
            time.sleep(5)
        return False

    def step(self, name, timeout=180, again=''):
        """One step of distros.sh in the machine; what it printed as name=value is added to what was found.
        again: a word for a step that is being done a second time, to tell its findings from the first's."""
        try:
            done = self.ssh(f'bash kit/distros.sh {name}', timeout=timeout)
            lines = done.stdout.splitlines() + ([f'{name}_stderr={done.stderr.strip()[:300]}'] if done.returncode and done.stderr.strip() else [])
        except subprocess.TimeoutExpired:
            lines = [f'{name}_timed_out=after {timeout} s']
        got = dict(line.split('=', 1) for line in lines if '=' in line)
        self.found.update({(f'{again}_{key}' if again else key if key not in self.found else f'{key}_{name}'): value for key, value in got.items()})
        return got

    # ---------- what is tried in it ----------
    def run(self):
        say(self.name, 'starting')
        self.start()
        if not self.reachable(240):
            self.stop()
            say(self.name, 'did not come up the old way: trying UEFI')
            self.start(uefi=True)
            if not self.reachable(300):
                self.found['machine'] = 'did not start, or was never ready to be logged in to'
                return
        packed = subprocess.run(f'tar -C "{self.kit}" -cf - . | ssh -p {self.ssh_port} -i "{self.work / "key"}" -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null '
                                '-o LogLevel=ERROR tester@127.0.0.1 "mkdir -p kit && tar -C kit -xf -"', shell=True, capture_output=True, text=True, timeout=300)
        if packed.returncode:
            self.found['machine'] = f'the files could not be copied in: {packed.stderr.strip()[:200]}'
            return
        say(self.name, 'up: ' + self.step('facts').get('os', '?'))
        started = self.step('start', timeout=240)
        if started.get('serves') != 'yes':
            say(self.name, f'the binary: runs={started.get("runs")} serves={started.get("serves")}')
        else:
            walked = subprocess.run([sys.executable, str(HERE / 'walk.py'), f'http://127.0.0.1:{self.web}', 'walker', self.password, '--setup', started.get('setup', '')],
                                    capture_output=True, text=True, timeout=600)
            self.found['walk'] = (walked.stdout.strip().splitlines() or [walked.stderr.strip()[-200:]])[-1]
            self.found['walk_went_wrong'] = ' | '.join(line for line in walked.stdout.splitlines() if line.startswith('FAIL'))[:600]
            self.step('stop')
            say(self.name, self.found['walk'])
            service = self.step('service', timeout=420)
            say(self.name, 'as a service: ' + ', '.join(f'{key[11:]} {value[:60]}' for key, value in service.items() if key.startswith('service_in_')))
            if service.get('active') != 'active':           # the release before could not be the service here: can the newest?
                service = self.step('service newest', timeout=420, again='newest')
                say(self.name, 'as a service, by the newest release: ' + ', '.join(f'{key[11:]} {value[:60]}' for key, value in service.items() if key.startswith('service_in_')))
            if service.get('active') == 'active':
                self.as_a_service()
        self.step('source', timeout=2400)
        self.keep_tests()
        say(self.name, f'from the source: {self.found.get("source", "?")[:60]} | {self.found.get("source_tests", "")}')

    def keep_tests(self):
        """All that the source's tests printed, kept beside the results (results/NAME-tests.txt), and how many of them
        failed: the results themselves keep only its last line and the start of what went wrong."""
        try:
            printed = self.ssh('cat tests.log', timeout=120, text=False).stdout
        except subprocess.TimeoutExpired:
            return
        if not printed:
            return
        kept = self.work / 'results' / f'{self.name}-tests.txt'
        kept.write_bytes(printed)
        lines = printed.decode('utf-8', 'replace').splitlines()
        failed = sum(line.startswith(('FAIL: ', 'ERROR: ')) for line in lines)          # (each subtest that failed has a line of its own)
        self.found['source_tests_kept'] = (f'{failed} failed' if any(line.startswith('Ran ') for line in lines)
                                           else f'stopped before the end (exit {self.found.get("source_tests_exit", "?")})') + f': {kept}'

    def as_a_service(self):
        base, found = f'http://127.0.0.1:{self.web}', self.found
        try:
            me = Visitor(base)
            me.login('walker', self.password)
            post = lambda **body: me.ask('POST', '/settings/server/', body, headers={'X-Requested-With': 'fetch'})[2].decode()
            found['page_says_service'] = 'yes' if 'Started by the system (systemd)' in me.ask('GET', '/settings/server/')[2].decode() else 'no'
            found['address_saved'] = post(action='settings_save', update_source='/home/tester/kit/site', **{'confirm-password': self.password})
            found['page_check'] = post(action='update_check')
            me.ask('GET', '/settings/server/')
            page = me.ask('GET', '/settings/server/')[2].decode()
            found['page_refuses_to_replace_itself'] = 'yes' if 'cannot replace its own program' in page and 'update_install' not in page else 'no'
            me.ask('POST', '/settings/server/', {'action': 'restart'})
            time.sleep(4)
            for _ in range(40):
                try:
                    if urllib.request.urlopen(f'{base}/accounts/login/', timeout=5).status == 200:
                        break
                except OSError:
                    time.sleep(1)
            self.step('restarts')
        except Exception as e:                                      # whatever it was, it is this machine's finding
            found['page_checks_failed'] = f'{type(e).__name__}: {e}'[:300]
        self.step('port80', timeout=240)
        self.step('update', timeout=300)
        self.step('https', timeout=480)
        self.step('tamper', timeout=120)
        self.ssh('sudo systemctl reboot || sudo reboot', timeout=30)
        time.sleep(15)
        found['back_after_restart'] = 'yes' if self.reachable(300) else 'no'
        if found['back_after_restart'] == 'yes':
            self.step('after-reboot', timeout=200)
            self.step('stop-service', timeout=120)


def one(name, number, work, kit):
    machine = Machine(name, number, work, kit)
    try:
        machine.run()
    except Exception as e:
        machine.found['harness'] = f'{type(e).__name__}: {e}'[:400]
    finally:
        machine.stop()
    (work / 'results' / f'{name}.json').write_text(json.dumps(machine.found, indent=1))
    say(name, 'done')
    return name, machine.found


def main():
    args = sys.argv[1:]

    def option(flag, default=None):
        if flag not in args:
            return default
        at = args.index(flag)
        value = args[at + 1]
        del args[at:at + 2]
        return value
    old, site, source = option('--old'), option('--site'), option('--source')
    work, at_once = Path(option('--work', '~/geneseeer-vm')).expanduser(), int(option('--at-once', '4'))
    names = [name for name in (args or SYSTEMS)]
    if not (old and site and source) or any(name not in SYSTEMS for name in names):
        sys.exit(__doc__)
    for folder in ('images', 'run', 'results', 'kit'):
        (work / folder).mkdir(parents=True, exist_ok=True)
    if not (work / 'key').exists():
        subprocess.run(['ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-C', 'geneseeer-distros', '-f', str(work / 'key')], check=True)
    for name in names:                                              # each image, once
        image = work / 'images' / f'{name}.qcow2'
        if not image.exists():
            say(name, 'fetching its image')
            subprocess.run(['curl', '-s', '-S', '-L', '--retry', '3', '-o', f'{image}.part', SYSTEMS[name]], check=True)
            os.replace(f'{image}.part', image)
    # What every machine is given: the release before, the releases to update from, the newest source, and distros.sh.
    kit = work / 'kit'
    shutil.rmtree(kit)
    (kit / 'old').mkdir(parents=True)
    shutil.copy2(old, kit / 'old' / 'geneseeer')
    shutil.copytree(site, kit / 'site', symlinks=True)
    shutil.copy2(source, kit / 'source.zip')
    shutil.copy2(HERE / 'distros.sh', kit / 'distros.sh')
    with ThreadPoolExecutor(at_once) as pool:
        found = dict(pool.map(lambda numbered: one(numbered[1], numbered[0], work, kit), enumerate(names)))
    print()
    rows = [('system', 'os'), ('glibc', 'glibc'), ('systemd', 'systemd'), ('runs', 'runs'), ('walk', 'walk'), ('service: home', 'service_in_home'), ('/opt', 'service_in_opt'),
            ('/opt, marked', 'service_in_opt_marked_as_program'), ('newest: home', 'newest_service_in_home'), ('newest: /opt', 'newest_service_in_opt'), ('port 80', 'port_80'), ('updated', 'version_after'), ('https on 443', 'https'), ('at boot', 'started_at_boot'),
            ('python', 'source_python'), ('source', 'source'), ('tests', 'source_tests')]
    for name in names:
        print(f'== {name}')
        for label, key in rows:
            if found[name].get(key):
                print(f'   {label:14} {found[name][key][:150]}')
        if found[name].get('source_tests_kept'):                    # (below the tests' last line: how many failed, and where all they printed is)
            print(f'   {"test output":14} {found[name]["source_tests_kept"]}')
        for key in ('machine', 'harness', 'page_checks_failed', 'not_run'):            # (not_run: the update steps, skipped where the address is not the kit's)
            if found[name].get(key):
                print(f'   {key:14} {found[name][key][:200]}')
        if found[name].get('address_saved') and '"ok": true' not in found[name]['address_saved']:
            print(f'   {"address_saved":14} {found[name]["address_saved"][:200]}')


if __name__ == '__main__':
    main()
