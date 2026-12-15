FILE_TYPES = {
  'jpg': 'image/jpeg',
  'jpeg': 'image/jpeg',
  'png': 'image/png',
  'webp': 'image/webp',
  'pdf': 'application/pdf',
  'xls': 'application/vnd.ms-excel',
  'xlsx': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
  'mp4': 'video/mp4',
}

IMAGE_EXTENSIONS = ['jpg', 'jpeg', 'png', 'webp']
PDF_EXTENSIONS = ['pdf']
SPREADSHEET_EXTENSIONS = ['xls', 'xlsx']
VIDEO_EXTENSIONS = ['mp4']

DEFAULT_EXTENSIONS = IMAGE_EXTENSIONS + PDF_EXTENSIONS + SPREADSHEET_EXTENSIONS + VIDEO_EXTENSIONS

# Quanti byte bastano a riconoscere il tipo: un PDF puo' avere qualche byte prima di %PDF.
HEADER_BYTES = 1024


def get_extension(file) -> str:
  name = getattr(file, 'filename', '') or ''
  index = name.rfind('.')
  return '' if index < 0 else name[index + 1 :].lower()


# Anche i formati che non sono fra le estensioni ammesse: un'immagine vera col nome
# sbagliato (un AVIF o un GIF salvato come .jpg) non e' un rischio e si continua ad accettare.
IMAGE_SIGNATURES = (b'\xff\xd8\xff', b'\x89PNG\r\n\x1a\n', b'GIF87a', b'GIF89a', b'BM')
IMAGE_BRANDS = (b'avif', b'avis', b'heic', b'heix', b'mif1', b'msf1')


def is_image(header: bytes) -> bool:
  return (
    header.startswith(IMAGE_SIGNATURES)
    or (header[:4] == b'RIFF' and header[8:12] == b'WEBP')
    or (header[4:8] == b'ftyp' and header[8:12] in IMAGE_BRANDS)
  )


def is_pdf(header: bytes) -> bool:
  return b'%PDF-' in header


def is_spreadsheet(header: bytes) -> bool:
  return header.startswith((b'PK\x03\x04', b'\xd0\xcf\x11\xe0'))


def is_video(header: bytes) -> bool:
  return header[4:8] == b'ftyp'


# Dentro un gruppo i formati sono intercambiabili: una foto chiamata .jpg che in realta'
# e' un png e' un errore comune e innocuo.
CONTENT_CHECKS = (
  (IMAGE_EXTENSIONS, is_image),
  (PDF_EXTENSIONS, is_pdf),
  (SPREADSHEET_EXTENSIONS, is_spreadsheet),
  (VIDEO_EXTENSIONS, is_video),
)


def read_header(file) -> bytes:
  stream = getattr(file, 'stream', file)
  position = stream.tell()
  header = stream.read(HEADER_BYTES)
  stream.seek(position)
  return header


def has_valid_content(file, extension: str) -> bool:
  for group, check in CONTENT_CHECKS:
    if extension in group:
      return check(read_header(file))
  # Tipi scelti dal chiamante di cui qui non si conosce la firma: vale il solo nome.
  return True


def validate_files(files, extensions=DEFAULT_EXTENSIONS):
  invalid = []
  forged = []
  for file in files:
    extension = get_extension(file)
    if not extension:
      # Senza estensione nel nome resta il mimetype dichiarato dal client.
      extension = next((allowed for allowed in extensions if FILE_TYPES[allowed] == file.mimetype), '')
      if not extension:
        invalid.append(file.filename or file.mimetype)
        continue
    if extension not in extensions:
      invalid.append(f'.{extension}')
    elif not has_valid_content(file, extension):
      forged.append(file.filename or f'.{extension}')

  if not invalid:
    if forged:
      return f'Il contenuto non corrisponde al tipo di file: {", ".join(dict.fromkeys(forged))}.'
    return None

  names = ', '.join(dict.fromkeys(invalid))
  allowed = ', '.join(f'.{extension}' for extension in extensions)
  return f'Estensione non supportata: {names}.\nEstensioni ammesse: {allowed}'
