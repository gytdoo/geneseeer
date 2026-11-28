"""Whose releases this program takes: the signatures an update must carry, and how one is checked.

A release is signed by whoever publishes the program, with a key only they hold; the other half of that key
is written here, in TRUSTED, and so is inside every copy. Before an update is looked at any further, what the
release says of itself (latest.json, which names the program's file and its SHA-256) must carry a signature
made with a key that is listed here (config/update.py). So an update is the publisher's, wherever it was
fetched from: taking over the address releases are published at is not enough to put a program on anyone's
server. deploy/release.py makes the signature; the key it signs with is never in this repository.

The signatures are Ed25519 (RFC 8032), checked here in plain Python so that the program needs no library for
it: this is the arithmetic of the RFC's own reference code. It is not fast, and does not need to be: one
check, of a few hundred bytes, when an admin asks for updates. Signing with it (deploy/release.py, on the
publisher's own machine) is not written to resist someone timing it there.

Whoever publishes their own builds of this program replaces TRUSTED with their own key
(`python3 deploy/release.py --new-key` makes one and says what to write here).
"""
import hashlib

# The publisher's keys: an update signed with any of them is taken. (More than one, so that a key can be
# replaced: a release signed with the old key carries the program that knows the new one.)
TRUSTED = (
    'cf7da34d1881e3ad83f294d1c2f3afdc6408900fa949a253ed560bd79835f41a',
)

# ---------- Ed25519 ----------
P = 2**255 - 19                                                 # the field
ORDER = 2**252 + 27742317777372353535851937790883648493         # the order of the group
D = -121665 * pow(121666, P - 2, P) % P                         # the curve's constant
ROOT_OF_MINUS_1 = pow(2, (P - 1) // 4, P)


def _hash(data):
    return int.from_bytes(hashlib.sha512(data).digest(), 'little') % ORDER


def _add(a, b):
    """The sum of two points, each as (X, Y, Z, T) with x = X/Z, y = Y/Z, xy = T/Z."""
    e, f = (a[1] - a[0]) * (b[1] - b[0]) % P, (a[1] + a[0]) * (b[1] + b[0]) % P
    g, h = 2 * a[3] * b[3] * D % P, 2 * a[2] * b[2] % P
    i, j, k, m = f - e, h - g, h + g, f + e
    return i * j % P, k * m % P, j * k % P, i * m % P


def _times(count, point):
    out = (0, 1, 1, 0)                                          # the point that adds nothing
    while count > 0:
        if count & 1:
            out = _add(out, point)
        point = _add(point, point)
        count >>= 1
    return out


def _x_for(y, odd):
    """The x that goes with a y on the curve (the one that is odd, or not), or None if there is none."""
    if y >= P:
        return None
    square = (y * y - 1) * pow(D * y * y + 1, P - 2, P) % P
    if square == 0:
        return None if odd else 0
    x = pow(square, (P + 3) // 8, P)
    if (x * x - square) % P:
        x = x * ROOT_OF_MINUS_1 % P
    if (x * x - square) % P:
        return None
    return P - x if (x & 1) != odd else x


def _packed(point):
    inverse = pow(point[2], P - 2, P)
    x, y = point[0] * inverse % P, point[1] * inverse % P
    return (y | ((x & 1) << 255)).to_bytes(32, 'little')


def _unpacked(data):
    if len(data) != 32:
        return None
    y = int.from_bytes(data, 'little')
    odd, y = y >> 255, y & ((1 << 255) - 1)
    x = _x_for(y, odd)
    return None if x is None else (x, y, 1, x * y % P)


_BASE_Y = 4 * pow(5, P - 2, P) % P
BASE = (_x_for(_BASE_Y, 0), _BASE_Y, 1, _x_for(_BASE_Y, 0) * _BASE_Y % P)


def _expanded(secret):
    if len(secret) != 32:
        raise ValueError('a signing key is 32 bytes')
    digest = hashlib.sha512(secret).digest()
    scalar = int.from_bytes(digest[:32], 'little') & ((1 << 254) - 8) | (1 << 254)
    return scalar, digest[32:]


def public(secret):
    """The half of a signing key that may be told: the 32 bytes that go in TRUSTED (as hexadecimal)."""
    return _packed(_times(_expanded(secret)[0], BASE))


def sign(secret, message):
    """The signature (64 bytes) of a message under a signing key (32 bytes)."""
    scalar, prefix = _expanded(secret)
    ours = _packed(_times(scalar, BASE))
    nonce = _hash(prefix + message)
    point = _packed(_times(nonce, BASE))
    return point + ((nonce + _hash(point + ours + message) * scalar) % ORDER).to_bytes(32, 'little')


def verify(key, message, signature):
    """Whether those 64 bytes are the signature of the message under that public key (32 bytes)."""
    if len(key) != 32 or len(signature) != 64:
        return False
    theirs, point = _unpacked(key), _unpacked(signature[:32])
    proof = int.from_bytes(signature[32:], 'little')
    if theirs is None or point is None or proof >= ORDER:
        return False
    left, right = _times(proof, BASE), _add(point, _times(_hash(signature[:32] + key + message), theirs))
    return (left[0] * right[2] - right[0] * left[2]) % P == 0 and (left[1] * right[2] - right[1] * left[2]) % P == 0


def trusted(message, signature):
    """Whether a message carries the signature of one of the publisher's keys."""
    for key in TRUSTED:
        try:
            if verify(bytes.fromhex(key), message, signature):
                return True
        except ValueError:
            continue
    return False
