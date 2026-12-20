"""The one icon set for the whole app: 24x24 line drawings, used by the map script and by every page.

In a template: {% load assets %}{% icon 'printer' %}. In map.js: iconSvg('printer').
Device types pick from those DeviceType.ICONS names: the first ones here but jack (a wall jack's, on the map), and
clock further down. The rest are for buttons, headings and the map's own marks.
"""

ICONS = {
    'wifi': '<path d="M2 9a15 15 0 0 1 20 0M5.5 12.5a10 10 0 0 1 13 0M9 16a5 5 0 0 1 6 0M12 19.5h.01"/>',
    'switch': '<path d="M3 5h18v11h-4v3H7v-3H3zM8 5v4M12 5v4M16 5v4"/>',
    'printer': '<path d="M6 3h8l4 4v14H6zM14 3v4h4M9 12h6M9 16h6"/>',
    'camera': '<path d="M3 8h12v8H3zM15 10.5l6-3v9l-6-3"/>',
    'computer': '<path d="M5 5h14v10H5zM2 19h20"/>',
    'phone': '<path d="M5 4h4l2 5-2.5 1.5a11 11 0 0 0 5 5L15 13l5 2v4a2 2 0 0 1-2 2A16 16 0 0 1 3 6a2 2 0 0 1 2-2z"/>',
    'panel': '<path d="M2 7h20v10H2zM6 10.5h.01M10 10.5h.01M14 10.5h.01M18 10.5h.01M6 13.5h.01M10 13.5h.01M14 13.5h.01M18 13.5h.01"/>',
    'server': '<path d="M4 4h16v6H4zM4 14h16v6H4zM8 7h.01M8 17h.01M12 7h4M12 17h4"/>',
    'recorder': '<path d="M3 7h18v10H3zM14 10.500h4M14 13.500h4"/><circle cx="8" cy="12" r="2.500"/>',
    'router': '<path d="M3 14h18v6H3zM7 17h.01M11 17h.01M17 14V9M14 6a4.5 4.5 0 0 1 6 0"/>',
    'ups': '<path d="M3 7h16v10H3zM19 10h2v4h-2M12 9l-3 3.5h4L10 16"/>',
    'projector': '<path d="M2 8h20v9H2zM5 11.5h4M6 17v2M18 17v2"/><circle cx="16" cy="12.5" r="2.5"/>',
    'display': '<path d="M2 5h20v12H2zM12 17v3M7 20h10"/>',
    'speaker': '<path d="M4 9v6h4l5 4V5L8 9zM16 9a4 4 0 0 1 0 6M18.5 6.5a8 8 0 0 1 0 11"/>',
    'jack': '<path d="M4 3h16v18H4zM8 9h8v5h-2v2h-4v-2H8z"/>',
    'appletv': '<rect x="3" y="6" width="18" height="12" rx="3"/><path d="M10 9.5v5l4.5-2.5z"/>',
    'storage': '<path d="M4 4h16v16H4zM4 9.500h16M4 15h16M8 6.500h3M13 12h3M8 17.500h3"/>',
    'cart': '<path d="M5 3h14v14H5zM5 8h14M5 12.5h14M8 21h.01M16 21h.01M7 17v2M17 17v2"/>',
    'rack': '<path d="M5 2h14v20H5zM8 6h8M8 10h8M8 14h8M8 18h8M5 22v-1M19 22v-1"/>',
    'vape': '<path d="M4 16h16v4H4zM8 12c0-2 2-2 2-4S8 6 8 4M13.5 12c0-2 2-2 2-4s-2-2-2-4"/>',
    'keycard': '<rect x="6" y="2.5" width="12" height="19" rx="2.5"/><path d="M9.5 7.5a3.5 3.5 0 0 1 5 0M12 10.5h.01M9.500 15h5M9.500 18h5"/>',
    'register': '<path d="M4 12h16v8H4zM7 12V5h8v7M9.500 8h3M8 16h.01M12 16h.01M16 16h.01"/>',
    'tablet': '<rect x="5" y="2.5" width="14" height="19" rx="2.5"/><path d="M10.500 18h3"/>',
    'sensor': '<circle cx="12" cy="12" r="2.5"/><path d="M7.500 7.500a6.400 6.400 0 0 0 0 9M16.500 7.500a6.400 6.400 0 0 1 0 9M4.500 4.500a10.600 10.600 0 0 0 0 15M19.500 4.500a10.600 10.600 0 0 1 0 15"/>',
    'bell': '<path d="M6 17v-6a6 6 0 0 1 12 0v6l2 2H4zM10 21.500h4"/>',
    'other': '<path d="M12 12h.01"/><circle cx="12" cy="12" r="7"/>',
    'plug': '<path d="M9 3v5M15 3v5M6 8h12v3a6 6 0 0 1-12 0zM12 17v4"/>',
    'net': '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18"/>',
    'trash': '<path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13"/>',
    'pencil': '<path d="M4 20l1-5L16 4l4 4L9 19zM14 6l4 4"/>',
    'wand': '<path d="M4 20L15 9M13 7l4 4M18 3v3M16.5 4.5h3M6 5v2M5 6h2M19 14v2M18 15h2"/>',
    'eraser': '<path d="M8 20l-5-5L14 4l7 7-9 9zM9 9l7 7M8 20h13"/>',
    'layers': '<path d="M12 3l9 5-9 5-9-5zM3 13l9 5 9-5"/>',
    'door': '<path d="M6 21V3h12v18M3 21h18M14.500 12h.01"/>',
    'user': '<circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/>',
    'measure': '<path d="M3 16L16 3l5 5L8 21zM7 12l2 2M10 9l2 2M13 6l2 2"/>',
    'print': '<path d="M7 8V3h10v5M7 17H4V8h16v9h-3M7 14h10v7H7z"/>',
    'place': '<path d="M12 21s7-6.5 7-12a7 7 0 0 0-14 0c0 5.5 7 12 7 12z"/><circle cx="12" cy="9" r="2.5"/>',
    'draw': '<path d="M4 6h16v12H4z"/>',
    'shape': '<path d="M4 5h9v6h7v8H4z"/>',
    'move': '<path d="M12 3v18M3 12h18M12 3l-3 3M12 3l3 3M12 21l-3-3M12 21l3-3M3 12l3-3M3 12l3 3M21 12l-3-3M21 12l-3 3"/>',
    'rotate': '<path d="M20 12a8 8 0 1 1-2.5-5.8M20 4v5h-5"/>',
    'cycle': '<path d="M4 11a8 8 0 0 1 14.5-4M19 3v4.5h-4.5M20 13a8 8 0 0 1-14.5 4M5 21v-4.5h4.5"/>',
    'minus': '<path d="M5 12h14"/>',
    'help': '<circle cx="12" cy="12" r="9"/><path d="M9.500 9.500a2.500 2.500 0 1 1 3.700 2.200c-.800.450-1.200 1-1.200 1.800M12 17h.010"/>',
    'sort': '<path d="M7 4v16M7 20l-3-3M7 20l3-3M17 20V4M17 4l-3 3M17 4l3 3"/>',
    'filter': '<path d="M4 5h16l-6.500 7.500V19l-3 1.500v-8z"/>',
    'plus': '<path d="M12 5v14M5 12h14"/>',
    'check': '<path d="M5 12.500l4.500 4.500L19 7"/>',
    'building': '<path d="M4 21V6l8-3v18M12 9l8 2v10M2 21h20M7.5 9h1M7.5 13h1M7.5 17h1M15.5 14h1M15.5 17.5h1"/>',
    'shapes': '<circle cx="7" cy="7" r="3.5"/><path d="M14 4h6v6h-6zM4 15h6v5H4zM17 14l3.5 6h-7z"/>',
    'key': '<circle cx="8" cy="15" r="4"/><path d="M11 12l9-9M16 7l3 3M14 9l2 2"/>',
    'gear': '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/>',
    'external': '<path d="M14 5h5v5M19 5l-8 8M11 7H6v11h11v-5"/>',
    'link': '<path d="M9.500 14.500l5-5M11 6.500l1.500-1.500a3.900 3.900 0 0 1 5.500 5.500L16.500 12M13 17.500L11.500 19a3.900 3.900 0 0 1-5.500-5.500L7.500 12"/>',
    'copy': '<rect x="8.500" y="8.500" width="12" height="12" rx="2"/><path d="M15.500 8.500V5a1.500 1.500 0 0 0-1.500-1.500H5A1.500 1.500 0 0 0 3.500 5v9A1.500 1.500 0 0 0 5 15.500h3.500"/>',
    'list': '<path d="M8 6h13M8 12h13M8 18h13M3.5 6h.01M3.5 12h.01M3.5 18h.01"/>',
    'download': '<path d="M12 3v12M7 10l5 5 5-5M4 20h16"/>',
    'upload': '<path d="M12 16V4M7 9l5-5 5 5M4 20h16"/>',
    'file': '<path d="M6 3h8l4 4v14H6zM14 3v4h4"/>',
    'folder': '<path d="M3 5h6l2 2.500h10V19H3z"/>',
    'tag': '<path d="M3 3h8.500L21 12.500 12.500 21 3 11.500z"/><circle cx="7.500" cy="7.500" r="1.500"/>',
    'lock': '<path d="M5 11h14v10H5zM8 11V7a4 4 0 0 1 8 0v4"/>',
    'ban': '<circle cx="12" cy="12" r="9"/><path d="M5.600 5.600l12.800 12.800"/>',
    'palette': '<path d="M12 3a9 9 0 1 0 0 18c1.400 0 2-.900 2-2 0-.700-.500-1.200-.500-2 0-1 .800-1.500 1.800-1.500H17a4 4 0 0 0 4-4c0-4.700-4-8.500-9-8.500z"/><path d="M7.500 12.500h.01M9 8.500h.01M13.500 7.500h.01"/>',
    'map': '<path d="M3 6l6-2 6 2 6-2v14l-6 2-6-2-6 2zM9 4v14M15 6v14"/>',
    'image': '<path d="M3 5h18v14H3zM3 16l5-5 4 4 3-3 6 6"/><circle cx="8.5" cy="9.5" r="1.5"/>',
    'server2': '<path d="M3 4h18v7H3zM3 13h18v7H3zM7 7.5h.01M7 16.5h.01M11 7.5h6M11 16.5h6"/>',
    'shield': '<path d="M12 3l8 3v6c0 5-3.500 8-8 9-4.500-1-8-4-8-9V6z"/><path d="M9 12l2 2 4-4"/>',
    'clock': '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    'power': '<path d="M12 3v9M6.500 7a8 8 0 1 0 11 0"/>',
    'pulse': '<path d="M3 12h4l3-7 4 14 3-7h4"/>',
    'people': '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20a6.5 6.5 0 0 1 13 0M16 4.8a3.5 3.5 0 0 1 0 6.4M17.5 14a6 6 0 0 1 4 6"/>',
    'grounds': '<path d="M12 3l4.500 6.500h-2.500l4 6H6l4-6H7.500z"/><path d="M12 15.500V21"/>',
    'legend': '<rect x="3" y="4.500" width="5" height="3.500" rx=".500"/><path d="M11.500 6.250H21"/><rect x="3" y="10.250" width="5" height="3.500" rx=".500"/><path d="M11.500 12H21"/><rect x="3" y="16" width="5" height="3.500" rx=".500"/><path d="M11.500 17.750H21"/>',
    'label': '<path d="M3 5v6.200c0 .500.200 1 .600 1.400l8.200 8.200a2 2 0 0 0 2.800 0l6.200-6.200a2 2 0 0 0 0-2.800l-8.200-8.200c-.400-.400-.900-.600-1.400-.600H5a2 2 0 0 0-2 2z"/><circle cx="7.500" cy="7.500" r="1"/>',
    'sizes': '<rect x="3.500" y="3.500" width="11.500" height="11.500" rx="1"/><path d="M3.500 20.500H15M3.500 19v3M15 19v3M20.500 3.500V15M19 3.500h3M19 15h3"/>',
    'disk': '<path d="M5 3h11l3 3v15H5zM8 3v6h7V3M8 21v-7h8v7"/>',
    'undo': '<path d="M9 14L4 9l5-5M4 9h10a6 6 0 0 1 0 12h-3"/>',
    'arrow': '<path d="M5 12h14M13 6l6 6-6 6"/>',
    'chevron': '<path d="M6 9l6 6 6-6"/>',
    'search': '<circle cx="11" cy="11" r="6.5"/><path d="M16 16l4.500 4.500"/>',
    'box': '<path d="M3.500 8L12 3.500 20.500 8v8L12 20.500 3.500 16zM3.500 8L12 12.500 20.500 8M12 12.500v8"/>',
    'logout': '<path d="M14 4h5v16h-5M10 8l-4 4 4 4M6 12h10"/>',
    'close': '<path d="M6 6l12 12M18 6L6 18"/>',
    # What stands for a file with no picture to show, by its kind (of_file):
    'doc': '<path d="M6 3h8l4 4v14H6zM14 3v4h4M9 11h6M9 14.500h6M9 18h3"/>',
    'sheet': '<path d="M4 5h16v14H4zM4 10h16M4 14.500h16M10 5v14"/>',
    'slides': '<path d="M3 4h18M5 4v11h14V4M12 15v2.500M8 21l4-3.500 4 3.500"/>',
    'code': '<path d="M8 8l-4 4 4 4M16 8l4 4-4 4M13.500 5l-3 14"/>',
    'archive': '<path d="M3 4h18v5H3zM5 9v11h14V9M10 13h4"/>',
    'disc': '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="2.500"/>',
    'window': '<path d="M3 5h18v14H3zM3 9.500h18M6.500 7.250h.010M9.500 7.250h.010"/>',
    'music': '<path d="M9 18V5l11-2v13"/><circle cx="6.500" cy="18" r="2.500"/><circle cx="17.500" cy="16" r="2.500"/>',
    'film': '<path d="M3 5h18v14H3zM10 9l5 3-5 3z"/>',
    'letter': '<path d="M5 20l7-16 7 16M8 14h8"/>',
    'database': '<ellipse cx="12" cy="6" rx="8" ry="3"/><path d="M4 6v12c0 1.660 3.580 3 8 3s8-1.340 8-3V6M4 12c0 1.660 3.580 3 8 3s8-1.340 8-3"/>',
    'chip': '<path d="M7 7h10v10H7zM10 3v4M14 3v4M10 17v4M14 17v4M3 10h4M3 14h4M17 10h4M17 14h4"/>',
    'mail': '<path d="M3 6h18v12H3zM3 7l9 6.500L21 7"/>',
}

# A file's kind, by its ending: the icon that stands for it where it has no picture to show (its mark in a list, on a
# card, at its heading). The ending itself is in its name, beside the mark. One of no kind known here has the file icon.
FILES = {
    'doc': 'pdf doc docx docm dot dotx odt rtf pages txt text md log epub',
    'sheet': 'xls xlsx xlsm xlsb xlt xltx ods csv tsv numbers',
    'slides': 'ppt pptx pptm pps ppsx pot potx odp key',
    'code': 'sh bash zsh command ps1 psm1 bat cmd vbs py js ts json xml yml yaml toml html htm css sql php rb pl lua c h cpp java cs go rs swift',
    'archive': 'zip 7z rar tar gz tgz bz2 tbz xz txz zst cab',
    'box': 'pkg mpkg msi msix msixbundle appx appxbundle deb rpm apk ipa snap flatpak',
    'disc': 'dmg iso img vhd vhdx vmdk vdi ova ovf wim esd sparseimage',
    'window': 'exe app com jar appimage run scr',
    'music': 'mp3 wav m4a aac flac ogg oga opus wma aif aiff mid midi',
    'film': 'mp4 m4v mov mkv avi webm wmv mpg mpeg flv 3gp',
    'image': 'png jpg jpeg gif webp bmp tif tiff heic heif svg ico psd ai eps',
    'letter': 'ttf otf woff woff2 ttc',
    'key': 'pem crt cer der pfx p12 p7b csr pub asc gpg sig',
    'gear': 'mobileconfig plist ini conf cfg config reg inf env properties',
    'database': 'db sqlite sqlite3 mdb accdb bak dump',
    'chip': 'bin rom hex fw firmware swi upg stk',
    'link': 'url webloc lnk desktop',
    'mail': 'eml msg mbox',
    'user': 'vcf vcard',
    'shapes': 'vsd vsdx drawio dwg dxf skp stl',
}
# (What each kind is called: the design reference lists them, /design/.)
KINDS = {'doc': 'Document', 'sheet': 'Spreadsheet', 'slides': 'Presentation', 'code': 'Script or code', 'archive': 'Archive', 'box': 'Installer', 'disc': 'Disk image',
         'window': 'Program', 'music': 'Audio', 'film': 'Video', 'image': 'Picture', 'letter': 'Font', 'key': 'Certificate or key', 'gear': 'Configuration',
         'database': 'Database', 'chip': 'Firmware', 'link': 'Shortcut', 'mail': 'Email', 'user': 'Contact', 'shapes': 'Drawing'}
OF_FILE = {ending: icon for icon, endings in FILES.items() for ending in endings.split()}


def of_file(name):
    """The icon of a file's kind, by the ending of its name, however long that is (a .mobileconfig has no ending to
    rename around, models.split_name, and is a configuration all the same). The plain file for one not known."""
    stem, dot, ending = str(name or '').rpartition('.')
    return OF_FILE.get(ending.lower(), 'file') if dot and stem.strip('.') else 'file'


def kind_of(name):
    """What a file of this name is called (Installer, Disk image), or nothing for one not known."""
    return KINDS.get(of_file(name), '')

SVG = ('<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" '
       'stroke-linejoin="round" aria-hidden="true">{}</svg>')


def svg(name):
    return SVG.format(ICONS.get(name) or ICONS['other'])


# The mark that comes with the program: a compass whose face is an upright eye, and in the eye the needle on its
# pivot, the main color to the north and the highlight to the south. Drawn in the text color where it stands
# (the main color on the white bar at the top and the login page); the eye is a hole, so whatever is behind shows
# through it. A copy that has a logo of its own (Settings → Appearance) shows that instead: see appearance.py.
DISC = 'M50 2A48 48 0 1 1 49.99 2Z'
EYE_HOLE = 'M50 18Q88 50 50 82Q12 50 50 18Z'
NEEDLE = ('M50 21L57.5 50L42.5 50Z', 'M50 79L57.5 50L42.5 50Z')        # its north half, its south half


def logo():
    return (f'<svg viewBox="0 0 100 100" aria-hidden="true"><path fill-rule="evenodd" fill="currentColor" d="{DISC}{EYE_HOLE}"/>'
            f'<path d="{NEEDLE[0]}" fill="currentColor"/><path d="{NEEDLE[1]}" style="fill:var(--highlight)"/>'
            '<circle cx="50" cy="50" r="4.4" fill="#fff"/><circle cx="50" cy="50" r="1.8" fill="currentColor"/></svg>')


def mark_file(ink, south):
    """The mark as a picture file of its own, in these two colors on a white tile: what a browser's tab shows."""
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><rect width="100" height="100" rx="22" fill="#fff"/>'
            f'<g transform="translate(50 50) scale(.84) translate(-50 -50)"><path fill-rule="evenodd" fill="{ink}" d="{DISC}{EYE_HOLE}"/>'
            f'<path d="{NEEDLE[0]}" fill="{ink}"/><path d="{NEEDLE[1]}" fill="{south}"/>'
            f'<circle cx="50" cy="50" r="4.4" fill="#fff"/><circle cx="50" cy="50" r="1.8" fill="{ink}"/></g></svg>')


def mark_outlines(steps=14):
    """The mark as plain outlines, [[(x, y), ...], ...] in a 100 by 100 box, for drawing it without SVG (the tray
    icon). A point is inside the mark when it is inside an odd number of them."""
    import math
    curve = lambda p0, c, p1: [((1 - t) ** 2 * p0[0] + 2 * (1 - t) * t * c[0] + t * t * p1[0],
                                (1 - t) ** 2 * p0[1] + 2 * (1 - t) * t * c[1] + t * t * p1[1]) for t in (n / steps for n in range(steps))]
    eye = curve((50, 18), (88, 50), (50, 82)) + curve((50, 82), (12, 50), (50, 18))
    ring = lambda r, n=24: [(50 + r * math.cos(2 * math.pi * i / n), 50 + r * math.sin(2 * math.pi * i / n)) for i in range(n)]
    return [ring(48, 72), eye, [(50, 21), (57.5, 50), (50, 79), (42.5, 50)], ring(4.2), ring(1.7)]
