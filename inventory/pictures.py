"""Pictures: every one that is brought in is kept in one form.

WebP, which every browser shows and which is a fraction of the size of the same picture as a PNG or a JPEG, and
no larger than its kind needs: a model's picture, a person's photo, a floor's tracing image. Whatever is
uploaded (PNG, JPEG, WebP, GIF, straight off a phone) is turned into that as it is saved, so nobody has to
prepare a picture, and what is kept, served and backed up stays small. Only the picture is kept: what a camera
writes into a photo besides (where it was taken, when, on what) is left behind. (The logo is the one kept otherwise,
as a PNG: appearance.keep_logo.)

A model's picture is kept whole, and shown cut to the product in it (trimmed).
"""
import io
import os
import shutil
import threading
from contextlib import contextmanager
from pathlib import Path, PurePosixPath

from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import models
from django.utils.crypto import get_random_string
from PIL import Image, ImageChops, ImageOps

from config import hosting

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


def standard(file, most, plate=''):
    """The picture in an open file, as the bytes of a WebP no more than `most` pixels on its longer side; one that is
    see-through laid on a plate of a color, where one is given. ValidationError if the file is not a picture."""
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
            if clear and plate:
                under = Image.new('RGB', picture.size, plate)
                under.paste(picture, mask=picture.getchannel('A'))
                picture = under
            out = io.BytesIO()
            picture.save(out, 'WEBP', quality=QUALITY)
            return out.getvalue()
    except ValidationError:
        raise
    except Image.DecompressionBombError:        # (one claiming more than twice MAX_IMAGE_PIXELS, refused unread)
        raise ValidationError(TOO_LARGE)
    except Exception:           # whatever the file was, it was not a picture (Pillow has many ways of saying so)
        raise ValidationError(NOT_ONE)


def measured(file):
    """A picture's width and height as it is shown (a phone's photo, the way up it was taken), out of the beginning of an
    open file, without opening the picture; None where they cannot be told."""
    try:
        start = file.read(30)
        if start[:4] == b'RIFF' and start[8:12] == b'WEBP':             # (by hand: the library reads the whole of one, however large, to say as much)
            kind, number = start[12:16], lambda a, b: int.from_bytes(start[a:b], 'little')
            wide, high = ((1 + number(24, 27), 1 + number(27, 30)) if kind == b'VP8X' else (number(26, 28) & 0x3FFF, number(28, 30) & 0x3FFF) if kind == b'VP8 '
                          else (1 + (number(21, 25) & 0x3FFF), 1 + (number(21, 25) >> 14 & 0x3FFF)) if kind == b'VP8L' else (0, 0))
            return (wide, high) if wide and high else None          # (cut off before it says so, or damaged: 0 pixels are no size)
        file.seek(0)
        with Image.open(file, formats=('PNG', 'JPEG', 'GIF')) as picture:
            wide, high = picture.size
            on_its_side = picture.format in PHOTOS and picture.getexif().get(0x0112) in (5, 6, 7, 8)
            return (high, wide) if on_its_side else (wide, high)
    except Exception:
        return None


# ---------- a model's picture, as it is shown ----------
# A maker's picture of a product has an empty border round it, white or see-through, and how wide is the maker's choice:
# shown as it came, the product stands small in its frame. So what is shown is a copy cut to what the picture shows, made
# the first time it is asked for and kept in the data folder's cache/. The picture itself stays as it was brought in, the
# copy is in no backup, and one that is deleted is made again.
TRIMMED = 'trimmed'         # what its address says, under media/ (security.media), in place of the picture's folder
FAINT = 8                   # (of 255) how little of a see-through picture is nothing: the last of a soft shadow
PLAIN = 12                  # how far from the color of the border a dot may be and be border: what saving a picture small does to white
LIGHT = 225                 # a border is as light as this, or it is the product's own edge (a screen's black frame fills its picture to the corners)


def content(picture):
    """The box of what a picture shows (left, top, right, bottom), without the empty border round it: what can be seen
    through, and then the one light color all four corners have. A picture with neither, a photo of a thing where it
    stands, is all of it."""
    whole = (0, 0, *picture.size)
    left, top, right, bottom = whole
    if picture.mode == 'RGBA':
        seen = picture.getchannel('A').point([0] * (FAINT + 1) + [255] * (255 - FAINT)).getbbox()
        if not seen:
            return whole                        # (nothing in it at all)
        left, top, right, bottom = seen
    shown = picture.crop((left, top, right, bottom))
    corners = [shown.getpixel((x, y)) for x in (0, shown.width - 1) for y in (0, shown.height - 1)]
    plain = corners[0][:3]
    if (min(min(corner[:3]) for corner in corners) >= LIGHT and all(corner[3:] in ((), (255,)) for corner in corners)
            and all(abs(a - b) <= PLAIN for corner in corners for a, b in zip(corner, plain))):
        red, green, blue = ImageChops.difference(shown.convert('RGB'), Image.new('RGB', shown.size, plain)).split()
        away = ImageChops.lighter(ImageChops.lighter(red, green), blue).point([0] * (PLAIN + 1) + [255] * (255 - PLAIN)).getbbox()
        if not away:
            return whole                        # (a picture of one color)
        left, top, right, bottom = left + away[0], top + away[1], left + away[2], top + away[3]
    air = 2                                     # (the product's own edge is soft: a little of it is as light as the border)
    return max(0, left - air), max(0, top - air), min(whole[2], right + air), min(whole[3], bottom + air)


def trimmed(name):
    """Where the copy of a model's picture that is shown is kept (name: the picture's, as its row has it), made if it is
    not there yet. None where none can be made (the picture is gone, the disk is full): the picture itself is shown."""
    kept = hosting.DATA / 'cache' / 'models' / PurePosixPath(name).name
    if kept.is_file():
        return kept
    part = kept.with_name(f'{get_random_string(16)}.part')
    try:
        kept.parent.mkdir(parents=True, exist_ok=True)
        with default_storage.open(name, 'rb') as file, Image.open(file, formats=FORMATS) as picture:
            if picture.width * picture.height > 4_000_000:          # (each is kept at 640 pixels, so this is none of ours)
                return None
            picture = picture.convert('RGBA' if 'A' in picture.getbands() or 'transparency' in picture.info else 'RGB')
            box = content(picture)
            if box == (0, 0, *picture.size):    # (nothing round it to cut: shown as it is)
                file.seek(0)
                with open(part, 'wb') as out:
                    shutil.copyfileobj(file, out)
            else:
                picture.crop(box).save(part, 'WEBP', quality=90)          # (saved small once already: this takes next to nothing more away)
        os.replace(part, kept)
        return kept
    except Exception:
        part.unlink(missing_ok=True)
        return None


def address(name):
    """The address a model's picture is shown at ('' for none)."""
    return default_storage.url(f'{TRIMMED}/{PurePosixPath(name).name}') if name else ''


def size(name):
    """How wide and how tall a model's picture is as it is shown, in pixels, so that a page keeps its room before it has
    come; None where it cannot be read."""
    try:
        with Image.open(trimmed(name) or default_storage.path(name), formats=FORMATS) as picture:         # (its header alone is read)
            return picture.size
    except Exception:
        return None


def sweep():
    """The copies of pictures that are gone, let go of, and one left half made (the server stopped): once a day
    (cli.upkeep_forever)."""
    for kept in (hosting.DATA / 'cache' / 'models').glob('*'):
        if not default_storage.exists(f'models/{kept.name}'):
            kept.unlink(missing_ok=True)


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
