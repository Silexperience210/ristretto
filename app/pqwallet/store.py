"""Files of the wallet, in its data folder:

    secret.json   the recovery phrase, sealed with the password (vaultcrypt), mode 600
    wallet.json   the public state: vaults' addresses and scripts, their history, signed spends and their proofs
    jobs/         the solver's job files while a spend is searched (they hold secrets), mode 700, emptied after
    .lock         held while the wallet runs, so that two copies never sign from the same folder

Every write is atomic (a temporary file, fsync, rename, fsync of the folder): a crash leaves the old file or the new
one, never half of one. A signed spend is written here before it is shown to the node, and before it is broadcast.
"""
import fcntl
import json
import os
import tempfile
import threading
import time


class Store:
    def __init__(self, folder):
        self.folder = os.path.abspath(folder)
        os.makedirs(self.folder, mode=0o700, exist_ok=True)
        self.secret_path = os.path.join(self.folder, 'secret.json')
        self.state_path = os.path.join(self.folder, 'wallet.json')
        self.jobs = os.path.join(self.folder, 'jobs')
        self.mutex = threading.RLock()
        self._lockfd = None

    def hold(self):
        """Hold the folder for this process; raise if another process holds it."""
        fd = os.open(os.path.join(self.folder, '.lock'), os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(fd)
            raise RuntimeError(f'another Ristretto already uses {self.folder}')
        self._lockfd = fd

    def _write(self, path, obj):
        fd, tmp = tempfile.mkstemp(prefix='.tmp-', dir=self.folder)
        try:
            with os.fdopen(fd, 'w') as f:
                json.dump(obj, f, indent=1, sort_keys=True)
                f.flush()
                os.fsync(f.fileno())
            os.chmod(tmp, 0o600)
            os.replace(tmp, path)
            dfd = os.open(self.folder, os.O_RDONLY)
            try:
                os.fsync(dfd)
            finally:
                os.close(dfd)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)

    def exists(self):
        """A whole wallet: its state, and its sealed phrase unless it is read-only (the phrase is on a signer)."""
        if not os.path.exists(self.state_path):
            return False
        if os.path.exists(self.secret_path):
            return True
        try:
            return self.read_state().get('mode') == 'watch'
        except (OSError, ValueError):
            return False

    def read_secret(self):
        with open(self.secret_path) as f:
            return json.load(f)

    def write_secret(self, box):
        # a phrase without its state is a creation that stopped half way: it may be replaced
        if os.path.exists(self.secret_path) and os.path.exists(self.state_path):
            raise RuntimeError('a wallet already exists in this folder')
        self._write(self.secret_path, box)

    def read_state(self):
        with open(self.state_path) as f:
            return json.load(f)

    def write_state(self, state):
        with self.mutex:
            state['saved'] = int(time.time())
            self._write(self.state_path, state)

    def wipe(self):
        """Deletes the wallet files (the phrase must be backed up: the coins stay on chain)."""
        for p in (self.secret_path, self.state_path):
            if os.path.exists(p):
                os.unlink(p)

    def clean_jobs(self):
        os.makedirs(self.jobs, mode=0o700, exist_ok=True)
        for e in os.scandir(self.jobs):
            if e.is_file(follow_symlinks=False):
                os.unlink(e.path)
        return self.jobs
