"""What a file being uploaded goes through as it arrives (settings.FILE_UPLOAD_HANDLERS).

Its SHA-256 is worked out a piece at a time, as the pieces come: a file for Downloads may be many gigabytes, and
read again afterward it would be read while the save it came with holds the database, which every other save
then waits for. And the disk is looked at as each file begins, and again every so often while files arrive: the
space a request needs is looked for once, as it begins (security.Limits), but several large ones arriving at once
could still fill the disk that the database and the backups need. A file that would fill it is let go of as it
arrives (what it had written deleted, the rest of it read away), and so is every file after it in that request;
the request is marked (out_of_room) for the page to say why (downloads.room_left).
"""
import errno
import hashlib
import shutil

from django.core.files.uploadedfile import TemporaryUploadedFile
from django.core.files.uploadhandler import MemoryFileUploadHandler, SkipFile, TemporaryFileUploadHandler

from config import hosting

FULL = (errno.ENOSPC, errno.EDQUOT)          # what writing says where there is no room: the disk, or this account's share of it (a quota)
EVERY = 64 * 1024 ** 2          # how much arrives, of all a request's files together, between two looks at the disk (a quarter of what is kept free)


class Hashed:
    """The checksum of each file, as it arrives: given to the uploaded file as its sha256."""
    def new_file(self, *args, **kwargs):
        self.digest = hashlib.sha256()
        super().new_file(*args, **kwargs)

    def file_complete(self, file_size):
        f = super().file_complete(file_size)
        if f is not None:
            f.sha256 = self.digest.hexdigest()
        return f


class InMemory(Hashed, MemoryFileUploadHandler):
    """A small request's files, kept in memory (up to settings.FILE_UPLOAD_MAX_MEMORY_SIZE in all)."""
    def receive_data_chunk(self, raw_data, start):
        if self.activated:
            self.digest.update(raw_data)
        return super().receive_data_chunk(raw_data, start)


class Arriving(TemporaryUploadedFile):
    """An upload written to uploads/ under a name with nothing of its own in it. (Django's own ends as the upload's name
    does, in all that follows its last dot: some 235 bytes of that are more than a file's name holds.)"""
    def __init__(self, name, *args, **kwargs):
        super().__init__('upload', *args, **kwargs)
        self.name = name


class OnDisk(Hashed, TemporaryFileUploadHandler):
    """Any other's, written to the data folder's uploads/ as they come (hosting.uploads)."""
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.since = 0                  # (counted for the request, across its files)

    def let_go(self):
        if self.request is not None:
            self.request.out_of_room = True
        self.discard()
        raise SkipFile()

    def discard(self):
        """What this file had written goes (a temporary file is deleted as it is closed), and with it what was waiting to
        be written, which a disk with no room left would refuse again as the file closed: closed once, it is not again."""
        try:
            getattr(self, 'file', None) and self.file.close()
        except OSError:
            pass

    def looked(self):
        """Lets this file go if the disk is all but full, or one before it in this request was let go of for that."""
        from inventory.security import Limits
        if getattr(self.request, 'out_of_room', False) or shutil.disk_usage(hosting.DATA).free < Limits.SPARE:
            self.let_go()

    def new_file(self, *args, **kwargs):
        self.looked()
        try:
            super().new_file(*args, **kwargs)
        except OSError:                 # (no file could be made by the name Django gives it, which ends as the upload's own does: one of ours)
            self.file = Arriving(self.file_name, self.content_type, 0, self.charset, self.content_type_extra)

    def receive_data_chunk(self, raw_data, start):
        self.digest.update(raw_data)
        self.since += len(raw_data)
        if self.since >= EVERY:
            self.since = 0
            self.looked()
        try:
            return super().receive_data_chunk(raw_data, start)
        except OSError as e:            # the disk filled up between two looks (or this account's quota of it): as if it had been seen to
            if e.errno not in FULL:
                raise
            self.let_go()

    def file_complete(self, file_size):
        try:
            return super().file_complete(file_size)
        except OSError as e:            # (its last piece, written as it is read back: the same)
            if e.errno not in FULL:
                raise
            self.request is not None and setattr(self.request, 'out_of_room', True)
            self.discard()
            return None
