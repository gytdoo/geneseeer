"""Pictures: every one that is brought in is kept in one form.

WebP, which every browser shows and which is a fraction of the size of the same picture as a PNG or a JPEG, and
no larger than its kind needs: a model's picture, a person's photo, a floor's tracing image. Whatever is
uploaded (PNG, JPEG, WebP, GIF, straight off a phone) is turned into that as it is saved, so nobody has to
prepare a picture, and what is kept, served and backed up stays small. Only the picture is kept: what a camera
writes into a photo besides (where it was taken, when, on what) is left behind. (The logo is the one kept otherwise,
as a PNG: appearance.keep_logo.)
"""
import io
import threading
from contextlib import contextmanager
from pathlib import Path

from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.db import models
from PIL import Image, ImageOps

QUALITY = 82                # past this a picture grows much faster than it improves
NOT_ONE = 'This file is not a supported image. Use PNG, JPEG, WebP or GIF.'
# Only these four are read, whatever a file is called. The picture library knows dozens more, some of which hand
# the file to other programs on the machine to make sense of it (PostScript, for one): none of that for a file
# somebody uploaded.
FORMATS = ('PNG', 'JPEG', 'WEBP', 'GIF')
Image.MAX_IMAGE_PIXELS = 64_000_000         # a picture claiming more than twice this is refused unread: it would take gigabytes to open
# What one picture may be opened at: turning it into the one form takes some 13 bytes a pixel, so 50 million is a
# little over half a gigabyte. A photo (a JPEG) is opened at a fraction of its size where that is all it is kept at,
# so a phone's largest still comes in; anything else larger is refused before it is opened. And one at a time,
# whoever sends them: a few sent at once must not take the server's memory between them.
LARGEST = 50_000_000
PHOTOS = ('JPEG', 'MPO')                    # (what a camera writes: a JPEG, which some write with a second picture in it)
TOO_LARGE = 'This picture has too many pixels (more than 50 megapixels). Save a smaller copy and upload that.'
_opening = threading.Lock()


def standard(file, most):
    """The picture in an open file, as the bytes of a WebP no more than `most` pixels on its longer side.
    ValidationError if the file is not a picture."""
    try:
        file.seek(0)
        with _opening, Image.open(file, formats=FORMATS) as picture:
            picture.seek(0)                                     # an animation is kept as its first frame
            if picture.format in PHOTOS:                        # opened at no more than the size it is kept at needs, as it is shaped
                k = min(1, most / max(picture.size))
                picture.draft('RGB', (max(1, int(picture.width * k)), max(1, int(picture.height * k))))
            if picture.width * picture.height > LARGEST:
                raise ValidationError(TOO_LARGE)
            # (Every picture is written anew, a WebP too: nothing but the picture is kept, whatever else a file carries.)
            picture = ImageOps.exif_transpose(picture)          # a phone's photo, the way up it was taken
            clear = 'A' in picture.getbands() or 'transparency' in picture.info
            picture = picture.convert('RGBA' if clear else 'RGB')
            picture.thumbnail((most, most), Image.Resampling.LANCZOS)
            out = io.BytesIO()
            picture.save(out, 'WEBP', quality=QUALITY)
            return out.getvalue()
    except ValidationError:
        raise
    except Image.DecompressionBombError:        # (one claiming more than twice MAX_IMAGE_PIXELS, refused unread)
        raise ValidationError(TOO_LARGE)
    except Exception:           # whatever the file was, it was not a picture (Pillow has many ways of saying so)
        raise ValidationError(NOT_ONE)


_written = threading.local()


@contextmanager
def only_if_saved():
    """Around a save that is all or nothing: a picture it wrote is deleted again if the save does not go through.
    (The database forgets a refused save by itself; a file that was written stays until someone removes it.)"""
    outer = getattr(_written, 'files', None)
    _written.files = files = []
    try:
        yield
    except BaseException:
        for storage, name in files:
            try:
                storage.delete(name)
            except OSError:
                pass
        raise
    else:
        if outer is not None:                   # part of a larger save, which may yet be refused
            outer.extend(files)
    finally:
        _written.files = outer


def written(storage, name):
    """Note a file a save has just written, so that it goes again if the save is refused (see only_if_saved)."""
    if getattr(_written, 'files', None) is not None:
        _written.files.append((storage, name))


def looks_like_one(data):
    """What can be asked of many pictures that come as bytes rather than uploads (a contact list's photos) without opening
    any: '' if the picture's own header says it is one that would be taken, else what is wrong with it. (standard,
    which opens it, may still find that it is not.)"""
    try:
        with Image.open(io.BytesIO(data), formats=FORMATS) as picture:
            return TOO_LARGE if picture.format not in PHOTOS and picture.width * picture.height > LARGEST else ''      # (a photo is opened smaller: standard)
    except Image.DecompressionBombError:
        return TOO_LARGE
    except Exception:
        return NOT_ONE


def keep(field, picture):
    """A picture that came as bytes rather than as an upload (a contact's photo, out of a vCard), already in the one form
    (standard: made so before a save, not while it holds the database), kept on its field as an upload is: under a
    name of its own, and noted as written, so that a save refused after it does not leave it behind (only_if_saved)."""
    field.save('photo.webp', ContentFile(picture), save=False)
    written(field.storage, field.name)


def as_jpeg(field, most):
    """A picture that is kept, as the bytes of a JPEG no more than `most` pixels on its longer side, on white where it
    is see-through: for what reads no WebP (a contact's photo in a vCard: Outlook and older phones read JPEG alone).
    b'' if it cannot be read."""
    try:
        with field.open('rb') as kept, _opening, Image.open(kept, formats=FORMATS) as picture:
            picture.seek(0)
            picture = picture.convert('RGBA')
            flat = Image.new('RGB', picture.size, 'white')
            flat.paste(picture, mask=picture.getchannel('A'))
            flat.thumbnail((most, most), Image.Resampling.LANCZOS)
            out = io.BytesIO()
            flat.save(out, 'JPEG', quality=QUALITY, optimize=True)
            return out.getvalue()
    except Exception:           # (a picture gone from the folder, or one that cannot be read: the card goes without it)
        return b''


def is_one(file):
    """A check for forms: refuse, before anything is saved, a newly chosen file that is not a picture."""
    if file and not getattr(file, '_committed', True):
        try:
            file.seek(0)
            with Image.open(file, formats=FORMATS) as picture:
                if picture.format not in PHOTOS and picture.width * picture.height > LARGEST:        # (a photo is opened smaller: standard)
                    raise ValidationError(TOO_LARGE)
                picture.verify()
        except ValidationError:
            raise
        except Image.DecompressionBombError:
            raise ValidationError(TOO_LARGE)
        except Exception:
            raise ValidationError(NOT_ONE)
        finally:
            file.seek(0)


class PictureField(models.FileField):
    """A file field for a picture. most: the most pixels it is kept at, on its longer side."""
    def __init__(self, *args, most=1200, **kwargs):
        self.most = most
        super().__init__(*args, **kwargs)

    def deconstruct(self):
        name, path, args, kwargs = super().deconstruct()
        return name, path, args, {**kwargs, 'most': self.most}

    def pre_save(self, instance, add):
        file = getattr(instance, self.attname)
        if file and not file._committed:            # newly given: kept in the one form, under a name of its own (see upload_to)
            file.save(Path(file.name).stem + '.webp', ContentFile(standard(file.file, self.most)), save=False)
            written(file.storage, file.name)
        return file
